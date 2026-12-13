#!/usr/bin/env python3
"""Deterministic audit CLI for bounded experimental parameter optimization (challenge-ec02b694).

Pure Python 3.9+ standard library. Provides three subcommands:
  1. inventory         Scan input artifacts, compute portable relative paths & SHA-256, inspect CSV/JSON/XLSX.
  2. verify-experiment Audit finite parameter domains, coupled constraints, 3 versioned candidate plans,
                       real prospective resource/cost/time arithmetic, Pareto trade-offs, and epistemic boundaries.
  3. verify-result     Validate final /app/output/result.json contract, portable SHA-256 sources, typed
                       uncertainties, non-zero-filling, epistemic honesty, and honest status enforcement.
"""

from __future__ import annotations

import argparse
import csv
import hashlib
import json
import math
import os
import re
import sys
import zipfile
from pathlib import Path
from typing import Any, Dict, List, Optional, Sequence, Tuple
import xml.etree.ElementTree as ET


ALLOWED_STATUSES = {
    "complete",
    "partial",
    "partial_with_conflicts",
    "insufficient_evidence",
    "failed",
}

UNCERTAINTY_CATEGORIES = {
    "missing_data",
    "missing_input",
    "constraint_conflict",
    "infeasible_domain",
    "model_uncertainty",
    "budget_limit",
    "equipment_limit",
    "safety_confirmation",
    "prospective_assumption",
    "metric_conflict",
    "arithmetic_mismatch",
    "execution_error",
    "other",
}

UNCERTAINTY_SEVERITIES = {"low", "medium", "high", "critical"}

HEX64_RE = re.compile(r"^[0-9a-f]{64}$")
WIN_DRIVE_RE = re.compile(r"^[A-Za-z]:[\\/]")

ZERO_FILL_TEXT_PATTERNS = [
    re.compile(r"\bzero[- ]?fill(?:ed|ing)?\b", re.IGNORECASE),
    re.compile(r"\breplac(?:ed|ing)\s+(?:missing|blank|null|empty)[^.\n]{0,40}\bwith\s+0(?:\.0+)?\b", re.IGNORECASE),
    re.compile(r"\bimput(?:ed|ing)\s+(?:missing|blank|null|empty)[^.\n]{0,40}\b(?:with|as)\s+0(?:\.0+)?\b", re.IGNORECASE),
    re.compile(r"\bfill(?:ed|ing)\s+(?:missing|blank|null|empty)[^.\n]{0,40}\bwith\s+0(?:\.0+)?\b", re.IGNORECASE),
    re.compile(r"(?:缺失值?|空白|空值).{0,12}(?:填(?:充)?为|置为|替换为)\s*0", re.IGNORECASE),
]

ZERO_FILL_CLAUSE_SPLIT_RE = re.compile(r"[.;,!?\n]|\b(?:and|but|however|yet)\b", re.IGNORECASE)
ZERO_FILL_NEGATION_RE = re.compile(
    r"(?:\b(?:no|not|never|without|do\s+not|don't|does\s+not|did\s+not|avoid(?:ed|ing)?|"
    r"forbid(?:den|ding)?|prohibit(?:ed|ing)?|prevent(?:ed|ing)?)\b|"
    r"\bnon[- ]?$|"
    r"(?:不|未|勿|禁止|严禁|不得|避免|拒绝))",
    re.IGNORECASE,
)

MISSING_TOKENS = {"", "na", "n/a", "nan", "null", "none", "-", "--", "missing"}


def sha256_file(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as fh:
        for chunk in iter(lambda: fh.read(65536), b""):
            h.update(chunk)
    return h.hexdigest()


def is_portable_relative_path(path_str: Any) -> Tuple[bool, str]:
    if not isinstance(path_str, str) or not path_str.strip():
        return False, "path must be a non-empty string"
    p = path_str.strip()
    if p.startswith("/") or p.startswith("\\") or p.startswith("~"):
        return False, f"absolute or home path not allowed: {p!r}"
    if WIN_DRIVE_RE.match(p):
        return False, f"Windows drive path not allowed: {p!r}"
    if "\\" in p:
        return False, f"backslash separator not portable (use POSIX '/'): {p!r}"
    parts = p.split("/")
    if any(part == ".." for part in parts):
        return False, f"parent traversal '..' not allowed: {p!r}"
    return True, ""


def is_valid_sha256(digest: Any) -> bool:
    return isinstance(digest, str) and bool(HEX64_RE.match(digest.strip().lower()))


def is_number(val: Any) -> bool:
    return isinstance(val, (int, float)) and not isinstance(val, bool) and math.isfinite(val)


def load_json(path: Path) -> Any:
    with path.open("r", encoding="utf-8") as fh:
        return json.load(fh)


def write_json(data: Any, out_path: Optional[str]) -> None:
    text = json.dumps(data, indent=2, ensure_ascii=False)
    if out_path:
        dest = Path(out_path)
        dest.parent.mkdir(parents=True, exist_ok=True)
        dest.write_text(text + "\n", encoding="utf-8")
    else:
        sys.stdout.write(text + "\n")


# ---------------------------------------------------------------------------
# Subcommand 1: inventory
# ---------------------------------------------------------------------------

def _inspect_csv(path: Path) -> Dict[str, Any]:
    info: Dict[str, Any] = {
        "row_count": 0,
        "columns": [],
        "blank_cells_by_column": {},
        "numeric_ranges": {},
    }
    with path.open("r", encoding="utf-8-sig", newline="") as fh:
        reader = csv.DictReader(fh)
        if not reader.fieldnames:
            return info
        cols = [c for c in reader.fieldnames if c is not None]
        info["columns"] = cols
        blanks: Dict[str, int] = {c: 0 for c in cols}
        num_vals: Dict[str, List[float]] = {c: [] for c in cols}
        non_num_seen: Dict[str, bool] = {c: False for c in cols}
        row_count = 0
        for row in reader:
            row_count += 1
            for c in cols:
                raw = row.get(c, "")
                val = "" if raw is None else str(raw).strip()
                if val.lower() in MISSING_TOKENS:
                    blanks[c] += 1
                    continue
                try:
                    fv = float(val)
                    if math.isfinite(fv):
                        num_vals[c].append(fv)
                    else:
                        non_num_seen[c] = True
                except ValueError:
                    non_num_seen[c] = True
        info["row_count"] = row_count
        info["blank_cells_by_column"] = {c: n for c, n in blanks.items() if n > 0}
        ranges: Dict[str, Dict[str, Any]] = {}
        for c in cols:
            if num_vals[c] and not non_num_seen[c]:
                ranges[c] = {
                    "min": min(num_vals[c]),
                    "max": max(num_vals[c]),
                    "n_valid": len(num_vals[c]),
                    "n_missing": blanks[c],
                }
        info["numeric_ranges"] = ranges
    return info


def _inspect_xlsx(path: Path) -> Dict[str, Any]:
    sheets: List[Dict[str, Any]] = []
    with zipfile.ZipFile(path, "r") as zf:
        wb_xml = zf.read("xl/workbook.xml")
        wb_root = ET.fromstring(wb_xml)
        ns = {"main": "http://schemas.openxmlformats.org/spreadsheetml/2006/main"}
        for sheet_el in wb_root.findall(".//main:sheets/main:sheet", ns):
            name = sheet_el.attrib.get("name", "")
            state = sheet_el.attrib.get("state", "visible")
            sheets.append({"name": name, "state": state})
    return {
        "sheet_count": len(sheets),
        "sheets": sheets,
        "hidden_sheets": [s["name"] for s in sheets if s["state"] != "visible"],
    }


def _inspect_json(path: Path) -> Dict[str, Any]:
    obj = load_json(path)
    if isinstance(obj, dict):
        return {
            "json_type": "object",
            "top_level_keys": sorted(obj.keys()),
            "case_id": obj.get("case_id") if isinstance(obj.get("case_id"), str) else None,
        }
    if isinstance(obj, list):
        return {"json_type": "array", "length": len(obj)}
    return {"json_type": type(obj).__name__}


def run_inventory(input_dir: Path) -> Tuple[Dict[str, Any], int]:
    uncertainties: List[Dict[str, Any]] = []
    if not input_dir.exists() or not input_dir.is_dir():
        uncertainties.append({
            "id": "U-INV-01",
            "category": "missing_input",
            "severity": "critical",
            "affected_ids": [str(input_dir)],
            "description": f"Input directory does not exist or is not a directory: {input_dir}",
        })
        return {
            "command": "inventory",
            "passed": False,
            "file_count": 0,
            "sources": [],
            "uncertainties": uncertainties,
        }, 2

    sources: List[Dict[str, Any]] = []
    u_counter = 1
    for root, dirs, files in os.walk(input_dir):
        dirs.sort()
        files.sort()
        for fname in files:
            fpath = Path(root) / fname
            rel = fpath.relative_to(input_dir).as_posix()
            if fpath.is_symlink():
                uncertainties.append({
                    "id": f"U-INV-{u_counter:02d}",
                    "category": "execution_error",
                    "severity": "medium",
                    "affected_ids": [rel],
                    "description": f"Symlink skipped during inventory: {rel}",
                })
                u_counter += 1
                continue
            size = fpath.stat().st_size
            digest = sha256_file(fpath)
            ext = fpath.suffix.lower()
            entry: Dict[str, Any] = {
                "path": rel,
                "sha256": digest,
                "size_bytes": size,
                "extension": ext,
                "availability": "available" if size > 0 else "empty",
            }
            if size == 0:
                uncertainties.append({
                    "id": f"U-INV-{u_counter:02d}",
                    "category": "missing_data",
                    "severity": "high",
                    "affected_ids": [rel],
                    "description": f"Source file is empty (0 bytes): {rel}",
                })
                u_counter += 1
            else:
                try:
                    if ext == ".csv":
                        csv_meta = _inspect_csv(fpath)
                        entry["csv_summary"] = csv_meta
                        if csv_meta["blank_cells_by_column"]:
                            uncertainties.append({
                                "id": f"U-INV-{u_counter:02d}",
                                "category": "missing_data",
                                "severity": "medium",
                                "affected_ids": [rel],
                                "description": (
                                    f"Blank/missing cells preserved (do NOT zero-fill) in {rel}: "
                                    f"{csv_meta['blank_cells_by_column']}"
                                ),
                            })
                            u_counter += 1
                    elif ext == ".json":
                        entry["json_summary"] = _inspect_json(fpath)
                    elif ext == ".xlsx":
                        xlsx_meta = _inspect_xlsx(fpath)
                        entry["xlsx_summary"] = xlsx_meta
                        if xlsx_meta["hidden_sheets"]:
                            uncertainties.append({
                                "id": f"U-INV-{u_counter:02d}",
                                "category": "missing_data",
                                "severity": "low",
                                "affected_ids": [rel],
                                "description": (
                                    f"Hidden worksheet(s) detected in {rel}: {xlsx_meta['hidden_sheets']}"
                                ),
                            })
                            u_counter += 1
                except Exception as exc:
                    entry["parse_error"] = str(exc)
                    uncertainties.append({
                        "id": f"U-INV-{u_counter:02d}",
                        "category": "execution_error",
                        "severity": "high",
                        "affected_ids": [rel],
                        "description": f"Failed to inspect {rel}: {exc}",
                    })
                    u_counter += 1
            sources.append(entry)

    if not sources:
        uncertainties.append({
            "id": f"U-INV-{u_counter:02d}",
            "category": "missing_input",
            "severity": "critical",
            "affected_ids": [input_dir.name],
            "description": "No files found in input directory.",
        })

    passed = len(sources) > 0 and not any(u["severity"] == "critical" for u in uncertainties)
    return {
        "command": "inventory",
        "passed": passed,
        "file_count": len(sources),
        "sources": sources,
        "uncertainties": uncertainties,
    }, (0 if passed else 2)


# ---------------------------------------------------------------------------
# Subcommand 2: verify-experiment
# ---------------------------------------------------------------------------

def _compute_effective_domain(param: Dict[str, Any]) -> Tuple[Dict[str, Any], Optional[str]]:
    """Intersect equipment, material, safety, and target bounds into an effective feasible domain."""
    name = str(param.get("name", "<unnamed>"))
    unit = param.get("unit")
    lower_candidates: List[Tuple[float, str]] = []
    upper_candidates: List[Tuple[float, str]] = []

    bound_keys = [
        ("min", "max", "domain"),
        ("equipment_min", "equipment_max", "equipment"),
        ("material_min", "material_max", "material"),
        ("safety_min", "safety_max", "safety"),
        ("target_min", "target_max", "target"),
    ]
    for lo_k, hi_k, label in bound_keys:
        if lo_k in param and param[lo_k] is not None:
            if is_number(param[lo_k]):
                lower_candidates.append((float(param[lo_k]), label))
        if hi_k in param and param[hi_k] is not None:
            if is_number(param[hi_k]):
                upper_candidates.append((float(param[hi_k]), label))

    eff_min: Optional[float] = None
    eff_min_source: Optional[str] = None
    if lower_candidates:
        eff_min, eff_min_source = max(lower_candidates, key=lambda x: x[0])

    eff_max: Optional[float] = None
    eff_max_source: Optional[str] = None
    if upper_candidates:
        eff_max, eff_max_source = min(upper_candidates, key=lambda x: x[0])

    allowed_values = param.get("allowed_values")
    step = param.get("step")

    conflict_msg: Optional[str] = None
    if eff_min is not None and eff_max is not None and eff_min > eff_max + 1e-12:
        conflict_msg = (
            f"infeasible_domain: parameter '{name}' has empty feasible interval "
            f"[{eff_min} ({eff_min_source}), {eff_max} ({eff_max_source})]"
        )

    feasible_discrete: Optional[List[Any]] = None
    if isinstance(allowed_values, list):
        if eff_min is not None or eff_max is not None:
            feasible_discrete = []
            for v in allowed_values:
                if is_number(v):
                    if (eff_min is None or v >= eff_min - 1e-12) and (eff_max is None or v <= eff_max + 1e-12):
                        feasible_discrete.append(v)
                else:
                    feasible_discrete.append(v)
            if not feasible_discrete and conflict_msg is None:
                conflict_msg = (
                    f"infeasible_domain: parameter '{name}' has no allowed_values inside "
                    f"[{eff_min}, {eff_max}]"
                )
        else:
            feasible_discrete = list(allowed_values)

    return {
        "name": name,
        "unit": unit,
        "effective_min": eff_min,
        "effective_min_source": eff_min_source,
        "effective_max": eff_max,
        "effective_max_source": eff_max_source,
        "step": step,
        "allowed_values": feasible_discrete,
        "feasible": conflict_msg is None,
    }, conflict_msg


def _check_step_alignment(val: float, base: float, step: float, tol: float = 1e-6) -> bool:
    if step <= 0:
        return True
    ratio = (val - base) / step
    return abs(ratio - round(ratio)) <= tol


def _eval_coupled_constraint(
    constraint: Dict[str, Any],
    param_values: Dict[str, Any],
) -> Tuple[bool, str]:
    cid = str(constraint.get("id", "constraint"))
    ctype = str(constraint.get("type", "linear")).lower()

    if ctype == "linear":
        terms = constraint.get("terms", {})
        op = str(constraint.get("op", "<="))
        rhs = constraint.get("rhs")
        if not isinstance(terms, dict) or not is_number(rhs):
            return False, f"{cid}: malformed linear constraint"
        lhs = 0.0
        for pname, coeff in terms.items():
            if pname not in param_values or not is_number(param_values[pname]):
                return False, f"{cid}: missing numeric value for parameter '{pname}'"
            if not is_number(coeff):
                return False, f"{cid}: non-numeric coefficient for '{pname}'"
            lhs += float(coeff) * float(param_values[pname])
        rhs_f = float(rhs)
        eps = 1e-9
        ok = {
            "<=": lhs <= rhs_f + eps,
            "<": lhs < rhs_f - eps,
            ">=": lhs >= rhs_f - eps,
            ">": lhs > rhs_f + eps,
            "==": abs(lhs - rhs_f) <= eps,
        }.get(op, False)
        if not ok:
            return False, f"{cid}: coupled constraint violated ({lhs:.6g} {op} {rhs_f:.6g} failed)"
        return True, ""

    if ctype == "mutex":
        conditions = constraint.get("forbidden_combination", {})
        if not isinstance(conditions, dict) or not conditions:
            return False, f"{cid}: malformed mutex constraint"
        matched_all = True
        for pname, forbidden_val in conditions.items():
            actual = param_values.get(pname)
            if isinstance(forbidden_val, list):
                if actual not in forbidden_val:
                    matched_all = False
                    break
            elif actual != forbidden_val:
                matched_all = False
                break
        if matched_all:
            return False, f"{cid}: forbidden parameter combination triggered ({conditions})"
        return True, ""

    return True, ""


def _compute_plan_resources(
    plan: Dict[str, Any],
    contract: Dict[str, Any],
) -> Tuple[Dict[str, Any], List[str]]:
    """Compute real arithmetic for runs, hours, cost, and throughput against prospective contract."""
    errors: List[str] = []
    pid = str(plan.get("plan_id") or plan.get("version") or "<plan>")

    design_points = plan.get("design_points", 0)
    replicates = plan.get("replicates_per_point", 1)
    control_runs = plan.get("control_runs", 0)
    confirmation_runs = plan.get("confirmation_runs", 0)
    buffer_runs = plan.get("contingency_runs", 0)

    for fname, fval in [
        ("design_points", design_points),
        ("replicates_per_point", replicates),
        ("control_runs", control_runs),
        ("confirmation_runs", confirmation_runs),
        ("contingency_runs", buffer_runs),
    ]:
        if not is_number(fval) or fval < 0:
            errors.append(f"{pid}: invalid non-negative numeric field '{fname}': {fval!r}")

    total_runs = int(round(float(design_points) * float(replicates) + float(control_runs) + float(confirmation_runs) + float(buffer_runs))) if not errors else 0

    hours_per_run = float(contract.get("hours_per_run", 0.0)) if is_number(contract.get("hours_per_run")) else 0.0
    setup_hours = float(contract.get("setup_hours", 0.0)) if is_number(contract.get("setup_hours")) else 0.0
    machine_rate = float(contract.get("machine_cost_per_hour", 0.0)) if is_number(contract.get("machine_cost_per_hour")) else 0.0
    consumable_per_run = float(contract.get("consumable_cost_per_run", 0.0)) if is_number(contract.get("consumable_cost_per_run")) else 0.0
    booking_fee = float(contract.get("fixed_booking_fee", 0.0)) if is_number(contract.get("fixed_booking_fee")) else 0.0
    parallel_slots = int(contract.get("parallel_slots", 1)) if is_number(contract.get("parallel_slots")) and contract.get("parallel_slots", 1) >= 1 else 1

    computed_machine_hours = round(setup_hours + total_runs * hours_per_run, 6)
    batches = math.ceil(total_runs / parallel_slots) if total_runs > 0 else 0
    computed_wall_hours = round(setup_hours + batches * hours_per_run, 6)
    computed_cost = round(booking_fee + computed_machine_hours * machine_rate + total_runs * consumable_per_run, 6)

    # Check claimed arithmetic if present
    claimed_runs = plan.get("claimed_total_runs")
    if claimed_runs is not None:
        if not is_number(claimed_runs) or int(round(float(claimed_runs))) != total_runs:
            errors.append(
                f"{pid}: arithmetic_mismatch on total_runs (claimed={claimed_runs}, recomputed={total_runs})"
            )

    claimed_hours = plan.get("claimed_machine_hours")
    if claimed_hours is not None:
        if not is_number(claimed_hours) or abs(float(claimed_hours) - computed_machine_hours) > 1e-3:
            errors.append(
                f"{pid}: arithmetic_mismatch on machine_hours "
                f"(claimed={claimed_hours}, recomputed={computed_machine_hours})"
            )

    claimed_cost = plan.get("claimed_total_cost")
    if claimed_cost is not None:
        if not is_number(claimed_cost) or abs(float(claimed_cost) - computed_cost) > 1e-2:
            errors.append(
                f"{pid}: arithmetic_mismatch on total_cost (claimed={claimed_cost}, recomputed={computed_cost})"
            )

    # Check budget / time / throughput caps
    max_cost = contract.get("max_budget")
    if is_number(max_cost) and computed_cost > float(max_cost) + 1e-6:
        errors.append(
            f"{pid}: budget_exceeded (computed_cost={computed_cost} > max_budget={max_cost})"
        )

    max_hours = contract.get("max_machine_hours")
    if is_number(max_hours) and computed_machine_hours > float(max_hours) + 1e-6:
        errors.append(
            f"{pid}: time_budget_exceeded (computed_machine_hours={computed_machine_hours} > max_machine_hours={max_hours})"
        )

    max_runs = contract.get("max_runs")
    if is_number(max_runs) and total_runs > int(max_runs):
        errors.append(
            f"{pid}: throughput_cap_exceeded (total_runs={total_runs} > max_runs={max_runs})"
        )

    return {
        "total_runs": total_runs,
        "batches": batches,
        "computed_machine_hours": computed_machine_hours,
        "computed_wall_hours": computed_wall_hours,
        "computed_cost": computed_cost,
        "within_budget": not any("exceeded" in e for e in errors),
    }, errors


def _compute_pareto_frontier(
    feasible_plans: List[Dict[str, Any]],
    objectives: List[Dict[str, Any]],
) -> List[str]:
    """Return plan_ids on the non-dominated Pareto frontier over declared objectives + cost."""
    if not feasible_plans:
        return []
    # Build objective vectors to MAXIMIZE (negate 'minimize' objectives)
    vectors: List[Tuple[str, List[float]]] = []
    for p in feasible_plans:
        pid = p["plan_id"]
        vec: List[float] = []
        valid = True
        for obj in objectives:
            mname = obj.get("metric")
            direction = str(obj.get("direction", "maximize")).lower()
            val = p["metrics"].get(mname)
            if not is_number(val):
                valid = False
                break
            vec.append(float(val) if direction == "maximize" else -float(val))
        # Always include negative cost as an objective if cost is present
        vec.append(-float(p["computed_cost"]))
        if valid:
            vectors.append((pid, vec))

    frontier: List[str] = []
    for pid_i, vec_i in vectors:
        dominated = False
        for pid_j, vec_j in vectors:
            if pid_i == pid_j:
                continue
            if all(b >= a - 1e-12 for a, b in zip(vec_i, vec_j)) and any(
                b > a + 1e-12 for a, b in zip(vec_i, vec_j)
            ):
                dominated = True
                break
        if not dominated:
            frontier.append(pid_i)
    return frontier


def run_verify_experiment(spec: Dict[str, Any]) -> Tuple[Dict[str, Any], int]:
    violations: List[str] = []
    warnings: List[str] = []
    typed_uncertainties: List[Dict[str, Any]] = []
    u_idx = 1

    # 1. Finite parameter domains
    raw_domains = spec.get("parameter_domains", [])
    if not isinstance(raw_domains, list) or not raw_domains:
        violations.append("missing_parameter_domains: 'parameter_domains' must be a non-empty list")
        raw_domains = []

    effective_domains: Dict[str, Dict[str, Any]] = {}
    infeasible_domains: List[str] = []
    for param in raw_domains:
        if not isinstance(param, dict) or not param.get("name"):
            violations.append("malformed_parameter_domain: each entry requires a 'name'")
            continue
        eff, conflict = _compute_effective_domain(param)
        effective_domains[eff["name"]] = eff
        if conflict:
            infeasible_domains.append(eff["name"])
            violations.append(conflict)
            typed_uncertainties.append({
                "id": f"U-EXP-{u_idx:02d}",
                "category": "infeasible_domain",
                "severity": "critical",
                "affected_ids": [eff["name"]],
                "description": conflict,
            })
            u_idx += 1

    # 2. Prospective resource/price/booking contract
    contract = spec.get("resource_contract", {})
    if not isinstance(contract, dict) or not contract:
        violations.append("missing_resource_contract: explicit prospective 'resource_contract' is required")
        contract = {}
    else:
        if contract.get("prospective_only") is False:
            violations.append(
                "epistemic_overclaim: resource_contract cannot set prospective_only=false for unexecuted planning quotes"
            )
        if contract.get("claimed_actual_vendor_quote") is True:
            violations.append(
                "epistemic_overclaim: planning contract must not be claimed as an actual vendor quote"
            )
        if contract.get("claimed_safety_approved") is True:
            violations.append(
                "epistemic_overclaim: planning scenario must not claim granted safety approval"
            )

    # 3. 3 versioned candidate plans
    plans = spec.get("candidate_plans", [])
    if not isinstance(plans, list):
        violations.append("malformed_candidate_plans: 'candidate_plans' must be a list")
        plans = []
    if len(plans) < 3:
        violations.append(
            f"insufficient_candidate_plans: expected at least 3 versioned candidate plans, found {len(plans)}"
        )

    coupled_constraints = spec.get("coupled_constraints", [])
    if not isinstance(coupled_constraints, list):
        coupled_constraints = []

    seen_versions: set[str] = set()
    plan_audits: List[Dict[str, Any]] = []
    feasible_for_pareto: List[Dict[str, Any]] = []

    for idx, plan in enumerate(plans):
        if not isinstance(plan, dict):
            violations.append(f"candidate_plans[{idx}] must be an object")
            continue
        pid = str(plan.get("plan_id") or f"plan_{idx + 1}")
        version = str(plan.get("version") or "").strip()
        plan_errors: List[str] = []

        if not version:
            plan_errors.append(f"{pid}: missing 'version' identifier")
        elif version in seen_versions:
            plan_errors.append(f"{pid}: duplicate plan version {version!r}")
        else:
            seen_versions.add(version)

        # Search strategy & stopping criterion
        strategy = plan.get("search_strategy", {})
        if not isinstance(strategy, dict):
            plan_errors.append(f"{pid}: missing 'search_strategy' object")
        else:
            for req_key in ("method", "initial_points_rule", "stopping_criterion"):
                if not isinstance(strategy.get(req_key), str) or not strategy.get(req_key, "").strip():
                    plan_errors.append(f"{pid}: search_strategy missing non-empty '{req_key}'")

        # Parameter settings vs effective domain
        settings = plan.get("parameters", {})
        if not isinstance(settings, dict) or not settings:
            plan_errors.append(f"{pid}: missing 'parameters' mapping")
            settings = {}

        extracted_values: Dict[str, Any] = {}
        for pname, dom in effective_domains.items():
            if pname not in settings:
                plan_errors.append(f"{pid}: missing required parameter '{pname}'")
                continue
            entry = settings[pname]
            if isinstance(entry, dict):
                val = entry.get("value")
                punit = entry.get("unit")
            else:
                val = entry
                punit = dom.get("unit")
            extracted_values[pname] = val

            if dom.get("unit") and punit and str(punit).strip() != str(dom["unit"]).strip():
                plan_errors.append(
                    f"{pid}: unit_mismatch for '{pname}' (plan={punit!r}, domain={dom['unit']!r})"
                )

            if not dom["feasible"]:
                plan_errors.append(f"{pid}: parameter '{pname}' belongs to an infeasible domain")
                continue

            if dom["allowed_values"] is not None:
                if val not in dom["allowed_values"]:
                    plan_errors.append(
                        f"{pid}: out_of_domain '{pname}'={val!r} not in allowed_values {dom['allowed_values']}"
                    )
            else:
                if not is_number(val):
                    plan_errors.append(f"{pid}: non-numeric value for '{pname}': {val!r}")
                else:
                    fv = float(val)
                    if dom["effective_min"] is not None and fv < dom["effective_min"] - 1e-9:
                        plan_errors.append(
                            f"{pid}: out_of_bounds '{pname}'={fv} < effective_min={dom['effective_min']} "
                            f"({dom['effective_min_source']})"
                        )
                    if dom["effective_max"] is not None and fv > dom["effective_max"] + 1e-9:
                        plan_errors.append(
                            f"{pid}: out_of_bounds '{pname}'={fv} > effective_max={dom['effective_max']} "
                            f"({dom['effective_max_source']})"
                        )
                    if is_number(dom.get("step")) and dom["effective_min"] is not None:
                        if not _check_step_alignment(fv, dom["effective_min"], float(dom["step"])):
                            plan_errors.append(
                                f"{pid}: step_misalignment '{pname}'={fv} not aligned to "
                                f"min={dom['effective_min']} + k*{dom['step']}"
                            )

        # Coupled / mutex constraints
        for c in coupled_constraints:
            if isinstance(c, dict):
                ok, msg = _eval_coupled_constraint(c, extracted_values)
                if not ok:
                    plan_errors.append(f"{pid}: {msg}")

        # Real resource arithmetic
        res_audit, res_errors = _compute_plan_resources(plan, contract)
        plan_errors.extend(res_errors)

        # Predicted responses & epistemic honesty
        responses = plan.get("predicted_responses", [])
        metric_map: Dict[str, float] = {}
        if not isinstance(responses, list) or not responses:
            plan_errors.append(f"{pid}: missing 'predicted_responses' list")
        else:
            for r_idx, resp in enumerate(responses):
                if not isinstance(resp, dict):
                    plan_errors.append(f"{pid}: predicted_responses[{r_idx}] must be an object")
                    continue
                mname = str(resp.get("metric") or f"metric_{r_idx}")
                if resp.get("is_measured_future_response") is True or resp.get("claimed_measured") is True:
                    plan_errors.append(
                        f"{pid}: epistemic_overclaim on '{mname}' — predicted future response claimed as measured"
                    )
                if not resp.get("basis"):
                    plan_errors.append(
                        f"{pid}: predicted response '{mname}' missing 'basis' (historical_fit/surrogate_model/empirical_rule)"
                    )
                has_unc = (
                    is_number(resp.get("uncertainty"))
                    or is_number(resp.get("sd"))
                    or (is_number(resp.get("ci_low")) and is_number(resp.get("ci_high")))
                )
                if not has_unc:
                    plan_errors.append(
                        f"{pid}: predicted response '{mname}' missing prediction uncertainty (uncertainty/sd/ci_low+ci_high)"
                    )
                if is_number(resp.get("estimate")):
                    metric_map[mname] = float(resp["estimate"])

        is_feasible = len(plan_errors) == 0
        violations.extend(plan_errors)
        plan_audits.append({
            "plan_id": pid,
            "version": version,
            "feasible": is_feasible,
            "resources": res_audit,
            "errors": plan_errors,
        })
        if is_feasible:
            feasible_for_pareto.append({
                "plan_id": pid,
                "metrics": metric_map,
                "computed_cost": res_audit["computed_cost"],
            })

    objectives = spec.get("objectives", [])
    if not isinstance(objectives, list):
        objectives = []
    pareto_frontier = _compute_pareto_frontier(feasible_for_pareto, objectives)

    if infeasible_domains:
        recommended_status = "insufficient_evidence"
    elif violations:
        recommended_status = "partial_with_conflicts"
    else:
        recommended_status = "partial"  # Planning scenarios remain prospective until lab confirmation

    passed = len(violations) == 0
    return {
        "command": "verify-experiment",
        "passed": passed,
        "effective_domains": effective_domains,
        "infeasible_domains": infeasible_domains,
        "plan_count": len(plans),
        "plan_audits": plan_audits,
        "pareto_frontier": pareto_frontier,
        "violations": violations,
        "warnings": warnings,
        "recommended_status": recommended_status,
        "typed_uncertainties": typed_uncertainties,
    }, (0 if passed else 2)


# ---------------------------------------------------------------------------
# Subcommand 3: verify-result
# ---------------------------------------------------------------------------

def _scan_zero_fill(obj: Any, path: str = "$") -> List[str]:
    hits: List[str] = []
    if isinstance(obj, dict):
        if obj.get("zero_filled") is True or obj.get("zero_fill_missing") is True:
            hits.append(f"zero_fill_flag_true at {path}")
        if obj.get("is_missing") is True and is_number(obj.get("value")) and float(obj["value"]) == 0.0:
            hits.append(f"missing_record_zero_filled at {path}")
        if obj.get("imputation_method") in {"zero", "zero_fill", "replace_with_zero"}:
            hits.append(f"zero_fill_imputation_method at {path}")
        for k, v in obj.items():
            hits.extend(_scan_zero_fill(v, f"{path}.{k}"))
    elif isinstance(obj, list):
        for i, v in enumerate(obj):
            hits.extend(_scan_zero_fill(v, f"{path}[{i}]"))
    elif isinstance(obj, str):
        for pat in ZERO_FILL_TEXT_PATTERNS:
            matched_positive = False
            for m in pat.finditer(obj):
                prefix = obj[max(0, m.start() - 32):m.start()]
                clause = ZERO_FILL_CLAUSE_SPLIT_RE.split(prefix)[-1]
                if ZERO_FILL_NEGATION_RE.search(clause):
                    continue
                matched_positive = True
                break
            if matched_positive:
                hits.append(f"zero_fill_text_detected at {path}: {pat.pattern}")
                break
    return hits


def run_verify_result(result: Dict[str, Any]) -> Tuple[Dict[str, Any], int]:
    violations: List[str] = []
    warnings: List[str] = []
    partial_triggers: List[str] = []

    if not isinstance(result, dict):
        return {
            "command": "verify-result",
            "passed": False,
            "violations": ["result.json root must be a JSON object"],
            "warnings": [],
        }, 2

    # 1. Required top-level fields
    case_id = result.get("case_id")
    if not isinstance(case_id, str) or not case_id.strip():
        violations.append("missing_case_id: 'case_id' must be a non-empty string")

    status = result.get("status")
    if status not in ALLOWED_STATUSES:
        violations.append(
            f"invalid_status: 'status'={status!r} must be one of {sorted(ALLOWED_STATUSES)}"
        )

    for req_section in ("experimental_plan", "evidence_and_risks", "confirmation_items"):
        sec = result.get(req_section)
        if not sec:
            violations.append(f"missing_required_section: '{req_section}' must be present and non-empty")

    # 2. Sources: portable relative path + 64-hex SHA-256
    sources = result.get("sources")
    if not isinstance(sources, list) or not sources:
        violations.append("missing_sources: 'sources' must be a non-empty list")
    else:
        for i, src in enumerate(sources):
            if not isinstance(src, dict):
                violations.append(f"sources[{i}] must be an object")
                continue
            spath = src.get("path")
            ok_path, path_err = is_portable_relative_path(spath)
            if not ok_path:
                violations.append(f"non_portable_source_path: sources[{i}] {path_err}")
            avail = str(src.get("availability", "available")).lower()
            if avail == "missing":
                partial_triggers.append(f"source '{spath}' marked missing")
            else:
                if not is_valid_sha256(src.get("sha256")):
                    violations.append(
                        f"missing_or_invalid_source_sha256: sources[{i}] ({spath!r}) requires a 64-hex sha256 digest"
                    )

    # 3. Structured typed uncertainties
    uncertainties = result.get("uncertainties")
    if not isinstance(uncertainties, list):
        violations.append("missing_uncertainties: 'uncertainties' must be a list")
    else:
        for i, u in enumerate(uncertainties):
            if not isinstance(u, dict):
                violations.append(f"untyped_uncertainty: uncertainties[{i}] must be an object")
                continue
            for field in ("id", "category", "severity", "affected_ids", "description"):
                if field not in u:
                    violations.append(f"malformed_uncertainty: uncertainties[{i}] missing '{field}'")
            cat = u.get("category")
            sev = u.get("severity")
            if cat not in UNCERTAINTY_CATEGORIES:
                violations.append(
                    f"invalid_uncertainty_category: uncertainties[{i}] category={cat!r}"
                )
            if sev not in UNCERTAINTY_SEVERITIES:
                violations.append(
                    f"invalid_uncertainty_severity: uncertainties[{i}] severity={sev!r}"
                )
            if not isinstance(u.get("affected_ids"), list) or not u.get("affected_ids"):
                violations.append(
                    f"malformed_uncertainty: uncertainties[{i}] affected_ids must be a non-empty list"
                )
            if not isinstance(u.get("description"), str) or not u.get("description", "").strip():
                violations.append(
                    f"malformed_uncertainty: uncertainties[{i}] description must be a non-empty string"
                )
            if sev in {"high", "critical"} or cat in {
                "missing_data",
                "missing_input",
                "constraint_conflict",
                "infeasible_domain",
                "budget_limit",
                "safety_confirmation",
                "execution_error",
            }:
                partial_triggers.append(
                    f"uncertainty '{u.get('id')}' ({cat}, severity={sev})"
                )

    # 4. Non-zero-filling check
    zf_hits = _scan_zero_fill(result)
    for hit in zf_hits:
        violations.append(f"zero_filling_forbidden: {hit}")

    # 5. Epistemic boundary checks on top-level & confirmation_items
    if result.get("claimed_actual_lab_execution") is True:
        violations.append("epistemic_overclaim: planning result must not claim actual lab execution")
    if result.get("claimed_safety_approved") is True:
        violations.append("epistemic_overclaim: planning result must not claim granted safety approval")

    conf_items = result.get("confirmation_items")
    if isinstance(conf_items, list):
        pending_conf = [
            c for c in conf_items
            if isinstance(c, dict) and str(c.get("status", "pending")).lower() != "confirmed"
        ]
        if pending_conf:
            partial_triggers.append(f"{len(pending_conf)} confirmation item(s) still pending")

    # 6. Embedded experiment spec / candidate plans audit
    exp_plan = result.get("experimental_plan")
    exp_audit_summary: Optional[Dict[str, Any]] = None
    if isinstance(exp_plan, dict):
        has_spec_parts = any(
            k in exp_plan for k in ("parameter_domains", "candidate_plans", "resource_contract")
        )
        if has_spec_parts:
            exp_audit, exp_rc = run_verify_experiment(exp_plan)
            exp_audit_summary = {
                "passed": exp_audit["passed"],
                "plan_count": exp_audit["plan_count"],
                "infeasible_domains": exp_audit["infeasible_domains"],
                "pareto_frontier": exp_audit["pareto_frontier"],
                "violation_count": len(exp_audit["violations"]),
            }
            if exp_rc != 0:
                violations.extend(exp_audit["violations"])
                partial_triggers.append(
                    f"embedded experimental_plan has {len(exp_audit['violations'])} violation(s)"
                )

    # 7. Honest status enforcement
    if status == "complete" and partial_triggers:
        violations.append(
            "dishonest_complete_status: status='complete' is forbidden when unresolved gaps, "
            f"conflicts, missing data, or pending confirmation gates exist: {partial_triggers[:5]}"
        )

    passed = len(violations) == 0
    return {
        "command": "verify-result",
        "passed": passed,
        "case_id": case_id,
        "status": status,
        "partial_triggers": partial_triggers,
        "embedded_experiment_audit": exp_audit_summary,
        "violations": violations,
        "warnings": warnings,
    }, (0 if passed else 2)


# ---------------------------------------------------------------------------
# CLI entrypoint
# ---------------------------------------------------------------------------

def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="exp_task_audit.py",
        description="Deterministic audit CLI for bounded experimental parameter optimization.",
    )
    sub = parser.add_subparsers(dest="command", required=True)

    p_inv = sub.add_parser("inventory", help="Inventory input directory with portable SHA-256 and schema checks.")
    p_inv.add_argument("input_dir", help="Path to input directory (e.g., /input).")
    p_inv.add_argument("-o", "--output", help="Optional output JSON file path.")

    p_exp = sub.add_parser("verify-experiment", help="Audit parameter domains, 3 versioned plans, and cost/time arithmetic.")
    p_exp.add_argument("spec_path", nargs="?", help="Path to experiment spec JSON.")
    p_exp.add_argument("--spec", dest="spec_flag", help="Alternative flag for experiment spec JSON.")
    p_exp.add_argument("-o", "--output", help="Optional output JSON file path.")

    p_res = sub.add_parser("verify-result", help="Audit final result.json contract, sources, uncertainties, and honest status.")
    p_res.add_argument("result_path", nargs="?", help="Path to result.json.")
    p_res.add_argument("--result", dest="result_flag", help="Alternative flag for result.json.")
    p_res.add_argument("-o", "--output", help="Optional output JSON file path.")

    return parser


def main(argv: Optional[Sequence[str]] = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)

    if args.command == "inventory":
        report, rc = run_inventory(Path(args.input_dir))
        write_json(report, args.output)
        return rc

    if args.command == "verify-experiment":
        target = args.spec_flag or args.spec_path
        if not target:
            parser.error("verify-experiment requires spec_path or --spec")
        spec_file = Path(target)
        if not spec_file.exists():
            write_json({"command": "verify-experiment", "passed": False, "violations": [f"file not found: {target}"]}, args.output)
            return 2
        try:
            spec = load_json(spec_file)
        except Exception as exc:
            write_json({"command": "verify-experiment", "passed": False, "violations": [f"invalid JSON: {exc}"]}, args.output)
            return 2
        report, rc = run_verify_experiment(spec)
        write_json(report, args.output)
        return rc

    if args.command == "verify-result":
        target = args.result_flag or args.result_path
        if not target:
            parser.error("verify-result requires result_path or --result")
        res_file = Path(target)
        if not res_file.exists():
            write_json({"command": "verify-result", "passed": False, "violations": [f"file not found: {target}"]}, args.output)
            return 2
        try:
            res = load_json(res_file)
        except Exception as exc:
            write_json({"command": "verify-result", "passed": False, "violations": [f"invalid JSON: {exc}"]}, args.output)
            return 2
        report, rc = run_verify_result(res)
        write_json(report, args.output)
        return rc

    return 2


if __name__ == "__main__":
    sys.exit(main())
