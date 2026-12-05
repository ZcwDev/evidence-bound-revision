#!/usr/bin/env python3
"""Deterministic audit CLI for Literature Screening & Intelligent Ranking.

Pure Python 3 standard-library verification tool supporting three subcommands:
  1. verify-screening: 100% candidate conservation, criterion-mapped exclusion
     reasons, and strict isolation of excluded / needs_fulltext records from
     ranked_included.
  2. verify-ranking: weight validation, deterministic weighted composite score
     recomputation, monotonic descending rank order, and tie-breaking checks.
  3. verify-result: Harbor result.json contract validation and honest `partial`
     enforcement whenever missing abstracts/full-text or unresolved conflicts
     block final inclusion decisions.
"""

from __future__ import annotations

import argparse
import json
import math
import sys
from pathlib import Path
from typing import Any, Dict, Iterable, List, Optional, Sequence, Tuple

VALID_STATUSES = {"completed", "partial", "failed", "blocked"}
VALID_DECISIONS = {"included", "excluded", "needs_fulltext"}
DECISION_ALIASES = {
    "include": "included",
    "included": "included",
    "keep": "included",
    "retain": "included",
    "exclude": "excluded",
    "excluded": "excluded",
    "reject": "excluded",
    "needs_fulltext": "needs_fulltext",
    "needs_full_text": "needs_fulltext",
    "fulltext_needed": "needs_fulltext",
    "borderline": "needs_fulltext",
    "uncertain": "needs_fulltext",
    "pending_fulltext": "needs_fulltext",
    "maybe": "needs_fulltext",
}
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
BLOCKING_UNCERTAINTY_KEYWORDS = (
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
    "摘要缺失",
    "缺少摘要",
    "无摘要",
    "全文缺失",
    "缺少全文",
    "需全文",
    "待全文",
    "未解决冲突",
)


def _load_json(path: str) -> Any:
    p = Path(path)
    if not p.exists():
        raise FileNotFoundError(f"File not found: {path}")
    with p.open("r", encoding="utf-8") as fh:
        return json.load(fh)


def _extract_id(record: Any) -> Optional[str]:
    if isinstance(record, str):
        val = record.strip()
        return val if val else None
    if isinstance(record, dict):
        for key in ("id", "paper_id", "candidate_id", "record_id", "doc_id"):
            val = record.get(key)
            if isinstance(val, (str, int)) and str(val).strip():
                return str(val).strip()
    return None


def _extract_candidates(data: Any) -> Tuple[List[str], List[str]]:
    """Return (candidate_ids, errors) from a candidates JSON payload."""
    errors: List[str] = []
    if isinstance(data, list):
        items = data
    elif isinstance(data, dict):
        items = None
        for key in ("candidates", "records", "papers", "items"):
            if isinstance(data.get(key), list):
                items = data[key]
                break
        if items is None:
            errors.append(
                "Candidates JSON must be a list or an object containing one of "
                "'candidates', 'records', 'papers', or 'items'."
            )
            return [], errors
    else:
        errors.append("Candidates JSON must be a list or object.")
        return [], errors

    ids: List[str] = []
    seen: set[str] = set()
    for idx, item in enumerate(items):
        cid = _extract_id(item)
        if not cid:
            errors.append(f"Candidate at index {idx} is missing a valid ID.")
            continue
        if cid in seen:
            errors.append(
                f"Candidate input contains duplicate ID '{cid}'; assign unique "
                "record IDs before screening (use duplicate_of to track duplicates)."
            )
            continue
        seen.add(cid)
        ids.append(cid)
    return ids, errors


def _normalize_decision_label(raw: Any) -> Optional[str]:
    if not isinstance(raw, str):
        return None
    return DECISION_ALIASES.get(raw.strip().lower())


def _extract_decision_buckets(
    data: Any,
) -> Tuple[Dict[str, List[Dict[str, Any]]], Optional[List[Any]], List[str]]:
    """Normalize decisions JSON into {included, excluded, needs_fulltext} lists."""
    errors: List[str] = []
    buckets: Dict[str, List[Dict[str, Any]]] = {
        "included": [],
        "excluded": [],
        "needs_fulltext": [],
    }
    ranked_included: Optional[List[Any]] = None

    if isinstance(data, dict) and any(
        k in data for k in ("included", "excluded", "needs_fulltext")
    ):
        for bucket_name in ("included", "excluded", "needs_fulltext"):
            raw_list = data.get(bucket_name, [])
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
                    errors.append(
                        f"Entry {idx} in '{bucket_name}' must be an object or ID string."
                    )
        if "ranked_included" in data:
            if isinstance(data["ranked_included"], list):
                ranked_included = data["ranked_included"]
            else:
                errors.append("Field 'ranked_included' must be a list.")
        return buckets, ranked_included, errors

    # Support flat list of decision records or dict wrapping {"decisions": [...]}
    flat_items: Optional[List[Any]] = None
    if isinstance(data, list):
        flat_items = data
    elif isinstance(data, dict):
        for key in ("decisions", "screening_decisions", "records", "items"):
            if isinstance(data.get(key), list):
                flat_items = data[key]
                break
        if "ranked_included" in data:
            if isinstance(data["ranked_included"], list):
                ranked_included = data["ranked_included"]
            else:
                errors.append("Field 'ranked_included' must be a list.")

    if flat_items is None:
        errors.append(
            "Decisions JSON must contain 'included'/'excluded'/'needs_fulltext' "
            "buckets or a list of decision records under 'decisions'."
        )
        return buckets, ranked_included, errors

    for idx, entry in enumerate(flat_items):
        if not isinstance(entry, dict):
            errors.append(f"Decision record at index {idx} must be an object.")
            continue
        label = None
        for key in ("decision", "label", "status", "bucket", "screening_decision"):
            if key in entry:
                label = _normalize_decision_label(entry.get(key))
                break
        if label not in VALID_DECISIONS:
            errors.append(
                f"Decision record at index {idx} (id={_extract_id(entry)}) has "
                f"invalid or missing decision label."
            )
            continue
        buckets[label].append(entry)

    return buckets, ranked_included, errors


def _non_empty_text(value: Any) -> Optional[str]:
    if isinstance(value, str):
        stripped = value.strip()
        return stripped if stripped else None
    if isinstance(value, list):
        parts = [str(x).strip() for x in value if str(x).strip()]
        return "; ".join(parts) if parts else None
    return None


def _has_criterion_reason(entry: Dict[str, Any]) -> Tuple[bool, str]:
    """Check that an excluded record has an explicit criterion-mapped reason."""
    code = None
    for key in (
        "reason_code",
        "exclusion_code",
        "criterion_id",
        "criterion_code",
        "matched_criteria",
        "failed_criteria",
    ):
        val = _non_empty_text(entry.get(key))
        if val:
            code = val
            break

    rationale = None
    for key in ("rationale", "reason", "exclusion_reason", "evidence", "explanation"):
        val = _non_empty_text(entry.get(key))
        if val:
            rationale = val
            break

    if not code:
        return (
            False,
            "Missing explicit criterion-mapped code (expected 'reason_code', "
            "'exclusion_code', 'criterion_id', or 'failed_criteria').",
        )
    if code.lower() in GENERIC_REASON_STRINGS:
        return False, f"Reason code '{code}' is too generic; map to an explicit criterion."
    if not rationale or rationale.lower() in GENERIC_REASON_STRINGS:
        return (
            False,
            "Missing substantive exclusion rationale/evidence explaining why the "
            "criterion failed.",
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

    buckets, ranked_included, dec_errors = _extract_decision_buckets(decisions_raw)
    errors.extend(dec_errors)

    if ranked_override is not None:
        if isinstance(ranked_override, list):
            ranked_included = ranked_override
        elif isinstance(ranked_override, dict):
            for key in ("ranked_included", "ranked", "items"):
                if isinstance(ranked_override.get(key), list):
                    ranked_included = ranked_override[key]
                    break
            else:
                errors.append(
                    "Ranked JSON must be a list or contain 'ranked_included'/'ranked'/'items'."
                )
        else:
            errors.append("Ranked JSON must be a list or object.")

    bucket_ids: Dict[str, List[str]] = {k: [] for k in VALID_DECISIONS}
    seen_global: Dict[str, str] = {}

    for bucket_name in ("included", "excluded", "needs_fulltext"):
        seen_local: set[str] = set()
        for idx, entry in enumerate(buckets[bucket_name]):
            cid = _extract_id(entry)
            if not cid:
                errors.append(
                    f"Record at index {idx} in '{bucket_name}' is missing a valid ID."
                )
                continue
            if cid in seen_local:
                errors.append(
                    f"Duplicate candidate ID '{cid}' within '{bucket_name}'."
                )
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

            # Per-bucket justification checks
            if bucket_name == "excluded":
                ok_reason, msg = _has_criterion_reason(entry)
                if not ok_reason:
                    errors.append(f"Excluded candidate '{cid}': {msg}")
            elif bucket_name == "needs_fulltext":
                reason = _non_empty_text(
                    entry.get("rationale")
                    or entry.get("reason")
                    or entry.get("missing_info")
                    or entry.get("reason_code")
                )
                if not reason:
                    errors.append(
                        f"needs_fulltext candidate '{cid}' is missing a reason or "
                        "missing_info explanation."
                    )
            elif bucket_name == "included":
                rationale = _non_empty_text(
                    entry.get("rationale")
                    or entry.get("evidence")
                    or entry.get("reason")
                )
                if not rationale:
                    warnings.append(
                        f"Included candidate '{cid}' has no rationale/evidence text."
                    )

    assigned_set = set(seen_global.keys())
    dropped_ids = sorted(candidate_set - assigned_set)
    fabricated_ids = sorted(assigned_set - candidate_set)

    if dropped_ids:
        errors.append(
            f"Candidate conservation violated: {len(dropped_ids)} candidate(s) "
            f"dropped: {dropped_ids}"
        )
    if fabricated_ids:
        errors.append(
            f"Candidate conservation violated: {len(fabricated_ids)} fabricated "
            f"ID(s) not in candidates: {fabricated_ids}"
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
            rid = _extract_id(item)
            if not rid:
                errors.append(
                    f"ranked_included item at index {idx} is missing a valid ID."
                )
                continue
            if rid in ranked_seen:
                errors.append(f"Duplicate ID '{rid}' in ranked_included.")
                continue
            ranked_seen.add(rid)
            if rid in excluded_set:
                errors.append(
                    f"Excluded candidate '{rid}' illegally appears in ranked_included."
                )
            elif rid in needs_ft_set:
                errors.append(
                    f"needs_fulltext candidate '{rid}' illegally appears in ranked_included."
                )
            elif rid not in included_set:
                errors.append(
                    f"Candidate '{rid}' in ranked_included is not in the included set."
                )

        missing_from_ranked = sorted(included_set - ranked_seen)
        if missing_from_ranked:
            errors.append(
                f"Included candidate(s) missing from ranked_included: "
                f"{missing_from_ranked}"
            )

    return {
        "ok": len(errors) == 0,
        "subcommand": "verify-screening",
        "counts": {
            "total_candidates": len(candidate_ids),
            "included": len(bucket_ids["included"]),
            "excluded": len(bucket_ids["excluded"]),
            "needs_fulltext": len(bucket_ids["needs_fulltext"]),
            "ranked_included": len(ranked_included)
            if ranked_included is not None
            else None,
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
                and all(isinstance(v, (int, float)) and not isinstance(v, bool) for v in raw_scale)
                and float(raw_scale[0]) < float(raw_scale[1])
            ):
                scale = (float(raw_scale[0]), float(raw_scale[1]))
            else:
                errors.append("Field 'scale' must be a 2-element list [min, max] with min < max.")

        raw_tb = raw.get("tie_breakers")
        if raw_tb is not None:
            if not isinstance(raw_tb, list):
                errors.append("Field 'tie_breakers' must be a list.")
            else:
                for idx, tb in enumerate(raw_tb):
                    if isinstance(tb, str) and tb.strip():
                        tie_breakers.append({"field": tb.strip(), "order": "desc"})
                    elif isinstance(tb, dict) and isinstance(tb.get("field"), str):
                        order = str(tb.get("order", "desc")).strip().lower()
                        if order not in ("asc", "desc"):
                            errors.append(
                                f"tie_breakers[{idx}] has invalid order '{order}' (expected 'asc' or 'desc')."
                            )
                        else:
                            tie_breakers.append({"field": tb["field"].strip(), "order": order})
                    else:
                        errors.append(f"Invalid tie_breakers entry at index {idx}.")

    if not isinstance(weights_obj, dict) or not weights_obj:
        errors.append("Weights JSON must provide a non-empty mapping of criterion -> weight.")
        return {}, scale, tie_breakers, errors

    weights: Dict[str, float] = {}
    for crit, val in weights_obj.items():
        if not isinstance(val, (int, float)) or isinstance(val, bool) or math.isnan(val) or math.isinf(val):
            errors.append(f"Weight for criterion '{crit}' must be a finite number.")
            continue
        fval = float(val)
        if fval < 0.0:
            errors.append(f"Weight for criterion '{crit}' cannot be negative ({fval}).")
            continue
        weights[str(crit)] = fval

    return weights, scale, tie_breakers, errors


def _resolve_field(item: Dict[str, Any], field_path: str) -> Any:
    """Resolve dotted paths like 'scores.relevance' or top-level keys like 'year' / 'id'."""
    if field_path == "id":
        return _extract_id(item)
    if field_path in item:
        return item[field_path]
    parts = field_path.split(".")
    cur: Any = item
    for part in parts:
        if isinstance(cur, dict) and part in cur:
            cur = cur[part]
        elif part == "scores" and isinstance(cur, dict) and "sub_scores" in cur:
            cur = cur["sub_scores"]
        else:
            return None
    return cur


def _compare_tie_break(
    a: Dict[str, Any], b: Dict[str, Any], tie_breakers: Sequence[Dict[str, str]]
) -> Tuple[int, Optional[str]]:
    """Return (-1 if a should precede b, 0 if still tied, +1 if violation) and rule name."""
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

        # Compare numeric values numerically, otherwise strings lexicographically
        if (
            isinstance(va, (int, float))
            and not isinstance(va, bool)
            and isinstance(vb, (int, float))
            and not isinstance(vb, bool)
        ):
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
        else:
            return (-1 if diff < 0 else 1), f"{field} (asc)"
    return 0, None


def cmd_verify_ranking(args: argparse.Namespace) -> Dict[str, Any]:
    errors: List[str] = []
    warnings: List[str] = []
    mismatches: List[Dict[str, Any]] = []
    order_violations: List[Dict[str, Any]] = []
    tie_break_violations: List[Dict[str, Any]] = []
    tol = float(args.tolerance)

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
    errors.extend(w_errors)

    weights_sum = sum(weights.values())
    if weights and abs(weights_sum - 1.0) > max(tol, 1e-4):
        errors.append(
            f"Weights must sum to 1.0 within tolerance, got {weights_sum:.6f}."
        )

    if isinstance(ranked_raw, list):
        ranked_items = ranked_raw
    elif isinstance(ranked_raw, dict):
        ranked_items = None
        for key in ("ranked_included", "ranked", "items"):
            if isinstance(ranked_raw.get(key), list):
                ranked_items = ranked_raw[key]
                break
        if ranked_items is None:
            errors.append(
                "Ranked JSON must be a list or contain 'ranked_included', 'ranked', or 'items'."
            )
            ranked_items = []
    else:
        errors.append("Ranked JSON must be a list or object.")
        ranked_items = []

    if not tie_breakers and weights:
        primary_crit = sorted(weights.items(), key=lambda kv: (-kv[1], kv[0]))[0][0]
        tie_breakers = [
            {"field": f"scores.{primary_crit}", "order": "desc"},
            {"field": "year", "order": "desc"},
            {"field": "id", "order": "asc"},
        ]

    recomputed_rows: List[Tuple[Dict[str, Any], float, str]] = []
    seen_ids: set[str] = set()

    for idx, item in enumerate(ranked_items):
        if not isinstance(item, dict):
            errors.append(f"Ranked item at index {idx} must be an object.")
            continue

        rid = _extract_id(item)
        if not rid:
            errors.append(f"Ranked item at index {idx} is missing a valid ID.")
            rid = f"<index:{idx}>"
        elif rid in seen_ids:
            errors.append(f"Duplicate ID '{rid}' in ranked list.")
        else:
            seen_ids.add(rid)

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

        sub_scores = item.get("scores")
        if sub_scores is None:
            sub_scores = item.get("sub_scores")
        if not isinstance(sub_scores, dict):
            errors.append(
                f"Ranked item '{rid}' is missing per-criterion 'scores' (or 'sub_scores') object."
            )
            continue

        expected_score = 0.0
        item_valid = True
        for crit, weight in weights.items():
            if crit not in sub_scores:
                errors.append(
                    f"Ranked item '{rid}' is missing sub-score for criterion '{crit}'."
                )
                item_valid = False
                continue
            sval = sub_scores[crit]
            if not isinstance(sval, (int, float)) or isinstance(sval, bool) or math.isnan(sval) or math.isinf(sval):
                errors.append(
                    f"Ranked item '{rid}' has non-numeric sub-score for '{crit}': {sval!r}."
                )
                item_valid = False
                continue
            fsval = float(sval)
            if scale is not None and (fsval < scale[0] - 1e-9 or fsval > scale[1] + 1e-9):
                errors.append(
                    f"Ranked item '{rid}' sub-score '{crit}'={fsval} outside declared scale {list(scale)}."
                )
                item_valid = False
                continue
            expected_score += weight * fsval

        reported = None
        for key in ("composite_score", "weighted_score", "score", "total_score"):
            if key in item:
                reported = item[key]
                break
        if reported is None or not isinstance(reported, (int, float)) or isinstance(reported, bool):
            errors.append(
                f"Ranked item '{rid}' is missing numeric 'composite_score' (or 'weighted_score'/'score')."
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

    # Check monotonic descending order and tie-breaking consistency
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
            cmp_res, rule_name = _compare_tie_break(item_a, item_b, tie_breakers)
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

    return {
        "ok": len(errors) == 0,
        "subcommand": "verify-ranking",
        "item_count": len(ranked_items),
        "weights_sum": round(weights_sum, 6),
        "tie_breakers_applied": tie_breakers,
        "mismatches": mismatches,
        "order_violations": order_violations,
        "tie_break_violations": tie_break_violations,
        "errors": errors,
        "warnings": warnings,
    }


def _detect_blocking_conditions(result: Dict[str, Any]) -> List[str]:
    """Detect conditions where missing abstracts/full-text or conflicts block final inclusion."""
    blocking: List[str] = []

    def _check_list_field(obj: Dict[str, Any], key: str, label: str) -> None:
        val = obj.get(key)
        if isinstance(val, list) and len(val) > 0:
            blocking.append(f"{label} ({len(val)} item(s))")
        elif isinstance(val, int) and not isinstance(val, bool) and val > 0:
            blocking.append(f"{label} ({val} item(s))")

    # Top-level and nested screening containers
    containers: List[Tuple[str, Dict[str, Any]]] = [("root", result)]
    for nested_key in ("screening", "screening_summary", "triage", "summary", "audit"):
        nested = result.get(nested_key)
        if isinstance(nested, dict):
            containers.append((nested_key, nested))

    for prefix, container in containers:
        _check_list_field(container, "needs_fulltext", f"{prefix}.needs_fulltext")
        _check_list_field(
            container, "needs_fulltext_count", f"{prefix}.needs_fulltext_count"
        )
        _check_list_field(container, "missing_abstracts", f"{prefix}.missing_abstracts")
        _check_list_field(
            container, "missing_abstract_count", f"{prefix}.missing_abstract_count"
        )
        _check_list_field(container, "missing_fulltext", f"{prefix}.missing_fulltext")
        _check_list_field(
            container, "unresolved_conflicts", f"{prefix}.unresolved_conflicts"
        )
        _check_list_field(container, "blocked_decisions", f"{prefix}.blocked_decisions")

    # Inspect uncertainties list for explicit blocking flags or keywords
    uncertainties = result.get("uncertainties")
    if isinstance(uncertainties, list):
        for idx, item in enumerate(uncertainties):
            if isinstance(item, dict):
                if item.get("blocking") is True or item.get("blocks_final_decision") is True:
                    blocking.append(f"uncertainties[{idx}] marked blocking=true")
                    continue
                text = " ".join(
                    str(item.get(k, ""))
                    for k in ("type", "category", "reason", "description", "detail", "message")
                ).lower()
            else:
                text = str(item).lower()
            if any(kw in text for kw in BLOCKING_UNCERTAINTY_KEYWORDS):
                blocking.append(f"uncertainties[{idx}] indicates missing abstract/full-text or conflict")

    return blocking


def cmd_verify_result(args: argparse.Namespace) -> Dict[str, Any]:
    errors: List[str] = []
    warnings: List[str] = []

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

    # 1. case_id
    case_id = result.get("case_id")
    if not isinstance(case_id, str) or not case_id.strip():
        errors.append("Missing or empty string field 'case_id'.")

    # 2. status
    status = result.get("status")
    if not isinstance(status, str) or status not in VALID_STATUSES:
        errors.append(
            f"Field 'status' must be one of {sorted(VALID_STATUSES)}, got {status!r}."
        )

    # 3. sources
    sources = result.get("sources")
    if not isinstance(sources, list):
        errors.append("Field 'sources' must be a list.")
    elif len(sources) == 0 and status in ("completed", "partial"):
        errors.append(
            f"Field 'sources' cannot be empty when status is '{status}'."
        )
    else:
        for idx, src in enumerate(sources):
            if isinstance(src, str):
                if not src.strip():
                    errors.append(f"sources[{idx}] is an empty string.")
            elif isinstance(src, dict):
                has_ref = any(
                    _non_empty_text(src.get(k))
                    for k in ("path", "file", "id", "paper_id", "uri", "url", "source", "title")
                )
                if not has_ref:
                    errors.append(
                        f"sources[{idx}] object must contain a non-empty locator/identifier."
                    )
            else:
                errors.append(f"sources[{idx}] must be a string or object.")

    # 4. uncertainties
    uncertainties = result.get("uncertainties")
    if not isinstance(uncertainties, list):
        errors.append("Field 'uncertainties' must be a list.")
    elif status == "partial" and len(uncertainties) == 0:
        errors.append(
            "Field 'uncertainties' must be non-empty when status is 'partial' "
            "to document what is incomplete or blocked."
        )

    # 5. Honest partial enforcement
    blocking_conditions = _detect_blocking_conditions(result)
    if blocking_conditions and status == "completed":
        errors.append(
            "Dishonest status 'completed': missing abstracts/full-text or unresolved "
            "conflicts block final inclusion decisions; status MUST be 'partial'. "
            f"Detected: {blocking_conditions}"
        )

    # 6. Cross-check embedded screening vs ranked_included if both present
    screening = result.get("screening")
    if isinstance(screening, dict):
        excluded_list = screening.get("excluded")
        ranked_list = result.get("ranked_included")
        if ranked_list is None and isinstance(result.get("ranking"), dict):
            ranked_list = result["ranking"].get("ranked_included")
        if isinstance(excluded_list, list) and isinstance(ranked_list, list):
            exc_ids = {cid for cid in (_extract_id(x) for x in excluded_list) if cid}
            for item in ranked_list:
                rid = _extract_id(item)
                if rid and rid in exc_ids:
                    errors.append(
                        f"Embedded consistency error: excluded ID '{rid}' appears in ranked_included."
                    )

    return {
        "ok": len(errors) == 0,
        "subcommand": "verify-result",
        "case_id": case_id,
        "status": status,
        "blocking_conditions": blocking_conditions,
        "errors": errors,
        "warnings": warnings,
    }


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="screening_rank_audit.py",
        description="Deterministic audit CLI for literature screening & intelligent ranking.",
    )
    sub = parser.add_subparsers(dest="subcommand", required=True)

    p_screen = sub.add_parser(
        "verify-screening",
        help="Verify 100% candidate conservation, exclusion reason codes, and ranking isolation.",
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
        help="Recompute weighted composite scores and verify rank order & tie-breaking.",
    )
    p_rank.add_argument("--weights", required=True, help="Path to weights & tie-breaker JSON.")
    p_rank.add_argument("--ranked", required=True, help="Path to ranked list JSON.")
    p_rank.add_argument(
        "--tolerance",
        type=float,
        default=1e-4,
        help="Numeric tolerance for weight sum and score recomputation (default: 1e-4).",
    )
    p_rank.set_defaults(func=cmd_verify_ranking)

    p_res = sub.add_parser(
        "verify-result",
        help="Validate Harbor result.json fields and enforce honest partial status.",
    )
    p_res.add_argument("--result", required=True, help="Path to result.json.")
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
