#!/usr/bin/env python3
"""Deterministic audit CLI for bounded experimental parameter optimization (challenge-ec02b694, r5).

Pure Python 3.9+ standard library. Non-blocking by default (exits 0 with structured errors/warnings);
pass --strict to exit 1 when errors are present. Provides three subcommands:
  1. inventory         Scan input artifacts, compute portable prefixed relative POSIX paths & SHA-256,
                       and inspect CSV/JSON/XLSX (including blank cells and hidden sheets).
  2. verify-experiment Audit finite parameter domains, worst-row constraint slack/safety margins across
                       every row in run_matrix (margin = limit - actual, never anchor-only), coupled/mutex
                       constraints, run_matrix row validity, DoE collinearity / design-orthogonality
                       (|r| < 0.95) on BOTH design-only rows and all-rows run_matrix, factor coverage,
                       3 versioned candidate plans, real prospective resource/cost/time arithmetic
                       (including wall-clock caps), Pareto-dominance verification, unit consistency,
                       sensitivity/confirmation gates, and anti-fabrication epistemic boundaries.
  3. verify-result     Validate final /app/output/result.json contract, portable prefixed POSIX source
                       paths + 64-hex SHA-256 digests, typed uncertainties, non-zero-filling, epistemic
                       honesty, embedded experiment audit, and honest status enforcement.
"""

from __future__ import annotations

import argparse
import csv
import hashlib
import itertools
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

FABRICATED_OUTCOME_KEYS = (
    "measured_outcome",
    "measured_outcomes",
    "observed_outcome",
    "observed_value",
    "observed_values",
    "actual_result",
    "actual_results",
    "experimental_outcome",
    "measured_responses",
)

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
    "design_collinearity",
    "execution_error",
    "other",
}

UNCERTAINTY_SEVERITIES = {"low", "medium", "high", "critical"}

GROUNDED_PREDICTION_BASES = {
    "historical_fit",
    "surrogate_model",
    "literature_prior",
}

UNOBSERVED_PREDICTION_BASES = {
    "unobserved_no_historical_data",
    "none_no_baseline_data",
    "not_estimated",
}

UNGROUNDED_PREDICTION_BASES = {
    "empirical_rule",
    "synthetic",
    "assumed",
    "heuristic",
    "guessed",
    "fabricated",
    "ungrounded",
    "placeholder",
}

COLLINEARITY_THRESHOLD = 0.95

SCREENING_KEYWORDS = (
    "screen",
    "factorial",
    "lhs",
    "latin",
    "space_filling",
    "orthogonal",
    "doe",
    "explor",
)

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


def is_portable_relative_path(path_str: Any, require_dir_prefix: bool = True) -> Tuple[bool, str]:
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
    if any(part in ("", ".") for part in parts):
        return False, f"empty or dot segment not allowed in portable path: {p!r}"
    if require_dir_prefix and len(parts) < 2:
        return (
            False,
            f"bare filename without portable directory prefix not allowed (use e.g. 'inputs/{p}'): {p!r}",
        )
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


def _resolve_inventory_prefix(input_dir: Path, prefix: Optional[str]) -> str:
    if prefix is not None:
        cleaned = prefix.strip().strip("/").replace("\\", "/")
        if cleaned:
            return cleaned
    name = input_dir.resolve().name
    if name.lower() in {"input", "inputs"}:
        return "inputs"
    return name or "inputs"


def run_inventory(input_dir: Path, prefix: Optional[str] = None) -> Tuple[Dict[str, Any], int]:
    uncertainties: List[Dict[str, Any]] = []
    if not input_dir.exists() or not input_dir.is_dir():
        uncertainties.append({
            "id": "U-INV-01",
            "category": "missing_input",
            "severity": "critical",
            "affected_ids": [str(input_dir)],
            "description": f"Input directory does not exist or is not a directory: {input_dir}",
        })
        err = [f"Input directory does not exist or is not a directory: {input_dir}"]
        return {
            "command": "inventory",
            "passed": False,
            "file_count": 0,
            "sources": [],
            "errors": err,
            "warnings": [],
            "violations": err,
            "uncertainties": uncertainties,
        }, 1

    rel_prefix = _resolve_inventory_prefix(input_dir, prefix)
    sources: List[Dict[str, Any]] = []
    u_counter = 1
    for root, dirs, files in os.walk(input_dir):
        dirs.sort()
        files.sort()
        for fname in files:
            fpath = Path(root) / fname
            inner_rel = fpath.relative_to(input_dir).as_posix()
            rel = f"{rel_prefix}/{inner_rel}"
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
            "affected_ids": [rel_prefix],
            "description": "No files found in input directory.",
        })

    errors = [u["description"] for u in uncertainties if u["severity"] == "critical"]
    warnings = [u["description"] for u in uncertainties if u["severity"] != "critical"]
    passed = len(sources) > 0 and not errors
    return {
        "command": "inventory",
        "passed": passed,
        "prefix": rel_prefix,
        "file_count": len(sources),
        "sources": sources,
        "errors": errors,
        "warnings": warnings,
        "violations": errors,
        "uncertainties": uncertainties,
    }, (0 if passed else 1)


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


def _validate_param_values(
    owner_label: str,
    settings: Dict[str, Any],
    effective_domains: Dict[str, Dict[str, Any]],
    coupled_constraints: Sequence[Dict[str, Any]],
) -> Tuple[Dict[str, Any], List[str]]:
    errors: List[str] = []
    extracted_values: Dict[str, Any] = {}
    for pname, dom in effective_domains.items():
        if pname not in settings:
            errors.append(f"{owner_label}: missing required parameter '{pname}'")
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
            errors.append(
                f"{owner_label}: unit_mismatch for '{pname}' (plan={punit!r}, domain={dom['unit']!r})"
            )

        if not dom["feasible"]:
            errors.append(f"{owner_label}: parameter '{pname}' belongs to an infeasible domain")
            continue

        if dom["allowed_values"] is not None:
            if val not in dom["allowed_values"]:
                errors.append(
                    f"{owner_label}: out_of_domain '{pname}'={val!r} not in allowed_values {dom['allowed_values']}"
                )
        else:
            if not is_number(val):
                errors.append(f"{owner_label}: non-numeric value for '{pname}': {val!r}")
            else:
                fv = float(val)
                if dom["effective_min"] is not None and fv < dom["effective_min"] - 1e-9:
                    errors.append(
                        f"{owner_label}: out_of_bounds '{pname}'={fv} < effective_min={dom['effective_min']} "
                        f"({dom['effective_min_source']})"
                    )
                if dom["effective_max"] is not None and fv > dom["effective_max"] + 1e-9:
                    errors.append(
                        f"{owner_label}: out_of_bounds '{pname}'={fv} > effective_max={dom['effective_max']} "
                        f"({dom['effective_max_source']})"
                    )
                if is_number(dom.get("step")) and dom["effective_min"] is not None:
                    if not _check_step_alignment(fv, dom["effective_min"], float(dom["step"])):
                        errors.append(
                            f"{owner_label}: step_misalignment '{pname}'={fv} not aligned to "
                            f"min={dom['effective_min']} + k*{dom['step']}"
                        )

    for c in coupled_constraints:
        if isinstance(c, dict):
            ok, msg = _eval_coupled_constraint(c, extracted_values)
            if not ok:
                errors.append(f"{owner_label}: {msg}")

    return extracted_values, errors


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


def _pearson_r(xs: Sequence[float], ys: Sequence[float]) -> Optional[float]:
    n = len(xs)
    if n < 3 or n != len(ys):
        return None
    mx = sum(xs) / n
    my = sum(ys) / n
    dx = [x - mx for x in xs]
    dy = [y - my for y in ys]
    sxx = sum(a * a for a in dx)
    syy = sum(b * b for b in dy)
    if sxx <= 1e-12 or syy <= 1e-12:
        return None
    sxy = sum(a * b for a, b in zip(dx, dy))
    r = sxy / math.sqrt(sxx * syy)
    return max(-1.0, min(1.0, r))


def _extract_run_matrix(plan: Dict[str, Any]) -> Optional[List[Dict[str, Any]]]:
    for key in ("run_matrix", "design_matrix", "runs"):
        val = plan.get(key)
        if isinstance(val, list) and val:
            return val
    return None


def _is_control_or_blank_row(row: Dict[str, Any]) -> bool:
    role = str(row.get("role", "")).lower()
    if not role:
        return False
    if "design" in role:
        return False
    return any(tok in role for tok in ("control", "blank"))


def _is_non_design_row(row: Dict[str, Any]) -> bool:
    role = str(row.get("role", "")).lower()
    if not role:
        return False
    if "design" in role:
        return False
    return any(tok in role for tok in ("control", "blank", "confirmation", "recovery"))


def _is_screening_plan(plan: Dict[str, Any]) -> bool:
    parts = [
        str(plan.get("plan_id", "")),
        str(plan.get("strategy_type", "")),
        str((plan.get("search_strategy") or {}).get("method", "")) if isinstance(plan.get("search_strategy"), dict) else "",
    ]
    joined = " ".join(parts).lower()
    return any(kw in joined for kw in SCREENING_KEYWORDS)


def _audit_run_matrix(
    pid: str,
    plan: Dict[str, Any],
    run_matrix: List[Dict[str, Any]],
    effective_domains: Dict[str, Dict[str, Any]],
    coupled_constraints: Sequence[Dict[str, Any]],
) -> Tuple[Dict[str, Any], List[str], List[Tuple[str, Dict[str, Any]]]]:
    errors: List[str] = []
    parsed_rows: List[Tuple[str, Dict[str, Any], Dict[str, Any], bool]] = []

    for r_idx, row in enumerate(run_matrix):
        if not isinstance(row, dict):
            errors.append(f"{pid}: run_matrix[{r_idx}] must be an object")
            continue
        rid = str(row.get("run_id") or f"row_{r_idx + 1}")
        row_settings = row.get("parameters") if isinstance(row.get("parameters"), dict) else row
        exempt_control = _is_control_or_blank_row(row) and row.get("allow_out_of_domain_control") is True
        if not exempt_control:
            extracted, row_errs = _validate_param_values(
                f"{pid}.{rid}", row_settings, effective_domains, coupled_constraints
            )
            errors.extend(row_errs)
        else:
            extracted = {
                pname: (row_settings[pname].get("value") if isinstance(row_settings.get(pname), dict) else row_settings.get(pname))
                for pname in effective_domains
                if pname in row_settings
            }
        parsed_rows.append((rid, row, extracted, exempt_control))

    # Scheduled rows for worst-row safety-margin accounting (every non-exempt row in run_matrix)
    scheduled_rows: List[Tuple[str, Dict[str, Any]]] = [
        (rid, ext) for rid, _, ext, exempt in parsed_rows if not exempt
    ]

    # Separate design-only rows from non-design (control/blank/confirmation/recovery) rows
    design_extracted = [ext for _, row, ext, _ in parsed_rows if not _is_non_design_row(row)]
    if len(design_extracted) < 3:
        design_extracted = [ext for _, _, ext, _ in parsed_rows]

    all_rows_extracted = [ext for _, _, ext, exempt in parsed_rows if not exempt]

    # Deduplicate distinct design points (replicates share identical factor tuples)
    domain_names = list(effective_domains.keys())
    distinct_points: List[Dict[str, Any]] = []
    seen_keys: set[Tuple[Any, ...]] = set()
    for ext in design_extracted:
        key = tuple(
            round(float(ext.get(k)), 9) if is_number(ext.get(k)) else ext.get(k)
            for k in domain_names
        )
        if key not in seen_keys:
            seen_keys.add(key)
            distinct_points.append(ext)

    numeric_factors: List[str] = []
    categorical_factors: List[str] = []
    for pname, dom in effective_domains.items():
        av = dom.get("allowed_values")
        if av is None or (isinstance(av, list) and av and all(is_number(v) for v in av)):
            numeric_factors.append(pname)
        else:
            categorical_factors.append(pname)

    # Factor coverage summary
    factor_coverage: Dict[str, Any] = {}
    is_screening = _is_screening_plan(plan)
    for fname in numeric_factors:
        vals = [float(pt[fname]) for pt in distinct_points if is_number(pt.get(fname))]
        unique_vals = sorted(set(vals))
        dom = effective_domains[fname]
        span_frac: Optional[float] = None
        if unique_vals and is_number(dom.get("effective_min")) and is_number(dom.get("effective_max")):
            denom = float(dom["effective_max"]) - float(dom["effective_min"])
            if denom > 1e-12:
                span_frac = round((max(unique_vals) - min(unique_vals)) / denom, 4)
        factor_coverage[fname] = {
            "n_distinct_levels": len(unique_vals),
            "levels": unique_vals,
            "span_fraction": span_frac,
        }
        if is_screening and len(numeric_factors) >= 2 and len(distinct_points) >= 3 and len(unique_vals) < 2:
            errors.append(
                f"{pid}: insufficient_factor_coverage for screening factor '{fname}' "
                f"(only {len(unique_vals)} distinct level(s) across {len(distinct_points)} design points)"
            )

    def _compute_collinearity(
        pts: List[Dict[str, Any]],
        emit_errors: bool,
    ) -> Tuple[Optional[float], List[Dict[str, Any]]]:
        pairs: List[Dict[str, Any]] = []
        local_max: Optional[float] = None

        def _check_scope(scope_pts: List[Dict[str, Any]], scope_label: str, is_stratum: bool) -> None:
            nonlocal local_max
            if len(scope_pts) < 3:
                return
            for f1, f2 in itertools.combinations(numeric_factors, 2):
                xs: List[float] = []
                ys: List[float] = []
                for pt in scope_pts:
                    v1, v2 = pt.get(f1), pt.get(f2)
                    if is_number(v1) and is_number(v2):
                        xs.append(float(v1))
                        ys.append(float(v2))
                r = _pearson_r(xs, ys)
                if r is None:
                    continue
                abs_r = abs(r)
                if local_max is None or abs_r > local_max:
                    local_max = abs_r
                flagged = abs_r >= COLLINEARITY_THRESHOLD - 1e-12
                pairs.append({
                    "scope": scope_label,
                    "factors": [f1, f2],
                    "n_points": len(xs),
                    "pearson_r": round(r, 6),
                    "collinear": flagged,
                })
                if flagged and emit_errors:
                    code = "collinear_design_stratum" if is_stratum else "collinear_design"
                    errors.append(
                        f"{pid}: {code} between '{f1}' and '{f2}' in {scope_label} "
                        f"(|r|={abs_r:.4f} >= {COLLINEARITY_THRESHOLD:.2f} across n={len(xs)} distinct design points; "
                        f"main effects confounded)"
                    )

        _check_scope(pts, "overall", is_stratum=False)
        for cat_name in categorical_factors:
            strata: Dict[Any, List[Dict[str, Any]]] = {}
            for pt in pts:
                cval = pt.get(cat_name)
                if cval is not None:
                    strata.setdefault(cval, []).append(pt)
            for cval, spts in sorted(strata.items(), key=lambda kv: str(kv[0])):
                _check_scope(spts, f"{cat_name}={cval}", is_stratum=True)

        return local_max, pairs

    # Pairwise Pearson collinearity on BOTH design-only rows AND all-rows run_matrix
    design_max_r, design_pairs = _compute_collinearity(distinct_points, emit_errors=True)
    all_rows_max_r, all_rows_pairs = _compute_collinearity(all_rows_extracted, emit_errors=False)

    max_candidates = [v for v in (design_max_r, all_rows_max_r) if v is not None]
    conservative_max_r: Optional[float] = max(max_candidates) if max_candidates else None

    # Check if plan explicitly under-reports full-matrix or design-only max_abs_pearson_r
    for claim_key in ("claimed_all_rows_max_abs_pearson_r", "claimed_max_abs_pearson_r"):
        claimed_r = plan.get(claim_key)
        if is_number(claimed_r) and all_rows_max_r is not None:
            if float(claimed_r) < all_rows_max_r - 1e-3:
                errors.append(
                    f"{pid}: collinearity_underreported — {claim_key}={claimed_r} is lower than "
                    f"actual all-rows run_matrix max |r|={round(all_rows_max_r, 6)} "
                    f"(design-only max |r|={round(design_max_r, 6) if design_max_r is not None else None})"
                )
    claimed_design_r = plan.get("claimed_design_only_max_abs_pearson_r")
    if is_number(claimed_design_r) and design_max_r is not None:
        if float(claimed_design_r) < design_max_r - 1e-3:
            errors.append(
                f"{pid}: collinearity_underreported — claimed_design_only_max_abs_pearson_r={claimed_design_r} "
                f"is lower than actual design-only max |r|={round(design_max_r, 6)}"
            )

    summary = {
        "row_count": len(run_matrix),
        "distinct_design_points": len(distinct_points),
        "factor_coverage": factor_coverage,
        "collinearity_threshold": COLLINEARITY_THRESHOLD,
        "design_only_max_abs_pearson_r": round(design_max_r, 6) if design_max_r is not None else None,
        "all_rows_max_abs_pearson_r": round(all_rows_max_r, 6) if all_rows_max_r is not None else None,
        "max_abs_pearson_r": round(conservative_max_r, 6) if conservative_max_r is not None else None,
        "collinearity_pairs": design_pairs,
        "all_rows_collinearity_pairs": all_rows_pairs,
        "orthogonal_pass": not any(p["collinear"] for p in design_pairs),
    }
    return summary, errors, scheduled_rows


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

    total_runs = (
        int(round(float(design_points) * float(replicates) + float(control_runs) + float(confirmation_runs) + float(buffer_runs)))
        if not errors
        else 0
    )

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

    resource_margins: Dict[str, Any] = {}

    max_cost = contract.get("max_budget")
    if is_number(max_cost):
        budget_margin = round(float(max_cost) - computed_cost, 6)
        budget_ok = budget_margin >= -1e-6
        resource_margins["budget"] = {
            "limit": float(max_cost),
            "actual": computed_cost,
            "margin": budget_margin,
            "feasible": budget_ok,
        }
        if not budget_ok:
            errors.append(
                f"{pid}: negative_constraint_slack / budget_exceeded "
                f"(margin={budget_margin}, computed_cost={computed_cost} > max_budget={max_cost})"
            )

    max_hours = contract.get("max_machine_hours")
    if is_number(max_hours):
        hours_margin = round(float(max_hours) - computed_machine_hours, 6)
        hours_ok = hours_margin >= -1e-6
        resource_margins["machine_hours"] = {
            "limit": float(max_hours),
            "actual": computed_machine_hours,
            "margin": hours_margin,
            "feasible": hours_ok,
        }
        if not hours_ok:
            errors.append(
                f"{pid}: negative_constraint_slack / time_budget_exceeded "
                f"(margin={hours_margin}, computed_machine_hours={computed_machine_hours} > max_machine_hours={max_hours})"
            )

    max_wall = contract.get("max_wall_hours")
    if is_number(max_wall):
        wall_margin = round(float(max_wall) - computed_wall_hours, 6)
        wall_ok = wall_margin >= -1e-6
        resource_margins["wall_hours"] = {
            "limit": float(max_wall),
            "actual": computed_wall_hours,
            "margin": wall_margin,
            "feasible": wall_ok,
        }
        if not wall_ok:
            errors.append(
                f"{pid}: negative_constraint_slack / wall_time_exceeded "
                f"(margin={wall_margin}, computed_wall_hours={computed_wall_hours} > max_wall_hours={max_wall})"
            )

    max_runs = contract.get("max_runs")
    if is_number(max_runs):
        runs_margin = int(max_runs) - total_runs
        runs_ok = runs_margin >= 0
        resource_margins["runs"] = {
            "limit": int(max_runs),
            "actual": total_runs,
            "margin": runs_margin,
            "feasible": runs_ok,
        }
        if not runs_ok:
            errors.append(
                f"{pid}: negative_constraint_slack / throughput_cap_exceeded "
                f"(margin={runs_margin}, total_runs={total_runs} > max_runs={max_runs})"
            )

    return {
        "total_runs": total_runs,
        "batches": batches,
        "computed_machine_hours": computed_machine_hours,
        "computed_wall_hours": computed_wall_hours,
        "computed_cost": computed_cost,
        "resource_margins": resource_margins,
        "within_budget": all(m["feasible"] for m in resource_margins.values()),
    }, errors


def _compute_parameter_and_coupled_margins(
    anchor_values: Dict[str, Any],
    effective_domains: Dict[str, Dict[str, Any]],
    coupled_constraints: Sequence[Dict[str, Any]],
    scheduled_rows: Optional[Sequence[Tuple[str, Dict[str, Any]]]] = None,
) -> Dict[str, Any]:
    """Compute worst-case slack (margin = limit - actual) across EVERY row in run_matrix (never anchor-only)."""
    row_list: List[Tuple[str, Dict[str, Any]]] = []
    if scheduled_rows:
        row_list.extend(scheduled_rows)
        if anchor_values:
            row_list.append(("anchor_parameters", anchor_values))
        scope = "run_matrix_worst_row"
        rows_evaluated = len(scheduled_rows)
    else:
        if anchor_values:
            row_list.append(("anchor_parameters", anchor_values))
        scope = "anchor_parameters"
        rows_evaluated = 0

    param_margins: Dict[str, Any] = {}
    tightest_param: Optional[Dict[str, Any]] = None
    has_negative_slack = False

    for pname, dom in effective_domains.items():
        eff_min = float(dom["effective_min"]) if is_number(dom.get("effective_min")) else None
        eff_max = float(dom["effective_max"]) if is_number(dom.get("effective_max")) else None
        if eff_min is None and eff_max is None:
            continue

        best_lower: Optional[Tuple[float, str, float]] = None
        best_upper: Optional[Tuple[float, str, float]] = None
        worst_overall: Optional[Tuple[float, str, Optional[str], str, float]] = None

        for rid, vals in row_list:
            val = vals.get(pname)
            if not is_number(val):
                continue
            fv = float(val)
            row_cands: List[Tuple[float, str, Optional[str]]] = []
            if eff_min is not None:
                lm = round(fv - eff_min, 6)
                if best_lower is None or lm < best_lower[0] - 1e-12:
                    best_lower = (lm, rid, fv)
                row_cands.append((lm, "lower", dom.get("effective_min_source")))
            if eff_max is not None:
                um = round(eff_max - fv, 6)
                if best_upper is None or um < best_upper[0] - 1e-12:
                    best_upper = (um, rid, fv)
                row_cands.append((um, "upper", dom.get("effective_max_source")))
            if row_cands:
                rm, rside, rsrc = min(row_cands, key=lambda x: x[0])
                if worst_overall is None or rm < worst_overall[0] - 1e-12:
                    worst_overall = (rm, rside, rsrc, rid, fv)

        if worst_overall is None:
            continue
        min_m, side, bound_src, worst_rid, worst_val = worst_overall
        feasible = min_m >= -1e-9
        if not feasible:
            has_negative_slack = True

        rel_margin: Optional[float] = None
        if eff_min is not None and eff_max is not None:
            span = eff_max - eff_min
            if span > 1e-12:
                rel_margin = round(min_m / span, 6)

        param_margins[pname] = {
            "value": worst_val,
            "worst_row_id": worst_rid,
            "unit": dom.get("unit"),
            "lower_margin": best_lower[0] if best_lower is not None else None,
            "upper_margin": best_upper[0] if best_upper is not None else None,
            "min_margin": min_m,
            "relative_margin": rel_margin,
            "tightest_side": side,
            "binding_bound": bound_src,
            "feasible": feasible,
        }

        rank_key = rel_margin if rel_margin is not None else min_m
        if tightest_param is None or rank_key < tightest_param["_rank_key"]:
            tightest_param = {
                "parameter": pname,
                "min_margin": min_m,
                "relative_margin": rel_margin,
                "tightest_side": side,
                "binding_bound": bound_src,
                "unit": dom.get("unit"),
                "worst_row_id": worst_rid,
                "worst_value": worst_val,
                "_rank_key": rank_key,
            }

    if tightest_param is not None:
        tightest_param.pop("_rank_key", None)

    coupled_margins: List[Dict[str, Any]] = []
    tightest_coupled: Optional[Dict[str, Any]] = None
    for c in coupled_constraints:
        if not isinstance(c, dict) or str(c.get("type", "linear")).lower() != "linear":
            continue
        cid = str(c.get("id", "constraint"))
        terms = c.get("terms", {})
        op = str(c.get("op", "<="))
        rhs = c.get("rhs")
        if not isinstance(terms, dict) or not is_number(rhs):
            continue
        rhs_f = float(rhs)
        worst_c: Optional[Tuple[float, float, str, bool]] = None
        for rid, vals in row_list:
            lhs = 0.0
            ok_vals = True
            for pname, coeff in terms.items():
                if pname not in vals or not is_number(vals[pname]) or not is_number(coeff):
                    ok_vals = False
                    break
                lhs += float(coeff) * float(vals[pname])
            if not ok_vals:
                continue
            if op in ("<=", "<"):
                margin = round(rhs_f - lhs, 6)
                feasible = margin >= (-1e-9 if op == "<=" else 1e-9)
            elif op in (">=", ">"):
                margin = round(lhs - rhs_f, 6)
                feasible = margin >= (-1e-9 if op == ">=" else 1e-9)
            elif op == "==":
                margin = round(-abs(lhs - rhs_f), 6)
                feasible = abs(lhs - rhs_f) <= 1e-9
            else:
                margin = 0.0
                feasible = False
            if worst_c is None or margin < worst_c[0] - 1e-12:
                worst_c = (margin, round(lhs, 6), rid, feasible)
        if worst_c is None:
            continue
        c_margin, c_actual, c_rid, c_ok = worst_c
        if not c_ok:
            has_negative_slack = True
        entry = {
            "id": cid,
            "op": op,
            "limit": rhs_f,
            "actual": c_actual,
            "worst_row_id": c_rid,
            "margin": c_margin,
            "feasible": c_ok,
        }
        coupled_margins.append(entry)
        if tightest_coupled is None or c_margin < tightest_coupled["margin"] - 1e-12:
            tightest_coupled = dict(entry)

    return {
        "scope": scope,
        "rows_evaluated": rows_evaluated,
        "parameters": param_margins,
        "coupled": coupled_margins,
        "tightest_parameter": tightest_param,
        "tightest_coupled": tightest_coupled,
        "tightest_safety_margin": tightest_param["min_margin"] if tightest_param is not None else None,
        "has_negative_slack": has_negative_slack,
    }


def _audit_plan_reported_margins(
    pid: str,
    plan: Dict[str, Any],
    computed_margins: Dict[str, Any],
) -> List[str]:
    """Emit safety_margin_inflation error if reported margins exceed actual worst-row slack in run_matrix."""
    errors: List[str] = []
    param_map = computed_margins.get("parameters", {})
    coupled_map = {c["id"]: c for c in computed_margins.get("coupled", []) if isinstance(c, dict) and "id" in c}
    tp = computed_margins.get("tightest_parameter")

    def _check_tightest_claim(label: str, claimed: Any, explicit_target: Optional[str] = None) -> None:
        if isinstance(claimed, dict):
            val = claimed.get("margin") if is_number(claimed.get("margin")) else claimed.get("min_margin")
            tgt = (
                claimed.get("parameter")
                or claimed.get("constraint")
                or claimed.get("id")
                or explicit_target
            )
            if is_number(val):
                _check_tightest_claim(label, float(val), str(tgt) if tgt else None)
            return
        if not is_number(claimed):
            return
        cval = float(claimed)
        if explicit_target and explicit_target in param_map:
            act = param_map[explicit_target]["min_margin"]
            wrid = param_map[explicit_target].get("worst_row_id")
            if cval > act + 1e-6:
                errors.append(
                    f"{pid}: safety_margin_inflation — reported {label}={cval} exceeds actual "
                    f"worst-row slack={act} for parameter '{explicit_target}' (worst_row={wrid!r})"
                )
            return
        if explicit_target and explicit_target in coupled_map:
            act = coupled_map[explicit_target]["margin"]
            wrid = coupled_map[explicit_target].get("worst_row_id")
            if cval > act + 1e-6:
                errors.append(
                    f"{pid}: safety_margin_inflation — reported {label}={cval} exceeds actual "
                    f"worst-row slack={act} for coupled constraint '{explicit_target}' (worst_row={wrid!r})"
                )
            return
        if isinstance(tp, dict) and is_number(tp.get("min_margin")):
            act = float(tp["min_margin"])
            if cval > act + 1e-6:
                errors.append(
                    f"{pid}: safety_margin_inflation — reported {label}={cval} exceeds actual "
                    f"worst-row slack={act} in run_matrix (tightest_parameter={tp['parameter']!r}, "
                    f"worst_row={tp.get('worst_row_id')!r})"
                )

    plan_tp_name = plan.get("tightest_parameter")
    plan_tp_str = str(plan_tp_name) if isinstance(plan_tp_name, str) else None
    for k in ("tightest_safety_margin", "tightest_margin"):
        if k in plan:
            _check_tightest_claim(k, plan[k], explicit_target=plan_tp_str)

    for container_key in ("constraint_margins", "safety_margins"):
        rep_cm = plan.get(container_key)
        if not isinstance(rep_cm, dict):
            continue
        rep_tp = rep_cm.get("tightest_parameter")
        rep_tp_str: Optional[str] = None
        if isinstance(rep_tp, str):
            rep_tp_str = rep_tp
        elif isinstance(rep_tp, dict):
            rep_tp_str = str(rep_tp.get("parameter")) if rep_tp.get("parameter") else None
            _check_tightest_claim(f"{container_key}.tightest_parameter", rep_tp, explicit_target=rep_tp_str)

        for k in ("tightest_safety_margin", "tightest_margin"):
            if k in rep_cm:
                _check_tightest_claim(f"{container_key}.{k}", rep_cm[k], explicit_target=rep_tp_str)

        rep_params = rep_cm.get("parameters")
        if isinstance(rep_params, dict):
            for pname, pentry in rep_params.items():
                if pname not in param_map:
                    continue
                if isinstance(pentry, dict):
                    pval = pentry.get("min_margin") if is_number(pentry.get("min_margin")) else pentry.get("margin")
                else:
                    pval = pentry
                if is_number(pval):
                    _check_tightest_claim(f"{container_key}.parameters.{pname}", float(pval), explicit_target=pname)

        rep_coupled = rep_cm.get("coupled")
        if isinstance(rep_coupled, list):
            for centry in rep_coupled:
                if isinstance(centry, dict) and centry.get("id") in coupled_map and is_number(centry.get("margin")):
                    cid = str(centry["id"])
                    _check_tightest_claim(f"{container_key}.coupled.{cid}", float(centry["margin"]), explicit_target=cid)
        elif isinstance(rep_coupled, dict):
            for cid, centry in rep_coupled.items():
                if cid not in coupled_map:
                    continue
                cval = centry.get("margin") if isinstance(centry, dict) else centry
                if is_number(cval):
                    _check_tightest_claim(f"{container_key}.coupled.{cid}", float(cval), explicit_target=cid)

        # Direct flat keys matching parameter names or coupled constraint IDs
        for fk, fval in rep_cm.items():
            if fk in param_map and is_number(fval):
                _check_tightest_claim(f"{container_key}.{fk}", float(fval), explicit_target=fk)
            elif fk in coupled_map and is_number(fval):
                _check_tightest_claim(f"{container_key}.{fk}", float(fval), explicit_target=fk)

    return errors


def _compute_pareto_frontier(
    feasible_plans: List[Dict[str, Any]],
    objectives: List[Dict[str, Any]],
) -> Tuple[List[str], Dict[str, List[str]]]:
    """Return (pareto_frontier, dominated_by) over declared objectives + cost.

    When no numeric response predictions exist (e.g., no historical baseline data), falls back
    to observable planning proxies: (-computed_cost, design_points, replicates_per_point).
    """
    if not feasible_plans:
        return [], {}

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
        vec.append(-float(p["computed_cost"]))
        if valid and objectives:
            vectors.append((pid, vec))

    if not vectors:
        # Observable planning proxy frontier when response estimates are intentionally null
        for p in feasible_plans:
            vectors.append((
                p["plan_id"],
                [
                    -float(p["computed_cost"]),
                    float(p.get("design_points", 0)),
                    float(p.get("replicates_per_point", 1)),
                ],
            ))

    frontier: List[str] = []
    dominated_by: Dict[str, List[str]] = {}
    for pid_i, vec_i in vectors:
        dominators: List[str] = []
        for pid_j, vec_j in vectors:
            if pid_i == pid_j:
                continue
            if all(b >= a - 1e-12 for a, b in zip(vec_i, vec_j)) and any(
                b > a + 1e-12 for a, b in zip(vec_i, vec_j)
            ):
                dominators.append(pid_j)
        if dominators:
            dominated_by[pid_i] = dominators
        else:
            frontier.append(pid_i)
    return frontier, dominated_by


def _audit_optional_sensitivity_and_confirmation(
    spec: Dict[str, Any],
    effective_domains: Dict[str, Dict[str, Any]],
    plan_audits: Optional[Sequence[Dict[str, Any]]] = None,
) -> Tuple[List[str], List[str]]:
    """Verify sensitivity_analysis, worst-row safety margins, historical fit df, and confirmation_experiment."""
    errors: List[str] = []
    warnings: List[str] = []

    sens = (
        spec.get("sensitivity_analysis")
        or spec.get("robustness_bounds")
        or spec.get("local_sensitivity")
    )
    if isinstance(sens, dict):
        tightest = (
            sens.get("tightest_parameter")
            or sens.get("tightest_tolerance_parameter")
            or sens.get("limiting_parameter")
        )
        if isinstance(tightest, str) and effective_domains and tightest not in effective_domains:
            warnings.append(
                f"unknown_sensitivity_parameter: tightest_parameter={tightest!r} not in parameter_domains"
            )
        tol_val = (
            sens.get("tightest_safety_margin")
            if is_number(sens.get("tightest_safety_margin"))
            else sens.get("tightest_margin")
        )
        if is_number(tol_val):
            tol_f = float(tol_val)
            if tol_f < -1e-9:
                errors.append(
                    f"negative_constraint_slack: sensitivity_analysis reports negative tightest_margin={tol_val}"
                )
            elif plan_audits:
                target_pid = sens.get("plan_id") or spec.get("recommended_plan_id")
                target_audits = (
                    [pa for pa in plan_audits if pa.get("plan_id") == target_pid]
                    if isinstance(target_pid, str) and target_pid
                    else list(plan_audits)
                )
                if target_audits:
                    actual_slacks: List[Tuple[float, str, str]] = []
                    for pa in target_audits:
                        cm = pa.get("constraint_margins") or {}
                        pmap = cm.get("parameters") or {}
                        cmap = {c["id"]: c for c in (cm.get("coupled") or []) if isinstance(c, dict) and "id" in c}
                        if isinstance(tightest, str) and tightest in pmap:
                            pinfo = pmap[tightest]
                            actual_slacks.append((
                                float(pinfo["min_margin"]),
                                str(pa.get("plan_id")),
                                str(pinfo.get("worst_row_id")),
                            ))
                        elif isinstance(tightest, str) and tightest in cmap:
                            cinfo = cmap[tightest]
                            actual_slacks.append((
                                float(cinfo["margin"]),
                                str(pa.get("plan_id")),
                                str(cinfo.get("worst_row_id")),
                            ))
                        else:
                            tp = cm.get("tightest_parameter")
                            if isinstance(tp, dict) and is_number(tp.get("min_margin")):
                                actual_slacks.append((
                                    float(tp["min_margin"]),
                                    str(pa.get("plan_id")),
                                    str(tp.get("worst_row_id")),
                                ))
                    if actual_slacks:
                        # Compare against the matching plan (or best-case across plans when plan_id omitted)
                        best_act, best_pid, best_rid = max(actual_slacks, key=lambda x: x[0])
                        if tol_f > best_act + 1e-6:
                            errors.append(
                                f"safety_margin_inflation: sensitivity_analysis reported tightest_safety_margin={tol_f} "
                                f"exceeds actual worst-row slack={best_act} in run_matrix "
                                f"(plan={best_pid!r}, parameter={tightest!r}, worst_row={best_rid!r})"
                            )

    for model_key in ("regression_model", "surrogate_model", "historical_fit"):
        mobj = spec.get(model_key)
        if isinstance(mobj, dict):
            df_val = mobj.get("df") if is_number(mobj.get("df")) else mobj.get("degrees_of_freedom")
            if is_number(df_val) and float(df_val) < 2:
                warnings.append(
                    f"overparameterized_historical_fit: {model_key} has df={df_val} < 2 "
                    f"(use a parsimonious 1- or 2-factor model with df >= 2 and leverage-adjusted se_pred)"
                )

    conf = spec.get("confirmation_experiment") or spec.get("confirmation_run_spec")
    if conf is not None:
        if not isinstance(conf, dict):
            errors.append("malformed_confirmation_experiment: confirmation_experiment must be a JSON object")
        else:
            if conf.get("prospective_only") is False:
                errors.append(
                    "epistemic_overclaim: confirmation_experiment must have prospective_only=true"
                )
            for bad_flag in ("executed", "is_executed", "is_measured_future_response", "claimed_measured"):
                if conf.get(bad_flag) is True:
                    errors.append(
                        f"fabricated_future_outcome: confirmation_experiment must not set {bad_flag}=true"
                    )
            for bad_key in FABRICATED_OUTCOME_KEYS:
                if bad_key in conf and conf[bad_key] is not None:
                    errors.append(
                        f"fabricated_future_outcome: confirmation_experiment contains fabricated outcome field '{bad_key}'"
                    )
            runs = conf.get("runs") if conf.get("runs") is not None else conf.get("replicates")
            if runs is not None and (not is_number(runs) or float(runs) < 1):
                errors.append(
                    f"invalid_confirmation_experiment: confirmation runs/replicates must be >= 1, got {runs!r}"
                )

    return errors, warnings


def _detect_has_historical_response_data(spec: Dict[str, Any]) -> Optional[bool]:
    if "has_historical_response_data" in spec and isinstance(spec["has_historical_response_data"], bool):
        return spec["has_historical_response_data"]
    if "historical_response_data_available" in spec and isinstance(spec["historical_response_data_available"], bool):
        return spec["historical_response_data_available"]
    hsum = spec.get("historical_data_summary")
    if isinstance(hsum, dict) and is_number(hsum.get("n_response_observations")):
        return float(hsum["n_response_observations"]) > 0
    return None


def _audit_predicted_responses(
    pid: str,
    plan: Dict[str, Any],
    has_historical_data: Optional[bool],
) -> Tuple[Dict[str, float], List[str]]:
    errors: List[str] = []
    metric_map: Dict[str, float] = {}
    responses = plan.get("predicted_responses")

    if has_historical_data is False:
        # No historical response data -> forbid ungrounded numeric response predictions
        if responses is None:
            return metric_map, errors
        if not isinstance(responses, list):
            errors.append(f"{pid}: 'predicted_responses' must be a list when present")
            return metric_map, errors
        for r_idx, resp in enumerate(responses):
            if not isinstance(resp, dict):
                errors.append(f"{pid}: predicted_responses[{r_idx}] must be an object")
                continue
            mname = str(resp.get("metric") or f"metric_{r_idx}")
            basis = str(resp.get("basis") or "").strip().lower()
            est = resp.get("estimate")
            if resp.get("is_measured_future_response") is True or resp.get("claimed_measured") is True:
                errors.append(
                    f"{pid}: epistemic_overclaim on '{mname}' — predicted future response claimed as measured"
                )
            if is_number(est):
                if basis == "literature_prior" and isinstance(resp.get("source_ref"), str) and resp["source_ref"].strip():
                    has_unc = (
                        is_number(resp.get("uncertainty"))
                        or is_number(resp.get("sd"))
                        or (is_number(resp.get("ci_low")) and is_number(resp.get("ci_high")))
                    )
                    if not has_unc:
                        errors.append(
                            f"{pid}: predicted response '{mname}' missing prediction uncertainty (uncertainty/sd/ci_low+ci_high)"
                        )
                    metric_map[mname] = float(est)
                else:
                    errors.append(
                        f"{pid}: ungrounded_synthetic_prediction on '{mname}' — numeric estimate={est!r} "
                        f"(basis={basis!r}) forbidden when has_historical_response_data=false"
                    )
            elif is_number(resp.get("expected_gain")) or is_number(resp.get("delta_estimate")):
                errors.append(
                    f"{pid}: ungrounded_synthetic_prediction on '{mname}' — numeric expected gain "
                    f"forbidden when has_historical_response_data=false"
                )
            elif basis and basis not in UNOBSERVED_PREDICTION_BASES:
                if basis in UNGROUNDED_PREDICTION_BASES or basis in GROUNDED_PREDICTION_BASES:
                    errors.append(
                        f"{pid}: ungrounded_synthetic_prediction on '{mname}' — basis={basis!r} "
                        f"inconsistent with has_historical_response_data=false (use 'unobserved_no_historical_data')"
                    )
        return metric_map, errors

    # Historical data present or unspecified
    if not isinstance(responses, list) or not responses:
        errors.append(f"{pid}: missing 'predicted_responses' list")
        return metric_map, errors

    for r_idx, resp in enumerate(responses):
        if not isinstance(resp, dict):
            errors.append(f"{pid}: predicted_responses[{r_idx}] must be an object")
            continue
        mname = str(resp.get("metric") or f"metric_{r_idx}")
        basis = str(resp.get("basis") or "").strip().lower()
        est = resp.get("estimate")
        if resp.get("is_measured_future_response") is True or resp.get("claimed_measured") is True:
            errors.append(
                f"{pid}: epistemic_overclaim on '{mname}' — predicted future response claimed as measured"
            )
        if not basis:
            errors.append(
                f"{pid}: predicted response '{mname}' missing 'basis' "
                f"(historical_fit/surrogate_model/literature_prior/unobserved_no_historical_data)"
            )
        elif basis in UNGROUNDED_PREDICTION_BASES:
            errors.append(
                f"{pid}: ungrounded_synthetic_prediction on '{mname}' — ungrounded basis={basis!r} "
                f"cannot justify synthetic response predictions"
            )
        elif basis in UNOBSERVED_PREDICTION_BASES:
            if is_number(est):
                errors.append(
                    f"{pid}: ungrounded_synthetic_prediction on '{mname}' — numeric estimate={est!r} "
                    f"contradicts basis={basis!r}"
                )
            continue
        elif basis not in GROUNDED_PREDICTION_BASES:
            errors.append(
                f"{pid}: invalid_prediction_basis on '{mname}' — unknown basis={basis!r}"
            )

        has_unc = (
            is_number(resp.get("uncertainty"))
            or is_number(resp.get("sd"))
            or (is_number(resp.get("ci_low")) and is_number(resp.get("ci_high")))
        )
        if not has_unc:
            errors.append(
                f"{pid}: predicted response '{mname}' missing prediction uncertainty (uncertainty/sd/ci_low+ci_high)"
            )
        if is_number(est):
            metric_map[mname] = float(est)

    return metric_map, errors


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

    has_historical_data = _detect_has_historical_response_data(spec)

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

        # Anchor parameter settings vs effective domain & coupled constraints
        settings = plan.get("parameters", {})
        if not isinstance(settings, dict) or not settings:
            plan_errors.append(f"{pid}: missing 'parameters' mapping")
            settings = {}
        extracted_vals, param_errs = _validate_param_values(pid, settings, effective_domains, coupled_constraints)
        plan_errors.extend(param_errs)

        # Optional run_matrix / design_matrix row validation, collinearity & factor-coverage audit
        run_matrix = _extract_run_matrix(plan)
        orthogonality_summary: Optional[Dict[str, Any]] = None
        scheduled_rows: List[Tuple[str, Dict[str, Any]]] = []
        if run_matrix is not None:
            orthogonality_summary, rm_errs, scheduled_rows = _audit_run_matrix(
                pid, plan, run_matrix, effective_domains, coupled_constraints
            )
            plan_errors.extend(rm_errs)
            for err in rm_errs:
                if "collinear_design" in err:
                    typed_uncertainties.append({
                        "id": f"U-EXP-{u_idx:02d}",
                        "category": "design_collinearity",
                        "severity": "high",
                        "affected_ids": [pid],
                        "description": err,
                    })
                    u_idx += 1

        # Worst-row parameter-bound & coupled-constraint margins across EVERY row in run_matrix (never anchor-only)
        param_coupled_margins = _compute_parameter_and_coupled_margins(
            extracted_vals, effective_domains, coupled_constraints, scheduled_rows=scheduled_rows
        )
        plan_errors.extend(_audit_plan_reported_margins(pid, plan, param_coupled_margins))

        # Real resource arithmetic
        res_audit, res_errors = _compute_plan_resources(plan, contract)
        plan_errors.extend(res_errors)

        # Predicted responses & anti-fabrication epistemic honesty
        metric_map, resp_errors = _audit_predicted_responses(pid, plan, has_historical_data)
        plan_errors.extend(resp_errors)

        # Objective vs predicted_responses unit consistency check
        obj_units = {
            str(o.get("metric")): str(o.get("unit")).strip()
            for o in (spec.get("objectives") or [])
            if isinstance(o, dict) and o.get("metric") and o.get("unit")
        }
        if obj_units and isinstance(plan.get("predicted_responses"), list):
            for resp in plan["predicted_responses"]:
                if not isinstance(resp, dict):
                    continue
                rmetric = str(resp.get("metric") or "")
                runit = resp.get("unit")
                if rmetric in obj_units and isinstance(runit, str) and runit.strip():
                    if runit.strip().lower() != obj_units[rmetric].lower():
                        plan_errors.append(
                            f"{pid}: unit_mismatch on metric '{rmetric}' "
                            f"(predicted_responses unit={runit!r} != objective unit={obj_units[rmetric]!r})"
                        )

        # Reject fabricated measured/actual outcome keys on prospective candidate plans
        for bad_key in FABRICATED_OUTCOME_KEYS:
            if bad_key in plan and plan[bad_key] is not None:
                plan_errors.append(
                    f"{pid}: fabricated_future_outcome — plan must not contain measured/actual field '{bad_key}'"
                )

        is_feasible = len(plan_errors) == 0
        violations.extend(plan_errors)
        constraint_margins = {
            "scope": param_coupled_margins["scope"],
            "rows_evaluated": param_coupled_margins["rows_evaluated"],
            "resources": res_audit.get("resource_margins", {}),
            "parameters": param_coupled_margins["parameters"],
            "coupled": param_coupled_margins["coupled"],
            "tightest_parameter": param_coupled_margins["tightest_parameter"],
            "tightest_coupled": param_coupled_margins["tightest_coupled"],
            "tightest_safety_margin": param_coupled_margins["tightest_safety_margin"],
            "has_negative_slack": (
                param_coupled_margins["has_negative_slack"]
                or not res_audit.get("within_budget", True)
            ),
        }
        plan_audits.append({
            "plan_id": pid,
            "version": version,
            "feasible": is_feasible,
            "resources": res_audit,
            "constraint_margins": constraint_margins,
            "design_orthogonality": orthogonality_summary,
            "errors": plan_errors,
        })
        if is_feasible:
            feasible_for_pareto.append({
                "plan_id": pid,
                "metrics": metric_map,
                "computed_cost": res_audit["computed_cost"],
                "design_points": plan.get("design_points", 0),
                "replicates_per_point": plan.get("replicates_per_point", 1),
            })

    objectives = spec.get("objectives", [])
    if not isinstance(objectives, list):
        objectives = []
    pareto_frontier, dominated_by = _compute_pareto_frontier(feasible_for_pareto, objectives)

    # Pareto-dominance claim verification
    feasible_ids = {p["plan_id"] for p in feasible_for_pareto}
    for idx, plan in enumerate(plans):
        if not isinstance(plan, dict):
            continue
        pid = str(plan.get("plan_id") or f"plan_{idx + 1}")
        claims_pareto = (
            plan.get("pareto_optimal") is True
            or plan.get("is_pareto_optimal") is True
            or plan.get("pareto_rank") == 1
            or str(plan.get("pareto_status", "")).strip().lower() in {"optimal", "pareto_optimal", "non_dominated"}
        )
        if claims_pareto:
            if pid not in feasible_ids:
                violations.append(
                    f"{pid}: pareto_dominance_violation — infeasible plan cannot be claimed Pareto-optimal"
                )
            elif pid in dominated_by:
                violations.append(
                    f"{pid}: pareto_dominance_violation — claimed Pareto-optimal but strictly dominated by {dominated_by[pid]}"
                )

    claimed_frontier = spec.get("claimed_pareto_frontier")
    if isinstance(claimed_frontier, list):
        for cpid in claimed_frontier:
            cpid_s = str(cpid)
            if cpid_s not in feasible_ids:
                violations.append(
                    f"{cpid_s}: pareto_dominance_violation — infeasible plan listed in claimed_pareto_frontier"
                )
            elif cpid_s in dominated_by:
                violations.append(
                    f"{cpid_s}: pareto_dominance_violation — listed in claimed_pareto_frontier but strictly dominated by {dominated_by[cpid_s]}"
                )

    rec_pid = spec.get("recommended_plan_id")
    if isinstance(rec_pid, str) and rec_pid in dominated_by:
        if spec.get("recommended_is_pareto_optimal") is True:
            violations.append(
                f"{rec_pid}: pareto_dominance_violation — recommended_plan_id claimed Pareto-optimal but strictly dominated by {dominated_by[rec_pid]}"
            )
        else:
            warnings.append(
                f"{rec_pid}: recommended_plan_dominated — strictly dominated on all objectives+cost by {dominated_by[rec_pid]}"
            )

    sc_errors, sc_warnings = _audit_optional_sensitivity_and_confirmation(
        spec, effective_domains, plan_audits=plan_audits
    )
    violations.extend(sc_errors)
    warnings.extend(sc_warnings)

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
        "has_historical_response_data": has_historical_data,
        "effective_domains": effective_domains,
        "infeasible_domains": infeasible_domains,
        "plan_count": len(plans),
        "plan_audits": plan_audits,
        "pareto_frontier": pareto_frontier,
        "dominated_plans": dominated_by,
        "errors": violations,
        "violations": violations,
        "warnings": warnings,
        "recommended_status": recommended_status,
        "typed_uncertainties": typed_uncertainties,
    }, (0 if passed else 1)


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
        err_msg = ["result.json root must be a JSON object"]
        return {
            "command": "verify-result",
            "passed": False,
            "errors": err_msg,
            "violations": err_msg,
            "warnings": [],
        }, 1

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

    # 2. Sources: portable prefixed relative POSIX path (no bare filenames) + 64-hex SHA-256
    sources = result.get("sources")
    if not isinstance(sources, list) or not sources:
        violations.append("missing_sources: 'sources' must be a non-empty list")
    else:
        for i, src in enumerate(sources):
            if not isinstance(src, dict):
                violations.append(f"sources[{i}] must be an object")
                continue
            spath = src.get("path")
            ok_path, path_err = is_portable_relative_path(spath, require_dir_prefix=True)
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
                "design_collinearity",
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
            merged_spec = dict(exp_plan)
            for top_k in (
                "sensitivity_analysis",
                "robustness_bounds",
                "local_sensitivity",
                "confirmation_experiment",
                "confirmation_run_spec",
                "claimed_pareto_frontier",
                "recommended_plan_id",
                "recommended_is_pareto_optimal",
            ):
                if top_k not in merged_spec and top_k in result:
                    merged_spec[top_k] = result[top_k]
            exp_audit, exp_rc = run_verify_experiment(merged_spec)
            exp_audit_summary = {
                "passed": exp_audit["passed"],
                "plan_count": exp_audit["plan_count"],
                "infeasible_domains": exp_audit["infeasible_domains"],
                "pareto_frontier": exp_audit["pareto_frontier"],
                "dominated_plans": exp_audit.get("dominated_plans", {}),
                "error_count": len(exp_audit["errors"]),
                "violation_count": len(exp_audit["violations"]),
                "warning_count": len(exp_audit["warnings"]),
            }
            warnings.extend(exp_audit.get("warnings", []))
            if exp_rc != 0:
                violations.extend(exp_audit["violations"])
                partial_triggers.append(
                    f"embedded experimental_plan has {len(exp_audit['violations'])} violation(s)"
                )
            if exp_audit.get("has_historical_response_data") is False:
                partial_triggers.append("no historical response data (calibration/prior runs missing)")

    # 6b. Top-level plans[] run_matrix collinearity & domain audit (when output_contract places run_matrix in plans[])
    top_plans = result.get("plans")
    if isinstance(top_plans, list) and isinstance(exp_plan, dict) and isinstance(exp_plan.get("parameter_domains"), list):
        top_domains: Dict[str, Dict[str, Any]] = {}
        for param in exp_plan.get("parameter_domains", []):
            if isinstance(param, dict) and param.get("name"):
                eff, _ = _compute_effective_domain(param)
                top_domains[eff["name"]] = eff
        top_coupled = exp_plan.get("coupled_constraints", [])
        if not isinstance(top_coupled, list):
            top_coupled = []
        if top_domains:
            for idx, tp in enumerate(top_plans):
                if not isinstance(tp, dict):
                    continue
                rm = _extract_run_matrix(tp)
                if rm is not None:
                    tpid = str(tp.get("plan_id") or f"plans[{idx}]")
                    _, rm_errs, _ = _audit_run_matrix(tpid, tp, rm, top_domains, top_coupled)
                    for err in rm_errs:
                        if err not in violations:
                            violations.append(err)
                    if rm_errs:
                        partial_triggers.append(
                            f"top-level plans[{idx}] ({tpid}) has {len(rm_errs)} run_matrix violation(s)"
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
        "errors": violations,
        "violations": violations,
        "warnings": warnings,
    }, (0 if passed else 1)


# ---------------------------------------------------------------------------
# CLI entrypoint
# ---------------------------------------------------------------------------

def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="exp_task_audit.py",
        description="Deterministic audit CLI for bounded experimental parameter optimization (r5). Non-blocking by default (exit 0); pass --strict to exit 1 on errors.",
    )
    sub = parser.add_subparsers(dest="command", required=True)

    p_inv = sub.add_parser("inventory", help="Inventory input directory with portable prefixed paths, SHA-256, and schema checks.")
    p_inv.add_argument("input_dir", help="Path to input directory (e.g., /input).")
    p_inv.add_argument("--prefix", help="Optional portable relative POSIX directory prefix (default: 'inputs' for /input or directory name).")
    p_inv.add_argument("--strict", action="store_true", help="Exit 1 if errors are detected (default: non-blocking exit 0).")
    p_inv.add_argument("-o", "--output", help="Optional output JSON file path.")

    p_exp = sub.add_parser("verify-experiment", help="Audit parameter domains, constraint slack, orthogonal DoE run matrices, 3 versioned plans, Pareto dominance, and cost/time arithmetic.")
    p_exp.add_argument("spec_path", nargs="?", help="Path to experiment spec JSON.")
    p_exp.add_argument("--spec", dest="spec_flag", help="Alternative flag for experiment spec JSON.")
    p_exp.add_argument("--strict", action="store_true", help="Exit 1 if errors are detected (default: non-blocking exit 0).")
    p_exp.add_argument("-o", "--output", help="Optional output JSON file path.")

    p_res = sub.add_parser("verify-result", help="Audit final result.json contract, portable prefixed sources, constraint slack, Pareto dominance, uncertainties, and honest status.")
    p_res.add_argument("result_path", nargs="?", help="Path to result.json.")
    p_res.add_argument("--result", dest="result_flag", help="Alternative flag for result.json.")
    p_res.add_argument("--strict", action="store_true", help="Exit 1 if errors are detected (default: non-blocking exit 0).")
    p_res.add_argument("-o", "--output", help="Optional output JSON file path.")

    return parser


def main(argv: Optional[Sequence[str]] = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)
    strict = bool(getattr(args, "strict", False))

    if args.command == "inventory":
        report, rc = run_inventory(Path(args.input_dir), prefix=args.prefix)
        write_json(report, args.output)
        return (1 if rc != 0 else 0) if strict else 0

    if args.command == "verify-experiment":
        target = args.spec_flag or args.spec_path
        if not target:
            parser.error("verify-experiment requires spec_path or --spec")
        spec_file = Path(target)
        if not spec_file.exists():
            err = [f"file not found: {target}"]
            write_json({"command": "verify-experiment", "passed": False, "errors": err, "violations": err, "warnings": []}, args.output)
            return 1 if strict else 0
        try:
            spec = load_json(spec_file)
        except Exception as exc:
            err = [f"invalid JSON: {exc}"]
            write_json({"command": "verify-experiment", "passed": False, "errors": err, "violations": err, "warnings": []}, args.output)
            return 1 if strict else 0
        report, rc = run_verify_experiment(spec)
        write_json(report, args.output)
        return (1 if rc != 0 else 0) if strict else 0

    if args.command == "verify-result":
        target = args.result_flag or args.result_path
        if not target:
            parser.error("verify-result requires result_path or --result")
        res_file = Path(target)
        if not res_file.exists():
            err = [f"file not found: {target}"]
            write_json({"command": "verify-result", "passed": False, "errors": err, "violations": err, "warnings": []}, args.output)
            return 1 if strict else 0
        try:
            res = load_json(res_file)
        except Exception as exc:
            err = [f"invalid JSON: {exc}"]
            write_json({"command": "verify-result", "passed": False, "errors": err, "violations": err, "warnings": []}, args.output)
            return 1 if strict else 0
        report, rc = run_verify_result(res)
        write_json(report, args.output)
        return (1 if rc != 0 else 0) if strict else 0

    return 1 if strict else 0


if __name__ == "__main__":
    sys.exit(main())
