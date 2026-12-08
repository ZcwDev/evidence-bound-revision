#!/usr/bin/env python3
"""Pure-stdlib XRD Figure Self-Audit & Lightweight Final QA CLI (R2).

Zero third-party dependencies (Python 3.9+ stdlib only).
Non-blocking by default: exits 0 with structured JSON containing `errors` and
`warnings`. Pass `--strict` to exit 1 when `errors` is non-empty.

Subcommands:
- verify-figure : Lightweight final QA directly on SVG + PNG (editable <text>,
                  >=8.5 pt secondary font floor, zero overlaps, viewBox, >=300 DPI
                  non-blank unclipped PNG) plus optional manifest checks (stacked
                  offsets, PDF sticks, (hkl) syntax).
- verify-data   : Raw scan integrity, peak 2theta parity, Bragg d-spacing, wavelength.
- verify-result : Native output_contract, /input & /app paths, plain-string or object
                  sources/uncertainties, optional sha256, honesty gate.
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

HKL_PATTERN = re.compile(
    r"^\(\s*(?:[-−]?\d[\u0304]?)\s*,?\s*(?:[-−]?\d[\u0304]?)\s*,?\s*(?:[-−]?\d[\u0304]?)"
    r"(?:\s*,?\s*(?:[-−]?\d[\u0304]?))?\s*\)$"
)
IMPURITY_SYMBOLS = {"*", "#", "♦", "▼", "●", "▲", "★", "†", "‡", "○", "□", "■", "△", "▽", "◇"}


def bragg_d_spacing(two_theta_deg: float, wavelength_angstrom: float, order_n: int = 1) -> float:
    sin_theta = math.sin(math.radians(two_theta_deg / 2.0))
    if sin_theta <= 0.0:
        raise ValueError(f"Invalid 2theta={two_theta_deg}")
    return (order_n * wavelength_angstrom) / (2.0 * sin_theta)


def resolve_path(path_str: str, base_dirs: Sequence[Path]) -> Optional[Path]:
    """Resolve /input/..., /app/..., absolute, or relative POSIX path without hardcoding."""
    p = Path(path_str)
    if p.is_absolute():
        return p if p.exists() else None
    for bdir in base_dirs:
        cand = (bdir / p).resolve()
        if cand.exists():
            return cand
    return None


def load_raw_xrd(path: Path) -> Tuple[List[float], List[float], int]:
    """Load raw 2-column XRD scan and count any non-finite rows."""
    xs: List[float] = []
    ys: List[float] = []
    bad_numeric = 0
    text = path.read_text(encoding="utf-8-sig", errors="replace")
    for raw_line in text.splitlines():
        line = raw_line.strip()
        if not line or line.startswith(("#", ";", "//", "!", "_")):
            continue
        if "," in line:
            parts = [p.strip() for p in next(csv.reader([line])) if p.strip()]
        else:
            parts = re.split(r"[\s;]+", line)
        if len(parts) < 2:
            continue
        try:
            xv = float(parts[0])
            yv = float(parts[1])
        except ValueError:
            continue
        if not (math.isfinite(xv) and math.isfinite(yv)):
            bad_numeric += 1
            continue
        xs.append(xv)
        ys.append(yv)
    return xs, ys, bad_numeric


def detect_raw_peaks(
    xs: Sequence[float],
    ys: Sequence[float],
    min_rel_height: float = 0.06,
    min_prominence_rel: float = 0.03,
    min_distance_deg: float = 0.35,
) -> List[float]:
    """Detect local peak 2theta positions directly from raw XRD data."""
    n = len(xs)
    if n < 3:
        return []
    paired = sorted(zip(xs, ys), key=lambda p: p[0])
    sx = [p[0] for p in paired]
    sy = [p[1] for p in paired]
    y_min = min(sy)
    y_max = max(sy)
    span = y_max - y_min
    if span <= 0.0:
        return []
    abs_h = y_min + min_rel_height * span
    abs_p = min_prominence_rel * span

    cands: List[Tuple[float, float]] = []
    for i in range(1, n - 1):
        yi = sy[i]
        if yi < abs_h:
            continue
        if yi >= sy[i - 1] and yi > sy[i + 1]:
            lmin = yi
            j = i - 1
            while j >= 0 and (sx[i] - sx[j]) <= 2.5:
                lmin = min(lmin, sy[j])
                if sy[j] > yi:
                    break
                j -= 1
            rmin = yi
            k = i + 1
            while k < n and (sx[k] - sx[i]) <= 2.5:
                rmin = min(rmin, sy[k])
                if sy[k] > yi:
                    break
                k += 1
            if (yi - max(lmin, rmin)) >= abs_p:
                cands.append((sx[i], yi))

    cands.sort(key=lambda t: t[1], reverse=True)
    kept: List[float] = []
    for x_val, _ in cands:
        if all(abs(x_val - kx) >= min_distance_deg for kx in kept):
            kept.append(x_val)
    kept.sort()
    return kept


def cmd_verify_data(args: argparse.Namespace) -> Dict[str, Any]:
    errors: List[str] = []
    warnings: List[str] = []
    checks: Dict[str, Any] = {}

    spec_path = Path(args.spec)
    if not spec_path.exists():
        return {
            "gate": "verify-data",
            "status": "errors",
            "errors": [f"Spec/manifest file not found: {spec_path}"],
            "warnings": [],
            "checks": {},
        }

    spec = json.loads(_read_text_any(spec_path))
    base_dirs = [spec_path.parent]
    if args.base_dir:
        base_dirs.insert(0, Path(args.base_dir))
    if args.raw_dir:
        base_dirs.insert(0, Path(args.raw_dir))

    wavelength = spec.get("wavelength_angstrom")
    rad_label = spec.get("radiation_label") or spec.get("radiation")
    if wavelength is None or not isinstance(wavelength, (int, float)) or wavelength <= 0:
        errors.append("Missing or non-positive X-ray wavelength_angstrom (e.g., Cu Kα = 1.5406 Å).")
        wavelength = None
    else:
        checks["wavelength_angstrom"] = float(wavelength)
        if not rad_label:
            warnings.append("Radiation source label (e.g., 'Cu Kα₁') is not explicitly declared.")

    series_list = spec.get("series", [])
    if not series_list:
        errors.append("No XRD series found in spec/manifest.")

    peak_tol = float(args.peak_tol)
    d_tol = float(args.d_tol)
    raw_peaks_by_series: Dict[str, List[float]] = {}
    series_reports: List[Dict[str, Any]] = []

    for idx, s in enumerate(series_list):
        sid = str(s.get("id") or s.get("name") or f"series_{idx + 1}")
        s_rep: Dict[str, Any] = {"id": sid, "raw_checked": False}
        data_path_str = s.get("data_path") or s.get("path")
        raw_peaks: Optional[List[float]] = None

        if data_path_str:
            resolved = resolve_path(str(data_path_str), base_dirs)
            if resolved is None:
                errors.append(f"Series '{sid}' raw data_path not found: {data_path_str}")
            else:
                xs, ys, bad_num = load_raw_xrd(resolved)
                s_rep["raw_checked"] = True
                s_rep["point_count"] = len(xs)
                if bad_num > 0:
                    errors.append(f"Series '{sid}' contains {bad_num} non-finite (NaN/Inf) values.")
                if len(xs) < 2:
                    errors.append(f"Series '{sid}' has fewer than 2 valid data points.")
                else:
                    if min(xs) <= 0.0 or max(xs) >= 180.0:
                        errors.append(
                            f"Series '{sid}' 2theta range [{min(xs)}, {max(xs)}] outside physical (0, 180) deg."
                        )
                    raw_peaks = detect_raw_peaks(xs, ys)
                    raw_peaks_by_series[sid] = raw_peaks
                    s_rep["raw_peak_count"] = len(raw_peaks)

        plotted_peaks = s.get("detected_peaks") or s.get("peaks") or []
        for pk in plotted_peaks:
            tt = pk.get("two_theta")
            if tt is None or not isinstance(tt, (int, float)) or not (0.0 < float(tt) < 180.0):
                errors.append(f"Series '{sid}' has invalid peak two_theta: {tt}")
                continue
            tt_f = float(tt)
            if raw_peaks is not None:
                if not raw_peaks:
                    errors.append(
                        f"Series '{sid}' declares peak at 2theta={tt_f:.3f} deg, but raw scan has no peaks (fabricated peak)."
                    )
                else:
                    nearest = min(raw_peaks, key=lambda rp: abs(rp - tt_f))
                    delta = abs(nearest - tt_f)
                    if delta > peak_tol:
                        errors.append(
                            f"Series '{sid}' peak 2theta={tt_f:.3f} deg deviates from nearest raw peak "
                            f"{nearest:.3f} deg by {delta:.3f} deg (> {peak_tol:.3f} deg tolerance)."
                        )
            d_decl = pk.get("d_angstrom") if pk.get("d_angstrom") is not None else pk.get("d_spacing")
            if d_decl is not None and wavelength is not None:
                d_calc = bragg_d_spacing(tt_f, float(wavelength))
                if abs(float(d_decl) - d_calc) > max(d_tol, 0.01 * d_calc):
                    errors.append(
                        f"Series '{sid}' peak 2theta={tt_f:.3f} deg has Bragg d-spacing mismatch: "
                        f"declared {float(d_decl):.4f} Å vs calculated {d_calc:.4f} Å (λ={wavelength} Å)."
                    )
        series_reports.append(s_rep)

    for ann in spec.get("annotations", []):
        tt = ann.get("two_theta")
        if tt is None or not isinstance(tt, (int, float)):
            errors.append(f"Annotation '{ann.get('label')}' missing numeric two_theta.")
            continue
        tt_f = float(tt)
        sid = str(ann.get("series_id") or ann.get("series") or "")
        if sid in raw_peaks_by_series and raw_peaks_by_series[sid]:
            nearest = min(raw_peaks_by_series[sid], key=lambda rp: abs(rp - tt_f))
            delta = abs(nearest - tt_f)
            if delta > peak_tol:
                errors.append(
                    f"Annotation '{ann.get('label')}' at 2theta={tt_f:.3f} deg on '{sid}' deviates "
                    f"from nearest raw peak {nearest:.3f} deg by {delta:.3f} deg (> {peak_tol:.3f} deg)."
                )
        d_decl = ann.get("d_angstrom") if ann.get("d_angstrom") is not None else ann.get("d_spacing")
        if d_decl is not None and wavelength is not None:
            d_calc = bragg_d_spacing(tt_f, float(wavelength))
            if abs(float(d_decl) - d_calc) > max(d_tol, 0.01 * d_calc):
                errors.append(
                    f"Annotation '{ann.get('label')}' at 2theta={tt_f:.3f} deg has Bragg d-spacing mismatch: "
                    f"declared {float(d_decl):.4f} Å vs calculated {d_calc:.4f} Å."
                )

    checks["series"] = series_reports
    status = "errors" if errors else ("warnings" if warnings else "ok")
    return {
        "gate": "verify-data",
        "status": status,
        "errors": errors,
        "warnings": warnings,
        "checks": checks,
    }


def _parse_font_size_pt(
    elem: ET.Element,
    css_sizes: Dict[str, float],
    px_to_pt: float = 0.75,
) -> Optional[float]:
    """Extract approximate font size in pt from SVG element attributes/style/class."""
    candidates: List[str] = []
    if "font-size" in elem.attrib:
        candidates.append(elem.attrib["font-size"])
    style = elem.attrib.get("style", "")
    m = re.search(r"font-size\s*:\s*([^;]+)", style)
    if m:
        candidates.append(m.group(1).strip())
    fm = re.search(
        r"(?:^|;)\s*font\s*:\s*(?:(?:italic|oblique|normal|bold|bolder|lighter|[1-9]00)\s+)*"
        r"([0-9]+(?:\.[0-9]+)?\s*(?:pt|px|em))",
        style,
        re.IGNORECASE,
    )
    if fm:
        candidates.append(fm.group(1).strip())
    for raw in candidates:
        num_m = re.match(r"([0-9]+(?:\.[0-9]+)?)\s*(pt|px|em)?", raw.strip().lower())
        if num_m:
            val = float(num_m.group(1))
            unit = num_m.group(2) or "px"
            if unit == "pt":
                return val
            if unit == "px":
                return val * px_to_pt
            if unit == "em":
                return val * 12.0
    cls = elem.attrib.get("class", "")
    for token in cls.split():
        if token in css_sizes:
            return css_sizes[token]
    return css_sizes.get("text")


def _extract_translate(transform: str) -> Tuple[float, float, float]:
    """Extract cumulative (tx, ty, scale_approx) from SVG transform attribute."""
    tx, ty, sc = 0.0, 0.0, 1.0
    for m in re.finditer(r"translate\(\s*([-0-9.eE]+)(?:[\s,]+([-0-9.eE]+))?\s*\)", transform):
        tx += float(m.group(1))
        ty += float(m.group(2) or 0.0)
    sm = re.search(r"scale\(\s*([-0-9.eE]+)", transform)
    if sm:
        sc = abs(float(sm.group(1)))
    return tx, ty, sc


def audit_svg(svg_path: Path, min_font_pt: float = 8.5) -> Tuple[List[str], List[str], Dict[str, Any]]:
    """Inspect editable SVG for viewBox, true <text>, >=8.5 pt font floor, labels, and overlaps."""
    errors: List[str] = []
    warnings: List[str] = []
    info: Dict[str, Any] = {}

    if not svg_path.exists():
        return [f"SVG file not found: {svg_path}"], [], {}

    try:
        tree = ET.parse(str(svg_path))
        root = tree.getroot()
    except ET.ParseError as exc:
        return [f"Malformed SVG XML ({svg_path}): {exc}"], [], {}

    viewbox = root.attrib.get("viewBox")
    if not viewbox:
        errors.append("SVG missing explicit viewBox attribute.")
    info["viewBox"] = viewbox

    # Matplotlib SVGs use 72-dpi user units (width="...pt" matching viewBox), where 1 user px == 1 pt
    root_w = root.attrib.get("width", "").strip().lower()
    px_to_pt = 1.0 if root_w.endswith("pt") else 0.75

    css_sizes: Dict[str, float] = {}
    for elem in root.iter():
        tag = elem.tag.split("}")[-1]
        if tag == "style" and elem.text:
            for rule in re.finditer(r"([.#]?\w[\w-]*)\s*\{([^}]+)\}", elem.text):
                sel = rule.group(1).lstrip(".")
                body = rule.group(2)
                fm = re.search(r"font-size\s*:\s*([0-9]+(?:\.[0-9]+)?)\s*(pt|px)?", body)
                if fm:
                    val = float(fm.group(1))
                    unit = fm.group(2) or "px"
                    css_sizes[sel] = val if unit == "pt" else val * 0.75

    text_boxes: List[Dict[str, Any]] = []
    all_texts: List[str] = []
    min_seen_pt: Optional[float] = None
    small_texts: List[str] = []

    def walk(node: ET.Element, acc_x: float, acc_y: float) -> None:
        nonlocal min_seen_pt
        tx, ty, _ = _extract_translate(node.attrib.get("transform", ""))
        cur_x = acc_x + tx
        cur_y = acc_y + ty
        tag = node.tag.split("}")[-1]
        if tag == "text":
            content = "".join(node.itertext()).strip()
            if content:
                all_texts.append(content)
                pt = _parse_font_size_pt(node, css_sizes, px_to_pt=px_to_pt)
                if pt is not None:
                    if min_seen_pt is None or pt < min_seen_pt:
                        min_seen_pt = pt
                    if pt < min_font_pt:
                        small_texts.append(f"'{content}' ({pt:.1f} pt)")
                eff_pt = pt if pt is not None else 10.5
                try:
                    lx = float(node.attrib.get("x", "0").split()[0]) + cur_x
                    ly = float(node.attrib.get("y", "0").split()[0]) + cur_y
                except ValueError:
                    lx, ly = cur_x, cur_y
                if "rotate(" not in node.attrib.get("transform", ""):
                    char_w = eff_pt * 0.62
                    w = max(len(content) * char_w, eff_pt * 0.8)
                    h = eff_pt * 1.05
                    anchor = node.attrib.get("text-anchor", "start")
                    if anchor == "middle":
                        x0, x1 = lx - w / 2.0, lx + w / 2.0
                    elif anchor == "end":
                        x0, x1 = lx - w, lx
                    else:
                        x0, x1 = lx, lx + w
                    y0, y1 = ly - h * 0.85, ly + h * 0.15
                    text_boxes.append({"text": content, "x0": x0, "y0": y0, "x1": x1, "y1": y1})
        for child in node:
            walk(child, cur_x, cur_y)

    walk(root, 0.0, 0.0)

    info["text_count"] = len(all_texts)
    info["min_font_pt"] = round(min_seen_pt, 2) if min_seen_pt is not None else None

    if len(all_texts) == 0:
        errors.append("SVG contains zero editable <text> nodes (text may have been converted to paths).")
    else:
        joined = " ".join(all_texts)
        if not re.search(r"2\s*[θΘ𝜃]|2\s*theta", joined, re.IGNORECASE):
            errors.append("SVG missing '2θ' x-axis label in editable <text>.")
        if not re.search(r"intensity|counts|a\.u\.|i/i", joined, re.IGNORECASE):
            warnings.append("SVG missing 'Intensity' y-axis label in editable <text>.")
        if not re.search(r"λ|lambda|cu\s*k|mo\s*k|co\s*k|fe\s*k|cr\s*k|1\.54|0\.71|å|angstrom", joined, re.IGNORECASE):
            warnings.append("SVG does not display X-ray radiation/wavelength disclosure (e.g. Cu Kα₁, λ = 1.54056 Å).")

    if small_texts:
        errors.append(
            f"SVG has <text> nodes smaller than {min_font_pt:.1f} pt: {', '.join(small_texts[:5])}"
        )

    overlaps: List[str] = []
    for i in range(len(text_boxes)):
        a = text_boxes[i]
        for j in range(i + 1, len(text_boxes)):
            b = text_boxes[j]
            ox = min(a["x1"], b["x1"]) - max(a["x0"], b["x0"])
            oy = min(a["y1"], b["y1"]) - max(a["y0"], b["y0"])
            if ox > 2.5 and oy > 2.5:
                overlaps.append(f"'{a['text']}' vs '{b['text']}'")
    info["text_overlap_count"] = len(overlaps)
    if overlaps:
        errors.append(f"SVG has {len(overlaps)} overlapping <text> label pair(s): {', '.join(overlaps[:5])}")

    return errors, warnings, info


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


def audit_png(png_path: Path, min_dpi: float = 295.0) -> Tuple[List[str], List[str], Dict[str, Any]]:
    """Pure-stdlib PNG inspector: verifies >=300 DPI (target 600), non-blank canvas, and unclipped borders."""
    errors: List[str] = []
    warnings: List[str] = []
    info: Dict[str, Any] = {}

    if not png_path.exists():
        return [f"PNG file not found: {png_path}"], [], {}

    raw = png_path.read_bytes()
    if len(raw) < 33 or raw[:8] != b"\x89PNG\r\n\x1a\n":
        return [f"Invalid PNG signature: {png_path}"], [], {}

    pos = 8
    width = height = bit_depth = color_type = 0
    dpi_x: Optional[float] = None
    dpi_y: Optional[float] = None
    idat_chunks: List[bytes] = []

    while pos + 8 <= len(raw):
        length = struct.unpack(">I", raw[pos : pos + 4])[0]
        ctype = raw[pos + 4 : pos + 8]
        data = raw[pos + 8 : pos + 8 + length]
        pos += 12 + length
        if ctype == b"IHDR" and len(data) >= 13:
            width, height, bit_depth, color_type = struct.unpack(">IIBB", data[:10])
        elif ctype == b"pHYs" and len(data) == 9:
            ppu_x, ppu_y, unit = struct.unpack(">IIB", data)
            if unit == 1:
                dpi_x = ppu_x * 0.0254
                dpi_y = ppu_y * 0.0254
        elif ctype == b"IDAT":
            idat_chunks.append(data)
        elif ctype == b"IEND":
            break

    info["width_px"] = width
    info["height_px"] = height
    info["dpi_x"] = round(dpi_x, 1) if dpi_x is not None else None
    info["dpi_y"] = round(dpi_y, 1) if dpi_y is not None else None

    if width < 300 or height < 200:
        errors.append(f"PNG resolution too small ({width}x{height} px).")

    if dpi_x is None or dpi_y is None:
        warnings.append("PNG missing pHYs DPI metadata chunk (cannot confirm >= 300 DPI).")
    elif min(dpi_x, dpi_y) < min_dpi:
        errors.append(
            f"PNG DPI ({dpi_x:.1f} x {dpi_y:.1f}) is below publication threshold ({min_dpi:.0f} DPI)."
        )

    channels_map = {0: 1, 2: 3, 4: 2, 6: 4}
    if bit_depth == 8 and color_type in channels_map and idat_chunks and width > 0 and height > 0:
        bpp = channels_map[color_type]
        stride = width * bpp
        try:
            decompressed = zlib.decompress(b"".join(idat_chunks))
        except zlib.error as exc:
            errors.append(f"PNG IDAT decompression failed: {exc}")
            return errors, warnings, info

        if len(decompressed) >= height * (stride + 1):
            prev_row = bytearray(stride)
            non_white = 0
            border_ink = 0
            border_total = 0
            step_y = max(1, height // 400)
            step_x = max(1, width // 400)
            sampled_total = 0

            offset = 0
            for y in range(height):
                ftype = decompressed[offset]
                row = bytearray(decompressed[offset + 1 : offset + 1 + stride])
                offset += 1 + stride
                if ftype == 1:
                    for i in range(bpp, stride):
                        row[i] = (row[i] + row[i - bpp]) & 0xFF
                elif ftype == 2:
                    for i in range(stride):
                        row[i] = (row[i] + prev_row[i]) & 0xFF
                elif ftype == 3:
                    for i in range(stride):
                        a = row[i - bpp] if i >= bpp else 0
                        b = prev_row[i]
                        row[i] = (row[i] + ((a + b) >> 1)) & 0xFF
                elif ftype == 4:
                    for i in range(stride):
                        a = row[i - bpp] if i >= bpp else 0
                        b = prev_row[i]
                        c = prev_row[i - bpp] if i >= bpp else 0
                        row[i] = (row[i] + _paeth_predictor(a, b, c)) & 0xFF
                prev_row = row

                is_border_y = y == 0 or y == height - 1
                if is_border_y or (y % step_y == 0):
                    for x in range(0, width, step_x if not is_border_y else 2):
                        idx = x * bpp
                        if bpp == 1 or bpp == 2:
                            lum = row[idx]
                        else:
                            lum = (row[idx] + row[idx + 1] + row[idx + 2]) // 3
                        is_ink = lum < 245
                        if not is_border_y:
                            sampled_total += 1
                            if is_ink:
                                non_white += 1
                        if is_border_y or x == 0 or x >= width - step_x:
                            border_total += 1
                            if is_ink:
                                border_ink += 1

            ink_ratio = non_white / max(sampled_total, 1)
            border_ink_ratio = border_ink / max(border_total, 1)
            info["ink_ratio"] = round(ink_ratio, 4)
            info["border_ink_ratio"] = round(border_ink_ratio, 4)
            if ink_ratio < 0.002:
                errors.append(f"PNG appears blank or nearly empty (ink_ratio={ink_ratio:.4f}).")
            if border_ink_ratio > 0.15:
                warnings.append(
                    f"PNG outer border has high ink coverage ({border_ink_ratio:.2%}); check for clipped labels/axes."
                )

    return errors, warnings, info


def cmd_verify_figure(args: argparse.Namespace) -> Dict[str, Any]:
    errors: List[str] = []
    warnings: List[str] = []
    checks: Dict[str, Any] = {}

    if args.spec:
        spec_path = Path(args.spec)
        if not spec_path.exists():
            errors.append(f"Spec/manifest file not found: {spec_path}")
        else:
            spec = json.loads(_read_text_any(spec_path))
            series = spec.get("series", [])
            x_range = spec.get("x_range")

            if len(series) > 1:
                ordered = sorted(series, key=lambda s: float(s.get("offset", 0.0)))
                for i in range(1, len(ordered)):
                    prev = ordered[i - 1]
                    curr = ordered[i]
                    prev_top = float(prev.get("offset", 0.0)) + float(prev.get("y_max", 0.0))
                    curr_bot = float(curr.get("offset", 0.0)) + float(curr.get("y_min", 0.0))
                    if curr_bot < prev_top - 1e-6:
                        errors.append(
                            f"Stacked curves overlap vertically: '{prev.get('name')}' top ({prev_top:.2f}) "
                            f"> '{curr.get('name')}' bottom ({curr_bot:.2f})."
                        )
                if spec.get("hide_y_ticks") is False:
                    warnings.append(
                        "Stacked XRD patterns have arbitrary vertical offsets; numeric y-axis ticks should be hidden."
                    )

            refs = spec.get("references", [])
            for r_idx, ref in enumerate(refs):
                if not ref.get("pdf_card") and not ref.get("card_id"):
                    warnings.append(f"Reference[{r_idx}] missing PDF/ICDD/JCPDS card ID.")
                if not ref.get("phase"):
                    warnings.append(f"Reference[{r_idx}] missing phase name.")
                if x_range and len(x_range) == 2:
                    rx = ref.get("x_range")
                    if rx and len(rx) == 2:
                        if abs(float(rx[0]) - float(x_range[0])) > 1e-3 or abs(float(rx[1]) - float(x_range[1])) > 1e-3:
                            errors.append(
                                f"Reference[{r_idx}] x_range {rx} does not match experimental x_range {x_range}."
                            )
                    sticks = ref.get("peaks", [])
                    if sticks:
                        in_range = [
                            p for p in sticks
                            if float(x_range[0]) <= float(p.get("two_theta", -1)) <= float(x_range[1])
                        ]
                        if not in_range:
                            errors.append(
                                f"Reference '{ref.get('phase', r_idx)}' has zero sticks within experimental 2theta range {x_range}."
                            )

            for ann in spec.get("annotations", []):
                lbl = str(ann.get("label") or ann.get("hkl") or "").strip()
                kind = str(ann.get("kind") or "hkl").lower()
                if kind == "hkl" and lbl and lbl not in IMPURITY_SYMBOLS:
                    if not HKL_PATTERN.match(lbl):
                        errors.append(
                            f"Invalid Miller index format '{lbl}'; expected standard crystallography '(hkl)' or '(hkil)'."
                        )
                tt = ann.get("two_theta")
                if x_range and len(x_range) == 2 and isinstance(tt, (int, float)):
                    if not (float(x_range[0]) <= float(tt) <= float(x_range[1])):
                        errors.append(
                            f"Annotation '{lbl}' at 2theta={tt} lies outside x_range {x_range}."
                        )
            checks["spec_checked"] = True

    if args.svg:
        s_err, s_warn, s_info = audit_svg(Path(args.svg), min_font_pt=float(args.min_font_pt))
        errors.extend(s_err)
        warnings.extend(s_warn)
        checks["svg"] = s_info

    if args.png:
        p_err, p_warn, p_info = audit_png(Path(args.png), min_dpi=float(args.min_dpi))
        errors.extend(p_err)
        warnings.extend(p_warn)
        checks["png"] = p_info

    status = "errors" if errors else ("warnings" if warnings else "ok")
    return {
        "gate": "verify-figure",
        "status": status,
        "errors": errors,
        "warnings": warnings,
        "checks": checks,
    }


def _sha256_file(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as fh:
        for chunk in iter(lambda: fh.read(65536), b""):
            h.update(chunk)
    return h.hexdigest()


def cmd_verify_result(args: argparse.Namespace) -> Dict[str, Any]:
    errors: List[str] = []
    warnings: List[str] = []
    checks: Dict[str, Any] = {}

    res_path = Path(args.result)
    if not res_path.exists():
        return {
            "gate": "verify-result",
            "status": "errors",
            "errors": [f"result.json not found: {res_path}"],
            "warnings": [],
            "checks": {},
        }

    result = json.loads(_read_text_any(res_path))
    base_dirs = [res_path.parent]
    if args.base_dir:
        base_dirs.insert(0, Path(args.base_dir))

    if args.contract:
        c_path = Path(args.contract)
        if c_path.exists():
            contract_raw = json.loads(_read_text_any(c_path))
            contract = contract_raw.get("output_contract", contract_raw)
            req_fields = contract.get("required_fields") or contract.get("required") or []
            for field in req_fields:
                if field not in result or result[field] in (None, ""):
                    errors.append(f"Missing native output_contract required field: '{field}'")
            checks["contract_checked"] = True

    if not result.get("case_id"):
        warnings.append("result.json omits 'case_id'.")

    sources = result.get("sources")
    if sources is not None:
        if not isinstance(sources, list):
            errors.append("'sources' must be a list of strings or objects.")
        else:
            checks["source_count"] = len(sources)
            for idx, src in enumerate(sources):
                if isinstance(src, str):
                    if not src.strip():
                        warnings.append(f"sources[{idx}] is an empty string.")
                elif isinstance(src, dict):
                    p_str = src.get("path") or src.get("file") or src.get("uri")
                    decl_sha = src.get("sha256")
                    if p_str and decl_sha:
                        resolved = resolve_path(str(p_str), base_dirs)
                        if resolved is None:
                            warnings.append(f"sources[{idx}] path '{p_str}' not accessible for sha256 check.")
                        else:
                            actual = _sha256_file(resolved)
                            if actual.lower() != str(decl_sha).lower():
                                errors.append(
                                    f"sources[{idx}] sha256 mismatch for '{p_str}': "
                                    f"declared {decl_sha} != actual {actual}"
                                )
                else:
                    errors.append(f"sources[{idx}] must be string or object.")

    uncertainties = result.get("uncertainties")
    if uncertainties is not None:
        if not isinstance(uncertainties, list):
            errors.append("'uncertainties' must be a list of strings or objects.")
        else:
            checks["uncertainty_count"] = len(uncertainties)

    status_val = str(result.get("status", "")).lower()
    artifact_paths: List[str] = []
    for key in ("artifacts", "outputs", "files", "deliverables"):
        val = result.get(key)
        if isinstance(val, list):
            for item in val:
                if isinstance(item, str):
                    artifact_paths.append(item)
                elif isinstance(item, dict) and (item.get("path") or item.get("file")):
                    artifact_paths.append(str(item.get("path") or item.get("file")))
        elif isinstance(val, dict):
            for v in val.values():
                if isinstance(v, str):
                    artifact_paths.append(v)
    for key in ("svg_path", "png_path", "figure_svg", "figure_png", "output_svg", "output_png"):
        if isinstance(result.get(key), str) and result[key]:
            artifact_paths.append(result[key])

    missing_artifacts: List[str] = []
    for ap in artifact_paths:
        resolved = resolve_path(ap, base_dirs)
        if resolved is None or resolved.stat().st_size == 0:
            missing_artifacts.append(ap)

    checks["artifact_count"] = len(artifact_paths)
    checks["missing_artifacts"] = missing_artifacts

    if status_val == "completed" and missing_artifacts:
        errors.append(
            f"Honesty gate violation: status='completed' but {len(missing_artifacts)} declared artifact(s) "
            f"are missing or empty: {', '.join(missing_artifacts[:5])}"
        )

    status = "errors" if errors else ("warnings" if warnings else "ok")
    return {
        "gate": "verify-result",
        "status": status,
        "errors": errors,
        "warnings": warnings,
        "checks": checks,
    }


def main(argv: Optional[Sequence[str]] = None) -> int:
    parser = argparse.ArgumentParser(description="XRD Figure Self-Audit & Lightweight QA CLI (R2)")
    sub = parser.add_subparsers(dest="command", required=True)

    p_data = sub.add_parser("verify-data", help="Verify raw XRD scan parity, peak 2theta, and Bragg d-spacing")
    p_data.add_argument("--spec", required=True, help="Path to XRD render_manifest.json or spec JSON")
    p_data.add_argument("--raw-dir", help="Optional directory containing raw XRD scan files")
    p_data.add_argument("--base-dir", help="Optional base directory for relative paths")
    p_data.add_argument("--peak-tol", type=float, default=0.08, help="Max 2theta peak deviation in deg (default: 0.08)")
    p_data.add_argument("--d-tol", type=float, default=0.02, help="Max Bragg d-spacing deviation in Å (default: 0.02)")
    p_data.add_argument("-o", "--output", help="Optional JSON report output path")
    p_data.add_argument("--strict", action="store_true", help="Exit 1 when errors are present")

    p_fig = sub.add_parser("verify-figure", help="Verify SVG, PNG, and optional manifest (stacked offsets, PDF sticks, (hkl))")
    p_fig.add_argument("--spec", help="Optional path to render_manifest.json or spec JSON")
    p_fig.add_argument("--svg", help="Optional path to editable SVG figure")
    p_fig.add_argument("--png", help="Optional path to >=300 DPI (target 600 DPI) PNG figure")
    p_fig.add_argument("--min-font-pt", type=float, default=8.5, help="Minimum SVG secondary font size in pt (default: 8.5)")
    p_fig.add_argument("--min-dpi", type=float, default=295.0, help="Minimum PNG DPI (default: 295.0)")
    p_fig.add_argument("-o", "--output", help="Optional JSON report output path")
    p_fig.add_argument("--strict", action="store_true", help="Exit 1 when errors are present")

    p_res = sub.add_parser("verify-result", help="Verify result.json contract, provenance, and honesty gate")
    p_res.add_argument("--result", required=True, help="Path to result.json")
    p_res.add_argument("--base-dir", help="Optional base directory for resolving relative paths")
    p_res.add_argument("--contract", help="Optional native output_contract or case.json path")
    p_res.add_argument("-o", "--output", help="Optional JSON report output path")
    p_res.add_argument("--strict", action="store_true", help="Exit 1 when errors are present")

    args = parser.parse_args(argv)

    if args.command == "verify-data":
        report = cmd_verify_data(args)
    elif args.command == "verify-figure":
        report = cmd_verify_figure(args)
    else:
        report = cmd_verify_result(args)

    payload = json.dumps(report, indent=2, ensure_ascii=False)
    if args.output:
        out_p = Path(args.output)
        out_p.parent.mkdir(parents=True, exist_ok=True)
        out_p.write_text(payload + "\n", encoding="utf-8")
    print(payload)

    if args.strict and report["errors"]:
        return 1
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
