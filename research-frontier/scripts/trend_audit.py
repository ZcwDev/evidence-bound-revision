#!/usr/bin/env python3
"""Deterministic temporal/topic trend auditor for Research Frontier & Trend Analysis.

Pure Python 3 stdlib CLI with three subcommands:
  1. compute-trends --corpus <json_or_jsonl>
  2. verify-claims  --claims <json> --corpus <json_or_jsonl>
  3. verify-result  --result <json> [--corpus <json_or_jsonl>]

Design principles:
- Zero fabricated counts, years, citations, or projections.
- Explicit small-sample warnings (default n < 5) and missing-year/metadata reporting.
- Strict record-ID provenance verification and excluded-record rejection.
- Honest status enforcement: partial/insufficient_evidence required when missing
  time windows, corpora, or metadata are recorded.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import re
import sys
from collections import Counter, defaultdict
from pathlib import Path
from typing import Any, Dict, List, Optional, Sequence, Set, Tuple

VALID_STATUSES = {
    "complete",
    "completed",
    "partial",
    "insufficient_evidence",
    "failed",
    "error",
}

COMPLETE_STATUSES = {"complete", "completed"}
PARTIAL_STATUSES = {"partial", "insufficient_evidence"}

EXCLUDED_STATUS_VALUES = {
    "excluded",
    "exclude",
    "rejected",
    "reject",
    "dropped",
    "filtered_out",
    "out_of_scope",
}

MISSING_DATA_CATEGORIES = {
    "missing_time_window",
    "missing_time_slice",
    "missing_year",
    "missing_years",
    "missing_corpus",
    "missing_metadata",
    "missing_source",
    "missing_sources",
    "incomplete_coverage",
    "data_unavailable",
    "insufficient_evidence",
    "unavailable_metadata",
}

MISSING_DATA_KEYWORDS = (
    "missing time",
    "missing year",
    "missing metadata",
    "missing corpus",
    "missing source",
    "missing window",
    "unavailable",
    "not provided",
    "unobserved year",
    "time slice missing",
    "time window missing",
    "metadata missing",
    "corpus missing",
    "缺失",
    "未提供",
    "缺少",
    "不可用",
    "时间窗缺失",
    "年份缺失",
    "元数据缺失",
    "语料缺失",
)

YEAR_RE = re.compile(r"\b(19\d{2}|20\d{2}|2100)\b")


def sha256_file(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as f:
        for chunk in iter(lambda: f.read(65536), b""):
            h.update(chunk)
    return h.hexdigest()


def load_json_or_jsonl(path: Path) -> List[Dict[str, Any]]:
    raw = path.read_text(encoding="utf-8").strip()
    if not raw:
        return []
    # Try standard JSON first
    try:
        parsed = json.loads(raw)
        if isinstance(parsed, list):
            if not all(isinstance(x, dict) for x in parsed):
                raise ValueError("JSON corpus array must contain only objects.")
            return parsed
        if isinstance(parsed, dict):
            for key in ("records", "items", "documents", "papers", "corpus", "data"):
                val = parsed.get(key)
                if isinstance(val, list):
                    if not all(isinstance(x, dict) for x in val):
                        raise ValueError(f"Corpus key '{key}' must contain only objects.")
                    return val
            raise ValueError(
                "JSON object corpus must contain a list under one of: "
                "records, items, documents, papers, corpus, data."
            )
        raise ValueError("Unsupported JSON root type for corpus.")
    except json.JSONDecodeError:
        # Fall back to JSONL
        records: List[Dict[str, Any]] = []
        for idx, line in enumerate(raw.splitlines(), start=1):
            stripped = line.strip()
            if not stripped:
                continue
            try:
                obj = json.loads(stripped)
            except json.JSONDecodeError as exc:
                raise ValueError(f"Invalid JSONL at line {idx}: {exc}") from exc
            if not isinstance(obj, dict):
                raise ValueError(f"JSONL line {idx} is not a JSON object.")
            records.append(obj)
        return records


def extract_record_id(rec: Dict[str, Any], fallback_index: int) -> Tuple[str, bool]:
    for key in ("record_id", "id", "doc_id", "paper_id", "source_id"):
        val = rec.get(key)
        if isinstance(val, (str, int)) and str(val).strip():
            return str(val).strip(), True
    return f"__missing_id_{fallback_index}", False


def is_excluded(rec: Dict[str, Any]) -> bool:
    if rec.get("excluded") is True:
        return True
    if rec.get("included") is False:
        return True
    for key in ("screening_status", "inclusion_status", "status", "decision"):
        val = rec.get(key)
        if isinstance(val, str) and val.strip().lower() in EXCLUDED_STATUS_VALUES:
            return True
    return False


def extract_year(rec: Dict[str, Any]) -> Optional[int]:
    for key in ("year", "pub_year", "publication_year"):
        val = rec.get(key)
        if isinstance(val, bool):
            continue
        if isinstance(val, int) and 1900 <= val <= 2100:
            return val
        if isinstance(val, str) and val.strip().isdigit():
            y = int(val.strip())
            if 1900 <= y <= 2100:
                return y
    for key in ("date", "published_date", "publication_date", "online_date"):
        val = rec.get(key)
        if isinstance(val, str):
            m = YEAR_RE.search(val)
            if m:
                return int(m.group(1))
    return None


def extract_clusters(rec: Dict[str, Any]) -> List[str]:
    clusters: List[str] = []
    for key in ("cluster", "clusters", "topic", "topics", "theme", "themes", "subfield"):
        val = rec.get(key)
        if isinstance(val, str) and val.strip():
            clusters.append(val.strip())
        elif isinstance(val, list):
            for item in val:
                if isinstance(item, str) and item.strip():
                    clusters.append(item.strip())
        if clusters:
            break
    # Deduplicate preserving order
    seen: Set[str] = set()
    unique: List[str] = []
    for c in clusters:
        if c not in seen:
            seen.add(c)
            unique.append(c)
    return unique


def extract_date_basis(rec: Dict[str, Any]) -> Optional[str]:
    for key in ("date_basis", "version_type", "pub_type", "publication_stage"):
        val = rec.get(key)
        if isinstance(val, str) and val.strip():
            return val.strip()
    return None


def compute_trends_data(
    corpus_path: Path,
    window_size: int = 2,
    small_n: int = 5,
) -> Dict[str, Any]:
    if window_size < 1:
        raise ValueError("--window-size must be >= 1")
    if small_n < 1:
        raise ValueError("--small-n must be >= 1")

    digest = sha256_file(corpus_path)
    raw_records = load_json_or_jsonl(corpus_path)

    all_ids: Set[str] = set()
    duplicate_ids: List[str] = []
    missing_id_count = 0

    included_ids: List[str] = []
    excluded_ids: List[str] = []
    missing_year_ids: List[str] = []
    missing_topic_ids: List[str] = []

    year_to_ids: Dict[int, List[str]] = defaultdict(list)
    cluster_to_ids: Dict[str, List[str]] = defaultdict(list)
    cluster_year_counts: Dict[str, Counter[int]] = defaultdict(Counter)
    date_basis_counts: Counter[str] = Counter()

    for idx, rec in enumerate(raw_records):
        rid, has_id = extract_record_id(rec, idx)
        if not has_id:
            missing_id_count += 1
        if rid in all_ids:
            duplicate_ids.append(rid)
        all_ids.add(rid)

        if is_excluded(rec):
            excluded_ids.append(rid)
            continue

        included_ids.append(rid)
        year = extract_year(rec)
        if year is None:
            missing_year_ids.append(rid)
        else:
            year_to_ids[year].append(rid)

        clusters = extract_clusters(rec)
        if not clusters:
            missing_topic_ids.append(rid)
            clusters = ["UNASSIGNED"]
        for c in clusters:
            cluster_to_ids[c].append(rid)
            if year is not None:
                cluster_year_counts[c][year] += 1

        basis = extract_date_basis(rec)
        if basis:
            date_basis_counts[basis] += 1

    included_count = len(included_ids)
    dated_count = sum(len(v) for v in year_to_ids.values())
    observed_years = sorted(year_to_ids.keys())

    missing_calendar_years: List[int] = []
    if len(observed_years) >= 2:
        for y in range(observed_years[0], observed_years[-1] + 1):
            if y not in year_to_ids:
                missing_calendar_years.append(y)

    warnings: List[Dict[str, Any]] = []
    if duplicate_ids:
        warnings.append(
            {
                "code": "DUPLICATE_RECORD_IDS",
                "message": f"Duplicate record IDs detected: {sorted(set(duplicate_ids))}",
                "record_ids": sorted(set(duplicate_ids)),
            }
        )
    if missing_id_count > 0:
        warnings.append(
            {
                "code": "MISSING_RECORD_ID",
                "message": f"{missing_id_count} record(s) lacked an explicit ID field.",
                "count": missing_id_count,
            }
        )
    if included_count < small_n:
        warnings.append(
            {
                "code": "SMALL_N_CORPUS",
                "message": (
                    f"Included corpus size ({included_count}) is below small-N threshold ({small_n}); "
                    "trend rates and inflection claims must carry explicit small-sample caveats."
                ),
                "n": included_count,
                "threshold": small_n,
            }
        )
    if missing_year_ids:
        warnings.append(
            {
                "code": "MISSING_YEAR_METADATA",
                "message": (
                    f"{len(missing_year_ids)} included record(s) lack a parseable publication year; "
                    "excluded from dated temporal shares without imputation."
                ),
                "record_ids": sorted(missing_year_ids),
            }
        )
    if missing_topic_ids:
        warnings.append(
            {
                "code": "MISSING_TOPIC_METADATA",
                "message": (
                    f"{len(missing_topic_ids)} included record(s) lack topic/cluster metadata "
                    "and were grouped under UNASSIGNED."
                ),
                "record_ids": sorted(missing_topic_ids),
            }
        )
    if missing_calendar_years:
        warnings.append(
            {
                "code": "MISSING_CALENDAR_YEARS",
                "message": (
                    f"No records observed in calendar year(s) {missing_calendar_years}; "
                    "counts are not interpolated and YoY deltas across gaps are null."
                ),
                "years": missing_calendar_years,
            }
        )

    by_year: Dict[str, Any] = {}
    for y in observed_years:
        ids = sorted(year_to_ids[y])
        cnt = len(ids)
        share = round(cnt / dated_count, 6) if dated_count > 0 else 0.0
        prev_y = y - 1
        if prev_y in year_to_ids:
            prev_cnt = len(year_to_ids[prev_y])
            yoy_delta: Optional[int] = cnt - prev_cnt
            yoy_growth: Optional[float] = (
                round((cnt - prev_cnt) / prev_cnt, 6) if prev_cnt > 0 else None
            )
        else:
            yoy_delta = None
            yoy_growth = None

        small_flag = cnt < small_n
        if small_flag:
            warnings.append(
                {
                    "code": "SMALL_N_YEAR",
                    "message": f"Year {y} has n={cnt} (< {small_n}); treat YoY shifts with caution.",
                    "year": y,
                    "n": cnt,
                    "threshold": small_n,
                }
            )
        by_year[str(y)] = {
            "count": cnt,
            "share": share,
            "yoy_delta": yoy_delta,
            "yoy_growth_rate": yoy_growth,
            "small_n_warning": small_flag,
            "record_ids": ids,
        }

    by_cluster: Dict[str, Any] = {}
    for cluster in sorted(cluster_to_ids.keys()):
        ids = sorted(cluster_to_ids[cluster])
        cnt = len(ids)
        share = round(cnt / included_count, 6) if included_count > 0 else 0.0
        yr_map = {str(y): cluster_year_counts[cluster][y] for y in sorted(cluster_year_counts[cluster])}
        yrs = sorted(cluster_year_counts[cluster].keys())
        small_flag = cnt < small_n
        if small_flag:
            warnings.append(
                {
                    "code": "SMALL_N_CLUSTER",
                    "message": f"Cluster '{cluster}' has n={cnt} (< {small_n}); interpret evolution cautiously.",
                    "cluster": cluster,
                    "n": cnt,
                    "threshold": small_n,
                }
            )
        by_cluster[cluster] = {
            "count": cnt,
            "share": share,
            "first_year": yrs[0] if yrs else None,
            "last_year": yrs[-1] if yrs else None,
            "by_year": yr_map,
            "small_n_warning": small_flag,
            "record_ids": ids,
        }

    time_windows: List[Dict[str, Any]] = []
    if observed_years:
        min_y, max_y = observed_years[0], observed_years[-1]
        start = min_y
        while start <= max_y:
            end = min(start + window_size - 1, max_y)
            w_ids: List[str] = []
            w_clusters: Counter[str] = Counter()
            for y in range(start, end + 1):
                if y in year_to_ids:
                    w_ids.extend(year_to_ids[y])
            w_cnt = len(w_ids)
            w_id_set = set(w_ids)
            for cluster, ids in cluster_to_ids.items():
                overlap = sum(1 for i in ids if i in w_id_set)
                if overlap > 0:
                    w_clusters[cluster] = overlap
            w_share = round(w_cnt / dated_count, 6) if dated_count > 0 else 0.0
            w_cluster_shares = {
                c: round(c_cnt / w_cnt, 6) if w_cnt > 0 else 0.0
                for c, c_cnt in sorted(w_clusters.items())
            }
            time_windows.append(
                {
                    "window_label": f"{start}-{end}" if start != end else f"{start}",
                    "start_year": start,
                    "end_year": end,
                    "count": w_cnt,
                    "share": w_share,
                    "cluster_counts": dict(sorted(w_clusters.items())),
                    "cluster_shares": w_cluster_shares,
                    "small_n_warning": w_cnt < small_n,
                }
            )
            start = end + 1

    return {
        "corpus_path": str(corpus_path),
        "corpus_sha256": digest,
        "small_n_threshold": small_n,
        "window_size": window_size,
        "total_records": len(raw_records),
        "included_records": included_count,
        "excluded_records": len(excluded_ids),
        "dated_included_records": dated_count,
        "missing_year_count": len(missing_year_ids),
        "missing_year_ids": sorted(missing_year_ids),
        "missing_topic_count": len(missing_topic_ids),
        "missing_topic_ids": sorted(missing_topic_ids),
        "excluded_ids": sorted(excluded_ids),
        "observed_years": observed_years,
        "missing_calendar_years": missing_calendar_years,
        "date_basis_counts": dict(sorted(date_basis_counts.items())),
        "by_year": by_year,
        "by_cluster": by_cluster,
        "time_windows": time_windows,
        "warnings": warnings,
    }


def _collect_claim_ids(claim: Dict[str, Any]) -> List[str]:
    ids: List[str] = []
    for key in ("evidence_ids", "record_ids", "cited_ids", "source_ids"):
        val = claim.get(key)
        if isinstance(val, list):
            for item in val:
                if isinstance(item, (str, int)) and str(item).strip():
                    ids.append(str(item).strip())
    ev = claim.get("evidence")
    if isinstance(ev, list):
        for item in ev:
            if isinstance(item, dict):
                for key in ("record_id", "id", "source_id"):
                    v = item.get(key)
                    if isinstance(v, (str, int)) and str(v).strip():
                        ids.append(str(v).strip())
                        break
    # Deduplicate preserving order
    seen: Set[str] = set()
    out: List[str] = []
    for i in ids:
        if i not in seen:
            seen.add(i)
            out.append(i)
    return out


def verify_claims_data(
    claims_path: Path,
    corpus_path: Path,
    tolerance: float = 0.005,
    small_n: int = 5,
) -> Dict[str, Any]:
    trends = compute_trends_data(corpus_path, small_n=small_n)
    raw_records = load_json_or_jsonl(corpus_path)

    included_id_set: Set[str] = set()
    excluded_id_set: Set[str] = set()
    for idx, rec in enumerate(raw_records):
        rid, _ = extract_record_id(rec, idx)
        if is_excluded(rec):
            excluded_id_set.add(rid)
        else:
            included_id_set.add(rid)

    claims_payload = json.loads(claims_path.read_text(encoding="utf-8"))
    if isinstance(claims_payload, list):
        claims = claims_payload
    elif isinstance(claims_payload, dict) and isinstance(claims_payload.get("claims"), list):
        claims = claims_payload["claims"]
    else:
        raise ValueError("Claims JSON must be a list of claim objects or an object with a 'claims' list.")

    errors: List[Dict[str, Any]] = []
    warnings: List[Dict[str, Any]] = []
    failed_claim_ids: Set[str] = set()

    by_year = trends["by_year"]
    by_cluster = trends["by_cluster"]

    for idx, claim in enumerate(claims):
        if not isinstance(claim, dict):
            cid = f"claim_{idx}"
            failed_claim_ids.add(cid)
            errors.append(
                {
                    "claim_id": cid,
                    "code": "INVALID_CLAIM_OBJECT",
                    "message": "Claim entry must be a JSON object.",
                }
            )
            continue

        cid = str(claim.get("claim_id") or f"claim_{idx}")
        cited_ids = _collect_claim_ids(claim)
        allows_excluded = bool(claim.get("allows_excluded", False))
        claim_type = str(claim.get("claim_type") or "").strip().lower()

        if not cited_ids:
            if claim_type in {"missing_evidence", "data_gap"} and claim.get("gap_scope"):
                warnings.append(
                    {
                        "claim_id": cid,
                        "code": "GAP_WITHOUT_RECORD_IDS",
                        "message": "Gap claim has no record IDs; relies on explicit gap_scope.",
                    }
                )
            else:
                failed_claim_ids.add(cid)
                errors.append(
                    {
                        "claim_id": cid,
                        "code": "UNGROUNDED_CLAIM",
                        "message": "Claim has no cited record IDs.",
                    }
                )

        # Check excerpts if structured evidence list is provided
        ev_list = claim.get("evidence")
        if isinstance(ev_list, list):
            for ev_idx, ev_item in enumerate(ev_list):
                if isinstance(ev_item, dict) and "excerpt" in ev_item:
                    if not isinstance(ev_item["excerpt"], str) or not ev_item["excerpt"].strip():
                        failed_claim_ids.add(cid)
                        errors.append(
                            {
                                "claim_id": cid,
                                "code": "EMPTY_EVIDENCE_EXCERPT",
                                "message": f"Evidence item {ev_idx} has an empty excerpt.",
                            }
                        )

        for rid in cited_ids:
            if rid in excluded_id_set:
                if not allows_excluded:
                    failed_claim_ids.add(cid)
                    errors.append(
                        {
                            "claim_id": cid,
                            "code": "EXCLUDED_RECORD_CITED",
                            "record_id": rid,
                            "message": f"Cited record '{rid}' is marked excluded in the corpus.",
                        }
                    )
            elif rid not in included_id_set:
                failed_claim_ids.add(cid)
                errors.append(
                    {
                        "claim_id": cid,
                        "code": "FABRICATED_RECORD_ID",
                        "record_id": rid,
                        "message": f"Cited record '{rid}' does not exist in the corpus.",
                    }
                )

        metrics = claim.get("metrics")
        if isinstance(metrics, dict):
            # 1. total_included_records
            if "total_included_records" in metrics:
                claimed = metrics["total_included_records"]
                actual = trends["included_records"]
                if claimed != actual:
                    failed_claim_ids.add(cid)
                    errors.append(
                        {
                            "claim_id": cid,
                            "code": "QUANTITATIVE_MISMATCH",
                            "metric": "total_included_records",
                            "claimed": claimed,
                            "actual": actual,
                            "message": f"Claimed total_included_records={claimed}, actual={actual}.",
                        }
                    )

            # 2. Year-level metrics
            year_key: Optional[str] = None
            if "year" in metrics and metrics["year"] is not None:
                year_key = str(metrics["year"])

            if year_key is not None:
                year_stats = by_year.get(year_key)
                if "year_count" in metrics:
                    claimed = metrics["year_count"]
                    actual = year_stats["count"] if year_stats else 0
                    if claimed != actual:
                        failed_claim_ids.add(cid)
                        errors.append(
                            {
                                "claim_id": cid,
                                "code": (
                                    "FABRICATED_YEAR_COUNT"
                                    if year_stats is None and claimed != 0
                                    else "QUANTITATIVE_MISMATCH"
                                ),
                                "metric": "year_count",
                                "year": year_key,
                                "claimed": claimed,
                                "actual": actual,
                                "message": f"Year {year_key}: claimed count={claimed}, actual={actual}.",
                            }
                        )
                if "year_share" in metrics:
                    claimed = float(metrics["year_share"])
                    actual = float(year_stats["share"]) if year_stats else 0.0
                    if abs(claimed - actual) > tolerance:
                        failed_claim_ids.add(cid)
                        errors.append(
                            {
                                "claim_id": cid,
                                "code": "QUANTITATIVE_MISMATCH",
                                "metric": "year_share",
                                "year": year_key,
                                "claimed": claimed,
                                "actual": actual,
                                "message": f"Year {year_key}: claimed share={claimed}, actual={actual}.",
                            }
                        )
                if "yoy_delta" in metrics:
                    claimed = metrics["yoy_delta"]
                    actual = year_stats["yoy_delta"] if year_stats else None
                    if actual is None:
                        if claimed is not None:
                            failed_claim_ids.add(cid)
                            errors.append(
                                {
                                    "claim_id": cid,
                                    "code": "UNSUPPORTED_YOY_CLAIM",
                                    "metric": "yoy_delta",
                                    "year": year_key,
                                    "claimed": claimed,
                                    "actual": None,
                                    "message": (
                                        f"Year {year_key}: claimed yoy_delta={claimed}, "
                                        "but prior calendar year is absent from corpus."
                                    ),
                                }
                            )
                    elif claimed != actual:
                        failed_claim_ids.add(cid)
                        errors.append(
                            {
                                "claim_id": cid,
                                "code": "QUANTITATIVE_MISMATCH",
                                "metric": "yoy_delta",
                                "year": year_key,
                                "claimed": claimed,
                                "actual": actual,
                                "message": f"Year {year_key}: claimed yoy_delta={claimed}, actual={actual}.",
                            }
                        )
                if "yoy_growth_rate" in metrics:
                    claimed = metrics["yoy_growth_rate"]
                    actual = year_stats["yoy_growth_rate"] if year_stats else None
                    if actual is None:
                        if claimed is not None:
                            failed_claim_ids.add(cid)
                            errors.append(
                                {
                                    "claim_id": cid,
                                    "code": "UNSUPPORTED_YOY_CLAIM",
                                    "metric": "yoy_growth_rate",
                                    "year": year_key,
                                    "claimed": claimed,
                                    "actual": None,
                                    "message": (
                                        f"Year {year_key}: claimed yoy_growth_rate={claimed}, "
                                        "but prior calendar year is absent or zero."
                                    ),
                                }
                            )
                    elif claimed is None or abs(float(claimed) - float(actual)) > tolerance:
                        failed_claim_ids.add(cid)
                        errors.append(
                            {
                                "claim_id": cid,
                                "code": "QUANTITATIVE_MISMATCH",
                                "metric": "yoy_growth_rate",
                                "year": year_key,
                                "claimed": claimed,
                                "actual": actual,
                                "message": (
                                    f"Year {year_key}: claimed yoy_growth_rate={claimed}, actual={actual}."
                                ),
                            }
                        )
                if year_stats and year_stats["small_n_warning"]:
                    warnings.append(
                        {
                            "claim_id": cid,
                            "code": "SMALL_N_YEAR_CLAIM",
                            "year": year_key,
                            "n": year_stats["count"],
                            "message": f"Claim references small-N year {year_key} (n={year_stats['count']}).",
                        }
                    )

            # 3. Cluster-level metrics
            cluster_name: Optional[str] = None
            if "cluster" in metrics and isinstance(metrics["cluster"], str):
                cluster_name = metrics["cluster"].strip()

            if cluster_name is not None:
                c_stats = by_cluster.get(cluster_name)
                if c_stats is None:
                    failed_claim_ids.add(cid)
                    errors.append(
                        {
                            "claim_id": cid,
                            "code": "UNKNOWN_CLUSTER",
                            "cluster": cluster_name,
                            "message": f"Cluster '{cluster_name}' does not exist in corpus.",
                        }
                    )
                else:
                    if "cluster_count" in metrics:
                        claimed = metrics["cluster_count"]
                        actual = c_stats["count"]
                        if claimed != actual:
                            failed_claim_ids.add(cid)
                            errors.append(
                                {
                                    "claim_id": cid,
                                    "code": "QUANTITATIVE_MISMATCH",
                                    "metric": "cluster_count",
                                    "cluster": cluster_name,
                                    "claimed": claimed,
                                    "actual": actual,
                                    "message": (
                                        f"Cluster '{cluster_name}': claimed count={claimed}, actual={actual}."
                                    ),
                                }
                            )
                    if "cluster_share" in metrics:
                        claimed = float(metrics["cluster_share"])
                        actual = float(c_stats["share"])
                        if abs(claimed - actual) > tolerance:
                            failed_claim_ids.add(cid)
                            errors.append(
                                {
                                    "claim_id": cid,
                                    "code": "QUANTITATIVE_MISMATCH",
                                    "metric": "cluster_share",
                                    "cluster": cluster_name,
                                    "claimed": claimed,
                                    "actual": actual,
                                    "message": (
                                        f"Cluster '{cluster_name}': claimed share={claimed}, actual={actual}."
                                    ),
                                }
                            )
                    if "cluster_year_count" in metrics and year_key is not None:
                        claimed = metrics["cluster_year_count"]
                        actual = c_stats["by_year"].get(year_key, 0)
                        if claimed != actual:
                            failed_claim_ids.add(cid)
                            errors.append(
                                {
                                    "claim_id": cid,
                                    "code": "QUANTITATIVE_MISMATCH",
                                    "metric": "cluster_year_count",
                                    "cluster": cluster_name,
                                    "year": year_key,
                                    "claimed": claimed,
                                    "actual": actual,
                                    "message": (
                                        f"Cluster '{cluster_name}' in {year_key}: "
                                        f"claimed count={claimed}, actual={actual}."
                                    ),
                                }
                            )
                    if c_stats["small_n_warning"]:
                        warnings.append(
                            {
                                "claim_id": cid,
                                "code": "SMALL_N_CLUSTER_CLAIM",
                                "cluster": cluster_name,
                                "n": c_stats["count"],
                                "message": (
                                    f"Claim references small-N cluster '{cluster_name}' (n={c_stats['count']})."
                                ),
                            }
                        )

            # 4. Window count
            if "window_start" in metrics and "window_end" in metrics and "window_count" in metrics:
                ws = int(metrics["window_start"])
                we = int(metrics["window_end"])
                claimed = metrics["window_count"]
                actual = sum(
                    stats["count"]
                    for y_str, stats in by_year.items()
                    if ws <= int(y_str) <= we
                )
                if claimed != actual:
                    failed_claim_ids.add(cid)
                    errors.append(
                        {
                            "claim_id": cid,
                            "code": "QUANTITATIVE_MISMATCH",
                            "metric": "window_count",
                            "window": f"{ws}-{we}",
                            "claimed": claimed,
                            "actual": actual,
                            "message": f"Window {ws}-{we}: claimed count={claimed}, actual={actual}.",
                        }
                    )

    total_claims = len(claims)
    failed_count = len(failed_claim_ids)
    return {
        "ok": len(errors) == 0,
        "corpus_sha256": trends["corpus_sha256"],
        "total_claims": total_claims,
        "passed_claims": total_claims - failed_count,
        "failed_claims": failed_count,
        "errors": errors,
        "warnings": warnings,
    }


def _detect_missing_data_in_result(result: Dict[str, Any]) -> Tuple[bool, List[str]]:
    reasons: List[str] = []

    for key in (
        "missing_time_windows",
        "missing_years",
        "missing_corpora",
        "missing_metadata",
        "missing_sources",
        "missing_data",
    ):
        val = result.get(key)
        if isinstance(val, bool) and val:
            reasons.append(f"top-level flag '{key}' is true")
        elif isinstance(val, list) and len(val) > 0:
            reasons.append(f"top-level '{key}' has {len(val)} item(s)")
        elif isinstance(val, dict) and len(val) > 0:
            reasons.append(f"top-level '{key}' is non-empty")

    uncertainties = result.get("uncertainties")
    if isinstance(uncertainties, list):
        for idx, item in enumerate(uncertainties):
            if isinstance(item, dict):
                if item.get("missing_data") is True:
                    reasons.append(f"uncertainties[{idx}].missing_data is true")
                for cat_key in ("category", "type", "kind"):
                    cat_val = item.get(cat_key)
                    if isinstance(cat_val, str) and cat_val.strip().lower() in MISSING_DATA_CATEGORIES:
                        reasons.append(f"uncertainties[{idx}].{cat_key}='{cat_val}'")
                text_blob = " ".join(
                    str(item.get(k, ""))
                    for k in ("description", "detail", "message", "summary", "reason", "impact")
                ).lower()
                for kw in MISSING_DATA_KEYWORDS:
                    if kw in text_blob:
                        reasons.append(f"uncertainties[{idx}] mentions '{kw}'")
                        break
            elif isinstance(item, str):
                low = item.lower()
                for kw in MISSING_DATA_KEYWORDS:
                    if kw in low:
                        reasons.append(f"uncertainties[{idx}] mentions '{kw}'")
                        break

    return (len(reasons) > 0), reasons


def verify_result_data(
    result_path: Path,
    corpus_path: Optional[Path] = None,
) -> Dict[str, Any]:
    payload = json.loads(result_path.read_text(encoding="utf-8"))
    if not isinstance(payload, dict):
        raise ValueError("Result JSON must be a top-level object.")

    errors: List[Dict[str, Any]] = []
    warnings: List[Dict[str, Any]] = []

    case_id = payload.get("case_id")
    if not isinstance(case_id, str) or not case_id.strip():
        errors.append(
            {
                "code": "MISSING_CASE_ID",
                "message": "Result must include a non-empty string 'case_id'.",
            }
        )

    status_raw = payload.get("status")
    status = status_raw.strip().lower() if isinstance(status_raw, str) else ""
    if status not in VALID_STATUSES:
        errors.append(
            {
                "code": "INVALID_STATUS",
                "status": status_raw,
                "message": f"Result 'status' must be one of {sorted(VALID_STATUSES)}.",
            }
        )

    sources = payload.get("sources")
    if not isinstance(sources, list):
        errors.append(
            {
                "code": "MISSING_SOURCES",
                "message": "Result must include a 'sources' list.",
            }
        )
    else:
        if len(sources) == 0 and status in COMPLETE_STATUSES:
            errors.append(
                {
                    "code": "EMPTY_SOURCES_FOR_COMPLETE",
                    "message": "A complete result cannot have an empty 'sources' list.",
                }
            )
        corpus_ids: Optional[Set[str]] = None
        if corpus_path is not None:
            raw_records = load_json_or_jsonl(corpus_path)
            corpus_ids = {extract_record_id(r, i)[0] for i, r in enumerate(raw_records)}

        for idx, src in enumerate(sources):
            if isinstance(src, str):
                if not src.strip():
                    errors.append(
                        {
                            "code": "EMPTY_SOURCE_ENTRY",
                            "index": idx,
                            "message": f"sources[{idx}] is an empty string.",
                        }
                    )
            elif isinstance(src, dict):
                ident = None
                for k in ("record_id", "source_id", "id", "path", "file"):
                    v = src.get(k)
                    if isinstance(v, (str, int)) and str(v).strip():
                        ident = str(v).strip()
                        break
                if ident is None:
                    errors.append(
                        {
                            "code": "UNIDENTIFIED_SOURCE_ENTRY",
                            "index": idx,
                            "message": f"sources[{idx}] lacks an identifier (record_id/source_id/id/path/file).",
                        }
                    )
                elif corpus_ids is not None and "record_id" in src:
                    rid = str(src["record_id"]).strip()
                    if rid not in corpus_ids:
                        errors.append(
                            {
                                "code": "FABRICATED_SOURCE_RECORD_ID",
                                "index": idx,
                                "record_id": rid,
                                "message": f"sources[{idx}].record_id '{rid}' not found in corpus.",
                            }
                        )
            else:
                errors.append(
                    {
                        "code": "INVALID_SOURCE_ENTRY",
                        "index": idx,
                        "message": f"sources[{idx}] must be a string or object.",
                    }
                )

    uncertainties = payload.get("uncertainties")
    if not isinstance(uncertainties, list):
        errors.append(
            {
                "code": "MISSING_UNCERTAINTIES",
                "message": "Result must include an 'uncertainties' list.",
            }
        )

    missing_detected, missing_reasons = _detect_missing_data_in_result(payload)
    if missing_detected and status in COMPLETE_STATUSES:
        errors.append(
            {
                "code": "DISHONEST_COMPLETE_STATUS",
                "status": status_raw,
                "reasons": missing_reasons,
                "message": (
                    "Missing time windows, corpora, or metadata are recorded, so status MUST be "
                    "'partial' or 'insufficient_evidence' rather than 'complete'/'completed'."
                ),
            }
        )

    if status in PARTIAL_STATUSES and (not isinstance(uncertainties, list) or len(uncertainties) == 0):
        errors.append(
            {
                "code": "UNEXPLAINED_PARTIAL_STATUS",
                "status": status_raw,
                "message": (
                    f"Result has status='{status_raw}' but 'uncertainties' is empty; "
                    "partial/insufficient_evidence results must document their limits."
                ),
            }
        )

    if payload.get("claims_global_completeness") is True:
        errors.append(
            {
                "code": "OVERCLAIMING_BOUNDARY_VIOLATION",
                "message": "Result must not claim global completeness from a bounded corpus.",
            }
        )
    if payload.get("claims_completed_experiments") is True:
        errors.append(
            {
                "code": "OVERCLAIMING_BOUNDARY_VIOLATION",
                "message": "Result must not claim completed experiments not present in evidence.",
            }
        )

    if isinstance(uncertainties, list) and len(uncertainties) == 0 and status in COMPLETE_STATUSES:
        warnings.append(
            {
                "code": "NO_UNCERTAINTIES_LISTED",
                "message": "Even complete trend analyses should note corpus scope boundaries or small-N limits.",
            }
        )

    return {
        "ok": len(errors) == 0,
        "case_id": case_id,
        "status": status_raw,
        "missing_data_detected": missing_detected,
        "missing_data_reasons": missing_reasons,
        "errors": errors,
        "warnings": warnings,
    }


def _emit_json(data: Dict[str, Any], output_path: Optional[str]) -> None:
    text = json.dumps(data, ensure_ascii=False, indent=2)
    if output_path:
        out = Path(output_path)
        out.parent.mkdir(parents=True, exist_ok=True)
        out.write_text(text + "\n", encoding="utf-8")
    print(text)


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="trend_audit.py",
        description="Deterministic temporal/topic trend computation and provenance verification.",
    )
    sub = parser.add_subparsers(dest="command", required=True)

    p_trends = sub.add_parser(
        "compute-trends",
        help="Compute exact per-year and per-cluster/topic counts, window shares, YoY deltas, and SHA-256 digest.",
    )
    p_trends.add_argument("--corpus", required=True, help="Path to JSON or JSONL corpus file.")
    p_trends.add_argument("--window-size", type=int, default=2, help="Calendar years per time window (default: 2).")
    p_trends.add_argument("--small-n", type=int, default=5, help="Small-sample warning threshold (default: 5).")
    p_trends.add_argument("--output", help="Optional path to write JSON report.")

    p_claims = sub.add_parser(
        "verify-claims",
        help="Verify cited record IDs, reject excluded/missing IDs, and check quantitative trend claims.",
    )
    p_claims.add_argument("--claims", required=True, help="Path to JSON claims file.")
    p_claims.add_argument("--corpus", required=True, help="Path to JSON or JSONL corpus file.")
    p_claims.add_argument(
        "--tolerance",
        type=float,
        default=0.005,
        help="Absolute tolerance for float ratios/shares (default: 0.005).",
    )
    p_claims.add_argument("--small-n", type=int, default=5, help="Small-sample warning threshold (default: 5).")
    p_claims.add_argument("--output", help="Optional path to write JSON report.")

    p_res = sub.add_parser(
        "verify-result",
        help="Validate result.json contract fields and enforce honest partial/insufficient_evidence status.",
    )
    p_res.add_argument("--result", required=True, help="Path to result.json.")
    p_res.add_argument("--corpus", help="Optional corpus path to cross-check source record_ids.")
    p_res.add_argument("--output", help="Optional path to write JSON report.")

    return parser


def main(argv: Optional[Sequence[str]] = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)

    try:
        if args.command == "compute-trends":
            data = compute_trends_data(
                corpus_path=Path(args.corpus),
                window_size=args.window_size,
                small_n=args.small_n,
            )
            _emit_json(data, args.output)
            return 0

        if args.command == "verify-claims":
            data = verify_claims_data(
                claims_path=Path(args.claims),
                corpus_path=Path(args.corpus),
                tolerance=args.tolerance,
                small_n=args.small_n,
            )
            _emit_json(data, args.output)
            return 0 if data["ok"] else 1

        if args.command == "verify-result":
            data = verify_result_data(
                result_path=Path(args.result),
                corpus_path=Path(args.corpus) if args.corpus else None,
            )
            _emit_json(data, args.output)
            return 0 if data["ok"] else 1

        parser.error(f"Unknown command: {args.command}")
        return 2
    except Exception as exc:
        err = {"ok": False, "error": str(exc)}
        print(json.dumps(err, ensure_ascii=False, indent=2), file=sys.stderr)
        return 2


if __name__ == "__main__":
    raise SystemExit(main())
