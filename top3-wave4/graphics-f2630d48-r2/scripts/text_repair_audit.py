#!/usr/bin/env python3
"""Single-Pass Non-Blocking Audit CLI for Bilingual Scientific Figure Text Repair (G04 r2).

Pure Python 3.9+ stdlib.
- Unified `audit` command validates non-target SVG geometry SHA/count preservation,
  CJK+Latin font fallback & readable font sizes, CJK/Latin viewBox clipping & collisions,
  zero leftover tofu/mojibake/markup/placeholders, exact numeric/unit/formula preservation,
  and before/after text change log + contract honesty in `result.json` in ONE pass.
- Non-blocking by default (exits 0 with structured JSON); pass --strict to exit 1 on errors.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import math
import re
import struct
import sys
import xml.etree.ElementTree as ET
from pathlib import Path
from typing import Any, Dict, List, Optional, Sequence, Tuple

TOFU_CHARS = ("\u25a1", "\u25af", "\u2b1c", "\ufffd")

MOJIBAKE_RE = re.compile(
    r"(?:Ã[\x80-\xbf]|â€[™œ\x9d\x93\x94\xa2]|Â[\xa0-\xbf]|"
    r"ï¼[\x80-\xbf]|æ[\x80-\xbf]{2}|å[\x80-\xbf]{2}|ç[\x80-\xbf]{2}|"
    r"é[\x80-\xbf]{2}|è[\x80-\xbf]{2})"
)

RAW_MARKUP_RE = re.compile(
    r"(?:&amp;(?:mu|alpha|beta|gamma|delta|deg|plusmn|times|le|ge|Omega|lambda);|"
    r"[A-Za-z0-9]_\{\d+\}|[A-Za-z0-9]\^\{[+-]?\d+[+-]?\})"
)

PLACEHOLDER_RE = re.compile(
    r"(?:\b(?:TODO|TBD|FIXME|XXX|PLACEHOLDER)\b|\?\?\?|待补充|待修改|\[INSERT[^\]]*\]|<PLACEHOLDER>)",
    re.IGNORECASE,
)

CJK_FONT_HINTS = (
    "noto sans cjk",
    "noto serif cjk",
    "source han",
    "pingfang",
    "hiragino",
    "microsoft yahei",
    "yahei",
    "simhei",
    "simsun",
    "songti",
    "heiti",
    "kaiti",
    "fangsong",
    "wenquanyi",
    "wqy",
    "droid sans fallback",
    "stheit",
    "stsong",
    "stkaiti",
    "ar pl",
    "cjk",
    "han sans",
    "han serif",
    "sarasa",
)

SUB_SUP_TRANS = str.maketrans(
    {
        "₀": "0",
        "₁": "1",
        "₂": "2",
        "₃": "3",
        "₄": "4",
        "₅": "5",
        "₆": "6",
        "₇": "7",
        "₈": "8",
        "₉": "9",
        "⁰": "0",
        "¹": "1",
        "²": "2",
        "³": "3",
        "⁴": "4",
        "⁵": "5",
        "⁶": "6",
        "⁷": "7",
        "⁸": "8",
        "⁹": "9",
        "⁺": "+",
        "⁻": "-",
        "−": "-",
    }
)

UNIT_CANONICAL_PATTERNS: List[Tuple[re.Pattern[str], str]] = [
    (re.compile(r"(?<![A-Za-z])(?:°C|degC|oC)(?![A-Za-z])"), "°C"),
    (re.compile(r"(?<![A-Za-z])(?:μm|µm|um)(?![A-Za-z])"), "μm"),
    (re.compile(r"(?<![A-Za-z])(?:μM|µM|uM)(?![A-Za-z])"), "μM"),
    (re.compile(r"(?<![A-Za-z])(?:μL|µL|uL)(?![A-Za-z])"), "μL"),
    (re.compile(r"(?<![A-Za-z])(?:μg|µg|ug)(?![A-Za-z])"), "μg"),
    (re.compile(r"(?<![A-Za-z])(?:μA|µA|uA)(?![A-Za-z])"), "μA"),
    (re.compile(r"(?<![A-Za-z])(?:μV|µV|uV)(?![A-Za-z])"), "μV"),
    (
        re.compile(
            r"(?<![A-Za-z])(?:nm|mm|cm|km|mL|mg|kg|ng|pg|mM|nM|pM|mV|kV|mA|kPa|MPa|GPa|"
            r"Hz|kHz|MHz|GHz|eV|keV|MeV|ms|ns|ps|fs|mol|mmol|mAh|Wh|rpm|wt%|at%)(?![A-Za-z])"
        ),
        "__SELF__",
    ),
    (re.compile(r"(?<![A-Za-z])(?:K|V|A|W|J|N|Pa|s|h|min|L|g|M|Ω|Å|%)(?![A-Za-z])"), "__SELF__"),
]

FORMULA_RE = re.compile(
    r"\b(?:[A-Z][a-z]?(?:\d+)?){2,}(?:[+-]\d*|\d*[+-])?\b|"
    r"\b(?:Li|Na|K|Ca|Mg|Fe|Cu|Zn|Al|Ag|Au|Pt|Ni|Co|Mn|Cr|Ti|Si|Nb|H|O|N|C|S|P|Cl|Br|F)\d*[+-]\b"
)

NUMBER_RE = re.compile(
    r"(?<![A-Za-z0-9_.])[-+]?\d+(?:\.\d+)?(?:[eE][-+]?\d+)?(?![A-Za-z0-9_])"
)

AUTHORIZED_NUMERIC_EDIT_TYPES = {
    "authorized_value_fix",
    "value_correction",
    "numeric_fix",
    "data_correction",
}

NON_TEXT_TAGS = {
    "path",
    "circle",
    "rect",
    "line",
    "polyline",
    "polygon",
    "ellipse",
    "image",
    "use",
}

AXIS_ID_HINTS = ("axis", "xlabel", "ylabel", "x_label", "y_label", "x-label", "y-label")

BILINGUAL_PAREN_RE = re.compile(
    r"([\u4e00-\u9fff][\u4e00-\u9fff0-9A-Za-z·\-_/\s]{0,30}?)\s*[（(]\s*"
    r"([A-Za-z][A-Za-z0-9\s\-_/,.:;%°μµ+]{1,50}?)\s*[)）]"
)
BILINGUAL_SLASH_RE = re.compile(
    r"([\u4e00-\u9fff][\u4e00-\u9fff0-9·\-_]{1,24})\s*[/|]\s*([A-Za-z][A-Za-z0-9\s\-_]{1,40})"
)

FONT_OR_ILLEGIBLE_HINTS = (
    "illegible",
    "unreadable",
    "blurry",
    "too blurry",
    "cannot read",
    "can't read",
    "unable to read",
    "font unavailable",
    "no cjk font",
    "missing cjk font",
    "no system cjk",
    "cjk font unavailable",
    "无法辨认",
    "模糊无法识别",
    "缺少中文字体",
    "无可用中文字体",
)


def sha256_file(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as fh:
        for chunk in iter(lambda: fh.read(65536), b""):
            h.update(chunk)
    return h.hexdigest()


def strip_ns(tag: str) -> str:
    return tag.split("}", 1)[1] if "}" in tag else tag


def contains_cjk(text: str) -> bool:
    for ch in text:
        cp = ord(ch)
        if (
            0x4E00 <= cp <= 0x9FFF
            or 0x3400 <= cp <= 0x4DBF
            or 0x3000 <= cp <= 0x303F
            or 0xFF00 <= cp <= 0xFFEF
        ):
            return True
    return False


def has_cjk_font(font_family: str) -> bool:
    low = (font_family or "").lower()
    return any(hint in low for hint in CJK_FONT_HINTS)


def parse_style(style_str: str) -> Dict[str, str]:
    out: Dict[str, str] = {}
    for part in (style_str or "").split(";"):
        if ":" in part:
            k, v = part.split(":", 1)
            k, v = k.strip(), v.strip()
            if k:
                out[k] = v
    return out


def normalize_scientific_text(text: str) -> str:
    s = text.translate(SUB_SUP_TRANS)
    s = re.sub(r"_\{([^}]+)\}", r"\1", s)
    s = re.sub(r"\^\{([^}]+)\}", r"\1", s)
    s = re.sub(r"\^([+-]?\d+)", r"\1", s)
    return s


def extract_formulas(text: str) -> List[str]:
    norm = normalize_scientific_text(text)
    found: List[str] = []
    skip = {
        "mL", "kPa", "MPa", "GPa", "Hz", "kHz", "MHz", "GHz", "eV", "keV", "MeV",
        "mAh", "Wh", "Ph", "No", "In", "At", "As", "He", "Be", "Bi", "Co", "La",
        "Lu", "Md", "Nd", "Os", "Pa", "Po", "Pr", "Ra", "Re", "Rh", "Ru", "Sc",
        "Se", "Sm", "Sn", "Sr", "Ta", "Tb", "Tc", "Te", "Th", "Tl", "Tm", "Xe", "Yb",
    }
    for m in FORMULA_RE.finditer(norm):
        tok = m.group(0)
        if tok in skip:
            continue
        if re.search(r"[\d+-]", tok) or len(re.findall(r"[A-Z]", tok)) >= 2:
            found.append(tok)
    return sorted(found)


def extract_numbers(text: str) -> List[str]:
    norm = normalize_scientific_text(text)
    stripped = FORMULA_RE.sub(" ", norm)
    stripped = re.sub(r"\b(?:cm|mm|m|g|kg|L|mL|s|h|mol)-?\d+\b", " ", stripped)
    nums: List[str] = []
    for m in NUMBER_RE.finditer(stripped):
        raw = m.group(0)
        try:
            val = float(raw)
            nums.append(f"{val:g}")
        except ValueError:
            nums.append(raw)
    return sorted(nums)


def extract_units(text: str) -> List[str]:
    norm = normalize_scientific_text(text)
    stripped = FORMULA_RE.sub(" ", norm)
    units: List[str] = []
    for pat, canon in UNIT_CANONICAL_PATTERNS:
        for m in pat.finditer(stripped):
            start = m.start()
            before_ctx = stripped[max(0, start - 6) : start]
            tok = m.group(0)
            if len(tok) == 1 and tok.isalpha():
                if not re.search(r"[\d/(]\s*$", before_ctx):
                    continue
            units.append(tok if canon == "__SELF__" else canon)
    return sorted(units)


def scan_text_defects(text: str) -> List[Tuple[str, str]]:
    issues: List[Tuple[str, str]] = []
    for ch in text:
        cp = ord(ch)
        if ch in TOFU_CHARS:
            issues.append(("RESIDUAL_TOFU_OR_PUA", f"Tofu or replacement character U+{cp:04X} in {text!r}"))
        elif 0xE000 <= cp <= 0xF8FF or 0xF0000 <= cp <= 0xFFFFD:
            issues.append(("RESIDUAL_TOFU_OR_PUA", f"Private Use Area character U+{cp:04X} in {text!r}"))
        elif cp < 0x20 and ch not in ("\n", "\r", "\t"):
            issues.append(("RESIDUAL_TOFU_OR_PUA", f"Control character U+{cp:04X} in {text!r}"))
    if MOJIBAKE_RE.search(text):
        issues.append(("RESIDUAL_MOJIBAKE", f"Suspected mojibake sequence in {text!r}"))
    if RAW_MARKUP_RE.search(text):
        issues.append(("BROKEN_MARKUP_OR_SUBSCRIPT", f"Unrendered entity or ASCII sub/superscript in {text!r}"))
    if PLACEHOLDER_RE.search(text):
        issues.append(("RESIDUAL_PLACEHOLDER", f"Leftover placeholder token in {text!r}"))
    return issues


def check_terminology_consistency(
    texts: Sequence[str],
    glossary: Optional[Dict[str, str]] = None,
) -> List[Dict[str, Any]]:
    errors: List[Dict[str, Any]] = []
    en_to_zh: Dict[str, set] = {}
    zh_to_en: Dict[str, set] = {}

    if glossary:
        for k, v in glossary.items():
            if not isinstance(k, str) or not isinstance(v, str):
                continue
            ks, vs = k.strip(), v.strip()
            if not ks or not vs:
                continue
            if contains_cjk(ks) and not contains_cjk(vs):
                zh, en = ks, vs.lower()
            else:
                en, zh = ks.lower(), vs
            en_to_zh.setdefault(en, set()).add(zh)
            zh_to_en.setdefault(zh, set()).add(en)

    for txt in texts:
        for m in BILINGUAL_PAREN_RE.finditer(txt):
            zh = m.group(1).strip()
            en_raw = m.group(2).split(",", 1)[0].strip()
            en = re.sub(r"\s+", " ", en_raw).lower()
            if len(zh) >= 2 and len(en) >= 3 and not re.fullmatch(r"[\d.\s%°μµa-zA-Z/+-]{1,5}", en):
                en_to_zh.setdefault(en, set()).add(zh)
                zh_to_en.setdefault(zh, set()).add(en)
        for m in BILINGUAL_SLASH_RE.finditer(txt):
            zh = m.group(1).strip()
            en_raw = m.group(2).split(",", 1)[0].strip()
            en = re.sub(r"\s+", " ", en_raw).lower()
            if len(zh) >= 2 and len(en) >= 3:
                en_to_zh.setdefault(en, set()).add(zh)
                zh_to_en.setdefault(zh, set()).add(en)

    for en, zhs in sorted(en_to_zh.items()):
        if len(zhs) > 1:
            errors.append(
                {
                    "code": "TERMINOLOGY_INCONSISTENCY",
                    "message": f"English term {en!r} maps to multiple Chinese translations: {sorted(zhs)}",
                }
            )
    for zh, ens in sorted(zh_to_en.items()):
        if len(ens) > 1:
            errors.append(
                {
                    "code": "TERMINOLOGY_INCONSISTENCY",
                    "message": f"Chinese term {zh!r} maps to multiple English translations: {sorted(ens)}",
                }
            )
    return errors


def parse_float(val: str, default: float = 0.0) -> float:
    if not val:
        return default
    m = re.match(r"\s*([-+]?\d+(?:\.\d+)?)", str(val))
    return float(m.group(1)) if m else default


def parse_transform(transform_str: str) -> Tuple[float, float, float]:
    tx, ty, rot = 0.0, 0.0, 0.0
    if not transform_str:
        return tx, ty, rot
    m_tr = re.search(r"translate\(\s*([-+]?\d*\.?\d+)(?:[\s,]+([-+]?\d*\.?\d+))?\s*\)", transform_str)
    if m_tr:
        tx = float(m_tr.group(1))
        ty = float(m_tr.group(2) or 0.0)
    m_rot = re.search(r"rotate\(\s*([-+]?\d*\.?\d+)", transform_str)
    if m_rot:
        rot = float(m_rot.group(1))
    return tx, ty, rot


def estimate_line_width(line: str, font_size: float) -> float:
    """CJK ~1.0 em vs Latin ~0.55 em width estimator."""
    width = 0.0
    for ch in line:
        cp = ord(ch)
        if (
            0x4E00 <= cp <= 0x9FFF
            or 0x3400 <= cp <= 0x4DBF
            or 0x3000 <= cp <= 0x303F
            or 0xFF00 <= cp <= 0xFFEF
        ):
            width += 1.0 * font_size
        elif ch.isspace():
            width += 0.30 * font_size
        else:
            width += 0.55 * font_size
    return width


def extract_text_lines(elem: ET.Element) -> List[str]:
    tspans = [c for c in elem if strip_ns(c.tag) == "tspan"]
    if not tspans:
        txt = "".join(elem.itertext()).strip()
        return txt.split("\n") if txt else []
    lines: List[str] = []
    cur: List[str] = []
    if elem.text and elem.text.strip():
        cur.append(elem.text)
    for ts in tspans:
        dy = ts.get("dy", "")
        t_txt = "".join(ts.itertext())
        if cur and dy and not dy.startswith("0"):
            lines.append("".join(cur).strip())
            cur = [t_txt]
        else:
            cur.append(t_txt)
        if ts.tail:
            cur.append(ts.tail)
    if cur:
        lines.append("".join(cur).strip())
    return [ln for ln in lines if ln]


def compute_text_bbox(
    elem: ET.Element,
    inherited_font_size: float,
    parent_tx: float,
    parent_ty: float,
) -> Tuple[float, float, float, float]:
    style_map = parse_style(elem.get("style", ""))
    fs_raw = elem.get("font-size") or style_map.get("font-size") or ""
    fs = parse_float(fs_raw, inherited_font_size) if fs_raw else inherited_font_size
    if fs <= 0:
        fs = 12.0

    anchor = (elem.get("text-anchor") or style_map.get("text-anchor") or "start").strip().lower()
    x = parse_float(elem.get("x", "0"), 0.0)
    y = parse_float(elem.get("y", "0"), 0.0)
    tx, ty, rot = parse_transform(elem.get("transform", ""))
    cx = x + tx + parent_tx
    cy = y + ty + parent_ty

    lines = extract_text_lines(elem)
    if not lines:
        return (cx, cy, cx, cy)
    w = max(estimate_line_width(ln, fs) for ln in lines)
    h = fs * (1.0 + 1.3 * (len(lines) - 1))

    if anchor == "middle":
        x0, x1 = cx - w / 2.0, cx + w / 2.0
    elif anchor == "end":
        x0, x1 = cx - w, cx
    else:
        x0, x1 = cx, cx + w
    y0 = cy - 0.82 * fs
    y1 = y0 + h

    if abs(rot) > 1.0:
        rad = math.radians(rot)
        cos_r, sin_r = math.cos(rad), math.sin(rad)
        corners = [(x0 - cx, y0 - cy), (x1 - cx, y0 - cy), (x1 - cx, y1 - cy), (x0 - cx, y1 - cy)]
        rx = [cx + px * cos_r - py * sin_r for px, py in corners]
        ry = [cy + px * sin_r + py * cos_r for px, py in corners]
        return (min(rx), min(ry), max(rx), max(ry))
    return (x0, y0, x1, y1)


def bbox_overlap_ratio(
    a: Tuple[float, float, float, float],
    b: Tuple[float, float, float, float],
) -> Tuple[float, float, float]:
    ix0, iy0 = max(a[0], b[0]), max(a[1], b[1])
    ix1, iy1 = min(a[2], b[2]), min(a[3], b[3])
    iw, ih = max(0.0, ix1 - ix0), max(0.0, iy1 - iy0)
    inter = iw * ih
    if inter <= 0.0:
        return (0.0, 0.0, 0.0)
    area_a = max(1e-6, (a[2] - a[0]) * (a[3] - a[1]))
    area_b = max(1e-6, (b[2] - b[0]) * (b[3] - b[1]))
    return (iw, ih, inter / min(area_a, area_b))


def canonical_non_text_signature(root: ET.Element) -> Tuple[str, List[str], int]:
    """Deterministic SHA-256 & count of all non-target SVG geometry, viewBox & transforms."""
    records: List[str] = [
        f"viewBox={root.get('viewBox', '').strip()}",
        f"width={root.get('width', '').strip()}",
        f"height={root.get('height', '').strip()}",
    ]
    geom_count = 0
    for elem in root.iter():
        tag = strip_ns(elem.tag)
        if tag == "g":
            tr = elem.get("transform", "").strip()
            cp = elem.get("clip-path", "").strip()
            if tr or cp:
                records.append(f"g:id={elem.get('id', '').strip()},transform={tr},clip-path={cp}")
            continue
        if tag not in NON_TEXT_TAGS:
            continue
        geom_count += 1
        attrs = sorted(
            (k, v.strip())
            for k, v in elem.attrib.items()
            if k not in ("font-family", "font-size")
        )
        records.append(f"{tag}:" + ",".join(f"{k}={v}" for k, v in attrs))
    digest = hashlib.sha256("\n".join(records).encode("utf-8")).hexdigest()
    return digest, records, geom_count


def inspect_png(png_path: Path) -> Tuple[List[Dict[str, Any]], List[Dict[str, Any]], Dict[str, Any]]:
    errs: List[Dict[str, Any]] = []
    warns: List[Dict[str, Any]] = []
    meta: Dict[str, Any] = {}
    try:
        raw = png_path.read_bytes()
    except Exception as exc:
        errs.append({"code": "INVALID_PNG", "message": f"Cannot read PNG {png_path}: {exc}"})
        return errs, warns, meta

    if len(raw) < 24 or raw[:8] != b"\x89PNG\r\n\x1a\n":
        errs.append({"code": "INVALID_PNG", "message": f"{png_path} is not a valid PNG file"})
        return errs, warns, meta

    pos = 8
    width = height = 0
    dpi_x: Optional[float] = None
    dpi_y: Optional[float] = None
    while pos + 8 <= len(raw):
        length, ctype = struct.unpack(">I4s", raw[pos : pos + 8])
        data = raw[pos + 8 : pos + 8 + length]
        pos += 12 + length
        if ctype == b"IHDR" and len(data) >= 8:
            width, height = struct.unpack(">II", data[:8])
        elif ctype == b"pHYs" and len(data) >= 9:
            ppu_x, ppu_y, unit = struct.unpack(">IIB", data[:9])
            if unit == 1:
                dpi_x = round(ppu_x * 0.0254, 1)
                dpi_y = round(ppu_y * 0.0254, 1)
        elif ctype == b"IEND":
            break

    meta = {"width_px": width, "height_px": height, "dpi_x": dpi_x, "dpi_y": dpi_y}
    if width <= 0 or height <= 0:
        errs.append({"code": "INVALID_PNG", "message": f"Invalid PNG dimensions {width}x{height}"})
    if dpi_x is not None and dpi_x < 295.0:
        warns.append({"code": "LOW_PNG_DPI", "message": f"PNG DPI is {dpi_x} (< 300 DPI)"})
    elif dpi_x is None:
        warns.append({"code": "MISSING_PNG_DPI", "message": "PNG pHYs DPI metadata not present"})
    return errs, warns, meta


def walk_texts(
    elem: ET.Element,
    inherited_ff: str,
    inherited_fs: float,
    parent_tx: float,
    parent_ty: float,
    out: List[Dict[str, Any]],
) -> None:
    style_map = parse_style(elem.get("style", ""))
    cur_ff = elem.get("font-family") or style_map.get("font-family") or inherited_ff
    fs_raw = elem.get("font-size") or style_map.get("font-size") or ""
    cur_fs = parse_float(fs_raw, inherited_fs) if fs_raw else inherited_fs
    tx, ty, _ = parse_transform(elem.get("transform", ""))

    tag = strip_ns(elem.tag)
    if tag == "text":
        lines = extract_text_lines(elem)
        full_text = "\n".join(lines)
        bbox = compute_text_bbox(elem, cur_fs, parent_tx, parent_ty)
        out.append(
            {
                "id": elem.get("id") or f"text_{len(out) + 1}",
                "text": full_text,
                "font_family": cur_ff,
                "font_size": cur_fs,
                "bbox": bbox,
            }
        )
        return

    for child in elem:
        walk_texts(child, cur_ff, cur_fs, parent_tx + tx, parent_ty + ty, out)


def resolve_path_candidate(raw_path: str, base_dir: Optional[Path]) -> Optional[Path]:
    p = Path(raw_path)
    if p.is_absolute():
        return p if p.exists() else None
    if base_dir is not None:
        cand = base_dir / p
        if cand.exists():
            return cand
    return p if p.exists() else None


def flatten_uncertainty_text(item: Any) -> str:
    if isinstance(item, str):
        return item
    if isinstance(item, dict):
        return " ".join(str(v) for v in item.values() if isinstance(v, str))
    return str(item)


def audit_repairs_list(
    repairs: Sequence[Any],
    glossary: Dict[str, str],
    errors: List[Dict[str, Any]],
) -> int:
    after_texts: List[str] = []
    for idx, entry in enumerate(repairs):
        if not isinstance(entry, dict):
            errors.append({"code": "INCOMPLETE_REPAIR_ENTRY", "message": f"repairs[{idx}] is not an object"})
            continue
        rid = str(entry.get("id") or entry.get("target_id") or f"repairs[{idx}]")
        if "before" not in entry or "after" not in entry:
            errors.append(
                {"code": "INCOMPLETE_REPAIR_ENTRY", "message": f"{rid} missing required 'before' or 'after' field"}
            )
            continue
        if entry.get("matched") is False:
            errors.append({"code": "UNMATCHED_REPAIR", "message": f"{rid} did not match any target text element"})

        before = str(entry.get("before", ""))
        after = str(entry.get("after", ""))
        after_texts.append(after)

        for code, msg in scan_text_defects(after):
            errors.append({"code": code, "id": rid, "message": msg})

        allow_num = bool(entry.get("allow_numeric_change", False)) or (
            str(entry.get("edit_type", "")).lower() in AUTHORIZED_NUMERIC_EDIT_TYPES
        )
        if not allow_num and before.strip():
            b_nums, a_nums = extract_numbers(before), extract_numbers(after)
            if b_nums and b_nums != a_nums:
                errors.append(
                    {
                        "code": "NUMERIC_DRIFT",
                        "id": rid,
                        "message": f"{rid}: numeric values changed during text repair ({b_nums} -> {a_nums})",
                    }
                )
            b_units, a_units = extract_units(before), extract_units(after)
            if b_units and b_units != a_units:
                errors.append(
                    {
                        "code": "UNIT_DRIFT",
                        "id": rid,
                        "message": f"{rid}: physical units changed during text repair ({b_units} -> {a_units})",
                    }
                )
            b_forms, a_forms = extract_formulas(before), extract_formulas(after)
            if b_forms and b_forms != a_forms:
                errors.append(
                    {
                        "code": "FORMULA_DRIFT",
                        "id": rid,
                        "message": f"{rid}: chemical formulas changed during text repair ({b_forms} -> {a_forms})",
                    }
                )

    errors.extend(check_terminology_consistency(after_texts, glossary))
    return len(repairs)


def run_figure_checks(
    svg_path: Path,
    source_svg: Optional[Path],
    png_path: Optional[Path],
    data_bboxes_path: Optional[Path],
    glossary: Dict[str, str],
    errors: List[Dict[str, Any]],
    warnings: List[Dict[str, Any]],
) -> Dict[str, Any]:
    try:
        tree = ET.parse(svg_path)
        root = tree.getroot()
    except Exception as exc:
        errors.append({"code": "BROKEN_SVG_XML", "message": f"Invalid SVG/XML: {exc}"})
        return {}

    vb_raw = (root.get("viewBox") or "").strip()
    vb_parts = [parse_float(p, -1.0) for p in re.split(r"[\s,]+", vb_raw) if p]
    vb: Optional[Tuple[float, float, float, float]] = None
    if len(vb_parts) == 4 and vb_parts[2] > 0 and vb_parts[3] > 0:
        vb = (vb_parts[0], vb_parts[1], vb_parts[0] + vb_parts[2], vb_parts[1] + vb_parts[3])
    else:
        errors.append({"code": "MISSING_OR_INVALID_VIEWBOX", "message": f"Invalid or missing viewBox: {vb_raw!r}"})

    texts: List[Dict[str, Any]] = []
    walk_texts(root, "", 12.0, 0.0, 0.0, texts)

    cjk_count = 0
    for item in texts:
        txt, tid, ff, fs, bbox = item["text"], item["id"], item["font_family"], item["font_size"], item["bbox"]
        for code, msg in scan_text_defects(txt):
            errors.append({"code": code, "id": tid, "message": msg})

        if contains_cjk(txt):
            cjk_count += 1
            if not has_cjk_font(ff):
                errors.append(
                    {
                        "code": "MISSING_CJK_FONT_FALLBACK",
                        "id": tid,
                        "message": f"CJK text {txt!r} lacks CJK font fallback in font-family={ff!r}",
                    }
                )

        low_id = tid.lower()
        if any(h in low_id for h in AXIS_ID_HINTS) and fs < 10.0:
            warnings.append({"code": "SMALL_AXIS_FONT_SIZE", "id": tid, "message": f"Axis label font size {fs}pt < 10pt on {tid}"})
        elif fs < 8.0:
            warnings.append({"code": "SMALL_FONT_SIZE", "id": tid, "message": f"Annotation font size {fs}pt < 8pt on {tid}"})

        if vb is not None and txt.strip():
            tol = 2.0
            if bbox[0] < vb[0] - tol or bbox[1] < vb[1] - tol or bbox[2] > vb[2] + tol or bbox[3] > vb[3] + tol:
                errors.append(
                    {
                        "code": "VIEWBOX_CLIPPING",
                        "id": tid,
                        "message": f"Text {tid} ({txt!r}) bbox {[round(v, 1) for v in bbox]} clips outside viewBox {[round(v, 1) for v in vb]}",
                    }
                )

    for i in range(len(texts)):
        for j in range(i + 1, len(texts)):
            if not texts[i]["text"].strip() or not texts[j]["text"].strip():
                continue
            iw, ih, ratio = bbox_overlap_ratio(texts[i]["bbox"], texts[j]["bbox"])
            if iw > 2.0 and ih > 2.0 and ratio > 0.15:
                errors.append(
                    {
                        "code": "TEXT_COLLISION",
                        "message": f"Text labels {texts[i]['id']} and {texts[j]['id']} overlap (iw={iw:.1f}, ih={ih:.1f}, ratio={ratio:.2f})",
                    }
                )

    if data_bboxes_path:
        try:
            regions = json.loads(data_bboxes_path.read_text(encoding="utf-8"))
            if isinstance(regions, list):
                for reg in regions:
                    bb = reg.get("bbox")
                    if isinstance(bb, list) and len(bb) == 4:
                        rb = (float(bb[0]), float(bb[1]), float(bb[0]) + float(bb[2]), float(bb[1]) + float(bb[3]))
                        for item in texts:
                            iw, ih, ratio = bbox_overlap_ratio(item["bbox"], rb)
                            if iw > 2.0 and ih > 2.0 and ratio > 0.15:
                                errors.append(
                                    {
                                        "code": "DATA_COLLISION",
                                        "id": item["id"],
                                        "message": f"Text {item['id']} collides with protected data region {reg.get('id', 'data')}",
                                    }
                                )
        except Exception as exc:
            warnings.append({"code": "DATA_BBOX_LOAD_WARNING", "message": str(exc)})

    errors.extend(check_terminology_consistency([t["text"] for t in texts], glossary))

    non_text_preserved: Optional[bool] = None
    src_sha: Optional[str] = None
    dst_sha: Optional[str] = None
    src_count: Optional[int] = None
    dst_count: Optional[int] = None
    if source_svg:
        try:
            src_root = ET.parse(source_svg).getroot()
            src_sha, _, src_count = canonical_non_text_signature(src_root)
            dst_sha, _, dst_count = canonical_non_text_signature(root)
            non_text_preserved = src_sha == dst_sha and src_count == dst_count
            if not non_text_preserved:
                errors.append(
                    {
                        "code": "COLLATERAL_ARTWORK_DRIFT",
                        "message": (
                            f"Non-target SVG geometry mutated: source count={src_count} sha={src_sha[:12]} "
                            f"vs output count={dst_count} sha={dst_sha[:12]}"
                        ),
                    }
                )
        except Exception as exc:
            errors.append({"code": "SOURCE_SVG_ERROR", "message": f"Cannot parse --source-svg: {exc}"})

    png_meta: Dict[str, Any] = {}
    if png_path:
        p_errs, p_warns, png_meta = inspect_png(png_path)
        errors.extend(p_errs)
        warnings.extend(p_warns)

    return {
        "text_count": len(texts),
        "cjk_text_count": cjk_count,
        "non_text_preserved": non_text_preserved,
        "source_non_text_sha256": src_sha,
        "output_non_text_sha256": dst_sha,
        "source_non_text_count": src_count,
        "output_non_text_count": dst_count,
        "png": png_meta or None,
    }


def run_result_checks(
    res_path: Path,
    base_dir: Path,
    glossary: Dict[str, str],
    has_external_ledger: bool,
    errors: List[Dict[str, Any]],
    warnings: List[Dict[str, Any]],
) -> Tuple[Dict[str, Any], Optional[List[Any]]]:
    try:
        data = json.loads(res_path.read_text(encoding="utf-8"))
    except Exception as exc:
        errors.append({"code": "BROKEN_RESULT_JSON", "message": f"Invalid result.json: {exc}"})
        return {}, None

    if not isinstance(data, dict):
        errors.append({"code": "BROKEN_RESULT_JSON", "message": "result.json root must be a JSON object"})
        return {}, None

    if isinstance(data.get("glossary"), dict):
        glossary.update(data["glossary"])

    if not data.get("case_id"):
        warnings.append({"code": "MISSING_CASE_ID", "message": "case_id is missing or empty"})

    status = str(data.get("status", "")).strip().lower()

    sources = data.get("sources")
    if sources is not None:
        if not isinstance(sources, list):
            errors.append({"code": "INVALID_SOURCES_TYPE", "message": "sources must be a list"})
        else:
            for idx, src in enumerate(sources):
                if isinstance(src, str):
                    continue
                if isinstance(src, dict):
                    raw_p = src.get("path") or src.get("file") or src.get("uri")
                    declared_sha = src.get("sha256")
                    if raw_p and declared_sha:
                        resolved = resolve_path_candidate(str(raw_p), base_dir)
                        if resolved is not None and resolved.is_file():
                            if sha256_file(resolved).lower() != str(declared_sha).lower():
                                errors.append({"code": "SHA256_MISMATCH", "message": f"sources[{idx}] sha256 mismatch for {raw_p}"})
                else:
                    warnings.append({"code": "UNUSUAL_SOURCE_ITEM", "message": f"sources[{idx}] is neither string nor object"})

    uncertainties = data.get("uncertainties")
    flagged_limitation = False
    if uncertainties is not None:
        if not isinstance(uncertainties, list):
            errors.append({"code": "INVALID_UNCERTAINTIES_TYPE", "message": "uncertainties must be a list"})
        else:
            for u in uncertainties:
                utext = flatten_uncertainty_text(u).lower()
                if any(h in utext for h in FONT_OR_ILLEGIBLE_HINTS):
                    flagged_limitation = True

    if flagged_limitation and status in ("complete", "completed", "success", "ok", "done"):
        errors.append(
            {
                "code": "HONESTY_GATE_VIOLATION",
                "message": "Uncertainties report illegible source text or unavailable CJK fonts, so status must be 'partial' or 'needs_verification'.",
            }
        )

    inline_changes: Optional[List[Any]] = None
    for key in ("repairs", "text_changes", "changes"):
        if isinstance(data.get(key), list) and len(data[key]) > 0:
            inline_changes = data[key]
            break

    ledger_ref = data.get("repair_ledger")
    has_ledger_ref = isinstance(ledger_ref, str) and bool(ledger_ref.strip())
    if has_ledger_ref:
        resolved_ledger = resolve_path_candidate(ledger_ref, base_dir)
        if resolved_ledger is None and not (ledger_ref.startswith("/input/") or ledger_ref.startswith("/app/")):
            warnings.append({"code": "LEDGER_PATH_NOT_FOUND", "message": f"repair_ledger path not found locally: {ledger_ref}"})

    if inline_changes is None and not has_ledger_ref and not has_external_ledger:
        errors.append(
            {
                "code": "MISSING_CHANGE_LOG",
                "message": "result.json must include an exact before/after text change log ('repairs'/'text_changes'/'changes') or 'repair_ledger'.",
            }
        )

    for key in ("artifacts", "outputs", "files"):
        items = data.get(key)
        if isinstance(items, list):
            for idx, item in enumerate(items):
                if isinstance(item, dict):
                    raw_p = item.get("path") or item.get("file")
                    declared_sha = item.get("sha256")
                    if raw_p and declared_sha:
                        resolved = resolve_path_candidate(str(raw_p), base_dir)
                        if resolved is not None and resolved.is_file():
                            if sha256_file(resolved).lower() != str(declared_sha).lower():
                                errors.append({"code": "SHA256_MISMATCH", "message": f"{key}[{idx}] sha256 mismatch for {raw_p}"})

    return (
        {
            "case_id": data.get("case_id", ""),
            "status": status,
            "flagged_limitation": flagged_limitation,
            "has_change_log": inline_changes is not None or has_ledger_ref or has_external_ledger,
        },
        inline_changes,
    )


def emit_report(
    gate: str,
    errors: List[Dict[str, Any]],
    warnings: List[Dict[str, Any]],
    summary: Dict[str, Any],
    args: argparse.Namespace,
) -> int:
    payload = {
        "gate": gate,
        "ok": len(errors) == 0,
        "error_count": len(errors),
        "warning_count": len(warnings),
        "errors": errors,
        "warnings": warnings,
        "summary": summary,
    }
    out_str = json.dumps(payload, ensure_ascii=False, indent=2)
    if getattr(args, "output", None):
        out_path = Path(args.output)
        out_path.parent.mkdir(parents=True, exist_ok=True)
        out_path.write_text(out_str + "\n", encoding="utf-8")
    else:
        print(out_str)
    if getattr(args, "strict", False) and len(errors) > 0:
        return 1
    return 0


def cmd_audit(args: argparse.Namespace) -> int:
    """Single-pass unified audit covering SVG geometry, typography, ledger & result.json."""
    errors: List[Dict[str, Any]] = []
    warnings: List[Dict[str, Any]] = []
    glossary: Dict[str, str] = {}
    summary: Dict[str, Any] = {}

    if args.glossary:
        try:
            g_data = json.loads(Path(args.glossary).read_text(encoding="utf-8"))
            if isinstance(g_data, dict):
                glossary.update(g_data)
        except Exception as exc:
            warnings.append({"code": "GLOSSARY_LOAD_WARNING", "message": str(exc)})

    ledger_repairs: Optional[List[Any]] = None
    if args.ledger:
        try:
            ldata = json.loads(Path(args.ledger).read_text(encoding="utf-8"))
            if isinstance(ldata, dict):
                if isinstance(ldata.get("glossary"), dict):
                    glossary.update(ldata["glossary"])
                if isinstance(ldata.get("repairs"), list) and len(ldata["repairs"]) > 0:
                    ledger_repairs = ldata["repairs"]
                else:
                    errors.append({"code": "MISSING_REPAIR_LEDGER", "message": "Repair ledger has empty or missing 'repairs' list."})
        except Exception as exc:
            errors.append({"code": "BROKEN_LEDGER_JSON", "message": f"Cannot parse ledger JSON: {exc}"})

    inline_changes: Optional[List[Any]] = None
    if args.result:
        res_path = Path(args.result)
        base_dir = Path(args.base_dir) if args.base_dir else res_path.parent
        res_summary, inline_changes = run_result_checks(
            res_path, base_dir, glossary, ledger_repairs is not None, errors, warnings
        )
        summary["result"] = res_summary

    repairs_to_check = ledger_repairs if ledger_repairs is not None else inline_changes
    if repairs_to_check is not None:
        summary["repair_count"] = audit_repairs_list(repairs_to_check, glossary, errors)

    if args.svg:
        fig_summary = run_figure_checks(
            Path(args.svg),
            Path(args.source_svg) if args.source_svg else None,
            Path(args.png) if args.png else None,
            Path(args.data_bboxes) if args.data_bboxes else None,
            glossary,
            errors,
            warnings,
        )
        summary.update(fig_summary)

    return emit_report("audit", errors, warnings, summary, args)


def cmd_verify_ledger(args: argparse.Namespace) -> int:
    errors: List[Dict[str, Any]] = []
    warnings: List[Dict[str, Any]] = []
    glossary: Dict[str, str] = {}
    if args.glossary:
        try:
            g_data = json.loads(Path(args.glossary).read_text(encoding="utf-8"))
            if isinstance(g_data, dict):
                glossary.update(g_data)
        except Exception as exc:
            warnings.append({"code": "GLOSSARY_LOAD_WARNING", "message": str(exc)})
    try:
        data = json.loads(Path(args.ledger).read_text(encoding="utf-8"))
    except Exception as exc:
        errors.append({"code": "BROKEN_LEDGER_JSON", "message": f"Cannot parse ledger JSON: {exc}"})
        return emit_report("verify-ledger", errors, warnings, {}, args)
    repairs = data.get("repairs") if isinstance(data, dict) else None
    if not isinstance(repairs, list) or len(repairs) == 0:
        errors.append({"code": "MISSING_REPAIR_LEDGER", "message": "Repair ledger must contain a non-empty 'repairs' list."})
        return emit_report("verify-ledger", errors, warnings, {"repair_count": 0}, args)
    if isinstance(data.get("glossary"), dict):
        glossary.update(data["glossary"])
    count = audit_repairs_list(repairs, glossary, errors)
    return emit_report("verify-ledger", errors, warnings, {"repair_count": count, "glossary_terms": len(glossary)}, args)


def cmd_verify_figure(args: argparse.Namespace) -> int:
    errors: List[Dict[str, Any]] = []
    warnings: List[Dict[str, Any]] = []
    glossary: Dict[str, str] = {}
    if args.ledger:
        try:
            ldata = json.loads(Path(args.ledger).read_text(encoding="utf-8"))
            if isinstance(ldata, dict) and isinstance(ldata.get("glossary"), dict):
                glossary.update(ldata["glossary"])
        except Exception:
            pass
    summary = run_figure_checks(
        Path(args.svg),
        Path(args.source_svg) if args.source_svg else None,
        Path(args.png) if args.png else None,
        Path(args.data_bboxes) if args.data_bboxes else None,
        glossary,
        errors,
        warnings,
    )
    return emit_report("verify-figure", errors, warnings, summary, args)


def cmd_verify_result(args: argparse.Namespace) -> int:
    errors: List[Dict[str, Any]] = []
    warnings: List[Dict[str, Any]] = []
    glossary: Dict[str, str] = {}
    res_path = Path(args.result)
    base_dir = Path(args.base_dir) if args.base_dir else res_path.parent
    summary, inline_changes = run_result_checks(res_path, base_dir, glossary, False, errors, warnings)
    if inline_changes is not None:
        summary["repair_count"] = audit_repairs_list(inline_changes, glossary, errors)
    return emit_report("verify-result", errors, warnings, summary, args)


def build_parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(
        description="Single-Pass Non-Blocking Audit CLI for Bilingual Scientific Figure Text Repair (G04 r2)."
    )
    sub = p.add_subparsers(dest="cmd", required=True)

    pa = sub.add_parser("audit", help="Single-pass unified audit (SVG geometry, typography, ledger & result.json).")
    pa.add_argument("--svg", help="Repaired SVG path.")
    pa.add_argument("--source-svg", help="Original source SVG for non-target geometry SHA/count check.")
    pa.add_argument("--result", help="result.json path.")
    pa.add_argument("--ledger", help="Optional before->after repair ledger JSON path.")
    pa.add_argument("--png", help="Optional rendered PNG preview path.")
    pa.add_argument("--glossary", help="Optional bilingual glossary JSON path.")
    pa.add_argument("--data-bboxes", help="Optional protected data bboxes JSON.")
    pa.add_argument("--base-dir", help="Optional base directory for resolving relative paths in result.json.")
    pa.add_argument("-o", "--output", help="Optional output JSON report path.")
    pa.add_argument("--strict", action="store_true", help="Exit 1 when errors > 0.")
    pa.set_defaults(func=cmd_audit)

    p1 = sub.add_parser("verify-ledger", help="Verify repair ledger & numeric/unit/formula preservation.")
    p1.add_argument("--ledger", required=True)
    p1.add_argument("--glossary")
    p1.add_argument("-o", "--output")
    p1.add_argument("--strict", action="store_true")
    p1.set_defaults(func=cmd_verify_ledger)

    p2 = sub.add_parser("verify-figure", help="Verify repaired SVG/PNG typography, bboxes & geometry preservation.")
    p2.add_argument("--svg", required=True)
    p2.add_argument("--source-svg")
    p2.add_argument("--png")
    p2.add_argument("--ledger")
    p2.add_argument("--data-bboxes")
    p2.add_argument("-o", "--output")
    p2.add_argument("--strict", action="store_true")
    p2.set_defaults(func=cmd_verify_figure)

    p3 = sub.add_parser("verify-result", help="Verify result.json contract, change log & honesty gate.")
    p3.add_argument("--result", required=True)
    p3.add_argument("--base-dir")
    p3.add_argument("-o", "--output")
    p3.add_argument("--strict", action="store_true")
    p3.set_defaults(func=cmd_verify_result)

    return p


def main(argv: Optional[List[str]] = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)
    return int(args.func(args))


if __name__ == "__main__":
    sys.exit(main())
