#!/usr/bin/env python3
"""Deterministic search and retrieval audit tooling (pure Python 3 stdlib).

Subcommands:
  dedup-records   --records <json> [--output <json>]
  verify-coverage --plan <json> --results <json> [--output <json>]
  verify-result   --result <json> [--output <json>]
"""

from __future__ import annotations

import argparse
from collections import defaultdict
from collections.abc import Iterable
import hashlib
import json
from pathlib import Path
import re
import sys
import unicodedata
from typing import Any

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from coverage import doi as normalize_doi
from first_evidence import json_bytes, json_doi


VALID_RESULT_STATUSES = {"complete", "partial", "failed", "blocked"}
ID_FIELDS = ("doi", "pmid", "arxiv_id")
HEALTHY_QUERY_STATUSES = {"complete", "ok", "success"}
DEGRADED_STATUS_TOKENS = {
    "failed",
    "error",
    "timeout",
    "timed_out",
    "rate_limited",
    "rate_limit",
    "throttled",
    "unobserved",
    "partial",
    "blocked",
    "unavailable",
    "denied",
    "forbidden",
    "unauthorized",
}
DEGRADED_KEYWORDS = (
    "timeout",
    "timed out",
    "timed_out",
    "rate limit",
    "rate-limit",
    "rate_limit",
    "throttl",
    "429",
    "503",
    "504",
    "502",
    "403",
    "401",
    "failed",
    "error",
    "unobserved",
)
LEAK_IDENTITY_STATUSES = {
    "excluded_version",
    "conflicting_doi",
    "conflicting_identifier",
    "pending_identity",
    "identity_pending",
}


def canonical_doi(raw: Any) -> str:
    value = normalize_doi(raw)
    return value if re.fullmatch(r"10\.\d{4,9}/[^\s\x00-\x1f]+", value) else ""


def canonical_pmid(raw: Any) -> str:
    if raw is None:
        return ""
    text = str(raw).strip()
    if not text:
        return ""
    cleaned = re.sub(
        r"^(?:https?://pubmed\.ncbi\.nlm\.nih\.gov/|pmid:\s*)",
        "",
        text,
        flags=re.IGNORECASE,
    ).strip().strip("/")
    if re.fullmatch(r"\d+", cleaned):
        return cleaned
    return ""


def canonical_arxiv(raw: Any) -> str:
    if raw is None:
        return ""
    text = str(raw).strip()
    if not text:
        return ""
    cleaned = re.sub(
        r"^(?:https?://arxiv\.org/(?:abs|pdf)/|arxiv:\s*)",
        "",
        text,
        flags=re.IGNORECASE,
    ).strip()
    cleaned = re.sub(r"\.pdf$", "", cleaned, flags=re.IGNORECASE)
    cleaned = re.sub(r"v\d+$", "", cleaned, flags=re.IGNORECASE)
    cleaned = cleaned.casefold()
    if re.fullmatch(r"(?:\d{4}\.\d{4,5}|[a-z\-]+(?:\.[a-z\-]+)?/\d{7})", cleaned):
        return cleaned
    return ""


def normalize_text(raw: Any) -> str:
    if raw is None:
        return ""
    value = unicodedata.normalize("NFKC", str(raw)).casefold()
    return " ".join(re.findall(r"[^\W_]+", value))


def canonical_year(raw: Any) -> str:
    if raw is None:
        return ""
    match = re.search(r"\b(1[89]\d{2}|20\d{2})\b", str(raw))
    return match.group(1) if match else ""


def extract_author_norm(record: dict[str, Any]) -> tuple[str, str]:
    """Return (normalized_author_for_comparison, display_author)."""
    raw_author = record.get("author")
    raw_authors = record.get("authors")
    display = ""
    if isinstance(raw_author, str) and raw_author.strip():
        display = raw_author.strip()
    elif isinstance(raw_authors, list) and raw_authors:
        first = raw_authors[0]
        if isinstance(first, dict):
            display = str(first.get("family") or first.get("name") or "").strip()
        else:
            display = str(first).strip()
    elif isinstance(raw_authors, str) and raw_authors.strip():
        display = raw_authors.split(";")[0].split(",")[0].strip()

    if not display:
        return "", ""
    # Extract primary surname token for robust comparison across "Smith, J." / "J. Smith" / "Smith"
    if "," in display:
        surname = display.split(",", 1)[0].strip()
    else:
        parts = [p for p in re.split(r"\s+", display) if p]
        surname = parts[-1] if parts else display
    return normalize_text(surname), display


def extract_venue_norm(record: dict[str, Any]) -> tuple[str, str]:
    for key in ("venue", "journal", "container_title", "source_venue"):
        val = record.get(key)
        if isinstance(val, str) and val.strip():
            return normalize_text(val), val.strip()
    return "", ""


def extract_identifiers(record: dict[str, Any], raw_doi: str | None) -> dict[str, str]:
    return {
        "doi": canonical_doi(raw_doi),
        "pmid": canonical_pmid(record.get("pmid")),
        "arxiv_id": canonical_arxiv(record.get("arxiv_id") or record.get("arxiv")),
    }


def load_json(path: Path) -> Any:
    return json.loads(path.read_text(encoding="utf-8"))


def emit_json(payload: dict[str, Any], output_path: Path | None) -> None:
    rendered = json.dumps(payload, ensure_ascii=False, indent=2) + "\n"
    if output_path is not None:
        output_path.parent.mkdir(parents=True, exist_ok=True)
        output_path.write_text(rendered, encoding="utf-8")
    sys.stdout.write(rendered)


class UnionFind:
    def __init__(self, n: int) -> None:
        self.parent = list(range(n))

    def find(self, x: int) -> int:
        while self.parent[x] != x:
            self.parent[x] = self.parent[self.parent[x]]
            x = self.parent[x]
        return x

    def union(self, a: int, b: int) -> None:
        ra, rb = self.find(a), self.find(b)
        if ra != rb:
            if ra < rb:
                self.parent[rb] = ra
            else:
                self.parent[ra] = rb


def _ids_conflict(id_a: dict[str, str], id_b: dict[str, str]) -> list[str]:
    conflicts = []
    for field in ID_FIELDS:
        if id_a[field] and id_b[field] and id_a[field] != id_b[field]:
            conflicts.append(field)
    return conflicts


def merge_safe_groups(
    accepted: UnionFind, parsed: list[dict[str, Any]], groups: Iterable[list[int]], basis: str
) -> list[dict[str, Any]]:
    # Evaluate the whole connected component before attaching any ambiguous bridge.
    # Starting with accepted roots preserves earlier DOI and alias decisions.
    proposed = UnionFind(len(parsed))
    for i in range(len(parsed)):
        proposed.union(i, accepted.find(i))
    for group in groups:
        for other in group[1:]:
            proposed.union(group[0], other)

    components: dict[int, list[int]] = defaultdict(list)
    for i in range(len(parsed)):
        components[proposed.find(i)].append(i)

    blocked = []
    for members in components.values():
        if len({accepted.find(i) for i in members}) == 1:
            continue
        conflicts = {}
        for field in ID_FIELDS:
            values = {parsed[i]["ids"][field] for i in members} - {""}
            if len(values) > 1:
                conflicts[field] = sorted(values)
        if conflicts:
            blocked.append({"basis": basis, "record_indices": members, "conflicting_identifiers": conflicts})
        else:
            for i in members[1:]:
                accepted.union(members[0], i)
    return blocked


def dedup_records(raw_data: Any) -> dict[str, Any]:
    if isinstance(raw_data, dict):
        raw_records = raw_data.get("records")
    else:
        raw_records = raw_data
    if not isinstance(raw_records, list):
        raise ValueError("Input must be a JSON list of records or an object containing a 'records' list")

    n = len(raw_records)
    uf = UnionFind(n)
    parsed: list[dict[str, Any]] = []
    by_exact_id: dict[tuple[str, str], list[int]] = defaultdict(list)
    by_title_year: dict[tuple[str, str], list[int]] = defaultdict(list)

    for idx, rec in enumerate(raw_records):
        if not isinstance(rec, dict):
            raise ValueError(f"Record at index {idx} must be a JSON object")
        pointer = f"/records/{idx}" if isinstance(raw_data, dict) else f"/{idx}"
        raw_doi = json_doi(rec, pointer)
        ids = extract_identifiers(rec, raw_doi)
        title_norm = normalize_text(rec.get("title"))
        year_norm = canonical_year(rec.get("year"))
        author_norm, author_display = extract_author_norm(rec)
        venue_norm, venue_display = extract_venue_norm(rec)
        entry = {
            "index": idx,
            "record": rec,
            "ids": ids,
            "raw_doi": raw_doi,
            "title_norm": title_norm,
            "year_norm": year_norm,
            "author_norm": author_norm,
            "author_display": author_display,
            "venue_norm": venue_norm,
            "venue_display": venue_display,
        }
        parsed.append(entry)
        for field in ID_FIELDS:
            if ids[field]:
                by_exact_id[(field, ids[field])].append(idx)
        if title_norm and year_norm:
            by_title_year[(title_norm, year_norm)].append(idx)

    for (field, _), indices in by_exact_id.items():
        if field == "doi":
            for other in indices[1:]:
                uf.union(indices[0], other)
    blocked_groups = merge_safe_groups(
        uf, parsed, (indices for (field, _), indices in by_exact_id.items() if field != "doi"),
        "catalogue_identifier",
    )

    # Preserve pairwise conflict diagnostics for consumers of the old format.
    identifier_conflict_pairs: list[dict[str, Any]] = []
    for (title_norm, year_norm), indices in sorted(by_title_year.items()):
        if len(indices) < 2:
            continue
        for i_pos in range(len(indices)):
            for j_pos in range(i_pos + 1, len(indices)):
                i_idx, j_idx = indices[i_pos], indices[j_pos]
                conflicts = _ids_conflict(parsed[i_idx]["ids"], parsed[j_idx]["ids"])
                if conflicts:
                    identifier_conflict_pairs.append(
                        {
                            "record_indices": [i_idx, j_idx],
                            "title_norm": title_norm,
                            "year": year_norm,
                            "conflicting_id_fields": conflicts,
                            "identifiers_a": parsed[i_idx]["ids"],
                            "identifiers_b": parsed[j_idx]["ids"],
                            "reason": "same_title_year_with_distinct_identifiers",
                        }
                    )
    blocked_groups.extend(merge_safe_groups(uf, parsed, by_title_year.values(), "title_year"))
    pending = {index for group in blocked_groups for index in group["record_indices"]}

    clusters: dict[int, list[int]] = defaultdict(list)
    for idx in range(n):
        clusters[uf.find(idx)].append(idx)

    deduped_records: list[dict[str, Any]] = []
    conflict_cluster_count = 0

    for root in sorted(clusters.keys()):
        member_indices = clusters[root]
        members = [parsed[i] for i in member_indices]

        dois = sorted({m["ids"]["doi"] for m in members if m["ids"]["doi"]})
        pmids = sorted({m["ids"]["pmid"] for m in members if m["ids"]["pmid"]})
        arxivs = sorted({m["ids"]["arxiv_id"] for m in members if m["ids"]["arxiv_id"]})

        match_keys: list[str] = []
        for d in dois:
            match_keys.append(f"doi:{d}")
        for p in pmids:
            match_keys.append(f"pmid:{p}")
        for a in arxivs:
            match_keys.append(f"arxiv:{a}")
        title_years = sorted(
            {f"{m['title_norm']}|{m['year_norm']}" for m in members if m["title_norm"] and m["year_norm"]}
        )
        for ty in title_years:
            match_keys.append(f"title_year:{ty}")

        if dois:
            canonical_id = f"doi:{dois[0]}"
        elif pmids:
            canonical_id = f"pmid:{pmids[0]}"
        elif arxivs:
            canonical_id = f"arxiv:{arxivs[0]}"
        elif title_years:
            digest = hashlib.sha256(title_years[0].encode("utf-8")).hexdigest()[:12]
            canonical_id = f"title_year:{digest}"
        else:
            canonical_id = f"record:{root}"

        # Provenance & sources
        provenance: list[dict[str, Any]] = []
        sources_set: set[str] = set()
        for m in members:
            rec = m["record"]
            src = str(rec.get("source") or rec.get("database") or "unknown").strip() or "unknown"
            sources_set.add(src)
            provenance.append(
                {
                    "record_index": m["index"],
                    "record_id": rec.get("id") or rec.get("record_id"),
                    "source": src,
                    "query_id": rec.get("query_id"),
                    "evidence": rec.get("evidence") or rec.get("url"),
                    "raw_identifiers": {
                        "doi": m["raw_doi"],
                        "pmid": rec.get("pmid"),
                        "arxiv_id": rec.get("arxiv_id") or rec.get("arxiv"),
                    },
                }
            )

        # Metadata conflict detection: year, author, venue, and identifier conflicts within merged cluster
        metadata_conflicts: list[dict[str, Any]] = []

        def check_field_conflict(field_name: str, values_by_src: list[tuple[str, str, str]]) -> None:
            # values_by_src: list of (norm_val, display_val, source)
            non_empty = [(nv, dv, s) for nv, dv, s in values_by_src if nv]
            distinct_norms = sorted({nv for nv, _, _ in non_empty})
            if len(distinct_norms) > 1:
                metadata_conflicts.append(
                    {
                        "field": field_name,
                        "normalized_values": distinct_norms,
                        "observed": [
                            {"source": s, "value": dv}
                            for _, dv, s in non_empty
                        ],
                    }
                )

        check_field_conflict(
            "year",
            [
                (
                    m["year_norm"],
                    str(m["record"].get("year", "")),
                    str(m["record"].get("source") or m["record"].get("database") or "unknown"),
                )
                for m in members
            ],
        )
        check_field_conflict(
            "author",
            [
                (
                    m["author_norm"],
                    m["author_display"],
                    str(m["record"].get("source") or m["record"].get("database") or "unknown"),
                )
                for m in members
            ],
        )
        check_field_conflict(
            "venue",
            [
                (
                    m["venue_norm"],
                    m["venue_display"],
                    str(m["record"].get("source") or m["record"].get("database") or "unknown"),
                )
                for m in members
            ],
        )
        for id_field, id_vals in (("doi", dois), ("pmid", pmids), ("arxiv_id", arxivs)):
            if len(id_vals) > 1:
                metadata_conflicts.append(
                    {
                        "field": id_field,
                        "normalized_values": id_vals,
                        "observed": [
                            {
                                "source": str(
                                    m["record"].get("source") or m["record"].get("database") or "unknown"
                                ),
                                "value": m["ids"][id_field],
                            }
                            for m in members
                            if m["ids"][id_field]
                        ],
                    }
                )

        if metadata_conflicts:
            conflict_cluster_count += 1

        rep_title = next((str(m["record"].get("title")).strip() for m in members if m["record"].get("title")), "")
        rep_year = next((m["year_norm"] for m in members if m["year_norm"]), "")
        rep_author = next((m["author_display"] for m in members if m["author_display"]), "")
        rep_venue = next((m["venue_display"] for m in members if m["venue_display"]), "")

        deduped_records.append(
            {
                "canonical_id": canonical_id,
                "match_keys": match_keys,
                "identifiers": {
                    "doi": dois,
                    "pmid": pmids,
                    "arxiv_id": arxivs,
                },
                "title": rep_title,
                "year": rep_year,
                "author": rep_author,
                "venue": rep_venue,
                "sources": sorted(sources_set),
                "merged_count": len(members),
                "provenance": provenance,
                "metadata_conflicts": metadata_conflicts,
            }
        )
        if not dois and pending.intersection(member_indices):
            deduped_records[-1]["identity_status"] = "pending_identity"

    payload = {
        "ok": True,
        "command": "dedup-records",
        "input_count": n,
        "unique_count": len(deduped_records),
        "duplicate_count": n - len(deduped_records),
        "conflict_cluster_count": conflict_cluster_count,
        "identifier_conflict_pairs": identifier_conflict_pairs,
        "records": deduped_records,
    }
    if blocked_groups:
        payload["unresolved_identity_groups"] = blocked_groups
    return payload


def _extract_name_list(raw: Any) -> list[str]:
    if not raw:
        return []
    result: list[str] = []
    for item in raw:
        if isinstance(item, str) and item.strip():
            result.append(item.strip())
        elif isinstance(item, dict):
            val = item.get("id") or item.get("name") or item.get("criterion")
            if isinstance(val, str) and val.strip():
                result.append(val.strip())
    return result


def _is_degraded_item(item: dict[str, Any]) -> tuple[bool, list[str]]:
    reasons: list[str] = []
    status_val = str(item.get("status") or "").strip().lower()
    if status_val and status_val not in HEALTHY_QUERY_STATUSES:
        if status_val in DEGRADED_STATUS_TOKENS or any(kw in status_val for kw in DEGRADED_KEYWORDS):
            reasons.append(f"status={status_val}")
        else:
            reasons.append(f"non_complete_status={status_val}")

    for code_key in ("http_status", "status_code"):
        code = item.get(code_key)
        if isinstance(code, int) and code >= 400:
            reasons.append(f"{code_key}={code}")

    for flag_key in ("rate_limited", "timed_out", "timeout", "failed"):
        if item.get(flag_key) is True:
            reasons.append(f"{flag_key}=true")

    for err_key in ("error", "failure_reason", "error_message"):
        err_val = item.get(err_key)
        if isinstance(err_val, str) and err_val.strip():
            reasons.append(f"{err_key}={err_val.strip()}")

    return bool(reasons), reasons


def _collect_record_tokens(rec: dict[str, Any]) -> set[str]:
    tokens: set[str] = set()
    for key in ("id", "record_id", "canonical_id"):
        val = rec.get(key)
        if isinstance(val, str) and val.strip():
            tokens.add(val.strip().casefold())
    d = canonical_doi(json_doi(rec, "search record"))
    if d:
        tokens.add(d)
        tokens.add(f"doi:{d}")
    p = canonical_pmid(rec.get("pmid"))
    if p:
        tokens.add(p)
        tokens.add(f"pmid:{p}")
    a = canonical_arxiv(rec.get("arxiv_id") or rec.get("arxiv"))
    if a:
        tokens.add(a)
        tokens.add(f"arxiv:{a}")
    return tokens


def verify_coverage(plan: dict[str, Any], results: dict[str, Any]) -> dict[str, Any]:
    if not isinstance(plan, dict) or not isinstance(results, dict):
        raise ValueError("Both plan and results must be JSON objects")

    required_queries = _extract_name_list(plan.get("required_queries"))
    required_facets = _extract_name_list(plan.get("required_facets"))
    inclusion_criteria = _extract_name_list(plan.get("inclusion_criteria"))
    exclusion_criteria = _extract_name_list(plan.get("exclusion_criteria"))
    required_criteria = inclusion_criteria + exclusion_criteria

    executed_queries = results.get("queries")
    if not isinstance(executed_queries, list):
        executed_queries = []

    executed_query_ids: set[str] = set()
    covered_facets: set[str] = set()
    zero_hit_queries: list[dict[str, Any]] = []
    failed_queries: list[dict[str, Any]] = []

    for q in executed_queries:
        if not isinstance(q, dict):
            continue
        qid = str(q.get("id") or q.get("query_id") or "").strip()
        if qid:
            executed_query_ids.add(qid)
        for facet in _extract_name_list(q.get("facets")):
            covered_facets.add(facet)
        if isinstance(q.get("facet"), str) and q["facet"].strip():
            covered_facets.add(q["facet"].strip())

        degraded, reasons = _is_degraded_item(q)
        if degraded:
            failed_queries.append(
                {
                    "query_id": qid or "<unnamed>",
                    "source": q.get("source") or q.get("database"),
                    "status": q.get("status"),
                    "reasons": reasons,
                }
            )
        else:
            records = q.get("records")
            hit_count = q.get("hit_count")
            is_zero = (isinstance(hit_count, int) and hit_count == 0) or (
                isinstance(records, list) and len(records) == 0
            )
            if is_zero:
                zero_hit_queries.append(
                    {
                        "query_id": qid or "<unnamed>",
                        "source": q.get("source") or q.get("database"),
                        "query": q.get("query"),
                        "status": q.get("status"),
                    }
                )

    for facet in _extract_name_list(results.get("covered_facets")):
        covered_facets.add(facet)

    # Criteria accounting
    accounted_criteria: set[str] = set()
    criteria_checks = results.get("criteria_checks")
    if isinstance(criteria_checks, dict):
        for k, v in criteria_checks.items():
            if v is not None and v is not False:
                accounted_criteria.add(str(k).strip())
    elif isinstance(criteria_checks, list):
        accounted_criteria.update(_extract_name_list(criteria_checks))

    for list_key in ("inclusion_criteria_checked", "exclusion_criteria_checked"):
        accounted_criteria.update(_extract_name_list(results.get(list_key)))

    missing_queries = [q for q in required_queries if q not in executed_query_ids]
    missing_facets = [f for f in required_facets if f not in covered_facets]
    missing_criteria = [c for c in required_criteria if c not in accounted_criteria]

    # Build excluded / retracted token set from plan + screening_log
    excluded_tokens: set[str] = set()
    for raw_excl in list(plan.get("excluded_ids") or []) + list(results.get("excluded_ids") or []):
        if isinstance(raw_excl, str) and raw_excl.strip():
            excluded_tokens.add(raw_excl.strip().casefold())
            d = canonical_doi(raw_excl)
            if d:
                excluded_tokens.add(d)
                excluded_tokens.add(f"doi:{d}")

    for entry in results.get("screening_log") or []:
        if not isinstance(entry, dict):
            continue
        decision = str(entry.get("decision") or entry.get("status") or "").strip().lower()
        if (
            entry.get("excluded") is True
            or entry.get("retracted") is True
            or decision in ("excluded", "rejected", "retracted")
        ):
            excluded_tokens.update(_collect_record_tokens(entry))

    # Inspect final synthesis / included records for leaks
    synthesis_records = (
        results.get("final_synthesis")
        if isinstance(results.get("final_synthesis"), list)
        else results.get("included_records")
        if isinstance(results.get("included_records"), list)
        else results.get("selected_records")
        if isinstance(results.get("selected_records"), list)
        else []
    )

    leaked_records: list[dict[str, Any]] = []
    for idx, rec in enumerate(synthesis_records):
        if not isinstance(rec, dict):
            continue
        leak_reasons: list[str] = []
        if rec.get("excluded") is True:
            leak_reasons.append("marked_excluded")
        screening_status = str(rec.get("screening_status") or rec.get("decision") or "").strip().lower()
        if screening_status in ("excluded", "rejected"):
            leak_reasons.append(f"screening_status={screening_status}")
        identity_status = str(rec.get("identity_status") or "").strip().lower()
        if identity_status in LEAK_IDENTITY_STATUSES:
            leak_reasons.append(f"identity_status={identity_status}")
        if rec.get("retracted") is True or str(rec.get("publication_status") or "").strip().lower() == "retracted":
            leak_reasons.append("retracted")
        flags = rec.get("flags") or rec.get("tags") or []
        if isinstance(flags, list) and any(str(f).strip().lower() == "retracted" for f in flags):
            leak_reasons.append("retracted_flag")
        if rec.get("verified") is False:
            leak_reasons.append("unverified")
        ver_status = str(rec.get("verification_status") or "").strip().lower()
        if ver_status in ("unverified", "pending", "failed"):
            leak_reasons.append(f"verification_status={ver_status}")
        excl_reasons = rec.get("exclusion_reasons")
        if isinstance(excl_reasons, list) and len(excl_reasons) > 0:
            leak_reasons.append("has_exclusion_reasons")
        tokens = _collect_record_tokens(rec)
        matched_excluded = sorted(tokens & excluded_tokens)
        if matched_excluded:
            leak_reasons.append(f"matches_excluded_set:{','.join(matched_excluded)}")

        if leak_reasons:
            leaked_records.append(
                {
                    "index": idx,
                    "record_id": rec.get("id") or rec.get("record_id") or rec.get("canonical_id"),
                    "doi": canonical_doi(rec.get("doi")) or rec.get("doi"),
                    "title": rec.get("title"),
                    "reasons": leak_reasons,
                }
            )

    issues: list[dict[str, Any]] = []
    if missing_queries:
        issues.append({"code": "missing_required_queries", "items": missing_queries})
    if missing_facets:
        issues.append({"code": "missing_required_facets", "items": missing_facets})
    if missing_criteria:
        issues.append({"code": "missing_criteria_accounting", "items": missing_criteria})
    if leaked_records:
        issues.append({"code": "excluded_or_unverified_leak", "count": len(leaked_records)})

    declared_status = str(results.get("status") or "").strip().lower()
    if failed_queries and declared_status == "complete":
        issues.append(
            {
                "code": "dishonest_complete_status",
                "message": "results.status is 'complete' despite failed/degraded queries",
                "failed_query_ids": [fq["query_id"] for fq in failed_queries],
            }
        )

    # Check if failed queries were silently omitted from incomplete_queries when that field is present
    if failed_queries and "incomplete_queries" in results and isinstance(results["incomplete_queries"], list):
        reported_incomplete = {str(x).strip() for x in results["incomplete_queries"]}
        unreported = [fq["query_id"] for fq in failed_queries if fq["query_id"] not in reported_incomplete]
        if unreported:
            issues.append(
                {
                    "code": "unreported_failed_queries",
                    "items": unreported,
                }
            )

    ok = len(issues) == 0
    return {
        "ok": ok,
        "command": "verify-coverage",
        "case_id": results.get("case_id") or plan.get("case_id"),
        "recommended_status": "partial" if failed_queries else "complete",
        "missing_queries": missing_queries,
        "missing_facets": missing_facets,
        "missing_criteria": missing_criteria,
        "zero_hit_queries": zero_hit_queries,
        "failed_queries": failed_queries,
        "leaked_records": leaked_records,
        "issues": issues,
    }


def verify_result(result: dict[str, Any]) -> dict[str, Any]:
    if not isinstance(result, dict):
        raise ValueError("Result must be a JSON object")

    missing_fields: list[str] = []
    violations: list[dict[str, Any]] = []

    # 1. case_id
    case_id = result.get("case_id")
    if not isinstance(case_id, str) or not case_id.strip():
        missing_fields.append("case_id")
        violations.append({"code": "invalid_case_id", "message": "case_id must be a non-empty string"})

    # 2. status
    status = result.get("status")
    declared_status = status.strip().lower() if isinstance(status, str) else ""
    if not declared_status:
        missing_fields.append("status")
        violations.append({"code": "missing_status", "message": "status is required"})
    elif declared_status not in VALID_RESULT_STATUSES:
        violations.append(
            {
                "code": "invalid_status",
                "message": f"status must be one of {sorted(VALID_RESULT_STATUSES)}, got {status!r}",
            }
        )

    # 3. sources
    sources = result.get("sources")
    if sources is None:
        missing_fields.append("sources")
        violations.append({"code": "missing_sources", "message": "sources must be a non-empty list"})
    elif not isinstance(sources, list) or len(sources) == 0:
        violations.append({"code": "empty_sources", "message": "sources must be a non-empty list"})

    # 4. uncertainties
    uncertainties = result.get("uncertainties")
    if uncertainties is None:
        missing_fields.append("uncertainties")
        violations.append(
            {
                "code": "missing_uncertainties",
                "message": "uncertainties must be present (non-empty list or string)",
            }
        )
    elif isinstance(uncertainties, str):
        if not uncertainties.strip():
            violations.append({"code": "empty_uncertainties", "message": "uncertainties string cannot be empty"})
    elif isinstance(uncertainties, list):
        if len(uncertainties) == 0:
            violations.append({"code": "empty_uncertainties", "message": "uncertainties list cannot be empty"})
    else:
        violations.append(
            {"code": "invalid_uncertainties", "message": "uncertainties must be a list or non-empty string"}
        )

    # 5. Detect any failed / rate-limited / timed-out databases or endpoints
    degraded_endpoints: list[dict[str, Any]] = []

    def inspect_collection(field_name: str, items: Any) -> None:
        if not isinstance(items, list):
            return
        for idx, item in enumerate(items):
            if isinstance(item, dict):
                degraded, reasons = _is_degraded_item(item)
                if degraded:
                    degraded_endpoints.append(
                        {
                            "location": f"{field_name}[{idx}]",
                            "name": item.get("id") or item.get("source") or item.get("database") or item.get("endpoint") or item.get("name"),
                            "reasons": reasons,
                        }
                    )
            elif isinstance(item, str) and field_name in ("incomplete_queries", "failed_queries", "errors"):
                if item.strip():
                    degraded_endpoints.append(
                        {
                            "location": f"{field_name}[{idx}]",
                            "name": item.strip(),
                            "reasons": [f"listed_in_{field_name}"],
                        }
                    )

    for col in ("queries", "sources", "endpoints", "databases", "incomplete_queries", "failed_queries", "errors"):
        inspect_collection(col, result.get(col))

    enforced_status = "partial" if degraded_endpoints else (declared_status or "complete")
    if degraded_endpoints and declared_status == "complete":
        violations.append(
            {
                "code": "partial_status_required",
                "message": "status must be 'partial' (not 'complete') when any database/endpoint failed, timed out, or was rate-limited",
                "triggers": degraded_endpoints,
            }
        )

    ok = len(violations) == 0
    return {
        "ok": ok,
        "command": "verify-result",
        "case_id": case_id,
        "declared_status": declared_status or None,
        "enforced_status": enforced_status,
        "degraded_endpoints": degraded_endpoints,
        "missing_fields": missing_fields,
        "violations": violations,
    }


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="search_audit.py",
        description="Deterministic search/retrieval deduplication, coverage, and result-contract auditor.",
    )
    subparsers = parser.add_subparsers(dest="command", required=True)

    p_dedup = subparsers.add_parser(
        "dedup-records",
        help="Deduplicate records by DOI/PMID/arXiv/title+year with provenance & metadata conflict flags.",
    )
    p_dedup.add_argument("--records", required=True, type=Path, help="Path to input records JSON.")
    p_dedup.add_argument("--output", type=Path, default=None, help="Optional path to write output JSON.")

    p_cov = subparsers.add_parser(
        "verify-coverage",
        help="Verify plan queries/facets/criteria, flag zero-hit/failed queries, and catch leaked records.",
    )
    p_cov.add_argument("--plan", required=True, type=Path, help="Path to search plan JSON.")
    p_cov.add_argument("--results", required=True, type=Path, help="Path to search results JSON.")
    p_cov.add_argument("--output", type=Path, default=None, help="Optional path to write output JSON.")

    p_res = subparsers.add_parser(
        "verify-result",
        help="Validate result.json contract and enforce 'partial' on any endpoint/database degradation.",
    )
    p_res.add_argument("--result", required=True, type=Path, help="Path to result.json.")
    p_res.add_argument("--output", type=Path, default=None, help="Optional path to write output JSON.")

    return parser


def main(argv: list[str] | None = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)

    try:
        if args.command == "dedup-records":
            payload = dedup_records(json_bytes(args.records.read_bytes()))
        elif args.command == "verify-coverage":
            payload = verify_coverage(load_json(args.plan), load_json(args.results))
        elif args.command == "verify-result":
            payload = verify_result(load_json(args.result))
        else:
            parser.error(f"Unknown command: {args.command}")
            return 2
    except (OSError, json.JSONDecodeError, ValueError, KeyError, TypeError) as exc:
        err_payload = {"ok": False, "command": args.command, "error": str(exc)}
        emit_json(err_payload, getattr(args, "output", None))
        return 2

    emit_json(payload, args.output)
    return 0 if payload.get("ok", False) else 1


if __name__ == "__main__":
    raise SystemExit(main())
