#!/usr/bin/env python3
"""Deterministic structural & grounding auditor for source-linked bilingual terminology outputs.

Usage:
    python3 <skill_dir>/scripts/terminology_audit.py verify <output_dir> [--input <input.json>] [--strict]

Pure Python 3 standard library. Emits structured JSON to stdout.
Exits 0 by default (non-blocking); exits 1 with --strict when hard errors exist.
Structural checks complement, and never replace, domain/semantic verification.
"""

from __future__ import annotations

import argparse
import json
import re
import sys
from collections import defaultdict
from pathlib import Path
from typing import Any

REQUIRED_FILES = (
    "terms.json",
    "pending.json",
    "sources.json",
    "evidence.json",
    "changes.json",
    "run-log.json",
    "summary.md",
)

VALID_SUPPORT_TYPES = frozenset({"term_usage", "definition", "bilingual_mapping"})
VALID_ACTORS = frozenset({"agent", "human", "system", "reviewer", "editor"})
UNREAD_STATUSES = frozenset({"unread", "missing", "access_failed"})


def _norm_ws(text: str) -> str:
    return " ".join(text.split())


def _load_json(path: Path, errors: list[dict[str, Any]]) -> Any:
    if not path.exists():
        errors.append(
            {
                "code": "missing_file",
                "file": path.name,
                "message": f"Required file is missing: {path.name}",
            }
        )
        return None
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except Exception as exc:  # noqa: BLE001
        errors.append(
            {
                "code": "invalid_json",
                "file": path.name,
                "message": f"Failed to parse JSON in {path.name}: {exc}",
            }
        )
        return None


def _load_input_context(
    input_path: Path | None,
    warnings: list[dict[str, Any]],
) -> tuple[list[str], list[str]]:
    """Return (normalized_source_card_texts, expected_request_ids) from --input."""
    card_texts: list[str] = []
    expected_request_ids: list[str] = []
    if input_path is None:
        return card_texts, expected_request_ids

    if not input_path.exists():
        warnings.append(
            {
                "code": "input_file_not_found",
                "file": str(input_path),
                "message": f"Optional --input path does not exist: {input_path}",
            }
        )
        return card_texts, expected_request_ids

    try:
        inp = json.loads(input_path.read_text(encoding="utf-8"))
    except Exception as exc:  # noqa: BLE001
        warnings.append(
            {
                "code": "invalid_input_json",
                "file": str(input_path),
                "message": f"Could not parse --input JSON: {exc}",
            }
        )
        return card_texts, expected_request_ids

    if not isinstance(inp, dict):
        return card_texts, expected_request_ids

    base_dir = input_path.parent

    # Discover source-cards directories or files
    card_candidates: list[Path] = []
    for key in ("source_cards", "source_cards_dir", "source-cards"):
        val = inp.get(key)
        if isinstance(val, str) and val.strip():
            card_candidates.append((base_dir / val).resolve())
        elif isinstance(val, list):
            for item in val:
                if isinstance(item, str) and item.strip():
                    card_candidates.append((base_dir / item).resolve())
    default_cards_dir = (base_dir / "source-cards").resolve()
    if default_cards_dir.exists() and default_cards_dir not in card_candidates:
        card_candidates.append(default_cards_dir)

    seen_files: set[Path] = set()
    for cand in card_candidates:
        if cand.is_dir():
            for fp in sorted(cand.rglob("*")):
                if fp.is_file() and fp.suffix.lower() in {".md", ".txt", ".json"} and fp not in seen_files:
                    seen_files.add(fp)
                    try:
                        card_texts.append(_norm_ws(fp.read_text(encoding="utf-8")))
                    except Exception:  # noqa: BLE001
                        pass
        elif cand.is_file() and cand not in seen_files:
            seen_files.add(cand)
            try:
                card_texts.append(_norm_ws(cand.read_text(encoding="utf-8")))
            except Exception:  # noqa: BLE001
                pass

    # Discover expected change request IDs
    cr_val = inp.get("change_requests") or inp.get("change-requests")
    cr_data: Any = None
    if isinstance(cr_val, str) and cr_val.strip():
        cr_path = (base_dir / cr_val).resolve()
        if cr_path.exists():
            try:
                cr_data = json.loads(cr_path.read_text(encoding="utf-8"))
            except Exception:  # noqa: BLE001
                cr_data = None
    elif isinstance(cr_val, (list, dict)):
        cr_data = cr_val

    cr_items: list[Any] = []
    if isinstance(cr_data, dict):
        for key in ("requests", "change_requests", "items"):
            if isinstance(cr_data.get(key), list):
                cr_items = cr_data[key]
                break
    elif isinstance(cr_data, list):
        cr_items = cr_data

    for item in cr_items:
        if isinstance(item, dict):
            rid = item.get("request_id") or item.get("id")
            if isinstance(rid, str) and rid.strip():
                expected_request_ids.append(rid.strip())

    return card_texts, expected_request_ids


def _extract_merge_ids(change: dict[str, Any]) -> tuple[str | None, str | None]:
    old_id: str | None = None
    for key in ("old_term_id", "merged_from_term_id", "from_term_id", "source_term_id"):
        val = change.get(key)
        if isinstance(val, str) and val.strip():
            old_id = val.strip()
            break
    if old_id is None:
        before = change.get("before")
        if isinstance(before, dict) and isinstance(before.get("term_id"), str) and before["term_id"].strip():
            old_id = before["term_id"].strip()
        elif isinstance(change.get("term_id"), str) and change["term_id"].strip():
            old_id = change["term_id"].strip()

    surviving_id: str | None = None
    for key in ("surviving_term_id", "retained_term_id", "target_term_id", "merged_into_term_id"):
        val = change.get(key)
        if isinstance(val, str) and val.strip():
            surviving_id = val.strip()
            break
    if surviving_id is None:
        after = change.get("after")
        if isinstance(after, dict):
            for key in ("surviving_term_id", "retained_term_id", "term_id"):
                val = after.get(key)
                if isinstance(val, str) and val.strip() and val.strip() != old_id:
                    surviving_id = val.strip()
                    break

    return old_id, surviving_id


def _has_human_review_basis(change: dict[str, Any], run_log: Any) -> bool:
    for key in ("human_review_note", "review_note", "reviewer_note", "reviewed_by"):
        val = change.get(key)
        if isinstance(val, str) and val.strip():
            return True
    if isinstance(run_log, dict):
        for key in ("human_edits", "human_revisions", "human_reviews"):
            val = run_log.get(key)
            if isinstance(val, list) and len(val) > 0:
                return True
            if isinstance(val, int) and val > 0:
                return True
            if isinstance(val, str) and val.strip() and val.strip().lower() not in {"none", "0", "false", "无"}:
                return True
    return False


def _extract_clause_numbers_near(text: str, keyword_pat: str, back_chars: int = 24, fwd_chars: int = 16) -> set[int]:
    nums: set[int] = set()
    for sentence in re.split(r"[\n。；;]", text):
        for m in re.finditer(keyword_pat, sentence, flags=re.IGNORECASE):
            start = max(0, m.start() - back_chars)
            end = min(len(sentence), m.end() + fwd_chars)
            window = sentence[start:end]
            for num_m in re.finditer(r"(?<![A-Za-z0-9_.-])(\d+)(?![A-Za-z0-9_.-])", window):
                nums.add(int(num_m.group(1)))
    return nums


def _check_summary_counts(
    summary_text: str,
    collected_count: int,
    pending_count: int,
    warnings: list[dict[str, Any]],
) -> None:
    collected_nums = _extract_clause_numbers_near(
        summary_text, r"(?:已?收录|collected)", back_chars=16, fwd_chars=16
    )
    if collected_nums and collected_count not in collected_nums:
        warnings.append(
            {
                "code": "summary_collected_count_mismatch",
                "file": "summary.md",
                "expected": collected_count,
                "observed": sorted(collected_nums),
                "message": (
                    f"summary.md does not reflect actual collected count ({collected_count}); "
                    f"observed near collected keywords: {sorted(collected_nums)}"
                ),
            }
        )

    pending_nums = _extract_clause_numbers_near(
        summary_text, r"(?:待补证|pending)", back_chars=24, fwd_chars=16
    )
    if pending_nums and pending_count not in pending_nums:
        if not (pending_count == 0 and re.search(r"无待补证|待补证(?:为)?(?:0|无)", summary_text)):
            warnings.append(
                {
                    "code": "summary_pending_count_mismatch",
                    "file": "summary.md",
                    "expected": pending_count,
                    "observed": sorted(pending_nums),
                    "message": (
                        f"summary.md does not reflect actual pending count ({pending_count}); "
                        f"observed near pending keywords: {sorted(pending_nums)}"
                    ),
                }
            )


def verify_output_dir(output_dir: Path, input_path: Path | None = None) -> dict[str, Any]:
    errors: list[dict[str, Any]] = []
    warnings: list[dict[str, Any]] = []

    if not output_dir.exists() or not output_dir.is_dir():
        errors.append(
            {
                "code": "invalid_output_dir",
                "file": str(output_dir),
                "message": f"Output directory does not exist or is not a directory: {output_dir}",
            }
        )
        return {
            "passed": False,
            "output_dir": str(output_dir),
            "errors": errors,
            "warnings": warnings,
            "stats": {},
        }

    card_texts, expected_request_ids = _load_input_context(input_path, warnings)

    terms_data = _load_json(output_dir / "terms.json", errors)
    pending_data = _load_json(output_dir / "pending.json", errors)
    sources_data = _load_json(output_dir / "sources.json", errors)
    evidence_data = _load_json(output_dir / "evidence.json", errors)
    changes_data = _load_json(output_dir / "changes.json", errors)
    run_log_data = _load_json(output_dir / "run-log.json", errors)

    raw_dir = output_dir / "raw"
    if not raw_dir.exists() or not any(raw_dir.iterdir()):
        warnings.append(
            {
                "code": "missing_raw_snapshot",
                "file": "raw/",
                "message": "raw/ snapshot directory is missing or empty; preserve original pre-revision outputs under raw/.",
            }
        )

    summary_path = output_dir / "summary.md"
    summary_text: str | None = None
    if not summary_path.exists():
        errors.append(
            {
                "code": "missing_file",
                "file": "summary.md",
                "message": "Required file is missing: summary.md",
            }
        )
    else:
        summary_text = summary_path.read_text(encoding="utf-8")
        if not summary_text.strip():
            errors.append(
                {
                    "code": "empty_summary",
                    "file": "summary.md",
                    "message": "summary.md is empty.",
                }
            )

    if run_log_data is not None and not isinstance(run_log_data, dict):
        errors.append(
            {
                "code": "invalid_schema",
                "file": "run-log.json",
                "message": "run-log.json must be a JSON object.",
            }
        )
    elif isinstance(run_log_data, dict) and not run_log_data:
        warnings.append(
            {
                "code": "empty_run_log",
                "file": "run-log.json",
                "message": "run-log.json is an empty object.",
            }
        )

    # 1. ID uniqueness, non-overlap, and status checks
    collected_terms: list[dict[str, Any]] = []
    if isinstance(terms_data, dict) and isinstance(terms_data.get("terms"), list):
        collected_terms = [t for t in terms_data["terms"] if isinstance(t, dict)]
        if len(collected_terms) != len(terms_data["terms"]):
            errors.append(
                {
                    "code": "invalid_schema",
                    "file": "terms.json",
                    "message": "All entries in terms.json['terms'] must be JSON objects.",
                }
            )
    elif terms_data is not None:
        errors.append(
            {
                "code": "invalid_schema",
                "file": "terms.json",
                "message": "terms.json must be an object containing a 'terms' array.",
            }
        )

    pending_terms: list[dict[str, Any]] = []
    if isinstance(pending_data, dict) and isinstance(pending_data.get("terms"), list):
        pending_terms = [t for t in pending_data["terms"] if isinstance(t, dict)]
        if len(pending_terms) != len(pending_data["terms"]):
            errors.append(
                {
                    "code": "invalid_schema",
                    "file": "pending.json",
                    "message": "All entries in pending.json['terms'] must be JSON objects.",
                }
            )
    elif pending_data is not None:
        errors.append(
            {
                "code": "invalid_schema",
                "file": "pending.json",
                "message": "pending.json must be an object containing a 'terms' array.",
            }
        )

    collected_ids: set[str] = set()
    for idx, term in enumerate(collected_terms):
        tid = term.get("term_id")
        if not isinstance(tid, str) or not tid.strip():
            errors.append(
                {
                    "code": "missing_term_id",
                    "file": "terms.json",
                    "index": idx,
                    "message": f"terms.json[{idx}] is missing a valid term_id.",
                }
            )
        else:
            if tid in collected_ids:
                errors.append(
                    {
                        "code": "duplicate_term_id",
                        "file": "terms.json",
                        "term_id": tid,
                        "message": f"Duplicate term_id in terms.json: {tid}",
                    }
                )
            collected_ids.add(tid)
        if term.get("status") != "collected":
            errors.append(
                {
                    "code": "invalid_term_status",
                    "file": "terms.json",
                    "term_id": tid,
                    "status": term.get("status"),
                    "message": f"terms.json entry {tid!r} must have status='collected', got {term.get('status')!r}.",
                }
            )

    pending_ids: set[str] = set()
    for idx, term in enumerate(pending_terms):
        tid = term.get("term_id")
        if not isinstance(tid, str) or not tid.strip():
            errors.append(
                {
                    "code": "missing_term_id",
                    "file": "pending.json",
                    "index": idx,
                    "message": f"pending.json[{idx}] is missing a valid term_id.",
                }
            )
        else:
            if tid in pending_ids:
                errors.append(
                    {
                        "code": "duplicate_term_id",
                        "file": "pending.json",
                        "term_id": tid,
                        "message": f"Duplicate term_id in pending.json: {tid}",
                    }
                )
            pending_ids.add(tid)
        if term.get("status") != "pending":
            errors.append(
                {
                    "code": "invalid_pending_status",
                    "file": "pending.json",
                    "term_id": tid,
                    "status": term.get("status"),
                    "message": f"pending.json entry {tid!r} must have status='pending', got {term.get('status')!r}.",
                }
            )

    for tid in sorted(collected_ids & pending_ids):
        errors.append(
            {
                "code": "cross_table_term_id_overlap",
                "file": "terms.json/pending.json",
                "term_id": tid,
                "message": f"term_id {tid!r} appears in both terms.json and pending.json.",
            }
        )

    all_term_ids = collected_ids | pending_ids

    # 2. Index sources.json
    sources_list: list[dict[str, Any]] = []
    if isinstance(sources_data, dict) and isinstance(sources_data.get("sources"), list):
        sources_list = [s for s in sources_data["sources"] if isinstance(s, dict)]
    elif isinstance(sources_data, list):
        sources_list = [s for s in sources_data if isinstance(s, dict)]
    elif sources_data is not None:
        errors.append(
            {
                "code": "invalid_schema",
                "file": "sources.json",
                "message": "sources.json must be an object containing a 'sources' array.",
            }
        )

    source_map: dict[str, dict[str, Any]] = {}
    source_excerpts: dict[str, dict[str, str]] = {}
    source_all_quotes: dict[str, list[str]] = {}
    source_work_id: dict[str, str] = {}
    source_reading_status: dict[str, str] = {}

    for idx, src in enumerate(sources_list):
        sid = src.get("source_id")
        if not isinstance(sid, str) or not sid.strip():
            errors.append(
                {
                    "code": "missing_source_id",
                    "file": "sources.json",
                    "index": idx,
                    "message": f"sources.json[{idx}] is missing a valid source_id.",
                }
            )
            continue
        if sid in source_map:
            errors.append(
                {
                    "code": "duplicate_source_id",
                    "file": "sources.json",
                    "source_id": sid,
                    "message": f"Duplicate source_id in sources.json: {sid}",
                }
            )
        source_map[sid] = src
        wid = src.get("work_id")
        if isinstance(wid, str) and wid.strip():
            source_work_id[sid] = wid.strip()

        rstatus = src.get("reading_status") or src.get("status")
        if isinstance(rstatus, str) and rstatus.strip():
            source_reading_status[sid] = rstatus.strip().lower()

        ex_map: dict[str, str] = {}
        all_q: list[str] = []
        excerpts = src.get("excerpts")
        if isinstance(excerpts, list):
            for ex in excerpts:
                if not isinstance(ex, dict):
                    continue
                ex_id = ex.get("excerpt_id")
                ex_q = ex.get("quote")
                norm_q = _norm_ws(ex_q) if isinstance(ex_q, str) else ""
                if isinstance(ex_id, str) and ex_id.strip():
                    ex_map[ex_id.strip()] = norm_q
                if norm_q:
                    all_q.append(norm_q)
        source_excerpts[sid] = ex_map
        source_all_quotes[sid] = all_q

    # 3. Evidence referential integrity, verbatim quote grounding, unread-source check & work_id dedup
    evidence_list: list[dict[str, Any]] = []
    if isinstance(evidence_data, dict) and isinstance(evidence_data.get("evidence"), list):
        evidence_list = [e for e in evidence_data["evidence"] if isinstance(e, dict)]
    elif isinstance(evidence_data, list):
        evidence_list = [e for e in evidence_data if isinstance(e, dict)]
    elif evidence_data is not None:
        errors.append(
            {
                "code": "invalid_schema",
                "file": "evidence.json",
                "message": "evidence.json must be an object containing an 'evidence' array.",
            }
        )

    evidence_ids: set[str] = set()
    term_work_sources: dict[tuple[str, str], set[str]] = defaultdict(set)

    for idx, ev in enumerate(evidence_list):
        eid = ev.get("evidence_id")
        if not isinstance(eid, str) or not eid.strip():
            errors.append(
                {
                    "code": "missing_evidence_id",
                    "file": "evidence.json",
                    "index": idx,
                    "message": f"evidence.json[{idx}] is missing a valid evidence_id.",
                }
            )
        else:
            if eid in evidence_ids:
                errors.append(
                    {
                        "code": "duplicate_evidence_id",
                        "file": "evidence.json",
                        "evidence_id": eid,
                        "message": f"Duplicate evidence_id in evidence.json: {eid}",
                    }
                )
            evidence_ids.add(eid)

        tid = ev.get("term_id")
        if not isinstance(tid, str) or tid not in all_term_ids:
            errors.append(
                {
                    "code": "dangling_evidence_term_id",
                    "file": "evidence.json",
                    "evidence_id": eid,
                    "term_id": tid,
                    "message": f"evidence {eid!r} references unknown term_id {tid!r}.",
                }
            )

        sid = ev.get("source_id")
        if not isinstance(sid, str) or sid not in source_map:
            errors.append(
                {
                    "code": "dangling_evidence_source_id",
                    "file": "evidence.json",
                    "evidence_id": eid,
                    "source_id": sid,
                    "message": f"evidence {eid!r} references unknown source_id {sid!r}.",
                }
            )
        else:
            if isinstance(tid, str) and tid in all_term_ids and sid in source_work_id:
                term_work_sources[(tid, source_work_id[sid])].add(sid)

            rstatus = source_reading_status.get(sid, "")
            quote = ev.get("quote")
            has_quote = isinstance(quote, str) and bool(quote.strip())
            if has_quote and rstatus in UNREAD_STATUSES:
                errors.append(
                    {
                        "code": "evidence_from_unread_source",
                        "file": "evidence.json",
                        "evidence_id": eid,
                        "source_id": sid,
                        "reading_status": rstatus,
                        "message": (
                            f"evidence {eid!r} cites a quote from source {sid!r} whose "
                            f"reading_status is {rstatus!r}."
                        ),
                    }
                )

            ex_id = ev.get("excerpt_id")
            ex_map = source_excerpts.get(sid, {})
            has_ex_id = isinstance(ex_id, str) and bool(ex_id.strip())
            if has_ex_id and ex_map and ex_id.strip() not in ex_map:
                errors.append(
                    {
                        "code": "dangling_evidence_excerpt_id",
                        "file": "evidence.json",
                        "evidence_id": eid,
                        "source_id": sid,
                        "excerpt_id": ex_id,
                        "message": f"evidence {eid!r} references unknown excerpt_id {ex_id!r} in source {sid!r}.",
                    }
                )

            if has_quote:
                norm_quote = _norm_ws(quote)
                if has_ex_id and ex_id.strip() in ex_map:
                    if norm_quote not in ex_map[ex_id.strip()]:
                        errors.append(
                            {
                                "code": "ungrounded_quote",
                                "file": "evidence.json",
                                "evidence_id": eid,
                                "source_id": sid,
                                "excerpt_id": ex_id,
                                "message": (
                                    f"evidence {eid!r} quote does not match verbatim inside "
                                    f"{sid!r}/{ex_id!r} excerpt."
                                ),
                            }
                        )
                else:
                    src_quotes = source_all_quotes.get(sid, [])
                    in_excerpts = any(norm_quote in ex_q for ex_q in src_quotes)
                    in_cards = any(norm_quote in ct for ct in card_texts)
                    if not in_excerpts and not in_cards:
                        if src_quotes or card_texts:
                            errors.append(
                                {
                                    "code": "ungrounded_quote",
                                    "file": "evidence.json",
                                    "evidence_id": eid,
                                    "source_id": sid,
                                    "message": (
                                        f"evidence {eid!r} quote does not match verbatim inside "
                                        f"source {sid!r} excerpts or loaded source cards."
                                    ),
                                }
                            )
                        else:
                            warnings.append(
                                {
                                    "code": "quote_unverified_no_excerpt_index",
                                    "file": "evidence.json",
                                    "evidence_id": eid,
                                    "source_id": sid,
                                    "message": (
                                        f"source {sid!r} has no inline excerpts and no --input source cards "
                                        f"were loaded to verify quote in {eid!r}."
                                    ),
                                }
                            )

        stype = ev.get("support_type")
        if not isinstance(stype, str) or stype not in VALID_SUPPORT_TYPES:
            warnings.append(
                {
                    "code": "non_standard_support_type",
                    "file": "evidence.json",
                    "evidence_id": eid,
                    "support_type": stype,
                    "message": (
                        f"evidence {eid!r} has non-standard support_type {stype!r}; "
                        f"expected one of {sorted(VALID_SUPPORT_TYPES)}."
                    ),
                }
            )

    for (tid, wid), sids in sorted(term_work_sources.items()):
        if len(sids) > 1:
            warnings.append(
                {
                    "code": "work_id_double_counted",
                    "file": "evidence.json",
                    "term_id": tid,
                    "work_id": wid,
                    "source_ids": sorted(sids),
                    "message": (
                        f"term {tid!r} cites multiple source_ids {sorted(sids)} sharing the same "
                        f"work_id {wid!r}; avoid double-counting as independent supports."
                    ),
                }
            )

    # Check evidence_ids referenced by terms.json and pending.json
    for fname, entries in (("terms.json", collected_terms), ("pending.json", pending_terms)):
        for entry in entries:
            tid = entry.get("term_id")
            ev_ids = entry.get("evidence_ids")
            if isinstance(ev_ids, list):
                for ref_eid in ev_ids:
                    if not isinstance(ref_eid, str) or ref_eid not in evidence_ids:
                        errors.append(
                            {
                                "code": "dangling_evidence_id",
                                "file": fname,
                                "term_id": tid,
                                "evidence_id": ref_eid,
                                "message": f"{fname} term {tid!r} references missing evidence_id {ref_eid!r}.",
                            }
                        )

    if isinstance(pending_data, dict):
        for aux_key in ("alias_reviews", "unverified_aliases"):
            aux_items = pending_data.get(aux_key)
            if isinstance(aux_items, list):
                for item in aux_items:
                    if not isinstance(item, dict):
                        continue
                    ev_ids = item.get("evidence_ids")
                    if isinstance(ev_ids, list):
                        for ref_eid in ev_ids:
                            if not isinstance(ref_eid, str) or ref_eid not in evidence_ids:
                                errors.append(
                                    {
                                        "code": "dangling_evidence_id",
                                        "file": "pending.json",
                                        "section": aux_key,
                                        "evidence_id": ref_eid,
                                        "message": (
                                            f"pending.json[{aux_key}] references missing "
                                            f"evidence_id {ref_eid!r}."
                                        ),
                                    }
                                )

    # 4. Change-log, actor, merge & request-outcome coverage
    changes_list: list[dict[str, Any]] = []
    if isinstance(changes_data, dict) and isinstance(changes_data.get("changes"), list):
        changes_list = [c for c in changes_data["changes"] if isinstance(c, dict)]
    elif isinstance(changes_data, list):
        changes_list = [c for c in changes_data if isinstance(c, dict)]
    elif changes_data is not None:
        errors.append(
            {
                "code": "invalid_schema",
                "file": "changes.json",
                "message": "changes.json must be an object containing a 'changes' array.",
            }
        )

    covered_request_ids: set[str] = set()
    if isinstance(changes_data, dict) and isinstance(changes_data.get("request_outcomes"), list):
        for ro in changes_data["request_outcomes"]:
            if isinstance(ro, dict):
                rid = ro.get("request_id") or ro.get("id")
                if isinstance(rid, str) and rid.strip():
                    covered_request_ids.add(rid.strip())

    for idx, ch in enumerate(changes_list):
        rids = ch.get("request_ids")
        if isinstance(rids, list):
            for rid in rids:
                if isinstance(rid, str) and rid.strip():
                    covered_request_ids.add(rid.strip())
        elif isinstance(ch.get("request_id"), str) and ch["request_id"].strip():
            covered_request_ids.add(ch["request_id"].strip())

        ev_ids = ch.get("evidence_ids")
        if isinstance(ev_ids, list):
            for ref_eid in ev_ids:
                if not isinstance(ref_eid, str) or ref_eid not in evidence_ids:
                    errors.append(
                        {
                            "code": "dangling_evidence_id",
                            "file": "changes.json",
                            "index": idx,
                            "evidence_id": ref_eid,
                            "message": f"changes.json[{idx}] references missing evidence_id {ref_eid!r}.",
                        }
                    )

        actor = ch.get("actor")
        if not isinstance(actor, str) or actor.strip().lower() not in VALID_ACTORS:
            errors.append(
                {
                    "code": "invalid_actor",
                    "file": "changes.json",
                    "index": idx,
                    "actor": actor,
                    "message": (
                        f"changes.json[{idx}] has invalid actor {actor!r}; "
                        f"expected one of {sorted(VALID_ACTORS)}."
                    ),
                }
            )
        elif actor.strip().lower() == "human":
            if not _has_human_review_basis(ch, run_log_data):
                errors.append(
                    {
                        "code": "unsubstantiated_human_actor",
                        "file": "changes.json",
                        "index": idx,
                        "message": (
                            f"changes.json[{idx}] claims actor='human' without a human review note "
                            "or non-empty human_edits/human_revisions record in run-log.json."
                        ),
                    }
                )

        action = ch.get("action")
        if isinstance(action, str) and "merge" in action.lower():
            old_id, surviving_id = _extract_merge_ids(ch)
            if not old_id or not surviving_id or old_id == surviving_id:
                errors.append(
                    {
                        "code": "incomplete_merge_record",
                        "file": "changes.json",
                        "index": idx,
                        "old_term_id": old_id,
                        "surviving_term_id": surviving_id,
                        "message": (
                            f"changes.json[{idx}] is a merge action but does not record distinct "
                            f"old -> surviving term IDs (old={old_id!r}, surviving={surviving_id!r})."
                        ),
                    }
                )

    for req_id in expected_request_ids:
        if req_id not in covered_request_ids:
            errors.append(
                {
                    "code": "missing_request_outcome",
                    "file": "changes.json",
                    "request_id": req_id,
                    "message": (
                        f"Request {req_id!r} from input change-requests is not covered in "
                        "changes.json request_outcomes or changes[].request_ids."
                    ),
                }
            )

    # 5. Summary count consistency
    if summary_text is not None and summary_text.strip():
        _check_summary_counts(summary_text, len(collected_terms), len(pending_terms), warnings)

    stats = {
        "collected_terms": len(collected_terms),
        "pending_terms": len(pending_terms),
        "sources": len(sources_list),
        "evidence": len(evidence_list),
        "changes": len(changes_list),
        "expected_requests": len(expected_request_ids),
        "covered_requests": len(covered_request_ids),
        "loaded_source_cards": len(card_texts),
        "error_count": len(errors),
        "warning_count": len(warnings),
    }

    return {
        "passed": len(errors) == 0,
        "output_dir": str(output_dir),
        "errors": errors,
        "warnings": warnings,
        "stats": stats,
    }


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        description="Deterministic structural & grounding auditor for terminology outputs."
    )
    sub = parser.add_subparsers(dest="command", required=True)
    p_verify = sub.add_parser("verify", help="Verify a terminology case output directory.")
    p_verify.add_argument("output_dir", type=Path, help="Path to case output directory.")
    p_verify.add_argument(
        "--input",
        dest="input_path",
        type=Path,
        default=None,
        help="Optional path to case input.json for source-cards/ grounding and change-requests coverage.",
    )
    p_verify.add_argument(
        "--strict",
        action="store_true",
        help="Exit with code 1 if any hard errors are found.",
    )

    args = parser.parse_args(argv)
    if args.command == "verify":
        report = verify_output_dir(args.output_dir, input_path=args.input_path)
        print(json.dumps(report, ensure_ascii=False, indent=2))
        if args.strict and not report["passed"]:
            return 1
        return 0
    return 0


if __name__ == "__main__":
    sys.exit(main())
