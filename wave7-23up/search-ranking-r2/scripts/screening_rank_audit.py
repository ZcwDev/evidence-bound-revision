#!/usr/bin/env python3
"""Deterministic 3-gate audit CLI for Literature Screening & Intelligent Ranking (R2).

Pure Python 3.9+ standard-library verification tool supporting three subcommands:
  1. verify-screening: 100% candidate conservation, single-canonical schema checks,
     criterion-mapped exclusion & duplicate-pointer validation, and strict isolation
     of excluded / needs_fulltext records from ranked_included.
  2. verify-ranking: weight normalization (sum == 1.0), strict no-silent-zero-fill
     sub-score validation, exact composite score recomputation from native numbers,
     monotonic descending rank order, deterministic tie-breaking, and leave-one-
     criterion-out (LOCO) + weight-perturbation sensitivity/ablation checks.
  3. verify-result: single-canonical Harbor result.json contract validation, portable
     directory-prefixed POSIX sources[] with verified 64-hex SHA-256 digests,
     structured typed uncertainties[], honest `partial` enforcement, and embedded
     screening/ranking/sensitivity consistency checks.
"""

from __future__ import annotations

import argparse
import functools
import hashlib
import json
import math
import re
import sys
from pathlib import Path
from typing import Any, Dict, List, Optional, Sequence, Tuple

VALID_STATUSES = {"completed", "partial", "failed", "blocked"}
VALID_DECISIONS = {"included", "excluded", "needs_fulltext"}
VALID_SEVERITIES = {"blocking", "high", "medium", "low"}
SHA256_RE = re.compile(r"^[0-9a-f]{64}$")
WIN_DRIVE_RE = re.compile(r"^[A-Za-z]:")

GENERIC_REASON_STRINGS = {
    "",
    "n/a",
    "na",
    "none",
    "irrelevant",
    "not relevant",
    "excluded",
    "other",
    "tbd",
}
DUPLICATE_REASON_CODES = {"EXC-DUP", "EXC-PREPRINT-SUPERSEDED"}
BLOCKING_CATEGORIES = {
    "missing_abstract",
    "missing_fulltext",
    "missing_abstract_and_fulltext",
    "missing_metadata",
    "missing_ranking_metric",
    "unresolved_conflict",
    "incomplete_ranking_dimension",
    "empty_snapshot",
}
BLOCKING_KEYWORDS = (
    "missing abstract",
    "no abstract",
    "abstract missing",
    "missing full-text",
    "missing full text",
    "full-text needed",
    "full text needed",
    "needs_fulltext",
    "requires full-text",
    "requires full text",
    "unavailable full-text",
    "unavailable full text",
    "unresolved conflict",
    "missing metric",
    "missing sub-score",
    "摘要缺失",
    "缺少摘要",
    "无摘要",
    "全文缺失",
    "缺少全文",
    "需全文",
    "待全文",
    "未解决冲突",
)
ZERO_FILL_CUES = (
    "missing",
    "unavailable",
    "not reported",
    "unreported",
    "unknown",
    "n/a",
    "absent",
    "not available",
    "缺失",
    "未报告",
    "未知",
)

ID_ALIAS_KEYS = ("id", "paper_id", "candidate_id", "record_id", "doc_id")
DECISION_ALIAS_KEYS = ("decision", "label", "bucket", "screening_decision")
SCORE_MAP_ALIAS_KEYS = ("scores", "sub_scores", "criteria_scores")
COMPOSITE_ALIAS_KEYS = ("composite_score", "weighted_score", "score", "total_score")


def _load_json(path: str) -> Any:
    p = Path(path)
    if not p.exists():
        raise FileNotFoundError(f"File not found: {path}")
    with p.open("r", encoding="utf-8") as fh:
        return json.load(fh)


def _is_native_number(val: Any) -> bool:
    return (
        isinstance(val, (int, float))
        and not isinstance(val, bool)
        and not math.isnan(float(val))
        and not math.isinf(float(val))
    )


def _non_empty_text(value: Any) -> Optional[str]:
    if isinstance(value, str):
        stripped = value.strip()
        return stripped if stripped else None
    if isinstance(value, list):
        parts = [str(x).strip() for x in value if str(x).strip()]
        return "; ".join(parts) if parts else None
    return None


def _check_alias_duplication(
    obj: Dict[str, Any], alias_group: Tuple[str, ...], context: str, errors: List[str]
) -> None:
    present = [k for k in alias_group if k in obj]
    if len(present) > 1:
        errors.append(
            f"{context}: redundant alias keys present {present}; keep only canonical '{alias_group[0]}'."
        )


def _extract_canonical_id(record: Any, context: str, errors: List[str]) -> Optional[str]:
    if isinstance(record, str):
        val = record.strip()
        return val if val else None
    if isinstance(record, dict):
        _check_alias_duplication(record, ID_ALIAS_KEYS, context, errors)
        for key in ID_ALIAS_KEYS:
            if key in record:
                val = record[key]
                if isinstance(val, (str, int)) and not isinstance(val, bool) and str(val).strip():
                    if key != "id":
                        errors.append(
                            f"{context}: non-canonical ID key '{key}'; use canonical 'id'."
                        )
                    return str(val).strip()
    return None


def _extract_candidates(data: Any) -> Tuple[List[str], List[str]]:
    errors: List[str] = []
    if isinstance(data, list):
        items = data
    elif isinstance(data, dict):
        present_containers = [
            k for k in ("candidates", "records", "papers", "items") if isinstance(data.get(k), list)
        ]
        if len(present_containers) > 1:
            errors.append(
                f"Candidates JSON has redundant container keys {present_containers}; use only 'candidates'."
            )
        if not present_containers:
            errors.append("Candidates JSON must be a list or an object containing 'candidates'.")
            return [], errors
        items = data[present_containers[0]]
    else:
        errors.append("Candidates JSON must be a list or object.")
        return [], errors

    ids: List[str] = []
    seen: set[str] = set()
    for idx, item in enumerate(items):
        cid = _extract_canonical_id(item, f"candidates[{idx}]", errors)
        if not cid:
            errors.append(f"Candidate at index {idx} is missing a valid 'id'.")
            continue
        if cid in seen:
            errors.append(
                f"Candidate input contains duplicate ID '{cid}'; assign unique record IDs before screening."
            )
            continue
        seen.add(cid)
        ids.append(cid)
    return ids, errors


def _extract_screening_records(
    data: Any,
) -> Tuple[Dict[str, List[Dict[str, Any]]], Optional[List[Any]], List[str]]:
    """Extract {included, excluded, needs_fulltext} enforcing single-canonical schema."""
    errors: List[str] = []
    buckets: Dict[str, List[Dict[str, Any]]] = {
        "included": [],
        "excluded": [],
        "needs_fulltext": [],
    }
    ranked_included: Optional[List[Any]] = None

    if isinstance(data, dict):
        has_flat = "screening_decisions" in data
        has_decisions_alias = "decisions" in data
        has_nested_screening = isinstance(data.get("screening"), dict)
        has_bucket_keys = any(k in data for k in ("included", "excluded", "needs_fulltext"))

        active_modes = sum([has_flat, has_decisions_alias, has_nested_screening, has_bucket_keys])
        if active_modes > 1:
            errors.append(
                "Schema redundancy violation: multiple screening containers present "
                "(e.g., 'screening_decisions' alongside 'screening' or bucket arrays). "
                "Use a single canonical 'screening_decisions' array."
            )

        if "ranked_included" in data:
            if isinstance(data["ranked_included"], list):
                ranked_included = data["ranked_included"]
            else:
                errors.append("Field 'ranked_included' must be a list.")

        # Check redundant ranking.ranked_included when top-level ranked_included exists
        for rkey in ("ranking", "ranking_meta"):
            robj = data.get(rkey)
            if isinstance(robj, dict) and "ranked_included" in robj:
                if ranked_included is not None:
                    errors.append(
                        f"Schema redundancy violation: both top-level 'ranked_included' and "
                        f"'{rkey}.ranked_included' are present. Keep only top-level 'ranked_included'."
                    )
                elif isinstance(robj["ranked_included"], list):
                    ranked_included = robj["ranked_included"]

        if has_flat or has_decisions_alias:
            key_used = "screening_decisions" if has_flat else "decisions"
            if key_used != "screening_decisions":
                errors.append(
                    "Non-canonical screening key 'decisions'; use canonical 'screening_decisions'."
                )
            flat_items = data.get(key_used)
            if not isinstance(flat_items, list):
                errors.append(f"Field '{key_used}' must be a list.")
                return buckets, ranked_included, errors
            _populate_buckets_from_flat(flat_items, buckets, errors)
            return buckets, ranked_included, errors

        if has_nested_screening:
            nested = data["screening"]
            if "records" in nested and isinstance(nested["records"], list):
                _populate_buckets_from_flat(nested["records"], buckets, errors)
            else:
                _populate_buckets_from_dict(nested, buckets, errors)
            return buckets, ranked_included, errors

        if has_bucket_keys:
            _populate_buckets_from_dict(data, buckets, errors)
            return buckets, ranked_included, errors

        errors.append(
            "Decisions JSON must contain canonical 'screening_decisions' list "
            "(or a single bucketed screening structure)."
        )
        return buckets, ranked_included, errors

    if isinstance(data, list):
        _populate_buckets_from_flat(data, buckets, errors)
        return buckets, ranked_included, errors

    errors.append("Decisions JSON must be a list or object.")
    return buckets, ranked_included, errors


def _populate_buckets_from_flat(
    flat_items: List[Any], buckets: Dict[str, List[Dict[str, Any]]], errors: List[str]
) -> None:
    for idx, entry in enumerate(flat_items):
        if not isinstance(entry, dict):
            errors.append(f"screening_decisions[{idx}] must be an object.")
            continue
        _check_alias_duplication(entry, DECISION_ALIAS_KEYS, f"screening_decisions[{idx}]", errors)
        label = entry.get("decision")
        if not isinstance(label, str) or label.strip() not in VALID_DECISIONS:
            errors.append(
                f"screening_decisions[{idx}] (id={entry.get('id')}) must have canonical "
                f"'decision' in {sorted(VALID_DECISIONS)}, got {label!r}."
            )
            continue
        buckets[label.strip()].append(entry)


def _populate_buckets_from_dict(
    container: Dict[str, Any], buckets: Dict[str, List[Dict[str, Any]]], errors: List[str]
) -> None:
    for bucket_name in ("included", "excluded", "needs_fulltext"):
        raw_list = container.get(bucket_name, [])
        if raw_list is None:
            raw_list = []
        if not isinstance(raw_list, list):
            errors.append(f"Field '{bucket_name}' must be a list.")
            continue
        for idx, entry in enumerate(raw_list):
            if isinstance(entry, dict):
                buckets[bucket_name].append(entry)
            elif isinstance(entry, str):
                buckets[bucket_name].append({"id": entry})
            else:
                errors.append(f"Entry {idx} in '{bucket_name}' must be an object or ID string.")


def _validate_excluded_entry(
    entry: Dict[str, Any], cid: str, candidate_set: set[str]
) -> Tuple[bool, str]:
    code = _non_empty_text(entry.get("reason_code"))
    rationale = _non_empty_text(entry.get("rationale"))
    if not code:
        return False, "Missing canonical 'reason_code' (e.g., EXC-POP, EXC-DES, EXC-DUP)."
    if code.lower() in GENERIC_REASON_STRINGS:
        return False, f"Reason code '{code}' is too generic; map to an explicit criterion."
    if not rationale or rationale.lower() in GENERIC_REASON_STRINGS:
        return False, "Missing substantive exclusion 'rationale' citing evidence."
    if code.upper() in DUPLICATE_REASON_CODES:
        dup_of = _non_empty_text(entry.get("duplicate_of"))
        if not dup_of:
            return False, f"Duplicate exclusion '{code}' requires non-empty 'duplicate_of'."
        if dup_of == cid:
            return False, f"Duplicate exclusion '{code}' cannot reference itself ('{cid}')."
        if candidate_set and dup_of not in candidate_set:
            return (
                False,
                f"Duplicate exclusion '{code}' references unknown canonical ID '{dup_of}'.",
            )
    return True, ""


def cmd_verify_screening(args: argparse.Namespace) -> Dict[str, Any]:
    errors: List[str] = []
    warnings: List[str] = []

    try:
        candidates_raw = _load_json(args.candidates)
        decisions_raw = _load_json(args.decisions)
        ranked_override = _load_json(args.ranked) if args.ranked else None
    except (FileNotFoundError, json.JSONDecodeError, OSError) as exc:
        return {
            "ok": False,
            "subcommand": "verify-screening",
            "errors": [f"Failed to load input JSON: {exc}"],
            "warnings": [],
        }

    candidate_ids, cand_errors = _extract_candidates(candidates_raw)
    errors.extend(cand_errors)
    candidate_set = set(candidate_ids)

    buckets, ranked_included, dec_errors = _extract_screening_records(decisions_raw)
    errors.extend(dec_errors)

    if ranked_override is not None:
        if isinstance(ranked_override, list):
            ranked_included = ranked_override
        elif isinstance(ranked_override, dict) and isinstance(
            ranked_override.get("ranked_included"), list
        ):
            ranked_included = ranked_override["ranked_included"]
        else:
            errors.append("Ranked JSON must be a list or an object containing 'ranked_included'.")

    bucket_ids: Dict[str, List[str]] = {k: [] for k in VALID_DECISIONS}
    seen_global: Dict[str, str] = {}

    for bucket_name in ("included", "excluded", "needs_fulltext"):
        seen_local: set[str] = set()
        for idx, entry in enumerate(buckets[bucket_name]):
            ctx = f"{bucket_name}[{idx}]"
            cid = _extract_canonical_id(entry, ctx, errors)
            if not cid:
                errors.append(f"{ctx} is missing a valid canonical 'id'.")
                continue
            if cid in seen_local:
                errors.append(f"Duplicate candidate ID '{cid}' within '{bucket_name}'.")
                continue
            seen_local.add(cid)
            if cid in seen_global:
                errors.append(
                    f"Candidate ID '{cid}' appears in multiple buckets: "
                    f"'{seen_global[cid]}' and '{bucket_name}'."
                )
            else:
                seen_global[cid] = bucket_name
            bucket_ids[bucket_name].append(cid)

            if bucket_name == "excluded":
                ok_reason, msg = _validate_excluded_entry(entry, cid, candidate_set)
                if not ok_reason:
                    errors.append(f"Excluded candidate '{cid}': {msg}")
            elif bucket_name == "needs_fulltext":
                reason_code = _non_empty_text(entry.get("reason_code"))
                missing_info = _non_empty_text(entry.get("missing_info") or entry.get("rationale"))
                if not reason_code:
                    errors.append(
                        f"needs_fulltext candidate '{cid}' is missing canonical 'reason_code' (e.g., NFT-NO-ABS)."
                    )
                if not missing_info:
                    errors.append(
                        f"needs_fulltext candidate '{cid}' is missing 'missing_info' or 'rationale'."
                    )
            elif bucket_name == "included":
                if not _non_empty_text(entry.get("rationale") or entry.get("evidence_quote")):
                    warnings.append(f"Included candidate '{cid}' has no rationale/evidence_quote.")

    assigned_set = set(seen_global.keys())
    dropped_ids = sorted(candidate_set - assigned_set)
    fabricated_ids = sorted(assigned_set - candidate_set)

    if dropped_ids:
        errors.append(
            f"Candidate conservation violated: {len(dropped_ids)} candidate(s) dropped: {dropped_ids}"
        )
    if fabricated_ids:
        errors.append(
            f"Candidate conservation violated: {len(fabricated_ids)} fabricated ID(s) not in candidates: {fabricated_ids}"
        )

    total_assigned = (
        len(bucket_ids["included"])
        + len(bucket_ids["excluded"])
        + len(bucket_ids["needs_fulltext"])
    )
    if total_assigned != len(candidate_ids):
        errors.append(
            f"Count conservation mismatch: included({len(bucket_ids['included'])}) + "
            f"excluded({len(bucket_ids['excluded'])}) + "
            f"needs_fulltext({len(bucket_ids['needs_fulltext'])}) = {total_assigned} "
            f"!= total candidates ({len(candidate_ids)})."
        )

    included_set = set(bucket_ids["included"])
    excluded_set = set(bucket_ids["excluded"])
    needs_ft_set = set(bucket_ids["needs_fulltext"])

    if ranked_included is not None:
        ranked_seen: set[str] = set()
        for idx, item in enumerate(ranked_included):
            rid = _extract_canonical_id(item, f"ranked_included[{idx}]", errors)
            if not rid:
                errors.append(f"ranked_included[{idx}] is missing a valid canonical 'id'.")
                continue
            if rid in ranked_seen:
                errors.append(f"Duplicate ID '{rid}' in ranked_included.")
                continue
            ranked_seen.add(rid)
            if rid in excluded_set:
                errors.append(f"Excluded candidate '{rid}' illegally appears in ranked_included.")
            elif rid in needs_ft_set:
                errors.append(
                    f"needs_fulltext candidate '{rid}' illegally appears in ranked_included."
                )
            elif rid not in included_set:
                errors.append(f"Candidate '{rid}' in ranked_included is not in the included set.")

        missing_from_ranked = sorted(included_set - ranked_seen)
        if missing_from_ranked:
            errors.append(
                f"Included candidate(s) missing from ranked_included: {missing_from_ranked}"
            )

    return {
        "ok": len(errors) == 0,
        "subcommand": "verify-screening",
        "counts": {
            "total_candidates": len(candidate_ids),
            "included": len(bucket_ids["included"]),
            "excluded": len(bucket_ids["excluded"]),
            "needs_fulltext": len(bucket_ids["needs_fulltext"]),
            "ranked_included": len(ranked_included) if ranked_included is not None else None,
        },
        "dropped_ids": dropped_ids,
        "fabricated_ids": fabricated_ids,
        "errors": errors,
        "warnings": warnings,
    }


def _parse_weights_config(
    raw: Any,
) -> Tuple[Dict[str, float], Optional[Tuple[float, float]], List[Dict[str, str]], List[str]]:
    errors: List[str] = []
    weights_obj: Any = raw
    scale: Optional[Tuple[float, float]] = None
    tie_breakers: List[Dict[str, str]] = []

    if isinstance(raw, dict) and "weights" in raw:
        weights_obj = raw["weights"]
        raw_scale = raw.get("scale")
        if raw_scale is not None:
            if (
                isinstance(raw_scale, list)
                and len(raw_scale) == 2
                and all(_is_native_number(v) for v in raw_scale)
                and float(raw_scale[0]) < float(raw_scale[1])
            ):
                scale = (float(raw_scale[0]), float(raw_scale[1]))
            else:
                errors.append("Field 'scale' must be a 2-element numeric list [min, max] with min < max.")

        raw_tb = raw.get("tie_breakers")
        if raw_tb is not None:
            if not isinstance(raw_tb, list):
                errors.append("Field 'tie_breakers' must be a list.")
            else:
                for idx, tb in enumerate(raw_tb):
                    if isinstance(tb, dict) and isinstance(tb.get("field"), str) and tb["field"].strip():
                        order = str(tb.get("order", "desc")).strip().lower()
                        if order not in ("asc", "desc"):
                            errors.append(
                                f"tie_breakers[{idx}] has invalid order '{order}' (expected 'asc' or 'desc')."
                            )
                        else:
                            tie_breakers.append({"field": tb["field"].strip(), "order": order})
                    else:
                        errors.append(
                            f"tie_breakers[{idx}] must be an object {{'field': ..., 'order': 'asc'|'desc'}}."
                        )

    if not isinstance(weights_obj, dict) or not weights_obj:
        errors.append("Weights JSON must provide a non-empty mapping of criterion -> weight.")
        return {}, scale, tie_breakers, errors

    weights: Dict[str, float] = {}
    for crit, val in weights_obj.items():
        if not _is_native_number(val):
            errors.append(f"Weight for criterion '{crit}' must be a finite native number, got {val!r}.")
            continue
        fval = float(val)
        if fval < 0.0:
            errors.append(f"Weight for criterion '{crit}' cannot be negative ({fval}).")
            continue
        weights[str(crit)] = fval

    return weights, scale, tie_breakers, errors


def _resolve_field(item: Dict[str, Any], field_path: str) -> Any:
    if field_path == "id":
        return item.get("id")
    if field_path in item:
        return item[field_path]
    cur: Any = item
    for part in field_path.split("."):
        if isinstance(cur, dict) and part in cur:
            cur = cur[part]
        else:
            return None
    return cur


def _compare_tie_break(
    a: Dict[str, Any], b: Dict[str, Any], tie_breakers: Sequence[Dict[str, str]]
) -> Tuple[int, Optional[str]]:
    """Return (-1 if a should precede b, 0 if still tied, +1 if b should precede a) and rule name."""
    for tb in tie_breakers:
        field = tb["field"]
        order = tb["order"]
        va = _resolve_field(a, field)
        vb = _resolve_field(b, field)
        if va is None and vb is None:
            continue
        if va is None:
            return 1, f"{field} ({order})"
        if vb is None:
            return -1, f"{field} ({order})"

        if _is_native_number(va) and _is_native_number(vb):
            if math.isclose(float(va), float(vb), rel_tol=0.0, abs_tol=1e-9):
                continue
            diff = float(va) - float(vb)
        else:
            sa, sb = str(va), str(vb)
            if sa == sb:
                continue
            diff = -1.0 if sa < sb else 1.0

        if order == "desc":
            return (-1 if diff > 0 else 1), f"{field} (desc)"
        return (-1 if diff < 0 else 1), f"{field} (asc)"
    return 0, None


def _rank_items_with_weights(
    rows: Sequence[Tuple[Dict[str, Any], str]],
    weights: Dict[str, float],
    tie_breakers: Sequence[Dict[str, str]],
    tol: float,
) -> List[str]:
    scored: List[Tuple[Dict[str, Any], float, str]] = []
    for item, rid in rows:
        sub_scores = item["scores"]
        comp = sum(w * float(sub_scores[c]) for c, w in weights.items())
        scored.append((item, comp, rid))

    def _cmp(
        x: Tuple[Dict[str, Any], float, str], y: Tuple[Dict[str, Any], float, str]
    ) -> int:
        if x[1] > y[1] + tol:
            return -1
        if y[1] > x[1] + tol:
            return 1
        tb_res, _ = _compare_tie_break(x[0], y[0], tie_breakers)
        if tb_res != 0:
            return tb_res
        return -1 if x[2] < y[2] else (1 if x[2] > y[2] else 0)

    ordered = sorted(scored, key=functools.cmp_to_key(_cmp))
    return [rid for _, _, rid in ordered]


def _kendall_tau(order_a: Sequence[str], order_b: Sequence[str]) -> float:
    n = len(order_a)
    if n < 2:
        return 1.0
    pos_b = {item_id: idx for idx, item_id in enumerate(order_b)}
    concordant = 0
    discordant = 0
    for i in range(n):
        for j in range(i + 1, n):
            if pos_b[order_a[i]] < pos_b[order_a[j]]:
                concordant += 1
            else:
                discordant += 1
    total = n * (n - 1) / 2.0
    return round((concordant - discordant) / total, 4)


def _max_rank_shift(order_a: Sequence[str], order_b: Sequence[str]) -> int:
    pos_b = {item_id: idx for idx, item_id in enumerate(order_b)}
    return max((abs(idx - pos_b[item_id]) for idx, item_id in enumerate(order_a)), default=0)


def _compute_sensitivity(
    rows: Sequence[Tuple[Dict[str, Any], str]],
    weights: Dict[str, float],
    tie_breakers: Sequence[Dict[str, str]],
    tol: float,
    delta: float = 0.10,
) -> Dict[str, Any]:
    baseline_order = [rid for _, rid in rows]
    scenarios: List[Dict[str, Any]] = []

    if len(weights) >= 2 and len(rows) >= 1:
        criteria = sorted(weights.keys())
        # 1. Leave-One-Criterion-Out (LOCO)
        for crit in criteria:
            rem = 1.0 - weights[crit]
            if rem <= 1e-9:
                continue
            loco_w = {
                c: (0.0 if c == crit else weights[c] / rem) for c in criteria
            }
            order = _rank_items_with_weights(rows, loco_w, tie_breakers, tol)
            scenarios.append(
                {
                    "name": f"loco_drop_{crit}",
                    "top1_id": order[0] if order else None,
                    "order": order,
                    "kendall_tau": _kendall_tau(baseline_order, order),
                    "max_rank_shift": _max_rank_shift(baseline_order, order),
                    "rank_changed": order != baseline_order,
                }
            )

        # 2. Weight perturbation (+/- delta)
        for crit in criteria:
            for sign_label, sign in (("plus", 1.0), ("minus", -1.0)):
                new_w_c = min(1.0, max(0.0, weights[crit] + sign * delta))
                if math.isclose(new_w_c, weights[crit], abs_tol=1e-9):
                    continue
                other_sum = sum(weights[c] for c in criteria if c != crit)
                if other_sum <= 1e-9:
                    continue
                rem_target = 1.0 - new_w_c
                pert_w = {
                    c: (new_w_c if c == crit else weights[c] * (rem_target / other_sum))
                    for c in criteria
                }
                order = _rank_items_with_weights(rows, pert_w, tie_breakers, tol)
                scenarios.append(
                    {
                        "name": f"perturb_{crit}_{sign_label}_{int(round(delta * 100))}pct",
                        "top1_id": order[0] if order else None,
                        "order": order,
                        "kendall_tau": _kendall_tau(baseline_order, order),
                        "max_rank_shift": _max_rank_shift(baseline_order, order),
                        "rank_changed": order != baseline_order,
                    }
                )

    base_top1 = baseline_order[0] if baseline_order else None
    top1_stable = all(s["top1_id"] == base_top1 for s in scenarios)
    rank_order_stable = all(not s["rank_changed"] for s in scenarios)
    kendall_tau_min = min((s["kendall_tau"] for s in scenarios), default=1.0)
    max_shift = max((s["max_rank_shift"] for s in scenarios), default=0)

    return {
        "method": f"loco_and_perturbation_pm_{delta:.2f}",
        "baseline_order": baseline_order,
        "scenario_count": len(scenarios),
        "top1_stable": top1_stable,
        "rank_order_stable": rank_order_stable,
        "kendall_tau_min": kendall_tau_min,
        "max_rank_shift": max_shift,
        "scenarios": scenarios,
    }


def _check_silent_zero_fill(item: Dict[str, Any], rid: str, crit: str, val: float) -> Optional[str]:
    if not math.isclose(val, 0.0, abs_tol=1e-12):
        return None
    missing_metrics = item.get("missing_metrics")
    if isinstance(missing_metrics, list) and crit in missing_metrics:
        return (
            f"Silent zero-fill violation for '{rid}': criterion '{crit}' is listed in "
            "'missing_metrics' yet assigned numeric score 0.0."
        )
    notes = item.get("score_notes") or item.get("criteria_notes") or {}
    if isinstance(notes, dict):
        note_text = str(notes.get(crit, "")).lower()
        if any(cue in note_text for cue in ZERO_FILL_CUES):
            return (
                f"Silent zero-fill violation for '{rid}': criterion '{crit}' has score 0.0 "
                f"with missing/unavailable note ({notes.get(crit)!r})."
            )
    return None


def _verify_ranking_core(
    weights: Dict[str, float],
    scale: Optional[Tuple[float, float]],
    tie_breakers: List[Dict[str, str]],
    ranked_items: List[Any],
    reported_sensitivity: Optional[Dict[str, Any]],
    tol: float,
    delta: float = 0.10,
) -> Dict[str, Any]:
    errors: List[str] = []
    warnings: List[str] = []
    mismatches: List[Dict[str, Any]] = []
    order_violations: List[Dict[str, Any]] = []
    tie_break_violations: List[Dict[str, Any]] = []

    weights_sum = sum(weights.values())
    if weights and abs(weights_sum - 1.0) > max(tol, 1e-4):
        errors.append(f"Weights must sum to 1.0 within tolerance, got {weights_sum:.6f}.")

    effective_tb = list(tie_breakers)
    if not effective_tb and weights:
        primary_crit = sorted(weights.items(), key=lambda kv: (-kv[1], kv[0]))[0][0]
        effective_tb = [
            {"field": f"scores.{primary_crit}", "order": "desc"},
            {"field": "year", "order": "desc"},
            {"field": "id", "order": "asc"},
        ]
    elif effective_tb and effective_tb[-1].get("field") != "id":
        warnings.append(
            "tie_breakers does not terminate with deterministic {'field': 'id', 'order': 'asc'}."
        )

    recomputed_rows: List[Tuple[Dict[str, Any], float, str]] = []
    seen_ids: set[str] = set()

    for idx, item in enumerate(ranked_items):
        ctx = f"ranked_included[{idx}]"
        if not isinstance(item, dict):
            errors.append(f"{ctx} must be an object.")
            continue

        rid = _extract_canonical_id(item, ctx, errors)
        if not rid:
            errors.append(f"{ctx} is missing a valid canonical 'id'.")
            rid = f"<index:{idx}>"
        elif rid in seen_ids:
            errors.append(f"Duplicate ID '{rid}' in ranked_included.")
        else:
            seen_ids.add(rid)

        _check_alias_duplication(item, SCORE_MAP_ALIAS_KEYS, f"ranked '{rid}'", errors)
        _check_alias_duplication(item, COMPOSITE_ALIAS_KEYS, f"ranked '{rid}'", errors)

        # Reject formatted-string score_breakdown (R1 RANK-HO-01 nit)
        if "score_breakdown" in item:
            sb = item["score_breakdown"]
            if isinstance(sb, dict) and any(isinstance(v, str) for v in sb.values()):
                errors.append(
                    f"Ranked item '{rid}' contains formatted-string 'score_breakdown'; "
                    "keep only native numeric 'scores' and 'composite_score'."
                )

        rank_val = item.get("rank")
        expected_rank = idx + 1
        if rank_val is None:
            errors.append(f"Ranked item '{rid}' is missing integer 'rank'.")
        elif not isinstance(rank_val, int) or isinstance(rank_val, bool):
            errors.append(f"Ranked item '{rid}' has non-integer rank '{rank_val}'.")
        elif rank_val != expected_rank:
            errors.append(
                f"Ranked item '{rid}' has rank {rank_val}, expected contiguous rank {expected_rank}."
            )

        if "scores" not in item or not isinstance(item["scores"], dict):
            errors.append(f"Ranked item '{rid}' must contain canonical object 'scores'.")
            continue
        sub_scores = item["scores"]

        expected_score = 0.0
        item_valid = True
        for crit, weight in weights.items():
            if crit not in sub_scores or sub_scores[crit] is None:
                errors.append(
                    f"Ranked item '{rid}' is missing sub-score for criterion '{crit}' "
                    "(never omit or silently zero-fill required ranking metrics)."
                )
                item_valid = False
                continue
            sval = sub_scores[crit]
            if not _is_native_number(sval):
                errors.append(
                    f"Ranked item '{rid}' has non-numeric sub-score for '{crit}': {sval!r}."
                )
                item_valid = False
                continue
            fsval = float(sval)
            zf_err = _check_silent_zero_fill(item, rid, crit, fsval)
            if zf_err:
                errors.append(zf_err)
                item_valid = False
                continue
            if scale is not None and (fsval < scale[0] - 1e-9 or fsval > scale[1] + 1e-9):
                errors.append(
                    f"Ranked item '{rid}' sub-score '{crit}'={fsval} outside declared scale {list(scale)}."
                )
                item_valid = False
                continue
            expected_score += weight * fsval

        reported = item.get("composite_score")
        if not _is_native_number(reported):
            errors.append(
                f"Ranked item '{rid}' is missing native numeric canonical 'composite_score'."
            )
            item_valid = False
        elif item_valid:
            diff = abs(float(reported) - expected_score)
            if diff > tol:
                mismatches.append(
                    {
                        "id": rid,
                        "rank": rank_val,
                        "reported_score": float(reported),
                        "recomputed_score": round(expected_score, 6),
                        "abs_diff": round(diff, 6),
                    }
                )
                errors.append(
                    f"Arithmetic mismatch for '{rid}': reported={float(reported):.6f}, "
                    f"recomputed={expected_score:.6f} (diff={diff:.6f} > tol={tol})."
                )

        if item_valid:
            recomputed_rows.append((item, expected_score, rid))

    # Monotonic descending order and deterministic tie-breaking
    for i in range(len(recomputed_rows) - 1):
        item_a, score_a, id_a = recomputed_rows[i]
        item_b, score_b, id_b = recomputed_rows[i + 1]
        if score_a < score_b - tol:
            order_violations.append(
                {
                    "upper_id": id_a,
                    "upper_score": round(score_a, 6),
                    "lower_id": id_b,
                    "lower_score": round(score_b, 6),
                }
            )
            errors.append(
                f"Non-monotonic rank order: '{id_a}' ({score_a:.6f}) ranked above "
                f"'{id_b}' ({score_b:.6f})."
            )
        elif abs(score_a - score_b) <= tol:
            cmp_res, rule_name = _compare_tie_break(item_a, item_b, effective_tb)
            if cmp_res > 0:
                tie_break_violations.append(
                    {
                        "upper_id": id_a,
                        "lower_id": id_b,
                        "tied_score": round(score_a, 6),
                        "violated_rule": rule_name,
                    }
                )
                errors.append(
                    f"Tie-break violation between '{id_a}' and '{id_b}' at score "
                    f"{score_a:.6f} on rule '{rule_name}'."
                )

    sensitivity = _compute_sensitivity(
        [(it, rid) for it, _, rid in recomputed_rows],
        weights,
        effective_tb,
        tol=tol,
        delta=delta,
    )

    # Cross-check reported sensitivity if provided
    if isinstance(reported_sensitivity, dict):
        for bool_key in ("top1_stable", "rank_order_stable"):
            if bool_key in reported_sensitivity and reported_sensitivity[bool_key] != sensitivity[bool_key]:
                errors.append(
                    f"Sensitivity mismatch on '{bool_key}': reported={reported_sensitivity[bool_key]}, "
                    f"recomputed={sensitivity[bool_key]}."
                )
        if "max_rank_shift" in reported_sensitivity and reported_sensitivity["max_rank_shift"] != sensitivity["max_rank_shift"]:
            errors.append(
                f"Sensitivity mismatch on 'max_rank_shift': reported={reported_sensitivity['max_rank_shift']}, "
                f"recomputed={sensitivity['max_rank_shift']}."
            )

    return {
        "ok": len(errors) == 0,
        "subcommand": "verify-ranking",
        "item_count": len(ranked_items),
        "weights_sum": round(weights_sum, 6),
        "tie_breakers_applied": effective_tb,
        "mismatches": mismatches,
        "order_violations": order_violations,
        "tie_break_violations": tie_break_violations,
        "sensitivity": sensitivity,
        "errors": errors,
        "warnings": warnings,
    }


def cmd_verify_ranking(args: argparse.Namespace) -> Dict[str, Any]:
    tol = float(args.tolerance)
    delta = float(args.perturbation)
    try:
        weights_raw = _load_json(args.weights)
        ranked_raw = _load_json(args.ranked)
    except (FileNotFoundError, json.JSONDecodeError, OSError) as exc:
        return {
            "ok": False,
            "subcommand": "verify-ranking",
            "errors": [f"Failed to load input JSON: {exc}"],
            "warnings": [],
        }

    weights, scale, tie_breakers, w_errors = _parse_weights_config(weights_raw)
    reported_sensitivity: Optional[Dict[str, Any]] = None

    if isinstance(ranked_raw, list):
        ranked_items = ranked_raw
    elif isinstance(ranked_raw, dict):
        if isinstance(ranked_raw.get("ranked_included"), list):
            ranked_items = ranked_raw["ranked_included"]
        else:
            w_errors.append("Ranked JSON must be a list or contain canonical 'ranked_included'.")
            ranked_items = []
        rmeta = ranked_raw.get("ranking_meta") or ranked_raw.get("ranking")
        if isinstance(rmeta, dict) and isinstance(rmeta.get("sensitivity"), dict):
            reported_sensitivity = rmeta["sensitivity"]
    else:
        w_errors.append("Ranked JSON must be a list or object.")
        ranked_items = []

    report = _verify_ranking_core(
        weights=weights,
        scale=scale,
        tie_breakers=tie_breakers,
        ranked_items=ranked_items,
        reported_sensitivity=reported_sensitivity if args.check_sensitivity else None,
        tol=tol,
        delta=delta,
    )
    if w_errors:
        report["errors"] = w_errors + report["errors"]
        report["ok"] = False
    return report


def _validate_portable_posix_path(path_str: Any) -> Optional[str]:
    if not isinstance(path_str, str) or not path_str.strip():
        return "must be a non-empty string."
    if path_str != path_str.strip():
        return f"'{path_str}' has leading/trailing whitespace."
    if "\\" in path_str:
        return f"'{path_str}' contains Windows backslash; use POSIX '/'."
    if WIN_DRIVE_RE.match(path_str):
        return f"'{path_str}' is a Windows drive path; use a portable relative POSIX path."
    if path_str.startswith("/"):
        return f"'{path_str}' is an absolute path; use a portable relative POSIX path."
    if path_str.startswith("./"):
        return f"'{path_str}' must not start with './'; use clean directory-prefixed POSIX path."
    if "/" not in path_str:
        return f"'{path_str}' is a bare filename; must be directory-prefixed (e.g., 'inputs/{path_str}')."
    segments = path_str.split("/")
    if any(seg == "" or seg == "." or seg == ".." for seg in segments):
        return f"'{path_str}' contains invalid path segment (empty, '.', or '..')."
    return None


def _file_sha256(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as fh:
        for chunk in iter(lambda: fh.read(65536), b""):
            h.update(chunk)
    return h.hexdigest()


def _validate_sources(
    sources: Any, status: Any, base_dir: Optional[str], errors: List[str]
) -> None:
    if not isinstance(sources, list):
        errors.append("Field 'sources' must be a list.")
        return
    if len(sources) == 0 and status in ("completed", "partial"):
        errors.append(f"Field 'sources' cannot be empty when status is '{status}'.")
        return

    base_path = Path(base_dir).resolve() if base_dir else None
    seen_paths: set[str] = set()
    for idx, src in enumerate(sources):
        if not isinstance(src, dict):
            errors.append(
                f"sources[{idx}] must be an object {{path, sha256, description}}, not {type(src).__name__}."
            )
            continue
        p_val = src.get("path")
        p_err = _validate_portable_posix_path(p_val)
        if p_err:
            errors.append(f"sources[{idx}].path {p_err}")
        else:
            if p_val in seen_paths:
                errors.append(f"sources[{idx}].path duplicate source '{p_val}'.")
            seen_paths.add(p_val)

        sha = src.get("sha256")
        if not isinstance(sha, str) or not SHA256_RE.match(sha):
            errors.append(
                f"sources[{idx}].sha256 must be a 64-character lowercase hex SHA-256 digest, got {sha!r}."
            )
        elif base_path is not None and not p_err:
            target = (base_path / p_val).resolve()
            if not target.exists() or not target.is_file():
                errors.append(
                    f"sources[{idx}].path '{p_val}' not found under --base-dir '{base_dir}'."
                )
            else:
                actual_sha = _file_sha256(target)
                if actual_sha != sha:
                    errors.append(
                        f"sources[{idx}].sha256 mismatch for '{p_val}': declared={sha}, actual={actual_sha}."
                    )

        if not _non_empty_text(src.get("description")):
            errors.append(f"sources[{idx}].description must be a non-empty string.")


def _validate_uncertainties(
    uncertainties: Any, status: Any, errors: List[str]
) -> Tuple[List[str], set[str]]:
    blocking: List[str] = []
    covered_ids: set[str] = set()
    if not isinstance(uncertainties, list):
        errors.append("Field 'uncertainties' must be a list.")
        return blocking, covered_ids
    if status == "partial" and len(uncertainties) == 0:
        errors.append(
            "Field 'uncertainties' must be non-empty when status is 'partial'."
        )
        return blocking, covered_ids

    seen_uid: set[str] = set()
    for idx, item in enumerate(uncertainties):
        if not isinstance(item, dict):
            errors.append(
                f"uncertainties[{idx}] must be a typed object "
                "{id, category, severity, affected_ids, description}."
            )
            continue
        uid = _non_empty_text(item.get("id"))
        if not uid:
            errors.append(f"uncertainties[{idx}].id must be a non-empty string.")
        elif uid in seen_uid:
            errors.append(f"Duplicate uncertainty id '{uid}'.")
        else:
            seen_uid.add(uid)

        cat = _non_empty_text(item.get("category"))
        if not cat:
            errors.append(f"uncertainties[{idx}].category must be a non-empty string.")

        sev = item.get("severity")
        if not isinstance(sev, str) or sev not in VALID_SEVERITIES:
            errors.append(
                f"uncertainties[{idx}].severity must be one of {sorted(VALID_SEVERITIES)}, got {sev!r}."
            )

        aff = item.get("affected_ids")
        if not isinstance(aff, list) or not all(isinstance(x, str) and x.strip() for x in aff):
            errors.append(
                f"uncertainties[{idx}].affected_ids must be a list of non-empty strings."
            )
        else:
            covered_ids.update(x.strip() for x in aff)

        desc = _non_empty_text(item.get("description"))
        if not desc:
            errors.append(f"uncertainties[{idx}].description must be a non-empty string.")

        # Detect blocking uncertainty
        if sev == "blocking" or item.get("blocking") is True:
            blocking.append(f"uncertainties[{idx}] ({uid or idx}) severity=blocking")
        elif cat and cat.lower() in BLOCKING_CATEGORIES:
            blocking.append(f"uncertainties[{idx}] ({uid or idx}) category={cat}")
        elif desc and any(kw in desc.lower() for kw in BLOCKING_KEYWORDS):
            blocking.append(f"uncertainties[{idx}] ({uid or idx}) blocking description")

    return blocking, covered_ids


def cmd_verify_result(args: argparse.Namespace) -> Dict[str, Any]:
    errors: List[str] = []
    warnings: List[str] = []
    tol = float(args.tolerance)

    try:
        result = _load_json(args.result)
    except (FileNotFoundError, json.JSONDecodeError, OSError) as exc:
        return {
            "ok": False,
            "subcommand": "verify-result",
            "errors": [f"Failed to load result JSON: {exc}"],
            "warnings": [],
        }

    if not isinstance(result, dict):
        return {
            "ok": False,
            "subcommand": "verify-result",
            "errors": ["Result JSON must be a top-level object."],
            "warnings": [],
        }

    # 1. case_id & status
    case_id = result.get("case_id")
    if not isinstance(case_id, str) or not case_id.strip():
        errors.append("Missing or empty string field 'case_id'.")

    status = result.get("status")
    if not isinstance(status, str) or status not in VALID_STATUSES:
        errors.append(f"Field 'status' must be one of {sorted(VALID_STATUSES)}, got {status!r}.")

    # 2. Single-canonical schema enforcement (reject R1 RANK-HO-01 duplicates)
    if "ranking" in result and "ranking_meta" in result:
        errors.append(
            "Schema redundancy violation: both 'ranking' and 'ranking_meta' present; use only 'ranking_meta'."
        )

    buckets, ranked_included, screen_errors = _extract_screening_records(result)
    errors.extend(screen_errors)

    # 3. Portable POSIX sources[] + verified 64-hex SHA-256
    _validate_sources(result.get("sources"), status, args.base_dir, errors)

    # 4. Structured typed uncertainties[]
    blocking_conditions, covered_ids = _validate_uncertainties(
        result.get("uncertainties"), status, errors
    )

    # 5. Blocking detection from screening & ranked items
    needs_ft_ids = [
        entry["id"] for entry in buckets["needs_fulltext"] if isinstance(entry.get("id"), str)
    ]
    if needs_ft_ids:
        blocking_conditions.append(f"needs_fulltext ({len(needs_ft_ids)} item(s): {needs_ft_ids})")
        uncovered = [cid for cid in needs_ft_ids if cid not in covered_ids]
        if uncovered:
            errors.append(
                f"Uncertainties coverage gap: needs_fulltext ID(s) {uncovered} not listed in "
                "any uncertainties[].affected_ids."
            )

    if isinstance(ranked_included, list):
        for idx, item in enumerate(ranked_included):
            if isinstance(item, dict):
                mm = item.get("missing_metrics")
                if isinstance(mm, list) and len(mm) > 0:
                    blocking_conditions.append(
                        f"ranked_included[{idx}] ({item.get('id')}) has missing_metrics={mm}"
                    )

    if blocking_conditions and status == "completed":
        errors.append(
            "Dishonest status 'completed': unresolved blocking conditions require status='partial'. "
            f"Detected: {blocking_conditions}"
        )

    # 6. Embedded screening vs ranked_included isolation check
    included_ids = {
        entry["id"] for entry in buckets["included"] if isinstance(entry.get("id"), str)
    }
    excluded_ids = {
        entry["id"] for entry in buckets["excluded"] if isinstance(entry.get("id"), str)
    }
    needs_ft_set = set(needs_ft_ids)

    if isinstance(ranked_included, list) and (included_ids or excluded_ids or needs_ft_set):
        ranked_seen: set[str] = set()
        for idx, item in enumerate(ranked_included):
            rid = _extract_canonical_id(item, f"ranked_included[{idx}]", errors)
            if not rid:
                continue
            if rid in ranked_seen:
                errors.append(f"Duplicate ID '{rid}' in ranked_included.")
                continue
            ranked_seen.add(rid)
            if rid in excluded_ids:
                errors.append(f"Embedded isolation error: excluded ID '{rid}' appears in ranked_included.")
            elif rid in needs_ft_set:
                errors.append(
                    f"Embedded isolation error: needs_fulltext ID '{rid}' appears in ranked_included."
                )
            elif rid not in included_ids:
                errors.append(
                    f"Embedded isolation error: ranked ID '{rid}' is not in included set."
                )
        missing_ranked = sorted(included_ids - ranked_seen)
        if missing_ranked:
            errors.append(f"Included ID(s) missing from ranked_included: {missing_ranked}")

    # 7. Embedded ranking & sensitivity verification if ranking_meta/ranking has weights
    rmeta = result.get("ranking_meta")
    if rmeta is None:
        rmeta = result.get("ranking")
    embedded_sensitivity: Optional[Dict[str, Any]] = None
    if isinstance(rmeta, dict) and "weights" in rmeta and isinstance(ranked_included, list):
        weights, scale, tie_breakers, w_errors = _parse_weights_config(rmeta)
        errors.extend(w_errors)
        if weights:
            rank_report = _verify_ranking_core(
                weights=weights,
                scale=scale,
                tie_breakers=tie_breakers,
                ranked_items=ranked_included,
                reported_sensitivity=rmeta.get("sensitivity")
                if isinstance(rmeta.get("sensitivity"), dict)
                else None,
                tol=tol,
            )
            errors.extend(rank_report["errors"])
            warnings.extend(rank_report["warnings"])
            embedded_sensitivity = rank_report["sensitivity"]

    return {
        "ok": len(errors) == 0,
        "subcommand": "verify-result",
        "case_id": case_id,
        "status": status,
        "blocking_conditions": blocking_conditions,
        "sensitivity": embedded_sensitivity,
        "errors": errors,
        "warnings": warnings,
    }


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="screening_rank_audit.py",
        description="Deterministic 3-gate audit CLI for literature screening & intelligent ranking (R2).",
    )
    sub = parser.add_subparsers(dest="subcommand", required=True)

    p_screen = sub.add_parser(
        "verify-screening",
        help="Verify 100% candidate conservation, single-canonical schema, exclusion reasons, and ranking isolation.",
    )
    p_screen.add_argument("--candidates", required=True, help="Path to candidate pool JSON.")
    p_screen.add_argument("--decisions", required=True, help="Path to screening decisions JSON.")
    p_screen.add_argument(
        "--ranked",
        required=False,
        help="Optional separate path to ranked_included JSON.",
    )
    p_screen.set_defaults(func=cmd_verify_screening)

    p_rank = sub.add_parser(
        "verify-ranking",
        help="Recompute weighted composite scores, verify rank order & tie-breaking, and run sensitivity ablation.",
    )
    p_rank.add_argument("--weights", required=True, help="Path to weights & tie-breaker JSON.")
    p_rank.add_argument("--ranked", required=True, help="Path to ranked list JSON.")
    p_rank.add_argument(
        "--tolerance",
        type=float,
        default=1e-4,
        help="Numeric tolerance for weight sum and score recomputation (default: 1e-4).",
    )
    p_rank.add_argument(
        "--perturbation",
        type=float,
        default=0.10,
        help="Weight perturbation delta for sensitivity analysis (default: 0.10).",
    )
    p_rank.add_argument(
        "--check-sensitivity",
        action="store_true",
        help="Cross-check reported sensitivity metrics against deterministic recomputation.",
    )
    p_rank.set_defaults(func=cmd_verify_ranking)

    p_res = sub.add_parser(
        "verify-result",
        help="Validate single-canonical Harbor result.json, portable SHA-256 sources, typed uncertainties, and honest partial.",
    )
    p_res.add_argument("--result", required=True, help="Path to result.json.")
    p_res.add_argument(
        "--base-dir",
        required=False,
        default=None,
        help="Optional base directory to verify SHA-256 digests of sources[].path on disk.",
    )
    p_res.add_argument(
        "--tolerance",
        type=float,
        default=1e-4,
        help="Numeric tolerance for embedded ranking recomputation (default: 1e-4).",
    )
    p_res.set_defaults(func=cmd_verify_result)

    return parser


def main(argv: Optional[Sequence[str]] = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)
    report = args.func(args)
    print(json.dumps(report, ensure_ascii=False, indent=2))
    return 0 if report.get("ok") else 1


if __name__ == "__main__":
    sys.exit(main())
