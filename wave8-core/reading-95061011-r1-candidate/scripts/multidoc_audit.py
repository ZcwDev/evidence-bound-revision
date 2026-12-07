#!/usr/bin/env python3
"""Deterministic Multi-Document Comparison & Synthesis Audit CLI.

Pure Python 3.9+ stdlib. Supports:
  - `inventory`: scan corpus directory / comparison-workorder.json with SHA-256 & readability.
  - `audit`: contract-friendly, non-blocking-by-default (`exit 0`, `--strict` exits `1`)
    verification of document coverage, comparison matrix uniformity, anti-zero-fill,
    cross-document quote/number attribution integrity, apples-to-apples comparability &
    anti-pooling, unsurfaced contradictions, optional SHA-256 digests, and honest status.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import os
import re
import sys
import zipfile
from collections import defaultdict
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Dict, Iterable, List, Optional, Set, Tuple
import xml.etree.ElementTree as ET

TEXT_EXTS = {".txt", ".md", ".markdown", ".json", ".jsonl", ".csv", ".tsv", ".yaml", ".yml", ".rst"}
DOC_EXTS = TEXT_EXTS | {".pdf", ".docx"}
META_FILENAMES = {
    "case.json",
    "task.md",
    "comparison-workorder.json",
    "workorder.json",
    "inventory.json",
    "result.json",
    "output_contract.json",
}
META_DOC_KEYS = {Path(name).stem.lower() for name in META_FILENAMES}
KNOWN_STRIP_EXTS = DOC_EXTS | {".html", ".htm", ".xml", ".rtf", ".tex", ".bib", ".png", ".jpg", ".jpeg", ".svg"}

COMPARABILITY_AXES = (
    "task",
    "metric",
    "units",
    "unit",
    "material",
    "pollutant",
    "dye",
    "dataset",
    "dataset_version",
    "population",
    "denominator",
    "sample_denominator",
    "budget",
    "split",
)

NOT_REPORTED_TOKENS = {
    "not_reported",
    "not reported",
    "unreported",
    "missing",
    "unknown",
    "not stated",
    "not_stated",
    "absent",
    "n/a",
    "na",
    "none reported",
    "not specified",
    "not_specified",
    "nr",
}

PLACEHOLDER_PATTERNS = (
    re.compile(r"\bTBD\b", re.IGNORECASE),
    re.compile(r"\bTODO\b", re.IGNORECASE),
    re.compile(r"\bFIXME\b", re.IGNORECASE),
    re.compile(r"\bPLACEHOLDER\b", re.IGNORECASE),
    re.compile(r"\?\?\?"),
)

POSITIVE_DIRS = {"positive", "increase", "increased", "higher", "superior", "improved", "gain", "up", "+"}
NEGATIVE_DIRS = {"negative", "decrease", "decreased", "lower", "inferior", "degraded", "worse", "loss", "down", "-"}

COMPLETE_STATUSES = {"complete", "completed", "success", "succeeded", "ok"}
POOLED_VALUE_KEYS = {
    "pooled_value",
    "pooled_mean",
    "pooled_average",
    "combined_mean",
    "combined_average",
    "overall_mean",
    "overall_average",
    "meta_mean",
    "pooled_estimate",
}
POOLING_METHOD_TOKENS = ("pool", "pooled", "average", "averaged", "mean", "aggregate", "combined_mean")

LOCATOR_KEYS = (
    "paragraph_id",
    "paragraph",
    "para_id",
    "para",
    "page",
    "pages",
    "page_number",
    "page_range",
    "section",
    "sec",
    "table",
    "table_id",
    "tab",
    "figure",
    "figure_id",
    "fig",
    "locator",
    "location",
    "source_locator",
    "quote_locator",
    "lines",
    "line_range",
    "span",
)


def sha256_file(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as fh:
        for chunk in iter(lambda: fh.read(65536), b""):
            h.update(chunk)
    return h.hexdigest()


def normalize_ws(text: str) -> str:
    return re.sub(r"\s+", " ", text).strip().lower()


def extract_text_from_file(path: Path) -> Tuple[bool, str, Optional[str]]:
    """Return (readable, text, error_reason) using pure stdlib."""
    if not path.exists():
        return False, "", f"file_not_found: {path}"
    if path.is_dir():
        return False, "", f"is_directory: {path}"
    ext = path.suffix.lower()
    try:
        if path.stat().st_size == 0:
            return False, "", "empty_file"
        if ext in TEXT_EXTS:
            raw = path.read_text(encoding="utf-8", errors="replace")
            return True, raw, None
        if ext == ".docx":
            with zipfile.ZipFile(path, "r") as zf:
                if "word/document.xml" not in zf.namelist():
                    return False, "", "invalid_docx_missing_document_xml"
                xml_bytes = zf.read("word/document.xml")
            root = ET.fromstring(xml_bytes)
            paras: List[str] = []
            for elem in root.iter():
                if elem.tag.endswith("}p"):
                    texts = [t.text for t in elem.iter() if t.tag.endswith("}t") and t.text]
                    if texts:
                        paras.append("".join(texts))
            return True, "\n\n".join(paras), None
        if ext == ".pdf":
            head = path.read_bytes()[:8]
            if not head.startswith(b"%PDF"):
                return False, "", "corrupted_pdf_header"
            # Pure stdlib best-effort ASCII/UTF-8 text scan for lightweight PDFs;
            # binary compressed streams remain marked readable=True with empty extracted text.
            raw_bytes = path.read_bytes()
            text_chunks = re.findall(rb"[ -~\n\r\t]{12,}", raw_bytes)
            decoded = "\n".join(c.decode("latin-1", errors="ignore") for c in text_chunks)
            return True, decoded, None
        return False, "", f"unsupported_extension: {ext}"
    except Exception as exc:
        return False, "", f"read_error: {exc}"


def doc_id_from_path(path: Path, root: Optional[Path] = None) -> str:
    return path.stem


def canonical_doc_key(raw: str) -> str:
    s = raw.strip()
    if "/" in s or "\\" in s:
        s = Path(s).name
    p = Path(s)
    if p.suffix.lower() in KNOWN_STRIP_EXTS:
        return p.stem.lower()
    return s.lower()


def load_json_safe(path: Path) -> Tuple[Optional[Any], Optional[str]]:
    try:
        return json.loads(path.read_text(encoding="utf-8")), None
    except Exception as exc:
        return None, str(exc)


def discover_workorder(root: Optional[Path], explicit_workorder: Optional[Path]) -> Tuple[Optional[Path], Optional[Dict[str, Any]]]:
    candidates: List[Path] = []
    if explicit_workorder is not None:
        candidates.append(explicit_workorder)
    if root is not None and root.exists():
        candidates.append(root / "comparison-workorder.json")
        candidates.append(root / "workorder.json")
    for cand in candidates:
        if cand.exists() and cand.is_file():
            data, err = load_json_safe(cand)
            if err is None and isinstance(data, dict):
                return cand, data
    return None, None


def extract_workorder_doc_ids(workorder: Optional[Dict[str, Any]]) -> List[str]:
    if not workorder:
        return []
    ids: List[str] = []
    for key in ("documents", "corpus", "corpus_documents", "papers", "files", "sources"):
        items = workorder.get(key)
        if not isinstance(items, list):
            continue
        for item in items:
            if isinstance(item, str) and item.strip():
                ids.append(item.strip())
            elif isinstance(item, dict):
                did = (
                    item.get("source_document_id")
                    or item.get("doc_id")
                    or item.get("document_id")
                    or item.get("id")
                    or item.get("path")
                    or item.get("filename")
                )
                if isinstance(did, str) and did.strip():
                    ids.append(did.strip())
    return ids


def cmd_inventory(args: argparse.Namespace) -> int:
    root = Path(args.root)
    if not root.exists():
        payload = {
            "ok": False,
            "error": f"root_not_found: {root}",
            "root": str(root),
            "documents": [],
        }
        print(json.dumps(payload, indent=2, ensure_ascii=False))
        return 1

    wo_path, wo_data = discover_workorder(root, Path(args.workorder) if args.workorder else None)
    docs: List[Dict[str, Any]] = []
    meta_files: List[str] = []

    files = sorted(p for p in root.rglob("*") if p.is_file() and not any(part.startswith(".") for part in p.relative_to(root).parts))
    for fp in files:
        rel = fp.relative_to(root).as_posix()
        if fp.name in META_FILENAMES:
            meta_files.append(rel)
            continue
        if fp.suffix.lower() not in DOC_EXTS:
            continue
        readable, text, err = extract_text_from_file(fp)
        paragraphs = [p for p in re.split(r"\n\s*\n", text.strip()) if p.strip()] if text.strip() else []
        docs.append(
            {
                "source_document_id": doc_id_from_path(fp, root),
                "filename": fp.name,
                "relative_path": rel,
                "absolute_path": str(fp.resolve()),
                "extension": fp.suffix.lower(),
                "size_bytes": fp.stat().st_size,
                "sha256": sha256_file(fp),
                "readable": readable,
                "read_error": err,
                "text_chars": len(text),
                "paragraph_count": len(paragraphs),
            }
        )

    payload = {
        "ok": True,
        "timestamp_utc": datetime.now(timezone.utc).isoformat(),
        "root": str(root),
        "workorder_path": str(wo_path) if wo_path else None,
        "workorder_doc_ids": extract_workorder_doc_ids(wo_data),
        "metadata_files": meta_files,
        "document_count": len(docs),
        "unreadable_count": sum(1 for d in docs if not d["readable"]),
        "documents": docs,
    }
    text_out = json.dumps(payload, indent=2, ensure_ascii=False)
    if args.out:
        out_path = Path(args.out)
        out_path.parent.mkdir(parents=True, exist_ok=True)
        out_path.write_text(text_out + "\n", encoding="utf-8")
    print(text_out)
    return 0


def _first_list(data: Dict[str, Any], keys: Tuple[str, ...]) -> List[Any]:
    for k in keys:
        v = data.get(k)
        if isinstance(v, list):
            return v
    return []


def _all_lists(data: Dict[str, Any], keys: Tuple[str, ...]) -> List[Any]:
    out: List[Any] = []
    for k in keys:
        v = data.get(k)
        if isinstance(v, list):
            out.extend(v)
    return out


def _extract_doc_id(obj: Dict[str, Any]) -> Optional[str]:
    for k in ("source_document_id", "doc_id", "document_id", "paper_id", "source_id", "id"):
        v = obj.get(k)
        if isinstance(v, str) and v.strip():
            return v.strip()
    return None


def _has_locator(obj: Dict[str, Any]) -> bool:
    for k in LOCATOR_KEYS:
        v = obj.get(k)
        if isinstance(v, str) and v.strip():
            return True
        if isinstance(v, (int, float)) and not isinstance(v, bool):
            return True
        if isinstance(v, list) and len(v) > 0:
            return True
    ev = obj.get("evidence")
    if isinstance(ev, dict):
        return _has_locator(ev)
    if isinstance(ev, list):
        return any(isinstance(x, dict) and _has_locator(x) for x in ev)
    return False


def _is_not_reported_text(val: Any) -> bool:
    if val is None:
        return True
    if isinstance(val, str):
        return normalize_ws(val) in NOT_REPORTED_TOKENS
    return False


def _resolve_source_path(raw_path: str, corpus_dir: Optional[Path], result_path: Path) -> Optional[Path]:
    p = Path(raw_path)
    if p.exists() and p.is_file():
        return p
    if corpus_dir is not None:
        cand = corpus_dir / p.name
        if cand.exists() and cand.is_file():
            return cand
        # Also try stripping leading /input/ or /app/
        for prefix in ("/input/", "/app/", "input/"):
            if raw_path.startswith(prefix):
                sub = corpus_dir / raw_path[len(prefix):]
                if sub.exists() and sub.is_file():
                    return sub
    rel_cand = result_path.parent / raw_path
    if rel_cand.exists() and rel_cand.is_file():
        return rel_cand
    return None


def _load_corpus_texts(corpus_dir: Optional[Path]) -> Tuple[Dict[str, str], Dict[str, Path], List[str]]:
    """Return (canonical_id -> text, canonical_id -> path, unreadable_ids)."""
    texts: Dict[str, str] = {}
    paths: Dict[str, Path] = {}
    unreadable: List[str] = []
    if corpus_dir is None or not corpus_dir.exists():
        return texts, paths, unreadable
    for fp in sorted(corpus_dir.rglob("*")):
        if not fp.is_file():
            continue
        if any(part.startswith(".") for part in fp.relative_to(corpus_dir).parts):
            continue
        if fp.name in META_FILENAMES or fp.suffix.lower() not in DOC_EXTS:
            continue
        ck = canonical_doc_key(fp.stem)
        readable, text, _ = extract_text_from_file(fp)
        paths[ck] = fp
        if readable:
            texts[ck] = text
        else:
            unreadable.append(fp.stem)
    return texts, paths, unreadable


def _extract_distinctive_numbers(val: Any) -> List[str]:
    """Return distinctive numeric tokens suitable for cross-document misattribution checks."""
    if isinstance(val, bool) or val is None:
        return []
    s = str(val)
    tokens = re.findall(r"(?<![A-Za-z0-9_.-])\d+\.\d+(?![A-Za-z0-9_.-])|(?<![A-Za-z0-9_.-])\d{3,}(?![A-Za-z0-9_.-])", s)
    out: List[str] = []
    for t in tokens:
        # Skip common calendar years 1900-2099
        if re.fullmatch(r"(19|20)\d{2}", t):
            continue
        # Skip trivial 0.0 / 0.00 / 100
        if t in {"0.0", "0.00", "1.0", "100", "100.0"}:
            continue
        out.append(t)
    return out


def _normalize_axis_value(val: Any) -> Optional[str]:
    if val is None:
        return None
    if isinstance(val, dict):
        val = val.get("value", val.get("raw_value"))
    if val is None:
        return None
    s = normalize_ws(str(val))
    if not s or s in NOT_REPORTED_TOKENS:
        return None
    return s


PRIMARY_METRIC_CELL_KEYS = ("value", "primary_value", "primary_metric", "metric_value", "result", "outcome", "score", "metric")


def _row_axis_value(row: Dict[str, Any], axis: str) -> Optional[str]:
    if axis in row:
        val = _normalize_axis_value(row[axis])
        if val is not None:
            return val
    fields = row.get("fields") or row.get("cells") or row.get("dimensions")
    if isinstance(fields, dict):
        if axis in fields:
            val = _normalize_axis_value(fields[axis])
            if val is not None:
                return val
        # Inspect primary metric cell(s) first so secondary metrics (e.g. rate_constant_k)
        # do not pollute the primary metric's unit/denominator comparison.
        for pkey in PRIMARY_METRIC_CELL_KEYS:
            cell = fields.get(pkey)
            if isinstance(cell, dict) and axis in cell:
                nv = _normalize_axis_value(cell[axis])
                if nv is not None:
                    return nv
        nested_vals: Set[str] = set()
        for cell in fields.values():
            if isinstance(cell, dict) and axis in cell:
                nv = _normalize_axis_value(cell[axis])
                if nv is not None:
                    nested_vals.add(nv)
        if len(nested_vals) == 1:
            return next(iter(nested_vals))
    return None


def _row_direction(row: Dict[str, Any]) -> Optional[str]:
    for key in ("effect_direction", "conclusion_direction", "direction", "finding_direction"):
        raw = _row_axis_value(row, key)
        if raw:
            if raw in POSITIVE_DIRS:
                return "positive"
            if raw in NEGATIVE_DIRS:
                return "negative"
    return None


def _scan_placeholders(obj: Any, path: str, errors: List[Dict[str, Any]]) -> None:
    if isinstance(obj, str):
        for pat in PLACEHOLDER_PATTERNS:
            if pat.search(obj):
                errors.append(
                    {
                        "code": "PLACEHOLDER_VALUE",
                        "path": path,
                        "message": f"Unfinished placeholder detected: {obj[:80]!r}",
                    }
                )
                return
    elif isinstance(obj, dict):
        for k, v in obj.items():
            _scan_placeholders(v, f"{path}.{k}" if path else str(k), errors)
    elif isinstance(obj, list):
        for idx, v in enumerate(obj):
            _scan_placeholders(v, f"{path}[{idx}]", errors)


def audit_result(
    result: Dict[str, Any],
    result_path: Path,
    corpus_dir: Optional[Path] = None,
    workorder_path: Optional[Path] = None,
) -> Dict[str, Any]:
    errors: List[Dict[str, Any]] = []
    warnings: List[Dict[str, Any]] = []

    wo_file, wo_data = discover_workorder(corpus_dir, workorder_path)
    corpus_texts, corpus_paths, unreadable_on_disk = _load_corpus_texts(corpus_dir)

    # 1. Placeholders scan
    _scan_placeholders(result, "", errors)

    # 2. Parse sources (accepts plain strings OR objects; optional sha256)
    raw_sources = result.get("sources")
    source_doc_keys: Set[str] = set()
    declared_unreadable_sources: Set[str] = set()
    if isinstance(raw_sources, list):
        for idx, item in enumerate(raw_sources):
            if isinstance(item, str) and item.strip():
                source_doc_keys.add(canonical_doc_key(item))
            elif isinstance(item, dict):
                did = _extract_doc_id(item) or item.get("path") or item.get("filename")
                if isinstance(did, str) and did.strip():
                    source_doc_keys.add(canonical_doc_key(did))
                if item.get("readable") is False or str(item.get("status", "")).lower() in {"unreadable", "missing", "failed"}:
                    if isinstance(did, str):
                        declared_unreadable_sources.add(canonical_doc_key(did))
                declared_sha = item.get("sha256")
                raw_p = item.get("path") or item.get("absolute_path") or item.get("relative_path") or item.get("file") or item.get("filename")
                if isinstance(declared_sha, str) and declared_sha.strip() and isinstance(raw_p, str):
                    resolved = _resolve_source_path(raw_p, corpus_dir, result_path)
                    if resolved is not None:
                        actual_sha = sha256_file(resolved)
                        if actual_sha.lower() != declared_sha.strip().lower():
                            errors.append(
                                {
                                    "code": "SHA256_MISMATCH",
                                    "path": f"sources[{idx}].sha256",
                                    "message": f"SHA-256 mismatch for {raw_p}: declared {declared_sha}, actual {actual_sha}",
                                }
                            )
    elif raw_sources is None:
        warnings.append({"code": "MISSING_SOURCES", "path": "sources", "message": "Top-level sources[] not present."})

    # 3. Expected corpus documents
    expected_docs: Dict[str, str] = {}
    for did in extract_workorder_doc_ids(wo_data):
        expected_docs[canonical_doc_key(did)] = did
    for ck, fp in corpus_paths.items():
        expected_docs.setdefault(ck, fp.stem)
    for ck in source_doc_keys:
        if ck not in META_DOC_KEYS:
            expected_docs.setdefault(ck, ck)

    # 4. Extract comparison matrix rows and triage records
    matrix_rows = _first_list(
        result,
        ("comparison_matrix", "matrix", "document_matrix", "papers", "documents", "extracted_records", "records"),
    )
    triage_rows = _all_lists(
        result,
        ("document_triage", "corpus_inventory", "excluded_documents", "unreadable_documents", "duplicate_versions"),
    )

    covered_doc_keys: Set[str] = set()
    included_matrix_rows: List[Tuple[int, str, Dict[str, Any]]] = []
    triage_unreadable: Set[str] = set(declared_unreadable_sources)

    for item in triage_rows:
        if isinstance(item, str) and item.strip():
            covered_doc_keys.add(canonical_doc_key(item))
        elif isinstance(item, dict):
            did = _extract_doc_id(item) or item.get("path") or item.get("filename")
            if isinstance(did, str) and did.strip():
                ck = canonical_doc_key(did)
                covered_doc_keys.add(ck)
                st = str(item.get("status") or item.get("triage") or item.get("disposition") or "").lower()
                if st in {"unreadable", "missing", "parse_failed", "corrupted"} or item.get("readable") is False:
                    triage_unreadable.add(ck)

    for idx, row in enumerate(matrix_rows):
        if not isinstance(row, dict):
            errors.append(
                {
                    "code": "INVALID_MATRIX_ROW",
                    "path": f"comparison_matrix[{idx}]",
                    "message": "Comparison matrix row must be a JSON object.",
                }
            )
            continue
        did = _extract_doc_id(row)
        if not did:
            errors.append(
                {
                    "code": "MISSING_DOC_ID",
                    "path": f"comparison_matrix[{idx}]",
                    "message": "Matrix row missing source_document_id / doc_id.",
                }
            )
            continue
        ck = canonical_doc_key(did)
        covered_doc_keys.add(ck)
        row_status = str(row.get("status") or row.get("triage") or "included").lower()
        if row_status in {"unreadable", "missing", "parse_failed"}:
            triage_unreadable.add(ck)
        elif row_status not in {"out_of_scope", "irrelevant", "excluded", "duplicate_version"}:
            included_matrix_rows.append((idx, ck, row))

        # Check doc_id validity against known corpus/sources when corpus or sources are given
        if expected_docs and ck not in expected_docs:
            errors.append(
                {
                    "code": "INVALID_DOC_ID",
                    "path": f"comparison_matrix[{idx}]",
                    "message": f"Document '{did}' is not in corpus/workorder/sources.",
                }
            )

    # Check silently dropped documents
    for ck, orig_name in sorted(expected_docs.items()):
        if ck not in covered_doc_keys:
            errors.append(
                {
                    "code": "DOC_COVERAGE_MISSING",
                    "path": "comparison_matrix",
                    "message": f"Expected corpus document '{orig_name}' is silently dropped (not in matrix or triage).",
                }
            )

    # Single-paper summary check
    readable_expected = [ck for ck in expected_docs if ck not in triage_unreadable and ck not in {canonical_doc_key(x) for x in unreadable_on_disk}]
    if len(readable_expected) >= 2 and len(included_matrix_rows) < 2:
        # Allow only if remaining docs were explicitly triaged as out_of_scope/duplicate_version/unreadable
        triaged_non_included = covered_doc_keys - {ck for _, ck, _ in included_matrix_rows}
        if len(included_matrix_rows) + len(triaged_non_included) < 2 or (len(included_matrix_rows) <= 1 and len(triaged_non_included) == 0):
            errors.append(
                {
                    "code": "SINGLE_PAPER_SUMMARY",
                    "path": "comparison_matrix",
                    "message": f"Only {len(included_matrix_rows)} document(s) compared across {len(readable_expected)} readable corpus documents; a single-paper summary does not satisfy multi-document comparison.",
                }
            )

    # 5. Matrix uniformity, anti-zero-fill, locator grounding & cross-doc misattribution
    dim_key_sets: List[Set[str]] = []
    not_reported_cells = 0
    total_cells = 0
    row_by_ck: Dict[str, Dict[str, Any]] = {}

    for idx, ck, row in included_matrix_rows:
        row_by_ck[ck] = row
        cells_dict = row.get("fields") or row.get("cells") or row.get("dimensions")
        if isinstance(cells_dict, dict):
            dim_key_sets.append(set(cells_dict.keys()))
            cell_items: Iterable[Tuple[str, Any]] = cells_dict.items()
        else:
            reserved = {
                "source_document_id", "doc_id", "document_id", "paper_id", "source_id", "id",
                "status", "triage", "title", "path", "paragraph_id", "page", "section",
                "locator", "location", "quote", "notes", "evidence",
            }
            dim_keys = {k for k in row.keys() if k not in reserved}
            dim_key_sets.append(dim_keys)
            cell_items = [(k, row[k]) for k in sorted(dim_keys)]

        row_has_locator = _has_locator(row)

        for field_name, cell in cell_items:
            total_cells += 1
            if isinstance(cell, dict):
                val = cell.get("value", cell.get("raw_value"))
                note = " ".join(
                    str(cell.get(k, ""))
                    for k in ("note", "notes", "reason", "missing_reason", "status", "source_status", "imputation", "quote", "comment")
                    if cell.get(k) is not None
                )
                reported_flag = cell.get("reported")
                # Silent zero-fill check
                is_zero_val = (
                    (isinstance(val, (int, float)) and not isinstance(val, bool) and val == 0)
                    or (isinstance(val, str) and normalize_ws(val) in {"0", "0.0", "0%", "0.0%"})
                )
                if is_zero_val and (
                    reported_flag is False
                    or any(tok in normalize_ws(note) for tok in ("not reported", "not_reported", "missing", "unreported", "not stated", "absent"))
                ):
                    errors.append(
                        {
                            "code": "SILENT_ZERO_FILL",
                            "path": f"comparison_matrix[{idx}].{field_name}",
                            "message": f"Silent zero-filling detected on unreported field '{field_name}' for '{ck}'. Use 'not_reported' instead of 0.",
                        }
                    )
                if _is_not_reported_text(val) or reported_flag is False:
                    not_reported_cells += 1
                    continue

                # Locator grounding check
                if not (_has_locator(cell) or row_has_locator):
                    errors.append(
                        {
                            "code": "MISSING_LOCATOR",
                            "path": f"comparison_matrix[{idx}].{field_name}",
                            "message": f"Reported field '{field_name}' for '{ck}' is missing paragraph_id/page/section/table locator.",
                        }
                    )

                # Cross-doc quote / distinctive number misattribution check
                _check_cross_doc_attribution(
                    ck=ck,
                    quote=cell.get("quote"),
                    value=val,
                    path=f"comparison_matrix[{idx}].{field_name}",
                    corpus_texts=corpus_texts,
                    errors=errors,
                )
            else:
                if _is_not_reported_text(cell):
                    not_reported_cells += 1
                    continue
                if not row_has_locator:
                    errors.append(
                        {
                            "code": "MISSING_LOCATOR",
                            "path": f"comparison_matrix[{idx}].{field_name}",
                            "message": f"Matrix row '{ck}' has reported values but no paragraph_id/page/section locator.",
                        }
                    )
                _check_cross_doc_attribution(
                    ck=ck,
                    quote=None,
                    value=cell,
                    path=f"comparison_matrix[{idx}].{field_name}",
                    corpus_texts=corpus_texts,
                    errors=errors,
                )

        # Also check row-level quote if present
        if isinstance(row.get("quote"), str) and row.get("quote").strip():
            _check_cross_doc_attribution(
                ck=ck,
                quote=row.get("quote"),
                value=None,
                path=f"comparison_matrix[{idx}].quote",
                corpus_texts=corpus_texts,
                errors=errors,
            )

    # Check uniform comparison dimensions across included rows
    if len(dim_key_sets) >= 2:
        union_keys = set().union(*dim_key_sets)
        for (idx, ck, _), kset in zip(included_matrix_rows, dim_key_sets):
            missing_dims = sorted(union_keys - kset)
            if missing_dims:
                errors.append(
                    {
                        "code": "MATRIX_DIMENSION_DRIFT",
                        "path": f"comparison_matrix[{idx}]",
                        "message": f"Row '{ck}' is missing uniform comparison dimensions present in other rows: {missing_dims}",
                    }
                )

    # 6. Check evidence_cards / findings / claims attribution
    evidence_items = _first_list(result, ("evidence_cards", "claims"))
    for idx, card in enumerate(evidence_items):
        if not isinstance(card, dict):
            continue
        did = _extract_doc_id(card)
        if did:
            ck = canonical_doc_key(did)
            if expected_docs and ck not in expected_docs:
                errors.append(
                    {
                        "code": "INVALID_DOC_ID",
                        "path": f"evidence_cards[{idx}]",
                        "message": f"Evidence card references unknown document '{did}'.",
                    }
                )
            if not _has_locator(card):
                errors.append(
                    {
                        "code": "MISSING_LOCATOR",
                        "path": f"evidence_cards[{idx}]",
                        "message": f"Evidence card for '{did}' is missing paragraph_id/locator.",
                    }
                )
            _check_cross_doc_attribution(
                ck=ck,
                quote=card.get("quote"),
                value=card.get("value"),
                path=f"evidence_cards[{idx}]",
                corpus_texts=corpus_texts,
                errors=errors,
            )

    # 7. Comparability & Anti-Pooling Gate
    syntheses = _all_lists(
        result,
        ("syntheses", "quantitative_synthesis", "cross_document_synthesis", "synthesis", "findings"),
    )
    if isinstance(result.get("synthesis"), dict):
        syntheses = [result["synthesis"]] + list(syntheses)

    has_blocked_synthesis = False
    surfaced_conflict_docs: Set[str] = set()
    has_any_conflict_entry = False

    for idx, syn in enumerate(syntheses):
        if not isinstance(syn, dict):
            continue
        verdict = normalize_ws(str(syn.get("verdict") or syn.get("consistency") or syn.get("classification") or ""))
        if verdict in {"contradiction", "conflict", "conditional_divergence", "partially_consistent", "unattributable_conflict", "noncomparable"}:
            has_any_conflict_entry = True
        if verdict in {"unattributable_conflict", "noncomparable", "cannot_pool", "insufficient_evidence"}:
            has_blocked_synthesis = True

        # Gather participating doc IDs
        doc_list = syn.get("source_document_ids") or syn.get("doc_ids") or syn.get("documents") or syn.get("papers") or []
        part_cks = [canonical_doc_key(str(d)) for d in doc_list if isinstance(d, str) and d.strip()]
        if verdict in {"contradiction", "conflict", "conditional_divergence", "partially_consistent", "unattributable_conflict"}:
            surfaced_conflict_docs.update(part_cks)

        # Detect if this synthesis pools/averages numbers across multiple docs
        method_str = normalize_ws(str(syn.get("method") or syn.get("synthesis_type") or syn.get("aggregation") or ""))
        is_pooled = (
            any(k in syn and syn[k] is not None and not _is_not_reported_text(syn[k]) for k in POOLED_VALUE_KEYS)
            or syn.get("pooled") is True
            or any(tok in method_str for tok in POOLING_METHOD_TOKENS)
        )
        if is_pooled and len(part_cks) >= 2:
            unit_converted = bool(syn.get("unit_conversion_applied") or syn.get("unit_conversion_formula"))
            mismatched_axes: Dict[str, List[str]] = {}
            for axis in COMPARABILITY_AXES:
                vals = sorted(
                    {
                        v
                        for ck in part_cks
                        if ck in row_by_ck
                        for v in [_row_axis_value(row_by_ck[ck], axis)]
                        if v is not None
                    }
                )
                if len(vals) >= 2:
                    if axis in {"units", "unit"} and unit_converted:
                        continue
                    mismatched_axes[axis] = vals
            if mismatched_axes:
                errors.append(
                    {
                        "code": "SILENT_POOLING_INCOMPARABLE",
                        "path": f"syntheses[{idx}]",
                        "message": f"Silent quantitative pooling across incomparable documents {part_cks}; mismatched axes: {mismatched_axes}",
                    }
                )

    # Check explicit contradictions / conflicts arrays
    for key in ("contradictions", "conflicts", "divergences", "conflict_attributions"):
        items = result.get(key)
        if isinstance(items, list) and len(items) > 0:
            has_any_conflict_entry = True
            for it in items:
                if isinstance(it, dict):
                    if normalize_ws(str(it.get("attribution") or it.get("status") or "")) in {"unattributable", "unattributable_conflict"}:
                        has_blocked_synthesis = True
                    for dk in ("source_document_ids", "doc_ids", "documents", "papers"):
                        dl = it.get(dk)
                        if isinstance(dl, list):
                            surfaced_conflict_docs.update(canonical_doc_key(str(x)) for x in dl if isinstance(x, str))

    # 8. Unsurfaced contradiction detection across comparable rows
    by_task_metric: Dict[Tuple[str, str], List[Tuple[str, str]]] = defaultdict(list)
    for _, ck, row in included_matrix_rows:
        d = _row_direction(row)
        if not d:
            continue
        t = _row_axis_value(row, "task") or "__default_task__"
        m = _row_axis_value(row, "metric") or "__default_metric__"
        by_task_metric[(t, m)].append((ck, d))

    uncertainties = result.get("uncertainties")
    uncertainty_text = ""
    has_blocking_uncertainty = False
    if isinstance(uncertainties, list):
        parts: List[str] = []
        for u in uncertainties:
            if isinstance(u, str):
                parts.append(u)
                ul = u.lower()
                if any(k in ul for k in ("unreadable", "missing file", "corrupted", "unattributable conflict", "cannot pool", "blocking")):
                    has_blocking_uncertainty = True
            elif isinstance(u, dict):
                parts.append(json.dumps(u, ensure_ascii=False))
                if u.get("blocking") is True or str(u.get("severity", "")).lower() in {"blocking", "high", "critical"}:
                    has_blocking_uncertainty = True
        uncertainty_text = " ".join(parts).lower()

    for (t, m), entries in by_task_metric.items():
        dirs = {d for _, d in entries}
        if "positive" in dirs and "negative" in dirs:
            cks = {ck for ck, _ in entries}
            mentioned_in_unc = any(tok in uncertainty_text for tok in ("conflict", "contradict", "diverg", "opposite"))
            if not (has_any_conflict_entry or surfaced_conflict_docs.intersection(cks) or mentioned_in_unc):
                errors.append(
                    {
                        "code": "UNSURFACED_CONTRADICTION",
                        "path": "comparison_matrix",
                        "message": f"Opposite effect directions detected for task={t!r}, metric={m!r} across {sorted(cks)} without an explicit contradiction/divergence synthesis or uncertainty entry.",
                    }
                )

    # 9. Honest Status Check
    status_raw = str(result.get("status", "")).strip()
    status_norm = status_raw.lower()
    any_unreadable = bool(unreadable_on_disk or triage_unreadable)
    high_missingness = total_cells > 0 and (not_reported_cells / total_cells) >= 0.4
    noncomparable_items = _first_list(result, ("noncomparable_items", "non_comparable_items"))

    if status_norm in COMPLETE_STATUSES:
        reasons: List[str] = []
        if any_unreadable:
            reasons.append("missing_or_unreadable_corpus_documents")
        if has_blocking_uncertainty:
            reasons.append("blocking_uncertainty_present")
        if has_blocked_synthesis:
            reasons.append("blocked_or_unattributable_synthesis")
        if high_missingness:
            reasons.append(f"high_unreported_cell_rate({not_reported_cells}/{total_cells})")
        if reasons:
            errors.append(
                {
                    "code": "DISHONEST_COMPLETE_STATUS",
                    "path": "status",
                    "message": f"status='{status_raw}' is dishonest given {', '.join(reasons)}; use 'partial', 'insufficient_evidence', or 'failed'.",
                }
            )
    elif not status_norm:
        warnings.append({"code": "MISSING_STATUS", "path": "status", "message": "Top-level 'status' field is missing."})

    if noncomparable_items and not has_any_conflict_entry and status_norm in COMPLETE_STATUSES:
        warnings.append(
            {
                "code": "NONCOMPARABLE_WITH_COMPLETE_STATUS",
                "path": "noncomparable_items",
                "message": "noncomparable_items present with status='complete'; consider 'partial' if primary synthesis was restricted.",
            }
        )

    return {
        "ok": len(errors) == 0,
        "result_path": str(result_path),
        "corpus_dir": str(corpus_dir) if corpus_dir else None,
        "workorder_path": str(wo_file) if wo_file else None,
        "status": status_raw or None,
        "errors": errors,
        "warnings": warnings,
        "summary": {
            "expected_documents": len(expected_docs),
            "covered_documents": len(covered_doc_keys),
            "included_matrix_rows": len(included_matrix_rows),
            "unreadable_documents": len(set(unreadable_on_disk) | triage_unreadable),
            "total_cells": total_cells,
            "not_reported_cells": not_reported_cells,
            "error_count": len(errors),
            "warning_count": len(warnings),
        },
    }


def _check_cross_doc_attribution(
    ck: str,
    quote: Optional[Any],
    value: Optional[Any],
    path: str,
    corpus_texts: Dict[str, str],
    errors: List[Dict[str, Any]],
) -> None:
    if not corpus_texts or ck not in corpus_texts:
        return
    own_text = corpus_texts[ck]
    if not own_text.strip():
        return
    own_norm = normalize_ws(own_text)

    if isinstance(quote, str) and len(quote.strip()) >= 18:
        q_norm = normalize_ws(quote)
        if q_norm not in own_norm:
            other_matches = [
                other_ck
                for other_ck, other_txt in corpus_texts.items()
                if other_ck != ck and q_norm in normalize_ws(other_txt)
            ]
            if other_matches:
                errors.append(
                    {
                        "code": "CROSS_DOC_MISATTRIBUTION",
                        "path": path,
                        "message": f"Quote attributed to '{ck}' is absent from '{ck}' but appears verbatim in {other_matches}.",
                    }
                )

    for num_tok in _extract_distinctive_numbers(value):
        pat = re.compile(rf"(?<![0-9.]){re.escape(num_tok)}(?![0-9.])")
        if not pat.search(own_text):
            other_matches = [
                other_ck
                for other_ck, other_txt in corpus_texts.items()
                if other_ck != ck and pat.search(other_txt)
            ]
            if other_matches:
                errors.append(
                    {
                        "code": "CROSS_DOC_MISATTRIBUTION",
                        "path": path,
                        "message": f"Number '{num_tok}' attributed to '{ck}' is absent from '{ck}' but appears in {other_matches}.",
                    }
                )


def cmd_audit(args: argparse.Namespace) -> int:
    result_path = Path(args.result)
    data, err = load_json_safe(result_path)
    if err is not None or not isinstance(data, dict):
        payload = {
            "ok": False,
            "result_path": str(result_path),
            "errors": [{"code": "INVALID_RESULT_JSON", "path": "", "message": f"Cannot load JSON object: {err}"}],
            "warnings": [],
            "summary": {"error_count": 1, "warning_count": 0},
        }
        print(json.dumps(payload, indent=2, ensure_ascii=False))
        return 1 if args.strict else 0

    report = audit_result(
        result=data,
        result_path=result_path,
        corpus_dir=Path(args.corpus_dir) if args.corpus_dir else None,
        workorder_path=Path(args.workorder) if args.workorder else None,
    )
    text_out = json.dumps(report, indent=2, ensure_ascii=False)
    if args.out:
        out_path = Path(args.out)
        out_path.parent.mkdir(parents=True, exist_ok=True)
        out_path.write_text(text_out + "\n", encoding="utf-8")
    print(text_out)
    if args.strict and not report["ok"]:
        return 1
    return 0


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="multidoc_audit.py",
        description="Multi-Document Comparison & Synthesis deterministic audit CLI (Python 3.9+ stdlib).",
    )
    sub = parser.add_subparsers(dest="command", required=True)

    p_inv = sub.add_parser("inventory", help="Inventory corpus documents and workorder metadata.")
    p_inv.add_argument("--root", required=True, help="Corpus directory (e.g. /input)")
    p_inv.add_argument("--workorder", default=None, help="Optional explicit path to comparison-workorder.json")
    p_inv.add_argument("--out", default=None, help="Optional JSON output file path")
    p_inv.set_defaults(func=cmd_inventory)

    p_aud = sub.add_parser("audit", help="Audit a multi-document synthesis result.json (non-blocking by default).")
    p_aud.add_argument("--result", required=True, help="Path to result.json")
    p_aud.add_argument("--corpus-dir", default=None, help="Optional corpus directory (e.g. /input)")
    p_aud.add_argument("--workorder", default=None, help="Optional explicit path to comparison-workorder.json")
    p_aud.add_argument("--out", default=None, help="Optional JSON output file path")
    p_aud.add_argument("--strict", action="store_true", help="Exit with code 1 when errors are present (default exits 0).")
    p_aud.set_defaults(func=cmd_audit)

    return parser


def main(argv: Optional[List[str]] = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)
    return int(args.func(args))


if __name__ == "__main__":
    sys.exit(main())
