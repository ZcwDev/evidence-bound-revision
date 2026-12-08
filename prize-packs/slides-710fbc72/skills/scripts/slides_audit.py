#!/usr/bin/env python3
"""Deterministic OOXML slide inspection, visual/PNG audit, evidence grounding, and result.json audit.

Pure Python 3 standard library implementation (no python-pptx or Pillow required).
Subcommands:
  - inspect-pptx: structural, density, font-size, contrast, title uniqueness, speaker-note coverage,
    placeholder, visible slide-number, internal-artifact-leak, title-grid inset, and rendered
    PDF/PNG integrity/non-blankness checks on a .pptx file
  - verify-grounding: cross-check slide numeric claims and full on-slide/footer source locators
    (page/table/figure/section) against evidence JSON
  - verify-result: validate Harbor result.json contract fields and preview artifact references
"""
from __future__ import annotations

import argparse
import hashlib
import json
import math
import posixpath
import re
import struct
import sys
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
TAG_P_SPPR = f"{{{NS_P}}}spPr"
TAG_P_XFRM = f"{{{NS_P}}}xfrm"
TAG_P_BG = f"{{{NS_P}}}bg"
TAG_P_BGPR = f"{{{NS_P}}}bgPr"
TAG_P_CSLD = f"{{{NS_P}}}cSld"
TAG_P_SLDIDLST = f"{{{NS_P}}}sldIdLst"
TAG_P_SLDID = f"{{{NS_P}}}sldId"
TAG_P_SLDSZ = f"{{{NS_P}}}sldSz"

TAG_A_P = f"{{{NS_A}}}p"
TAG_A_PPR = f"{{{NS_A}}}pPr"
TAG_A_DEFRPR = f"{{{NS_A}}}defRPr"
TAG_A_R = f"{{{NS_A}}}r"
TAG_A_RPR = f"{{{NS_A}}}rPr"
TAG_A_T = f"{{{NS_A}}}t"
TAG_A_TBL = f"{{{NS_A}}}tbl"
TAG_A_TR = f"{{{NS_A}}}tr"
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

# Visible-page hygiene: internal artifact names and scratch paths must stay out of slide/footer text.
# Real source documents (e.g. lab_report_2026_table2.json) are intentionally NOT matched.
INTERNAL_ARTIFACT_PATTERNS: Tuple[Tuple[str, re.Pattern[str]], ...] = (
    ("internal_evidence_json", re.compile(r"\bevidence\.json\b", re.IGNORECASE)),
    ("internal_result_json", re.compile(r"\bresult\.json\b", re.IGNORECASE)),
    ("internal_slide_plan_json", re.compile(r"\bslide_plan\.json\b", re.IGNORECASE)),
    (
        "internal_audit_json",
        re.compile(r"\b(?:inspect|grounding|render|result|audit)[-_]?(?:report|review|audit)[\w.-]*\.json\b", re.IGNORECASE),
    ),
    ("internal_inputs_path", re.compile(r"(?<![\w/])(?:\.{1,2}/)?inputs?/", re.IGNORECASE)),
    ("internal_work_path", re.compile(r"(?<![\w/])(?:\.{1,2}/)?work/", re.IGNORECASE)),
    ("sandbox_scratch_path", re.compile(r"/app/(?:work|output|input)\b", re.IGNORECASE)),
)

# A standalone visible page number such as "3", "3 / 4", "Slide 3", or "Page 3 of 4".
SLIDE_NUMBER_RE = re.compile(r"^(?:slide|page)?\s*(\d{1,3})(?:\s*(?:/|of)\s*\d{1,3})?$", re.IGNORECASE)

# Matches numbers including signed decimals, comma-grouped numbers, percentages, scientific notation,
# and numbers with attached unit/multiplier suffixes (e.g., 2.4x, 50ms, 3D).
NUMERIC_TOKEN_RE = re.compile(
    r"(?<![A-Za-z0-9_.])([+-]?(?:\d{1,3}(?:,\d{3})+|\d+)(?:\.\d+)?(?:[eE][+-]?\d+)?)\s*(%)?(?![0-9.])"
)
# Reference labels such as "Fig. 2", "Figure 3a", "Table 1", "Section 4.2", "Page 6", "p. 6", "#page=6"
# Note: requires a dot after single "p." so p-values ("p = 0.05", "p < 0.01") are NOT stripped.
STRUCTURAL_REF_RE = re.compile(
    r"(?:#page=\d+(?:\s*[-–]\s*\d+)?|"
    r"\b(?:fig(?:ure)?|table|tab|section|sec|slide|eq(?:uation)?|panel|appendix|ref(?:erence)?|pages?|pg)\.?\s*\d+(?:\.\d+)?[a-z]?(?:\s*[-–]\s*\d+)?\b|"
    r"\bpp?\.\s*\d+(?:\s*[-–]\s*\d+)?\b)",
    re.IGNORECASE,
)
# Parenthesized citation years like "(2024)" or "(Smith et al., 2023)"
CITATION_YEAR_RE = re.compile(r"\([^)]*\b(?:19|20)\d{2}[a-z]?\b[^)]*\)")
LEADING_LIST_NUM_RE = re.compile(r"^\s*\d+[.)]\s+")

# Structured locator extractors for evidence -> on-slide/footer verification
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


def _extract_text_left_inset_emu(tx_body: Optional[ET.Element]) -> int:
    """Return the DrawingML left inset (lIns); default is 0.1 in = 91440 EMU."""
    if tx_body is None:
        return 91440
    body_pr = tx_body.find(f"{{{NS_A}}}bodyPr")
    if body_pr is None:
        return 91440
    raw = body_pr.attrib.get("lIns")
    if raw is None:
        return 91440
    try:
        value = int(raw)
    except ValueError:
        return 91440
    return max(value, 0)


def _extract_solid_fill_color(container: Optional[ET.Element]) -> Optional[str]:
    """Return 6-hex uppercase RGB string for <a:solidFill><a:srgbClr>, 'SCHEME' for schemeClr, or None."""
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
    """Resolve slide background hex RGB from slide -> layout -> master -> default FFFFFF.

    Returns None when a theme schemeClr background is explicitly used (cannot evaluate RGB without theme map).
    """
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
    """Extract explicit run font sizes (pt) and explicit (fg, bg, ratio, font_pt, bold, text) samples."""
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
    """Extract bounding boxes of visible content shapes (textboxes, images, tables/charts)."""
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


def parse_pptx(pptx_path: Path) -> Dict[str, Any]:
    if not pptx_path.exists():
        raise FileNotFoundError(f"PPTX file not found: {pptx_path}")
    try:
        archive = ZipFile(pptx_path, "r")
    except BadZipFile as exc:
        raise ValueError(f"Invalid PPTX ZIP archive: {pptx_path}") from exc

    part_bg_cache: Dict[str, Optional[str]] = {}
    with archive:
        slide_size = _extract_slide_size(archive)
        slide_parts = _ordered_slide_parts(archive)
        slides: List[Dict[str, Any]] = []
        for idx, part in enumerate(slide_parts, start=1):
            root = ET.fromstring(archive.read(part))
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
            body_bullets = 0
            visible_lines: List[str] = []
            footer_lines: List[str] = []
            body_font_sizes_pt: List[float] = []
            contrast_samples: List[Dict[str, Any]] = []

            for sp in root.iter(TAG_P_SP):
                ph_type = ""
                ph_idx = ""
                nv_sp = sp.find(TAG_P_NVSPPR)
                if nv_sp is not None:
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

                box_text = "\n".join(paras)
                if is_title:
                    title_parts.extend(paras)
                else:
                    body_bullets += len(paras)

                visible_lines.extend(paras)
                sp_pr = sp.find(TAG_P_SPPR)
                box_bbox = _extract_xfrm_bbox(sp_pr.find(TAG_A_XFRM) if sp_pr is not None else None)
                text_boxes.append(
                    {
                        "placeholder_type": ph_type or "textbox",
                        "placeholder_idx": ph_idx,
                        "paragraph_count": len(paras),
                        "char_count": len(box_text),
                        "text": box_text,
                        "is_title": is_title,
                        "left": box_bbox[0] if box_bbox else None,
                        "top": box_bbox[1] if box_bbox else None,
                        "width": box_bbox[2] if box_bbox else None,
                        "height": box_bbox[3] if box_bbox else None,
                        "left_inset": _extract_text_left_inset_emu(tx_body),
                    }
                )

            tables = list(root.iter(TAG_A_TBL))
            table_texts: List[str] = []
            table_rows: List[List[List[str]]] = []
            for tbl in tables:
                rows: List[List[str]] = []
                for tr in tbl.findall(TAG_A_TR):
                    cells: List[str] = []
                    for tc in tr.findall(TAG_A_TC):
                        tc_tx = tc.find(f"{{{NS_A}}}txBody")
                        cell_paras = _extract_paragraphs(tc_tx if tc_tx is not None else tc)
                        table_texts.extend(cell_paras)
                        cells.append("\n".join(cell_paras))

                        if tc_tx is not None:
                            cell_fill = _extract_solid_fill_color(tc.find(TAG_A_TCPR))
                            cell_bg = None if cell_fill == "SCHEME" else (cell_fill or slide_bg_hex)
                            c_sizes, c_contrasts = _inspect_text_runs_style(tc_tx, cell_bg)
                            body_font_sizes_pt.extend(c_sizes)
                            contrast_samples.extend(c_contrasts)
                    rows.append(cells)
                table_rows.append(rows)
            visible_lines.extend(table_texts)

            pic_count = len(list(root.iter(TAG_P_PIC)))
            blip_count = len(list(root.iter(TAG_A_BLIP)))
            embedded_image_count = max(pic_count, blip_count)

            speaker_notes = _extract_notes(archive, notes_target)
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
                    "layout_target": layout_target,
                    "title": title,
                    "text_box_count": len(text_boxes),
                    "text_boxes": text_boxes,
                    "bullet_count": body_bullets,
                    "word_count": word_count,
                    "char_count": char_count,
                    "min_body_font_pt": min(body_font_sizes_pt) if body_font_sizes_pt else None,
                    "min_contrast_ratio": min((s["ratio"] for s in contrast_samples), default=None),
                    "contrast_samples": contrast_samples,
                    "content_shapes": content_shapes,
                    "table_count": len(tables),
                    "table_text_count": len(table_texts),
                    "table_rows": table_rows,
                    "embedded_image_count": embedded_image_count,
                    "image_targets": sorted(set(image_targets)),
                    "footer_text": footer_text,
                    "speaker_notes": speaker_notes,
                    "has_speaker_notes": bool(speaker_notes),
                    "visible_text": visible_text,
                }
            )

    return {
        "pptx_path": str(pptx_path),
        "slide_size": slide_size,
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
    if ftype == 1:  # Sub
        for i in range(row_len):
            left = out[i - bpp] if i >= bpp else 0
            out[i] = (scanline[i] + left) & 0xFF
    elif ftype == 2:  # Up
        if prev_row is None:
            return scanline
        for i in range(row_len):
            out[i] = (scanline[i] + prev_row[i]) & 0xFF
    elif ftype == 3:  # Average
        for i in range(row_len):
            left = out[i - bpp] if i >= bpp else 0
            up = prev_row[i] if prev_row is not None else 0
            out[i] = (scanline[i] + ((left + up) >> 1)) & 0xFF
    elif ftype == 4:  # Paeth
        for i in range(row_len):
            a = out[i - bpp] if i >= bpp else 0
            b = prev_row[i] if prev_row is not None else 0
            c = prev_row[i - bpp] if (prev_row is not None and i >= bpp) else 0
            p = a + b - c
            pa = abs(p - a)
            pb = abs(p - b)
            pc = abs(p - c)
            if pa <= pb and pa <= pc:
                pr = a
            elif pb <= pc:
                pr = b
            else:
                pr = c
            out[i] = (scanline[i] + pr) & 0xFF
    else:
        raise ValueError(f"Unsupported PNG filter type: {ftype}")
    return bytes(out)


def _inspect_png(png_path: Path) -> Dict[str, Any]:
    """Pure Python PNG header/IDAT integrity and pixel non-blankness check."""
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
            return {
                "file": png_path.name,
                "valid": False,
                "error_code": "corrupt_png_preview",
                "reason": f"Truncated PNG chunk {ctype!r}",
            }
        payload = data[data_start:data_end]
        if ctype == b"IHDR":
            if length != 13:
                return {
                    "file": png_path.name,
                    "valid": False,
                    "error_code": "corrupt_png_preview",
                    "reason": "Invalid IHDR chunk length",
                }
            ihdr = struct.unpack(">IIBBBBB", payload)
        elif ctype == b"IDAT":
            idat_chunks.append(payload)
        elif ctype == b"IEND":
            saw_iend = True
            break
        pos = crc_end

    if ihdr is None or not idat_chunks or not saw_iend:
        return {
            "file": png_path.name,
            "valid": False,
            "error_code": "corrupt_png_preview",
            "reason": "Missing IHDR, IDAT, or IEND chunk",
        }

    width, height, bit_depth, color_type, compression, filter_method, interlace = ihdr
    if width <= 0 or height <= 0 or compression != 0 or filter_method != 0:
        return {
            "file": png_path.name,
            "valid": False,
            "error_code": "corrupt_png_preview",
            "reason": f"Invalid IHDR parameters ({width}x{height})",
        }

    idat_bytes = b"".join(idat_chunks)
    try:
        raw = zlib.decompress(idat_bytes)
    except zlib.error as exc:
        return {
            "file": png_path.name,
            "valid": False,
            "error_code": "corrupt_png_preview",
            "reason": f"Corrupt IDAT zlib stream: {exc}",
        }

    is_blank = False
    bpp_map = {0: 1, 2: 3, 3: 1, 4: 2, 6: 4}
    if interlace == 0 and bit_depth == 8 and color_type in bpp_map:
        bpp = bpp_map[color_type]
        row_bytes = width * bpp
        stride = 1 + row_bytes
        if len(raw) < height * stride:
            return {
                "file": png_path.name,
                "valid": False,
                "error_code": "corrupt_png_preview",
                "reason": f"Decompressed IDAT shorter than expected ({len(raw)} < {height * stride})",
            }
        try:
            row0 = _unfilter_png_row(raw[0], raw[1:stride], None, bpp)
        except ValueError as exc:
            return {
                "file": png_path.name,
                "valid": False,
                "error_code": "corrupt_png_preview",
                "reason": str(exc),
            }
        pixel0 = row0[:bpp]
        uniform_row = pixel0 * width
        if row0 == uniform_row:
            # Row 0 is uniform; check if all subsequent rows are identical to row0.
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
                    cur = _unfilter_png_row(3, scanline, uniform_row, bpp)
                    if cur != uniform_row:
                        is_blank = False
                        break
                else:
                    return {
                        "file": png_path.name,
                        "valid": False,
                        "error_code": "corrupt_png_preview",
                        "reason": f"Unsupported PNG filter type {ftype} on row {y}",
                    }
    else:
        if len(set(raw)) <= 1:
            is_blank = True

    if is_blank:
        return {
            "file": png_path.name,
            "valid": False,
            "error_code": "blank_png_preview",
            "width": width,
            "height": height,
            "idat_bytes": len(idat_bytes),
            "reason": f"Rendered PNG appears completely blank/uniform ({width}x{height}, idat={len(idat_bytes)}B)",
        }

    return {
        "file": png_path.name,
        "valid": True,
        "width": width,
        "height": height,
        "idat_bytes": len(idat_bytes),
    }


def _check_previews(preview_dir: Path, slide_count: int) -> Tuple[Dict[str, Any], List[Dict[str, Any]]]:
    issues: List[Dict[str, Any]] = []
    if not preview_dir.exists() or not preview_dir.is_dir():
        issues.append(
            {
                "severity": "error",
                "code": "preview_dir_missing",
                "slide": None,
                "message": f"Preview directory does not exist: {preview_dir}",
            }
        )
        return {
            "preview_dir": str(preview_dir),
            "status": "missing",
            "pdf_files": [],
            "png_files": [],
            "png_checks": [],
        }, issues

    pdf_files = sorted(p for p in preview_dir.iterdir() if p.is_file() and p.suffix.lower() == ".pdf")
    png_files = sorted(p for p in preview_dir.iterdir() if p.is_file() and p.suffix.lower() == ".png")

    valid_pdfs: List[str] = []
    valid_pngs: List[str] = []
    png_checks: List[Dict[str, Any]] = []

    for p in pdf_files:
        if p.stat().st_size == 0:
            issues.append(
                {
                    "severity": "error",
                    "code": "empty_preview_file",
                    "slide": None,
                    "message": f"Preview PDF file is empty (0 bytes): {p.name}",
                }
            )
        else:
            valid_pdfs.append(p.name)

    for p in png_files:
        if p.stat().st_size == 0:
            issues.append(
                {
                    "severity": "error",
                    "code": "empty_preview_file",
                    "slide": None,
                    "message": f"Preview PNG file is empty (0 bytes): {p.name}",
                }
            )
        else:
            check = _inspect_png(p)
            png_checks.append(check)
            if check["valid"]:
                valid_pngs.append(p.name)
            else:
                issues.append(
                    {
                        "severity": "error",
                        "code": check["error_code"],
                        "slide": None,
                        "file": p.name,
                        "message": f"Preview PNG '{p.name}' failed check: {check['reason']}",
                    }
                )

    if not valid_pdfs and not valid_pngs:
        issues.append(
            {
                "severity": "error",
                "code": "missing_preview",
                "slide": None,
                "message": f"No valid non-empty PDF or PNG preview files found in {preview_dir}",
            }
        )
        status = "missing"
    elif png_files and slide_count > 0 and len(valid_pngs) < slide_count:
        issues.append(
            {
                "severity": "error",
                "code": "incomplete_png_previews",
                "slide": None,
                "message": f"Found {len(valid_pngs)} valid non-blank PNG preview(s) for {slide_count} slide(s)",
            }
        )
        status = "incomplete"
    else:
        status = "ok"

    return {
        "preview_dir": str(preview_dir),
        "status": status,
        "pdf_files": valid_pdfs,
        "png_files": valid_pngs,
        "png_checks": png_checks,
    }, issues


def _split_issues(issues: List[Dict[str, Any]]) -> Tuple[List[Dict[str, Any]], List[Dict[str, Any]]]:
    errors = [item for item in issues if item.get("severity") == "error"]
    warnings = [item for item in issues if item.get("severity") != "error"]
    return errors, warnings


def _find_visible_slide_number(text_boxes: List[Dict[str, Any]]) -> Optional[str]:
    """Return the first standalone visible slide-number label, or None."""
    for box in text_boxes:
        if box.get("is_title") or box.get("char_count", 0) > 12:
            continue
        candidate = re.sub(r"\s+", " ", box.get("text", "")).strip()
        if candidate and SLIDE_NUMBER_RE.fullmatch(candidate):
            return candidate
    return None


def _find_internal_artifact_leaks(text: str) -> List[Dict[str, str]]:
    hits: List[Dict[str, str]] = []
    if not text:
        return hits
    for kind, pattern in INTERNAL_ARTIFACT_PATTERNS:
        for match in pattern.finditer(text):
            hits.append({"kind": kind, "match": match.group(0)})
    return hits


def _title_grid_insets(slide: Dict[str, Any], slide_height: Optional[int]) -> List[Dict[str, Any]]:
    """Return effective left edges for title-slide framing boxes that should share one grid line.

    Effective left = shape x + left inset. Only boxes below the title and inside the upper 60%
    of the canvas are considered, which targets subtitles/taglines rather than arbitrary panels.
    """
    boxes = slide.get("text_boxes", [])
    title_box = next((b for b in boxes if b.get("is_title") and b.get("left") is not None), None)
    if title_box is None:
        return []
    title_top = title_box.get("top") or 0
    limit = int(0.60 * slide_height) if slide_height else title_top + 3 * 914400
    framing = [title_box]
    for box in boxes:
        if box is title_box or box.get("is_title") or box.get("left") is None:
            continue
        top = box.get("top")
        if top is None or top < title_top:
            continue
        if top <= limit:
            framing.append(box)
    return [
        {
            "placeholder_type": box.get("placeholder_type"),
            "text": (box.get("text", "").splitlines() or [""])[0][:60],
            "effective_left_emu": int(box.get("left") or 0) + int(box.get("left_inset") or 0),
        }
        for box in framing
    ]


def inspect_pptx(
    pptx_path: Path,
    preview_dir: Optional[Path] = None,
    max_chars: int = 600,
    max_words: int = 120,
    max_bullets: int = 6,
    max_box_chars: int = 450,
    min_font_pt: float = 12.0,
    min_contrast: float = 4.5,
    min_notes_coverage: float = 0.8,
    bounds_tolerance_emu: int = 91440,
    overlap_threshold: float = 0.15,
    require_slide_numbers: bool = False,
    slide_number_exempt: Optional[Set[int]] = None,
) -> Dict[str, Any]:
    deck = parse_pptx(pptx_path)
    issues: List[Dict[str, Any]] = []
    slide_size = deck.get("slide_size")
    exempt = slide_number_exempt or set()

    if deck["slide_count"] == 0:
        issues.append(
            {
                "severity": "error",
                "code": "no_slides",
                "slide": None,
                "message": "Deck contains 0 slides",
            }
        )

    title_map: Dict[str, List[int]] = {}
    small_font_slides: List[int] = []
    low_contrast_slides: List[int] = []
    out_of_bounds_slides: List[int] = []
    overlap_slides: List[int] = []

    for slide in deck["slides"]:
        snum = slide["slide_number"]
        slide_issues: List[str] = []

        if slide["char_count"] == 0 and slide["table_count"] == 0 and slide["embedded_image_count"] == 0:
            slide_issues.append("empty_slide")
            issues.append(
                {
                    "severity": "error",
                    "code": "empty_slide",
                    "slide": snum,
                    "message": f"Slide {snum} has no visible text, tables, or embedded images",
                }
            )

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
            issues.append(
                {
                    "severity": "error",
                    "code": "overflow_risk",
                    "slide": snum,
                    "message": f"Slide {snum} overflow risk: {', '.join(overflow_reasons)}",
                }
            )

        # Pure-stdlib OOXML spatial geometry checks (out-of-bounds & overlapping content shapes)
        shapes = slide.get("content_shapes", [])
        if slide_size is not None and shapes:
            sld_cx = slide_size["cx"]
            sld_cy = slide_size["cy"]
            sld_area = float(sld_cx * sld_cy)
            oob_hits: List[str] = []
            for shp in shapes:
                x0, y0 = shp["x"], shp["y"]
                x1, y1 = x0 + shp["cx"], y0 + shp["cy"]
                if (
                    x0 < -bounds_tolerance_emu
                    or y0 < -bounds_tolerance_emu
                    or x1 > sld_cx + bounds_tolerance_emu
                    or y1 > sld_cy + bounds_tolerance_emu
                ):
                    oob_hits.append(shp["name"])
            if oob_hits:
                slide_issues.append("shape_out_of_bounds")
                out_of_bounds_slides.append(snum)
                issues.append(
                    {
                        "severity": "error",
                        "code": "shape_out_of_bounds",
                        "slide": snum,
                        "shapes": oob_hits,
                        "message": f"Slide {snum} has content shape(s) extending outside slide bounds: {oob_hits}",
                    }
                )

            non_bg_shapes = [
                shp for shp in shapes if (shp["cx"] * shp["cy"]) < 0.85 * sld_area
            ]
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
                    overlap_pairs.append(
                        {
                            "shape_a": a["name"],
                            "shape_b": b["name"],
                            "overlap_ratio": round(inter / float(min_area), 3),
                        }
                    )
        if overlap_pairs:
            slide_issues.append("shape_overlap")
            overlap_slides.append(snum)
            issues.append(
                {
                    "severity": "error",
                    "code": "shape_overlap",
                    "slide": snum,
                    "overlaps": overlap_pairs,
                    "message": (
                        f"Slide {snum} has overlapping content shapes: "
                        + ", ".join(f"{p['shape_a']}<->{p['shape_b']} ({p['overlap_ratio']:.0%})" for p in overlap_pairs)
                    ),
                }
            )

        if slide["min_body_font_pt"] is not None and slide["min_body_font_pt"] < min_font_pt:
            slide_issues.append("small_body_font")
            small_font_slides.append(snum)
            issues.append(
                {
                    "severity": "error",
                    "code": "small_body_font",
                    "slide": snum,
                    "min_body_font_pt": slide["min_body_font_pt"],
                    "threshold_pt": min_font_pt,
                    "message": (
                        f"Slide {snum} body font size {slide['min_body_font_pt']}pt is below minimum {min_font_pt}pt"
                    ),
                }
            )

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
            issues.append(
                {
                    "severity": "error",
                    "code": "low_contrast",
                    "slide": snum,
                    "worst_ratio": worst["ratio"],
                    "fg": worst["fg"],
                    "bg": worst["bg"],
                    "required_ratio": worst["required_ratio"],
                    "message": (
                        f"Slide {snum} has low text contrast {worst['ratio']}:1 "
                        f"({worst['fg']} on {worst['bg']}, min {worst['required_ratio']}:1)"
                    ),
                }
            )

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
            issues.append(
                {
                    "severity": "error",
                    "code": "placeholder_text",
                    "slide": snum,
                    "message": f"Slide {snum} contains placeholder text: {found_tokens}",
                }
            )

        slide["flags"] = slide_issues

        # Visible slide number in a consistent, non-overlapping chrome slot.
        number_text = _find_visible_slide_number(slide.get("text_boxes", []))
        slide["slide_number_text"] = number_text
        if snum not in exempt and number_text is None:
            severity = "error" if require_slide_numbers else "warning"
            slide_issues.append("missing_slide_number")
            issues.append(
                {
                    "severity": severity,
                    "code": "missing_slide_number",
                    "slide": snum,
                    "message": (
                        f"Slide {snum} has no standalone visible slide number "
                        f"(e.g. '3' in a bottom-right chrome slot)"
                    ),
                }
            )

        # Internal audit artifacts and scratch paths must never appear on visible pages/footers.
        leak_hits = _find_internal_artifact_leaks(slide["visible_text"])
        leak_hits += [{"kind": f"footer_{h['kind']}", "match": h["match"]} for h in _find_internal_artifact_leaks(slide.get("footer_text", ""))]
        slide["internal_artifact_hits"] = leak_hits
        if leak_hits:
            slide_issues.append("internal_artifact_leak")
            found_tokens = ", ".join(sorted({h["match"] for h in leak_hits}))
            issues.append(
                {
                    "severity": "error",
                    "code": "internal_artifact_leak",
                    "slide": snum,
                    "message": (
                        f"Slide {snum} exposes internal artifact name(s)/scratch path(s) on a visible page: {found_tokens}"
                    ),
                }
            )

    duplicate_title_slides: List[int] = []
    for norm_title, snums in title_map.items():
        if len(snums) > 1:
            duplicate_title_slides.extend(snums)
            issues.append(
                {
                    "severity": "error",
                    "code": "duplicate_slide_title",
                    "slide": snums[0],
                    "slides": snums,
                    "title": norm_title,
                    "message": f"Duplicate slide title {norm_title!r} shared by slides {snums}",
                }
            )

    # Title-slide grid: title, subtitle/tagline must share one effective left edge (x + lIns).
    title_grid_slides: List[int] = []
    if deck["slides"]:
        first = deck["slides"][0]
        grid_insets = _title_grid_insets(first, slide_size["cy"] if slide_size else None)
        if len(grid_insets) >= 2:
            lefts = [item["effective_left_emu"] for item in grid_insets]
            spread = max(lefts) - min(lefts)
            if spread > 45720:  # 0.05 in tolerance
                title_grid_slides.append(first["slide_number"])
                issues.append(
                    {
                        "severity": "warning",
                        "code": "title_grid_misalignment",
                        "slide": first["slide_number"],
                        "spread_emu": spread,
                        "tolerance_emu": 45720,
                        "boxes": grid_insets,
                        "message": (
                            f"Slide {first['slide_number']} title framing boxes do not share one left grid line "
                            f"(spread {spread / 914400:.3f} in > 0.05 in); set text_frame.margin_left = 0 "
                            f"instead of relying on placeholder defaults"
                        ),
                    }
                )

    slides_with_notes = sum(1 for s in deck["slides"] if s["has_speaker_notes"])
    missing_notes_slides = [s["slide_number"] for s in deck["slides"] if not s["has_speaker_notes"]]
    notes_coverage = (slides_with_notes / deck["slide_count"]) if deck["slide_count"] > 0 else 1.0
    if deck["slide_count"] > 0 and notes_coverage < min_notes_coverage:
        issues.append(
            {
                "severity": "error",
                "code": "low_speaker_notes_coverage",
                "slide": None,
                "coverage": round(notes_coverage, 3),
                "required_coverage": min_notes_coverage,
                "missing_notes_slides": missing_notes_slides,
                "message": (
                    f"Speaker-note coverage is {slides_with_notes}/{deck['slide_count']} "
                    f"({notes_coverage:.0%} < {min_notes_coverage:.0%}); missing on slides {missing_notes_slides}"
                ),
            }
        )

    preview_check: Optional[Dict[str, Any]] = None
    if preview_dir is not None:
        preview_check, preview_issues = _check_previews(preview_dir, deck["slide_count"])
        issues.extend(preview_issues)

    # Drop verbose raw contrast_samples and content_shapes from slide payload to keep JSON concise
    for slide in deck["slides"]:
        slide.pop("contrast_samples", None)
        slide.pop("content_shapes", None)
        slide.pop("table_rows", None)

    errors, warnings = _split_issues(issues)
    status = "fail" if errors else "pass"
    return {
        "command": "inspect-pptx",
        "status": status,
        "pptx_path": deck["pptx_path"],
        "slide_size": slide_size,
        "slide_count": deck["slide_count"],
        "thresholds": {
            "max_words": max_words,
            "max_chars": max_chars,
            "max_bullets": max_bullets,
            "max_box_chars": max_box_chars,
            "min_font_pt": min_font_pt,
            "min_contrast": min_contrast,
            "min_notes_coverage": min_notes_coverage,
            "overlap_threshold": overlap_threshold,
            "require_slide_numbers": require_slide_numbers,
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
            "low_contrast_slides": low_contrast_slides,
            "duplicate_title_slides": sorted(set(duplicate_title_slides)),
            "placeholder_slides": [s["slide_number"] for s in deck["slides"] if s["placeholder_hits"]],
            "empty_slides": [s["slide_number"] for s in deck["slides"] if "empty_slide" in s["flags"]],
            "slides_with_slide_numbers": [
                s["slide_number"] for s in deck["slides"] if s.get("slide_number_text")
            ],
            "missing_slide_number_slides": [
                s["slide_number"]
                for s in deck["slides"]
                if s["slide_number"] not in exempt and not s.get("slide_number_text")
            ],
            "slide_number_exempt_slides": sorted(exempt),
            "internal_artifact_leak_slides": [
                s["slide_number"] for s in deck["slides"] if s.get("internal_artifact_hits")
            ],
            "title_grid_misalignment_slides": title_grid_slides,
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


def _extract_numeric_tokens(text: str, strip_structural: bool = True) -> List[Dict[str, Any]]:
    if not text:
        return []
    cleaned_lines: List[str] = []
    for line in text.splitlines():
        work = LEADING_LIST_NUM_RE.sub("", line) if strip_structural else line
        cleaned_lines.append(work)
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
            non_empty = [
                str(v).strip()
                for v in val.values()
                if v is not None and str(v).strip() and not _find_placeholders(str(v))
            ]
            if non_empty:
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
    """Extract page, table, figure, and section locators from an evidence entry for on-slide verification."""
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
            label = f"Page {norm}"
            pat = re.compile(rf"(?:\b(?:pages?|pg)\.?\s*#?\s*{esc}\b|\bpp?\.\s*{esc}\b|#page={esc}\b)", re.IGNORECASE)
        elif kind == "table":
            label = f"Table {norm}"
            pat = re.compile(rf"\b(?:table|tab)\.?\s*{esc}\b", re.IGNORECASE)
        elif kind == "figure":
            label = f"Fig. {norm}"
            pat = re.compile(rf"\bfig(?:ure)?\.?\s*{esc}\b", re.IGNORECASE)
        elif kind == "section":
            label = f"Section {norm}"
            pat = re.compile(rf"\bsec(?:tion)?\.?\s*{esc}\b", re.IGNORECASE)
        else:
            return
        components.append((kind, label, pat))

    def _collect_from_obj(obj: Any) -> None:
        if isinstance(obj, str):
            raw_strings.append(obj)
        elif isinstance(obj, list):
            for item in obj:
                _collect_from_obj(item)
        elif isinstance(obj, dict):
            for k, v in obj.items():
                if v is None:
                    continue
                kl = k.lower()
                sv = str(v).strip()
                if kl == "page" and re.fullmatch(r"\d+", sv):
                    _add("page", sv)
                elif kl == "table" and re.fullmatch(r"(?:table\s*)?\d+[a-z]?", sv, re.IGNORECASE):
                    _add("table", re.sub(r"(?i)^(?:table|tab)\.?\s*", "", sv))
                elif kl in {"figure", "fig"} and re.fullmatch(r"(?:fig(?:ure)?\.?\s*)?\d+[a-z]?", sv, re.IGNORECASE):
                    _add("figure", re.sub(r"(?i)^fig(?:ure)?\.?\s*", "", sv))
                elif kl in {"section", "sec"} and re.fullmatch(r"(?:sec(?:tion)?\.?\s*)?\d+(?:\.\d+)*", sv, re.IGNORECASE):
                    _add("section", re.sub(r"(?i)^sec(?:tion)?\.?\s*", "", sv))
                else:
                    _collect_from_obj(v)

    for key in ("source", "locator", "source_locator", "sources", "evidence_locator"):
        if key in entry:
            _collect_from_obj(entry[key])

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
    if isinstance(raw_metrics, dict):
        entries = [(str(label), value) for label, value in raw_metrics.items()]
    elif isinstance(raw_metrics, list):
        entries = [(f"metric_{idx}", entry) for idx, entry in enumerate(raw_metrics, start=1)]
    else:
        return []

    items: List[Dict[str, Any]] = []
    for label, entry in entries:
        fields = entry if isinstance(entry, dict) else {}
        named = isinstance(raw_metrics, dict)
        value = fields.get("value") if isinstance(entry, dict) else entry
        if isinstance(entry, dict) and not named and (
            not isinstance(value, (int, float, str)) or isinstance(value, bool)
        ):
            value = fields.get("text")
        if not named and (fields.get("label") or fields.get("name")):
            label = str(fields.get("label") or fields["name"])
            named = True
        if isinstance(value, (int, float)) and not isinstance(value, bool):
            tokens = [{"value": float(value), "raw": str(fields.get("text", value))}]
        elif isinstance(value, str):
            tokens = _extract_numeric_tokens(value, strip_structural=False)
        else:
            continue
        quantity = _metric_quantity(str(fields.get("text", value))) or _metric_quantity(str(value))
        unit = fields.get("unit") or (quantity[1] if quantity else "")
        for token in tokens:
            items.append({
                "label": label, "named": named, "value": token["value"],
                "raw": token["raw"], "unit": _normalize_metric_unit(str(unit)), "source": fields,
            })
    return items


def _metric_key(text: str) -> str:
    return "".join(char for char in text.casefold() if char.isalnum())


def _metric_quantity(text: str) -> Optional[Tuple[float, str]]:
    """Split an unambiguous value cell into its numeric value and inline unit."""
    text = text.strip()
    match = NUMERIC_TOKEN_RE.match(text)
    if match is None or NUMERIC_TOKEN_RE.search(text, match.end()) is not None:
        return None
    value = float(match[1].replace(",", ""))
    return value, (match[2] or "") + text[match.end():].strip()


def _normalize_metric_unit(unit: str) -> str:
    unit = " ".join(unit.split())
    if unit.casefold() in {"x", "×", "times", "fold"}:
        return "x"
    if unit.casefold() in {"%", "percent", "percentage"}:
        return "%"
    if unit.casefold() in {"dimensionless", "unitless"} or unit in {"-", "—", "–"}:
        return "dimensionless"
    return unit


def _table_metric_locator_matches(source: Dict[str, Any], observed: str) -> bool:
    locators = _extract_locator_components(source)
    if any(not pattern.search(observed) for _, _, pattern in locators):
        return False
    for key in ("source", "locator", "source_locator", "sources", "evidence_locator"):
        expected = source.get(key)
        if isinstance(expected, str) and expected.strip():
            filenames = re.findall(r"[\w.-]+\.[A-Za-z]{2,6}\b", expected)
            if any(name.casefold() not in observed.casefold() for name in filenames):
                return False
            if not locators and _metric_key(expected) not in _metric_key(observed):
                return False
    return True


def _table_metric_issues(
    slide: Dict[str, Any],
    slide_metrics: List[Dict[str, Any]],
    global_metrics: List[Dict[str, Any]],
    tolerance: float,
) -> List[Dict[str, Any]]:
    """Validate each metric against the cells in its own row of a labeled evidence table."""
    named_metrics: Dict[str, List[Dict[str, Any]]] = {}
    for metrics in (global_metrics, slide_metrics):
        scoped_metrics: Dict[str, List[Dict[str, Any]]] = {}
        for metric in metrics:
            if metric["named"]:
                scoped_metrics.setdefault(_metric_key(metric["label"]), []).append(metric)
        named_metrics.update(scoped_metrics)
    if not named_metrics:
        return []

    header_names = {
        "label": {"metric", "metricname", "measure", "indicator", "endpoint", "指标"},
        "value": {"value", "verifiedvalue", "metricvalue", "result", "数值", "指标值"},
        "unit": {"unit", "units", "单位"},
        "locator": {"source", "locator", "sourcelocator", "exactsourcelocator", "reference", "来源"},
    }
    issues: List[Dict[str, Any]] = []
    slide_num = slide["slide_number"]
    for table_num, rows in enumerate(slide["table_rows"], start=1):
        if not rows:
            continue
        headers = [_metric_key(text) for text in rows[0]]
        columns = {
            field: index
            for field, aliases in header_names.items()
            for index, header in enumerate(headers)
            if header in aliases
        }
        if not {"label", "value"} <= columns.keys():
            continue

        for row_num, row in enumerate(rows[1:], start=2):
            cells = {field: row[index] if index < len(row) else "" for field, index in columns.items()}
            label = cells["label"]
            candidates = named_metrics.get(_metric_key(label), [])
            quantity = _metric_quantity(cells["value"])
            if not candidates and not _extract_numeric_tokens(cells["value"], strip_structural=False):
                continue

            inline_unit = _normalize_metric_unit(quantity[1]) if quantity else ""
            cell_unit = _normalize_metric_unit(cells.get("unit", ""))
            actual_units = {unit for unit in (inline_unit, cell_unit) if unit}
            for metric in candidates:
                expected_unit = metric["unit"]
                if quantity is None or not _values_match(metric["value"], quantity[0], tolerance):
                    continue
                if expected_unit and (actual_units or {"dimensionless"}) != {expected_unit}:
                    continue
                if "locator" in cells and not _table_metric_locator_matches(metric["source"], cells["locator"]):
                    continue
                break
            else:
                issues.append({
                    "severity": "error",
                    "code": "metric_mismatch",
                    "slide": slide_num,
                    "table": table_num,
                    "row": row_num,
                    "metric": label,
                    "observed": cells,
                    "expected": [
                        {"value": metric["raw"], "unit": metric["unit"], "source": metric["source"]}
                        for metric in candidates
                    ],
                    "message": (
                        f"Slide {slide_num} table {table_num}, row {row_num}: "
                        f"metric '{label}' does not match its evidence value, unit, or source locator"
                    ),
                })
    return issues


def _visible_text_without_slide_number(slide: Dict[str, Any]) -> str:
    """Drop the standalone page-number chrome line before numeric grounding checks."""
    text = slide.get("visible_text", "")
    label = (slide.get("slide_number_text") or "").strip()
    if not label:
        label = (_find_visible_slide_number(slide.get("text_boxes", [])) or "").strip()
    if not label:
        return text
    kept: List[str] = []
    removed = False
    for line in text.splitlines():
        if not removed and line.strip() == label:
            removed = True
            continue
        kept.append(line)
    return "\n".join(kept)


def verify_grounding(
    pptx_path: Path,
    evidence_path: Path,
    tolerance: float = 1e-6,
    require_on_slide_locators: bool = True,
) -> Dict[str, Any]:
    deck = parse_pptx(pptx_path)
    if not evidence_path.exists():
        raise FileNotFoundError(f"Evidence JSON not found: {evidence_path}")
    evidence = json.loads(_read_text_any(evidence_path))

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
    slide_tokens: Dict[int, List[Dict[str, Any]]] = {
        s["slide_number"]: _extract_numeric_tokens(
            _visible_text_without_slide_number(s), strip_structural=True
        )
        for s in deck["slides"]
    }

    issues: List[Dict[str, Any]] = []
    grounded_by_slide: Dict[int, List[float]] = {num: [] for num in slides_by_num}
    metrics_by_slide: Dict[int, List[Dict[str, Any]]] = {num: [] for num in slides_by_num}
    global_grounded_values: List[float] = [m["value"] for m in global_metrics]
    mapped_slides: Set[int] = set()
    missing_on_slide_locator_slides: List[int] = []

    if not entries and not global_metrics:
        issues.append(
            {
                "severity": "error",
                "code": "empty_evidence",
                "slide": None,
                "message": "Evidence JSON contains no slide entries, claims, or metrics",
            }
        )

    for idx, entry in enumerate(entries, start=1):
        slide_num = entry.get("slide", entry.get("page"))
        if slide_num is not None:
            if not isinstance(slide_num, int) or slide_num not in slides_by_num:
                issues.append(
                    {
                        "severity": "error",
                        "code": "invalid_slide_reference",
                        "slide": slide_num if isinstance(slide_num, int) else None,
                        "message": f"Evidence entry #{idx} references nonexistent slide {slide_num}",
                    }
                )
                continue
            mapped_slides.add(slide_num)

        if not _has_valid_locator(entry):
            issues.append(
                {
                    "severity": "error",
                    "code": "missing_source_locator",
                    "slide": slide_num,
                    "message": f"Evidence entry #{idx} (slide {slide_num}) is missing a valid source locator",
                }
            )
        elif require_on_slide_locators and slide_num is not None:
            components = _extract_locator_components(entry)
            if components:
                slide_obj = slides_by_num[slide_num]
                on_slide_text = f"{slide_obj['visible_text']}\n{slide_obj.get('footer_text', '')}".strip()
                notes_text = slide_obj.get("speaker_notes", "")
                missing_labels: List[str] = []
                notes_only_labels: List[str] = []
                for _kind, label, pattern in components:
                    if not pattern.search(on_slide_text):
                        missing_labels.append(label)
                        if pattern.search(notes_text):
                            notes_only_labels.append(label)
                if missing_labels:
                    missing_on_slide_locator_slides.append(slide_num)
                    notes_hint = f" (found only in speaker notes: {notes_only_labels})" if notes_only_labels else ""
                    issues.append(
                        {
                            "severity": "error",
                            "code": "missing_on_slide_locator",
                            "slide": slide_num,
                            "missing_locators": missing_labels,
                            "present_in_notes_only": notes_only_labels,
                            "message": (
                                f"Slide {slide_num} missing full on-slide/footer source locator(s): "
                                f"{missing_labels}{notes_hint}"
                            ),
                        }
                    )

        entry_metrics: List[Dict[str, Any]] = []
        for key in ("metrics", "values", "numbers"):
            if key in entry:
                entry_metrics.extend(_parse_metric_items(entry[key]))

        # Also treat numbers explicitly stated in claim/quote/evidence_text as grounded values.
        text_grounded: List[float] = []
        for key in ("claim", "quote", "evidence_text", "text", "notes"):
            val = entry.get(key)
            if isinstance(val, str):
                text_grounded.extend(t["value"] for t in _extract_numeric_tokens(val, strip_structural=True))

        target_values = [m["value"] for m in entry_metrics] + text_grounded
        if slide_num is not None:
            grounded_by_slide[slide_num].extend(target_values)
            metrics_by_slide[slide_num].extend(entry_metrics)
        else:
            global_grounded_values.extend(target_values)
            global_metrics.extend(entry_metrics)

        # Verify every expected metric appears on its assigned slide (or across deck if global).
        for metric in entry_metrics:
            expected_val = metric["value"]
            if slide_num is not None:
                observed_toks = slide_tokens[slide_num]
                matched = any(_values_match(expected_val, tok["value"], tolerance) for tok in observed_toks)
                if not matched:
                    observed_raw = [t["raw"] for t in observed_toks]
                    issues.append(
                        {
                            "severity": "error",
                            "code": "metric_mismatch",
                            "slide": slide_num,
                            "metric": metric["label"],
                            "expected": metric["raw"],
                            "observed_numbers": observed_raw,
                            "message": (
                                f"Slide {slide_num} missing or mismatched metric '{metric['label']}': "
                                f"expected {metric['raw']}, observed {observed_raw}"
                            ),
                        }
                    )
            else:
                all_toks = [tok for toks in slide_tokens.values() for tok in toks]
                if not any(_values_match(expected_val, tok["value"], tolerance) for tok in all_toks):
                    issues.append(
                        {
                            "severity": "error",
                            "code": "metric_mismatch",
                            "slide": None,
                            "metric": metric["label"],
                            "expected": metric["raw"],
                            "message": f"Deck does not contain expected global metric '{metric['label']}': {metric['raw']}",
                        }
                    )

    for slide_num, slide in slides_by_num.items():
        issues.extend(_table_metric_issues(slide, metrics_by_slide[slide_num], global_metrics, tolerance))

    # Check slide numeric claims against grounded values.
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
    status = "fail" if errors else "pass"
    return {
        "command": "verify-grounding",
        "status": status,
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


def _verify_optional_sha256(
    obj: Any,
    base_dir: Optional[Path],
    issues: List[Dict[str, Any]],
) -> None:
    """Verify optional sha256 digests when declared on source/artifact objects whose file exists."""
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
                    issues.append(
                        {
                            "severity": "error",
                            "code": "sha256_mismatch",
                            "path": str(resolved),
                            "expected_sha256": declared.strip().lower(),
                            "actual_sha256": actual,
                            "message": f"SHA-256 mismatch for {resolved}: expected {declared.strip().lower()}, got {actual}",
                        }
                    )
    for val in obj.values():
        if isinstance(val, (dict, list)):
            _verify_optional_sha256(val, base_dir, issues)


def verify_result(result_path: Path, base_dir: Optional[Path] = None) -> Dict[str, Any]:
    if not result_path.exists():
        raise FileNotFoundError(f"Result JSON not found: {result_path}")
    data = json.loads(_read_text_any(result_path))
    if not isinstance(data, dict):
        raise ValueError("result.json top-level value must be a JSON object")

    issues: List[Dict[str, Any]] = []

    case_id = data.get("case_id")
    if not isinstance(case_id, str) or not case_id.strip():
        issues.append(
            {
                "severity": "error",
                "code": "missing_case_id",
                "message": "Field 'case_id' must be a non-empty string",
            }
        )

    status_val = data.get("status")
    if not isinstance(status_val, str) or status_val not in ALLOWED_STATUSES:
        issues.append(
            {
                "severity": "error",
                "code": "invalid_status",
                "message": f"Field 'status' must be one of {sorted(ALLOWED_STATUSES)}, got {status_val!r}",
            }
        )

    sources = data.get("sources")
    if not isinstance(sources, list):
        issues.append(
            {
                "severity": "error",
                "code": "missing_sources",
                "message": "Field 'sources' must be a list",
            }
        )
    else:
        if status_val in {"completed", "partial"} and len(sources) == 0:
            issues.append(
                {
                    "severity": "error",
                    "code": "empty_sources",
                    "message": "Field 'sources' must be non-empty when status is completed or partial",
                }
            )
        for idx, src in enumerate(sources, start=1):
            valid_str = isinstance(src, str) and bool(src.strip())
            valid_dict = isinstance(src, dict) and any(str(v).strip() for v in src.values() if v is not None)
            if not (valid_str or valid_dict):
                issues.append(
                    {
                        "severity": "error",
                        "code": "invalid_source_entry",
                        "message": f"Source entry #{idx} is empty or invalid",
                    }
                )

    uncertainties = data.get("uncertainties")
    if not isinstance(uncertainties, list):
        issues.append(
            {
                "severity": "error",
                "code": "missing_uncertainties",
                "message": "Field 'uncertainties' must be a list (use [] if none on a completed run)",
            }
        )
    else:
        for idx, unc in enumerate(uncertainties, start=1):
            valid_str = isinstance(unc, str) and bool(unc.strip())
            valid_dict = isinstance(unc, dict) and any(str(v).strip() for v in unc.values() if v is not None)
            if not (valid_str or valid_dict):
                issues.append(
                    {
                        "severity": "error",
                        "code": "invalid_uncertainty_entry",
                        "message": f"Uncertainty entry #{idx} is empty or invalid",
                    }
                )
        if status_val == "partial" and len(uncertainties) == 0:
            issues.append(
                {
                    "severity": "error",
                    "code": "partial_without_uncertainties",
                    "message": "When status is 'partial', 'uncertainties' must be non-empty and state concrete limits",
                }
            )

    # Verify optional sha256 digests when explicitly declared, never hard-failing if omitted.
    _verify_optional_sha256(data, base_dir, issues)

    # Collect preview & deck artifact references from known or native output_contract keys.
    candidate_paths: List[str] = []
    for key, val in data.items():
        if key == "sources":
            continue
        kl = key.lower()
        if (
            key in PREVIEW_CONTAINER_KEYS
            or any(tok in kl for tok in ("preview", "artifact", "render", "output", "deliverable", "deck", "pptx", "pdf", "png", "slide"))
        ):
            candidate_paths.extend(_collect_string_paths(val))

    preview_refs = sorted({p for p in candidate_paths if p.lower().endswith((".pdf", ".png"))})
    pptx_refs = sorted({p for p in candidate_paths if p.lower().endswith(".pptx")})

    if status_val == "completed" and not preview_refs:
        issues.append(
            {
                "severity": "error",
                "code": "missing_preview_artifacts",
                "message": "result.json must reference at least one rendered .pdf or .png preview artifact when status is 'completed'",
            }
        )
    elif status_val == "partial" and not preview_refs:
        issues.append(
            {
                "severity": "warning",
                "code": "missing_preview_artifacts_partial",
                "message": "Partial result has no rendered .pdf or .png preview references; ensure missing renderer/preview gap is explained in uncertainties",
            }
        )

    if base_dir is not None:
        for ref in preview_refs + pptx_refs:
            ref_path = Path(ref)
            resolved = ref_path if ref_path.is_absolute() else (base_dir / ref_path)
            if not resolved.exists() or resolved.stat().st_size == 0:
                issues.append(
                    {
                        "severity": "error",
                        "code": "missing_referenced_file",
                        "message": f"Referenced artifact does not exist or is empty: {resolved}",
                    }
                )

    errors, warnings = _split_issues(issues)
    overall = "fail" if errors else "pass"
    return {
        "command": "verify-result",
        "status": overall,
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

    p_inspect = sub.add_parser("inspect-pptx", help="Inspect .pptx structure, geometry, layout/density/contrast/font, notes, placeholders, and previews")
    p_inspect.add_argument("--pptx", type=Path, required=True, help="Path to .pptx file")
    p_inspect.add_argument("--preview-dir", type=Path, default=None, help="Directory containing rendered PDF/PNG previews")
    p_inspect.add_argument("--max-words", type=int, default=120, help="Max visible words per slide before overflow risk")
    p_inspect.add_argument("--max-chars", type=int, default=600, help="Max visible characters per slide before overflow risk")
    p_inspect.add_argument("--max-bullets", type=int, default=6, help="Max body paragraphs/bullets per slide before overflow risk")
    p_inspect.add_argument("--max-box-chars", type=int, default=450, help="Max characters in a single text box")
    p_inspect.add_argument("--min-font-pt", type=float, default=12.0, help="Minimum explicit body/table font size in points")
    p_inspect.add_argument("--min-contrast", type=float, default=4.5, help="Minimum WCAG contrast ratio for explicit sRGB text/bg pairs")
    p_inspect.add_argument("--min-notes-coverage", type=float, default=0.8, help="Minimum fraction of slides with speaker notes (0.0-1.0)")
    p_inspect.add_argument("--require-slide-numbers", action="store_true", help="Promote missing visible slide numbers from warning to error")
    p_inspect.add_argument(
        "--slide-number-exempt",
        default="",
        help="Comma-separated slide numbers exempt from the visible slide-number rule (e.g. pages frozen by a surgical edit contract)",
    )
    p_inspect.add_argument("--strict", action="store_true", help="Exit non-zero (1) if any errors are found (default exits 0)")
    p_inspect.add_argument("--json-out", type=Path, default=None, help="Optional path to save JSON report")

    p_ground = sub.add_parser("verify-grounding", help="Verify slide numeric claims and full on-slide/footer source locators against evidence JSON")
    p_ground.add_argument("--pptx", type=Path, required=True, help="Path to .pptx file")
    p_ground.add_argument("--evidence", type=Path, required=True, help="Path to evidence JSON")
    p_ground.add_argument("--tolerance", type=float, default=1e-6, help="Relative/absolute numeric comparison tolerance")
    p_ground.add_argument(
        "--no-require-on-slide-locators",
        action="store_true",
        help="Disable verification that page/table/figure/section locators appear on visible slides/footers",
    )
    p_ground.add_argument("--strict", action="store_true", help="Exit non-zero (1) if any errors are found (default exits 0)")
    p_ground.add_argument("--json-out", type=Path, default=None, help="Optional path to save JSON report")

    p_res = sub.add_parser("verify-result", help="Validate result.json fields and preview artifact references")
    p_res.add_argument("--result", type=Path, required=True, help="Path to result.json")
    p_res.add_argument("--base-dir", type=Path, default=None, help="Optional base directory to verify referenced files exist")
    p_res.add_argument("--strict", action="store_true", help="Exit non-zero (1) if any errors are found (default exits 0)")
    p_res.add_argument("--json-out", type=Path, default=None, help="Optional path to save JSON report")

    return parser


def main(argv: Optional[Sequence[str]] = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)
    strict = bool(getattr(args, "strict", False))
    try:
        if args.subcommand == "inspect-pptx":
            exempt: Set[int] = set()
            for token in str(args.slide_number_exempt or "").split(","):
                token = token.strip()
                if not token:
                    continue
                if not token.isdigit():
                    parser.error(f"--slide-number-exempt expects comma-separated integers, got {token!r}")
                exempt.add(int(token))
            report = inspect_pptx(
                pptx_path=args.pptx,
                preview_dir=args.preview_dir,
                max_words=args.max_words,
                max_chars=args.max_chars,
                max_bullets=args.max_bullets,
                max_box_chars=args.max_box_chars,
                min_font_pt=args.min_font_pt,
                min_contrast=args.min_contrast,
                min_notes_coverage=args.min_notes_coverage,
                require_slide_numbers=args.require_slide_numbers,
                slide_number_exempt=exempt,
            )
        elif args.subcommand == "verify-grounding":
            report = verify_grounding(
                pptx_path=args.pptx,
                evidence_path=args.evidence,
                tolerance=args.tolerance,
                require_on_slide_locators=not args.no_require_on_slide_locators,
            )
        elif args.subcommand == "verify-result":
            report = verify_result(
                result_path=args.result,
                base_dir=args.base_dir,
            )
        else:
            parser.error(f"Unknown subcommand: {args.subcommand}")
            return 2
        return _emit(report, args.json_out, strict=strict)
    except (OSError, ValueError, ET.ParseError, json.JSONDecodeError) as exc:
        code = "corrupt_pptx" if args.subcommand in {"inspect-pptx", "verify-grounding"} and ("PPTX" in str(exc) or isinstance(exc, (ET.ParseError, BadZipFile))) else "input_error"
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
    raise SystemExit(main())
