#!/usr/bin/env python3
"""Single-pass non-blocking audit CLI for Literature Screening & Intelligent Ranking (R5).

Pure Python 3.9+ standard-library verification tool centered on `verify-result`:
  - 100% PRISMA candidate conservation (`total = included + excluded + needs_fulltext`
    and `unique_after_dedup = total - duplicates_removed`), duplicate-ID detection,
    PICO/criterion exclusion & triage codes (`EXC-*` / `NFT-*`), duplicate-pointer/
    cluster integrity (no chains/cycles), and `triage_priority` isolation.
  - Strict bucket isolation: zero `excluded` or `needs_fulltext` leakage into
    `ranked_included`, and 100% of `included` records ranked once.
  - Calibrated ranking & fairness audit: normalized weights (sum == 1.0), citation/
    recency bias guard (preventing recency or citation dominance over relevance/rigor),
    strict no-silent-zero-fill sub-score checks, zero fabricated metadata/quotes against
    `--candidates`, exact `composite_score = sum(w * s)`, contiguous ranks `1..N`,
    deterministic tie-breaking, and LOCO + +/-0.10 sensitivity with rank-reversal diagnosis.
  - Optional `--sync-computed`: deterministically syncs exact `composite_score`,
    tie-broken order, contiguous `rank`, `ranking_meta.sensitivity`, and `prisma_summary`
    in-place without fabricating missing sub-scores or touching native `output_contract`.
  - Non-blocking by default: exits 0 with structured `ok`/`errors`/`warnings`; pass
    `--strict` to exit 1 when `ok` is false.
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
NO_ABSTRACT_CODES = {"NFT-NO-ABS"}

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
SOURCE_PATH_KEYS = ("path", "source", "file", "uri", "location")
UNCERTAINTY_TEXT_KEYS = ("description", "message", "detail", "reason", "summary")
UNCERTAINTY_IDS_KEYS = ("affected_ids", "paper_ids", "candidate_ids", "ids")
CANDIDATE_LIST_KEYS = (
    "candidates",
    "records",
    "papers",
    "items",
    "literature",
    "articles",
    "documents",
)
BIAS_CRITERION_KEYWORDS = (
    "recency",
    "citation",
    "citations",
    "freshness",
    "pub_year",
    "publication_year",
    "impact_factor",
    "h_index",
    "popularity",
)
BIAS_TIE_BREAKER_FIELDS = {
    "year",
    "pub_year",
    "publication_year",
    "citations",
    "citation_count",
}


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
            f"{context}: redundant alias keys present {present}; keep only one key (prefer '{alias_group[0]}')."
        )


def _extract_id(
    record: Any, context: str, errors: List[str], warnings: Optional[List[str]] = None
) -> Optional[str]:
    if isinstance(record, str):
        val = record.strip()
        return val if val else None
    if isinstance(record, dict):
        _check_alias_duplication(record, ID_ALIAS_KEYS, context, errors)
        for key in ID_ALIAS_KEYS:
            if key in record:
                val = record[key]
                if isinstance(val, (str, int)) and not isinstance(val, bool) and str(val).strip():
                    if key != "id" and warnings is not None:
                        warnings.append(
                            f"{context}: using contract alias ID key '{key}' (canonical is 'id')."
                        )
                    return str(val).strip()
    return None


def _extract_score_map(
    item: Dict[str, Any], context: str, errors: List[str]
) -> Optional[Dict[str, Any]]:
    _check_alias_duplication(item, SCORE_MAP_ALIAS_KEYS, context, errors)
    for key in SCORE_MAP_ALIAS_KEYS:
        if key in item:
            return item[key] if isinstance(item[key], dict) else None
    return None


def _extract_composite_score(
    item: Dict[str, Any], context: str, errors: List[str]
) -> Any:
    _check_alias_duplication(item, COMPOSITE_ALIAS_KEYS, context, errors)
    for key in COMPOSITE_ALIAS_KEYS:
        if key in item:
            return item[key]
    return None


def _extract_candidates_with_meta(
    data: Any,
) -> Tuple[List[str], Dict[str, Dict[str, Any]], List[str], List[str]]:
    errors: List[str] = []
    warnings: List[str] = []
    items: Optional[List[Any]] = None

    if isinstance(data, list):
        items = data
    elif isinstance(data, dict):
        present = [k for k in CANDIDATE_LIST_KEYS if isinstance(data.get(k), list)]
        if len(present) > 1:
            errors.append(
                f"Candidates JSON has redundant container keys {present}; keep only one."
            )
        if present:
            items = data[present[0]]
        else:
            for parent_key in ("input", "data", "snapshot"):
                nested = data.get(parent_key)
                if isinstance(nested, dict):
                    nested_present = [
                        k for k in CANDIDATE_LIST_KEYS if isinstance(nested.get(k), list)
                    ]
                    if nested_present:
                        items = nested[nested_present[0]]
                        break
        if items is None:
            errors.append("Candidates JSON must be a list or an object containing 'candidates'.")
            return [], {}, errors, warnings
    else:
        errors.append("Candidates JSON must be a list or object.")
        return [], {}, errors, warnings

    ids: List[str] = []
    meta_map: Dict[str, Dict[str, Any]] = {}
    seen: set[str] = set()
    for idx, item in enumerate(items):
        cid = _extract_id(item, f"candidates[{idx}]", errors, warnings)
        if not cid:
            errors.append(f"Candidate at index {idx} is missing a valid ID.")
            continue
        if cid in seen:
            errors.append(
                f"Candidate input contains duplicate ID '{cid}'; assign unique record IDs before screening."
            )
            continue
        seen.add(cid)
        ids.append(cid)
        if isinstance(item, dict):
            meta_map[cid] = item
    return ids, meta_map, errors, warnings


def _extract_candidates(data: Any) -> Tuple[List[str], List[str], List[str]]:
    ids, _, errors, warnings = _extract_candidates_with_meta(data)
    return ids, errors, warnings


def _extract_screening_records(
    data: Any,
) -> Tuple[Dict[str, List[Dict[str, Any]]], Optional[List[Any]], List[str], List[str]]:
    """Extract {included, excluded, needs_fulltext} enforcing single-container hygiene."""
    errors: List[str] = []
    warnings: List[str] = []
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
                "Keep a single canonical screening container."
            )

        if "ranked_included" in data:
            if isinstance(data["ranked_included"], list):
                ranked_included = data["ranked_included"]
            else:
                errors.append("Field 'ranked_included' must be a list.")

        for rkey in ("ranking", "ranking_meta"):
            robj = data.get(rkey)
            if isinstance(robj, dict) and "ranked_included" in robj:
                if ranked_included is not None:
                    errors.append(
                        f"Schema redundancy violation: both top-level 'ranked_included' and "
                        f"'{rkey}.ranked_included' are present. Keep only one."
                    )
                elif isinstance(robj["ranked_included"], list):
                    ranked_included = robj["ranked_included"]

        if has_flat or has_decisions_alias:
            key_used = "screening_decisions" if has_flat else "decisions"
            if key_used != "screening_decisions":
                warnings.append(
                    "Using contract alias screening container 'decisions' (canonical is 'screening_decisions')."
                )
            flat_items = data.get(key_used)
            if not isinstance(flat_items, list):
                errors.append(f"Field '{key_used}' must be a list.")
                return buckets, ranked_included, errors, warnings
            _populate_buckets_from_flat(flat_items, buckets, errors, warnings)
            return buckets, ranked_included, errors, warnings

        if has_nested_screening:
            nested = data["screening"]
            if "records" in nested and isinstance(nested["records"], list):
                _populate_buckets_from_flat(nested["records"], buckets, errors, warnings)
            else:
                _populate_buckets_from_dict(nested, buckets, errors)
            return buckets, ranked_included, errors, warnings

        if has_bucket_keys:
            _populate_buckets_from_dict(data, buckets, errors)
            return buckets, ranked_included, errors, warnings

        errors.append(
            "Result JSON must contain 'screening_decisions' (or a single screening container)."
        )
        return buckets, ranked_included, errors, warnings

    if isinstance(data, list):
        _populate_buckets_from_flat(data, buckets, errors, warnings)
        return buckets, ranked_included, errors, warnings

    errors.append("Result JSON must be an object.")
    return buckets, ranked_included, errors, warnings


def _populate_buckets_from_flat(
    flat_items: List[Any],
    buckets: Dict[str, List[Dict[str, Any]]],
    errors: List[str],
    warnings: List[str],
) -> None:
    for idx, entry in enumerate(flat_items):
        if not isinstance(entry, dict):
            errors.append(f"screening_decisions[{idx}] must be an object.")
            continue
        _check_alias_duplication(entry, DECISION_ALIAS_KEYS, f"screening_decisions[{idx}]", errors)
        label = None
        for dkey in DECISION_ALIAS_KEYS:
            if dkey in entry:
                label = entry[dkey]
                if dkey != "decision":
                    warnings.append(
                        f"screening_decisions[{idx}]: using contract alias decision key '{dkey}'."
                    )
                break
        if not isinstance(label, str) or label.strip() not in VALID_DECISIONS:
            errors.append(
                f"screening_decisions[{idx}] must have decision in {sorted(VALID_DECISIONS)}, got {label!r}."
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
    entry: Dict[str, Any], cid: str, known_ids: set[str]
) -> Tuple[bool, str, Optional[str]]:
    code = _non_empty_text(entry.get("reason_code") or entry.get("exclusion_code"))
    rationale = _non_empty_text(entry.get("rationale") or entry.get("reason"))
    if not code:
        return False, "Missing criterion 'reason_code' (e.g., EXC-POP, EXC-DES, EXC-DUP).", None
    if code.lower() in GENERIC_REASON_STRINGS:
        return False, f"Reason code '{code}' is too generic; map to an explicit PICO/eligibility criterion.", None
    if not rationale or rationale.lower() in GENERIC_REASON_STRINGS:
        return False, "Missing substantive exclusion 'rationale' citing abstract/metadata evidence.", None
    dup_of: Optional[str] = None
    if code.upper() in DUPLICATE_REASON_CODES:
        dup_of = _non_empty_text(entry.get("duplicate_of"))
        if not dup_of:
            return False, f"Duplicate exclusion '{code}' requires non-empty 'duplicate_of'.", None
        if dup_of == cid:
            return False, f"Duplicate exclusion '{code}' cannot reference itself ('{cid}').", None
        if known_ids and dup_of not in known_ids:
            return (
                False,
                f"Duplicate exclusion '{code}' references unknown canonical ID '{dup_of}'.",
                None,
            )
    return True, "", dup_of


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
        errors.append("Weights configuration must provide a non-empty mapping of criterion -> weight.")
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
        for k in ID_ALIAS_KEYS:
            if k in item:
                return item[k]
        return None
    if field_path in item:
        return item[field_path]
    parts = field_path.split(".")
    if parts[0] == "scores":
        for skey in SCORE_MAP_ALIAS_KEYS:
            if isinstance(item.get(skey), dict):
                cur: Any = item[skey]
                for part in parts[1:]:
                    if isinstance(cur, dict) and part in cur:
                        cur = cur[part]
                    else:
                        cur = None
                        break
                if cur is not None:
                    return cur
    cur = item
    for part in parts:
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
    rows: Sequence[Tuple[Dict[str, Any], Dict[str, Any], str]],
    weights: Dict[str, float],
    tie_breakers: Sequence[Dict[str, str]],
    tol: float,
) -> List[str]:
    scored: List[Tuple[Dict[str, Any], float, str]] = []
    for item, sub_scores, rid in rows:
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


def _find_swapped_pairs(order_a: Sequence[str], order_b: Sequence[str]) -> List[Dict[str, Any]]:
    pos_a = {item_id: idx + 1 for idx, item_id in enumerate(order_a)}
    pos_b = {item_id: idx + 1 for idx, item_id in enumerate(order_b)}
    swapped: List[Dict[str, Any]] = []
    n = len(order_a)
    for i in range(n):
        for j in range(i + 1, n):
            a_id, b_id = order_a[i], order_a[j]
            if pos_b[a_id] > pos_b[b_id]:
                swapped.append(
                    {
                        "pair": [a_id, b_id],
                        "baseline_ranks": [pos_a[a_id], pos_a[b_id]],
                        "scenario_ranks": [pos_b[a_id], pos_b[b_id]],
                    }
                )
    return swapped


def _compute_sensitivity(
    rows: Sequence[Tuple[Dict[str, Any], Dict[str, Any], str]],
    weights: Dict[str, float],
    tie_breakers: Sequence[Dict[str, str]],
    tol: float,
    delta: float = 0.10,
    top_k: int = 3,
) -> Dict[str, Any]:
    baseline_order = [rid for _, _, rid in rows]
    eff_top_k = min(max(1, top_k), len(baseline_order)) if baseline_order else 0
    base_top_k_order = baseline_order[:eff_top_k]
    base_top_k_set = set(base_top_k_order)

    scenarios: List[Dict[str, Any]] = []
    rank_reversals: List[Dict[str, Any]] = []
    crit_impact: Dict[str, Tuple[int, float]] = {}

    def _record_scenario(
        name: str, driver_crit: str, ptype: str, order: List[str]
    ) -> None:
        tau = _kendall_tau(baseline_order, order)
        shift = _max_rank_shift(baseline_order, order)
        changed = order != baseline_order
        scenarios.append(
            {
                "name": name,
                "driver_criterion": driver_crit,
                "perturbation_type": ptype,
                "top1_id": order[0] if order else None,
                "order": order,
                "kendall_tau": tau,
                "max_rank_shift": shift,
                "rank_changed": changed,
            }
        )
        prev = crit_impact.get(driver_crit, (0, 1.0))
        crit_impact[driver_crit] = (max(prev[0], shift), min(prev[1], tau))
        if changed:
            swapped = _find_swapped_pairs(baseline_order, order)
            rank_reversals.append(
                {
                    "scenario": name,
                    "driver_criterion": driver_crit,
                    "perturbation_type": ptype,
                    "affects_top1": (order[0] if order else None) != (baseline_order[0] if baseline_order else None),
                    "affects_top_k_order": order[:eff_top_k] != base_top_k_order,
                    "affects_top_k_set": set(order[:eff_top_k]) != base_top_k_set,
                    "swapped_pairs": swapped,
                }
            )

    if len(weights) >= 2 and len(rows) >= 1:
        criteria = sorted(weights.keys())
        for crit in criteria:
            rem = 1.0 - weights[crit]
            if rem <= 1e-9:
                continue
            loco_w = {c: (0.0 if c == crit else weights[c] / rem) for c in criteria}
            order = _rank_items_with_weights(rows, loco_w, tie_breakers, tol)
            _record_scenario(f"loco_drop_{crit}", crit, "loco", order)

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
                _record_scenario(
                    f"perturb_{crit}_{sign_label}_{int(round(delta * 100))}pct",
                    crit,
                    f"perturb_{sign_label}",
                    order,
                )

    base_top1 = baseline_order[0] if baseline_order else None
    top1_stable = all(s["top1_id"] == base_top1 for s in scenarios)
    top_k_order_stable = all(s["order"][:eff_top_k] == base_top_k_order for s in scenarios)
    top_k_set_stable = all(set(s["order"][:eff_top_k]) == base_top_k_set for s in scenarios)
    rank_order_stable = all(not s["rank_changed"] for s in scenarios)
    kendall_tau_min = min((s["kendall_tau"] for s in scenarios), default=1.0)
    max_shift = max((s["max_rank_shift"] for s in scenarios), default=0)

    most_influential: Optional[str] = None
    if rank_reversals and crit_impact:
        most_influential = sorted(
            crit_impact.items(), key=lambda kv: (-kv[1][0], kv[1][1], kv[0])
        )[0][0]

    return {
        "method": f"loco_and_perturbation_pm_{delta:.2f}",
        "baseline_order": baseline_order,
        "top_k": eff_top_k,
        "scenario_count": len(scenarios),
        "top1_stable": top1_stable,
        "top_k_set_stable": top_k_set_stable,
        "top_k_order_stable": top_k_order_stable,
        "rank_order_stable": rank_order_stable,
        "kendall_tau_min": kendall_tau_min,
        "max_rank_shift": max_shift,
        "most_influential_criterion": most_influential,
        "rank_reversals": rank_reversals,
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
    top_k: int = 3,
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

    recomputed_rows: List[Tuple[Dict[str, Any], Dict[str, Any], float, str]] = []
    seen_ids: set[str] = set()

    for idx, item in enumerate(ranked_items):
        ctx = f"ranked_included[{idx}]"
        if not isinstance(item, dict):
            errors.append(f"{ctx} must be an object.")
            continue

        rid = _extract_id(item, ctx, errors, warnings)
        if not rid:
            errors.append(f"{ctx} is missing a valid ID.")
            rid = f"<index:{idx}>"
        elif rid in seen_ids:
            errors.append(f"Duplicate ID '{rid}' in ranked_included.")
        else:
            seen_ids.add(rid)

        sub_scores = _extract_score_map(item, f"ranked '{rid}'", errors)
        reported = _extract_composite_score(item, f"ranked '{rid}'", errors)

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

        if sub_scores is None:
            errors.append(f"Ranked item '{rid}' must contain numeric sub-scores object ('scores').")
            continue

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

        if not _is_native_number(reported):
            errors.append(f"Ranked item '{rid}' is missing native numeric 'composite_score'.")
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
            recomputed_rows.append((item, sub_scores, expected_score, rid))

    for i in range(len(recomputed_rows) - 1):
        item_a, _, score_a, id_a = recomputed_rows[i]
        item_b, _, score_b, id_b = recomputed_rows[i + 1]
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
        [(it, sc, rid) for it, sc, _, rid in recomputed_rows],
        weights,
        effective_tb,
        tol=tol,
        delta=delta,
        top_k=top_k,
    )

    bias_guard = _audit_bias_guard(weights, effective_tb, sensitivity, errors, warnings)

    if isinstance(reported_sensitivity, dict):
        for bool_key in ("top1_stable", "rank_order_stable", "top_k_set_stable", "top_k_order_stable"):
            if bool_key in reported_sensitivity and reported_sensitivity[bool_key] != sensitivity[bool_key]:
                errors.append(
                    f"Sensitivity mismatch on '{bool_key}': reported={reported_sensitivity[bool_key]}, "
                    f"recomputed={sensitivity[bool_key]}."
                )
        if (
            "max_rank_shift" in reported_sensitivity
            and reported_sensitivity["max_rank_shift"] != sensitivity["max_rank_shift"]
        ):
            errors.append(
                f"Sensitivity mismatch on 'max_rank_shift': reported={reported_sensitivity['max_rank_shift']}, "
                f"recomputed={sensitivity['max_rank_shift']}."
            )

    return {
        "ok": len(errors) == 0,
        "item_count": len(ranked_items),
        "weights_sum": round(weights_sum, 6),
        "tie_breakers_applied": effective_tb,
        "mismatches": mismatches,
        "order_violations": order_violations,
        "tie_break_violations": tie_break_violations,
        "sensitivity": sensitivity,
        "bias_guard": bias_guard,
        "errors": errors,
        "warnings": warnings,
    }


def _is_bias_prone_criterion(crit: str) -> bool:
    low = crit.lower()
    return any(kw in low for kw in BIAS_CRITERION_KEYWORDS)


def _audit_bias_guard(
    weights: Dict[str, float],
    effective_tb: Sequence[Dict[str, str]],
    sensitivity: Dict[str, Any],
    errors: List[str],
    warnings: List[str],
) -> Dict[str, Any]:
    """Enforce citation-bias & recency-bias guard so seminal and recent papers are balanced fairly."""
    bias_criteria = {c: w for c, w in weights.items() if _is_bias_prone_criterion(c)}
    non_bias_weights = [w for c, w in weights.items() if c not in bias_criteria]
    bias_weight_sum = round(sum(bias_criteria.values()), 6)
    max_non_bias = max(non_bias_weights) if non_bias_weights else 0.0

    guard_errors: List[str] = []
    guard_warnings: List[str] = []

    if bias_weight_sum > 0.35 + 1e-9:
        msg = (
            f"Citation/recency bias guard violated: combined recency/citation weight "
            f"{bias_weight_sum:.3f} exceeds 0.35 cap; seminal or recent papers risk unfair suppression."
        )
        guard_errors.append(msg)
        errors.append(msg)
    elif bias_weight_sum > 0.20 + 1e-9:
        msg = (
            f"Citation/recency weight sum {bias_weight_sum:.3f} exceeds recommended 0.20 cap; "
            "verify seminal foundational works and recent empirical studies are balanced fairly."
        )
        guard_warnings.append(msg)
        warnings.append(msg)

    if non_bias_weights:
        for crit, w in sorted(bias_criteria.items()):
            if w >= max_non_bias - 1e-9 and w > 0.0:
                msg = (
                    f"Citation/recency bias guard violated: '{crit}' ({w:.3f}) equals or dominates "
                    f"primary relevance/rigor weight ({max_non_bias:.3f})."
                )
                guard_errors.append(msg)
                errors.append(msg)

    if effective_tb:
        first_field = effective_tb[0].get("field", "").lower()
        first_leaf = first_field.split(".")[-1]
        if first_leaf in BIAS_TIE_BREAKER_FIELDS or _is_bias_prone_criterion(first_leaf):
            msg = (
                f"Tie-breaker #1 uses '{effective_tb[0].get('field')}', which can introduce "
                "recency/citation bias; place primary relevance and methodological_rigor ahead of year/citations."
            )
            guard_warnings.append(msg)
            warnings.append(msg)

    bias_driven_reversals: List[str] = []
    for rev in sensitivity.get("rank_reversals", []):
        drv = str(rev.get("driver_criterion", ""))
        if _is_bias_prone_criterion(drv) and rev.get("affects_top_k_order"):
            bias_driven_reversals.append(str(rev.get("scenario", drv)))

    if bias_driven_reversals:
        msg = (
            f"Recency/citation criterion drives top-k rank reversal in scenario(s) "
            f"{bias_driven_reversals}; document seminal-vs-recent trade-off in uncertainties[]."
        )
        guard_warnings.append(msg)
        warnings.append(msg)

    return {
        "ok": len(guard_errors) == 0,
        "recency_citation_weight_sum": bias_weight_sum,
        "flagged_criteria": sorted(bias_criteria.keys()),
        "recency_citation_driven_reversals": bias_driven_reversals,
        "errors": guard_errors,
        "warnings": guard_warnings,
    }


def _file_sha256(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as fh:
        for chunk in iter(lambda: fh.read(65536), b""):
            h.update(chunk)
    return h.hexdigest()


def _resolve_source_path(p_val: str, base_path: Optional[Path]) -> Optional[Path]:
    candidate = Path(p_val)
    if candidate.is_absolute():
        return candidate if candidate.exists() and candidate.is_file() else None
    if base_path is not None:
        rel_target = (base_path / p_val).resolve()
        if rel_target.exists() and rel_target.is_file():
            return rel_target
    return None


def _validate_sources(
    sources: Any,
    status: Any,
    base_dir: Optional[str],
    errors: List[str],
    warnings: List[str],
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
        if isinstance(src, str):
            p_val = src.strip()
            if not p_val:
                errors.append(f"sources[{idx}] string entry cannot be empty.")
                continue
            if p_val in seen_paths:
                warnings.append(f"sources[{idx}] duplicate source '{p_val}'.")
            seen_paths.add(p_val)
            if "\\" in p_val or WIN_DRIVE_RE.match(p_val):
                warnings.append(f"sources[{idx}] '{p_val}' uses Windows path syntax; prefer POSIX '/'.")
            continue

        if not isinstance(src, dict):
            errors.append(
                f"sources[{idx}] must be a non-empty string or object, got {type(src).__name__}."
            )
            continue

        p_val = None
        for skey in SOURCE_PATH_KEYS:
            val = _non_empty_text(src.get(skey))
            if val:
                p_val = val
                break
        if not p_val:
            errors.append(
                f"sources[{idx}] object must include a non-empty path/source string ({list(SOURCE_PATH_KEYS)})."
            )
            continue

        if p_val in seen_paths:
            warnings.append(f"sources[{idx}] duplicate source '{p_val}'.")
        seen_paths.add(p_val)

        if "\\" in p_val or WIN_DRIVE_RE.match(p_val):
            warnings.append(f"sources[{idx}] '{p_val}' uses Windows path syntax; prefer POSIX '/'.")

        if "sha256" in src and src["sha256"] is not None:
            sha = src["sha256"]
            if not isinstance(sha, str) or not SHA256_RE.match(sha):
                errors.append(
                    f"sources[{idx}].sha256 must be a 64-character lowercase hex SHA-256 digest, got {sha!r}."
                )
            else:
                target = _resolve_source_path(p_val, base_path)
                if target is not None:
                    actual_sha = _file_sha256(target)
                    if actual_sha != sha:
                        errors.append(
                            f"sources[{idx}].sha256 mismatch for '{p_val}': declared={sha}, actual={actual_sha}."
                        )
                elif base_path is not None and not Path(p_val).is_absolute():
                    errors.append(
                        f"sources[{idx}].path '{p_val}' not found under --base-dir '{base_dir}' for sha256 verification."
                    )
        else:
            warnings.append(
                f"sources[{idx}] ('{p_val}') omits optional 'sha256' digest (accepted for contract compatibility)."
            )


def _validate_uncertainties(
    uncertainties: Any,
    status: Any,
    errors: List[str],
    warnings: List[str],
) -> Tuple[List[str], set[str], List[str]]:
    blocking: List[str] = []
    covered_ids: set[str] = set()
    all_texts: List[str] = []

    if not isinstance(uncertainties, list):
        errors.append("Field 'uncertainties' must be a list.")
        return blocking, covered_ids, all_texts
    if status == "partial" and len(uncertainties) == 0:
        errors.append("Field 'uncertainties' must be non-empty when status is 'partial'.")
        return blocking, covered_ids, all_texts

    seen_uid: set[str] = set()
    for idx, item in enumerate(uncertainties):
        if isinstance(item, str):
            text = item.strip()
            if not text:
                errors.append(f"uncertainties[{idx}] string entry cannot be empty.")
                continue
            all_texts.append(text)
            if any(kw in text.lower() for kw in BLOCKING_KEYWORDS):
                blocking.append(f"uncertainties[{idx}] blocking text")
            continue

        if not isinstance(item, dict):
            errors.append(
                f"uncertainties[{idx}] must be a non-empty string or object, got {type(item).__name__}."
            )
            continue

        uid = _non_empty_text(item.get("id"))
        if uid:
            if uid in seen_uid:
                errors.append(f"Duplicate uncertainty id '{uid}'.")
            else:
                seen_uid.add(uid)

        cat = _non_empty_text(item.get("category"))
        sev = item.get("severity")
        if sev is not None and (not isinstance(sev, str) or sev not in VALID_SEVERITIES):
            errors.append(
                f"uncertainties[{idx}].severity must be one of {sorted(VALID_SEVERITIES)}, got {sev!r}."
            )

        for id_key in UNCERTAINTY_IDS_KEYS:
            aff = item.get(id_key)
            if isinstance(aff, list):
                for x in aff:
                    if isinstance(x, (str, int)) and not isinstance(x, bool) and str(x).strip():
                        covered_ids.add(str(x).strip())

        desc = None
        for tkey in UNCERTAINTY_TEXT_KEYS:
            val = _non_empty_text(item.get(tkey))
            if val:
                desc = val
                break
        if not desc:
            errors.append(
                f"uncertainties[{idx}] object must include a non-empty description ({list(UNCERTAINTY_TEXT_KEYS)})."
            )
        else:
            all_texts.append(desc)

        if sev == "blocking" or item.get("blocking") is True:
            blocking.append(f"uncertainties[{idx}] ({uid or idx}) severity=blocking")
        elif cat and cat.lower() in BLOCKING_CATEGORIES:
            blocking.append(f"uncertainties[{idx}] ({uid or idx}) category={cat}")
        elif desc and any(kw in desc.lower() for kw in BLOCKING_KEYWORDS):
            blocking.append(f"uncertainties[{idx}] ({uid or idx}) blocking description")

    return blocking, covered_ids, all_texts


def _audit_screening_buckets(
    result: Dict[str, Any],
    buckets: Dict[str, List[Dict[str, Any]]],
    candidate_ids: Optional[List[str]],
    errors: List[str],
    warnings: List[str],
) -> Tuple[Dict[str, List[str]], Dict[str, int], List[str], List[str]]:
    """Verify 100% conservation, PICO reason codes, dedup pointers/clusters, and traceability."""
    bucket_ids: Dict[str, List[str]] = {k: [] for k in VALID_DECISIONS}
    seen_global: Dict[str, str] = {}
    dup_pointers: Dict[str, str] = {}
    evidence_quoted_count = 0
    criterion_mapped_count = 0

    # Collect all screened IDs first so duplicate_of can check against known IDs even without --candidates
    screened_id_pool: set[str] = set()
    for bucket_name in ("included", "excluded", "needs_fulltext"):
        for entry in buckets[bucket_name]:
            cid = _extract_id(entry, bucket_name, [], None)
            if cid:
                screened_id_pool.add(cid)

    candidate_set: set[str] = set(candidate_ids) if candidate_ids is not None else set()
    known_ids = candidate_set if candidate_set else screened_id_pool

    for bucket_name in ("included", "excluded", "needs_fulltext"):
        seen_local: set[str] = set()
        for idx, entry in enumerate(buckets[bucket_name]):
            ctx = f"{bucket_name}[{idx}]"
            cid = _extract_id(entry, ctx, errors, warnings)
            if not cid:
                errors.append(f"{ctx} is missing a valid ID.")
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

            has_quote = bool(_non_empty_text(entry.get("evidence_quote") or entry.get("evidence")))
            if has_quote:
                evidence_quoted_count += 1

            if bucket_name == "excluded":
                ok_reason, msg, dup_of = _validate_excluded_entry(entry, cid, known_ids)
                if not ok_reason:
                    errors.append(f"Excluded candidate '{cid}': {msg}")
                else:
                    criterion_mapped_count += 1
                    if dup_of:
                        dup_pointers[cid] = dup_of
                if not has_quote:
                    warnings.append(
                        f"Excluded candidate '{cid}' has no verbatim 'evidence_quote' (recommended for PICO traceability)."
                    )
            elif bucket_name == "needs_fulltext":
                reason_code = _non_empty_text(entry.get("reason_code"))
                missing_info = _non_empty_text(entry.get("missing_info") or entry.get("rationale"))
                if not reason_code:
                    errors.append(
                        f"needs_fulltext candidate '{cid}' is missing criterion 'reason_code' (e.g., NFT-NO-ABS, NFT-CONFLICT)."
                    )
                else:
                    criterion_mapped_count += 1
                if not missing_info:
                    errors.append(
                        f"needs_fulltext candidate '{cid}' is missing 'missing_info' or 'rationale'."
                    )
                if reason_code and reason_code.upper() not in NO_ABSTRACT_CODES and not has_quote:
                    warnings.append(
                        f"needs_fulltext candidate '{cid}' ({reason_code}) has no 'evidence_quote' explaining the ambiguity/conflict."
                    )
            elif bucket_name == "included":
                if _non_empty_text(entry.get("matched_criteria")):
                    criterion_mapped_count += 1
                if not _non_empty_text(entry.get("rationale") or entry.get("evidence_quote")):
                    warnings.append(f"Included candidate '{cid}' has no rationale/evidence_quote.")

    # Verify duplicate_of has no chains/cycles
    for dup_id, target_id in dup_pointers.items():
        if target_id in dup_pointers:
            errors.append(
                f"Duplicate pointer chain/cycle: '{dup_id}' points to '{target_id}', "
                "which is itself excluded as a duplicate; point directly to the canonical record."
            )

    # Verify dedup_clusters consistency if provided
    if isinstance(result.get("dedup_clusters"), list):
        for cidx, cluster in enumerate(result["dedup_clusters"]):
            if not isinstance(cluster, dict):
                errors.append(f"dedup_clusters[{cidx}] must be an object.")
                continue
            canon = _non_empty_text(cluster.get("canonical_id"))
            superseded = cluster.get("superseded_ids")
            if not canon or (known_ids and canon not in known_ids):
                errors.append(f"dedup_clusters[{cidx}] has invalid or unknown canonical_id '{canon}'.")
            elif canon in dup_pointers:
                errors.append(
                    f"dedup_clusters[{cidx}] canonical_id '{canon}' is itself marked as a duplicate."
                )
            if not isinstance(superseded, list) or not superseded:
                errors.append(f"dedup_clusters[{cidx}] must provide a non-empty 'superseded_ids' list.")
            else:
                for sid in superseded:
                    if sid not in dup_pointers:
                        errors.append(
                            f"dedup_clusters[{cidx}] superseded_id '{sid}' is not excluded with EXC-DUP/EXC-PREPRINT-SUPERSEDED."
                        )

    assigned_set = set(seen_global.keys())
    dropped_ids: List[str] = []
    fabricated_ids: List[str] = []

    if candidate_ids is not None:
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
    else:
        # Check optional embedded total_candidates / candidate_ids if present in result.json
        for id_list_key in ("candidate_ids", "expected_candidate_ids", "input_candidate_ids"):
            raw_ids = result.get(id_list_key)
            if isinstance(raw_ids, list) and raw_ids:
                emb_set = {str(x).strip() for x in raw_ids if str(x).strip()}
                dropped_ids = sorted(emb_set - assigned_set)
                fabricated_ids = sorted(assigned_set - emb_set)
                if dropped_ids:
                    errors.append(
                        f"Candidate conservation violated against '{id_list_key}': {len(dropped_ids)} dropped: {dropped_ids}"
                    )
                if fabricated_ids:
                    errors.append(
                        f"Candidate conservation violated against '{id_list_key}': {len(fabricated_ids)} fabricated: {fabricated_ids}"
                    )
                break
        for count_key in ("total_candidates", "input_candidate_count"):
            raw_total = result.get(count_key)
            if isinstance(raw_total, int) and not isinstance(raw_total, bool):
                total_assigned = len(assigned_set)
                if total_assigned != raw_total:
                    errors.append(
                        f"Count conservation mismatch: screened unique IDs ({total_assigned}) != {count_key} ({raw_total})."
                    )
                break

    traceability = {
        "criterion_mapped": criterion_mapped_count,
        "evidence_quoted": evidence_quoted_count,
        "duplicate_links": len(dup_pointers),
    }
    return bucket_ids, traceability, dropped_ids, fabricated_ids


def _normalize_ws(text: str) -> str:
    return re.sub(r"\s+", " ", text).strip().lower()


def _compute_prisma_summary(
    buckets: Dict[str, List[Dict[str, Any]]],
    bucket_ids: Dict[str, List[str]],
    candidate_ids: Optional[List[str]],
    result: Dict[str, Any],
    errors: List[str],
) -> Dict[str, Any]:
    """Compute PRISMA-style screening conservation ledger and cross-check reported prisma_summary."""
    exc_counts: Dict[str, int] = {}
    dup_count = 0
    for entry in buckets["excluded"]:
        code = _non_empty_text(entry.get("reason_code") or entry.get("exclusion_code")) or "UNSPECIFIED"
        code_u = code.upper()
        exc_counts[code_u] = exc_counts.get(code_u, 0) + 1
        if code_u in DUPLICATE_REASON_CODES:
            dup_count += 1

    nft_counts: Dict[str, int] = {}
    for entry in buckets["needs_fulltext"]:
        code = _non_empty_text(entry.get("reason_code")) or "UNSPECIFIED"
        code_u = code.upper()
        nft_counts[code_u] = nft_counts.get(code_u, 0) + 1

    n_inc = len(bucket_ids["included"])
    n_exc = len(bucket_ids["excluded"])
    n_nft = len(bucket_ids["needs_fulltext"])
    total_screened = n_inc + n_exc + n_nft
    total_eff = len(candidate_ids) if candidate_ids is not None else total_screened

    prisma = {
        "total_candidates": total_eff,
        "duplicates_removed": dup_count,
        "unique_after_dedup": max(0, total_eff - dup_count),
        "included": n_inc,
        "excluded": n_exc,
        "needs_fulltext": n_nft,
        "conservation_ok": (total_screened == total_eff),
        "triage_rate": round(n_nft / total_eff, 4) if total_eff > 0 else 0.0,
        "exclusion_by_code": dict(sorted(exc_counts.items())),
        "triage_by_code": dict(sorted(nft_counts.items())),
    }

    reported = result.get("prisma_summary")
    if reported is not None:
        if not isinstance(reported, dict):
            errors.append("Field 'prisma_summary' must be an object.")
        else:
            for key in (
                "total_candidates",
                "duplicates_removed",
                "unique_after_dedup",
                "included",
                "excluded",
                "needs_fulltext",
            ):
                if key in reported and reported[key] != prisma[key]:
                    errors.append(
                        f"PRISMA conservation mismatch on 'prisma_summary.{key}': "
                        f"reported={reported[key]}, computed={prisma[key]}."
                    )

    return prisma


def _audit_triage_priority(
    result: Dict[str, Any],
    needs_ft_set: set[str],
    errors: List[str],
    warnings: List[str],
) -> None:
    triage = result.get("triage_priority")
    if triage is None:
        return
    if not isinstance(triage, list):
        errors.append("Field 'triage_priority' must be a list.")
        return
    seen_t: set[str] = set()
    for idx, entry in enumerate(triage):
        tid = _extract_id(entry, f"triage_priority[{idx}]", errors, warnings)
        if not tid:
            errors.append(f"triage_priority[{idx}] is missing a valid ID.")
            continue
        if tid in seen_t:
            errors.append(f"Duplicate ID '{tid}' in triage_priority.")
            continue
        seen_t.add(tid)
        if tid not in needs_ft_set:
            errors.append(
                f"Triage isolation error: ID '{tid}' in triage_priority is not in needs_fulltext."
            )
        if isinstance(entry, dict) and not _non_empty_text(
            entry.get("action_needed") or entry.get("missing_info") or entry.get("rationale")
        ):
            warnings.append(
                f"triage_priority[{idx}] ('{tid}') omits 'action_needed' explaining how to resolve triage."
            )


def _audit_grounding_and_metadata(
    buckets: Dict[str, List[Dict[str, Any]]],
    ranked_included: Optional[List[Any]],
    candidate_meta: Dict[str, Dict[str, Any]],
    errors: List[str],
    warnings: List[str],
) -> Optional[Dict[str, Any]]:
    """Verify zero fabricated years/quotes and verbatim evidence grounding against --candidates."""
    if not candidate_meta:
        return None

    checked_quotes = 0
    grounded_quotes = 0
    ungrounded_ids: List[str] = []

    for bucket_name in ("included", "excluded", "needs_fulltext"):
        for entry in buckets[bucket_name]:
            cid = _extract_id(entry, bucket_name, [], None)
            if not cid or cid not in candidate_meta:
                continue
            cand = candidate_meta[cid]
            cand_abs = _non_empty_text(cand.get("abstract")) or ""
            cand_title = _non_empty_text(cand.get("title")) or ""
            quote = _non_empty_text(entry.get("evidence_quote") or entry.get("evidence"))
            rcode = (_non_empty_text(entry.get("reason_code")) or "").upper()

            if not cand_abs and rcode in NO_ABSTRACT_CODES and quote:
                norm_q = _normalize_ws(quote)
                norm_t = _normalize_ws(cand_title)
                if not norm_t or norm_q not in norm_t:
                    errors.append(
                        f"Fabricated quote violation for '{cid}': candidate abstract is missing "
                        f"({rcode}), yet non-title evidence_quote was supplied."
                    )
                    continue

            if quote and (cand_abs or cand_title):
                checked_quotes += 1
                norm_q = _normalize_ws(quote)
                haystack = _normalize_ws(f"{cand_title} {cand_abs}")
                if norm_q in haystack:
                    grounded_quotes += 1
                else:
                    ungrounded_ids.append(cid)
                    warnings.append(
                        f"Evidence quote for '{cid}' is not an exact substring of candidate title/abstract; "
                        "verify verbatim grounding."
                    )

    if isinstance(ranked_included, list):
        for item in ranked_included:
            if not isinstance(item, dict) or "year" not in item:
                continue
            rid = _extract_id(item, "ranked_included", [], None)
            if not rid or rid not in candidate_meta:
                continue
            cand_year = candidate_meta[rid].get("year")
            rep_year = item.get("year")
            if cand_year is None and _is_native_number(rep_year):
                errors.append(
                    f"Fabricated metadata violation for '{rid}': candidate has no publication year, "
                    f"yet ranked_included reports year={rep_year}."
                )
            elif _is_native_number(cand_year) and _is_native_number(rep_year):
                if int(cand_year) != int(rep_year):
                    errors.append(
                        f"Metadata mismatch for '{rid}': reported year={rep_year} != candidate year={cand_year}."
                    )

    return {
        "checked_quotes": checked_quotes,
        "grounded_quotes": grounded_quotes,
        "ungrounded_ids": ungrounded_ids,
    }


def _sync_computed_fields(
    result: Dict[str, Any],
    candidate_ids: Optional[List[str]],
    tol: float,
    delta: float,
    top_k: int,
) -> bool:
    """Deterministically recompute composite_score, tie-broken rank order, sensitivity, and prisma_summary.

    Strictly preserves all native output_contract keys, screening decisions, and sub-scores.
    Never fabricates or zero-fills missing sub-scores or metadata.
    """
    changed = False
    buckets, ranked_included, screen_errors, _ = _extract_screening_records(result)
    if not screen_errors:
        tmp_err: List[str] = []
        tmp_warn: List[str] = []
        bucket_ids, _, _, _ = _audit_screening_buckets(result, buckets, candidate_ids, tmp_err, tmp_warn)
        prisma = _compute_prisma_summary(buckets, bucket_ids, candidate_ids, {}, [])
        result["prisma_summary"] = prisma
        changed = True

    rmeta = result.get("ranking_meta")
    if rmeta is None:
        rmeta = result.get("ranking")

    if isinstance(rmeta, dict) and "weights" in rmeta and isinstance(ranked_included, list):
        weights, scale, tie_breakers, w_errors = _parse_weights_config(rmeta)
        if weights and not w_errors and abs(sum(weights.values()) - 1.0) <= max(tol, 1e-4):
            effective_tb = list(tie_breakers)
            if not effective_tb:
                primary_crit = sorted(weights.items(), key=lambda kv: (-kv[1], kv[0]))[0][0]
                effective_tb = [
                    {"field": f"scores.{primary_crit}", "order": "desc"},
                    {"field": "year", "order": "desc"},
                    {"field": "id", "order": "asc"},
                ]

            valid_rows: List[Tuple[Dict[str, Any], Dict[str, Any], float, str]] = []
            all_scorable = True
            for item in ranked_included:
                if not isinstance(item, dict):
                    all_scorable = False
                    break
                rid = _extract_id(item, "sync", [], None)
                sub_scores = _extract_score_map(item, "sync", [])
                if not rid or sub_scores is None:
                    all_scorable = False
                    break
                comp = 0.0
                for crit, w in weights.items():
                    if crit not in sub_scores or not _is_native_number(sub_scores[crit]):
                        all_scorable = False
                        break
                    fsval = float(sub_scores[crit])
                    if _check_silent_zero_fill(item, rid, crit, fsval):
                        all_scorable = False
                        break
                    if scale is not None and (fsval < scale[0] - 1e-9 or fsval > scale[1] + 1e-9):
                        all_scorable = False
                        break
                    comp += w * fsval
                if not all_scorable:
                    break
                valid_rows.append((item, sub_scores, comp, rid))

            if all_scorable and valid_rows:
                ordered_ids = _rank_items_with_weights(
                    [(it, sc, rid) for it, sc, _, rid in valid_rows],
                    weights,
                    effective_tb,
                    tol,
                )
                row_by_id = {rid: (it, sc, comp) for it, sc, comp, rid in valid_rows}
                new_ranked: List[Dict[str, Any]] = []
                ordered_rows_for_sens: List[Tuple[Dict[str, Any], Dict[str, Any], str]] = []
                for rank_idx, rid in enumerate(ordered_ids, start=1):
                    it, sc, comp = row_by_id[rid]
                    it["rank"] = rank_idx
                    comp_key = next((k for k in COMPOSITE_ALIAS_KEYS if k in it), "composite_score")
                    it[comp_key] = round(comp, 6)
                    new_ranked.append(it)
                    ordered_rows_for_sens.append((it, sc, rid))

                if "ranked_included" in result and isinstance(result["ranked_included"], list):
                    result["ranked_included"] = new_ranked
                elif isinstance(rmeta.get("ranked_included"), list):
                    rmeta["ranked_included"] = new_ranked

                sens = _compute_sensitivity(
                    ordered_rows_for_sens,
                    weights,
                    effective_tb,
                    tol=tol,
                    delta=delta,
                    top_k=top_k,
                )
                rmeta["sensitivity"] = {
                    "method": sens["method"],
                    "top_k": sens["top_k"],
                    "scenario_count": sens["scenario_count"],
                    "top1_stable": sens["top1_stable"],
                    "top_k_set_stable": sens["top_k_set_stable"],
                    "top_k_order_stable": sens["top_k_order_stable"],
                    "rank_order_stable": sens["rank_order_stable"],
                    "kendall_tau_min": sens["kendall_tau_min"],
                    "max_rank_shift": sens["max_rank_shift"],
                    "most_influential_criterion": sens["most_influential_criterion"],
                    "rank_reversals": [
                        {
                            "scenario": r["scenario"],
                            "driver_criterion": r["driver_criterion"],
                            "swapped_pairs": r["swapped_pairs"],
                        }
                        for r in sens["rank_reversals"]
                    ],
                }
                changed = True

    return changed


def cmd_verify_result(args: argparse.Namespace) -> Dict[str, Any]:
    errors: List[str] = []
    warnings: List[str] = []
    tol = float(args.tolerance)
    delta = float(args.perturbation)
    top_k = int(args.top_k)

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

    candidate_ids: Optional[List[str]] = None
    candidate_meta: Dict[str, Dict[str, Any]] = {}
    if args.candidates:
        try:
            cand_raw = _load_json(args.candidates)
            candidate_ids, candidate_meta, cand_errors, cand_warnings = _extract_candidates_with_meta(
                cand_raw
            )
            errors.extend(cand_errors)
            warnings.extend(cand_warnings)
        except (FileNotFoundError, json.JSONDecodeError, OSError) as exc:
            errors.append(f"Failed to load candidates JSON '{args.candidates}': {exc}")

    synced_computed = False
    if getattr(args, "sync_computed", False):
        synced_computed = _sync_computed_fields(result, candidate_ids, tol=tol, delta=delta, top_k=top_k)
        if synced_computed:
            Path(args.result).write_text(
                json.dumps(result, ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
            )

    # 1. case_id & status
    case_id = result.get("case_id")
    if not isinstance(case_id, str) or not case_id.strip():
        errors.append("Missing or empty string field 'case_id'.")

    status = result.get("status")
    if not isinstance(status, str) or status not in VALID_STATUSES:
        errors.append(f"Field 'status' must be one of {sorted(VALID_STATUSES)}, got {status!r}.")

    # 2. Single-container schema hygiene
    if "ranking" in result and "ranking_meta" in result:
        errors.append(
            "Schema redundancy violation: both 'ranking' and 'ranking_meta' present; keep only one."
        )

    buckets, ranked_included, screen_errors, screen_warnings = _extract_screening_records(result)
    errors.extend(screen_errors)
    warnings.extend(screen_warnings)

    # 3. Full screening conservation, PICO reason codes, dedup pointers/clusters, PRISMA ledger
    bucket_ids, traceability, dropped_ids, fabricated_ids = _audit_screening_buckets(
        result, buckets, candidate_ids, errors, warnings
    )
    prisma_summary = _compute_prisma_summary(buckets, bucket_ids, candidate_ids, result, errors)

    # 4. Contract-friendly sources[] & uncertainties[] validation
    _validate_sources(result.get("sources"), status, args.base_dir, errors, warnings)
    blocking_conditions, covered_ids, unc_texts = _validate_uncertainties(
        result.get("uncertainties"), status, errors, warnings
    )

    # 5. Blocking detection & honest partial enforcement
    needs_ft_ids = bucket_ids["needs_fulltext"]
    joined_unc_text = "\n".join(unc_texts)
    if needs_ft_ids:
        blocking_conditions.append(f"needs_fulltext ({len(needs_ft_ids)} item(s): {needs_ft_ids})")
        uncovered = [
            cid for cid in needs_ft_ids if cid not in covered_ids and cid not in joined_unc_text
        ]
        if uncovered:
            errors.append(
                f"Uncertainties coverage gap: needs_fulltext ID(s) {uncovered} not mentioned "
                "in any uncertainties[] entry."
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

    # 6. Strict bucket isolation between screening, ranked_included, and triage_priority
    included_set = set(bucket_ids["included"])
    excluded_set = set(bucket_ids["excluded"])
    needs_ft_set = set(needs_ft_ids)

    _audit_triage_priority(result, needs_ft_set, errors, warnings)

    if isinstance(ranked_included, list) and (included_set or excluded_set or needs_ft_set):
        ranked_seen: set[str] = set()
        for idx, item in enumerate(ranked_included):
            rid = _extract_id(item, f"ranked_included[{idx}]", errors, warnings)
            if not rid:
                continue
            if rid in ranked_seen:
                errors.append(f"Duplicate ID '{rid}' in ranked_included.")
                continue
            ranked_seen.add(rid)
            if rid in excluded_set:
                errors.append(f"Embedded isolation error: excluded ID '{rid}' appears in ranked_included.")
            elif rid in needs_ft_set:
                errors.append(
                    f"Embedded isolation error: needs_fulltext ID '{rid}' appears in ranked_included."
                )
            elif rid not in included_set:
                errors.append(
                    f"Embedded isolation error: ranked ID '{rid}' is not in included set."
                )
        missing_ranked = sorted(included_set - ranked_seen)
        if missing_ranked:
            errors.append(f"Included ID(s) missing from ranked_included: {missing_ranked}")

    # 6b. Zero-fabrication metadata & verbatim quote grounding against --candidates
    grounding = _audit_grounding_and_metadata(
        buckets, ranked_included, candidate_meta, errors, warnings
    )

    # 7. Embedded ranking, citation/recency bias guard & LOCO/perturbation sensitivity verification
    rmeta = result.get("ranking_meta")
    if rmeta is None:
        rmeta = result.get("ranking")
    embedded_sensitivity: Optional[Dict[str, Any]] = None
    bias_guard: Optional[Dict[str, Any]] = None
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
                delta=delta,
                top_k=top_k,
            )
            errors.extend(rank_report["errors"])
            warnings.extend(rank_report["warnings"])
            embedded_sensitivity = rank_report["sensitivity"]
            bias_guard = rank_report["bias_guard"]

    counts = {
        "total_candidates": len(candidate_ids) if candidate_ids is not None else None,
        "total_screened": len(included_set) + len(excluded_set) + len(needs_ft_set),
        "included": len(bucket_ids["included"]),
        "excluded": len(bucket_ids["excluded"]),
        "needs_fulltext": len(bucket_ids["needs_fulltext"]),
        "ranked_included": len(ranked_included) if isinstance(ranked_included, list) else None,
    }

    return {
        "ok": len(errors) == 0,
        "subcommand": "verify-result",
        "case_id": case_id,
        "status": status,
        "synced_computed": synced_computed,
        "counts": counts,
        "prisma_summary": prisma_summary,
        "traceability": traceability,
        "grounding": grounding,
        "dropped_ids": dropped_ids,
        "fabricated_ids": fabricated_ids,
        "blocking_conditions": blocking_conditions,
        "bias_guard": bias_guard,
        "sensitivity": embedded_sensitivity,
        "errors": errors,
        "warnings": warnings,
    }


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="screening_rank_audit.py",
        description="Single-pass non-blocking audit CLI for literature screening & intelligent ranking (R5).",
    )
    sub = parser.add_subparsers(dest="subcommand", required=True)

    p_res = sub.add_parser(
        "verify-result",
        help="Single-pass audit of result.json: PRISMA conservation, isolation, PICO codes, bias guard, composite scores, ranks, LOCO sensitivity, and native contract hygiene.",
    )
    p_res.add_argument("--result", required=True, help="Path to result.json.")
    p_res.add_argument(
        "--candidates",
        required=False,
        default=None,
        help="Optional path to candidate snapshot JSON or /input/case.json for exact 100% conservation & metadata/quote grounding.",
    )
    p_res.add_argument(
        "--base-dir",
        required=False,
        default=None,
        help="Optional base directory to verify declared SHA-256 digests of relative sources[].path on disk.",
    )
    p_res.add_argument(
        "--tolerance",
        type=float,
        default=1e-4,
        help="Numeric tolerance for weight sum and composite score recomputation (default: 1e-4).",
    )
    p_res.add_argument(
        "--perturbation",
        type=float,
        default=0.10,
        help="Weight perturbation delta for sensitivity analysis (default: 0.10).",
    )
    p_res.add_argument(
        "--top-k",
        type=int,
        default=3,
        help="Top-k cutoff for rank-reversal diagnosis (default: 3).",
    )
    p_res.add_argument(
        "--sync-computed",
        action="store_true",
        help="Deterministically sync exact composite_score, tie-broken rank order, ranking_meta.sensitivity, and prisma_summary in-place before auditing.",
    )
    p_res.add_argument(
        "--strict",
        action="store_true",
        help="Exit 1 if any error is detected (default exits 0 non-blocking with structured errors/warnings).",
    )
    p_res.set_defaults(func=cmd_verify_result)

    return parser


def main(argv: Optional[Sequence[str]] = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)
    report = args.func(args)
    print(json.dumps(report, ensure_ascii=False, indent=2))
    if getattr(args, "strict", False) and not report.get("ok"):
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
