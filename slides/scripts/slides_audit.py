#!/usr/bin/env python3
"""Deterministic OOXML slide inspection, evidence grounding, and result.json audit.

Pure Python 3 standard library implementation (no python-pptx required).
Subcommands:
  - inspect-pptx: structural, density, placeholder, and preview checks on a .pptx file
  - verify-grounding: cross-check slide numeric claims and source locators against evidence JSON
  - verify-result: validate Harbor result.json contract fields and preview artifact references
"""
from __future__ import annotations

import argparse
import json
import math
import posixpath
import re
import sys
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
TAG_P_NVSPPR = f"{{{NS_P}}}nvSpPr"
TAG_P_NVPR = f"{{{NS_P}}}nvPr"
TAG_P_PH = f"{{{NS_P}}}ph"
TAG_P_TXBODY = f"{{{NS_P}}}txBody"
TAG_P_SLDIDLST = f"{{{NS_P}}}sldIdLst"
TAG_P_SLDID = f"{{{NS_P}}}sldId"
TAG_A_P = f"{{{NS_A}}}p"
TAG_A_T = f"{{{NS_A}}}t"
TAG_A_TBL = f"{{{NS_A}}}tbl"
TAG_A_TR = f"{{{NS_A}}}tr"
TAG_A_TC = f"{{{NS_A}}}tc"
TAG_A_BLIP = f"{{{NS_A}}}blip"
ATTR_R_ID = f"{{{NS_R}}}id"
TAG_REL_ITEM = f"{{{NS_REL}}}Relationship"

SLIDE_PART_RE = re.compile(r"^ppt/slides/slide(\d+)\.xml$")

PLACEHOLDER_PATTERNS: Tuple[Tuple[str, re.Pattern[str]], ...] = (
    ("todo_tbd", re.compile(r"\b(?:TODO|TBD|FIXME)\b", re.IGNORECASE)),
    ("xxx_marker", re.compile(r"\bXXX\b")),
    ("click_to_add", re.compile(r"click\s+to\s+add", re.IGNORECASE)),
    ("lorem_ipsum", re.compile(r"lorem\s+ipsum", re.IGNORECASE)),
    ("unfilled_token", re.compile(r"\{\{[A-Z][A-Z0-9_]*\}\}")),
)

# Matches numbers including signed decimals, comma-grouped numbers, percentages, scientific notation,
# and numbers with attached unit/multiplier suffixes (e.g., 2.4x, 50ms, 3D).
NUMERIC_TOKEN_RE = re.compile(
    r"(?<![A-Za-z0-9_.])([+-]?(?:\d{1,3}(?:,\d{3})+|\d+)(?:\.\d+)?(?:[eE][+-]?\d+)?)\s*(%)?(?![0-9.])"
)
# Reference labels such as "Fig. 2", "Figure 3a", "Table 1", "Section 4.2", "Slide 5", "Eq. 1"
STRUCTURAL_REF_RE = re.compile(
    r"\b(?:fig(?:ure)?|table|tab|section|sec|slide|eq(?:uation)?|panel|appendix|ref(?:erence)?)\.?\s*\d+(?:\.\d+)?[a-z]?\b",
    re.IGNORECASE,
)
# Parenthesized citation years like "(2024)" or "(Smith et al., 2023)"
CITATION_YEAR_RE = re.compile(r"\([^)]*\b(?:19|20)\d{2}[a-z]?\b[^)]*\)")
LEADING_LIST_NUM_RE = re.compile(r"^\s*\d+[.)]\s+")

NON_BODY_PH_TYPES = {"sldNum", "ftr", "dt"}
TITLE_PH_TYPES = {"title", "ctrTitle"}
ALLOWED_STATUSES = {"completed", "partial", "failed", "blocked"}
PREVIEW_CONTAINER_KEYS = {
    "preview_artifacts",
    "previews",
    "preview_pdf",
    "preview_pngs",
    "render_artifacts",
    "artifacts",
    "outputs",
    "deliverables",
    "files",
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


def parse_pptx(pptx_path: Path) -> Dict[str, Any]:
    if not pptx_path.exists():
        raise FileNotFoundError(f"PPTX file not found: {pptx_path}")
    try:
        archive = ZipFile(pptx_path, "r")
    except BadZipFile as exc:
        raise ValueError(f"Invalid PPTX ZIP archive: {pptx_path}") from exc

    with archive:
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

            title_parts: List[str] = []
            text_boxes: List[Dict[str, Any]] = []
            body_bullets = 0
            visible_lines: List[str] = []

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

                if ph_type in NON_BODY_PH_TYPES:
                    continue

                box_text = "\n".join(paras)
                is_title = ph_type in TITLE_PH_TYPES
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
                    cell_paras = _extract_paragraphs(tc)
                    if cell_paras:
                        table_texts.extend(cell_paras)
            visible_lines.extend(table_texts)

            pic_count = len(list(root.iter(TAG_P_PIC)))
            blip_count = len(list(root.iter(TAG_A_BLIP)))
            embedded_image_count = max(pic_count, blip_count)

            speaker_notes = _extract_notes(archive, notes_target)
            title = " — ".join(title_parts) if title_parts else (text_boxes[0]["text"].splitlines()[0] if text_boxes else "")
            visible_text = "\n".join(visible_lines).strip()
            char_count = len(visible_text)

            slides.append(
                {
                    "slide_number": idx,
                    "part_name": part,
                    "layout_target": layout_target,
                    "title": title,
                    "text_box_count": len(text_boxes),
                    "text_boxes": text_boxes,
                    "bullet_count": body_bullets,
                    "char_count": char_count,
                    "table_count": len(tables),
                    "table_text_count": len(table_texts),
                    "embedded_image_count": embedded_image_count,
                    "image_targets": sorted(set(image_targets)),
                    "speaker_notes": speaker_notes,
                    "has_speaker_notes": bool(speaker_notes),
                    "visible_text": visible_text,
                }
            )

    return {
        "pptx_path": str(pptx_path),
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
        }, issues

    pdf_files = sorted(p for p in preview_dir.iterdir() if p.is_file() and p.suffix.lower() == ".pdf")
    png_files = sorted(p for p in preview_dir.iterdir() if p.is_file() and p.suffix.lower() == ".png")

    valid_pdfs: List[str] = []
    valid_pngs: List[str] = []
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
            valid_pngs.append(p.name)

    if not valid_pdfs and not valid_pngs:
        issues.append(
            {
                "severity": "error",
                "code": "missing_preview",
                "slide": None,
                "message": f"No non-empty PDF or PNG preview files found in {preview_dir}",
            }
        )
        status = "missing"
    elif valid_pngs and slide_count > 0 and len(valid_pngs) < slide_count:
        issues.append(
            {
                "severity": "error",
                "code": "incomplete_png_previews",
                "slide": None,
                "message": f"Found {len(valid_pngs)} PNG preview(s) for {slide_count} slide(s)",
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
    }, issues


def inspect_pptx(
    pptx_path: Path,
    preview_dir: Optional[Path] = None,
    max_chars: int = 600,
    max_bullets: int = 7,
    max_box_chars: int = 450,
) -> Dict[str, Any]:
    deck = parse_pptx(pptx_path)
    issues: List[Dict[str, Any]] = []

    if deck["slide_count"] == 0:
        issues.append(
            {
                "severity": "error",
                "code": "no_slides",
                "slide": None,
                "message": "Deck contains 0 slides",
            }
        )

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

        overflow_reasons: List[str] = []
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

        placeholder_hits = _find_placeholders(slide["visible_text"])
        notes_placeholder_hits = _find_placeholders(slide["speaker_notes"])
        all_ph_hits = placeholder_hits + [
            {"kind": f"notes_{h['kind']}", "match": h["match"]} for h in notes_placeholder_hits
        ]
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

    preview_check: Optional[Dict[str, Any]] = None
    if preview_dir is not None:
        preview_check, preview_issues = _check_previews(preview_dir, deck["slide_count"])
        issues.extend(preview_issues)

    status = "fail" if any(i["severity"] == "error" for i in issues) else "pass"
    return {
        "command": "inspect-pptx",
        "status": status,
        "pptx_path": deck["pptx_path"],
        "slide_count": deck["slide_count"],
        "thresholds": {
            "max_chars": max_chars,
            "max_bullets": max_bullets,
            "max_box_chars": max_box_chars,
        },
        "summary": {
            "total_slides": deck["slide_count"],
            "slides_with_notes": sum(1 for s in deck["slides"] if s["has_speaker_notes"]),
            "total_tables": sum(s["table_count"] for s in deck["slides"]),
            "total_images": sum(s["embedded_image_count"] for s in deck["slides"]),
            "overflow_slides": [s["slide_number"] for s in deck["slides"] if s["overflow_risk"]],
            "placeholder_slides": [s["slide_number"] for s in deck["slides"] if s["placeholder_hits"]],
            "empty_slides": [s["slide_number"] for s in deck["slides"] if "empty_slide" in s["flags"]],
            "issue_count": len(issues),
        },
        "preview_check": preview_check,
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


def _parse_metric_items(raw_metrics: Any) -> List[Dict[str, Any]]:
    items: List[Dict[str, Any]] = []
    if isinstance(raw_metrics, dict):
        for label, val in raw_metrics.items():
            if isinstance(val, (int, float)) and not isinstance(val, bool):
                items.append({"label": str(label), "value": float(val), "raw": str(val)})
            elif isinstance(val, str):
                toks = _extract_numeric_tokens(val, strip_structural=False)
                for tok in toks:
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
    slide_tokens: Dict[int, List[Dict[str, Any]]] = {
        s["slide_number"]: _extract_numeric_tokens(s["visible_text"], strip_structural=True)
        for s in deck["slides"]
    }

    issues: List[Dict[str, Any]] = []
    grounded_by_slide: Dict[int, List[float]] = {num: [] for num in slides_by_num}
    global_grounded_values: List[float] = [m["value"] for m in global_metrics]
    mapped_slides: Set[int] = set()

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
        else:
            global_grounded_values.extend(target_values)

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

    status = "fail" if any(i["severity"] == "error" for i in issues) else "pass"
    return {
        "command": "verify-grounding",
        "status": status,
        "pptx_path": str(pptx_path),
        "evidence_path": str(evidence_path),
        "summary": {
            "total_slides": deck["slide_count"],
            "mapped_slides": sorted(mapped_slides),
            "evidence_entries": len(entries),
            "ungrounded_count": len(ungrounded_claims),
            "issue_count": len(issues),
        },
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


def verify_result(result_path: Path, base_dir: Optional[Path] = None) -> Dict[str, Any]:
    if not result_path.exists():
        raise FileNotFoundError(f"Result JSON not found: {result_path}")
    data = json.loads(result_path.read_text(encoding="utf-8"))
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
    elif status_val == "partial" and len(uncertainties) == 0:
        issues.append(
            {
                "severity": "error",
                "code": "partial_without_uncertainties",
                "message": "When status is 'partial', 'uncertainties' must be non-empty and state concrete limits",
            }
        )

    # Collect preview artifact references from known container keys or any top-level preview/artifact fields.
    candidate_paths: List[str] = []
    for key, val in data.items():
        if key in PREVIEW_CONTAINER_KEYS or "preview" in key.lower() or "artifact" in key.lower() or "render" in key.lower():
            candidate_paths.extend(_collect_string_paths(val))

    preview_refs = sorted({p for p in candidate_paths if p.lower().endswith((".pdf", ".png"))})
    pptx_refs = sorted({p for p in candidate_paths if p.lower().endswith(".pptx")})

    if status_val in {"completed", "partial"} and not preview_refs:
        issues.append(
            {
                "severity": "error",
                "code": "missing_preview_artifacts",
                "message": "result.json must reference at least one rendered .pdf or .png preview artifact",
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

    overall = "fail" if any(i["severity"] == "error" for i in issues) else "pass"
    return {
        "command": "verify-result",
        "status": overall,
        "result_path": str(result_path),
        "case_id": case_id,
        "reported_status": status_val,
        "preview_references": preview_refs,
        "pptx_references": pptx_refs,
        "issue_count": len(issues),
        "issues": issues,
    }


def _emit(payload: Dict[str, Any], json_out: Optional[Path]) -> int:
    rendered = json.dumps(payload, ensure_ascii=False, indent=2)
    if json_out is not None:
        json_out.parent.mkdir(parents=True, exist_ok=True)
        json_out.write_text(rendered + "\n", encoding="utf-8")
    print(rendered)
    return 0 if payload.get("status") == "pass" else 1


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description=__doc__)
    sub = parser.add_subparsers(dest="subcommand", required=True)

    p_inspect = sub.add_parser("inspect-pptx", help="Inspect .pptx structure, density, placeholders, and previews")
    p_inspect.add_argument("--pptx", type=Path, required=True, help="Path to .pptx file")
    p_inspect.add_argument("--preview-dir", type=Path, default=None, help="Directory containing rendered PDF/PNG previews")
    p_inspect.add_argument("--max-chars", type=int, default=600, help="Max visible characters per slide before overflow risk")
    p_inspect.add_argument("--max-bullets", type=int, default=7, help="Max body paragraphs/bullets per slide before overflow risk")
    p_inspect.add_argument("--max-box-chars", type=int, default=450, help="Max characters in a single text box")
    p_inspect.add_argument("--json-out", type=Path, default=None, help="Optional path to save JSON report")

    p_ground = sub.add_parser("verify-grounding", help="Verify slide numeric claims and source locators against evidence JSON")
    p_ground.add_argument("--pptx", type=Path, required=True, help="Path to .pptx file")
    p_ground.add_argument("--evidence", type=Path, required=True, help="Path to evidence JSON")
    p_ground.add_argument("--tolerance", type=float, default=1e-6, help="Relative/absolute numeric comparison tolerance")
    p_ground.add_argument("--json-out", type=Path, default=None, help="Optional path to save JSON report")

    p_res = sub.add_parser("verify-result", help="Validate result.json fields and preview artifact references")
    p_res.add_argument("--result", type=Path, required=True, help="Path to result.json")
    p_res.add_argument("--base-dir", type=Path, default=None, help="Optional base directory to verify referenced files exist")
    p_res.add_argument("--json-out", type=Path, default=None, help="Optional path to save JSON report")

    return parser


def main(argv: Optional[Sequence[str]] = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)
    try:
        if args.subcommand == "inspect-pptx":
            report = inspect_pptx(
                pptx_path=args.pptx,
                preview_dir=args.preview_dir,
                max_chars=args.max_chars,
                max_bullets=args.max_bullets,
                max_box_chars=args.max_box_chars,
            )
        elif args.subcommand == "verify-grounding":
            report = verify_grounding(
                pptx_path=args.pptx,
                evidence_path=args.evidence,
                tolerance=args.tolerance,
            )
        elif args.subcommand == "verify-result":
            report = verify_result(
                result_path=args.result,
                base_dir=args.base_dir,
            )
        else:
            parser.error(f"Unknown subcommand: {args.subcommand}")
            return 2
        return _emit(report, args.json_out)
    except (OSError, ValueError, ET.ParseError, json.JSONDecodeError) as exc:
        error_payload = {"command": args.subcommand, "status": "error", "error": str(exc)}
        print(json.dumps(error_payload, ensure_ascii=False, indent=2), file=sys.stderr)
        return 2


if __name__ == "__main__":
    raise SystemExit(main())
