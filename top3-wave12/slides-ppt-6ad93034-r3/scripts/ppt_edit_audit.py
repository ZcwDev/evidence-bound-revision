#!/usr/bin/env python3
"""Deterministic academic PPT generation & surgical-edit auditor (pure Python 3.9+ stdlib).

Subcommands:
  - audit: single-pass non-blocking verification combining inspect-pptx with optional
    diff-deck, verify-grounding, and verify-result checks in one command.
  - inspect-pptx: OOXML ZIP/XML validity, slide count, <p:sldSz>/<a:xfrm> out-of-bounds &
    shape-overlap geometry, XML text-box overflow & <a:normAutofit> font-collapse,
    PNG/JPEG/GIF/BMP aspect-ratio distortion & broken media, font size (>=12pt), WCAG sRGB
    contrast, wall-of-text density, duplicate titles, placeholder leaks, speaker-note
    coverage, and rendered PDF/PNG checks.
  - diff-deck: surgical edit & version-diff verification between starter and edited .pptx
    (preserves slide count, slide size, masters/themes, untouched slide*.xml & notesSlide*.xml,
    and optional byte-identical --backup SHA-256 verification).
  - verify-grounding: cross-check slide numeric claims and on-slide/footer source locators
    against evidence JSON.
  - verify-result: validate native Harbor result.json contract fields, optional sha256
    digests, plain-string or object sources/uncertainties, and preview artifact references.

Non-blocking by default: exits 0 with structured errors/warnings JSON; pass --strict to exit 1.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import math
import posixpath
import re
import struct
import zlib
from pathlib import Path
from typing import Any, Dict, List, Optional, Sequence, Set, Tuple
from xml.etree import ElementTree as ET
from zipfile import BadZipFile, ZipFile

NS_P = "http://schemas.openxmlformats.org/presentationml/2006/main"
NS_A = "http://schemas.openxmlformats.org/drawingml/2006/main"
NS_R = "http://schemas.openxmlformats.org/officeDocument/2006/relationships"
NS_REL = "http://schemas.openxmlformats.org/package/2006/relationships"

TAG_P_SP = f"{{{NS_P}}}sp"
TAG_P_PIC = f"{{{NS_P}}}pic"
TAG_P_GRAPHICFRAME = f"{{{NS_P}}}graphicFrame"
TAG_P_SPTREE = f"{{{NS_P}}}spTree"
TAG_P_NVSPPR = f"{{{NS_P}}}nvSpPr"
TAG_P_NVPICPR = f"{{{NS_P}}}nvPicPr"
TAG_P_NVGFPR = f"{{{NS_P}}}nvGraphicFramePr"
TAG_P_CNVPR = f"{{{NS_P}}}cNvPr"
TAG_P_NVPR = f"{{{NS_P}}}nvPr"
TAG_P_PH = f"{{{NS_P}}}ph"
TAG_P_TXBODY = f"{{{NS_P}}}txBody"
TAG_P_BLIPFILL = f"{{{NS_P}}}blipFill"
TAG_P_SPPR = f"{{{NS_P}}}spPr"
TAG_P_XFRM = f"{{{NS_P}}}xfrm"
TAG_P_BG = f"{{{NS_P}}}bg"
TAG_P_BGPR = f"{{{NS_P}}}bgPr"
TAG_P_CSLD = f"{{{NS_P}}}cSld"
TAG_P_SLDIDLST = f"{{{NS_P}}}sldIdLst"
TAG_P_SLDID = f"{{{NS_P}}}sldId"
TAG_P_SLDSZ = f"{{{NS_P}}}sldSz"

TAG_A_P = f"{{{NS_A}}}p"
TAG_A_BODYPR = f"{{{NS_A}}}bodyPr"
TAG_A_NORMAUTOFIT = f"{{{NS_A}}}normAutofit"
TAG_A_SRCRECT = f"{{{NS_A}}}srcRect"
TAG_A_PPR = f"{{{NS_A}}}pPr"
TAG_A_DEFRPR = f"{{{NS_A}}}defRPr"
TAG_A_R = f"{{{NS_A}}}r"
TAG_A_RPR = f"{{{NS_A}}}rPr"
TAG_A_T = f"{{{NS_A}}}t"
TAG_A_TBL = f"{{{NS_A}}}tbl"
TAG_A_TC = f"{{{NS_A}}}tc"
TAG_A_TCPR = f"{{{NS_A}}}tcPr"
TAG_A_BLIP = f"{{{NS_A}}}blip"
TAG_A_SOLIDFILL = f"{{{NS_A}}}solidFill"
TAG_A_SRGBCLR = f"{{{NS_A}}}srgbClr"
TAG_A_SCHEMECLR = f"{{{NS_A}}}schemeClr"
TAG_A_XFRM = f"{{{NS_A}}}xfrm"
TAG_A_OFF = f"{{{NS_A}}}off"
TAG_A_EXT = f"{{{NS_A}}}ext"

ATTR_R_ID = f"{{{NS_R}}}id"
ATTR_R_EMBED = f"{{{NS_R}}}embed"
TAG_REL_ITEM = f"{{{NS_REL}}}Relationship"

SLIDE_PART_RE = re.compile(r"^ppt/slides/slide(\d+)\.xml$")
HEX_RGB_RE = re.compile(r"^[0-9A-Fa-f]{6}$")
PNG_SIGNATURE = b"\x89PNG\r\n\x1a\n"

PLACEHOLDER_PATTERNS: Tuple[Tuple[str, re.Pattern[str]], ...] = (
    ("todo_tbd", re.compile(r"\b(?:TODO|TBD|FIXME)\b", re.IGNORECASE)),
    ("xxx_marker", re.compile(r"\bXXX\b")),
    ("click_to_add", re.compile(r"click\s+to\s+add", re.IGNORECASE)),
    ("lorem_ipsum", re.compile(r"lorem\s+ipsum", re.IGNORECASE)),
    ("unfilled_token", re.compile(r"\{\{[A-Z][A-Z0-9_]*\}\}")),
)

NUMERIC_TOKEN_RE = re.compile(
    r"(?<![A-Za-z0-9_.])([+-]?(?:\d{1,3}(?:,\d{3})+|\d+)(?:\.\d+)?(?:[eE][+-]?\d+)?)\s*(%)?(?![0-9]|\.[0-9])"
)
STRUCTURAL_REF_RE = re.compile(
    r"(?:#page=\d+(?:\s*[-–]\s*\d+)?|"
    r"\b(?:fig(?:ure)?|table|tab|section|sec|slide|eq(?:uation)?|panel|appendix|ref(?:erence)?|pages?|pg)\.?\s*\d+(?:\.\d+)?[a-z]?(?:\s*[-–]\s*\d+)?\b|"
    r"\bpp?\.\s*\d+(?:\s*[-–]\s*\d+)?\b)",
    re.IGNORECASE,
)
CITATION_YEAR_RE = re.compile(r"\([^)]*\b(?:19|20)\d{2}[a-z]?\b[^)]*\)")
LEADING_LIST_NUM_RE = re.compile(r"^\s*\d+[.)]\s+")

LOC_PAGE_RE = re.compile(r"(?:#page=|(?:\b(?:pages?|pg)\.?\s*#?\s*)|(?:\bpp?\.\s*))(\d+)", re.IGNORECASE)
LOC_TABLE_RE = re.compile(r"\b(?:table|tab)\.?\s*(\d+[a-z]?)\b", re.IGNORECASE)
LOC_FIGURE_RE = re.compile(r"\bfig(?:ure)?\.?\s*(\d+[a-z]?)\b", re.IGNORECASE)
LOC_SECTION_RE = re.compile(r"\bsec(?:tion)?\.?\s*(\d+(?:\.\d+)*)\b", re.IGNORECASE)

NON_BODY_PH_TYPES = {"sldNum", "ftr", "dt"}
TITLE_PH_TYPES = {"title", "ctrTitle"}
ALLOWED_STATUSES = {"completed", "partial", "failed", "blocked"}
PREVIEW_CONTAINER_KEYS = {
    "preview_artifacts",
    "previews",
    "preview_pdf",
    "preview_pngs",
    "render_artifacts",
    "rendered_pages",
    "slide_previews",
    "artifacts",
    "outputs",
    "deliverables",
    "files",
    "deck_path",
    "pptx_path",
    "pdf_path",
    "editable_pptx",
    "editable_deck",
}


def _resolve_rel_target(base_dir: str, target: str) -> str:
    if target.startswith("/"):
        return target.lstrip("/")
    return posixpath.normpath(posixpath.join(base_dir, target))


def _parse_rels(archive: ZipFile, rels_path: str, base_dir: str) -> Dict[str, Dict[str, str]]:
    if rels_path not in archive.namelist():
        return {}
    root = ET.fromstring(archive.read(rels_path))
    rels: Dict[str, Dict[str, str]] = {}
    for rel in root.iter(TAG_REL_ITEM):
        rid = rel.attrib.get("Id", "")
        rtype = rel.attrib.get("Type", "")
        target = rel.attrib.get("Target", "")
        if rid:
            rels[rid] = {
                "type": rtype,
                "target": _resolve_rel_target(base_dir, target) if target else "",
            }
    return rels


def _ordered_slide_parts(archive: ZipFile) -> List[str]:
    names = set(archive.namelist())
    ordered: List[str] = []
    if "ppt/presentation.xml" in names:
        try:
            pres_root = ET.fromstring(archive.read("ppt/presentation.xml"))
            pres_rels = _parse_rels(archive, "ppt/_rels/presentation.xml.rels", "ppt")
            sld_id_lst = pres_root.find(TAG_P_SLDIDLST)
            if sld_id_lst is not None:
                for sld_id in sld_id_lst.findall(TAG_P_SLDID):
                    rid = sld_id.attrib.get(ATTR_R_ID, "")
                    target = pres_rels.get(rid, {}).get("target", "")
                    if target in names and target not in ordered:
                        ordered.append(target)
        except ET.ParseError:
            pass

    if ordered:
        return ordered

    matched: List[Tuple[int, str]] = []
    for name in names:
        m = SLIDE_PART_RE.match(name)
        if m:
            matched.append((int(m.group(1)), name))
    matched.sort(key=lambda item: item[0])
    return [name for _, name in matched]


def _extract_paragraphs(container: ET.Element) -> List[str]:
    paragraphs: List[str] = []
    for para in container.findall(TAG_A_P):
        runs = [node.text for node in para.iter(TAG_A_T) if node.text]
        joined = "".join(runs).strip()
        if joined:
            paragraphs.append(joined)
    return paragraphs


def _extract_solid_fill_color(container: Optional[ET.Element]) -> Optional[str]:
    if container is None:
        return None
    solid = container.find(TAG_A_SOLIDFILL)
    if solid is None:
        return None
    srgb = solid.find(TAG_A_SRGBCLR)
    if srgb is not None:
        val = srgb.attrib.get("val", "").strip()
        if HEX_RGB_RE.match(val):
            return val.upper()
    if solid.find(TAG_A_SCHEMECLR) is not None:
        return "SCHEME"
    return None


def _extract_part_bg_color(root: ET.Element) -> Optional[str]:
    c_sld = root.find(TAG_P_CSLD)
    if c_sld is None:
        return None
    bg = c_sld.find(TAG_P_BG)
    if bg is None:
        return None
    bg_pr = bg.find(TAG_P_BGPR)
    if bg_pr is None:
        return None
    return _extract_solid_fill_color(bg_pr)


def _resolve_slide_bg_color(
    archive: ZipFile,
    slide_root: ET.Element,
    layout_target: str,
    part_bg_cache: Dict[str, Optional[str]],
) -> Optional[str]:
    own = _extract_part_bg_color(slide_root)
    if own is not None:
        return None if own == "SCHEME" else own

    names = set(archive.namelist())
    if layout_target and layout_target in names:
        if layout_target not in part_bg_cache:
            try:
                layout_root = ET.fromstring(archive.read(layout_target))
                part_bg_cache[layout_target] = _extract_part_bg_color(layout_root)
            except ET.ParseError:
                part_bg_cache[layout_target] = None
        layout_bg = part_bg_cache[layout_target]
        if layout_bg is not None:
            return None if layout_bg == "SCHEME" else layout_bg

        layout_rels_path = posixpath.join(
            posixpath.dirname(layout_target), "_rels", f"{posixpath.basename(layout_target)}.rels"
        )
        layout_rels = _parse_rels(archive, layout_rels_path, posixpath.dirname(layout_target))
        for info in layout_rels.values():
            if info["type"].endswith("/slideMaster") and info["target"] in names:
                master_target = info["target"]
                if master_target not in part_bg_cache:
                    try:
                        master_root = ET.fromstring(archive.read(master_target))
                        part_bg_cache[master_target] = _extract_part_bg_color(master_root)
                    except ET.ParseError:
                        part_bg_cache[master_target] = None
                master_bg = part_bg_cache[master_target]
                if master_bg is not None:
                    return None if master_bg == "SCHEME" else master_bg

    return "FFFFFF"


def _relative_luminance(hex_rgb: str) -> float:
    r = int(hex_rgb[0:2], 16) / 255.0
    g = int(hex_rgb[2:4], 16) / 255.0
    b = int(hex_rgb[4:6], 16) / 255.0

    def _lin(c: float) -> float:
        return c / 12.92 if c <= 0.03928 else ((c + 0.055) / 1.055) ** 2.4

    return 0.2126 * _lin(r) + 0.7152 * _lin(g) + 0.0722 * _lin(b)


def _contrast_ratio(fg_hex: str, bg_hex: str) -> float:
    l1 = _relative_luminance(fg_hex)
    l2 = _relative_luminance(bg_hex)
    lighter = max(l1, l2)
    darker = min(l1, l2)
    return (lighter + 0.05) / (darker + 0.05)


def _inspect_text_runs_style(
    container: ET.Element,
    eff_bg_hex: Optional[str],
) -> Tuple[List[float], List[Dict[str, Any]]]:
    font_sizes: List[float] = []
    contrast_samples: List[Dict[str, Any]] = []

    for para in container.findall(TAG_A_P):
        p_pr = para.find(TAG_A_PPR)
        def_rpr = p_pr.find(TAG_A_DEFRPR) if p_pr is not None else None
        def_sz_pt: Optional[float] = None
        def_fg: Optional[str] = None
        def_bold = False
        if def_rpr is not None:
            raw_sz = def_rpr.attrib.get("sz")
            if raw_sz and raw_sz.isdigit():
                def_sz_pt = int(raw_sz) / 100.0
            def_bold = def_rpr.attrib.get("b") in {"1", "true"}
            c = _extract_solid_fill_color(def_rpr)
            if c and c != "SCHEME":
                def_fg = c

        for run in para.findall(TAG_A_R):
            t_node = run.find(TAG_A_T)
            text = (t_node.text or "").strip() if t_node is not None else ""
            if not text:
                continue
            r_pr = run.find(TAG_A_RPR)
            sz_pt = def_sz_pt
            fg = def_fg
            is_bold = def_bold
            if r_pr is not None:
                raw_sz = r_pr.attrib.get("sz")
                if raw_sz and raw_sz.isdigit():
                    sz_pt = int(raw_sz) / 100.0
                if "b" in r_pr.attrib:
                    is_bold = r_pr.attrib.get("b") in {"1", "true"}
                c = _extract_solid_fill_color(r_pr)
                if c == "SCHEME":
                    fg = None
                elif c is not None:
                    fg = c

            if sz_pt is not None:
                font_sizes.append(sz_pt)
            if fg is not None and eff_bg_hex is not None:
                ratio = _contrast_ratio(fg, eff_bg_hex)
                contrast_samples.append(
                    {
                        "fg": f"#{fg}",
                        "bg": f"#{eff_bg_hex}",
                        "ratio": round(ratio, 2),
                        "font_pt": sz_pt,
                        "bold": is_bold,
                        "text": text[:60],
                    }
                )

    return font_sizes, contrast_samples


def _extract_notes(archive: ZipFile, notes_part: str) -> str:
    if not notes_part or notes_part not in archive.namelist():
        return ""
    try:
        root = ET.fromstring(archive.read(notes_part))
    except ET.ParseError:
        return ""
    lines: List[str] = []
    for sp in root.iter(TAG_P_SP):
        ph_type = ""
        nv_sp = sp.find(TAG_P_NVSPPR)
        if nv_sp is not None:
            nv_pr = nv_sp.find(TAG_P_NVPR)
            if nv_pr is not None:
                ph = nv_pr.find(TAG_P_PH)
                if ph is not None:
                    ph_type = ph.attrib.get("type", "")
        if ph_type in NON_BODY_PH_TYPES:
            continue
        tx_body = sp.find(TAG_P_TXBODY)
        if tx_body is not None:
            lines.extend(_extract_paragraphs(tx_body))
    return "\n".join(lines).strip()


def _extract_slide_size(archive: ZipFile) -> Optional[Dict[str, int]]:
    if "ppt/presentation.xml" not in archive.namelist():
        return None
    try:
        pres_root = ET.fromstring(archive.read("ppt/presentation.xml"))
    except ET.ParseError:
        return None
    sld_sz = pres_root.find(TAG_P_SLDSZ)
    if sld_sz is None:
        return None
    try:
        cx = int(sld_sz.attrib.get("cx", "0"))
        cy = int(sld_sz.attrib.get("cy", "0"))
    except ValueError:
        return None
    if cx > 0 and cy > 0:
        return {"cx": cx, "cy": cy}
    return None


def _extract_xfrm_bbox(xfrm: Optional[ET.Element]) -> Optional[Tuple[int, int, int, int]]:
    if xfrm is None:
        return None
    off = xfrm.find(TAG_A_OFF)
    ext = xfrm.find(TAG_A_EXT)
    if off is None or ext is None:
        return None
    try:
        x = int(off.attrib.get("x", ""))
        y = int(off.attrib.get("y", ""))
        cx = int(ext.attrib.get("cx", ""))
        cy = int(ext.attrib.get("cy", ""))
    except ValueError:
        return None
    if cx <= 0 or cy <= 0:
        return None
    return (x, y, cx, cy)


def _extract_content_shapes(root: ET.Element) -> List[Dict[str, Any]]:
    c_sld = root.find(TAG_P_CSLD)
    sp_tree = c_sld.find(TAG_P_SPTREE) if c_sld is not None else None
    children = list(sp_tree) if sp_tree is not None else list(root.iter())
    shapes: List[Dict[str, Any]] = []
    for idx, elem in enumerate(children, start=1):
        if elem.tag == TAG_P_SP:
            tx_body = elem.find(TAG_P_TXBODY)
            paras = _extract_paragraphs(tx_body) if tx_body is not None else []
            if not paras:
                continue
            sp_pr = elem.find(TAG_P_SPPR)
            bbox = _extract_xfrm_bbox(sp_pr.find(TAG_A_XFRM) if sp_pr is not None else None)
            if bbox is None:
                continue
            name = f"shape_{idx}"
            nv_sp = elem.find(TAG_P_NVSPPR)
            if nv_sp is not None:
                c_nv = nv_sp.find(TAG_P_CNVPR)
                if c_nv is not None and c_nv.attrib.get("name"):
                    name = c_nv.attrib["name"]
            x, y, cx, cy = bbox
            shapes.append({"name": name, "kind": "text", "x": x, "y": y, "cx": cx, "cy": cy})
        elif elem.tag == TAG_P_PIC:
            sp_pr = elem.find(TAG_P_SPPR)
            bbox = _extract_xfrm_bbox(sp_pr.find(TAG_A_XFRM) if sp_pr is not None else None)
            if bbox is None:
                continue
            name = f"picture_{idx}"
            nv_pic = elem.find(TAG_P_NVPICPR)
            if nv_pic is not None:
                c_nv = nv_pic.find(TAG_P_CNVPR)
                if c_nv is not None and c_nv.attrib.get("name"):
                    name = c_nv.attrib["name"]
            x, y, cx, cy = bbox
            shapes.append({"name": name, "kind": "image", "x": x, "y": y, "cx": cx, "cy": cy})
        elif elem.tag == TAG_P_GRAPHICFRAME:
            bbox = _extract_xfrm_bbox(elem.find(TAG_P_XFRM))
            if bbox is None:
                continue
            name = f"graphic_{idx}"
            nv_gf = elem.find(TAG_P_NVGFPR)
            if nv_gf is not None:
                c_nv = nv_gf.find(TAG_P_CNVPR)
                if c_nv is not None and c_nv.attrib.get("name"):
                    name = c_nv.attrib["name"]
            kind = "table" if elem.find(f".//{TAG_A_TBL}") is not None else "graphic"
            x, y, cx, cy = bbox
            shapes.append({"name": name, "kind": kind, "x": x, "y": y, "cx": cx, "cy": cy})
    return shapes


def _hash_xml_parts(archive: ZipFile, prefix: str) -> Dict[str, str]:
    digests: Dict[str, str] = {}
    for name in sorted(archive.namelist()):
        if name.startswith(prefix) and name.endswith(".xml"):
            digests[name] = hashlib.sha256(archive.read(name)).hexdigest()
    return digests


def _file_sha256(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def _probe_image_dimensions(raw: bytes) -> Optional[Tuple[int, int]]:
    """Return (width, height) in pixels for PNG, JPEG, GIF, or BMP using pure stdlib."""
    n = len(raw)
    if n >= 24 and raw[:8] == PNG_SIGNATURE:
        w, h = struct.unpack(">II", raw[16:24])
        return (w, h) if (w > 0 and h > 0) else None
    if n >= 10 and raw[:6] in (b"GIF87a", b"GIF89a"):
        w, h = struct.unpack("<HH", raw[6:10])
        return (w, h) if (w > 0 and h > 0) else None
    if n >= 26 and raw[:2] == b"BM":
        w, h = struct.unpack("<ii", raw[18:26])
        return (abs(w), abs(h)) if (w != 0 and h != 0) else None
    if n >= 4 and raw[:2] == b"\xff\xd8":
        pos = 2
        sof_markers = {0xC0, 0xC1, 0xC2, 0xC3, 0xC5, 0xC6, 0xC7, 0xC9, 0xCA, 0xCB, 0xCD, 0xCE, 0xCF}
        standalone_markers = set(range(0xD0, 0xDA)) | {0x01}
        while pos < n - 1:
            if raw[pos] != 0xFF:
                pos += 1
                continue
            while pos < n and raw[pos] == 0xFF:
                pos += 1
            if pos >= n:
                break
            marker = raw[pos]
            pos += 1
            if marker in standalone_markers:
                continue
            if marker == 0xD9 or marker == 0xDA:
                break
            if pos + 2 > n:
                break
            seg_len = struct.unpack(">H", raw[pos:pos + 2])[0]
            if seg_len < 2 or pos + seg_len > n:
                break
            if marker in sof_markers and seg_len >= 7:
                h, w = struct.unpack(">HH", raw[pos + 3:pos + 7])
                return (w, h) if (w > 0 and h > 0) else None
            pos += seg_len
    return None


def _inspect_textbox_fit(
    sp: ET.Element,
    tx_body: ET.Element,
    paras: List[str],
    run_sizes: List[float],
    is_title: bool,
    shape_name: str,
) -> Dict[str, Any]:
    """Check <a:normAutofit fontScale> collapse and deterministic wrapped-line overflow."""
    body_pr = tx_body.find(TAG_A_BODYPR)
    font_scale: Optional[float] = None
    wrap_mode = "square"
    l_ins, r_ins, t_ins, b_ins = 91440, 91440, 45720, 45720

    if body_pr is not None:
        wrap_mode = body_pr.attrib.get("wrap", "square")
        for attr, default_val in (("lIns", 91440), ("rIns", 91440), ("tIns", 45720), ("bIns", 45720)):
            raw_v = body_pr.attrib.get(attr)
            if raw_v is not None:
                try:
                    val = int(raw_v)
                    if attr == "lIns":
                        l_ins = val
                    elif attr == "rIns":
                        r_ins = val
                    elif attr == "tIns":
                        t_ins = val
                    else:
                        b_ins = val
                except ValueError:
                    pass
        norm_af = body_pr.find(TAG_A_NORMAUTOFIT)
        if norm_af is not None and norm_af.attrib.get("fontScale"):
            try:
                fs_raw = int(norm_af.attrib["fontScale"])
                if fs_raw > 0:
                    font_scale = fs_raw / 100000.0
            except ValueError:
                pass

    scale = font_scale if font_scale is not None else 1.0
    base_min_font = min(run_sizes) if run_sizes else (24.0 if is_title else 14.0)
    effective_min_font_pt = round(base_min_font * scale, 2)

    overflow_ratio: Optional[float] = None
    est_lines: Optional[int] = None
    sp_pr = sp.find(TAG_P_SPPR)
    bbox = _extract_xfrm_bbox(sp_pr.find(TAG_A_XFRM) if sp_pr is not None else None)
    if bbox is not None and wrap_mode != "none" and paras:
        _, _, cx, cy = bbox
        avail_w_pt = max(12.0, (cx - l_ins - r_ins) / 12700.0)
        avail_h_pt = max(12.0, (cy - t_ins - b_ins) / 12700.0)
        avg_font_pt = ((sum(run_sizes) / len(run_sizes)) if run_sizes else (24.0 if is_title else 14.0)) * scale
        total_lines = 0
        for p in paras:
            width_pt = 0.0
            for ch in p:
                width_pt += avg_font_pt * (1.0 if ord(ch) >= 0x2E80 else 0.55)
            total_lines += max(1, math.ceil(width_pt / avail_w_pt))
        est_lines = total_lines
        est_h_pt = total_lines * (avg_font_pt * 1.2) + max(0, len(paras) - 1) * (avg_font_pt * 0.25)
        overflow_ratio = round(est_h_pt / avail_h_pt, 2)

    return {
        "shape_name": shape_name,
        "is_title": is_title,
        "font_scale": round(font_scale, 3) if font_scale is not None else None,
        "base_min_font_pt": round(base_min_font, 2),
        "effective_min_font_pt": effective_min_font_pt,
        "est_lines": est_lines,
        "overflow_ratio": overflow_ratio,
    }


def _extract_picture_checks(
    archive: ZipFile,
    archive_names: Set[str],
    root: ET.Element,
    rels: Dict[str, Dict[str, str]],
) -> List[Dict[str, Any]]:
    """Inspect <p:pic> elements for broken media refs, aspect-ratio distortion, and excessive crop."""
    checks: List[Dict[str, Any]] = []
    for idx, pic in enumerate(root.iter(TAG_P_PIC), start=1):
        name = f"picture_{idx}"
        nv_pic = pic.find(TAG_P_NVPICPR)
        if nv_pic is not None:
            c_nv = nv_pic.find(TAG_P_CNVPR)
            if c_nv is not None and c_nv.attrib.get("name"):
                name = c_nv.attrib["name"]

        blip_fill = pic.find(TAG_P_BLIPFILL)
        blip = blip_fill.find(TAG_A_BLIP) if blip_fill is not None else pic.find(f".//{TAG_A_BLIP}")
        rid = blip.attrib.get(ATTR_R_EMBED, "") if blip is not None else ""
        if not rid:
            continue
        rel_info = rels.get(rid)
        target = rel_info["target"] if rel_info else ""
        if not target or target not in archive_names:
            checks.append({
                "name": name,
                "rid": rid,
                "target": target or None,
                "broken_ref": True,
                "distortion": None,
                "excessive_crop": False,
            })
            continue

        sp_pr = pic.find(TAG_P_SPPR)
        bbox = _extract_xfrm_bbox(sp_pr.find(TAG_A_XFRM) if sp_pr is not None else None)
        if bbox is None:
            continue
        _, _, cx, cy = bbox

        crop_l = crop_t = crop_r = crop_b = 0.0
        src_rect = blip_fill.find(TAG_A_SRCRECT) if blip_fill is not None else None
        if src_rect is not None:
            for attr in ("l", "t", "r", "b"):
                raw_c = src_rect.attrib.get(attr)
                if raw_c is not None:
                    try:
                        val = max(0.0, min(0.99, int(raw_c) / 100000.0))
                        if attr == "l":
                            crop_l = val
                        elif attr == "t":
                            crop_t = val
                        elif attr == "r":
                            crop_r = val
                        else:
                            crop_b = val
                    except ValueError:
                        pass

        dims = _probe_image_dimensions(archive.read(target))
        if dims is None:
            continue
        nat_w, nat_h = dims
        eff_w = nat_w * max(0.01, 1.0 - crop_l - crop_r)
        eff_h = nat_h * max(0.01, 1.0 - crop_t - crop_b)
        nat_ratio = eff_w / eff_h
        placed_ratio = cx / float(cy)
        distortion = round(max(placed_ratio / nat_ratio, nat_ratio / placed_ratio), 3)
        excessive_crop = (crop_l + crop_r) > 0.50 or (crop_t + crop_b) > 0.50
        checks.append({
            "name": name,
            "rid": rid,
            "target": target,
            "broken_ref": False,
            "natural_size": [nat_w, nat_h],
            "placed_ratio": round(placed_ratio, 3),
            "natural_ratio": round(nat_ratio, 3),
            "distortion": distortion,
            "excessive_crop": excessive_crop,
        })
    return checks


def parse_pptx(pptx_path: Path) -> Dict[str, Any]:
    if not pptx_path.exists():
        raise FileNotFoundError(f"PPTX file not found: {pptx_path}")
    file_sha256 = _file_sha256(pptx_path)
    try:
        archive = ZipFile(pptx_path, "r")
    except BadZipFile as exc:
        raise ValueError(f"Invalid PPTX ZIP archive: {pptx_path}") from exc

    part_bg_cache: Dict[str, Optional[str]] = {}
    with archive:
        archive_names = set(archive.namelist())
        slide_size = _extract_slide_size(archive)
        master_hashes = _hash_xml_parts(archive, "ppt/slideMasters/")
        theme_hashes = _hash_xml_parts(archive, "ppt/theme/")
        notes_hashes = _hash_xml_parts(archive, "ppt/notesSlides/")
        slide_parts = _ordered_slide_parts(archive)
        slides: List[Dict[str, Any]] = []
        for idx, part in enumerate(slide_parts, start=1):
            raw_slide_bytes = archive.read(part)
            slide_xml_sha256 = hashlib.sha256(raw_slide_bytes).hexdigest()
            root = ET.fromstring(raw_slide_bytes)
            part_base = posixpath.basename(part)
            rels_path = f"ppt/slides/_rels/{part_base}.rels"
            rels = _parse_rels(archive, rels_path, "ppt/slides")

            layout_target = ""
            notes_target = ""
            image_targets: List[str] = []
            for info in rels.values():
                rtype = info["type"]
                if rtype.endswith("/slideLayout"):
                    layout_target = info["target"]
                elif rtype.endswith("/notesSlide"):
                    notes_target = info["target"]
                elif rtype.endswith("/image"):
                    image_targets.append(info["target"])

            slide_bg_hex = _resolve_slide_bg_color(archive, root, layout_target, part_bg_cache)

            title_parts: List[str] = []
            text_boxes: List[Dict[str, Any]] = []
            textbox_fits: List[Dict[str, Any]] = []
            body_bullets = 0
            visible_lines: List[str] = []
            footer_lines: List[str] = []
            body_font_sizes_pt: List[float] = []
            contrast_samples: List[Dict[str, Any]] = []

            for sp_idx, sp in enumerate(root.iter(TAG_P_SP), start=1):
                ph_type = ""
                ph_idx = ""
                sp_name = f"textbox_{sp_idx}"
                nv_sp = sp.find(TAG_P_NVSPPR)
                if nv_sp is not None:
                    c_nv = nv_sp.find(TAG_P_CNVPR)
                    if c_nv is not None and c_nv.attrib.get("name"):
                        sp_name = c_nv.attrib["name"]
                    nv_pr = nv_sp.find(TAG_P_NVPR)
                    if nv_pr is not None:
                        ph = nv_pr.find(TAG_P_PH)
                        if ph is not None:
                            ph_type = ph.attrib.get("type", "")
                            ph_idx = ph.attrib.get("idx", "")

                tx_body = sp.find(TAG_P_TXBODY)
                if tx_body is None:
                    continue
                paras = _extract_paragraphs(tx_body)
                if not paras:
                    continue

                if ph_type == "ftr":
                    footer_lines.extend(paras)
                    continue
                if ph_type in NON_BODY_PH_TYPES:
                    continue

                shape_fill = _extract_solid_fill_color(sp.find(TAG_P_SPPR))
                if shape_fill == "SCHEME":
                    eff_bg: Optional[str] = None
                elif shape_fill is not None:
                    eff_bg = shape_fill
                else:
                    eff_bg = slide_bg_hex

                is_title = ph_type in TITLE_PH_TYPES
                run_sizes, run_contrasts = _inspect_text_runs_style(tx_body, eff_bg)
                if not is_title:
                    body_font_sizes_pt.extend(run_sizes)
                contrast_samples.extend(run_contrasts)
                textbox_fits.append(_inspect_textbox_fit(sp, tx_body, paras, run_sizes, is_title, sp_name))

                box_text = "\n".join(paras)
                if is_title:
                    title_parts.extend(paras)
                else:
                    body_bullets += len(paras)

                visible_lines.extend(paras)
                text_boxes.append(
                    {
                        "placeholder_type": ph_type or "textbox",
                        "placeholder_idx": ph_idx,
                        "paragraph_count": len(paras),
                        "char_count": len(box_text),
                        "text": box_text,
                    }
                )

            tables = list(root.iter(TAG_A_TBL))
            table_texts: List[str] = []
            for tbl in tables:
                for tc in tbl.iter(TAG_A_TC):
                    cell_fill = _extract_solid_fill_color(tc.find(TAG_A_TCPR))
                    if cell_fill == "SCHEME":
                        cell_bg: Optional[str] = None
                    elif cell_fill is not None:
                        cell_bg = cell_fill
                    else:
                        cell_bg = slide_bg_hex

                    tc_tx = tc.find(f"{{{NS_A}}}txBody")
                    if tc_tx is not None:
                        cell_paras = _extract_paragraphs(tc_tx)
                        if cell_paras:
                            table_texts.extend(cell_paras)
                        c_sizes, c_contrasts = _inspect_text_runs_style(tc_tx, cell_bg)
                        body_font_sizes_pt.extend(c_sizes)
                        contrast_samples.extend(c_contrasts)
                    else:
                        cell_paras = _extract_paragraphs(tc)
                        if cell_paras:
                            table_texts.extend(cell_paras)
            visible_lines.extend(table_texts)

            pic_count = len(list(root.iter(TAG_P_PIC)))
            blip_count = len(list(root.iter(TAG_A_BLIP)))
            embedded_image_count = max(pic_count, blip_count)
            picture_checks = _extract_picture_checks(archive, archive_names, root, rels)

            speaker_notes = _extract_notes(archive, notes_target)
            notes_xml_sha256 = (
                hashlib.sha256(archive.read(notes_target)).hexdigest()
                if (notes_target and notes_target in archive_names)
                else None
            )
            title = " — ".join(title_parts) if title_parts else (text_boxes[0]["text"].splitlines()[0] if text_boxes else "")
            visible_text = "\n".join(visible_lines).strip()
            footer_text = "\n".join(footer_lines).strip()
            char_count = len(visible_text)
            word_count = len(re.findall(r"\S+", visible_text))
            content_shapes = _extract_content_shapes(root)

            slides.append(
                {
                    "slide_number": idx,
                    "part_name": part,
                    "slide_xml_sha256": slide_xml_sha256,
                    "notes_part": notes_target or None,
                    "notes_xml_sha256": notes_xml_sha256,
                    "layout_target": layout_target,
                    "title": title,
                    "text_box_count": len(text_boxes),
                    "text_boxes": text_boxes,
                    "textbox_fits": textbox_fits,
                    "bullet_count": body_bullets,
                    "word_count": word_count,
                    "char_count": char_count,
                    "min_body_font_pt": min(body_font_sizes_pt) if body_font_sizes_pt else None,
                    "min_contrast_ratio": min((s["ratio"] for s in contrast_samples), default=None),
                    "contrast_samples": contrast_samples,
                    "content_shapes": content_shapes,
                    "table_count": len(tables),
                    "table_text_count": len(table_texts),
                    "embedded_image_count": embedded_image_count,
                    "image_targets": sorted(set(image_targets)),
                    "picture_checks": picture_checks,
                    "footer_text": footer_text,
                    "speaker_notes": speaker_notes,
                    "has_speaker_notes": bool(speaker_notes),
                    "visible_text": visible_text,
                }
            )

    return {
        "pptx_path": str(pptx_path),
        "file_sha256": file_sha256,
        "slide_size": slide_size,
        "master_hashes": master_hashes,
        "theme_hashes": theme_hashes,
        "notes_hashes": notes_hashes,
        "slide_count": len(slides),
        "slides": slides,
    }


def _find_placeholders(text: str) -> List[Dict[str, str]]:
    hits: List[Dict[str, str]] = []
    if not text:
        return hits
    for kind, pattern in PLACEHOLDER_PATTERNS:
        for match in pattern.finditer(text):
            hits.append({"kind": kind, "match": match.group(0)})
    return hits


def _unfilter_png_row(ftype: int, scanline: bytes, prev_row: Optional[bytes], bpp: int) -> bytes:
    row_len = len(scanline)
    if ftype == 0:
        return scanline
    out = bytearray(row_len)
    if ftype == 1:
        for i in range(row_len):
            left = out[i - bpp] if i >= bpp else 0
            out[i] = (scanline[i] + left) & 0xFF
    elif ftype == 2:
        if prev_row is None:
            return scanline
        for i in range(row_len):
            out[i] = (scanline[i] + prev_row[i]) & 0xFF
    elif ftype == 3:
        for i in range(row_len):
            left = out[i - bpp] if i >= bpp else 0
            up = prev_row[i] if prev_row is not None else 0
            out[i] = (scanline[i] + ((left + up) >> 1)) & 0xFF
    elif ftype == 4:
        for i in range(row_len):
            a = out[i - bpp] if i >= bpp else 0
            b = prev_row[i] if prev_row is not None else 0
            c = prev_row[i - bpp] if (prev_row is not None and i >= bpp) else 0
            p = a + b - c
            pa = abs(p - a)
            pb = abs(p - b)
            pc = abs(p - c)
            pr = a if (pa <= pb and pa <= pc) else (b if pb <= pc else c)
            out[i] = (scanline[i] + pr) & 0xFF
    else:
        raise ValueError(f"Unsupported PNG filter type: {ftype}")
    return bytes(out)


def _inspect_png(png_path: Path) -> Dict[str, Any]:
    data = png_path.read_bytes()
    if len(data) < 33 or data[:8] != PNG_SIGNATURE:
        return {"file": png_path.name, "valid": False, "error_code": "corrupt_png_preview", "reason": "Invalid PNG signature"}

    pos = 8
    ihdr: Optional[Tuple[int, int, int, int, int, int, int]] = None
    idat_chunks: List[bytes] = []
    saw_iend = False

    while pos + 12 <= len(data):
        length = struct.unpack(">I", data[pos : pos + 4])[0]
        ctype = data[pos + 4 : pos + 8]
        data_start = pos + 8
        data_end = data_start + length
        crc_end = data_end + 4
        if crc_end > len(data):
            return {"file": png_path.name, "valid": False, "error_code": "corrupt_png_preview", "reason": f"Truncated PNG chunk {ctype!r}"}
        payload = data[data_start:data_end]
        if ctype == b"IHDR":
            if length != 13:
                return {"file": png_path.name, "valid": False, "error_code": "corrupt_png_preview", "reason": "Invalid IHDR chunk length"}
            ihdr = struct.unpack(">IIBBBBB", payload)
        elif ctype == b"IDAT":
            idat_chunks.append(payload)
        elif ctype == b"IEND":
            saw_iend = True
            break
        pos = crc_end

    if ihdr is None or not idat_chunks or not saw_iend:
        return {"file": png_path.name, "valid": False, "error_code": "corrupt_png_preview", "reason": "Missing IHDR, IDAT, or IEND chunk"}

    width, height, bit_depth, color_type, compression, filter_method, interlace = ihdr
    if width <= 0 or height <= 0 or compression != 0 or filter_method != 0:
        return {"file": png_path.name, "valid": False, "error_code": "corrupt_png_preview", "reason": f"Invalid IHDR parameters ({width}x{height})"}

    idat_bytes = b"".join(idat_chunks)
    try:
        raw = zlib.decompress(idat_bytes)
    except zlib.error as exc:
        return {"file": png_path.name, "valid": False, "error_code": "corrupt_png_preview", "reason": f"Corrupt IDAT zlib stream: {exc}"}

    is_blank = False
    bpp_map = {0: 1, 2: 3, 3: 1, 4: 2, 6: 4}
    if interlace == 0 and bit_depth == 8 and color_type in bpp_map:
        bpp = bpp_map[color_type]
        row_bytes = width * bpp
        stride = 1 + row_bytes
        if len(raw) < height * stride:
            return {"file": png_path.name, "valid": False, "error_code": "corrupt_png_preview", "reason": "Decompressed IDAT shorter than expected"}
        try:
            row0 = _unfilter_png_row(raw[0], raw[1:stride], None, bpp)
        except ValueError as exc:
            return {"file": png_path.name, "valid": False, "error_code": "corrupt_png_preview", "reason": str(exc)}
        pixel0 = row0[:bpp]
        uniform_row = pixel0 * width
        if row0 == uniform_row:
            is_blank = True
            zero_row = bytes(row_bytes)
            zero_tail = bytes(row_bytes - bpp)
            for y in range(1, height):
                off = y * stride
                ftype = raw[off]
                scanline = raw[off + 1 : off + stride]
                if ftype == 0:
                    if scanline != uniform_row:
                        is_blank = False
                        break
                elif ftype == 2:
                    if scanline != zero_row:
                        is_blank = False
                        break
                elif ftype == 1:
                    if scanline[:bpp] != pixel0 or scanline[bpp:] != zero_tail:
                        is_blank = False
                        break
                elif ftype == 4:
                    if scanline != zero_row:
                        is_blank = False
                        break
                elif ftype == 3:
                    if _unfilter_png_row(3, scanline, uniform_row, bpp) != uniform_row:
                        is_blank = False
                        break
                else:
                    return {"file": png_path.name, "valid": False, "error_code": "corrupt_png_preview", "reason": f"Unsupported PNG filter {ftype}"}
    elif len(set(raw)) <= 1:
        is_blank = True

    if is_blank:
        return {
            "file": png_path.name,
            "valid": False,
            "error_code": "blank_png_preview",
            "width": width,
            "height": height,
            "idat_bytes": len(idat_bytes),
            "reason": f"Rendered PNG appears completely blank/uniform ({width}x{height})",
        }

    return {"file": png_path.name, "valid": True, "width": width, "height": height, "idat_bytes": len(idat_bytes)}


def _check_previews(preview_dir: Path, slide_count: int) -> Tuple[Dict[str, Any], List[Dict[str, Any]]]:
    issues: List[Dict[str, Any]] = []
    if not preview_dir.exists() or not preview_dir.is_dir():
        issues.append({"severity": "error", "code": "preview_dir_missing", "slide": None, "message": f"Preview directory does not exist: {preview_dir}"})
        return {"preview_dir": str(preview_dir), "status": "missing", "pdf_files": [], "png_files": [], "png_checks": []}, issues

    pdf_files = sorted(p for p in preview_dir.iterdir() if p.is_file() and p.suffix.lower() == ".pdf")
    png_files = sorted(p for p in preview_dir.iterdir() if p.is_file() and p.suffix.lower() == ".png")
    valid_pdfs: List[str] = []
    valid_pngs: List[str] = []
    png_checks: List[Dict[str, Any]] = []

    for p in pdf_files:
        if p.stat().st_size == 0:
            issues.append({"severity": "error", "code": "empty_preview_file", "slide": None, "message": f"Preview PDF file is empty: {p.name}"})
        else:
            valid_pdfs.append(p.name)

    for p in png_files:
        if p.stat().st_size == 0:
            issues.append({"severity": "error", "code": "empty_preview_file", "slide": None, "message": f"Preview PNG file is empty: {p.name}"})
        else:
            check = _inspect_png(p)
            png_checks.append(check)
            if check["valid"]:
                valid_pngs.append(p.name)
            else:
                issues.append({"severity": "error", "code": check["error_code"], "slide": None, "file": p.name, "message": f"Preview PNG '{p.name}' failed check: {check['reason']}"})

    if not valid_pdfs and not valid_pngs:
        issues.append({"severity": "error", "code": "missing_preview", "slide": None, "message": f"No valid non-empty PDF or PNG preview files found in {preview_dir}"})
        status = "missing"
    elif png_files and slide_count > 0 and len(valid_pngs) < slide_count:
        issues.append({"severity": "error", "code": "incomplete_png_previews", "slide": None, "message": f"Found {len(valid_pngs)} valid non-blank PNG preview(s) for {slide_count} slide(s)"})
        status = "incomplete"
    else:
        status = "ok"

    return {"preview_dir": str(preview_dir), "status": status, "pdf_files": valid_pdfs, "png_files": valid_pngs, "png_checks": png_checks}, issues


def _split_issues(issues: List[Dict[str, Any]]) -> Tuple[List[Dict[str, Any]], List[Dict[str, Any]]]:
    errors = [item for item in issues if item.get("severity") == "error"]
    warnings = [item for item in issues if item.get("severity") != "error"]
    return errors, warnings


def inspect_pptx(
    pptx_path: Path,
    preview_dir: Optional[Path] = None,
    expected_slides: Optional[int] = None,
    max_slides: Optional[int] = None,
    max_chars: int = 600,
    max_words: int = 120,
    max_bullets: int = 6,
    max_box_chars: int = 450,
    min_font_pt: float = 12.0,
    min_contrast: float = 4.5,
    min_notes_coverage: float = 0.8,
    bounds_tolerance_emu: int = 91440,
    overlap_threshold: float = 0.15,
) -> Dict[str, Any]:
    deck = parse_pptx(pptx_path)
    issues: List[Dict[str, Any]] = []
    slide_size = deck.get("slide_size")

    if deck["slide_count"] == 0:
        issues.append({"severity": "error", "code": "no_slides", "slide": None, "message": "Deck contains 0 slides"})
    if expected_slides is not None and deck["slide_count"] != expected_slides:
        issues.append({
            "severity": "error",
            "code": "slide_count_mismatch",
            "slide": None,
            "expected": expected_slides,
            "actual": deck["slide_count"],
            "message": f"Slide count {deck['slide_count']} does not match expected {expected_slides}",
        })
    if max_slides is not None and deck["slide_count"] > max_slides:
        issues.append({
            "severity": "error",
            "code": "slide_count_exceeded",
            "slide": None,
            "max_slides": max_slides,
            "actual": deck["slide_count"],
            "message": f"Slide count {deck['slide_count']} exceeds max_slides={max_slides}",
        })

    title_map: Dict[str, List[int]] = {}
    small_font_slides: List[int] = []
    autofit_collapse_slides: List[int] = []
    textbox_overflow_slides: List[int] = []
    image_distortion_slides: List[int] = []
    low_contrast_slides: List[int] = []
    out_of_bounds_slides: List[int] = []
    overlap_slides: List[int] = []

    for slide in deck["slides"]:
        snum = slide["slide_number"]
        slide_issues: List[str] = []

        if slide["char_count"] == 0 and slide["table_count"] == 0 and slide["embedded_image_count"] == 0:
            slide_issues.append("empty_slide")
            issues.append({"severity": "error", "code": "empty_slide", "slide": snum, "message": f"Slide {snum} has no visible text, tables, or embedded images"})

        norm_title = re.sub(r"\s+", " ", slide["title"]).strip().lower()
        if norm_title:
            title_map.setdefault(norm_title, []).append(snum)

        overflow_reasons: List[str] = []
        if slide["word_count"] > max_words:
            overflow_reasons.append(f"word_count={slide['word_count']} > {max_words}")
        if slide["char_count"] > max_chars:
            overflow_reasons.append(f"char_count={slide['char_count']} > {max_chars}")
        if slide["bullet_count"] > max_bullets:
            overflow_reasons.append(f"bullet_count={slide['bullet_count']} > {max_bullets}")
        oversized_boxes = [b["char_count"] for b in slide["text_boxes"] if b["char_count"] > max_box_chars]
        if oversized_boxes:
            overflow_reasons.append(f"text_box_chars={max(oversized_boxes)} > {max_box_chars}")

        slide["overflow_risk"] = bool(overflow_reasons)
        if overflow_reasons:
            slide_issues.append("overflow_risk")
            issues.append({"severity": "error", "code": "overflow_risk", "slide": snum, "message": f"Slide {snum} overflow risk: {', '.join(overflow_reasons)}"})

        shapes = slide.get("content_shapes", [])
        if slide_size is not None and shapes:
            sld_cx, sld_cy = slide_size["cx"], slide_size["cy"]
            sld_area = float(sld_cx * sld_cy)
            oob_hits = [
                shp["name"]
                for shp in shapes
                if shp["x"] < -bounds_tolerance_emu
                or shp["y"] < -bounds_tolerance_emu
                or (shp["x"] + shp["cx"]) > sld_cx + bounds_tolerance_emu
                or (shp["y"] + shp["cy"]) > sld_cy + bounds_tolerance_emu
            ]
            if oob_hits:
                slide_issues.append("shape_out_of_bounds")
                out_of_bounds_slides.append(snum)
                issues.append({"severity": "error", "code": "shape_out_of_bounds", "slide": snum, "shapes": oob_hits, "message": f"Slide {snum} has content shape(s) outside slide bounds: {oob_hits}"})
            non_bg_shapes = [shp for shp in shapes if (shp["cx"] * shp["cy"]) < 0.85 * sld_area]
        else:
            non_bg_shapes = shapes

        overlap_pairs: List[Dict[str, Any]] = []
        for i in range(len(non_bg_shapes)):
            a = non_bg_shapes[i]
            ax0, ay0, ax1, ay1 = a["x"], a["y"], a["x"] + a["cx"], a["y"] + a["cy"]
            area_a = a["cx"] * a["cy"]
            for j in range(i + 1, len(non_bg_shapes)):
                b = non_bg_shapes[j]
                bx0, by0, bx1, by1 = b["x"], b["y"], b["x"] + b["cx"], b["y"] + b["cy"]
                ix = max(0, min(ax1, bx1) - max(ax0, bx0))
                iy = max(0, min(ay1, by1) - max(ay0, by0))
                if ix <= 0 or iy <= 0:
                    continue
                inter = ix * iy
                min_area = min(area_a, b["cx"] * b["cy"])
                if min_area > 0 and (inter / float(min_area)) > overlap_threshold:
                    overlap_pairs.append({"shape_a": a["name"], "shape_b": b["name"], "overlap_ratio": round(inter / float(min_area), 3)})
        if overlap_pairs:
            slide_issues.append("shape_overlap")
            overlap_slides.append(snum)
            issues.append({
                "severity": "error",
                "code": "shape_overlap",
                "slide": snum,
                "overlaps": overlap_pairs,
                "message": f"Slide {snum} has overlapping content shapes: " + ", ".join(f"{p['shape_a']}<->{p['shape_b']} ({p['overlap_ratio']:.0%})" for p in overlap_pairs),
            })

        if slide["min_body_font_pt"] is not None and slide["min_body_font_pt"] < min_font_pt:
            slide_issues.append("small_body_font")
            small_font_slides.append(snum)
            issues.append({
                "severity": "error",
                "code": "small_body_font",
                "slide": snum,
                "min_body_font_pt": slide["min_body_font_pt"],
                "threshold_pt": min_font_pt,
                "message": f"Slide {snum} body font size {slide['min_body_font_pt']}pt is below minimum {min_font_pt}pt",
            })

        for fit in slide.get("textbox_fits", []):
            fscale = fit.get("font_scale")
            eff_pt = fit.get("effective_min_font_pt")
            if fscale is not None and fscale < 1.0:
                if (eff_pt is not None and eff_pt < min_font_pt) or fscale < 0.65:
                    if "norm_autofit_font_collapse" not in slide_issues:
                        slide_issues.append("norm_autofit_font_collapse")
                    if snum not in autofit_collapse_slides:
                        autofit_collapse_slides.append(snum)
                    issues.append({
                        "severity": "error",
                        "code": "norm_autofit_font_collapse",
                        "slide": snum,
                        "shape": fit["shape_name"],
                        "font_scale": fscale,
                        "effective_min_font_pt": eff_pt,
                        "message": f"Slide {snum} shape {fit['shape_name']!r} normAutofit fontScale={fscale:.0%} collapses font to {eff_pt}pt (< {min_font_pt}pt); condense text instead of shrinking",
                    })
                elif fscale < 0.80:
                    issues.append({
                        "severity": "warning",
                        "code": "norm_autofit_shrink",
                        "slide": snum,
                        "shape": fit["shape_name"],
                        "font_scale": fscale,
                        "effective_min_font_pt": eff_pt,
                        "message": f"Slide {snum} shape {fit['shape_name']!r} uses normAutofit fontScale={fscale:.0%} (effective {eff_pt}pt)",
                    })
            ov_ratio = fit.get("overflow_ratio")
            if ov_ratio is not None and ov_ratio > 1.35:
                if "textbox_overflow" not in slide_issues:
                    slide_issues.append("textbox_overflow")
                if snum not in textbox_overflow_slides:
                    textbox_overflow_slides.append(snum)
                issues.append({
                    "severity": "error",
                    "code": "textbox_overflow",
                    "slide": snum,
                    "shape": fit["shape_name"],
                    "overflow_ratio": ov_ratio,
                    "est_lines": fit.get("est_lines"),
                    "message": f"Slide {snum} shape {fit['shape_name']!r} text height exceeds box height by {ov_ratio:.2f}x (~{fit.get('est_lines')} lines); condense or enlarge box",
                })
            elif ov_ratio is not None and ov_ratio > 1.15:
                issues.append({
                    "severity": "warning",
                    "code": "textbox_overflow_risk",
                    "slide": snum,
                    "shape": fit["shape_name"],
                    "overflow_ratio": ov_ratio,
                    "est_lines": fit.get("est_lines"),
                    "message": f"Slide {snum} shape {fit['shape_name']!r} text is tight ({ov_ratio:.2f}x box height); verify in rendered PNG",
                })

        for pic in slide.get("picture_checks", []):
            if pic.get("broken_ref"):
                if "broken_image_ref" not in slide_issues:
                    slide_issues.append("broken_image_ref")
                issues.append({
                    "severity": "error",
                    "code": "broken_image_ref",
                    "slide": snum,
                    "shape": pic["name"],
                    "target": pic.get("target"),
                    "message": f"Slide {snum} picture {pic['name']!r} references missing media target {pic.get('target')!r}",
                })
                continue
            dist = pic.get("distortion")
            if dist is not None and dist > 1.15:
                if "image_aspect_ratio_distortion" not in slide_issues:
                    slide_issues.append("image_aspect_ratio_distortion")
                if snum not in image_distortion_slides:
                    image_distortion_slides.append(snum)
                issues.append({
                    "severity": "error",
                    "code": "image_aspect_ratio_distortion",
                    "slide": snum,
                    "shape": pic["name"],
                    "target": pic.get("target"),
                    "natural_ratio": pic.get("natural_ratio"),
                    "placed_ratio": pic.get("placed_ratio"),
                    "distortion": dist,
                    "message": f"Slide {snum} picture {pic['name']!r} is stretched/squashed ({dist:.2f}x aspect-ratio distortion; natural={pic.get('natural_ratio')}, placed={pic.get('placed_ratio')})",
                })
            elif dist is not None and dist > 1.08:
                issues.append({
                    "severity": "warning",
                    "code": "image_aspect_ratio_drift",
                    "slide": snum,
                    "shape": pic["name"],
                    "target": pic.get("target"),
                    "distortion": dist,
                    "message": f"Slide {snum} picture {pic['name']!r} has mild aspect-ratio drift ({dist:.2f}x)",
                })
            if pic.get("excessive_crop"):
                issues.append({
                    "severity": "warning",
                    "code": "excessive_image_crop",
                    "slide": snum,
                    "shape": pic["name"],
                    "target": pic.get("target"),
                    "message": f"Slide {snum} picture {pic['name']!r} crops >50% of an axis via srcRect; verify axis labels are intact",
                })

        low_contrast_hits: List[Dict[str, Any]] = []
        for sample in slide.get("contrast_samples", []):
            sz = sample.get("font_pt")
            is_large = (sz is not None and sz >= 18.0) or (sz is not None and sz >= 14.0 and sample.get("bold"))
            req_ratio = min(min_contrast, 3.0) if is_large else min_contrast
            if sample["ratio"] < req_ratio:
                low_contrast_hits.append({**sample, "required_ratio": req_ratio})
        slide["low_contrast_hits"] = low_contrast_hits
        if low_contrast_hits:
            slide_issues.append("low_contrast")
            low_contrast_slides.append(snum)
            worst = min(low_contrast_hits, key=lambda h: h["ratio"])
            issues.append({
                "severity": "error",
                "code": "low_contrast",
                "slide": snum,
                "worst_ratio": worst["ratio"],
                "fg": worst["fg"],
                "bg": worst["bg"],
                "required_ratio": worst["required_ratio"],
                "message": f"Slide {snum} has low text contrast {worst['ratio']}:1 ({worst['fg']} on {worst['bg']}, min {worst['required_ratio']}:1)",
            })

        placeholder_hits = _find_placeholders(slide["visible_text"])
        footer_placeholder_hits = _find_placeholders(slide.get("footer_text", ""))
        notes_placeholder_hits = _find_placeholders(slide["speaker_notes"])
        all_ph_hits = (
            placeholder_hits
            + [{"kind": f"footer_{h['kind']}", "match": h["match"]} for h in footer_placeholder_hits]
            + [{"kind": f"notes_{h['kind']}", "match": h["match"]} for h in notes_placeholder_hits]
        )
        slide["placeholder_hits"] = all_ph_hits
        if all_ph_hits:
            slide_issues.append("placeholder_text")
            found_tokens = ", ".join(sorted({h["match"] for h in all_ph_hits}))
            issues.append({"severity": "error", "code": "placeholder_text", "slide": snum, "message": f"Slide {snum} contains placeholder text: {found_tokens}"})

        slide["flags"] = slide_issues

    duplicate_title_slides: List[int] = []
    for norm_title, snums in title_map.items():
        if len(snums) > 1:
            duplicate_title_slides.extend(snums)
            issues.append({"severity": "error", "code": "duplicate_slide_title", "slide": snums[0], "slides": snums, "title": norm_title, "message": f"Duplicate slide title {norm_title!r} shared by slides {snums}"})

    slides_with_notes = sum(1 for s in deck["slides"] if s["has_speaker_notes"])
    missing_notes_slides = [s["slide_number"] for s in deck["slides"] if not s["has_speaker_notes"]]
    notes_coverage = (slides_with_notes / deck["slide_count"]) if deck["slide_count"] > 0 else 1.0
    if deck["slide_count"] > 0 and notes_coverage < min_notes_coverage:
        issues.append({
            "severity": "error",
            "code": "low_speaker_notes_coverage",
            "slide": None,
            "coverage": round(notes_coverage, 3),
            "required_coverage": min_notes_coverage,
            "missing_notes_slides": missing_notes_slides,
            "message": f"Speaker-note coverage is {slides_with_notes}/{deck['slide_count']} ({notes_coverage:.0%} < {min_notes_coverage:.0%}); missing on slides {missing_notes_slides}",
        })

    preview_check: Optional[Dict[str, Any]] = None
    if preview_dir is not None:
        preview_check, preview_issues = _check_previews(preview_dir, deck["slide_count"])
        issues.extend(preview_issues)

    for slide in deck["slides"]:
        slide.pop("contrast_samples", None)
        slide.pop("content_shapes", None)
        slide.pop("textbox_fits", None)
        slide.pop("picture_checks", None)

    errors, warnings = _split_issues(issues)
    return {
        "command": "inspect-pptx",
        "status": "fail" if errors else "pass",
        "pptx_path": deck["pptx_path"],
        "slide_size": slide_size,
        "slide_count": deck["slide_count"],
        "thresholds": {
            "expected_slides": expected_slides,
            "max_slides": max_slides,
            "max_words": max_words,
            "max_chars": max_chars,
            "max_bullets": max_bullets,
            "max_box_chars": max_box_chars,
            "min_font_pt": min_font_pt,
            "min_contrast": min_contrast,
            "min_notes_coverage": min_notes_coverage,
            "overlap_threshold": overlap_threshold,
        },
        "summary": {
            "total_slides": deck["slide_count"],
            "slides_with_notes": slides_with_notes,
            "notes_coverage": round(notes_coverage, 3),
            "missing_notes_slides": missing_notes_slides,
            "total_tables": sum(s["table_count"] for s in deck["slides"]),
            "total_images": sum(s["embedded_image_count"] for s in deck["slides"]),
            "overflow_slides": [s["slide_number"] for s in deck["slides"] if s["overflow_risk"]],
            "out_of_bounds_slides": out_of_bounds_slides,
            "overlap_slides": overlap_slides,
            "small_font_slides": small_font_slides,
            "autofit_collapse_slides": autofit_collapse_slides,
            "textbox_overflow_slides": textbox_overflow_slides,
            "image_distortion_slides": image_distortion_slides,
            "low_contrast_slides": low_contrast_slides,
            "duplicate_title_slides": sorted(set(duplicate_title_slides)),
            "placeholder_slides": [s["slide_number"] for s in deck["slides"] if s["placeholder_hits"]],
            "empty_slides": [s["slide_number"] for s in deck["slides"] if "empty_slide" in s["flags"]],
            "error_count": len(errors),
            "warning_count": len(warnings),
            "issue_count": len(issues),
        },
        "preview_check": preview_check,
        "errors": errors,
        "warnings": warnings,
        "issues": issues,
        "slides": deck["slides"],
    }


def _parse_slide_spec(spec: Optional[str]) -> Optional[Set[int]]:
    if spec is None or not spec.strip():
        return None
    allowed: Set[int] = set()
    for part in spec.split(","):
        tok = part.strip()
        if not tok:
            continue
        if "-" in tok:
            bounds = tok.split("-", 1)
            start, end = int(bounds[0].strip()), int(bounds[1].strip())
            if start <= 0 or end < start:
                raise ValueError(f"Invalid slide range: {tok!r}")
            allowed.update(range(start, end + 1))
        else:
            val = int(tok)
            if val <= 0:
                raise ValueError(f"Slide number must be >= 1, got {val}")
            allowed.add(val)
    return allowed


def diff_deck(
    before_path: Path,
    after_path: Path,
    allowed_slides_spec: Optional[str] = None,
    allow_slide_count_change: bool = False,
    allow_master_change: bool = False,
    backup_path: Optional[Path] = None,
) -> Dict[str, Any]:
    before = parse_pptx(before_path)
    after = parse_pptx(after_path)
    allowed_slides = _parse_slide_spec(allowed_slides_spec)
    issues: List[Dict[str, Any]] = []

    backup_check: Optional[Dict[str, Any]] = None
    backup_preserved = True
    if backup_path is not None:
        orig_sha = before["file_sha256"]
        if not backup_path.exists() or not backup_path.is_file():
            backup_preserved = False
            backup_check = {
                "backup_path": str(backup_path),
                "original_sha256": orig_sha,
                "backup_sha256": None,
                "backup_sha256_matches_original": False,
            }
            issues.append({
                "severity": "error",
                "code": "backup_missing",
                "slide": None,
                "backup_path": str(backup_path),
                "message": f"Backup PPTX file does not exist: {backup_path}",
            })
        else:
            bkp_sha = _file_sha256(backup_path)
            matches = bkp_sha == orig_sha
            backup_preserved = matches
            backup_check = {
                "backup_path": str(backup_path),
                "original_sha256": orig_sha,
                "backup_sha256": bkp_sha,
                "backup_sha256_matches_original": matches,
            }
            if not matches:
                issues.append({
                    "severity": "error",
                    "code": "backup_sha256_mismatch",
                    "slide": None,
                    "original_sha256": orig_sha,
                    "backup_sha256": bkp_sha,
                    "message": f"Backup PPTX SHA-256 ({bkp_sha}) does not match original ({orig_sha})",
                })

    slide_count_preserved = before["slide_count"] == after["slide_count"]
    slide_size_preserved = before.get("slide_size") == after.get("slide_size")
    master_preserved = before.get("master_hashes") == after.get("master_hashes")
    theme_preserved = before.get("theme_hashes") == after.get("theme_hashes")

    if not slide_count_preserved and not allow_slide_count_change:
        issues.append({
            "severity": "error",
            "code": "slide_count_changed",
            "slide": None,
            "before_count": before["slide_count"],
            "after_count": after["slide_count"],
            "message": f"Slide count changed from {before['slide_count']} to {after['slide_count']} without --allow-slide-count-change",
        })

    if not slide_size_preserved and not allow_master_change:
        issues.append({
            "severity": "error",
            "code": "slide_size_changed",
            "slide": None,
            "before_size": before.get("slide_size"),
            "after_size": after.get("slide_size"),
            "message": f"Slide canvas dimensions changed from {before.get('slide_size')} to {after.get('slide_size')}",
        })

    if (not master_preserved or not theme_preserved) and not allow_master_change:
        issues.append({
            "severity": "error",
            "code": "master_or_theme_mutated",
            "slide": None,
            "master_preserved": master_preserved,
            "theme_preserved": theme_preserved,
            "message": "Slide master or theme XML was modified during surgical edit (pass --allow-master-change if intentional)",
        })

    per_slide_diff: List[Dict[str, Any]] = []
    changed_slides: List[int] = []
    unchanged_slides: List[int] = []
    untouched_violations: List[int] = []
    untouched_notes_violations: List[int] = []

    common_n = min(before["slide_count"], after["slide_count"])
    for idx in range(common_n):
        s_before = before["slides"][idx]
        s_after = after["slides"][idx]
        snum = idx + 1
        changed_fields: List[str] = []
        for field in ("title", "visible_text", "footer_text", "speaker_notes", "layout_target", "table_count", "embedded_image_count"):
            if s_before.get(field) != s_after.get(field):
                changed_fields.append(field)
        xml_changed = s_before.get("slide_xml_sha256") != s_after.get("slide_xml_sha256")
        notes_xml_changed = s_before.get("notes_xml_sha256") != s_after.get("notes_xml_sha256")
        if xml_changed and not any(f != "speaker_notes" for f in changed_fields):
            changed_fields.append("xml_structure")
        if notes_xml_changed and "notes_xml" not in changed_fields:
            changed_fields.append("notes_xml")
        is_changed = bool(changed_fields)
        if is_changed:
            changed_slides.append(snum)
            if allowed_slides is not None and snum not in allowed_slides:
                untouched_violations.append(snum)
                slide_only_changes = [f for f in changed_fields if f not in {"speaker_notes", "notes_xml"}]
                if xml_changed or slide_only_changes:
                    issues.append({
                        "severity": "error",
                        "code": "untouched_slide_modified",
                        "slide": snum,
                        "changed_fields": changed_fields,
                        "message": f"Untouched slide {snum} was modified (fields: {changed_fields}); allowed_slides={sorted(allowed_slides)}",
                    })
                if notes_xml_changed:
                    untouched_notes_violations.append(snum)
                    issues.append({
                        "severity": "error",
                        "code": "untouched_notes_modified",
                        "slide": snum,
                        "part": s_after.get("notes_part") or s_before.get("notes_part"),
                        "message": f"Untouched slide {snum} notesSlide XML was modified; allowed_slides={sorted(allowed_slides)}",
                    })
        else:
            unchanged_slides.append(snum)

        per_slide_diff.append({
            "slide_number": snum,
            "status": "modified" if is_changed else "unchanged",
            "allowed_to_change": None if allowed_slides is None else (snum in allowed_slides),
            "changed_fields": changed_fields,
            "before_title": s_before["title"],
            "after_title": s_after["title"],
        })

    for idx in range(common_n, after["slide_count"]):
        s_after = after["slides"][idx]
        snum = idx + 1
        changed_slides.append(snum)
        per_slide_diff.append({
            "slide_number": snum,
            "status": "added",
            "allowed_to_change": None if allowed_slides is None else (snum in allowed_slides),
            "changed_fields": ["slide_added"],
            "before_title": None,
            "after_title": s_after["title"],
        })

    for idx in range(common_n, before["slide_count"]):
        s_before = before["slides"][idx]
        snum = idx + 1
        changed_slides.append(snum)
        per_slide_diff.append({
            "slide_number": snum,
            "status": "removed",
            "allowed_to_change": None if allowed_slides is None else (snum in allowed_slides),
            "changed_fields": ["slide_removed"],
            "before_title": s_before["title"],
            "after_title": None,
        })

    if allowed_slides is not None and not any(s in allowed_slides for s in changed_slides):
        issues.append({
            "severity": "warning",
            "code": "no_target_slide_changed",
            "slide": None,
            "allowed_slides": sorted(allowed_slides),
            "message": f"None of the target allowed slides {sorted(allowed_slides)} showed any modification",
        })

    errors, warnings = _split_issues(issues)
    return {
        "command": "diff-deck",
        "status": "fail" if errors else "pass",
        "before_path": str(before_path),
        "after_path": str(after_path),
        "allowed_slides": sorted(allowed_slides) if allowed_slides is not None else None,
        "preservation": {
            "slide_count_preserved": slide_count_preserved,
            "slide_size_preserved": slide_size_preserved,
            "master_preserved": master_preserved,
            "theme_preserved": theme_preserved,
            "untouched_slides_preserved": len(untouched_violations) == 0,
            "untouched_notes_preserved": len(untouched_notes_violations) == 0,
            "backup_preserved": backup_preserved,
        },
        "backup_check": backup_check,
        "summary": {
            "before_slide_count": before["slide_count"],
            "after_slide_count": after["slide_count"],
            "changed_slides": changed_slides,
            "unchanged_slides": unchanged_slides,
            "untouched_violations": untouched_violations,
            "untouched_notes_violations": untouched_notes_violations,
            "error_count": len(errors),
            "warning_count": len(warnings),
            "issue_count": len(issues),
        },
        "per_slide_diff": per_slide_diff,
        "errors": errors,
        "warnings": warnings,
        "issues": issues,
    }


def _extract_numeric_tokens(text: str, strip_structural: bool = True) -> List[Dict[str, Any]]:
    if not text:
        return []
    cleaned_lines = [LEADING_LIST_NUM_RE.sub("", line) if strip_structural else line for line in text.splitlines()]
    cleaned = "\n".join(cleaned_lines)
    if strip_structural:
        cleaned = STRUCTURAL_REF_RE.sub(" ", cleaned)
        cleaned = CITATION_YEAR_RE.sub(" ", cleaned)

    tokens: List[Dict[str, Any]] = []
    for match in NUMERIC_TOKEN_RE.finditer(cleaned):
        raw_num = match.group(1)
        pct = match.group(2) or ""
        try:
            value = float(raw_num.replace(",", ""))
        except ValueError:
            continue
        tokens.append({"raw": f"{raw_num}{pct}", "value": value, "is_percent": bool(pct)})
    return tokens


def _values_match(a: float, b: float, tolerance: float) -> bool:
    return math.isclose(a, b, rel_tol=tolerance, abs_tol=max(tolerance, 1e-9))


def _has_valid_locator(entry: Dict[str, Any]) -> bool:
    for key in ("source", "locator", "source_locator", "sources", "evidence_locator"):
        val = entry.get(key)
        if isinstance(val, str):
            stripped = val.strip()
            if stripped and not _find_placeholders(stripped) and stripped.lower() not in {"none", "null", "n/a", "unknown"}:
                return True
        elif isinstance(val, dict):
            if any(v is not None and str(v).strip() and not _find_placeholders(str(v)) for v in val.values()):
                return True
        elif isinstance(val, list) and val:
            if any(
                (isinstance(item, str) and item.strip() and not _find_placeholders(item))
                or (isinstance(item, dict) and any(str(v).strip() for v in item.values() if v is not None))
                for item in val
            ):
                return True
    return False


def _extract_locator_components(entry: Dict[str, Any]) -> List[Tuple[str, str, re.Pattern[str]]]:
    raw_strings: List[str] = []
    seen: Set[Tuple[str, str]] = set()
    components: List[Tuple[str, str, re.Pattern[str]]] = []

    def _add(kind: str, val: str) -> None:
        norm = val.strip().lower()
        if not norm or (kind, norm) in seen:
            return
        seen.add((kind, norm))
        esc = re.escape(norm)
        if kind == "page":
            components.append((kind, f"Page {norm}", re.compile(rf"(?:\b(?:pages?|pg)\.?\s*#?\s*{esc}\b|\bpp?\.\s*{esc}\b|#page={esc}\b)", re.IGNORECASE)))
        elif kind == "table":
            components.append((kind, f"Table {norm}", re.compile(rf"\b(?:table|tab)\.?\s*{esc}\b", re.IGNORECASE)))
        elif kind == "figure":
            components.append((kind, f"Fig. {norm}", re.compile(rf"\bfig(?:ure)?\.?\s*{esc}\b", re.IGNORECASE)))
        elif kind == "section":
            components.append((kind, f"Section {norm}", re.compile(rf"\bsec(?:tion)?\.?\s*{esc}\b", re.IGNORECASE)))

    def _collect(obj: Any) -> None:
        if isinstance(obj, str):
            raw_strings.append(obj)
        elif isinstance(obj, list):
            for item in obj:
                _collect(item)
        elif isinstance(obj, dict):
            for k, v in obj.items():
                if v is None:
                    continue
                kl, sv = k.lower(), str(v).strip()
                if kl == "page" and re.fullmatch(r"\d+", sv):
                    _add("page", sv)
                elif kl == "table" and re.fullmatch(r"(?:table\s*)?\d+[a-z]?", sv, re.IGNORECASE):
                    _add("table", re.sub(r"(?i)^(?:table|tab)\.?\s*", "", sv))
                elif kl in {"figure", "fig"} and re.fullmatch(r"(?:fig(?:ure)?\.?\s*)?\d+[a-z]?", sv, re.IGNORECASE):
                    _add("figure", re.sub(r"(?i)^fig(?:ure)?\.?\s*", "", sv))
                elif kl in {"section", "sec"} and re.fullmatch(r"(?:sec(?:tion)?\.?\s*)?\d+(?:\.\d+)*", sv, re.IGNORECASE):
                    _add("section", re.sub(r"(?i)^sec(?:tion)?\.?\s*", "", sv))
                else:
                    _collect(v)

    for key in ("source", "locator", "source_locator", "sources", "evidence_locator"):
        if key in entry:
            _collect(entry[key])

    for text in raw_strings:
        for m in LOC_PAGE_RE.finditer(text):
            _add("page", m.group(1))
        for m in LOC_TABLE_RE.finditer(text):
            _add("table", m.group(1))
        for m in LOC_FIGURE_RE.finditer(text):
            _add("figure", m.group(1))
        for m in LOC_SECTION_RE.finditer(text):
            _add("section", m.group(1))

    return components


def _parse_metric_items(raw_metrics: Any) -> List[Dict[str, Any]]:
    items: List[Dict[str, Any]] = []
    if isinstance(raw_metrics, dict):
        for label, val in raw_metrics.items():
            if isinstance(val, (int, float)) and not isinstance(val, bool):
                items.append({"label": str(label), "value": float(val), "raw": str(val)})
            elif isinstance(val, str):
                for tok in _extract_numeric_tokens(val, strip_structural=False):
                    items.append({"label": str(label), "value": tok["value"], "raw": tok["raw"]})
            elif isinstance(val, dict) and "value" in val:
                v = val["value"]
                if isinstance(v, (int, float)) and not isinstance(v, bool):
                    items.append({"label": str(label), "value": float(v), "raw": str(val.get("text", v))})
                elif isinstance(v, str):
                    for tok in _extract_numeric_tokens(v, strip_structural=False):
                        items.append({"label": str(label), "value": tok["value"], "raw": tok["raw"]})
    elif isinstance(raw_metrics, list):
        for idx, entry in enumerate(raw_metrics):
            if isinstance(entry, (int, float)) and not isinstance(entry, bool):
                items.append({"label": f"metric_{idx + 1}", "value": float(entry), "raw": str(entry)})
            elif isinstance(entry, str):
                for tok in _extract_numeric_tokens(entry, strip_structural=False):
                    items.append({"label": f"metric_{idx + 1}", "value": tok["value"], "raw": tok["raw"]})
            elif isinstance(entry, dict):
                label = str(entry.get("label") or entry.get("name") or f"metric_{idx + 1}")
                if "value" in entry and isinstance(entry["value"], (int, float)) and not isinstance(entry["value"], bool):
                    items.append({"label": label, "value": float(entry["value"]), "raw": str(entry.get("text", entry["value"]))})
                elif "value" in entry and isinstance(entry["value"], str):
                    for tok in _extract_numeric_tokens(entry["value"], strip_structural=False):
                        items.append({"label": label, "value": tok["value"], "raw": tok["raw"]})
                elif "text" in entry and isinstance(entry["text"], str):
                    for tok in _extract_numeric_tokens(entry["text"], strip_structural=False):
                        items.append({"label": label, "value": tok["value"], "raw": tok["raw"]})
    return items


def verify_grounding(
    pptx_path: Path,
    evidence_path: Path,
    tolerance: float = 1e-6,
    require_on_slide_locators: bool = True,
) -> Dict[str, Any]:
    deck = parse_pptx(pptx_path)
    if not evidence_path.exists():
        raise FileNotFoundError(f"Evidence JSON not found: {evidence_path}")
    evidence = json.loads(evidence_path.read_text(encoding="utf-8"))

    entries: List[Dict[str, Any]] = []
    global_metrics: List[Dict[str, Any]] = []
    if isinstance(evidence, list):
        entries = [e for e in evidence if isinstance(e, dict)]
    elif isinstance(evidence, dict):
        if isinstance(evidence.get("slides"), list):
            entries.extend(e for e in evidence["slides"] if isinstance(e, dict))
        if isinstance(evidence.get("claims"), list):
            entries.extend(e for e in evidence["claims"] if isinstance(e, dict))
        for key in ("metrics", "values", "numbers"):
            if key in evidence:
                global_metrics.extend(_parse_metric_items(evidence[key]))
    else:
        raise ValueError("Evidence JSON must be an object or list of slide/claim entries")

    slides_by_num = {s["slide_number"]: s for s in deck["slides"]}
    slide_tokens = {s["slide_number"]: _extract_numeric_tokens(s["visible_text"], strip_structural=True) for s in deck["slides"]}

    issues: List[Dict[str, Any]] = []
    grounded_by_slide: Dict[int, List[float]] = {num: [] for num in slides_by_num}
    global_grounded_values: List[float] = [m["value"] for m in global_metrics]
    mapped_slides: Set[int] = set()
    missing_on_slide_locator_slides: List[int] = []

    if not entries and not global_metrics:
        issues.append({"severity": "error", "code": "empty_evidence", "slide": None, "message": "Evidence JSON contains no slide entries, claims, or metrics"})

    for idx, entry in enumerate(entries, start=1):
        slide_num = entry.get("slide", entry.get("page"))
        if slide_num is not None:
            if not isinstance(slide_num, int) or slide_num not in slides_by_num:
                issues.append({"severity": "error", "code": "invalid_slide_reference", "slide": slide_num if isinstance(slide_num, int) else None, "message": f"Evidence entry #{idx} references nonexistent slide {slide_num}"})
                continue
            mapped_slides.add(slide_num)

        if not _has_valid_locator(entry):
            issues.append({"severity": "error", "code": "missing_source_locator", "slide": slide_num, "message": f"Evidence entry #{idx} (slide {slide_num}) is missing a valid source locator"})
        elif require_on_slide_locators and slide_num is not None:
            components = _extract_locator_components(entry)
            if components:
                slide_obj = slides_by_num[slide_num]
                on_slide_text = f"{slide_obj['visible_text']}\n{slide_obj.get('footer_text', '')}".strip()
                notes_text = slide_obj.get("speaker_notes", "")
                missing_labels = [label for _k, label, pat in components if not pat.search(on_slide_text)]
                notes_only_labels = [label for _k, label, pat in components if not pat.search(on_slide_text) and pat.search(notes_text)]
                if missing_labels:
                    missing_on_slide_locator_slides.append(slide_num)
                    notes_hint = f" (found only in speaker notes: {notes_only_labels})" if notes_only_labels else ""
                    issues.append({
                        "severity": "error",
                        "code": "missing_on_slide_locator",
                        "slide": slide_num,
                        "missing_locators": missing_labels,
                        "present_in_notes_only": notes_only_labels,
                        "message": f"Slide {slide_num} missing full on-slide/footer source locator(s): {missing_labels}{notes_hint}",
                    })

        entry_metrics: List[Dict[str, Any]] = []
        for key in ("metrics", "values", "numbers"):
            if key in entry:
                entry_metrics.extend(_parse_metric_items(entry[key]))

        text_grounded: List[float] = []
        for key in ("claim", "quote", "evidence_text", "text", "notes"):
            val = entry.get(key)
            if isinstance(val, str):
                text_grounded.extend(t["value"] for t in _extract_numeric_tokens(val, strip_structural=True))

        target_values = [m["value"] for m in entry_metrics] + text_grounded
        if slide_num is not None:
            grounded_by_slide[slide_num].extend(target_values)
        else:
            global_grounded_values.extend(target_values)

        for metric in entry_metrics:
            expected_val = metric["value"]
            if slide_num is not None:
                observed_toks = slide_tokens[slide_num]
                if not any(_values_match(expected_val, tok["value"], tolerance) for tok in observed_toks):
                    issues.append({
                        "severity": "error",
                        "code": "metric_mismatch",
                        "slide": slide_num,
                        "metric": metric["label"],
                        "expected": metric["raw"],
                        "observed_numbers": [t["raw"] for t in observed_toks],
                        "message": f"Slide {slide_num} missing or mismatched metric '{metric['label']}': expected {metric['raw']}",
                    })
            else:
                all_toks = [tok for toks in slide_tokens.values() for tok in toks]
                if not any(_values_match(expected_val, tok["value"], tolerance) for tok in all_toks):
                    issues.append({
                        "severity": "error",
                        "code": "metric_mismatch",
                        "slide": None,
                        "metric": metric["label"],
                        "expected": metric["raw"],
                        "message": f"Deck does not contain expected global metric '{metric['label']}': {metric['raw']}",
                    })

    ungrounded_claims: List[Dict[str, Any]] = []
    for slide_num, toks in slide_tokens.items():
        allowed_vals = grounded_by_slide.get(slide_num, []) + global_grounded_values
        for tok in toks:
            if not any(_values_match(tok["value"], gv, tolerance) for gv in allowed_vals):
                item = {
                    "severity": "error",
                    "code": "ungrounded_numeric_claim",
                    "slide": slide_num,
                    "observed": tok["raw"],
                    "message": f"Slide {slide_num} cites numeric value '{tok['raw']}' not grounded in evidence JSON",
                }
                ungrounded_claims.append(item)
                issues.append(item)

    errors, warnings = _split_issues(issues)
    return {
        "command": "verify-grounding",
        "status": "fail" if errors else "pass",
        "pptx_path": str(pptx_path),
        "evidence_path": str(evidence_path),
        "summary": {
            "total_slides": deck["slide_count"],
            "mapped_slides": sorted(mapped_slides),
            "evidence_entries": len(entries),
            "missing_on_slide_locator_slides": sorted(set(missing_on_slide_locator_slides)),
            "ungrounded_count": len(ungrounded_claims),
            "error_count": len(errors),
            "warning_count": len(warnings),
            "issue_count": len(issues),
        },
        "errors": errors,
        "warnings": warnings,
        "issues": issues,
    }


def _collect_string_paths(obj: Any) -> List[str]:
    found: List[str] = []
    if isinstance(obj, str):
        if obj.strip():
            found.append(obj.strip())
    elif isinstance(obj, list):
        for item in obj:
            found.extend(_collect_string_paths(item))
    elif isinstance(obj, dict):
        for val in obj.values():
            found.extend(_collect_string_paths(val))
    return found


def _verify_optional_sha256(obj: Any, base_dir: Optional[Path], issues: List[Dict[str, Any]]) -> None:
    if isinstance(obj, list):
        for item in obj:
            _verify_optional_sha256(item, base_dir, issues)
        return
    if not isinstance(obj, dict):
        return
    declared = obj.get("sha256")
    if isinstance(declared, str) and declared.strip():
        raw_path = obj.get("path") or obj.get("file") or obj.get("source")
        if isinstance(raw_path, str) and raw_path.strip():
            clean_path = raw_path.strip().split("#", 1)[0]
            ref_path = Path(clean_path)
            resolved = ref_path if ref_path.is_absolute() else ((base_dir / ref_path) if base_dir else ref_path)
            if resolved.exists() and resolved.is_file():
                actual = hashlib.sha256(resolved.read_bytes()).hexdigest().lower()
                if actual != declared.strip().lower():
                    issues.append({
                        "severity": "error",
                        "code": "sha256_mismatch",
                        "path": str(resolved),
                        "expected_sha256": declared.strip().lower(),
                        "actual_sha256": actual,
                        "message": f"SHA-256 mismatch for {resolved}: expected {declared.strip().lower()}, got {actual}",
                    })
    for val in obj.values():
        if isinstance(val, (dict, list)):
            _verify_optional_sha256(val, base_dir, issues)


def verify_result(result_path: Path, base_dir: Optional[Path] = None) -> Dict[str, Any]:
    if not result_path.exists():
        raise FileNotFoundError(f"Result JSON not found: {result_path}")
    data = json.loads(result_path.read_text(encoding="utf-8"))
    if not isinstance(data, dict):
        raise ValueError("result.json top-level value must be a JSON object")

    issues: List[Dict[str, Any]] = []
    case_id = data.get("case_id")
    if not isinstance(case_id, str) or not case_id.strip():
        issues.append({"severity": "error", "code": "missing_case_id", "message": "Field 'case_id' must be a non-empty string"})

    status_val = data.get("status")
    if not isinstance(status_val, str) or status_val not in ALLOWED_STATUSES:
        issues.append({"severity": "error", "code": "invalid_status", "message": f"Field 'status' must be one of {sorted(ALLOWED_STATUSES)}, got {status_val!r}"})

    sources = data.get("sources")
    if not isinstance(sources, list):
        issues.append({"severity": "error", "code": "missing_sources", "message": "Field 'sources' must be a list"})
    else:
        if status_val in {"completed", "partial"} and len(sources) == 0:
            issues.append({"severity": "error", "code": "empty_sources", "message": "Field 'sources' must be non-empty when status is completed or partial"})
        for idx, src in enumerate(sources, start=1):
            valid_str = isinstance(src, str) and bool(src.strip())
            valid_dict = isinstance(src, dict) and any(str(v).strip() for v in src.values() if v is not None)
            if not (valid_str or valid_dict):
                issues.append({"severity": "error", "code": "invalid_source_entry", "message": f"Source entry #{idx} is empty or invalid"})

    uncertainties = data.get("uncertainties")
    if not isinstance(uncertainties, list):
        issues.append({"severity": "error", "code": "missing_uncertainties", "message": "Field 'uncertainties' must be a list (use [] if none on a completed run)"})
    else:
        for idx, unc in enumerate(uncertainties, start=1):
            valid_str = isinstance(unc, str) and bool(unc.strip())
            valid_dict = isinstance(unc, dict) and any(str(v).strip() for v in unc.values() if v is not None)
            if not (valid_str or valid_dict):
                issues.append({"severity": "error", "code": "invalid_uncertainty_entry", "message": f"Uncertainty entry #{idx} is empty or invalid"})
        if status_val == "partial" and len(uncertainties) == 0:
            issues.append({"severity": "error", "code": "partial_without_uncertainties", "message": "When status is 'partial', 'uncertainties' must be non-empty and state concrete limits"})

    _verify_optional_sha256(data, base_dir, issues)

    candidate_paths: List[str] = []
    for key, val in data.items():
        if key == "sources":
            continue
        kl = key.lower()
        if key in PREVIEW_CONTAINER_KEYS or any(tok in kl for tok in ("preview", "artifact", "render", "output", "deliverable", "deck", "pptx", "pdf", "png", "slide")):
            candidate_paths.extend(_collect_string_paths(val))

    preview_refs = sorted({p for p in candidate_paths if p.lower().endswith((".pdf", ".png"))})
    pptx_refs = sorted({p for p in candidate_paths if p.lower().endswith(".pptx")})

    if status_val == "completed" and not preview_refs:
        issues.append({"severity": "error", "code": "missing_preview_artifacts", "message": "result.json must reference at least one rendered .pdf or .png preview artifact when status is 'completed'"})
    elif status_val == "partial" and not preview_refs:
        issues.append({"severity": "warning", "code": "missing_preview_artifacts_partial", "message": "Partial result has no rendered .pdf or .png preview references; ensure gap is explained in uncertainties"})

    if base_dir is not None:
        for ref in preview_refs + pptx_refs:
            ref_path = Path(ref)
            resolved = ref_path if ref_path.is_absolute() else (base_dir / ref_path)
            if not resolved.exists() or resolved.stat().st_size == 0:
                issues.append({"severity": "error", "code": "missing_referenced_file", "message": f"Referenced artifact does not exist or is empty: {resolved}"})

    errors, warnings = _split_issues(issues)
    return {
        "command": "verify-result",
        "status": "fail" if errors else "pass",
        "result_path": str(result_path),
        "case_id": case_id,
        "reported_status": status_val,
        "preview_references": preview_refs,
        "pptx_references": pptx_refs,
        "error_count": len(errors),
        "warning_count": len(warnings),
        "issue_count": len(issues),
        "errors": errors,
        "warnings": warnings,
        "issues": issues,
    }


def audit_deck(
    pptx_path: Path,
    preview_dir: Optional[Path] = None,
    expected_slides: Optional[int] = None,
    max_slides: Optional[int] = None,
    max_words: int = 120,
    max_chars: int = 600,
    max_bullets: int = 6,
    max_box_chars: int = 450,
    min_font_pt: float = 12.0,
    min_contrast: float = 4.5,
    min_notes_coverage: float = 0.8,
    before_path: Optional[Path] = None,
    backup_path: Optional[Path] = None,
    allowed_slides_spec: Optional[str] = None,
    allow_slide_count_change: bool = False,
    allow_master_change: bool = False,
    evidence_path: Optional[Path] = None,
    tolerance: float = 1e-6,
    require_on_slide_locators: bool = True,
    result_path: Optional[Path] = None,
    base_dir: Optional[Path] = None,
) -> Dict[str, Any]:
    """Single-pass non-blocking audit combining inspect-pptx with optional diff, grounding, and result checks."""
    inspect_report = inspect_pptx(
        pptx_path=pptx_path,
        preview_dir=preview_dir,
        expected_slides=expected_slides,
        max_slides=max_slides,
        max_words=max_words,
        max_chars=max_chars,
        max_bullets=max_bullets,
        max_box_chars=max_box_chars,
        min_font_pt=min_font_pt,
        min_contrast=min_contrast,
        min_notes_coverage=min_notes_coverage,
    )
    sections: Dict[str, Any] = {"inspect_pptx": inspect_report}
    all_issues: List[Dict[str, Any]] = [
        {"section": "inspect_pptx", **item} for item in inspect_report.get("issues", [])
    ]

    if before_path is not None:
        diff_report = diff_deck(
            before_path=before_path,
            after_path=pptx_path,
            allowed_slides_spec=allowed_slides_spec,
            allow_slide_count_change=allow_slide_count_change,
            allow_master_change=allow_master_change,
            backup_path=backup_path,
        )
        sections["diff_deck"] = diff_report
        all_issues.extend({"section": "diff_deck", **item} for item in diff_report.get("issues", []))

    if evidence_path is not None:
        ground_report = verify_grounding(
            pptx_path=pptx_path,
            evidence_path=evidence_path,
            tolerance=tolerance,
            require_on_slide_locators=require_on_slide_locators,
        )
        sections["verify_grounding"] = ground_report
        all_issues.extend({"section": "verify_grounding", **item} for item in ground_report.get("issues", []))

    if result_path is not None:
        res_report = verify_result(result_path=result_path, base_dir=base_dir)
        sections["verify_result"] = res_report
        all_issues.extend({"section": "verify_result", **item} for item in res_report.get("issues", []))

    errors, warnings = _split_issues(all_issues)
    return {
        "command": "audit",
        "status": "fail" if errors else "pass",
        "pptx_path": str(pptx_path),
        "sections_run": list(sections.keys()),
        "summary": {
            "error_count": len(errors),
            "warning_count": len(warnings),
            "issue_count": len(all_issues),
            "section_statuses": {k: v.get("status") for k, v in sections.items()},
        },
        "errors": errors,
        "warnings": warnings,
        "issues": all_issues,
        "sections": sections,
    }


def _emit(payload: Dict[str, Any], json_out: Optional[Path], strict: bool = False) -> int:
    rendered = json.dumps(payload, ensure_ascii=False, indent=2)
    if json_out is not None:
        json_out.parent.mkdir(parents=True, exist_ok=True)
        json_out.write_text(rendered + "\n", encoding="utf-8")
    print(rendered)
    if not strict:
        return 0
    return 0 if (payload.get("status") == "pass" and not payload.get("errors")) else 1


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description=__doc__)
    sub = parser.add_subparsers(dest="subcommand", required=True)

    p_audit = sub.add_parser("audit", help="Single-pass non-blocking audit combining inspect-pptx with optional diff-deck, verify-grounding, and verify-result")
    p_audit.add_argument("--pptx", type=Path, required=True, help="Path to .pptx file")
    p_audit.add_argument("--preview-dir", type=Path, default=None, help="Directory containing rendered PDF/PNG previews")
    p_audit.add_argument("--expected-slides", type=int, default=None, help="Exact expected slide count")
    p_audit.add_argument("--max-slides", type=int, default=None, help="Maximum allowed slide count")
    p_audit.add_argument("--max-words", type=int, default=120, help="Max visible words per slide")
    p_audit.add_argument("--max-chars", type=int, default=600, help="Max visible characters per slide")
    p_audit.add_argument("--max-bullets", type=int, default=6, help="Max body paragraphs/bullets per slide")
    p_audit.add_argument("--max-box-chars", type=int, default=450, help="Max characters in a single text box")
    p_audit.add_argument("--min-font-pt", type=float, default=12.0, help="Minimum explicit body/table font size in points")
    p_audit.add_argument("--min-contrast", type=float, default=4.5, help="Minimum WCAG contrast ratio")
    p_audit.add_argument("--min-notes-coverage", type=float, default=0.8, help="Minimum fraction of slides with speaker notes")
    p_audit.add_argument("--before", type=Path, default=None, help="Optional starter/previous .pptx for surgical diff check")
    p_audit.add_argument("--backup", type=Path, default=None, help="Optional backup .pptx to verify byte-identical SHA-256 against --before")
    p_audit.add_argument("--allowed-slides", type=str, default=None, help="Comma-separated 1-indexed slide numbers/ranges allowed to change")
    p_audit.add_argument("--allow-slide-count-change", action="store_true", help="Allow slide count to differ between before and after")
    p_audit.add_argument("--allow-master-change", action="store_true", help="Allow slide master, theme, or slide size to change")
    p_audit.add_argument("--evidence", type=Path, default=None, help="Optional evidence JSON for numeric/locator grounding")
    p_audit.add_argument("--tolerance", type=float, default=1e-6, help="Numeric comparison tolerance")
    p_audit.add_argument("--no-require-on-slide-locators", action="store_true", help="Disable on-slide/footer locator visibility check")
    p_audit.add_argument("--result", type=Path, default=None, help="Optional result.json to validate")
    p_audit.add_argument("--base-dir", type=Path, default=None, help="Optional base directory to verify referenced files exist")
    p_audit.add_argument("--strict", action="store_true", help="Exit 1 if any errors are found (default exits 0)")
    p_audit.add_argument("--json-out", type=Path, default=None, help="Optional path to save JSON report")

    p_inspect = sub.add_parser("inspect-pptx", help="Inspect .pptx structure, bounds/overlap, typography, contrast, density, notes, placeholders, and previews")
    p_inspect.add_argument("--pptx", type=Path, required=True, help="Path to .pptx file")
    p_inspect.add_argument("--preview-dir", type=Path, default=None, help="Directory containing rendered PDF/PNG previews")
    p_inspect.add_argument("--expected-slides", type=int, default=None, help="Exact expected slide count")
    p_inspect.add_argument("--max-slides", type=int, default=None, help="Maximum allowed slide count")
    p_inspect.add_argument("--max-words", type=int, default=120, help="Max visible words per slide")
    p_inspect.add_argument("--max-chars", type=int, default=600, help="Max visible characters per slide")
    p_inspect.add_argument("--max-bullets", type=int, default=6, help="Max body paragraphs/bullets per slide")
    p_inspect.add_argument("--max-box-chars", type=int, default=450, help="Max characters in a single text box")
    p_inspect.add_argument("--min-font-pt", type=float, default=12.0, help="Minimum explicit body/table font size in points")
    p_inspect.add_argument("--min-contrast", type=float, default=4.5, help="Minimum WCAG contrast ratio")
    p_inspect.add_argument("--min-notes-coverage", type=float, default=0.8, help="Minimum fraction of slides with speaker notes")
    p_inspect.add_argument("--strict", action="store_true", help="Exit 1 if any errors are found (default exits 0)")
    p_inspect.add_argument("--json-out", type=Path, default=None, help="Optional path to save JSON report")

    p_diff = sub.add_parser("diff-deck", help="Compare starter and edited .pptx to verify untouched slides, slide count, and master/theme preservation")
    p_diff.add_argument("--before", type=Path, required=True, help="Path to starter/previous .pptx")
    p_diff.add_argument("--after", type=Path, required=True, help="Path to edited .pptx")
    p_diff.add_argument("--backup", type=Path, default=None, help="Optional backup .pptx to verify byte-identical SHA-256 against --before")
    p_diff.add_argument("--allowed-slides", type=str, default=None, help="Comma-separated 1-indexed slide numbers/ranges allowed to change (e.g. '2,4-5')")
    p_diff.add_argument("--allow-slide-count-change", action="store_true", help="Allow slide count to differ between before and after")
    p_diff.add_argument("--allow-master-change", action="store_true", help="Allow slide master, theme, or slide size to change")
    p_diff.add_argument("--strict", action="store_true", help="Exit 1 if any errors are found (default exits 0)")
    p_diff.add_argument("--json-out", type=Path, default=None, help="Optional path to save JSON report")

    p_ground = sub.add_parser("verify-grounding", help="Verify slide numeric claims and on-slide/footer source locators against evidence JSON")
    p_ground.add_argument("--pptx", type=Path, required=True, help="Path to .pptx file")
    p_ground.add_argument("--evidence", type=Path, required=True, help="Path to evidence JSON")
    p_ground.add_argument("--tolerance", type=float, default=1e-6, help="Numeric comparison tolerance")
    p_ground.add_argument("--no-require-on-slide-locators", action="store_true", help="Disable on-slide/footer locator visibility check")
    p_ground.add_argument("--strict", action="store_true", help="Exit 1 if any errors are found (default exits 0)")
    p_ground.add_argument("--json-out", type=Path, default=None, help="Optional path to save JSON report")

    p_res = sub.add_parser("verify-result", help="Validate native result.json fields, optional sha256, and preview artifact references")
    p_res.add_argument("--result", type=Path, required=True, help="Path to result.json")
    p_res.add_argument("--base-dir", type=Path, default=None, help="Optional base directory to verify referenced files exist")
    p_res.add_argument("--strict", action="store_true", help="Exit 1 if any errors are found (default exits 0)")
    p_res.add_argument("--json-out", type=Path, default=None, help="Optional path to save JSON report")

    return parser


def main(argv: Optional[Sequence[str]] = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)
    strict = bool(getattr(args, "strict", False))
    try:
        if args.subcommand == "audit":
            report = audit_deck(
                pptx_path=args.pptx,
                preview_dir=args.preview_dir,
                expected_slides=args.expected_slides,
                max_slides=args.max_slides,
                max_words=args.max_words,
                max_chars=args.max_chars,
                max_bullets=args.max_bullets,
                max_box_chars=args.max_box_chars,
                min_font_pt=args.min_font_pt,
                min_contrast=args.min_contrast,
                min_notes_coverage=args.min_notes_coverage,
                before_path=args.before,
                backup_path=args.backup,
                allowed_slides_spec=args.allowed_slides,
                allow_slide_count_change=args.allow_slide_count_change,
                allow_master_change=args.allow_master_change,
                evidence_path=args.evidence,
                tolerance=args.tolerance,
                require_on_slide_locators=not args.no_require_on_slide_locators,
                result_path=args.result,
                base_dir=args.base_dir,
            )
        elif args.subcommand == "inspect-pptx":
            report = inspect_pptx(
                pptx_path=args.pptx,
                preview_dir=args.preview_dir,
                expected_slides=args.expected_slides,
                max_slides=args.max_slides,
                max_words=args.max_words,
                max_chars=args.max_chars,
                max_bullets=args.max_bullets,
                max_box_chars=args.max_box_chars,
                min_font_pt=args.min_font_pt,
                min_contrast=args.min_contrast,
                min_notes_coverage=args.min_notes_coverage,
            )
        elif args.subcommand == "diff-deck":
            report = diff_deck(
                before_path=args.before,
                after_path=args.after,
                allowed_slides_spec=args.allowed_slides,
                allow_slide_count_change=args.allow_slide_count_change,
                allow_master_change=args.allow_master_change,
                backup_path=args.backup,
            )
        elif args.subcommand == "verify-grounding":
            report = verify_grounding(
                pptx_path=args.pptx,
                evidence_path=args.evidence,
                tolerance=args.tolerance,
                require_on_slide_locators=not args.no_require_on_slide_locators,
            )
        elif args.subcommand == "verify-result":
            report = verify_result(result_path=args.result, base_dir=args.base_dir)
        else:
            parser.error(f"Unknown subcommand: {args.subcommand}")
            return 2
        return _emit(report, args.json_out, strict=strict)
    except (OSError, ValueError, ET.ParseError, json.JSONDecodeError) as exc:
        code = "corrupt_pptx" if args.subcommand in {"audit", "inspect-pptx", "diff-deck", "verify-grounding"} and ("PPTX" in str(exc) or isinstance(exc, (ET.ParseError, BadZipFile))) else "input_error"
        err_item = {"severity": "error", "code": code, "slide": None, "message": str(exc)}
        error_payload = {
            "command": args.subcommand,
            "status": "fail",
            "error": str(exc),
            "errors": [err_item],
            "warnings": [],
            "issues": [err_item],
        }
        return _emit(error_payload, getattr(args, "json_out", None), strict=strict)


if __name__ == "__main__":
    raise SystemExit(main())
