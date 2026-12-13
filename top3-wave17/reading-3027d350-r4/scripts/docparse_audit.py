#!/usr/bin/env python3
"""Scientific literature PDF/document parsing inspector, extractor, cleaner, and fidelity auditor.

Pure Python 3.9+ stdlib CLI designed for Harbor DeepSeek Harness execution:
- Non-blocking by default (exit 0 with structured errors/warnings JSON); pass --strict for exit 1 on errors.
- Single-pass `extract` reconstructs two-column reading order from `pdftotext -bbox-layout` XML without
  cross-column line interleaving, strips repeating headers/footers/watermarks, de-hyphenates, and emits
  exact page/bbox/block_id provenance plus honest per-page scan/garble/encryption diagnostics.
- Honors native output_contract.result_fields verbatim; enforces portable relative paths and no redundant
  array duplication; accepts plain-string or object sources/uncertainties; verifies sha256 only when declared.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import os
import re
import shutil
import subprocess
import sys
import xml.etree.ElementTree as ET
from collections import Counter
from pathlib import Path
from typing import Any, Dict, List, Optional, Sequence, Tuple

VERSION = "3.0.0"

# Allowed text-only extensions for submission hygiene checks (Law 6).
ALLOWED_SUBMISSION_EXTS = {
    ".md", ".py", ".json", ".jsonl", ".txt", ".csv", ".sql", ".yaml", ".yml", ".sh",
}

# Patterns for running headers, footers, page numbers, and watermarks.
PAGE_NUM_RE = re.compile(
    r"^\s*(?:[-–—]\s*)?(?:page\s+\d+(?:\s*(?:of|/)\s*\d+)?|\d+\s*(?:of|/)\s*\d+|\d+|[ivxlcdm]+)\s*(?:[-–—]\s*)?$",
    re.IGNORECASE,
)
INLINE_HEADER_FOOTER_RE = re.compile(
    r"(?:[a-z,;]\s+(?:Page\s+\d+\s+(?:of|/)\s+\d+|Downloaded\s+from\s+\S+|©\s*\d{4}|Copyright\s+\d{4}|Preprint\.?\s+Under\s+review|CONFIDENTIAL|DRAFT\s+WATERMARK)\b"
    r"|\b(?:Page\s+\d+\s+(?:of|/)\s+\d+|Downloaded\s+from\s+https?://\S+|All\s+rights\s+reserved\.?)\s+[a-z])",
    re.IGNORECASE,
)
WATERMARK_RE = re.compile(
    r"^\s*(?:CONFIDENTIAL|DRAFT|PREPRINT|DO\s+NOT\s+DISTRIBUTE|UNCORRECTED\s+PROOF|MANUSCRIPT\s+UNDER\s+REVIEW)\s*$",
    re.IGNORECASE,
)
# Garbled / PUA / replacement glyph detection (ToUnicode CMap failure).
GARBLED_GLYPH_RE = re.compile(r"[\ufffd\ue000-\uf8ff]")
# Classic UTF-8-decoded-as-Latin1 mojibake for scientific symbols (±, ≤, ≥, −, ×, α, β, μ, Δ).
MOJIBAKE_SYMBOL_RE = re.compile(r"(?:Â±|Âµ|Â°|â‰¤|â‰¥|âˆ’|â€“|â€”|Ã—|Î±|Î²|Î³|Î¼|Î”|â†’)")
# Markdown table separator cell pattern.
MD_SEP_CELL_RE = re.compile(r"^:?-{2,}:?$")
# Interleaved two-column heuristic: mid-sentence injection of numbered section heading or figure/table caption.
MID_SENTENCE_INTERLEAVE_RE = re.compile(
    r"[a-z,;]\s+(?:\d+(?:\.\d+)*\s+[A-Z][A-Za-z]{2,}\s+[A-Z]|(?:Figure|Fig\.|Table)\s+\d+[:.]\s+[A-Z]|Abstract\s+[A-Z]|Introduction\s+[A-Z]|References\s+\[1\])"
)
# Numeric token extractor for fidelity comparison.
NUMERIC_TOKEN_RE = re.compile(r"(?<![A-Za-z0-9_])[-+]?\d+(?:\.\d+)?(?:[eE][-+]?\d+)?%?")
# LaTeX environment matcher.
LATEX_ENV_RE = re.compile(r"\\(begin|end)\{([A-Za-z*]+)\}")
# Structural candidate patterns for `extract`.
FIG_CAPTION_RE = re.compile(r"^\s*(?:Fig\.?|Figure)\s+\d+[A-Za-z]?\b", re.IGNORECASE)
TBL_CAPTION_RE = re.compile(r"^\s*Table\s+\d+[A-Za-z]?\b", re.IGNORECASE)
REF_HEADING_RE = re.compile(r"^\s*(?:\d+\.?\s+)?(?:References|Bibliography)\s*$", re.IGNORECASE)
EQ_NUM_RE = re.compile(r"\(\d+[a-z]?\)\s*$")
MATH_SYM_RE = re.compile(r"[±≤≥×→∑∫∂∇αβγδεζηθλμνπρστφχψωΔΩ]|(?:\b(?:cm|m|s|mol|L)\s*\^?\s*-\d|\bp\s*[<≤=>]\s*0?\.\d)")
# Host/workspace absolute path leak patterns (does NOT flag /input/... when native contracts use /input/...).
HOST_ABS_PATH_RE = re.compile(r"(?:^|[\s\"'])(?:/Users/|/home/|/tmp/|/var/|/app/work/|[A-Za-z]:\\)")
# Table footnote marker detector in headers/cells.
TABLE_FOOTNOTE_MARKER_RE = re.compile(r"(?:[*†‡§]|(?<=\w)\^?[a-c]\b)")


def sha256_file(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as fh:
        for chunk in iter(lambda: fh.read(65536), b""):
            h.update(chunk)
    return h.hexdigest()


def probe_runtime_tools() -> Dict[str, Optional[str]]:
    tools = [
        "pdftotext",
        "pdfinfo",
        "pdffonts",
        "pdftoppm",
        "pdfimages",
        "tesseract",
        "ocrmypdf",
        "mutool",
        "gs",
    ]
    return {t: shutil.which(t) for t in tools}


def _run_tool(cmd: Sequence[str], timeout: int = 20) -> Tuple[int, str, str]:
    try:
        proc = subprocess.run(
            list(cmd),
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            text=True,
            timeout=timeout,
            check=False,
        )
        return proc.returncode, proc.stdout, proc.stderr
    except (OSError, subprocess.SubprocessError) as exc:
        return -1, "", str(exc)


def _dehyphenate_and_normalize(text: str) -> str:
    """Repair soft line-break hyphenation while preserving true compounds/units and normalizing ligatures."""
    # Rejoin lowercase word-\nnextword soft hyphen breaks (preserves X-ray, self-attention on same line, cm^-2, etc.)
    out = re.sub(r"([a-z]{2,})-\n([a-z]{2,})", r"\1\2", text)
    for lig, repl in (("\ufb00", "ff"), ("\ufb01", "fi"), ("\ufb02", "fl"), ("\ufb03", "ffi"), ("\ufb04", "ffl")):
        out = out.replace(lig, repl)
    return out


def inspect_pdf_file(path: Path, tools: Dict[str, Optional[str]]) -> Dict[str, Any]:
    """Inspect a single PDF for encryption, page count, text layer, and scan/garble signals."""
    info: Dict[str, Any] = {
        "path": str(path),
        "name": path.name,
        "size_bytes": path.stat().st_size if path.exists() else 0,
        "sha256": sha256_file(path) if path.is_file() else None,
        "is_pdf_header": False,
        "encrypted": False,
        "pages": None,
        "has_text_layer": None,
        "garbled_glyph_count": 0,
        "recommended_pipeline": "unknown",
        "diagnostics": [],
    }
    if not path.is_file():
        info["diagnostics"].append("file_not_found")
        info["recommended_pipeline"] = "unreadable"
        return info

    try:
        raw = path.read_bytes()
    except OSError as exc:
        info["diagnostics"].append(f"read_error:{exc}")
        info["recommended_pipeline"] = "unreadable"
        return info

    if raw[:5] == b"%PDF-":
        info["is_pdf_header"] = True
    else:
        info["diagnostics"].append("invalid_pdf_magic_header")

    if b"/Encrypt" in raw:
        info["encrypted"] = True
        info["diagnostics"].append("pdf_encrypt_dictionary_detected")

    raw_pages = len(re.findall(rb"/Type\s*/Page\b", raw))
    if raw_pages > 0:
        info["pages"] = raw_pages

    if tools.get("pdfinfo"):
        rc, out, err = _run_tool([tools["pdfinfo"], str(path)])
        if rc == 0:
            for line in out.splitlines():
                if line.lower().startswith("pages:"):
                    try:
                        info["pages"] = int(line.split(":", 1)[1].strip())
                    except ValueError:
                        pass
                elif line.lower().startswith("encrypted:"):
                    val = line.split(":", 1)[1].strip().lower()
                    if val.startswith("yes"):
                        info["encrypted"] = True
        else:
            if "encrypted" in err.lower() or "password" in err.lower():
                info["encrypted"] = True
                info["diagnostics"].append("pdfinfo_encrypted")
            else:
                info["diagnostics"].append("pdfinfo_failed")

    if info["encrypted"]:
        info["has_text_layer"] = False
        info["recommended_pipeline"] = "unreadable_encrypted"
        return info

    if tools.get("pdftotext"):
        rc, out, err = _run_tool([tools["pdftotext"], "-layout", str(path), "-"])
        if rc == 0:
            stripped = out.strip()
            garbled = len(GARBLED_GLYPH_RE.findall(stripped))
            info["garbled_glyph_count"] = garbled
            pages = info["pages"] or 1
            chars_per_page = len(stripped) / max(pages, 1)
            if len(stripped) == 0 or chars_per_page < 40:
                info["has_text_layer"] = False
                info["diagnostics"].append("low_or_empty_text_layer_likely_scanned")
                info["recommended_pipeline"] = "ocr_required" if tools.get("tesseract") else "unreadable_no_ocr_tool"
            elif garbled > 10 and (garbled / max(len(stripped), 1)) > 0.02:
                info["has_text_layer"] = True
                info["diagnostics"].append("garbled_tounicode_cmap_detected")
                info["recommended_pipeline"] = "hybrid_ocr_fallback"
            else:
                info["has_text_layer"] = True
                info["recommended_pipeline"] = "bbox_layout_extraction"
        else:
            info["diagnostics"].append(f"pdftotext_failed:{err.strip()[:120]}")
            info["recommended_pipeline"] = "ocr_fallback"
    else:
        has_stream_text = b"BT" in raw and b"ET" in raw and (b"Tj" in raw or b"TJ" in raw)
        info["has_text_layer"] = has_stream_text
        if not info["is_pdf_header"]:
            info["recommended_pipeline"] = "unreadable_corrupted"
        elif has_stream_text:
            info["recommended_pipeline"] = "text_layer_detected_use_python_or_pdftotext"
        else:
            info["recommended_pipeline"] = "ocr_required"

    return info


def cmd_inspect(args: argparse.Namespace) -> int:
    root = Path(args.root)
    tools = probe_runtime_tools()
    files: List[Dict[str, Any]] = []
    pdf_reports: List[Dict[str, Any]] = []

    if root.is_file():
        candidates = [root]
    elif root.is_dir():
        candidates = sorted(p for p in root.rglob("*") if p.is_file())
    else:
        payload = {
            "tool": "docparse_audit.inspect",
            "version": VERSION,
            "root": str(root),
            "exists": False,
            "tools": tools,
            "files": [],
            "pdfs": [],
            "errors": [{"code": "root_not_found", "message": f"Input path does not exist: {root}"}],
        }
        _write_or_print(payload, args.out)
        return 1 if args.strict else 0

    for fp in candidates:
        rel = str(fp.relative_to(root)) if root.is_dir() else fp.name
        ext = fp.suffix.lower()
        entry = {
            "path": str(fp),
            "relpath": rel,
            "ext": ext,
            "size_bytes": fp.stat().st_size,
            "sha256": sha256_file(fp),
        }
        files.append(entry)
        if ext == ".pdf":
            pdf_reports.append(inspect_pdf_file(fp, tools))

    payload = {
        "tool": "docparse_audit.inspect",
        "version": VERSION,
        "root": str(root),
        "exists": True,
        "tools": tools,
        "file_count": len(files),
        "pdf_count": len(pdf_reports),
        "files": files,
        "pdfs": pdf_reports,
        "errors": [],
    }
    _write_or_print(payload, args.out)
    return 0


def _local_tag(tag: str) -> str:
    return tag.rsplit("}", 1)[-1].lower()


def _parse_bbox_layout_xml(xml_text: str) -> List[Dict[str, Any]]:
    """Parse `pdftotext -bbox-layout` XHTML/XML into per-page block lists with exact bboxes."""
    # Strip DOCTYPE if present to keep ElementTree strict-XML happy
    cleaned_xml = re.sub(r"<!DOCTYPE[^>]*>", "", xml_text, flags=re.IGNORECASE)
    root = ET.fromstring(cleaned_xml)

    pages: List[Dict[str, Any]] = []
    page_idx = 0
    for elem in root.iter():
        if _local_tag(elem.tag) != "page":
            continue
        page_idx += 1
        p_width = float(elem.attrib.get("width", "612") or 612.0)
        p_height = float(elem.attrib.get("height", "792") or 792.0)
        blocks: List[Dict[str, Any]] = []

        # Collect <block> elements; if none exist, fall back to <line> elements
        block_elems = [e for e in elem.iter() if _local_tag(e.tag) == "block"]
        if block_elems:
            for b_el in block_elems:
                bx0 = float(b_el.attrib.get("xMin", "0") or 0.0)
                by0 = float(b_el.attrib.get("yMin", "0") or 0.0)
                bx1 = float(b_el.attrib.get("xMax", "0") or 0.0)
                by1 = float(b_el.attrib.get("yMax", "0") or 0.0)
                line_texts: List[str] = []
                for l_el in b_el.iter():
                    if _local_tag(l_el.tag) == "line":
                        words = [
                            (w.text or "").strip()
                            for w in l_el.iter()
                            if _local_tag(w.tag) == "word" and (w.text or "").strip()
                        ]
                        if words:
                            line_texts.append(" ".join(words))
                text = "\n".join(line_texts).strip()
                if text:
                    blocks.append({
                        "bbox": [round(bx0, 2), round(by0, 2), round(bx1, 2), round(by1, 2)],
                        "text": text,
                    })
        else:
            for l_el in elem.iter():
                if _local_tag(l_el.tag) != "line":
                    continue
                lx0 = float(l_el.attrib.get("xMin", "0") or 0.0)
                ly0 = float(l_el.attrib.get("yMin", "0") or 0.0)
                lx1 = float(l_el.attrib.get("xMax", "0") or 0.0)
                ly1 = float(l_el.attrib.get("yMax", "0") or 0.0)
                words = [
                    (w.text or "").strip()
                    for w in l_el.iter()
                    if _local_tag(w.tag) == "word" and (w.text or "").strip()
                ]
                text = " ".join(words).strip()
                if text:
                    blocks.append({
                        "bbox": [round(lx0, 2), round(ly0, 2), round(lx1, 2), round(ly1, 2)],
                        "text": text,
                    })

        pages.append({
            "page": page_idx,
            "width": round(p_width, 2),
            "height": round(p_height, 2),
            "blocks": blocks,
        })
    return pages


def reconstruct_page_reading_order(
    blocks: List[Dict[str, Any]],
    page_width: float,
) -> List[Dict[str, Any]]:
    """Order blocks on a page into spanning bands + Left-before-Right column order (zero 串栏)."""
    if not blocks or page_width <= 0:
        return list(blocks)

    mid_x = page_width * 0.5
    spanning: List[Dict[str, Any]] = []
    narrow: List[Dict[str, Any]] = []

    for b in blocks:
        x0, y0, x1, y1 = [float(v) for v in b["bbox"]]
        width_frac = (x1 - x0) / page_width
        crosses_gutter = x0 < page_width * 0.42 and x1 > page_width * 0.58
        item = dict(b)
        if width_frac > 0.58 or crosses_gutter:
            item["column"] = "span"
            spanning.append(item)
        else:
            x_center = (x0 + x1) * 0.5
            item["column"] = "left" if x_center < mid_x else "right"
            narrow.append(item)

    # Check if the page actually has two-column narrow content; if single-column, sort purely by y0, x0
    has_left = any(b["column"] == "left" for b in narrow)
    has_right = any(b["column"] == "right" for b in narrow)
    if not (has_left and has_right):
        ordered = sorted(spanning + narrow, key=lambda b: (b["bbox"][1], b["bbox"][0]))
        return ordered

    spanning.sort(key=lambda b: (b["bbox"][1], b["bbox"][0]))
    ordered_out: List[Dict[str, Any]] = []
    remaining = list(narrow)

    def _emit_band(band_blocks: List[Dict[str, Any]]) -> None:
        lefts = sorted((b for b in band_blocks if b["column"] == "left"), key=lambda b: (b["bbox"][1], b["bbox"][0]))
        rights = sorted((b for b in band_blocks if b["column"] == "right"), key=lambda b: (b["bbox"][1], b["bbox"][0]))
        ordered_out.extend(lefts)
        ordered_out.extend(rights)

    for sp in spanning:
        sp_y0 = float(sp["bbox"][1])
        above = [b for b in remaining if float(b["bbox"][1]) < sp_y0]
        remaining = [b for b in remaining if float(b["bbox"][1]) >= sp_y0]
        _emit_band(above)
        ordered_out.append(sp)

    _emit_band(remaining)
    return ordered_out


def extract_from_bbox_xml(xml_text: str, source_name: str = "") -> Dict[str, Any]:
    """Run deterministic two-column reading-order reconstruction, de-noising, and structural tagging."""
    raw_pages = _parse_bbox_layout_xml(xml_text)
    n_pages = len(raw_pages)

    # Detect repeating top/bottom headers & footers across pages
    top_counter: Counter[str] = Counter()
    bottom_counter: Counter[str] = Counter()
    if n_pages >= 2:
        for pg in raw_pages:
            p_h = float(pg["height"] or 792.0)
            for b in pg["blocks"]:
                txt = b["text"].strip()
                if not txt or len(txt) > 140:
                    continue
                y0, y1 = float(b["bbox"][1]), float(b["bbox"][3])
                norm = _normalize_line_for_repeat(txt.replace("\n", " "))
                if y0 <= p_h * 0.11:
                    top_counter[norm] += 1
                if y1 >= p_h * 0.89:
                    bottom_counter[norm] += 1

    repeat_threshold = max(2, int(n_pages * 0.5)) if n_pages >= 3 else 2
    repeating_headers = {k for k, v in top_counter.items() if v >= repeat_threshold}
    repeating_footers = {k for k, v in bottom_counter.items() if v >= repeat_threshold}

    removed_artifacts: List[Dict[str, Any]] = []
    all_blocks: List[Dict[str, Any]] = []
    page_diagnostics: List[Dict[str, Any]] = []
    figure_captions: List[Dict[str, Any]] = []
    table_captions: List[Dict[str, Any]] = []
    equation_candidates: List[Dict[str, Any]] = []
    pages_out: List[Dict[str, Any]] = []

    for pg in raw_pages:
        pno = int(pg["page"])
        p_w = float(pg["width"] or 612.0)
        p_h = float(pg["height"] or 792.0)
        kept_raw: List[Dict[str, Any]] = []

        for b in pg["blocks"]:
            txt = b["text"].strip()
            y0, y1 = float(b["bbox"][1]), float(b["bbox"][3])
            in_top_margin = y0 <= p_h * 0.11
            in_bot_margin = y1 >= p_h * 0.89
            single_line = txt.replace("\n", " ").strip()
            norm = _normalize_line_for_repeat(single_line)

            if PAGE_NUM_RE.match(single_line) and (in_top_margin or in_bot_margin):
                removed_artifacts.append({"page": pno, "kind": "page_number", "text": single_line, "bbox": b["bbox"]})
                continue
            if WATERMARK_RE.match(single_line):
                removed_artifacts.append({"page": pno, "kind": "watermark", "text": single_line, "bbox": b["bbox"]})
                continue
            if in_top_margin and norm in repeating_headers:
                removed_artifacts.append({"page": pno, "kind": "running_header", "text": single_line, "bbox": b["bbox"]})
                continue
            if in_bot_margin and norm in repeating_footers:
                removed_artifacts.append({"page": pno, "kind": "running_footer", "text": single_line, "bbox": b["bbox"]})
                continue
            kept_raw.append(b)

        ordered = reconstruct_page_reading_order(kept_raw, p_w)
        page_blocks: List[Dict[str, Any]] = []
        page_text_parts: List[str] = []

        for b_idx, b in enumerate(ordered, start=1):
            clean_txt = _dehyphenate_and_normalize(b["text"]).strip()
            if not clean_txt:
                continue
            block_id = f"p{pno}_b{b_idx}"
            rec = {
                "block_id": block_id,
                "page": pno,
                "column": b.get("column", "span"),
                "bbox": b["bbox"],
                "text": clean_txt,
            }
            page_blocks.append(rec)
            all_blocks.append(rec)
            page_text_parts.append(clean_txt)

            if FIG_CAPTION_RE.match(clean_txt):
                figure_captions.append({"page": pno, "block_id": block_id, "bbox": b["bbox"], "caption": clean_txt})
            elif TBL_CAPTION_RE.match(clean_txt):
                table_captions.append({"page": pno, "block_id": block_id, "bbox": b["bbox"], "caption": clean_txt})
            elif EQ_NUM_RE.search(clean_txt) and MATH_SYM_RE.search(clean_txt):
                equation_candidates.append({"page": pno, "block_id": block_id, "bbox": b["bbox"], "text": clean_txt})

        joined_page = "\n\n".join(page_text_parts)
        garbled = len(GARBLED_GLYPH_RE.findall(joined_page))
        mojibake = len(MOJIBAKE_SYMBOL_RE.findall(joined_page))
        if len(joined_page) < 40:
            p_status = "scanned_no_ocr"
            p_method = "none"
        elif garbled > 10 and (garbled / max(len(joined_page), 1)) > 0.02:
            p_status = "unreadable_garbled"
            p_method = "text_layer_garbled"
        else:
            p_status = "ok"
            p_method = "text_layer"

        page_diagnostics.append({
            "page": pno,
            "status": p_status,
            "extraction_method": p_method,
            "char_count": len(joined_page),
            "block_count": len(page_blocks),
            "garbled_glyph_count": garbled,
            "mojibake_symbol_count": mojibake,
        })
        pages_out.append({
            "page": pno,
            "width": p_w,
            "height": p_h,
            "status": p_status,
            "text": joined_page,
            "blocks": page_blocks,
        })

    unreadable = [d["page"] for d in page_diagnostics if d["status"] != "ok"]
    overall_status = "partial" if unreadable and len(unreadable) < n_pages else ("unreadable" if unreadable and n_pages > 0 else "complete")

    return {
        "tool": "docparse_audit.extract",
        "version": VERSION,
        "source": source_name,
        "status": overall_status,
        "page_count": n_pages,
        "unreadable_pages": unreadable,
        "removed_artifact_count": len(removed_artifacts),
        "removed_artifacts": removed_artifacts,
        "page_diagnostics": page_diagnostics,
        "figure_captions": figure_captions,
        "table_captions": table_captions,
        "equation_candidates": equation_candidates,
        "blocks": all_blocks,
        "pages": pages_out,
        "errors": [],
    }


def cmd_extract(args: argparse.Namespace) -> int:
    xml_text: Optional[str] = None
    source_name = ""

    if args.bbox_html:
        bpath = Path(args.bbox_html)
        if not bpath.is_file():
            payload = {
                "tool": "docparse_audit.extract",
                "version": VERSION,
                "status": "failed",
                "errors": [{"code": "input_not_found", "message": f"bbox-layout file not found: {bpath}"}],
            }
            _write_or_print(payload, args.out)
            return 1 if args.strict else 0
        xml_text = bpath.read_text(encoding="utf-8", errors="replace")
        source_name = bpath.name
    elif args.pdf:
        pdf_path = Path(args.pdf)
        source_name = pdf_path.name
        tools = probe_runtime_tools()
        info = inspect_pdf_file(pdf_path, tools)
        if not pdf_path.is_file():
            payload = {
                "tool": "docparse_audit.extract",
                "version": VERSION,
                "source": source_name,
                "status": "failed",
                "errors": [{"code": "pdf_not_found", "message": f"PDF not found: {pdf_path}"}],
            }
            _write_or_print(payload, args.out)
            return 1 if args.strict else 0
        if info["encrypted"] or not info["is_pdf_header"]:
            status = "unreadable_encrypted" if info["encrypted"] else "unreadable_corrupted"
            payload = {
                "tool": "docparse_audit.extract",
                "version": VERSION,
                "source": source_name,
                "status": status,
                "page_count": info.get("pages") or 0,
                "unreadable_pages": list(range(1, (info.get("pages") or 1) + 1)),
                "page_diagnostics": [
                    {"page": p, "status": status, "extraction_method": "none", "text": ""}
                    for p in range(1, (info.get("pages") or 1) + 1)
                ],
                "diagnostics": info["diagnostics"],
                "errors": [{"code": status, "message": f"PDF '{source_name}' cannot be extracted ({status})."}],
            }
            _write_or_print(payload, args.out)
            return 1 if args.strict else 0
        if not tools.get("pdftotext"):
            payload = {
                "tool": "docparse_audit.extract",
                "version": VERSION,
                "source": source_name,
                "status": "partial",
                "errors": [{"code": "pdftotext_unavailable", "message": "pdftotext is not installed; use Python PDF parser or OCR fallback."}],
            }
            _write_or_print(payload, args.out)
            return 1 if args.strict else 0
        rc, out, err = _run_tool([tools["pdftotext"], "-bbox-layout", str(pdf_path), "-"], timeout=60)
        if rc != 0 or not out.strip():
            payload = {
                "tool": "docparse_audit.extract",
                "version": VERSION,
                "source": source_name,
                "status": "failed",
                "errors": [{"code": "pdftotext_bbox_failed", "message": f"pdftotext -bbox-layout failed: {err.strip()[:200]}"}],
            }
            _write_or_print(payload, args.out)
            return 1 if args.strict else 0
        xml_text = out
    else:
        payload = {
            "tool": "docparse_audit.extract",
            "version": VERSION,
            "status": "failed",
            "errors": [{"code": "missing_input", "message": "Provide --pdf or --bbox-html."}],
        }
        _write_or_print(payload, args.out)
        return 1 if args.strict else 0

    try:
        result = extract_from_bbox_xml(xml_text, source_name=source_name)
    except ET.ParseError as exc:
        payload = {
            "tool": "docparse_audit.extract",
            "version": VERSION,
            "source": source_name,
            "status": "failed",
            "errors": [{"code": "bbox_xml_parse_error", "message": f"Failed to parse bbox-layout XML: {exc}"}],
        }
        _write_or_print(payload, args.out)
        return 1 if args.strict else 0

    if args.markdown:
        md_lines: List[str] = []
        for pg in result["pages"]:
            md_lines.append(f"<!-- Page {pg['page']} ({pg['status']}) -->")
            if pg["text"]:
                md_lines.append(pg["text"])
            else:
                md_lines.append(f"[UNREADABLE: page {pg['page']}, status={pg['status']}]")
            md_lines.append("")
        md_path = Path(args.markdown)
        md_path.parent.mkdir(parents=True, exist_ok=True)
        md_path.write_text("\n".join(md_lines).strip() + "\n", encoding="utf-8")

    _write_or_print(result, args.out)
    return 0


def _normalize_line_for_repeat(line: str) -> str:
    s = re.sub(r"\d+", "<N>", line.strip())
    s = re.sub(r"\s+", " ", s)
    return s.lower()


def clean_pages(pages: List[str]) -> Dict[str, Any]:
    """Remove repeating running headers/footers/page numbers/watermarks and de-hyphenate line breaks."""
    page_lines: List[List[str]] = [p.splitlines() for p in pages]
    n_pages = len(page_lines)

    top_counter: Counter[str] = Counter()
    bottom_counter: Counter[str] = Counter()
    if n_pages >= 2:
        for lines in page_lines:
            non_empty = [ln.strip() for ln in lines if ln.strip()]
            if not non_empty:
                continue
            for ln in non_empty[:2]:
                top_counter[_normalize_line_for_repeat(ln)] += 1
            for ln in non_empty[-2:]:
                bottom_counter[_normalize_line_for_repeat(ln)] += 1

    repeat_threshold = max(2, int(n_pages * 0.5)) if n_pages >= 3 else 2
    repeating_headers = {k for k, v in top_counter.items() if v >= repeat_threshold and len(k) <= 140}
    repeating_footers = {k for k, v in bottom_counter.items() if v >= repeat_threshold and len(k) <= 140}

    cleaned_pages: List[Dict[str, Any]] = []
    removed_artifacts: List[Dict[str, Any]] = []

    for idx, lines in enumerate(page_lines, start=1):
        kept: List[str] = []
        non_empty_indices = [i for i, ln in enumerate(lines) if ln.strip()]
        top_set = set(non_empty_indices[:2])
        bot_set = set(non_empty_indices[-2:])

        for i, raw_ln in enumerate(lines):
            stripped = raw_ln.strip()
            if not stripped:
                kept.append("")
                continue
            norm = _normalize_line_for_repeat(stripped)
            if PAGE_NUM_RE.match(stripped) and (i in top_set or i in bot_set):
                removed_artifacts.append({"page": idx, "kind": "page_number", "text": stripped})
                continue
            if WATERMARK_RE.match(stripped):
                removed_artifacts.append({"page": idx, "kind": "watermark", "text": stripped})
                continue
            if i in top_set and norm in repeating_headers:
                removed_artifacts.append({"page": idx, "kind": "running_header", "text": stripped})
                continue
            if i in bot_set and norm in repeating_footers:
                removed_artifacts.append({"page": idx, "kind": "running_footer", "text": stripped})
                continue
            kept.append(raw_ln)

        joined = "\n".join(kept)
        dehyphenated = _dehyphenate_and_normalize(joined)

        garbled_count = len(GARBLED_GLYPH_RE.findall(dehyphenated))
        cleaned_pages.append(
            {
                "page": idx,
                "text": dehyphenated.strip(),
                "char_count": len(dehyphenated.strip()),
                "garbled_glyph_count": garbled_count,
                "status": "unreadable_garbled" if garbled_count > 10 else ("empty" if not dehyphenated.strip() else "ok"),
            }
        )

    return {
        "tool": "docparse_audit.clean",
        "version": VERSION,
        "page_count": n_pages,
        "removed_artifact_count": len(removed_artifacts),
        "removed_artifacts": removed_artifacts,
        "pages": cleaned_pages,
    }


def cmd_clean(args: argparse.Namespace) -> int:
    in_path = Path(args.input)
    if not in_path.is_file():
        payload = {
            "tool": "docparse_audit.clean",
            "version": VERSION,
            "errors": [{"code": "input_not_found", "message": f"Input file not found: {in_path}"}],
        }
        _write_or_print(payload, args.out)
        return 1 if args.strict else 0

    raw = in_path.read_text(encoding="utf-8", errors="replace")
    if in_path.suffix.lower() == ".json":
        try:
            obj = json.loads(raw)
        except json.JSONDecodeError as exc:
            payload = {
                "tool": "docparse_audit.clean",
                "version": VERSION,
                "errors": [{"code": "invalid_json", "message": f"Failed to parse JSON input: {exc}"}],
                "warnings": [],
            }
            _write_or_print(payload, args.out)
            return 1 if args.strict else 0
        if isinstance(obj, list):
            pages = [str(p.get("text", "") if isinstance(p, dict) else p) for p in obj]
        elif isinstance(obj, dict) and isinstance(obj.get("pages"), list):
            pages = [str(p.get("text", "") if isinstance(p, dict) else p) for p in obj["pages"]]
        else:
            pages = [raw]
    else:
        pages = raw.split("\f")
        if len(pages) > 1 and not pages[-1].strip():
            pages = pages[:-1]

    result = clean_pages(pages)
    _write_or_print(result, args.out)
    return 0


def _collect_text_fragments(obj: Any, path: str = "$") -> List[Tuple[str, str]]:
    """Collect (json_path, text) pairs from common structured document fields."""
    out: List[Tuple[str, str]] = []
    if isinstance(obj, str):
        if len(obj.strip()) > 0:
            out.append((path, obj))
    elif isinstance(obj, list):
        for i, item in enumerate(obj):
            out.extend(_collect_text_fragments(item, f"{path}[{i}]"))
    elif isinstance(obj, dict):
        skip_keys = {
            "sha256", "path", "source_path", "case_id", "status", "tool", "version",
            "stripped_noise", "removed_artifacts", "discarded_headers", "discarded_footers",
            "sources", "uncertainties", "page_diagnostics",
        }
        for k, v in obj.items():
            if k in skip_keys:
                continue
            out.extend(_collect_text_fragments(v, f"{path}.{k}"))
    return out


def _check_markdown_tables(text: str, location: str, errors: List[Dict[str, Any]], warnings: List[Dict[str, Any]]) -> int:
    """Validate every Markdown pipe-table block in text. Returns count of tables inspected."""
    lines = text.splitlines()
    tables_found = 0
    i = 0
    while i < len(lines):
        ln = lines[i].strip()
        if ln.startswith("|") and ln.endswith("|") and ln.count("|") >= 2:
            block: List[str] = []
            start_line = i + 1
            while i < len(lines) and lines[i].strip().startswith("|") and lines[i].strip().endswith("|"):
                block.append(lines[i].strip())
                i += 1
            if len(block) >= 2:
                tables_found += 1
                col_counts = [len([c for c in row.strip("|").split("|")]) for row in block]
                header_cols = col_counts[0]
                sep_cells = [c.strip() for c in block[1].strip("|").split("|")]
                if not all(MD_SEP_CELL_RE.match(c) for c in sep_cells):
                    errors.append({
                        "code": "broken_markdown_table_separator",
                        "location": f"{location}:line {start_line}",
                        "message": f"Markdown table at line {start_line} has malformed separator row: {block[1][:80]}",
                    })
                ragged = [
                    (start_line + idx, cnt)
                    for idx, cnt in enumerate(col_counts)
                    if cnt != header_cols
                ]
                if ragged:
                    errors.append({
                        "code": "ragged_markdown_table",
                        "location": f"{location}:line {start_line}",
                        "message": (
                            f"Markdown table at line {start_line} has inconsistent column counts "
                            f"(header={header_cols}, mismatches={ragged[:5]})."
                        ),
                    })
        else:
            i += 1
    return tables_found


def _header_row_width(header_row: List[Any]) -> int:
    """Compute column width of a header row, honoring optional colspan dicts."""
    width = 0
    for cell in header_row:
        if isinstance(cell, dict) and isinstance(cell.get("colspan"), int) and cell["colspan"] >= 1:
            width += cell["colspan"]
        else:
            width += 1
    return width


def _check_structured_tables(tables: Any, errors: List[Dict[str, Any]], warnings: List[Dict[str, Any]]) -> int:
    """Validate structured table objects (headers/rows/colspan/footnotes/provenance)."""
    if not isinstance(tables, list):
        return 0
    count = 0
    for idx, tbl in enumerate(tables):
        if not isinstance(tbl, dict):
            continue
        count += 1
        tid = tbl.get("table_id") or tbl.get("id") or f"tables[{idx}]"
        headers = tbl["headers"] if "headers" in tbl else tbl.get("columns")
        rows = tbl["rows"] if "rows" in tbl else tbl.get("data")
        md = tbl.get("markdown")
        if isinstance(md, str) and md.strip():
            _check_markdown_tables(md, f"tables[{idx}].markdown", errors, warnings)

        expected_cols: Optional[int] = None
        if isinstance(headers, list) and headers:
            if isinstance(headers[0], list):
                expected_cols = _header_row_width(headers[-1])
                for h_idx, hrow in enumerate(headers):
                    if isinstance(hrow, list):
                        hw = _header_row_width(hrow)
                        if hw != expected_cols:
                            errors.append({
                                "code": "ragged_merged_table_header",
                                "location": f"{tid}.headers[{h_idx}]",
                                "message": f"Table '{tid}' header row {h_idx} spans {hw} columns, expected {expected_cols}.",
                            })
            else:
                expected_cols = _header_row_width(headers)

        has_footnote_marker = False
        if isinstance(headers, list):
            flat_h = [c for sub in headers for c in (sub if isinstance(sub, list) else [sub])]
            if any(isinstance(c, str) and re.search(r"[†‡*]", c) for c in flat_h):
                has_footnote_marker = True

        if isinstance(rows, list):
            if len(rows) == 0 and tbl.get("status") not in {"unreadable", "image_only", "image_only_unparsed", "not_reported"}:
                errors.append({
                    "code": "empty_structured_table",
                    "location": str(tid),
                    "message": f"Table '{tid}' has 0 rows without marking status as unreadable/image_only.",
                })
            for r_idx, row in enumerate(rows):
                if isinstance(row, list):
                    if expected_cols is None:
                        expected_cols = len(row)
                    elif len(row) != expected_cols:
                        errors.append({
                            "code": "ragged_structured_table",
                            "location": f"{tid}.rows[{r_idx}]",
                            "message": f"Table '{tid}' row {r_idx} has {len(row)} cells, expected {expected_cols}.",
                        })
                    if any(isinstance(c, str) and re.search(r"[†‡]", c) for c in row):
                        has_footnote_marker = True

        # Advisory check for unbound table footnotes (*, †, ‡)
        table_notes = tbl.get("table_notes") or tbl.get("footnotes") or tbl.get("notes")
        if has_footnote_marker and not table_notes:
            warnings.append({
                "code": "table_footnote_marker_unbound",
                "location": str(tid),
                "message": f"Table '{tid}' contains footnote markers (*/†/‡) without a 'table_notes' or 'footnotes' field.",
            })

        # Provenance check on table
        has_page = any(tbl.get(k) is not None for k in ("page", "pages", "page_range", "page_number"))
        if not has_page:
            errors.append({
                "code": "missing_table_provenance",
                "location": str(tid),
                "message": f"Table '{tid}' is missing page provenance locator (page/pages/page_range).",
            })
        elif tbl.get("bbox") is None and tbl.get("block_id") is None:
            warnings.append({
                "code": "table_missing_bbox",
                "location": str(tid),
                "message": f"Table '{tid}' has page locator but no bbox/block_id.",
            })
    return count


def _check_latex_balance(text: str, location: str, errors: List[Dict[str, Any]]) -> None:
    """Check for broken/unbalanced display math, inline math, or LaTeX environments."""
    cleaned = text.replace(r"\$", "")
    display_count = cleaned.count("$$")
    if display_count % 2 != 0:
        errors.append({
            "code": "unbalanced_display_latex",
            "location": location,
            "message": f"Odd number of '$$' display math delimiters ({display_count}) at {location}.",
        })
    no_display = cleaned.replace("$$", "")
    single_dollars = [m.start() for m in re.finditer(r"\$", no_display)]
    if len(single_dollars) % 2 != 0:
        math_dollars = [
            pos for pos in single_dollars
            if not re.match(r"\$\d[\d,]*(?:\.\d+)?(?:\s*(?:M|B|K|million|billion|USD)\b)?(?!\s*[=+\-*/^_\\])", no_display[pos:])
        ]
        if len(math_dollars) % 2 != 0:
            errors.append({
                "code": "unbalanced_inline_latex",
                "location": location,
                "message": f"Unbalanced inline '$' LaTeX delimiter at {location}.",
            })

    stack: List[str] = []
    for m in LATEX_ENV_RE.finditer(text):
        kind, env = m.group(1), m.group(2)
        if kind == "begin":
            stack.append(env)
        else:
            if not stack or stack[-1] != env:
                errors.append({
                    "code": "unbalanced_latex_environment",
                    "location": location,
                    "message": f"Mismatched \\end{{{env}}} in LaTeX at {location}.",
                })
                return
            stack.pop()
    if stack:
        errors.append({
            "code": "unclosed_latex_environment",
            "location": location,
            "message": f"Unclosed LaTeX environment(s) {stack} at {location}.",
        })


def _check_reading_order_blocks(blocks: Any, errors: List[Dict[str, Any]]) -> None:
    """Detect two-column reading order inversion in ordered blocks with [x0, y0, x1, y1] bboxes."""
    if not isinstance(blocks, list) or len(blocks) < 3:
        return
    by_page: Dict[int, List[Dict[str, Any]]] = {}
    for b in blocks:
        if not isinstance(b, dict):
            continue
        p = b.get("page")
        bbox = b.get("bbox")
        if isinstance(p, int) and isinstance(bbox, list) and len(bbox) == 4:
            by_page.setdefault(p, []).append(b)

    for page, pblocks in by_page.items():
        if len(pblocks) < 4:
            continue
        max_x = max(float(b["bbox"][2]) for b in pblocks)
        if max_x <= 0:
            continue
        mid_x = max_x * 0.5
        cols: List[Tuple[str, float, float]] = []
        for b in pblocks:
            x0, y0, x1, y1 = [float(v) for v in b["bbox"]]
            width_frac = (x1 - x0) / max_x
            if width_frac > 0.58:
                continue
            col = "L" if ((x0 + x1) / 2.0) < mid_x else "R"
            cols.append((col, y0, y1))

        if len(cols) < 4:
            continue
        alternations = 0
        for (c1, y1a, _), (c2, y2a, _) in zip(cols, cols[1:]):
            if c1 != c2 and abs(y1a - y2a) < 45.0:
                alternations += 1
        if alternations >= 2:
            errors.append({
                "code": "interleaved_column_reading_order",
                "location": f"page {page}",
                "message": (
                    f"Page {page} shows {alternations} left/right column alternations at the same vertical band "
                    f"(two-column interleaving / 串栏)."
                ),
            })


def _resolve_source_path(raw_path: str, source_dir: Optional[Path]) -> Optional[Path]:
    p = Path(raw_path)
    if p.is_file():
        return p
    if source_dir is not None:
        cand = source_dir / raw_path.lstrip("/")
        if cand.is_file():
            return cand
        cand2 = source_dir / p.name
        if cand2.is_file():
            return cand2
    return None


def _check_sources_and_sha(
    sources: Any,
    source_dir: Optional[Path],
    errors: List[Dict[str, Any]],
    warnings: List[Dict[str, Any]],
) -> None:
    """Law 2: accept plain-string OR object sources; verify optional sha256 only when declared."""
    if sources is None:
        warnings.append({
            "code": "missing_sources_field",
            "location": "$.sources",
            "message": "Result has no 'sources' list; include source file/page locators for auditability.",
        })
        return
    if not isinstance(sources, list):
        warnings.append({
            "code": "non_list_sources",
            "location": "$.sources",
            "message": "'sources' should be a list of strings or source objects.",
        })
        return
    if len(sources) == 0:
        warnings.append({
            "code": "empty_sources",
            "location": "$.sources",
            "message": "'sources' list is empty.",
        })
        return

    for idx, src in enumerate(sources):
        if isinstance(src, str):
            if HOST_ABS_PATH_RE.search(src):
                warnings.append({
                    "code": "absolute_path_leak",
                    "location": f"$.sources[{idx}]",
                    "message": f"Source entry contains host/work absolute path '{src}'; prefer portable relative paths.",
                })
            continue
        if isinstance(src, dict):
            declared_sha = src.get("sha256")
            raw_path = src.get("path") or src.get("file") or src.get("source_path")
            if isinstance(raw_path, str) and HOST_ABS_PATH_RE.search(raw_path):
                warnings.append({
                    "code": "absolute_path_leak",
                    "location": f"$.sources[{idx}]",
                    "message": f"Source path contains host/work absolute path '{raw_path}'; prefer portable relative paths.",
                })
            if declared_sha and isinstance(raw_path, str):
                resolved = _resolve_source_path(raw_path, source_dir)
                if resolved is not None:
                    actual = sha256_file(resolved)
                    if actual.lower() != str(declared_sha).strip().lower():
                        errors.append({
                            "code": "sha256_mismatch",
                            "location": f"$.sources[{idx}]",
                            "message": f"Declared sha256 mismatch for '{raw_path}': expected {declared_sha}, got {actual}.",
                        })


def _check_contract_hygiene(data: Dict[str, Any], warnings: List[Dict[str, Any]]) -> None:
    """Check portable relative paths and no redundant top-level vs nested wrapper array duplication."""
    # Check for redundant array duplication between top-level and result/parsed_document wrapper
    for wrapper_key in ("result", "parsed_document", "document", "extracted_document"):
        nested = data.get(wrapper_key)
        if not isinstance(nested, dict):
            continue
        for arr_key in ("sections", "tables", "equations", "figures", "references", "blocks"):
            top_val = data.get(arr_key)
            sub_val = nested.get(arr_key)
            if isinstance(top_val, list) and isinstance(sub_val, list) and len(top_val) > 0 and top_val == sub_val:
                warnings.append({
                    "code": "redundant_nested_array_duplication",
                    "location": f"$.{arr_key} & $.{wrapper_key}.{arr_key}",
                    "message": (
                        f"Array '{arr_key}' ({len(top_val)} items) is duplicated identically at top-level and "
                        f"under '{wrapper_key}.{arr_key}'; keep a single canonical location per output_contract.result_fields."
                    ),
                })

    # Check common artifact path fields for host/work absolute path leaks
    for path_key in ("markdown_path", "output_markdown", "artifact_path", "artifacts", "output_files"):
        val = data.get(path_key)
        if isinstance(val, str) and HOST_ABS_PATH_RE.search(val):
            warnings.append({
                "code": "absolute_path_leak",
                "location": f"$.{path_key}",
                "message": f"Field '{path_key}' contains host/work absolute path '{val}'; use portable relative paths.",
            })
        elif isinstance(val, list):
            for i, item in enumerate(val):
                s = item if isinstance(item, str) else (item.get("path") if isinstance(item, dict) else None)
                if isinstance(s, str) and HOST_ABS_PATH_RE.search(s):
                    warnings.append({
                        "code": "absolute_path_leak",
                        "location": f"$.{path_key}[{i}]",
                        "message": f"Artifact entry contains host/work absolute path '{s}'; use portable relative paths.",
                    })


def _check_uncertainties(
    uncertainties: Any,
    status_norm: str,
    unreadable_pages: List[Any],
    errors: List[Dict[str, Any]],
    warnings: List[Dict[str, Any]],
) -> None:
    """Law 2: accept plain-string OR object uncertainties; enforce honest reporting when partial/unreadable."""
    has_items = isinstance(uncertainties, list) and len(uncertainties) > 0
    if status_norm in {"partial", "failed", "unreadable", "insufficient_evidence", "refused"} and not has_items:
        errors.append({
            "code": "missing_uncertainties_on_non_complete_status",
            "location": "$.uncertainties",
            "message": f"Status is '{status_norm}' but 'uncertainties' is empty; document exact limits and manual-handoff points.",
        })
    if unreadable_pages and not has_items:
        errors.append({
            "code": "unreported_unreadable_pages_in_uncertainties",
            "location": "$.uncertainties",
            "message": f"Unreadable/corrupted/encrypted pages {unreadable_pages} were detected but 'uncertainties' is empty.",
        })


def _extract_unreadable_pages(result: Dict[str, Any]) -> Tuple[List[Any], List[Dict[str, Any]]]:
    """Identify pages marked unreadable/encrypted/corrupted/scanned_no_ocr and check for fabricated text."""
    unreadable: List[Any] = []
    fabricated: List[Dict[str, Any]] = []
    bad_states = {"unreadable", "encrypted", "corrupted", "scanned_no_ocr", "unreadable_encrypted", "unreadable_garbled"}

    for key in ("page_diagnostics", "pages"):
        items = result.get(key)
        if not isinstance(items, list):
            continue
        for idx, p in enumerate(items):
            if not isinstance(p, dict):
                continue
            st = str(p.get("status", "")).strip().lower()
            is_bad = st in bad_states or p.get("encrypted") is True or p.get("readable") is False
            if is_bad:
                page_id = p.get("page", idx + 1)
                if page_id not in unreadable:
                    unreadable.append(page_id)
                txt = str(p.get("text") or p.get("content") or "").strip()
                method = str(p.get("extraction_method") or p.get("method") or "").lower()
                if len(txt) >= 60 and "ocr" not in method and not txt.lower().startswith("[unreadable"):
                    fabricated.append({"page": page_id, "chars": len(txt), "status": st})
    return unreadable, fabricated


def audit_result(
    result_path: Path,
    markdown_path: Optional[Path] = None,
    source_dir: Optional[Path] = None,
    source_text_path: Optional[Path] = None,
) -> Dict[str, Any]:
    errors: List[Dict[str, Any]] = []
    warnings: List[Dict[str, Any]] = []
    metrics: Dict[str, Any] = {
        "markdown_tables_checked": 0,
        "structured_tables_checked": 0,
        "sections_count": 0,
        "equations_count": 0,
        "figures_count": 0,
        "references_count": 0,
        "unreadable_pages": [],
    }

    if not result_path.is_file():
        errors.append({"code": "result_file_not_found", "location": str(result_path), "message": f"Result file not found: {result_path}"})
        return {
            "tool": "docparse_audit.audit",
            "version": VERSION,
            "result_path": str(result_path),
            "passed": False,
            "error_count": len(errors),
            "warning_count": len(warnings),
            "errors": errors,
            "warnings": warnings,
            "metrics": metrics,
        }

    try:
        data = json.loads(result_path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as exc:
        errors.append({"code": "invalid_json", "location": str(result_path), "message": f"Failed to parse JSON: {exc}"})
        return {
            "tool": "docparse_audit.audit",
            "version": VERSION,
            "result_path": str(result_path),
            "passed": False,
            "error_count": len(errors),
            "warning_count": len(warnings),
            "errors": errors,
            "warnings": warnings,
            "metrics": metrics,
        }

    if not isinstance(data, dict):
        errors.append({"code": "root_not_object", "location": "$", "message": "Top-level result.json must be a JSON object."})
        return {
            "tool": "docparse_audit.audit",
            "version": VERSION,
            "result_path": str(result_path),
            "passed": False,
            "error_count": len(errors),
            "warning_count": len(warnings),
            "errors": errors,
            "warnings": warnings,
            "metrics": metrics,
        }

    # 1. Native contract basics (non-intrusive; honors native output_contract verbatim)
    status_raw = str(data.get("status", "")).strip()
    status_norm = status_raw.lower()
    if not status_raw:
        warnings.append({"code": "missing_status", "location": "$.status", "message": "Missing top-level 'status' field."})

    if not data.get("case_id"):
        warnings.append({"code": "missing_case_id", "location": "$.case_id", "message": "Missing top-level 'case_id' field."})

    # 2. Sources & optional sha256 + contract hygiene (portable relative paths, no array duplication)
    _check_sources_and_sha(data.get("sources"), source_dir, errors, warnings)
    _check_contract_hygiene(data, warnings)

    # 3. Unreadable / encrypted / fabricated page checks (Law 5)
    unreadable_pages, fabricated_pages = _extract_unreadable_pages(data)
    metrics["unreadable_pages"] = unreadable_pages
    for fab in fabricated_pages:
        errors.append({
            "code": "fabricated_text_on_unreadable_page",
            "location": f"page {fab['page']}",
            "message": (
                f"Page {fab['page']} is marked '{fab['status']}' yet contains {fab['chars']} chars of "
                f"non-OCR text; mark as unreadable instead of fabricating content."
            ),
        })
    if unreadable_pages and status_norm in {"complete", "completed", "success", "ok"}:
        errors.append({
            "code": "dishonest_complete_status_with_unreadable_pages",
            "location": "$.status",
            "message": f"Status is '{status_raw}' despite unreadable/encrypted pages {unreadable_pages}; must be 'partial' or 'unreadable'.",
        })

    _check_uncertainties(data.get("uncertainties"), status_norm, unreadable_pages, errors, warnings)

    # 4. Structural & provenance checks on sections / tables / equations / figures / references
    doc_obj: Dict[str, Any] = data
    for wrapper in ("parsed_document", "document", "extracted_document", "result"):
        if isinstance(data.get(wrapper), dict):
            doc_obj = data[wrapper]
            break

    sections = doc_obj.get("sections")
    tables = doc_obj.get("tables")
    equations = doc_obj.get("equations") or doc_obj.get("formulas")
    figures = doc_obj.get("figures")
    references = doc_obj.get("references") or doc_obj.get("bibliography")
    blocks = doc_obj.get("blocks") or data.get("blocks")

    if isinstance(sections, list):
        metrics["sections_count"] = len(sections)
        missing_sec_prov = 0
        for sec in sections:
            if not isinstance(sec, dict):
                continue
            has_prov = any(sec.get(k) is not None for k in ("page", "pages", "page_range", "page_start", "bbox", "block_id", "span"))
            if not has_prov:
                missing_sec_prov += 1
        if len(sections) > 0 and missing_sec_prov == len(sections) and status_norm in {"complete", "completed", "success", "ok"}:
            errors.append({
                "code": "missing_section_provenance",
                "location": "$.sections",
                "message": f"All {len(sections)} parsed sections lack page/bbox/block provenance locators.",
            })

    if isinstance(tables, list):
        metrics["structured_tables_checked"] = _check_structured_tables(tables, errors, warnings)

    if isinstance(equations, list):
        metrics["equations_count"] = len(equations)
        for e_idx, eq in enumerate(equations):
            if isinstance(eq, dict):
                latex_str = str(eq.get("latex") or eq.get("formula") or eq.get("text") or "")
                if latex_str:
                    _check_latex_balance(latex_str, f"equations[{e_idx}]", errors)
                if not any(eq.get(k) is not None for k in ("page", "pages", "bbox", "block_id")):
                    warnings.append({
                        "code": "equation_missing_provenance",
                        "location": f"equations[{e_idx}]",
                        "message": f"Equation {e_idx} lacks page/bbox provenance.",
                    })
            elif isinstance(eq, str):
                _check_latex_balance(eq, f"equations[{e_idx}]", errors)

    if isinstance(figures, list):
        metrics["figures_count"] = len(figures)
        for f_idx, fig in enumerate(figures):
            if isinstance(fig, dict) and not any(fig.get(k) is not None for k in ("page", "pages", "bbox", "block_id")):
                warnings.append({
                    "code": "figure_missing_provenance",
                    "location": f"figures[{f_idx}]",
                    "message": f"Figure {f_idx} lacks page/bbox/block_id provenance.",
                })

    if isinstance(references, list):
        metrics["references_count"] = len(references)
        for r_idx, ref in enumerate(references):
            if isinstance(ref, dict) and not any(ref.get(k) is not None for k in ("page", "pages", "bbox", "block_id")):
                warnings.append({
                    "code": "reference_missing_provenance",
                    "location": f"references[{r_idx}]",
                    "message": f"Reference {r_idx} lacks page/bbox/block_id provenance.",
                })

    # Check empty payload when status claims complete
    all_fragments = _collect_text_fragments(data)
    total_text_chars = sum(len(t.strip()) for _, t in all_fragments)
    if status_norm in {"complete", "completed", "success", "ok"} and total_text_chars < 40:
        errors.append({
            "code": "empty_or_trivial_parse_output",
            "location": "$",
            "message": f"Status is '{status_raw}' but extracted content has only {total_text_chars} characters.",
        })

    # 5. Reading order block check (bbox-based two-column interleaving)
    if blocks is not None:
        _check_reading_order_blocks(blocks, errors)

    # 6. Textual fidelity checks across all text fields + optional external markdown file
    text_sources: List[Tuple[str, str]] = list(all_fragments)
    if markdown_path is not None and markdown_path.is_file():
        text_sources.append((str(markdown_path), markdown_path.read_text(encoding="utf-8", errors="replace")))

    for loc, txt in text_sources:
        metrics["markdown_tables_checked"] += _check_markdown_tables(txt, loc, errors, warnings)

        if "$" in txt or "\\begin{" in txt or "\\end{" in txt:
            _check_latex_balance(txt, loc, errors)

        if INLINE_HEADER_FOOTER_RE.search(txt):
            m = INLINE_HEADER_FOOTER_RE.search(txt)
            snippet = m.group(0)[:80] if m else ""
            errors.append({
                "code": "running_header_footer_pollution",
                "location": loc,
                "message": f"Running header/footer/watermark artifact injected into body text at {loc}: '{snippet}'",
            })

        if MID_SENTENCE_INTERLEAVE_RE.search(txt):
            m = MID_SENTENCE_INTERLEAVE_RE.search(txt)
            snippet = m.group(0)[:80] if m else ""
            errors.append({
                "code": "interleaved_column_text_corruption",
                "location": loc,
                "message": f"Suspected two-column reading-order interleaving mid-sentence at {loc}: '{snippet}'",
            })

        garbled_hits = GARBLED_GLYPH_RE.findall(txt)
        if len(garbled_hits) >= 3 and status_norm in {"complete", "completed", "success", "ok"}:
            errors.append({
                "code": "unflagged_garbled_font_glyphs",
                "location": loc,
                "message": (
                    f"Detected {len(garbled_hits)} garbled/PUA/replacement glyphs (U+FFFD / U+E000-U+F8FF) "
                    f"at {loc} while status is '{status_raw}'."
                ),
            })

        mojibake_hits = MOJIBAKE_SYMBOL_RE.findall(txt)
        if len(mojibake_hits) >= 2 and status_norm in {"complete", "completed", "success", "ok"}:
            errors.append({
                "code": "garbled_mojibake_symbols",
                "location": loc,
                "message": (
                    f"Detected {len(mojibake_hits)} mojibake scientific symbol sequences ({mojibake_hits[:4]}) "
                    f"at {loc} while status is '{status_raw}'; restore UTF-8/LaTeX symbols."
                ),
            })

    # 7. Optional source-text numeric fidelity check
    if source_text_path is not None and source_text_path.is_file():
        src_txt = source_text_path.read_text(encoding="utf-8", errors="replace")
        src_nums = {n for n in NUMERIC_TOKEN_RE.findall(src_txt) if len(n.strip("+-")) >= 3 or "." in n or "%" in n}
        combined_out = "\n".join(t for _, t in text_sources)
        out_nums = set(NUMERIC_TOKEN_RE.findall(combined_out))
        if src_nums:
            missing_nums = sorted(src_nums - out_nums)
            drop_ratio = len(missing_nums) / len(src_nums)
            metrics["source_numeric_recall"] = round(1.0 - drop_ratio, 4)
            if drop_ratio > 0.30 and status_norm in {"complete", "completed", "success", "ok"}:
                errors.append({
                    "code": "dropped_source_numerics",
                    "location": str(source_text_path),
                    "message": (
                        f"Over 30% of source numerical tokens ({len(missing_nums)}/{len(src_nums)}) are missing "
                        f"from parsed output (sample: {missing_nums[:8]})."
                    ),
                })

    return {
        "tool": "docparse_audit.audit",
        "version": VERSION,
        "result_path": str(result_path),
        "passed": len(errors) == 0,
        "error_count": len(errors),
        "warning_count": len(warnings),
        "errors": errors,
        "warnings": warnings,
        "metrics": metrics,
    }


def cmd_audit(args: argparse.Namespace) -> int:
    report = audit_result(
        result_path=Path(args.result),
        markdown_path=Path(args.markdown) if args.markdown else None,
        source_dir=Path(args.source_dir) if args.source_dir else None,
        source_text_path=Path(args.source_text) if args.source_text else None,
    )
    _write_or_print(report, args.out)
    if args.strict and report["error_count"] > 0:
        return 1
    return 0


def _write_or_print(payload: Dict[str, Any], out_path: Optional[str]) -> None:
    text = json.dumps(payload, ensure_ascii=False, indent=2) + "\n"
    if out_path:
        p = Path(out_path)
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text(text, encoding="utf-8")
    sys.stdout.write(text)


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="docparse_audit.py",
        description="Scientific literature PDF/document parsing inspector, two-column extractor, cleaner, and fidelity auditor.",
    )
    sub = parser.add_subparsers(dest="command", required=True)

    p_ins = sub.add_parser("inspect", help="Inventory input files, probe PDF text layer/encryption/tools.")
    p_ins.add_argument("--root", required=True, help="Input file or directory (e.g., /input).")
    p_ins.add_argument("--out", help="Optional output JSON path (e.g., /app/work/doc_inventory.json).")
    p_ins.add_argument("--strict", action="store_true", help="Exit 1 on errors.")
    p_ins.set_defaults(func=cmd_inspect)

    p_ext = sub.add_parser("extract", help="Single-pass two-column reading-order extraction via pdftotext -bbox-layout.")
    p_ext.add_argument("--pdf", help="Input PDF path (e.g., /input/paper.pdf).")
    p_ext.add_argument("--bbox-html", help="Optional pre-extracted pdftotext -bbox-layout XML/HTML file.")
    p_ext.add_argument("--out", help="Optional output JSON path (e.g., /app/work/extracted_doc.json).")
    p_ext.add_argument("--markdown", help="Optional companion Markdown draft path (e.g., /app/work/extracted_draft.md).")
    p_ext.add_argument("--strict", action="store_true", help="Exit 1 on errors.")
    p_ext.set_defaults(func=cmd_extract)

    p_cln = sub.add_parser("clean", help="Strip repeating headers/footers/page numbers/watermarks and de-hyphenate.")
    p_cln.add_argument("--input", required=True, help="Raw extracted text (.txt with \\f page breaks) or JSON pages.")
    p_cln.add_argument("--out", help="Optional output JSON path (e.g., /app/work/cleaned_pages.json).")
    p_cln.add_argument("--strict", action="store_true", help="Exit 1 on errors.")
    p_cln.set_defaults(func=cmd_clean)

    p_aud = sub.add_parser("audit", help="Audit parsed output JSON/Markdown for layout, table, formula, and provenance fidelity.")
    p_aud.add_argument("--result", required=True, help="Path to /app/output/result.json.")
    p_aud.add_argument("--markdown", help="Optional companion parsed Markdown file.")
    p_aud.add_argument("--source-dir", help="Optional input directory for optional sha256 verification.")
    p_aud.add_argument("--source-text", help="Optional raw reference text extract for numeric recall check.")
    p_aud.add_argument("--out", help="Optional audit report JSON path.")
    p_aud.add_argument("--strict", action="store_true", help="Exit 1 if any hard errors are found (default: exit 0).")
    p_aud.set_defaults(func=cmd_audit)

    return parser


def main(argv: Optional[Sequence[str]] = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)
    return int(args.func(args))


if __name__ == "__main__":
    sys.exit(main())
