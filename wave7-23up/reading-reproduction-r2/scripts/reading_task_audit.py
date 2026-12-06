#!/usr/bin/env python3
"""Deterministic 3-gate audit CLI for challenge-da62e8d4 (Paper Reproduction & Method Verification).

Pure Python 3.9+ standard library implementation providing three verification subcommands:
  1. inventory          -- Hash input sources (unified portable relative POSIX paths, 64-hex SHA-256),
                           log missing/unreadable files, and capture environment_snapshot + timestamp_utc.
  2. verify-extraction  -- Verify single-canonical schema (no duplicate comparisons alias), unified source
                           prefixes & SHA-256, locators, verbatim quotes, native numbers + raw_value,
                           exact signed delta & rel_delta_pct + tolerance recomputation, zero cross-source
                           context bleed, conflict surfacing, and evidence-bounded discrepancy attribution.
  3. verify-result      -- Validate case_id, status, environment_snapshot + timestamp_utc, sources[],
                           structured typed uncertainties[], neutral discrepancy_attributions[], and
                           blocking-uncertainty honesty (partial / insufficient_evidence / failed).
"""

from __future__ import annotations

import argparse
from datetime import datetime, timezone
import hashlib
import json
import math
import os
import platform
import re
import sys
from pathlib import Path
from typing import Any

ALLOWED_SOURCE_STATUSES = {"present", "missing", "unreadable", "external_unavailable"}
ALLOWED_RESULT_STATUSES = {"complete", "partial", "insufficient_evidence", "failed"}
ALLOWED_VERDICTS = {
    "reproducible",
    "partially_reproducible",
    "not_reproducible",
    "insufficient_evidence",
}
ALLOWED_UNCERTAINTY_CATEGORIES = {
    "missing_source",
    "unreadable_source",
    "missing_code",
    "missing_data",
    "missing_hyperparameter",
    "missing_seed",
    "cross_source_conflict",
    "parameter_conflict",
    "metric_discrepancy",
    "environment_mismatch",
    "synthetic_proxy_scope",
    "paper_underspecification",
    "execution_error",
    "other",
}
ALLOWED_SEVERITIES = {"high", "medium", "low"}
ALLOWED_PARAM_PROVENANCE = {"paper_explicit", "code_inferred", "self_configured"}
ALLOWED_CAUSE_CATEGORIES = {
    "environment",
    "data_or_split",
    "implementation",
    "parameter_conflict",
    "paper_underspecification",
    "synthetic_proxy_scope",
    "undetermined_multi_factor",
}
SPECIFIC_CAUSE_CATEGORIES = ALLOWED_CAUSE_CATEGORIES - {"undetermined_multi_factor"}
ALLOWED_ATTRIBUTION_CONFIDENCE = {
    "verified_direct",
    "plausible_unverified",
    "undetermined",
}
CONFLICT_CATEGORIES = {
    "cross_source_conflict",
    "parameter_conflict",
    "metric_discrepancy",
}
BLOCKING_UNCERTAINTY_CATEGORIES = {
    "missing_source",
    "unreadable_source",
    "missing_code",
    "missing_data",
    "missing_hyperparameter",
    "missing_seed",
    "cross_source_conflict",
    "parameter_conflict",
    "metric_discrepancy",
    "synthetic_proxy_scope",
    "paper_underspecification",
    "execution_error",
}
HEX64_RE = re.compile(r"^[0-9a-f]{64}$")
LINE_RANGE_RE = re.compile(r"^L?(\d+)(?:-L?(\d+))?$")
NUMERIC_STR_RE = re.compile(r"^[+-]?(?:\d+(?:\.\d*)?|\.\d+)(?:[eE][+-]?\d+)?%?$")
PLACEHOLDER_RE = re.compile(r"\b(?:TBD|TODO|FIXME|PLACEHOLDER)\b", re.IGNORECASE)
ISO_UTC_RE = re.compile(
    r"^\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}(?:\.\d+)?(?:Z|\+00:00)$"
)
OVERCLAIM_CAUSAL_RE = re.compile(
    r"\b(?:proves?\s+that|definitely\s+caused\s+by|conclusively\s+caused\s+by|"
    r"solely\s+caused\s+by|certainly\s+caused\s+by|root\s+cause\s+is\s+definitively|"
    r"undoubtedly\s+caused\s+by)\b",
    re.IGNORECASE,
)


def is_native_number(val: Any) -> bool:
    """Return True if val is a JSON int/float (excluding bool and NaN/Inf)."""
    if isinstance(val, bool):
        return False
    if isinstance(val, int):
        return True
    if isinstance(val, float):
        return math.isfinite(val)
    return False


def is_portable_relative_path(path_str: Any, require_dir_prefix: bool = False) -> bool:
    """Check that path_str is a clean POSIX relative path without leading /, \\, drive, or .. segments."""
    if not isinstance(path_str, str) or not path_str.strip():
        return False
    if "\\" in path_str:
        return False
    if path_str.startswith("/") or re.match(r"^[A-Za-z]:", path_str):
        return False
    parts = path_str.split("/")
    if any(p in ("", ".", "..") for p in parts):
        return False
    if require_dir_prefix and len(parts) < 2:
        return False
    return True


def is_valid_iso_utc(val: Any) -> bool:
    """Validate ISO-8601 UTC timestamp string (YYYY-MM-DDTHH:MM:SS[.fff](Z|+00:00))."""
    if not isinstance(val, str) or not ISO_UTC_RE.match(val.strip()):
        return False
    normalized = val.strip()
    if normalized.endswith("Z"):
        normalized = normalized[:-1] + "+00:00"
    try:
        datetime.fromisoformat(normalized)
        return True
    except ValueError:
        return False


def normalize_ws(text: str) -> str:
    return re.sub(r"\s+", " ", text).strip()


def sha256_file(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as fh:
        for chunk in iter(lambda: fh.read(65536), b""):
            h.update(chunk)
    return h.hexdigest()


def parse_line_range(lines_spec: Any) -> tuple[int, int] | None:
    """Parse line locator such as 'L10', 'L10-L15', '10-15', [10, 15], or 10."""
    if isinstance(lines_spec, int) and not isinstance(lines_spec, bool) and lines_spec >= 1:
        return (lines_spec, lines_spec)
    if isinstance(lines_spec, list) and len(lines_spec) == 2:
        a, b = lines_spec
        if (
            isinstance(a, int)
            and isinstance(b, int)
            and not isinstance(a, bool)
            and not isinstance(b, bool)
            and 1 <= a <= b
        ):
            return (a, b)
        return None
    if isinstance(lines_spec, str):
        m = LINE_RANGE_RE.match(lines_spec.strip())
        if not m:
            return None
        start = int(m.group(1))
        end = int(m.group(2)) if m.group(2) else start
        if 1 <= start <= end:
            return (start, end)
    return None


def read_json(path: Path) -> Any:
    with path.open("r", encoding="utf-8") as fh:
        return json.load(fh)


def write_output(payload: dict[str, Any], out_path: str | None) -> None:
    rendered = json.dumps(payload, indent=2, ensure_ascii=False)
    if out_path:
        target = Path(out_path)
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text(rendered + "\n", encoding="utf-8")
    print(rendered)


def collect_environment_snapshot() -> dict[str, Any]:
    return {
        "timestamp_utc": datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
        "python_version": platform.python_version(),
        "python_implementation": platform.python_implementation(),
        "platform": platform.platform(),
        "system": platform.system(),
        "machine": platform.machine(),
    }


def _resolve_source_path(source: dict[str, Any]) -> str | None:
    for key in ("path", "file"):
        val = source.get(key)
        if isinstance(val, str):
            return val
    return None


def _validate_sources_list(
    sources: Any,
    errors: list[str],
    sources_dir: Path | None = None,
    corpus: dict[str, tuple[str, list[str]]] | None = None,
) -> tuple[dict[str, dict[str, Any]], dict[str, tuple[str, list[str]]], list[str]]:
    """Validate sources[] for unique IDs, unified portable relative POSIX prefixes, and SHA-256."""
    source_map: dict[str, dict[str, Any]] = {}
    source_text_by_id: dict[str, tuple[str, list[str]]] = {}
    non_present_ids: list[str] = []

    if not isinstance(sources, list) or not sources:
        errors.append("Top-level 'sources' must be a non-empty list.")
        return source_map, source_text_by_id, non_present_ids

    root_prefixes: set[str] = set()
    for idx, src in enumerate(sources):
        if not isinstance(src, dict):
            errors.append(f"sources[{idx}] must be an object.")
            continue
        sid = src.get("id")
        if not isinstance(sid, str) or not sid.strip():
            errors.append(f"sources[{idx}] missing non-empty string 'id'.")
            continue
        if sid in source_map:
            errors.append(f"Duplicate source id: {sid}")
            continue

        src_path = _resolve_source_path(src)
        if not is_portable_relative_path(src_path, require_dir_prefix=False):
            errors.append(f"sources[{idx}] ({sid}) has non-portable path: {src_path!r}")
            continue
        assert src_path is not None
        if not is_portable_relative_path(src_path, require_dir_prefix=True):
            errors.append(
                f"sources[{idx}] ({sid}) uses bare filename {src_path!r}; must include unified relative directory prefix (e.g., 'sources/{src_path}')."
            )
            continue

        top_prefix = src_path.split("/")[0]
        root_prefixes.add(top_prefix)

        src_status = src.get("status")
        if src_status not in ALLOWED_SOURCE_STATUSES:
            errors.append(
                f"sources[{idx}] ({sid}) must have 'status' in {sorted(ALLOWED_SOURCE_STATUSES)}, got {src_status!r}."
            )
        source_map[sid] = src

        if src_status == "present":
            declared_sha = src.get("sha256")
            if not isinstance(declared_sha, str) or not HEX64_RE.match(declared_sha):
                errors.append(
                    f"sources[{idx}] ({sid}) with status 'present' must include valid 64-hex lowercase 'sha256'."
                )
            if sources_dir is not None:
                candidate = sources_dir / src_path
                if not candidate.exists() or not candidate.is_file():
                    errors.append(
                        f"sources[{idx}] ({sid}) marked 'present' but file not found under sources-dir: {src_path}"
                    )
                else:
                    actual_sha = sha256_file(candidate)
                    if isinstance(declared_sha, str) and HEX64_RE.match(declared_sha) and declared_sha != actual_sha:
                        errors.append(
                            f"sources[{idx}] ({sid}) sha256 mismatch: declared={declared_sha}, actual={actual_sha}"
                        )
                    if corpus is not None and src_path in corpus:
                        source_text_by_id[sid] = corpus[src_path]
        elif src_status in ALLOWED_SOURCE_STATUSES:
            non_present_ids.append(sid)

    if len(root_prefixes) > 1:
        errors.append(
            f"sources[] has mismatched top-level path prefixes {sorted(root_prefixes)}; unify all source paths under one portable relative prefix (e.g., 'sources/...')."
        )

    return source_map, source_text_by_id, non_present_ids


def _check_canonical_comparison_key(data: dict[str, Any], errors: list[str]) -> None:
    """Reject duplicate metric_comparisons vs comparisons alias arrays."""
    has_mc = "metric_comparisons" in data
    has_alias = "comparisons" in data
    if has_mc and has_alias:
        errors.append(
            "Duplicate comparison arrays detected: both 'metric_comparisons' and 'comparisons' are present. "
            "Use single canonical 'metric_comparisons[]' and remove the 'comparisons' alias."
        )
    elif has_alias and not has_mc:
        errors.append(
            "Non-canonical top-level key 'comparisons' found without 'metric_comparisons'. "
            "Use single canonical 'metric_comparisons[]'."
        )


def _validate_discrepancy_attributions(
    attributions: Any,
    out_of_tolerance_ids: set[str],
    errors: list[str],
) -> None:
    """Validate neutral, evidence-bounded discrepancy_attributions[] schema and causal discipline."""
    if attributions is None:
        if out_of_tolerance_ids:
            errors.append(
                f"Missing 'discrepancy_attributions' for out-of-tolerance metric_comparisons: {sorted(out_of_tolerance_ids)}."
            )
        return

    if not isinstance(attributions, list):
        errors.append("'discrepancy_attributions' must be a list when present.")
        return

    seen_aids: set[str] = set()
    covered_ids: set[str] = set()

    for idx, attr in enumerate(attributions):
        if not isinstance(attr, dict):
            errors.append(f"discrepancy_attributions[{idx}] must be an object.")
            continue

        aid = attr.get("id")
        if not isinstance(aid, str) or not aid.strip():
            errors.append(f"discrepancy_attributions[{idx}] missing non-empty string 'id'.")
        elif aid in seen_aids:
            errors.append(f"Duplicate discrepancy_attribution id: {aid}")
        else:
            seen_aids.add(aid)

        aff = attr.get("affected_ids")
        if not isinstance(aff, list) or not aff or not all(isinstance(x, str) and x.strip() for x in aff):
            errors.append(
                f"discrepancy_attributions[{idx}] ({aid}) 'affected_ids' must be a non-empty list of non-empty strings."
            )
        else:
            covered_ids.update(aff)

        cause_cat = attr.get("cause_category")
        if cause_cat not in ALLOWED_CAUSE_CATEGORIES:
            errors.append(
                f"discrepancy_attributions[{idx}] ({aid}) has invalid 'cause_category' {cause_cat!r}; "
                f"expected one of {sorted(ALLOWED_CAUSE_CATEGORIES)}."
            )

        conf = attr.get("confidence")
        if conf not in ALLOWED_ATTRIBUTION_CONFIDENCE:
            errors.append(
                f"discrepancy_attributions[{idx}] ({aid}) has invalid 'confidence' {conf!r}; "
                f"expected one of {sorted(ALLOWED_ATTRIBUTION_CONFIDENCE)}."
            )

        evidence = attr.get("evidence")
        if not isinstance(evidence, str) or not evidence.strip():
            errors.append(f"discrepancy_attributions[{idx}] ({aid}) missing non-empty 'evidence'.")
        elif PLACEHOLDER_RE.search(evidence):
            errors.append(f"discrepancy_attributions[{idx}] ({aid}) 'evidence' contains placeholder text.")

        explanation = attr.get("explanation")
        if not isinstance(explanation, str) or not explanation.strip():
            errors.append(f"discrepancy_attributions[{idx}] ({aid}) missing non-empty 'explanation'.")
        elif PLACEHOLDER_RE.search(explanation):
            errors.append(f"discrepancy_attributions[{idx}] ({aid}) 'explanation' contains placeholder text.")

        cand_causes = attr.get("candidate_causes")
        if cand_causes is not None:
            if not isinstance(cand_causes, list) or not all(c in SPECIFIC_CAUSE_CATEGORIES for c in cand_causes):
                errors.append(
                    f"discrepancy_attributions[{idx}] ({aid}) 'candidate_causes' must be a list of values from {sorted(SPECIFIC_CAUSE_CATEGORIES)}."
                )

        if cause_cat == "undetermined_multi_factor":
            if conf == "verified_direct":
                errors.append(
                    f"discrepancy_attributions[{idx}] ({aid}) cannot combine cause_category='undetermined_multi_factor' with confidence='verified_direct'."
                )
            if not isinstance(cand_causes, list) or len(set(cand_causes)) < 2:
                errors.append(
                    f"discrepancy_attributions[{idx}] ({aid}) with cause_category='undetermined_multi_factor' must list at least 2 distinct 'candidate_causes'."
                )

        is_multi_or_unverified = (
            conf in ("plausible_unverified", "undetermined")
            or cause_cat == "undetermined_multi_factor"
            or (isinstance(cand_causes, list) and len(set(cand_causes)) >= 2)
        )
        if is_multi_or_unverified and isinstance(explanation, str) and OVERCLAIM_CAUSAL_RE.search(explanation):
            errors.append(
                f"discrepancy_attributions[{idx}] ({aid}) overclaims causal certainty in 'explanation' despite non-verified/multi-factor attribution."
            )

    missing_coverage = sorted(out_of_tolerance_ids - covered_ids)
    if missing_coverage:
        errors.append(
            f"Out-of-tolerance metric_comparisons not covered in discrepancy_attributions[].affected_ids: {missing_coverage}."
        )


def cmd_inventory(args: argparse.Namespace) -> int:
    root = Path(args.root)
    if not root.exists() or not root.is_dir():
        payload = {
            "command": "inventory",
            "ok": False,
            "root": str(root),
            "errors": [f"Root directory does not exist or is not a directory: {root}"],
            "files": [],
            "missing": [],
            "unreadable": [],
            "environment_snapshot": collect_environment_snapshot(),
        }
        write_output(payload, args.out)
        return 1

    files_record: list[dict[str, Any]] = []
    unreadable_record: list[dict[str, Any]] = []
    present_rel_paths: set[str] = set()

    for dirpath, dirnames, filenames in os.walk(root, followlinks=False):
        dirnames.sort()
        filenames.sort()
        base = Path(dirpath)
        for name in filenames:
            full_path = base / name
            rel_posix = full_path.relative_to(root).as_posix()
            if full_path.is_symlink():
                unreadable_record.append(
                    {
                        "path": rel_posix,
                        "status": "unreadable",
                        "reason": "symlink_disallowed",
                    }
                )
                continue
            try:
                digest = sha256_file(full_path)
                size_bytes = full_path.stat().st_size
                line_count: int | None = None
                is_utf8 = False
                try:
                    text = full_path.read_text(encoding="utf-8")
                    is_utf8 = True
                    line_count = len(text.splitlines())
                except UnicodeDecodeError:
                    is_utf8 = False
                files_record.append(
                    {
                        "path": rel_posix,
                        "status": "present",
                        "sha256": digest,
                        "size_bytes": size_bytes,
                        "is_utf8_text": is_utf8,
                        "line_count": line_count,
                    }
                )
                present_rel_paths.add(rel_posix)
            except OSError as exc:
                unreadable_record.append(
                    {
                        "path": rel_posix,
                        "status": "unreadable",
                        "reason": str(exc),
                    }
                )

    missing_record: list[dict[str, Any]] = []
    declared_errors: list[str] = []
    if args.declared:
        declared_path = Path(args.declared)
        if not declared_path.exists():
            declared_errors.append(f"Declared manifest not found: {declared_path}")
        else:
            raw_declared = read_json(declared_path)
            expected_paths: list[str] = []
            if isinstance(raw_declared, list):
                expected_paths = [str(x) for x in raw_declared]
            elif isinstance(raw_declared, dict):
                for key in ("expected_files", "required_files", "files"):
                    val = raw_declared.get(key)
                    if isinstance(val, list):
                        for item in val:
                            if isinstance(item, str):
                                expected_paths.append(item)
                            elif isinstance(item, dict) and isinstance(item.get("path"), str):
                                expected_paths.append(item["path"])
                sources_val = raw_declared.get("sources")
                if isinstance(sources_val, list):
                    for item in sources_val:
                        if isinstance(item, dict) and isinstance(item.get("path"), str):
                            expected_paths.append(item["path"])
            for exp in sorted(set(expected_paths)):
                if not is_portable_relative_path(exp):
                    declared_errors.append(f"Declared path is not portable relative: {exp}")
                    continue
                if exp not in present_rel_paths:
                    missing_record.append(
                        {
                            "path": exp,
                            "status": "missing",
                            "reason": "declared_file_not_found_under_root",
                        }
                    )

    has_issues = bool(missing_record or unreadable_record or declared_errors)
    ok = not declared_errors and (not args.strict or not has_issues)

    payload = {
        "command": "inventory",
        "ok": ok,
        "root": root.name,
        "summary": {
            "present_count": len(files_record),
            "missing_count": len(missing_record),
            "unreadable_count": len(unreadable_record),
            "has_missing_or_unreadable": bool(missing_record or unreadable_record),
        },
        "files": files_record,
        "missing": missing_record,
        "unreadable": unreadable_record,
        "errors": declared_errors,
        "environment_snapshot": collect_environment_snapshot(),
    }
    write_output(payload, args.out)
    return 0 if ok else 1


def _load_text_corpus(sources_dir: Path, exclude_file: Path | None = None) -> dict[str, tuple[str, list[str]]]:
    """Load all UTF-8 text files under sources_dir keyed by portable relative path."""
    corpus: dict[str, tuple[str, list[str]]] = {}
    if not sources_dir.exists() or not sources_dir.is_dir():
        return corpus
    excluded_resolved = exclude_file.resolve() if exclude_file is not None else None
    for dirpath, dirnames, filenames in os.walk(sources_dir, followlinks=False):
        dirnames.sort()
        filenames.sort()
        base = Path(dirpath)
        for name in filenames:
            fp = base / name
            if fp.is_symlink():
                continue
            if excluded_resolved is not None and fp.resolve() == excluded_resolved:
                continue
            rel = fp.relative_to(sources_dir).as_posix()
            try:
                text = fp.read_text(encoding="utf-8")
                corpus[rel] = (text, text.splitlines())
            except (UnicodeDecodeError, OSError):
                continue
    return corpus


def _numeric_core_in_text(raw_value: str, text: str) -> bool:
    """Check whether verbatim raw_value (or its whitespace-normalized form) appears in text."""
    if not raw_value:
        return False
    if raw_value in text:
        return True
    norm_raw = normalize_ws(raw_value)
    norm_text = normalize_ws(text)
    if norm_raw in norm_text:
        return True
    stripped = norm_raw.rstrip("%").strip()
    if stripped and stripped in norm_text:
        return True
    return False


def _values_conflict(a: Any, b: Any, tol: float = 1e-9) -> bool:
    if a is None or b is None:
        return False
    if is_native_number(a) and is_native_number(b):
        return not math.isclose(float(a), float(b), rel_tol=tol, abs_tol=tol)
    return normalize_ws(str(a)) != normalize_ws(str(b))


def cmd_verify_extraction(args: argparse.Namespace) -> int:
    result_path = Path(args.result)
    sources_dir = Path(args.sources_dir)
    errors: list[str] = []
    warnings: list[str] = []

    if not result_path.exists():
        errors.append(f"Result file not found: {result_path}")
    if not sources_dir.exists() or not sources_dir.is_dir():
        errors.append(f"Sources directory not found: {sources_dir}")
    if errors:
        payload = {"command": "verify-extraction", "ok": False, "errors": errors, "warnings": warnings}
        write_output(payload, args.out)
        return 1

    try:
        data = read_json(result_path)
    except Exception as exc:
        payload = {
            "command": "verify-extraction",
            "ok": False,
            "errors": [f"Failed to parse result JSON: {exc}"],
            "warnings": warnings,
        }
        write_output(payload, args.out)
        return 1

    if not isinstance(data, dict):
        payload = {
            "command": "verify-extraction",
            "ok": False,
            "errors": ["Result JSON root must be an object."],
            "warnings": warnings,
        }
        write_output(payload, args.out)
        return 1

    # 0. Single-canonical comparison array check
    _check_canonical_comparison_key(data, errors)

    # 1. Validate sources[] with unified portable prefixes and verified SHA-256
    corpus = _load_text_corpus(sources_dir, exclude_file=result_path)
    source_map, source_text_by_id, _ = _validate_sources_list(
        data.get("sources"), errors, sources_dir=sources_dir, corpus=corpus
    )

    # Collect surfaced conflict uncertainties
    uncertainties = data.get("uncertainties", [])
    surfaced_conflict_ids: set[str] = set()
    if isinstance(uncertainties, list):
        for unc in uncertainties:
            if isinstance(unc, dict) and unc.get("category") in CONFLICT_CATEGORIES:
                aff = unc.get("affected_ids")
                if isinstance(aff, list):
                    for aid in aff:
                        if isinstance(aid, str):
                            surfaced_conflict_ids.add(aid)

    def check_item_provenance(
        section_name: str,
        idx: int,
        item: dict[str, Any],
        item_id: str,
        require_quote: bool = True,
    ) -> None:
        sid = item.get("source_id")
        if not isinstance(sid, str) or sid not in source_map:
            errors.append(f"{section_name}[{idx}] ({item_id}) has dangling or missing source_id: {sid!r}")
            return

        src_meta = source_map[sid]
        src_path = _resolve_source_path(src_meta) or ""
        src_status = src_meta.get("status", "present")

        location = item.get("location")
        lines_spec = item.get("lines")
        has_location = isinstance(location, str) and bool(location.strip())
        parsed_lines = parse_line_range(lines_spec) if lines_spec is not None else None
        if lines_spec is not None and parsed_lines is None:
            errors.append(f"{section_name}[{idx}] ({item_id}) has invalid lines locator: {lines_spec!r}")
        if not has_location and parsed_lines is None:
            errors.append(f"{section_name}[{idx}] ({item_id}) must include non-empty 'location' or 'lines' locator.")

        if src_status == "present" and sid in source_text_by_id:
            full_text, text_lines = source_text_by_id[sid]
            norm_full = normalize_ws(full_text)
            window_text = full_text
            if parsed_lines is not None:
                start, end = parsed_lines
                if end > len(text_lines):
                    errors.append(
                        f"{section_name}[{idx}] ({item_id}) lines {start}-{end} exceed source '{sid}' length ({len(text_lines)} lines)."
                    )
                else:
                    window_text = "\n".join(text_lines[start - 1 : end])

            quote = item.get("quote")
            if require_quote:
                if not isinstance(quote, str) or not quote.strip():
                    errors.append(f"{section_name}[{idx}] ({item_id}) missing verbatim 'quote'.")
                else:
                    norm_quote = normalize_ws(quote)
                    norm_window = normalize_ws(window_text)
                    if norm_quote not in norm_window:
                        if parsed_lines is not None and norm_quote in norm_full:
                            errors.append(
                                f"{section_name}[{idx}] ({item_id}) quote exists in '{src_path}' but NOT within cited lines {parsed_lines[0]}-{parsed_lines[1]}."
                            )
                        else:
                            bleed_sources = [
                                other_rel
                                for other_rel, (other_text, _) in corpus.items()
                                if other_rel != src_path and norm_quote in normalize_ws(other_text)
                            ]
                            if bleed_sources:
                                errors.append(
                                    f"{section_name}[{idx}] ({item_id}) cross_source_context_bleed: "
                                    f"quote not found in cited source '{src_path}' but found verbatim in {bleed_sources}."
                                )
                            else:
                                errors.append(
                                    f"{section_name}[{idx}] ({item_id}) quote not found verbatim in cited source '{src_path}'."
                                )

            qualifiers_to_check: list[tuple[str, str]] = []
            for qfield in ("qualifier", "cohort", "dataset_split", "denominator"):
                qval = item.get(qfield)
                if isinstance(qval, str) and len(qval.strip()) >= 4:
                    qualifiers_to_check.append((qfield, qval.strip()))
            ctx_terms = item.get("context_terms")
            if isinstance(ctx_terms, list):
                for term in ctx_terms:
                    if isinstance(term, str) and len(term.strip()) >= 4:
                        qualifiers_to_check.append(("context_terms", term.strip()))

            for qfield, qval in qualifiers_to_check:
                norm_qval = normalize_ws(qval).lower()
                if norm_qval not in norm_full.lower():
                    bleed_sources = [
                        other_rel
                        for other_rel, (other_text, _) in corpus.items()
                        if other_rel != src_path and norm_qval in normalize_ws(other_text).lower()
                    ]
                    if bleed_sources:
                        errors.append(
                            f"{section_name}[{idx}] ({item_id}) cross_source_context_bleed: "
                            f"{qfield}={qval!r} does not appear in cited source '{src_path}' but appears in {bleed_sources}."
                        )

    def check_numeric_and_raw(
        section_name: str,
        idx: int,
        item: dict[str, Any],
        item_id: str,
        val_field: str = "value",
        raw_field: str = "raw_value",
    ) -> None:
        if val_field not in item:
            return
        val = item[val_field]
        if val is None:
            return
        if isinstance(val, bool):
            errors.append(f"{section_name}[{idx}] ({item_id}) '{val_field}' must not be boolean.")
            return
        if isinstance(val, str):
            if NUMERIC_STR_RE.match(val.strip()):
                errors.append(
                    f"{section_name}[{idx}] ({item_id}) '{val_field}' is a stringified number ({val!r}); must be native JSON int/float."
                )
            return
        if is_native_number(val):
            raw_val = item.get(raw_field)
            if not isinstance(raw_val, str) or not raw_val.strip():
                errors.append(
                    f"{section_name}[{idx}] ({item_id}) numeric '{val_field}'={val} requires non-empty verbatim '{raw_field}'."
                )
            else:
                quote = item.get("quote")
                if isinstance(quote, str) and quote.strip():
                    if not _numeric_core_in_text(raw_val, quote):
                        sid = item.get("source_id")
                        src_text = source_text_by_id.get(sid, ("", []))[0] if isinstance(sid, str) else ""
                        if not (src_text and _numeric_core_in_text(raw_val, src_text)):
                            errors.append(
                                f"{section_name}[{idx}] ({item_id}) '{raw_field}'={raw_val!r} not grounded in quote or cited source text."
                            )

    # 2. Validate claims[]
    claims = data.get("claims", [])
    claim_groups: dict[tuple[str, str], list[tuple[str, str, Any]]] = {}
    if not isinstance(claims, list):
        errors.append("claims must be a list when present.")
    else:
        seen_claim_ids: set[str] = set()
        for idx, claim in enumerate(claims):
            if not isinstance(claim, dict):
                errors.append(f"claims[{idx}] must be an object.")
                continue
            cid = str(claim.get("id") or claim.get("claim_id") or f"claim_{idx}")
            if cid in seen_claim_ids:
                errors.append(f"Duplicate claim id: {cid}")
            seen_claim_ids.add(cid)
            check_item_provenance("claims", idx, claim, cid, require_quote=True)
            check_numeric_and_raw("claims", idx, claim, cid, "value", "raw_value")

            measure = claim.get("measure") or claim.get("metric") or claim.get("parameter")
            if isinstance(measure, str) and measure.strip() and "value" in claim and claim["value"] is not None:
                scope = str(claim.get("scope") or claim.get("dataset_split") or "")
                key = (normalize_ws(measure).lower(), normalize_ws(scope).lower())
                sid = str(claim.get("source_id") or "")
                claim_groups.setdefault(key, []).append((cid, sid, claim["value"]))

    # 3. Validate parameters[]
    parameters = data.get("parameters", [])
    param_groups: dict[tuple[str, str], list[tuple[str, str, Any]]] = {}
    if not isinstance(parameters, list):
        errors.append("parameters must be a list when present.")
    else:
        seen_param_ids: set[str] = set()
        for idx, param in enumerate(parameters):
            if not isinstance(param, dict):
                errors.append(f"parameters[{idx}] must be an object.")
                continue
            pid = str(param.get("id") or f"param_{idx}")
            if pid in seen_param_ids:
                errors.append(f"Duplicate parameter id: {pid}")
            seen_param_ids.add(pid)
            prov = param.get("provenance")
            if prov is not None and prov not in ALLOWED_PARAM_PROVENANCE:
                errors.append(
                    f"parameters[{idx}] ({pid}) has invalid provenance {prov!r}; expected one of {sorted(ALLOWED_PARAM_PROVENANCE)}."
                )
            check_item_provenance("parameters", idx, param, pid, require_quote=True)
            check_numeric_and_raw("parameters", idx, param, pid, "value", "raw_value")

            name = param.get("name")
            if isinstance(name, str) and name.strip() and "value" in param and param["value"] is not None:
                scope = str(param.get("scope") or "")
                key = (normalize_ws(name).lower(), normalize_ws(scope).lower())
                sid = str(param.get("source_id") or "")
                param_groups.setdefault(key, []).append((pid, sid, param["value"]))

            if "paper_value" in param and "code_default_value" in param:
                pv, cv = param["paper_value"], param["code_default_value"]
                if _values_conflict(pv, cv) and pid not in surfaced_conflict_ids:
                    errors.append(
                        f"parameters[{idx}] ({pid}) has conflicting paper_value ({pv}) vs code_default_value ({cv}) "
                        f"not surfaced in uncertainties[] with category in {sorted(CONFLICT_CATEGORIES)}."
                    )

    # 4. Validate canonical metric_comparisons[] with exact delta, rel_delta_pct, and tolerance math
    comparisons = data.get("metric_comparisons", [])
    out_of_tolerance_ids: set[str] = set()
    if not isinstance(comparisons, list):
        errors.append("metric_comparisons must be a list when present.")
    else:
        seen_comp_ids: set[str] = set()
        for idx, comp in enumerate(comparisons):
            if not isinstance(comp, dict):
                errors.append(f"metric_comparisons[{idx}] must be an object.")
                continue
            mcid = str(comp.get("id") or f"metric_comp_{idx}")
            if mcid in seen_comp_ids:
                errors.append(f"Duplicate metric_comparison id: {mcid}")
            seen_comp_ids.add(mcid)
            check_item_provenance("metric_comparisons", idx, comp, mcid, require_quote=True)
            check_numeric_and_raw("metric_comparisons", idx, comp, mcid, "paper_value", "paper_raw_value")

            pv = comp.get("paper_value")
            rv = comp.get("reproduced_value")
            abs_tol = comp.get("abs_tol")
            rel_tol = comp.get("rel_tol")

            for fld in ("reproduced_value", "delta", "abs_delta", "abs_diff", "rel_delta_pct", "abs_tol", "rel_tol"):
                fval = comp.get(fld)
                if fval is not None and not is_native_number(fval):
                    errors.append(
                        f"metric_comparisons[{idx}] ({mcid}) '{fld}' must be a native JSON number (got {fval!r})."
                    )

            if is_native_number(pv) and is_native_number(rv):
                pv_f = float(pv)
                rv_f = float(rv)
                expected_delta = rv_f - pv_f
                expected_abs_delta = abs(expected_delta)

                # Signed delta recomputation (required)
                declared_delta = comp.get("delta")
                if declared_delta is None:
                    errors.append(
                        f"metric_comparisons[{idx}] ({mcid}) missing required signed numeric 'delta' (reproduced_value - paper_value = {expected_delta:.6g})."
                    )
                elif is_native_number(declared_delta):
                    if not math.isclose(float(declared_delta), expected_delta, rel_tol=1e-6, abs_tol=1e-6):
                        errors.append(
                            f"metric_comparisons[{idx}] ({mcid}) 'delta' mismatch: declared={declared_delta}, expected {expected_delta:.6g} (reproduced - reported)."
                        )

                # Optional abs_delta / abs_diff verification
                for abs_fld in ("abs_delta", "abs_diff"):
                    if abs_fld in comp and comp[abs_fld] is not None and is_native_number(comp[abs_fld]):
                        if not math.isclose(float(comp[abs_fld]), expected_abs_delta, rel_tol=1e-6, abs_tol=1e-6):
                            errors.append(
                                f"metric_comparisons[{idx}] ({mcid}) '{abs_fld}' mismatch: declared={comp[abs_fld]}, expected {expected_abs_delta:.6g}."
                            )

                # Relative percentage delta recomputation (required)
                if "rel_delta_pct" not in comp:
                    errors.append(
                        f"metric_comparisons[{idx}] ({mcid}) missing required 'rel_delta_pct' field."
                    )
                else:
                    declared_rel_pct = comp.get("rel_delta_pct")
                    if pv_f == 0.0:
                        if declared_rel_pct is not None:
                            errors.append(
                                f"metric_comparisons[{idx}] ({mcid}) 'rel_delta_pct' must be null when paper_value == 0 (got {declared_rel_pct!r})."
                            )
                    else:
                        expected_rel_pct = (expected_delta / abs(pv_f)) * 100.0
                        if not is_native_number(declared_rel_pct):
                            errors.append(
                                f"metric_comparisons[{idx}] ({mcid}) 'rel_delta_pct' must be a native JSON number when paper_value != 0 (expected {expected_rel_pct:.4f})."
                            )
                        elif not math.isclose(float(declared_rel_pct), expected_rel_pct, rel_tol=1e-4, abs_tol=1e-2):
                            errors.append(
                                f"metric_comparisons[{idx}] ({mcid}) 'rel_delta_pct' mismatch: declared={declared_rel_pct}, expected {expected_rel_pct:.4f}%."
                            )

                # Tolerance threshold verification
                if abs_tol is None and rel_tol is None:
                    errors.append(
                        f"metric_comparisons[{idx}] ({mcid}) must pre-declare 'abs_tol' and/or 'rel_tol'."
                    )
                else:
                    a_tol = float(abs_tol) if is_native_number(abs_tol) else 0.0
                    r_tol = float(rel_tol) if is_native_number(rel_tol) else 0.0
                    if a_tol < 0 or r_tol < 0:
                        errors.append(f"metric_comparisons[{idx}] ({mcid}) tolerances must be non-negative.")
                    else:
                        allowed = max(a_tol, r_tol * abs(pv_f))
                        computed_within = expected_abs_delta <= allowed + 1e-12
                        declared_within = comp.get("within_tolerance")
                        if not isinstance(declared_within, bool):
                            errors.append(
                                f"metric_comparisons[{idx}] ({mcid}) must declare boolean 'within_tolerance'."
                            )
                        elif declared_within != computed_within:
                            errors.append(
                                f"metric_comparisons[{idx}] ({mcid}) tolerance mismatch: "
                                f"|{rv} - {pv}| = {expected_abs_delta:.6g} vs allowed {allowed:.6g} -> expected within_tolerance={computed_within}, got {declared_within}."
                            )
                        if not computed_within:
                            out_of_tolerance_ids.add(mcid)
                            if mcid not in surfaced_conflict_ids:
                                errors.append(
                                    f"metric_comparisons[{idx}] ({mcid}) out-of-tolerance discrepancy not surfaced in uncertainties[] "
                                    f"with category in {sorted(CONFLICT_CATEGORIES)}."
                                )

    if not claims and not parameters and not comparisons:
        errors.append("Result must contain at least one extracted item in claims[], parameters[], or metric_comparisons[].")

    # 5. Discrepancy attributions coverage & causal neutrality
    if "discrepancy_attributions" in data or out_of_tolerance_ids:
        _validate_discrepancy_attributions(
            data.get("discrepancy_attributions"), out_of_tolerance_ids, errors
        )

    # 6. Cross-source conflict surfacing checks across claims[] and parameters[]
    for group_label, groups in (("claims", claim_groups), ("parameters", param_groups)):
        for (key_name, scope), entries in groups.items():
            if len(entries) < 2:
                continue
            distinct_sources = {sid for _, sid, _ in entries}
            if len(distinct_sources) < 2:
                continue
            has_conflict = False
            for i in range(len(entries)):
                for j in range(i + 1, len(entries)):
                    if entries[i][1] != entries[j][1] and _values_conflict(entries[i][2], entries[j][2]):
                        has_conflict = True
                        break
                if has_conflict:
                    break
            if has_conflict:
                involved_ids = [eid for eid, _, _ in entries]
                if not any(eid in surfaced_conflict_ids for eid in involved_ids):
                    errors.append(
                        f"Unsurfaced cross-source conflict in {group_label} for '{key_name}' (scope={scope!r}, ids={involved_ids}): "
                        f"must be explicitly recorded in uncertainties[] with category in {sorted(CONFLICT_CATEGORIES)}."
                    )

    payload = {
        "command": "verify-extraction",
        "ok": len(errors) == 0,
        "summary": {
            "sources_checked": len(source_map),
            "claims_checked": len(claims) if isinstance(claims, list) else 0,
            "parameters_checked": len(parameters) if isinstance(parameters, list) else 0,
            "metric_comparisons_checked": len(comparisons) if isinstance(comparisons, list) else 0,
            "out_of_tolerance_count": len(out_of_tolerance_ids),
            "error_count": len(errors),
            "warning_count": len(warnings),
        },
        "errors": errors,
        "warnings": warnings,
    }
    write_output(payload, args.out)
    return 0 if not errors else 1


def cmd_verify_result(args: argparse.Namespace) -> int:
    result_path = Path(args.result)
    errors: list[str] = []
    warnings: list[str] = []

    if not result_path.exists():
        payload = {
            "command": "verify-result",
            "ok": False,
            "errors": [f"Result file not found: {result_path}"],
            "warnings": warnings,
        }
        write_output(payload, args.out)
        return 1

    try:
        data = read_json(result_path)
    except Exception as exc:
        payload = {
            "command": "verify-result",
            "ok": False,
            "errors": [f"Failed to parse result JSON: {exc}"],
            "warnings": warnings,
        }
        write_output(payload, args.out)
        return 1

    if not isinstance(data, dict):
        payload = {
            "command": "verify-result",
            "ok": False,
            "errors": ["Result JSON root must be an object."],
            "warnings": warnings,
        }
        write_output(payload, args.out)
        return 1

    # 0. Single-canonical comparison array check
    _check_canonical_comparison_key(data, errors)

    # 1. case_id
    case_id = data.get("case_id")
    if not isinstance(case_id, str) or not case_id.strip():
        errors.append("Top-level 'case_id' must be a non-empty string.")
    elif PLACEHOLDER_RE.search(case_id):
        errors.append(f"Top-level 'case_id' contains placeholder text: {case_id!r}")

    # 2. status
    status = data.get("status")
    if status not in ALLOWED_RESULT_STATUSES:
        errors.append(f"Top-level 'status' must be one of {sorted(ALLOWED_RESULT_STATUSES)}, got {status!r}.")

    # 3. sources[] with unified portable POSIX prefixes & SHA-256
    source_map, _, non_present_source_ids = _validate_sources_list(data.get("sources"), errors)
    has_missing_or_unreadable_source = bool(non_present_source_ids)

    # 4. environment_snapshot (required with explicit timestamp_utc)
    env_snap = data.get("environment_snapshot")
    if not isinstance(env_snap, dict):
        errors.append("Top-level 'environment_snapshot' must be an object.")
    else:
        for req_k in ("python_version", "platform"):
            if not isinstance(env_snap.get(req_k), str) or not env_snap[req_k].strip():
                errors.append(f"environment_snapshot missing non-empty '{req_k}'.")
        ts = env_snap.get("timestamp_utc")
        if not is_valid_iso_utc(ts):
            errors.append(
                f"environment_snapshot missing valid ISO-8601 UTC 'timestamp_utc' (e.g., '2026-12-06T02:30:00Z'), got {ts!r}."
            )

    # 5. uncertainties[] (strictly structured typed entries)
    uncertainties = data.get("uncertainties")
    has_blocking_uncertainty = False
    has_synthetic_scope = False
    unc_affected_ids: set[str] = set()
    if not isinstance(uncertainties, list):
        errors.append("Top-level 'uncertainties' must be a list.")
    else:
        seen_uids: set[str] = set()
        for idx, unc in enumerate(uncertainties):
            if not isinstance(unc, dict):
                errors.append(
                    f"uncertainties[{idx}] must be a structured object {{id, category, severity, affected_ids, description}}."
                )
                continue
            uid = unc.get("id")
            cat = unc.get("category")
            sev = unc.get("severity")
            aff = unc.get("affected_ids")
            desc = unc.get("description")

            if not isinstance(uid, str) or not uid.strip():
                errors.append(f"uncertainties[{idx}] missing non-empty string 'id'.")
            elif uid in seen_uids:
                errors.append(f"Duplicate uncertainty id: {uid}")
            else:
                seen_uids.add(uid)

            if cat not in ALLOWED_UNCERTAINTY_CATEGORIES:
                errors.append(
                    f"uncertainties[{idx}] ({uid}) has invalid 'category' {cat!r}; expected one of {sorted(ALLOWED_UNCERTAINTY_CATEGORIES)}."
                )
            if sev not in ALLOWED_SEVERITIES:
                errors.append(
                    f"uncertainties[{idx}] ({uid}) has invalid 'severity' {sev!r}; expected one of {sorted(ALLOWED_SEVERITIES)}."
                )
            if not isinstance(aff, list) or not aff or not all(isinstance(x, str) and x.strip() for x in aff):
                errors.append(
                    f"uncertainties[{idx}] ({uid}) 'affected_ids' must be a non-empty list of non-empty strings."
                )
            else:
                unc_affected_ids.update(aff)
            if not isinstance(desc, str) or not desc.strip():
                errors.append(f"uncertainties[{idx}] ({uid}) missing non-empty 'description'.")
            elif PLACEHOLDER_RE.search(desc):
                errors.append(f"uncertainties[{idx}] ({uid}) 'description' contains placeholder text.")

            if cat == "synthetic_proxy_scope":
                has_synthetic_scope = True
            if cat in BLOCKING_UNCERTAINTY_CATEGORIES and sev in ("high", "medium"):
                has_blocking_uncertainty = True

    unlogged_missing_sources = [sid for sid in non_present_source_ids if sid not in unc_affected_ids]
    if unlogged_missing_sources:
        errors.append(
            f"Non-present source(s) {unlogged_missing_sources} must be explicitly referenced in uncertainties[].affected_ids."
        )

    # 6. Optional reproduction_verdict, method_runs, metric_comparisons, discrepancy_attributions
    verdict = data.get("reproduction_verdict")
    if verdict is not None and verdict not in ALLOWED_VERDICTS:
        errors.append(
            f"Top-level 'reproduction_verdict' must be one of {sorted(ALLOWED_VERDICTS)}, got {verdict!r}."
        )

    has_failed_run = False
    method_runs = data.get("method_runs")
    if method_runs is not None:
        if not isinstance(method_runs, list):
            errors.append("'method_runs' must be a list when present.")
        else:
            for idx, run in enumerate(method_runs):
                if not isinstance(run, dict):
                    errors.append(f"method_runs[{idx}] must be an object.")
                    continue
                for req_k in ("method_id", "command", "status"):
                    if not isinstance(run.get(req_k), str) or not run[req_k].strip():
                        errors.append(f"method_runs[{idx}] missing non-empty string '{req_k}'.")
                ec = run.get("exit_code")
                if not isinstance(ec, int) or isinstance(ec, bool):
                    errors.append(f"method_runs[{idx}] 'exit_code' must be an integer.")
                elif ec != 0:
                    has_failed_run = True
                if run.get("status") not in ("succeeded", "failed", "skipped"):
                    errors.append(f"method_runs[{idx}] 'status' must be succeeded|failed|skipped.")
                elif run.get("status") != "succeeded":
                    has_failed_run = True

    out_of_tolerance_ids: set[str] = set()
    comparisons = data.get("metric_comparisons")
    if isinstance(comparisons, list):
        for idx, comp in enumerate(comparisons):
            if isinstance(comp, dict) and comp.get("within_tolerance") is False:
                out_of_tolerance_ids.add(str(comp.get("id") or f"metric_comp_{idx}"))
    has_out_of_tolerance = bool(out_of_tolerance_ids)

    if "discrepancy_attributions" in data or out_of_tolerance_ids:
        _validate_discrepancy_attributions(
            data.get("discrepancy_attributions"), out_of_tolerance_ids, errors
        )

    # 7. Enforce honest partial / insufficient_evidence whenever blocking gaps/conflicts exist
    requires_non_complete = (
        has_missing_or_unreadable_source
        or has_blocking_uncertainty
        or has_failed_run
        or has_out_of_tolerance
    )
    if requires_non_complete and status == "complete":
        reasons = []
        if has_missing_or_unreadable_source:
            reasons.append("missing/unreadable source(s)")
        if has_blocking_uncertainty:
            reasons.append("blocking high/medium uncertainty (missing code/data/hyperparams/seeds, conflict, or synthetic scope)")
        if has_failed_run:
            reasons.append("failed/skipped candidate method run")
        if has_out_of_tolerance:
            reasons.append("out-of-tolerance metric discrepancy")
        errors.append(
            f"Dishonest status 'complete': must be 'partial', 'insufficient_evidence', or 'failed' due to {', '.join(reasons)}."
        )

    if verdict == "reproducible" and (
        has_missing_or_unreadable_source
        or has_blocking_uncertainty
        or has_synthetic_scope
        or has_failed_run
        or has_out_of_tolerance
    ):
        errors.append(
            "Dishonest reproduction_verdict 'reproducible': cannot claim full reproducibility when missing sources, "
            "blocking uncertainties, synthetic proxy scope, failed runs, or out-of-tolerance metrics exist."
        )

    payload = {
        "command": "verify-result",
        "ok": len(errors) == 0,
        "summary": {
            "case_id": case_id,
            "status": status,
            "reproduction_verdict": verdict,
            "sources_count": len(source_map),
            "uncertainties_count": len(uncertainties) if isinstance(uncertainties, list) else 0,
            "requires_non_complete": requires_non_complete,
            "error_count": len(errors),
            "warning_count": len(warnings),
        },
        "errors": errors,
        "warnings": warnings,
    }
    write_output(payload, args.out)
    return 0 if not errors else 1


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="reading_task_audit.py",
        description="Deterministic 3-gate audit CLI for paper reproduction and numerical method verification.",
    )
    sub = parser.add_subparsers(dest="subcommand", required=True)

    p_inv = sub.add_parser("inventory", help="Hash input sources and log missing/unreadable files.")
    p_inv.add_argument("--root", required=True, help="Root directory containing input files.")
    p_inv.add_argument("--declared", help="Optional JSON manifest listing expected relative paths.")
    p_inv.add_argument("--out", help="Optional JSON output path.")
    p_inv.add_argument("--strict", action="store_true", help="Exit non-zero if any missing/unreadable files exist.")
    p_inv.set_defaults(func=cmd_inventory)

    p_ext = sub.add_parser(
        "verify-extraction",
        help="Verify canonical schema, source linkage, locators, quotes, delta/tolerance math, context bleed, and conflicts.",
    )
    p_ext.add_argument("--result", required=True, help="Path to result.json.")
    p_ext.add_argument("--sources-dir", required=True, help="Directory against which relative source paths resolve.")
    p_ext.add_argument("--out", help="Optional JSON output path.")
    p_ext.set_defaults(func=cmd_verify_extraction)

    p_res = sub.add_parser(
        "verify-result",
        help="Validate top-level contract, timestamped environment, structured uncertainties, neutral attributions, and honest status.",
    )
    p_res.add_argument("--result", required=True, help="Path to result.json.")
    p_res.add_argument("--out", help="Optional JSON output path.")
    p_res.set_defaults(func=cmd_verify_result)

    return parser


def main(argv: list[str] | None = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)
    return args.func(args)


if __name__ == "__main__":
    sys.exit(main())
