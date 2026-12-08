#!/usr/bin/env python3
"""Deterministic 3-gate Fluorescence Microscopy Panel & Scale-Bar Audit CLI (S03).

Pure Python 3.9+ standard library. Non-blocking by default (exits 0 with
structured JSON containing errors, warnings, and metrics; pass --strict to
exit 1 when errors are present).

Subcommands:
  verify-calibration  Validate physical scale-bar math (bar_px = bar_um / um_per_px),
                      isotropic scaling, inset ROI zoom consistency, cross-group
                      linear LUT parity, and colorblind-safe pseudocolor palettes.
  verify-figure       Validate lossless >=300 DPI PNG (pHYs, non-blank, clipping)
                      and editable SVG (viewBox, >=10 pt <text>, zero overlaps).
  verify-result       Validate contract-friendly result.json (/input & /app paths,
                      plain-string or object sources/uncertainties, optional sha256,
                      and honesty gate).
"""

from __future__ import annotations

import argparse
import colorsys
import hashlib
import json
import math
import os
import re
import struct
import sys
import xml.etree.ElementTree as ET
import zlib
from pathlib import Path
from typing import Any, Dict, List, Optional, Sequence, Tuple

NAMED_LUT_HEX: Dict[str, str] = {
    "red": "#ff0000",
    "green": "#00ff00",
    "blue": "#0000ff",
    "cyan": "#00ffff",
    "magenta": "#ff00ff",
    "yellow": "#ffff00",
    "white": "#ffffff",
    "gray": "#cccccc",
    "grey": "#cccccc",
    "orange": "#e69f00",
    "skyblue": "#56b4e9",
    "emerald": "#00e676",
    "fire": "#ff8800",
    "grays": "#cccccc",
    "inverted_gray": "#cccccc",
}


def _emit_report(report: Dict[str, Any], out_path: Optional[str], strict: bool) -> int:
    payload = json.dumps(report, indent=2, ensure_ascii=False)
    if out_path:
        p = Path(out_path)
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text(payload + "\n", encoding="utf-8")
    print(payload)
    if strict and report.get("errors"):
        return 1
    return 0


def _make_report(gate: str, errors: List[Dict[str, Any]], warnings: List[Dict[str, Any]], metrics: Dict[str, Any]) -> Dict[str, Any]:
    if errors:
        status = "fail"
    elif warnings:
        status = "warn"
    else:
        status = "pass"
    return {
        "gate": gate,
        "status": status,
        "error_count": len(errors),
        "warning_count": len(warnings),
        "errors": errors,
        "warnings": warnings,
        "metrics": metrics,
    }


def _parse_hex_rgb(color: str) -> Optional[Tuple[float, float, float]]:
    if not color or not isinstance(color, str):
        return None
    c = color.strip().lower()
    if c in NAMED_LUT_HEX:
        c = NAMED_LUT_HEX[c]
    m = re.fullmatch(r"#([0-9a-f]{6})", c)
    if m:
        h = m.group(1)
        return (int(h[0:2], 16) / 255.0, int(h[2:4], 16) / 255.0, int(h[4:6], 16) / 255.0)
    m3 = re.fullmatch(r"#([0-9a-f]{3})", c)
    if m3:
        h = m3.group(1)
        return (int(h[0] * 2, 16) / 255.0, int(h[1] * 2, 16) / 255.0, int(h[2] * 2, 16) / 255.0)
    return None


def _classify_color_family(color: str) -> str:
    rgb = _parse_hex_rgb(color)
    if rgb is None:
        return "unknown"
    r, g, b = rgb
    h, s, v = colorsys.rgb_to_hsv(r, g, b)
    if s < 0.25 or v < 0.15:
        return "gray"
    deg = h * 360.0
    if deg <= 22.0 or deg >= 340.0:
        return "red"
    if 22.0 < deg <= 48.0:
        return "orange"
    if 48.0 < deg <= 75.0:
        return "yellow"
    if 75.0 < deg <= 160.0:
        return "green"
    if 160.0 < deg <= 215.0:
        return "cyan"
    if 215.0 < deg <= 270.0:
        return "blue"
    return "magenta"


def _as_float(val: Any) -> Optional[float]:
    if val is None or isinstance(val, bool):
        return None
    try:
        f = float(val)
        return f if math.isfinite(f) else None
    except (TypeError, ValueError):
        return None


def _normalize_panels(spec: Dict[str, Any]) -> List[Dict[str, Any]]:
    panels = spec.get("panels")
    if isinstance(panels, list):
        return [p for p in panels if isinstance(p, dict)]
    return []


def verify_calibration(spec: Dict[str, Any]) -> Dict[str, Any]:
    errors: List[Dict[str, Any]] = []
    warnings: List[Dict[str, Any]] = []
    panels = _normalize_panels(spec)
    forbid_rg = bool(spec.get("forbid_red_green", False))

    if not panels:
        errors.append({
            "code": "missing_panels",
            "message": "Specification contains no 'panels' list to audit.",
        })
        return _make_report("verify-calibration", errors, warnings, {"panel_count": 0})

    panel_by_id: Dict[str, Dict[str, Any]] = {}
    for idx, p in enumerate(panels):
        pid = str(p.get("panel_id") or p.get("id") or f"panel_{idx + 1}")
        panel_by_id[pid] = p

    # Track cross-group LUT parity: key = (comparison_set, channel_name_lower)
    channel_lut_records: Dict[Tuple[str, str], List[Dict[str, Any]]] = {}
    scale_checks = 0
    inset_checks = 0
    rg_warnings = 0

    for idx, p in enumerate(panels):
        pid = str(p.get("panel_id") or p.get("id") or f"panel_{idx + 1}")
        group = str(p.get("group") or p.get("condition") or "default")
        comp_set = str(p.get("comparison_set") or spec.get("comparison_set") or "default")

        # 1. Isotropic scaling check
        sx = _as_float(p.get("scale_x"))
        sy = _as_float(p.get("scale_y"))
        scale_factor = _as_float(p.get("scale_factor"))
        if sx is not None and sy is not None:
            if sx <= 0 or sy <= 0:
                errors.append({
                    "code": "invalid_scale_factor",
                    "panel_id": pid,
                    "message": f"Non-positive scale_x={sx} or scale_y={sy}.",
                })
            elif abs(sx - sy) / max(sx, sy) > 1e-4:
                errors.append({
                    "code": "anisotropic_scaling",
                    "panel_id": pid,
                    "message": f"Non-uniform aspect-ratio distortion: scale_x={sx} != scale_y={sy}.",
                })
            if scale_factor is None:
                scale_factor = sx
        if scale_factor is None:
            scale_factor = 1.0
        elif scale_factor <= 0:
            errors.append({
                "code": "invalid_scale_factor",
                "panel_id": pid,
                "message": f"scale_factor must be > 0, got {scale_factor}.",
            })
            scale_factor = 1.0

        # 2. Scale-bar calibration check
        sb = p.get("scale_bar") if isinstance(p.get("scale_bar"), dict) else {}
        um_per_px = _as_float(p.get("um_per_px") if p.get("um_per_px") is not None else sb.get("um_per_px"))
        bar_um = _as_float(sb.get("bar_um") if sb.get("bar_um") is not None else p.get("bar_um"))
        bar_px = _as_float(sb.get("bar_px") if sb.get("bar_px") is not None else p.get("bar_px"))

        if sb or bar_um is not None or bar_px is not None or um_per_px is not None:
            scale_checks += 1
            if um_per_px is None or um_per_px <= 0:
                errors.append({
                    "code": "missing_or_invalid_um_per_px",
                    "panel_id": pid,
                    "message": f"Physical pixel size um_per_px must be > 0, got {um_per_px}.",
                })
            elif bar_um is not None and bar_px is not None:
                if bar_um <= 0 or bar_px <= 0:
                    errors.append({
                        "code": "invalid_scale_bar_dimension",
                        "panel_id": pid,
                        "message": f"bar_um ({bar_um}) and bar_px ({bar_px}) must be > 0.",
                    })
                else:
                    expected_px = (bar_um / um_per_px) * scale_factor
                    tol = max(0.5, 0.01 * expected_px)
                    if abs(bar_px - expected_px) > tol:
                        errors.append({
                            "code": "scale_bar_math_mismatch",
                            "panel_id": pid,
                            "message": (
                                f"Scale bar length mismatch: declared bar_px={bar_px:.3f}, "
                                f"expected (bar_um={bar_um} / um_per_px={um_per_px}) * scale_factor={scale_factor} "
                                f"= {expected_px:.3f} px (tol={tol:.3f} px)."
                            ),
                            "expected_bar_px": round(expected_px, 4),
                            "declared_bar_px": bar_px,
                        })
                    rendered_w = _as_float(p.get("rendered_width_px")) or (
                        (_as_float(p.get("width_px")) or 0.0) * scale_factor
                    )
                    if rendered_w and rendered_w > 0:
                        frac = bar_px / rendered_w
                        if frac < 0.04 or frac > 0.45:
                            warnings.append({
                                "code": "scale_bar_proportion_warning",
                                "panel_id": pid,
                                "message": f"Scale bar spans {frac * 100:.1f}% of panel width (recommended 10-25%).",
                            })

        # 3. Inset zoom & ROI bounds check
        parent_id = p.get("parent_panel_id")
        roi = p.get("roi") or p.get("inset_roi")
        if parent_id is not None:
            inset_checks += 1
            parent = panel_by_id.get(str(parent_id))
            if parent is None:
                errors.append({
                    "code": "missing_parent_panel",
                    "panel_id": pid,
                    "message": f"Inset references unknown parent_panel_id '{parent_id}'.",
                })
            else:
                pw = _as_float(parent.get("width_px"))
                ph = _as_float(parent.get("height_px"))
                p_um = _as_float(parent.get("um_per_px"))
                zoom = _as_float(p.get("zoom_factor") or p.get("inset_zoom_factor"))
                if isinstance(roi, (list, tuple)) and len(roi) == 4:
                    rx, ry, rw, rh = [_as_float(v) for v in roi]
                    if None in (rx, ry, rw, rh) or rw <= 0 or rh <= 0 or rx < 0 or ry < 0:
                        errors.append({
                            "code": "invalid_inset_roi",
                            "panel_id": pid,
                            "message": f"Invalid inset ROI coordinates: {roi}.",
                        })
                    elif pw is not None and ph is not None:
                        if rx + rw > pw + 1e-6 or ry + rh > ph + 1e-6:
                            errors.append({
                                "code": "inset_roi_out_of_bounds",
                                "panel_id": pid,
                                "message": f"Inset ROI {roi} exceeds parent bounds ({pw}x{ph}).",
                            })
                    if zoom is None and rw and rw > 0:
                        inset_w = _as_float(p.get("rendered_width_px") or p.get("width_px"))
                        if inset_w and inset_w > 0:
                            zoom = inset_w / rw
                elif isinstance(roi, dict):
                    rx = _as_float(roi.get("x"))
                    ry = _as_float(roi.get("y"))
                    rw = _as_float(roi.get("w") or roi.get("width"))
                    rh = _as_float(roi.get("h") or roi.get("height"))
                    if None in (rx, ry, rw, rh) or rw <= 0 or rh <= 0 or rx < 0 or ry < 0:
                        errors.append({
                            "code": "invalid_inset_roi",
                            "panel_id": pid,
                            "message": f"Invalid inset ROI dict: {roi}.",
                        })
                    elif pw is not None and ph is not None:
                        if rx + rw > pw + 1e-6 or ry + rh > ph + 1e-6:
                            errors.append({
                                "code": "inset_roi_out_of_bounds",
                                "panel_id": pid,
                                "message": f"Inset ROI ({rx},{ry},{rw},{rh}) exceeds parent bounds ({pw}x{ph}).",
                            })
                if p_um is not None and zoom is not None and zoom > 0 and um_per_px is not None:
                    expected_inset_um = p_um / zoom
                    if abs(um_per_px - expected_inset_um) > max(1e-6, 0.01 * expected_inset_um):
                        errors.append({
                            "code": "inset_scale_mismatch",
                            "panel_id": pid,
                            "message": (
                                f"Inset um_per_px={um_per_px} does not match parent_um_per_px/zoom_factor "
                                f"({p_um}/{zoom} = {expected_inset_um:.6f})."
                            ),
                        })

        # 4. Channel contrast / LUT / colorblind inspection
        channels = p.get("channels")
        if isinstance(channels, list) and channels:
            ch_list = [c for c in channels if isinstance(c, dict)]
        elif p.get("channel"):
            ch_list = [{
                "name": p.get("channel"),
                "lut": p.get("lut"),
                "display_min": p.get("display_min"),
                "display_max": p.get("display_max"),
                "gamma": p.get("gamma", 1.0),
                "nonlinear_disclosed": p.get("nonlinear_disclosed", False),
                "local_adjustment": p.get("local_adjustment", False),
                "selective_edit": p.get("selective_edit", False),
            }]
        else:
            ch_list = []

        color_families: List[str] = []
        for ch in ch_list:
            cname = str(ch.get("name") or ch.get("marker") or ch.get("channel") or "unnamed")
            dmin = _as_float(ch.get("display_min"))
            dmax = _as_float(ch.get("display_max"))
            gamma = _as_float(ch.get("gamma"))
            if gamma is None:
                gamma = 1.0
            disclosed = bool(ch.get("nonlinear_disclosed", False))
            if ch.get("local_adjustment") or ch.get("selective_edit"):
                errors.append({
                    "code": "selective_local_edit",
                    "panel_id": pid,
                    "channel": cname,
                    "message": f"Selective/local intensity manipulation detected in {pid}/{cname}.",
                })
            if dmin is not None and dmax is not None and dmin >= dmax:
                errors.append({
                    "code": "invalid_display_range",
                    "panel_id": pid,
                    "channel": cname,
                    "message": f"display_min ({dmin}) must be strictly less than display_max ({dmax}).",
                })
            if abs(gamma - 1.0) > 1e-6:
                if disclosed:
                    warnings.append({
                        "code": "disclosed_nonlinear_gamma",
                        "panel_id": pid,
                        "channel": cname,
                        "message": f"Non-linear gamma={gamma} in {pid}/{cname} (disclosed).",
                    })
                else:
                    errors.append({
                        "code": "undisclosed_nonlinear_gamma",
                        "panel_id": pid,
                        "channel": cname,
                        "message": f"Undisclosed non-linear gamma={gamma} in {pid}/{cname}; fluorescence panels require linear gamma=1.0.",
                    })
            lut = str(ch.get("lut") or ch.get("color") or "")
            if lut:
                color_families.append(_classify_color_family(lut))
            if dmin is not None or dmax is not None:
                key = (comp_set, cname.strip().lower())
                channel_lut_records.setdefault(key, []).append({
                    "panel_id": pid,
                    "group": group,
                    "display_min": dmin,
                    "display_max": dmax,
                    "gamma": gamma,
                    "lut": lut.lower() if lut else "",
                })

        # Red-green colorblind check on multi-channel / merge panels
        if len(ch_list) >= 2 and "red" in color_families and "green" in color_families:
            rg_warnings += 1
            entry = {
                "code": "red_green_colorblind_risk",
                "panel_id": pid,
                "message": (
                    f"Panel '{pid}' combines Red and Green channels, which is not colorblind-safe; "
                    "prefer Magenta (#FF00FF) + Green (#00E676) or Cyan (#00FFFF) + Magenta (#FF00FF)."
                ),
            }
            if forbid_rg:
                errors.append(entry)
            else:
                warnings.append(entry)

    # 5. Cross-group LUT parity check
    parity_groups_checked = 0
    for (comp_set, cname), recs in channel_lut_records.items():
        if len(recs) < 2:
            continue
        parity_groups_checked += 1
        ref = recs[0]
        for other in recs[1:]:
            if (
                other["display_min"] != ref["display_min"]
                or other["display_max"] != ref["display_max"]
                or abs((other["gamma"] or 1.0) - (ref["gamma"] or 1.0)) > 1e-6
            ):
                errors.append({
                    "code": "lut_parity_mismatch",
                    "comparison_set": comp_set,
                    "channel": cname,
                    "message": (
                        f"Cross-group contrast/LUT parity violation for channel '{cname}' "
                        f"({ref['panel_id']}/{ref['group']}: [{ref['display_min']}, {ref['display_max']}], gamma={ref['gamma']} "
                        f"vs {other['panel_id']}/{other['group']}: [{other['display_min']}, {other['display_max']}], gamma={other['gamma']})."
                    ),
                })

    metrics = {
        "panel_count": len(panels),
        "scale_bar_checks": scale_checks,
        "inset_checks": inset_checks,
        "parity_channels_checked": parity_groups_checked,
        "red_green_warnings": rg_warnings,
    }
    return _make_report("verify-calibration", errors, warnings, metrics)


# --- Pure-stdlib PNG & SVG inspection helpers ---

def _paeth_predictor(a: int, b: int, c: int) -> int:
    p = a + b - c
    pa = abs(p - a)
    pb = abs(p - b)
    pc = abs(p - c)
    if pa <= pb and pa <= pc:
        return a
    if pb <= pc:
        return b
    return c


def _inspect_png(png_path: Path) -> Tuple[List[Dict[str, Any]], List[Dict[str, Any]], Dict[str, Any]]:
    errors: List[Dict[str, Any]] = []
    warnings: List[Dict[str, Any]] = []
    metrics: Dict[str, Any] = {"png_path": str(png_path)}

    if not png_path.is_file():
        errors.append({"code": "missing_png", "message": f"PNG file not found: {png_path}"})
        return errors, warnings, metrics

    data = png_path.read_bytes()
    if len(data) < 24 or data[:8] != b"\x89PNG\r\n\x1a\n":
        errors.append({"code": "invalid_png_signature", "message": f"Not a valid PNG file: {png_path}"})
        return errors, warnings, metrics

    pos = 8
    width = height = bit_depth = color_type = 0
    dpi_x: Optional[float] = None
    dpi_y: Optional[float] = None
    idat_chunks: List[bytes] = []

    while pos + 8 <= len(data):
        length = struct.unpack(">I", data[pos:pos + 4])[0]
        ctype = data[pos + 4:pos + 8]
        cdata = data[pos + 8:pos + 8 + length]
        pos += 12 + length
        if ctype == b"IHDR" and len(cdata) >= 13:
            width, height, bit_depth, color_type = struct.unpack(">IIBB", cdata[:10])
        elif ctype == b"pHYs" and len(cdata) == 9:
            ppu_x, ppu_y, unit = struct.unpack(">IIB", cdata)
            if unit == 1:
                dpi_x = ppu_x * 0.0254
                dpi_y = ppu_y * 0.0254
        elif ctype == b"IDAT":
            idat_chunks.append(cdata)
        elif ctype == b"IEND":
            break

    metrics.update({
        "width_px": width,
        "height_px": height,
        "bit_depth": bit_depth,
        "color_type": color_type,
        "dpi_x": round(dpi_x, 2) if dpi_x is not None else None,
        "dpi_y": round(dpi_y, 2) if dpi_y is not None else None,
    })

    if width <= 0 or height <= 0:
        errors.append({"code": "invalid_png_dimensions", "message": f"Invalid PNG dimensions: {width}x{height}"})
        return errors, warnings, metrics

    if dpi_x is None or dpi_y is None or dpi_x < 299.5 or dpi_y < 299.5:
        errors.append({
            "code": "low_or_missing_dpi",
            "message": f"PNG DPI must be >= 300 (found dpi_x={metrics['dpi_x']}, dpi_y={metrics['dpi_y']}).",
        })

    # Decode pixel statistics for standard 8-bit non-interlaced PNGs (color types 0, 2, 6)
    channels_map = {0: 1, 2: 3, 4: 2, 6: 4}
    if bit_depth == 8 and color_type in channels_map and idat_chunks:
        try:
            raw = zlib.decompress(b"".join(idat_chunks))
            bpp = channels_map[color_type]
            stride = width * bpp
            expected_len = height * (1 + stride)
            if len(raw) >= expected_len:
                prev = bytearray(stride)
                min_v = 255
                max_v = 0
                sat_count = 0
                total_samples = 0
                # Sample every row (or stride rows for very large images to stay fast)
                row_step = 1 if height <= 600 else max(1, height // 400)
                idx = 0
                for y in range(height):
                    ftype = raw[idx]
                    idx += 1
                    row = bytearray(raw[idx:idx + stride])
                    idx += stride
                    if ftype == 1:
                        for i in range(bpp, stride):
                            row[i] = (row[i] + row[i - bpp]) & 0xFF
                    elif ftype == 2:
                        for i in range(stride):
                            row[i] = (row[i] + prev[i]) & 0xFF
                    elif ftype == 3:
                        for i in range(stride):
                            left = row[i - bpp] if i >= bpp else 0
                            row[i] = (row[i] + ((left + prev[i]) >> 1)) & 0xFF
                    elif ftype == 4:
                        for i in range(stride):
                            left = row[i - bpp] if i >= bpp else 0
                            up = prev[i]
                            up_left = prev[i - bpp] if i >= bpp else 0
                            row[i] = (row[i] + _paeth_predictor(left, up, up_left)) & 0xFF
                    prev = row
                    if y % row_step == 0:
                        rgb_channels = 3 if bpp >= 3 else 1
                        for x in range(0, stride, bpp):
                            for c in range(rgb_channels):
                                v = row[x + c]
                                if v < min_v:
                                    min_v = v
                                if v > max_v:
                                    max_v = v
                                if v == 255:
                                    sat_count += 1
                                total_samples += 1
                sat_frac = (sat_count / total_samples) if total_samples else 0.0
                metrics["pixel_min"] = min_v
                metrics["pixel_max"] = max_v
                metrics["saturation_fraction"] = round(sat_frac, 4)
                if max_v == min_v:
                    errors.append({
                        "code": "blank_image",
                        "message": f"PNG image is completely uniform/blank (all sampled pixels == {min_v}).",
                    })
                elif sat_frac > 0.98:
                    errors.append({
                        "code": "severe_saturation_clipping",
                        "message": f"PNG image has {sat_frac * 100:.1f}% saturated (255) pixel channels.",
                    })
        except zlib.error as exc:
            errors.append({"code": "corrupt_png_idat", "message": f"Failed to decompress PNG IDAT: {exc}"})

    return errors, warnings, metrics


def _parse_font_size_pt(elem: ET.Element) -> Optional[float]:
    raw = elem.attrib.get("font-size")
    if not raw:
        style = elem.attrib.get("style", "")
        m = re.search(r"font-size\s*:\s*([^;]+)", style)
        if m:
            raw = m.group(1).strip()
    if not raw:
        return None
    m = re.match(r"^\s*([0-9]+(?:\.[0-9]+)?)\s*(pt|px|em|rem)?\s*$", raw, re.IGNORECASE)
    if not m:
        return None
    val = float(m.group(1))
    unit = (m.group(2) or "px").lower()
    if unit == "pt":
        return val
    if unit == "px":
        return val * 0.75  # 1 pt = 4/3 px at 96 dpi SVG user units
    if unit in ("em", "rem"):
        return val * 12.0
    return val


def _inspect_svg(svg_path: Path, spec: Optional[Dict[str, Any]] = None) -> Tuple[List[Dict[str, Any]], List[Dict[str, Any]], Dict[str, Any]]:
    errors: List[Dict[str, Any]] = []
    warnings: List[Dict[str, Any]] = []
    metrics: Dict[str, Any] = {"svg_path": str(svg_path)}

    if not svg_path.is_file():
        errors.append({"code": "missing_svg", "message": f"SVG file not found: {svg_path}"})
        return errors, warnings, metrics

    try:
        tree = ET.parse(str(svg_path))
        root = tree.getroot()
    except ET.ParseError as exc:
        errors.append({"code": "invalid_svg_xml", "message": f"SVG XML parse error: {exc}"})
        return errors, warnings, metrics

    tag_local = root.tag.split("}")[-1].lower()
    if tag_local != "svg":
        errors.append({"code": "invalid_svg_root", "message": f"Expected <svg> root, got <{tag_local}>."})
        return errors, warnings, metrics

    vb = root.attrib.get("viewBox")
    if not vb:
        errors.append({"code": "missing_svg_viewbox", "message": "SVG root is missing explicit viewBox attribute."})
    else:
        parts = re.split(r"[\s,]+", vb.strip())
        if len(parts) != 4 or any(_as_float(p) is None for p in parts):
            errors.append({"code": "invalid_svg_viewbox", "message": f"Invalid SVG viewBox: '{vb}'."})
        else:
            vb_w = float(parts[2])
            vb_h = float(parts[3])
            metrics["viewBox"] = [float(p) for p in parts]
            if vb_w <= 0 or vb_h <= 0:
                errors.append({"code": "nonpositive_svg_viewbox", "message": f"SVG viewBox dimensions must be > 0: {vb}"})

    text_boxes: List[Tuple[str, float, float, float, float]] = []
    all_texts: List[str] = []
    min_font_pt: Optional[float] = None
    scale_bar_rects = 0

    for elem in root.iter():
        local = elem.tag.split("}")[-1].lower()
        role = (elem.attrib.get("data-role") or "").lower()
        eid = (elem.attrib.get("id") or "").lower()
        if local in ("rect", "line") and ("scale-bar" in role or "scale_bar" in role or "scalebar" in eid or "scale-bar" in eid):
            scale_bar_rects += 1
        if local == "text":
            txt = "".join(elem.itertext()).strip()
            if not txt:
                continue
            all_texts.append(txt)
            fpt = _parse_font_size_pt(elem)
            if fpt is not None:
                if min_font_pt is None or fpt < min_font_pt:
                    min_font_pt = fpt
                if fpt < 7.5:
                    errors.append({
                        "code": "svg_font_too_small",
                        "message": f"SVG <text> '{txt}' has font size {fpt:.1f} pt (< 7.5 pt hard floor).",
                    })
                elif fpt < 9.5:
                    warnings.append({
                        "code": "svg_font_below_10pt",
                        "message": f"SVG <text> '{txt}' has font size {fpt:.1f} pt (recommended >= 10 pt).",
                    })
            x = _as_float(elem.attrib.get("x"))
            y = _as_float(elem.attrib.get("y"))
            if x is not None and y is not None:
                fpx = (fpt / 0.75) if fpt is not None else 13.33
                est_w = max(fpx * 0.55 * len(txt), fpx * 0.6)
                est_h = fpx * 0.95
                anchor = (elem.attrib.get("text-anchor") or "start").lower()
                if anchor == "middle":
                    x0, x1 = x - est_w / 2.0, x + est_w / 2.0
                elif anchor == "end":
                    x0, x1 = x - est_w, x
                else:
                    x0, x1 = x, x + est_w
                y0, y1 = y - est_h, y
                text_boxes.append((txt, x0, y0, x1, y1))

    metrics["text_count"] = len(all_texts)
    metrics["min_font_pt"] = round(min_font_pt, 2) if min_font_pt is not None else None
    metrics["scale_bar_vector_count"] = scale_bar_rects

    if not all_texts:
        errors.append({
            "code": "no_editable_svg_text",
            "message": "SVG contains zero editable <text> nodes (text may have been rasterized or converted to paths).",
        })

    # Pairwise text overlap check
    overlaps = 0
    for i in range(len(text_boxes)):
        t1, ax0, ay0, ax1, ay1 = text_boxes[i]
        for j in range(i + 1, len(text_boxes)):
            t2, bx0, by0, bx1, by1 = text_boxes[j]
            ix = max(0.0, min(ax1, bx1) - max(ax0, bx0))
            iy = max(0.0, min(ay1, by1) - max(ay0, by0))
            if ix > 2.0 and iy > 2.0:
                area_i = ix * iy
                area_min = min((ax1 - ax0) * (ay1 - ay0), (bx1 - bx0) * (by1 - by0))
                if area_min > 0 and (area_i / area_min) > 0.25:
                    overlaps += 1
                    warnings.append({
                        "code": "svg_text_overlap",
                        "message": f"Potential SVG text overlap between '{t1}' and '{t2}'.",
                    })
    metrics["text_overlaps"] = overlaps

    # Optional spec label completeness check
    if spec:
        joined = " ".join(all_texts).lower()
        expected_labels: List[str] = []
        for p in _normalize_panels(spec):
            lbl = p.get("label") or p.get("panel_label")
            if isinstance(lbl, str) and lbl.strip():
                expected_labels.append(lbl.strip())
        missing = [lbl for lbl in expected_labels if lbl.lower() not in joined]
        if missing:
            warnings.append({
                "code": "missing_svg_panel_labels",
                "message": f"Declared panel labels not found in SVG <text>: {missing}",
            })

    return errors, warnings, metrics


def verify_figure(spec: Optional[Dict[str, Any]], svg_path: Optional[str], png_path: Optional[str]) -> Dict[str, Any]:
    errors: List[Dict[str, Any]] = []
    warnings: List[Dict[str, Any]] = []
    metrics: Dict[str, Any] = {}

    if not svg_path and not png_path:
        errors.append({"code": "no_figure_inputs", "message": "Provide at least one of --svg or --png."})
        return _make_report("verify-figure", errors, warnings, metrics)

    if png_path:
        e, w, m = _inspect_png(Path(png_path))
        errors.extend(e)
        warnings.extend(w)
        metrics["png"] = m

    if svg_path:
        e, w, m = _inspect_svg(Path(svg_path), spec=spec)
        errors.extend(e)
        warnings.extend(w)
        metrics["svg"] = m

    return _make_report("verify-figure", errors, warnings, metrics)


def _sha256_file(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as f:
        for chunk in iter(lambda: f.read(65536), b""):
            h.update(chunk)
    return h.hexdigest()


def _resolve_path(raw: str, base_dir: Path) -> Path:
    """Resolve a declared artifact path against base_dir. Harbor-style absolute prefixes
    (/app/output/..., /app/work/...) are mapped onto base_dir so the audit runs locally too."""
    text = str(raw).strip()
    for prefix in ("/app/output/", "/app/work/", "./output/", "output/"):
        if text.startswith(prefix):
            return (base_dir / text[len(prefix):]).resolve()
    if text in ("/app/output", "/app/work", "output"):
        return base_dir.resolve()
    p = Path(text)
    if p.is_absolute() and not text.startswith("/app/"):
        return p.resolve()
    if p.is_absolute():
        return p.resolve()
    return (base_dir / p).resolve()


def _extract_path_candidates(obj: Any) -> List[Tuple[str, Optional[str]]]:
    """Extract (path_str, optional_sha256) from strings, lists, or dicts."""
    found: List[Tuple[str, Optional[str]]] = []
    if isinstance(obj, str):
        if obj.strip():
            found.append((obj.strip(), None))
    elif isinstance(obj, list):
        for item in obj:
            found.extend(_extract_path_candidates(item))
    elif isinstance(obj, dict):
        path_val = obj.get("path") or obj.get("file") or obj.get("uri")
        sha_val = obj.get("sha256")
        if isinstance(path_val, str) and path_val.strip():
            found.append((path_val.strip(), str(sha_val).strip().lower() if isinstance(sha_val, str) and sha_val.strip() else None))
        else:
            for v in obj.values():
                if isinstance(v, (str, dict, list)):
                    found.extend(_extract_path_candidates(v))
    return found


def verify_result(
    result_path: Path,
    base_dir: Optional[Path] = None,
    contract_path: Optional[Path] = None,
    check_inputs: bool = False,
) -> Dict[str, Any]:
    errors: List[Dict[str, Any]] = []
    warnings: List[Dict[str, Any]] = []
    metrics: Dict[str, Any] = {"result_path": str(result_path)}

    if not result_path.is_file():
        errors.append({"code": "missing_result_json", "message": f"Result file not found: {result_path}"})
        return _make_report("verify-result", errors, warnings, metrics)

    try:
        result = json.loads(_read_text_any(result_path))
    except (json.JSONDecodeError, OSError) as exc:
        errors.append({"code": "invalid_result_json", "message": f"Failed to parse result.json: {exc}"})
        return _make_report("verify-result", errors, warnings, metrics)

    if not isinstance(result, dict):
        errors.append({"code": "result_not_object", "message": "result.json root must be a JSON object."})
        return _make_report("verify-result", errors, warnings, metrics)

    resolved_base = base_dir if base_dir is not None else result_path.parent
    metrics["base_dir"] = str(resolved_base)

    # Check case_id if present or contract requires it
    case_id = result.get("case_id")
    if case_id is not None and (not isinstance(case_id, str) or not case_id.strip()):
        errors.append({"code": "invalid_case_id", "message": "case_id must be a non-empty string."})

    # Optional native output_contract validation
    if contract_path is not None and contract_path.is_file():
        try:
            case_doc = json.loads(_read_text_any(contract_path))
            oc = case_doc.get("output_contract") if isinstance(case_doc, dict) else None
            if isinstance(oc, dict):
                req_fields = oc.get("required_fields") or oc.get("required_keys") or []
                if isinstance(req_fields, list):
                    for key in req_fields:
                        if key not in result or result[key] in (None, "", []):
                            errors.append({
                                "code": "missing_contract_field",
                                "field": key,
                                "message": f"Native output_contract required field '{key}' is missing or empty.",
                            })
        except (json.JSONDecodeError, OSError) as exc:
            warnings.append({"code": "unreadable_contract", "message": f"Could not parse contract file: {exc}"})

    # Validate sources[] (accept plain strings OR objects, /input/... & /app/... paths, optional sha256)
    sources = result.get("sources")
    source_count = 0
    sha_checked = 0
    if sources is not None:
        if not isinstance(sources, list):
            errors.append({"code": "invalid_sources_type", "message": "'sources' must be a list of strings or objects."})
        else:
            for item in sources:
                source_count += 1
                if isinstance(item, str):
                    pstr, sha = item.strip(), None
                elif isinstance(item, dict):
                    pstr = str(item.get("path") or item.get("file") or item.get("source") or item.get("id") or "").strip()
                    sha = str(item.get("sha256")).strip().lower() if isinstance(item.get("sha256"), str) and item.get("sha256").strip() else None
                else:
                    errors.append({"code": "invalid_source_entry", "message": f"Unsupported source entry type: {type(item).__name__}"})
                    continue
                if pstr:
                    rp = _resolve_path(pstr, resolved_base)
                    if rp.is_file():
                        if sha:
                            actual = _sha256_file(rp)
                            sha_checked += 1
                            if actual != sha:
                                errors.append({
                                    "code": "sha256_mismatch",
                                    "path": pstr,
                                    "message": f"SHA-256 mismatch for '{pstr}': declared {sha}, actual {actual}.",
                                })
                    elif check_inputs and not pstr.startswith(("http://", "https://")):
                        errors.append({"code": "missing_source_file", "path": pstr, "message": f"Source file not found: {pstr}"})
                    elif not pstr.startswith(("http://", "https://", "/input/")):
                        warnings.append({"code": "unverified_source_path", "path": pstr, "message": f"Source path not present locally: {pstr}"})

    # Validate output artifact files (artifacts / outputs / files)
    artifact_count = 0
    for key in ("artifacts", "outputs", "files", "figures"):
        val = result.get(key)
        if val is None:
            continue
        for pstr, sha in _extract_path_candidates(val):
            # Ignore non-path labels if clearly not a filename/path
            if "/" not in pstr and "." not in pstr:
                continue
            artifact_count += 1
            rp = _resolve_path(pstr, resolved_base)
            if not rp.is_file():
                errors.append({
                    "code": "missing_output_artifact",
                    "path": pstr,
                    "message": f"Declared output artifact does not exist: {pstr} (resolved: {rp}).",
                })
            elif sha:
                actual = _sha256_file(rp)
                sha_checked += 1
                if actual != sha:
                    errors.append({
                        "code": "sha256_mismatch",
                        "path": pstr,
                        "message": f"SHA-256 mismatch for artifact '{pstr}': declared {sha}, actual {actual}.",
                    })

    # Validate uncertainties[] (accept plain strings OR objects) and Honesty Gate
    uncertainties = result.get("uncertainties")
    blocking_uncertainties = 0
    if uncertainties is not None:
        if not isinstance(uncertainties, list):
            errors.append({"code": "invalid_uncertainties_type", "message": "'uncertainties' must be a list of strings or objects."})
        else:
            for u in uncertainties:
                if isinstance(u, dict):
                    if u.get("blocking") is True or str(u.get("severity", "")).lower() == "blocking":
                        blocking_uncertainties += 1
                elif not isinstance(u, str):
                    errors.append({"code": "invalid_uncertainty_entry", "message": f"Unsupported uncertainty entry type: {type(u).__name__}"})

    status_val = str(result.get("status") or "").strip().lower()
    if status_val == "completed" and blocking_uncertainties > 0:
        errors.append({
            "code": "dishonest_completed_status",
            "message": f"result.json declares status='completed' despite {blocking_uncertainties} unresolved blocking uncertainty item(s).",
        })

    metrics.update({
        "status_declared": status_val or None,
        "source_count": source_count,
        "artifact_count": artifact_count,
        "sha256_checked": sha_checked,
        "blocking_uncertainties": blocking_uncertainties,
    })
    return _make_report("verify-result", errors, warnings, metrics)


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="microscopy_audit.py",
        description="Deterministic 3-gate Fluorescence Microscopy Panel & Scale-Bar Audit CLI (S03).",
    )
    sub = parser.add_subparsers(dest="command", required=True)

    p1 = sub.add_parser("verify-calibration", help="Verify scale-bar math, isotropic scaling, inset ROI, LUT parity, and colorblind safety.")
    p1.add_argument("--spec", "--calibration", dest="spec", required=True, help="Path to panel_spec.json")
    p1.add_argument("-o", "--output", dest="output", default=None, help="Optional output JSON report path")
    p1.add_argument("--strict", action="store_true", help="Exit 1 when errors are present (default: non-blocking exit 0)")

    p2 = sub.add_parser("verify-figure", help="Verify lossless >=300 DPI PNG and editable SVG layout.")
    p2.add_argument("--spec", dest="spec", default=None, help="Optional panel_spec.json for label cross-checks")
    p2.add_argument("--svg", dest="svg", default=None, help="Path to editable figure SVG")
    p2.add_argument("--png", dest="png", default=None, help="Path to >=300 DPI PNG")
    p2.add_argument("-o", "--output", dest="output", default=None, help="Optional output JSON report path")
    p2.add_argument("--strict", action="store_true", help="Exit 1 when errors are present (default: non-blocking exit 0)")

    p3 = sub.add_parser("verify-result", help="Verify contract-friendly result.json, artifacts, optional sha256, and honesty gate.")
    p3.add_argument("--result", dest="result", required=True, help="Path to result.json")
    p3.add_argument("--base-dir", dest="base_dir", default=None, help="Base directory for relative output artifact paths")
    p3.add_argument("--contract", dest="contract", default=None, help="Optional case.json containing native output_contract")
    p3.add_argument("--check-inputs", action="store_true", help="Require /input/... source files to exist locally on disk")
    p3.add_argument("-o", "--output", dest="output", default=None, help="Optional output JSON report path")
    p3.add_argument("--strict", action="store_true", help="Exit 1 when errors are present (default: non-blocking exit 0)")

    return parser


def main(argv: Optional[Sequence[str]] = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)

    if args.command == "verify-calibration":
        spec_path = Path(args.spec)
        if not spec_path.is_file():
            report = _make_report(
                "verify-calibration",
                [{"code": "missing_spec", "message": f"Spec file not found: {spec_path}"}],
                [],
                {},
            )
            return _emit_report(report, args.output, args.strict)
        try:
            spec = json.loads(_read_text_any(spec_path))
        except (json.JSONDecodeError, OSError) as exc:
            report = _make_report(
                "verify-calibration",
                [{"code": "invalid_spec_json", "message": f"Failed to parse spec JSON: {exc}"}],
                [],
                {},
            )
            return _emit_report(report, args.output, args.strict)
        report = verify_calibration(spec)
        return _emit_report(report, args.output, args.strict)

    if args.command == "verify-figure":
        spec = None
        if args.spec:
            sp = Path(args.spec)
            if sp.is_file():
                try:
                    spec = json.loads(_read_text_any(sp))
                except (json.JSONDecodeError, OSError):
                    spec = None
        report = verify_figure(spec=spec, svg_path=args.svg, png_path=args.png)
        return _emit_report(report, args.output, args.strict)

    if args.command == "verify-result":
        base = Path(args.base_dir) if args.base_dir else None
        contract = Path(args.contract) if args.contract else None
        report = verify_result(
            result_path=Path(args.result),
            base_dir=base,
            contract_path=contract,
            check_inputs=bool(args.check_inputs),
        )
        return _emit_report(report, args.output, args.strict)

    return 0




# --- real-scenario robustness (added 2026-12-09): encoding fallback for input text -------------
# UTF-8 is tried first, so every input that decoded before decodes to the identical string.
# Only when UTF-8 fails do we fall back to the encodings common in Chinese research files.
def _read_text_any(path, encoding="utf-8"):
    import io as _io
    raw = _io.open(path, "rb").read()
    try:
        return raw.decode("utf-8")
    except UnicodeDecodeError:
        pass
    for enc in ("gb18030", "cp1252", "latin-1"):
        try:
            return raw.decode(enc)
        except UnicodeDecodeError:
            continue
    return raw.decode("utf-8", errors="replace")


def _open_any(path, encoding="utf-8"):
    import io as _io
    return _io.StringIO(_read_text_any(path))
# --- end encoding fallback -------------------------------------------------------------------

if __name__ == "__main__":
    sys.exit(main())
