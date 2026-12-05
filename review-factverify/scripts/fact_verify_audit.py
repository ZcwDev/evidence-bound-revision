#!/usr/bin/env python3
"""Deterministic citation & fact-verification audit CLI (pure Python 3 stdlib).

Subcommands:
  inventory      Hash manuscript & available reference files (SHA-256, portable relative paths)
                 and explicitly flag missing or unavailable references.
  verify-checks  Verify claim-citation pairs: concrete dual-source locators, token-boundary-safe
                 verbatim quotes from both manuscript and available sources, strict 5-way verdict
                 taxonomy, and rejection of supported/contradicted verdicts when source is absent.
  verify-result  Validate result.json (case_id, status, sources, structured typed uncertainties)
                 and enforce status='partial' whenever any reference is unavailable.
"""

import argparse
import hashlib
import json
from pathlib import Path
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

CONCRETE_LOCATOR_RE = re.compile(
    r"(?:"
    r"page:\s*[1-9]\d*(?:/line:\s*[1-9]\d*(?:-[1-9]\d*)?)?|"
    r"\bp\.?\s*[1-9]\d*\b|"
    r"\bpage\s+[1-9]\d*\b|"
    r"\bline[s]?\s*[:#]?\s*[1-9]\d*(?:\s*[-–]\s*[1-9]\d*)?\b|"
    r"\bL[1-9]\d*(?:\s*[-–]\s*L?[1-9]\d*)?\b|"
    r"\bsec(?:tion)?[\s:._#-]*[A-Za-z0-9]+(?:\.[A-Za-z0-9]+)*\b|"
    r"\bpara(?:graph)?[\s:._#-]*[1-9]\d*\b|"
    r"\babstract(?::\d+(?:/[A-Za-z0-9:_-]+)*)?\b|"
    r"\bbody/[A-Za-z0-9:._/-]+\b|"
    r"\btable[\s:._#-]*[A-Za-z0-9]+(?:/[A-Za-z0-9:_-]+)*\b|"
    r"\bfig(?:ure)?[\s:._#-]*[A-Za-z0-9]+\b|"
    r"\beq(?:uation)?[\s:._#-]*[A-Za-z0-9]+\b|"
    r"\bref(?:erence)?[\s:._#-]*\[?[A-Za-z0-9]+\]?|"
    r"\bappendix[\s:._#-]*[A-Za-z0-9]+\b|"
    r"\bsupplement(?:ary)?[\s:._#-]*[A-Za-z0-9]+\b|"
    r"第\s*[1-9]\d*\s*[页節节行段条]|"
    r"[表图附]\s*[A-Za-z0-9一二三四五六七八九十]+"
    r")",
    re.IGNORECASE,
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


def normalize_locator(value) -> str:
    if isinstance(value, str):
        return norm(value)
    if isinstance(value, dict):
        parts = []
        for key in ("anchor", "section", "page", "line", "paragraph", "table", "figure"):
            val = value.get(key)
            if val is not None and str(val).strip():
                parts.append(f"{key}:{val}")
        return " ".join(parts)
    return ""


def is_concrete_locator(locator: str) -> bool:
    cleaned = locator.strip()
    if cleaned.lower() in VAGUE_LOCATORS:
        return False
    return bool(CONCRETE_LOCATOR_RE.search(cleaned))


def extract_page_number(locator: str):
    m = re.search(r"(?:page[:\s]+|p\.?\s*|第\s*)([1-9]\d*)(?:\s*页)?", locator, re.IGNORECASE)
    return int(m.group(1)) if m else None


def resolve_anchor_text(anchors: dict, pointer: str):
    if pointer in anchors:
        return anchors[pointer]
    match = re.fullmatch(r"page:([1-9][0-9]*)/line:([1-9][0-9]*)-([1-9][0-9]*)", pointer)
    if not match:
        return None
    page, first, last = map(int, match.groups())
    if not 0 <= last - first < 40:
        return None
    lines = [anchors.get(f"page:{page}/line:{line}") for line in range(first, last + 1)]
    return " ".join(lines) if all(line is not None for line in lines) else None


def load_text_document(path: Path) -> dict:
    raw = path.read_bytes()
    sha256 = hashlib.sha256(raw).hexdigest()
    text = raw.decode("utf-8-sig")
    raw_pages = text.split("\f")
    anchors = {}
    pages = {}
    for page_no, page in enumerate(raw_pages, 1):
        pages[page_no] = norm(page)
        for line_no, line in enumerate(page.splitlines(), 1):
            cleaned = norm(line)
            if cleaned:
                anchors[f"page:{page_no}/line:{line_no}"] = cleaned
    full_text = norm(text)
    if not full_text:
        raise ValueError(f"Document contains no readable text: {path}")
    return {
        "sha256": sha256,
        "bytes": len(raw),
        "pages": pages,
        "anchors": anchors,
        "full_text": full_text,
    }


def safe_resolve_under_root(root: Path, rel_path: str):
    if not rel_path or not isinstance(rel_path, str):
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
            ref_path = entry.get("path") or entry.get("file") or entry.get("source_file") or ""
            ref_id = str(entry.get("id") or entry.get("ref_id") or Path(ref_path).stem or f"ref-{idx}")
            parsed.append(
                {
                    "id": ref_id,
                    "path": str(ref_path),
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
            rel_candidate = ref["path"].strip().lstrip("./")
            found = by_rel.get(rel_candidate) or by_name.get(Path(rel_candidate).name)
            if found is None:
                missing_references.append(
                    {
                        "id": ref["id"],
                        "expected_path": rel_candidate,
                        "citation": ref["citation"],
                        "reason": "file_not_found",
                    }
                )
            elif not found["nonempty"]:
                missing_references.append(
                    {
                        "id": ref["id"],
                        "expected_path": found["path"],
                        "citation": ref["citation"],
                        "reason": "empty_file",
                    }
                )
            elif not found["readable_utf8"]:
                missing_references.append(
                    {
                        "id": ref["id"],
                        "expected_path": found["path"],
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


def verify_quote_against_doc(doc: dict, locator: str, quote: str, prefix: str) -> list:
    flags = []
    q_norm = norm(quote)
    if not quote_matches(doc["full_text"], q_norm):
        flags.append(f"fabricated_{prefix}_quote")
        return flags

    anchored = resolve_anchor_text(doc["anchors"], locator)
    if anchored is not None:
        if not quote_matches(anchored, q_norm):
            flags.append(f"{prefix}_quote_locator_mismatch")
        return flags

    page_no = extract_page_number(locator)
    if page_no is not None and page_no in doc["pages"]:
        if not quote_matches(doc["pages"][page_no], q_norm):
            flags.append(f"{prefix}_quote_page_mismatch")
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

        # 1. Manuscript locator + verbatim quote
        ms_rel = str(item.get("manuscript_file") or default_ms_rel or "").strip()
        ms_doc = get_doc(ms_rel) if ms_rel else None
        if ms_doc is None:
            flags.append("manuscript_file_missing_or_unreadable")

        ms_locator = normalize_locator(
            item.get("manuscript_locator") or item.get("claim_locator") or item.get("locator") or ""
        )
        ms_locator_valid = is_concrete_locator(ms_locator)
        if not ms_locator_valid:
            flags.append("missing_or_vague_manuscript_locator")

        ms_quote = str(
            item.get("manuscript_quote") or item.get("claim_quote") or ""
        ).strip()
        ms_quote_matched = False
        if not ms_quote:
            flags.append("missing_manuscript_quote")
        elif ms_doc is not None:
            ms_q_flags = verify_quote_against_doc(ms_doc, ms_locator, ms_quote, "manuscript")
            if ms_q_flags:
                flags.extend(ms_q_flags)
            else:
                ms_quote_matched = True

        # 2. Source availability & dual-source verification
        source_file = str(item.get("source_file") or "").strip()
        source_status = str(item.get("source_status") or "").strip().lower()
        explicit_available = item.get("source_available")
        source_doc = get_doc(source_file) if source_file else None

        source_is_unavailable = (
            explicit_available is False
            or source_status in UNAVAILABLE_STATUSES
            or not source_file
            or source_doc is None
        )

        src_locator = normalize_locator(item.get("source_locator") or "")
        src_quote = str(item.get("source_quote") or "").strip()
        src_locator_valid = is_concrete_locator(src_locator)
        src_quote_matched = False

        if source_is_unavailable:
            if verdict in VALID_VERDICTS and verdict != "unverifiable_source_unavailable":
                flags.append("verdict_requires_available_source")
            if src_quote:
                flags.append("fabricated_quote_for_unavailable_source")
            unavail_reason = norm(
                item.get("unavailability_reason")
                or item.get("rationale")
                or item.get("evidence")
                or ""
            )
            if len(unavail_reason) < 8:
                flags.append("missing_unavailability_reason")
        else:
            if verdict == "unverifiable_source_unavailable":
                unavail_reason = norm(item.get("unavailability_reason") or "")
                if len(unavail_reason) < 8:
                    flags.append("source_available_without_unavailability_reason")
            elif verdict in VALID_VERDICTS:
                if not src_locator_valid:
                    flags.append("missing_or_vague_source_locator")
                if not src_quote:
                    flags.append("missing_source_quote")
                else:
                    src_q_flags = verify_quote_against_doc(
                        source_doc, src_locator, src_quote, "source"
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
                "source_file": source_file or None,
                "source_available": not source_is_unavailable,
                "manuscript_locator": ms_locator,
                "manuscript_locator_valid": ms_locator_valid,
                "manuscript_quote_matched": ms_quote_matched,
                "source_locator": src_locator or None,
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
                    name = src.get("name") or src.get("path") or src.get("id") or f"sources[{idx}]"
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


def validate_typed_uncertainties(uncertainties: list) -> tuple:
    violations = []
    has_source_unavailable_type = False
    for idx, item in enumerate(uncertainties):
        if not isinstance(item, dict):
            violations.append(
                f"unstructured_uncertainty_at_{idx}: uncertainties entries must be typed JSON objects"
            )
            continue
        utype = str(item.get("type") or "").strip().lower()
        if utype not in VALID_UNCERTAINTY_TYPES:
            violations.append(
                f"invalid_uncertainty_type_at_{idx}: expected one of "
                f"{sorted(VALID_UNCERTAINTY_TYPES)}, got '{item.get('type')}'"
            )
        elif utype == "source_unavailable":
            has_source_unavailable_type = True

        desc = norm(item.get("description") or item.get("detail") or item.get("message") or "")
        if len(desc) < 8:
            violations.append(f"missing_uncertainty_description_at_{idx}")

        affected = (
            item.get("affected_items")
            or item.get("affected_refs")
            or item.get("affected_claims")
            or item.get("scope")
        )
        has_affected = (
            (isinstance(affected, list) and len(affected) > 0)
            or (isinstance(affected, str) and len(norm(affected)) >= 2)
        )
        if not has_affected:
            violations.append(f"missing_uncertainty_affected_items_at_{idx}")

    return violations, has_source_unavailable_type


def cmd_verify_result(args) -> tuple:
    result_data = json.loads(args.result.read_text(encoding="utf-8"))
    if not isinstance(result_data, dict):
        raise ValueError("Result JSON must be a JSON object")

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
        help="Verify claim-citation alignment, verbatim dual-source quotes, and strict verdict rules.",
    )
    p_chk.add_argument("--checks", required=True, type=Path)
    p_chk.add_argument("--root", required=True, type=Path)
    p_chk.add_argument("--output", type=Path, default=None)

    p_res = subs.add_parser(
        "verify-result",
        help="Validate result.json contract, typed uncertainties, and partial status on missing refs.",
    )
    p_res.add_argument("--result", required=True, type=Path)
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
