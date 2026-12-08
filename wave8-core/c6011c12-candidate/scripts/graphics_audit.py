#!/usr/bin/env python3
"""Pure Python 3.9+ stdlib 3-gate audit CLI for scientific figure series unification (G01).

Subcommands:
  1. inspect-figure  Verify PNG/SVG/PDF geometry, DPI >= 300, non-blank render, clipping & SHA-256.
  2. verify-series   Cross-figure series consistency (palette, typography hierarchy, markers,
                     linestyles, legend fidelity, panel labels, axis ticks, asset reuse,
                     optional data-to-plot numerical parity, and optional rendered visual QA).
  3. verify-result   Validate result.json contract, directory-prefixed relative POSIX sources
                     with 64-hex SHA-256, structured typed uncertainties, and honesty gate.

Exit codes:
  0 = all checks passed
  1 = one or more audit violations detected
  2 = I/O, usage, or parse error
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
from typing import Any, Dict, List, Optional, Set, Tuple

HEX64_RE = re.compile(r"^[0-9a-fA-F]{64}$")
HEX_COLOR_RE = re.compile(r"#[0-9a-fA-F]{6}\b")
NUM_UNIT_RE = re.compile(r"^\s*([+-]?(?:\d+\.?\d*|\.\d+)(?:[eE][+-]?\d+)?)\s*([a-zA-Z%]*)\s*$")
PNG_SIGNATURE = b"\x89PNG\r\n\x1a\n"

MISSING_TOKENS: Set[str] = {
    "",
    "na",
    "n/a",
    "nan",
    "null",
    "none",
    "nd",
    "n.d.",
    "not detected",
    "not measured",
    "missing",
    "blq",
    "<lod",
    "below_lod",
    "-999",
    "-9999",
    "9999",
}

VALID_STATUSES: Set[str] = {"completed", "partial", "insufficient_evidence", "failed"}
VALID_SEVERITIES: Set[str] = {"info", "low", "medium", "high", "blocking", "critical"}
BLOCKING_SEVERITIES: Set[str] = {"blocking", "critical", "high"}
BLOCKING_UNCERTAINTY_CATEGORIES: Set[str] = {
    "missing_input",
    "missing_asset",
    "missing_data",
    "missing_style_rule",
    "renderer_unavailable",
    "corrupt_input",
}
VALID_ERROR_BAR_TYPES: Set[str] = {
    "sd",
    "std",
    "se",
    "sem",
    "ci95",
    "ci90",
    "ci99",
    "iqr",
    "mad",
    "range",
    "min_max",
    "none",
}
SVG_DRAWABLE_TAGS: Set[str] = {
    "path",
    "rect",
    "circle",
    "ellipse",
    "line",
    "polyline",
    "polygon",
    "text",
    "image",
    "use",
}


def sha256_file(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as fh:
        for chunk in iter(lambda: fh.read(65536), b""):
            h.update(chunk)
    return h.hexdigest()


def is_portable_relative_posix_path(raw_path: Any, *, require_dir_prefix: bool = False) -> Tuple[bool, Optional[str]]:
    """Check portable relative POSIX path (forward slashes only, no leading /, no ..)."""
    if not isinstance(raw_path, str) or not raw_path.strip():
        return False, "empty_path"
    p = raw_path.strip()
    if "\\" in p:
        return False, "backslash_not_posix"
    if p.startswith("/") or "://" in p or re.match(r"^[A-Za-z]:/", p):
        return False, "absolute_or_uri_path"
    parts = p.split("/")
    if any(part in ("", ".", "..") for part in parts):
        return False, "unsafe_path_segment"
    if require_dir_prefix and len(parts) < 2:
        return False, "missing_directory_prefix"
    return True, None


def is_missing_token(val: Any) -> bool:
    if val is None:
        return True
    s = str(val).strip().lower()
    if s in MISSING_TOKENS:
        return True
    if s.startswith("<") and len(s) > 1:
        return True
    return False


def try_float(val: Any) -> Optional[float]:
    if val is None or isinstance(val, bool):
        return None
    if isinstance(val, (int, float)):
        f = float(val)
        return None if (math.isnan(f) or math.isinf(f)) else f
    s = str(val).strip()
    if is_missing_token(s):
        return None
    try:
        f = float(s)
        return None if (math.isnan(f) or math.isinf(f)) else f
    except ValueError:
        return None


def write_report(report: Dict[str, Any], output_path: Optional[str]) -> None:
    payload = json.dumps(report, indent=2, ensure_ascii=False)
    if output_path:
        out = Path(output_path)
        out.parent.mkdir(parents=True, exist_ok=True)
        out.write_text(payload + "\n", encoding="utf-8")
    else:
        print(payload)


# ---------------------------------------------------------------------------
# Gate 1: inspect-figure (PNG / SVG / PDF)
# ---------------------------------------------------------------------------

def _paeth_predictor(a: int, b: int, c: int) -> int:
    p = a + b - c
    pa, pb, pc = abs(p - a), abs(p - b), abs(p - c)
    if pa <= pb and pa <= pc:
        return a
    return b if pb <= pc else c


def _unfilter_png_scanlines(
    raw: bytes, width: int, height: int, channels: int, bit_depth: int
) -> List[bytes]:
    stride = (width * channels * bit_depth + 7) // 8
    bpp = max(1, (channels * bit_depth + 7) // 8)
    expected = height * (1 + stride)
    if len(raw) < expected:
        raise ValueError(f"Truncated IDAT payload: expected >= {expected} bytes, got {len(raw)}")
    rows: List[bytes] = []
    prev = bytes(stride)
    offset = 0
    for _ in range(height):
        ftype = raw[offset]
        offset += 1
        scan = raw[offset : offset + stride]
        offset += stride
        cur = bytearray(stride)
        if ftype == 0:
            cur[:] = scan
        elif ftype == 1:
            for i in range(stride):
                left = cur[i - bpp] if i >= bpp else 0
                cur[i] = (scan[i] + left) & 0xFF
        elif ftype == 2:
            for i in range(stride):
                cur[i] = (scan[i] + prev[i]) & 0xFF
        elif ftype == 3:
            for i in range(stride):
                left = cur[i - bpp] if i >= bpp else 0
                cur[i] = (scan[i] + ((left + prev[i]) >> 1)) & 0xFF
        elif ftype == 4:
            for i in range(stride):
                left = cur[i - bpp] if i >= bpp else 0
                up_left = prev[i - bpp] if i >= bpp else 0
                cur[i] = (scan[i] + _paeth_predictor(left, prev[i], up_left)) & 0xFF
        else:
            raise ValueError(f"Unsupported PNG filter type: {ftype}")
        prev = bytes(cur)
        rows.append(prev)
    return rows


def _optional_pillow_dpi(path: Optional[Path]) -> Tuple[Optional[float], Optional[float]]:
    if path is None:
        return None, None
    try:
        from PIL import Image  # type: ignore

        with Image.open(path) as img:
            dpi = img.info.get("dpi")
            if isinstance(dpi, (tuple, list)) and len(dpi) == 2:
                return round(float(dpi[0]), 2), round(float(dpi[1]), 2)
    except Exception:
        return None, None
    return None, None


def _inspect_png(
    data: bytes,
    min_width: int,
    min_height: int,
    min_dpi: float,
    max_aspect_ratio: float,
    *,
    strict_clipping: bool = False,
    file_path: Optional[Path] = None,
) -> Tuple[Dict[str, Any], List[Dict[str, Any]], List[str]]:
    violations: List[Dict[str, Any]] = []
    warnings: List[str] = []
    meta: Dict[str, Any] = {"format": "png"}

    if len(data) < 24 or data[:8] != PNG_SIGNATURE:
        violations.append({"code": "invalid_png_signature", "message": "Missing or corrupt PNG signature."})
        return meta, violations, warnings

    pos = 8
    ihdr_seen = False
    iend_seen = False
    idat_parts: List[bytes] = []
    dpi_x: Optional[float] = None
    dpi_y: Optional[float] = None
    width = height = bit_depth = color_type = compression = filter_method = interlace = 0

    while pos + 8 <= len(data):
        length, ctype = struct.unpack(">I4s", data[pos : pos + 8])
        pos += 8
        if pos + length + 4 > len(data):
            violations.append({"code": "truncated_png_chunk", "message": f"Chunk {ctype!r} extends past EOF."})
            return meta, violations, warnings
        cdata = data[pos : pos + length]
        pos += length + 4

        if ctype == b"IHDR":
            if length != 13:
                violations.append({"code": "invalid_ihdr", "message": f"IHDR length {length} != 13."})
                return meta, violations, warnings
            width, height, bit_depth, color_type, compression, filter_method, interlace = struct.unpack(
                ">IIBBBBB", cdata
            )
            ihdr_seen = True
        elif ctype == b"pHYs" and length == 9:
            ppu_x, ppu_y, unit = struct.unpack(">IIB", cdata)
            if unit == 1 and ppu_x > 0 and ppu_y > 0:
                dpi_x = round(ppu_x * 0.0254, 2)
                dpi_y = round(ppu_y * 0.0254, 2)
        elif ctype == b"IDAT":
            idat_parts.append(cdata)
        elif ctype == b"IEND":
            iend_seen = True
            break

    if dpi_x is None or dpi_y is None:
        pil_x, pil_y = _optional_pillow_dpi(file_path)
        if pil_x and pil_y:
            dpi_x, dpi_y = pil_x, pil_y

    if not ihdr_seen:
        violations.append({"code": "missing_ihdr", "message": "PNG missing IHDR chunk."})
        return meta, violations, warnings
    if not idat_parts:
        violations.append({"code": "missing_idat", "message": "PNG contains no IDAT chunks."})
        return meta, violations, warnings
    if not iend_seen:
        warnings.append("PNG missing IEND terminator chunk.")

    color_channels = {0: 1, 2: 3, 3: 1, 4: 2, 6: 4}
    channels = color_channels.get(color_type)
    aspect_ratio = round(max(width, height) / max(1, min(width, height)), 4) if width > 0 and height > 0 else 0.0
    meta.update(
        {
            "width": width,
            "height": height,
            "bit_depth": bit_depth,
            "color_type": color_type,
            "channels": channels,
            "interlace": interlace,
            "aspect_ratio": aspect_ratio,
            "dpi_x": dpi_x,
            "dpi_y": dpi_y,
        }
    )

    if width <= 0 or height <= 0 or channels is None or compression != 0 or filter_method != 0:
        violations.append({"code": "invalid_ihdr_values", "message": "Invalid IHDR dimensions or color/filter config."})
        return meta, violations, warnings

    if width < min_width or height < min_height:
        violations.append(
            {
                "code": "low_resolution",
                "message": f"PNG resolution {width}x{height} below minimum {min_width}x{min_height}.",
            }
        )
    if aspect_ratio > max_aspect_ratio:
        violations.append(
            {
                "code": "extreme_aspect_ratio",
                "message": f"Aspect ratio {aspect_ratio} exceeds max {max_aspect_ratio}.",
            }
        )
    if dpi_x is not None and dpi_y is not None:
        if min(dpi_x, dpi_y) < min_dpi - 0.5:
            violations.append(
                {
                    "code": "low_dpi",
                    "message": f"PNG DPI ({dpi_x}x{dpi_y}) below minimum {min_dpi}.",
                }
            )
    else:
        warnings.append("PNG has no pHYs DPI metadata; verify physical print resolution >= 300 DPI.")

    try:
        raw = zlib.decompress(b"".join(idat_parts))
    except zlib.error as exc:
        violations.append({"code": "corrupt_idat", "message": f"Failed to decompress IDAT: {exc}"})
        return meta, violations, warnings

    if interlace == 0:
        try:
            rows = _unfilter_png_scanlines(raw, width, height, channels, bit_depth)
        except ValueError as exc:
            violations.append({"code": "corrupt_scanlines", "message": str(exc)})
            return meta, violations, warnings

        bpp = max(1, (channels * bit_depth + 7) // 8)
        step_y = max(1, height // 128)
        step_x = max(1, width // 128)
        bg_pixel = rows[0][:bpp]
        unique_pixels: Set[bytes] = set()
        sampled = 0
        non_bg = 0

        for y in range(0, height, step_y):
            row = rows[y]
            for x in range(0, width, step_x):
                px = row[x * bpp : (x + 1) * bpp]
                sampled += 1
                if px != bg_pixel:
                    non_bg += 1
                if len(unique_pixels) < 256:
                    unique_pixels.add(px)

        non_bg_fraction = round(non_bg / max(1, sampled), 6)
        is_blank = len(unique_pixels) <= 1 or non_bg_fraction < 0.001

        border_total = 0
        border_non_bg = 0
        for x in range(0, width, max(1, width // 128)):
            for y in (0, height - 1):
                border_total += 1
                if rows[y][x * bpp : (x + 1) * bpp] != bg_pixel:
                    border_non_bg += 1
        for y in range(0, height, max(1, height // 128)):
            for x in (0, width - 1):
                border_total += 1
                if rows[y][x * bpp : (x + 1) * bpp] != bg_pixel:
                    border_non_bg += 1
        border_non_bg_frac = round(border_non_bg / max(1, border_total), 4)

        meta.update(
            {
                "sampled_pixels": sampled,
                "unique_pixel_samples": len(unique_pixels),
                "non_background_fraction": non_bg_fraction,
                "border_non_background_fraction": border_non_bg_frac,
                "is_blank": is_blank,
            }
        )
        if is_blank:
            violations.append(
                {
                    "code": "blank_render",
                    "message": f"PNG appears blank (unique_samples={len(unique_pixels)}, non_bg={non_bg_fraction}).",
                }
            )
        if border_non_bg_frac > 0.35:
            msg = f"High non-background pixel fraction on outer border ({border_non_bg_frac}); possible clipping."
            if strict_clipping:
                violations.append({"code": "border_clipping", "message": msg})
            else:
                warnings.append(msg)
    else:
        unique_bytes = len(set(raw[:65536]))
        is_blank = len(raw) == 0 or unique_bytes <= 2
        meta.update({"unique_byte_samples": unique_bytes, "is_blank": is_blank})
        if is_blank:
            violations.append({"code": "blank_render", "message": "Interlaced PNG payload appears blank."})

    return meta, violations, warnings


def _parse_svg_length_px(raw: Optional[str]) -> Optional[float]:
    if not raw:
        return None
    m = NUM_UNIT_RE.match(raw)
    if not m:
        return None
    val = float(m.group(1))
    unit = m.group(2).lower()
    factors = {"": 1.0, "px": 1.0, "pt": 96.0 / 72.0, "in": 96.0, "cm": 96.0 / 2.54, "mm": 96.0 / 25.4}
    return round(val * factors[unit], 3) if unit in factors else None


def _parse_font_size_pt(raw: str) -> Optional[float]:
    m = NUM_UNIT_RE.match(raw)
    if not m:
        return None
    val = float(m.group(1))
    unit = m.group(2).lower()
    if unit in ("", "pt"):
        return val
    if unit == "px":
        return round(val * 72.0 / 96.0, 2)
    return None


def _inspect_svg(
    data: bytes,
    min_width: int,
    min_height: int,
    min_font_pt: float,
    max_aspect_ratio: float,
) -> Tuple[Dict[str, Any], List[Dict[str, Any]], List[str]]:
    violations: List[Dict[str, Any]] = []
    warnings: List[str] = []
    meta: Dict[str, Any] = {"format": "svg"}

    try:
        root = ET.fromstring(data.decode("utf-8"))
    except (UnicodeDecodeError, ET.ParseError) as exc:
        violations.append({"code": "corrupt_svg", "message": f"Invalid SVG XML: {exc}"})
        return meta, violations, warnings

    local_root = root.tag.split("}")[-1].lower()
    if local_root != "svg":
        violations.append({"code": "invalid_svg_root", "message": f"Root is <{local_root}>, expected <svg>."})
        return meta, violations, warnings

    width = _parse_svg_length_px(root.attrib.get("width"))
    height = _parse_svg_length_px(root.attrib.get("height"))
    viewbox_raw = root.attrib.get("viewBox") or root.attrib.get("viewbox")
    if (width is None or height is None) and viewbox_raw:
        parts = re.split(r"[\s,]+", viewbox_raw.strip())
        if len(parts) == 4:
            vb_w, vb_h = try_float(parts[2]), try_float(parts[3])
            if width is None and vb_w is not None:
                width = vb_w
            if height is None and vb_h is not None:
                height = vb_h

    drawable_count = 0
    text_elements = 0
    small_fonts: List[Dict[str, Any]] = []
    colors: Set[str] = set()
    text_positions: List[Tuple[float, float, str]] = []

    for elem in root.iter():
        tag = elem.tag.split("}")[-1].lower()
        if tag in SVG_DRAWABLE_TAGS:
            drawable_count += 1
        if tag in ("text", "tspan"):
            text_elements += 1
            fs_raw = elem.attrib.get("font-size")
            if not fs_raw and "style" in elem.attrib:
                m = re.search(r"font-size\s*:\s*([^;]+)", elem.attrib["style"], flags=re.IGNORECASE)
                if m:
                    fs_raw = m.group(1).strip()
            if fs_raw:
                pt = _parse_font_size_pt(fs_raw)
                if pt is not None and pt < min_font_pt:
                    small_fonts.append({"raw": fs_raw, "pt": pt, "text": (elem.text or "").strip()[:40]})
            if tag == "text":
                tx = _parse_svg_length_px(elem.attrib.get("x"))
                ty = _parse_svg_length_px(elem.attrib.get("y"))
                txt = (elem.text or "").strip()
                if tx is not None and ty is not None and txt:
                    text_positions.append((tx, ty, txt[:30]))
        for attr in ("fill", "stroke", "style"):
            val = elem.attrib.get(attr)
            if val:
                for hx in HEX_COLOR_RE.findall(val):
                    colors.add(hx.lower())

    overlaps: List[Dict[str, Any]] = []
    for i in range(len(text_positions)):
        for j in range(i + 1, len(text_positions)):
            x1, y1, t1 = text_positions[i]
            x2, y2, t2 = text_positions[j]
            if abs(x1 - x2) <= 2.0 and abs(y1 - y2) <= 2.0:
                overlaps.append({"a": t1, "b": t2, "x": x1, "y": y1})

    aspect_ratio = (
        round(max(width, height) / max(1e-6, min(width, height)), 4)
        if width and height and width > 0 and height > 0
        else 0.0
    )
    meta.update(
        {
            "width": width,
            "height": height,
            "viewBox": viewbox_raw,
            "aspect_ratio": aspect_ratio,
            "drawable_count": drawable_count,
            "text_elements": text_elements,
            "palette_hex": sorted(colors),
            "small_fonts": small_fonts,
            "overlapping_text_pairs": overlaps,
        }
    )

    if drawable_count == 0:
        violations.append({"code": "blank_svg", "message": "SVG contains zero drawable elements."})
    if width is None or height is None or width <= 0 or height <= 0:
        violations.append({"code": "missing_svg_dimensions", "message": "SVG missing valid width/height or viewBox."})
    else:
        if width < min_width or height < min_height:
            violations.append(
                {"code": "low_resolution", "message": f"SVG {width}x{height} below minimum {min_width}x{min_height}."}
            )
        if aspect_ratio > max_aspect_ratio:
            violations.append(
                {"code": "extreme_aspect_ratio", "message": f"SVG aspect ratio {aspect_ratio} > {max_aspect_ratio}."}
            )
    if small_fonts:
        violations.append(
            {
                "code": "illegible_font_size",
                "message": f"Found {len(small_fonts)} SVG text element(s) below {min_font_pt} pt.",
                "details": small_fonts[:10],
            }
        )
    if overlaps:
        violations.append(
            {
                "code": "overlapping_svg_text",
                "message": f"Found {len(overlaps)} colliding SVG text element pair(s).",
                "details": overlaps[:5],
            }
        )
    return meta, violations, warnings


def _inspect_pdf(data: bytes, max_aspect_ratio: float) -> Tuple[Dict[str, Any], List[Dict[str, Any]], List[str]]:
    violations: List[Dict[str, Any]] = []
    warnings: List[str] = []
    meta: Dict[str, Any] = {"format": "pdf"}

    if not data.startswith(b"%PDF-"):
        violations.append({"code": "invalid_pdf_header", "message": "File does not start with %PDF-."})
        return meta, violations, warnings
    if b"%%EOF" not in data[-2048:] and b"%%EOF" not in data:
        violations.append({"code": "missing_pdf_eof", "message": "PDF missing %%EOF trailer."})

    version_m = re.match(rb"%PDF-(\d+\.\d+)", data[:16])
    version = version_m.group(1).decode("ascii") if version_m else "unknown"
    page_count = len(re.findall(rb"/Type\s*/Page(?!s)\b", data))
    mb_m = re.search(
        rb"/MediaBox\s*\[\s*([+-]?[\d.]+)\s+([+-]?[\d.]+)\s+([+-]?[\d.]+)\s+([+-]?[\d.]+)\s*\]",
        data,
    )
    width_pt = height_pt = None
    aspect_ratio = 0.0
    if mb_m:
        x0, y0, x1, y1 = (float(mb_m.group(i)) for i in range(1, 5))
        width_pt, height_pt = round(abs(x1 - x0), 2), round(abs(y1 - y0), 2)
        if width_pt > 0 and height_pt > 0:
            aspect_ratio = round(max(width_pt, height_pt) / min(width_pt, height_pt), 4)

    streams = re.findall(rb"stream\r?\n(.*?)\r?\nendstream", data, flags=re.DOTALL)
    non_empty_streams = sum(1 for s in streams if len(s.strip()) > 0)
    meta.update(
        {
            "pdf_version": version,
            "page_count": page_count,
            "width_pt": width_pt,
            "height_pt": height_pt,
            "aspect_ratio": aspect_ratio,
            "non_empty_streams": non_empty_streams,
        }
    )
    if page_count == 0:
        violations.append({"code": "zero_pdf_pages", "message": "PDF contains zero /Type /Page objects."})
    if non_empty_streams == 0:
        violations.append({"code": "blank_pdf", "message": "PDF contains no non-empty content streams."})
    if width_pt is None or height_pt is None or width_pt <= 0 or height_pt <= 0:
        warnings.append("PDF /MediaBox not found or invalid.")
    elif aspect_ratio > max_aspect_ratio:
        violations.append(
            {"code": "extreme_aspect_ratio", "message": f"PDF aspect ratio {aspect_ratio} > {max_aspect_ratio}."}
        )
    return meta, violations, warnings


def _inspect_figure_file(
    path: Path,
    *,
    min_width: int,
    min_height: int,
    min_dpi: float,
    min_font_pt: float,
    max_aspect_ratio: float,
    strict_clipping: bool = False,
) -> Tuple[Dict[str, Any], List[Dict[str, Any]], List[str], int, str]:
    size_bytes = path.stat().st_size
    if size_bytes == 0:
        return (
            {"format": path.suffix.lower().lstrip(".") or "unknown"},
            [{"code": "empty_file", "message": "Figure file is 0 bytes."}],
            [],
            0,
            hashlib.sha256(b"").hexdigest(),
        )
    data = path.read_bytes()
    digest = hashlib.sha256(data).hexdigest()
    ext = path.suffix.lower()
    if ext == ".png" or (ext == "" and data.startswith(PNG_SIGNATURE)):
        meta, violations, warnings = _inspect_png(
            data, min_width, min_height, min_dpi, max_aspect_ratio, strict_clipping=strict_clipping, file_path=path
        )
    elif ext == ".svg":
        meta, violations, warnings = _inspect_svg(data, min_width, min_height, min_font_pt, max_aspect_ratio)
    elif ext == ".pdf" or (ext == "" and data.startswith(b"%PDF-")):
        meta, violations, warnings = _inspect_pdf(data, max_aspect_ratio)
    else:
        meta = {"format": ext or "unknown"}
        violations = [{"code": "unsupported_format", "message": f"Unsupported figure format: {ext or 'unknown'}"}]
        warnings = []
    return meta, violations, warnings, size_bytes, digest


def cmd_inspect_figure(args: argparse.Namespace) -> int:
    path = Path(args.path)
    if not path.is_file():
        write_report(
            {
                "command": "inspect-figure",
                "ok": False,
                "error": f"File not found: {path}",
                "violations": [{"code": "file_not_found", "message": f"File not found: {path}"}],
            },
            args.output,
        )
        return 2

    meta, violations, warnings, size_bytes, digest = _inspect_figure_file(
        path,
        min_width=args.min_width,
        min_height=args.min_height,
        min_dpi=args.min_dpi,
        min_font_pt=args.min_font_pt,
        max_aspect_ratio=args.max_aspect_ratio,
        strict_clipping=args.strict_clipping,
    )
    report = {
        "command": "inspect-figure",
        "path": str(path),
        "size_bytes": size_bytes,
        "sha256": digest,
        "metadata": meta,
        "ok": len(violations) == 0,
        "violations": violations,
        "warnings": warnings,
    }
    write_report(report, args.output)
    return 0 if report["ok"] else 1


# ---------------------------------------------------------------------------
# Gate 2: verify-series (Cross-figure consistency + Data parity + Visual QA)
# ---------------------------------------------------------------------------

def _load_tabular_data(path: Path) -> Tuple[List[str], List[Dict[str, Any]]]:
    ext = path.suffix.lower()
    if ext == ".json":
        obj = json.loads(path.read_text(encoding="utf-8"))
        if isinstance(obj, list):
            rows = [r for r in obj if isinstance(r, dict)]
        elif isinstance(obj, dict) and isinstance(obj.get("rows"), list):
            rows = [r for r in obj["rows"] if isinstance(r, dict)]
        else:
            raise ValueError("JSON data must be a list of objects or an object with a 'rows' list.")
        headers: List[str] = []
        for r in rows:
            for k in r.keys():
                if k not in headers:
                    headers.append(str(k))
        return headers, rows
    delimiter = "\t" if ext == ".tsv" else ","
    with path.open("r", encoding="utf-8-sig", newline="") as fh:
        reader = csv.DictReader(fh, delimiter=delimiter)
        headers = list(reader.fieldnames or [])
        rows = [dict(r) for r in reader]
    return headers, rows


def _extract_palette_set(style_cfg: Dict[str, Any]) -> Set[str]:
    out: Set[str] = set()
    pal = style_cfg.get("palette")
    if isinstance(pal, list):
        out.update(c.strip().lower() for c in pal if isinstance(c, str))
    elif isinstance(pal, dict):
        out.update(c.strip().lower() for c in pal.values() if isinstance(c, str))
    return out


def _extract_font_set(style_cfg: Dict[str, Any]) -> Set[str]:
    out: Set[str] = set()
    if isinstance(style_cfg.get("font_family"), str):
        out.add(style_cfg["font_family"].strip().lower())
    for f in style_cfg.get("allowed_fonts") or []:
        if isinstance(f, str):
            out.add(f.strip().lower())
    typo = style_cfg.get("typography")
    if isinstance(typo, dict):
        if isinstance(typo.get("font_family"), str):
            out.add(typo["font_family"].strip().lower())
        for f in typo.get("allowed_fonts") or []:
            if isinstance(f, str):
                out.add(f.strip().lower())
    return out


def _check_style_config_integrity(
    style_cfg: Dict[str, Any], min_font_pt: float, min_dpi: float
) -> List[Dict[str, Any]]:
    violations: List[Dict[str, Any]] = []
    typo = style_cfg.get("typography")
    if isinstance(typo, dict):
        cfg_min = try_float(typo.get("min_font_pt"))
        if cfg_min is not None and cfg_min < min_font_pt:
            violations.append(
                {"code": "illegible_font_size", "message": f"style_config min_font_pt={cfg_min} < {min_font_pt}."}
            )
        sizes = typo.get("sizes_pt")
        if isinstance(sizes, dict):
            for role, raw_sz in sizes.items():
                sz = try_float(raw_sz)
                if sz is not None and sz < min_font_pt:
                    violations.append(
                        {
                            "code": "illegible_font_size",
                            "message": f"style_config typography.sizes_pt.{role}={sz} pt < {min_font_pt} pt.",
                        }
                    )
            title_sz = try_float(sizes.get("title"))
            axis_sz = try_float(sizes.get("axis_label"))
            tick_sz = try_float(sizes.get("tick_label"))
            if title_sz is not None and axis_sz is not None and title_sz < axis_sz:
                violations.append(
                    {
                        "code": "font_hierarchy_violation",
                        "message": f"Title font ({title_sz} pt) smaller than axis_label ({axis_sz} pt).",
                    }
                )
            if axis_sz is not None and tick_sz is not None and axis_sz < tick_sz:
                violations.append(
                    {
                        "code": "font_hierarchy_violation",
                        "message": f"axis_label font ({axis_sz} pt) smaller than tick_label ({tick_sz} pt).",
                    }
                )
    layout = style_cfg.get("layout")
    if isinstance(layout, dict) and "dpi" in layout:
        cfg_dpi = try_float(layout.get("dpi"))
        if cfg_dpi is not None and cfg_dpi < min_dpi:
            violations.append(
                {"code": "low_dpi", "message": f"style_config layout.dpi={cfg_dpi} < minimum {min_dpi}."}
            )
    return violations


def cmd_verify_series(args: argparse.Namespace) -> int:
    spec_path = Path(args.spec)
    style_path = Path(args.style_config)
    if not spec_path.is_file() or not style_path.is_file():
        write_report(
            {"command": "verify-series", "ok": False, "error": "Spec or style_config file not found."},
            args.output,
        )
        return 2

    try:
        spec = json.loads(spec_path.read_text(encoding="utf-8"))
        style_cfg = json.loads(style_path.read_text(encoding="utf-8"))
        headers: List[str] = []
        rows: List[Dict[str, Any]] = []
        data_sha256: Optional[str] = None
        if args.data:
            data_path = Path(args.data)
            if not data_path.is_file():
                write_report(
                    {"command": "verify-series", "ok": False, "error": f"Data file not found: {data_path}"},
                    args.output,
                )
                return 2
            headers, rows = _load_tabular_data(data_path)
            data_sha256 = sha256_file(data_path)
    except (OSError, json.JSONDecodeError, ValueError) as exc:
        write_report({"command": "verify-series", "ok": False, "error": str(exc)}, args.output)
        return 2

    violations: List[Dict[str, Any]] = []
    warnings: List[str] = []
    tol = float(args.tol)

    # A. Style config integrity
    violations.extend(_check_style_config_integrity(style_cfg, float(args.min_font_pt), float(args.min_dpi)))

    # B. Data-to-plot numerical parity & series-level unit/error-bar/style checks
    series_list = spec.get("series") if isinstance(spec.get("series"), list) else []
    checked_points = 0
    metric_units: Dict[str, str] = {}
    max_plotted_y: Optional[float] = None
    min_plotted_y: Optional[float] = None
    locked_series_styles = style_cfg.get("series_styles") if isinstance(style_cfg.get("series_styles"), dict) else {}

    for s_idx, series in enumerate(series_list):
        if not isinstance(series, dict):
            violations.append({"code": "invalid_series_entry", "message": f"Series index {s_idx} is not an object."})
            continue
        sname = str(series.get("name") or series.get("id") or f"series_{s_idx}")
        y_col = series.get("y_column") or series.get("value_column")
        declared_unit = series.get("unit")

        # Cross-series unit consistency for shared metric column
        if isinstance(y_col, str) and isinstance(declared_unit, str) and declared_unit.strip():
            prev_u = metric_units.get(y_col)
            if prev_u is None:
                metric_units[y_col] = declared_unit.strip()
            elif prev_u != declared_unit.strip():
                violations.append(
                    {
                        "code": "cross_series_unit_mismatch",
                        "series": sname,
                        "message": f"Metric '{y_col}' has inconsistent units '{declared_unit}' vs '{prev_u}'.",
                    }
                )

        # Series token consistency against locked style_config.series_styles
        if sname in locked_series_styles and isinstance(locked_series_styles[sname], dict):
            ref_st = locked_series_styles[sname]
            for tok in ("color", "marker", "linestyle"):
                if tok in series and tok in ref_st:
                    if str(series[tok]).strip().lower() != str(ref_st[tok]).strip().lower():
                        violations.append(
                            {
                                "code": "series_style_drift",
                                "series": sname,
                                "token": tok,
                                "message": f"Series '{sname}' {tok}={series[tok]!r} != locked {ref_st[tok]!r}.",
                            }
                        )

        points = series.get("points") if isinstance(series.get("points"), list) else []
        for pt in points:
            if isinstance(pt, dict):
                yv = try_float(pt.get("y") if "y" in pt else pt.get("value"))
                ev = try_float(pt.get("error")) or 0.0
                if yv is not None:
                    hi, lo = yv + abs(ev), yv - abs(ev)
                    max_plotted_y = hi if max_plotted_y is None else max(max_plotted_y, hi)
                    min_plotted_y = lo if min_plotted_y is None else min(min_plotted_y, lo)

        if args.data:
            x_col = series.get("x_column") or series.get("key_column")
            unit_col = series.get("unit_column") or (
                "unit" if "unit" in headers else ("units" if "units" in headers else None)
            )
            filter_col = series.get("group_column")
            filter_val = series.get("group_value")

            if not x_col or x_col not in headers:
                violations.append(
                    {"code": "missing_x_column", "series": sname, "message": f"x_column '{x_col}' not in raw data."}
                )
                continue
            if not y_col or y_col not in headers:
                violations.append(
                    {"code": "missing_y_column", "series": sname, "message": f"y_column '{y_col}' not in raw data."}
                )
                continue

            scoped_rows = rows
            if filter_col and filter_val is not None:
                scoped_rows = [r for r in rows if str(r.get(filter_col, "")).strip() == str(filter_val).strip()]

            by_key: Dict[str, List[Dict[str, Any]]] = {}
            valid_raw_count = 0
            raw_units: Set[str] = set()
            for r in scoped_rows:
                k = str(r.get(x_col, "")).strip()
                by_key.setdefault(k, []).append(r)
                if try_float(r.get(y_col)) is not None:
                    valid_raw_count += 1
                if unit_col and r.get(unit_col) is not None and str(r.get(unit_col)).strip():
                    raw_units.add(str(r.get(unit_col)).strip())

            if not isinstance(declared_unit, str) or not declared_unit.strip():
                violations.append(
                    {"code": "missing_unit", "series": sname, "message": f"Series '{sname}' missing explicit unit."}
                )
            elif raw_units and declared_unit.strip() not in raw_units:
                violations.append(
                    {
                        "code": "unit_mismatch",
                        "series": sname,
                        "message": f"Series '{sname}' unit '{declared_unit}' != raw units {sorted(raw_units)}.",
                    }
                )

            if "n" in series and series["n"] is not None:
                declared_n = series["n"]
                if not isinstance(declared_n, int) or declared_n != valid_raw_count:
                    violations.append(
                        {
                            "code": "sample_size_mismatch",
                            "series": sname,
                            "message": f"Series '{sname}' n={declared_n} != raw valid count {valid_raw_count}.",
                        }
                    )

            has_error_values = any(
                isinstance(pt, dict)
                and any(k in pt and pt[k] is not None for k in ("error", "yerr", "error_low", "error_high"))
                for pt in points
            )
            err_def = series.get("error_bar")
            err_col: Optional[str] = None
            if isinstance(err_def, dict):
                err_type = str(err_def.get("type", "")).strip().lower()
                err_col = err_def.get("column")
            elif isinstance(err_def, str):
                err_type = err_def.strip().lower()
            else:
                err_type = ""

            if has_error_values and (not err_type or err_type == "none" or err_type not in VALID_ERROR_BAR_TYPES):
                violations.append(
                    {
                        "code": "ambiguous_error_bar",
                        "series": sname,
                        "message": f"Series '{sname}' plots error bars without valid error_bar type.",
                    }
                )

            for p_idx, pt in enumerate(points):
                if not isinstance(pt, dict):
                    violations.append(
                        {"code": "invalid_point", "series": sname, "message": f"Point {p_idx} is not an object."}
                    )
                    continue
                checked_points += 1
                x_val = pt.get("x") if "x" in pt else pt.get("key")
                y_val = pt.get("y") if "y" in pt else pt.get("value")
                k = str(x_val).strip() if x_val is not None else ""
                matched_rows = by_key.get(k, [])
                if not matched_rows:
                    violations.append(
                        {
                            "code": "fabricated_point",
                            "series": sname,
                            "x": x_val,
                            "message": f"Plotted point x={x_val!r} in '{sname}' does not exist in raw data.",
                        }
                    )
                    continue

                raw_cell = matched_rows[0].get(y_col)
                raw_num = try_float(raw_cell)
                plotted_num = try_float(y_val)

                if raw_num is None:
                    if plotted_num is not None:
                        code = "silent_zero_fill" if abs(plotted_num) <= tol else "imputed_missing_value"
                        violations.append(
                            {
                                "code": code,
                                "series": sname,
                                "x": x_val,
                                "raw_value": raw_cell,
                                "plotted_value": y_val,
                                "message": f"Raw value for x={x_val!r} is missing ({raw_cell!r}), cannot plot {y_val!r}.",
                            }
                        )
                    continue

                if plotted_num is None:
                    violations.append(
                        {
                            "code": "dropped_valid_value",
                            "series": sname,
                            "x": x_val,
                            "message": f"Valid raw value {raw_num} for x={x_val!r} plotted as {y_val!r}.",
                        }
                    )
                    continue

                if abs(plotted_num - raw_num) > tol * max(1.0, abs(raw_num)):
                    violations.append(
                        {
                            "code": "value_mismatch",
                            "series": sname,
                            "x": x_val,
                            "raw_value": raw_num,
                            "plotted_value": plotted_num,
                            "message": f"Plotted {plotted_num} != raw {raw_num} for x={x_val!r}.",
                        }
                    )

                if err_col and err_col in headers and "error" in pt and pt["error"] is not None:
                    raw_err = try_float(matched_rows[0].get(err_col))
                    plot_err = try_float(pt["error"])
                    if raw_err is None or plot_err is None or abs(plot_err - raw_err) > tol * max(1.0, abs(raw_err or 0.0)):
                        violations.append(
                            {
                                "code": "error_bar_value_mismatch",
                                "series": sname,
                                "x": x_val,
                                "raw_error": raw_err,
                                "plotted_error": plot_err,
                                "message": f"Plotted error {plot_err} != raw {err_col} {raw_err} for x={x_val!r}.",
                            }
                        )

    # C. Cross-figure series consistency (palette, fonts, panel labels, legend fidelity, axis ticks, assets)
    approved_palette = _extract_palette_set(style_cfg)
    approved_fonts = _extract_font_set(style_cfg)
    asset_mapping = style_cfg.get("asset_mapping") or {}
    approved_assets: Set[str] = set()
    if isinstance(asset_mapping, dict):
        approved_assets.update(str(k) for k in asset_mapping.keys())
        for v in asset_mapping.values():
            if isinstance(v, str):
                approved_assets.add(v)
            elif isinstance(v, dict) and isinstance(v.get("asset"), str):
                approved_assets.add(v["asset"])

    expected_panel_style = (
        str((style_cfg.get("panel_labels") or {}).get("style", "")).strip().lower()
        if isinstance(style_cfg.get("panel_labels"), dict)
        else ""
    )
    seen_panels: Set[str] = set()
    panel_cases: Set[str] = set()
    figures = spec.get("figures") if isinstance(spec.get("figures"), list) else []
    figures_dir = Path(args.figures_dir) if args.figures_dir else None
    visual_qa_checked = 0

    for fig in figures:
        if not isinstance(fig, dict):
            continue
        fid = str(fig.get("figure_id") or fig.get("id") or "unknown")

        # Node count & layout orientation preservation
        if "expected_node_count" in fig and fig.get("node_count") != fig.get("expected_node_count"):
            violations.append(
                {
                    "code": "node_count_mismatch",
                    "figure_id": fid,
                    "message": f"Figure '{fid}' node_count={fig.get('node_count')} != {fig.get('expected_node_count')}.",
                }
            )
        if "expected_orientation" in fig and fig.get("orientation") != fig.get("expected_orientation"):
            violations.append(
                {
                    "code": "orientation_mismatch",
                    "figure_id": fid,
                    "message": f"Figure '{fid}' orientation={fig.get('orientation')} != {fig.get('expected_orientation')}.",
                }
            )

        # Asset reuse & required counts
        if approved_assets and isinstance(fig.get("assets_used"), list):
            for asset in fig["assets_used"]:
                if str(asset) not in approved_assets:
                    violations.append(
                        {"code": "unmapped_asset", "figure_id": fid, "message": f"Unmapped asset '{asset}' in '{fid}'."}
                    )
        if isinstance(fig.get("expected_asset_counts"), dict):
            actual_counts = fig.get("asset_counts") if isinstance(fig.get("asset_counts"), dict) else {}
            for ak, exp_c in fig["expected_asset_counts"].items():
                if actual_counts.get(ak) != exp_c:
                    violations.append(
                        {
                            "code": "asset_count_mismatch",
                            "figure_id": fid,
                            "asset": ak,
                            "message": f"Figure '{fid}' asset '{ak}' count={actual_counts.get(ak)} != expected {exp_c}.",
                        }
                    )

        # Palette & font consistency
        if approved_palette and isinstance(fig.get("palette"), list):
            for col in fig["palette"]:
                if isinstance(col, str) and col.strip().lower() not in approved_palette:
                    violations.append(
                        {"code": "palette_drift", "figure_id": fid, "message": f"Unapproved color '{col}' in '{fid}'."}
                    )
        if approved_fonts and isinstance(fig.get("fonts"), list):
            for fnt in fig["fonts"]:
                if isinstance(fnt, str) and fnt.strip().lower() not in approved_fonts:
                    violations.append(
                        {"code": "font_drift", "figure_id": fid, "message": f"Unapproved font '{fnt}' in '{fid}'."}
                    )

        # Panel label case consistency & uniqueness
        plbl = fig.get("panel") or fig.get("panel_label")
        if isinstance(plbl, str) and plbl.strip():
            ps = plbl.strip()
            if ps in seen_panels:
                violations.append(
                    {"code": "duplicate_panel_label", "figure_id": fid, "message": f"Duplicate panel label '{ps}'."}
                )
            seen_panels.add(ps)
            if ps.isalpha():
                pcase = "lowercase" if ps.islower() else ("uppercase" if ps.isupper() else "mixed")
                panel_cases.add(pcase)
                if expected_panel_style in ("lowercase", "uppercase") and pcase != expected_panel_style:
                    violations.append(
                        {
                            "code": "panel_label_style_drift",
                            "figure_id": fid,
                            "message": f"Panel '{ps}' is {pcase}, expected {expected_panel_style}.",
                        }
                    )

        # Legend fidelity against locked series_styles
        if isinstance(fig.get("legend_entries"), list):
            for entry in fig["legend_entries"]:
                if not isinstance(entry, dict):
                    continue
                sname = str(entry.get("series") or "").strip()
                if sname and sname in locked_series_styles and isinstance(locked_series_styles[sname], dict):
                    ref_st = locked_series_styles[sname]
                    for tok in ("color", "marker", "linestyle"):
                        if tok in ref_st:
                            got = entry.get(tok)
                            if got is None or str(got).strip().lower() != str(ref_st[tok]).strip().lower():
                                violations.append(
                                    {
                                        "code": "legend_style_mismatch",
                                        "figure_id": fid,
                                        "series": sname,
                                        "token": tok,
                                        "message": (
                                            f"Figure '{fid}' legend for '{sname}' has {tok}={got!r}, "
                                            f"expected {ref_st[tok]!r} to match plotted series."
                                        ),
                                    }
                                )

        # Axis scale & tick cleanliness
        y_limits = fig.get("y_limits")
        y_ticks = fig.get("y_ticks")
        if isinstance(y_limits, list) and len(y_limits) == 2:
            lo_lim, hi_lim = try_float(y_limits[0]), try_float(y_limits[1])
            if lo_lim is not None and hi_lim is not None:
                if hi_lim <= lo_lim:
                    violations.append(
                        {"code": "invalid_axis_limits", "figure_id": fid, "message": f"y_limits {y_limits} invalid."}
                    )
                if max_plotted_y is not None and hi_lim + tol < max_plotted_y:
                    violations.append(
                        {
                            "code": "axis_clips_data",
                            "figure_id": fid,
                            "message": f"y_limits upper {hi_lim} clips max plotted value+error {max_plotted_y:.3f}.",
                        }
                    )
                y_unit = str(fig.get("y_unit") or (series_list[0].get("unit", "") if series_list else "")).strip().lower()
                if y_unit in ("%", "pct", "percent") and lo_lim >= 0 and 80.0 < hi_lim < 100.0:
                    violations.append(
                        {
                            "code": "truncated_percentage_axis",
                            "figure_id": fid,
                            "message": f"Percentage y-axis ends at awkward bound {hi_lim} instead of clean 100.",
                        }
                    )
                if isinstance(y_ticks, list) and len(y_ticks) > 0:
                    tvals = [try_float(t) for t in y_ticks]
                    if any(t is None for t in tvals):
                        violations.append(
                            {"code": "invalid_axis_ticks", "figure_id": fid, "message": f"Non-numeric y_ticks in '{fid}'."}
                        )
                    else:
                        nums = [float(t) for t in tvals if t is not None]
                        if any(nums[i] >= nums[i + 1] for i in range(len(nums) - 1)):
                            violations.append(
                                {
                                    "code": "invalid_axis_ticks",
                                    "figure_id": fid,
                                    "message": f"y_ticks in '{fid}' must be strictly increasing without duplicates.",
                                }
                            )
                        if any(t < lo_lim - tol or t > hi_lim + tol for t in nums):
                            violations.append(
                                {
                                    "code": "tick_out_of_bounds",
                                    "figure_id": fid,
                                    "message": f"y_ticks {nums} exceed y_limits [{lo_lim}, {hi_lim}] in '{fid}'.",
                                }
                            )

        # Self-contained caption check
        if "caption" in fig and (not isinstance(fig.get("caption"), str) or not fig["caption"].strip()):
            violations.append({"code": "missing_caption", "figure_id": fid, "message": f"Empty caption in '{fid}'."})

        # Optional visual QA on rendered figure files
        if figures_dir and isinstance(fig.get("path"), str) and fig["path"].strip():
            fpath = figures_dir / fig["path"]
            if not fpath.is_file():
                violations.append(
                    {"code": "missing_figure_file", "figure_id": fid, "message": f"Rendered figure not found: {fpath}"}
                )
            else:
                visual_qa_checked += 1
                _, fv, fw, _, _ = _inspect_figure_file(
                    fpath,
                    min_width=300,
                    min_height=200,
                    min_dpi=float(args.min_dpi),
                    min_font_pt=float(args.min_font_pt),
                    max_aspect_ratio=5.0,
                )
                for item in fv:
                    item_copy = dict(item)
                    item_copy["figure_id"] = fid
                    violations.append(item_copy)
                warnings.extend(f"[{fid}] {w}" for w in fw)

    if len(panel_cases) > 1:
        violations.append(
            {
                "code": "panel_label_case_mismatch",
                "message": f"Mixed panel label case styles across series: {sorted(panel_cases)}.",
            }
        )

    report = {
        "command": "verify-series",
        "spec_path": str(spec_path),
        "style_config_path": str(style_path),
        "data_path": str(args.data) if args.data else None,
        "data_sha256": data_sha256,
        "series_checked": len(series_list),
        "points_checked": checked_points,
        "figures_checked": len(figures),
        "visual_qa_checked": visual_qa_checked,
        "ok": len(violations) == 0,
        "violations": violations,
        "warnings": warnings,
    }
    write_report(report, args.output)
    return 0 if report["ok"] else 1


# ---------------------------------------------------------------------------
# Gate 3: verify-result (Contract, Portable POSIX Provenance, Typed Uncertainties)
# ---------------------------------------------------------------------------

def cmd_verify_result(args: argparse.Namespace) -> int:
    result_path = Path(args.result)
    if not result_path.is_file():
        write_report(
            {"command": "verify-result", "ok": False, "error": f"Result file not found: {result_path}"},
            args.output,
        )
        return 2

    try:
        res = json.loads(result_path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as exc:
        write_report({"command": "verify-result", "ok": False, "error": str(exc)}, args.output)
        return 2

    if not isinstance(res, dict):
        write_report(
            {
                "command": "verify-result",
                "ok": False,
                "violations": [{"code": "invalid_root", "message": "result.json root must be a JSON object."}],
            },
            args.output,
        )
        return 1

    violations: List[Dict[str, Any]] = []
    warnings: List[str] = []
    base_dir = Path(args.base_dir) if args.base_dir else None
    sources_base_dir = Path(args.sources_base_dir) if args.sources_base_dir else base_dir

    case_id = res.get("case_id")
    if not isinstance(case_id, str) or not case_id.strip():
        violations.append({"code": "missing_case_id", "message": "case_id must be a non-empty string."})

    status = res.get("status")
    if status not in VALID_STATUSES:
        violations.append({"code": "invalid_status", "message": f"status '{status}' not in {sorted(VALID_STATUSES)}."})

    if args.require_fields:
        for field in [f.strip() for f in args.require_fields.split(",") if f.strip()]:
            if field not in res or res[field] is None:
                violations.append(
                    {"code": "missing_contract_field", "message": f"Required contract field '{field}' is missing."}
                )

    # Portable directory-prefixed relative POSIX sources[] + verified 64-hex SHA-256
    sources = res.get("sources")
    if not isinstance(sources, list) or (status != "failed" and len(sources) == 0):
        violations.append({"code": "missing_sources", "message": "sources must be a non-empty list of source objects."})
    else:
        for idx, src in enumerate(sources):
            if not isinstance(src, dict):
                violations.append({"code": "invalid_source", "message": f"sources[{idx}] must be an object."})
                continue
            spath = src.get("path")
            sdigest = src.get("sha256")
            ok_path, reason = is_portable_relative_posix_path(spath, require_dir_prefix=True)
            if not ok_path:
                code = "bare_source_path" if reason == "missing_directory_prefix" else "non_portable_source_path"
                violations.append(
                    {
                        "code": code,
                        "message": f"sources[{idx}].path '{spath}' invalid ({reason}); must be directory-prefixed relative POSIX.",
                    }
                )
            if not isinstance(sdigest, str) or not HEX64_RE.match(sdigest):
                violations.append(
                    {
                        "code": "invalid_source_sha256",
                        "message": f"sources[{idx}].sha256 must be a valid 64-hex SHA-256 digest.",
                    }
                )
            elif sources_base_dir and ok_path and isinstance(spath, str):
                full_s = sources_base_dir / spath
                if full_s.is_file():
                    actual = sha256_file(full_s)
                    if actual.lower() != sdigest.lower():
                        violations.append(
                            {
                                "code": "source_sha256_mismatch",
                                "message": f"SHA-256 mismatch for source {spath}: expected {sdigest}, got {actual}.",
                            }
                        )

    # Rendered preview artifacts
    artifacts = res.get("figures") if isinstance(res.get("figures"), list) else res.get("artifacts")
    preview_count = 0
    if not isinstance(artifacts, list):
        if status == "completed":
            violations.append(
                {"code": "missing_preview_artifacts", "message": "Completed result must list rendered figures/artifacts."}
            )
    else:
        for idx, art in enumerate(artifacts):
            if not isinstance(art, dict):
                violations.append({"code": "invalid_artifact", "message": f"figures/artifacts[{idx}] must be an object."})
                continue
            apath = art.get("path")
            adigest = art.get("sha256")
            ok_art, reason = is_portable_relative_posix_path(apath, require_dir_prefix=False)
            if not ok_art:
                violations.append(
                    {
                        "code": "non_portable_artifact_path",
                        "message": f"Artifact path '{apath}' invalid ({reason}); must be relative POSIX.",
                    }
                )
            if not isinstance(adigest, str) or not HEX64_RE.match(adigest):
                violations.append(
                    {"code": "invalid_artifact_sha256", "message": f"Artifact '{apath}' missing valid 64-hex sha256."}
                )
            ext = Path(str(apath or "")).suffix.lower()
            if ext in (".png", ".svg", ".pdf"):
                preview_count += 1
            if base_dir and ok_art and isinstance(apath, str):
                full_p = base_dir / apath
                if not full_p.is_file():
                    violations.append(
                        {"code": "missing_artifact_file", "message": f"Referenced artifact not found: {full_p}"}
                    )
                elif isinstance(adigest, str) and HEX64_RE.match(adigest):
                    actual = sha256_file(full_p)
                    if actual.lower() != adigest.lower():
                        violations.append(
                            {
                                "code": "artifact_sha256_mismatch",
                                "message": f"SHA-256 mismatch for {apath}: expected {adigest}, got {actual}.",
                            }
                        )

    if status == "completed" and preview_count == 0:
        violations.append(
            {
                "code": "missing_rendered_preview",
                "message": "Completed result must reference at least one rendered PNG/SVG/PDF preview.",
            }
        )

    # Reusable style_config reference
    style_ref = res.get("style_config")
    if isinstance(style_ref, str):
        ok_sc, reason = is_portable_relative_posix_path(style_ref, require_dir_prefix=False)
        if not ok_sc:
            violations.append(
                {"code": "non_portable_style_config", "message": f"style_config '{style_ref}' invalid ({reason})."}
            )
        elif base_dir and not (base_dir / style_ref).is_file():
            violations.append(
                {"code": "missing_style_config_file", "message": f"Referenced style_config not found: {base_dir / style_ref}"}
            )
    elif isinstance(style_ref, dict) and "path" in style_ref:
        sc_path = style_ref.get("path")
        ok_sc, reason = is_portable_relative_posix_path(sc_path, require_dir_prefix=False)
        if not ok_sc:
            violations.append(
                {"code": "non_portable_style_config", "message": f"style_config.path '{sc_path}' invalid ({reason})."}
            )
        sc_sha = style_ref.get("sha256")
        if not isinstance(sc_sha, str) or not HEX64_RE.match(sc_sha):
            violations.append(
                {"code": "invalid_style_config_sha256", "message": "style_config.sha256 must be valid 64-hex."}
            )
        elif base_dir and ok_sc and isinstance(sc_path, str):
            full_sc = base_dir / sc_path
            if not full_sc.is_file():
                violations.append(
                    {"code": "missing_style_config_file", "message": f"Referenced style_config not found: {full_sc}"}
                )
            else:
                actual_sc = sha256_file(full_sc)
                if actual_sc.lower() != sc_sha.lower():
                    violations.append(
                        {
                            "code": "style_config_sha256_mismatch",
                            "message": f"SHA-256 mismatch for style_config {sc_path}: expected {sc_sha}, got {actual_sc}.",
                        }
                    )
    elif status == "completed":
        violations.append(
            {"code": "missing_style_config", "message": "Completed result must reference a reusable style_config."}
        )

    # Structured typed uncertainties: {id, category, severity, affected_ids, description}
    uncertainties = res.get("uncertainties")
    blocking_reasons: List[str] = []
    if uncertainties is None:
        violations.append({"code": "missing_uncertainties", "message": "uncertainties must be present (list)."})
    elif not isinstance(uncertainties, list):
        violations.append({"code": "invalid_uncertainties", "message": "uncertainties must be a list of typed objects."})
    else:
        for idx, unc in enumerate(uncertainties):
            if not isinstance(unc, dict):
                violations.append(
                    {
                        "code": "untyped_uncertainty",
                        "message": f"uncertainties[{idx}] must be an object with id/category/severity/affected_ids/description.",
                    }
                )
                continue
            uid = unc.get("id")
            ucat = unc.get("category")
            usev = unc.get("severity")
            uaff = unc.get("affected_ids")
            udesc = unc.get("description")
            if not isinstance(uid, str) or not uid.strip():
                violations.append({"code": "missing_uncertainty_id", "message": f"uncertainties[{idx}] missing id."})
            if not isinstance(ucat, str) or not ucat.strip():
                violations.append(
                    {"code": "missing_uncertainty_category", "message": f"uncertainties[{idx}] missing category."}
                )
            if not isinstance(usev, str) or usev.strip().lower() not in VALID_SEVERITIES:
                violations.append(
                    {
                        "code": "invalid_uncertainty_severity",
                        "message": f"uncertainties[{idx}].severity '{usev}' not in {sorted(VALID_SEVERITIES)}.",
                    }
                )
            if not isinstance(uaff, list) or not all(isinstance(x, str) and x.strip() for x in uaff):
                violations.append(
                    {
                        "code": "invalid_uncertainty_affected_ids",
                        "message": f"uncertainties[{idx}].affected_ids must be a list of non-empty strings.",
                    }
                )
            if not isinstance(udesc, str) or not udesc.strip():
                violations.append(
                    {"code": "missing_uncertainty_description", "message": f"uncertainties[{idx}] missing description."}
                )
            if (isinstance(usev, str) and usev.strip().lower() in BLOCKING_SEVERITIES) or (
                isinstance(ucat, str) and ucat.strip().lower() in BLOCKING_UNCERTAINTY_CATEGORIES
            ):
                blocking_reasons.append(f"uncertainty:{ucat}/{usev}")

    for missing_key in ("missing_inputs", "missing_assets"):
        mv = res.get(missing_key)
        if isinstance(mv, list) and len(mv) > 0:
            blocking_reasons.append(f"{missing_key}:{len(mv)}")

    if blocking_reasons and status == "completed":
        violations.append(
            {
                "code": "honesty_violation",
                "message": (
                    f"status is 'completed' despite blocking gaps ({', '.join(blocking_reasons)}); "
                    "must report 'partial' or 'insufficient_evidence'."
                ),
            }
        )

    report = {
        "command": "verify-result",
        "result_path": str(result_path),
        "case_id": case_id,
        "status": status,
        "preview_count": preview_count,
        "blocking_reasons": blocking_reasons,
        "ok": len(violations) == 0,
        "violations": violations,
        "warnings": warnings,
    }
    write_report(report, args.output)
    return 0 if report["ok"] else 1


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="graphics_audit.py",
        description="Zero-dependency 3-gate audit CLI for scientific figure series unification (G01).",
    )
    sub = parser.add_subparsers(dest="command", required=True)

    p1 = sub.add_parser("inspect-figure", help="Gate 1: Inspect PNG/SVG/PDF resolution, DPI >= 300, clipping & SHA-256.")
    p1.add_argument("--path", required=True, help="Path to rendered PNG, SVG, or PDF figure.")
    p1.add_argument("--min-width", type=int, default=600, help="Minimum width in px (default: 600).")
    p1.add_argument("--min-height", type=int, default=350, help="Minimum height in px (default: 350).")
    p1.add_argument("--min-dpi", type=float, default=300.0, help="Minimum DPI for PNG (default: 300).")
    p1.add_argument("--min-font-pt", type=float, default=10.0, help="Minimum legible SVG font size in pt (default: 10).")
    p1.add_argument("--max-aspect-ratio", type=float, default=5.0, help="Maximum aspect ratio (default: 5.0).")
    p1.add_argument("--strict-clipping", action="store_true", help="Treat outer-border clipping as violation.")
    p1.add_argument("-o", "--output", help="Optional JSON report output path.")
    p1.set_defaults(func=cmd_inspect_figure)

    p2 = sub.add_parser("verify-series", help="Gate 2: Cross-figure series consistency, data parity & visual QA.")
    p2.add_argument("--spec", required=True, help="Path to figure/series specification JSON.")
    p2.add_argument("--style-config", required=True, help="Path to locked reusable style_config.json.")
    p2.add_argument("--data", help="Optional raw input dataset (.csv, .tsv, or .json) for numerical parity.")
    p2.add_argument("--figures-dir", help="Optional directory containing rendered figure files for visual QA.")
    p2.add_argument("--min-dpi", type=float, default=300.0, help="Minimum DPI for visual QA (default: 300).")
    p2.add_argument("--min-font-pt", type=float, default=10.0, help="Minimum legible font size in pt (default: 10).")
    p2.add_argument("--tol", type=float, default=1e-6, help="Numeric tolerance for data parity (default: 1e-6).")
    p2.add_argument("-o", "--output", help="Optional JSON report output path.")
    p2.set_defaults(func=cmd_verify_series)

    p3 = sub.add_parser("verify-result", help="Gate 3: Validate result.json contract, provenance & honesty gate.")
    p3.add_argument("--result", required=True, help="Path to result.json.")
    p3.add_argument("--base-dir", help="Optional output base directory to verify artifact and style_config SHA-256.")
    p3.add_argument("--sources-base-dir", help="Optional base directory to verify source file SHA-256.")
    p3.add_argument("--require-fields", help="Optional comma-separated extra output_contract fields to require.")
    p3.add_argument("-o", "--output", help="Optional JSON report output path.")
    p3.set_defaults(func=cmd_verify_result)

    return parser


def main(argv: Optional[List[str]] = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)
    return args.func(args)


if __name__ == "__main__":
    sys.exit(main())
