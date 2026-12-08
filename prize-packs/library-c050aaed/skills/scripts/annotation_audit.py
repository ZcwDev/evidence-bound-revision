#!/usr/bin/env python3
"""Reading Annotations & Knowledge Synthesis Audit CLI (annotation_audit.py, r2).

Pure Python 3 standard-library tool supporting three subcommands:
  1. inventory     --root <dir> [--out <json>]
  2. verify-notes  --notes <json> --root <dir> [--out <json>]
  3. verify-result --result <json> [--out <json>]

Enforces deterministic provenance, verbatim quote verification, strict three-way
epistemic separation (source_quote vs. reader_annotation vs. inferred_synthesis),
explicit card-level epistemic status (status='reader_opinion_only' on opinion-only
reader_annotation cards), related_note_ids linkage for reader opinions, portable
relative sources with 64-hex SHA-256 digests, structured typed uncertainties, and
self-contained recovery_steps with no unbundled script paths.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import os
import re
import sys
from collections import defaultdict
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

TEXT_EXTENSIONS = {
    ".md", ".txt", ".json", ".jsonl", ".csv", ".tsv", ".py", ".yaml", ".yml",
    ".rst", ".tex", ".bib", ".html", ".htm", ".log",
}
BINARY_DOCUMENT_EXTENSIONS = {
    ".pdf", ".docx", ".doc", ".pptx", ".ppt", ".xlsx", ".xls",
    ".png", ".jpg", ".jpeg", ".tif", ".tiff", ".webp",
}
ANNOTATION_HINTS = (
    "annotation", "annotations", "note", "notes", "highlight", "highlights",
    "clipping", "margin", "批注", "笔记", "摘录", "划线", "高亮", "读书",
)
VALID_STATUSES = {"completed", "partial", "insufficient_evidence", "failed"}
VALID_CARD_STATUSES = {
    "verified",
    "reader_opinion_only",
    "insufficient_evidence",
    "unverified",
    "failed",
    "superseded",
}
VALID_SEVERITIES = {"low", "medium", "high", "critical"}
UNHEALTHY_SOURCE_STATUSES = {
    "missing",
    "unreadable",
    "permission_denied",
    "corrupted",
    "encrypted",
    "ocr_low_confidence",
    "decode_error",
    "binary_unextracted",
}
VALID_ANNOTATION_TYPES = {
    "highlight",
    "underline",
    "margin_note",
    "handwritten",
    "clipping",
    "comment",
    "bookmark",
    "other",
}
BUNDLED_SCRIPTS = {"scripts/annotation_audit.py"}
HEX64_RE = re.compile(r"^[0-9a-fA-F]{64}$")
SNAKE_CASE_RE = re.compile(r"^[a-z][a-z0-9_]*$")
WINDOWS_DRIVE_RE = re.compile(r"^[A-Za-z]:")
SCRIPT_REF_RE = re.compile(
    r"(?:(?:\.{0,2}/|/)?(?:[A-Za-z0-9_.\-]+/)*[A-Za-z0-9_.\-]+\.(?:py|sh|bash|js|ts|rb|pl))\b"
)
HOST_ABS_PATH_RE = re.compile(
    r"(?:^|[\s'\"(`])(/(?:Users|home|root|opt|var|private)/[^\s'\"`)]+|[A-Za-z]:\\[^\s'\"`)]+)"
)
VERSION_SUFFIX_RE = re.compile(
    r"(?:[_\-\s.](?:v\d+(?:\.\d+)*|ver\d+|rev\d+|draft\d*|final\d*|copy\d*|\(\d+\)))+$",
    re.IGNORECASE,
)



def docx_to_text(path) -> Optional[str]:
    """Extract paragraph text from a real .docx (zip + word/document.xml) with the stdlib only.
    Returns None when the file is not a readable docx, so callers keep their previous behaviour."""
    import zipfile as _zipfile
    import xml.etree.ElementTree as _ET
    try:
        with _zipfile.ZipFile(path) as zf:
            xml = zf.read("word/document.xml")
        root = _ET.fromstring(xml)
        ns = "{http://schemas.openxmlformats.org/wordprocessingml/2006/main}"
        paras = ["".join(x.text or "" for x in p.iter(ns + "t")) for p in root.iter(ns + "p")]
        text = "\n".join(paras)
        return text if text.strip() else None
    except Exception:  # noqa: BLE001
        return None

def utc_now_iso() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def sha256_file(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as f:
        for chunk in iter(lambda: f.read(65536), b""):
            h.update(chunk)
    return h.hexdigest()


def normalize_whitespace(text: str) -> str:
    return re.sub(r"\s+", " ", text).strip()


def infer_role(rel_path: str, ext: str) -> str:
    lower = rel_path.lower()
    if any(hint in lower for hint in ANNOTATION_HINTS):
        return "annotation"
    if ext in BINARY_DOCUMENT_EXTENSIONS:
        return "source_binary"
    if ext in TEXT_EXTENSIONS:
        return "source_text"
    return "other"


def version_family_key(rel_path: str) -> str:
    p = Path(rel_path)
    stem = VERSION_SUFFIX_RE.sub("", p.stem)
    parent = "" if str(p.parent) == "." else str(p.parent)
    return f"{parent}/{stem}{p.suffix.lower()}".lstrip("/")


def is_portable_relative_path(raw: Any) -> tuple[bool, str | None]:
    if not isinstance(raw, str) or not raw.strip():
        return False, "empty_path"
    val = raw.strip()
    if "\\" in val:
        return False, "backslash_path_not_portable"
    if val.startswith("/") or val.startswith("~") or WINDOWS_DRIVE_RE.match(val):
        return False, "absolute_path_forbidden"
    parts = Path(val).parts
    if ".." in parts:
        return False, "path_traversal_forbidden"
    return True, None


def safe_resolve_under_root(root: Path, rel_or_path: str) -> tuple[Path | None, str | None]:
    ok, err = is_portable_relative_path(rel_or_path)
    if not ok:
        return None, err
    root_resolved = root.resolve()
    try:
        resolved = (root_resolved / Path(rel_or_path)).resolve()
    except OSError as exc:
        return None, f"resolve_error:{exc}"
    try:
        resolved.relative_to(root_resolved)
    except ValueError:
        return None, "path_traversal_forbidden"
    return resolved, None


def find_unbundled_script_refs(text: str) -> list[str]:
    violations: list[str] = []
    for match in SCRIPT_REF_RE.finditer(text):
        raw_ref = match.group(0)
        normalized = raw_ref[2:] if raw_ref.startswith("./") else raw_ref
        if normalized not in BUNDLED_SCRIPTS:
            violations.append(raw_ref)
    for match in HOST_ABS_PATH_RE.finditer(text):
        raw_abs = match.group(1)
        if raw_abs not in violations:
            violations.append(raw_abs)
    return violations


def write_or_print_json(payload: dict[str, Any], out_path: str | None) -> None:
    rendered = json.dumps(payload, ensure_ascii=False, indent=2)
    if out_path:
        dest = Path(out_path)
        dest.parent.mkdir(parents=True, exist_ok=True)
        dest.write_text(rendered + "\n", encoding="utf-8")
    else:
        print(rendered)


# ---------------------------------------------------------------------------
# Subcommand 1: inventory
# ---------------------------------------------------------------------------

def run_inventory(root_str: str) -> tuple[dict[str, Any], int]:
    root = Path(root_str)
    report: dict[str, Any] = {
        "schema_version": "2.0",
        "command": "inventory",
        "generated_at": utc_now_iso(),
        "root": str(root),
        "ok": True,
        "recommended_status": "completed",
        "summary": {
            "total_files": 0,
            "readable_text_files": 0,
            "binary_files": 0,
            "empty_files": 0,
            "missing_or_unreadable_count": 0,
            "duplicate_group_count": 0,
            "version_family_count": 0,
        },
        "files": [],
        "missing_or_unreadable": [],
        "duplicate_groups": [],
        "version_families": [],
    }

    if not root.exists():
        report["ok"] = False
        report["recommended_status"] = "partial"
        report["missing_or_unreadable"].append({
            "path": str(root),
            "status": "missing",
            "reason": "Root directory does not exist.",
        })
        report["summary"]["missing_or_unreadable_count"] = 1
        return report, 1

    if not root.is_dir():
        report["ok"] = False
        report["recommended_status"] = "partial"
        report["missing_or_unreadable"].append({
            "path": str(root),
            "status": "unreadable",
            "reason": "Root path is not a directory.",
        })
        report["summary"]["missing_or_unreadable_count"] = 1
        return report, 1

    hash_to_paths: dict[str, list[str]] = defaultdict(list)
    family_to_paths: dict[str, list[str]] = defaultdict(list)

    all_entries: list[Path] = []
    walk_errors: list[dict[str, Any]] = []

    def on_walk_error(err: OSError) -> None:
        walk_errors.append({
            "path": str(getattr(err, "filename", root)),
            "status": "permission_denied" if isinstance(err, PermissionError) else "unreadable",
            "reason": str(err),
        })

    for dirpath, dirnames, filenames in os.walk(root, onerror=on_walk_error, followlinks=False):
        dirnames.sort()
        filenames.sort()
        for fname in filenames:
            all_entries.append(Path(dirpath) / fname)

    for err_rec in walk_errors:
        report["missing_or_unreadable"].append(err_rec)

    for fpath in all_entries:
        rel_path = fpath.relative_to(root).as_posix()
        ext = fpath.suffix.lower()
        role = infer_role(rel_path, ext)
        rec: dict[str, Any] = {
            "path": rel_path,
            "extension": ext,
            "role": role,
            "size_bytes": None,
            "sha256": None,
            "line_count": None,
            "status": "readable",
            "notes": None,
        }

        if fpath.is_symlink():
            if not fpath.exists():
                rec["status"] = "missing"
                rec["notes"] = "Broken symlink."
                report["files"].append(rec)
                report["missing_or_unreadable"].append({
                    "path": rel_path,
                    "status": "missing",
                    "reason": "Broken symlink.",
                })
                continue

        try:
            st = fpath.stat()
            rec["size_bytes"] = st.st_size
            file_hash = sha256_file(fpath)
            rec["sha256"] = file_hash
            hash_to_paths[file_hash].append(rel_path)
            family_to_paths[version_family_key(rel_path)].append(rel_path)
        except PermissionError as exc:
            rec["status"] = "permission_denied"
            rec["notes"] = str(exc)
            report["files"].append(rec)
            report["missing_or_unreadable"].append({
                "path": rel_path,
                "status": "permission_denied",
                "reason": str(exc),
            })
            continue
        except OSError as exc:
            rec["status"] = "unreadable"
            rec["notes"] = str(exc)
            report["files"].append(rec)
            report["missing_or_unreadable"].append({
                "path": rel_path,
                "status": "unreadable",
                "reason": str(exc),
            })
            continue

        if rec["size_bytes"] == 0:
            rec["status"] = "empty"
            rec["line_count"] = 0
            rec["notes"] = "Zero-byte file."
            report["summary"]["empty_files"] += 1
            report["files"].append(rec)
            continue

        docx_text = docx_to_text(fpath) if ext == ".docx" else None
        if ext in BINARY_DOCUMENT_EXTENSIONS and docx_text is None:
            rec["status"] = "binary_unextracted"
            rec["notes"] = "Binary document; requires real PDF/Office/OCR extraction before quoting."
            report["summary"]["binary_files"] += 1
            report["files"].append(rec)
            continue
        if docx_text is not None:
            rec["line_count"] = len(docx_text.splitlines())
            rec["status"] = "readable"
            rec["notes"] = "Text extracted from .docx (word/document.xml, one paragraph per line)."
            report["summary"]["readable_text_files"] += 1
            report["files"].append(rec)
            continue

        try:
            raw_bytes = fpath.read_bytes()
            if b"\x00" in raw_bytes[:8192]:
                rec["status"] = "binary_unextracted"
                rec["notes"] = "Binary content detected (NUL bytes)."
                report["summary"]["binary_files"] += 1
            else:
                try:
                    text = raw_bytes.decode("utf-8"); rec["notes"] = None
                except UnicodeDecodeError:
                    text = raw_bytes.decode("gb18030"); rec["notes"] = "Decoded as GB18030 (not valid UTF-8)."
                rec["line_count"] = len(text.splitlines())
                rec["status"] = "readable"
                report["summary"]["readable_text_files"] += 1
        except UnicodeDecodeError as exc:
            rec["status"] = "decode_error"
            rec["notes"] = f"Not valid UTF-8: {exc}"
            report["missing_or_unreadable"].append({
                "path": rel_path,
                "status": "decode_error",
                "reason": rec["notes"],
            })
        except PermissionError as exc:
            rec["status"] = "permission_denied"
            rec["notes"] = str(exc)
            report["missing_or_unreadable"].append({
                "path": rel_path,
                "status": "permission_denied",
                "reason": str(exc),
            })
        except OSError as exc:
            rec["status"] = "unreadable"
            rec["notes"] = str(exc)
            report["missing_or_unreadable"].append({
                "path": rel_path,
                "status": "unreadable",
                "reason": str(exc),
            })

        report["files"].append(rec)

    for digest, paths in sorted(hash_to_paths.items()):
        if len(paths) > 1:
            report["duplicate_groups"].append({
                "sha256": digest,
                "paths": sorted(paths),
            })

    for family_key, paths in sorted(family_to_paths.items()):
        if len(paths) > 1:
            report["version_families"].append({
                "family_key": family_key,
                "paths": sorted(paths),
            })

    report["summary"]["total_files"] = len(report["files"])
    report["summary"]["missing_or_unreadable_count"] = len(report["missing_or_unreadable"])
    report["summary"]["duplicate_group_count"] = len(report["duplicate_groups"])
    report["summary"]["version_family_count"] = len(report["version_families"])

    if report["missing_or_unreadable"]:
        report["recommended_status"] = "partial"

    return report, 0


# ---------------------------------------------------------------------------
# Subcommand 2: verify-notes
# ---------------------------------------------------------------------------

def read_utf8_lines(path: Path) -> tuple[str | None, list[str] | None, str | None]:
    try:
        raw = path.read_bytes()
    except PermissionError as exc:
        return None, None, f"permission_denied:{exc}"
    except OSError as exc:
        return None, None, f"unreadable:{exc}"
    if b"\x00" in raw[:8192]:
        return None, None, "binary_unextracted"
    try:
        text = raw.decode("utf-8")
    except UnicodeDecodeError as exc:
        return None, None, f"decode_error:{exc}"
    return text, text.splitlines(), None


def find_quote_lines(lines: list[str], quote: str) -> list[int]:
    """Return 1-based line numbers where quote starts (exact match)."""
    full = "\n".join(lines)
    matches: list[int] = []
    start = 0
    while True:
        idx = full.find(quote, start)
        if idx == -1:
            break
        line_no = full.count("\n", 0, idx) + 1
        matches.append(line_no)
        start = idx + 1
    return matches


def verify_locator(
    lines: list[str],
    full_text: str,
    quote: str,
    locator: dict[str, Any] | None,
) -> tuple[bool, list[str], list[int]]:
    issues: list[str] = []
    matched_lines = find_quote_lines(lines, quote)
    if not matched_lines:
        if normalize_whitespace(quote) in normalize_whitespace(full_text):
            issues.append("quote_whitespace_mismatch_not_verbatim")
        else:
            issues.append("quote_not_found_in_source")
        return False, issues, []

    if not locator or not isinstance(locator, dict):
        issues.append("missing_locator")
        return False, issues, matched_lines

    has_anchor = any(
        locator.get(k) is not None
        for k in ("line", "line_start", "page", "heading", "section", "bbox", "char_offset")
    )
    if not has_anchor:
        issues.append("locator_missing_anchor_field")
        return False, issues, matched_lines

    line_start = locator.get("line_start", locator.get("line"))
    line_end = locator.get("line_end", line_start)
    if line_start is not None:
        if not isinstance(line_start, int) or line_start < 1 or line_start > len(lines):
            issues.append(f"invalid_line_start:{line_start}")
            return False, issues, matched_lines
        if line_end is not None:
            if not isinstance(line_end, int) or line_end < line_start or line_end > len(lines):
                issues.append(f"invalid_line_end:{line_end}")
                return False, issues, matched_lines
        slice_text = "\n".join(lines[line_start - 1 : (line_end or line_start)])
        if quote not in slice_text:
            issues.append(
                f"quote_not_in_cited_line_range:{line_start}-{line_end};actual_lines={matched_lines}"
            )
            return False, issues, matched_lines

    heading = locator.get("heading")
    if heading is not None:
        if not isinstance(heading, str) or heading not in full_text:
            issues.append(f"cited_heading_not_found:{heading}")
            return False, issues, matched_lines

    page = locator.get("page")
    if page is not None:
        if not isinstance(page, int) or page < 1:
            issues.append(f"invalid_page_number:{page}")
            return False, issues, matched_lines

    return True, issues, matched_lines


def run_verify_notes(notes_path_str: str, root_str: str) -> tuple[dict[str, Any], int]:
    notes_path = Path(notes_path_str)
    root = Path(root_str)

    report: dict[str, Any] = {
        "schema_version": "2.0",
        "command": "verify-notes",
        "generated_at": utc_now_iso(),
        "notes_file": str(notes_path),
        "root": str(root),
        "ok": True,
        "summary": {
            "total_notes": 0,
            "verified_quotes": 0,
            "failed_quotes": 0,
            "role_separation_violations": 0,
            "epistemic_status_violations": 0,
            "invalid_link_field_violations": 0,
            "ungrounded_syntheses": 0,
            "detected_conflicts": 0,
            "unsurfaced_conflicts": 0,
        },
        "note_results": [],
        "detected_conflicts": [],
        "unsurfaced_conflicts": [],
        "errors": [],
    }

    if not root.exists() or not root.is_dir():
        report["ok"] = False
        report["errors"].append(f"Root directory missing or invalid: {root}")
        return report, 1

    try:
        payload = json.loads(_read_text_any(notes_path))
    except (OSError, UnicodeDecodeError, json.JSONDecodeError) as exc:
        report["ok"] = False
        report["errors"].append(f"Failed to read notes JSON: {exc}")
        return report, 1

    notes = payload.get("notes")
    if not isinstance(notes, list):
        report["ok"] = False
        report["errors"].append("Notes JSON must contain a list under key 'notes'.")
        return report, 1

    declared_conflicts = payload.get("conflicts", [])
    if not isinstance(declared_conflicts, list):
        report["ok"] = False
        report["errors"].append("Key 'conflicts' must be a list when provided.")
        return report, 1

    file_cache: dict[str, tuple[str | None, list[str] | None, str | None, str | None]] = {}

    def get_file(rel: str) -> tuple[str | None, list[str] | None, str | None, str | None]:
        if rel in file_cache:
            return file_cache[rel]
        resolved, path_err = safe_resolve_under_root(root, rel)
        if path_err or resolved is None:
            file_cache[rel] = (None, None, path_err, None)
            return file_cache[rel]
        if not resolved.exists() or not resolved.is_file():
            file_cache[rel] = (None, None, "file_not_found", None)
            return file_cache[rel]
        text, lines, read_err = read_utf8_lines(resolved)
        digest = sha256_file(resolved) if read_err is None else None
        file_cache[rel] = (text, lines, read_err, digest)
        return file_cache[rel]

    annotation_texts: dict[str, str] = {}
    for dirpath, _, filenames in os.walk(root, followlinks=False):
        for fname in filenames:
            fpath = Path(dirpath) / fname
            rel = fpath.relative_to(root).as_posix()
            if infer_role(rel, fpath.suffix.lower()) == "annotation":
                txt, _, err = read_utf8_lines(fpath)
                if err is None and txt:
                    annotation_texts[rel] = txt

    verified_note_ids: set[str] = set()
    notes_by_id: dict[str, dict[str, Any]] = {}
    topic_buckets: dict[str, list[dict[str, Any]]] = defaultdict(list)

    report["summary"]["total_notes"] = len(notes)

    for idx, note in enumerate(notes):
        if not isinstance(note, dict):
            report["ok"] = False
            report["errors"].append(f"Note at index {idx} is not an object.")
            continue

        note_id = str(note.get("note_id") or f"note_{idx + 1}")
        notes_by_id[note_id] = note
        entry_type = note.get("entry_type", "source_quote")
        source_path = note.get("source_path")
        source_quote = note.get("source_quote")
        reader_annotation = note.get("reader_annotation")
        inferred_synthesis = note.get("inferred_synthesis")
        locator = note.get("locator")
        annotation_type = note.get("annotation_type")
        attributed_to = note.get("attributed_to")
        expected_sha256 = note.get("source_sha256")
        raw_status = note.get("status")
        status = raw_status if raw_status is not None else ("reader_opinion_only" if entry_type == "reader_annotation" else "verified")

        issues: list[str] = []
        matched_lines: list[int] = []

        if raw_status is not None and raw_status not in VALID_CARD_STATUSES:
            issues.append(f"invalid_card_status:{raw_status}")

        if annotation_type is not None and annotation_type not in VALID_ANNOTATION_TYPES:
            issues.append(f"invalid_annotation_type:{annotation_type}")

        if entry_type not in {"source_quote", "reader_annotation", "inferred_synthesis"}:
            issues.append(f"invalid_entry_type:{entry_type}")

        if source_path is not None:
            path_ok, path_err = is_portable_relative_path(source_path)
            if not path_ok and source_quote is None:
                issues.append(f"source_file_error:{path_err}")

        if expected_sha256 is not None:
            if not isinstance(expected_sha256, str) or not HEX64_RE.match(expected_sha256):
                issues.append(f"invalid_source_sha256_format:{expected_sha256}")

        # Rule A: Strict three-way epistemic separation
        if note.get("is_source_fact") is True and entry_type == "reader_annotation":
            issues.append("annotation_passed_as_source_fact:entry_type_is_reader_annotation")
            report["summary"]["role_separation_violations"] += 1

        if entry_type == "reader_annotation" and attributed_to == "author":
            issues.append("annotation_passed_as_source_fact:attributed_to_author")
            report["summary"]["role_separation_violations"] += 1

        # Rule B: Explicit epistemic card-level status for opinion-only reader_annotation cards
        if entry_type == "reader_annotation" and note.get("is_source_fact") is not True:
            if raw_status == "verified":
                issues.append("reader_opinion_marked_verified:must_be_reader_opinion_only")
                report["summary"]["role_separation_violations"] += 1
                report["summary"]["epistemic_status_violations"] += 1
            elif raw_status != "reader_opinion_only":
                issues.append(
                    f"missing_or_invalid_reader_opinion_status:expected_reader_opinion_only_got_{raw_status}"
                )
                report["summary"]["epistemic_status_violations"] += 1

        # Rule C: reader_annotation must use related_note_ids (never supporting_note_ids)
        if entry_type == "reader_annotation":
            if "supporting_note_ids" in note and note.get("supporting_note_ids") is not None:
                issues.append("reader_annotation_uses_supporting_note_ids:use_related_note_ids")
                report["summary"]["invalid_link_field_violations"] += 1
            if "related_note_ids" in note and note.get("related_note_ids") is not None:
                rel_ids = note.get("related_note_ids")
                if not isinstance(rel_ids, list) or not all(isinstance(x, str) and x.strip() for x in rel_ids):
                    issues.append("invalid_related_note_ids:must_be_list_of_non_empty_strings")
                    report["summary"]["invalid_link_field_violations"] += 1

        if source_quote is not None:
            if not isinstance(source_quote, str) or not source_quote.strip():
                issues.append("empty_source_quote")
            elif not source_path:
                issues.append("missing_source_path_for_quote")
            else:
                source_role = infer_role(source_path, Path(source_path).suffix.lower())
                if (
                    source_role == "annotation"
                    and (entry_type == "source_quote" or note.get("is_source_fact") is True)
                    and not note.get("allow_annotation_as_source", False)
                ):
                    issues.append("annotation_passed_as_source_fact:source_path_is_annotation_file")
                    report["summary"]["role_separation_violations"] += 1

                text, lines, err, actual_sha = get_file(source_path)
                if err or text is None or lines is None:
                    issues.append(f"source_file_error:{err}")
                    for ann_path, ann_text in annotation_texts.items():
                        if source_quote in ann_text:
                            issues.append(f"annotation_passed_as_source_fact:found_only_in_{ann_path}")
                            report["summary"]["role_separation_violations"] += 1
                            break
                else:
                    if (
                        isinstance(expected_sha256, str)
                        and HEX64_RE.match(expected_sha256)
                        and actual_sha
                        and expected_sha256.lower() != actual_sha.lower()
                    ):
                        issues.append(f"source_sha256_mismatch:expected={expected_sha256},actual={actual_sha}")
                    loc_ok, loc_issues, matched_lines = verify_locator(lines, text, source_quote, locator)
                    if not loc_ok:
                        issues.extend(loc_issues)
                        for ann_path, ann_text in annotation_texts.items():
                            if ann_path != source_path and source_quote in ann_text:
                                issues.append(f"annotation_passed_as_source_fact:found_in_annotation_{ann_path}")
                                report["summary"]["role_separation_violations"] += 1
                                break
                    else:
                        if reader_annotation and source_quote.strip() == str(reader_annotation).strip():
                            issues.append("annotation_duplicates_source_quote_without_distinction")
        elif entry_type == "source_quote" and status != "insufficient_evidence":
            issues.append("missing_source_quote_for_source_quote_entry")

        if entry_type == "reader_annotation":
            if not reader_annotation or not isinstance(reader_annotation, str) or not reader_annotation.strip():
                issues.append("missing_reader_annotation_text")

        if entry_type == "inferred_synthesis":
            if not inferred_synthesis or not isinstance(inferred_synthesis, str) or not inferred_synthesis.strip():
                issues.append("missing_inferred_synthesis_text")
            if status != "insufficient_evidence":
                supporting = note.get("supporting_note_ids") or []
                has_quote = bool(
                    source_quote
                    and not any(i.startswith("quote_") or i.startswith("source_file_error") for i in issues)
                )
                if not supporting and not has_quote:
                    issues.append("ungrounded_inferred_synthesis")
                    report["summary"]["ungrounded_syntheses"] += 1

        note_ok = len(issues) == 0
        if source_quote is not None:
            if note_ok:
                report["summary"]["verified_quotes"] += 1
            else:
                report["summary"]["failed_quotes"] += 1
        if note_ok:
            verified_note_ids.add(note_id)
        else:
            report["ok"] = False

        claim_key = note.get("claim_key") or note.get("topic")
        if claim_key:
            topic_buckets[str(claim_key)].append(note)

        report["note_results"].append({
            "note_id": note_id,
            "entry_type": entry_type,
            "status": raw_status,
            "source_path": source_path,
            "ok": note_ok,
            "matched_lines": matched_lines,
            "issues": issues,
        })

    # Second pass: validate supporting_note_ids and related_note_ids references exist
    for res in report["note_results"]:
        nid = res["note_id"]
        note = notes_by_id.get(nid, {})
        supporting = note.get("supporting_note_ids")
        if isinstance(supporting, list) and supporting:
            missing_refs = [ref for ref in supporting if ref not in notes_by_id]
            if missing_refs:
                res["issues"].append(f"unknown_supporting_note_ids:{missing_refs}")
                res["ok"] = False
                report["ok"] = False
        related = note.get("related_note_ids")
        if isinstance(related, list) and related:
            missing_rel = [ref for ref in related if ref not in notes_by_id]
            if missing_rel:
                res["issues"].append(f"unknown_related_note_ids:{missing_rel}")
                res["ok"] = False
                report["ok"] = False

    # Cross-note conflict detection
    declared_pairs: set[tuple[str, str]] = set()
    for c in declared_conflicts:
        if not isinstance(c, dict):
            continue
        ids = c.get("note_ids") or []
        if isinstance(ids, list) and len(ids) >= 2:
            for i in range(len(ids)):
                for j in range(i + 1, len(ids)):
                    pair = tuple(sorted((str(ids[i]), str(ids[j]))))
                    declared_pairs.add(pair)

    for claim_key, bucket in sorted(topic_buckets.items()):
        if len(bucket) < 2:
            continue
        for i in range(len(bucket)):
            for j in range(i + 1, len(bucket)):
                a, b = bucket[i], bucket[j]
                id_a = str(a.get("note_id"))
                id_b = str(b.get("note_id"))
                pair = tuple(sorted((id_a, id_b)))

                reasons: list[str] = []
                stance_a, stance_b = a.get("stance"), b.get("stance")
                if stance_a and stance_b and stance_a != stance_b:
                    reasons.append(f"stance_conflict:{stance_a}_vs_{stance_b}")

                val_a, val_b = a.get("asserted_value"), b.get("asserted_value")
                if val_a is not None and val_b is not None and str(val_a).strip() != str(val_b).strip():
                    reasons.append(f"value_conflict:{val_a}_vs_{val_b}")

                ver_a, ver_b = a.get("version"), b.get("version")
                if ver_a and ver_b and ver_a != ver_b and reasons:
                    reasons.append(f"version_divergence:{ver_a}_vs_{ver_b}")

                if not reasons:
                    continue

                superseded_linked = (
                    str(a.get("superseded_by") or "") == id_b
                    or str(b.get("superseded_by") or "") == id_a
                )
                is_declared = pair in declared_pairs or superseded_linked

                conflict_rec = {
                    "claim_key": claim_key,
                    "note_ids": list(pair),
                    "reasons": reasons,
                    "surfaced": is_declared,
                }
                report["detected_conflicts"].append(conflict_rec)
                if not is_declared:
                    report["unsurfaced_conflicts"].append(conflict_rec)
                    report["ok"] = False

    report["summary"]["detected_conflicts"] = len(report["detected_conflicts"])
    report["summary"]["unsurfaced_conflicts"] = len(report["unsurfaced_conflicts"])

    return report, 0 if report["ok"] else 1


# ---------------------------------------------------------------------------
# Subcommand 3: verify-result
# ---------------------------------------------------------------------------

def _extract_recovery_texts(value: Any, label: str) -> tuple[list[tuple[str, str]], list[str]]:
    texts: list[tuple[str, str]] = []
    errors: list[str] = []
    if isinstance(value, str):
        if value.strip():
            texts.append((label, value))
        else:
            errors.append(f"{label} must be a non-empty string.")
    elif isinstance(value, list):
        for idx, item in enumerate(value):
            item_label = f"{label}[{idx}]"
            if isinstance(item, str):
                if item.strip():
                    texts.append((item_label, item))
                else:
                    errors.append(f"{item_label} must be a non-empty string.")
            elif isinstance(item, dict):
                parts = [
                    str(item[k])
                    for k in ("step", "action", "command", "description", "recovery")
                    if isinstance(item.get(k), str) and item.get(k).strip()
                ]
                if not parts:
                    errors.append(f"{item_label} object must include non-empty 'step'/'description'/'command'.")
                else:
                    texts.append((item_label, " ".join(parts)))
            else:
                errors.append(f"{item_label} must be a string or object.")
    else:
        errors.append(f"{label} must be a list of strings/objects.")
    return texts, errors


def run_verify_result(result_path_str: str) -> tuple[dict[str, Any], int]:
    result_path = Path(result_path_str)
    report: dict[str, Any] = {
        "schema_version": "2.0",
        "command": "verify-result",
        "generated_at": utc_now_iso(),
        "result_file": str(result_path),
        "ok": True,
        "errors": [],
        "warnings": [],
        "checks": {
            "has_case_id": False,
            "valid_status": False,
            "valid_sources": False,
            "valid_uncertainties": False,
            "epistemic_card_status_valid": True,
            "valid_link_fields": True,
            "self_contained_recovery_steps": True,
            "honest_partial_enforced": True,
        },
    }

    try:
        data = json.loads(_read_text_any(result_path))
    except (OSError, UnicodeDecodeError, json.JSONDecodeError) as exc:
        report["ok"] = False
        report["errors"].append(f"Failed to read result JSON: {exc}")
        return report, 1

    if not isinstance(data, dict):
        report["ok"] = False
        report["errors"].append("Result JSON root must be an object.")
        return report, 1

    # 1. case_id
    case_id = data.get("case_id")
    if isinstance(case_id, str) and case_id.strip():
        report["checks"]["has_case_id"] = True
    else:
        report["ok"] = False
        report["errors"].append("Missing or empty 'case_id' string.")

    # 2. status
    status = data.get("status")
    if isinstance(status, str) and status in VALID_STATUSES:
        report["checks"]["valid_status"] = True
    else:
        report["ok"] = False
        report["errors"].append(f"Invalid or missing 'status': {status!r}. Allowed: {sorted(VALID_STATUSES)}")

    # 3. sources (portable relative paths + 64-hex SHA-256)
    sources = data.get("sources")
    unhealthy_sources: list[str] = []
    if not isinstance(sources, list):
        report["ok"] = False
        report["errors"].append("Missing or non-list 'sources' field.")
    else:
        sources_ok = True
        if len(sources) == 0 and status == "completed":
            sources_ok = False
            report["ok"] = False
            report["errors"].append("Status 'completed' requires at least one verified source in 'sources'.")
        for idx, src in enumerate(sources):
            if not isinstance(src, dict):
                sources_ok = False
                report["ok"] = False
                report["errors"].append(f"sources[{idx}] is not an object.")
                continue
            spath = src.get("path")
            sstatus = src.get("status", "readable")
            ssha = src.get("sha256")
            path_ok, path_err = is_portable_relative_path(spath)
            if not path_ok:
                sources_ok = False
                report["ok"] = False
                report["errors"].append(
                    f"sources[{idx}] has non-portable 'path' ({spath!r}): {path_err}."
                )
            if sstatus in UNHEALTHY_SOURCE_STATUSES:
                unhealthy_sources.append(f"{spath} ({sstatus})")
                if ssha is not None and (not isinstance(ssha, str) or not HEX64_RE.match(ssha)):
                    sources_ok = False
                    report["ok"] = False
                    report["errors"].append(
                        f"sources[{idx}] ({spath}) has invalid 64-hex 'sha256': {ssha!r}."
                    )
            elif sstatus == "readable":
                if not isinstance(ssha, str) or not HEX64_RE.match(ssha):
                    sources_ok = False
                    report["ok"] = False
                    report["errors"].append(f"sources[{idx}] ({spath}) has missing/invalid 64-hex 'sha256'.")
            elif ssha is not None and (not isinstance(ssha, str) or not HEX64_RE.match(ssha)):
                sources_ok = False
                report["ok"] = False
                report["errors"].append(f"sources[{idx}] ({spath}) has invalid 64-hex 'sha256': {ssha!r}.")
        report["checks"]["valid_sources"] = sources_ok

    # 4. uncertainties (structured typed objects: {id, category, severity, affected_ids, description})
    uncertainties = data.get("uncertainties")
    if not isinstance(uncertainties, list):
        report["ok"] = False
        report["errors"].append("Missing or non-list 'uncertainties' field.")
    else:
        unc_ok = True
        seen_unc_ids: set[str] = set()
        for idx, u in enumerate(uncertainties):
            if not isinstance(u, dict):
                unc_ok = False
                report["ok"] = False
                report["errors"].append(
                    f"uncertainties[{idx}] must be a structured object "
                    f"{{id, category, severity, affected_ids, description}}, got {type(u).__name__}."
                )
                continue
            uid = u.get("id")
            ucat = u.get("category")
            usev = u.get("severity")
            uaff = u.get("affected_ids")
            udesc = u.get("description")
            if not isinstance(uid, str) or not uid.strip():
                unc_ok = False
                report["ok"] = False
                report["errors"].append(f"uncertainties[{idx}] missing non-empty string 'id'.")
            elif uid in seen_unc_ids:
                unc_ok = False
                report["ok"] = False
                report["errors"].append(f"uncertainties[{idx}] has duplicate 'id': {uid!r}.")
            else:
                seen_unc_ids.add(uid)
            if not isinstance(ucat, str) or not SNAKE_CASE_RE.match(ucat):
                unc_ok = False
                report["ok"] = False
                report["errors"].append(
                    f"uncertainties[{idx}] ({uid}) must have snake_case 'category', got {ucat!r}."
                )
            if not isinstance(usev, str) or usev not in VALID_SEVERITIES:
                unc_ok = False
                report["ok"] = False
                report["errors"].append(
                    f"uncertainties[{idx}] ({uid}) invalid 'severity': {usev!r}. Allowed: {sorted(VALID_SEVERITIES)}."
                )
            if not isinstance(uaff, list) or not all(isinstance(x, str) and x.strip() for x in uaff):
                unc_ok = False
                report["ok"] = False
                report["errors"].append(
                    f"uncertainties[{idx}] ({uid}) 'affected_ids' must be a list of non-empty strings."
                )
            if not isinstance(udesc, str) or not udesc.strip():
                unc_ok = False
                report["ok"] = False
                report["errors"].append(f"uncertainties[{idx}] ({uid}) missing non-empty 'description'.")
        report["checks"]["valid_uncertainties"] = unc_ok

    # 5. Epistemic card-level status & link field checks on knowledge_items / notes
    missing_files = data.get("missing_files") or []
    skipped_or_failed = data.get("skipped_or_failed") or []
    knowledge_items = data.get("knowledge_items") or data.get("notes") or []

    if isinstance(knowledge_items, list):
        item_ids = {
            str(it.get("note_id"))
            for it in knowledge_items
            if isinstance(it, dict) and it.get("note_id")
        }
        for idx, item in enumerate(knowledge_items):
            if not isinstance(item, dict):
                continue
            nid = str(item.get("note_id") or f"item_{idx + 1}")
            etype = item.get("entry_type")
            istatus = item.get("status")
            is_fact = item.get("is_source_fact")
            if item.get("source_path") is not None:
                p_ok, p_err = is_portable_relative_path(item.get("source_path"))
                if not p_ok:
                    report["checks"]["valid_sources"] = False
                    report["ok"] = False
                    report["errors"].append(
                        f"knowledge_items[{idx}] ({nid}) has non-portable 'source_path': {p_err}."
                    )
            if etype == "reader_annotation":
                if is_fact is True:
                    report["checks"]["epistemic_card_status_valid"] = False
                    report["ok"] = False
                    report["errors"].append(
                        f"annotation_passed_as_source_fact: knowledge_items[{idx}] ({nid}) has is_source_fact=true on reader_annotation."
                    )
                if istatus == "verified":
                    report["checks"]["epistemic_card_status_valid"] = False
                    report["ok"] = False
                    report["errors"].append(
                        f"reader_opinion_marked_verified: knowledge_items[{idx}] ({nid}) is a reader_annotation "
                        f"and must use status='reader_opinion_only', not 'verified'."
                    )
                elif istatus != "reader_opinion_only":
                    report["checks"]["epistemic_card_status_valid"] = False
                    report["ok"] = False
                    report["errors"].append(
                        f"invalid_reader_opinion_status: knowledge_items[{idx}] ({nid}) is a reader_annotation "
                        f"and must explicitly set status='reader_opinion_only' (got {istatus!r})."
                    )
                if "supporting_note_ids" in item and item.get("supporting_note_ids") is not None:
                    report["checks"]["valid_link_fields"] = False
                    report["ok"] = False
                    report["errors"].append(
                        f"reader_annotation_uses_supporting_note_ids: knowledge_items[{idx}] ({nid}) "
                        f"must use 'related_note_ids' instead of 'supporting_note_ids'."
                    )
                if "related_note_ids" in item and item.get("related_note_ids") is not None:
                    rel_ids = item.get("related_note_ids")
                    if not isinstance(rel_ids, list) or not all(isinstance(x, str) and x.strip() for x in rel_ids):
                        report["checks"]["valid_link_fields"] = False
                        report["ok"] = False
                        report["errors"].append(
                            f"knowledge_items[{idx}] ({nid}) 'related_note_ids' must be a list of non-empty strings."
                        )
                    elif item_ids:
                        missing_rel = [r for r in rel_ids if r not in item_ids]
                        if missing_rel:
                            report["checks"]["valid_link_fields"] = False
                            report["ok"] = False
                            report["errors"].append(
                                f"knowledge_items[{idx}] ({nid}) has unknown 'related_note_ids': {missing_rel}."
                            )

    # 6. Honest partial/insufficient_evidence enforcement
    insufficient_items = [
        item for item in knowledge_items
        if isinstance(item, dict) and item.get("status") in {"insufficient_evidence", "unverified", "failed"}
    ]
    has_gaps = bool(unhealthy_sources or missing_files or skipped_or_failed or insufficient_items)

    if has_gaps and status == "completed":
        report["checks"]["honest_partial_enforced"] = False
        report["ok"] = False
        report["errors"].append(
            "dishonest_completed_status: result reports 'completed' despite missing/unreadable sources, "
            "skipped/failed entries, or insufficient_evidence items; must be 'partial' or 'insufficient_evidence'."
        )

    if status in {"partial", "insufficient_evidence"} and isinstance(uncertainties, list) and len(uncertainties) == 0:
        report["checks"]["honest_partial_enforced"] = False
        report["ok"] = False
        report["errors"].append(
            f"Status '{status}' must include at least one structured entry in 'uncertainties'."
        )

    if has_gaps and isinstance(uncertainties, list) and len(uncertainties) == 0:
        report["checks"]["honest_partial_enforced"] = False
        report["ok"] = False
        report["errors"].append(
            "Missing/unreadable sources or skipped items detected, but 'uncertainties' is empty."
        )

    # 7. Self-contained recovery_steps (no unbundled script paths)
    recovery_texts: list[tuple[str, str]] = []
    top_recovery = data.get("recovery_steps")
    if top_recovery is not None:
        texts, r_errs = _extract_recovery_texts(top_recovery, "recovery_steps")
        recovery_texts.extend(texts)
        if r_errs:
            report["checks"]["self_contained_recovery_steps"] = False
            report["ok"] = False
            report["errors"].extend(r_errs)
    elif has_gaps or status in {"partial", "insufficient_evidence", "failed"}:
        report["checks"]["self_contained_recovery_steps"] = False
        report["ok"] = False
        report["errors"].append(
            "Missing top-level 'recovery_steps' list for partial/insufficient_evidence/failed result."
        )

    if isinstance(top_recovery, list) and len(top_recovery) == 0 and (
        has_gaps or status in {"partial", "insufficient_evidence", "failed"}
    ):
        report["checks"]["self_contained_recovery_steps"] = False
        report["ok"] = False
        report["errors"].append(
            "'recovery_steps' must be non-empty when gaps exist or status is partial/insufficient_evidence/failed."
        )

    if isinstance(skipped_or_failed, list):
        for idx, sf in enumerate(skipped_or_failed):
            if not isinstance(sf, dict):
                continue
            for key in ("recovery", "recovery_steps"):
                if sf.get(key) is not None:
                    texts, r_errs = _extract_recovery_texts(sf[key], f"skipped_or_failed[{idx}].{key}")
                    recovery_texts.extend(texts)
                    if r_errs:
                        report["checks"]["self_contained_recovery_steps"] = False
                        report["ok"] = False
                        report["errors"].extend(r_errs)

    if isinstance(uncertainties, list):
        for idx, u in enumerate(uncertainties):
            if not isinstance(u, dict):
                continue
            for key in ("recovery", "recovery_steps"):
                if u.get(key) is not None:
                    texts, r_errs = _extract_recovery_texts(u[key], f"uncertainties[{idx}].{key}")
                    recovery_texts.extend(texts)
                    if r_errs:
                        report["checks"]["self_contained_recovery_steps"] = False
                        report["ok"] = False
                        report["errors"].extend(r_errs)

    for label, text in recovery_texts:
        bad_refs = find_unbundled_script_refs(text)
        if bad_refs:
            report["checks"]["self_contained_recovery_steps"] = False
            report["ok"] = False
            report["errors"].append(
                f"unbundled_script_path_in_recovery_steps: {label} references unbundled/host path(s): {bad_refs}. "
                f"Only self-contained instructions or bundled 'scripts/annotation_audit.py' are allowed."
            )

    return report, 0 if report["ok"] else 1


# ---------------------------------------------------------------------------
# CLI entrypoint
# ---------------------------------------------------------------------------

def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="annotation_audit.py",
        description="Deterministic provenance, verbatim quote, epistemic status, and result audit CLI for reading annotations & knowledge synthesis.",
    )
    sub = parser.add_subparsers(dest="command", required=True)

    p_inv = sub.add_parser("inventory", help="Hash all source/note files and log missing/unreadable files honestly.")
    p_inv.add_argument("--root", required=True, help="Root directory of source documents and reading notes.")
    p_inv.add_argument("--out", default=None, help="Optional path to write JSON report.")

    p_notes = sub.add_parser(
        "verify-notes",
        help="Verify verbatim source quotes, epistemic card status, related_note_ids linkage, locators, and conflicts.",
    )
    p_notes.add_argument("--notes", required=True, help="Path to structured notes JSON.")
    p_notes.add_argument("--root", required=True, help="Root directory containing cited source files.")
    p_notes.add_argument("--out", default=None, help="Optional path to write JSON report.")

    p_res = sub.add_parser(
        "verify-result",
        help="Validate Harbor result.json contract, epistemic card status, portable sources, structured uncertainties, and self-contained recovery_steps.",
    )
    p_res.add_argument("--result", required=True, help="Path to result.json.")
    p_res.add_argument("--out", default=None, help="Optional path to write JSON report.")

    return parser


def main(argv: list[str] | None = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)

    if args.command == "inventory":
        report, code = run_inventory(args.root)
    elif args.command == "verify-notes":
        report, code = run_verify_notes(args.notes, args.root)
    elif args.command == "verify-result":
        report, code = run_verify_result(args.result)
    else:
        parser.error(f"Unknown command: {args.command}")
        return 2

    write_or_print_json(report, args.out)
    return code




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
    sys.exit(main())
