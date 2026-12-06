#!/usr/bin/env python3
"""Deterministic citation & fact-verification audit CLI (pure Python 3 stdlib, R2).

Subcommands:
  inventory      Hash manuscript & available reference files (SHA-256, portable relative paths)
                 and explicitly flag missing/unavailable references with path=null.
  verify-checks  Verify claim-citation pairs: structured dual-locator objects
                 ({document_page, document_line, file_line} or {section, page, line, file_line}),
                 token-boundary-safe verbatim quotes, strict 5-way verdict taxonomy,
                 and rejection of invented filenames for unavailable sources.
  verify-result  Validate result.json: case_id, status, portable relative sources with verified
                 64-hex SHA-256 digests, path=null for unavailable references, and structured
                 typed uncertainties ({id, type, severity, affected_items, description,
                 resolution_needed}).
"""

import argparse
import hashlib
import json
from pathlib import Path, PurePosixPath
import re
import sys


VALID_VERDICTS = {
    "supported",
    "partially_supported",
    "contradicted",
    "misattributed",
    "unverifiable_source_unavailable",
}

DEFECT_VERDICTS = {
    "partially_supported",
    "contradicted",
    "misattributed",
}

VALID_SEVERITIES = {"critical", "major", "minor", "suggestion"}

VALID_UNCERTAINTY_SEVERITIES = {"blocking", "high", "medium", "low"}

VALID_RESULT_STATUSES = {"completed", "partial", "failed", "blocked", "needs_review"}

VALID_UNCERTAINTY_TYPES = {
    "source_unavailable",
    "version_mismatch",
    "retraction_or_erratum_unverified",
    "ocr_or_parse_limit",
    "ambiguous_citation",
    "scope_limit",
    "numeric_rounding_boundary",
    "metadata_incomplete",
}

UNAVAILABLE_STATUSES = {
    "missing",
    "unavailable",
    "not_provided",
    "inaccessible",
    "not_available",
    "retracted_fulltext_missing",
    "abstract_only_insufficient",
}

# Token-boundary-safe matcher so numbers, signs, units, and words cannot be clipped.
SOURCE_TOKEN = re.compile(
    r"(?:[+\-−±] ?)?(?:\d+(?:[.,'’ ]\d+)*|[.,]\d+)"
    r"(?:[eE][+\-−]?\d+)?\w*(?: ?[%‰])?|\w+"
)

SHA256_RE = re.compile(r"^[0-9a-f]{64}$")
LINE_SPEC_RE = re.compile(r"^([1-9][0-9]*)(?:\s*[-–]\s*([1-9][0-9]*))?$")
PAGE_LABEL_RE = re.compile(r"^(?:[1-9][0-9]*|[A-Za-z]{1,4}[1-9][0-9]*|[ivxlcdm]+)$", re.IGNORECASE)
WINDOWS_DRIVE_RE = re.compile(r"^[A-Za-z]:")
SPECULATIVE_FILENAME_RE = re.compile(
    r"(?:/|\\|\.(?:txt|pdf|md|csv|json|docx?|html?|rtf|tex)$)", re.IGNORECASE
)

VAGUE_LOCATORS = {
    "",
    "general",
    "global",
    "manuscript",
    "paper",
    "source",
    "reference",
    "whole paper",
    "entire manuscript",
    "throughout",
    "n/a",
    "na",
    "none",
    "unknown",
    "tbd",
    "全文",
    "整体",
    "无",
    "未知",
}

UNAVAILABLE_REF_RE = re.compile(
    r"(?:reference|citation|full[\s-]?text|source|paper|article|supplement|appendix|doi|preprint|引文|参考文献|文献|原文|全文|来源)",
    re.IGNORECASE,
)
UNAVAILABLE_STATE_RE = re.compile(
    r"(?:unavailable|missing|not\s+provided|not\s+available|inaccessible|paywall|omitted|absent|could\s+not\s+(?:be\s+)?(?:access|obtain|verify)|未提供|缺失|无法获取|不可访问|未附|无法核验|无法验证)",
    re.IGNORECASE,
)


def norm(text: str) -> str:
    return " ".join(str(text).split())


def quote_matches(source: str, quote: str) -> bool:
    if not source or not quote:
        return False
    interior = {
        offset
        for token in SOURCE_TOKEN.finditer(source)
        for offset in range(token.start() + 1, token.end())
    }
    start = source.find(quote)
    while start != -1:
        if start not in interior and start + len(quote) not in interior:
            return True
        start = source.find(quote, start + 1)
    return False


def is_portable_relative_path(path_str) -> bool:
    if not isinstance(path_str, str):
        return False
    cleaned = path_str.strip()
    if not cleaned or cleaned != path_str:
        return False
    if "\\" in cleaned or "\x00" in cleaned:
        return False
    if cleaned.startswith("/") or cleaned.startswith("~") or WINDOWS_DRIVE_RE.match(cleaned):
        return False
    parts = PurePosixPath(cleaned).parts
    if not parts:
        return False
    if any(part in ("", ".", "..") for part in parts):
        return False
    if cleaned.startswith("./") or "//" in cleaned:
        return False
    return True


def parse_line_spec(value):
    """Parse a 1-based line number or inclusive range (max span 40 lines)."""
    if isinstance(value, bool):
        return None
    if isinstance(value, int):
        return (value, value) if value >= 1 else None
    if isinstance(value, str):
        m = LINE_SPEC_RE.fullmatch(value.strip())
        if not m:
            return None
        first = int(m.group(1))
        last = int(m.group(2)) if m.group(2) else first
        if first >= 1 and 0 <= last - first < 40:
            return (first, last)
    return None


def parse_positive_int(value):
    if isinstance(value, bool):
        return None
    if isinstance(value, int):
        return value if value >= 1 else None
    if isinstance(value, str) and re.fullmatch(r"[1-9][0-9]*", value.strip()):
        return int(value.strip())
    return None


def is_valid_page_label(value) -> bool:
    if isinstance(value, bool):
        return False
    if isinstance(value, int):
        return value >= 1
    if isinstance(value, str):
        cleaned = value.strip()
        if cleaned.lower() in VAGUE_LOCATORS:
            return False
        return bool(PAGE_LABEL_RE.fullmatch(cleaned))
    return False


def is_concrete_section(value) -> bool:
    if not isinstance(value, str):
        return False
    cleaned = norm(value)
    return bool(cleaned) and cleaned.lower() not in VAGUE_LOCATORS


def validate_dual_locator(loc, prefix: str) -> tuple:
    """Validate structured dual-locator object.

    Accepted schemas:
      1. {document_page, document_line, file_line[, file_page, section]}
      2. {section, page, line, file_line[, file_page]}
    """
    if not isinstance(loc, dict) or not loc:
        return None, [f"unstructured_{prefix}_locator"]

    flags = []

    fl_range = parse_line_spec(loc.get("file_line"))
    if fl_range is None:
        flags.append(f"missing_or_invalid_{prefix}_file_line")

    file_page = None
    if "file_page" in loc and loc.get("file_page") is not None:
        file_page = parse_positive_int(loc.get("file_page"))
        if file_page is None:
            flags.append(f"invalid_{prefix}_file_page")

    has_form_a = (
        is_valid_page_label(loc.get("document_page"))
        and parse_line_spec(loc.get("document_line")) is not None
    )
    has_form_b = (
        is_concrete_section(loc.get("section"))
        and is_valid_page_label(loc.get("page"))
        and parse_line_spec(loc.get("line")) is not None
    )
    if not (has_form_a or has_form_b):
        flags.append(f"missing_or_incomplete_{prefix}_document_locator")

    # Reject vague strings if explicitly supplied on optional fields.
    if "section" in loc and loc.get("section") is not None and not is_concrete_section(loc.get("section")):
        flags.append(f"vague_{prefix}_section")

    parsed = {
        "raw": loc,
        "file_line_range": fl_range,
        "file_page": file_page,
        "schema": "document_page_line" if has_form_a else ("section_page_line" if has_form_b else None),
    }
    return parsed, flags


def load_text_document(path: Path) -> dict:
    raw = path.read_bytes()
    sha256 = hashlib.sha256(raw).hexdigest()
    text = raw.decode("utf-8-sig")

    file_lines = {}
    for idx, line in enumerate(text.splitlines(), 1):
        file_lines[idx] = norm(line.replace("\f", " "))

    raw_pages = text.split("\f")
    page_lines = {}
    pages = {}
    for page_no, page in enumerate(raw_pages, 1):
        pages[page_no] = norm(page)
        for line_no, line in enumerate(page.splitlines(), 1):
            page_lines[(page_no, line_no)] = norm(line)

    full_text = norm(text.replace("\f", " "))
    if not full_text:
        raise ValueError(f"Document contains no readable text: {path}")
    return {
        "sha256": sha256,
        "bytes": len(raw),
        "file_lines": file_lines,
        "page_lines": page_lines,
        "pages": pages,
        "full_text": full_text,
    }


def safe_resolve_under_root(root: Path, rel_path: str):
    if not rel_path or not isinstance(rel_path, str):
        return None
    if not is_portable_relative_path(rel_path):
        return None
    candidate = (root / rel_path).resolve()
    root_resolved = root.resolve()
    try:
        candidate.relative_to(root_resolved)
    except ValueError:
        return None
    return candidate


def classify_file(rel_posix: str, explicit_manuscript: str = "") -> str:
    lower = rel_posix.lower()
    if explicit_manuscript and rel_posix == explicit_manuscript:
        return "manuscript"
    name = Path(lower).name
    if "manuscript" in name or name.startswith("paper.") or name.startswith("draft."):
        return "manuscript"
    if (
        lower.startswith("references/")
        or lower.startswith("refs/")
        or lower.startswith("sources/")
        or name.startswith("ref_")
        or name.startswith("ref-")
        or name.startswith("source_")
    ):
        return "reference"
    if name in {"case.json", "expected_refs.json", "references_manifest.json", "checks.json", "result.json"}:
        return "metadata"
    return "other"


def parse_expected_refs(path: Path) -> list:
    data = json.loads(path.read_text(encoding="utf-8"))
    if isinstance(data, dict):
        items = (
            data.get("expected_references")
            or data.get("references")
            or data.get("refs")
            or []
        )
    elif isinstance(data, list):
        items = data
    else:
        raise ValueError("Expected refs JSON must be a list or an object with 'references'")
    parsed = []
    for idx, entry in enumerate(items, 1):
        if isinstance(entry, str):
            parsed.append({"id": f"ref-{idx}", "path": entry, "citation": entry})
        elif isinstance(entry, dict):
            raw_path = entry.get("path")
            if raw_path is None:
                raw_path = entry.get("file") or entry.get("source_file")
            ref_path = str(raw_path).strip() if isinstance(raw_path, str) and raw_path.strip() else None
            ref_id = str(
                entry.get("id")
                or entry.get("ref_id")
                or (Path(ref_path).stem if ref_path else f"ref-{idx}")
            )
            parsed.append(
                {
                    "id": ref_id,
                    "path": ref_path,
                    "citation": str(entry.get("citation") or entry.get("title") or ref_id),
                }
            )
    return parsed


def cmd_inventory(args) -> tuple:
    root = args.root.resolve()
    if not root.exists() or not root.is_dir():
        raise ValueError(f"Root directory does not exist or is not a directory: {args.root}")

    explicit_ms = (args.manuscript or "").strip().lstrip("./")
    files = []
    manuscripts = []
    available_refs = []
    unreadable_files = []

    for p in sorted(root.rglob("*")):
        if not p.is_file() or p.is_symlink():
            continue
        rel = p.relative_to(root).as_posix()
        if any(part.startswith(".") or part == "__pycache__" for part in p.relative_to(root).parts):
            continue
        raw = p.read_bytes()
        sha256 = hashlib.sha256(raw).hexdigest()
        size = len(raw)
        role = classify_file(rel, explicit_ms)

        readable_utf8 = True
        line_count = 0
        nonempty = size > 0
        try:
            decoded = raw.decode("utf-8-sig")
            line_count = len(decoded.splitlines())
            nonempty = bool(norm(decoded))
        except UnicodeDecodeError:
            readable_utf8 = False

        entry = {
            "path": rel,
            "role": role,
            "available": readable_utf8 and nonempty,
            "sha256": sha256,
            "bytes": size,
            "readable_utf8": readable_utf8,
            "nonempty": nonempty,
            "line_count": line_count,
        }
        files.append(entry)
        if not readable_utf8 or not nonempty:
            unreadable_files.append(
                {
                    "path": rel,
                    "role": role,
                    "reason": "empty_file" if not nonempty else "unreadable_utf8",
                }
            )
        if role == "manuscript":
            manuscripts.append(entry)
        elif role == "reference":
            if readable_utf8 and nonempty:
                available_refs.append(entry)

    if not files:
        raise ValueError(f"No files found under root directory: {args.root}")

    by_rel = {f["path"]: f for f in files}
    by_name = {Path(f["path"]).name: f for f in files}

    missing_references = []
    expected_count = 0
    if args.expected_refs is not None:
        expected_list = parse_expected_refs(args.expected_refs)
        expected_count = len(expected_list)
        for ref in expected_list:
            rel_candidate = ref["path"].lstrip("./") if ref["path"] else None
            found = None
            if rel_candidate:
                found = by_rel.get(rel_candidate) or by_name.get(Path(rel_candidate).name)
            if found is None:
                missing_references.append(
                    {
                        "id": ref["id"],
                        "path": None,
                        "available": False,
                        "status": "missing",
                        "citation": ref["citation"],
                        "reason": "file_not_found",
                    }
                )
            elif not found["nonempty"]:
                missing_references.append(
                    {
                        "id": ref["id"],
                        "path": found["path"],
                        "sha256": found["sha256"],
                        "available": False,
                        "status": "unavailable",
                        "citation": ref["citation"],
                        "reason": "empty_file",
                    }
                )
            elif not found["readable_utf8"]:
                missing_references.append(
                    {
                        "id": ref["id"],
                        "path": found["path"],
                        "sha256": found["sha256"],
                        "available": False,
                        "status": "unavailable",
                        "citation": ref["citation"],
                        "reason": "unreadable_utf8",
                    }
                )

    has_unavailable = len(missing_references) > 0 or any(
        u["role"] == "reference" for u in unreadable_files
    )

    payload = {
        "command": "inventory",
        "passed": True,
        "root": root.name,
        "total_files": len(files),
        "manuscript_count": len(manuscripts),
        "available_reference_count": len(available_refs),
        "expected_reference_count": expected_count,
        "missing_reference_count": len(missing_references),
        "has_unavailable_references": has_unavailable,
        "manuscripts": manuscripts,
        "available_references": available_refs,
        "missing_references": missing_references,
        "unreadable_files": unreadable_files,
        "files": files,
    }
    return payload, 0


def find_default_manuscript(root: Path):
    for name in ("manuscript.txt", "manuscript.md", "paper.txt", "paper.md"):
        p = root / name
        if p.is_file():
            return name
    return None


def verify_quote_against_dual_locator(doc: dict, parsed_loc: dict, quote: str, prefix: str) -> list:
    flags = []
    q_norm = norm(quote)
    if not quote_matches(doc["full_text"], q_norm):
        return [f"fabricated_{prefix}_quote"]

    fl_range = parsed_loc.get("file_line_range")
    if fl_range is None:
        return flags

    first, last = fl_range
    file_page = parsed_loc.get("file_page")
    if file_page is not None:
        if file_page not in doc["pages"]:
            return [f"{prefix}_file_page_out_of_range"]
        lines = [doc["page_lines"].get((file_page, ln)) for ln in range(first, last + 1)]
    else:
        lines = [doc["file_lines"].get(ln) for ln in range(first, last + 1)]

    if any(line is None for line in lines):
        return [f"{prefix}_file_line_out_of_range"]

    window = norm(" ".join(lines))
    if not quote_matches(window, q_norm):
        flags.append(f"{prefix}_quote_file_line_mismatch")
    return flags


def cmd_verify_checks(args) -> tuple:
    root = args.root.resolve()
    if not root.exists() or not root.is_dir():
        raise ValueError(f"Root directory does not exist: {args.root}")

    raw_data = json.loads(args.checks.read_text(encoding="utf-8"))
    default_ms_rel = None
    if isinstance(raw_data, list):
        checks = raw_data
    elif isinstance(raw_data, dict):
        default_ms_rel = raw_data.get("manuscript_file") or raw_data.get("manuscript")
        checks = raw_data.get("checks")
        if checks is None:
            checks = raw_data.get("findings")
    else:
        raise ValueError("Checks JSON must be a list or an object with 'checks'/'findings'")

    if not isinstance(checks, list) or not checks:
        raise ValueError("Checks JSON must contain a non-empty 'checks' list")

    if not default_ms_rel:
        default_ms_rel = find_default_manuscript(root)

    doc_cache = {}

    def get_doc(rel_path: str):
        if rel_path in doc_cache:
            return doc_cache[rel_path]
        resolved = safe_resolve_under_root(root, rel_path)
        if resolved is None or not resolved.is_file():
            doc_cache[rel_path] = None
            return None
        try:
            doc = load_text_document(resolved)
        except (OSError, UnicodeDecodeError, ValueError):
            doc = None
        doc_cache[rel_path] = doc
        return doc

    results = []
    verdict_counts = {v: 0 for v in sorted(VALID_VERDICTS)}

    for idx, item in enumerate(checks, 1):
        if not isinstance(item, dict):
            raise ValueError(f"Check item at index {idx - 1} must be a JSON object")

        check_id = str(item.get("id") or f"check-{idx}")
        verdict = str(item.get("verdict") or "").strip().lower()
        flags = []

        if verdict not in VALID_VERDICTS:
            flags.append("invalid_verdict")
        else:
            verdict_counts[verdict] += 1

        # 1. Manuscript file + structured dual-locator + verbatim quote
        ms_rel = str(item.get("manuscript_file") or default_ms_rel or "").strip()
        if ms_rel and not is_portable_relative_path(ms_rel):
            flags.append("non_portable_manuscript_path")
        ms_doc = get_doc(ms_rel) if ms_rel else None
        if ms_doc is None:
            flags.append("manuscript_file_missing_or_unreadable")

        raw_ms_loc = (
            item.get("manuscript_locator")
            if "manuscript_locator" in item
            else item.get("claim_locator", item.get("locator"))
        )
        ms_parsed_loc, ms_loc_flags = validate_dual_locator(raw_ms_loc, "manuscript")
        ms_locator_valid = len(ms_loc_flags) == 0
        flags.extend(ms_loc_flags)

        ms_quote = str(item.get("manuscript_quote") or item.get("claim_quote") or "").strip()
        ms_quote_matched = False
        if not ms_quote:
            flags.append("missing_manuscript_quote")
        elif ms_doc is not None and ms_parsed_loc is not None:
            ms_q_flags = verify_quote_against_dual_locator(ms_doc, ms_parsed_loc, ms_quote, "manuscript")
            if ms_q_flags:
                flags.extend(ms_q_flags)
            else:
                ms_quote_matched = True

        # 2. Source availability, no invented filenames, & dual-source verification
        raw_source_file = item.get("source_file") if "source_file" in item else item.get("source_path")
        source_file = None
        if isinstance(raw_source_file, str):
            stripped = raw_source_file.strip()
            source_file = stripped if stripped else None
        elif raw_source_file is not None:
            flags.append("invalid_source_file_type")

        source_status = str(item.get("source_status") or "").strip().lower()
        explicit_available = item.get("source_available")

        source_resolved = safe_resolve_under_root(root, source_file) if source_file else None
        source_exists_on_disk = source_resolved is not None and source_resolved.is_file()
        source_doc = get_doc(source_file) if source_file else None

        source_is_unavailable = (
            explicit_available is False
            or source_status in UNAVAILABLE_STATUSES
            or source_file is None
            or source_doc is None
        )

        raw_src_loc = item.get("source_locator")
        src_quote = str(item.get("source_quote") or "").strip()
        src_locator_valid = False
        src_quote_matched = False

        if source_is_unavailable:
            if source_file is not None and not source_exists_on_disk:
                flags.append("invented_path_for_unavailable_source")
            if verdict in VALID_VERDICTS and verdict != "unverifiable_source_unavailable":
                flags.append("verdict_requires_available_source")
            if src_quote:
                flags.append("fabricated_quote_for_unavailable_source")
            if raw_src_loc is not None and not source_exists_on_disk:
                flags.append("fabricated_locator_for_unavailable_source")
            unavail_reason = norm(
                item.get("unavailability_reason")
                or item.get("rationale")
                or item.get("evidence")
                or ""
            )
            if len(unavail_reason) < 8:
                flags.append("missing_unavailability_reason")
        else:
            if not is_portable_relative_path(source_file):
                flags.append("non_portable_source_path")
            if verdict == "unverifiable_source_unavailable":
                unavail_reason = norm(item.get("unavailability_reason") or "")
                if len(unavail_reason) < 8:
                    flags.append("source_available_without_unavailability_reason")
            elif verdict in VALID_VERDICTS:
                src_parsed_loc, src_loc_flags = validate_dual_locator(raw_src_loc, "source")
                src_locator_valid = len(src_loc_flags) == 0
                flags.extend(src_loc_flags)
                if not src_quote:
                    flags.append("missing_source_quote")
                elif src_parsed_loc is not None:
                    src_q_flags = verify_quote_against_dual_locator(
                        source_doc, src_parsed_loc, src_quote, "source"
                    )
                    if src_q_flags:
                        flags.extend(src_q_flags)
                    else:
                        src_quote_matched = True

        # 3. Rationale / judgment basis
        rationale = norm(
            item.get("rationale")
            or item.get("evidence")
            or item.get("judgment_basis")
            or ""
        )
        if len(rationale) < 8:
            flags.append("missing_or_short_rationale")

        # 4. Defect severity & revision guidance
        severity = str(item.get("severity") or "").strip().lower()
        if verdict in DEFECT_VERDICTS:
            if severity not in VALID_SEVERITIES:
                flags.append("invalid_or_missing_severity")
            guidance = norm(
                item.get("revision_guidance")
                or item.get("actionable_revision")
                or item.get("suggested_revision")
                or ""
            )
            if len(guidance) < 10:
                flags.append("missing_actionable_revision_guidance")

        passed_item = len(flags) == 0
        results.append(
            {
                "id": check_id,
                "verdict": verdict or None,
                "source_file": source_file,
                "source_available": not source_is_unavailable,
                "manuscript_locator": raw_ms_loc if isinstance(raw_ms_loc, dict) else None,
                "manuscript_locator_valid": ms_locator_valid,
                "manuscript_quote_matched": ms_quote_matched,
                "source_locator": raw_src_loc if isinstance(raw_src_loc, dict) else None,
                "source_locator_valid": src_locator_valid if not source_is_unavailable else None,
                "source_quote_matched": src_quote_matched if not source_is_unavailable else None,
                "flags": sorted(set(flags)),
                "passed": passed_item,
            }
        )

    failed_count = sum(1 for r in results if not r["passed"])
    payload = {
        "command": "verify-checks",
        "passed": failed_count == 0,
        "total_checks": len(results),
        "verified_checks": len(results) - failed_count,
        "failed_checks": failed_count,
        "verdict_counts": verdict_counts,
        "checks": results,
    }
    return payload, (0 if payload["passed"] else 2)


def detect_unavailable_references(result_data: dict) -> list:
    reasons = []

    for key in (
        "missing_references",
        "unavailable_references",
        "missing_materials",
        "unavailable_materials",
    ):
        val = result_data.get(key)
        if isinstance(val, list) and len(val) > 0:
            reasons.append(f"{key} lists {len(val)} unavailable item(s)")
        elif isinstance(val, dict) and len(val) > 0:
            reasons.append(f"{key} lists {len(val)} unavailable item(s)")
        elif isinstance(val, str) and val.strip():
            reasons.append(f"{key}: {norm(val)}")

    sources = result_data.get("sources")
    if isinstance(sources, list):
        for idx, src in enumerate(sources):
            if isinstance(src, dict):
                avail = src.get("available")
                st = str(src.get("status") or "").strip().lower()
                if avail is False or st in UNAVAILABLE_STATUSES:
                    name = src.get("citation") or src.get("id") or src.get("name") or f"sources[{idx}]"
                    reasons.append(f"source '{name}' marked unavailable")

    for list_key in ("checks", "findings", "claims"):
        items = result_data.get(list_key)
        if isinstance(items, list):
            for idx, item in enumerate(items):
                if isinstance(item, dict):
                    v = str(item.get("verdict") or "").strip().lower()
                    if v == "unverifiable_source_unavailable":
                        cid = item.get("id") or f"{list_key}[{idx}]"
                        reasons.append(f"{cid} has verdict 'unverifiable_source_unavailable'")

    uncertainties = result_data.get("uncertainties")
    if isinstance(uncertainties, list):
        for idx, u in enumerate(uncertainties):
            if isinstance(u, dict):
                utype = str(u.get("type") or "").strip().lower()
                if utype == "source_unavailable":
                    desc = norm(u.get("description") or u.get("detail") or "")
                    reasons.append(f"uncertainties[{idx}] typed source_unavailable: {desc[:100]}")
            elif isinstance(u, str):
                text = norm(u)
                if UNAVAILABLE_REF_RE.search(text) and UNAVAILABLE_STATE_RE.search(text):
                    reasons.append(f"uncertainties[{idx}] notes unavailable reference: {text[:100]}")

    return reasons


def validate_sources(sources: list, root: Path = None) -> list:
    violations = []
    for idx, src in enumerate(sources):
        if not isinstance(src, dict):
            violations.append(f"invalid_source_entry_at_{idx}: source entries must be JSON objects")
            continue

        avail = src.get("available")
        st = str(src.get("status") or "").strip().lower()
        if not isinstance(avail, bool):
            violations.append(f"missing_or_invalid_source_available_at_{idx}: expected boolean 'available'")
            is_unavail = st in UNAVAILABLE_STATUSES
        else:
            is_unavail = (avail is False) or (st in UNAVAILABLE_STATUSES)

        raw_path = src.get("path")
        raw_sha = src.get("sha256")

        if is_unavail:
            if raw_path is not None:
                # Allow non-null path ONLY if --root proves the file actually exists on disk
                # (e.g., an existing abstract-only or unreadable file) with matching SHA-256.
                existing_verified = False
                if root is not None and isinstance(raw_path, str) and is_portable_relative_path(raw_path):
                    resolved = safe_resolve_under_root(root, raw_path)
                    if resolved is not None and resolved.is_file():
                        existing_verified = True
                        if not (isinstance(raw_sha, str) and SHA256_RE.fullmatch(raw_sha)):
                            violations.append(f"missing_or_invalid_source_sha256_at_{idx}")
                        else:
                            actual = hashlib.sha256(resolved.read_bytes()).hexdigest()
                            if actual != raw_sha:
                                violations.append(
                                    f"source_sha256_mismatch_at_{idx}: expected {actual}, got {raw_sha}"
                                )
                if not existing_verified:
                    violations.append(
                        f"invented_path_for_unavailable_source_at_{idx}: "
                        f"unavailable reference must have path=null, got '{raw_path}'"
                    )
            else:
                if raw_sha is not None:
                    violations.append(
                        f"fabricated_sha256_for_unavailable_source_at_{idx}: "
                        "unavailable reference with path=null must not carry a sha256 digest"
                    )
        else:
            if not is_portable_relative_path(raw_path):
                violations.append(
                    f"non_portable_or_missing_source_path_at_{idx}: "
                    f"expected portable relative path, got '{raw_path}'"
                )
            if not (isinstance(raw_sha, str) and SHA256_RE.fullmatch(raw_sha)):
                violations.append(
                    f"missing_or_invalid_source_sha256_at_{idx}: "
                    "available source must include a lowercase 64-hex SHA-256 digest"
                )
            elif root is not None and is_portable_relative_path(raw_path):
                resolved = safe_resolve_under_root(root, raw_path)
                if resolved is None or not resolved.is_file():
                    violations.append(
                        f"available_source_not_found_at_{idx}: '{raw_path}' not found under root"
                    )
                else:
                    actual = hashlib.sha256(resolved.read_bytes()).hexdigest()
                    if actual != raw_sha:
                        violations.append(
                            f"source_sha256_mismatch_at_{idx}: expected {actual}, got {raw_sha}"
                        )
    return violations


def validate_missing_references_no_invented_paths(result_data: dict) -> list:
    violations = []
    for key in ("missing_references", "unavailable_references"):
        items = result_data.get(key)
        if not isinstance(items, list):
            continue
        for idx, item in enumerate(items):
            if isinstance(item, dict):
                if item.get("path") is not None:
                    violations.append(
                        f"invented_path_in_{key}_at_{idx}: missing reference must have path=null, got '{item.get('path')}'"
                    )
            elif isinstance(item, str) and SPECULATIVE_FILENAME_RE.search(item.strip()):
                violations.append(
                    f"invented_path_in_{key}_at_{idx}: do not invent filename '{item}'; use citation/id with path=null"
                )
    return violations


def validate_typed_uncertainties(uncertainties: list) -> tuple:
    violations = []
    has_source_unavailable_type = False
    seen_ids = set()

    for idx, item in enumerate(uncertainties):
        if not isinstance(item, dict):
            violations.append(
                f"unstructured_uncertainty_at_{idx}: uncertainties entries must be typed JSON objects"
            )
            continue

        uid = item.get("id")
        if not isinstance(uid, str) or not uid.strip():
            violations.append(f"missing_uncertainty_id_at_{idx}")
        else:
            uid_clean = uid.strip()
            if uid_clean in seen_ids:
                violations.append(f"duplicate_uncertainty_id_at_{idx}: '{uid_clean}'")
            seen_ids.add(uid_clean)

        utype = str(item.get("type") or "").strip().lower()
        if utype not in VALID_UNCERTAINTY_TYPES:
            violations.append(
                f"invalid_uncertainty_type_at_{idx}: expected one of "
                f"{sorted(VALID_UNCERTAINTY_TYPES)}, got '{item.get('type')}'"
            )
        elif utype == "source_unavailable":
            has_source_unavailable_type = True

        usev = str(item.get("severity") or "").strip().lower()
        if usev not in VALID_UNCERTAINTY_SEVERITIES:
            violations.append(
                f"invalid_or_missing_uncertainty_severity_at_{idx}: expected one of "
                f"{sorted(VALID_UNCERTAINTY_SEVERITIES)}, got '{item.get('severity')}'"
            )

        affected = item.get("affected_items")
        has_affected = (
            isinstance(affected, list)
            and len(affected) > 0
            and all(isinstance(x, str) and len(norm(x)) >= 1 for x in affected)
        )
        if not has_affected:
            violations.append(
                f"missing_or_invalid_uncertainty_affected_items_at_{idx}: "
                "affected_items must be a non-empty list of strings"
            )

        desc = norm(item.get("description") or "")
        if len(desc) < 8:
            violations.append(f"missing_uncertainty_description_at_{idx}")

        resolution = norm(item.get("resolution_needed") or "")
        if len(resolution) < 8:
            violations.append(f"missing_uncertainty_resolution_needed_at_{idx}")

    return violations, has_source_unavailable_type


def cmd_verify_result(args) -> tuple:
    result_data = json.loads(args.result.read_text(encoding="utf-8"))
    if not isinstance(result_data, dict):
        raise ValueError("Result JSON must be a JSON object")

    root = args.root.resolve() if args.root is not None else None
    if root is not None and (not root.exists() or not root.is_dir()):
        raise ValueError(f"Root directory does not exist: {args.root}")

    violations = []

    case_id = result_data.get("case_id")
    if not isinstance(case_id, str) or not case_id.strip():
        violations.append("missing_or_invalid_case_id")

    raw_status = result_data.get("status")
    status = str(raw_status).strip().lower() if isinstance(raw_status, str) else ""
    if status not in VALID_RESULT_STATUSES:
        violations.append(
            f"invalid_status: expected one of {sorted(VALID_RESULT_STATUSES)}, got '{raw_status}'"
        )

    sources = result_data.get("sources")
    if not isinstance(sources, list) or len(sources) == 0:
        violations.append("missing_or_empty_sources")
    else:
        violations.extend(validate_sources(sources, root))

    violations.extend(validate_missing_references_no_invented_paths(result_data))

    uncertainties = result_data.get("uncertainties")
    has_source_unavailable_type = False
    if not isinstance(uncertainties, list):
        violations.append("missing_or_invalid_uncertainties_list")
    else:
        u_violations, has_source_unavailable_type = validate_typed_uncertainties(uncertainties)
        violations.extend(u_violations)

    unavailable_reasons = detect_unavailable_references(result_data)
    refs_unavailable = len(unavailable_reasons) > 0

    if refs_unavailable and status != "partial":
        violations.append(
            f"status_must_be_partial_when_reference_unavailable: got '{status}' "
            f"despite unavailable reference(s) ({'; '.join(unavailable_reasons[:3])})"
        )

    if refs_unavailable and not has_source_unavailable_type:
        violations.append(
            "missing_source_unavailable_uncertainty: unavailable reference detected "
            "without a typed 'source_unavailable' entry in uncertainties"
        )

    if status == "partial" and (not isinstance(uncertainties, list) or len(uncertainties) == 0):
        violations.append("partial_status_requires_nonempty_uncertainties")

    payload = {
        "command": "verify-result",
        "passed": len(violations) == 0,
        "case_id": case_id if isinstance(case_id, str) else None,
        "status": status or None,
        "root_verified": root is not None,
        "references_unavailable_detected": refs_unavailable,
        "unavailable_reasons": unavailable_reasons,
        "uncertainty_count": len(uncertainties) if isinstance(uncertainties, list) else 0,
        "violations": violations,
    }
    return payload, (0 if payload["passed"] else 2)


def emit(payload: dict, output_path):
    serialized = json.dumps(payload, ensure_ascii=False, indent=2) + "\n"
    if output_path is not None:
        output_path.parent.mkdir(parents=True, exist_ok=True)
        output_path.write_text(serialized, encoding="utf-8")
    sys.stdout.write(serialized)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    subs = parser.add_subparsers(dest="command", required=True)

    p_inv = subs.add_parser(
        "inventory",
        help="Hash manuscript and available references and flag missing/unavailable references.",
    )
    p_inv.add_argument("--root", required=True, type=Path)
    p_inv.add_argument("--expected-refs", type=Path, default=None)
    p_inv.add_argument("--manuscript", type=str, default="")
    p_inv.add_argument("--output", type=Path, default=None)

    p_chk = subs.add_parser(
        "verify-checks",
        help="Verify claim-citation alignment, structured dual-locators, verbatim quotes, and verdict rules.",
    )
    p_chk.add_argument("--checks", required=True, type=Path)
    p_chk.add_argument("--root", required=True, type=Path)
    p_chk.add_argument("--output", type=Path, default=None)

    p_res = subs.add_parser(
        "verify-result",
        help="Validate result.json contract, SHA-256 sources, path=null on missing refs, and typed uncertainties.",
    )
    p_res.add_argument("--result", required=True, type=Path)
    p_res.add_argument("--root", type=Path, default=None)
    p_res.add_argument("--output", type=Path, default=None)

    args = parser.parse_args()
    try:
        if args.command == "inventory":
            payload, code = cmd_inventory(args)
        elif args.command == "verify-checks":
            payload, code = cmd_verify_checks(args)
        elif args.command == "verify-result":
            payload, code = cmd_verify_result(args)
        else:
            raise ValueError(f"Unknown command: {args.command}")
        emit(payload, args.output)
        raise SystemExit(code)
    except (ValueError, TypeError, KeyError, OSError, json.JSONDecodeError) as err:
        sys.stderr.write(f"Fact-verify audit error: {err}\n")
        raise SystemExit(2)


if __name__ == "__main__":
    main()
