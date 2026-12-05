#!/usr/bin/env python3
"""Deterministic audit CLI for Scientific Knowledge Base QA (challenge-80dd5ddc).

Pure Python 3 standard library implementation providing three subcommands:
  1. index-kb       : Inventory & index KB files with SHA-256, metadata, versions, duplicates, and issues.
  2. verify-answers : Verify QA claims, verbatim quotes, locators, and multi-version/conflict surfacing.
  3. verify-result  : Validate result.json contract and enforce honest partial/insufficient_evidence status.
"""

from __future__ import annotations

import argparse
import csv
import hashlib
import json
import os
import re
import stat
import sys
import unicodedata
import xml.etree.ElementTree as ET
from collections import defaultdict
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Dict, Iterable, List, Optional, Tuple

TEXT_EXTENSIONS = {
    ".md", ".markdown", ".txt", ".json", ".jsonl", ".xml", ".csv", ".tsv",
    ".yaml", ".yml", ".bib", ".tex", ".rst", ".html", ".htm", ".ini",
    ".cfg", ".conf", ".log", ".py", ".sh", ".r", ".sql", ".org",
}

BINARY_EXTENSIONS = {
    ".pdf", ".png", ".jpg", ".jpeg", ".gif", ".bmp", ".tiff", ".webp",
    ".docx", ".doc", ".xlsx", ".xls", ".pptx", ".ppt", ".zip", ".tar",
    ".gz", ".bz2", ".xz", ".7z", ".rar", ".sqlite", ".db", ".h5", ".hdf5",
    ".npy", ".npz", ".pkl", ".parquet", ".mp3", ".mp4", ".wav", ".exe",
    ".bin", ".so", ".dylib", ".dll", ".pyc",
}

VERSION_TOKEN_RE = re.compile(
    r"(?:^|[_\-\s\.])"
    r"(v\d+(?:\.\d+)*|ver\d+(?:\.\d+)*|rev\d+|r\d+|draft|final|superseded|archived|deprecated|copy\d*|副本\d*|"
    r"\d{4}[-_]?\d{2}[-_]?\d{2})"
    r"(?=$|[_\-\s\.])",
    re.IGNORECASE,
)

STATUS_KEYWORDS_RE = re.compile(
    r"\b(superseded|deprecated|obsolete|draft|final|archived|revoked|corrected|erratum|retracted)\b"
    r"|(已废弃|已替代|作废|草稿|终稿|修订版|勘误|撤稿)",
    re.IGNORECASE,
)

LINE_LOCATOR_RE = re.compile(
    r"(?:^|[\s,;:])(?:L|line[:\s]*)(\d+)(?:\s*[-–~]\s*(?:L|line[:\s]*)?(\d+))?",
    re.IGNORECASE,
)

VALID_RESULT_STATUSES = {"completed", "partial", "insufficient_evidence", "failed"}
NON_COMPLETE_QA_STATUSES = {
    "partial", "insufficient_evidence", "unanswerable", "conflict", "failed", "missing_evidence"
}
BLOCKING_UNCERTAINTY_TYPES = {
    "missing_file", "missing_source", "missing_evidence", "unreadable_file",
    "permission_denied", "scanned_pdf_no_text", "insufficient_evidence",
    "version_conflict", "source_conflict", "unanswerable", "empty_directory",
}


def utc_now_iso() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def sha256_file(path: Path) -> Tuple[Optional[str], Optional[str]]:
    h = hashlib.sha256()
    try:
        with path.open("rb") as f:
            for chunk in iter(lambda: f.read(65536), b""):
                h.update(chunk)
        return h.hexdigest(), None
    except OSError as exc:
        return None, f"{type(exc).__name__}: {exc}"


def is_probably_binary(raw: bytes) -> bool:
    if not raw:
        return False
    if b"\x00" in raw[:8192]:
        return True
    sample = raw[:4096]
    non_text = sum(1 for b in sample if b < 9 or (13 < b < 32))
    return (non_text / len(sample)) > 0.30


def normalize_stem_for_family(filename: str) -> Tuple[str, List[str]]:
    """Return (canonical_family_key, extracted_version_markers) for a filename."""
    stem = Path(filename).stem
    norm = unicodedata.normalize("NFKC", stem)
    markers = [m.group(1) for m in VERSION_TOKEN_RE.finditer(norm)]
    cleaned = VERSION_TOKEN_RE.sub(" ", norm)
    cleaned = re.sub(r"[_\-\s\.]+", "_", cleaned).strip("_").lower()
    if not cleaned:
        cleaned = norm.lower()
    return cleaned, markers


def extract_text_indices(path: Path, text: str) -> Dict[str, Any]:
    """Extract lightweight, deterministic section/line/structure indices."""
    lines = text.splitlines()
    ext = path.suffix.lower()
    sections: List[Dict[str, Any]] = []
    metadata_fields: Dict[str, Any] = {}
    status_markers: List[str] = []

    for idx, line in enumerate(lines, start=1):
        for m in STATUS_KEYWORDS_RE.finditer(line):
            token = (m.group(1) or m.group(2) or "").strip()
            if token and token.lower() not in {s.lower() for s in status_markers}:
                status_markers.append(token)
        if ext in {".md", ".markdown", ".rst", ".txt", ".org"}:
            hm = re.match(r"^(#{1,6})\s+(.+?)\s*$", line)
            if hm:
                sections.append({
                    "level": len(hm.group(1)),
                    "title": hm.group(2),
                    "line": idx,
                    "locator": f"L{idx}",
                })

    if ext in {".md", ".markdown"} and lines and lines[0].strip() == "---":
        fm_keys: List[str] = []
        for idx in range(1, min(len(lines), 60)):
            if lines[idx].strip() == "---":
                break
            km = re.match(r"^([A-Za-z0-9_\-\u4e00-\u9fff]+)\s*:\s*(.*)$", lines[idx])
            if km:
                k, v = km.group(1).strip(), km.group(2).strip()
                fm_keys.append(k)
                if k.lower() in {"version", "status", "date", "author", "title", "id", "supersedes", "superseded_by"}:
                    metadata_fields[k.lower()] = v
        if fm_keys:
            metadata_fields["frontmatter_keys"] = fm_keys

    elif ext == ".json":
        try:
            obj = json.loads(text)
            if isinstance(obj, dict):
                metadata_fields["top_level_keys"] = sorted(obj.keys())[:50]
                for k in ("version", "status", "title", "id", "case_id", "updated_at", "date"):
                    if k in obj and isinstance(obj[k], (str, int, float)):
                        metadata_fields[k] = obj[k]
            elif isinstance(obj, list):
                metadata_fields["json_type"] = "list"
                metadata_fields["item_count"] = len(obj)
        except json.JSONDecodeError as exc:
            metadata_fields["json_parse_error"] = str(exc)

    elif ext in {".csv", ".tsv"}:
        delim = "\t" if ext == ".tsv" else ","
        try:
            reader = csv.reader(lines[:5], delimiter=delim)
            rows = list(reader)
            if rows:
                metadata_fields["columns"] = rows[0][:50]
                metadata_fields["row_count_approx"] = max(0, len(lines) - 1)
        except csv.Error as exc:
            metadata_fields["csv_parse_error"] = str(exc)

    elif ext == ".xml":
        try:
            root = ET.fromstring(text)
            metadata_fields["xml_root_tag"] = root.tag
            child_tags = sorted({child.tag for child in list(root)[:50]})
            metadata_fields["xml_child_tags"] = child_tags
        except ET.ParseError as exc:
            metadata_fields["xml_parse_error"] = str(exc)

    return {
        "line_count": len(lines),
        "char_count": len(text),
        "sections": sections[:100],
        "metadata_fields": metadata_fields,
        "status_markers": status_markers[:20],
    }


def index_kb(root_dir: Path, max_file_bytes: int = 5 * 1024 * 1024) -> Dict[str, Any]:
    """Scan and index all files under root_dir, preserving UTF-8 paths and honest error logs."""
    result: Dict[str, Any] = {
        "schema_version": "1.0",
        "generated_at": utc_now_iso(),
        "kb_root": str(root_dir),
        "status": "completed",
        "summary": {},
        "dimensions": {
            "file_types": {},
            "metadata_fields_seen": [],
            "directory_hierarchy": [],
            "duplicate_groups": [],
            "version_groups": [],
            "permissions_and_provenance": {
                "readable_files": 0,
                "unreadable_files": 0,
                "permission_errors": 0,
                "symlinks_skipped": 0,
            },
        },
        "files": [],
        "unreadable_files": [],
        "missing_paths": [],
        "issues": [],
    }

    if not root_dir.exists():
        result["status"] = "failed"
        result["missing_paths"].append(str(root_dir))
        result["issues"].append({
            "severity": "error",
            "type": "missing_root",
            "path": str(root_dir),
            "message": f"KB root directory does not exist: {root_dir}",
            "recovery": "Verify the input mount path and re-run index-kb on the actual KB directory.",
        })
        result["summary"] = {"total_files": 0, "indexed_text_files": 0, "unreadable_files": 0}
        return result

    if not root_dir.is_dir():
        result["status"] = "failed"
        result["issues"].append({
            "severity": "error",
            "type": "invalid_root",
            "path": str(root_dir),
            "message": f"KB root is not a directory: {root_dir}",
            "recovery": "Provide a directory path to --root.",
        })
        result["summary"] = {"total_files": 0, "indexed_text_files": 0, "unreadable_files": 0}
        return result

    dir_tree: List[str] = []
    file_type_counts: Dict[str, int] = defaultdict(int)
    sha_to_paths: Dict[str, List[str]] = defaultdict(list)
    family_to_entries: Dict[str, List[Dict[str, Any]]] = defaultdict(list)
    metadata_keys_seen: set[str] = set()

    walk_errors: List[Dict[str, Any]] = []

    def on_walk_error(exc: OSError) -> None:
        walk_errors.append({
            "severity": "error",
            "type": "permission_denied",
            "path": str(getattr(exc, "filename", "")),
            "message": f"Cannot traverse directory: {exc}",
            "recovery": "Record missing/unreadable directory in uncertainties and avoid fabricating contents.",
        })

    for current_root, dirs, filenames in os.walk(root_dir, onerror=on_walk_error, followlinks=False):
        dirs.sort()
        filenames.sort()
        cur_path = Path(current_root)
        rel_dir = cur_path.relative_to(root_dir).as_posix()
        dir_tree.append("." if rel_dir == "." else rel_dir)

        for name in filenames:
            full_path = cur_path / name
            rel_path = full_path.relative_to(root_dir).as_posix()
            ext = full_path.suffix.lower() or "(no_ext)"
            file_type_counts[ext] += 1

            if full_path.is_symlink():
                result["dimensions"]["permissions_and_provenance"]["symlinks_skipped"] += 1
                issue = {
                    "severity": "warning",
                    "type": "symlink_skipped",
                    "path": rel_path,
                    "message": "Symlink skipped to avoid cyclic or out-of-scope traversal.",
                    "recovery": "Inspect symlink target manually if authorized.",
                }
                result["issues"].append(issue)
                result["unreadable_files"].append({
                    "path": rel_path,
                    "reason": "symlink_skipped",
                    "detail": "Symlinks are not dereferenced by default.",
                })
                continue

            try:
                st = full_path.stat()
                mode_oct = oct(stat.S_IMODE(st.st_mode))
                size_bytes = st.st_size
                mtime_iso = datetime.fromtimestamp(st.st_mtime, tz=timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
            except OSError as exc:
                result["dimensions"]["permissions_and_provenance"]["permission_errors"] += 1
                result["dimensions"]["permissions_and_provenance"]["unreadable_files"] += 1
                result["unreadable_files"].append({
                    "path": rel_path,
                    "reason": "stat_failed",
                    "detail": str(exc),
                })
                result["issues"].append({
                    "severity": "error",
                    "type": "permission_denied",
                    "path": rel_path,
                    "message": f"Failed to stat file: {exc}",
                    "recovery": "Report inaccessible file in uncertainties; do not guess its contents.",
                })
                continue

            digest, hash_err = sha256_file(full_path)
            if hash_err is not None:
                result["dimensions"]["permissions_and_provenance"]["permission_errors"] += 1
                result["dimensions"]["permissions_and_provenance"]["unreadable_files"] += 1
                result["unreadable_files"].append({
                    "path": rel_path,
                    "reason": "permission_denied",
                    "detail": hash_err,
                })
                result["issues"].append({
                    "severity": "error",
                    "type": "permission_denied",
                    "path": rel_path,
                    "message": f"Cannot read file: {hash_err}",
                    "recovery": "Document permission restriction and mark dependent QA items as partial/insufficient_evidence.",
                })
                continue

            if digest:
                sha_to_paths[digest].append(rel_path)

            family_key, version_markers = normalize_stem_for_family(name)

            record: Dict[str, Any] = {
                "path": rel_path,
                "filename": name,
                "extension": ext,
                "size_bytes": size_bytes,
                "mode": mode_oct,
                "mtime_utc": mtime_iso,
                "sha256": digest,
                "family_key": family_key,
                "version_markers": version_markers,
                "readable_text": False,
                "index": None,
            }

            if size_bytes > max_file_bytes:
                result["dimensions"]["permissions_and_provenance"]["unreadable_files"] += 1
                result["unreadable_files"].append({
                    "path": rel_path,
                    "reason": "exceeds_max_file_bytes",
                    "detail": f"File size {size_bytes} exceeds limit {max_file_bytes}.",
                })
                result["issues"].append({
                    "severity": "warning",
                    "type": "file_too_large",
                    "path": rel_path,
                    "message": f"Skipped full text indexing ({size_bytes} bytes > {max_file_bytes}).",
                    "recovery": "Inspect targeted sections with streaming tools if needed.",
                })
                result["files"].append(record)
                family_to_entries[family_key].append(record)
                continue

            if ext in BINARY_EXTENSIONS:
                result["dimensions"]["permissions_and_provenance"]["unreadable_files"] += 1
                reason = "binary_pdf_requires_parser" if ext == ".pdf" else "binary_file"
                result["unreadable_files"].append({
                    "path": rel_path,
                    "reason": reason,
                    "detail": f"Binary format ({ext}); plain-text indexer did not fabricate text.",
                })
                result["issues"].append({
                    "severity": "warning",
                    "type": reason,
                    "path": rel_path,
                    "message": f"Binary file ({ext}) hashed and recorded but not text-indexed by stdlib scanner.",
                    "recovery": "Use an authorized PDF/document parser (e.g., pdftotext/pypdf) or record scanned/unreadable limitation.",
                })
                result["files"].append(record)
                family_to_entries[family_key].append(record)
                continue

            try:
                raw = full_path.read_bytes()
            except OSError as exc:
                result["dimensions"]["permissions_and_provenance"]["permission_errors"] += 1
                result["dimensions"]["permissions_and_provenance"]["unreadable_files"] += 1
                result["unreadable_files"].append({
                    "path": rel_path,
                    "reason": "read_failed",
                    "detail": str(exc),
                })
                result["files"].append(record)
                family_to_entries[family_key].append(record)
                continue

            if is_probably_binary(raw):
                result["dimensions"]["permissions_and_provenance"]["unreadable_files"] += 1
                result["unreadable_files"].append({
                    "path": rel_path,
                    "reason": "binary_content_detected",
                    "detail": "File contains NUL or high ratio of non-text control bytes.",
                })
                result["files"].append(record)
                family_to_entries[family_key].append(record)
                continue

            text: Optional[str] = None
            encoding_used = "utf-8"
            for enc in ("utf-8", "utf-8-sig", "gb18030", "latin-1"):
                try:
                    text = raw.decode(enc)
                    encoding_used = enc
                    break
                except UnicodeDecodeError:
                    continue

            if text is None:
                result["dimensions"]["permissions_and_provenance"]["unreadable_files"] += 1
                result["unreadable_files"].append({
                    "path": rel_path,
                    "reason": "decode_failed",
                    "detail": "Unable to decode as UTF-8/GB18030/Latin-1.",
                })
                result["files"].append(record)
                family_to_entries[family_key].append(record)
                continue

            idx_info = extract_text_indices(full_path, text)
            idx_info["encoding"] = encoding_used
            record["readable_text"] = True
            record["index"] = idx_info
            result["dimensions"]["permissions_and_provenance"]["readable_files"] += 1
            for k in idx_info.get("metadata_fields", {}).keys():
                metadata_keys_seen.add(k)
            result["files"].append(record)
            family_to_entries[family_key].append(record)

    result["issues"].extend(walk_errors)

    # Exact duplicate groups
    duplicate_groups = [
        {"sha256": digest, "paths": paths, "count": len(paths)}
        for digest, paths in sorted(sha_to_paths.items())
        if len(paths) > 1
    ]

    # Version / alias groups (multiple files sharing normalized stem)
    version_groups = []
    for fam, entries in sorted(family_to_entries.items()):
        if len(entries) > 1:
            unique_hashes = {e["sha256"] for e in entries if e["sha256"]}
            version_groups.append({
                "family_key": fam,
                "member_count": len(entries),
                "distinct_content_versions": len(unique_hashes),
                "has_content_divergence": len(unique_hashes) > 1,
                "members": [
                    {
                        "path": e["path"],
                        "sha256": e["sha256"],
                        "version_markers": e["version_markers"],
                        "status_markers": (e["index"] or {}).get("status_markers", []),
                    }
                    for e in entries
                ],
            })

    result["dimensions"]["file_types"] = dict(sorted(file_type_counts.items()))
    result["dimensions"]["metadata_fields_seen"] = sorted(metadata_keys_seen)
    result["dimensions"]["directory_hierarchy"] = dir_tree
    result["dimensions"]["duplicate_groups"] = duplicate_groups
    result["dimensions"]["version_groups"] = version_groups

    total_files = len(result["files"]) + len([u for u in result["unreadable_files"] if u["reason"] in {"symlink_skipped", "stat_failed", "permission_denied"}])
    indexed_text = result["dimensions"]["permissions_and_provenance"]["readable_files"]
    unreadable_count = len(result["unreadable_files"])

    if total_files == 0:
        result["status"] = "partial"
        result["issues"].append({
            "severity": "warning",
            "type": "empty_directory",
            "path": ".",
            "message": "KB root directory contains no files.",
            "recovery": "Confirm whether the case intentionally provides an empty KB and report insufficient_evidence.",
        })
    elif unreadable_count > 0 or walk_errors:
        result["status"] = "partial"

    result["summary"] = {
        "total_files": len(result["files"]),
        "indexed_text_files": indexed_text,
        "unreadable_or_skipped_files": unreadable_count,
        "duplicate_groups": len(duplicate_groups),
        "version_groups": len(version_groups),
        "issues_count": len(result["issues"]),
    }
    return result


def normalize_ws(s: str) -> str:
    return re.sub(r"\s+", " ", unicodedata.normalize("NFKC", s)).strip()


def resolve_safe_path(kb_root: Path, cited_path: str) -> Tuple[Optional[Path], Optional[str]]:
    """Resolve cited_path inside kb_root safely, preventing path traversal."""
    if not cited_path or not isinstance(cited_path, str):
        return None, "Empty or non-string path"
    root_resolved = kb_root.resolve()
    candidate = Path(cited_path)
    if candidate.is_absolute():
        resolved = candidate.resolve()
    else:
        resolved = (root_resolved / candidate).resolve()
    try:
        resolved.relative_to(root_resolved)
    except ValueError:
        return None, f"Cited path escapes kb_root: {cited_path}"
    return resolved, None


def verify_quote_in_file(
    file_path: Path,
    quote: str,
    locator: str,
) -> Dict[str, Any]:
    """Verify verbatim quote against actual file text and optional line-range locator."""
    try:
        raw = file_path.read_bytes()
    except OSError as exc:
        return {"ok": False, "error": f"Cannot read cited file: {exc}"}

    if is_probably_binary(raw):
        return {"ok": False, "error": "Cited file is binary; cannot verify plain-text verbatim quote directly."}

    text = None
    for enc in ("utf-8", "utf-8-sig", "gb18030", "latin-1"):
        try:
            text = raw.decode(enc)
            break
        except UnicodeDecodeError:
            continue
    if text is None:
        return {"ok": False, "error": "Unable to decode cited file as text."}

    lines = text.splitlines()
    match_mode = None
    in_locator_range: Optional[bool] = None
    locator_warning: Optional[str] = None

    m = LINE_LOCATOR_RE.search(locator or "")
    if m:
        start_line = int(m.group(1))
        end_line = int(m.group(2)) if m.group(2) else start_line
        if start_line < 1 or end_line < start_line or start_line > len(lines):
            return {
                "ok": False,
                "error": f"Locator {locator} out of bounds for file with {len(lines)} lines.",
            }
        sliced = "\n".join(lines[start_line - 1 : min(end_line, len(lines))])
        if quote in sliced:
            match_mode = "exact_in_locator"
            in_locator_range = True
        elif normalize_ws(quote) in normalize_ws(sliced):
            match_mode = "normalized_in_locator"
            in_locator_range = True
        else:
            in_locator_range = False
            if quote in text:
                match_mode = "exact_elsewhere_in_file"
                locator_warning = f"Quote exists in file but NOT within locator {locator}."
            elif normalize_ws(quote) in normalize_ws(text):
                match_mode = "normalized_elsewhere_in_file"
                locator_warning = f"Normalized quote exists in file but NOT within locator {locator}."
    else:
        if quote in text:
            match_mode = "exact"
        elif normalize_ws(quote) in normalize_ws(text):
            match_mode = "normalized"

    if match_mode is None:
        return {
            "ok": False,
            "error": "Quote not found in cited file (possible fabrication or altered text).",
        }

    if in_locator_range is False:
        return {
            "ok": False,
            "match_mode": match_mode,
            "error": locator_warning or f"Quote not found at specified locator {locator}.",
        }

    return {
        "ok": True,
        "match_mode": match_mode,
        "line_count": len(lines),
    }


def extract_citations_from_answer_item(item: Dict[str, Any]) -> List[Dict[str, Any]]:
    citations: List[Dict[str, Any]] = []
    if isinstance(item.get("citations"), list):
        citations.extend(c for c in item["citations"] if isinstance(c, dict))
    if isinstance(item.get("claims"), list):
        for cl in item["claims"]:
            if isinstance(cl, dict) and isinstance(cl.get("citations"), list):
                citations.extend(c for c in cl["citations"] if isinstance(c, dict))
    return citations


def verify_answers(answers_path: Path, kb_root: Path) -> Dict[str, Any]:
    """Verify QA answers JSON against actual files under kb_root."""
    report: Dict[str, Any] = {
        "schema_version": "1.0",
        "generated_at": utc_now_iso(),
        "answers_file": str(answers_path),
        "kb_root": str(kb_root),
        "ok": True,
        "errors": [],
        "warnings": [],
        "item_results": [],
    }

    if not answers_path.exists():
        report["ok"] = False
        report["errors"].append({"type": "missing_answers_file", "message": f"File not found: {answers_path}"})
        return report

    try:
        payload = json.loads(answers_path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as exc:
        report["ok"] = False
        report["errors"].append({"type": "invalid_json", "message": f"Failed to parse answers JSON: {exc}"})
        return report

    if isinstance(payload, list):
        items = payload
    elif isinstance(payload, dict):
        items = payload.get("answers") or payload.get("qa_results") or payload.get("items")
        if not isinstance(items, list):
            report["ok"] = False
            report["errors"].append({
                "type": "invalid_schema",
                "message": "Answers JSON must be a list or an object containing 'answers', 'qa_results', or 'items'.",
            })
            return report
    else:
        report["ok"] = False
        report["errors"].append({"type": "invalid_schema", "message": "Unexpected root JSON type."})
        return report

    # Index KB first to know version/conflict families
    kb_index = index_kb(kb_root)
    path_to_version_group: Dict[str, Dict[str, Any]] = {}
    for vg in kb_index["dimensions"]["version_groups"]:
        if vg.get("has_content_divergence"):
            for m in vg["members"]:
                path_to_version_group[m["path"]] = vg

    for idx, item in enumerate(items):
        if not isinstance(item, dict):
            report["ok"] = False
            report["errors"].append({"index": idx, "type": "invalid_item", "message": "Answer item must be an object."})
            continue

        qid = str(item.get("question_id") or item.get("id") or f"Q{idx + 1}")
        status = str(item.get("status") or "answered").lower()
        answer_text = str(item.get("answer") or "")
        citations = extract_citations_from_answer_item(item)
        conflicts = item.get("conflicts") or []
        uncertainties = item.get("uncertainties") or []
        missing_evidence = item.get("missing_evidence") or []
        version_notes = item.get("version_notes") or ""

        item_errors: List[Dict[str, Any]] = []
        item_warnings: List[Dict[str, Any]] = []
        verified_citations = 0

        # Unanswerable / insufficient_evidence checks
        if status in {"insufficient_evidence", "unanswerable"}:
            has_gap_explanation = bool(missing_evidence) or bool(uncertainties)
            if not has_gap_explanation:
                item_errors.append({
                    "type": "missing_gap_explanation",
                    "message": f"{qid} is marked '{status}' but does not list 'missing_evidence' or 'uncertainties'.",
                })
        else:
            if not citations:
                item_errors.append({
                    "type": "ungrounded_answer",
                    "message": f"{qid} has status '{status}' but provides zero citations.",
                })

        # Verify each citation
        cited_rel_paths: set[str] = set()
        for c_idx, cit in enumerate(citations):
            c_path = cit.get("path") or cit.get("file") or cit.get("source")
            locator = str(cit.get("locator") or "").strip()
            quote = str(cit.get("quote") or cit.get("snippet") or "").strip()

            if not c_path:
                item_errors.append({
                    "type": "missing_citation_path",
                    "citation_index": c_idx,
                    "message": f"{qid} citation[{c_idx}] missing 'path'.",
                })
                continue

            if not locator:
                item_errors.append({
                    "type": "missing_locator",
                    "citation_index": c_idx,
                    "path": c_path,
                    "message": f"{qid} citation[{c_idx}] ({c_path}) missing 'locator'.",
                })

            if not quote:
                item_errors.append({
                    "type": "missing_quote",
                    "citation_index": c_idx,
                    "path": c_path,
                    "message": f"{qid} citation[{c_idx}] ({c_path}) missing verbatim 'quote'.",
                })

            resolved, path_err = resolve_safe_path(kb_root, c_path)
            if path_err or resolved is None:
                item_errors.append({
                    "type": "invalid_citation_path",
                    "citation_index": c_idx,
                    "path": c_path,
                    "message": path_err or "Invalid path",
                })
                continue

            if not resolved.exists():
                item_errors.append({
                    "type": "missing_cited_file",
                    "citation_index": c_idx,
                    "path": c_path,
                    "message": f"Cited file does not exist under kb_root: {c_path}",
                })
                continue

            rel_norm = resolved.relative_to(kb_root.resolve()).as_posix()
            cited_rel_paths.add(rel_norm)

            if quote:
                qres = verify_quote_in_file(resolved, quote, locator)
                if not qres.get("ok"):
                    item_errors.append({
                        "type": "quote_verification_failed",
                        "citation_index": c_idx,
                        "path": rel_norm,
                        "locator": locator,
                        "message": qres.get("error", "Quote verification failed."),
                    })
                else:
                    verified_citations += 1

        # Multi-version / conflict surfacing check
        checked_families: set[str] = set()
        for rel_p in sorted(cited_rel_paths):
            vg = path_to_version_group.get(rel_p)
            if not vg or vg["family_key"] in checked_families:
                continue
            checked_families.add(vg["family_key"])
            sibling_paths = [m["path"] for m in vg["members"] if m["path"] != rel_p]
            # Check if the answer explicitly surfaces the multi-version/conflict situation
            combined_meta = " ".join([
                json.dumps(conflicts, ensure_ascii=False),
                json.dumps(uncertainties, ensure_ascii=False),
                str(version_notes),
                answer_text,
            ]).lower()
            surfaced = (
                bool(conflicts)
                or any(sp.lower() in combined_meta or Path(sp).name.lower() in combined_meta for sp in sibling_paths)
                or any(tok in combined_meta for tok in ("supersede", "superseded", "version", "conflict", "版本", "冲突", "修订", "替代", "旧版", "新版"))
            )
            if not surfaced:
                item_errors.append({
                    "type": "unsurfaced_version_or_conflict",
                    "family_key": vg["family_key"],
                    "cited_path": rel_p,
                    "sibling_paths": sibling_paths,
                    "message": (
                        f"{qid} cites '{rel_p}' which has divergent version sibling(s) {sibling_paths}, "
                        "but does not explicitly surface version relationship or conflict."
                    ),
                })

        if item_errors:
            report["ok"] = False
            report["errors"].extend([{"question_id": qid, **e} for e in item_errors])
        if item_warnings:
            report["warnings"].extend([{"question_id": qid, **w} for w in item_warnings])

        report["item_results"].append({
            "question_id": qid,
            "status": status,
            "total_citations": len(citations),
            "verified_citations": verified_citations,
            "ok": len(item_errors) == 0,
            "errors": item_errors,
            "warnings": item_warnings,
        })

    report["summary"] = {
        "total_items": len(report["item_results"]),
        "passed_items": sum(1 for r in report["item_results"] if r["ok"]),
        "failed_items": sum(1 for r in report["item_results"] if not r["ok"]),
        "error_count": len(report["errors"]),
        "warning_count": len(report["warnings"]),
    }
    return report


def verify_result(result_path: Path, kb_root: Optional[Path] = None) -> Dict[str, Any]:
    """Validate final result.json contract and enforce honest partial/insufficient_evidence status."""
    report: Dict[str, Any] = {
        "schema_version": "1.0",
        "generated_at": utc_now_iso(),
        "result_file": str(result_path),
        "ok": True,
        "errors": [],
        "warnings": [],
        "checks": {},
    }

    if not result_path.exists():
        report["ok"] = False
        report["errors"].append({"type": "missing_result_file", "message": f"File not found: {result_path}"})
        return report

    try:
        data = json.loads(result_path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as exc:
        report["ok"] = False
        report["errors"].append({"type": "invalid_json", "message": f"Failed to parse result JSON: {exc}"})
        return report

    if not isinstance(data, dict):
        report["ok"] = False
        report["errors"].append({"type": "invalid_schema", "message": "Root of result.json must be a JSON object."})
        return report

    # 1. case_id
    case_id = data.get("case_id")
    if not isinstance(case_id, str) or not case_id.strip():
        report["ok"] = False
        report["errors"].append({"type": "missing_case_id", "message": "'case_id' must be a non-empty string."})

    # 2. status
    status = data.get("status")
    if not isinstance(status, str) or status.lower() not in VALID_RESULT_STATUSES:
        report["ok"] = False
        report["errors"].append({
            "type": "invalid_status",
            "message": f"'status' must be one of {sorted(VALID_RESULT_STATUSES)}, got: {status!r}",
        })
        status_norm = ""
    else:
        status_norm = status.lower()

    # 3. sources
    sources = data.get("sources")
    if not isinstance(sources, list):
        report["ok"] = False
        report["errors"].append({"type": "missing_sources", "message": "'sources' must be a list."})
        sources = []

    # 4. uncertainties
    uncertainties = data.get("uncertainties")
    if uncertainties is None and isinstance(data.get("uncertainty"), list):
        uncertainties = data.get("uncertainty")
        report["warnings"].append({
            "type": "alias_field_used",
            "message": "Found 'uncertainty' instead of canonical 'uncertainties'; include 'uncertainties' for strict compatibility.",
        })
    if not isinstance(uncertainties, list):
        report["ok"] = False
        report["errors"].append({"type": "missing_uncertainties", "message": "'uncertainties' must be a list."})
        uncertainties = []

    # Detect conditions that MUST prevent status == 'completed'
    must_not_be_completed_reasons: List[str] = []

    # Check sources for missing/unreadable markers or nonexistent files when kb_root is provided
    for s_idx, src in enumerate(sources):
        if isinstance(src, str):
            s_path = src
            s_status = ""
        elif isinstance(src, dict):
            s_path = src.get("path") or src.get("file") or src.get("source_id") or ""
            s_status = str(src.get("status") or "").lower()
            if s_status in {"missing", "unreadable", "permission_denied", "unavailable", "not_found"}:
                must_not_be_completed_reasons.append(f"source[{s_idx}] ({s_path}) has status '{s_status}'")
        else:
            report["ok"] = False
            report["errors"].append({"type": "invalid_source_entry", "message": f"sources[{s_idx}] must be object or string."})
            continue

        if kb_root is not None and s_path:
            resolved, path_err = resolve_safe_path(kb_root, s_path)
            if path_err or resolved is None or not resolved.exists():
                must_not_be_completed_reasons.append(f"referenced source '{s_path}' does not exist under kb_root")

    # Check QA items inside result.json if present
    qa_items = data.get("answers") or data.get("qa_results") or []
    if isinstance(qa_items, list):
        for idx, qa in enumerate(qa_items):
            if isinstance(qa, dict):
                q_status = str(qa.get("status") or "").lower()
                qid = qa.get("question_id") or qa.get("id") or f"Q{idx + 1}"
                if q_status in NON_COMPLETE_QA_STATUSES:
                    must_not_be_completed_reasons.append(f"QA item '{qid}' has non-complete status '{q_status}'")

    # Check explicit missing/skipped/error lists
    for field in ("missing_sources", "unreadable_files", "skipped_files", "permission_errors"):
        val = data.get(field)
        if isinstance(val, list) and len(val) > 0:
            must_not_be_completed_reasons.append(f"'{field}' is non-empty ({len(val)} item(s))")

    # Check blocking uncertainties
    for u_idx, u in enumerate(uncertainties):
        if isinstance(u, dict):
            u_type = str(u.get("type") or "").lower()
            u_sev = str(u.get("severity") or "").lower()
            if u_type in BLOCKING_UNCERTAINTY_TYPES or u_sev in {"blocking", "error", "high"}:
                must_not_be_completed_reasons.append(
                    f"uncertainties[{u_idx}] indicates blocking gap (type={u_type!r}, severity={u_sev!r})"
                )

    # Enforce honest status
    if status_norm == "completed" and must_not_be_completed_reasons:
        report["ok"] = False
        report["errors"].append({
            "type": "dishonest_completed_status",
            "message": (
                "Result claims status='completed' despite unresolved gaps/missing sources/unanswerable questions. "
                "Must use 'partial' or 'insufficient_evidence'."
            ),
            "reasons": must_not_be_completed_reasons,
        })

    if status_norm in {"partial", "insufficient_evidence", "failed"} and len(uncertainties) == 0:
        report["ok"] = False
        report["errors"].append({
            "type": "missing_uncertainty_explanation",
            "message": f"Result status is '{status_norm}' but 'uncertainties' is empty; must explain limits/gaps.",
        })

    if status_norm == "completed" and len(sources) == 0:
        report["ok"] = False
        report["errors"].append({
            "type": "completed_without_sources",
            "message": "Result status is 'completed' but 'sources' is empty.",
        })

    # Advisory checks for auditability
    if "change_records" not in data and "recovery_records" not in data:
        report["warnings"].append({
            "type": "missing_change_or_recovery_records",
            "message": "Consider including 'change_records' and/or 'recovery_records' for full auditability.",
        })

    report["checks"] = {
        "case_id_present": isinstance(case_id, str) and bool(case_id.strip()),
        "status": status_norm,
        "sources_count": len(sources),
        "uncertainties_count": len(uncertainties),
        "blocking_gap_reasons": must_not_be_completed_reasons,
    }
    return report


def emit_json(data: Dict[str, Any], output_path: Optional[str]) -> None:
    text = json.dumps(data, ensure_ascii=False, indent=2)
    if output_path:
        out = Path(output_path)
        out.parent.mkdir(parents=True, exist_ok=True)
        out.write_text(text + "\n", encoding="utf-8")
    else:
        print(text)


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="kb_qa_audit.py",
        description="Deterministic KB indexing, grounded QA verification, and result contract auditing CLI.",
    )
    sub = parser.add_subparsers(dest="command", required=True)

    p_idx = sub.add_parser("index-kb", help="Inventory and index files under a knowledge-base root.")
    p_idx.add_argument("--root", required=True, help="Path to knowledge-base root directory.")
    p_idx.add_argument("--output", help="Optional path to write JSON report.")
    p_idx.add_argument("--max-file-bytes", type=int, default=5 * 1024 * 1024, help="Max text file size to index.")

    p_ans = sub.add_parser("verify-answers", help="Verify QA citations, verbatim quotes, and version/conflict surfacing.")
    p_ans.add_argument("--answers", required=True, help="Path to answers JSON file.")
    p_ans.add_argument("--kb-root", required=True, help="Path to knowledge-base root directory.")
    p_ans.add_argument("--output", help="Optional path to write JSON report.")

    p_res = sub.add_parser("verify-result", help="Validate final result.json contract and honest status enforcement.")
    p_res.add_argument("--result", required=True, help="Path to result.json file.")
    p_res.add_argument("--kb-root", help="Optional KB root directory to verify referenced source paths exist.")
    p_res.add_argument("--output", help="Optional path to write JSON report.")

    return parser


def main(argv: Optional[List[str]] = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)

    if args.command == "index-kb":
        report = index_kb(Path(args.root), max_file_bytes=args.max_file_bytes)
        emit_json(report, args.output)
        return 0 if report["status"] in {"completed", "partial"} else 1

    if args.command == "verify-answers":
        report = verify_answers(Path(args.answers), Path(args.kb_root))
        emit_json(report, args.output)
        return 0 if report["ok"] else 1

    if args.command == "verify-result":
        kb_root = Path(args.kb_root) if args.kb_root else None
        report = verify_result(Path(args.result), kb_root=kb_root)
        emit_json(report, args.output)
        return 0 if report["ok"] else 1

    parser.error(f"Unknown command: {args.command}")
    return 2


if __name__ == "__main__":
    sys.exit(main())
