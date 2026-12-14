#!/usr/bin/env python3
"""Deterministic evidence-audit CLI for the Deep Research Agent Skill.

Pure Python 3 standard library implementation (Python 3.9+ compatible).
Subcommands:
  - intake: Build deterministic source manifest (SHA-256, status, dedup keys).
  - verify-synthesis: Verify citations, verbatim snippets, screening/availability
    boundaries, study-level deduplication, and sub-question coverage.
  - verify-result: Validate final result.json contract and honest status gating.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import os
import re
import sys
from pathlib import Path
from typing import Any, Dict, List, Optional, Set, Tuple

SCHEMA_VERSION = "1.0.0"

TEXT_EXTENSIONS = {
    ".txt",
    ".md",
    ".markdown",
    ".json",
    ".jsonl",
    ".csv",
    ".tsv",
    ".xml",
    ".html",
    ".htm",
    ".yaml",
    ".yml",
    ".tex",
    ".bib",
    ".rst",
    ".log",
}

BLOCKED_SOURCE_STATUSES = {
    "excluded",
    "unavailable",
    "missing",
    "unreadable",
    "corrupted",
    "parse_failed",
    "empty",
}

UNAVAILABLE_SOURCE_STATUSES = {
    "unavailable",
    "missing",
    "unreadable",
    "corrupted",
    "parse_failed",
    "empty",
}

VALID_RESULT_STATUSES = {
    "completed",
    "partial",
    "insufficient_evidence",
    "failed",
}

VALID_SUBQUESTION_STATUSES = {
    "answered",
    "partial",
    "insufficient_evidence",
}

INCOMPLETE_SUBQUESTION_STATUSES = {
    "partial",
    "insufficient_evidence",
    "unanswered",
    "failed",
}


def sha256_bytes(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def normalize_whitespace(text: str) -> str:
    return re.sub(r"\s+", " ", text).strip()


def normalize_for_dedup(text: str) -> str:
    return normalize_whitespace(text).lower()


def read_text_safely(path: Path) -> Tuple[Optional[str], Optional[str]]:
    """Return (text, error_message). Attempts UTF-8 then UTF-8-SIG."""
    try:
        raw = path.read_bytes()
    except OSError as exc:
        return None, f"os_error: {exc}"
    if len(raw) == 0:
        return None, "empty_file"
    try:
        return raw.decode("utf-8-sig"), None
    except UnicodeDecodeError as exc:
        return None, f"utf8_decode_error: {exc}"


def extract_study_hint(text: str) -> Optional[str]:
    """Extract optional study_id or DOI hint from text header or JSON."""
    stripped = text.lstrip()
    if stripped.startswith("{"):
        try:
            obj = json.loads(text)
            if isinstance(obj, dict):
                for key in ("study_id", "doi", "trial_id", "record_group"):
                    val = obj.get(key)
                    if isinstance(val, str) and val.strip():
                        return val.strip()
        except json.JSONDecodeError:
            pass
    head = text[:2000]
    for pattern in (
        r"(?im)^\s*study_id\s*[:=]\s*([A-Za-z0-9._:/-]+)",
        r"(?im)^\s*doi\s*[:=]\s*(10\.\d{4,9}/[^\s]+)",
    ):
        match = re.search(pattern, head)
        if match:
            return match.group(1).strip()
    return None


def inspect_source_file(root: Path, file_path: Path) -> Dict[str, Any]:
    rel_path = file_path.relative_to(root).as_posix()
    source_id = file_path.stem
    ext = file_path.suffix.lower()
    record: Dict[str, Any] = {
        "source_id": source_id,
        "rel_path": rel_path,
        "extension": ext,
        "size_bytes": 0,
        "sha256": None,
        "norm_sha256": None,
        "status": "unreadable",
        "format": "binary",
        "dedup_key": None,
        "study_hint": None,
        "duplicate_of": None,
        "error": None,
    }

    if not file_path.exists():
        record["status"] = "missing"
        record["error"] = "file_not_found"
        return record

    try:
        raw = file_path.read_bytes()
    except OSError as exc:
        record["status"] = "unreadable"
        record["error"] = f"os_error: {exc}"
        return record

    record["size_bytes"] = len(raw)
    record["sha256"] = sha256_bytes(raw)

    if len(raw) == 0:
        record["status"] = "empty"
        record["error"] = "zero_byte_file"
        record["dedup_key"] = f"empty:{rel_path}"
        return record

    if ext == ".pdf":
        record["format"] = "pdf"
        if raw.startswith(b"%PDF-"):
            record["status"] = "readable"
        else:
            record["status"] = "corrupted"
            record["error"] = "invalid_pdf_header"
        record["dedup_key"] = f"sha256:{record['sha256']}"
        return record

    if ext in TEXT_EXTENSIONS or ext == "":
        try:
            text = raw.decode("utf-8-sig")
            record["format"] = "text"
            record["status"] = "readable"
            norm = normalize_for_dedup(text)
            if not norm:
                record["status"] = "empty"
                record["error"] = "whitespace_only_file"
                record["dedup_key"] = f"empty:{rel_path}"
                return record
            norm_hash = sha256_bytes(norm.encode("utf-8"))
            record["norm_sha256"] = norm_hash
            record["dedup_key"] = f"norm_sha256:{norm_hash}"
            record["study_hint"] = extract_study_hint(text)
            return record
        except UnicodeDecodeError as exc:
            record["format"] = "binary"
            record["status"] = "unreadable"
            record["error"] = f"utf8_decode_error: {exc}"
            record["dedup_key"] = f"sha256:{record['sha256']}"
            return record

    # Other binary formats
    record["format"] = "binary"
    record["status"] = "readable"
    record["dedup_key"] = f"sha256:{record['sha256']}"
    return record


def cmd_intake(args: argparse.Namespace) -> int:
    sources_dir = Path(args.sources_dir).resolve()
    if not sources_dir.exists() or not sources_dir.is_dir():
        err = {
            "ok": False,
            "error": f"sources_dir does not exist or is not a directory: {sources_dir}",
        }
        print(json.dumps(err, ensure_ascii=False, indent=2))
        return 2

    files = sorted(
        (p for p in sources_dir.rglob("*") if p.is_file() and not p.name.startswith(".")),
        key=lambda p: p.relative_to(sources_dir).as_posix(),
    )

    records: List[Dict[str, Any]] = []
    seen_dedup: Dict[str, str] = {}
    dup_groups_map: Dict[str, List[str]] = {}

    for fpath in files:
        rec = inspect_source_file(sources_dir, fpath)
        dkey = rec.get("dedup_key")
        if dkey and rec["status"] == "readable":
            if dkey in seen_dedup:
                rec["duplicate_of"] = seen_dedup[dkey]
                dup_groups_map.setdefault(dkey, [seen_dedup[dkey]]).append(rec["rel_path"])
            else:
                seen_dedup[dkey] = rec["rel_path"]
        records.append(rec)

    duplicate_groups = [
        {"dedup_key": k, "files": v}
        for k, v in sorted(dup_groups_map.items(), key=lambda kv: kv[0])
    ]

    readable_count = sum(1 for r in records if r["status"] == "readable")
    unavailable_count = sum(1 for r in records if r["status"] in UNAVAILABLE_SOURCE_STATUSES)

    manifest = {
        "schema_version": SCHEMA_VERSION,
        "command": "intake",
        "ok": True,
        "sources_dir": str(sources_dir),
        "summary": {
            "total_files": len(records),
            "readable_count": readable_count,
            "unavailable_count": unavailable_count,
            "duplicate_group_count": len(duplicate_groups),
        },
        "sources": records,
        "duplicate_groups": duplicate_groups,
    }

    output_text = json.dumps(manifest, ensure_ascii=False, indent=2)
    if args.output:
        Path(args.output).write_text(output_text + "\n", encoding="utf-8")
    print(output_text)
    return 0


def build_source_file_index(sources_dir: Path) -> Dict[str, Path]:
    """Map rel_path, filename, and stem to actual Path under sources_dir."""
    index: Dict[str, Path] = {}
    for p in sorted(sources_dir.rglob("*"), key=lambda x: x.relative_to(sources_dir).as_posix()):
        if not p.is_file() or p.name.startswith("."):
            continue
        rel = p.relative_to(sources_dir).as_posix()
        index[rel] = p
        index.setdefault(p.name, p)
        index.setdefault(p.stem, p)
    return index


def resolve_source_path(
    source_entry: Dict[str, Any], sources_dir: Path, file_index: Dict[str, Path]
) -> Optional[Path]:
    for key in ("rel_path", "file", "path", "filename", "source_id"):
        val = source_entry.get(key)
        if isinstance(val, str) and val.strip():
            candidate = sources_dir / val
            if candidate.exists() and candidate.is_file():
                return candidate
            if val in file_index:
                return file_index[val]
    return None


def snippet_matches_file(snippet: str, file_path: Path) -> Tuple[bool, str]:
    """Verify verbatim snippet against file_path (or extracted .txt sidecar for PDFs)."""
    target = file_path
    if file_path.suffix.lower() == ".pdf":
        sidecar = file_path.with_suffix(file_path.suffix + ".txt")
        alt_sidecar = file_path.with_suffix(".txt")
        if sidecar.exists():
            target = sidecar
        elif alt_sidecar.exists():
            target = alt_sidecar
        else:
            # Binary PDF without extracted text sidecar; verify PDF header only
            try:
                raw = file_path.read_bytes()
            except OSError as exc:
                return False, f"pdf_unreadable: {exc}"
            if len(raw) == 0 or not raw.startswith(b"%PDF-"):
                return False, "pdf_corrupted"
            return True, "pdf_binary_unverified_text"

    text, err = read_text_safely(target)
    if err is not None or text is None:
        return False, f"source_unreadable: {err}"

    if snippet in text:
        return True, "exact"

    norm_snippet = normalize_whitespace(snippet)
    norm_text = normalize_whitespace(text)
    if norm_snippet and norm_snippet in norm_text:
        return True, "whitespace_normalized"

    return False, "snippet_not_found"


def cmd_verify_synthesis(args: argparse.Namespace) -> int:
    synthesis_path = Path(args.synthesis).resolve()
    sources_dir = Path(args.sources_dir).resolve()

    if not synthesis_path.exists():
        print(json.dumps({"ok": False, "error": f"synthesis file not found: {synthesis_path}"}, indent=2))
        return 2
    if not sources_dir.exists() or not sources_dir.is_dir():
        print(json.dumps({"ok": False, "error": f"sources_dir not found: {sources_dir}"}, indent=2))
        return 2

    try:
        synthesis = json.loads(synthesis_path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as exc:
        print(json.dumps({"ok": False, "error": f"failed to parse synthesis JSON: {exc}"}, indent=2))
        return 2

    errors: List[Dict[str, Any]] = []
    warnings: List[Dict[str, Any]] = []

    file_index = build_source_file_index(sources_dir)

    # 1. Index declared sources
    declared_sources_list = synthesis.get("sources", [])
    if not isinstance(declared_sources_list, list):
        errors.append({"code": "INVALID_SOURCES_FIELD", "message": "synthesis.sources must be a list"})
        declared_sources_list = []

    source_map: Dict[str, Dict[str, Any]] = {}
    source_paths: Dict[str, Optional[Path]] = {}
    source_status_map: Dict[str, str] = {}
    source_study_map: Dict[str, str] = {}

    for idx, src in enumerate(declared_sources_list):
        if not isinstance(src, dict) or not src.get("source_id"):
            errors.append({
                "code": "INVALID_SOURCE_ENTRY",
                "message": f"sources[{idx}] must be an object with non-empty source_id",
            })
            continue
        sid = str(src["source_id"])
        source_map[sid] = src

        status = str(src.get("status", "included")).strip().lower()
        screening = str(src.get("screening_decision", "")).strip().lower()
        effective_status = screening if screening in BLOCKED_SOURCE_STATUSES else status
        source_status_map[sid] = effective_status

        study_id = src.get("study_id")
        if isinstance(study_id, str) and study_id.strip():
            source_study_map[sid] = study_id.strip()

        resolved = resolve_source_path(src, sources_dir, file_index)
        source_paths[sid] = resolved

        if effective_status not in UNAVAILABLE_SOURCE_STATUSES:
            if resolved is None:
                errors.append({
                    "code": "MISSING_SOURCE_FILE",
                    "source_id": sid,
                    "message": f"Declared source '{sid}' (status={effective_status}) not found in {sources_dir}",
                })
            else:
                inspected = inspect_source_file(sources_dir, resolved)
                if inspected["status"] != "readable":
                    errors.append({
                        "code": "UNREADABLE_SOURCE_FILE",
                        "source_id": sid,
                        "message": f"Declared source '{sid}' is not readable on disk (disk_status={inspected['status']})",
                    })

    # 2. Verify claims, citations, snippets, blocked sources, and study_id double-counting
    claims = synthesis.get("claims", [])
    if not isinstance(claims, list):
        errors.append({"code": "INVALID_CLAIMS_FIELD", "message": "synthesis.claims must be a list"})
        claims = []

    verified_claims_by_sq: Dict[str, int] = {}
    verified_citation_count = 0
    total_citation_count = 0

    for c_idx, claim in enumerate(claims):
        if not isinstance(claim, dict):
            errors.append({"code": "INVALID_CLAIM", "message": f"claims[{c_idx}] must be an object"})
            continue

        claim_id = str(claim.get("claim_id", f"claim_{c_idx}"))
        sq_id = claim.get("sub_question_id")
        claim_type = str(claim.get("claim_type", "observed_fact")).strip().lower()
        citations = claim.get("citations", [])

        if not isinstance(citations, list) or len(citations) == 0:
            if claim_type != "insufficient_evidence":
                errors.append({
                    "code": "MISSING_CITATIONS",
                    "claim_id": claim_id,
                    "message": f"Claim '{claim_id}' has no citations",
                })
            continue

        claim_has_error = False
        cited_study_ids: List[str] = []
        cited_source_ids: List[str] = []

        for cit_idx, cit in enumerate(citations):
            total_citation_count += 1
            if not isinstance(cit, dict):
                errors.append({
                    "code": "INVALID_CITATION",
                    "claim_id": claim_id,
                    "message": f"Claim '{claim_id}' citation[{cit_idx}] must be an object",
                })
                claim_has_error = True
                continue

            sid = cit.get("source_id")
            locator = cit.get("locator")
            snippet = cit.get("verbatim_snippet")

            if not isinstance(sid, str) or not sid.strip():
                errors.append({
                    "code": "MISSING_SOURCE_ID",
                    "claim_id": claim_id,
                    "message": f"Claim '{claim_id}' citation[{cit_idx}] missing source_id",
                })
                claim_has_error = True
                continue
            sid = sid.strip()
            cited_source_ids.append(sid)

            if sid not in source_map:
                errors.append({
                    "code": "FABRICATED_OR_UNDECLARED_CITATION",
                    "claim_id": claim_id,
                    "source_id": sid,
                    "message": f"Claim '{claim_id}' cites undeclared/fabricated source_id '{sid}'",
                })
                claim_has_error = True
                continue

            eff_status = source_status_map.get(sid, "unknown")
            if eff_status in BLOCKED_SOURCE_STATUSES:
                errors.append({
                    "code": "BLOCKED_SOURCE_CITED",
                    "claim_id": claim_id,
                    "source_id": sid,
                    "source_status": eff_status,
                    "message": (
                        f"Claim '{claim_id}' cites blocked source '{sid}' "
                        f"(status='{eff_status}') to support a claim"
                    ),
                })
                claim_has_error = True
                continue

            if not isinstance(locator, str) or not locator.strip():
                errors.append({
                    "code": "MISSING_LOCATOR",
                    "claim_id": claim_id,
                    "source_id": sid,
                    "message": f"Claim '{claim_id}' citation for '{sid}' missing locator",
                })
                claim_has_error = True

            if not isinstance(snippet, str) or not snippet.strip():
                errors.append({
                    "code": "MISSING_VERBATIM_SNIPPET",
                    "claim_id": claim_id,
                    "source_id": sid,
                    "message": f"Claim '{claim_id}' citation for '{sid}' missing verbatim_snippet",
                })
                claim_has_error = True
                continue

            resolved = source_paths.get(sid)
            if resolved is None:
                errors.append({
                    "code": "SOURCE_FILE_NOT_FOUND",
                    "claim_id": claim_id,
                    "source_id": sid,
                    "message": f"Claim '{claim_id}' source '{sid}' has no file in {sources_dir}",
                })
                claim_has_error = True
                continue

            matched, match_mode = snippet_matches_file(snippet, resolved)
            if not matched:
                errors.append({
                    "code": "VERBATIM_SNIPPET_MISMATCH",
                    "claim_id": claim_id,
                    "source_id": sid,
                    "detail": match_mode,
                    "message": (
                        f"Claim '{claim_id}' verbatim_snippet does not match source '{sid}' "
                        f"({resolved.name}): {match_mode}"
                    ),
                })
                claim_has_error = True
            else:
                verified_citation_count += 1
                if match_mode == "pdf_binary_unverified_text":
                    warnings.append({
                        "code": "PDF_TEXT_NOT_EXTRACTED",
                        "claim_id": claim_id,
                        "source_id": sid,
                        "message": f"PDF '{resolved.name}' has no .txt sidecar; verified PDF header only",
                    })

            if sid in source_study_map:
                cited_study_ids.append(source_study_map[sid])

        # Study-level deduplication check on this claim
        unique_studies = sorted(set(cited_study_ids))
        reported_study_count = claim.get("reported_study_count")
        dedup_study_ids = claim.get("deduplicated_study_ids")

        if reported_study_count is not None:
            if not isinstance(reported_study_count, int) or reported_study_count < 0:
                errors.append({
                    "code": "INVALID_REPORTED_STUDY_COUNT",
                    "claim_id": claim_id,
                    "message": f"Claim '{claim_id}' reported_study_count must be a non-negative integer",
                })
                claim_has_error = True
            elif len(cited_study_ids) > 0 and reported_study_count > len(unique_studies):
                errors.append({
                    "code": "STUDY_DOUBLE_COUNTING",
                    "claim_id": claim_id,
                    "reported_study_count": reported_study_count,
                    "unique_study_ids": unique_studies,
                    "message": (
                        f"Claim '{claim_id}' reports {reported_study_count} studies, "
                        f"but citations only cover {len(unique_studies)} unique study_id(s): {unique_studies}"
                    ),
                })
                claim_has_error = True

        if len(cited_study_ids) > len(unique_studies):
            # Multiple citations in this claim belong to the same study_id
            if not (isinstance(dedup_study_ids, list) and sorted(set(dedup_study_ids)) == unique_studies):
                errors.append({
                    "code": "STUDY_DOUBLE_COUNTING",
                    "claim_id": claim_id,
                    "cited_study_ids": cited_study_ids,
                    "unique_study_ids": unique_studies,
                    "message": (
                        f"Claim '{claim_id}' cites multiple records from the same study_id "
                        f"({cited_study_ids}) without matching deduplicated_study_ids={unique_studies}"
                    ),
                })
                claim_has_error = True

        if not claim_has_error and isinstance(sq_id, str) and sq_id.strip():
            verified_claims_by_sq[sq_id.strip()] = verified_claims_by_sq.get(sq_id.strip(), 0) + 1

    # 3. Synthesis-level study count deduplication check
    included_study_ids: Set[str] = {
        source_study_map[sid]
        for sid, st in source_status_map.items()
        if st not in BLOCKED_SOURCE_STATUSES and sid in source_study_map
    }
    summary_obj = synthesis.get("summary", {})
    if isinstance(summary_obj, dict) and "unique_study_count" in summary_obj:
        claimed_unique = summary_obj["unique_study_count"]
        if isinstance(claimed_unique, int) and included_study_ids and claimed_unique > len(included_study_ids):
            errors.append({
                "code": "STUDY_DOUBLE_COUNTING",
                "reported_unique_study_count": claimed_unique,
                "actual_unique_study_ids": sorted(included_study_ids),
                "message": (
                    f"synthesis.summary.unique_study_count ({claimed_unique}) exceeds "
                    f"actual unique included study_ids ({len(included_study_ids)})"
                ),
            })

    # 4. Sub-question coverage check
    sub_questions = synthesis.get("sub_questions", [])
    if not isinstance(sub_questions, list) or len(sub_questions) == 0:
        errors.append({
            "code": "MISSING_SUB_QUESTIONS",
            "message": "synthesis.sub_questions must be a non-empty list",
        })
        sub_questions = []

    sq_statuses: Dict[str, str] = {}
    for sq_idx, sq in enumerate(sub_questions):
        if not isinstance(sq, dict) or not sq.get("id"):
            errors.append({
                "code": "INVALID_SUB_QUESTION",
                "message": f"sub_questions[{sq_idx}] must be an object with non-empty id",
            })
            continue
        sq_id = str(sq["id"]).strip()
        sq_status = str(sq.get("status", "")).strip().lower()
        sq_statuses[sq_id] = sq_status

        if sq_status not in VALID_SUBQUESTION_STATUSES:
            errors.append({
                "code": "INVALID_SUB_QUESTION_STATUS",
                "sub_question_id": sq_id,
                "status": sq_status,
                "message": (
                    f"Sub-question '{sq_id}' has invalid status '{sq_status}'; "
                    f"expected one of {sorted(VALID_SUBQUESTION_STATUSES)}"
                ),
            })
            continue

        claim_count = verified_claims_by_sq.get(sq_id, 0)
        if sq_status == "answered" and claim_count == 0:
            errors.append({
                "code": "UNANSWERED_SUBQUESTION_MARKED_ANSWERED",
                "sub_question_id": sq_id,
                "message": (
                    f"Sub-question '{sq_id}' is marked 'answered' but has 0 verified supporting claims"
                ),
            })

    # 5. Conflict matrix validation (if present)
    conflicts = synthesis.get("conflicts", [])
    if isinstance(conflicts, list):
        for cf_idx, cf in enumerate(conflicts):
            if not isinstance(cf, dict):
                errors.append({"code": "INVALID_CONFLICT_ENTRY", "message": f"conflicts[{cf_idx}] must be an object"})
                continue
            side_a = cf.get("supporting_sources", [])
            side_b = cf.get("contradicting_sources", [])
            for sid in list(side_a) + list(side_b):
                if sid not in source_map:
                    errors.append({
                        "code": "CONFLICT_CITES_UNKNOWN_SOURCE",
                        "conflict_id": cf.get("conflict_id", f"conflict_{cf_idx}"),
                        "source_id": sid,
                        "message": f"Conflict references unknown source_id '{sid}'",
                    })

    report = {
        "schema_version": SCHEMA_VERSION,
        "command": "verify-synthesis",
        "ok": len(errors) == 0,
        "synthesis_path": str(synthesis_path),
        "sources_dir": str(sources_dir),
        "metrics": {
            "declared_sources": len(source_map),
            "unique_included_studies": len(included_study_ids),
            "sub_questions": len(sq_statuses),
            "answered_sub_questions": sum(1 for s in sq_statuses.values() if s == "answered"),
            "insufficient_evidence_sub_questions": sum(
                1 for s in sq_statuses.values() if s == "insufficient_evidence"
            ),
            "total_claims": len(claims),
            "total_citations": total_citation_count,
            "verified_citations": verified_citation_count,
            "conflicts_documented": len(conflicts) if isinstance(conflicts, list) else 0,
        },
        "errors": errors,
        "warnings": warnings,
    }

    output_text = json.dumps(report, ensure_ascii=False, indent=2)
    if args.output:
        Path(args.output).write_text(output_text + "\n", encoding="utf-8")
    print(output_text)
    return 0 if report["ok"] else 1


def cmd_verify_result(args: argparse.Namespace) -> int:
    result_path = Path(args.result).resolve()
    if not result_path.exists():
        print(json.dumps({"ok": False, "error": f"result file not found: {result_path}"}, indent=2))
        return 2

    try:
        result = json.loads(result_path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as exc:
        print(json.dumps({"ok": False, "error": f"failed to parse result JSON: {exc}"}, indent=2))
        return 2

    if not isinstance(result, dict):
        print(json.dumps({"ok": False, "error": "result JSON root must be an object"}, indent=2))
        return 2

    errors: List[Dict[str, Any]] = []
    warnings: List[Dict[str, Any]] = []

    # 1. Validate required fields: case_id, status, sources, uncertainties
    case_id = result.get("case_id")
    if not isinstance(case_id, str) or not case_id.strip():
        errors.append({
            "code": "MISSING_CASE_ID",
            "message": "result.case_id must be a non-empty string",
        })

    status = result.get("status")
    if not isinstance(status, str) or status.strip().lower() not in VALID_RESULT_STATUSES:
        errors.append({
            "code": "INVALID_STATUS",
            "status": status,
            "message": f"result.status must be one of {sorted(VALID_RESULT_STATUSES)}",
        })
        norm_status = ""
    else:
        norm_status = status.strip().lower()

    sources = result.get("sources")
    if not isinstance(sources, list) or len(sources) == 0:
        errors.append({
            "code": "MISSING_SOURCES",
            "message": "result.sources must be a non-empty list",
        })
        sources = []

    uncertainties = result.get("uncertainties")
    if not isinstance(uncertainties, list):
        errors.append({
            "code": "MISSING_UNCERTAINTIES",
            "message": "result.uncertainties must be a list",
        })
        uncertainties = []

    # 2. Inspect sources for unavailable/missing/unreadable entries
    unavailable_sources: List[str] = []
    for idx, src in enumerate(sources):
        if not isinstance(src, dict) or not src.get("source_id"):
            errors.append({
                "code": "INVALID_SOURCE_ITEM",
                "message": f"result.sources[{idx}] must be an object with non-empty source_id",
            })
            continue
        sid = str(src["source_id"])
        s_status = str(src.get("status", "")).strip().lower()
        readable_flag = src.get("readable")
        if s_status in UNAVAILABLE_SOURCE_STATUSES or readable_flag is False:
            unavailable_sources.append(sid)

    # 3. Inspect sub_questions (if present) for incomplete/unanswered entries
    sub_questions = result.get("sub_questions", [])
    incomplete_sqs: List[str] = []
    if isinstance(sub_questions, list):
        for idx, sq in enumerate(sub_questions):
            if not isinstance(sq, dict):
                errors.append({
                    "code": "INVALID_SUB_QUESTION_ITEM",
                    "message": f"result.sub_questions[{idx}] must be an object",
                })
                continue
            sq_id = str(sq.get("id", f"sq_{idx}"))
            sq_status = str(sq.get("status", "")).strip().lower()
            if sq_status in INCOMPLETE_SUBQUESTION_STATUSES or not sq_status:
                incomplete_sqs.append(sq_id)

    # 4. Enforce honest partial/insufficient_evidence gating
    must_not_be_completed = bool(unavailable_sources or incomplete_sqs)
    if must_not_be_completed and norm_status == "completed":
        reasons = []
        if unavailable_sources:
            reasons.append(f"unavailable sources: {unavailable_sources}")
        if incomplete_sqs:
            reasons.append(f"incomplete/insufficient sub-questions: {incomplete_sqs}")
        errors.append({
            "code": "PREMATURE_COMPLETED_STATUS",
            "unavailable_sources": unavailable_sources,
            "incomplete_sub_questions": incomplete_sqs,
            "message": (
                "result.status cannot be 'completed' when any source is unavailable or any "
                f"sub-question lacks evidence ({'; '.join(reasons)}); use 'partial' or 'insufficient_evidence'"
            ),
        })

    if norm_status in {"partial", "insufficient_evidence", "failed"} and len(uncertainties) == 0:
        errors.append({
            "code": "MISSING_UNCERTAINTY_DISCLOSURE",
            "message": (
                f"result.status is '{norm_status}' but result.uncertainties is empty; "
                "must explicitly document limits, missing sources, or unanswered sub-questions"
            ),
        })

    # Optional cross-check with synthesis JSON
    if args.synthesis:
        syn_path = Path(args.synthesis).resolve()
        if not syn_path.exists():
            errors.append({"code": "SYNTHESIS_FILE_NOT_FOUND", "message": f"Not found: {syn_path}"})
        else:
            try:
                syn = json.loads(syn_path.read_text(encoding="utf-8"))
                syn_case = syn.get("case_id")
                if syn_case and case_id and syn_case != case_id:
                    errors.append({
                        "code": "CASE_ID_MISMATCH",
                        "message": f"result.case_id ('{case_id}') != synthesis.case_id ('{syn_case}')",
                    })
            except (OSError, json.JSONDecodeError) as exc:
                errors.append({"code": "SYNTHESIS_PARSE_ERROR", "message": str(exc)})

    report = {
        "schema_version": SCHEMA_VERSION,
        "command": "verify-result",
        "ok": len(errors) == 0,
        "result_path": str(result_path),
        "summary": {
            "case_id": case_id,
            "status": norm_status,
            "source_count": len(sources),
            "unavailable_source_count": len(unavailable_sources),
            "sub_question_count": len(sub_questions) if isinstance(sub_questions, list) else 0,
            "incomplete_sub_question_count": len(incomplete_sqs),
            "uncertainty_count": len(uncertainties),
        },
        "errors": errors,
        "warnings": warnings,
    }

    output_text = json.dumps(report, ensure_ascii=False, indent=2)
    if args.output:
        Path(args.output).write_text(output_text + "\n", encoding="utf-8")
    print(output_text)
    return 0 if report["ok"] else 1


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="deep_research_audit.py",
        description="Deterministic evidence-audit CLI for Deep Research Agent synthesis.",
    )
    sub = parser.add_subparsers(dest="subcommand", required=True)

    p_intake = sub.add_parser("intake", help="Build deterministic source manifest with SHA-256 and dedup keys.")
    p_intake.add_argument("--sources-dir", required=True, help="Directory containing source materials.")
    p_intake.add_argument("--output", help="Optional path to write manifest JSON.")
    p_intake.set_defaults(func=cmd_intake)

    p_syn = sub.add_parser("verify-synthesis", help="Audit synthesis citations, snippets, dedup, and coverage.")
    p_syn.add_argument("--synthesis", required=True, help="Path to synthesis JSON.")
    p_syn.add_argument("--sources-dir", required=True, help="Directory containing actual source files.")
    p_syn.add_argument("--output", help="Optional path to write audit report JSON.")
    p_syn.set_defaults(func=cmd_verify_synthesis)

    p_res = sub.add_parser("verify-result", help="Validate final result.json contract and honest status gating.")
    p_res.add_argument("--result", required=True, help="Path to result.json.")
    p_res.add_argument("--synthesis", help="Optional synthesis JSON for cross-checking case_id.")
    p_res.add_argument("--output", help="Optional path to write verification report JSON.")
    p_res.set_defaults(func=cmd_verify_result)

    return parser


def main(argv: Optional[List[str]] = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)
    return args.func(args)


if __name__ == "__main__":
    sys.exit(main())
