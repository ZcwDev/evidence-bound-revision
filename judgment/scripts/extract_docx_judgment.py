#!/usr/bin/env python3
"""Deterministic DOCX & input.json extractor for Academic Writing Judgment (ai-53cb5f80, r4).

Pure Python 3.9+ standard library implementation (zipfile + xml.etree.ElementTree).
Key capabilities:
- Reads BOTH body paragraphs (w:p) and tables (w:tbl) in exact document order.
- Distinguishes w:highlight vs yellow w:shd (and both) on every run and in highlight_summary.
- Extracts native DOCX comments (word/comments.xml) with comment_id, author, date,
  verbatim comment_text, anchored_text, and spatial + ID-based candidate linking while
  strictly isolating comments from body text (is_body_text=False, is_comment=True).
- Extracts footnotes (word/footnotes.xml) and endnotes (word/endnotes.xml) by exact XML ID
  and flags XML-ID vs appearance-order discrepancies.
- Accepts flexible input.json schemas: material as dict OR string (including /input/... paths),
  candidates OR candidate_ids OR items, candidate_groups 1-to-many collapse, and standalone
  --docx mode.
- Records competing_occurrences for repeated anchors without blind first-match selection.
- Never crashes on missing/corrupt files; exits 0 with honest status (ok / partial / unable_to_judge).
"""

from __future__ import annotations

import argparse
import hashlib
import json
import re
import sys
import zipfile
from pathlib import Path
from typing import Any
import xml.etree.ElementTree as ET

W_NS = "http://schemas.openxmlformats.org/wordprocessingml/2006/main"
W = f"{{{W_NS}}}"

YELLOW_HIGHLIGHT_VALS = {"yellow", "darkyellow"}
YELLOW_SHD_VALS = {
    "FFFF00",
    "FFF200",
    "FFEE00",
    "FFFF66",
    "FFFF99",
    "FFF2CC",
    "FFE699",
    "FFEB9C",
    "FFFACD",
    "FAFAD2",
    "FFD966",
    "F9E79F",
    "FCF3CF",
    "YELLOW",
}
NON_SHD_FILLS = {"", "AUTO", "NONE", "CLEAR", "FFFFFF"}

SEPARATOR_NOTE_TYPES = {"separator", "continuationSeparator", "continuationNotice"}

HEADING_STYLE_PATTERNS = (
    re.compile(r"^heading\s*\d+$", re.IGNORECASE),
    re.compile(r"^标题\s*\d*$"),
    re.compile(r"^[1-6]$"),
    re.compile(r"^title$", re.IGNORECASE),
    re.compile(r"^subtitle$", re.IGNORECASE),
)

HEADING_TEXT_PATTERNS = (
    re.compile(r"^[一二三四五六七八九十]+[、.．]\s*\S+"),
    re.compile(r"^第[一二三四五六七八九十\d]+[章节部分]\s*\S*"),
    re.compile(r"^\d+(\.\d+){0,2}\s+\S+"),
)

CANDIDATE_ID_RE = re.compile(r"\b([A-Z][A-Z0-9]*-\d+|[A-Z]\d{2,3})\b")


def sha256_file(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as f:
        for chunk in iter(lambda: f.read(65536), b""):
            h.update(chunk)
    return h.hexdigest()


def resolve_ref_path(base_dir: Path, raw_path: str) -> Path:
    """Resolve raw_path: preserve absolute paths (/input/...), resolve relative against base_dir."""
    p = Path(raw_path)
    if p.is_absolute():
        return p
    return (base_dir / p).resolve()


def _is_yellow_hex(fill_up: str) -> bool:
    if fill_up in YELLOW_SHD_VALS:
        return True
    if len(fill_up) == 6 and all(c in "0123456789ABCDEF" for c in fill_up):
        r, g, b = int(fill_up[0:2], 16), int(fill_up[2:4], 16), int(fill_up[4:6], 16)
        if r >= 220 and g >= 200 and b <= 170 and (r - b) >= 70 and (g - b) >= 50:
            return True
    return False


def inspect_run_highlighting(r_elem: ET.Element) -> dict[str, Any]:
    """Inspect w:highlight and w:shd independently so they are never conflated."""
    rpr = r_elem.find(f"{W}rPr")
    if rpr is None:
        return {
            "is_highlighted": False,
            "is_yellow": False,
            "highlight_mechanism": None,
            "has_w_highlight": False,
            "w_highlight_val": None,
            "is_yellow_w_highlight": False,
            "has_w_shd": False,
            "w_shd_fill": None,
            "w_shd_val": None,
            "is_yellow_w_shd": False,
            "color": None,
        }

    hl = rpr.find(f"{W}highlight")
    hl_val = hl.attrib.get(f"{W}val") if hl is not None else None
    hl_low = hl_val.strip().lower() if hl_val else ""
    has_w_hl = bool(hl_low and hl_low != "none")
    is_yellow_w_hl = hl_low in YELLOW_HIGHLIGHT_VALS

    shd = rpr.find(f"{W}shd")
    shd_fill = shd.attrib.get(f"{W}fill") if shd is not None else None
    shd_val = shd.attrib.get(f"{W}val") if shd is not None else None
    fill_up = shd_fill.strip().upper().lstrip("#") if shd_fill else ""
    has_w_shd = bool(fill_up and fill_up not in NON_SHD_FILLS)
    is_yellow_w_shd = has_w_shd and _is_yellow_hex(fill_up)

    if has_w_hl and has_w_shd:
        mechanism = "both"
        color = f"w:highlight={hl_low};w:shd={fill_up}"
    elif has_w_hl:
        mechanism = "w:highlight" if is_yellow_w_hl else "w:highlight_other"
        color = hl_low
    elif has_w_shd:
        mechanism = "w:shd" if is_yellow_w_shd else "w:shd_other"
        color = fill_up
    else:
        mechanism = None
        color = None

    return {
        "is_highlighted": has_w_hl or has_w_shd,
        "is_yellow": is_yellow_w_hl or is_yellow_w_shd,
        "highlight_mechanism": mechanism,
        "has_w_highlight": has_w_hl,
        "w_highlight_val": hl_low if has_w_hl else None,
        "is_yellow_w_highlight": is_yellow_w_hl,
        "has_w_shd": has_w_shd,
        "w_shd_fill": fill_up if has_w_shd else None,
        "w_shd_val": shd_val if has_w_shd else None,
        "is_yellow_w_shd": is_yellow_w_shd,
        "color": color,
    }


def get_run_text(r_elem: ET.Element) -> str:
    parts: list[str] = []
    for child in r_elem:
        tag = child.tag
        if tag == f"{W}t":
            if child.text:
                parts.append(child.text)
        elif tag == f"{W}tab":
            parts.append("\t")
        elif tag in (f"{W}br", f"{W}cr"):
            parts.append("\n")
        elif tag == f"{W}noBreakHyphen":
            parts.append("-")
    return "".join(parts)


def detect_heading(p_elem: ET.Element, text: str) -> bool:
    stripped = text.strip()
    if not stripped or len(stripped) > 120:
        return False
    ppr = p_elem.find(f"{W}pPr")
    if ppr is not None:
        pstyle = ppr.find(f"{W}pStyle")
        if pstyle is not None:
            val = pstyle.attrib.get(f"{W}val", "")
            for pat in HEADING_STYLE_PATTERNS:
                if pat.match(val):
                    return True
        outline = ppr.find(f"{W}outlineLvl")
        if outline is not None:
            return True
    if len(stripped) <= 60 and not stripped.endswith(("。", "！", "？", ".", "!", "?")):
        for pat in HEADING_TEXT_PATTERNS:
            if pat.match(stripped):
                return True
    return False


def parse_comments_xml(zf: zipfile.ZipFile) -> dict[str, dict[str, Any]]:
    comments: dict[str, dict[str, Any]] = {}
    if "word/comments.xml" not in zf.namelist():
        return comments
    root = ET.fromstring(zf.read("word/comments.xml"))
    for c_elem in root.findall(f"{W}comment"):
        cid = c_elem.attrib.get(f"{W}id", "")
        author = c_elem.attrib.get(f"{W}author", "")
        initials = c_elem.attrib.get(f"{W}initials", "")
        date = c_elem.attrib.get(f"{W}date", "")
        para_texts: list[str] = []
        for p in c_elem.findall(f".//{W}p"):
            t_parts = [t.text for t in p.findall(f".//{W}t") if t.text]
            if t_parts:
                para_texts.append("".join(t_parts))
        comments[cid] = {
            "comment_id": cid,
            "author": author,
            "initials": initials,
            "date": date,
            "text": "\n".join(para_texts).strip(),
        }
    return comments


def parse_notes_xml(
    zf: zipfile.ZipFile, part_name: str, note_tag: str
) -> dict[str, dict[str, Any]]:
    """Parse word/footnotes.xml or word/endnotes.xml, excluding built-in separator notes."""
    notes: dict[str, dict[str, Any]] = {}
    if part_name not in zf.namelist():
        return notes
    root = ET.fromstring(zf.read(part_name))
    for n_elem in root.findall(f"{W}{note_tag}"):
        nid = n_elem.attrib.get(f"{W}id", "")
        ntype = n_elem.attrib.get(f"{W}type", "")
        if ntype in SEPARATOR_NOTE_TYPES:
            continue
        para_texts: list[str] = []
        for p in n_elem.findall(f".//{W}p"):
            t_parts = [t.text for t in p.findall(f".//{W}t") if t.text]
            if t_parts:
                para_texts.append("".join(t_parts))
        text = "\n".join(para_texts).strip()
        if not text and nid in ("-1", "0"):
            continue
        notes[nid] = {
            "note_id": nid,
            "note_type": note_tag,
            "part": part_name,
            "text": text,
        }
    return notes


def extract_paragraph(
    p_elem: ET.Element,
    location: dict[str, Any],
    active_comment_ranges: dict[str, dict[str, Any]],
    completed_comment_anchors: list[dict[str, Any]],
    footnotes_map: dict[str, dict[str, Any]],
    endnotes_map: dict[str, dict[str, Any]],
    note_counters: dict[str, int],
) -> dict[str, Any]:
    """Extract paragraph text, mechanism-distinguished highlights, comments, and note refs."""
    text_chunks: list[str] = []
    raw_highlights: list[dict[str, Any]] = []
    comment_refs_in_para: list[str] = []
    footnote_refs_in_para: list[dict[str, Any]] = []
    endnote_refs_in_para: list[dict[str, Any]] = []
    cursor = 0

    def walk(node: ET.Element) -> None:
        nonlocal cursor
        for child in node:
            tag = child.tag
            if tag == f"{W}commentRangeStart":
                cid = child.attrib.get(f"{W}id", "")
                if cid:
                    active_comment_ranges[cid] = {
                        "comment_id": cid,
                        "start_location": dict(location),
                        "start_offset": cursor,
                        "chunks": [],
                    }
            elif tag == f"{W}commentRangeEnd":
                cid = child.attrib.get(f"{W}id", "")
                if cid and cid in active_comment_ranges:
                    rec = active_comment_ranges.pop(cid)
                    rec["end_location"] = dict(location)
                    rec["end_offset"] = cursor
                    rec["anchored_text"] = "".join(rec.pop("chunks"))
                    completed_comment_anchors.append(rec)
            elif tag == f"{W}r":
                for cref in child.findall(f"{W}commentReference"):
                    cid = cref.attrib.get(f"{W}id", "")
                    if cid:
                        comment_refs_in_para.append(cid)
                for fnref in child.findall(f"{W}footnoteReference"):
                    nid = fnref.attrib.get(f"{W}id", "")
                    if nid:
                        note_counters["footnote"] += 1
                        order = note_counters["footnote"]
                        ninfo = footnotes_map.get(nid)
                        footnote_refs_in_para.append(
                            {
                                "note_type": "footnote",
                                "note_id": nid,
                                "appearance_order": order,
                                "xml_id_matches_order": str(order) == str(nid),
                                "part": "word/footnotes.xml",
                                "char_offset": cursor,
                                "location": dict(location),
                                "note_text": ninfo["text"] if ninfo else None,
                            }
                        )
                for enref in child.findall(f"{W}endnoteReference"):
                    nid = enref.attrib.get(f"{W}id", "")
                    if nid:
                        note_counters["endnote"] += 1
                        order = note_counters["endnote"]
                        ninfo = endnotes_map.get(nid)
                        endnote_refs_in_para.append(
                            {
                                "note_type": "endnote",
                                "note_id": nid,
                                "appearance_order": order,
                                "xml_id_matches_order": str(order) == str(nid),
                                "part": "word/endnotes.xml",
                                "char_offset": cursor,
                                "location": dict(location),
                                "note_text": ninfo["text"] if ninfo else None,
                            }
                        )

                r_text = get_run_text(child)
                if r_text:
                    start = cursor
                    end = cursor + len(r_text)
                    text_chunks.append(r_text)
                    for rec in active_comment_ranges.values():
                        rec["chunks"].append(r_text)
                    hl_info = inspect_run_highlighting(child)
                    if hl_info["is_highlighted"]:
                        raw_highlights.append(
                            {
                                "text": r_text,
                                "char_start": start,
                                "char_end": end,
                                "highlight_mechanism": hl_info["highlight_mechanism"],
                                "has_w_highlight": hl_info["has_w_highlight"],
                                "w_highlight_val": hl_info["w_highlight_val"],
                                "is_yellow_w_highlight": hl_info["is_yellow_w_highlight"],
                                "has_w_shd": hl_info["has_w_shd"],
                                "w_shd_fill": hl_info["w_shd_fill"],
                                "w_shd_val": hl_info["w_shd_val"],
                                "is_yellow_w_shd": hl_info["is_yellow_w_shd"],
                                "color": hl_info["color"],
                                "is_yellow": hl_info["is_yellow"],
                            }
                        )
                    cursor = end
            elif tag in (f"{W}hyperlink", f"{W}ins", f"{W}smartTag", f"{W}sdt", f"{W}sdtContent"):
                walk(child)
            # Deliberately skip w:del (deleted tracked text) so only active body text is read

    walk(p_elem)
    full_text = "".join(text_chunks)

    merged_highlights: list[dict[str, Any]] = []
    for hl in raw_highlights:
        if (
            merged_highlights
            and merged_highlights[-1]["char_end"] == hl["char_start"]
            and merged_highlights[-1]["highlight_mechanism"] == hl["highlight_mechanism"]
            and merged_highlights[-1]["w_highlight_val"] == hl["w_highlight_val"]
            and merged_highlights[-1]["w_shd_fill"] == hl["w_shd_fill"]
        ):
            merged_highlights[-1]["text"] += hl["text"]
            merged_highlights[-1]["char_end"] = hl["char_end"]
        else:
            merged_highlights.append(dict(hl))

    for hl in merged_highlights:
        s, e = hl["char_start"], hl["char_end"]
        hl["context_before"] = full_text[max(0, s - 40) : s]
        hl["context_after"] = full_text[e : min(len(full_text), e + 40)]
        hl["location"] = dict(location)

    for nref in footnote_refs_in_para + endnote_refs_in_para:
        off = nref["char_offset"]
        nref["anchor_context_before"] = full_text[max(0, off - 30) : off]
        nref["anchor_context_after"] = full_text[off : min(len(full_text), off + 30)]

    return {
        "text": full_text,
        "highlights": merged_highlights,
        "comment_refs": comment_refs_in_para,
        "footnote_refs": footnote_refs_in_para,
        "endnote_refs": endnote_refs_in_para,
    }


def extract_docx(docx_path: Path) -> dict[str, Any]:
    """Extract structured blocks, highlights, comments, footnotes, and endnotes from DOCX."""
    result: dict[str, Any] = {
        "readable": False,
        "path": str(docx_path),
        "sha256": None,
        "errors": [],
        "blocks": [],
        "highlights": [],
        "highlight_summary": {
            "total_spans": 0,
            "yellow_spans": 0,
            "w_highlight_spans": 0,
            "w_shd_spans": 0,
            "both_mechanism_spans": 0,
            "other_highlight_spans": 0,
            "by_mechanism": {},
        },
        "comments": [],
        "footnotes": [],
        "endnotes": [],
        "candidate_table_entries": [],
    }

    if not docx_path.exists():
        result["errors"].append(f"DOCX file not found: {docx_path}")
        return result

    try:
        result["sha256"] = sha256_file(docx_path)
    except OSError as exc:
        result["errors"].append(f"Failed to read DOCX bytes: {exc}")
        return result

    try:
        with zipfile.ZipFile(docx_path, "r") as zf:
            if "word/document.xml" not in zf.namelist():
                result["errors"].append("Invalid DOCX: missing word/document.xml")
                return result

            comments_map = parse_comments_xml(zf)
            footnotes_map = parse_notes_xml(zf, "word/footnotes.xml", "footnote")
            endnotes_map = parse_notes_xml(zf, "word/endnotes.xml", "endnote")

            doc_root = ET.fromstring(zf.read("word/document.xml"))
            body = doc_root.find(f"{W}body")
            if body is None:
                result["errors"].append("Invalid DOCX: missing w:body in word/document.xml")
                return result

            active_comment_ranges: dict[str, dict[str, Any]] = {}
            completed_comment_anchors: list[dict[str, Any]] = []
            note_counters = {"footnote": 0, "endnote": 0}
            all_fn_refs: list[dict[str, Any]] = []
            all_en_refs: list[dict[str, Any]] = []

            block_idx = 0
            para_idx = 0
            table_idx = 0
            current_section = "(document_start)"

            for child in body:
                if child.tag == f"{W}p":
                    para_idx += 1
                    block_idx += 1
                    loc = {
                        "part": "word/document.xml",
                        "block_index": block_idx,
                        "type": "paragraph",
                        "paragraph_index": para_idx,
                        "section": current_section,
                    }
                    pdata = extract_paragraph(
                        child,
                        loc,
                        active_comment_ranges,
                        completed_comment_anchors,
                        footnotes_map,
                        endnotes_map,
                        note_counters,
                    )
                    if detect_heading(child, pdata["text"]):
                        current_section = pdata["text"].strip()
                        loc["section"] = current_section
                        for hl in pdata["highlights"]:
                            hl["location"]["section"] = current_section
                        for nr in pdata["footnote_refs"] + pdata["endnote_refs"]:
                            nr["location"]["section"] = current_section

                    block = {
                        "block_index": block_idx,
                        "type": "paragraph",
                        "paragraph_index": para_idx,
                        "section": current_section,
                        "text": pdata["text"],
                        "highlights": pdata["highlights"],
                        "comment_refs": pdata["comment_refs"],
                        "footnote_refs": pdata["footnote_refs"],
                        "endnote_refs": pdata["endnote_refs"],
                    }
                    result["blocks"].append(block)
                    result["highlights"].extend(pdata["highlights"])
                    all_fn_refs.extend(pdata["footnote_refs"])
                    all_en_refs.extend(pdata["endnote_refs"])

                elif child.tag == f"{W}tbl":
                    table_idx += 1
                    block_idx += 1
                    rows_out: list[list[dict[str, Any]]] = []
                    for r_idx, tr in enumerate(child.findall(f"{W}tr"), start=1):
                        row_cells: list[dict[str, Any]] = []
                        for c_idx, tc in enumerate(tr.findall(f"{W}tc"), start=1):
                            cell_loc = {
                                "part": "word/document.xml",
                                "block_index": block_idx,
                                "type": "table_cell",
                                "table_index": table_idx,
                                "row_index": r_idx,
                                "col_index": c_idx,
                                "section": current_section,
                            }
                            cell_texts: list[str] = []
                            cell_highlights: list[dict[str, Any]] = []
                            cell_crefs: list[str] = []
                            cell_fnrefs: list[dict[str, Any]] = []
                            cell_enrefs: list[dict[str, Any]] = []
                            for cell_p in tc.findall(f"{W}p"):
                                cp = extract_paragraph(
                                    cell_p,
                                    cell_loc,
                                    active_comment_ranges,
                                    completed_comment_anchors,
                                    footnotes_map,
                                    endnotes_map,
                                    note_counters,
                                )
                                cell_texts.append(cp["text"])
                                cell_highlights.extend(cp["highlights"])
                                cell_crefs.extend(cp["comment_refs"])
                                cell_fnrefs.extend(cp["footnote_refs"])
                                cell_enrefs.extend(cp["endnote_refs"])
                            cell_text = "\n".join(cell_texts).strip()
                            row_cells.append(
                                {
                                    "row_index": r_idx,
                                    "col_index": c_idx,
                                    "text": cell_text,
                                    "highlights": cell_highlights,
                                    "comment_refs": cell_crefs,
                                    "footnote_refs": cell_fnrefs,
                                    "endnote_refs": cell_enrefs,
                                }
                            )
                            result["highlights"].extend(cell_highlights)
                            all_fn_refs.extend(cell_fnrefs)
                            all_en_refs.extend(cell_enrefs)
                        rows_out.append(row_cells)

                        if row_cells:
                            first_text = row_cells[0]["text"].strip()
                            m = CANDIDATE_ID_RE.match(first_text)
                            if m:
                                result["candidate_table_entries"].append(
                                    {
                                        "candidate_id": m.group(1),
                                        "table_index": table_idx,
                                        "row_index": r_idx,
                                        "cells": [c["text"] for c in row_cells],
                                    }
                                )

                    result["blocks"].append(
                        {
                            "block_index": block_idx,
                            "type": "table",
                            "table_index": table_idx,
                            "section": current_section,
                            "rows": rows_out,
                        }
                    )

            for cid, rec in active_comment_ranges.items():
                rec["end_location"] = rec["start_location"]
                rec["end_offset"] = rec["start_offset"]
                rec["anchored_text"] = "".join(rec.pop("chunks"))
                rec["range_unclosed"] = True
                completed_comment_anchors.append(rec)

            anchor_by_cid: dict[str, dict[str, Any]] = {
                a["comment_id"]: a for a in completed_comment_anchors
            }
            for cid, cinfo in comments_map.items():
                anchor = anchor_by_cid.get(cid)
                result["comments"].append(
                    {
                        "comment_id": cid,
                        "part": "word/comments.xml",
                        "author": cinfo["author"],
                        "initials": cinfo["initials"],
                        "date": cinfo["date"],
                        "comment_text": cinfo["text"],
                        "is_body_text": False,
                        "is_comment": True,
                        "anchored_text": anchor["anchored_text"] if anchor else None,
                        "start_location": anchor["start_location"] if anchor else None,
                        "end_location": anchor["end_location"] if anchor else None,
                        "char_start": anchor["start_offset"] if anchor else None,
                        "char_end": anchor["end_offset"] if anchor else None,
                        "candidate_ids_mentioned": CANDIDATE_ID_RE.findall(cinfo["text"]),
                    }
                )

            fn_refs_by_id: dict[str, list[dict[str, Any]]] = {}
            for ref in all_fn_refs:
                fn_refs_by_id.setdefault(ref["note_id"], []).append(ref)
            for nid, ninfo in footnotes_map.items():
                refs = fn_refs_by_id.get(nid, [])
                result["footnotes"].append(
                    {
                        "note_id": nid,
                        "part": "word/footnotes.xml",
                        "text": ninfo["text"],
                        "references": refs,
                        "referenced_in_body": len(refs) > 0,
                        "xml_id_order_mismatch": any(
                            not r["xml_id_matches_order"] for r in refs
                        ),
                    }
                )

            en_refs_by_id: dict[str, list[dict[str, Any]]] = {}
            for ref in all_en_refs:
                en_refs_by_id.setdefault(ref["note_id"], []).append(ref)
            for nid, ninfo in endnotes_map.items():
                refs = en_refs_by_id.get(nid, [])
                result["endnotes"].append(
                    {
                        "note_id": nid,
                        "part": "word/endnotes.xml",
                        "text": ninfo["text"],
                        "references": refs,
                        "referenced_in_body": len(refs) > 0,
                        "xml_id_order_mismatch": any(
                            not r["xml_id_matches_order"] for r in refs
                        ),
                    }
                )

            by_mech: dict[str, int] = {}
            for hl in result["highlights"]:
                mech = hl.get("highlight_mechanism") or "unknown"
                by_mech[mech] = by_mech.get(mech, 0) + 1
            result["highlight_summary"] = {
                "total_spans": len(result["highlights"]),
                "yellow_spans": sum(1 for h in result["highlights"] if h.get("is_yellow")),
                "w_highlight_spans": sum(
                    1 for h in result["highlights"] if h.get("highlight_mechanism") == "w:highlight"
                ),
                "w_shd_spans": sum(
                    1 for h in result["highlights"] if h.get("highlight_mechanism") == "w:shd"
                ),
                "both_mechanism_spans": sum(
                    1 for h in result["highlights"] if h.get("highlight_mechanism") == "both"
                ),
                "other_highlight_spans": sum(
                    1
                    for h in result["highlights"]
                    if h.get("highlight_mechanism") in ("w:highlight_other", "w:shd_other")
                ),
                "by_mechanism": by_mech,
            }

            result["readable"] = True
            return result

    except (zipfile.BadZipFile, ET.ParseError, KeyError, OSError) as exc:
        result["errors"].append(f"Corrupt or unreadable DOCX ({docx_path}): {exc}")
        return result


def get_neighboring_paragraphs(blocks: list[dict[str, Any]], block_index: int) -> dict[str, Any]:
    prev_text = None
    next_text = None
    idx_pos = None
    for i, b in enumerate(blocks):
        if b["block_index"] == block_index:
            idx_pos = i
            break
    if idx_pos is not None:
        for i in range(idx_pos - 1, -1, -1):
            if blocks[i]["type"] == "paragraph" and blocks[i]["text"].strip():
                prev_text = blocks[i]["text"].strip()
                break
        for i in range(idx_pos + 1, len(blocks)):
            if blocks[i]["type"] == "paragraph" and blocks[i]["text"].strip():
                next_text = blocks[i]["text"].strip()
                break
    return {"prev_paragraph": prev_text, "next_paragraph": next_text}


def get_block_notes(
    blocks: list[dict[str, Any]], loc: dict[str, Any] | None
) -> tuple[list[dict[str, Any]], list[dict[str, Any]]]:
    if not loc:
        return [], []
    blk = next((b for b in blocks if b["block_index"] == loc.get("block_index")), None)
    if blk is None:
        return [], []
    if blk["type"] == "paragraph":
        return list(blk.get("footnote_refs", [])), list(blk.get("endnote_refs", []))
    if blk["type"] == "table":
        r_idx = loc.get("row_index")
        c_idx = loc.get("col_index")
        fns: list[dict[str, Any]] = []
        ens: list[dict[str, Any]] = []
        for row in blk.get("rows", []):
            for cell in row:
                if (r_idx is None or cell["row_index"] == r_idx) and (
                    c_idx is None or cell["col_index"] == c_idx
                ):
                    fns.extend(cell.get("footnote_refs", []))
                    ens.extend(cell.get("endnote_refs", []))
        return fns, ens
    return [], []


def find_all_text_occurrences(blocks: list[dict[str, Any]], query: str) -> list[dict[str, Any]]:
    """Find every occurrence of query across body paragraphs and table cells."""
    if not query:
        return []
    hits: list[dict[str, Any]] = []
    for b in blocks:
        if b["type"] == "paragraph":
            text = b["text"]
            start = 0
            while True:
                pos = text.find(query, start)
                if pos == -1:
                    break
                end = pos + len(query)
                overlapping_hls = [
                    hl
                    for hl in b["highlights"]
                    if not (hl["char_end"] <= pos or hl["char_start"] >= end)
                ]
                hits.append(
                    {
                        "location": {
                            "part": "word/document.xml",
                            "block_index": b["block_index"],
                            "type": "paragraph",
                            "paragraph_index": b["paragraph_index"],
                            "section": b["section"],
                        },
                        "char_start": pos,
                        "char_end": end,
                        "matched_text": query,
                        "is_highlighted": len(overlapping_hls) > 0,
                        "highlight_mechanisms": sorted(
                            {h["highlight_mechanism"] for h in overlapping_hls if h.get("highlight_mechanism")}
                        ),
                        "paragraph_text": text,
                        "context_before": text[max(0, pos - 40) : pos],
                        "context_after": text[end : min(len(text), end + 40)],
                    }
                )
                start = pos + 1
        elif b["type"] == "table":
            for row in b["rows"]:
                for cell in row:
                    text = cell["text"]
                    start = 0
                    while True:
                        pos = text.find(query, start)
                        if pos == -1:
                            break
                        end = pos + len(query)
                        overlapping_hls = [
                            hl
                            for hl in cell["highlights"]
                            if not (hl["char_end"] <= pos or hl["char_start"] >= end)
                        ]
                        hits.append(
                            {
                                "location": {
                                    "part": "word/document.xml",
                                    "block_index": b["block_index"],
                                    "type": "table_cell",
                                    "table_index": b["table_index"],
                                    "row_index": cell["row_index"],
                                    "col_index": cell["col_index"],
                                    "section": b["section"],
                                },
                                "char_start": pos,
                                "char_end": end,
                                "matched_text": query,
                                "is_highlighted": len(overlapping_hls) > 0,
                                "highlight_mechanisms": sorted(
                                    {
                                        h["highlight_mechanism"]
                                        for h in overlapping_hls
                                        if h.get("highlight_mechanism")
                                    }
                                ),
                                "paragraph_text": text,
                                "context_before": text[max(0, pos - 40) : pos],
                                "context_after": text[end : min(len(text), end + 40)],
                            }
                        )
                        start = pos + 1
    return hits


def find_linked_comments_for_span(
    cid: str,
    loc: dict[str, Any] | None,
    char_start: int | None,
    char_end: int | None,
    comments: list[dict[str, Any]],
    comments_by_cid: dict[str, list[dict[str, Any]]],
) -> list[dict[str, Any]]:
    linked: list[dict[str, Any]] = []
    seen_ids: set[str] = set()

    for c in comments_by_cid.get(cid, []):
        if c["comment_id"] not in seen_ids:
            seen_ids.add(c["comment_id"])
            linked.append(c)

    if loc is not None:
        blk_idx = loc.get("block_index")
        r_idx = loc.get("row_index")
        c_idx = loc.get("col_index")
        for c in comments:
            if c["comment_id"] in seen_ids:
                continue
            sloc = c.get("start_location")
            if not sloc or sloc.get("block_index") != blk_idx:
                continue
            if loc.get("type") == "table_cell":
                if sloc.get("row_index") != r_idx or sloc.get("col_index") != c_idx:
                    continue
            cs = c.get("char_start")
            ce = c.get("char_end")
            if char_start is not None and char_end is not None and cs is not None and ce is not None:
                if ce < char_start or cs > char_end:
                    continue
            seen_ids.add(c["comment_id"])
            linked.append(c)

    return linked


def format_competing_occurrences(
    hits: list[dict[str, Any]],
    chosen_loc: dict[str, Any] | None,
    chosen_start: int | None,
    chosen_end: int | None,
) -> list[dict[str, Any]]:
    competing: list[dict[str, Any]] = []
    for h in hits:
        hloc = h["location"]
        if (
            chosen_loc is not None
            and hloc.get("block_index") == chosen_loc.get("block_index")
            and hloc.get("row_index") == chosen_loc.get("row_index")
            and hloc.get("col_index") == chosen_loc.get("col_index")
            and (
                chosen_start is None
                or (h["char_start"] == chosen_start and h["char_end"] == chosen_end)
            )
        ):
            continue
        snippet = f"{h['context_before']}{h['matched_text']}{h['context_after']}".strip()
        competing.append(
            {
                "location": hloc,
                "char_start": h["char_start"],
                "char_end": h["char_end"],
                "matched_text": h["matched_text"],
                "is_highlighted": h["is_highlighted"],
                "highlight_mechanisms": h["highlight_mechanisms"],
                "paragraph_text": h["paragraph_text"],
                "verbatim_snippet": snippet,
            }
        )
    return competing


def extract_explicit_candidates(input_data: dict[str, Any]) -> list[Any]:
    """Read explicit candidate definitions from any standard input.json key."""
    for key in ("candidates", "candidate_ids", "items", "flagged_expressions"):
        val = input_data.get(key)
        if isinstance(val, list) and val:
            return val
    return []


def extract_material_spec(input_data: dict[str, Any]) -> tuple[str | None, str | None]:
    """Extract (path_str, expected_sha256) flexibly from dict, string, or fallback keys."""
    mat = input_data.get("material")
    if isinstance(mat, str) and mat.strip():
        return mat.strip(), input_data.get("material_sha256")
    if isinstance(mat, dict):
        p = mat.get("path") or mat.get("filename") or mat.get("file")
        if isinstance(p, str) and p.strip():
            return p.strip(), mat.get("sha256") or input_data.get("material_sha256")
    if isinstance(mat, list) and mat:
        first = mat[0]
        if isinstance(first, str) and first.strip():
            return first.strip(), None
        if isinstance(first, dict):
            p = first.get("path") or first.get("filename")
            if isinstance(p, str) and p.strip():
                return p.strip(), first.get("sha256")
    for key in ("docx_path", "docx", "word_file", "manuscript", "file"):
        v = input_data.get(key)
        if isinstance(v, str) and v.strip():
            return v.strip(), input_data.get("sha256")
    return None, None


def build_candidate_ledger(
    input_data: dict[str, Any],
    docx_data: dict[str, Any],
) -> tuple[list[dict[str, Any]], list[dict[str, Any]], list[str], dict[str, Any]]:
    """Build deterministic candidate ledger, unresolved_anchors, uncertainties, and ledger check."""
    ledger: list[dict[str, Any]] = []
    unresolved_anchors: list[dict[str, Any]] = []
    uncertainties: list[str] = []

    blocks = docx_data.get("blocks", [])
    comments = docx_data.get("comments", [])
    highlights = docx_data.get("highlights", [])
    candidate_groups = input_data.get("candidate_groups") or []
    explicit_candidates = extract_explicit_candidates(input_data)
    has_explicit_spec = bool(candidate_groups or explicit_candidates)

    consumed_highlight_keys: set[tuple[Any, ...]] = set()

    def hl_key(hl: dict[str, Any]) -> tuple[Any, ...]:
        loc = hl["location"]
        return (
            loc.get("block_index"),
            loc.get("paragraph_index"),
            loc.get("table_index"),
            loc.get("row_index"),
            loc.get("col_index"),
            hl["char_start"],
            hl["char_end"],
        )

    def consume_highlights_in_block(
        blk: dict[str, Any] | None,
        loc: dict[str, Any],
        char_start: int | None,
        char_end: int | None,
    ) -> list[str]:
        mechanisms: set[str] = set()
        if blk is None or char_start is None or char_end is None:
            return []
        if blk["type"] == "paragraph":
            for hl in blk["highlights"]:
                if not (hl["char_end"] <= char_start or hl["char_start"] >= char_end):
                    consumed_highlight_keys.add(hl_key(hl))
                    if hl.get("highlight_mechanism"):
                        mechanisms.add(hl["highlight_mechanism"])
        elif blk["type"] == "table":
            r_idx = loc.get("row_index")
            c_idx = loc.get("col_index")
            for row in blk["rows"]:
                for cell in row:
                    if (r_idx is None or cell["row_index"] == r_idx) and (
                        c_idx is None or cell["col_index"] == c_idx
                    ):
                        for hl in cell["highlights"]:
                            if not (hl["char_end"] <= char_start or hl["char_start"] >= char_end):
                                consumed_highlight_keys.add(hl_key(hl))
                                if hl.get("highlight_mechanism"):
                                    mechanisms.add(hl["highlight_mechanism"])
        return sorted(mechanisms)

    comments_by_cid: dict[str, list[dict[str, Any]]] = {}
    for c in comments:
        for cid in c.get("candidate_ids_mentioned", []):
            comments_by_cid.setdefault(cid, []).append(c)

    input_expected_ids: list[str] = []
    group_collapse_summary: dict[str, dict[str, Any]] = {}

    # 1. Process candidate_groups first (1-to-many collapse)
    group_ids: set[str] = set()
    for grp in candidate_groups:
        gid = grp.get("id") or grp.get("candidate_id")
        if not gid:
            uncertainties.append("Found candidate_groups entry without 'id'.")
            continue
        group_ids.add(gid)
        if gid not in input_expected_ids:
            input_expected_ids.append(gid)
        p_anchor = grp.get("paragraph_anchor", "")
        members = grp.get("members") or []
        matching_blocks = [
            b
            for b in blocks
            if b["type"] == "paragraph" and (not p_anchor or p_anchor in b["text"])
        ]

        if not docx_data.get("readable"):
            ledger.append(
                {
                    "candidate_id": gid,
                    "is_group": True,
                    "resolved": False,
                    "disambiguation_method": "docx_unreadable",
                    "group_scope": grp.get("scope"),
                    "reference_boundary": grp.get("reference_boundary"),
                    "expected_members": members,
                    "members_found": [],
                    "paragraph_anchor": p_anchor,
                    "linked_comments": [],
                    "linked_footnotes": [],
                    "linked_endnotes": [],
                    "competing_occurrences": [],
                }
            )
            unresolved_anchors.append(
                {"candidate_id": gid, "reason": "DOCX unreadable", "paragraph_anchor": p_anchor}
            )
            continue

        if len(matching_blocks) == 0:
            ledger.append(
                {
                    "candidate_id": gid,
                    "is_group": True,
                    "resolved": False,
                    "disambiguation_method": "paragraph_anchor_not_found",
                    "group_scope": grp.get("scope"),
                    "reference_boundary": grp.get("reference_boundary"),
                    "expected_members": members,
                    "members_found": [],
                    "paragraph_anchor": p_anchor,
                    "linked_comments": [],
                    "linked_footnotes": [],
                    "linked_endnotes": [],
                    "competing_occurrences": [],
                }
            )
            unresolved_anchors.append(
                {
                    "candidate_id": gid,
                    "reason": f"paragraph_anchor not found: {p_anchor!r}",
                    "paragraph_anchor": p_anchor,
                }
            )
            uncertainties.append(
                f"Candidate group {gid}: paragraph_anchor {p_anchor!r} not found in DOCX."
            )
            continue

        if len(matching_blocks) > 1:
            hl_matching = [
                b
                for b in matching_blocks
                if any(
                    any(m in hl["text"] or hl["text"] in m for m in members)
                    for hl in b["highlights"]
                )
            ]
            if len(hl_matching) == 1:
                target_block = hl_matching[0]
                disamb = "paragraph_anchor_plus_highlights"
            else:
                target_block = None
                disamb = "unresolved_ambiguous_group"
        else:
            target_block = matching_blocks[0]
            disamb = "paragraph_anchor"

        if target_block is None:
            ledger.append(
                {
                    "candidate_id": gid,
                    "is_group": True,
                    "resolved": False,
                    "disambiguation_method": disamb,
                    "group_scope": grp.get("scope"),
                    "reference_boundary": grp.get("reference_boundary"),
                    "expected_members": members,
                    "members_found": [],
                    "candidate_paragraphs": [b["paragraph_index"] for b in matching_blocks],
                    "linked_comments": [],
                    "linked_footnotes": [],
                    "linked_endnotes": [],
                    "competing_occurrences": [],
                }
            )
            unresolved_anchors.append(
                {
                    "candidate_id": gid,
                    "reason": "Ambiguous paragraph_anchor matched multiple paragraphs",
                    "paragraph_indices": [b["paragraph_index"] for b in matching_blocks],
                }
            )
            uncertainties.append(
                f"Candidate group {gid}: paragraph_anchor {p_anchor!r} matched multiple paragraphs."
            )
            continue

        members_found: list[dict[str, Any]] = []
        p_text = target_block["text"]
        search_from = 0
        group_mechs: set[str] = set()
        for m in members:
            pos = p_text.find(m, search_from)
            if pos == -1:
                pos = p_text.find(m)
            if pos != -1:
                end = pos + len(m)
                search_from = end
                matched_hl = False
                m_mechs: set[str] = set()
                for hl in target_block["highlights"]:
                    if not (hl["char_end"] <= pos or hl["char_start"] >= end):
                        consumed_highlight_keys.add(hl_key(hl))
                        matched_hl = True
                        if hl.get("highlight_mechanism"):
                            m_mechs.add(hl["highlight_mechanism"])
                            group_mechs.add(hl["highlight_mechanism"])
                members_found.append(
                    {
                        "member_text": m,
                        "char_start": pos,
                        "char_end": end,
                        "highlighted": matched_hl,
                        "highlight_mechanisms": sorted(m_mechs),
                        "clause_snippet": p_text[pos : min(len(p_text), end + 50)],
                    }
                )
            else:
                uncertainties.append(
                    f"Candidate group {gid}: member {m!r} not found in paragraph {target_block['paragraph_index']}."
                )

        for hl in target_block["highlights"]:
            if any(hl["text"].strip() == m.strip() or m.strip() in hl["text"] for m in members):
                consumed_highlight_keys.add(hl_key(hl))

        loc = {
            "part": "word/document.xml",
            "block_index": target_block["block_index"],
            "type": "paragraph",
            "paragraph_index": target_block["paragraph_index"],
            "section": target_block["section"],
        }
        linked_comments = find_linked_comments_for_span(
            gid, loc, None, None, comments, comments_by_cid
        )
        linked_fns, linked_ens = get_block_notes(blocks, loc)

        competing_blocks = [
            {
                "location": {
                    "part": "word/document.xml",
                    "block_index": b["block_index"],
                    "type": "paragraph",
                    "paragraph_index": b["paragraph_index"],
                    "section": b["section"],
                },
                "matched_text": p_anchor,
                "paragraph_text": b["text"],
                "verbatim_snippet": b["text"][:120],
            }
            for b in matching_blocks
            if b["block_index"] != target_block["block_index"]
        ]

        group_collapse_summary[gid] = {
            "expected_members_count": len(members),
            "members_found_count": len(members_found),
            "ledger_entries": 1,
        }

        ledger.append(
            {
                "candidate_id": gid,
                "is_group": True,
                "resolved": True,
                "disambiguation_method": disamb,
                "group_scope": grp.get("scope"),
                "label_on": grp.get("label_on"),
                "reference_boundary": grp.get("reference_boundary"),
                "expected_members": members,
                "members_found": members_found,
                "highlight_mechanisms": sorted(group_mechs),
                "location": loc,
                "paragraph_text": p_text,
                "neighboring_context": get_neighboring_paragraphs(
                    blocks, target_block["block_index"]
                ),
                "linked_comments": linked_comments,
                "linked_footnotes": linked_fns,
                "linked_endnotes": linked_ens,
                "occurrence_count": len(matching_blocks),
                "competing_occurrences": competing_blocks,
            }
        )

    # 2. Process explicit candidates from input.json
    handled_cids: set[str] = set(group_ids)
    used_occurrence_keys: set[tuple[Any, ...]] = set()

    for item in explicit_candidates:
        if isinstance(item, str):
            cid = item.strip()
            spec: dict[str, Any] = {"id": cid}
        elif isinstance(item, dict):
            cid = str(item.get("id") or item.get("candidate_id") or "").strip()
            spec = item
        else:
            continue
        if not cid or cid in handled_cids:
            continue
        handled_cids.add(cid)
        if cid not in input_expected_ids:
            input_expected_ids.append(cid)

        anchor = spec.get("anchor") or spec.get("text") or ""
        p_anchor = spec.get("paragraph_anchor") or ""
        p_index = spec.get("paragraph_index")
        n_ctx = spec.get("neighboring_context") or spec.get("context") or ""
        sec_hint = spec.get("section") or ""

        if not docx_data.get("readable"):
            ledger.append(
                {
                    "candidate_id": cid,
                    "is_group": False,
                    "resolved": False,
                    "disambiguation_method": "docx_unreadable",
                    "anchor": anchor,
                    "linked_comments": [],
                    "linked_footnotes": [],
                    "linked_endnotes": [],
                    "competing_occurrences": [],
                }
            )
            unresolved_anchors.append({"candidate_id": cid, "reason": "DOCX unreadable"})
            continue

        # 2a. Check if a native comment explicitly mentions this candidate_id
        id_linked_comments = comments_by_cid.get(cid, [])
        if id_linked_comments and id_linked_comments[0].get("start_location"):
            c0 = id_linked_comments[0]
            loc = c0["start_location"]
            blk = next((b for b in blocks if b["block_index"] == loc["block_index"]), None)
            p_text = ""
            if blk and blk["type"] == "paragraph":
                p_text = blk["text"]
            elif blk and blk["type"] == "table":
                for row in blk["rows"]:
                    for cell in row:
                        if cell["row_index"] == loc.get("row_index") and cell["col_index"] == loc.get("col_index"):
                            p_text = cell["text"]
            mechs = consume_highlights_in_block(blk, loc, c0.get("char_start"), c0.get("char_end"))
            effective_anchor = anchor or c0.get("anchored_text") or ""
            all_hits = find_all_text_occurrences(blocks, effective_anchor) if effective_anchor else []
            competing = format_competing_occurrences(
                all_hits, loc, c0.get("char_start"), c0.get("char_end")
            )
            linked_comments = find_linked_comments_for_span(
                cid, loc, c0.get("char_start"), c0.get("char_end"), comments, comments_by_cid
            )
            linked_fns, linked_ens = get_block_notes(blocks, loc)
            ledger.append(
                {
                    "candidate_id": cid,
                    "is_group": False,
                    "resolved": True,
                    "disambiguation_method": "comment_anchor",
                    "anchor": effective_anchor,
                    "anchored_text": c0.get("anchored_text"),
                    "highlight_mechanisms": mechs,
                    "location": loc,
                    "char_start": c0.get("char_start"),
                    "char_end": c0.get("char_end"),
                    "paragraph_text": p_text,
                    "neighboring_context": get_neighboring_paragraphs(blocks, loc["block_index"]),
                    "linked_comments": linked_comments,
                    "linked_footnotes": linked_fns,
                    "linked_endnotes": linked_ens,
                    "occurrence_count": max(1, len(all_hits)),
                    "competing_occurrences": competing,
                }
            )
            continue

        # 2b. If no explicit anchor string, try inline bracketed ID tag (e.g. "[D01]")
        search_query = anchor
        used_inline_tag = False
        if not search_query:
            for tag_candidate in (f"[{cid}]", f"【{cid}】", cid):
                tag_hits = find_all_text_occurrences(blocks, tag_candidate)
                if tag_hits:
                    search_query = tag_candidate
                    used_inline_tag = True
                    break

        hits = find_all_text_occurrences(blocks, search_query) if search_query else []
        if not hits:
            ledger.append(
                {
                    "candidate_id": cid,
                    "is_group": False,
                    "resolved": False,
                    "disambiguation_method": "anchor_not_found",
                    "anchor": anchor,
                    "linked_comments": id_linked_comments,
                    "linked_footnotes": [],
                    "linked_endnotes": [],
                    "competing_occurrences": [],
                }
            )
            unresolved_anchors.append(
                {"candidate_id": cid, "reason": f"Anchor not found: {anchor or cid!r}"}
            )
            uncertainties.append(f"Candidate {cid}: anchor {anchor or cid!r} not found in DOCX.")
            continue

        chosen = None
        method = "inline_id_tag" if used_inline_tag else "unique_match"
        if len(hits) == 1:
            chosen = hits[0]
        else:
            pool = list(hits)
            if p_index is not None:
                f = [h for h in pool if h["location"].get("paragraph_index") == p_index]
                if f:
                    pool = f
                    method = "paragraph_index"
            if len(pool) > 1 and p_anchor:
                f = [h for h in pool if p_anchor in h["paragraph_text"]]
                if f:
                    pool = f
                    method = "paragraph_anchor"
            if len(pool) > 1 and n_ctx:
                f = [
                    h
                    for h in pool
                    if n_ctx in h["paragraph_text"]
                    or n_ctx in h["context_before"]
                    or n_ctx in h["context_after"]
                ]
                if f:
                    pool = f
                    method = "neighboring_context"
            if len(pool) > 1 and sec_hint:
                f = [h for h in pool if sec_hint in (h["location"].get("section") or "")]
                if f:
                    pool = f
                    method = "section_hint"
            if len(pool) > 1:
                hl_pool = [h for h in pool if h["is_highlighted"]]
                if len(hl_pool) == 1:
                    pool = hl_pool
                    method = "highlight_disambiguation"
                elif len(hl_pool) > 1:
                    unused_hl = [
                        h
                        for h in hl_pool
                        if (
                            h["location"].get("block_index"),
                            h["char_start"],
                            h["char_end"],
                        )
                        not in used_occurrence_keys
                    ]
                    if len(unused_hl) == 1:
                        pool = unused_hl
                        method = "highlight_unused_disambiguation"

            if len(pool) == 1:
                chosen = pool[0]
            else:
                method = "unresolved_ambiguous"

        if chosen is None:
            ledger.append(
                {
                    "candidate_id": cid,
                    "is_group": False,
                    "resolved": False,
                    "disambiguation_method": method,
                    "anchor": anchor,
                    "occurrence_count": len(hits),
                    "ambiguous_occurrences": [
                        {
                            "location": h["location"],
                            "is_highlighted": h["is_highlighted"],
                            "highlight_mechanisms": h["highlight_mechanisms"],
                            "paragraph_text": h["paragraph_text"],
                            "context_before": h["context_before"],
                            "context_after": h["context_after"],
                        }
                        for h in hits
                    ],
                    "linked_comments": id_linked_comments,
                    "linked_footnotes": [],
                    "linked_endnotes": [],
                    "competing_occurrences": [],
                }
            )
            unresolved_anchors.append(
                {
                    "candidate_id": cid,
                    "reason": f"Ambiguous anchor {search_query!r} matched {len(hits)} occurrences",
                    "locations": [h["location"] for h in hits],
                }
            )
            uncertainties.append(
                f"Candidate {cid}: anchor {search_query!r} is ambiguous ({len(hits)} occurrences)."
            )
            continue

        occ_key = (chosen["location"].get("block_index"), chosen["char_start"], chosen["char_end"])
        used_occurrence_keys.add(occ_key)
        blk = next(
            (b for b in blocks if b["block_index"] == chosen["location"]["block_index"]), None
        )
        mechs = consume_highlights_in_block(
            blk, chosen["location"], chosen["char_start"], chosen["char_end"]
        )
        highlight_spans: list[dict[str, Any]] = []
        if used_inline_tag and blk is not None:
            block_hls: list[dict[str, Any]] = []
            if blk["type"] == "paragraph":
                block_hls = blk.get("highlights", [])
            elif blk["type"] == "table":
                r_idx = chosen["location"].get("row_index")
                c_idx = chosen["location"].get("col_index")
                for row in blk.get("rows", []):
                    for cell in row:
                        if (r_idx is None or cell["row_index"] == r_idx) and (
                            c_idx is None or cell["col_index"] == c_idx
                        ):
                            block_hls.extend(cell.get("highlights", []))
            mech_set = set(mechs)
            for hl in block_hls:
                if not hl.get("is_yellow"):
                    continue
                overlaps_tag = not (
                    hl["char_end"] <= chosen["char_start"]
                    or hl["char_start"] >= chosen["char_end"]
                )
                if hl_key(hl) not in consumed_highlight_keys or overlaps_tag:
                    consumed_highlight_keys.add(hl_key(hl))
                    if hl.get("highlight_mechanism"):
                        mech_set.add(hl["highlight_mechanism"])
                    highlight_spans.append(
                        {
                            "text": hl["text"],
                            "char_start": hl["char_start"],
                            "char_end": hl["char_end"],
                            "highlight_mechanism": hl.get("highlight_mechanism"),
                            "color": hl.get("color"),
                            "is_yellow": hl.get("is_yellow"),
                        }
                    )
            mechs = sorted(mech_set)

        linked_comments = find_linked_comments_for_span(
            cid, chosen["location"], chosen["char_start"], chosen["char_end"], comments, comments_by_cid
        )
        if highlight_spans:
            seen_cids = {c["comment_id"] for c in linked_comments}
            for hs in highlight_spans:
                for c in find_linked_comments_for_span(
                    cid, chosen["location"], hs["char_start"], hs["char_end"], comments, comments_by_cid
                ):
                    if c["comment_id"] not in seen_cids:
                        seen_cids.add(c["comment_id"])
                        linked_comments.append(c)
        linked_fns, linked_ens = get_block_notes(blocks, chosen["location"])
        competing = format_competing_occurrences(
            hits, chosen["location"], chosen["char_start"], chosen["char_end"]
        )

        ledger.append(
            {
                "candidate_id": cid,
                "is_group": False,
                "resolved": True,
                "disambiguation_method": method,
                "anchor": anchor or search_query,
                "anchored_text": chosen["matched_text"],
                "is_highlighted": bool(chosen["is_highlighted"] or highlight_spans),
                "highlight_mechanisms": mechs or chosen["highlight_mechanisms"],
                "highlight_spans": highlight_spans,
                "location": chosen["location"],
                "char_start": chosen["char_start"],
                "char_end": chosen["char_end"],
                "paragraph_text": chosen["paragraph_text"],
                "context_before": chosen["context_before"],
                "context_after": chosen["context_after"],
                "neighboring_context": get_neighboring_paragraphs(
                    blocks, chosen["location"]["block_index"]
                ),
                "linked_comments": linked_comments,
                "linked_footnotes": linked_fns,
                "linked_endnotes": linked_ens,
                "occurrence_count": len(hits),
                "competing_occurrences": competing,
            }
        )

    # 3. Auto-discover from comments + yellow highlights ONLY if input.json did NOT define explicit list
    unassigned_yellow_highlights = [
        hl for hl in highlights if hl_key(hl) not in consumed_highlight_keys and hl.get("is_yellow")
    ]
    if not has_explicit_spec:
        for cid, clist in comments_by_cid.items():
            if cid in handled_cids:
                continue
            handled_cids.add(cid)
            c0 = clist[0]
            loc = c0.get("start_location")
            p_text = ""
            mechs: list[str] = []
            if loc:
                blk = next((b for b in blocks if b["block_index"] == loc["block_index"]), None)
                if blk and blk["type"] == "paragraph":
                    p_text = blk["text"]
                elif blk and blk["type"] == "table":
                    for row in blk["rows"]:
                        for cell in row:
                            if cell["row_index"] == loc.get("row_index") and cell["col_index"] == loc.get("col_index"):
                                p_text = cell["text"]
                mechs = consume_highlights_in_block(blk, loc, c0.get("char_start"), c0.get("char_end"))
            linked_fns, linked_ens = get_block_notes(blocks, loc)
            anchor_txt = c0.get("anchored_text") or ""
            all_hits = find_all_text_occurrences(blocks, anchor_txt) if anchor_txt else []
            competing = format_competing_occurrences(
                all_hits, loc, c0.get("char_start"), c0.get("char_end")
            )
            ledger.append(
                {
                    "candidate_id": cid,
                    "is_group": False,
                    "resolved": loc is not None,
                    "disambiguation_method": "comment_discovery" if loc else "comment_unanchored",
                    "anchor": anchor_txt,
                    "anchored_text": c0.get("anchored_text"),
                    "highlight_mechanisms": mechs,
                    "location": loc,
                    "char_start": c0.get("char_start"),
                    "char_end": c0.get("char_end"),
                    "paragraph_text": p_text,
                    "neighboring_context": get_neighboring_paragraphs(blocks, loc["block_index"])
                    if loc
                    else {"prev_paragraph": None, "next_paragraph": None},
                    "linked_comments": clist,
                    "linked_footnotes": linked_fns,
                    "linked_endnotes": linked_ens,
                    "occurrence_count": max(1, len(all_hits)),
                    "competing_occurrences": competing,
                }
            )

        unassigned_yellow_highlights = [
            hl
            for hl in highlights
            if hl_key(hl) not in consumed_highlight_keys and hl.get("is_yellow")
        ]
        if unassigned_yellow_highlights:
            case_id = input_data.get("case_id") or "CASE"
            for idx, hl in enumerate(unassigned_yellow_highlights, start=1):
                loc = hl["location"]
                blk = next((b for b in blocks if b["block_index"] == loc["block_index"]), None)
                if blk and blk["type"] == "paragraph":
                    p_text = blk["text"]
                elif blk and blk["type"] == "table":
                    p_text = ""
                    for row in blk["rows"]:
                        for cell in row:
                            if cell["row_index"] == loc.get("row_index") and cell["col_index"] == loc.get("col_index"):
                                p_text = cell["text"]
                else:
                    p_text = ""
                m = CANDIDATE_ID_RE.search(hl["text"])
                cid = m.group(1) if (m and m.group(1) not in handled_cids) else f"{case_id}-HL{idx}"
                if cid in handled_cids:
                    continue
                handled_cids.add(cid)
                linked_comments = find_linked_comments_for_span(
                    cid, loc, hl["char_start"], hl["char_end"], comments, comments_by_cid
                )
                linked_fns, linked_ens = get_block_notes(blocks, loc)
                all_hits = find_all_text_occurrences(blocks, hl["text"])
                competing = format_competing_occurrences(
                    all_hits, loc, hl["char_start"], hl["char_end"]
                )
                ledger.append(
                    {
                        "candidate_id": cid,
                        "is_group": False,
                        "resolved": True,
                        "disambiguation_method": "unassigned_yellow_highlight",
                        "anchor": hl["text"],
                        "anchored_text": hl["text"],
                        "is_highlighted": True,
                        "highlight_mechanisms": [hl["highlight_mechanism"]]
                        if hl.get("highlight_mechanism")
                        else [],
                        "location": loc,
                        "char_start": hl["char_start"],
                        "char_end": hl["char_end"],
                        "paragraph_text": p_text,
                        "context_before": hl["context_before"],
                        "context_after": hl["context_after"],
                        "neighboring_context": get_neighboring_paragraphs(blocks, loc["block_index"]),
                        "linked_comments": linked_comments,
                        "linked_footnotes": linked_fns,
                        "linked_endnotes": linked_ens,
                        "occurrence_count": max(1, len(all_hits)),
                        "competing_occurrences": competing,
                    }
                )
            unassigned_yellow_highlights = []

    def sort_key(entry: dict[str, Any]) -> tuple[str, int, str]:
        cid = entry["candidate_id"]
        m = re.match(r"^([A-Za-z0-9]+?)-?(\d+)$", cid)
        if m:
            return (m.group(1), int(m.group(2)), cid)
        return (cid, 999999, cid)

    ledger.sort(key=sort_key)

    para_blocks = [b for b in blocks if b["type"] == "paragraph"]
    non_empty_para_indices = [b["paragraph_index"] for b in para_blocks if b["text"].strip()]
    flagged_para_indices = sorted(
        {
            e["location"]["paragraph_index"]
            for e in ledger
            if e.get("resolved")
            and isinstance(e.get("location"), dict)
            and e["location"].get("type") == "paragraph"
            and e["location"].get("paragraph_index") is not None
        }
    )
    non_flagged_para_indices = [
        idx for idx in non_empty_para_indices if idx not in set(flagged_para_indices)
    ]
    ledger_ids = [e["candidate_id"] for e in ledger]
    spurious_added = (
        [cid for cid in ledger_ids if cid not in set(input_expected_ids)]
        if has_explicit_spec
        else []
    )
    missing_from_ledger = [cid for cid in input_expected_ids if cid not in set(ledger_ids)]

    candidate_ledger_check = {
        "discovery_mode": "explicit_input_spec" if has_explicit_spec else "docx_discovery",
        "total_body_paragraphs": len(para_blocks),
        "non_empty_body_paragraphs": len(non_empty_para_indices),
        "flagged_paragraph_indices": flagged_para_indices,
        "non_flagged_paragraph_indices": non_flagged_para_indices,
        "input_expected_ids": input_expected_ids,
        "ledger_candidate_ids": ledger_ids,
        "spurious_candidates_added": spurious_added,
        "missing_from_ledger": missing_from_ledger,
        "unassigned_yellow_highlights_count": len(unassigned_yellow_highlights),
        "group_collapse_summary": group_collapse_summary,
        "reconciliation_passed": len(spurious_added) == 0 and len(missing_from_ledger) == 0,
    }

    return ledger, unresolved_anchors, uncertainties, candidate_ledger_check


def process_input_json(input_path: Path, docx_override: Path | None = None) -> dict[str, Any]:
    input_path = input_path.resolve()
    base_dir = input_path.parent
    missing_files: list[dict[str, str]] = []
    uncertainties: list[str] = []

    if not input_path.exists():
        return {
            "schema_version": "judgment-extract/v4",
            "status": "unable_to_judge",
            "case_id": None,
            "errors": [f"input.json not found: {input_path}"],
            "missing_files": [{"role": "input_json", "path": str(input_path)}],
            "uncertainties": [f"Input file missing: {input_path}"],
            "common_instructions": {},
            "common_instructions_log": [],
            "candidate_ledger": [],
            "candidate_ledger_check": {
                "reconciliation_passed": False,
                "spurious_candidates_added": [],
                "missing_from_ledger": [],
            },
            "expected_candidate_ids": [],
        }

    try:
        input_sha = sha256_file(input_path)
        input_data = json.loads(input_path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as exc:
        return {
            "schema_version": "judgment-extract/v4",
            "status": "unable_to_judge",
            "case_id": None,
            "errors": [f"Failed to parse input.json: {exc}"],
            "missing_files": [],
            "uncertainties": [f"Corrupt input.json: {exc}"],
            "common_instructions": {},
            "common_instructions_log": [],
            "candidate_ledger": [],
            "candidate_ledger_check": {
                "reconciliation_passed": False,
                "spurious_candidates_added": [],
                "missing_from_ledger": [],
            },
            "expected_candidate_ids": [],
        }

    case_id = input_data.get("case_id")

    common_docs: dict[str, Any] = {}
    common_instructions_log: list[dict[str, Any]] = []

    def _read_common_doc(role: str, rel: str) -> None:
        resolved = resolve_ref_path(base_dir, rel)
        if resolved.exists():
            text = resolved.read_text(encoding="utf-8")
            sha = sha256_file(resolved)
            common_docs[role] = {
                "path": str(resolved),
                "exists": True,
                "sha256": sha,
                "char_count": len(text),
                "text": text,
            }
            common_instructions_log.append(
                {
                    "role": role,
                    "rel_path": rel,
                    "resolved_path": str(resolved),
                    "exists": True,
                    "read_status": "read",
                    "sha256": sha,
                    "char_count": len(text),
                }
            )
        else:
            common_docs[role] = {"path": str(resolved), "exists": False}
            common_instructions_log.append(
                {
                    "role": role,
                    "rel_path": rel,
                    "resolved_path": str(resolved),
                    "exists": False,
                    "read_status": "missing",
                    "sha256": None,
                    "char_count": 0,
                }
            )
            missing_files.append({"role": role, "path": str(resolved)})
            uncertainties.append(f"Missing {role} file: {resolved}")

    for key in ("common_task", "common_output"):
        rel = input_data.get(key)
        if isinstance(rel, str) and rel.strip():
            _read_common_doc(key, rel.strip())

    ci_val = input_data.get("common_instructions")
    if isinstance(ci_val, str) and ci_val.strip():
        _read_common_doc("common_instructions", ci_val.strip())
    elif isinstance(ci_val, list):
        for i, rel in enumerate(ci_val, start=1):
            if isinstance(rel, str) and rel.strip():
                _read_common_doc(f"common_instructions_{i}", rel.strip())

    mat_rel, expected_sha = extract_material_spec(input_data)
    if docx_override is not None:
        docx_path = docx_override.resolve()
        docx_data = extract_docx(docx_path)
    elif not mat_rel:
        missing_files.append({"role": "primary_docx", "path": "(not specified in input.json)"})
        uncertainties.append("Primary DOCX path not specified in input.json.")
        docx_data = {
            "readable": False,
            "path": None,
            "sha256": None,
            "errors": ["Primary DOCX path missing from input.json"],
            "blocks": [],
            "highlights": [],
            "highlight_summary": {
                "total_spans": 0,
                "yellow_spans": 0,
                "w_highlight_spans": 0,
                "w_shd_spans": 0,
                "both_mechanism_spans": 0,
                "other_highlight_spans": 0,
                "by_mechanism": {},
            },
            "comments": [],
            "footnotes": [],
            "endnotes": [],
            "candidate_table_entries": [],
        }
    else:
        docx_path = resolve_ref_path(base_dir, mat_rel)
        docx_data = extract_docx(docx_path)

    if not docx_data["readable"]:
        if docx_data.get("path"):
            missing_files.append({"role": "primary_docx", "path": str(docx_data["path"])})
        uncertainties.extend(docx_data["errors"])
    elif expected_sha and docx_data["sha256"] != expected_sha:
        uncertainties.append(
            f"DOCX sha256 mismatch: expected {expected_sha}, got {docx_data['sha256']}"
        )

    ledger, unresolved_anchors, ledger_uncertainties, ledger_check = build_candidate_ledger(
        input_data, docx_data
    )
    uncertainties.extend(ledger_uncertainties)

    for fn in docx_data.get("footnotes", []):
        if fn.get("xml_id_order_mismatch"):
            uncertainties.append(
                f"Footnote XML id={fn['note_id']} differs from document appearance order; "
                f"verify attribution via exact w:footnoteReference/@w:id."
            )
    for en in docx_data.get("endnotes", []):
        if en.get("xml_id_order_mismatch"):
            uncertainties.append(
                f"Endnote XML id={en['note_id']} differs from document appearance order; "
                f"verify attribution via exact w:endnoteReference/@w:id."
            )

    expected_cids = [entry["candidate_id"] for entry in ledger]

    if not docx_data["readable"]:
        status = "unable_to_judge" if not any(e["resolved"] for e in ledger) else "partial"
    elif missing_files or unresolved_anchors:
        status = "partial"
    else:
        status = "ok"

    hl_summary = docx_data.get("highlight_summary", {})
    return {
        "schema_version": "judgment-extract/v4",
        "status": status,
        "case_id": case_id,
        "metadata": {
            "input_path": str(input_path),
            "input_sha256": input_sha,
            "difficulty": input_data.get("difficulty"),
            "case_revision": input_data.get("case_revision"),
            "instruction": input_data.get("instruction"),
            "material_path": docx_data.get("path"),
            "material_sha256": docx_data.get("sha256"),
            "material_expected_sha256": expected_sha,
            "material_sha256_match": (
                docx_data.get("sha256") == expected_sha
                if (docx_data.get("sha256") and expected_sha)
                else None
            ),
            "block_count": len(docx_data.get("blocks", [])),
            "highlight_count": len(docx_data.get("highlights", [])),
            "w_highlight_count": hl_summary.get("w_highlight_spans", 0),
            "w_shd_count": hl_summary.get("w_shd_spans", 0),
            "both_highlight_count": hl_summary.get("both_mechanism_spans", 0),
            "comment_count": len(docx_data.get("comments", [])),
            "footnote_count": len(docx_data.get("footnotes", [])),
            "endnote_count": len(docx_data.get("endnotes", [])),
            "candidate_count": len(ledger),
        },
        "common_instructions": common_docs,
        "common_instructions_log": common_instructions_log,
        "document_blocks": docx_data.get("blocks", []),
        "highlights": docx_data.get("highlights", []),
        "highlight_summary": hl_summary,
        "comments": docx_data.get("comments", []),
        "footnotes": docx_data.get("footnotes", []),
        "endnotes": docx_data.get("endnotes", []),
        "candidate_table_entries": docx_data.get("candidate_table_entries", []),
        "candidate_ledger": ledger,
        "candidate_ledger_check": ledger_check,
        "expected_candidate_ids": expected_cids,
        "unresolved_anchors": unresolved_anchors,
        "missing_files": missing_files,
        "uncertainties": uncertainties,
    }


def process_standalone_docx(docx_path: Path, case_id: str = "DOCX") -> dict[str, Any]:
    docx_data = extract_docx(docx_path.resolve())
    input_stub = {"case_id": case_id}
    ledger, unresolved_anchors, ledger_uncertainties, ledger_check = build_candidate_ledger(
        input_stub, docx_data
    )
    uncertainties = list(docx_data.get("errors", [])) + list(ledger_uncertainties)
    status = "unable_to_judge" if not docx_data["readable"] else ("partial" if unresolved_anchors else "ok")
    hl_summary = docx_data.get("highlight_summary", {})
    return {
        "schema_version": "judgment-extract/v4",
        "status": status,
        "case_id": case_id,
        "metadata": {
            "input_path": None,
            "input_sha256": None,
            "material_path": docx_data.get("path"),
            "material_sha256": docx_data.get("sha256"),
            "block_count": len(docx_data.get("blocks", [])),
            "highlight_count": len(docx_data.get("highlights", [])),
            "w_highlight_count": hl_summary.get("w_highlight_spans", 0),
            "w_shd_count": hl_summary.get("w_shd_spans", 0),
            "both_highlight_count": hl_summary.get("both_mechanism_spans", 0),
            "comment_count": len(docx_data.get("comments", [])),
            "footnote_count": len(docx_data.get("footnotes", [])),
            "endnote_count": len(docx_data.get("endnotes", [])),
            "candidate_count": len(ledger),
        },
        "common_instructions": {},
        "common_instructions_log": [],
        "document_blocks": docx_data.get("blocks", []),
        "highlights": docx_data.get("highlights", []),
        "highlight_summary": hl_summary,
        "comments": docx_data.get("comments", []),
        "footnotes": docx_data.get("footnotes", []),
        "endnotes": docx_data.get("endnotes", []),
        "candidate_table_entries": docx_data.get("candidate_table_entries", []),
        "candidate_ledger": ledger,
        "candidate_ledger_check": ledger_check,
        "expected_candidate_ids": [e["candidate_id"] for e in ledger],
        "unresolved_anchors": unresolved_anchors,
        "missing_files": [] if docx_data["readable"] else [{"role": "primary_docx", "path": str(docx_path)}],
        "uncertainties": uncertainties,
    }


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        description="Extract DOCX body, tables, highlights (w:highlight vs w:shd), comments, footnotes/endnotes, and candidate ledger."
    )
    parser.add_argument("--input", help="Path to case input.json")
    parser.add_argument("--docx", help="Optional standalone or override path to DOCX file")
    parser.add_argument("--case-id", default="DOCX", help="Case ID when using --docx without --input")
    parser.add_argument("--output", help="Optional path to write extracted JSON (defaults to stdout)")
    args = parser.parse_args(argv)

    if not args.input and not args.docx:
        parser.error("Provide --input <input.json> and/or --docx <manuscript.docx>.")

    if args.input:
        payload = process_input_json(
            Path(args.input),
            docx_override=Path(args.docx) if args.docx else None,
        )
    else:
        payload = process_standalone_docx(Path(args.docx), case_id=args.case_id)

    encoded = json.dumps(payload, ensure_ascii=False, indent=2)
    if args.output:
        out_path = Path(args.output)
        out_path.parent.mkdir(parents=True, exist_ok=True)
        out_path.write_text(encoded + "\n", encoding="utf-8")
    else:
        print(encoded)
    return 0


if __name__ == "__main__":
    sys.exit(main())
