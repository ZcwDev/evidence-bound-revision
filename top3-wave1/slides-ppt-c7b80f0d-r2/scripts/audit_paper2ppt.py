#!/usr/bin/env python3
"""Pure-stdlib auditor for Paper-to-Academic-PPT (slides/ppt-c7b80f0d).

Inspects editable .pptx OOXML archives (ZIP/XML), result.json evidence maps,
optional source paper text, and optional .pptx templates.

Law 2 contract:
- Non-blocking by default (exits 0 with structured JSON errors/warnings).
- Pass --strict to exit 1 when any hard error is found.
- Accepts /input/..., /app/..., and relative POSIX paths.
- Accepts plain-string OR object entries in sources[] and uncertainties[].
- Verifies optional sha256 digests when declared; never fails if omitted.
- Honors native output_contract fields verbatim.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import re
import sys
import zipfile
from pathlib import Path
from typing import Any, Dict, Iterable, List, Optional, Set, Tuple
import xml.etree.ElementTree as ET

NS = {
    "p": "http://schemas.openxmlformats.org/presentationml/2006/main",
    "a": "http://schemas.openxmlformats.org/drawingml/2006/main",
    "r": "http://schemas.openxmlformats.org/officeDocument/2006/relationships",
    "rel": "http://schemas.openxmlformats.org/package/2006/relationships",
}

FIG_RE = re.compile(
    r"(?:\b(?:Fig(?:ure)?\.?)\s*(\d+[A-Za-z]?)|\u56fe\s*(\d+[A-Za-z]?))",
    re.IGNORECASE,
)
TAB_RE = re.compile(
    r"(?:\b(?:Tab(?:le)?\.?)\s*(\d+[A-Za-z]?)|\u8868\s*(\d+[A-Za-z]?))",
    re.IGNORECASE,
)
LOCATOR_RE = re.compile(
    r"(?:\b(?:Fig(?:ure)?\.?|Tab(?:le)?\.?|Eq(?:uation)?\.?|Sec(?:tion)?\.?|"
    r"Page|Pages|p\.|pp\.|Appendix|Alg(?:orithm)?\.?|Theorem|Lemma)\s*[\dA-Za-z]+|"
    r"[\u56fe\u8868\u516c\u5f0f]\s*\d+|"
    r"\u7b2c\s*[\d\u4e00-\u5341]+\s*[\u7ae0\u8282\u9875])",
    re.IGNORECASE,
)
QUANT_RE = re.compile(
    r"(?<![A-Za-z0-9_.-])"
    r"(\d+(?:\.\d+)?)\s*"
    r"(%|ms|s|Hz|kHz|MHz|GHz|dB|mm|cm|nm|\u00b5m|um|mg|kg|mL|mol|eV|keV|MeV|"
    r"K|\u00b0C|GB|MB|TB|FLOPs|GFLOPs|TFLOPs|FPS|x|\u00d7)"
    r"(?![A-Za-z0-9_])"
)
CJK_RE = re.compile(r"[\u4e00-\u9fff]")
WORD_LIMIT_CLAIM_RE = re.compile(
    r"(?:<=|\u2264|under|at\s+most|below|within|max(?:imum)?\s*(?:of)?)\s*(\d+)\s*words?"
    r"(?!\s*(?:/|per)\s*bullet)",
    re.IGNORECASE,
)
BULLET_LIMIT_CLAIM_RE = re.compile(
    r"(?:<=|\u2264|under|at\s+most|below|max(?:imum)?\s*(?:of)?)\s*(\d+)\s*bullets?",
    re.IGNORECASE,
)

SECTION_KEYWORDS: Dict[str, Tuple[str, ...]] = {
    "problem": (
        "problem", "motivation", "background", "challenge", "gap", "research question",
        "introduction", "\u95ee\u9898", "\u80cc\u666f", "\u52a8\u673a", "\u6311\u6218",
    ),
    "method": (
        "method", "approach", "framework", "architecture", "algorithm", "model",
        "pipeline", "design", "formulation", "\u65b9\u6cd5", "\u6846\u67b6", "\u6a21\u578b", "\u7b97\u6cd5",
    ),
    "results": (
        "result", "experiment", "evaluation", "ablation", "benchmark", "performance",
        "finding", "accuracy", "quantitative", "\u7ed3\u679c", "\u5b9e\u9a8c", "\u8bc4\u4f30", "\u6d88\u878d",
    ),
    "limitations": (
        "limitation", "conclusion", "takeaway", "future work", "discussion", "threat",
        "boundary", "scope", "\u5c40\u9650", "\u9650\u5236", "\u7ed3\u8bba", "\u603b\u7ed3", "\u8ba8\u8bba",
    ),
}

EXEMPT_SLIDE_ROLES = {
    "title", "cover", "outline", "agenda", "toc", "section", "divider",
    "thank_you", "thanks", "closing", "qa", "q&a", "references", "backup", "appendix",
}


def count_text_units(text: str) -> Tuple[int, int]:
    """Return (english_words, cjk_chars) for mixed EN/ZH text."""
    cjk_chars = len(CJK_RE.findall(text))
    non_cjk = CJK_RE.sub(" ", text)
    en_words = len(re.findall(r"[A-Za-z0-9]+(?:['.-][A-Za-z0-9]+)*", non_cjk))
    return en_words, cjk_chars


def effective_word_count(text: str) -> float:
    """Normalized word count where 2 CJK chars ~= 1 English word."""
    en_words, cjk_chars = count_text_units(text)
    return en_words + (cjk_chars / 2.0)


def tokenize_for_overlap(text: str) -> Set[str]:
    tokens = set(re.findall(r"[a-z0-9]+", text.lower()))
    tokens.update(CJK_RE.findall(text))
    return {t for t in tokens if len(t) > 1 or CJK_RE.match(t)}


def sha256_file(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as fh:
        for chunk in iter(lambda: fh.read(65536), b""):
            h.update(chunk)
    return h.hexdigest()


def resolve_candidate_path(raw: str, base_dirs: Iterable[Path]) -> Optional[Path]:
    """Resolve absolute (/input/..., /app/...) or relative paths without failing."""
    if not raw or not isinstance(raw, str):
        return None
    p = Path(raw)
    if p.is_absolute():
        return p if p.exists() else None
    for base in base_dirs:
        cand = base / p
        if cand.exists():
            return cand
    return None


def extract_fig_tab_refs(text: str) -> Tuple[Set[str], Set[str]]:
    figs: Set[str] = set()
    tabs: Set[str] = set()
    for m in FIG_RE.finditer(text):
        num = (m.group(1) or m.group(2) or "").strip()
        if num:
            # Normalize leading number so Fig. 2a matches Fig. 2
            base = re.match(r"(\d+)", num)
            if base:
                figs.add(base.group(1))
    for m in TAB_RE.finditer(text):
        num = (m.group(1) or m.group(2) or "").strip()
        if num:
            base = re.match(r"(\d+)", num)
            if base:
                tabs.add(base.group(1))
    return figs, tabs


def extract_quant_tokens(text: str) -> Set[Tuple[str, str]]:
    out: Set[Tuple[str, str]] = set()
    for m in QUANT_RE.finditer(text):
        val = m.group(1)
        unit = m.group(2).lower().replace("\u00d7", "x").replace("\u00b5m", "um")
        out.add((val, unit))
    return out


def quant_matches_source(val: str, unit: str, source_tokens: Set[Tuple[str, str]], source_text: str) -> bool:
    if (val, unit) in source_tokens:
        return True
    # Allow rounding tolerance (e.g. 94.23% -> 94.2%) with same unit
    try:
        v_num = float(val)
    except ValueError:
        return False
    for s_val, s_unit in source_tokens:
        if s_unit != unit:
            continue
        try:
            s_num = float(s_val)
        except ValueError:
            continue
        tol = max(0.05, abs(s_num) * 0.005)
        if abs(v_num - s_num) <= tol:
            return True
    # Also check raw numeric presence when unit wording differs slightly in prose
    if re.search(rf"(?<![0-9.]){re.escape(val)}(?![0-9.])", source_text):
        return True
    return False


def _slide_index_from_name(name: str) -> int:
    m = re.search(r"slide(\d+)\.xml$", name)
    return int(m.group(1)) if m else 999999


def _parse_notes_text(zf: zipfile.ZipFile, slide_path: str) -> str:
    slide_name = Path(slide_path).name
    rels_path = f"ppt/slides/_rels/{slide_name}.rels"
    if rels_path not in zf.namelist():
        return ""
    try:
        rels_root = ET.fromstring(zf.read(rels_path))
    except ET.ParseError:
        return ""
    notes_target: Optional[str] = None
    for rel in rels_root.findall("rel:Relationship", NS):
        rtype = rel.attrib.get("Type", "")
        if rtype.endswith("/notesSlide"):
            notes_target = rel.attrib.get("Target", "")
            break
    if not notes_target:
        return ""
    # Resolve relative target like ../notesSlides/notesSlide1.xml
    norm = Path("ppt/slides") / notes_target
    parts: List[str] = []
    for part in norm.parts:
        if part == "..":
            if parts:
                parts.pop()
        elif part != ".":
            parts.append(part)
    notes_zip_path = "/".join(parts)
    if notes_zip_path not in zf.namelist():
        return ""
    try:
        nroot = ET.fromstring(zf.read(notes_zip_path))
    except ET.ParseError:
        return ""
    texts: List[str] = []
    for p_el in nroot.findall(".//a:p", NS):
        ptxt = "".join((t.text or "") for t in p_el.findall(".//a:t", NS)).strip()
        if ptxt and not ptxt.isdigit():
            texts.append(ptxt)
    return "\n".join(texts)


def _extract_bbox(elem: ET.Element) -> Optional[Tuple[int, int, int, int]]:
    xfrm = elem.find(".//p:spPr/a:xfrm", NS)
    if xfrm is None:
        xfrm = elem.find(".//p:xfrm", NS)
    if xfrm is None:
        return None
    off = xfrm.find("a:off", NS)
    ext = xfrm.find("a:ext", NS)
    if off is None or ext is None:
        return None
    try:
        x = int(off.attrib.get("x", "0"))
        y = int(off.attrib.get("y", "0"))
        cx = int(ext.attrib.get("cx", "0"))
        cy = int(ext.attrib.get("cy", "0"))
    except ValueError:
        return None
    if cx <= 0 or cy <= 0:
        return None
    return (x, y, x + cx, y + cy)


def _overlap_ratio(a: Tuple[int, int, int, int], b: Tuple[int, int, int, int]) -> float:
    ix1 = max(a[0], b[0])
    iy1 = max(a[1], b[1])
    ix2 = min(a[2], b[2])
    iy2 = min(a[3], b[3])
    if ix2 <= ix1 or iy2 <= iy1:
        return 0.0
    inter = (ix2 - ix1) * (iy2 - iy1)
    area_a = max(1, (a[2] - a[0]) * (a[3] - a[1]))
    area_b = max(1, (b[2] - b[0]) * (b[3] - b[1]))
    return inter / float(min(area_a, area_b))


def inspect_pptx(
    pptx_path: Path,
    template_path: Optional[Path],
    errors: List[Dict[str, Any]],
    warnings: List[Dict[str, Any]],
    max_words_per_slide: int = 120,
    max_bullets_per_list: int = 6,
) -> Dict[str, Any]:
    metrics: Dict[str, Any] = {
        "pptx_path": str(pptx_path),
        "slide_count": 0,
        "slides": [],
        "slide_word_counts": {},
        "slide_size_emu": None,
        "has_notes_count": 0,
        "min_font_pt": None,
        "max_words_per_slide_limit": max_words_per_slide,
        "max_bullets_per_list_limit": max_bullets_per_list,
    }
    if not pptx_path.exists():
        errors.append({
            "code": "PPTX_MISSING",
            "message": f"PPTX file does not exist: {pptx_path}",
        })
        return metrics

    try:
        zf = zipfile.ZipFile(pptx_path, "r")
    except (zipfile.BadZipFile, OSError) as exc:
        errors.append({
            "code": "PPTX_CORRUPT_ZIP",
            "message": f"Invalid or corrupt .pptx archive: {exc}",
        })
        return metrics

    with zf:
        names = set(zf.namelist())
        for req in ("[Content_Types].xml", "ppt/presentation.xml"):
            if req not in names:
                errors.append({
                    "code": "PPTX_MISSING_OOXML_PART",
                    "message": f"Missing required OOXML part: {req}",
                })
                return metrics

        try:
            pres_root = ET.fromstring(zf.read("ppt/presentation.xml"))
        except ET.ParseError as exc:
            errors.append({
                "code": "PPTX_CORRUPT_XML",
                "message": f"Malformed ppt/presentation.xml: {exc}",
            })
            return metrics

        sld_sz = pres_root.find("p:sldSz", NS)
        slide_w = int(sld_sz.attrib.get("cx", "12192000")) if sld_sz is not None else 12192000
        slide_h = int(sld_sz.attrib.get("cy", "6858000")) if sld_sz is not None else 6858000
        metrics["slide_size_emu"] = [slide_w, slide_h]

        slide_files = sorted(
            [n for n in names if re.match(r"^ppt/slides/slide\d+\.xml$", n)],
            key=_slide_index_from_name,
        )
        metrics["slide_count"] = len(slide_files)
        if not slide_files:
            errors.append({
                "code": "PPTX_NO_SLIDES",
                "message": "Presentation contains zero slides.",
            })
            return metrics

        # Optional template conformance check
        if template_path is not None and template_path.exists():
            try:
                with zipfile.ZipFile(template_path, "r") as tzf:
                    t_pres = ET.fromstring(tzf.read("ppt/presentation.xml"))
                    t_sz = t_pres.find("p:sldSz", NS)
                    if t_sz is not None:
                        tw = int(t_sz.attrib.get("cx", "0"))
                        th = int(t_sz.attrib.get("cy", "0"))
                        if tw > 0 and th > 0 and (tw != slide_w or th != slide_h):
                            errors.append({
                                "code": "TEMPLATE_SIZE_MISMATCH",
                                "message": (
                                    f"Slide size {slide_w}x{slide_h} EMU does not match "
                                    f"template size {tw}x{th} EMU."
                                ),
                            })
                    t_masters = {n for n in tzf.namelist() if n.startswith("ppt/slideMasters/")}
                    p_masters = {n for n in names if n.startswith("ppt/slideMasters/")}
                    if t_masters and not p_masters:
                        errors.append({
                            "code": "TEMPLATE_MASTER_LOST",
                            "message": "Output .pptx stripped slideMaster parts from template.",
                        })
            except Exception as exc:
                warnings.append({
                    "code": "TEMPLATE_INSPECT_WARN",
                    "message": f"Could not inspect template {template_path}: {exc}",
                })

        global_min_font: Optional[float] = None
        for idx, sfile in enumerate(slide_files, start=1):
            try:
                sroot = ET.fromstring(zf.read(sfile))
            except ET.ParseError as exc:
                errors.append({
                    "code": "SLIDE_CORRUPT_XML",
                    "slide": idx,
                    "message": f"Slide {idx} XML is malformed: {exc}",
                })
                continue

            paragraphs: List[str] = []
            all_slide_texts: List[str] = []
            title_text = ""
            font_sizes_pt: List[float] = []
            content_boxes: List[Tuple[str, Tuple[int, int, int, int]]] = []
            text_shape_count = 0
            pic_count = 0
            table_count = 0
            max_bullets = 0

            sp_tree = sroot.find(".//p:cSld/p:spTree", NS)
            if sp_tree is not None:
                for child in list(sp_tree):
                    tag = child.tag.split("}")[-1]
                    bbox = _extract_bbox(child)
                    is_bg = False
                    if bbox is not None:
                        w = bbox[2] - bbox[0]
                        h = bbox[3] - bbox[1]
                        if w >= slide_w * 0.92 and h >= slide_h * 0.92:
                            is_bg = True

                    if tag == "sp":
                        nv = child.find("p:nvSpPr", NS)
                        ph = nv.find(".//p:ph", NS) if nv is not None else None
                        ph_type = ph.attrib.get("type", "") if ph is not None else ""
                        shape_paras: List[str] = []
                        for p_el in child.findall(".//a:p", NS):
                            ptxt = "".join((t.text or "") for t in p_el.findall(".//a:t", NS)).strip()
                            if ptxt:
                                shape_paras.append(ptxt)
                            for rpr in p_el.findall(".//a:rPr", NS) + p_el.findall(".//a:defRPr", NS):
                                sz_attr = rpr.attrib.get("sz")
                                if sz_attr and sz_attr.isdigit():
                                    pt = int(sz_attr) / 100.0
                                    font_sizes_pt.append(pt)
                        if shape_paras:
                            text_shape_count += 1
                            all_slide_texts.extend(shape_paras)
                            if ph_type in ("title", "ctrTitle") and not title_text:
                                title_text = " ".join(shape_paras)
                            elif ph_type not in ("ftr", "sldNum", "dt"):
                                paragraphs.extend(shape_paras)
                                if len(shape_paras) > max_bullets:
                                    max_bullets = len(shape_paras)
                                if len(shape_paras) > max_bullets_per_list:
                                    errors.append({
                                        "code": "BULLET_LIST_OVERFLOW",
                                        "slide": idx,
                                        "bullet_count": len(shape_paras),
                                        "limit": max_bullets_per_list,
                                        "message": (
                                            f"Slide {idx} text frame has {len(shape_paras)} items/bullets, "
                                            f"exceeding limit ({max_bullets_per_list}); split or distill."
                                        ),
                                    })
                            if bbox is not None and not is_bg and ph_type not in ("ftr", "sldNum", "dt"):
                                content_boxes.append((f"text:{shape_paras[0][:24]}", bbox))
                    elif tag == "pic":
                        pic_count += 1
                        if bbox is not None and not is_bg:
                            content_boxes.append((f"pic:{pic_count}", bbox))
                    elif tag == "graphicFrame":
                        if child.find(".//a:tbl", NS) is not None:
                            table_count += 1
                            for p_el in child.findall(".//a:p", NS):
                                ptxt = "".join((t.text or "") for t in p_el.findall(".//a:t", NS)).strip()
                                if ptxt:
                                    paragraphs.append(ptxt)
                                    all_slide_texts.append(ptxt)
                                for rpr in p_el.findall(".//a:rPr", NS):
                                    sz_attr = rpr.attrib.get("sz")
                                    if sz_attr and sz_attr.isdigit():
                                        font_sizes_pt.append(int(sz_attr) / 100.0)
                        if bbox is not None and not is_bg:
                            content_boxes.append((f"graphic:{table_count or 1}", bbox))

            if not title_text and paragraphs:
                title_text = paragraphs[0]

            full_text = "\n".join(all_slide_texts).strip() if all_slide_texts else "\n".join([title_text] + paragraphs).strip()
            body_text = "\n".join(paragraphs).strip()
            total_words_f = effective_word_count(full_text)
            word_count: Any = int(total_words_f) if total_words_f == int(total_words_f) else round(total_words_f, 1)
            body_words = effective_word_count(body_text)
            max_para_words = max((effective_word_count(p) for p in paragraphs), default=0.0)

            # Programmatic per-slide word-count gate (default <= 120 words/slide)
            if total_words_f > max_words_per_slide:
                errors.append({
                    "code": "SLIDE_WORD_LIMIT_EXCEEDED",
                    "slide": idx,
                    "word_count": word_count,
                    "limit": max_words_per_slide,
                    "message": (
                        f"Slide {idx} has {word_count} words, exceeding --max-words-per-slide "
                        f"limit ({max_words_per_slide}); tighten copy for speakable density."
                    ),
                })

            # Hard error: raw wall-of-text paragraph dump
            if max_para_words > 95 or body_words > 220:
                errors.append({
                    "code": "WALL_OF_TEXT",
                    "slide": idx,
                    "message": (
                        f"Slide {idx} has excessive dense text (max paragraph ~{max_para_words:.0f} "
                        f"words, body ~{body_words:.0f} words); distill into concise speakable points."
                    ),
                })
            elif body_words > 140 and total_words_f <= max_words_per_slide:
                warnings.append({
                    "code": "DENSE_SLIDE_TEXT",
                    "slide": idx,
                    "message": f"Slide {idx} body is dense (~{body_words:.0f} words); consider trimming.",
                })

            # Font size floor check
            slide_min_font = min(font_sizes_pt) if font_sizes_pt else None
            if slide_min_font is not None:
                if global_min_font is None or slide_min_font < global_min_font:
                    global_min_font = slide_min_font
                if slide_min_font < 10.0:
                    errors.append({
                        "code": "UNREADABLE_FONT_SIZE",
                        "slide": idx,
                        "message": f"Slide {idx} contains text at {slide_min_font:.1f}pt (<10pt floor).",
                    })
                elif slide_min_font < 12.0:
                    warnings.append({
                        "code": "SMALL_FONT_SIZE",
                        "slide": idx,
                        "message": f"Slide {idx} contains text at {slide_min_font:.1f}pt (<12pt recommended).",
                    })

            # Shape clipping check (>3% outside canvas)
            margin_x = int(slide_w * 0.03)
            margin_y = int(slide_h * 0.03)
            for label, (x1, y1, x2, y2) in content_boxes:
                if x1 < -margin_x or y1 < -margin_y or x2 > slide_w + margin_x or y2 > slide_h + margin_y:
                    errors.append({
                        "code": "SHAPE_CLIPPED",
                        "slide": idx,
                        "message": f"Slide {idx} shape '{label}' extends outside slide bounds.",
                    })

            # Shape overlap check (>25% of smaller box)
            for i in range(len(content_boxes)):
                for j in range(i + 1, len(content_boxes)):
                    lbl_i, box_i = content_boxes[i]
                    lbl_j, box_j = content_boxes[j]
                    ov = _overlap_ratio(box_i, box_j)
                    if ov > 0.25:
                        errors.append({
                            "code": "SHAPE_OVERLAP",
                            "slide": idx,
                            "message": (
                                f"Slide {idx} shapes '{lbl_i}' and '{lbl_j}' overlap by "
                                f"{ov * 100:.0f}% (>25% threshold)."
                            ),
                        })

            # Rasterized full-slide image check
            if pic_count >= 1 and text_shape_count == 0 and table_count == 0:
                warnings.append({
                    "code": "NON_EDITABLE_RASTER_SLIDE",
                    "slide": idx,
                    "message": f"Slide {idx} has image(s) only with zero editable text shapes.",
                })

            # Speaker notes check
            notes_text = _parse_notes_text(zf, sfile)
            if notes_text:
                metrics["has_notes_count"] += 1
                if idx > 1 and body_text:
                    s_toks = tokenize_for_overlap(body_text)
                    n_toks = tokenize_for_overlap(notes_text)
                    if s_toks and n_toks:
                        jaccard = len(s_toks & n_toks) / float(len(s_toks | n_toks))
                        if jaccard > 0.85 and len(n_toks - s_toks) < 4:
                            warnings.append({
                                "code": "VERBATIM_SPEAKER_NOTES",
                                "slide": idx,
                                "message": (
                                    f"Slide {idx} speaker notes repeat on-slide text verbatim "
                                    f"(overlap={jaccard:.2f}); add transition cues and Q&A context."
                                ),
                            })
            elif idx > 1:
                warnings.append({
                    "code": "MISSING_SPEAKER_NOTES",
                    "slide": idx,
                    "message": f"Slide {idx} has no speaker notes in ppt/notesSlides.",
                })

            figs, tabs = extract_fig_tab_refs(full_text + "\n" + notes_text)
            metrics["slide_word_counts"][str(idx)] = word_count
            metrics["slides"].append({
                "slide": idx,
                "title": title_text,
                "word_count": word_count,
                "body_words": round(body_words, 1),
                "max_para_words": round(max_para_words, 1),
                "max_bullets": max_bullets,
                "min_font_pt": slide_min_font,
                "pic_count": pic_count,
                "table_count": table_count,
                "has_notes": bool(notes_text),
                "fig_refs": sorted(figs),
                "tab_refs": sorted(tabs),
                "full_text": full_text,
                "notes_text": notes_text,
            })

        metrics["min_font_pt"] = global_min_font
    return metrics


def inspect_result_json(
    result_data: Dict[str, Any],
    base_dirs: List[Path],
    pptx_metrics: Optional[Dict[str, Any]],
    source_text: Optional[str],
    max_slides_override: Optional[int],
    talk_minutes_override: Optional[float],
    errors: List[Dict[str, Any]],
    warnings: List[Dict[str, Any]],
) -> Dict[str, Any]:
    summary: Dict[str, Any] = {}
    status = str(result_data.get("status", "completed")).lower().strip()
    summary["declared_status"] = status

    # Law 2: sources[] accepts plain strings OR objects; verify optional sha256 when declared
    sources = result_data.get("sources")
    if isinstance(sources, list):
        summary["source_count"] = len(sources)
        for idx, item in enumerate(sources):
            if isinstance(item, str):
                continue
            if isinstance(item, dict):
                declared_sha = item.get("sha256")
                raw_path = item.get("path") or item.get("file") or item.get("uri")
                if declared_sha and isinstance(declared_sha, str) and raw_path:
                    resolved = resolve_candidate_path(str(raw_path), base_dirs)
                    if resolved and resolved.is_file():
                        actual = sha256_file(resolved)
                        if actual.lower() != declared_sha.lower():
                            errors.append({
                                "code": "SOURCE_SHA256_MISMATCH",
                                "message": f"sources[{idx}] sha256 mismatch for {raw_path}.",
                            })
            else:
                warnings.append({
                    "code": "SOURCE_ENTRY_UNUSUAL_TYPE",
                    "message": f"sources[{idx}] is neither string nor object.",
                })
    elif sources is not None:
        warnings.append({
            "code": "SOURCES_NOT_LIST",
            "message": "Field 'sources' should be a list of strings or objects.",
        })

    # Law 2: uncertainties[] accepts plain strings OR objects
    uncertainties = result_data.get("uncertainties")
    if status in ("partial", "blocked", "failed"):
        if not isinstance(uncertainties, list) or len(uncertainties) == 0:
            warnings.append({
                "code": "PARTIAL_WITHOUT_UNCERTAINTIES",
                "message": f"Status is '{status}' but 'uncertainties' is empty; disclose exact limits.",
            })

    # Collect slide metadata from result.json (supports multiple native contract shapes)
    slide_records: List[Dict[str, Any]] = []
    for key in ("slides", "evidence_map", "slide_map", "slide_evidence_map"):
        val = result_data.get(key)
        if isinstance(val, list) and val and all(isinstance(x, dict) for x in val):
            slide_records = val
            break

    # Check schematic-vs-experimental-data and prior-work-vs-this-paper attribution traps
    for idx, rec in enumerate(slide_records, start=1):
        snum = rec.get("slide") or rec.get("slide_number") or rec.get("index") or idx
        role = str(rec.get("role") or rec.get("type") or "").lower().strip()
        vis_kind = str(rec.get("visual_type") or rec.get("figure_type") or "").lower()
        presented_as = str(rec.get("presented_as") or rec.get("claim_type") or "").lower()
        if "schematic" in vis_kind and any(k in presented_as for k in ("experiment", "empirical", "data")):
            errors.append({
                "code": "SCHEMATIC_AS_EXPERIMENTAL_DATA",
                "slide": snum,
                "message": f"Slide {snum} presents a schematic diagram as experimental data.",
            })
        origin = str(rec.get("result_origin") or rec.get("attribution") or "").lower()
        claimed_as = str(rec.get("claimed_as") or "").lower()
        if any(k in origin for k in ("prior", "other", "baseline", "external")) and any(
            k in claimed_as for k in ("ours", "this_paper", "proposed")
        ):
            errors.append({
                "code": "PRIOR_WORK_MISATTRIBUTED",
                "slide": snum,
                "message": f"Slide {snum} attributes prior/external work results as this paper's own.",
            })

        # Evidence locator grounding for content slides
        if role not in EXEMPT_SLIDE_ROLES:
            loc = (
                rec.get("locator")
                or rec.get("source_locator")
                or rec.get("evidence")
                or rec.get("paper_locator")
                or rec.get("citations")
                or rec.get("figure_ref")
                or rec.get("table_ref")
            )
            has_loc = bool(loc) if not isinstance(loc, list) else len(loc) > 0
            if not has_loc:
                # Check if claim/text itself has an explicit locator
                blob = json.dumps(rec, ensure_ascii=False)
                if not LOCATOR_RE.search(blob):
                    errors.append({
                        "code": "UNATTRIBUTED_SLIDE_EVIDENCE",
                        "slide": snum,
                        "message": f"Content slide {snum} has no traceable paper locator (Fig/Table/Sec/Page).",
                    })

    # Slide budget & talk duration checks
    slide_count = (
        pptx_metrics["slide_count"]
        if pptx_metrics and pptx_metrics.get("slide_count", 0) > 0
        else len(slide_records)
    )
    backup_count = int(result_data.get("backup_slide_count") or 0)
    if backup_count == 0 and slide_records:
        backup_count = sum(
            1 for r in slide_records
            if str(r.get("role") or r.get("type") or "").lower() in ("backup", "appendix")
        )
    main_slides = max(0, slide_count - backup_count)
    summary["slide_count"] = slide_count
    summary["main_slide_count"] = main_slides

    max_slides = max_slides_override
    if max_slides is None:
        raw_max = result_data.get("max_slides") or result_data.get("slide_budget")
        if isinstance(raw_max, (int, float)) and raw_max > 0:
            max_slides = int(raw_max)
    if max_slides is not None and main_slides > max_slides:
        errors.append({
            "code": "SLIDE_BUDGET_EXCEEDED",
            "message": f"Main slide count ({main_slides}) exceeds allowed budget ({max_slides}).",
        })

    talk_minutes = talk_minutes_override
    if talk_minutes is None:
        raw_min = result_data.get("talk_minutes") or result_data.get("duration_minutes")
        if isinstance(raw_min, (int, float)) and raw_min > 0:
            talk_minutes = float(raw_min)
    if talk_minutes is not None and main_slides > 0:
        pace = talk_minutes / float(main_slides)
        summary["minutes_per_main_slide"] = round(pace, 2)
        if pace < 0.45:
            warnings.append({
                "code": "PACING_TOO_FAST",
                "message": (
                    f"{main_slides} main slides for a {talk_minutes:.0f}-min talk "
                    f"({pace:.2f} min/slide); trim or move details to backup slides."
                ),
            })
        elif pace > 2.8:
            warnings.append({
                "code": "PACING_TOO_SPARSE",
                "message": (
                    f"Only {main_slides} main slides for a {talk_minutes:.0f}-min talk "
                    f"({pace:.2f} min/slide); verify storyline completeness."
                ),
            })

    # Core paper section coverage check (only for completed decks with >=4 slides)
    combined_corpus_parts: List[str] = []
    if pptx_metrics:
        for s in pptx_metrics.get("slides", []):
            combined_corpus_parts.append(s.get("full_text", ""))
            combined_corpus_parts.append(s.get("notes_text", ""))
    for rec in slide_records:
        combined_corpus_parts.append(json.dumps(rec, ensure_ascii=False))
    combined_corpus = "\n".join(combined_corpus_parts).lower()

    if status == "completed" and slide_count >= 4:
        missing_sections: List[str] = []
        for sec_name, kws in SECTION_KEYWORDS.items():
            if not any(kw in combined_corpus for kw in kws):
                missing_sections.append(sec_name)
        summary["missing_core_sections"] = missing_sections
        # Method and results are strictly mandatory for any completed academic paper deck
        critical_missing = [s for s in missing_sections if s in ("method", "results", "limitations")]
        if critical_missing:
            errors.append({
                "code": "MISSING_CORE_PAPER_SECTION",
                "message": f"Completed deck is missing core paper section(s): {', '.join(critical_missing)}.",
            })

    # Cross-check figure/table IDs and numeric values against source paper text
    if source_text:
        src_figs, src_tabs = extract_fig_tab_refs(source_text)
        src_quants = extract_quant_tokens(source_text)

        deck_text_chunks: List[Tuple[int, str]] = []
        if pptx_metrics and pptx_metrics.get("slides"):
            for s in pptx_metrics["slides"]:
                deck_text_chunks.append((s["slide"], s["full_text"]))
        else:
            for idx, rec in enumerate(slide_records, start=1):
                deck_text_chunks.append((idx, json.dumps(rec, ensure_ascii=False)))

        for snum, stxt in deck_text_chunks:
            d_figs, d_tabs = extract_fig_tab_refs(stxt)
            if src_figs:
                for f_id in sorted(d_figs - src_figs):
                    errors.append({
                        "code": "NONEXISTENT_FIGURE_REF",
                        "slide": snum,
                        "message": f"Slide {snum} cites Figure {f_id}, which is not found in source paper.",
                    })
            if src_tabs:
                for t_id in sorted(d_tabs - src_tabs):
                    errors.append({
                        "code": "NONEXISTENT_TABLE_REF",
                        "slide": snum,
                        "message": f"Slide {snum} cites Table {t_id}, which is not found in source paper.",
                    })
            for val, unit in sorted(extract_quant_tokens(stxt)):
                if not quant_matches_source(val, unit, src_quants, source_text):
                    errors.append({
                        "code": "UNGROUNDED_NUMERIC_CLAIM",
                        "slide": snum,
                        "message": (
                            f"Slide {snum} quantitative value '{val}{unit}' is not grounded "
                            f"in source paper text."
                        ),
                    })

    return summary


def find_pptx_from_result(result_data: Dict[str, Any], base_dirs: List[Path]) -> Optional[Path]:
    for key in ("pptx_path", "presentation_path", "output_pptx", "deck_path", "slides_path"):
        val = result_data.get(key)
        if isinstance(val, str):
            resolved = resolve_candidate_path(val, base_dirs)
            if resolved:
                return resolved
    artifacts = result_data.get("artifacts") or result_data.get("outputs")
    if isinstance(artifacts, list):
        for item in artifacts:
            raw = item if isinstance(item, str) else (item.get("path") if isinstance(item, dict) else None)
            if isinstance(raw, str) and raw.lower().endswith(".pptx"):
                resolved = resolve_candidate_path(raw, base_dirs)
                if resolved:
                    return resolved
    return None


def find_report_from_result(result_data: Dict[str, Any], base_dirs: List[Path]) -> Optional[Path]:
    for key in ("report_path", "qa_report_path", "markdown_report"):
        val = result_data.get(key)
        if isinstance(val, str):
            resolved = resolve_candidate_path(val, base_dirs)
            if resolved and resolved.is_file():
                return resolved
    artifacts = result_data.get("artifacts") or result_data.get("outputs")
    if isinstance(artifacts, list):
        for item in artifacts:
            raw = item if isinstance(item, str) else (item.get("path") if isinstance(item, dict) else None)
            if isinstance(raw, str) and raw.lower().endswith(".md"):
                resolved = resolve_candidate_path(raw, base_dirs)
                if resolved and resolved.is_file():
                    return resolved
    return None


def check_report_contradictions(
    pptx_metrics: Optional[Dict[str, Any]],
    result_data: Optional[Dict[str, Any]],
    report_text: Optional[str],
    max_words_per_slide: int,
    errors: List[Dict[str, Any]],
) -> None:
    """Catch contradictions between declared word/bullet counts or ceiling claims and actual .pptx."""
    if not pptx_metrics or not pptx_metrics.get("slides"):
        return

    actual_by_slide: Dict[int, Tuple[float, int]] = {
        int(s["slide"]): (float(s.get("word_count", 0)), int(s.get("max_bullets", 0)))
        for s in pptx_metrics["slides"]
    }

    # 1. Check per-slide declared word_count in result.json against actual .pptx counts
    if result_data is not None:
        checked_slides: Set[int] = set()
        for key in ("slides", "evidence_map", "slide_outline", "slide_map", "slide_evidence_map"):
            val = result_data.get(key)
            if not (isinstance(val, list) and val and all(isinstance(x, dict) for x in val)):
                continue
            for idx, rec in enumerate(val, start=1):
                snum_raw = rec.get("slide") or rec.get("slide_number") or rec.get("index") or idx
                try:
                    snum = int(snum_raw)
                except (TypeError, ValueError):
                    continue
                if snum in checked_slides or snum not in actual_by_slide:
                    continue
                declared = rec.get("word_count")
                if declared is None:
                    declared = rec.get("words")
                if isinstance(declared, (int, float)):
                    checked_slides.add(snum)
                    actual_wc, _ = actual_by_slide[snum]
                    crossed_gate = declared <= max_words_per_slide < actual_wc
                    if crossed_gate or abs(float(declared) - actual_wc) > 5.0:
                        errors.append({
                            "code": "REPORT_WORD_COUNT_CONTRADICTION",
                            "slide": snum,
                            "declared_word_count": declared,
                            "actual_word_count": pptx_metrics["slide_word_counts"].get(str(snum), actual_wc),
                            "message": (
                                f"Slide {snum} result.json declares word_count={declared}, "
                                f"but actual .pptx has {pptx_metrics['slide_word_counts'].get(str(snum), actual_wc)} words."
                            ),
                        })

    # 2. Check ceiling claims ("<= 120 words", "<= 6 bullets") in markdown report & result.json summaries
    claim_sources: List[Tuple[str, str]] = []
    if report_text:
        claim_sources.append(("report", report_text))
    if result_data is not None:
        for key in ("summary", "grounding_checks", "qa_summary", "notes"):
            val = result_data.get(key)
            if val is not None:
                claim_sources.append((f"result.{key}", val if isinstance(val, str) else json.dumps(val, ensure_ascii=False)))

    seen_word_claims: Set[Tuple[str, int]] = set()
    seen_bullet_claims: Set[Tuple[str, int]] = set()
    for src_label, blob in claim_sources:
        for m in WORD_LIMIT_CLAIM_RE.finditer(blob):
            claimed = int(m.group(1))
            if claimed < 40 or (src_label, claimed) in seen_word_claims:
                continue
            offenders = [
                (snum, pptx_metrics["slide_word_counts"].get(str(snum), wc))
                for snum, (wc, _) in sorted(actual_by_slide.items())
                if wc > claimed
            ]
            if offenders:
                seen_word_claims.add((src_label, claimed))
                detail = ", ".join(f"Slide {s}={w}" for s, w in offenders)
                errors.append({
                    "code": "REPORT_WORD_COUNT_CONTRADICTION",
                    "source": src_label,
                    "claimed_limit": claimed,
                    "offending_slides": [{"slide": s, "word_count": w} for s, w in offenders],
                    "message": (
                        f"{src_label} claims <= {claimed} words/slide, "
                        f"contradicted by actual .pptx ({detail})."
                    ),
                })

        for m in BULLET_LIMIT_CLAIM_RE.finditer(blob):
            claimed_b = int(m.group(1))
            if claimed_b < 1 or claimed_b > 20 or (src_label, claimed_b) in seen_bullet_claims:
                continue
            offenders_b = [
                (snum, mb)
                for snum, (_, mb) in sorted(actual_by_slide.items())
                if mb > claimed_b
            ]
            if offenders_b:
                seen_bullet_claims.add((src_label, claimed_b))
                detail = ", ".join(f"Slide {s}={b}" for s, b in offenders_b)
                errors.append({
                    "code": "REPORT_WORD_COUNT_CONTRADICTION",
                    "source": src_label,
                    "claimed_bullet_limit": claimed_b,
                    "offending_slides": [{"slide": s, "max_bullets": b} for s, b in offenders_b],
                    "message": (
                        f"{src_label} claims <= {claimed_b} bullets/list, "
                        f"contradicted by actual .pptx ({detail})."
                    ),
                })


def main(argv: Optional[List[str]] = None) -> int:
    parser = argparse.ArgumentParser(
        description="Audit paper-to-academic-PPT deliverables (.pptx + result.json)."
    )
    parser.add_argument("--result", type=str, default=None, help="Path to result.json")
    parser.add_argument("--pptx", type=str, default=None, help="Path to output .pptx")
    parser.add_argument("--source", type=str, default=None, help="Optional source paper text/md file")
    parser.add_argument("--template", type=str, default=None, help="Optional template .pptx file")
    parser.add_argument("--report", type=str, default=None, help="Optional markdown QA report to cross-check word/bullet claims")
    parser.add_argument("--max-slides", type=int, default=None, help="Optional main slide budget limit")
    parser.add_argument("--max-words-per-slide", type=int, default=120, help="Per-slide total word limit (default: 120)")
    parser.add_argument("--max-bullets-per-list", type=int, default=6, help="Max items/bullets per text frame (default: 6)")
    parser.add_argument("--talk-minutes", type=float, default=None, help="Optional talk duration in minutes")
    parser.add_argument("--output", type=str, default=None, help="Optional JSON report output path")
    parser.add_argument(
        "--strict",
        action="store_true",
        help="Exit with code 1 if any hard errors are found (default: non-blocking exit 0).",
    )
    args = parser.parse_args(argv)

    errors: List[Dict[str, Any]] = []
    warnings: List[Dict[str, Any]] = []
    base_dirs: List[Path] = [Path.cwd()]

    result_data: Optional[Dict[str, Any]] = None
    if args.result:
        res_path = Path(args.result)
        base_dirs.insert(0, res_path.parent)
        if not res_path.exists():
            errors.append({
                "code": "RESULT_JSON_MISSING",
                "message": f"Result JSON not found: {res_path}",
            })
        else:
            try:
                result_data = json.loads(res_path.read_text(encoding="utf-8"))
                if not isinstance(result_data, dict):
                    errors.append({
                        "code": "RESULT_JSON_NOT_OBJECT",
                        "message": "result.json root must be a JSON object.",
                    })
                    result_data = None
            except (json.JSONDecodeError, OSError) as exc:
                errors.append({
                    "code": "RESULT_JSON_INVALID",
                    "message": f"Failed to parse result.json: {exc}",
                })

    pptx_path: Optional[Path] = Path(args.pptx) if args.pptx else None
    if pptx_path is None and result_data is not None:
        pptx_path = find_pptx_from_result(result_data, base_dirs)

    template_path = Path(args.template) if args.template else None
    source_text: Optional[str] = None
    if args.source:
        sp = Path(args.source)
        if sp.exists() and sp.is_file():
            source_text = sp.read_text(encoding="utf-8", errors="replace")
        else:
            warnings.append({
                "code": "SOURCE_FILE_UNREADABLE",
                "message": f"Source paper text not found at {sp}; skipping source cross-check.",
            })

    pptx_metrics: Optional[Dict[str, Any]] = None
    if pptx_path is not None:
        pptx_metrics = inspect_pptx(
            pptx_path,
            template_path,
            errors,
            warnings,
            max_words_per_slide=args.max_words_per_slide,
            max_bullets_per_list=args.max_bullets_per_list,
        )
    elif result_data is None:
        errors.append({
            "code": "NO_INPUT_SPECIFIED",
            "message": "Provide at least --pptx or --result.",
        })

    report_path: Optional[Path] = Path(args.report) if args.report else None
    if report_path is None and result_data is not None:
        report_path = find_report_from_result(result_data, base_dirs)
    report_text: Optional[str] = None
    if report_path is not None:
        if report_path.exists() and report_path.is_file():
            report_text = report_path.read_text(encoding="utf-8", errors="replace")
        elif args.report:
            warnings.append({
                "code": "REPORT_FILE_UNREADABLE",
                "message": f"Report file not found at {report_path}; skipping report cross-check.",
            })

    result_summary: Dict[str, Any] = {}
    if result_data is not None:
        result_summary = inspect_result_json(
            result_data=result_data,
            base_dirs=base_dirs,
            pptx_metrics=pptx_metrics,
            source_text=source_text,
            max_slides_override=args.max_slides,
            talk_minutes_override=args.talk_minutes,
            errors=errors,
            warnings=warnings,
        )
    elif pptx_metrics is not None and source_text:
        # Allow standalone --pptx + --source fidelity audit without result.json
        result_summary = inspect_result_json(
            result_data={"status": "completed"},
            base_dirs=base_dirs,
            pptx_metrics=pptx_metrics,
            source_text=source_text,
            max_slides_override=args.max_slides,
            talk_minutes_override=args.talk_minutes,
            errors=errors,
            warnings=warnings,
        )

    check_report_contradictions(
        pptx_metrics=pptx_metrics,
        result_data=result_data,
        report_text=report_text,
        max_words_per_slide=args.max_words_per_slide,
        errors=errors,
    )

    # Strip raw slide text from final JSON output to keep report compact
    compact_pptx = None
    if pptx_metrics is not None:
        compact_pptx = {
            k: v for k, v in pptx_metrics.items() if k != "slides"
        }
        compact_pptx["slides"] = [
            {k: v for k, v in s.items() if k not in ("full_text", "notes_text")}
            for s in pptx_metrics.get("slides", [])
        ]

    report = {
        "passed": len(errors) == 0,
        "error_count": len(errors),
        "warning_count": len(warnings),
        "errors": errors,
        "warnings": warnings,
        "slide_word_counts": pptx_metrics.get("slide_word_counts", {}) if pptx_metrics else {},
        "summary": result_summary,
        "pptx_metrics": compact_pptx,
    }

    payload = json.dumps(report, ensure_ascii=False, indent=2)
    if args.output:
        out_p = Path(args.output)
        out_p.parent.mkdir(parents=True, exist_ok=True)
        out_p.write_text(payload + "\n", encoding="utf-8")
    print(payload)

    if args.strict and errors:
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
