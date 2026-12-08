#!/usr/bin/env python3
"""Pure Python 3.9+ stdlib deterministic audit CLI for Scientific Curve Digitization & Editable Redraw (S05).

Non-blocking by default: exits 0 with structured JSON containing errors, warnings, and metrics.
Pass --strict to exit 1 when errors are present (intended for CI / unit tests).
"""

from __future__ import annotations

import argparse
import csv
import hashlib
import json
import math
import re
import struct
import sys
import xml.etree.ElementTree as ET
import zlib
from pathlib import Path
from typing import Any, Dict, List, Optional, Sequence, Tuple


def _is_finite(val: Any) -> bool:
    if val is None:
        return False
    if isinstance(val, str) and val.strip() == "":
        return False
    try:
        return math.isfinite(float(val))
    except (TypeError, ValueError):
        return False


def _sha256_file(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as fh:
        for chunk in iter(lambda: fh.read(65536), b""):
            h.update(chunk)
    return h.hexdigest()


def _emit_report(report: Dict[str, Any], out_path: Optional[str], strict: bool) -> int:
    text = json.dumps(report, indent=2, ensure_ascii=False) + "\n"
    if out_path:
        p = Path(out_path)
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text(text, encoding="utf-8")
    sys.stdout.write(text)
    if strict and report.get("errors"):
        return 1
    return 0


def _check_axis_calibration(
    axis_obj: Dict[str, Any],
    panel_id: str,
    axis_name: str,
    max_residual_px: float,
    errors: List[Dict[str, Any]],
    warnings: List[Dict[str, Any]],
) -> Dict[str, Any]:
    scale = str(axis_obj.get("scale", "linear")).strip().lower()
    if scale not in ("linear", "log10"):
        errors.append(
            {
                "code": "invalid_axis_scale",
                "panel_id": panel_id,
                "axis": axis_name,
                "message": f"Unsupported scale '{scale}'; expected 'linear' or 'log10'.",
            }
        )
        return {"scale": scale, "valid": False}

    ticks = axis_obj.get("ticks")
    if not isinstance(ticks, list) or len(ticks) < 2:
        errors.append(
            {
                "code": "insufficient_ticks",
                "panel_id": panel_id,
                "axis": axis_name,
                "message": f"Axis '{axis_name}' in panel '{panel_id}' needs >= 2 tick anchors.",
            }
        )
        return {"scale": scale, "valid": False}

    pxs: List[float] = []
    vals: List[float] = []
    for idx, t in enumerate(ticks):
        if not isinstance(t, dict) or not _is_finite(t.get("px")) or not _is_finite(t.get("value")):
            errors.append(
                {
                    "code": "non_finite_tick",
                    "panel_id": panel_id,
                    "axis": axis_name,
                    "message": f"Tick #{idx} has non-finite px or value.",
                }
            )
            return {"scale": scale, "valid": False}
        px = float(t["px"])
        val = float(t["value"])
        if scale == "log10" and val <= 0.0:
            errors.append(
                {
                    "code": "non_positive_log_tick",
                    "panel_id": panel_id,
                    "axis": axis_name,
                    "message": f"Log10 axis tick #{idx} has non-positive value {val}.",
                }
            )
            return {"scale": scale, "valid": False}
        pxs.append(px)
        vals.append(val)

    # Check declared bounds for log10
    if scale == "log10":
        for bk in ("val_min", "val_max"):
            if bk in axis_obj and _is_finite(axis_obj[bk]) and float(axis_obj[bk]) <= 0.0:
                errors.append(
                    {
                        "code": "non_positive_log_bound",
                        "panel_id": panel_id,
                        "axis": axis_name,
                        "message": f"Log10 axis '{axis_name}' bound '{bk}' must be > 0.",
                    }
                )

    px_inc = all(pxs[i] < pxs[i + 1] for i in range(len(pxs) - 1))
    px_dec = all(pxs[i] > pxs[i + 1] for i in range(len(pxs) - 1))
    if not (px_inc or px_dec):
        errors.append(
            {
                "code": "non_monotonic_tick_px",
                "panel_id": panel_id,
                "axis": axis_name,
                "message": f"Axis '{axis_name}' tick pixel coordinates are not strictly monotonic.",
            }
        )
        return {"scale": scale, "valid": False}

    val_inc = all(vals[i] < vals[i + 1] for i in range(len(vals) - 1))
    val_dec = all(vals[i] > vals[i + 1] for i in range(len(vals) - 1))
    if not (val_inc or val_dec):
        errors.append(
            {
                "code": "non_monotonic_tick_value",
                "panel_id": panel_id,
                "axis": axis_name,
                "message": f"Axis '{axis_name}' tick data values are not strictly monotonic.",
            }
        )
        return {"scale": scale, "valid": False}

    transformed = [math.log10(v) if scale == "log10" else v for v in vals]
    n = len(pxs)
    mean_px = sum(pxs) / n
    mean_t = sum(transformed) / n
    sxx = sum((x - mean_px) ** 2 for x in pxs)
    sxy = sum((x - mean_px) * (t - mean_t) for x, t in zip(pxs, transformed))
    if sxx <= 0.0 or abs(sxy) < 1e-18:
        errors.append(
            {
                "code": "degenerate_calibration",
                "panel_id": panel_id,
                "axis": axis_name,
                "message": f"Degenerate calibration fit on axis '{axis_name}'.",
            }
        )
        return {"scale": scale, "valid": False}

    slope = sxy / sxx
    intercept = mean_t - slope * mean_px
    px_residuals = [px - (t - intercept) / slope for px, t in zip(pxs, transformed)]
    rms_res_px = math.sqrt(sum(r * r for r in px_residuals) / n)
    max_res_px = max(abs(r) for r in px_residuals)

    if rms_res_px > max_residual_px:
        errors.append(
            {
                "code": "calibration_residual_exceeded",
                "panel_id": panel_id,
                "axis": axis_name,
                "message": f"Calibration RMS residual {rms_res_px:.3f} px exceeds threshold {max_residual_px:.3f} px.",
                "calibration_residual_px": round(rms_res_px, 6),
            }
        )
    elif rms_res_px > 0.75 * max_residual_px:
        warnings.append(
            {
                "code": "calibration_residual_elevated",
                "panel_id": panel_id,
                "axis": axis_name,
                "message": f"Calibration RMS residual {rms_res_px:.3f} px is close to limit {max_residual_px:.3f} px.",
            }
        )

    if "calibration_residual_px" in axis_obj and _is_finite(axis_obj["calibration_residual_px"]):
        decl = float(axis_obj["calibration_residual_px"])
        if abs(decl - rms_res_px) > 0.5:
            warnings.append(
                {
                    "code": "declared_residual_drift",
                    "panel_id": panel_id,
                    "axis": axis_name,
                    "message": f"Declared calibration_residual_px ({decl:.3f}) differs from recomputed ({rms_res_px:.3f}).",
                }
            )

    return {
        "scale": scale,
        "tick_count": n,
        "calibration_residual_px": round(rms_res_px, 6),
        "max_residual_px": round(max_res_px, 6),
        "slope": slope,
        "valid": True,
    }


def verify_calibration(cal_path: str, max_residual_px: float = 2.0) -> Dict[str, Any]:
    errors: List[Dict[str, Any]] = []
    warnings: List[Dict[str, Any]] = []
    panel_metrics: List[Dict[str, Any]] = []

    p = Path(cal_path)
    if not p.exists():
        errors.append({"code": "missing_calibration_file", "message": f"Calibration file not found: {cal_path}"})
        return {"gate": "verify-calibration", "ok": False, "errors": errors, "warnings": warnings, "metrics": {}}

    try:
        data = json.loads(_read_text_any(p))
    except Exception as exc:
        errors.append({"code": "invalid_json", "message": f"Cannot parse calibration JSON: {exc}"})
        return {"gate": "verify-calibration", "ok": False, "errors": errors, "warnings": warnings, "metrics": {}}

    panels = data.get("panels") if isinstance(data, dict) and "panels" in data else [data]
    if not isinstance(panels, list) or not panels:
        errors.append({"code": "empty_panels", "message": "No calibration panels found."})
        return {"gate": "verify-calibration", "ok": False, "errors": errors, "warnings": warnings, "metrics": {}}

    for idx, panel in enumerate(panels):
        if not isinstance(panel, dict):
            errors.append({"code": "invalid_panel", "message": f"Panel #{idx} is not a JSON object."})
            continue
        pid = str(panel.get("panel_id", chr(ord("A") + idx)))
        pm: Dict[str, Any] = {"panel_id": pid}
        for ax in ("x", "y"):
            if ax not in panel or not isinstance(panel[ax], dict):
                errors.append(
                    {"code": "missing_axis", "panel_id": pid, "axis": ax, "message": f"Panel '{pid}' missing '{ax}' axis."}
                )
            else:
                pm[ax] = _check_axis_calibration(panel[ax], pid, ax, max_residual_px, errors, warnings)
        panel_metrics.append(pm)

    return {
        "gate": "verify-calibration",
        "ok": len(errors) == 0,
        "errors": errors,
        "warnings": warnings,
        "metrics": {"panel_count": len(panel_metrics), "panels": panel_metrics},
    }


def _parse_font_size_pt(elem: ET.Element) -> Optional[float]:
    raw = elem.attrib.get("font-size")
    if not raw:
        style = elem.attrib.get("style", "")
        m = re.search(r"font-size\s*:\s*([^;]+)", style)
        if m:
            raw = m.group(1).strip()
    if not raw:
        return None
    m = re.match(r"^\s*([0-9]+(?:\.[0-9]+)?)\s*(pt|px)?\s*$", raw.strip().lower())
    if not m:
        return None
    val = float(m.group(1))
    unit = m.group(2) or "pt"
    if unit == "px":
        return val * 0.75  # 96px = 72pt
    return val


def _inspect_svg(
    svg_path: Path,
    expected_series: Sequence[str],
    errors: List[Dict[str, Any]],
    warnings: List[Dict[str, Any]],
) -> Dict[str, Any]:
    if not svg_path.exists():
        errors.append({"code": "missing_svg", "message": f"SVG file not found: {svg_path}"})
        return {"exists": False}

    try:
        root = ET.fromstring(_read_text_any(svg_path))
    except Exception as exc:
        errors.append({"code": "invalid_svg_xml", "message": f"Malformed SVG XML: {exc}"})
        return {"exists": True, "valid_xml": False}

    viewbox = root.attrib.get("viewBox")
    if not viewbox:
        errors.append({"code": "missing_svg_viewbox", "message": "SVG root element is missing 'viewBox'."})

    text_elems: List[ET.Element] = []
    for elem in root.iter():
        tag = elem.tag.split("}")[-1]
        if tag == "text":
            text_elems.append(elem)

    if not text_elems:
        errors.append(
            {
                "code": "non_editable_svg_text",
                "message": "SVG contains zero <text> elements (labels may be rasterized or converted to outlines).",
            }
        )

    small_fonts: List[Dict[str, Any]] = []
    boxes: List[Tuple[float, float, float, float, str]] = []
    all_texts: List[str] = []

    for elem in text_elems:
        txt = "".join(elem.itertext()).strip()
        if not txt:
            continue
        all_texts.append(txt)
        fs_pt = _parse_font_size_pt(elem)
        if fs_pt is not None and fs_pt < 9.95:
            small_fonts.append({"text": txt, "font_size_pt": round(fs_pt, 2)})
        # Skip rotated elements (e.g. y-axis label) from simple AABB overlap test
        if "rotate" in elem.attrib.get("transform", "").lower():
            continue
        x_s = elem.attrib.get("x")
        y_s = elem.attrib.get("y")
        if _is_finite(x_s) and _is_finite(y_s):
            x = float(x_s)
            y = float(y_s)
            fs_px = (fs_pt if fs_pt is not None else 10.0) * 1.25
            est_w = max(8.0, len(txt) * fs_px * 0.52)
            est_h = fs_px * 0.9
            anchor = elem.attrib.get("text-anchor", "start").strip().lower()
            if anchor == "middle":
                x0, x1 = x - est_w / 2.0, x + est_w / 2.0
            elif anchor == "end":
                x0, x1 = x - est_w, x
            else:
                x0, x1 = x, x + est_w
            y0, y1 = y - est_h, y
            boxes.append((x0, y0, x1, y1, txt))

    if small_fonts:
        errors.append(
            {
                "code": "svg_font_below_10pt",
                "message": f"Found {len(small_fonts)} SVG <text> nodes below 10 pt.",
                "examples": small_fonts[:5],
            }
        )

    overlaps: List[Dict[str, Any]] = []
    for i in range(len(boxes)):
        ax0, ay0, ax1, ay1, at = boxes[i]
        for j in range(i + 1, len(boxes)):
            bx0, by0, bx1, by1, bt = boxes[j]
            ix = min(ax1, bx1) - max(ax0, bx0)
            iy = min(ay1, by1) - max(ay0, by0)
            if ix > 2.0 and iy > 2.0:
                overlaps.append({"a": at, "b": bt})

    if overlaps:
        errors.append(
            {
                "code": "svg_text_overlap",
                "message": f"Detected {len(overlaps)} overlapping SVG <text> pairs.",
                "examples": overlaps[:5],
            }
        )

    joined_texts = "\n".join(all_texts)
    missing_legend = [s for s in expected_series if s not in joined_texts]
    if missing_legend:
        errors.append(
            {
                "code": "svg_missing_legend_series",
                "message": f"SVG <text> missing expected legend series labels: {missing_legend}",
            }
        )

    return {
        "exists": True,
        "valid_xml": True,
        "has_viewbox": bool(viewbox),
        "text_count": len(text_elems),
        "small_font_count": len(small_fonts),
        "overlap_count": len(overlaps),
        "missing_legend_series": missing_legend,
    }


def _paeth(a: int, b: int, c: int) -> int:
    p = a + b - c
    pa, pb, pc = abs(p - a), abs(p - b), abs(p - c)
    if pa <= pb and pa <= pc:
        return a
    if pb <= pc:
        return b
    return c


def _inspect_png(
    png_path: Path,
    min_dpi: float,
    errors: List[Dict[str, Any]],
    warnings: List[Dict[str, Any]],
) -> Dict[str, Any]:
    if not png_path.exists():
        errors.append({"code": "missing_png", "message": f"PNG file not found: {png_path}"})
        return {"exists": False}

    raw = png_path.read_bytes()
    if len(raw) < 33 or raw[:8] != b"\x89PNG\r\n\x1a\n":
        errors.append({"code": "invalid_png_signature", "message": "File does not have a valid PNG signature."})
        return {"exists": True, "valid_png": False}

    pos = 8
    width = height = bit_depth = color_type = 0
    dpi_x: Optional[float] = None
    dpi_y: Optional[float] = None
    idat_chunks: List[bytes] = []

    while pos + 8 <= len(raw):
        length = struct.unpack(">I", raw[pos : pos + 4])[0]
        ctype = raw[pos + 4 : pos + 8]
        cdata = raw[pos + 8 : pos + 8 + length]
        pos += 12 + length
        if ctype == b"IHDR" and len(cdata) >= 13:
            width, height, bit_depth, color_type = struct.unpack(">IIBB", cdata[:10])
        elif ctype == b"pHYs" and len(cdata) >= 9:
            ppu_x, ppu_y, unit = struct.unpack(">IIB", cdata[:9])
            if unit == 1:
                dpi_x = ppu_x * 0.0254
                dpi_y = ppu_y * 0.0254
        elif ctype == b"IDAT":
            idat_chunks.append(cdata)
        elif ctype == b"IEND":
            break

    if width <= 0 or height <= 0:
        errors.append({"code": "invalid_png_ihdr", "message": "PNG missing valid IHDR dimensions."})
        return {"exists": True, "valid_png": False}

    if dpi_x is None or dpi_y is None:
        warnings.append({"code": "missing_png_phys_dpi", "message": "PNG lacks pHYs DPI metadata chunk."})
    else:
        min_found = min(dpi_x, dpi_y)
        if min_found < (min_dpi - 0.5):
            errors.append(
                {
                    "code": "png_dpi_below_minimum",
                    "message": f"PNG DPI ({dpi_x:.1f}x{dpi_y:.1f}) is below required {min_dpi} DPI.",
                }
            )

    # Decode scanlines to verify non-blank content and unclipped extreme outer borders
    bpp_map = {0: 1, 2: 3, 3: 1, 4: 2, 6: 4}
    channels = bpp_map.get(color_type, 3)
    non_blank = True
    border_dark_frac = 0.0
    if bit_depth == 8 and idat_chunks:
        try:
            decomp = zlib.decompress(b"".join(idat_chunks))
            stride = width * channels
            expected_len = height * (1 + stride)
            if len(decomp) >= expected_len:
                prev = bytearray(stride)
                sample_vals: List[int] = []
                border_total = 0
                border_dark = 0
                step_y = max(1, height // 120)
                step_x = max(1, width // 120)
                for y in range(height):
                    row_start = y * (1 + stride)
                    ftype = decomp[row_start]
                    cur = bytearray(decomp[row_start + 1 : row_start + 1 + stride])
                    if ftype == 1:
                        for i in range(channels, stride):
                            cur[i] = (cur[i] + cur[i - channels]) & 0xFF
                    elif ftype == 2:
                        for i in range(stride):
                            cur[i] = (cur[i] + prev[i]) & 0xFF
                    elif ftype == 3:
                        for i in range(stride):
                            left = cur[i - channels] if i >= channels else 0
                            cur[i] = (cur[i] + ((left + prev[i]) >> 1)) & 0xFF
                    elif ftype == 4:
                        for i in range(stride):
                            left = cur[i - channels] if i >= channels else 0
                            up = prev[i]
                            ul = prev[i - channels] if i >= channels else 0
                            cur[i] = (cur[i] + _paeth(left, up, ul)) & 0xFF

                    if y % step_y == 0:
                        for x in range(0, width, step_x):
                            sample_vals.append(cur[x * channels])
                    if y in (0, height - 1):
                        for x in range(0, width, max(1, width // 200)):
                            border_total += 1
                            if cur[x * channels] < 80:
                                border_dark += 1
                    else:
                        if y % max(1, height // 200) == 0:
                            border_total += 2
                            if cur[0] < 80:
                                border_dark += 1
                            if cur[(width - 1) * channels] < 80:
                                border_dark += 1
                    prev = cur

                if sample_vals and (max(sample_vals) - min(sample_vals)) < 5:
                    non_blank = False
                    errors.append({"code": "blank_png", "message": "Rendered PNG appears completely blank/uniform."})
                if border_total > 0:
                    border_dark_frac = border_dark / border_total
                    if border_dark_frac > 0.25:
                        errors.append(
                            {
                                "code": "png_clipped_border",
                                "message": f"Dark ink detected on {border_dark_frac:.1%} of extreme outer PNG border (likely clipped).",
                            }
                        )
        except Exception as exc:
            warnings.append({"code": "png_scanline_decode_skipped", "message": f"Could not decode PNG scanlines: {exc}"})

    return {
        "exists": True,
        "valid_png": True,
        "width": width,
        "height": height,
        "dpi_x": round(dpi_x, 1) if dpi_x is not None else None,
        "dpi_y": round(dpi_y, 1) if dpi_y is not None else None,
        "non_blank": non_blank,
        "border_dark_fraction": round(border_dark_frac, 4),
    }


def verify_recovery(
    spec_path: str,
    csv_path: str,
    svg_path: Optional[str] = None,
    png_path: Optional[str] = None,
    min_dpi: float = 300.0,
) -> Dict[str, Any]:
    errors: List[Dict[str, Any]] = []
    warnings: List[Dict[str, Any]] = []

    sp = Path(spec_path)
    cp = Path(csv_path)
    spec: Dict[str, Any] = {}
    if sp.exists():
        try:
            spec = json.loads(_read_text_any(sp))
        except Exception as exc:
            errors.append({"code": "invalid_spec_json", "message": f"Cannot parse spec JSON: {exc}"})
    else:
        errors.append({"code": "missing_spec", "message": f"Spec file not found: {spec_path}"})

    if not cp.exists():
        errors.append({"code": "missing_csv", "message": f"Recovered CSV not found: {csv_path}"})
        return {"gate": "verify-recovery", "ok": False, "errors": errors, "warnings": warnings, "metrics": {}}

    x_scale = str(spec.get("x_scale", "linear")).lower()
    y_scale = str(spec.get("y_scale", "linear")).lower()
    expected_series = [str(s["name"]) if isinstance(s, dict) else str(s) for s in spec.get("series", [])]

    measured_count = 0
    occluded_count = 0
    seen_series: Dict[str, int] = {}
    missing_unc_rows = 0

    with cp.open("r", encoding="utf-8", newline="") as fh:
        reader = csv.DictReader(fh)
        cols = set(reader.fieldnames or [])
        for req in ("series", "x", "y"):
            if req not in cols:
                errors.append({"code": "missing_csv_column", "message": f"Recovered CSV missing required column '{req}'."})
        if "uncertainty_x" not in cols or "uncertainty_y" not in cols:
            warnings.append(
                {
                    "code": "missing_uncertainty_columns",
                    "message": "Recovered CSV lacks explicit uncertainty_x/uncertainty_y columns.",
                }
            )

        for idx, row in enumerate(reader, start=2):
            sname = str(row.get("series", "")).strip()
            if not sname:
                errors.append({"code": "empty_series_name", "line": idx, "message": f"CSV line {idx} has empty series name."})
                continue
            seen_series[sname] = seen_series.get(sname, 0) + 1

            status = str(row.get("status", "measured")).strip().lower()
            raw_x = (row.get("x") or "").strip()
            raw_y = (row.get("y") or "").strip()

            if status in ("occluded", "missing", "na", "gap"):
                occluded_count += 1
                if raw_y in ("0", "0.0", "0.00"):
                    errors.append(
                        {
                            "code": "silent_zero_fill",
                            "line": idx,
                            "message": f"CSV line {idx} has status='{status}' but y='{raw_y}' (silent zero-fill forbidden).",
                        }
                    )
                continue

            # Measured row
            if raw_x.lower() in ("nan", "inf", "-inf") or raw_y.lower() in ("nan", "inf", "-inf"):
                errors.append(
                    {"code": "nan_or_inf_value", "line": idx, "message": f"CSV line {idx} contains NaN/Inf in measured data."}
                )
                continue
            if not _is_finite(raw_x) or not _is_finite(raw_y):
                errors.append(
                    {"code": "missing_measured_coord", "line": idx, "message": f"CSV line {idx} marked measured but missing x or y."}
                )
                continue

            xv = float(raw_x)
            yv = float(raw_y)
            if x_scale == "log10" and xv <= 0.0:
                errors.append({"code": "non_positive_log_x", "line": idx, "message": f"CSV line {idx} has x={xv} <= 0 on log10 axis."})
            if y_scale == "log10" and yv <= 0.0:
                errors.append({"code": "non_positive_log_y", "line": idx, "message": f"CSV line {idx} has y={yv} <= 0 on log10 axis."})

            for ucol in ("uncertainty_x", "uncertainty_y"):
                if ucol in cols:
                    uval = (row.get(ucol) or "").strip()
                    if uval == "":
                        missing_unc_rows += 1
                    elif not _is_finite(uval) or float(uval) < 0.0:
                        errors.append(
                            {
                                "code": "invalid_uncertainty",
                                "line": idx,
                                "message": f"CSV line {idx} has invalid {ucol}='{uval}' (must be finite >= 0).",
                            }
                        )
            measured_count += 1

    if measured_count == 0:
        errors.append({"code": "zero_measured_points", "message": "Recovered CSV contains zero valid measured data points."})
    if missing_unc_rows > 0:
        warnings.append(
            {
                "code": "partial_uncertainty_coverage",
                "message": f"{missing_unc_rows} measured cells omit uncertainty_x or uncertainty_y.",
            }
        )

    if expected_series:
        missing_series = [s for s in expected_series if s not in seen_series]
        if missing_series:
            errors.append(
                {
                    "code": "missing_expected_series",
                    "message": f"Recovered CSV missing expected series from spec: {missing_series}",
                }
            )
        extra_series = [s for s in seen_series if s not in expected_series]
        if extra_series:
            warnings.append(
                {
                    "code": "extra_csv_series",
                    "message": f"Recovered CSV contains series not listed in spec: {extra_series}",
                }
            )

    if "overlay_rms_px" in spec and _is_finite(spec["overlay_rms_px"]):
        max_ov = float(spec.get("max_overlay_rms_px", 3.0))
        ov = float(spec["overlay_rms_px"])
        if ov > max_ov:
            errors.append(
                {
                    "code": "overlay_residual_exceeded",
                    "message": f"Overlay RMS residual {ov:.2f} px exceeds limit {max_ov:.2f} px.",
                }
            )

    svg_metrics: Dict[str, Any] = {}
    eff_svg = svg_path or spec.get("svg_path")
    if eff_svg:
        svg_metrics = _inspect_svg(Path(eff_svg), expected_series or list(seen_series.keys()), errors, warnings)

    png_metrics: Dict[str, Any] = {}
    eff_png = png_path or spec.get("png_path")
    if eff_png:
        png_metrics = _inspect_png(Path(eff_png), min_dpi, errors, warnings)

    return {
        "gate": "verify-recovery",
        "ok": len(errors) == 0,
        "errors": errors,
        "warnings": warnings,
        "metrics": {
            "measured_points": measured_count,
            "occluded_points": occluded_count,
            "series_counts": seen_series,
            "svg": svg_metrics,
            "png": png_metrics,
        },
    }


def _resolve_artifact_path(raw_path: str, base_dir: Optional[Path]) -> Optional[Path]:
    """Map Harbor-style absolute prefixes (/app/output/..., /app/work/...) onto base_dir so the
    audit can verify hashes locally as well as inside the sandbox."""
    text = str(raw_path).strip()
    for prefix in ("/app/output/", "/app/work/"):
        if text.startswith(prefix) and base_dir is not None:
            return base_dir / text[len(prefix):]
    p = Path(text)
    if p.is_absolute():
        return p
    if base_dir is not None:
        return base_dir / p
    return p


def verify_result(
    result_path: str,
    base_dir: Optional[str] = None,
    contract_path: Optional[str] = None,
) -> Dict[str, Any]:
    errors: List[Dict[str, Any]] = []
    warnings: List[Dict[str, Any]] = []

    rp = Path(result_path)
    if not rp.exists():
        errors.append({"code": "missing_result_json", "message": f"result.json not found: {result_path}"})
        return {"gate": "verify-result", "ok": False, "errors": errors, "warnings": warnings, "metrics": {}}

    try:
        res = json.loads(_read_text_any(rp))
    except Exception as exc:
        errors.append({"code": "invalid_result_json", "message": f"Cannot parse result.json: {exc}"})
        return {"gate": "verify-result", "ok": False, "errors": errors, "warnings": warnings, "metrics": {}}

    if not isinstance(res, dict):
        errors.append({"code": "result_not_object", "message": "result.json root must be a JSON object."})
        return {"gate": "verify-result", "ok": False, "errors": errors, "warnings": warnings, "metrics": {}}

    if not str(res.get("case_id", "")).strip():
        errors.append({"code": "missing_case_id", "message": "result.json missing non-empty 'case_id'."})

    # Native output_contract check (optional)
    if contract_path:
        cp = Path(contract_path)
        if cp.exists():
            try:
                contract = json.loads(_read_text_any(cp))
                req_fields = contract.get("required_fields") or contract.get("required") or []
                for field in req_fields:
                    if field not in res or res[field] in (None, "", []):
                        errors.append(
                            {
                                "code": "missing_contract_field",
                                "message": f"result.json missing required output_contract field '{field}'.",
                            }
                        )
            except Exception as exc:
                warnings.append({"code": "contract_parse_warning", "message": f"Could not parse contract: {exc}"})

    base = Path(base_dir) if base_dir else rp.parent

    # Accept plain-string OR object sources[] and uncertainties[] (Law 2)
    for list_key in ("sources", "uncertainties"):
        val = res.get(list_key)
        if val is not None and not isinstance(val, list):
            errors.append({"code": f"invalid_{list_key}_type", "message": f"'{list_key}' must be a list when present."})

    # Verify optional sha256 digests and accessible artifact paths
    sha_checked = 0
    paths_checked = 0

    def check_entry(entry: Any, label: str) -> None:
        nonlocal sha_checked, paths_checked
        if isinstance(entry, str):
            raw_p = entry.strip()
            if raw_p and ("/" in raw_p or raw_p.endswith((".csv", ".svg", ".png", ".json", ".pdf"))):
                paths_checked += 1
                resolved = _resolve_artifact_path(raw_p, base)
                if resolved and not resolved.exists():
                    # Do not hard-fail on /input/... or /app/... outside Harbor; warn instead
                    if raw_p.startswith(("/input/", "/app/")):
                        warnings.append({"code": "external_sandbox_path", "path": raw_p, "message": f"Sandbox path not local: {raw_p}"})
                    else:
                        warnings.append({"code": "unverified_relative_path", "path": raw_p, "message": f"Path not found locally: {raw_p}"})
        elif isinstance(entry, dict):
            raw_p = str(entry.get("path") or entry.get("file") or "").strip()
            decl_sha = str(entry.get("sha256") or "").strip().lower()
            if raw_p:
                paths_checked += 1
                resolved = _resolve_artifact_path(raw_p, base)
                if resolved and resolved.exists() and resolved.is_file():
                    if decl_sha:
                        actual = _sha256_file(resolved)
                        sha_checked += 1
                        if actual != decl_sha:
                            errors.append(
                                {
                                    "code": "sha256_mismatch",
                                    "field": label,
                                    "path": raw_p,
                                    "message": f"SHA-256 mismatch for {raw_p}: declared {decl_sha[:12]} != actual {actual[:12]}.",
                                }
                            )
                elif raw_p.startswith(("/input/", "/app/")):
                    warnings.append({"code": "external_sandbox_path", "path": raw_p, "message": f"Sandbox path not local: {raw_p}"})
                else:
                    errors.append({"code": "missing_referenced_artifact", "field": label, "path": raw_p, "message": f"Artifact not found: {raw_p}"})

    for key in ("artifacts", "outputs", "files", "sources"):
        val = res.get(key)
        if isinstance(val, list):
            for item in val:
                check_entry(item, key)
        elif isinstance(val, dict):
            for sub_k, sub_v in val.items():
                check_entry(sub_v, f"{key}.{sub_k}")

    status = str(res.get("status", "completed")).strip().lower()
    if status == "completed" and errors:
        errors.append(
            {
                "code": "honesty_gate_violation",
                "message": "result.json declares status='completed' despite unresolved blocking errors.",
            }
        )

    return {
        "gate": "verify-result",
        "ok": len(errors) == 0,
        "errors": errors,
        "warnings": warnings,
        "metrics": {
            "case_id": res.get("case_id"),
            "status": status,
            "paths_checked": paths_checked,
            "sha256_verified": sha_checked,
        },
    }


def main(argv: Optional[Sequence[str]] = None) -> int:
    parser = argparse.ArgumentParser(description="Non-blocking audit CLI for Scientific Curve Digitization & Redraw (S05).")
    sub = parser.add_subparsers(dest="cmd", required=True)

    p1 = sub.add_parser("verify-calibration", help="Audit per-panel linear/log10 axis calibration JSON.")
    p1.add_argument("--calibration", required=True)
    p1.add_argument("--max-residual-px", type=float, default=2.0)
    p1.add_argument("-o", "--output", default=None)
    p1.add_argument("--strict", action="store_true")

    p2 = sub.add_parser("verify-recovery", help="Audit recovered CSV, editable SVG, and >=300 DPI PNG.")
    p2.add_argument("--spec", required=True)
    p2.add_argument("--csv", required=True)
    p2.add_argument("--svg", default=None)
    p2.add_argument("--png", default=None)
    p2.add_argument("--min-dpi", type=float, default=300.0)
    p2.add_argument("-o", "--output", default=None)
    p2.add_argument("--strict", action="store_true")

    p3 = sub.add_parser("verify-result", help="Audit result.json contract, paths, sources, sha256, and honesty gate.")
    p3.add_argument("--result", required=True)
    p3.add_argument("--base-dir", default=None)
    p3.add_argument("--contract", default=None)
    p3.add_argument("-o", "--output", default=None)
    p3.add_argument("--strict", action="store_true")

    args = parser.parse_args(argv)
    if args.cmd == "verify-calibration":
        report = verify_calibration(args.calibration, max_residual_px=args.max_residual_px)
        return _emit_report(report, args.output, args.strict)
    if args.cmd == "verify-recovery":
        report = verify_recovery(args.spec, args.csv, svg_path=args.svg, png_path=args.png, min_dpi=args.min_dpi)
        return _emit_report(report, args.output, args.strict)
    if args.cmd == "verify-result":
        report = verify_result(args.result, base_dir=args.base_dir, contract_path=args.contract)
        return _emit_report(report, args.output, args.strict)
    return 1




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
