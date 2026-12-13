#!/usr/bin/env python3
"""Pure Python 3.9+ stdlib single-pass & 3-gate audit CLI for scientific figure series unification (G01).

Subcommands:
  0. audit-all       Single-pass non-blocking audit combining figure visual/SVG QA (with
                     deduplicated SVG <image> counting & <=5% aspect-ratio distortion check),
                     cross-figure series_style_tokens consistency (palette/font/stroke),
                     optional data parity, and result.json output_contract + missing-asset
                     honesty gate in ONE CLI call.
  1. inspect-figure  Verify PNG/SVG/PDF geometry, DPI >= 300, non-blank render, clipping,
                     deduplicated SVG <image> assets, aspect-ratio fidelity & SHA-256.
  2. verify-series   Cross-figure series consistency (palette, typography hierarchy, markers,
                     linestyles, schematic tokens, legend fidelity, panel labels, axis ticks,
                     asset reuse, optional data-to-plot numerical parity, and rendered visual QA).
  3. verify-result   Validate result.json contract (honoring native output_contract fields,
                     /input/... & /app/... & relative POSIX paths, plain-string or object
                     sources/uncertainties, optional sha256 verification, and honesty gate).

Exit codes:
  Default (contract-friendly non-blocking):
    0 = audit completed (inspect JSON `ok`, `errors`, `warnings`)
    2 = unrecoverable CLI usage, I/O, or JSON parse error
  With `--strict`:
    0 = zero errors
    1 = one or more audit errors detected
    2 = CLI usage, I/O, or JSON parse error
"""
from __future__ import annotations

import argparse
import base64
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
CSS_FONT_SIZE_RE = re.compile(r"font-size\s*:\s*([^;]+)", flags=re.IGNORECASE)
CSS_FONT_FAMILY_RE = re.compile(r"font-family\s*:\s*([^;]+)", flags=re.IGNORECASE)
CSS_STROKE_WIDTH_RE = re.compile(r"stroke-width\s*:\s*([^;]+)", flags=re.IGNORECASE)
CSS_FONT_SHORTHAND_RE = re.compile(
    r"(?:^|;)\s*font\s*:\s*[^;]*?\b(\d+(?:\.\d+)?)\s*(pt|px)\b", flags=re.IGNORECASE
)
PNG_SIGNATURE = b"\x89PNG\r\n\x1a\n"
DEFAULT_MAX_ASPECT_DISTORTION_PCT = 5.0
NEUTRAL_HEX_COLORS: Set[str] = {
    "#000000",
    "#ffffff",
    "#1a1a1a",
    "#333333",
    "#4d4d4d",
    "#666666",
    "#7f7f7f",
    "#cccccc",
    "#d9d9d9",
    "#f5f5f5",
}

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
SCHEMATIC_NUMERIC_TOKENS: Tuple[str, ...] = (
    "node_stroke_width",
    "connector_stroke_width",
    "corner_radius",
    "arrow_head_length",
    "arrow_head_width",
    "node_spacing_x",
    "node_spacing_y",
)


def sha256_file(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as fh:
        for chunk in iter(lambda: fh.read(65536), b""):
            h.update(chunk)
    return h.hexdigest()


def validate_contract_path(raw_path: Any) -> Tuple[bool, Optional[str], Optional[str]]:
    """Validate a path for Harbor & portable contracts.

    Accepts relative POSIX paths AND absolute POSIX paths (`/input/...`, `/app/...`,
    `/tmp/...`, etc.). Rejects empty paths, backslashes, URLs, Windows drive paths,
    and `..` parent traversal. Returns `(ok, error_reason, warning_note)`.
    """
    if not isinstance(raw_path, str) or not raw_path.strip():
        return False, "empty_path", None
    p = raw_path.strip()
    if "\\" in p:
        return False, "backslash_not_posix", None
    if "://" in p or re.match(r"^[A-Za-z]:/", p):
        return False, "uri_or_windows_path", None

    is_abs = p.startswith("/")
    trimmed = p.lstrip("/")
    if not trimmed:
        return False, "empty_path", None
    parts = trimmed.split("/")
    if any(part in ("", ".", "..") for part in parts):
        return False, "unsafe_path_segment", None
    if is_abs:
        return True, None, None
    return True, None, None


def resolve_contract_path(raw_path: str, base_dir: Optional[Path]) -> Optional[Path]:
    p = raw_path.strip()
    if p.startswith("/"):
        return Path(p)
    if base_dir is not None:
        return base_dir / p
    return Path(p)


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


def _exit_code(ok: bool, strict: bool) -> int:
    if ok:
        return 0
    return 1 if strict else 0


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
    errors: List[Dict[str, Any]] = []
    warnings: List[str] = []
    meta: Dict[str, Any] = {"format": "png"}

    if len(data) < 24 or data[:8] != PNG_SIGNATURE:
        errors.append({"code": "invalid_png_signature", "message": "Missing or corrupt PNG signature."})
        return meta, errors, warnings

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
            errors.append({"code": "truncated_png_chunk", "message": f"Chunk {ctype!r} extends past EOF."})
            return meta, errors, warnings
        cdata = data[pos : pos + length]
        pos += length + 4

        if ctype == b"IHDR":
            if length != 13:
                errors.append({"code": "invalid_ihdr", "message": f"IHDR length {length} != 13."})
                return meta, errors, warnings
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
        errors.append({"code": "missing_ihdr", "message": "PNG missing IHDR chunk."})
        return meta, errors, warnings
    if not idat_parts:
        errors.append({"code": "missing_idat", "message": "PNG contains no IDAT chunks."})
        return meta, errors, warnings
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
        errors.append({"code": "invalid_ihdr_values", "message": "Invalid IHDR dimensions or color/filter config."})
        return meta, errors, warnings

    if width < min_width or height < min_height:
        errors.append(
            {
                "code": "low_resolution",
                "message": f"PNG resolution {width}x{height} below minimum {min_width}x{min_height}.",
            }
        )
    if aspect_ratio > max_aspect_ratio:
        errors.append(
            {
                "code": "extreme_aspect_ratio",
                "message": f"Aspect ratio {aspect_ratio} exceeds max {max_aspect_ratio}.",
            }
        )
    if dpi_x is not None and dpi_y is not None:
        if min(dpi_x, dpi_y) < min_dpi - 0.5:
            errors.append(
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
        errors.append({"code": "corrupt_idat", "message": f"Failed to decompress IDAT: {exc}"})
        return meta, errors, warnings

    if interlace == 0:
        try:
            rows = _unfilter_png_scanlines(raw, width, height, channels, bit_depth)
        except ValueError as exc:
            errors.append({"code": "corrupt_scanlines", "message": str(exc)})
            return meta, errors, warnings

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
            errors.append(
                {
                    "code": "blank_render",
                    "message": f"PNG appears blank (unique_samples={len(unique_pixels)}, non_bg={non_bg_fraction}).",
                }
            )
        if border_non_bg_frac > 0.35:
            msg = f"High non-background pixel fraction on outer border ({border_non_bg_frac}); possible clipping."
            if strict_clipping:
                errors.append({"code": "border_clipping", "message": msg})
            else:
                warnings.append(msg)
    else:
        unique_bytes = len(set(raw[:65536]))
        is_blank = len(raw) == 0 or unique_bytes <= 2
        meta.update({"unique_byte_samples": unique_bytes, "is_blank": is_blank})
        if is_blank:
            errors.append({"code": "blank_render", "message": "Interlaced PNG payload appears blank."})

    return meta, errors, warnings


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


def _parse_font_size_pt(raw: str, *, px_is_pt: bool = False) -> Optional[float]:
    m = NUM_UNIT_RE.match(raw)
    if not m:
        return None
    val = float(m.group(1))
    unit = m.group(2).lower()
    if unit in ("", "pt"):
        return val
    if unit == "px":
        return val if px_is_pt else round(val * 72.0 / 96.0, 2)
    return None


def _natural_dimensions_from_bytes(img_bytes: bytes) -> Optional[Tuple[float, float]]:
    """Extract natural (width, height) from PNG, JPEG, or SVG bytes using pure stdlib."""
    if len(img_bytes) >= 24 and img_bytes.startswith(PNG_SIGNATURE) and img_bytes[12:16] == b"IHDR":
        w, h = struct.unpack(">II", img_bytes[16:24])
        if w > 0 and h > 0:
            return float(w), float(h)
    if len(img_bytes) >= 4 and img_bytes[:2] == b"\xff\xd8":
        i = 2
        n = len(img_bytes)
        sof_markers = {0xC0, 0xC1, 0xC2, 0xC3, 0xC5, 0xC6, 0xC7, 0xC9, 0xCA, 0xCB, 0xCD, 0xCE, 0xCF}
        while i + 4 < n:
            if img_bytes[i] != 0xFF:
                i += 1
                continue
            while i < n and img_bytes[i] == 0xFF:
                i += 1
            if i >= n:
                break
            marker = img_bytes[i]
            i += 1
            if marker in (0xD8, 0xD9, 0x01) or (0xD0 <= marker <= 0xD7):
                continue
            if i + 2 > n:
                break
            seg_len = struct.unpack(">H", img_bytes[i : i + 2])[0]
            if marker in sof_markers and i + 7 <= n:
                h, w = struct.unpack(">HH", img_bytes[i + 3 : i + 7])
                if w > 0 and h > 0:
                    return float(w), float(h)
                break
            if seg_len < 2:
                break
            i += seg_len
    trimmed = img_bytes.lstrip()
    if trimmed.startswith(b"<") and b"<svg" in trimmed[:512].lower():
        try:
            sub_root = ET.fromstring(img_bytes.decode("utf-8"))
            sw = _parse_svg_length_px(sub_root.attrib.get("width"))
            sh = _parse_svg_length_px(sub_root.attrib.get("height"))
            vb = sub_root.attrib.get("viewBox") or sub_root.attrib.get("viewbox")
            if vb and (sw is None or sh is None):
                parts = re.split(r"[\s,]+", vb.strip())
                if len(parts) == 4:
                    sw = sw or try_float(parts[2])
                    sh = sh or try_float(parts[3])
            if sw and sh and sw > 0 and sh > 0:
                return float(sw), float(sh)
        except (UnicodeDecodeError, ET.ParseError):
            pass
    return None


def _extract_svg_image_href(elem: ET.Element) -> Tuple[Optional[str], bool]:
    """Return deduplicated href for an SVG <image> element and a conflict flag.

    SVG 1.1 + SVG 2 compatibility frequently emits BOTH `href` and `xlink:href`
    with identical URIs on the same `<image>` node; this counts that placement
    exactly ONCE instead of double-counting it.
    """
    vals: List[str] = []
    for k, v in elem.attrib.items():
        local_k = k.split("}")[-1].lower()
        if local_k == "href" and isinstance(v, str) and v.strip():
            vals.append(v.strip())
    if not vals:
        return None, False
    unique_vals = list(dict.fromkeys(vals))
    return unique_vals[0], len(unique_vals) > 1


def _parse_primary_font_family(raw: Optional[str]) -> Optional[str]:
    if not raw or not isinstance(raw, str):
        return None
    primary = raw.split(",")[0].strip().strip("'\" ").strip()
    return primary if primary else None


def _inspect_svg(
    data: bytes,
    min_width: int,
    min_height: int,
    min_font_pt: float,
    max_aspect_ratio: float,
    *,
    file_path: Optional[Path] = None,
    max_aspect_distortion_pct: float = DEFAULT_MAX_ASPECT_DISTORTION_PCT,
) -> Tuple[Dict[str, Any], List[Dict[str, Any]], List[str]]:
    errors: List[Dict[str, Any]] = []
    warnings: List[str] = []
    meta: Dict[str, Any] = {"format": "svg"}

    try:
        root = ET.fromstring(data.decode("utf-8"))
    except (UnicodeDecodeError, ET.ParseError) as exc:
        errors.append({"code": "corrupt_svg", "message": f"Invalid SVG XML: {exc}"})
        return meta, errors, warnings

    local_root = root.tag.split("}")[-1].lower()
    if local_root != "svg":
        errors.append({"code": "invalid_svg_root", "message": f"Root is <{local_root}>, expected <svg>."})
        return meta, errors, warnings

    raw_w_attr = root.attrib.get("width")
    raw_h_attr = root.attrib.get("height")
    width = _parse_svg_length_px(raw_w_attr)
    height = _parse_svg_length_px(raw_h_attr)
    viewbox_raw = root.attrib.get("viewBox") or root.attrib.get("viewbox")
    vb_w = vb_h = None
    if viewbox_raw:
        parts = re.split(r"[\s,]+", viewbox_raw.strip())
        if len(parts) == 4:
            vb_w, vb_h = try_float(parts[2]), try_float(parts[3])
            if width is None and vb_w is not None:
                width = vb_w
            if height is None and vb_h is not None:
                height = vb_h

    # Detect Matplotlib-style pt user-units (e.g. width="504pt" viewBox="0 0 504 331.2")
    # where CSS `10px` inside the SVG corresponds to 10 pt (1 user-unit = 1 pt).
    px_is_pt = False
    if raw_w_attr and raw_w_attr.strip().lower().endswith("pt") and vb_w is not None:
        m_w = NUM_UNIT_RE.match(raw_w_attr)
        if m_w and abs(float(m_w.group(1)) - vb_w) <= 1.0:
            px_is_pt = True

    drawable_count = 0
    text_elements = 0
    small_fonts: List[Dict[str, Any]] = []
    colors: Set[str] = set()
    font_families: Set[str] = set()
    stroke_widths: Set[float] = set()
    text_positions: List[Tuple[float, float, str]] = []
    embedded_images: List[Dict[str, Any]] = []
    aspect_distortions: List[Dict[str, Any]] = []

    for elem in root.iter():
        tag = elem.tag.split("}")[-1].lower()
        if tag in SVG_DRAWABLE_TAGS:
            drawable_count += 1

        # Extract font-family across SVG elements
        ff_raw = elem.attrib.get("font-family")
        if not ff_raw and "style" in elem.attrib:
            m_ff = CSS_FONT_FAMILY_RE.search(elem.attrib["style"])
            if m_ff:
                ff_raw = m_ff.group(1)
        primary_ff = _parse_primary_font_family(ff_raw)
        if primary_ff:
            font_families.add(primary_ff)

        # Extract stroke-width across drawable elements
        sw_raw = elem.attrib.get("stroke-width")
        if not sw_raw and "style" in elem.attrib:
            m_sw = CSS_STROKE_WIDTH_RE.search(elem.attrib["style"])
            if m_sw:
                sw_raw = m_sw.group(1)
        if sw_raw:
            sw_val = _parse_svg_length_px(sw_raw)
            if sw_val is not None and sw_val > 0:
                stroke_widths.add(round(sw_val, 3))

        # Deduplicated <image> placement & aspect-ratio distortion audit
        if tag == "image":
            href, href_conflict = _extract_svg_image_href(elem)
            if href_conflict:
                errors.append(
                    {
                        "code": "conflicting_svg_image_href",
                        "message": f"SVG <image> #{len(embedded_images)} has conflicting href and xlink:href attributes.",
                    }
                )
            rw = _parse_svg_length_px(elem.attrib.get("width"))
            rh = _parse_svg_length_px(elem.attrib.get("height"))
            par = (elem.attrib.get("preserveAspectRatio") or "").strip()
            nw = try_float(elem.attrib.get("data-natural-width"))
            nh = try_float(elem.attrib.get("data-natural-height"))
            img_sha256: Optional[str] = None
            href_kind = "none"

            if isinstance(href, str):
                if href.startswith("data:image/"):
                    href_kind = "data_uri"
                    if ";base64," in href:
                        try:
                            raw_b64 = href.split(";base64,", 1)[1]
                            img_bytes = base64.b64decode(raw_b64, validate=False)
                            img_sha256 = hashlib.sha256(img_bytes).hexdigest()
                            if nw is None or nh is None:
                                dims = _natural_dimensions_from_bytes(img_bytes)
                                if dims:
                                    nw, nh = dims
                        except Exception:
                            warnings.append(f"SVG <image> #{len(embedded_images)} has undecodable base64 data URI.")
                elif href.startswith("#"):
                    href_kind = "fragment"
                else:
                    href_kind = "file_ref"
                    if (nw is None or nh is None) and file_path is not None:
                        cand = (file_path.parent / href).resolve()
                        if cand.is_file():
                            try:
                                img_bytes = cand.read_bytes()
                                img_sha256 = hashlib.sha256(img_bytes).hexdigest()
                                dims = _natural_dimensions_from_bytes(img_bytes)
                                if dims:
                                    nw, nh = dims
                            except OSError:
                                pass

            distortion_pct: Optional[float] = None
            if nw and nh and nw > 0 and nh > 0 and rw and rh and rw > 0 and rh > 0:
                nat_ratio = nw / nh
                ren_ratio = rw / rh
                distortion_pct = round(abs(ren_ratio - nat_ratio) / nat_ratio * 100.0, 2)
                if distortion_pct > max_aspect_distortion_pct:
                    aspect_distortions.append(
                        {
                            "image_index": len(embedded_images),
                            "natural_ratio": round(nat_ratio, 4),
                            "rendered_ratio": round(ren_ratio, 4),
                            "distortion_pct": distortion_pct,
                            "preserveAspectRatio": par or "default",
                        }
                    )
            if par.lower() == "none":
                aspect_distortions.append(
                    {
                        "image_index": len(embedded_images),
                        "reason": "preserveAspectRatio='none' allows non-uniform stretching",
                        "distortion_pct": distortion_pct,
                    }
                )

            embedded_images.append(
                {
                    "index": len(embedded_images),
                    "href_kind": href_kind,
                    "sha256": img_sha256,
                    "rendered_width": rw,
                    "rendered_height": rh,
                    "natural_width": nw,
                    "natural_height": nh,
                    "preserveAspectRatio": par or "xMidYMid meet",
                    "distortion_pct": distortion_pct,
                }
            )

        if tag in ("text", "tspan"):
            text_elements += 1
            fs_raw = elem.attrib.get("font-size")
            if not fs_raw and "style" in elem.attrib:
                m = CSS_FONT_SIZE_RE.search(elem.attrib["style"])
                if m:
                    fs_raw = m.group(1).strip()
                else:
                    m2 = CSS_FONT_SHORTHAND_RE.search(elem.attrib["style"])
                    if m2:
                        fs_raw = f"{m2.group(1)}{m2.group(2)}"
            if fs_raw:
                pt = _parse_font_size_pt(fs_raw, px_is_pt=px_is_pt)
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
            "font_families": sorted(font_families),
            "stroke_widths": sorted(stroke_widths),
            "embedded_image_count": len(embedded_images),
            "embedded_images": embedded_images,
            "aspect_distortions": aspect_distortions,
            "small_fonts": small_fonts,
            "overlapping_text_pairs": overlaps,
        }
    )

    if drawable_count == 0:
        errors.append({"code": "blank_svg", "message": "SVG contains zero drawable elements."})
    if width is None or height is None or width <= 0 or height <= 0:
        errors.append({"code": "missing_svg_dimensions", "message": "SVG missing valid width/height or viewBox."})
    else:
        if width < min_width or height < min_height:
            errors.append(
                {"code": "low_resolution", "message": f"SVG {width}x{height} below minimum {min_width}x{min_height}."}
            )
        if aspect_ratio > max_aspect_ratio:
            errors.append(
                {"code": "extreme_aspect_ratio", "message": f"SVG aspect ratio {aspect_ratio} > {max_aspect_ratio}."}
            )
    if small_fonts:
        errors.append(
            {
                "code": "illegible_font_size",
                "message": f"Found {len(small_fonts)} SVG text element(s) below {min_font_pt} pt.",
                "details": small_fonts[:10],
            }
        )
    if overlaps:
        errors.append(
            {
                "code": "overlapping_svg_text",
                "message": f"Found {len(overlaps)} colliding SVG text element pair(s).",
                "details": overlaps[:5],
            }
        )
    if aspect_distortions:
        errors.append(
            {
                "code": "aspect_ratio_distortion",
                "message": (
                    f"Found {len(aspect_distortions)} embedded SVG <image> element(s) with "
                    f"aspect-ratio distortion > {max_aspect_distortion_pct}% or preserveAspectRatio='none'."
                ),
                "details": aspect_distortions[:5],
            }
        )
    return meta, errors, warnings


def _inspect_pdf(data: bytes, max_aspect_ratio: float) -> Tuple[Dict[str, Any], List[Dict[str, Any]], List[str]]:
    errors: List[Dict[str, Any]] = []
    warnings: List[str] = []
    meta: Dict[str, Any] = {"format": "pdf"}

    if not data.startswith(b"%PDF-"):
        errors.append({"code": "invalid_pdf_header", "message": "File does not start with %PDF-."})
        return meta, errors, warnings
    if b"%%EOF" not in data[-2048:] and b"%%EOF" not in data:
        errors.append({"code": "missing_pdf_eof", "message": "PDF missing %%EOF trailer."})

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
        errors.append({"code": "zero_pdf_pages", "message": "PDF contains zero /Type /Page objects."})
    if non_empty_streams == 0:
        errors.append({"code": "blank_pdf", "message": "PDF contains no non-empty content streams."})
    if width_pt is None or height_pt is None or width_pt <= 0 or height_pt <= 0:
        warnings.append("PDF /MediaBox not found or invalid.")
    elif aspect_ratio > max_aspect_ratio:
        errors.append(
            {"code": "extreme_aspect_ratio", "message": f"PDF aspect ratio {aspect_ratio} > {max_aspect_ratio}."}
        )
    return meta, errors, warnings


def _inspect_figure_file(
    path: Path,
    *,
    min_width: int,
    min_height: int,
    min_dpi: float,
    min_font_pt: float,
    max_aspect_ratio: float,
    strict_clipping: bool = False,
    max_aspect_distortion_pct: float = DEFAULT_MAX_ASPECT_DISTORTION_PCT,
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
        meta, errors, warnings = _inspect_png(
            data, min_width, min_height, min_dpi, max_aspect_ratio, strict_clipping=strict_clipping, file_path=path
        )
    elif ext == ".svg":
        meta, errors, warnings = _inspect_svg(
            data,
            min_width,
            min_height,
            min_font_pt,
            max_aspect_ratio,
            file_path=path,
            max_aspect_distortion_pct=max_aspect_distortion_pct,
        )
    elif ext == ".pdf" or (ext == "" and data.startswith(b"%PDF-")):
        meta, errors, warnings = _inspect_pdf(data, max_aspect_ratio)
    else:
        meta = {"format": ext or "unknown"}
        errors = [{"code": "unsupported_format", "message": f"Unsupported figure format: {ext or 'unknown'}"}]
        warnings = []
    return meta, errors, warnings, size_bytes, digest


def cmd_inspect_figure(args: argparse.Namespace) -> int:
    path = Path(args.path)
    if not path.is_file():
        err = [{"code": "file_not_found", "message": f"File not found: {path}"}]
        write_report(
            {
                "command": "inspect-figure",
                "ok": False,
                "error": f"File not found: {path}",
                "errors": err,
                "violations": err,
                "warnings": [],
            },
            args.output,
        )
        return 2

    meta, errors, warnings, size_bytes, digest = _inspect_figure_file(
        path,
        min_width=args.min_width,
        min_height=args.min_height,
        min_dpi=args.min_dpi,
        min_font_pt=args.min_font_pt,
        max_aspect_ratio=args.max_aspect_ratio,
        strict_clipping=args.strict_clipping,
        max_aspect_distortion_pct=float(getattr(args, "max_aspect_distortion_pct", DEFAULT_MAX_ASPECT_DISTORTION_PCT)),
    )
    report = {
        "command": "inspect-figure",
        "path": str(path),
        "size_bytes": size_bytes,
        "sha256": digest,
        "metadata": meta,
        "ok": len(errors) == 0,
        "errors": errors,
        "violations": errors,
        "warnings": warnings,
    }
    write_report(report, args.output)
    return _exit_code(report["ok"], bool(args.strict))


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
    blocks: List[Dict[str, Any]] = [style_cfg]
    tokens = style_cfg.get("series_style_tokens")
    if isinstance(tokens, dict):
        blocks.append(tokens)
    for blk in blocks:
        pal = blk.get("palette")
        if isinstance(pal, list):
            out.update(c.strip().lower() for c in pal if isinstance(c, str))
        elif isinstance(pal, dict):
            out.update(c.strip().lower() for c in pal.values() if isinstance(c, str))
    series_styles = style_cfg.get("series_styles")
    if isinstance(series_styles, dict):
        for st in series_styles.values():
            if isinstance(st, dict) and isinstance(st.get("color"), str):
                out.add(st["color"].strip().lower())
    schematic = style_cfg.get("schematic")
    if isinstance(schematic, dict) and isinstance(schematic.get("role_styles"), dict):
        for rs in schematic["role_styles"].values():
            if isinstance(rs, dict):
                for key in ("fill", "stroke"):
                    if isinstance(rs.get(key), str):
                        out.add(rs[key].strip().lower())
    return out


def _extract_font_set(style_cfg: Dict[str, Any]) -> Set[str]:
    out: Set[str] = set()
    blocks: List[Dict[str, Any]] = [style_cfg]
    tokens = style_cfg.get("series_style_tokens")
    if isinstance(tokens, dict):
        blocks.append(tokens)
    for blk in blocks:
        if isinstance(blk.get("font_family"), str):
            out.add(blk["font_family"].strip().lower())
        for f in blk.get("allowed_fonts") or []:
            if isinstance(f, str):
                out.add(f.strip().lower())
        typo = blk.get("typography")
        if isinstance(typo, dict):
            if isinstance(typo.get("font_family"), str):
                out.add(typo["font_family"].strip().lower())
            for f in typo.get("allowed_fonts") or []:
                if isinstance(f, str):
                    out.add(f.strip().lower())
    return out


def _extract_stroke_widths(style_cfg: Dict[str, Any]) -> Set[float]:
    out: Set[float] = set()
    blocks: List[Dict[str, Any]] = [style_cfg]
    tokens = style_cfg.get("series_style_tokens")
    if isinstance(tokens, dict):
        blocks.append(tokens)
    for blk in blocks:
        strokes = blk.get("strokes")
        if isinstance(strokes, dict):
            for k, v in strokes.items():
                if "capsize" in k or "marker" in k:
                    continue
                val = try_float(v)
                if val is not None and val > 0:
                    out.add(round(val, 3))
        schematic = blk.get("schematic")
        if isinstance(schematic, dict):
            for k in ("node_stroke_width", "connector_stroke_width"):
                val = try_float(schematic.get(k))
                if val is not None and val > 0:
                    out.add(round(val, 3))
    return out


def _audit_cross_figure_svgs(
    svg_metas: Dict[str, Dict[str, Any]],
    style_cfg: Optional[Dict[str, Any]],
    expected_image_counts: Optional[Dict[str, int]] = None,
) -> List[Dict[str, Any]]:
    """Audit cross-figure palette, font-family, stroke-width, and deduplicated SVG <image> counts."""
    errors: List[Dict[str, Any]] = []
    if not svg_metas:
        return errors

    allowed_palette = _extract_palette_set(style_cfg) if isinstance(style_cfg, dict) else set()
    allowed_fonts = _extract_font_set(style_cfg) if isinstance(style_cfg, dict) else set()
    allowed_strokes = _extract_stroke_widths(style_cfg) if isinstance(style_cfg, dict) else set()

    observed_primary_fonts: Dict[str, Set[str]] = {}
    for fid, meta in svg_metas.items():
        # 1. Font-family drift vs locked style_config
        ff_list = meta.get("font_families") or []
        norm_ffs = {f.strip().lower() for f in ff_list if isinstance(f, str) and f.strip()}
        if norm_ffs:
            observed_primary_fonts[fid] = norm_ffs
            if allowed_fonts:
                disallowed = sorted(norm_ffs - allowed_fonts)
                if disallowed:
                    errors.append(
                        {
                            "code": "cross_figure_font_drift",
                            "figure_id": fid,
                            "message": (
                                f"SVG '{fid}' uses font family {disallowed} outside locked "
                                f"series_style_tokens allowed_fonts {sorted(allowed_fonts)}."
                            ),
                        }
                    )

        # 2. Palette mismatch vs locked style_config (ignoring neutral ink/bg)
        if allowed_palette:
            svg_colors = {c.strip().lower() for c in (meta.get("palette_hex") or []) if isinstance(c, str)}
            unexpected = sorted(c for c in svg_colors if c not in allowed_palette and c not in NEUTRAL_HEX_COLORS)
            if unexpected:
                errors.append(
                    {
                        "code": "cross_figure_palette_mismatch",
                        "figure_id": fid,
                        "message": (
                            f"SVG '{fid}' uses off-palette colors {unexpected[:8]} not in locked "
                            "series_style_tokens palette."
                        ),
                    }
                )

        # 3. Stroke-width drift vs locked style_config
        if allowed_strokes:
            svg_strokes = [float(s) for s in (meta.get("stroke_widths") or []) if try_float(s) is not None]
            drifted = [
                s
                for s in svg_strokes
                if s > 0.8 and all(abs(s - target) > 0.35 for target in allowed_strokes)
            ]
            if drifted:
                errors.append(
                    {
                        "code": "cross_figure_stroke_drift",
                        "figure_id": fid,
                        "message": (
                            f"SVG '{fid}' stroke widths {drifted[:6]} drift from locked "
                            f"series_style_tokens strokes {sorted(allowed_strokes)}."
                        ),
                    }
                )

        # 4. Deduplicated SVG <image> placement count check
        if expected_image_counts and fid in expected_image_counts:
            exp_n = expected_image_counts[fid]
            got_n = int(meta.get("embedded_image_count", 0))
            if got_n != exp_n:
                errors.append(
                    {
                        "code": "svg_image_count_mismatch",
                        "figure_id": fid,
                        "message": (
                            f"SVG '{fid}' has {got_n} deduplicated <image> placement(s), "
                            f"expected {exp_n}."
                        ),
                    }
                )

    # 5. Cross-figure font consistency even when allowed_fonts has multiple options or is absent
    if len(observed_primary_fonts) >= 2:
        all_font_sets = list(observed_primary_fonts.values())
        common = set.intersection(*all_font_sets)
        if not common:
            errors.append(
                {
                    "code": "cross_figure_font_drift",
                    "message": (
                        "Figures across the series use disjoint font families: "
                        f"{ {k: sorted(v) for k, v in observed_primary_fonts.items()} }."
                    ),
                }
            )

    return errors


def _check_style_config_integrity(
    style_cfg: Dict[str, Any], min_font_pt: float, min_dpi: float
) -> List[Dict[str, Any]]:
    errors: List[Dict[str, Any]] = []
    typo = style_cfg.get("typography")
    if isinstance(typo, dict):
        cfg_min = try_float(typo.get("min_font_pt"))
        if cfg_min is not None and cfg_min < min_font_pt:
            errors.append(
                {"code": "illegible_font_size", "message": f"style_config min_font_pt={cfg_min} < {min_font_pt}."}
            )
        sizes = typo.get("sizes_pt")
        if isinstance(sizes, dict):
            for role, raw_sz in sizes.items():
                sz = try_float(raw_sz)
                if sz is not None and sz < min_font_pt:
                    errors.append(
                        {
                            "code": "illegible_font_size",
                            "message": f"style_config typography.sizes_pt.{role}={sz} pt < {min_font_pt} pt.",
                        }
                    )
            title_sz = try_float(sizes.get("title"))
            axis_sz = try_float(sizes.get("axis_label"))
            tick_sz = try_float(sizes.get("tick_label"))
            if title_sz is not None and axis_sz is not None and title_sz < axis_sz:
                errors.append(
                    {
                        "code": "font_hierarchy_violation",
                        "message": f"Title font ({title_sz} pt) smaller than axis_label ({axis_sz} pt).",
                    }
                )
            if axis_sz is not None and tick_sz is not None and axis_sz < tick_sz:
                errors.append(
                    {
                        "code": "font_hierarchy_violation",
                        "message": f"axis_label font ({axis_sz} pt) smaller than tick_label ({tick_sz} pt).",
                    }
                )
    layout = style_cfg.get("layout")
    if isinstance(layout, dict) and "dpi" in layout:
        cfg_dpi = try_float(layout.get("dpi"))
        if cfg_dpi is not None and cfg_dpi < min_dpi:
            errors.append(
                {"code": "low_dpi", "message": f"style_config layout.dpi={cfg_dpi} < minimum {min_dpi}."}
            )
    return errors


def cmd_verify_series(args: argparse.Namespace) -> int:
    spec_path = Path(args.spec)
    style_path = Path(args.style_config)
    if not spec_path.is_file() or not style_path.is_file():
        err = [{"code": "file_not_found", "message": "Spec or style_config file not found."}]
        write_report(
            {
                "command": "verify-series",
                "ok": False,
                "error": "Spec or style_config file not found.",
                "errors": err,
                "violations": err,
                "warnings": [],
            },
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
                err = [{"code": "file_not_found", "message": f"Data file not found: {data_path}"}]
                write_report(
                    {
                        "command": "verify-series",
                        "ok": False,
                        "error": f"Data file not found: {data_path}",
                        "errors": err,
                        "violations": err,
                        "warnings": [],
                    },
                    args.output,
                )
                return 2
            headers, rows = _load_tabular_data(data_path)
            data_sha256 = sha256_file(data_path)
    except (OSError, json.JSONDecodeError, ValueError) as exc:
        err = [{"code": "parse_error", "message": str(exc)}]
        write_report(
            {"command": "verify-series", "ok": False, "error": str(exc), "errors": err, "violations": err, "warnings": []},
            args.output,
        )
        return 2

    errors: List[Dict[str, Any]] = []
    warnings: List[str] = []
    tol = float(args.tol)

    # A. Style config integrity
    errors.extend(_check_style_config_integrity(style_cfg, float(args.min_font_pt), float(args.min_dpi)))

    # B. Data-to-plot numerical parity & series-level unit/error-bar/style checks
    series_list = spec.get("series") if isinstance(spec.get("series"), list) else []
    checked_points = 0
    metric_units: Dict[str, str] = {}
    max_plotted_y: Optional[float] = None
    min_plotted_y: Optional[float] = None
    locked_series_styles = style_cfg.get("series_styles") if isinstance(style_cfg.get("series_styles"), dict) else {}

    for s_idx, series in enumerate(series_list):
        if not isinstance(series, dict):
            errors.append({"code": "invalid_series_entry", "message": f"Series index {s_idx} is not an object."})
            continue
        sname = str(series.get("name") or series.get("id") or f"series_{s_idx}")
        y_col = series.get("y_column") or series.get("value_column")
        declared_unit = series.get("unit")

        if isinstance(y_col, str) and isinstance(declared_unit, str) and declared_unit.strip():
            prev_u = metric_units.get(y_col)
            if prev_u is None:
                metric_units[y_col] = declared_unit.strip()
            elif prev_u != declared_unit.strip():
                errors.append(
                    {
                        "code": "cross_series_unit_mismatch",
                        "series": sname,
                        "message": f"Metric '{y_col}' has inconsistent units '{declared_unit}' vs '{prev_u}'.",
                    }
                )

        if sname in locked_series_styles and isinstance(locked_series_styles[sname], dict):
            ref_st = locked_series_styles[sname]
            for tok in ("color", "marker", "linestyle"):
                if tok in series and tok in ref_st:
                    if str(series[tok]).strip().lower() != str(ref_st[tok]).strip().lower():
                        errors.append(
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
                errors.append(
                    {"code": "missing_x_column", "series": sname, "message": f"x_column '{x_col}' not in raw data."}
                )
                continue
            if not y_col or y_col not in headers:
                errors.append(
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
                errors.append(
                    {"code": "missing_unit", "series": sname, "message": f"Series '{sname}' missing explicit unit."}
                )
            elif raw_units and declared_unit.strip() not in raw_units:
                errors.append(
                    {
                        "code": "unit_mismatch",
                        "series": sname,
                        "message": f"Series '{sname}' unit '{declared_unit}' != raw units {sorted(raw_units)}.",
                    }
                )

            if "n" in series and series["n"] is not None:
                declared_n = series["n"]
                if not isinstance(declared_n, int) or declared_n != valid_raw_count:
                    errors.append(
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
                errors.append(
                    {
                        "code": "ambiguous_error_bar",
                        "series": sname,
                        "message": f"Series '{sname}' plots error bars without valid error_bar type.",
                    }
                )

            for p_idx, pt in enumerate(points):
                if not isinstance(pt, dict):
                    errors.append(
                        {"code": "invalid_point", "series": sname, "message": f"Point {p_idx} is not an object."}
                    )
                    continue
                checked_points += 1
                x_val = pt.get("x") if "x" in pt else pt.get("key")
                y_val = pt.get("y") if "y" in pt else pt.get("value")
                k = str(x_val).strip() if x_val is not None else ""
                matched_rows = by_key.get(k, [])
                if not matched_rows:
                    errors.append(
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
                        errors.append(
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
                    errors.append(
                        {
                            "code": "dropped_valid_value",
                            "series": sname,
                            "x": x_val,
                            "message": f"Valid raw value {raw_num} for x={x_val!r} plotted as {y_val!r}.",
                        }
                    )
                    continue

                if abs(plotted_num - raw_num) > tol * max(1.0, abs(raw_num)):
                    errors.append(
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
                        errors.append(
                            {
                                "code": "error_bar_value_mismatch",
                                "series": sname,
                                "x": x_val,
                                "raw_error": raw_err,
                                "plotted_error": plot_err,
                                "message": f"Plotted error {plot_err} != raw {err_col} {raw_err} for x={x_val!r}.",
                            }
                        )

    # C. Cross-figure series consistency (palette, fonts, schematic tokens, panel labels, legend fidelity, axis ticks, assets)
    approved_palette = _extract_palette_set(style_cfg)
    approved_fonts = _extract_font_set(style_cfg)
    locked_schematic = style_cfg.get("schematic") if isinstance(style_cfg.get("schematic"), dict) else {}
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
    svg_metas: Dict[str, Dict[str, Any]] = {}
    expected_image_counts: Dict[str, int] = {}
    max_dist_pct = float(getattr(args, "max_aspect_distortion_pct", DEFAULT_MAX_ASPECT_DISTORTION_PCT))

    for fig in figures:
        if not isinstance(fig, dict):
            continue
        fid = str(fig.get("figure_id") or fig.get("id") or "unknown")

        if "expected_node_count" in fig and fig.get("node_count") != fig.get("expected_node_count"):
            errors.append(
                {
                    "code": "node_count_mismatch",
                    "figure_id": fid,
                    "message": f"Figure '{fid}' node_count={fig.get('node_count')} != {fig.get('expected_node_count')}.",
                }
            )
        if "expected_orientation" in fig and fig.get("orientation") != fig.get("expected_orientation"):
            errors.append(
                {
                    "code": "orientation_mismatch",
                    "figure_id": fid,
                    "message": f"Figure '{fid}' orientation={fig.get('orientation')} != {fig.get('expected_orientation')}.",
                }
            )

        if approved_assets and isinstance(fig.get("assets_used"), list):
            for asset in fig["assets_used"]:
                if str(asset) not in approved_assets:
                    errors.append(
                        {"code": "unmapped_asset", "figure_id": fid, "message": f"Unmapped asset '{asset}' in '{fid}'."}
                    )
        if isinstance(fig.get("expected_asset_counts"), dict):
            actual_counts = fig.get("asset_counts") if isinstance(fig.get("asset_counts"), dict) else {}
            for ak, exp_c in fig["expected_asset_counts"].items():
                if actual_counts.get(ak) != exp_c:
                    errors.append(
                        {
                            "code": "asset_count_mismatch",
                            "figure_id": fid,
                            "asset": ak,
                            "message": f"Figure '{fid}' asset '{ak}' count={actual_counts.get(ak)} != expected {exp_c}.",
                        }
                    )

        if approved_palette and isinstance(fig.get("palette"), list):
            for col in fig["palette"]:
                if isinstance(col, str) and col.strip().lower() not in approved_palette:
                    errors.append(
                        {"code": "palette_drift", "figure_id": fid, "message": f"Unapproved color '{col}' in '{fid}'."}
                    )
        if approved_fonts and isinstance(fig.get("fonts"), list):
            for fnt in fig["fonts"]:
                if isinstance(fnt, str) and fnt.strip().lower() not in approved_fonts:
                    errors.append(
                        {"code": "font_drift", "figure_id": fid, "message": f"Unapproved font '{fnt}' in '{fid}'."}
                    )

        # Schematic token consistency across figures
        fig_schem = fig.get("schematic_tokens") if isinstance(fig.get("schematic_tokens"), dict) else {}
        if locked_schematic and fig_schem:
            for tok in SCHEMATIC_NUMERIC_TOKENS:
                if tok in fig_schem and tok in locked_schematic:
                    got_v = try_float(fig_schem[tok])
                    exp_v = try_float(locked_schematic[tok])
                    if got_v is not None and exp_v is not None and abs(got_v - exp_v) > max(tol, 1e-3):
                        errors.append(
                            {
                                "code": "schematic_token_drift",
                                "figure_id": fid,
                                "token": tok,
                                "message": f"Figure '{fid}' schematic {tok}={got_v} != locked {exp_v}.",
                            }
                        )

        plbl = fig.get("panel") or fig.get("panel_label")
        if isinstance(plbl, str) and plbl.strip():
            ps = plbl.strip()
            if ps in seen_panels:
                errors.append(
                    {"code": "duplicate_panel_label", "figure_id": fid, "message": f"Duplicate panel label '{ps}'."}
                )
            seen_panels.add(ps)
            if ps.isalpha():
                pcase = "lowercase" if ps.islower() else ("uppercase" if ps.isupper() else "mixed")
                panel_cases.add(pcase)
                if expected_panel_style in ("lowercase", "uppercase") and pcase != expected_panel_style:
                    errors.append(
                        {
                            "code": "panel_label_style_drift",
                            "figure_id": fid,
                            "message": f"Panel '{ps}' is {pcase}, expected {expected_panel_style}.",
                        }
                    )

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
                                errors.append(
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

        y_limits = fig.get("y_limits")
        y_ticks = fig.get("y_ticks")
        if isinstance(y_limits, list) and len(y_limits) == 2:
            lo_lim, hi_lim = try_float(y_limits[0]), try_float(y_limits[1])
            if lo_lim is not None and hi_lim is not None:
                if hi_lim <= lo_lim:
                    errors.append(
                        {"code": "invalid_axis_limits", "figure_id": fid, "message": f"y_limits {y_limits} invalid."}
                    )
                if max_plotted_y is not None and hi_lim + tol < max_plotted_y:
                    errors.append(
                        {
                            "code": "axis_clips_data",
                            "figure_id": fid,
                            "message": f"y_limits upper {hi_lim} clips max plotted value+error {max_plotted_y:.3f}.",
                        }
                    )
                y_unit = str(fig.get("y_unit") or (series_list[0].get("unit", "") if series_list else "")).strip().lower()
                if y_unit in ("%", "pct", "percent") and lo_lim >= 0 and 80.0 < hi_lim < 100.0:
                    errors.append(
                        {
                            "code": "truncated_percentage_axis",
                            "figure_id": fid,
                            "message": f"Percentage y-axis ends at awkward bound {hi_lim} instead of clean 100.",
                        }
                    )
                if isinstance(y_ticks, list) and len(y_ticks) > 0:
                    tvals = [try_float(t) for t in y_ticks]
                    if any(t is None for t in tvals):
                        errors.append(
                            {"code": "invalid_axis_ticks", "figure_id": fid, "message": f"Non-numeric y_ticks in '{fid}'."}
                        )
                    else:
                        nums = [float(t) for t in tvals if t is not None]
                        if any(nums[i] >= nums[i + 1] for i in range(len(nums) - 1)):
                            errors.append(
                                {
                                    "code": "invalid_axis_ticks",
                                    "figure_id": fid,
                                    "message": f"y_ticks in '{fid}' must be strictly increasing without duplicates.",
                                }
                            )
                        if any(t < lo_lim - tol or t > hi_lim + tol for t in nums):
                            errors.append(
                                {
                                    "code": "tick_out_of_bounds",
                                    "figure_id": fid,
                                    "message": f"y_ticks {nums} exceed y_limits [{lo_lim}, {hi_lim}] in '{fid}'.",
                                }
                            )

        if "caption" in fig and (not isinstance(fig.get("caption"), str) or not fig["caption"].strip()):
            errors.append({"code": "missing_caption", "figure_id": fid, "message": f"Empty caption in '{fid}'."})

        # Optional visual QA on rendered figure files (supports both relative and absolute paths)
        exp_img = fig.get("expected_embedded_images")
        if exp_img is None:
            exp_img = fig.get("expected_image_count")
        if isinstance(exp_img, int) and exp_img >= 0:
            expected_image_counts[fid] = exp_img
        if isinstance(fig.get("path"), str) and fig["path"].strip() and (figures_dir or fig["path"].strip().startswith("/")):
            fpath = resolve_contract_path(fig["path"], figures_dir)
            if fpath is None or not fpath.is_file():
                errors.append(
                    {"code": "missing_figure_file", "figure_id": fid, "message": f"Rendered figure not found: {fpath}"}
                )
            else:
                visual_qa_checked += 1
                fmeta, fv, fw, _, _ = _inspect_figure_file(
                    fpath,
                    min_width=300,
                    min_height=200,
                    min_dpi=float(args.min_dpi),
                    min_font_pt=float(args.min_font_pt),
                    max_aspect_ratio=5.0,
                    max_aspect_distortion_pct=max_dist_pct,
                )
                if fmeta.get("format") == "svg":
                    svg_metas[fid] = fmeta
                for item in fv:
                    item_copy = dict(item)
                    item_copy["figure_id"] = fid
                    errors.append(item_copy)
                warnings.extend(f"[{fid}] {w}" for w in fw)

    errors.extend(_audit_cross_figure_svgs(svg_metas, style_cfg, expected_image_counts))

    if len(panel_cases) > 1:
        errors.append(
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
        "ok": len(errors) == 0,
        "errors": errors,
        "violations": errors,
        "warnings": warnings,
    }
    write_report(report, args.output)
    return _exit_code(report["ok"], bool(args.strict))


# ---------------------------------------------------------------------------
# Gate 3: verify-result (Contract-Friendly Provenance & Honesty Gate)
# ---------------------------------------------------------------------------

def cmd_verify_result(args: argparse.Namespace) -> int:
    result_path = Path(args.result)
    if not result_path.is_file():
        err = [{"code": "file_not_found", "message": f"Result file not found: {result_path}"}]
        write_report(
            {
                "command": "verify-result",
                "ok": False,
                "error": f"Result file not found: {result_path}",
                "errors": err,
                "violations": err,
                "warnings": [],
            },
            args.output,
        )
        return 2

    try:
        res = json.loads(result_path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as exc:
        err = [{"code": "parse_error", "message": str(exc)}]
        write_report(
            {"command": "verify-result", "ok": False, "error": str(exc), "errors": err, "violations": err, "warnings": []},
            args.output,
        )
        return 2

    if not isinstance(res, dict):
        err = [{"code": "invalid_root", "message": "result.json root must be a JSON object."}]
        write_report(
            {"command": "verify-result", "ok": False, "errors": err, "violations": err, "warnings": []},
            args.output,
        )
        return _exit_code(False, bool(args.strict))

    errors: List[Dict[str, Any]] = []
    warnings: List[str] = []
    base_dir = Path(args.base_dir) if args.base_dir else None
    sources_base_dir = Path(args.sources_base_dir) if args.sources_base_dir else base_dir

    case_id = res.get("case_id")
    if not isinstance(case_id, str) or not case_id.strip():
        errors.append({"code": "missing_case_id", "message": "case_id must be a non-empty string."})

    status = res.get("status")
    if status is None:
        warnings.append("status field omitted (allowed if native output_contract does not define status).")
    elif status not in VALID_STATUSES:
        errors.append({"code": "invalid_status", "message": f"status '{status}' not in {sorted(VALID_STATUSES)}."})

    if args.require_fields:
        for field in [f.strip() for f in args.require_fields.split(",") if f.strip()]:
            if field not in res or res[field] is None:
                errors.append(
                    {"code": "missing_contract_field", "message": f"Required contract field '{field}' is missing."}
                )

    # Contract-friendly sources[]: accepts plain strings OR objects, /input/... & /app/... & relative POSIX, optional sha256
    sources = res.get("sources")
    if sources is None:
        warnings.append("sources field omitted (allowed if native output_contract uses custom provenance keys).")
    elif not isinstance(sources, list):
        errors.append({"code": "invalid_sources", "message": "sources must be a list of strings or objects."})
    elif status != "failed" and len(sources) == 0:
        warnings.append("sources list is empty.")
    else:
        for idx, src in enumerate(sources):
            if isinstance(src, str):
                ok_path, reason, warn = validate_contract_path(src)
                if not ok_path:
                    errors.append(
                        {"code": "invalid_source_path", "message": f"sources[{idx}] '{src}' invalid ({reason})."}
                    )
                if warn:
                    warnings.append(warn)
                continue
            if not isinstance(src, dict):
                errors.append({"code": "invalid_source", "message": f"sources[{idx}] must be a string or object."})
                continue
            spath = src.get("path") or src.get("file") or src.get("uri")
            if spath is not None:
                ok_path, reason, warn = validate_contract_path(spath)
                if not ok_path:
                    errors.append(
                        {
                            "code": "invalid_source_path",
                            "message": f"sources[{idx}].path '{spath}' invalid ({reason}).",
                        }
                    )
                if warn:
                    warnings.append(warn)
            else:
                ok_path = False
                if not src.get("id") and not src.get("source_id") and not src.get("name"):
                    errors.append(
                        {"code": "missing_source_path", "message": f"sources[{idx}] missing path or identifier."}
                    )

            sdigest = src.get("sha256")
            if sdigest is not None:
                if not isinstance(sdigest, str) or not HEX64_RE.match(sdigest):
                    errors.append(
                        {
                            "code": "invalid_source_sha256",
                            "message": f"sources[{idx}].sha256 must be a valid 64-hex SHA-256 digest when provided.",
                        }
                    )
                elif ok_path and isinstance(spath, str):
                    full_s = resolve_contract_path(spath, sources_base_dir)
                    if full_s and full_s.is_file():
                        actual = sha256_file(full_s)
                        if actual.lower() != sdigest.lower():
                            errors.append(
                                {
                                    "code": "source_sha256_mismatch",
                                    "message": f"SHA-256 mismatch for source {spath}: expected {sdigest}, got {actual}.",
                                }
                            )

    # Rendered preview artifacts (figures or artifacts): accepts strings OR objects, optional sha256
    artifacts = res.get("figures") if isinstance(res.get("figures"), list) else res.get("artifacts")
    preview_count = 0
    if isinstance(artifacts, list):
        for idx, art in enumerate(artifacts):
            if isinstance(art, str):
                apath = art
                adigest = None
            elif isinstance(art, dict):
                apath = art.get("path") or art.get("file") or art.get("png_path") or art.get("svg_path")
                adigest = art.get("sha256")
            else:
                errors.append(
                    {"code": "invalid_artifact", "message": f"figures/artifacts[{idx}] must be a string or object."}
                )
                continue

            if apath is not None:
                ok_art, reason, _ = validate_contract_path(apath)
                if not ok_art:
                    errors.append(
                        {"code": "invalid_artifact_path", "message": f"Artifact path '{apath}' invalid ({reason})."}
                    )
                ext = Path(str(apath)).suffix.lower()
                if ext in (".png", ".svg", ".pdf"):
                    preview_count += 1
                if ok_art and isinstance(apath, str):
                    full_p = resolve_contract_path(apath, base_dir)
                    if full_p and (base_dir is not None or apath.startswith("/")):
                        if not full_p.is_file():
                            errors.append(
                                {"code": "missing_artifact_file", "message": f"Referenced artifact not found: {full_p}"}
                            )
                        elif isinstance(adigest, str) and HEX64_RE.match(adigest):
                            actual = sha256_file(full_p)
                            if actual.lower() != adigest.lower():
                                errors.append(
                                    {
                                        "code": "artifact_sha256_mismatch",
                                        "message": f"SHA-256 mismatch for {apath}: expected {adigest}, got {actual}.",
                                    }
                                )
            if adigest is not None and (not isinstance(adigest, str) or not HEX64_RE.match(adigest)):
                errors.append(
                    {"code": "invalid_artifact_sha256", "message": f"Artifact '{apath}' has invalid 64-hex sha256."}
                )

    if status == "completed" and isinstance(artifacts, list) and preview_count == 0:
        errors.append(
            {
                "code": "missing_rendered_preview",
                "message": "Completed result with figures/artifacts must reference at least one PNG/SVG/PDF preview.",
            }
        )

    # Reusable style_config reference (string path, dict with path + optional sha256, or inline dict)
    style_ref = res.get("style_config")
    if isinstance(style_ref, str):
        ok_sc, reason, _ = validate_contract_path(style_ref)
        if not ok_sc:
            errors.append(
                {"code": "invalid_style_config_path", "message": f"style_config '{style_ref}' invalid ({reason})."}
            )
        else:
            full_sc = resolve_contract_path(style_ref, base_dir)
            if full_sc and (base_dir is not None or style_ref.startswith("/")) and not full_sc.is_file():
                errors.append(
                    {"code": "missing_style_config_file", "message": f"Referenced style_config not found: {full_sc}"}
                )
    elif isinstance(style_ref, dict) and "path" in style_ref:
        sc_path = style_ref.get("path")
        ok_sc, reason, _ = validate_contract_path(sc_path)
        if not ok_sc:
            errors.append(
                {"code": "invalid_style_config_path", "message": f"style_config.path '{sc_path}' invalid ({reason})."}
            )
        sc_sha = style_ref.get("sha256")
        if sc_sha is not None and (not isinstance(sc_sha, str) or not HEX64_RE.match(sc_sha)):
            errors.append(
                {"code": "invalid_style_config_sha256", "message": "style_config.sha256 must be valid 64-hex when provided."}
            )
        elif ok_sc and isinstance(sc_path, str):
            full_sc = resolve_contract_path(sc_path, base_dir)
            if full_sc and (base_dir is not None or sc_path.startswith("/")):
                if not full_sc.is_file():
                    errors.append(
                        {"code": "missing_style_config_file", "message": f"Referenced style_config not found: {full_sc}"}
                    )
                elif isinstance(sc_sha, str) and HEX64_RE.match(sc_sha):
                    actual_sc = sha256_file(full_sc)
                    if actual_sc.lower() != sc_sha.lower():
                        errors.append(
                            {
                                "code": "style_config_sha256_mismatch",
                                "message": f"SHA-256 mismatch for style_config {sc_path}: expected {sc_sha}, got {actual_sc}.",
                            }
                        )
    elif style_ref is None and status == "completed":
        warnings.append("Completed result does not reference a reusable style_config.")

    # Contract-friendly uncertainties[]: accepts plain strings OR typed objects
    uncertainties = res.get("uncertainties")
    blocking_reasons: List[str] = []
    if uncertainties is None:
        warnings.append("uncertainties field omitted (allowed if native output_contract does not require it).")
    elif not isinstance(uncertainties, list):
        errors.append({"code": "invalid_uncertainties", "message": "uncertainties must be a list of strings or objects."})
    else:
        for idx, unc in enumerate(uncertainties):
            if isinstance(unc, str):
                if not unc.strip():
                    warnings.append(f"uncertainties[{idx}] is an empty string.")
                continue
            if not isinstance(unc, dict):
                errors.append(
                    {"code": "invalid_uncertainty", "message": f"uncertainties[{idx}] must be a string or object."}
                )
                continue
            ucat = unc.get("category")
            usev = unc.get("severity")
            if isinstance(usev, str) and usev.strip().lower() not in VALID_SEVERITIES:
                errors.append(
                    {
                        "code": "invalid_uncertainty_severity",
                        "message": f"uncertainties[{idx}].severity '{usev}' not in {sorted(VALID_SEVERITIES)}.",
                    }
                )
            if (isinstance(usev, str) and usev.strip().lower() in BLOCKING_SEVERITIES) or (
                isinstance(ucat, str) and ucat.strip().lower() in BLOCKING_UNCERTAINTY_CATEGORIES
            ):
                blocking_reasons.append(f"uncertainty:{ucat}/{usev}")

    for missing_key in ("missing_inputs", "missing_assets"):
        mv = res.get(missing_key)
        if isinstance(mv, list) and len(mv) > 0:
            blocking_reasons.append(f"{missing_key}:{len(mv)}")

    asset_map = res.get("asset_mapping")
    if isinstance(asset_map, dict):
        for role_name, entry in asset_map.items():
            if entry is None:
                blocking_reasons.append(f"missing_asset_mapping:{role_name}")
            elif isinstance(entry, dict):
                e_status = str(entry.get("status", "")).strip().lower()
                if entry.get("missing") is True or e_status in ("missing", "unavailable", "not_found"):
                    blocking_reasons.append(f"missing_asset_mapping:{role_name}")
                elif "source" in entry and entry.get("source") is None:
                    blocking_reasons.append(f"missing_asset_mapping:{role_name}")

    if blocking_reasons and status == "completed":
        errors.append(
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
        "ok": len(errors) == 0,
        "errors": errors,
        "violations": errors,
        "warnings": warnings,
    }
    write_report(report, args.output)
    return _exit_code(report["ok"], bool(args.strict))


def cmd_audit_all(args: argparse.Namespace) -> int:
    """Single-pass non-blocking audit: figures + cross-figure style + series parity + result.json."""
    errors: List[Dict[str, Any]] = []
    warnings: List[str] = []
    style_cfg: Optional[Dict[str, Any]] = None
    svg_metas: Dict[str, Dict[str, Any]] = {}
    figures_inspected: List[Dict[str, Any]] = []
    max_dist_pct = float(getattr(args, "max_aspect_distortion_pct", DEFAULT_MAX_ASPECT_DISTORTION_PCT))
    min_font_pt = float(args.min_font_pt)
    min_dpi = float(args.min_dpi)

    # 1. Load & check style_config (if provided)
    if args.style_config:
        sc_path = Path(args.style_config)
        if not sc_path.is_file():
            errors.append({"code": "file_not_found", "message": f"style_config not found: {sc_path}"})
        else:
            try:
                style_cfg = json.loads(sc_path.read_text(encoding="utf-8"))
                errors.extend(_check_style_config_integrity(style_cfg, min_font_pt, min_dpi))
            except (OSError, json.JSONDecodeError) as exc:
                errors.append({"code": "parse_error", "message": f"Invalid style_config JSON: {exc}"})

    # 2. If both --spec and --style-config are provided, run verify-series checks in-memory
    series_subreport: Optional[Dict[str, Any]] = None
    if args.spec and args.style_config and Path(args.spec).is_file() and Path(args.style_config).is_file():
        import io as _io
        from contextlib import redirect_stdout as _redirect_stdout

        buf = _io.StringIO()
        sub_ns = argparse.Namespace(
            spec=args.spec,
            style_config=args.style_config,
            data=args.data,
            figures_dir=args.figures_dir,
            min_dpi=min_dpi,
            min_font_pt=min_font_pt,
            max_aspect_distortion_pct=max_dist_pct,
            tol=float(args.tol),
            strict=False,
            output=None,
        )
        with _redirect_stdout(buf):
            cmd_verify_series(sub_ns)
        try:
            series_subreport = json.loads(buf.getvalue())
            for err_item in series_subreport.get("errors") or []:
                errors.append(err_item)
            for warn_item in series_subreport.get("warnings") or []:
                warnings.append(warn_item)
        except json.JSONDecodeError:
            errors.append({"code": "internal_audit_error", "message": "Failed to decode verify-series subreport."})

    # 3. Inspect all figures under --figures-dir (SVG deduplication, aspect-ratio distortion, cross-figure style)
    if args.figures_dir:
        fdir = Path(args.figures_dir)
        if not fdir.is_dir():
            errors.append({"code": "file_not_found", "message": f"figures_dir not found: {fdir}"})
        else:
            fig_files = sorted(
                p for p in fdir.iterdir() if p.is_file() and p.suffix.lower() in (".svg", ".png", ".pdf")
            )
            already_checked_paths: Set[Path] = set()
            if args.spec and Path(args.spec).is_file():
                try:
                    sp = json.loads(Path(args.spec).read_text(encoding="utf-8"))
                    for fg in sp.get("figures") or []:
                        if isinstance(fg, dict) and isinstance(fg.get("path"), str):
                            rp = resolve_contract_path(fg["path"], fdir)
                            if rp:
                                already_checked_paths.add(rp.resolve())
                except (OSError, json.JSONDecodeError):
                    pass

            for fpath in fig_files:
                fmeta, ferrs, fwarns, fsize, fsha = _inspect_figure_file(
                    fpath,
                    min_width=300,
                    min_height=200,
                    min_dpi=min_dpi,
                    min_font_pt=min_font_pt,
                    max_aspect_ratio=5.0,
                    max_aspect_distortion_pct=max_dist_pct,
                )
                figures_inspected.append(
                    {
                        "file": fpath.name,
                        "format": fmeta.get("format"),
                        "size_bytes": fsize,
                        "sha256": fsha,
                        "embedded_image_count": fmeta.get("embedded_image_count"),
                        "aspect_distortions": fmeta.get("aspect_distortions"),
                        "ok": len(ferrs) == 0,
                    }
                )
                if fmeta.get("format") == "svg":
                    svg_metas[fpath.name] = fmeta
                # Avoid duplicate errors if verify-series already inspected this exact file
                if fpath.resolve() not in already_checked_paths:
                    for item in ferrs:
                        item_copy = dict(item)
                        item_copy.setdefault("figure_id", fpath.name)
                        errors.append(item_copy)
                    warnings.extend(f"[{fpath.name}] {w}" for w in fwarns)

            if svg_metas and not series_subreport:
                errors.extend(_audit_cross_figure_svgs(svg_metas, style_cfg))

    # 4. Validate result.json native output_contract & missing-asset honesty gate (if provided)
    result_subreport: Optional[Dict[str, Any]] = None
    if args.result:
        if not Path(args.result).is_file():
            errors.append({"code": "file_not_found", "message": f"result.json not found: {args.result}"})
        else:
            import io as _io
            from contextlib import redirect_stdout as _redirect_stdout

            buf = _io.StringIO()
            res_ns = argparse.Namespace(
                result=args.result,
                base_dir=args.base_dir or args.figures_dir,
                sources_base_dir=args.sources_base_dir,
                require_fields=args.require_fields,
                strict=False,
                output=None,
            )
            with _redirect_stdout(buf):
                cmd_verify_result(res_ns)
            try:
                result_subreport = json.loads(buf.getvalue())
                for err_item in result_subreport.get("errors") or []:
                    errors.append(err_item)
                for warn_item in result_subreport.get("warnings") or []:
                    warnings.append(warn_item)
            except json.JSONDecodeError:
                errors.append({"code": "internal_audit_error", "message": "Failed to decode verify-result subreport."})

    # Deduplicate identical (code, figure_id, message) errors
    dedup_errors: List[Dict[str, Any]] = []
    seen_err_keys: Set[Tuple[str, str, str]] = set()
    for e in errors:
        ek = (str(e.get("code", "")), str(e.get("figure_id", "")), str(e.get("message", "")))
        if ek not in seen_err_keys:
            seen_err_keys.add(ek)
            dedup_errors.append(e)

    report = {
        "command": "audit-all",
        "single_pass": True,
        "figures_inspected": figures_inspected,
        "svg_count": len(svg_metas),
        "series_checked": series_subreport.get("series_checked") if series_subreport else 0,
        "result_status": result_subreport.get("status") if result_subreport else None,
        "case_id": result_subreport.get("case_id") if result_subreport else None,
        "ok": len(dedup_errors) == 0,
        "errors": dedup_errors,
        "violations": dedup_errors,
        "warnings": warnings,
    }
    write_report(report, args.output)
    return _exit_code(report["ok"], bool(args.strict))


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="graphics_audit.py",
        description="Zero-dependency, contract-friendly single-pass & 3-gate audit CLI for scientific figure series unification (G01).",
    )
    sub = parser.add_subparsers(dest="command", required=True)

    p0 = sub.add_parser("audit-all", help="Single-pass non-blocking audit: visual/SVG QA, cross-figure style, aspect ratio & result.json.")
    p0.add_argument("--result", help="Path to result.json.")
    p0.add_argument("--style-config", help="Path to locked reusable style_config.json.")
    p0.add_argument("--spec", help="Optional path to figure/series specification JSON.")
    p0.add_argument("--data", help="Optional raw input dataset (.csv, .tsv, or .json) for numerical parity.")
    p0.add_argument("--figures-dir", help="Directory containing rendered figure files (.svg/.png/.pdf).")
    p0.add_argument("--base-dir", help="Optional output base directory to verify relative artifact/style_config files.")
    p0.add_argument("--sources-base-dir", help="Optional base directory to verify relative source file SHA-256.")
    p0.add_argument("--require-fields", help="Optional comma-separated extra output_contract fields to require.")
    p0.add_argument("--min-dpi", type=float, default=300.0, help="Minimum DPI for PNG (default: 300).")
    p0.add_argument("--min-font-pt", type=float, default=8.0, help="Minimum legible font size in pt (default: 8).")
    p0.add_argument("--max-aspect-distortion-pct", type=float, default=DEFAULT_MAX_ASPECT_DISTORTION_PCT, help="Max embedded image aspect-ratio distortion %% (default: 5.0).")
    p0.add_argument("--tol", type=float, default=1e-6, help="Numeric tolerance for data parity (default: 1e-6).")
    p0.add_argument("--strict", action="store_true", help="Exit 1 on audit errors (default exits 0 non-blocking).")
    p0.add_argument("-o", "--output", help="Optional JSON report output path.")
    p0.set_defaults(func=cmd_audit_all)

    p1 = sub.add_parser("inspect-figure", help="Gate 1: Inspect PNG/SVG/PDF resolution, DPI >= 300, clipping & SHA-256.")
    p1.add_argument("--path", required=True, help="Path to rendered PNG, SVG, or PDF figure.")
    p1.add_argument("--min-width", type=int, default=600, help="Minimum width in px (default: 600).")
    p1.add_argument("--min-height", type=int, default=350, help="Minimum height in px (default: 350).")
    p1.add_argument("--min-dpi", type=float, default=300.0, help="Minimum DPI for PNG (default: 300).")
    p1.add_argument("--min-font-pt", type=float, default=10.0, help="Minimum legible SVG font size in pt (default: 10).")
    p1.add_argument("--max-aspect-ratio", type=float, default=5.0, help="Maximum aspect ratio (default: 5.0).")
    p1.add_argument("--max-aspect-distortion-pct", type=float, default=DEFAULT_MAX_ASPECT_DISTORTION_PCT, help="Max embedded image aspect-ratio distortion %% (default: 5.0).")
    p1.add_argument("--strict-clipping", action="store_true", help="Treat outer-border clipping as error.")
    p1.add_argument("--strict", action="store_true", help="Exit 1 on audit errors (default exits 0 non-blocking).")
    p1.add_argument("-o", "--output", help="Optional JSON report output path.")
    p1.set_defaults(func=cmd_inspect_figure)

    p2 = sub.add_parser("verify-series", help="Gate 2: Cross-figure series consistency, data parity & visual QA.")
    p2.add_argument("--spec", required=True, help="Path to figure/series specification JSON.")
    p2.add_argument("--style-config", required=True, help="Path to locked reusable style_config.json.")
    p2.add_argument("--data", help="Optional raw input dataset (.csv, .tsv, or .json) for numerical parity.")
    p2.add_argument("--figures-dir", help="Optional directory containing rendered figure files for visual QA.")
    p2.add_argument("--min-dpi", type=float, default=300.0, help="Minimum DPI for visual QA (default: 300).")
    p2.add_argument("--min-font-pt", type=float, default=10.0, help="Minimum legible font size in pt (default: 10).")
    p2.add_argument("--max-aspect-distortion-pct", type=float, default=DEFAULT_MAX_ASPECT_DISTORTION_PCT, help="Max embedded image aspect-ratio distortion %% (default: 5.0).")
    p2.add_argument("--tol", type=float, default=1e-6, help="Numeric tolerance for data parity (default: 1e-6).")
    p2.add_argument("--strict", action="store_true", help="Exit 1 on audit errors (default exits 0 non-blocking).")
    p2.add_argument("-o", "--output", help="Optional JSON report output path.")
    p2.set_defaults(func=cmd_verify_series)

    p3 = sub.add_parser("verify-result", help="Gate 3: Validate result.json contract, provenance & honesty gate.")
    p3.add_argument("--result", required=True, help="Path to result.json.")
    p3.add_argument("--base-dir", help="Optional output base directory to verify relative artifact/style_config files.")
    p3.add_argument("--sources-base-dir", help="Optional base directory to verify relative source file SHA-256.")
    p3.add_argument("--require-fields", help="Optional comma-separated extra output_contract fields to require.")
    p3.add_argument("--strict", action="store_true", help="Exit 1 on audit errors (default exits 0 non-blocking).")
    p3.add_argument("-o", "--output", help="Optional JSON report output path.")
    p3.set_defaults(func=cmd_verify_result)

    return parser


def main(argv: Optional[List[str]] = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)
    return args.func(args)


if __name__ == "__main__":
    sys.exit(main())
