#!/usr/bin/env python3
"""Tiered facet-recall query planner, checker, and merger (Python 3.9+ stdlib).

A single Boolean query that ANDs every facet (subject + process + material +
thickness + voltage) returns zero hits as soon as one synonym or facet is absent
from the index.  This CLI decomposes the search into independent facet and
synonym-group sub-queries, emits an executable plan carrying jurisdiction,
CPC/IPC and strict date filters, validates the plan, and merges hit lists with
explicit dedup rules.

Subcommands:
  plan   Build independent sub-queries from a facets spec.
  check  Non-blocking validation of plan structure and merge policy.
  merge  Union/dedup per-sub-query hits, preserve kind codes, score facet coverage.

Non-blocking by default (exit 0 with structured errors/warnings JSON); pass
--strict to exit 1 when error_count > 0.
"""

from __future__ import annotations

import argparse
import datetime as dt
import json
import re
import sys
from pathlib import Path
from typing import Any, Dict, Iterable, List, Optional, Sequence, Set, Tuple

PATENT_RE = re.compile(r"^([A-Z]{2})([A-Z]{0,2}\d{5,13})([A-Z]\d?)?$")
DEFAULT_JURISDICTIONS = ["US", "EP", "CN", "WO", "JP"]
DEFAULT_DATE_FIELDS = ["priority_date", "filing_date", "publication_date"]
STRICT_CUTOFF_OPERATORS = {"<", "strictly_before", "before"}


def _as_list(value: Any) -> List[str]:
    if value is None:
        return []
    if isinstance(value, str):
        return [value.strip()] if value.strip() else []
    if isinstance(value, (list, tuple, set)):
        out: List[str] = []
        for item in value:
            text = str(item).strip()
            if text:
                out.append(text)
        return out
    return []


def _dedup(items: Iterable[str]) -> List[str]:
    seen: Set[str] = set()
    out: List[str] = []
    for item in items:
        if item not in seen:
            seen.add(item)
            out.append(item)
    return out


def _quote_term(term: str) -> str:
    text = term.strip()
    if not text:
        return ""
    if re.search(r"\s", text):
        return '"' + text.replace('"', "") + '"'
    return text


def _or_terms(terms: Sequence[str]) -> str:
    quoted = [_quote_term(t) for t in terms if t.strip()]
    if not quoted:
        return ""
    if len(quoted) == 1:
        return quoted[0]
    return "(" + " OR ".join(quoted) + ")"


def _or_symbols(symbols: Sequence[str]) -> str:
    cleaned = [s.strip() for s in symbols if s.strip()]
    if not cleaned:
        return ""
    if len(cleaned) == 1:
        return cleaned[0]
    return "(" + " OR ".join(cleaned) + ")"


def _parse_date(value: Any) -> Optional[dt.date]:
    if not isinstance(value, str):
        return None
    text = value.strip()
    if not text:
        return None
    for fmt in ("%Y-%m-%d", "%Y/%m/%d", "%Y%m%d"):
        try:
            return dt.datetime.strptime(text[:10], fmt).date()
        except ValueError:
            continue
    return None


def _canonical_key(record: Dict[str, Any]) -> Tuple[str, str]:
    number = None
    for key in ("publication_number", "patent_number", "canonical_publication_number", "grant_number"):
        value = record.get(key)
        if isinstance(value, str) and value.strip():
            number = value
            break
    if number:
        cleaned = re.sub(r"[\s\-_,/]+", "", number.strip().upper())
        match = PATENT_RE.match(cleaned)
        return (f"patent:{cleaned}", "patent") if match else (f"raw:{cleaned}", "raw")
    doi = record.get("doi")
    if isinstance(doi, str) and doi.strip():
        normalized = doi.strip().lower()
        for prefix in ("https://doi.org/", "http://doi.org/", "https://dx.doi.org/", "doi:"):
            if normalized.startswith(prefix):
                normalized = normalized[len(prefix):]
        return f"doi:{normalized}", "doi"
    for key in ("arxiv", "arxiv_id", "pmid"):
        value = record.get(key)
        if isinstance(value, str) and value.strip():
            return f"{key}:{value.strip().lower()}", key
    for key in ("record_id", "id", "title"):
        value = record.get(key)
        if isinstance(value, str) and value.strip():
            return f"id:{value.strip().lower()}", "id"
    return "id:unidentified", "id"


def _record_label(record: Dict[str, Any]) -> str:
    for key in ("publication_number", "canonical_publication_number", "doi", "record_id", "id", "title"):
        value = record.get(key)
        if isinstance(value, str) and value.strip():
            return value.strip()
    return "record"


def _earliest_date(record: Dict[str, Any]) -> Optional[dt.date]:
    dates = [
        _parse_date(record.get(key))
        for key in ("effective_date", "priority_date", "filing_date", "publication_date", "date")
    ]
    valid = [d for d in dates if d is not None]
    return min(valid) if valid else None


COVERAGE_CREDIT_RULE = (
    "One credit per distinct facet_id that has at least one coverage-crediting sub-query. "
    "A CPC/IPC symbol has exactly one primary facet; a cross-facet anchor sets "
    "counts_toward_coverage=false, keeps its hits in matched_subqueries (or "
    "matched_subqueries_before_date_exclusion for an excluded record), and adds no second facet credit."
)


def _coverage_for_queries(
    query_ids: Iterable[str],
    qid_to_facet: Dict[str, str],
    qid_to_cross: Optional[Dict[str, List[Dict[str, str]]]] = None,
    qid_credit: Optional[Dict[str, bool]] = None,
) -> Dict[str, Any]:
    """Score unique facet coverage without double-adding a shared classification symbol."""
    qid_to_cross = qid_to_cross or {}
    qid_credit = qid_credit or {}
    credit: Dict[str, List[str]] = {}
    cross: Dict[Tuple[str, str], Dict[str, Any]] = {}
    for qid in sorted({str(q) for q in query_ids}):
        facet = qid_to_facet.get(qid)
        if not facet and "__" in qid:
            facet = qid.split("__", 1)[0]
        if not facet:
            continue
        if qid_credit.get(qid, True):
            credit.setdefault(facet, []).append(qid)
        for entry in qid_to_cross.get(qid, []):
            symbol = str(entry.get("symbol") or "").strip()
            primary = str(entry.get("primary_facet") or "").strip() or "unknown"
            if not symbol:
                continue
            key = (symbol, primary)
            if key not in cross:
                cross[key] = {
                    "symbol": symbol,
                    "primary_facet": primary,
                    "referenced_by_facets": [],
                    "coverage_credit": "none",
                }
            if facet not in cross[key]["referenced_by_facets"]:
                cross[key]["referenced_by_facets"].append(facet)
    unique_facets = sorted(credit)
    cross_list = sorted(cross.values(), key=lambda item: (item["symbol"], item["primary_facet"]))
    for item in cross_list:
        item["referenced_by_facets"] = sorted(item["referenced_by_facets"])
    arithmetic = f"{len(unique_facets)} unique facets + 0 cross-facet credits = {len(unique_facets)}"
    if cross_list:
        symbols = ", ".join(sorted({item["symbol"] for item in cross_list}))
        owners = ", ".join(sorted({item["primary_facet"] for item in cross_list}))
        arithmetic += f"; {symbols} counted once under {owners}"
    return {
        "unique_facets_matched": unique_facets,
        "unique_facet_count": len(unique_facets),
        "cross_facet_symbol_count": len(cross_list),
        "cross_facet_credit_applied": False,
        "facet_credit": {facet: sorted(qids) for facet, qids in sorted(credit.items())},
        "credit_rule": COVERAGE_CREDIT_RULE,
        "arithmetic": arithmetic,
    }


def _facets_for_queries(query_ids: Iterable[str], qid_to_facet: Dict[str, str]) -> List[str]:
    """Backward-compatible helper returning only the unique facet list."""
    return _coverage_for_queries(query_ids, qid_to_facet)["unique_facets_matched"]


def _make_subquery(
    facet_id: str,
    suffix: str,
    tier: str,
    query: str,
    cpc_ipc: Sequence[str],
    jurisdictions: Sequence[str],
    date_fields: Sequence[str],
    cutoff_operator: str,
    cutoff_date: str,
    scope: str,
    group_index: Optional[int] = None,
    cross_facet_symbols: Optional[Sequence[str]] = None,
    primary_facet: Optional[str] = None,
) -> Dict[str, Any]:
    cross = _dedup(_as_list(cross_facet_symbols))
    return {
        "query_id": f"{facet_id}__{suffix}",
        "facet_id": facet_id,
        "tier": tier,
        "group_index": group_index,
        "query": query,
        "cpc_ipc": list(cpc_ipc),
        "cpc_scope": "cross_facet_hint" if cross else ("anchor" if tier == "classification_anchor" else "preferred_not_required"),
        "cross_facet_symbols": cross,
        "primary_facet": primary_facet,
        "counts_toward_coverage": not bool(cross),
        "jurisdictions": list(jurisdictions),
        "date_filter": {
            "fields": list(date_fields),
            "operator": cutoff_operator,
            "value": cutoff_date,
            "date_filter_applied_at": "after_merge",
        },
        "independent": True,
        "execution_target": scope,
    }


def build_plan(spec: Dict[str, Any], case: Optional[Dict[str, Any]] = None) -> Dict[str, Any]:
    case = case or {}
    errors: List[Dict[str, Any]] = []
    warnings: List[Dict[str, Any]] = []

    case_id = spec.get("case_id") or case.get("case_id")
    target = spec.get("target_priority_date") or case.get("target_priority_date")
    jurisdictions = _dedup(_as_list(spec.get("jurisdictions") or case.get("jurisdictions") or DEFAULT_JURISDICTIONS))
    cutoff_operator = str(spec.get("cutoff_operator") or "<").strip()
    date_fields = _dedup(_as_list(spec.get("date_fields") or DEFAULT_DATE_FIELDS))
    scope = str(spec.get("scope") or "patent").strip()
    facets = spec.get("facets")

    if not case_id:
        warnings.append({"type": "missing_case_id", "key": "case_id", "message": "Plan has no case_id; tie it to the input case."})
    if not target:
        errors.append({"type": "missing_target_priority_date", "key": "target_priority_date", "message": "A strict cutoff date is required for every sub-query."})
    if not isinstance(facets, list) or not facets:
        errors.append({"type": "missing_facets", "key": "facets", "message": "Facets spec must contain a non-empty 'facets' list."})
        facets = []
    if cutoff_operator not in STRICT_CUTOFF_OPERATORS:
        warnings.append({
            "type": "non_strict_cutoff_operator",
            "key": "cutoff_operator",
            "message": f"Operator '{cutoff_operator}' is not the patent prior-art strict '<' rule.",
        })

    subqueries: List[Dict[str, Any]] = []
    facet_summary: List[Dict[str, Any]] = []
    symbol_owner: Dict[str, str] = {}
    symbol_refs: Dict[str, List[str]] = {}
    for facet in facets:
        if not isinstance(facet, dict):
            continue
        facet_id = str(facet.get("facet_id") or "").strip()
        cpc_ipc = _dedup(_as_list(facet.get("cpc_ipc") or facet.get("cpc") or facet.get("ipc")))
        for symbol in cpc_ipc:
            refs = symbol_refs.setdefault(symbol, [])
            if facet_id and facet_id not in refs:
                refs.append(facet_id)
            if symbol not in symbol_owner and facet_id:
                symbol_owner[symbol] = facet_id

    for index, facet in enumerate(facets):
        if not isinstance(facet, dict):
            errors.append({"type": "facet_not_object", "key": f"facets[{index}]", "message": "Facet entries must be JSON objects."})
            continue
        facet_id = str(facet.get("facet_id") or f"FACET_{index + 1}").strip()
        cpc_ipc = _dedup(_as_list(facet.get("cpc_ipc") or facet.get("cpc") or facet.get("ipc")))
        groups = facet.get("synonym_groups") or []
        role = str(facet.get("role") or "optional").strip()
        cross_symbols = _dedup(_as_list(facet.get("cross_facet_symbols")))
        primary_facet = str(facet.get("primary_facet") or "").strip() or None
        if cross_symbols:
            missing = [s for s in cross_symbols if not primary_facet and s in symbol_owner and symbol_owner[s] != facet_id]
            if not primary_facet and missing:
                primary_facet = symbol_owner[missing[0]]
            if not primary_facet:
                warnings.append({
                    "type": "cross_facet_symbol_without_primary_facet",
                    "key": facet_id,
                    "message": "cross_facet_symbols declared without a resolvable primary_facet; owning facet defaults to this facet.",
                })
                primary_facet = facet_id
            if primary_facet == facet_id:
                warnings.append({
                    "type": "cross_facet_symbol_self_owned",
                    "key": facet_id,
                    "message": "A facet cannot mark its own symbol as cross-facet; set primary_facet to the owning facet.",
                })
            elif primary_facet:
                for symbol in cross_symbols:
                    symbol_owner[symbol] = primary_facet
        if not cpc_ipc:
            errors.append({"type": "facet_missing_cpc", "key": facet_id, "message": "Each facet needs a CPC/IPC anchor so classification recall is not lost."})
        if not isinstance(groups, list) or not groups:
            warnings.append({"type": "facet_without_synonyms", "key": facet_id, "message": "Facet has no synonym groups; only its classification anchor will run."})
            groups = []

        anchor_terms: List[str] = []
        if cpc_ipc:
            symbols = _or_symbols(cpc_ipc)
            query = f"CPC:{symbols} OR IPC:{symbols}"
            subqueries.append(_make_subquery(
                facet_id, "cpc", "classification_anchor", query, cpc_ipc,
                jurisdictions, date_fields, cutoff_operator, str(target or ""), scope,
                cross_facet_symbols=cross_symbols,
                primary_facet=primary_facet if cross_symbols else None,
            ))
            anchor_terms.append(query)

        for group_index, group in enumerate(groups, start=1):
            terms = _as_list(group)
            if not terms:
                warnings.append({"type": "empty_synonym_group", "key": f"{facet_id}__kw{group_index}", "message": "Empty synonym group ignored."})
                continue
            query = _or_terms(terms)
            subqueries.append(_make_subquery(
                facet_id, f"kw{group_index}", "keyword_synonym_group", query, cpc_ipc,
                jurisdictions, date_fields, cutoff_operator, str(target or ""), scope,
                group_index=group_index,
            ))
        facet_credit_subqueries = sorted(
            sq["query_id"]
            for sq in subqueries
            if sq["facet_id"] == facet_id and sq.get("counts_toward_coverage")
        )
        facet_summary.append({
            "facet_id": facet_id,
            "role": role,
            "cpc_ipc": cpc_ipc,
            "synonym_group_count": len([g for g in groups if _as_list(g)]),
            "subquery_count": len([sq for sq in subqueries if sq["facet_id"] == facet_id]),
            "cpc_scope": "cross_facet_hint" if cross_symbols else "primary",
            "primary_facet": primary_facet if cross_symbols else None,
            "coverage_credit_subqueries": facet_credit_subqueries,
            "counts_toward_coverage": bool(facet_credit_subqueries),
        })

    shared_symbols = [
        {
            "symbol": symbol,
            "primary_facet": symbol_owner.get(symbol),
            "referenced_by_facets": [f for f in refs if f != symbol_owner.get(symbol)],
            "listed_by_facets": refs,
            "coverage_credit": "none",
        }
        for symbol, refs in sorted(symbol_refs.items())
        if len(refs) > 1
    ]

    if not subqueries:
        errors.append({"type": "no_subqueries", "key": "subqueries", "message": "No executable sub-query was generated."})

    plan = {
        "schema_version": "1.0",
        "artifact": "tiered_facet_recall_query_plan",
        "ok": len(errors) == 0,
        "case_id": case_id,
        "scope": scope,
        "target_priority_date": target,
        "target_invention": spec.get("target_invention") or case.get("target_invention"),
        "cutoff_operator": cutoff_operator,
        "jurisdictions": jurisdictions,
        "date_fields": date_fields,
        "facets": facet_summary,
        "facet_symbol_ownership_ref": "coverage_scoring.facet_symbol_ownership",
        "cross_facet_symbols_ref": "coverage_scoring.cross_facet_symbols",
        "summary": {
            "facet_count": len(facet_summary),
            "subquery_count": len(subqueries),
            "classification_anchor_count": len([sq for sq in subqueries if sq["tier"] == "classification_anchor"]),
            "keyword_group_count": len([sq for sq in subqueries if sq["tier"] == "keyword_synonym_group"]),
            "error_count": len(errors),
            "warning_count": len(warnings),
        },
        "subqueries": subqueries,
        "merge_and_dedup": {
            "union_first": "Union every sub-query hit set before any filtering; never intersect facets at query time.",
            "canonical_key": "<CC><SERIAL><KIND> for patents; lowercase DOI / arXiv ID / PMID for NPL.",
            "dedup_rules": [
                "Same canonical publication number -> one record; union matched_subqueries and provenance_sources.",
                "Same doc_root with different kind code (A1 vs B1/B2) -> distinct documents; never collapse kind codes.",
                "Same normalized DOI/arXiv/PMID -> one record for scientific literature.",
                "Fill missing fields from later duplicates; keep the first non-null value and log conflicts as warnings.",
            ],
            "kind_code_policy": "Kind codes are part of the canonical key and are preserved through merge.",
            "family_folding": "Fold observed families only after dedup, on family_id / priority_number / doc_root, and label family_basis.",
            "cutoff_filter": {
                "stage": "after_merge",
                "operator": cutoff_operator,
                "value": target,
                "on_or_after": "excluded_records with exclusion_reason=post_cutoff",
            },
            "ranking": "coverage_count desc, then cross_facet_symbol_count asc (fewer shared anchors = more independent breadth), then earliest qualifying date asc, then kind-code specificity.",
        },
        "zero_hit_guard": {
            "trigger": "all-facet AND returns 0 (or only negation false positives) while at least one facet sub-query returns >0",
            "action": "discard the monolithic query, keep the tiered union, re-rank by facet coverage, and report both counts",
            "never_conclude": "zero hits from one Boolean string is not evidence that no prior art exists",
        },
        "coverage_scoring": {
            "required_facets": [f["facet_id"] for f in facet_summary if f["role"] == "required"],
            "optional_facets": [f["facet_id"] for f in facet_summary if f["role"] != "required"],
            "score": "coverage_count(record) = |{facet_id f : some q in matched_subqueries(record) has q.facet_id == f and q.counts_toward_coverage == true}|",
            "unique_facet_only": True,
            "facet_flag_rule": "facets[f].counts_toward_coverage = any(q.counts_toward_coverage for q in subqueries if q.facet_id == f)",
            "facet_symbol_ownership": symbol_owner,
            "cross_facet_symbols": shared_symbols,
            "cross_facet_symbol_count": len(shared_symbols),
            "credit_rule": COVERAGE_CREDIT_RULE,
            "no_double_count": "Cross-facet symbols are listed once and never added to unique_facet_count; excluded records keep their recall provenance.",
            "ranking": "coverage_count desc, then cross_facet_symbol_count asc, then earliest qualifying date asc, then kind-code specificity.",
            "ownership_note": "This is the only ownership map in the plan; top-level facet_symbol_ownership_ref and cross_facet_symbols_ref point here.",
        },
        "execution_notes": [
            "Classification anchors are run as their own sub-queries.",
            "Keyword synonym groups are independent OR queries; CPC/IPC is a preferred scope hint, not a hard AND.",
            "Add backward/forward citation and assignee expansion as separate tiers when a citation index is reachable.",
        ],
        "errors": errors,
        "warnings": warnings,
    }
    return plan


def check_plan(plan: Dict[str, Any]) -> Dict[str, Any]:
    errors: List[Dict[str, Any]] = []
    warnings: List[Dict[str, Any]] = []
    if not isinstance(plan, dict):
        return {
            "ok": False,
            "summary": {"error_count": 1, "warning_count": 0},
            "errors": [{"type": "plan_not_object", "key": "plan", "message": "Plan must be a JSON object."}],
            "warnings": [],
        }

    subqueries = plan.get("subqueries")
    if not isinstance(subqueries, list) or not subqueries:
        errors.append({"type": "missing_subqueries", "key": "subqueries", "message": "Plan has no sub-queries."})
        subqueries = []

    seen_ids: Set[str] = set()
    for index, sub in enumerate(subqueries):
        if not isinstance(sub, dict):
            errors.append({"type": "subquery_not_object", "key": f"subqueries[{index}]", "message": "Sub-query entries must be JSON objects."})
            continue
        qid = str(sub.get("query_id") or "").strip()
        if not qid:
            errors.append({"type": "missing_query_id", "key": f"subqueries[{index}]", "message": "Sub-query needs a stable query_id."})
            qid = f"subqueries[{index}]"
        elif qid in seen_ids:
            errors.append({"type": "duplicate_query_id", "key": qid, "message": "Duplicate query_id in plan."})
        seen_ids.add(qid)

        if not str(sub.get("query") or "").strip():
            errors.append({"type": "missing_subquery_query", "key": qid, "message": "Sub-query has no query string."})
        if sub.get("independent") is not True:
            errors.append({"type": "subquery_not_independent", "key": qid, "message": "Each sub-query must set independent=true so no facet silently ANDs another."})
        if not str(sub.get("facet_id") or "").strip():
            warnings.append({"type": "missing_facet_id", "key": qid, "message": "Sub-query is not tied to a facet; facet coverage cannot be scored."})
        if not _as_list(sub.get("jurisdictions")):
            warnings.append({"type": "missing_jurisdictions", "key": qid, "message": "Sub-query lacks an explicit jurisdiction list."})
        cross_symbols = _as_list(sub.get("cross_facet_symbols"))
        if cross_symbols and sub.get("counts_toward_coverage") is not False:
            warnings.append({
                "type": "cross_facet_symbol_counted",
                "key": qid,
                "message": "Sub-query declares cross_facet_symbols but still credits coverage; set counts_toward_coverage=false to avoid double counting.",
            })
        if sub.get("counts_toward_coverage") is False and not cross_symbols:
            warnings.append({
                "type": "coverage_credit_disabled_without_cross_facet",
                "key": qid,
                "message": "Sub-query disables coverage credit but declares no cross_facet_symbols; the reason is unreproducible.",
            })
        if cross_symbols and not str(sub.get("primary_facet") or "").strip():
            warnings.append({
                "type": "cross_facet_symbol_without_primary_facet",
                "key": qid,
                "message": "Cross-facet symbol lacks a primary_facet; readers cannot tell where it is counted.",
            })
        if not _as_list(sub.get("cpc_ipc") or sub.get("cpc") or sub.get("ipc")):
            warnings.append({"type": "missing_cpc_ipc", "key": qid, "message": "Sub-query lacks a CPC/IPC anchor."})
        date_filter = sub.get("date_filter")
        if not isinstance(date_filter, dict) or not date_filter.get("value"):
            warnings.append({"type": "missing_date_filter", "key": qid, "message": "Sub-query lacks an explicit date filter."})
        elif str(date_filter.get("operator") or "").strip() not in STRICT_CUTOFF_OPERATORS:
            warnings.append({
                "type": "non_strict_date_filter",
                "key": qid,
                "message": "Date operator is not strictly '<'; same-day disclosures would be treated as prior art.",
            })
        if " AND " in str(sub.get("query") or "").upper():
            warnings.append({
                "type": "cross_facet_and_subquery",
                "key": qid,
                "message": "Sub-query contains AND; split it into independent facet/synonym sub-queries to avoid zero-hit collapse.",
            })

    merge = plan.get("merge_and_dedup") or plan.get("merge_rules")
    if not isinstance(merge, dict) or not merge:
        warnings.append({"type": "missing_merge_policy", "key": "merge_and_dedup", "message": "No explicit union/dedup policy; merged provenance cannot be reproduced."})
    else:
        for key in ("canonical_key", "dedup_rules", "kind_code_policy", "family_folding", "cutoff_filter"):
            if not merge.get(key):
                warnings.append({"type": "missing_merge_policy_key", "key": f"merge_and_dedup.{key}", "message": "Merge policy is missing this rule."})
        cutoff_filter = merge.get("cutoff_filter")
        if isinstance(cutoff_filter, dict) and str(cutoff_filter.get("stage") or "").lower() == "after_merge":
            for sub in subqueries:
                if not isinstance(sub, dict):
                    continue
                date_filter = sub.get("date_filter")
                if isinstance(date_filter, dict) and date_filter.get("value") and not date_filter.get("date_filter_applied_at"):
                    warnings.append({
                        "type": "date_filter_stage_undeclared",
                        "key": str(sub.get("query_id") or "subquery"),
                        "message": "Cutoff is applied after_merge, but date_filter lacks date_filter_applied_at; readers may assume per-sub-query date execution.",
                    })

    facets = plan.get("facets")
    if isinstance(facets, list):
        credit_by_facet: Dict[str, List[str]] = {}
        for sub in subqueries:
            if isinstance(sub, dict) and sub.get("counts_toward_coverage", True):
                credit_by_facet.setdefault(str(sub.get("facet_id") or ""), []).append(str(sub.get("query_id") or ""))
        for facet in facets:
            if not isinstance(facet, dict):
                continue
            fid = str(facet.get("facet_id") or "")
            expected = bool(credit_by_facet.get(fid))
            if "counts_toward_coverage" in facet and facet.get("counts_toward_coverage") is not expected:
                warnings.append({
                    "type": "facet_coverage_flag_mismatch",
                    "key": fid,
                    "message": (
                        "Facet counts_toward_coverage disagrees with its sub-query credit flags; "
                        "set the facet flag to any(sub-query counts_toward_coverage) so facet, sub-query, and per-record counts agree."
                    ),
                })

    scoring = plan.get("coverage_scoring")
    if isinstance(scoring, dict):
        if "facet_symbol_ownership" in plan:
            warnings.append({
                "type": "duplicate_facet_symbol_ownership",
                "key": "facet_symbol_ownership",
                "message": "Ownership map is duplicated outside coverage_scoring; keep one canonical map and reference it.",
            })
        if "cross_facet_symbols" in plan:
            warnings.append({
                "type": "duplicate_cross_facet_mapping",
                "key": "cross_facet_symbols",
                "message": "Cross-facet symbol map is duplicated outside coverage_scoring; keep one canonical map and reference it.",
            })
        if isinstance(facets, list):
            for facet in facets:
                if isinstance(facet, dict) and "cross_facet_symbols" in facet:
                    warnings.append({
                        "type": "duplicate_cross_facet_mapping",
                        "key": str(facet.get("facet_id") or "facet"),
                        "message": "Per-facet cross_facet_symbols duplicates the canonical coverage_scoring map; use primary_facet/cpc_scope instead.",
                    })

    guard = plan.get("zero_hit_guard")
    if not isinstance(guard, dict) or not guard.get("action"):
        warnings.append({"type": "missing_zero_hit_guard", "key": "zero_hit_guard", "message": "No fallback when the all-facet AND collapses to zero hits."})

    if plan.get("monolithic_query") or plan.get("boolean_query"):
        warnings.append({"type": "monolithic_and_query_declared", "key": "plan", "message": "Plan declares a monolithic Boolean query; use facet sub-queries instead."})

    return {
        "ok": len(errors) == 0,
        "summary": {
            "case_id": plan.get("case_id"),
            "subquery_count": len(subqueries),
            "facet_count": len(plan.get("facets") or []),
            "error_count": len(errors),
            "warning_count": len(warnings),
        },
        "errors": errors,
        "warnings": warnings,
    }


def _flatten_hits(data: Any) -> List[Tuple[Set[str], Dict[str, Any]]]:
    entries: List[Tuple[Set[str], Dict[str, Any]]] = []
    if isinstance(data, dict):
        hits = data.get("hits")
        if isinstance(hits, list):
            for group in hits:
                if not isinstance(group, dict):
                    continue
                qid = str(group.get("query_id") or group.get("subquery_id") or "unassigned")
                for record in group.get("records") or group.get("results") or group.get("items") or []:
                    if isinstance(record, dict):
                        entries.append(({qid}, record))
            return entries
        qid = str(data.get("query_id") or "unassigned")
        for record in data.get("records") or data.get("results") or data.get("items") or []:
            if isinstance(record, dict):
                entries.append(({qid}, record))
        return entries
    if isinstance(data, list):
        for record in data:
            if not isinstance(record, dict):
                continue
            qids = record.get("matched_subqueries") or record.get("query_ids")
            if isinstance(qids, list) and qids:
                qid_set = {str(q) for q in qids}
            elif record.get("query_id"):
                qid_set = {str(record["query_id"])}
            else:
                qid_set = {"unassigned"}
            entries.append((qid_set, record))
    return entries


def merge_hits(
    data: Any,
    plan: Optional[Dict[str, Any]] = None,
    cutoff: Optional[str] = None,
    cutoff_operator: str = "<",
) -> Dict[str, Any]:
    errors: List[Dict[str, Any]] = []
    warnings: List[Dict[str, Any]] = []
    qid_to_facet: Dict[str, str] = {}
    qid_to_cross: Dict[str, List[Dict[str, str]]] = {}
    qid_credit: Dict[str, bool] = {}
    if isinstance(plan, dict):
        for sub in plan.get("subqueries") or []:
            if isinstance(sub, dict) and sub.get("query_id"):
                qid = str(sub["query_id"])
                facet = str(sub.get("facet_id") or "UNKNOWN")
                qid_to_facet[qid] = facet
                cross_symbols = _as_list(sub.get("cross_facet_symbols"))
                if cross_symbols:
                    qid_to_cross[qid] = [
                        {"symbol": symbol, "primary_facet": str(sub.get("primary_facet") or "unknown")}
                        for symbol in cross_symbols
                    ]
                qid_credit[qid] = bool(sub.get("counts_toward_coverage", not cross_symbols))
        if not cutoff:
            cutoff = plan.get("target_priority_date")
            cutoff_operator = str(plan.get("cutoff_operator") or cutoff_operator)

    def coverage_for(query_ids: Iterable[str]) -> Dict[str, Any]:
        return _coverage_for_queries(query_ids, qid_to_facet, qid_to_cross, qid_credit)

    entries = _flatten_hits(data)
    if not entries:
        warnings.append({"type": "empty_hit_set", "key": "hits", "message": "No hit records were provided."})

    merged: Dict[str, Dict[str, Any]] = {}
    order: List[str] = []
    duplicates_merged = 0
    for query_ids, record in entries:
        key, _key_kind = _canonical_key(record)
        if key not in merged:
            out = dict(record)
            out["matched_subqueries"] = sorted(query_ids)
            out["provenance_sources"] = _dedup(_as_list(record.get("source") or record.get("provenance") or record.get("provenance_sources")))
            out["facet_coverage"] = coverage_for(query_ids)
            merged[key] = out
            order.append(key)
            continue
        duplicates_merged += 1
        existing = merged[key]
        existing["matched_subqueries"] = sorted(set(existing.get("matched_subqueries") or []) | query_ids)
        for source in _as_list(record.get("source") or record.get("provenance") or record.get("provenance_sources")):
            if source not in existing["provenance_sources"]:
                existing["provenance_sources"].append(source)
        for field, value in record.items():
            if field in ("matched_subqueries", "facet_coverage", "provenance_sources", "source", "provenance"):
                continue
            if field in ("publication_number", "patent_number", "canonical_publication_number", "grant_number"):
                # Same canonical key; keep the first representation without a spurious conflict.
                if existing.get(field) in (None, "", [], {}):
                    existing[field] = value
                continue
            current = existing.get(field)
            if current in (None, "", [], {}):
                existing[field] = value
            elif value not in (None, "", [], {}) and current != value:
                warnings.append({
                    "type": "field_conflict",
                    "key": key,
                    "message": f"Conflicting '{field}': kept '{current}' over '{value}'.",
                })
        existing["facet_coverage"] = coverage_for(existing.get("matched_subqueries") or [])

    records = [merged[key] for key in order]
    for record in records:
        coverage = record.get("facet_coverage") if isinstance(record.get("facet_coverage"), dict) else {}
        record["facet_coverage_count"] = int(coverage.get("unique_facet_count") or 0)

    retained: List[Dict[str, Any]] = []
    excluded: List[Dict[str, Any]] = []
    cutoff_date = _parse_date(cutoff) if cutoff else None
    if cutoff and cutoff_date is None:
        errors.append({"type": "invalid_cutoff_date", "key": "cutoff", "message": f"Cutoff '{cutoff}' is not an ISO date."})
    if cutoff_date is not None:
        for record in records:
            effective = _earliest_date(record)
            if effective is None:
                warnings.append({
                    "type": "missing_date_for_cutoff",
                    "key": _record_label(record),
                    "message": f"Record has no date; cannot verify it against cutoff {cutoff_date}.",
                })
                retained.append(record)
                continue
            after_cutoff = effective >= cutoff_date if cutoff_operator in ("<", "strictly_before", "before") else effective > cutoff_date
            if after_cutoff:
                excluded_record = dict(record)
                matched_before = sorted(str(q) for q in (record.get("matched_subqueries") or []))
                excluded_record.pop("matched_subqueries", None)
                excluded_record["matched_subqueries_before_date_exclusion"] = matched_before
                excluded_record["matched_subquery_count_before_date_exclusion"] = len(matched_before)
                excluded_record["recalled_before_cutoff_filter"] = True
                excluded_record["exclusion_reason"] = "post_cutoff"
                excluded_record["excluded_reason"] = "post_cutoff"
                excluded_record["exclusion_detail"] = (
                    f"Recalled by {len(matched_before)} sub-queries before the cutoff filter; "
                    f"earliest qualifying date {effective} is not strictly before cutoff {cutoff_date}."
                )
                candidate_dates = {
                    key: record.get(key)
                    for key in ("priority_date", "filing_date", "publication_date", "effective_date")
                    if record.get(key)
                }
                parsed_candidates = [
                    (key, value, _parse_date(value))
                    for key, value in candidate_dates.items()
                    if _parse_date(value) is not None
                ]
                earliest_field = min(parsed_candidates, key=lambda item: item[2])[0] if parsed_candidates else None
                excluded_record["date_evidence"] = {
                    "target_priority_date": str(cutoff_date),
                    "operator": cutoff_operator,
                    "candidate_dates": candidate_dates,
                    "earliest_qualifying_date": str(effective),
                    "earliest_qualifying_field": earliest_field,
                    "comparison": f"{effective} {cutoff_operator} {cutoff_date} -> false",
                    "result": "post_cutoff",
                }
                excluded_record["retrieval_status"] = "retrieved_then_excluded"
                excluded_record["recall_provenance_retained"] = True
                excluded.append(excluded_record)
            else:
                retained.append(record)
    else:
        retained = records

    def _cross_count(record: Dict[str, Any]) -> int:
        coverage = record.get("facet_coverage")
        if isinstance(coverage, dict):
            return int(coverage.get("cross_facet_symbol_count") or 0)
        return 0

    retained.sort(key=lambda r: (-int(r.get("facet_coverage_count") or 0), _cross_count(r), _earliest_date(r) or dt.date.max))
    excluded.sort(key=lambda r: _earliest_date(r) or dt.date.max)

    return {
        "ok": len(errors) == 0,
        "summary": {
            "subquery_count": len({qid for qids, _ in entries for qid in qids}),
            "hit_entries": len(entries),
            "unique_records": len(records),
            "duplicates_merged": duplicates_merged,
            "retained_count": len(retained),
            "excluded_post_cutoff_count": len(excluded),
            "cutoff": str(cutoff_date) if cutoff_date else None,
            "cutoff_operator": cutoff_operator,
            "error_count": len(errors),
            "warning_count": len(warnings),
        },
        "merge_and_dedup": {
            "canonical_key": "<CC><SERIAL><KIND>; NPL by normalized DOI/arXiv/PMID",
            "kind_code_policy": "distinct kind codes remain distinct records",
            "family_folding": "not performed here; fold families after merge using family_basis",
            "cutoff_filter": "after merge; on-or-after records go to excluded_post_cutoff",
            "coverage_scoring": COVERAGE_CREDIT_RULE,
            "ranking": "coverage_count desc, then cross_facet_symbol_count asc, then earliest qualifying date asc, then kind-code specificity",
        },
        "coverage": {
            "per_record_unique_facet_counts": {
                _record_label(record): int(record.get("facet_coverage_count") or 0) for record in records
            },
            "coverage_scoring_ref": "input plan coverage_scoring.facet_symbol_ownership",
            "cross_facet_symbol_count": len(
                ((plan or {}).get("coverage_scoring") or {}).get("cross_facet_symbols") or []
            ) if isinstance(plan, dict) else 0,
            "note": "Counts are per record and are not summed across records; cross-facet symbols add zero facet credits and are listed only in the input plan coverage_scoring.",
        },
        "retained_records": retained,
        "excluded_post_cutoff": excluded,
        "errors": errors,
        "warnings": warnings,
    }


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="query_plan.py",
        description="Tiered facet-recall query planner, checker, and merger (Python 3.9+ stdlib).",
    )
    sub = parser.add_subparsers(dest="subcommand", required=True)

    p_plan = sub.add_parser("plan", help="Build independent facet/synonym sub-queries from a facets spec.")
    p_plan.add_argument("--facets", required=True, help="Path to the facets spec JSON.")
    p_plan.add_argument("--case", help="Optional case.json supplying case_id, target_priority_date, jurisdictions.")
    p_plan.add_argument("--out", help="Optional path to write the plan JSON.")
    p_plan.add_argument("--strict", action="store_true", help="Exit 1 if plan errors are detected (default: exit 0).")

    p_check = sub.add_parser("check", help="Validate plan structure and merge policy (non-blocking by default).")
    p_check.add_argument("--plan", required=True, help="Path to the plan JSON.")
    p_check.add_argument("--out", help="Optional path to write the check report.")
    p_check.add_argument("--strict", action="store_true", help="Exit 1 if plan errors are detected (default: exit 0).")

    p_merge = sub.add_parser("merge", help="Union/dedup per-sub-query hit lists and apply the strict cutoff.")
    p_merge.add_argument("--hits", required=True, help="Path to the hits JSON ({'hits': [...]} or a record list).")
    p_merge.add_argument("--plan", help="Optional plan JSON used to map query_id -> facet_id.")
    p_merge.add_argument("--cutoff", help="Optional ISO cutoff date; defaults to plan.target_priority_date.")
    p_merge.add_argument("--cutoff-operator", default="<", help="Strict '<' (default) or '<='.")
    p_merge.add_argument("--out", help="Optional path to write the merge report.")
    p_merge.add_argument("--strict", action="store_true", help="Exit 1 if merge errors are detected (default: exit 0).")

    return parser


def _load_json(path: str) -> Any:
    return json.loads(_read_text_any(Path(path)))


def main(argv: Optional[Sequence[str]] = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)
    try:
        if args.subcommand == "plan":
            spec = _load_json(args.facets)
            if not isinstance(spec, dict):
                raise ValueError("Facets spec top-level must be a JSON object.")
            case = _load_json(args.case) if args.case else None
            report = build_plan(spec, case if isinstance(case, dict) else None)
        elif args.subcommand == "check":
            plan = _load_json(args.plan)
            report = check_plan(plan)
        elif args.subcommand == "merge":
            hits = _load_json(args.hits)
            plan = _load_json(args.plan) if args.plan else None
            report = merge_hits(hits, plan if isinstance(plan, dict) else None, args.cutoff, args.cutoff_operator)
        else:
            parser.error(f"Unknown subcommand: {args.subcommand}")
            return 2
    except Exception as exc:
        print(json.dumps({"ok": False, "error": f"{type(exc).__name__}: {exc}"}, indent=2, ensure_ascii=False), file=sys.stderr)
        return 2

    payload = json.dumps(report, indent=2, ensure_ascii=False)
    if getattr(args, "out", None):
        out_path = Path(args.out)
        out_path.parent.mkdir(parents=True, exist_ok=True)
        out_path.write_text(payload + "\n", encoding="utf-8")
    print(payload)
    error_count = int((report.get("summary") or {}).get("error_count") or 0)
    return 1 if (getattr(args, "strict", False) and error_count > 0) else 0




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
