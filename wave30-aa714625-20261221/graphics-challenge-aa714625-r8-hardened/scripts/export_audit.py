#!/usr/bin/env python3
"""Pure-stdlib scientific figure export & preflight audit CLI.

Non-blocking by default (exits 0 with structured JSON errors/warnings);
pass --strict to exit 1 when hard errors are found.
"""

from __future__ import annotations

import argparse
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
from typing import Any, Dict, List, Optional, Tuple

PNG_SIG = b"\x89PNG\r\n\x1a\n"
JPEG_SIG = b"\xff\xd8\xff"
FIGURE_EXTS = {".png", ".tif", ".tiff", ".pdf", ".svg", ".eps", ".jpg", ".jpeg"}

TIFF_COMPRESSION_NAMES = {
    1: "Uncompressed",
    2: "CCITT_1D",
    3: "Group3_Fax",
    4: "Group4_Fax",
    5: "LZW",
    6: "Old_JPEG",
    7: "JPEG",
    8: "Deflate",
    32773: "PackBits",
    32946: "Deflate_Old",
}

TIFF_TYPE_SIZES = {
    1: 1,   # BYTE
    2: 1,   # ASCII
    3: 2,   # SHORT
    4: 4,   # LONG
    5: 8,   # RATIONAL
    6: 1,   # SBYTE
    7: 1,   # UNDEFINED
    8: 2,   # SSHORT
    9: 4,   # SLONG
    10: 8,  # SRATIONAL
    11: 4,  # FLOAT
    12: 8,  # DOUBLE
    16: 8,  # LONG8 (BigTIFF)
    17: 8,  # SLONG8
    18: 8,  # IFD8
}

PNG_COLOR_TYPES = {
    0: ("L", 1),
    2: ("RGB", 3),
    3: ("P", 1),
    4: ("LA", 2),
    6: ("RGBA", 4),
}


def sha256_file(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as fh:
        for chunk in iter(lambda: fh.read(65536), b""):
            h.update(chunk)
    return h.hexdigest()


def load_journal_presets() -> Dict[str, Any]:
    ref_path = Path(__file__).resolve().parent.parent / "references" / "journal_specs.json"
    if ref_path.is_file():
        try:
            return json.loads(ref_path.read_text(encoding="utf-8")).get("presets", {})
        except Exception:
            return {}
    return {}


def resolve_path(raw: str, base_dirs: List[Path]) -> Path:
    p = Path(raw)
    if p.is_absolute():
        return p
    for base in base_dirs:
        candidate = base / p
        if candidate.exists():
            return candidate
    return (base_dirs[0] / p) if base_dirs else p


def detect_magic_format(header: bytes) -> str:
    if header.startswith(PNG_SIG):
        return "PNG"
    if header[:4] in (b"II*\x00", b"MM\x00*", b"II+\x00", b"MM\x00+"):
        return "TIFF"
    if header.startswith(b"%PDF-"):
        return "PDF"
    if header.startswith(JPEG_SIG):
        return "JPEG"
    if header.startswith(b"%!PS-Adobe-"):
        return "EPS"
    stripped = header.lstrip()
    if stripped.startswith((b"<svg", b"<?xml", b"<!DOCTYPE svg", b"<!--")):
        if b"<svg" in header[:4096].lower():
            return "SVG"
    return "UNKNOWN"


def expected_format_from_ext(path: Path) -> str:
    ext = path.suffix.lower()
    mapping = {
        ".png": "PNG",
        ".tif": "TIFF",
        ".tiff": "TIFF",
        ".pdf": "PDF",
        ".svg": "SVG",
        ".eps": "EPS",
        ".jpg": "JPEG",
        ".jpeg": "JPEG",
    }
    return mapping.get(ext, "UNKNOWN")


# ----------------------------- PNG Inspector -----------------------------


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


def _unfilter_png_rows(
    raw: bytes, width: int, height: int, bpp: int, stride: int
) -> List[bytearray]:
    rows: List[bytearray] = []
    pos = 0
    prev = bytearray(stride)
    for _ in range(height):
        if pos >= len(raw):
            break
        ftype = raw[pos]
        pos += 1
        scan = bytearray(raw[pos : pos + stride])
        pos += stride
        if len(scan) < stride:
            break
        if ftype == 0:
            pass
        elif ftype == 1:  # Sub
            for i in range(bpp, stride):
                scan[i] = (scan[i] + scan[i - bpp]) & 0xFF
        elif ftype == 2:  # Up
            for i in range(stride):
                scan[i] = (scan[i] + prev[i]) & 0xFF
        elif ftype == 3:  # Average
            for i in range(stride):
                left = scan[i - bpp] if i >= bpp else 0
                scan[i] = (scan[i] + ((left + prev[i]) >> 1)) & 0xFF
        elif ftype == 4:  # Paeth
            for i in range(stride):
                left = scan[i - bpp] if i >= bpp else 0
                up = prev[i]
                up_left = prev[i - bpp] if i >= bpp else 0
                scan[i] = (scan[i] + _paeth_predictor(left, up, up_left)) & 0xFF
        rows.append(scan)
        prev = scan
    return rows


def inspect_png(path: Path) -> Tuple[Dict[str, Any], List[Dict[str, Any]], List[Dict[str, Any]]]:
    data = path.read_bytes()
    obs: Dict[str, Any] = {"detected_format": "PNG"}
    errors: List[Dict[str, Any]] = []
    warnings: List[Dict[str, Any]] = []

    if not data.startswith(PNG_SIG):
        errors.append({"code": "invalid_png", "message": "Missing PNG magic signature."})
        return obs, errors, warnings

    pos = 8
    idat_chunks: List[bytes] = []
    has_trns = False
    has_iend = False
    width = height = bit_depth = color_type = interlace = 0

    while pos + 8 <= len(data):
        length, ctype = struct.unpack(">I4s", data[pos : pos + 8])
        pos += 8
        chunk_data = data[pos : pos + length]
        pos += length + 4  # skip CRC
        if len(chunk_data) < length:
            errors.append({"code": "truncated_png", "message": f"Truncated PNG chunk {ctype!r}."})
            break
        if ctype == b"IHDR" and len(chunk_data) == 13:
            width, height, bit_depth, color_type, _comp, _filt, interlace = struct.unpack(
                ">IIBBBBB", chunk_data
            )
            mode, channels = PNG_COLOR_TYPES.get(color_type, ("UNKNOWN", 0))
            obs.update(
                {
                    "pixels": [width, height],
                    "bit_depth": bit_depth,
                    "color_type": color_type,
                    "mode": mode,
                    "channels": channels,
                    "interlace": interlace,
                }
            )
        elif ctype == b"pHYs" and len(chunk_data) == 9:
            ppu_x, ppu_y, unit = struct.unpack(">IIB", chunk_data)
            obs["phys_unit"] = unit
            if unit == 1 and ppu_x > 0 and ppu_y > 0:
                dpi_x = round(ppu_x * 0.0254, 2)
                dpi_y = round(ppu_y * 0.0254, 2)
                obs["dpi"] = [dpi_x, dpi_y]
        elif ctype == b"tRNS":
            has_trns = True
        elif ctype == b"IDAT":
            idat_chunks.append(chunk_data)
        elif ctype == b"IEND":
            has_iend = True
            break

    if width <= 0 or height <= 0:
        errors.append({"code": "invalid_png_dimensions", "message": "Invalid or missing PNG IHDR."})
        return obs, errors, warnings

    if not has_iend:
        warnings.append({"code": "missing_png_iend", "message": "PNG stream missing IEND chunk."})

    if "dpi" in obs:
        dpi_x, dpi_y = obs["dpi"]
        obs["size_in"] = [round(width / dpi_x, 3), round(height / dpi_y, 3)]
        obs["size_mm"] = [round(width / dpi_x * 25.4, 2), round(height / dpi_y * 25.4, 2)]

    # Decode pixels for opacity, blank-canvas, and border-clipping inspection
    mode = obs.get("mode", "UNKNOWN")
    channels = obs.get("channels", 0)
    obs["has_alpha_channel"] = mode in ("RGBA", "LA") or has_trns

    if idat_chunks and interlace == 0 and bit_depth == 8 and channels > 0 and (width * height) <= 16_000_000:
        try:
            raw = zlib.decompress(b"".join(idat_chunks))
            bpp = channels
            stride = width * bpp
            rows = _unfilter_png_rows(raw, width, height, bpp, stride)
            if len(rows) == height:
                # Check alpha extrema
                if mode in ("RGBA", "LA"):
                    alpha_idx = channels - 1
                    min_a = 255
                    max_a = 0
                    for row in rows:
                        alphas = row[alpha_idx::bpp]
                        lo = min(alphas)
                        hi = max(alphas)
                        if lo < min_a:
                            min_a = lo
                        if hi > max_a:
                            max_a = hi
                    obs["alpha_range"] = [min_a, max_a]
                    obs["opaque"] = min_a == 255
                else:
                    obs["opaque"] = not has_trns

                # Blank / single-color check (sample grid up to ~20k pixels + corners)
                first_px = bytes(rows[0][:bpp])
                step_y = max(1, height // 128)
                step_x = max(1, width // 128)
                all_same = True
                for y in range(0, height, step_y):
                    row = rows[y]
                    for x in range(0, width, step_x):
                        if bytes(row[x * bpp : (x + 1) * bpp]) != first_px:
                            all_same = False
                            break
                    if not all_same:
                        break
                obs["is_blank"] = all_same
                if all_same:
                    errors.append(
                        {
                            "code": "blank_image",
                            "message": "PNG appears completely blank / uniform single color.",
                        }
                    )

                # Border clipping heuristic (only when not blank and at least 16x16)
                if not all_same and width >= 16 and height >= 16:
                    inset = min(4, width // 4, height // 4)
                    bg_samples = [
                        bytes(rows[0][:bpp]),
                        bytes(rows[0][(width - 1) * bpp : width * bpp]),
                        bytes(rows[-1][:bpp]),
                        bytes(rows[-1][(width - 1) * bpp : width * bpp]),
                        bytes(rows[inset][inset * bpp : (inset + 1) * bpp]),
                        bytes(rows[inset][(width - 1 - inset) * bpp : (width - inset) * bpp]),
                        bytes(rows[height - 1 - inset][inset * bpp : (inset + 1) * bpp]),
                        bytes(rows[height - 1 - inset][(width - 1 - inset) * bpp : (width - inset) * bpp]),
                    ]
                    bg = max(set(bg_samples), key=bg_samples.count)

                    def _differs(px: bytes) -> bool:
                        return any(abs(a - b) > 20 for a, b in zip(px[: min(3, bpp)], bg[: min(3, bpp)]))

                    top_frac = sum(
                        1 for x in range(width) if _differs(bytes(rows[0][x * bpp : (x + 1) * bpp]))
                    ) / width
                    bot_frac = sum(
                        1 for x in range(width) if _differs(bytes(rows[-1][x * bpp : (x + 1) * bpp]))
                    ) / width
                    left_frac = sum(
                        1 for y in range(height) if _differs(bytes(rows[y][:bpp]))
                    ) / height
                    right_frac = sum(
                        1
                        for y in range(height)
                        if _differs(bytes(rows[y][(width - 1) * bpp : width * bpp]))
                    ) / height
                    clipped_edges = [
                        name
                        for name, frac in (
                            ("top", top_frac),
                            ("bottom", bot_frac),
                            ("left", left_frac),
                            ("right", right_frac),
                        )
                        if frac > 0.15
                    ]
                    obs["border_non_bg_fraction"] = {
                        "top": round(top_frac, 3),
                        "bottom": round(bot_frac, 3),
                        "left": round(left_frac, 3),
                        "right": round(right_frac, 3),
                    }
                    if clipped_edges:
                        warnings.append(
                            {
                                "code": "possible_border_clipping",
                                "message": f"Non-background pixels touch outer border(s): {', '.join(clipped_edges)}.",
                                "edges": clipped_edges,
                            }
                        )
        except zlib.error as exc:
            errors.append({"code": "corrupt_png_idat", "message": f"PNG IDAT decompression failed: {exc}"})
    else:
        obs["opaque"] = not obs["has_alpha_channel"]

    return obs, errors, warnings


# ----------------------------- TIFF Inspector -----------------------------


def inspect_tiff(path: Path) -> Tuple[Dict[str, Any], List[Dict[str, Any]], List[Dict[str, Any]]]:
    data = path.read_bytes()
    obs: Dict[str, Any] = {"detected_format": "TIFF"}
    errors: List[Dict[str, Any]] = []
    warnings: List[Dict[str, Any]] = []

    if len(data) < 8:
        errors.append({"code": "invalid_tiff", "message": "File too short to be a valid TIFF."})
        return obs, errors, warnings

    endian_bytes = data[:2]
    if endian_bytes == b"II":
        bo = "<"
    elif endian_bytes == b"MM":
        bo = ">"
    else:
        errors.append({"code": "invalid_tiff", "message": "Invalid TIFF byte-order mark."})
        return obs, errors, warnings

    magic = struct.unpack(bo + "H", data[2:4])[0]
    if magic == 42:
        is_big = False
        ifd_offset = struct.unpack(bo + "I", data[4:8])[0]
    elif magic == 43:
        is_big = True
        if len(data) < 16:
            errors.append({"code": "invalid_tiff", "message": "Truncated BigTIFF header."})
            return obs, errors, warnings
        ifd_offset = struct.unpack(bo + "Q", data[8:16])[0]
    else:
        errors.append({"code": "invalid_tiff", "message": f"Unexpected TIFF magic number: {magic}."})
        return obs, errors, warnings

    tags: Dict[int, Any] = {}
    try:
        if not is_big:
            num_entries = struct.unpack(bo + "H", data[ifd_offset : ifd_offset + 2])[0]
            entry_pos = ifd_offset + 2
            for _ in range(num_entries):
                tag, ftype, count = struct.unpack(bo + "HHI", data[entry_pos : entry_pos + 8])
                val_bytes = data[entry_pos + 8 : entry_pos + 12]
                entry_pos += 12
                tsize = TIFF_TYPE_SIZES.get(ftype, 1)
                total = tsize * count
                if total <= 4:
                    raw_val = val_bytes[:total]
                else:
                    val_off = struct.unpack(bo + "I", val_bytes)[0]
                    raw_val = data[val_off : val_off + total]
                tags[tag] = _decode_tiff_tag(bo, ftype, count, raw_val)
        else:
            num_entries = struct.unpack(bo + "Q", data[ifd_offset : ifd_offset + 8])[0]
            entry_pos = ifd_offset + 8
            for _ in range(num_entries):
                tag, ftype, count = struct.unpack(bo + "HHQ", data[entry_pos : entry_pos + 12])
                val_bytes = data[entry_pos + 12 : entry_pos + 20]
                entry_pos += 20
                tsize = TIFF_TYPE_SIZES.get(ftype, 1)
                total = tsize * count
                if total <= 8:
                    raw_val = val_bytes[:total]
                else:
                    val_off = struct.unpack(bo + "Q", val_bytes)[0]
                    raw_val = data[val_off : val_off + total]
                tags[tag] = _decode_tiff_tag(bo, ftype, count, raw_val)
    except Exception as exc:
        errors.append({"code": "corrupt_tiff_ifd", "message": f"Failed parsing TIFF IFD: {exc}"})
        return obs, errors, warnings

    width = _first_int(tags.get(256))
    height = _first_int(tags.get(257))
    if width and height:
        obs["pixels"] = [width, height]
    else:
        errors.append({"code": "missing_tiff_dimensions", "message": "TIFF missing ImageWidth/ImageLength tags."})

    comp_id = _first_int(tags.get(259), 1)
    comp_name = TIFF_COMPRESSION_NAMES.get(comp_id, f"Unknown({comp_id})")
    obs["compression"] = comp_name
    obs["compression_id"] = comp_id
    if comp_id in (6, 7):
        warnings.append({"code": "lossy_tiff_compression", "message": f"TIFF uses lossy {comp_name} compression."})

    photometric = _first_int(tags.get(262), 2)
    samples = _first_int(tags.get(277), 1)
    extra = tags.get(338)
    has_alpha = extra is not None and (
        (isinstance(extra, list) and any(v in (1, 2) for v in extra)) or extra in (1, 2)
    )
    if photometric in (0, 1):
        mode = "LA" if (has_alpha or samples == 2) else "L"
    elif photometric == 2:
        mode = "RGBA" if (has_alpha or samples == 4) else "RGB"
    elif photometric == 3:
        mode = "P"
    elif photometric == 5:
        mode = "CMYKA" if (has_alpha or samples == 5) else "CMYK"
    else:
        mode = f"Photometric({photometric})"
    obs["mode"] = mode
    obs["samples_per_pixel"] = samples
    obs["has_alpha_channel"] = has_alpha or mode in ("RGBA", "LA", "CMYKA")
    obs["opaque"] = not obs["has_alpha_channel"]

    x_res = _first_float(tags.get(282))
    y_res = _first_float(tags.get(283))
    res_unit = _first_int(tags.get(296), 2)  # TIFF default is 2 (inches)
    obs["resolution_unit"] = {1: "none", 2: "inch", 3: "cm"}.get(res_unit, str(res_unit))
    if x_res and y_res and res_unit in (2, 3):
        factor = 1.0 if res_unit == 2 else 2.54
        dpi_x = round(x_res * factor, 2)
        dpi_y = round(y_res * factor, 2)
        obs["dpi"] = [dpi_x, dpi_y]
        if width and height and dpi_x > 0 and dpi_y > 0:
            obs["size_in"] = [round(width / dpi_x, 3), round(height / dpi_y, 3)]
            obs["size_mm"] = [round(width / dpi_x * 25.4, 2), round(height / dpi_y * 25.4, 2)]

    return obs, errors, warnings


def _decode_tiff_tag(bo: str, ftype: int, count: int, raw: bytes) -> Any:
    if ftype == 3:  # SHORT
        vals = list(struct.unpack(f"{bo}{count}H", raw[: 2 * count]))
    elif ftype == 4:  # LONG
        vals = list(struct.unpack(f"{bo}{count}I", raw[: 4 * count]))
    elif ftype == 5:  # RATIONAL
        vals = []
        for i in range(count):
            num, den = struct.unpack(bo + "II", raw[i * 8 : (i + 1) * 8])
            vals.append(num / den if den else 0.0)
    elif ftype == 16:  # LONG8
        vals = list(struct.unpack(f"{bo}{count}Q", raw[: 8 * count]))
    else:
        return raw
    return vals[0] if len(vals) == 1 else vals


def _first_int(val: Any, default: Optional[int] = None) -> Optional[int]:
    if isinstance(val, int):
        return val
    if isinstance(val, list) and val and isinstance(val[0], (int, float)):
        return int(val[0])
    return default


def _first_float(val: Any) -> Optional[float]:
    if isinstance(val, (int, float)):
        return float(val)
    if isinstance(val, list) and val and isinstance(val[0], (int, float)):
        return float(val[0])
    return None


# ----------------------------- PDF Inspector -----------------------------


def inspect_pdf(path: Path) -> Tuple[Dict[str, Any], List[Dict[str, Any]], List[Dict[str, Any]]]:
    data = path.read_bytes()
    obs: Dict[str, Any] = {"detected_format": "PDF"}
    errors: List[Dict[str, Any]] = []
    warnings: List[Dict[str, Any]] = []

    if not data.startswith(b"%PDF-"):
        errors.append({"code": "invalid_pdf", "message": "Missing %PDF- header."})
        return obs, errors, warnings

    ver_match = re.match(rb"%PDF-(\d+\.\d+)", data[:20])
    if ver_match:
        obs["pdf_version"] = ver_match.group(1).decode("ascii", errors="ignore")

    if b"%%EOF" not in data[-2048:]:
        warnings.append({"code": "missing_pdf_eof", "message": "PDF missing trailing %%EOF marker."})

    # Page count
    page_objs = re.findall(rb"/Type\s*/Page(?![a-zA-Z])", data)
    counts = [int(m) for m in re.findall(rb"/Type\s*/Pages\b[^<>]*?/Count\s+(\d+)", data, re.S)]
    pages = len(page_objs) if page_objs else (max(counts) if counts else 0)
    obs["pages"] = pages
    if pages == 0:
        errors.append({"code": "pdf_zero_pages", "message": "Could not detect any /Page objects in PDF."})

    # MediaBox / CropBox sizes in points
    box_matches = re.findall(
        rb"/MediaBox\s*\[\s*([-+]?\d*\.?\d+)\s+([-+]?\d*\.?\d+)\s+([-+]?\d*\.?\d+)\s+([-+]?\d*\.?\d+)\s*\]",
        data,
    )
    page_sizes_pt: List[List[float]] = []
    for x0, y0, x1, y1 in box_matches:
        w = round(abs(float(x1) - float(x0)), 2)
        h = round(abs(float(y1) - float(y0)), 2)
        if w > 0 and h > 0:
            page_sizes_pt.append([w, h])
    if page_sizes_pt:
        obs["page_sizes_pt"] = page_sizes_pt
        w_pt, h_pt = page_sizes_pt[0]
        obs["size_pt"] = [w_pt, h_pt]
        obs["size_in"] = [round(w_pt / 72.0, 3), round(h_pt / 72.0, 3)]
        obs["size_mm"] = [round(w_pt * 25.4 / 72.0, 2), round(h_pt * 25.4 / 72.0, 2)]

    # Fonts & embedding
    base_fonts = sorted(
        {m.decode("latin1", errors="ignore") for m in re.findall(rb"/BaseFont\s*/([^\s/<>\[\]()]+)", data)}
    )
    embedded_font_streams = len(re.findall(rb"/FontFile[23]?\b", data))
    type3_fonts = len(re.findall(rb"/Subtype\s*/Type3\b", data))
    obs["fonts"] = base_fonts
    obs["embedded_font_streams"] = embedded_font_streams
    obs["has_embedded_fonts"] = embedded_font_streams > 0
    obs["has_type3_fonts"] = type3_fonts > 0
    if type3_fonts > 0:
        warnings.append(
            {
                "code": "type3_bitmap_font",
                "message": "PDF contains Type 3 font(s); prefer embedded TrueType/OpenType (pdf.fonttype=42).",
            }
        )

    # Embedded raster images & vector content probe
    image_dicts = re.findall(rb"<<[^<>]*?/Subtype\s*/Image[^<>]*?>>", data, re.S)
    images_info: List[Dict[str, Any]] = []
    for img_d in image_dicts:
        wm = re.search(rb"/Width\s+(\d+)", img_d)
        hm = re.search(rb"/Height\s+(\d+)", img_d)
        iw = int(wm.group(1)) if wm else None
        ih = int(hm.group(1)) if hm else None
        entry: Dict[str, Any] = {"pixels": [iw, ih] if iw and ih else None}
        if iw and ih and "size_in" in obs and obs["size_in"][0] > 0 and obs["size_in"][1] > 0:
            entry["page_full_ppi_estimate"] = [
                round(iw / obs["size_in"][0], 1),
                round(ih / obs["size_in"][1], 1),
            ]
        images_info.append(entry)
    obs["embedded_images"] = images_info
    obs["embedded_image_count"] = len(images_info)

    # Probe content streams for vector text (BT..ET) and path drawing ops
    vector_text_found = False
    vector_path_found = False
    for sm in re.finditer(rb"stream\r?\n(.*?)\r?\nendstream", data, re.S):
        raw_stream = sm.group(1)
        # Skip huge binary image streams
        if len(raw_stream) > 2_000_000:
            continue
        decoded = raw_stream
        if raw_stream[:1] == b"\x78":  # likely zlib/FlateDecode
            try:
                decoded = zlib.decompress(raw_stream)
            except zlib.error:
                decoded = raw_stream
        if b"BT" in decoded and b"ET" in decoded and (b"Tj" in decoded or b"TJ" in decoded):
            vector_text_found = True
        if re.search(rb"\b\d+(?:\.\d+)?\s+\d+(?:\.\d+)?\s+(?:m|l|re)\b", decoded):
            vector_path_found = True
        if vector_text_found and vector_path_found:
            break

    obs["has_vector_text"] = vector_text_found
    obs["has_vector_paths"] = vector_path_found
    if images_info and not vector_text_found and not vector_path_found:
        warnings.append(
            {
                "code": "raster_only_pdf",
                "message": "PDF contains embedded raster image(s) with no detected vector paths or selectable text.",
            }
        )

    return obs, errors, warnings


# ----------------------------- SVG Inspector -----------------------------


def _parse_svg_length_mm(raw: Optional[str]) -> Optional[float]:
    if not raw:
        return None
    m = re.match(r"^\s*([+-]?\d*\.?\d+)\s*(mm|cm|in|pt|pc|px)?\s*$", raw.strip())
    if not m:
        return None
    val = float(m.group(1))
    unit = m.group(2) or "px"
    factors_to_mm = {
        "mm": 1.0,
        "cm": 10.0,
        "in": 25.4,
        "pt": 25.4 / 72.0,
        "pc": 25.4 / 6.0,
        "px": 25.4 / 96.0,
    }
    return val * factors_to_mm[unit]


def _parse_font_size_pt(raw: str, px_to_pt: Optional[float] = None) -> Optional[float]:
    m = re.match(r"^\s*([+-]?\d*\.?\d+)\s*(pt|px|mm|cm|in)?", raw.strip())
    if not m:
        return None
    val = float(m.group(1))
    unit = m.group(2) or "px"
    factors_to_pt = {
        "pt": 1.0,
        "px": px_to_pt if px_to_pt is not None else 72.0 / 96.0,
        "mm": 72.0 / 25.4,
        "cm": 720.0 / 25.4,
        "in": 72.0,
    }
    return round(val * factors_to_pt[unit], 2)


def _svg_user_unit_pt(root: Any) -> float:
    """Points per SVG user unit, derived from the declared physical width."""
    width_raw = root.attrib.get("width")
    viewbox = root.attrib.get("viewBox")
    if not width_raw or not viewbox:
        return 1.0
    parts = [float(x) for x in re.split(r"[\s,]+", viewbox.strip()) if x]
    if len(parts) != 4 or parts[2] <= 0:
        return 1.0
    m = re.match(r"^\s*([+-]?\d*\.?\d+)\s*(mm|cm|in|pt|pc|px)?\s*$", width_raw.strip())
    if not m:
        return 1.0
    value = float(m.group(1))
    unit = m.group(2) or "px"
    width_pt = value * {
        "mm": 72.0 / 25.4,
        "cm": 720.0 / 25.4,
        "in": 72.0,
        "pt": 1.0,
        "pc": 12.0,
        "px": 1.0,
    }[unit]
    return width_pt / parts[2]


def inspect_svg(path: Path) -> Tuple[Dict[str, Any], List[Dict[str, Any]], List[Dict[str, Any]]]:
    obs: Dict[str, Any] = {"detected_format": "SVG"}
    errors: List[Dict[str, Any]] = []
    warnings: List[Dict[str, Any]] = []

    try:
        text = path.read_text(encoding="utf-8", errors="replace")
        root = ET.fromstring(text)
    except ET.ParseError as exc:
        errors.append({"code": "invalid_svg_xml", "message": f"SVG XML parse error: {exc}"})
        return obs, errors, warnings

    local_root = root.tag.split("}")[-1].lower()
    if local_root != "svg":
        errors.append({"code": "invalid_svg_root", "message": f"Expected <svg> root, got <{local_root}>."})
        return obs, errors, warnings

    vb_raw = root.attrib.get("viewBox")
    if vb_raw:
        parts = [float(x) for x in re.split(r"[\s,]+", vb_raw.strip()) if x]
        if len(parts) == 4:
            obs["viewBox"] = parts
    else:
        warnings.append({"code": "missing_svg_viewbox", "message": "SVG root lacks a viewBox attribute."})

    w_mm = _parse_svg_length_mm(root.attrib.get("width"))
    h_mm = _parse_svg_length_mm(root.attrib.get("height"))
    if w_mm is None and "viewBox" in obs:
        w_mm = obs["viewBox"][2] * 25.4 / 96.0
    if h_mm is None and "viewBox" in obs:
        h_mm = obs["viewBox"][3] * 25.4 / 96.0
    if w_mm and h_mm:
        obs["size_mm"] = [round(w_mm, 2), round(h_mm, 2)]
        obs["size_in"] = [round(w_mm / 25.4, 3), round(h_mm / 25.4, 3)]
        obs["size_pt"] = [round(w_mm * 72.0 / 25.4, 2), round(h_mm * 72.0 / 25.4, 2)]

    text_count = 0
    path_count = 0
    image_count = 0
    font_sizes_pt: List[float] = []
    user_unit_pt = _svg_user_unit_pt(root)

    for elem in root.iter():
        tag = elem.tag.split("}")[-1].lower()
        if tag in ("text", "tspan"):
            content = "".join(elem.itertext()).strip()
            if content:
                text_count += 1
            style = elem.attrib.get("style", "")
            fs_raw = elem.attrib.get("font-size")
            if not fs_raw and style:
                m = re.search(r"font-size\s*:\s*([^;]+)", style)
                if m:
                    fs_raw = m.group(1)
                else:
                    # matplotlib emits the CSS shorthand "font: 8.5px 'DejaVu Sans', ..."
                    m = re.search(r"(?:^|;)\s*font\s*:\s*([^;]+)", style)
                    if m:
                        fs_raw = m.group(1)
            if fs_raw:
                pt = _parse_font_size_pt(fs_raw, px_to_pt=user_unit_pt)
                if pt is not None and pt > 0:
                    font_sizes_pt.append(pt)
        elif tag == "path":
            path_count += 1
        elif tag == "image":
            image_count += 1

    obs["text_element_count"] = text_count
    obs["path_element_count"] = path_count
    obs["embedded_image_count"] = image_count
    obs["editable_text"] = text_count > 0

    if font_sizes_pt:
        obs["min_font_size_pt"] = min(font_sizes_pt)
        obs["max_font_size_pt"] = max(font_sizes_pt)
        if min(font_sizes_pt) < 5.0:
            errors.append(
                {
                    "code": "unreadable_font_size",
                    "message": f"SVG contains text smaller than 5 pt ({min(font_sizes_pt)} pt).",
                }
            )
        elif min(font_sizes_pt) < 8.0:
            warnings.append(
                {
                    "code": "small_font_size",
                    "message": f"SVG minimum font size is {min(font_sizes_pt)} pt (recommended >= 8 pt).",
                }
            )

    if path_count > 0 and text_count == 0:
        warnings.append(
            {
                "code": "svg_outlined_text_only",
                "message": "SVG has <path> elements but zero <text> elements (set svg.fonttype='none' for editable text).",
            }
        )
    if image_count > 0:
        warnings.append(
            {
                "code": "svg_embedded_raster",
                "message": f"SVG contains {image_count} embedded <image> raster element(s).",
            }
        )

    return obs, errors, warnings


# ----------------------------- EPS Inspector -----------------------------


def inspect_eps(path: Path) -> Tuple[Dict[str, Any], List[Dict[str, Any]], List[Dict[str, Any]]]:
    data = path.read_bytes()
    obs: Dict[str, Any] = {"detected_format": "EPS"}
    errors: List[Dict[str, Any]] = []
    warnings: List[Dict[str, Any]] = []

    head = data[:8192].decode("latin1", errors="ignore")
    if not head.startswith("%!PS-Adobe-"):
        errors.append({"code": "invalid_eps", "message": "Missing %!PS-Adobe- header."})
        return obs, errors, warnings
    if "EPSF" not in head.splitlines()[0]:
        warnings.append({"code": "missing_epsf_marker", "message": "PostScript header lacks EPSF marker."})

    bb = re.search(
        r"%%(?:HiRes)?BoundingBox:\s*([-+]?\d*\.?\d+)\s+([-+]?\d*\.?\d+)\s+([-+]?\d*\.?\d+)\s+([-+]?\d*\.?\d+)",
        head,
    )
    if bb:
        w_pt = round(abs(float(bb.group(3)) - float(bb.group(1))), 2)
        h_pt = round(abs(float(bb.group(4)) - float(bb.group(2))), 2)
        obs["size_pt"] = [w_pt, h_pt]
        obs["size_in"] = [round(w_pt / 72.0, 3), round(h_pt / 72.0, 3)]
        obs["size_mm"] = [round(w_pt * 25.4 / 72.0, 2), round(h_pt * 25.4 / 72.0, 2)]
    else:
        warnings.append({"code": "missing_eps_bbox", "message": "EPS missing %%BoundingBox comment."})

    return obs, errors, warnings


# ------------------------- Single-File Audit Core -------------------------


def _within_tol(obs_vec: List[float], exp_vec: List[float], tol: float) -> bool:
    return len(obs_vec) == len(exp_vec) and all(abs(a - b) <= tol for a, b in zip(obs_vec, exp_vec))


def audit_figure(
    path: Path,
    spec: Optional[Dict[str, Any]] = None,
    min_dpi: Optional[float] = None,
    max_size_mb: float = 10.0,
    journal_preset: Optional[Dict[str, Any]] = None,
    column: Optional[str] = None,
) -> Dict[str, Any]:
    spec = spec or {}
    errors: List[Dict[str, Any]] = []
    warnings: List[Dict[str, Any]] = []
    checks: Dict[str, bool] = {}
    observed: Dict[str, Any] = {}

    record: Dict[str, Any] = {
        "path": str(path),
        "exists": path.is_file(),
        "observed": observed,
        "checks": checks,
        "errors": errors,
        "warnings": warnings,
    }

    if not path.is_file():
        errors.append({"code": "missing_file", "message": f"File not found: {path}"})
        record["pass"] = False
        return record

    size_bytes = path.stat().st_size
    size_mb = round(size_bytes / (1024 * 1024), 4)
    observed["size_bytes"] = size_bytes
    observed["size_mb"] = size_mb
    observed["sha256"] = sha256_file(path)

    if size_bytes == 0:
        errors.append({"code": "empty_file", "message": f"File is 0 bytes: {path}"})
        record["pass"] = False
        return record

    # Naming check (non-blocking warning)
    if " " in path.name:
        warnings.append({"code": "filename_has_spaces", "message": f"Filename contains spaces: {path.name}"})

    # Optional SHA-256 verification (never required, verified if declared)
    expected_sha = spec.get("sha256")
    if expected_sha:
        ok_sha = observed["sha256"].lower() == str(expected_sha).lower()
        checks["sha256"] = ok_sha
        if not ok_sha:
            errors.append(
                {
                    "code": "sha256_mismatch",
                    "message": f"SHA-256 mismatch: expected {expected_sha}, got {observed['sha256']}.",
                }
            )

    # Size limit check
    limit_mb = float(spec.get("max_size_mb", journal_preset.get("max_file_size_mb", max_size_mb) if journal_preset else max_size_mb))
    if size_mb > limit_mb:
        warnings.append(
            {
                "code": "file_size_exceeds_limit",
                "message": f"File size {size_mb} MB exceeds {limit_mb} MB soft limit.",
            }
        )

    # Magic bytes vs extension / spec format
    header = path.read_bytes()[:4096]
    detected = detect_magic_format(header)
    ext_fmt = expected_format_from_ext(path)
    spec_fmt = str(spec.get("format", "")).upper() or None
    observed["extension_format"] = ext_fmt
    observed["detected_format"] = detected

    if ext_fmt != "UNKNOWN" and detected != ext_fmt:
        errors.append(
            {
                "code": "format_mismatch",
                "message": f"Extension suggests {ext_fmt} but file header is {detected}.",
            }
        )
        checks["format"] = False
    elif spec_fmt and detected != spec_fmt:
        errors.append(
            {
                "code": "format_mismatch",
                "message": f"Spec requires {spec_fmt} but file header is {detected}.",
            }
        )
        checks["format"] = False
    else:
        checks["format"] = detected != "UNKNOWN"

    # Dispatch format-specific parser
    fmt_obs: Dict[str, Any] = {}
    fmt_err: List[Dict[str, Any]] = []
    fmt_warn: List[Dict[str, Any]] = []
    if detected == "PNG":
        fmt_obs, fmt_err, fmt_warn = inspect_png(path)
    elif detected == "TIFF":
        fmt_obs, fmt_err, fmt_warn = inspect_tiff(path)
    elif detected == "PDF":
        fmt_obs, fmt_err, fmt_warn = inspect_pdf(path)
    elif detected == "SVG":
        fmt_obs, fmt_err, fmt_warn = inspect_svg(path)
    elif detected == "EPS":
        fmt_obs, fmt_err, fmt_warn = inspect_eps(path)
    elif detected == "JPEG":
        warnings.append(
            {
                "code": "lossy_jpeg_format",
                "message": "Lossy JPEG detected; use lossless PNG/TIFF or vector PDF/SVG for scientific figures.",
            }
        )
    else:
        errors.append({"code": "unsupported_or_corrupt_format", "message": f"Unrecognized file header for {path.name}."})

    observed.update(fmt_obs)
    errors.extend(fmt_err)
    warnings.extend(fmt_warn)

    # ---- Spec & Journal Compliance Checks ----
    # 1. DPI check (for raster formats)
    eff_min_dpi = spec.get("min_dpi", min_dpi)
    if eff_min_dpi is None and journal_preset:
        eff_min_dpi = journal_preset.get("min_dpi_halftone")

    if "dpi" in spec:
        tol = float(spec.get("dpi_tolerance", 1.0))
        exp_dpi = [float(v) for v in spec["dpi"]] if isinstance(spec["dpi"], list) else [float(spec["dpi"]), float(spec["dpi"])]
        obs_dpi = observed.get("dpi")
        ok = bool(obs_dpi) and _within_tol(obs_dpi, exp_dpi, tol)
        checks["dpi"] = ok
        if not ok:
            errors.append(
                {
                    "code": "dpi_mismatch",
                    "message": f"Expected DPI {exp_dpi} (±{tol}), observed {obs_dpi}.",
                }
            )
    elif detected in ("PNG", "TIFF"):
        obs_dpi = observed.get("dpi")
        if obs_dpi:
            if eff_min_dpi is not None:
                ok = min(obs_dpi) + 1.0 >= float(eff_min_dpi)
                checks["min_dpi"] = ok
                if not ok:
                    errors.append(
                        {
                            "code": "dpi_below_minimum",
                            "message": f"Observed DPI {obs_dpi} is below minimum {eff_min_dpi} DPI.",
                        }
                    )
        else:
            if eff_min_dpi is not None:
                warnings.append(
                    {
                        "code": "missing_dpi_metadata",
                        "message": f"{detected} lacks embedded DPI metadata (pHYs / Resolution tags).",
                    }
                )

    # 2. Pixel dimensions
    if "pixels" in spec:
        tol = float(spec.get("pixel_tolerance", 0))
        obs_px = observed.get("pixels")
        ok = bool(obs_px) and _within_tol([float(x) for x in obs_px], [float(x) for x in spec["pixels"]], tol)
        checks["pixels"] = ok
        if not ok:
            errors.append(
                {
                    "code": "pixel_size_mismatch",
                    "message": f"Expected pixels {spec['pixels']}, observed {obs_px}.",
                }
            )

    # 3. Physical dimensions (pt, mm, in)
    for key, default_tol in (("size_pt", 0.5), ("size_mm", 0.5), ("size_in", 0.02)):
        if key in spec:
            tol = float(spec.get(f"{key}_tolerance", spec.get("size_tolerance_pt", default_tol)))
            obs_sz = observed.get(key)
            ok = bool(obs_sz) and _within_tol([float(x) for x in obs_sz], [float(x) for x in spec[key]], tol)
            checks[key] = ok
            if not ok:
                errors.append(
                    {
                        "code": f"{key}_mismatch",
                        "message": f"Expected {key} {spec[key]} (±{tol}), observed {obs_sz}.",
                    }
                )

    # Journal column width check (if --journal + --column supplied)
    if journal_preset and column and "size_mm" in observed:
        w_mm, h_mm = observed["size_mm"]
        col_key = "single_column_mm" if column == "single" else "double_column_mm"
        target_w = journal_preset.get(col_key)
        max_h = journal_preset.get("max_height_mm", 240.0)
        if target_w is not None:
            if w_mm > target_w + 2.0:
                warnings.append(
                    {
                        "code": "exceeds_journal_column_width",
                        "message": f"Width {w_mm} mm exceeds {column}-column target {target_w} mm.",
                    }
                )
        if h_mm > max_h + 2.0:
            warnings.append(
                {
                    "code": "exceeds_journal_max_height",
                    "message": f"Height {h_mm} mm exceeds max height {max_h} mm.",
                }
            )

    # 4. Color mode & opacity
    if "mode" in spec:
        ok = observed.get("mode") == spec["mode"]
        checks["mode"] = ok
        if not ok:
            errors.append(
                {
                    "code": "color_mode_mismatch",
                    "message": f"Expected color mode {spec['mode']}, observed {observed.get('mode')}.",
                }
            )

    if "opaque" in spec:
        ok = observed.get("opaque") is bool(spec["opaque"])
        checks["opaque"] = ok
        if not ok:
            errors.append(
                {
                    "code": "opacity_mismatch",
                    "message": f"Expected opaque={spec['opaque']}, observed opaque={observed.get('opaque')}.",
                }
            )

    # 5. PDF-specific spec rules
    if detected == "PDF":
        if "pages" in spec:
            ok = observed.get("pages") == int(spec["pages"])
            checks["pages"] = ok
            if not ok:
                errors.append(
                    {
                        "code": "pdf_page_count_mismatch",
                        "message": f"Expected {spec['pages']} page(s), observed {observed.get('pages')}.",
                    }
                )
        if spec.get("embedded_fonts"):
            has_fonts = bool(observed.get("fonts"))
            ok = bool(observed.get("has_embedded_fonts")) if has_fonts else False
            checks["embedded_fonts"] = ok
            if not ok:
                errors.append(
                    {
                        "code": "missing_embedded_fonts",
                        "message": "Spec requires embedded fonts, but no embedded /FontFile stream was found.",
                    }
                )
        pdf_raster_rule = spec.get("pdf_raster")
        if pdf_raster_rule == "forbid":
            ok = observed.get("embedded_image_count", 0) == 0
            checks["no_painted_raster"] = ok
            if not ok:
                errors.append(
                    {
                        "code": "forbidden_raster_in_pdf",
                        "message": f"Spec forbids raster images in PDF, found {observed.get('embedded_image_count')}.",
                    }
                )
        elif isinstance(pdf_raster_rule, dict) and "min_effective_ppi" in pdf_raster_rule:
            min_ppi = float(pdf_raster_rule["min_effective_ppi"])
            bad_imgs = [
                img
                for img in observed.get("embedded_images", [])
                if img.get("page_full_ppi_estimate") and min(img["page_full_ppi_estimate"]) < min_ppi
            ]
            checks["raster_density"] = len(bad_imgs) == 0
            if bad_imgs:
                warnings.append(
                    {
                        "code": "low_estimated_pdf_raster_ppi",
                        "message": f"{len(bad_imgs)} embedded PDF image(s) may fall below {min_ppi} PPI if drawn full-page.",
                    }
                )

    # 6. SVG-specific spec rules
    if detected == "SVG":
        if spec.get("editable_text"):
            ok = bool(observed.get("editable_text"))
            checks["editable_text"] = ok
            if not ok:
                errors.append(
                    {
                        "code": "missing_editable_svg_text",
                        "message": "Spec requires editable SVG <text> elements, but none were found.",
                    }
                )
        if spec.get("forbid_raster"):
            ok = observed.get("embedded_image_count", 0) == 0
            checks["no_embedded_raster"] = ok
            if not ok:
                errors.append(
                    {
                        "code": "forbidden_raster_in_svg",
                        "message": f"Spec forbids embedded <image> in SVG, found {observed.get('embedded_image_count')}.",
                    }
                )

    record["pass"] = len(errors) == 0
    return record


# ----------------------- result.json Contract Audit -----------------------


def _extract_declared_files_from_result(obj: Any) -> List[Tuple[str, Optional[str]]]:
    """Extract (path, optional_sha256) pairs from flexible native result.json structures."""
    found: List[Tuple[str, Optional[str]]] = []
    if isinstance(obj, dict):
        # Single file object with path/file key
        path_val = obj.get("path") or obj.get("file") or obj.get("output_path")
        harvested_name_keys: set = set()
        if isinstance(path_val, str) and path_val.strip():
            sha_val = obj.get("sha256")
            found.append((path_val.strip(), str(sha_val) if isinstance(sha_val, str) else None))
            # The bare "name" of a dict that also declares a path is not a second path.
            harvested_name_keys = {"name", "filename", "file", "path", "output_path", "sha256", "kind"}
        for k, v in obj.items():
            if k in harvested_name_keys:
                continue
            if k in ("sources", "uncertainties", "inputs", "input_files"):
                continue
            if k in ("artifacts", "outputs", "output_files", "files", "figures", "exports", "deliverables"):
                if isinstance(v, list):
                    for item in v:
                        if isinstance(item, str) and item.strip():
                            found.append((item.strip(), None))
                        elif isinstance(item, dict):
                            found.extend(_extract_declared_files_from_result(item))
                elif isinstance(v, dict):
                    for sub_k, sub_v in v.items():
                        if isinstance(sub_v, str) and sub_v.strip():
                            found.append((sub_v.strip(), None))
                        elif isinstance(sub_v, dict):
                            found.extend(_extract_declared_files_from_result(sub_v))
            elif isinstance(v, str) and Path(v).suffix.lower() in FIGURE_EXTS:
                found.append((v.strip(), None))
    elif isinstance(obj, list):
        for item in obj:
            found.extend(_extract_declared_files_from_result(item))
    return found


def audit_result_json(
    result_path: Path,
    base_dirs: List[Path],
    min_dpi: Optional[float],
    max_size_mb: float,
    journal_preset: Optional[Dict[str, Any]],
    column: Optional[str],
) -> Tuple[Dict[str, Any], List[Dict[str, Any]], List[Dict[str, Any]], List[Dict[str, Any]]]:
    errors: List[Dict[str, Any]] = []
    warnings: List[Dict[str, Any]] = []
    file_records: List[Dict[str, Any]] = []
    info: Dict[str, Any] = {"path": str(result_path), "exists": result_path.is_file()}

    if not result_path.is_file():
        errors.append({"code": "missing_result_json", "message": f"result.json not found: {result_path}"})
        return info, file_records, errors, warnings

    try:
        payload = json.loads(result_path.read_text(encoding="utf-8"))
    except Exception as exc:
        errors.append({"code": "invalid_result_json", "message": f"Failed to parse result.json: {exc}"})
        return info, file_records, errors, warnings

    if not isinstance(payload, dict):
        errors.append({"code": "result_json_not_object", "message": "result.json root must be a JSON object."})
        return info, file_records, errors, warnings

    info["top_level_keys"] = sorted(payload.keys())

    # Contract-friendly check on sources / uncertainties (accept plain strings OR objects!)
    for field in ("sources", "uncertainties"):
        if field in payload:
            val = payload[field]
            if isinstance(val, list):
                info[f"{field}_count"] = len(val)
                # Verify optional sha256 on source objects if present
                if field == "sources":
                    for src in val:
                        if isinstance(src, dict) and src.get("path") and src.get("sha256"):
                            sp = resolve_path(str(src["path"]), base_dirs)
                            if sp.is_file():
                                actual = sha256_file(sp)
                                if actual.lower() != str(src["sha256"]).lower():
                                    errors.append(
                                        {
                                            "code": "source_sha256_mismatch",
                                            "message": f"Source {sp} sha256 mismatch: expected {src['sha256']}, got {actual}.",
                                        }
                                    )
            elif isinstance(val, str):
                info[f"{field}_count"] = 1
            else:
                warnings.append(
                    {
                        "code": f"unexpected_{field}_type",
                        "message": f"Field '{field}' has type {type(val).__name__}; expected list or string.",
                    }
                )

    declared = _extract_declared_files_from_result(payload)
    seen: set = set()
    for raw_p, sha in declared:
        resolved = resolve_path(raw_p, base_dirs)
        key = str(resolved)
        if key in seen:
            continue
        seen.add(key)
        spec: Dict[str, Any] = {}
        if sha:
            spec["sha256"] = sha
        if resolved.suffix.lower() in FIGURE_EXTS:
            rec = audit_figure(
                resolved,
                spec=spec,
                min_dpi=min_dpi,
                max_size_mb=max_size_mb,
                journal_preset=journal_preset,
                column=column,
            )
            file_records.append(rec)
            errors.extend(rec["errors"])
            warnings.extend(rec["warnings"])
        else:
            if not resolved.is_file():
                errors.append({"code": "missing_declared_file", "message": f"Declared artifact missing: {resolved}"})
            elif sha:
                actual = sha256_file(resolved)
                if actual.lower() != sha.lower():
                    errors.append(
                        {
                            "code": "sha256_mismatch",
                            "message": f"Artifact {resolved} sha256 mismatch: expected {sha}, got {actual}.",
                        }
                    )

    info["declared_artifacts_checked"] = len(seen)
    return info, file_records, errors, warnings


# ------------------------------ CLI Entrypoint ------------------------------


def main(argv: Optional[List[str]] = None) -> int:
    parser = argparse.ArgumentParser(
        description="Pure-stdlib scientific figure export & preflight auditor (non-blocking by default)."
    )
    parser.add_argument("files", nargs="*", help="Figure files to audit (.png, .tif/.tiff, .pdf, .svg, .eps).")
    parser.add_argument("--spec", type=Path, default=None, help="JSON manifest (list of file specs or {'files': [...]}).")
    parser.add_argument("--result", type=Path, default=None, help="Path to case result.json to audit.")
    parser.add_argument("--output", "-o", type=Path, default=None, help="Optional JSON report output path.")
    parser.add_argument("--base-dir", type=Path, default=None, help="Optional base directory for relative paths.")
    parser.add_argument(
        "--journal",
        choices=["nature", "science", "cell", "ieee", "pnas", "generic"],
        default=None,
        help="Optional journal preset from references/journal_specs.json.",
    )
    parser.add_argument("--column", choices=["single", "double"], default=None, help="Journal column width preset.")
    parser.add_argument("--min-dpi", type=float, default=None, help="Minimum raster DPI threshold (e.g., 300 or 600).")
    parser.add_argument("--max-size-mb", type=float, default=10.0, help="Soft file-size warning limit in MB (default 10).")
    parser.add_argument("--strict", action="store_true", help="Exit 1 if any hard errors are found (default exits 0).")

    args = parser.parse_args(argv)
    presets = load_journal_presets()
    journal_preset = presets.get(args.journal) if args.journal else None

    all_errors: List[Dict[str, Any]] = []
    all_warnings: List[Dict[str, Any]] = []
    file_records: List[Dict[str, Any]] = []
    result_audit: Optional[Dict[str, Any]] = None

    base_dirs: List[Path] = []
    if args.base_dir:
        base_dirs.append(args.base_dir.resolve())
    if args.spec:
        base_dirs.append(args.spec.resolve().parent)
    if args.result:
        base_dirs.append(args.result.resolve().parent)
    base_dirs.append(Path.cwd())

    # 1. Audit positional figure files
    for raw_f in args.files:
        fp = resolve_path(raw_f, base_dirs)
        rec = audit_figure(
            fp,
            min_dpi=args.min_dpi,
            max_size_mb=args.max_size_mb,
            journal_preset=journal_preset,
            column=args.column,
        )
        file_records.append(rec)
        all_errors.extend(rec["errors"])
        all_warnings.extend(rec["warnings"])

    # 2. Audit spec manifest
    if args.spec:
        if not args.spec.is_file():
            all_errors.append({"code": "missing_spec", "message": f"Spec file not found: {args.spec}"})
        else:
            try:
                spec_data = json.loads(args.spec.read_text(encoding="utf-8"))
                entries = spec_data if isinstance(spec_data, list) else spec_data.get("files", [])
                spec_base = [args.spec.resolve().parent] + base_dirs
                for entry in entries:
                    if not isinstance(entry, dict) or "path" not in entry:
                        all_warnings.append({"code": "invalid_spec_entry", "message": f"Skipped malformed spec entry: {entry}"})
                        continue
                    fp = resolve_path(str(entry["path"]), spec_base)
                    rec = audit_figure(
                        fp,
                        spec=entry,
                        min_dpi=args.min_dpi,
                        max_size_mb=args.max_size_mb,
                        journal_preset=journal_preset,
                        column=args.column,
                    )
                    file_records.append(rec)
                    all_errors.extend(rec["errors"])
                    all_warnings.extend(rec["warnings"])
            except Exception as exc:
                all_errors.append({"code": "invalid_spec_json", "message": f"Failed to parse spec JSON: {exc}"})

    # 3. Audit result.json
    if args.result:
        res_base = [args.result.resolve().parent] + base_dirs
        result_audit, res_files, res_errs, res_warns = audit_result_json(
            args.result,
            base_dirs=res_base,
            min_dpi=args.min_dpi,
            max_size_mb=args.max_size_mb,
            journal_preset=journal_preset,
            column=args.column,
        )
        file_records.extend(res_files)
        all_errors.extend(res_errs)
        all_warnings.extend(res_warns)

    report = {
        "ok": len(all_errors) == 0,
        "exit_mode": "strict" if args.strict else "non_blocking",
        "scope": "automated_file_checks",
        "visual_acceptance": "unverified",
        "overall_acceptance": "unverified",
        "error_count": len(all_errors),
        "warning_count": len(all_warnings),
        "errors": all_errors,
        "warnings": all_warnings,
        "files": file_records,
        "result_audit": result_audit,
    }

    rendered = json.dumps(report, indent=2, ensure_ascii=False) + "\n"
    if args.output:
        args.output.parent.mkdir(parents=True, exist_ok=True)
        args.output.write_text(rendered, encoding="utf-8")
    else:
        sys.stdout.write(rendered)

    if args.strict and all_errors:
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
