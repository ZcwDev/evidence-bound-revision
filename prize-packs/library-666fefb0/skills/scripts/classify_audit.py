#!/usr/bin/env python3
"""Contract-friendly, non-blocking-by-default audit CLI for literature & document classification.

Pure Python 3.9+ standard library implementation providing four subcommands:
  1. inventory              Deterministically scan a document root (UTF-8/Chinese safe),
                            compute SHA-256/size/permissions, detect exact duplicates and
                            version candidates, and log unreadable/empty/binary files.
  2. verify-classification  Audit 100% file conservation (zero dropped/duplicated/fabricated),
                            taxonomy conformance, calibrated confidence + rationale + verbatim
                            evidence (with optional line_start/line_end), title-line evidence,
                            unreadable-file honesty, and boundary uncertainty coverage.
  3. verify-result          Audit final result.json contract: case_id, honest status
                            (completed/complete/partial/failed/insufficient_evidence),
                            Harbor-compatible /input/... or relative sources (plain string or
                            object, optional SHA-256 verified when declared), plain-string or
                            object uncertainties, and self-contained recovery_steps.
  4. verification-summary   Assemble both audit runs into a deliverable
                            verification_summary.json (commands, exit codes, error/warning
                            counts, script SHA-256, input/output SHA-256 digests).

Exit behavior (Meta-RSI Law 2):
  - Default mode exits 0 with structured JSON (`ok`, `strict`, `summary`, `errors`, `warnings`).
  - Pass `--strict` to exit 1 whenever `errors` is non-empty (for CI / unit tests).
"""

from __future__ import annotations

import argparse
import hashlib
import json
import os
import re
import stat
import sys
from datetime import datetime, timezone
from pathlib import Path, PurePosixPath
from typing import Any, Dict, List, Optional, Set, Tuple

SHA256_RE = re.compile(r"^[0-9a-f]{64}$")
LINE_LOCATOR_RE = re.compile(r"^(?:[^:\n]+:)?L(\d+)(?:-L?(\d+))?$")
VERSION_SUFFIX_RE = re.compile(
    r"(?:[_\-\.\s]+(?:v\d+(?:\.\d+)?|ver\d+|rev\d+|draft|preprint|arxiv|final|published|accepted|revised|supp|supplement|appendix|copy|dup|副本|\(\d+\)))+$",
    re.IGNORECASE,
)

VALID_RESULT_STATUSES = {"completed", "complete", "partial", "failed", "insufficient_evidence"}
COMPLETED_STATUSES = {"completed", "complete"}
VALID_ASSIGNMENT_STATUSES = {"classified", "needs_review", "unclassified", "unreadable"}
BOUNDARY_LABELS = {"needs_review", "unclassified"}
QUALITATIVE_CONFIDENCE = {"high", "medium", "low"}
PARTIAL_FORCING_CATEGORIES = {
    "unreadable_file",
    "unclassified",
    "ambiguous_boundary",
    "low_confidence",
    "permission_denied",
    "corrupted_file",
    "version_conflict",
}
CONTAINER_DOC_EXTENSIONS = {".pdf", ".docx", ".pptx", ".xlsx"}
BINARY_EXTENSIONS = {
    ".pdf",
    ".png",
    ".jpg",
    ".jpeg",
    ".gif",
    ".webp",
    ".tif",
    ".tiff",
    ".bmp",
    ".zip",
    ".tar",
    ".gz",
    ".7z",
    ".rar",
    ".doc",
    ".docx",
    ".ppt",
    ".pptx",
    ".xls",
    ".xlsx",
    ".h5",
    ".hdf5",
    ".npy",
    ".npz",
    ".parquet",
    ".sqlite",
    ".db",
    ".exe",
    ".bin",
}


def _posix_rel(path: Path, root: Path) -> str:
    return path.relative_to(root).as_posix()


def _is_safe_path_string(value: Any) -> bool:
    """Allow portable relative POSIX paths and safe absolute POSIX paths (/input/..., /app/...).

    Reject backslashes, empty strings, '~', Windows drive prefixes, and '..' traversal segments.
    """
    if not isinstance(value, str) or not value.strip():
        return False
    if "\\" in value or "\x00" in value:
        return False
    if value.startswith("~"):
        return False
    if re.match(r"^[A-Za-z]:", value):
        return False
    parts = PurePosixPath(value).parts
    if not parts:
        return False
    if any(part == ".." for part in parts):
        return False
    return True


def _normalize_rel_candidate(raw: str) -> str:
    cleaned = raw.strip()
    while cleaned.startswith("./"):
        cleaned = cleaned[2:]
    return cleaned


def _resolve_path_against_root(
    raw_path: str,
    root: Path,
    inv_keys: Set[str],
) -> Tuple[Optional[str], Optional[Path], Optional[str]]:
    """Map a relative or absolute (/input/...) path to a canonical inventory key under root."""
    if not _is_safe_path_string(raw_path):
        return None, None, "unsafe_or_invalid_path"

    cleaned = raw_path.strip()
    if not cleaned.startswith("/"):
        rel = _normalize_rel_candidate(cleaned)
        if rel in inv_keys:
            return rel, root / rel, None
        return rel, root / rel, "fabricated_file"

    # Absolute path handling (supports /input/..., /app/..., and absolute paths inside root)
    abs_path = Path(cleaned)
    root_resolved = root.resolve()
    try:
        rel_inside = abs_path.resolve().relative_to(root_resolved).as_posix()
        if rel_inside in inv_keys:
            return rel_inside, root / rel_inside, None
        return rel_inside, abs_path, "fabricated_file"
    except ValueError:
        pass

    if cleaned.startswith("/input/"):
        tail = cleaned[len("/input/") :].lstrip("/")
        if tail in inv_keys:
            return tail, root / tail, None
        prefix = f"{root.name}/"
        if tail.startswith(prefix):
            subtail = tail[len(prefix) :]
            if subtail in inv_keys:
                return subtail, root / subtail, None

    return None, abs_path, "fabricated_file"


def _sha256_file(path: Path) -> Tuple[Optional[str], Optional[int], Optional[str]]:
    hasher = hashlib.sha256()
    size = 0
    try:
        with path.open("rb") as fh:
            while True:
                chunk = fh.read(65536)
                if not chunk:
                    break
                hasher.update(chunk)
                size += len(chunk)
        return hasher.hexdigest(), size, None
    except OSError as exc:
        return None, None, f"{type(exc).__name__}: {exc}"


def _inspect_text_readability(path: Path) -> Tuple[bool, Optional[str], Optional[str], bool]:
    """Return (is_readable_utf8_text, text_content_or_None, reason_if_unreadable, is_container_doc)."""
    ext = path.suffix.lower()
    is_container = ext in CONTAINER_DOC_EXTENSIONS
    try:
        raw = path.read_bytes()
    except OSError as exc:
        return False, None, f"permission_or_io_error: {exc}", False

    if len(raw) == 0:
        return False, None, "empty_file", False

    if is_container:
        return False, None, f"binary_container_document ({ext})", True

    if b"\x00" in raw:
        return False, None, f"binary_file_nul_bytes ({ext or 'no_ext'})", False

    try:
        text = raw.decode("utf-8")
    except UnicodeDecodeError as exc:
        return False, None, f"non_utf8_or_binary ({ext or 'no_ext'}): {exc}", False

    if not text.strip():
        return False, None, "whitespace_only_file", False

    if ext in BINARY_EXTENSIONS:
        return False, None, f"binary_container_extension ({ext})", False

    return True, text, None, False


def _normalize_family_stem(rel_path: str) -> str:
    stem = Path(rel_path).stem
    normalized = VERSION_SUFFIX_RE.sub("", stem).strip(" _-.")
    return (normalized or stem).lower()


def _write_or_print(payload: Dict[str, Any], output_path: Optional[str]) -> None:
    rendered = json.dumps(payload, ensure_ascii=False, indent=2)
    if output_path:
        out = Path(output_path)
        out.parent.mkdir(parents=True, exist_ok=True)
        out.write_text(rendered + "\n", encoding="utf-8")
    print(rendered)


def scan_inventory(root: Path) -> Dict[str, Any]:
    """Deterministically scan root directory for files, duplicates, versions, and unreadable items."""
    files: List[Dict[str, Any]] = []
    unreadable_files: List[Dict[str, Any]] = []
    issues: List[Dict[str, Any]] = []
    by_sha: Dict[str, List[str]] = {}
    by_family: Dict[str, List[Dict[str, Any]]] = {}

    if not root.exists() or not root.is_dir():
        return {
            "ok": False,
            "root": str(root),
            "error": f"Root directory does not exist or is not a directory: {root}",
            "summary": {
                "total_files": 0,
                "readable_text_files": 0,
                "unreadable_files": 0,
                "duplicate_group_count": 0,
                "version_candidate_count": 0,
                "issue_count": 1,
            },
            "files": [],
            "duplicate_groups": [],
            "version_candidates": [],
            "unreadable_files": [],
            "issues": [
                {
                    "type": "missing_root",
                    "path": str(root),
                    "detail": "Root directory not found or not a directory.",
                }
            ],
        }

    def _on_walk_error(err: OSError) -> None:
        issues.append(
            {
                "type": "directory_walk_error",
                "path": str(getattr(err, "filename", "")),
                "detail": str(err),
            }
        )

    all_entries: List[Tuple[str, Path, bool]] = []
    for dirpath, dirnames, filenames in os.walk(root, topdown=True, onerror=_on_walk_error, followlinks=False):
        dirnames.sort()
        filenames.sort()
        cur_dir = Path(dirpath)

        kept_dirs: List[str] = []
        for dname in dirnames:
            dpath = cur_dir / dname
            if dpath.is_symlink():
                rel = _posix_rel(dpath, root)
                issues.append(
                    {
                        "type": "symlink_skipped",
                        "path": rel,
                        "detail": "Symlinked directory skipped for path safety.",
                    }
                )
            else:
                kept_dirs.append(dname)
        dirnames[:] = kept_dirs

        for fname in filenames:
            fpath = cur_dir / fname
            rel = _posix_rel(fpath, root)
            all_entries.append((rel, fpath, fpath.is_symlink()))

    all_entries.sort(key=lambda item: item[0])

    for rel, fpath, is_link in all_entries:
        if is_link:
            issues.append(
                {
                    "type": "symlink_skipped",
                    "path": rel,
                    "detail": "Symlinked file skipped for path safety.",
                }
            )
            unreadable_files.append(
                {
                    "path": rel,
                    "reason": "symlink_skipped",
                    "sha256": None,
                    "size_bytes": None,
                }
            )
            continue

        try:
            st = fpath.lstat()
            mode_str = oct(stat.S_IMODE(st.st_mode))
        except OSError as exc:
            mode_str = None
            issues.append({"type": "stat_error", "path": rel, "detail": str(exc)})

        sha256, size_bytes, hash_err = _sha256_file(fpath)
        if hash_err is not None:
            record = {
                "path": rel,
                "extension": fpath.suffix.lower(),
                "size_bytes": None,
                "sha256": None,
                "mode": mode_str,
                "readable_text": False,
                "is_container_document": False,
                "line_count": None,
                "unreadable_reason": hash_err,
            }
            files.append(record)
            unreadable_files.append(
                {
                    "path": rel,
                    "reason": hash_err,
                    "sha256": None,
                    "size_bytes": None,
                }
            )
            issues.append({"type": "unreadable_file", "path": rel, "detail": hash_err})
            continue

        is_text, text_content, unreadable_reason, is_container = _inspect_text_readability(fpath)
        line_count = len(text_content.splitlines()) if (is_text and text_content is not None) else None

        record = {
            "path": rel,
            "extension": fpath.suffix.lower(),
            "size_bytes": size_bytes,
            "sha256": sha256,
            "mode": mode_str,
            "readable_text": is_text,
            "is_container_document": is_container,
            "line_count": line_count,
            "unreadable_reason": unreadable_reason,
        }
        files.append(record)

        if sha256:
            by_sha.setdefault(sha256, []).append(rel)

        family = _normalize_family_stem(rel)
        by_family.setdefault(family, []).append({"path": rel, "sha256": sha256})

        if not is_text:
            unreadable_files.append(
                {
                    "path": rel,
                    "reason": unreadable_reason or "unreadable",
                    "sha256": sha256,
                    "size_bytes": size_bytes,
                }
            )
            issues.append(
                {
                    "type": "unreadable_or_binary_file",
                    "path": rel,
                    "detail": unreadable_reason or "File is not readable UTF-8 text.",
                }
            )

    duplicate_groups = [
        {"sha256": digest, "count": len(paths), "paths": sorted(paths)}
        for digest, paths in sorted(by_sha.items())
        if len(paths) > 1
    ]

    version_candidates = []
    for family, members in sorted(by_family.items()):
        distinct_hashes = {m["sha256"] for m in members if m["sha256"]}
        if len(members) > 1 and len(distinct_hashes) > 1:
            version_candidates.append(
                {
                    "family_stem": family,
                    "distinct_hashes": len(distinct_hashes),
                    "paths": [m["path"] for m in sorted(members, key=lambda x: x["path"])],
                }
            )

    readable_count = sum(1 for f in files if f["readable_text"])
    return {
        "ok": True,
        "root": str(root),
        "summary": {
            "total_files": len(files),
            "readable_text_files": readable_count,
            "unreadable_files": len(unreadable_files),
            "duplicate_group_count": len(duplicate_groups),
            "version_candidate_count": len(version_candidates),
            "issue_count": len(issues),
        },
        "files": files,
        "duplicate_groups": duplicate_groups,
        "version_candidates": version_candidates,
        "unreadable_files": unreadable_files,
        "issues": issues,
    }


def _extract_label_set(raw: Any) -> Set[str]:
    labels: Set[str] = set()
    if isinstance(raw, list):
        for item in raw:
            if isinstance(item, str) and item.strip():
                labels.add(item.strip())
            elif isinstance(item, dict):
                val = item.get("id") or item.get("name") or item.get("label")
                if isinstance(val, str) and val.strip():
                    labels.add(val.strip())
    elif isinstance(raw, dict):
        for key in raw.keys():
            if isinstance(key, str) and key.strip():
                labels.add(key.strip())
    return labels


def _load_taxonomy(taxonomy_path: Path) -> Tuple[Optional[Dict[str, Any]], List[Dict[str, Any]]]:
    if not taxonomy_path.exists():
        return None, [{"code": "missing_taxonomy", "detail": f"Taxonomy file not found: {taxonomy_path}"}]
    try:
        data = json.loads(_read_text_any(taxonomy_path))
    except Exception as exc:
        return None, [{"code": "invalid_taxonomy_json", "detail": str(exc)}]

    if not isinstance(data, dict):
        return None, [{"code": "invalid_taxonomy_schema", "detail": "Taxonomy JSON must be an object."}]

    primary = _extract_label_set(
        data.get("primary_labels")
        or data.get("categories")
        or data.get("labels")
        or data.get("allowed_labels")
    )
    secondary = _extract_label_set(data.get("secondary_labels") or data.get("tags"))
    boundary = _extract_label_set(data.get("boundary_labels") or data.get("allow_boundary_labels"))
    if not boundary:
        boundary = set(BOUNDARY_LABELS)

    if not primary:
        return None, [
            {
                "code": "empty_taxonomy",
                "detail": "Taxonomy must declare at least one label in 'primary_labels' (or 'categories'/'labels').",
            }
        ]

    return {
        "primary_labels": primary,
        "secondary_labels": secondary,
        "boundary_labels": boundary,
        "allow_multi_label": bool(data.get("allow_multi_label", True)),
    }, []


def _verify_quote_in_text(
    text: str,
    quote: Any,
    locator: Optional[str],
    line_start: Any = None,
    line_end: Any = None,
) -> Tuple[bool, Optional[str]]:
    if not isinstance(quote, str) or not quote.strip():
        return False, "Evidence quote must be a non-empty string."

    lines = text.splitlines()
    if line_start is not None or line_end is not None:
        if not isinstance(line_start, int) or isinstance(line_start, bool):
            return False, f"line_start must be an integer, got {line_start!r}."
        end_val = line_start if line_end is None else line_end
        if not isinstance(end_val, int) or isinstance(end_val, bool):
            return False, f"line_end must be an integer, got {end_val!r}."
        if line_start < 1 or end_val < line_start or end_val > len(lines):
            return False, f"line_start/line_end ({line_start}-{end_val}) out of bounds for {len(lines)} lines."
        window = "\n".join(lines[line_start - 1 : end_val])
        if quote in window:
            return True, None
        return False, f"Verbatim quote not found within lines L{line_start}-L{end_val}."

    if locator and isinstance(locator, str):
        match = LINE_LOCATOR_RE.match(locator.strip())
        if match:
            start = int(match.group(1))
            end = int(match.group(2)) if match.group(2) else start
            if start < 1 or end < start or end > len(lines):
                return False, f"Locator '{locator}' is out of bounds for file with {len(lines)} lines."
            window = "\n".join(lines[start - 1 : end])
            if quote in window:
                return True, None
            return False, f"Verbatim quote not found within locator {locator}."

    if quote in text:
        return True, None
    return False, "Verbatim quote not found anywhere in source file."


QUOTED_SEGMENT_RE = re.compile(r"[“\"「『](.+?)[”\"」』]")
LOCATOR_HINT_RE = re.compile(r"L\d+(?:-L?\d+)?")


def _extract_title_evidence(title_source: Any) -> Tuple[Optional[str], Optional[str], Optional[int], Optional[int]]:
    """Return (quote, locator, line_start, line_end) from an object or string title_source."""
    quote: Optional[str] = None
    locator: Optional[str] = None
    line_start: Optional[int] = None
    line_end: Optional[int] = None

    if isinstance(title_source, dict):
        raw_quote = title_source.get("quote")
        if isinstance(raw_quote, str) and raw_quote.strip():
            quote = raw_quote
        raw_locator = title_source.get("locator")
        if isinstance(raw_locator, str) and raw_locator.strip():
            locator = raw_locator.strip()
        raw_start = title_source.get("line_start")
        raw_end = title_source.get("line_end")
        if isinstance(raw_start, int) and not isinstance(raw_start, bool):
            line_start = raw_start
        if isinstance(raw_end, int) and not isinstance(raw_end, bool):
            line_end = raw_end
        if locator is None and line_start is not None:
            locator = f"L{line_start}" + (f"-L{line_end}" if line_end and line_end != line_start else "")
    elif isinstance(title_source, str):
        match = QUOTED_SEGMENT_RE.search(title_source)
        if match:
            quote = match.group(1)
        loc_match = LOCATOR_HINT_RE.search(title_source)
        if loc_match:
            locator = loc_match.group(0)

    return quote, locator, line_start, line_end


def _evidence_policy_findings(
    item: Dict[str, Any],
    rel_path: str,
    inv_entry: Dict[str, Any],
    evidence: Any,
    file_text: Optional[str],
) -> Tuple[List[Dict[str, Any]], List[Dict[str, Any]]]:
    """Advisory checks for the L1-title + L2-body evidence policy and title_source shape.

    Count/coverage issues are warnings so native Harbor contracts never block.
    A title quote that is present but not found in the source is a hard error
    (fabricated citation), matching Law 5.
    """
    errors: List[Dict[str, Any]] = []
    warnings: List[Dict[str, Any]] = []

    line_count = inv_entry.get("line_count") or 0
    ev_list = evidence if isinstance(evidence, list) else []
    valid_ev = [
        ev for ev in ev_list if isinstance(ev, dict) and isinstance(ev.get("quote"), str) and ev["quote"].strip()
    ]

    if line_count >= 2:
        if len(valid_ev) < 2:
            warnings.append(
                {
                    "code": "single_evidence_snippet",
                    "path": rel_path,
                    "evidence_count": len(valid_ev),
                    "detail": "Recommended: at least two evidence snippets (L1 title line + body line) per assignment.",
                }
            )
        has_l1 = any(
            ev.get("line_start") == 1
            or (isinstance(ev.get("locator"), str) and LINE_LOCATOR_RE.match(str(ev.get("locator")).strip()) and int(LINE_LOCATOR_RE.match(str(ev.get("locator")).strip()).group(1)) == 1)
            for ev in valid_ev
        )
        has_body = any(
            (isinstance(ev.get("line_start"), int) and ev.get("line_start") >= 2)
            or (isinstance(ev.get("line_end"), int) and ev.get("line_end") >= 2)
            or (isinstance(ev.get("locator"), str) and LINE_LOCATOR_RE.match(str(ev.get("locator")).strip()) and int(LINE_LOCATOR_RE.match(str(ev.get("locator")).strip()).group(2) or LINE_LOCATOR_RE.match(str(ev.get("locator")).strip()).group(1)) >= 2)
            for ev in valid_ev
        )
        if valid_ev and not has_l1:
            warnings.append(
                {
                    "code": "missing_title_line_evidence",
                    "path": rel_path,
                    "detail": "Recommended: include a verbatim L1 title-line evidence snippet.",
                }
            )
        if valid_ev and not has_body:
            warnings.append(
                {
                    "code": "missing_body_evidence",
                    "path": rel_path,
                    "detail": "Recommended: include a verbatim body-line evidence snippet.",
                }
            )

    verified_metadata = item.get("verified_metadata")
    if isinstance(verified_metadata, dict):
        title = verified_metadata.get("title")
        if isinstance(title, str) and title.strip():
            title_source = verified_metadata.get("title_source")
            if title_source is None:
                warnings.append(
                    {
                        "code": "title_source_missing",
                        "path": rel_path,
                        "detail": "verified_metadata.title exists but title_source is absent; add a locator plus verbatim quote.",
                    }
                )
            else:
                quote, locator, l_start, l_end = _extract_title_evidence(title_source)
                if not quote:
                    warnings.append(
                        {
                            "code": "title_source_without_quote",
                            "path": rel_path,
                            "detail": "verified_metadata.title_source must include a verbatim title quote, not only a locator.",
                        }
                    )
                if not locator:
                    warnings.append(
                        {
                            "code": "title_source_without_locator",
                            "path": rel_path,
                            "detail": "verified_metadata.title_source must include a line locator.",
                        }
                    )
                if quote and file_text:
                    ok_q, q_err = _verify_quote_in_text(file_text, quote, locator, l_start, l_end)
                    if not ok_q:
                        errors.append(
                            {
                                "code": "unverified_title_quote",
                                "path": rel_path,
                                "locator": locator,
                                "detail": f"Title quote not found in source: {q_err}",
                            }
                        )

    return errors, warnings


def _sha256_file_hex(path: Path) -> Optional[str]:
    try:
        h = hashlib.sha256()
        with path.open("rb") as fh:
            for chunk in iter(lambda: fh.read(1024 * 1024), b""):
                h.update(chunk)
        return h.hexdigest()
    except OSError:
        return None


def _digest_manifest(paths: List[Path], root: Optional[Path] = None) -> List[Dict[str, Any]]:
    files: List[Path] = []
    for path in paths:
        if path.is_dir():
            files.extend(sorted(p for p in path.rglob("*") if p.is_file() and not p.is_symlink()))
        elif path.is_file() and not path.is_symlink():
            files.append(path)
    manifest: List[Dict[str, Any]] = []
    for path in sorted(set(files)):
        if root is not None:
            try:
                display = path.relative_to(root).as_posix()
            except ValueError:
                display = path.as_posix()
        else:
            display = path.as_posix()
        manifest.append(
            {
                "path": display,
                "sha256": _sha256_file_hex(path),
                "bytes": path.stat().st_size,
            }
        )
    return manifest


def _sanitize_text(value: Any, placeholders: List[Tuple[str, str]]) -> Any:
    if not isinstance(value, str):
        return value
    text = value
    for needle, token in placeholders:
        if needle:
            text = text.replace(needle, token)
    return text


def build_verification_summary(
    classification_audit_path: Path,
    result_audit_path: Path,
    inputs_roots: List[Path],
    output_root: Optional[Path],
    output_artifacts: List[Path],
    placeholders: List[Tuple[str, str]],
    script_path: Path,
    summary_output: Optional[Path] = None,
) -> Dict[str, Any]:
    errors: List[Dict[str, Any]] = []
    warnings: List[Dict[str, Any]] = []
    current_script_sha = _sha256_file_hex(script_path)

    audits: List[Dict[str, Any]] = []
    for name, path in (("classification", classification_audit_path), ("result", result_audit_path)):
        if not path.exists():
            errors.append({"code": "missing_audit_artifact", "audit": name, "detail": f"Audit file not found: {path}"})
            audits.append({"name": name, "artifact": None, "ok": False})
            continue
        try:
            data = json.loads(_read_text_any(path))
        except Exception as exc:
            errors.append({"code": "invalid_audit_artifact", "audit": name, "detail": str(exc)})
            audits.append({"name": name, "artifact": None, "ok": False})
            continue

        raw_errors = data.get("errors") if isinstance(data.get("errors"), list) else []
        raw_warnings = data.get("warnings") if isinstance(data.get("warnings"), list) else []
        summary = data.get("summary") if isinstance(data.get("summary"), dict) else {}
        summary_error_count = summary.get("error_count")
        summary_warning_count = summary.get("warning_count")
        if summary_error_count is not None and summary_error_count != len(raw_errors):
            errors.append(
                {
                    "code": "audit_count_mismatch",
                    "audit": name,
                    "detail": f"summary.error_count={summary_error_count} but errors[] has {len(raw_errors)} entries.",
                }
            )
        if summary_warning_count is not None and summary_warning_count != len(raw_warnings):
            errors.append(
                {
                    "code": "audit_count_mismatch",
                    "audit": name,
                    "detail": f"summary.warning_count={summary_warning_count} but warnings[] has {len(raw_warnings)} entries.",
                }
            )
        audit_script_sha = data.get("script_sha256")
        if isinstance(audit_script_sha, str) and current_script_sha and audit_script_sha != current_script_sha:
            errors.append(
                {
                    "code": "script_sha256_mismatch",
                    "audit": name,
                    "detail": f"Audit script sha256 {audit_script_sha} != current {current_script_sha}.",
                }
            )
        exit_code = data.get("exit_code")
        ok = bool(data.get("ok", False)) and exit_code == 0 and len(raw_errors) == 0
        record = {
            "name": name,
            "command": _sanitize_text(data.get("command"), placeholders),
            "command_argv": [_sanitize_text(a, placeholders) for a in (data.get("command_argv") or [])],
            "exit_code": exit_code,
            "ok": ok,
            "error_count": len(raw_errors),
            "warning_count": len(raw_warnings),
            "error_codes": sorted({e.get("code", "unknown") for e in raw_errors if isinstance(e, dict)}),
            "warning_codes": sorted({w.get("code", "unknown") for w in raw_warnings if isinstance(w, dict)}),
            "summary": summary,
            "audit_output": {
                "sha256": _sha256_file_hex(path),
                "note": "Intermediate audit JSON; regenerate with the command above. It is not part of the delivered set.",
            },
            "script_sha256": audit_script_sha,
        }
        audits.append(record)

    inputs: List[Dict[str, Any]] = []
    for root in inputs_roots:
        if not root.exists() or not root.is_dir():
            errors.append({"code": "missing_inputs_root", "detail": f"Inputs root not found: {root}"})
            continue
        inputs.append(
            {
                "root": _sanitize_text(root.as_posix(), placeholders),
                "files": _digest_manifest([root], root=root),
            }
        )

    outputs = _digest_manifest(output_artifacts, root=output_root)
    if summary_output is not None:
        outputs = [entry for entry in outputs if Path(entry["path"]).as_posix() != Path("verification_summary.json").as_posix()]

    error_total = sum(a.get("error_count", 0) for a in audits)
    warning_total = sum(a.get("warning_count", 0) for a in audits)
    all_exit_zero = all(a.get("exit_code") == 0 for a in audits)
    all_ok = all(a.get("ok") for a in audits)

    summary_payload = {
        "schema_version": "1.0",
        "generated_at": datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
        "artifact": "verification_summary.json",
        "purpose": "Machine-checkable record of the two local audits. This file is a deliverable, not a work log.",
        "path_notation": {
            "tokens": sorted({token for _, token in placeholders}),
            "note": "Commands and roots use these tokens; hashes are computed on the actual delivered bytes.",
        },
        "evidence_policy": {
            "minimum_evidence_per_assignment": 2,
            "required_lines": ["L1 title line, verbatim", "body line, verbatim"],
            "title_source_requires": ["locator", "verbatim quote"],
            "note": "Applied to every assignment; missing pieces surface as warnings, a false title quote is an error.",
        },
        "script": {
            "path": _sanitize_text(script_path.as_posix(), placeholders),
            "sha256": current_script_sha,
        },
        "audits": audits,
        "totals": {
            "error_count": error_total,
            "warning_count": warning_total,
            "all_exit_zero": all_exit_zero,
            "all_ok": all_ok,
        },
        "inputs": inputs,
        "outputs": outputs,
        "outputs_note": "verification_summary.json is excluded from its own digest manifest (self-reference is impossible).",
        "reproduce": [a.get("command") for a in audits if a.get("command")],
        "ok": (not errors) and all_exit_zero and all_ok and error_total == 0 and warning_total == 0,
        "errors": errors,
        "warnings": warnings,
    }
    return summary_payload


def _parse_confidence(value: Any, min_confidence: float) -> Tuple[bool, bool, bool, Optional[str]]:
    """Return (is_valid, is_low_conf, is_high_conf, err_msg)."""
    if value is None:
        return True, False, False, None
    if isinstance(value, bool):
        return False, False, False, "Confidence cannot be a boolean."
    if isinstance(value, (int, float)):
        fval = float(value)
        if fval < 0.0 or fval > 1.0:
            return False, False, False, f"Numeric confidence {fval} must be in [0.0, 1.0]."
        return True, fval < min_confidence, fval >= min_confidence, None
    if isinstance(value, str):
        norm = value.strip().lower()
        if norm in QUALITATIVE_CONFIDENCE:
            return True, norm == "low", norm == "high", None
        try:
            fval = float(norm)
            if 0.0 <= fval <= 1.0:
                return True, fval < min_confidence, fval >= min_confidence, None
        except ValueError:
            pass
        return False, False, False, f"Unrecognized confidence string '{value}'."
    return False, False, False, f"Unsupported confidence type: {type(value).__name__}."


def _collect_uncertainty_coverage(
    top_uncertainties: Any,
    root: Path,
    inv_keys: Set[str],
) -> Tuple[Set[str], List[str], Set[str]]:
    """Return (covered_keys, plain_string_uncertainties, keys_with_candidates)."""
    covered: Set[str] = set()
    plain_strings: List[str] = []
    with_candidates: Set[str] = set()

    if not isinstance(top_uncertainties, list):
        return covered, plain_strings, with_candidates

    for unc in top_uncertainties:
        if isinstance(unc, str) and unc.strip():
            plain_strings.append(unc.strip())
            continue
        if not isinstance(unc, dict):
            continue
        has_cands = isinstance(unc.get("candidate_labels"), list) and len(unc.get("candidate_labels", [])) > 0
        raw_refs: List[str] = []
        aff = unc.get("affected_ids")
        if isinstance(aff, list):
            raw_refs.extend(a.strip() for a in aff if isinstance(a, str) and a.strip())
        for field in ("path", "file", "source_path", "item_id"):
            val = unc.get(field)
            if isinstance(val, str) and val.strip():
                raw_refs.append(val.strip())
        for ref in raw_refs:
            covered.add(ref)
            canon, _, err = _resolve_path_against_root(ref, root, inv_keys)
            if err is None and canon:
                covered.add(canon)
                if has_cands:
                    with_candidates.add(canon)
            if has_cands:
                with_candidates.add(ref)

    return covered, plain_strings, with_candidates


def verify_classification(
    taxonomy_path: Path,
    assignments_path: Path,
    root: Path,
    min_confidence: float = 0.7,
) -> Dict[str, Any]:
    errors: List[Dict[str, Any]] = []
    warnings: List[Dict[str, Any]] = []

    taxonomy, tax_errors = _load_taxonomy(taxonomy_path)
    if tax_errors or taxonomy is None:
        return {"ok": False, "errors": tax_errors, "warnings": warnings, "summary": {}}

    inv = scan_inventory(root)
    if not inv["ok"]:
        return {
            "ok": False,
            "errors": [{"code": "invalid_root", "detail": inv.get("error", "Invalid root directory.")}],
            "warnings": warnings,
            "summary": {},
        }

    if not assignments_path.exists():
        return {
            "ok": False,
            "errors": [{"code": "missing_assignments", "detail": f"Assignments file not found: {assignments_path}"}],
            "warnings": warnings,
            "summary": {},
        }

    try:
        raw_assignments = json.loads(_read_text_any(assignments_path))
    except Exception as exc:
        return {
            "ok": False,
            "errors": [{"code": "invalid_assignments_json", "detail": str(exc)}],
            "warnings": warnings,
            "summary": {},
        }

    if isinstance(raw_assignments, dict):
        items = raw_assignments.get("assignments")
        if items is None:
            items = raw_assignments.get("classifications")
        top_uncertainties = raw_assignments.get("uncertainties", [])
    elif isinstance(raw_assignments, list):
        items = raw_assignments
        top_uncertainties = []
    else:
        items = None
        top_uncertainties = []

    if not isinstance(items, list):
        return {
            "ok": False,
            "errors": [{"code": "invalid_assignments_schema", "detail": "'assignments' must be a list."}],
            "warnings": warnings,
            "summary": {},
        }

    inv_by_path: Dict[str, Dict[str, Any]] = {f["path"]: f for f in inv["files"]}
    inv_keys = set(inv_by_path.keys())
    top_unc_covered, top_unc_strings, unc_with_cands = _collect_uncertainty_coverage(
        top_uncertainties, root, inv_keys
    )

    seen_paths: Set[str] = set()
    assigned_paths: Set[str] = set()

    primary_set: Set[str] = taxonomy["primary_labels"]
    secondary_set: Set[str] = taxonomy["secondary_labels"]
    boundary_set: Set[str] = taxonomy["boundary_labels"]
    allow_multi: bool = taxonomy["allow_multi_label"]

    checked_count = 0
    needs_review_count = 0
    unclassified_count = 0
    unreadable_count = 0

    for idx, item in enumerate(items):
        if not isinstance(item, dict):
            errors.append({"code": "invalid_assignment_item", "index": idx, "detail": "Assignment entry must be an object."})
            continue

        raw_path = item.get("path") or item.get("file") or item.get("source_path")
        if not isinstance(raw_path, str) or not raw_path.strip():
            errors.append(
                {
                    "code": "unsafe_or_invalid_path",
                    "index": idx,
                    "path": raw_path,
                    "detail": "Assignment must specify a non-empty 'path' (or 'file').",
                }
            )
            continue

        rel_path, _, path_err = _resolve_path_against_root(raw_path, root, inv_keys)
        if path_err == "unsafe_or_invalid_path":
            errors.append(
                {
                    "code": "unsafe_or_invalid_path",
                    "index": idx,
                    "path": raw_path,
                    "detail": "Assignment path contains unsafe traversal or invalid characters.",
                }
            )
            continue
        if path_err == "fabricated_file" or rel_path is None:
            errors.append(
                {
                    "code": "fabricated_file",
                    "path": raw_path,
                    "detail": f"Assigned file '{raw_path}' does not exist under root '{root}'.",
                }
            )
            continue

        if rel_path in seen_paths:
            errors.append(
                {
                    "code": "duplicate_assignment",
                    "path": rel_path,
                    "detail": f"File '{rel_path}' is assigned more than once.",
                }
            )
            continue
        seen_paths.add(rel_path)
        assigned_paths.add(rel_path)
        checked_count += 1
        inv_entry = inv_by_path[rel_path]

        # Optional SHA-256 verification (verified strictly when declared)
        claimed_sha = item.get("sha256")
        if claimed_sha is not None:
            if not isinstance(claimed_sha, str) or not SHA256_RE.match(claimed_sha):
                errors.append(
                    {
                        "code": "invalid_sha256_format",
                        "path": rel_path,
                        "detail": f"Invalid sha256 format: {claimed_sha!r}",
                    }
                )
            elif inv_entry["sha256"] and claimed_sha != inv_entry["sha256"]:
                errors.append(
                    {
                        "code": "sha256_mismatch",
                        "path": rel_path,
                        "detail": f"Claimed sha256 {claimed_sha} does not match actual {inv_entry['sha256']}.",
                    }
                )

        # Primary label & status
        primary_label = item.get("primary_label")
        if primary_label is None and "label" in item:
            primary_label = item.get("label")
        if primary_label is None and "category" in item:
            primary_label = item.get("category")

        status = item.get("status")
        if status is None:
            if isinstance(primary_label, str) and primary_label in boundary_set:
                status = primary_label if primary_label in VALID_ASSIGNMENT_STATUSES else "needs_review"
            else:
                status = "classified"

        if status not in VALID_ASSIGNMENT_STATUSES:
            errors.append(
                {
                    "code": "invalid_assignment_status",
                    "path": rel_path,
                    "detail": f"Status '{status}' not in {sorted(VALID_ASSIGNMENT_STATUSES)}.",
                }
            )

        secondary_labels = item.get("secondary_labels")
        if secondary_labels is None:
            secondary_labels = item.get("tags", [])

        if isinstance(primary_label, list):
            errors.append(
                {
                    "code": "primary_label_not_scalar",
                    "path": rel_path,
                    "detail": "primary_label must be a single label string (use secondary_labels for multi-label tags).",
                }
            )
        elif status == "classified":
            if not isinstance(primary_label, str) or not primary_label.strip():
                errors.append(
                    {
                        "code": "missing_primary_label",
                        "path": rel_path,
                        "detail": "Classified item must specify a non-empty primary_label.",
                    }
                )
            elif primary_label not in primary_set:
                errors.append(
                    {
                        "code": "invented_primary_label",
                        "path": rel_path,
                        "label": primary_label,
                        "detail": f"Primary label '{primary_label}' is not in declared taxonomy.",
                    }
                )
        else:
            if primary_label is not None:
                if not isinstance(primary_label, str) or (
                    primary_label not in boundary_set and primary_label not in primary_set
                ):
                    errors.append(
                        {
                            "code": "invented_primary_label",
                            "path": rel_path,
                            "label": primary_label,
                            "detail": f"Label '{primary_label}' is not in declared taxonomy or boundary labels.",
                        }
                    )

        if not isinstance(secondary_labels, list):
            errors.append(
                {
                    "code": "invalid_secondary_labels",
                    "path": rel_path,
                    "detail": "secondary_labels must be a list of strings.",
                }
            )
        else:
            if secondary_labels and not allow_multi:
                errors.append(
                    {
                        "code": "multi_label_disallowed",
                        "path": rel_path,
                        "detail": "Taxonomy disallows multi-label assignments (allow_multi_label=false).",
                    }
                )
            allowed_secondary = secondary_set if secondary_set else primary_set
            seen_sec: Set[str] = set()
            for sec in secondary_labels:
                if not isinstance(sec, str) or not sec.strip():
                    errors.append(
                        {
                            "code": "invalid_secondary_label",
                            "path": rel_path,
                            "detail": f"Invalid secondary label entry: {sec!r}",
                        }
                    )
                    continue
                if sec not in allowed_secondary:
                    errors.append(
                        {
                            "code": "invented_secondary_label",
                            "path": rel_path,
                            "label": sec,
                            "detail": f"Secondary label '{sec}' is not in declared taxonomy.",
                        }
                    )
                if sec == primary_label:
                    errors.append(
                        {
                            "code": "secondary_duplicates_primary",
                            "path": rel_path,
                            "label": sec,
                            "detail": f"Secondary label '{sec}' duplicates primary_label.",
                        }
                    )
                if sec in seen_sec:
                    errors.append(
                        {
                            "code": "duplicate_secondary_label",
                            "path": rel_path,
                            "label": sec,
                            "detail": f"Duplicate secondary label '{sec}'.",
                        }
                    )
                seen_sec.add(sec)

        # Confidence validation
        confidence = item.get("confidence")
        conf_ok, low_conf, high_conf, conf_err = _parse_confidence(confidence, min_confidence)
        if not conf_ok:
            errors.append(
                {
                    "code": "invalid_confidence",
                    "path": rel_path,
                    "confidence": confidence,
                    "detail": conf_err or "Invalid confidence value.",
                }
            )

        # Rationale validation for classified items
        rationale = (
            item.get("rationale")
            or item.get("decision_rule")
            or item.get("justification")
            or item.get("reason")
        )
        has_rationale = isinstance(rationale, str) and bool(rationale.strip())
        if status == "classified" and not has_rationale:
            errors.append(
                {
                    "code": "missing_rationale",
                    "path": rel_path,
                    "detail": "Classified item must include a non-empty 'rationale' (or 'decision_rule'/'justification').",
                }
            )

        # Readability, container extraction, and verbatim evidence verification
        is_readable = bool(inv_entry["readable_text"])
        is_container = bool(inv_entry.get("is_container_document", False))
        evidence = item.get("evidence", [])
        extraction_method = item.get("extraction_method")
        has_extraction = isinstance(extraction_method, str) and bool(extraction_method.strip())
        container_classified_ok = False

        if not is_readable:
            if status == "classified":
                has_ev_quotes = (
                    isinstance(evidence, list)
                    and len(evidence) > 0
                    and all(isinstance(ev, dict) and isinstance(ev.get("quote"), str) and ev["quote"].strip() for ev in evidence)
                )
                if is_container and has_extraction and has_ev_quotes:
                    container_classified_ok = True
                    warnings.append(
                        {
                            "code": "container_document_classified_via_extraction",
                            "path": rel_path,
                            "extraction_method": extraction_method,
                            "detail": (
                                f"Container document '{rel_path}' classified via declared extraction_method "
                                f"'{extraction_method}'; raw UTF-8 substring check skipped."
                            ),
                        }
                    )
                else:
                    unreadable_count += 1
                    errors.append(
                        {
                            "code": "unreadable_claimed_classified",
                            "path": rel_path,
                            "detail": (
                                f"File '{rel_path}' is unreadable/empty/binary ({inv_entry['unreadable_reason']}) "
                                "and cannot be marked 'classified' without verifiable text extraction."
                            ),
                        }
                    )
            else:
                unreadable_count += 1
        else:
            if status == "classified":
                if not isinstance(evidence, list) or len(evidence) == 0:
                    code = "confidence_without_evidence" if (confidence is not None and high_conf) else "missing_evidence"
                    errors.append(
                        {
                            "code": code,
                            "path": rel_path,
                            "detail": (
                                "Classified readable file claims confidence without verbatim content evidence."
                                if code == "confidence_without_evidence"
                                else "Classified readable file must include at least one verbatim content evidence snippet."
                            ),
                        }
                    )
                else:
                    file_text = _read_text_any((root / rel_path))
                    for ev_idx, ev in enumerate(evidence):
                        if not isinstance(ev, dict):
                            errors.append(
                                {
                                    "code": "invalid_evidence_entry",
                                    "path": rel_path,
                                    "detail": f"Evidence[{ev_idx}] must be an object with 'quote' and 'locator'.",
                                }
                            )
                            continue
                        quote = ev.get("quote")
                        locator = ev.get("locator")
                        l_start = ev.get("line_start")
                        l_end = ev.get("line_end")
                        ok_q, q_err = _verify_quote_in_text(file_text, quote, locator, l_start, l_end)
                        if not ok_q:
                            errors.append(
                                {
                                    "code": "unverified_evidence_quote",
                                    "path": rel_path,
                                    "locator": locator,
                                    "detail": q_err,
                                }
                            )
                        elif l_start is None or l_end is None:
                            warnings.append(
                                {
                                    "code": "missing_line_bounds",
                                    "path": rel_path,
                                    "detail": f"Evidence[{ev_idx}] omits integer 'line_start'/'line_end' (recommended for audit precision).",
                                }
                            )
            elif isinstance(evidence, list) and len(evidence) > 0:
                file_text = _read_text_any((root / rel_path))
                for ev in evidence:
                    if isinstance(ev, dict) and ev.get("quote"):
                        ok_q, q_err = _verify_quote_in_text(
                            file_text,
                            ev.get("quote"),
                            ev.get("locator"),
                            ev.get("line_start"),
                            ev.get("line_end"),
                        )
                        if not ok_q:
                            errors.append(
                                {
                                    "code": "unverified_evidence_quote",
                                    "path": rel_path,
                                    "locator": ev.get("locator"),
                                    "detail": q_err,
                                }
                            )

        # L1 title + body evidence policy and verified_metadata.title_source shape
        if is_readable:
            file_text = _read_text_any((root / rel_path))
            policy_errors, policy_warnings = _evidence_policy_findings(
                item, rel_path, inv_entry, evidence, file_text
            )
            errors.extend(policy_errors)
            warnings.extend(policy_warnings)

        # Boundary / low-confidence / ambiguous uncertainty enforcement
        is_ambiguous = bool(item.get("ambiguous", False))
        is_boundary = (
            status in {"needs_review", "unclassified", "unreadable"}
            or (isinstance(primary_label, str) and primary_label in boundary_set)
            or (not is_readable and not container_classified_ok)
        )

        if status == "needs_review" or primary_label == "needs_review":
            needs_review_count += 1
        if status == "unclassified" or primary_label == "unclassified":
            unclassified_count += 1

        if is_boundary or low_conf or is_ambiguous:
            item_uncs = item.get("uncertainties", [])
            has_item_unc = isinstance(item_uncs, list) and len(item_uncs) > 0
            item_id = item.get("id")
            fname = Path(rel_path).name
            has_top_unc = (
                rel_path in top_unc_covered
                or raw_path in top_unc_covered
                or fname in top_unc_covered
                or (isinstance(item_id, str) and item_id in top_unc_covered)
                or any(
                    rel_path in s or fname in s or (isinstance(item_id, str) and item_id in s)
                    for s in top_unc_strings
                )
            )
            if not (has_item_unc or has_top_unc):
                errors.append(
                    {
                        "code": "missing_uncertainty_for_ambiguous_or_boundary_item",
                        "path": rel_path,
                        "detail": (
                            f"Item '{rel_path}' (status={status}, primary_label={primary_label}, "
                            f"confidence={confidence}, ambiguous={is_ambiguous}) must be documented "
                            "in item-level or top-level 'uncertainties'."
                        ),
                    }
                )
            if status == "needs_review":
                has_item_cands = isinstance(item.get("candidate_labels"), list) and len(item.get("candidate_labels", [])) > 0
                if not (has_item_cands or rel_path in unc_with_cands or raw_path in unc_with_cands):
                    warnings.append(
                        {
                            "code": "missing_candidate_labels_for_needs_review",
                            "path": rel_path,
                            "detail": "Recommended to include 'candidate_labels' on needs_review item or its uncertainty entry.",
                        }
                    )

    # 100% file conservation: detect dropped files
    missing_files = sorted(inv_keys - assigned_paths)
    for mpath in missing_files:
        errors.append(
            {
                "code": "dropped_file",
                "path": mpath,
                "detail": f"Source file '{mpath}' under root was omitted from assignments (violates 100% conservation).",
            }
        )

    return {
        "ok": len(errors) == 0,
        "summary": {
            "inventory_file_count": len(inv_by_path),
            "assigned_file_count": checked_count,
            "missing_file_count": len(missing_files),
            "needs_review_count": needs_review_count,
            "unclassified_count": unclassified_count,
            "unreadable_count": unreadable_count,
            "error_count": len(errors),
            "warning_count": len(warnings),
        },
        "errors": errors,
        "warnings": warnings,
    }


def _validate_uncertainty_entry(
    unc: Any,
    idx: int,
    seen_ids: Set[str],
    warnings: List[Dict[str, Any]],
) -> Tuple[List[Dict[str, Any]], Optional[str]]:
    """Accept plain-string OR structured object uncertainties (Law 2)."""
    errs: List[Dict[str, Any]] = []
    partial_trigger: Optional[str] = None

    if isinstance(unc, str):
        if not unc.strip():
            errs.append({"code": "empty_uncertainty_string", "index": idx, "detail": "Plain-string uncertainty cannot be empty."})
        else:
            lowered = unc.lower()
            if any(tok in lowered for tok in ("unreadable", "unclassified", "needs_review", "ambiguous", "corrupt", "missing", "low_confidence")):
                partial_trigger = f"uncertainty_str[{idx}]"
        return errs, partial_trigger

    if not isinstance(unc, dict):
        return [
            {
                "code": "invalid_uncertainty_item",
                "index": idx,
                "detail": "Uncertainty entry must be a non-empty string or an object.",
            }
        ], None

    uid = unc.get("id")
    if uid is not None:
        if not isinstance(uid, str) or not uid.strip():
            errs.append({"code": "invalid_uncertainty_id", "index": idx, "detail": "Uncertainty 'id' must be a non-empty string when provided."})
        elif uid in seen_ids:
            errs.append({"code": "duplicate_uncertainty_id", "index": idx, "id": uid, "detail": f"Duplicate uncertainty id '{uid}'."})
        else:
            seen_ids.add(uid)

    desc = unc.get("description") or unc.get("reason") or unc.get("detail") or unc.get("message")
    if not isinstance(desc, str) or not desc.strip():
        errs.append(
            {
                "code": "missing_uncertainty_description",
                "index": idx,
                "detail": "Uncertainty object must include a non-empty 'description' (or 'reason'/'detail').",
            }
        )

    cat = unc.get("category")
    if isinstance(cat, str) and cat in PARTIAL_FORCING_CATEGORIES:
        partial_trigger = f"uncertainty:{uid or idx}:{cat}"
    elif unc.get("assigned_label") in BOUNDARY_LABELS:
        partial_trigger = f"uncertainty:{uid or idx}:assigned_label={unc.get('assigned_label')}"
    elif isinstance(desc, str) and any(
        tok in desc.lower() for tok in ("unreadable", "unclassified", "needs_review", "ambiguous", "corrupt", "empty")
    ):
        partial_trigger = f"uncertainty:{uid or idx}:boundary"

    if cat is None and unc.get("assigned_label") is None:
        warnings.append(
            {
                "code": "untyped_uncertainty_object",
                "index": idx,
                "detail": "Uncertainty object omits 'category' (optional under native contracts, recommended for structured auditing).",
            }
        )

    return errs, partial_trigger


def verify_result(
    result_path: Path,
    root: Optional[Path] = None,
    min_confidence: float = 0.7,
) -> Dict[str, Any]:
    errors: List[Dict[str, Any]] = []
    warnings: List[Dict[str, Any]] = []

    if not result_path.exists():
        return {
            "ok": False,
            "errors": [{"code": "missing_result", "detail": f"Result file not found: {result_path}"}],
            "warnings": warnings,
            "summary": {},
        }

    try:
        data = json.loads(_read_text_any(result_path))
    except Exception as exc:
        return {
            "ok": False,
            "errors": [{"code": "invalid_result_json", "detail": str(exc)}],
            "warnings": warnings,
            "summary": {},
        }

    if not isinstance(data, dict):
        return {
            "ok": False,
            "errors": [{"code": "invalid_result_schema", "detail": "result.json root must be an object."}],
            "warnings": warnings,
            "summary": {},
        }

    # 1. case_id
    case_id = data.get("case_id")
    if not isinstance(case_id, str) or not case_id.strip():
        errors.append({"code": "missing_case_id", "detail": "result.json must include a non-empty string 'case_id'."})

    # 2. status (accept both 'completed' and 'complete' alongside partial/failed/insufficient_evidence)
    status = data.get("status")
    if status not in VALID_RESULT_STATUSES:
        errors.append(
            {
                "code": "invalid_status",
                "status": status,
                "detail": f"status must be one of {sorted(VALID_RESULT_STATUSES)}.",
            }
        )

    inv_keys: Set[str] = set()
    if root is not None and root.exists() and root.is_dir():
        inv = scan_inventory(root)
        inv_keys = {f["path"] for f in inv.get("files", [])}

    # 3. sources (accept plain strings OR objects, relative OR /input/... or /app/... paths, optional sha256)
    sources = data.get("sources")
    partial_reasons: List[str] = []

    if not isinstance(sources, list):
        errors.append({"code": "missing_sources", "detail": "result.json must include a 'sources' list."})
    else:
        if len(sources) == 0 and status != "failed":
            errors.append({"code": "empty_sources", "detail": "'sources' cannot be empty unless status is 'failed'."})
        for idx, src in enumerate(sources):
            if isinstance(src, str):
                spath = src
                src_status = "readable"
                ssha = None
            elif isinstance(src, dict):
                spath = src.get("path") or src.get("file") or src.get("source_path") or src.get("source_id")
                src_status = src.get("status", "readable")
                ssha = src.get("sha256")
            else:
                errors.append(
                    {
                        "code": "invalid_source_entry",
                        "index": idx,
                        "detail": "Source entry must be a string path or an object.",
                    }
                )
                continue

            if not _is_safe_path_string(spath):
                errors.append(
                    {
                        "code": "non_portable_source_path",
                        "index": idx,
                        "path": spath,
                        "detail": f"Source path '{spath}' is empty or contains unsafe path traversal.",
                    }
                )
                continue

            if src_status in {"unreadable", "missing", "skipped", "permission_denied"}:
                partial_reasons.append(f"source:{spath}:{src_status}")

            if ssha is not None:
                if not isinstance(ssha, str) or not SHA256_RE.match(ssha):
                    errors.append(
                        {
                            "code": "invalid_source_sha256",
                            "index": idx,
                            "path": spath,
                            "detail": f"Invalid sha256 '{ssha}' for source '{spath}'.",
                        }
                    )
            elif src_status not in {"unreadable", "missing", "skipped", "permission_denied"}:
                warnings.append(
                    {
                        "code": "missing_source_sha256",
                        "index": idx,
                        "path": spath,
                        "detail": f"Source '{spath}' omits optional 'sha256' (non-blocking under Law 2).",
                    }
                )

            if root is not None and src_status not in {"missing", "permission_denied"}:
                if isinstance(spath, str) and spath.startswith("/app/"):
                    continue
                canon, resolved_disk, path_err = _resolve_path_against_root(str(spath), root, inv_keys)
                if path_err is not None:
                    # Allow existing absolute path on disk (e.g., case.json outside corpus root)
                    cand = Path(str(spath))
                    if cand.is_absolute() and cand.exists() and cand.is_file():
                        resolved_disk = cand
                    else:
                        errors.append(
                            {
                                "code": "source_file_not_found",
                                "path": spath,
                                "detail": f"Source '{spath}' not found under root '{root}'.",
                            }
                        )
                        continue
                if resolved_disk is not None and resolved_disk.exists() and isinstance(ssha, str) and SHA256_RE.match(ssha):
                    actual_sha, _, err = _sha256_file(resolved_disk)
                    if err is None and actual_sha != ssha:
                        errors.append(
                            {
                                "code": "source_sha256_mismatch",
                                "path": spath,
                                "detail": f"Source '{spath}' sha256 mismatch: expected {ssha}, actual {actual_sha}.",
                            }
                        )

    # 4. uncertainties (plain string or object)
    uncertainties = data.get("uncertainties")
    if not isinstance(uncertainties, list):
        errors.append({"code": "missing_uncertainties", "detail": "result.json must include an 'uncertainties' list."})
        uncertainties = []
    else:
        seen_unc_ids: Set[str] = set()
        for idx, unc in enumerate(uncertainties):
            u_errs, trigger = _validate_uncertainty_entry(unc, idx, seen_unc_ids, warnings)
            errors.extend(u_errs)
            if trigger:
                partial_reasons.append(trigger)

    # 5. Embedded assignments / classifications inspection
    assignments = data.get("assignments") or data.get("classifications") or []
    seen_embedded_paths: Set[str] = set()
    if isinstance(assignments, list):
        for item in assignments:
            if not isinstance(item, dict):
                continue
            item_path = item.get("path") or item.get("file") or item.get("source_path") or "<unknown>"
            if isinstance(item_path, str) and item_path != "<unknown>":
                if item_path in seen_embedded_paths:
                    errors.append(
                        {
                            "code": "duplicate_assignment",
                            "path": item_path,
                            "detail": f"Duplicate assignment entry for '{item_path}' in result.json.",
                        }
                    )
                seen_embedded_paths.add(item_path)

            item_label = item.get("primary_label") or item.get("label") or item.get("category")
            item_status = item.get("status")
            if item_status is None:
                item_status = item_label if item_label in VALID_ASSIGNMENT_STATUSES else "classified"
            item_conf = item.get("confidence")
            conf_ok, low_conf, _, conf_err = _parse_confidence(item_conf, min_confidence)
            if not conf_ok:
                errors.append(
                    {
                        "code": "invalid_confidence",
                        "path": item_path,
                        "confidence": item_conf,
                        "detail": conf_err or "Invalid confidence value.",
                    }
                )

            if item_status in {"needs_review", "unclassified", "unreadable"}:
                partial_reasons.append(f"assignment:{item_path}:{item_status}")
            elif isinstance(item_label, str) and item_label in BOUNDARY_LABELS:
                partial_reasons.append(f"assignment:{item_path}:label={item_label}")
            elif bool(item.get("ambiguous", False)):
                partial_reasons.append(f"assignment:{item_path}:ambiguous")
            elif low_conf:
                partial_reasons.append(f"assignment:{item_path}:low_confidence={item_conf}")

    for list_key in ("unreadable_files", "skipped", "failed", "unresolved_conflicts"):
        val = data.get(list_key)
        if isinstance(val, list) and len(val) > 0:
            partial_reasons.append(f"{list_key}:count={len(val)}")

    # Honest status enforcement
    if partial_reasons and status in COMPLETED_STATUSES:
        errors.append(
            {
                "code": "dishonest_completed_status",
                "detail": (
                    f"status cannot be '{status}' when unreadable, unclassified, ambiguous, "
                    "low-confidence, skipped, or failed items exist; must be 'partial' (or 'failed'/'insufficient_evidence')."
                ),
                "triggers": sorted(set(partial_reasons)),
            }
        )

    if status in {"partial", "failed", "insufficient_evidence"} and len(uncertainties) == 0:
        errors.append(
            {
                "code": "partial_without_uncertainties",
                "detail": f"status='{status}' requires at least one entry in 'uncertainties'.",
            }
        )

    # Check recovery_steps portability (must not leak internal skill scripts)
    recovery_steps = data.get("recovery_steps", [])
    if isinstance(recovery_steps, list):
        for idx, step in enumerate(recovery_steps):
            text = json.dumps(step, ensure_ascii=False) if not isinstance(step, str) else step
            if "classify_audit.py" in text:
                errors.append(
                    {
                        "code": "non_portable_recovery_step",
                        "index": idx,
                        "detail": "recovery_steps must be self-contained and not reference internal skill scripts.",
                    }
                )

    return {
        "ok": len(errors) == 0,
        "summary": {
            "case_id": case_id,
            "status": status,
            "source_count": len(sources) if isinstance(sources, list) else 0,
            "uncertainty_count": len(uncertainties),
            "partial_trigger_count": len(set(partial_reasons)),
            "error_count": len(errors),
            "warning_count": len(warnings),
        },
        "errors": errors,
        "warnings": warnings,
    }


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="classify_audit.py",
        description="Contract-friendly inventory, classification verification, and result audit CLI (exit 0 default; --strict exits 1 on errors).",
    )
    parser.add_argument(
        "--strict",
        action="store_true",
        dest="strict_global",
        help="Exit non-zero (1) if any errors are detected (default: non-blocking exit 0).",
    )
    sub = parser.add_subparsers(dest="command", required=True)

    p_inv = sub.add_parser("inventory", help="Scan a document directory for SHA-256, duplicates, versions, and unreadable files.")
    p_inv.add_argument("--root", required=True, help="Root directory containing input literature/documents.")
    p_inv.add_argument("--output", help="Optional path to write JSON report.")
    p_inv.add_argument("--strict", action="store_true", dest="strict_sub", help="Exit 1 if root is invalid.")

    p_cls = sub.add_parser(
        "verify-classification",
        help="Audit 100%% file conservation, taxonomy conformance, rationale, verbatim evidence, and boundary uncertainties.",
    )
    p_cls.add_argument("--taxonomy", required=True, help="Path to declared taxonomy JSON.")
    p_cls.add_argument("--assignments", required=True, help="Path to classification assignments JSON.")
    p_cls.add_argument("--root", required=True, help="Root directory of source documents.")
    p_cls.add_argument("--min-confidence", type=float, default=0.7, help="Confidence threshold requiring uncertainty (default: 0.7).")
    p_cls.add_argument("--output", help="Optional path to write JSON report.")
    p_cls.add_argument("--strict", action="store_true", dest="strict_sub", help="Exit 1 if any errors are detected.")

    p_res = sub.add_parser("verify-result", help="Audit final result.json contract and honest partial status.")
    p_res.add_argument("--result", required=True, help="Path to result.json.")
    p_res.add_argument("--root", help="Optional source root directory to cross-check source paths and optional SHA-256.")
    p_res.add_argument("--min-confidence", type=float, default=0.7, help="Confidence threshold triggering partial status (default: 0.7).")
    p_res.add_argument("--output", help="Optional path to write JSON report.")
    p_res.add_argument("--strict", action="store_true", dest="strict_sub", help="Exit 1 if any errors are detected.")

    p_sum = sub.add_parser(
        "verification-summary",
        help="Assemble both audit runs into a deliverable verification_summary.json (0-error evidence, not a work log).",
    )
    p_sum.add_argument("--classification-audit", required=True, help="JSON output of verify-classification.")
    p_sum.add_argument("--result-audit", required=True, help="JSON output of verify-result.")
    p_sum.add_argument("--inputs-root", action="append", default=[], help="Input corpus root to hash (repeatable).")
    p_sum.add_argument("--output-root", help="Root used to render output artifact paths relative.")
    p_sum.add_argument("--output-artifact", action="append", default=[], help="Delivered file or directory to hash (repeatable).")
    p_sum.add_argument("--placeholder", action="append", default=[], help="Sanitize an absolute path: ABS=PATH_TOKEN (repeatable).")
    p_sum.add_argument("--script", help="Audit script to hash (defaults to this file).")
    p_sum.add_argument("--output", required=True, help="Path to write verification_summary.json.")
    p_sum.add_argument("--strict", action="store_true", dest="strict_sub", help="Exit 1 if the summary has errors or a non-zero audit.")

    return parser


def main(argv: Optional[List[str]] = None) -> int:
    parser = build_parser()
    raw_argv = list(sys.argv[1:] if argv is None else argv)
    args = parser.parse_args(raw_argv)
    strict = bool(getattr(args, "strict_global", False) or getattr(args, "strict_sub", False))

    placeholders: List[Tuple[str, str]] = []
    for raw in getattr(args, "placeholder", []) or []:
        if "=" in raw:
            needle, token = raw.split("=", 1)
            if needle:
                placeholders.append((needle, token))
    placeholders.sort(key=lambda pair: len(pair[0]), reverse=True)

    if args.command == "inventory":
        report = scan_inventory(Path(args.root))
    elif args.command == "verify-classification":
        report = verify_classification(
            taxonomy_path=Path(args.taxonomy),
            assignments_path=Path(args.assignments),
            root=Path(args.root),
            min_confidence=args.min_confidence,
        )
    elif args.command == "verify-result":
        report = verify_result(
            result_path=Path(args.result),
            root=Path(args.root) if args.root else None,
            min_confidence=args.min_confidence,
        )
    elif args.command == "verification-summary":
        script_path = Path(args.script).resolve() if args.script else Path(__file__).resolve()
        report = build_verification_summary(
            classification_audit_path=Path(args.classification_audit),
            result_audit_path=Path(args.result_audit),
            inputs_roots=[Path(p) for p in (args.inputs_root or [])],
            output_root=Path(args.output_root) if args.output_root else None,
            output_artifacts=[Path(p) for p in (args.output_artifact or [])],
            placeholders=placeholders,
            script_path=script_path,
            summary_output=Path(args.output),
        )
    else:
        parser.error(f"Unknown command: {args.command}")
        return 2

    exit_code = 1 if strict and not report.get("ok") else 0
    report["strict"] = strict
    report["exit_code"] = exit_code
    report["generated_at"] = datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
    if args.command == "verification-summary":
        filtered_args: List[str] = []
        idx = 0
        while idx < len(raw_argv):
            if raw_argv[idx] == "--placeholder" and idx + 1 < len(raw_argv):
                idx += 2
                continue
            filtered_args.append(str(_sanitize_text(raw_argv[idx], placeholders)))
            idx += 1
        report["command_argv"] = ["python3", "/skills/weekly-skill/scripts/classify_audit.py"] + filtered_args
    else:
        report["command_argv"] = ["python3", "/skills/weekly-skill/scripts/classify_audit.py"] + raw_argv
    report["command"] = " ".join(report["command_argv"])
    report["script_sha256"] = _sha256_file_hex(Path(__file__).resolve())
    _write_or_print(report, args.output)
    if strict and not report["ok"]:
        return 1
    return 0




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
