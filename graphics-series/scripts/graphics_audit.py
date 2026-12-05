#!/usr/bin/env python3
"""Pure Python 3 stdlib audit CLI for scientific figure series unification.

Subcommands:
  1. inspect-figure        Verify PNG/SVG/PDF geometry, DPI, non-blank render, SHA-256.
  2. verify-data-grounding Verify plotted series values, units, n, error bars, and series style/asset rules.
  3. verify-result         Validate result.json schema, portable SHA-256 sources, previews, and honesty gate.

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
import os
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
BLOCKING_UNCERTAINTY_TYPES: Set[str] = {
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
PNG_SIGNATURE = b"\x89PNG\r\n\x1a\n"


def sha256_file(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as fh:
        for chunk in iter(lambda: fh.read(65536), b""):
            h.update(chunk)
    return h.hexdigest()


def is_portable_relative_path(raw_path: Any) -> bool:
    if not isinstance(raw_path, str) or not raw_path.strip():
        return False
    p = raw_path.strip()
    if p.startswith("/") or p.startswith("\\") or "://" in p:
        return False
    if re.match(r"^[A-Za-z]:[\\/]", p):
        return False
    parts = re.split(r"[\\/]+", p)
    if any(part == ".." for part in parts):
        return False
    return True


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
                up = prev[i]
                cur[i] = (scan[i] + ((left + up) >> 1)) & 0xFF
        elif ftype == 4:
            for i in range(stride):
                left = cur[i - bpp] if i >= bpp else 0
                up = prev[i]
                up_left = prev[i - bpp] if i >= bpp else 0
                cur[i] = (scan[i] + _paeth_predictor(left, up, up_left)) & 0xFF
        else:
            raise ValueError(f"Unsupported PNG filter type: {ftype}")
        prev = bytes(cur)
        rows.append(prev)
    return rows


def _inspect_png(
    data: bytes,
    min_width: int,
    min_height: int,
    min_dpi: float,
    max_aspect_ratio: float,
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
            violations.append(
                {"code": "truncated_png_chunk", "message": f"Chunk {ctype!r} extends past EOF."}
            )
            return meta, violations, warnings
        cdata = data[pos : pos + length]
        pos += length + 4  # skip CRC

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
        if min(dpi_x, dpi_y) < min_dpi:
            violations.append(
                {
                    "code": "low_dpi",
                    "message": f"PNG DPI ({dpi_x}x{dpi_y}) below minimum {min_dpi}.",
                }
            )
    else:
        warnings.append("PNG has no pHYs DPI metadata; verify physical print resolution.")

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

        # Border clipping heuristic: check outer 1-pixel frame against corner background.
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
                    "message": (
                        f"PNG appears blank/single-color "
                        f"(unique_samples={len(unique_pixels)}, non_bg_fraction={non_bg_fraction})."
                    ),
                }
            )
        if border_non_bg_frac > 0.35:
            warnings.append(
                f"High non-background pixel fraction on outer border ({border_non_bg_frac}); check for clipping."
            )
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
    if unit not in factors:
        return None
    return round(val * factors[unit], 3)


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
        text = data.decode("utf-8")
        root = ET.fromstring(text)
    except (UnicodeDecodeError, ET.ParseError) as exc:
        violations.append({"code": "corrupt_svg", "message": f"Invalid SVG XML: {exc}"})
        return meta, violations, warnings

    local_root = root.tag.split("}")[-1].lower()
    if local_root != "svg":
        violations.append({"code": "invalid_svg_root", "message": f"Root element is <{local_root}>, expected <svg>."})
        return meta, violations, warnings

    width = _parse_svg_length_px(root.attrib.get("width"))
    height = _parse_svg_length_px(root.attrib.get("height"))
    viewbox_raw = root.attrib.get("viewBox") or root.attrib.get("viewbox")
    if (width is None or height is None) and viewbox_raw:
        parts = re.split(r"[\s,]+", viewbox_raw.strip())
        if len(parts) == 4:
            vb_w = try_float(parts[2])
            vb_h = try_float(parts[3])
            if width is None and vb_w is not None:
                width = vb_w
            if height is None and vb_h is not None:
                height = vb_h

    drawable_count = 0
    text_elements = 0
    small_fonts: List[Dict[str, Any]] = []
    colors: Set[str] = set()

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
        for attr in ("fill", "stroke", "style"):
            val = elem.attrib.get(attr)
            if val:
                for hx in HEX_COLOR_RE.findall(val):
                    colors.add(hx.lower())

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
        }
    )

    if drawable_count == 0:
        violations.append({"code": "blank_svg", "message": "SVG contains zero drawable elements."})
    if width is None or height is None or width <= 0 or height <= 0:
        violations.append({"code": "missing_svg_dimensions", "message": "SVG missing valid width/height or viewBox."})
    else:
        if width < min_width or height < min_height:
            violations.append(
                {
                    "code": "low_resolution",
                    "message": f"SVG dimensions {width}x{height} below minimum {min_width}x{min_height}.",
                }
            )
        if aspect_ratio > max_aspect_ratio:
            violations.append(
                {
                    "code": "extreme_aspect_ratio",
                    "message": f"SVG aspect ratio {aspect_ratio} exceeds max {max_aspect_ratio}.",
                }
            )
    if small_fonts:
        violations.append(
            {
                "code": "illegible_font_size",
                "message": f"Found {len(small_fonts)} SVG text element(s) below {min_font_pt} pt.",
                "details": small_fonts[:10],
            }
        )

    return meta, violations, warnings


def _inspect_pdf(data: bytes, max_aspect_ratio: float) -> Tuple[Dict[str, Any], List[Dict[str, Any]], List[str]]:
    violations: List[Dict[str, Any]] = []
    warnings: List[str] = []
    meta: Dict[str, Any] = {"format": "pdf"}

    if not data.startswith(b"%PDF-"):
        violations.append({"code": "invalid_pdf_header", "message": "File does not start with %PDF- header."})
        return meta, violations, warnings
    if b"%%EOF" not in data[-2048:] and b"%%EOF" not in data:
        violations.append({"code": "missing_pdf_eof", "message": "PDF missing %%EOF trailer."})

    version_m = re.match(rb"%PDF-(\d+\.\d+)", data[:16])
    version = version_m.group(1).decode("ascii") if version_m else "unknown"
    pages = re.findall(rb"/Type\s*/Page(?!s)\b", data)
    page_count = len(pages)

    mb_m = re.search(
        rb"/MediaBox\s*\[\s*([+-]?[\d.]+)\s+([+-]?[\d.]+)\s+([+-]?[\d.]+)\s+([+-]?[\d.]+)\s*\]",
        data,
    )
    width_pt: Optional[float] = None
    height_pt: Optional[float] = None
    aspect_ratio = 0.0
    if mb_m:
        x0, y0, x1, y1 = (float(mb_m.group(i)) for i in range(1, 5))
        width_pt = round(abs(x1 - x0), 2)
        height_pt = round(abs(y1 - y0), 2)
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
            {
                "code": "extreme_aspect_ratio",
                "message": f"PDF aspect ratio {aspect_ratio} exceeds max {max_aspect_ratio}.",
            }
        )

    return meta, violations, warnings


def cmd_inspect_figure(args: argparse.Namespace) -> int:
    path = Path(args.path)
    if not path.is_file():
        report = {
            "command": "inspect-figure",
            "ok": False,
            "error": f"File not found: {path}",
            "violations": [{"code": "file_not_found", "message": f"File not found: {path}"}],
        }
        write_report(report, args.output)
        return 2

    size_bytes = path.stat().st_size
    if size_bytes == 0:
        report = {
            "command": "inspect-figure",
            "path": str(path),
            "size_bytes": 0,
            "sha256": hashlib.sha256(b"").hexdigest(),
            "ok": False,
            "violations": [{"code": "empty_file", "message": "Figure file is 0 bytes."}],
            "warnings": [],
        }
        write_report(report, args.output)
        return 1

    data = path.read_bytes()
    digest = hashlib.sha256(data).hexdigest()
    ext = path.suffix.lower()

    if ext == ".png" or (ext == "" and data.startswith(PNG_SIGNATURE)):
        meta, violations, warnings = _inspect_png(
            data, args.min_width, args.min_height, args.min_dpi, args.max_aspect_ratio
        )
    elif ext == ".svg":
        meta, violations, warnings = _inspect_svg(
            data, args.min_width, args.min_height, args.min_font_pt, args.max_aspect_ratio
        )
    elif ext == ".pdf" or (ext == "" and data.startswith(b"%PDF-")):
        meta, violations, warnings = _inspect_pdf(data, args.max_aspect_ratio)
    else:
        meta = {"format": ext or "unknown"}
        violations = [{"code": "unsupported_format", "message": f"Unsupported figure format: {ext or 'unknown'}"}]
        warnings = []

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
        for c in pal:
            if isinstance(c, str):
                out.add(c.strip().lower())
    elif isinstance(pal, dict):
        for c in pal.values():
            if isinstance(c, str):
                out.add(c.strip().lower())
    return out


def _extract_font_set(style_cfg: Dict[str, Any]) -> Set[str]:
    out: Set[str] = set()
    if isinstance(style_cfg.get("font_family"), str):
        out.add(style_cfg["font_family"].strip().lower())
    allowed = style_cfg.get("allowed_fonts")
    if isinstance(allowed, list):
        for f in allowed:
            if isinstance(f, str):
                out.add(f.strip().lower())
    typo = style_cfg.get("typography")
    if isinstance(typo, dict):
        if isinstance(typo.get("font_family"), str):
            out.add(typo["font_family"].strip().lower())
        if isinstance(typo.get("allowed_fonts"), list):
            for f in typo["allowed_fonts"]:
                if isinstance(f, str):
                    out.add(f.strip().lower())
    return out


def cmd_verify_data_grounding(args: argparse.Namespace) -> int:
    spec_path = Path(args.spec)
    data_path = Path(args.data)
    if not spec_path.is_file() or not data_path.is_file():
        report = {
            "command": "verify-data-grounding",
            "ok": False,
            "error": "Spec or raw data file not found.",
        }
        write_report(report, args.output)
        return 2

    try:
        spec = json.loads(spec_path.read_text(encoding="utf-8"))
        headers, rows = _load_tabular_data(data_path)
        style_cfg: Dict[str, Any] = {}
        if args.style_config:
            sc_path = Path(args.style_config)
            if not sc_path.is_file():
                write_report(
                    {"command": "verify-data-grounding", "ok": False, "error": f"Style config not found: {sc_path}"},
                    args.output,
                )
                return 2
            style_cfg = json.loads(sc_path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError, ValueError) as exc:
        write_report({"command": "verify-data-grounding", "ok": False, "error": str(exc)}, args.output)
        return 2

    violations: List[Dict[str, Any]] = []
    warnings: List[str] = []
    series_list = spec.get("series") if isinstance(spec.get("series"), list) else []
    tol = float(args.tol)
    checked_points = 0

    for s_idx, series in enumerate(series_list):
        if not isinstance(series, dict):
            violations.append({"code": "invalid_series_entry", "message": f"Series index {s_idx} is not an object."})
            continue
        sname = str(series.get("name") or series.get("id") or f"series_{s_idx}")
        x_col = series.get("x_column") or series.get("key_column")
        y_col = series.get("y_column") or series.get("value_column")
        unit_col = series.get("unit_column") or ("unit" if "unit" in headers else ("units" if "units" in headers else None))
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

        # Index raw rows by x_col string value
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

        # Unit check
        declared_unit = series.get("unit")
        if not isinstance(declared_unit, str) or not declared_unit.strip():
            violations.append(
                {"code": "missing_unit", "series": sname, "message": f"Series '{sname}' missing explicit unit."}
            )
        elif raw_units and declared_unit.strip() not in raw_units:
            violations.append(
                {
                    "code": "unit_mismatch",
                    "series": sname,
                    "message": f"Series '{sname}' unit '{declared_unit}' does not match raw data units {sorted(raw_units)}.",
                }
            )

        # Sample size check
        if "n" in series and series["n"] is not None:
            declared_n = series["n"]
            if not isinstance(declared_n, int) or declared_n != valid_raw_count:
                violations.append(
                    {
                        "code": "sample_size_mismatch",
                        "series": sname,
                        "message": f"Series '{sname}' declared n={declared_n}, but raw data has {valid_raw_count} valid rows.",
                    }
                )

        # Error-bar definition check
        points = series.get("points") if isinstance(series.get("points"), list) else []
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

        if has_error_values:
            if not err_type or err_type == "none" or err_type not in VALID_ERROR_BAR_TYPES:
                violations.append(
                    {
                        "code": "ambiguous_error_bar",
                        "series": sname,
                        "message": f"Series '{sname}' plots error bars without a valid error_bar type ({sorted(VALID_ERROR_BAR_TYPES - {'none'})}).",
                    }
                )

        # Point-by-point grounding check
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
                            "message": (
                                f"Raw value for x={x_val!r} is missing/non-numeric ({raw_cell!r}), "
                                f"but spec plots {y_val!r} (no silent zero-fill or imputation allowed)."
                            ),
                        }
                    )
                continue

            if plotted_num is None:
                violations.append(
                    {
                        "code": "dropped_valid_value",
                        "series": sname,
                        "x": x_val,
                        "message": f"Valid raw value {raw_num} for x={x_val!r} was plotted as non-numeric {y_val!r}.",
                    }
                )
                continue

            scale = max(1.0, abs(raw_num))
            if abs(plotted_num - raw_num) > tol * scale:
                violations.append(
                    {
                        "code": "value_mismatch",
                        "series": sname,
                        "x": x_val,
                        "raw_value": raw_num,
                        "plotted_value": plotted_num,
                        "message": f"Plotted value {plotted_num} != raw value {raw_num} for x={x_val!r}.",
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

    # Series-level asset mapping & style consistency checks (G01 core requirements)
    approved_palette = _extract_palette_set(style_cfg) or _extract_palette_set(spec)
    approved_fonts = _extract_font_set(style_cfg) or _extract_font_set(spec)
    asset_mapping = style_cfg.get("asset_mapping") or spec.get("asset_mapping") or {}
    approved_assets: Set[str] = set()
    if isinstance(asset_mapping, dict):
        approved_assets.update(str(k) for k in asset_mapping.keys())
        for v in asset_mapping.values():
            if isinstance(v, str):
                approved_assets.add(v)
            elif isinstance(v, dict) and isinstance(v.get("asset"), str):
                approved_assets.add(v["asset"])

    figures = spec.get("figures") if isinstance(spec.get("figures"), list) else []
    for fig in figures:
        if not isinstance(fig, dict):
            continue
        fid = str(fig.get("figure_id") or fig.get("id") or "unknown")
        if "expected_node_count" in fig and fig.get("node_count") != fig.get("expected_node_count"):
            violations.append(
                {
                    "code": "node_count_mismatch",
                    "figure_id": fid,
                    "message": f"Figure '{fid}' node_count={fig.get('node_count')} != expected {fig.get('expected_node_count')}.",
                }
            )
        if "expected_orientation" in fig and fig.get("orientation") != fig.get("expected_orientation"):
            violations.append(
                {
                    "code": "orientation_mismatch",
                    "figure_id": fid,
                    "message": f"Figure '{fid}' orientation={fig.get('orientation')} != expected {fig.get('expected_orientation')}.",
                }
            )
        if approved_assets and isinstance(fig.get("assets_used"), list):
            for asset in fig["assets_used"]:
                if str(asset) not in approved_assets:
                    violations.append(
                        {
                            "code": "unmapped_asset",
                            "figure_id": fid,
                            "message": f"Figure '{fid}' uses unmapped asset '{asset}'.",
                        }
                    )
        if approved_palette and isinstance(fig.get("palette"), list):
            for col in fig["palette"]:
                if isinstance(col, str) and col.strip().lower() not in approved_palette:
                    violations.append(
                        {
                            "code": "palette_drift",
                            "figure_id": fid,
                            "message": f"Figure '{fid}' uses unapproved color '{col}' outside locked series palette.",
                        }
                    )
        if approved_fonts and isinstance(fig.get("fonts"), list):
            for fnt in fig["fonts"]:
                if isinstance(fnt, str) and fnt.strip().lower() not in approved_fonts:
                    violations.append(
                        {
                            "code": "font_drift",
                            "figure_id": fid,
                            "message": f"Figure '{fid}' uses unapproved font '{fnt}' outside locked series typography.",
                        }
                    )

    report = {
        "command": "verify-data-grounding",
        "spec_path": str(spec_path),
        "data_path": str(data_path),
        "data_sha256": sha256_file(data_path),
        "raw_row_count": len(rows),
        "series_checked": len(series_list),
        "points_checked": checked_points,
        "figures_checked": len(figures),
        "ok": len(violations) == 0,
        "violations": violations,
        "warnings": warnings,
    }
    write_report(report, args.output)
    return 0 if report["ok"] else 1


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

    case_id = res.get("case_id")
    if not isinstance(case_id, str) or not case_id.strip():
        violations.append({"code": "missing_case_id", "message": "case_id must be a non-empty string."})

    status = res.get("status")
    if status not in VALID_STATUSES:
        violations.append(
            {"code": "invalid_status", "message": f"status '{status}' not in {sorted(VALID_STATUSES)}."}
        )

    # Extra required output_contract fields if requested
    if args.require_fields:
        for field in [f.strip() for f in args.require_fields.split(",") if f.strip()]:
            if field not in res or res[field] is None:
                violations.append(
                    {"code": "missing_contract_field", "message": f"Required contract field '{field}' is missing."}
                )

    # Validate portable relative sources with SHA-256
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
            if not is_portable_relative_path(spath):
                violations.append(
                    {
                        "code": "non_portable_source_path",
                        "message": f"sources[{idx}].path '{spath}' must be a portable relative path.",
                    }
                )
            if not isinstance(sdigest, str) or not HEX64_RE.match(sdigest):
                violations.append(
                    {
                        "code": "invalid_source_sha256",
                        "message": f"sources[{idx}].sha256 must be a valid 64-hex SHA-256 digest.",
                    }
                )

    # Validate rendered preview artifacts & reusable style config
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
            if not is_portable_relative_path(apath):
                violations.append(
                    {
                        "code": "non_portable_artifact_path",
                        "message": f"Artifact path '{apath}' must be a portable relative path.",
                    }
                )
            if not isinstance(adigest, str) or not HEX64_RE.match(adigest):
                violations.append(
                    {
                        "code": "invalid_artifact_sha256",
                        "message": f"Artifact '{apath}' missing valid 64-hex sha256.",
                    }
                )
            ext = Path(str(apath or "")).suffix.lower()
            if ext in (".png", ".svg", ".pdf"):
                preview_count += 1
            if base_dir and is_portable_relative_path(apath):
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

    style_ref = res.get("style_config")
    if isinstance(style_ref, str):
        if not is_portable_relative_path(style_ref):
            violations.append(
                {"code": "non_portable_style_config", "message": f"style_config path '{style_ref}' must be relative."}
            )
        elif base_dir and not (base_dir / style_ref).is_file():
            violations.append(
                {"code": "missing_style_config_file", "message": f"Referenced style_config not found: {base_dir / style_ref}"}
            )
    elif isinstance(style_ref, dict) and "path" in style_ref:
        if not is_portable_relative_path(style_ref.get("path")):
            violations.append(
                {
                    "code": "non_portable_style_config",
                    "message": f"style_config.path '{style_ref.get('path')}' must be relative.",
                }
            )
        if "sha256" in style_ref and (
            not isinstance(style_ref["sha256"], str) or not HEX64_RE.match(style_ref["sha256"])
        ):
            violations.append(
                {"code": "invalid_style_config_sha256", "message": "style_config.sha256 must be valid 64-hex."}
            )
    elif status == "completed":
        violations.append(
            {
                "code": "missing_style_config",
                "message": "Completed series-unification result must reference a reusable style_config.",
            }
        )

    # Validate structured typed uncertainties and honesty gate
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
                        "message": f"uncertainties[{idx}] must be a structured object with type/severity/description.",
                    }
                )
                continue
            utype = unc.get("type")
            usev = unc.get("severity")
            udesc = unc.get("description")
            if not isinstance(utype, str) or not utype.strip():
                violations.append({"code": "missing_uncertainty_type", "message": f"uncertainties[{idx}] missing type."})
            if not isinstance(usev, str) or usev.strip().lower() not in VALID_SEVERITIES:
                violations.append(
                    {
                        "code": "invalid_uncertainty_severity",
                        "message": f"uncertainties[{idx}].severity '{usev}' not in {sorted(VALID_SEVERITIES)}.",
                    }
                )
            if not isinstance(udesc, str) or not udesc.strip():
                violations.append(
                    {"code": "missing_uncertainty_description", "message": f"uncertainties[{idx}] missing description."}
                )
            if (isinstance(usev, str) and usev.strip().lower() in BLOCKING_SEVERITIES) or (
                isinstance(utype, str) and utype.strip().lower() in BLOCKING_UNCERTAINTY_TYPES
            ):
                blocking_reasons.append(f"uncertainty:{utype}/{usev}")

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
        description="Zero-dependency audit CLI for scientific figure series asset reuse & style unification.",
    )
    sub = parser.add_subparsers(dest="command", required=True)

    p1 = sub.add_parser("inspect-figure", help="Inspect rendered PNG/SVG/PDF metadata, non-blank pixels & SHA-256.")
    p1.add_argument("--path", required=True, help="Path to rendered PNG, SVG, or PDF figure.")
    p1.add_argument("--min-width", type=int, default=300, help="Minimum width in px (default: 300).")
    p1.add_argument("--min-height", type=int, default=200, help="Minimum height in px (default: 200).")
    p1.add_argument("--min-dpi", type=float, default=72.0, help="Minimum DPI when pHYs is present (default: 72).")
    p1.add_argument("--min-font-pt", type=float, default=10.0, help="Minimum legible SVG font size in pt (default: 10).")
    p1.add_argument("--max-aspect-ratio", type=float, default=6.0, help="Maximum allowed aspect ratio (default: 6.0).")
    p1.add_argument("-o", "--output", help="Optional JSON report output path.")
    p1.set_defaults(func=cmd_inspect_figure)

    p2 = sub.add_parser("verify-data-grounding", help="Verify plotted series & style rules against raw data.")
    p2.add_argument("--spec", required=True, help="Path to figure/series specification JSON.")
    p2.add_argument("--data", required=True, help="Path to raw input dataset (.csv, .tsv, or .json).")
    p2.add_argument("--style-config", help="Optional reusable style_config.json for series palette/font/asset checks.")
    p2.add_argument("--tol", type=float, default=1e-6, help="Relative/absolute numeric tolerance (default: 1e-6).")
    p2.add_argument("-o", "--output", help="Optional JSON report output path.")
    p2.set_defaults(func=cmd_verify_data_grounding)

    p3 = sub.add_parser("verify-result", help="Validate result.json contract, previews, SHA-256 & honesty gate.")
    p3.add_argument("--result", required=True, help="Path to result.json.")
    p3.add_argument("--base-dir", help="Optional output base directory to verify artifact existence and SHA-256.")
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
