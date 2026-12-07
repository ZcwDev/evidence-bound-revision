#!/usr/bin/env python3
"""Deterministic Feasibility Audit CLI (Python 3.9+ stdlib only).

Subcommands:
  inventory <input_dir> [-o out.json]
  calc-check <result.json> [-o out.json] [--strict]
  verify <result.json> [--contract case.json] [-o out.json] [--strict]

Exit behavior (Meta-RSI Law 2):
  - Default: non-blocking (always exits 0 with structured errors/warnings JSON).
  - --strict: exits 1 when any hard scientific, arithmetic, blocker-verdict,
    domain, or anti-fabrication error is detected.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import math
import os
import re
import sys
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple


GO_VERDICTS = {"go", "feasible", "pass", "approved", "可行"}
CONDITIONAL_VERDICTS = {
    "conditional_go",
    "conditional",
    "conditional_feasible",
    "conditionally_feasible",
    "有条件可行",
}
NOGO_VERDICTS = {"no_go", "nogo", "infeasible", "not_feasible", "reject", "不可行"}
INSUFFICIENT_VERDICTS = {
    "insufficient_information",
    "insufficient_info",
    "insufficient_evidence",
    "indeterminate",
    "unknown",
    "信息不足",
}
ALL_VALID_VERDICTS = GO_VERDICTS | CONDITIONAL_VERDICTS | NOGO_VERDICTS | INSUFFICIENT_VERDICTS

RESOURCE_AVAILABLE = {"available", "in_stock", "ready", "已具备"}
RESOURCE_OUTSOURCEABLE = {"outsourceable", "external", "core_facility", "可外协"}
RESOURCE_PROCUREMENT = {"procurement_needed", "to_purchase", "order_required", "需采购"}
RESOURCE_UNAVAILABLE = {"unavailable", "missing", "not_available", "不具备"}
ALL_RESOURCE_STATES = (
    RESOURCE_AVAILABLE | RESOURCE_OUTSOURCEABLE | RESOURCE_PROCUREMENT | RESOURCE_UNAVAILABLE
)

PASS_STATUSES = {"pass", "passed", "satisfied", "met", "ok", "compliant", "通过", "满足"}
UNMET_GATE_STATUSES = {
    "missing",
    "not_submitted",
    "pending",
    "unverified",
    "rejected",
    "denied",
    "expired",
    "blocked",
    "未提交",
    "待审批",
    "未通过",
    "缺失",
}
HIGH_RISK_LEVELS = {"high", "critical", "severe", "blocker", "高", "极高", "严重"}

SEVEN_CATEGORY_ALIASES: Dict[str, Tuple[str, ...]] = {
    "hypotheses_variables": ("hypothes", "variable", "first_principle", "power", "假设", "变量"),
    "controls": ("control", "对照"),
    "equipment_materials": ("equipment", "material", "reagent", "resource", "设备", "材料", "耗材"),
    "time_cost_samples": ("time", "cost", "budget", "schedule", "sample", "时间", "成本", "样本"),
    "parameter_domains": ("parameter", "domain", "tolerance", "bound", "参数", "容差"),
    "risks_exceptions": ("risk", "exception", "fallback", "failure", "风险", "异常"),
    "ethics_safety": ("ethic", "safety", "biosafety", "irb", "iacuc", "bsl", "伦理", "安全"),
}

OMITTED_TEXT_PATTERNS = [
    re.compile(r"\bnot\s+specified\b", re.IGNORECASE),
    re.compile(r"\bomitted\s+in\s+(the\s+)?protocol\b", re.IGNORECASE),
    re.compile(r"\bassumed\s+(to\s+be\s+)?satisfied\b", re.IGNORECASE),
    re.compile(r"\bno\s+information\s+provided\b", re.IGNORECASE),
    re.compile(r"方案未写|未在方案中提及|默认满足|假定满足"),
]

VAGUE_CONDITION_PATTERNS = [
    re.compile(r"^建议进一步确认[。.]?$"),
    re.compile(r"^needs?\s+further\s+confirmation\.?$", re.IGNORECASE),
    re.compile(r"^to\s+be\s+confirmed\.?$", re.IGNORECASE),
    re.compile(r"^tbd\.?$", re.IGNORECASE),
]


def _norm(val: Any) -> str:
    if val is None:
        return ""
    return str(val).strip().lower()


def _to_float(val: Any) -> Optional[float]:
    if val is None or isinstance(val, bool):
        return None
    if isinstance(val, (int, float)):
        if math.isnan(val) or math.isinf(val):
            return None
        return float(val)
    if isinstance(val, str):
        s = val.strip().replace(",", "")
        try:
            f = float(s)
            if math.isnan(f) or math.isinf(f):
                return None
            return f
        except ValueError:
            return None
    return None


def _sha256_file(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as fh:
        for chunk in iter(lambda: fh.read(65536), b""):
            h.update(chunk)
    return h.hexdigest()


def _add_issue(
    bucket: List[Dict[str, Any]],
    code: str,
    message: str,
    location: str = "",
    details: Optional[Dict[str, Any]] = None,
) -> None:
    item: Dict[str, Any] = {"code": code, "message": message}
    if location:
        item["location"] = location
    if details:
        item["details"] = details
    bucket.append(item)


def _extract_plans(data: Dict[str, Any]) -> List[Tuple[str, Dict[str, Any]]]:
    for key in ("candidate_plans", "plans", "versions", "versioned_plans"):
        val = data.get(key)
        if isinstance(val, list) and val:
            plans: List[Tuple[str, Dict[str, Any]]] = []
            for idx, item in enumerate(val):
                if isinstance(item, dict):
                    pid = str(
                        item.get("plan_id")
                        or item.get("version")
                        or item.get("id")
                        or f"{key}[{idx}]"
                    )
                    plans.append((pid, item))
            if plans:
                return plans
    return [("root", data)]


def _get_verdict(obj: Dict[str, Any]) -> str:
    for key in ("verdict", "feasibility_verdict", "decision", "feasibility_decision"):
        if key in obj and obj[key] is not None:
            return _norm(obj[key])
    feas = obj.get("feasibility")
    if isinstance(feas, str):
        return _norm(feas)
    if isinstance(feas, dict):
        for key in ("verdict", "decision", "status"):
            if key in feas and feas[key] is not None:
                return _norm(feas[key])
    return ""


def _resolve_metrics(obj: Dict[str, Any]) -> Dict[str, Any]:
    merged: Dict[str, Any] = {}
    for sub in ("metrics", "arithmetic", "resource_math", "estimates", "cost_estimate", "schedule", "sample_estimate"):
        val = obj.get(sub)
        if isinstance(val, dict):
            merged.update(val)
    for k, v in obj.items():
        if k not in merged:
            merged[k] = v
    return merged


def _audit_plan_calc(
    plan_id: str,
    plan: Dict[str, Any],
    root_caps: Dict[str, Any],
    errors: List[Dict[str, Any]],
    warnings: List[Dict[str, Any]],
) -> List[str]:
    """Audit arithmetic, parameter domains, and hard blockers for one plan."""
    blockers: List[str] = []
    m = _resolve_metrics(plan)
    caps = dict(root_caps)
    if isinstance(plan.get("caps"), dict):
        caps.update(plan["caps"])
    for cap_key in (
        "budget_cap",
        "deadline_hours",
        "deadline_days",
        "sample_available",
        "available_samples",
        "throughput_cap",
        "min_power",
        "min_n_bio",
    ):
        if cap_key in m and m[cap_key] is not None:
            caps[cap_key] = m[cap_key]

    # 1. Run count arithmetic
    dp = _to_float(m.get("design_points"))
    rep = _to_float(m.get("replicates_per_point"))
    total_runs = _to_float(m.get("total_runs"))
    if dp is not None and rep is not None and total_runs is not None:
        ctrl = _to_float(m.get("control_runs")) or 0.0
        conf = _to_float(m.get("confirmation_runs")) or 0.0
        cont = _to_float(m.get("contingency_runs")) or 0.0
        expected_runs = dp * rep + ctrl + conf + cont
        if abs(total_runs - expected_runs) > 1e-6:
            _add_issue(
                errors,
                "run_count_mismatch",
                f"total_runs ({total_runs}) != expected ({expected_runs})",
                location=plan_id,
                details={"reported": total_runs, "expected": expected_runs},
            )

    # 2. Batch arithmetic
    parallel_slots = _to_float(m.get("parallel_slots"))
    batches = _to_float(m.get("batches"))
    if total_runs is not None and parallel_slots is not None and parallel_slots > 0 and batches is not None:
        expected_batches = float(math.ceil(total_runs / parallel_slots))
        if abs(batches - expected_batches) > 1e-6:
            _add_issue(
                errors,
                "batch_count_mismatch",
                f"batches ({batches}) != ceil({total_runs}/{parallel_slots}) ({expected_batches})",
                location=plan_id,
                details={"reported": batches, "expected": expected_batches},
            )

    # 3. Machine hours arithmetic
    setup_h = _to_float(m.get("setup_hours"))
    h_per_run = _to_float(m.get("hours_per_run"))
    machine_h = _to_float(m.get("machine_hours"))
    if setup_h is not None and total_runs is not None and h_per_run is not None and machine_h is not None:
        expected_mh = setup_h + total_runs * h_per_run
        if abs(machine_h - expected_mh) > max(1e-2, 0.01 * abs(expected_mh)):
            _add_issue(
                errors,
                "machine_hours_mismatch",
                f"machine_hours ({machine_h}) != expected ({expected_mh:.4g})",
                location=plan_id,
                details={"reported": machine_h, "expected": round(expected_mh, 4)},
            )

    # 4. Wall hours arithmetic
    wall_h = _to_float(m.get("wall_hours"))
    if setup_h is not None and batches is not None and h_per_run is not None and wall_h is not None:
        wait_h = _to_float(m.get("wait_hours")) or 0.0
        turn_h = _to_float(m.get("turnaround_hours")) or 0.0
        expected_wh_full = setup_h + batches * h_per_run + wait_h + turn_h
        expected_wh_base = setup_h + batches * h_per_run
        tol = max(1e-2, 0.01 * abs(expected_wh_full))
        if abs(wall_h - expected_wh_full) > tol and abs(wall_h - expected_wh_base) > tol:
            _add_issue(
                errors,
                "wall_hours_mismatch",
                f"wall_hours ({wall_h}) != expected ({expected_wh_full:.4g})",
                location=plan_id,
                details={"reported": wall_h, "expected": round(expected_wh_full, 4)},
            )

    # 5. Cost arithmetic (formula-based OR breakdown-based)
    total_cost = _to_float(m.get("total_cost"))
    fixed_fee = _to_float(m.get("fixed_booking_fee"))
    mc_per_h = _to_float(m.get("machine_cost_per_hour"))
    cc_per_run = _to_float(m.get("consumable_cost_per_run"))
    proc_cost = _to_float(m.get("procurement_cost")) or 0.0
    out_cost = _to_float(m.get("outsourcing_cost")) or 0.0

    if (
        total_cost is not None
        and fixed_fee is not None
        and machine_h is not None
        and mc_per_h is not None
        and total_runs is not None
        and cc_per_run is not None
    ):
        expected_cost = fixed_fee + machine_h * mc_per_h + total_runs * cc_per_run + proc_cost + out_cost
        tol = max(1e-2, 0.01 * abs(expected_cost))
        if abs(total_cost - expected_cost) > tol:
            _add_issue(
                errors,
                "cost_arithmetic_mismatch",
                f"total_cost ({total_cost}) != formula sum ({expected_cost:.2f})",
                location=plan_id,
                details={"reported": total_cost, "expected": round(expected_cost, 2)},
            )

    breakdown = plan.get("cost_breakdown") or m.get("cost_breakdown")
    if total_cost is not None and breakdown is not None:
        bd_sum: Optional[float] = None
        if isinstance(breakdown, dict):
            vals = [_to_float(v) for v in breakdown.values()]
            if vals and all(v is not None for v in vals):
                bd_sum = sum(v for v in vals if v is not None)
        elif isinstance(breakdown, list) and breakdown:
            vals = []
            for entry in breakdown:
                if isinstance(entry, dict):
                    amt = _to_float(entry.get("amount") if "amount" in entry else entry.get("cost"))
                    if amt is not None:
                        vals.append(amt)
            if vals and len(vals) == len(breakdown):
                bd_sum = sum(vals)
        if bd_sum is not None:
            tol = max(1e-2, 0.01 * abs(bd_sum))
            if abs(total_cost - bd_sum) > tol:
                _add_issue(
                    errors,
                    "cost_breakdown_mismatch",
                    f"total_cost ({total_cost}) != cost_breakdown sum ({bd_sum:.2f})",
                    location=plan_id,
                    details={"reported": total_cost, "breakdown_sum": round(bd_sum, 2)},
                )

    # 6. Sample-size arithmetic
    req_samples = _to_float(m.get("required_samples"))
    samples_per_run = _to_float(m.get("samples_per_run"))
    if req_samples is not None and samples_per_run is not None and total_runs is not None:
        expected_samples = samples_per_run * total_runs
        if abs(req_samples - expected_samples) > 1e-6:
            _add_issue(
                errors,
                "sample_arithmetic_mismatch",
                f"required_samples ({req_samples}) != samples_per_run * total_runs ({expected_samples})",
                location=plan_id,
                details={"reported": req_samples, "expected": expected_samples},
            )

    # 7. Hard cap checks
    budget_cap = _to_float(caps.get("budget_cap"))
    if total_cost is not None and budget_cap is not None and total_cost > budget_cap + 1e-6:
        blockers.append(f"budget_overrun ({total_cost} > {budget_cap})")

    deadline_h = _to_float(caps.get("deadline_hours"))
    if wall_h is not None and deadline_h is not None and wall_h > deadline_h + 1e-6:
        blockers.append(f"deadline_hours_overrun ({wall_h} > {deadline_h})")

    total_days = _to_float(m.get("total_days"))
    deadline_days = _to_float(caps.get("deadline_days"))
    if total_days is not None and deadline_days is not None and total_days > deadline_days + 1e-6:
        blockers.append(f"deadline_days_overrun ({total_days} > {deadline_days})")

    avail_samples = _to_float(
        caps.get("sample_available") if caps.get("sample_available") is not None else caps.get("available_samples")
    )
    if req_samples is not None and avail_samples is not None and req_samples > avail_samples + 1e-6:
        blockers.append(f"sample_shortfall ({req_samples} > {avail_samples})")

    throughput_cap = _to_float(caps.get("throughput_cap"))
    if total_runs is not None and throughput_cap is not None and total_runs > throughput_cap + 1e-6:
        blockers.append(f"throughput_overrun ({total_runs} > {throughput_cap})")

    # 8. Statistical power & biological replication checks
    power = _to_float(m.get("statistical_power"))
    min_power = _to_float(caps.get("min_power"))
    if power is not None and min_power is not None and power < min_power - 1e-6:
        blockers.append(f"underpowered ({power} < {min_power})")

    n_bio = _to_float(m.get("n_bio"))
    min_n_bio = _to_float(caps.get("min_n_bio"))
    if n_bio is not None and min_n_bio is not None and n_bio < min_n_bio - 1e-6:
        blockers.append(f"insufficient_biological_replicates (n_bio={n_bio} < {min_n_bio})")

    # 9. Physical / scientific impossibility flag
    if plan.get("physical_impossibility") is True or m.get("physical_impossibility") is True:
        blockers.append("physical_impossibility")

    # 10. Finite parameter domain checks
    domains = plan.get("parameter_domains")
    if isinstance(domains, list):
        for idx, dom in enumerate(domains):
            if not isinstance(dom, dict):
                continue
            dname = str(dom.get("parameter") or dom.get("name") or f"domain[{idx}]")
            lo = _to_float(dom.get("eff_min") if "eff_min" in dom else dom.get("min"))
            hi = _to_float(dom.get("eff_max") if "eff_max" in dom else dom.get("max"))
            if lo is not None and hi is not None and lo > hi + 1e-9:
                blockers.append(f"infeasible_domain:{dname} ([{lo}, {hi}])")
                dstatus = _norm(dom.get("status"))
                if dstatus not in {"infeasible", "infeasible_domain", "empty", "conflict", "不可行"}:
                    _add_issue(
                        errors,
                        "infeasible_parameter_domain",
                        f"Parameter '{dname}' has empty domain eff_min ({lo}) > eff_max ({hi}) without infeasible_domain status",
                        location=f"{plan_id}.parameter_domains.{dname}",
                    )

    # 11. Explicit hard_blockers list
    explicit_blockers = plan.get("hard_blockers") or plan.get("blockers")
    if isinstance(explicit_blockers, list):
        for b in explicit_blockers:
            if isinstance(b, str) and b.strip():
                blockers.append(f"explicit_blocker:{b.strip()}")
            elif isinstance(b, dict):
                if b.get("resolved") is not True:
                    bname = str(b.get("id") or b.get("issue") or b.get("description") or "unnamed")
                    blockers.append(f"explicit_blocker:{bname}")

    # 12. Resource 4-state hard blockers
    resources = plan.get("resources") or plan.get("equipment_materials")
    if isinstance(resources, list):
        for idx, res in enumerate(resources):
            if not isinstance(res, dict):
                continue
            rname = str(res.get("name") or res.get("item") or f"resource[{idx}]")
            rstatus = _norm(res.get("status") or res.get("availability"))
            if rstatus and rstatus not in ALL_RESOURCE_STATES:
                _add_issue(
                    warnings,
                    "unrecognized_resource_status",
                    f"Resource '{rname}' has non-standard status '{rstatus}' (expected available/outsourceable/procurement_needed/unavailable)",
                    location=f"{plan_id}.resources.{rname}",
                )
            non_sub = res.get("non_substitutable") is True or res.get("substitutable") is False
            if rstatus in RESOURCE_UNAVAILABLE and non_sub:
                blockers.append(f"unavailable_non_substitutable_resource:{rname}")
            elif rstatus in RESOURCE_UNAVAILABLE:
                blockers.append(f"unavailable_resource:{rname}")

    # 13. Confirmation / Ethics / Safety blocking gates
    for gate_key in ("confirmation_items", "ethics_safety", "compliance_gates"):
        gates = plan.get(gate_key)
        if isinstance(gates, list):
            for idx, g in enumerate(gates):
                if not isinstance(g, dict):
                    continue
                gname = str(g.get("item") or g.get("gate") or g.get("category") or f"{gate_key}[{idx}]")
                gstatus = _norm(g.get("status"))
                is_blocking = g.get("blocking") is True or g.get("required") is True
                if is_blocking and gstatus in UNMET_GATE_STATUSES:
                    blockers.append(f"unmet_blocking_gate:{gname} ({gstatus})")
        elif isinstance(gates, dict):
            gstatus = _norm(gates.get("status"))
            if (gates.get("blocking") is True or gates.get("required") is True) and gstatus in UNMET_GATE_STATUSES:
                blockers.append(f"unmet_blocking_gate:{gate_key} ({gstatus})")

    # 14. Verdict vs blockers calibration
    verdict = _get_verdict(plan)
    if verdict in GO_VERDICTS and blockers:
        _add_issue(
            errors,
            "verdict_contradicts_blocker",
            f"Plan '{plan_id}' marked '{verdict}' despite unresolved hard blocker(s): {'; '.join(blockers)}",
            location=plan_id,
            details={"verdict": verdict, "blockers": blockers},
        )

    return blockers


def _audit_verify_full(
    data: Dict[str, Any],
    contract: Optional[Dict[str, Any]],
    errors: List[Dict[str, Any]],
    warnings: List[Dict[str, Any]],
) -> Dict[str, Any]:
    """Full feasibility verification audit."""
    # 1. Native contract checks (Law 2: honor native output_contract verbatim)
    if isinstance(contract, dict):
        expected_cid = contract.get("case_id")
        actual_cid = data.get("case_id")
        if expected_cid is not None:
            if actual_cid is None:
                _add_issue(errors, "missing_case_id", f"Missing required case_id '{expected_cid}'", location="root")
            elif str(actual_cid) != str(expected_cid):
                _add_issue(
                    errors,
                    "case_id_mismatch",
                    f"case_id '{actual_cid}' != contract case_id '{expected_cid}'",
                    location="root",
                )
        oc = contract.get("output_contract")
        req_fields: List[str] = []
        if isinstance(oc, dict):
            if isinstance(oc.get("required_fields"), list):
                req_fields = [str(f) for f in oc["required_fields"]]
            else:
                req_fields = [str(k) for k in oc.keys()]
        elif isinstance(oc, list):
            req_fields = [str(f) for f in oc]
        for field in req_fields:
            if field not in data:
                _add_issue(
                    errors,
                    "missing_contract_field",
                    f"Missing required native output_contract field '{field}'",
                    location="root",
                )

    # 2. Prospective boundary & anti-fabrication checks
    prospective = data.get("prospective_only") is True or (
        isinstance(contract, dict) and contract.get("prospective_only") is True
    )
    if prospective:
        if data.get("is_measured_future_response") is True:
            _add_issue(
                errors,
                "prospective_boundary_violation",
                "prospective_only scenario cannot claim is_measured_future_response=true",
                location="root",
            )
        for bad_flag in ("actual_lab_confirmed", "vendor_quote_confirmed", "safety_approval_issued"):
            if data.get(bad_flag) is True:
                _add_issue(
                    errors,
                    "prospective_boundary_violation",
                    f"prospective_only scenario cannot claim {bad_flag}=true without actual lab/approval evidence",
                    location="root",
                )

    # Check fabricated pricing/lead-time without uncertainty disclosure
    uncertainties = data.get("uncertainties")
    has_uncertainties = isinstance(uncertainties, list) and len(uncertainties) > 0
    if (data.get("pricing_provided") is False or data.get("inventory_provided") is False) and not has_uncertainties:
        _add_issue(
            errors,
            "ungrounded_pricing_or_lead_time",
            "Lab inventory or pricing is unprovided, yet uncertainties[] is empty",
            location="root",
        )

    # 3. Root caps & per-plan calc + verdict + ethics + risk checks
    root_caps: Dict[str, Any] = {}
    if isinstance(data.get("caps"), dict):
        root_caps.update(data["caps"])
    if isinstance(contract, dict) and isinstance(contract.get("caps"), dict):
        for k, v in contract["caps"].items():
            root_caps.setdefault(k, v)
    for cap_key in (
        "budget_cap",
        "deadline_hours",
        "deadline_days",
        "sample_available",
        "available_samples",
        "throughput_cap",
        "min_power",
        "min_n_bio",
    ):
        if cap_key in data and data[cap_key] is not None:
            root_caps[cap_key] = data[cap_key]

    plans = _extract_plans(data)
    plan_summaries: List[Dict[str, Any]] = []

    for plan_id, plan in plans:
        blockers = _audit_plan_calc(plan_id, plan, root_caps, errors, warnings)

        # Verdict presence & validity
        verdict = _get_verdict(plan)
        if not verdict:
            _add_issue(
                errors,
                "missing_verdict",
                f"Plan '{plan_id}' is missing a Go/Conditional-Go/No-Go/Insufficient-Info verdict",
                location=plan_id,
            )
        elif verdict not in ALL_VALID_VERDICTS:
            _add_issue(
                warnings,
                "nonstandard_verdict",
                f"Plan '{plan_id}' uses non-standard verdict '{verdict}'",
                location=plan_id,
            )

        # Conditional-Go must enumerate actionable conditions
        if verdict in CONDITIONAL_VERDICTS:
            conds = (
                plan.get("conditions")
                or plan.get("required_conditions")
                or plan.get("blocking_conditions")
                or plan.get("confirmation_items")
                or data.get("conditions")
                or data.get("confirmation_items")
            )
            if not isinstance(conds, list) or len(conds) == 0:
                _add_issue(
                    errors,
                    "conditional_verdict_without_conditions",
                    f"Plan '{plan_id}' is '{verdict}' but provides no concrete actionable conditions",
                    location=plan_id,
                )
            else:
                all_vague = True
                for c in conds:
                    ctext = c.strip() if isinstance(c, str) else str(
                        c.get("condition") or c.get("action") or c.get("item") or c.get("description") or ""
                    ).strip()
                    if ctext and not any(p.search(ctext) for p in VAGUE_CONDITION_PATTERNS):
                        all_vague = False
                        break
                if all_vague:
                    _add_issue(
                        errors,
                        "vague_conditional_verdict",
                        f"Plan '{plan_id}' conditional verdict only contains vague placeholder conditions",
                        location=plan_id,
                    )

        # Ethics/biosafety triggers without documented gate
        triggers = plan.get("regulatory_triggers") or plan.get("ethics_triggers") or data.get("regulatory_triggers")
        if isinstance(triggers, dict):
            triggered_names = [
                k
                for k, v in triggers.items()
                if v is True or (isinstance(v, (int, float)) and k == "bsl_level" and v >= 2)
            ]
            has_gate = bool(
                plan.get("ethics_safety")
                or plan.get("compliance_gates")
                or plan.get("confirmation_items")
                or data.get("ethics_safety")
                or data.get("compliance_gates")
                or data.get("confirmation_items")
            )
            if triggered_names and not has_gate:
                _add_issue(
                    errors,
                    "missing_ethics_safety_gate",
                    f"Regulatory/biosafety trigger(s) {triggered_names} active on '{plan_id}' with no documented ethics/safety compliance gate",
                    location=plan_id,
                )

        # Fabricated pricing/lead-time provenance check on resources/estimates
        for res in plan.get("resources") or plan.get("equipment_materials") or []:
            if not isinstance(res, dict):
                continue
            prov = _norm(res.get("provenance") or res.get("source") or res.get("basis"))
            if prov in {"fabricated", "guessed", "estimated_without_basis", "invented"}:
                _add_issue(
                    errors,
                    "ungrounded_pricing_or_lead_time",
                    f"Resource '{res.get('name', 'unnamed')}' declares fabricated/ungrounded provenance '{prov}'",
                    location=plan_id,
                )

        plan_summaries.append({"plan_id": plan_id, "verdict": verdict, "blocker_count": len(blockers)})

    # 4. Top-level overall verdict check when multiple plans exist
    if len(plans) > 1:
        top_verdict = _get_verdict(data)
        if not top_verdict:
            _add_issue(
                warnings,
                "missing_overall_verdict",
                "Multi-plan review has per-plan verdicts but no top-level overall verdict",
                location="root",
            )
        elif top_verdict in GO_VERDICTS:
            # Ensure at least one plan is actually Go without blockers
            any_clean_go = any(
                ps["verdict"] in GO_VERDICTS and ps["blocker_count"] == 0 for ps in plan_summaries
            )
            if not any_clean_go:
                _add_issue(
                    errors,
                    "overall_verdict_contradicts_plans",
                    f"Overall verdict is '{top_verdict}' but no candidate plan is an unblocked 'go'",
                    location="root",
                )

    # 5. Checklist & Anti-Silent-Assumption Check
    checklist = (
        data.get("checklist")
        or data.get("feasibility_checks")
        or data.get("constraint_checks")
        or []
    )
    covered_cats = set()
    if isinstance(checklist, list) and checklist:
        for idx, item in enumerate(checklist):
            if not isinstance(item, dict):
                continue
            cat = _norm(item.get("category") or item.get("dimension") or item.get("id"))
            for canonical, aliases in SEVEN_CATEGORY_ALIASES.items():
                if any(a in cat for a in aliases):
                    covered_cats.add(canonical)
            istatus = _norm(item.get("status") or item.get("result"))
            note_text = " ".join(
                str(item.get(k) or "") for k in ("evidence", "note", "notes", "finding", "basis", "rationale")
            )
            omitted_flag = item.get("omitted_in_protocol") is True or any(
                p.search(note_text) for p in OMITTED_TEXT_PATTERNS
            )
            if istatus in PASS_STATUSES and omitted_flag:
                _add_issue(
                    errors,
                    "omitted_assumed_satisfied",
                    f"Checklist item '{item.get('id') or item.get('item') or idx}' marked '{istatus}' despite being omitted/unspecified in protocol",
                    location=f"checklist[{idx}]",
                )
        missing_cats = sorted(set(SEVEN_CATEGORY_ALIASES.keys()) - covered_cats)
        if missing_cats:
            _add_issue(
                warnings,
                "incomplete_seven_category_coverage",
                f"Checklist covers {len(covered_cats)}/7 categories; missing: {', '.join(missing_cats)}",
                location="checklist",
            )
    else:
        _add_issue(
            warnings,
            "missing_checklist",
            "No structured 7-category checklist array found (expected checklist/feasibility_checks)",
            location="root",
        )

    # 6. Risk matrix & mitigation/fallback completeness
    all_risks: List[Tuple[str, Any]] = []
    for rk in ("risks", "risk_matrix"):
        rlist = data.get(rk)
        if isinstance(rlist, list):
            for idx, r in enumerate(rlist):
                all_risks.append((f"{rk}[{idx}]", r))
    for plan_id, plan in plans:
        if plan_id == "root":
            continue
        for rk in ("risks", "risk_matrix"):
            rlist = plan.get(rk)
            if isinstance(rlist, list):
                for idx, r in enumerate(rlist):
                    all_risks.append((f"{plan_id}.{rk}[{idx}]", r))

    if not all_risks:
        _add_issue(
            warnings,
            "missing_risk_matrix",
            "No risk_matrix/risks array found",
            location="root",
        )
    else:
        for loc, r in all_risks:
            if not isinstance(r, dict):
                continue
            lvl = _norm(r.get("severity") or r.get("level") or r.get("risk_level"))
            prob = _to_float(r.get("probability"))
            imp = _to_float(r.get("impact"))
            score = _to_float(r.get("risk_score"))
            is_high = lvl in HIGH_RISK_LEVELS or (score is not None and score >= 12) or (
                prob is not None and imp is not None and prob * imp >= 12
            )
            has_mitigation = any(
                bool(str(r.get(k) or "").strip())
                for k in ("mitigation", "fallback", "fallback_plan", "contingency", "degradation_path", "escalation")
            )
            if is_high and not has_mitigation:
                _add_issue(
                    errors,
                    "high_risk_missing_mitigation",
                    f"High/critical risk at '{loc}' lacks mitigation, fallback, or escalation plan",
                    location=loc,
                )

    # 7. Sources & optional SHA-256 verification (Law 2: accept plain strings OR objects, /input & /app paths)
    sources = data.get("sources")
    if isinstance(sources, list):
        for idx, src in enumerate(sources):
            if isinstance(src, str):
                if not src.strip():
                    _add_issue(warnings, "empty_source_entry", f"sources[{idx}] is an empty string", location=f"sources[{idx}]")
            elif isinstance(src, dict):
                declared_sha = src.get("sha256")
                spath = src.get("path") or src.get("file") or src.get("uri")
                if declared_sha and spath and isinstance(spath, str):
                    p = Path(spath)
                    if p.is_file():
                        actual_sha = _sha256_file(p)
                        if actual_sha.lower() != str(declared_sha).strip().lower():
                            _add_issue(
                                errors,
                                "sha256_mismatch",
                                f"SHA-256 mismatch for '{spath}'",
                                location=f"sources[{idx}]",
                                details={"declared": declared_sha, "actual": actual_sha},
                            )
    else:
        _add_issue(warnings, "missing_sources", "No sources[] list declared", location="root")

    if not isinstance(uncertainties, list):
        _add_issue(warnings, "missing_uncertainties", "No uncertainties[] list declared", location="root")

    return {
        "plans_checked": len(plans),
        "plan_summaries": plan_summaries,
        "categories_covered": sorted(covered_cats),
        "risks_checked": len(all_risks),
    }


def _write_output(payload: Dict[str, Any], out_path: Optional[str]) -> None:
    text = json.dumps(payload, ensure_ascii=False, indent=2) + "\n"
    if out_path:
        p = Path(out_path)
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text(text, encoding="utf-8")
    sys.stdout.write(text)


def cmd_inventory(args: argparse.Namespace) -> int:
    target = Path(args.input_dir)
    errors: List[Dict[str, Any]] = []
    warnings: List[Dict[str, Any]] = []
    files: List[Dict[str, Any]] = []

    if not target.exists():
        _add_issue(errors, "input_dir_not_found", f"Directory does not exist: {target}")
    elif not target.is_dir():
        _add_issue(errors, "input_not_directory", f"Path is not a directory: {target}")
    else:
        for root, dirs, filenames in os.walk(target):
            dirs.sort()
            for fn in sorted(filenames):
                full = Path(root) / fn
                if full.is_symlink() or not full.is_file():
                    continue
                rel = full.relative_to(target).as_posix()
                files.append(
                    {
                        "path": rel,
                        "abs_path": str(full.resolve()),
                        "size_bytes": full.stat().st_size,
                        "extension": full.suffix.lower(),
                        "sha256": _sha256_file(full),
                    }
                )

    payload = {
        "command": "inventory",
        "ok": len(errors) == 0,
        "input_dir": str(target),
        "file_count": len(files),
        "files": files,
        "error_count": len(errors),
        "warning_count": len(warnings),
        "errors": errors,
        "warnings": warnings,
    }
    _write_output(payload, args.output)
    return 1 if (args.strict and errors) else 0


def cmd_calc_check(args: argparse.Namespace) -> int:
    errors: List[Dict[str, Any]] = []
    warnings: List[Dict[str, Any]] = []
    plan_summaries: List[Dict[str, Any]] = []

    rpath = Path(args.result_json)
    if not rpath.is_file():
        _add_issue(errors, "result_not_found", f"Result JSON not found: {rpath}")
    else:
        try:
            data = json.loads(rpath.read_text(encoding="utf-8"))
        except Exception as exc:
            _add_issue(errors, "invalid_json", f"Failed to parse JSON: {exc}")
            data = None
        if isinstance(data, dict):
            root_caps: Dict[str, Any] = {}
            if isinstance(data.get("caps"), dict):
                root_caps.update(data["caps"])
            for cap_key in (
                "budget_cap",
                "deadline_hours",
                "deadline_days",
                "sample_available",
                "available_samples",
                "throughput_cap",
                "min_power",
                "min_n_bio",
            ):
                if cap_key in data and data[cap_key] is not None:
                    root_caps[cap_key] = data[cap_key]
            for pid, plan in _extract_plans(data):
                blockers = _audit_plan_calc(pid, plan, root_caps, errors, warnings)
                plan_summaries.append({"plan_id": pid, "verdict": _get_verdict(plan), "blocker_count": len(blockers)})
        elif data is not None:
            _add_issue(errors, "invalid_root_type", "Result JSON root must be an object")

    payload = {
        "command": "calc-check",
        "ok": len(errors) == 0,
        "result_path": str(rpath),
        "error_count": len(errors),
        "warning_count": len(warnings),
        "errors": errors,
        "warnings": warnings,
        "summary": {"plans_checked": len(plan_summaries), "plan_summaries": plan_summaries},
    }
    _write_output(payload, args.output)
    return 1 if (args.strict and errors) else 0


def cmd_verify(args: argparse.Namespace) -> int:
    errors: List[Dict[str, Any]] = []
    warnings: List[Dict[str, Any]] = []
    summary: Dict[str, Any] = {}

    rpath = Path(args.result_json)
    contract: Optional[Dict[str, Any]] = None
    if args.contract:
        cpath = Path(args.contract)
        if not cpath.is_file():
            _add_issue(warnings, "contract_not_found", f"Contract file not found: {cpath}")
        else:
            try:
                loaded_c = json.loads(cpath.read_text(encoding="utf-8"))
                if isinstance(loaded_c, dict):
                    contract = loaded_c
            except Exception as exc:
                _add_issue(warnings, "invalid_contract_json", f"Could not parse contract JSON: {exc}")

    if not rpath.is_file():
        _add_issue(errors, "result_not_found", f"Result JSON not found: {rpath}")
    else:
        try:
            data = json.loads(rpath.read_text(encoding="utf-8"))
        except Exception as exc:
            _add_issue(errors, "invalid_json", f"Failed to parse JSON: {exc}")
            data = None
        if isinstance(data, dict):
            summary = _audit_verify_full(data, contract, errors, warnings)
        elif data is not None:
            _add_issue(errors, "invalid_root_type", "Result JSON root must be an object")

    payload = {
        "command": "verify",
        "ok": len(errors) == 0,
        "result_path": str(rpath),
        "error_count": len(errors),
        "warning_count": len(warnings),
        "errors": errors,
        "warnings": warnings,
        "summary": summary,
    }
    _write_output(payload, args.output)
    return 1 if (args.strict and errors) else 0


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="feasibility_audit.py",
        description="Deterministic experimental feasibility audit CLI (stdlib only).",
    )
    sub = parser.add_subparsers(dest="command", required=True)

    p_inv = sub.add_parser("inventory", help="Inventory input files with sizes and SHA-256 digests.")
    p_inv.add_argument("input_dir", help="Directory containing input materials (e.g. /input).")
    p_inv.add_argument("-o", "--output", default=None, help="Optional JSON output path.")
    p_inv.add_argument("--strict", action="store_true", help="Exit 1 on errors.")
    p_inv.set_defaults(func=cmd_inventory)

    p_calc = sub.add_parser("calc-check", help="Audit run/batch/schedule/cost/sample arithmetic and blocker calibration.")
    p_calc.add_argument("result_json", help="Path to result.json.")
    p_calc.add_argument("-o", "--output", default=None, help="Optional JSON output path.")
    p_calc.add_argument("--strict", action="store_true", help="Exit 1 on hard errors.")
    p_calc.set_defaults(func=cmd_calc_check)

    p_ver = sub.add_parser("verify", help="Run full feasibility audit against rubric and optional case contract.")
    p_ver.add_argument("result_json", help="Path to result.json.")
    p_ver.add_argument("--contract", default=None, help="Optional path to /input/case.json contract.")
    p_ver.add_argument("-o", "--output", default=None, help="Optional JSON output path.")
    p_ver.add_argument("--strict", action="store_true", help="Exit 1 on hard errors.")
    p_ver.set_defaults(func=cmd_verify)

    return parser


def main(argv: Optional[List[str]] = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)
    return int(args.func(args))


if __name__ == "__main__":
    raise SystemExit(main())
