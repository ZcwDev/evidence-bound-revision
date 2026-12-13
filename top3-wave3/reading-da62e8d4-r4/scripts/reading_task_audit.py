#!/usr/bin/env python3
"""Ultra-lean single-pass deterministic audit CLI for challenge-da62e8d4 (R4).

Pure Python 3.9+ standard library implementation with one unified `audit` command.
Non-blocking by default (exits 0 with structured JSON report); pass `--strict` to
promote style advisories to errors and exit 1 on any error.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import math
import re
import sys
from pathlib import Path
from typing import Any

ALLOWED_STATUS = {"complete", "partial", "insufficient_evidence", "failed"}
ALLOWED_VERDICTS = {
    "reproducible",
    "partially_reproducible",
    "not_reproducible",
    "insufficient_evidence",
}
ALLOWED_PARAM_PROVENANCE = {
    "paper_explicit",
    "assumed",
    "code_default",
    "code_inferred",
    "missing_underspecified",
    "self_configured",
}
ALLOWED_CLASSIFICATIONS = {
    "reproduced_within_tolerance",
    "discrepancy_detected",
    "blocked_missing_spec",
}
ALLOWED_CAUSE_CATEGORIES = {
    "environment",
    "data_or_split",
    "implementation",
    "parameter_conflict",
    "paper_underspecification",
    "synthetic_proxy_scope",
    "undetermined_multi_factor",
}
ALLOWED_CONFIDENCE = {"verified_direct", "plausible_unverified", "undetermined"}
BLOCKING_UNCERTAINTY_CATEGORIES = {
    "missing_source",
    "unreadable_source",
    "missing_code",
    "missing_data",
    "missing_hyperparameter",
    "missing_seed",
    "cross_source_conflict",
    "parameter_conflict",
    "metric_discrepancy",
    "synthetic_proxy_scope",
    "paper_underspecification",
    "execution_error",
    "assumed_parameter",
}
CONFLICT_CATEGORIES = {"cross_source_conflict", "parameter_conflict"}
NON_PRESENT_SOURCE_STATUS = {"missing", "unreadable", "external_unavailable"}

HEX64_RE = re.compile(r"^[0-9a-f]{64}$")
LINE_RANGE_RE = re.compile(r"^L?(\d+)(?:-L?(\d+))?$")
NUMERIC_STR_RE = re.compile(r"^[+-]?(?:\d+(?:\.\d*)?|\.\d+)(?:[eE][+-]?\d+)?%?$")
PLACEHOLDER_RE = re.compile(r"(?<![A-Za-z0-9])(?:TBD|TODO|FIXME|PLACEHOLDER)(?![A-Za-z0-9])", re.IGNORECASE)
OVERCLAIM_RE = re.compile(
    r"\b(?:proves?\s+that|definitely\s+caused\s+by|solely\s+caused\s+by|certainly\s+caused\s+by)\b",
    re.IGNORECASE,
)
BLOCKING_TEXT_RE = re.compile(
    r"\b(?:missing|unreadable|unavailable|conflict|synthetic|proxy|assumed|underspecified|blocked|failed|discrepancy|out[- ]of[- ]tolerance)\b",
    re.IGNORECASE,
)


def is_num(val: Any) -> bool:
    return isinstance(val, (int, float)) and not isinstance(val, bool) and math.isfinite(val)


def is_stringified_num(val: Any) -> bool:
    return isinstance(val, str) and bool(NUMERIC_STR_RE.match(val.strip()))


def sha256_file(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as f:
        for chunk in iter(lambda: f.read(65536), b""):
            h.update(chunk)
    return h.hexdigest()


def scan_placeholders(obj: Any, prefix: str, errors: list[str]) -> None:
    if isinstance(obj, str):
        if PLACEHOLDER_RE.search(obj):
            errors.append(f"Placeholder token found at {prefix}: {obj[:80]!r}")
    elif isinstance(obj, dict):
        for k, v in obj.items():
            scan_placeholders(v, f"{prefix}.{k}", errors)
    elif isinstance(obj, list):
        for i, v in enumerate(obj):
            scan_placeholders(v, f"{prefix}[{i}]", errors)


def resolve_source_path(raw_path: str, sources_dir: Path) -> Path:
    p = raw_path.strip()
    if p.startswith("/input/"):
        rel = p[len("/input/"):]
        cand = sources_dir / rel
        if cand.exists():
            return cand
    if p.startswith("/"):
        return Path(p)
    return sources_dir / p


def normalize_metric_key(name: str) -> str:
    return re.sub(r"[^a-z0-9]+", "_", name.strip().lower()).strip("_")


def extract_json_from_stdout(stdout: str) -> dict[str, Any] | None:
    text = stdout.strip()
    if not text:
        return None
    try:
        parsed = json.loads(text)
        if isinstance(parsed, dict):
            return parsed
    except json.JSONDecodeError:
        pass
    # Try last JSON object block
    start = text.rfind("{")
    end = text.rfind("}")
    if start != -1 and end > start:
        try:
            parsed = json.loads(text[start : end + 1])
            if isinstance(parsed, dict):
                return parsed
        except json.JSONDecodeError:
            pass
    return None


def match_logged_output(metric_name: str, logged_outputs: dict[str, Any]) -> tuple[str, float] | None:
    norm_metric = normalize_metric_key(metric_name)
    for k, v in logged_outputs.items():
        if not is_num(v):
            continue
        nk = normalize_metric_key(str(k))
        if nk == norm_metric or (len(nk) >= 2 and (norm_metric.endswith("_" + nk) or norm_metric == nk)):
            return str(k), float(v)
    return None


def verify_quote_in_file(file_path: Path, quote: str, lines_spec: str | None) -> tuple[bool, str]:
    try:
        content_lines = file_path.read_text(encoding="utf-8", errors="replace").splitlines()
    except OSError as exc:
        return False, f"unable to read file: {exc}"
    if lines_spec:
        m = LINE_RANGE_RE.match(lines_spec.strip())
        if not m:
            return False, f"invalid lines format {lines_spec!r}"
        start = int(m.group(1))
        end = int(m.group(2) or start)
        if start < 1 or end < start or end > len(content_lines):
            return False, f"lines {lines_spec} out of bounds (1..{len(content_lines)})"
        window = "\n".join(content_lines[start - 1 : end])
        if quote.strip() in window:
            return True, ""
        return False, f"quote not found in lines {lines_spec}"
    full_text = "\n".join(content_lines)
    if quote.strip() in full_text:
        return True, ""
    return False, "quote not found in source file"


def audit_result(data: Any, sources_dir: Path | None, strict: bool) -> dict[str, Any]:
    errors: list[str] = []
    warnings: list[str] = []

    def advisory(msg: str) -> None:
        if strict:
            errors.append(msg)
        else:
            warnings.append(msg)

    if not isinstance(data, dict):
        return {
            "command": "audit",
            "ok": False,
            "strict": strict,
            "summary": {"error_count": 1, "warning_count": 0},
            "errors": ["Top-level result.json must be a JSON object."],
            "warnings": [],
        }

    scan_placeholders(data, "root", errors)

    case_id = data.get("case_id")
    if not isinstance(case_id, str) or not case_id.strip():
        errors.append("Missing or empty required string field: case_id.")

    status = data.get("status")
    if status not in ALLOWED_STATUS:
        errors.append(f"Invalid or missing status {status!r}; expected one of {sorted(ALLOWED_STATUS)}.")

    verdict = data.get("reproduction_verdict")
    if verdict is not None and verdict not in ALLOWED_VERDICTS:
        errors.append(f"Invalid reproduction_verdict {verdict!r}; expected one of {sorted(ALLOWED_VERDICTS)}.")

    # 1. Sources & SHA-256
    sources = data.get("sources")
    source_paths: dict[str, Path] = {}
    has_non_present_source = False
    if isinstance(sources, list):
        for idx, src in enumerate(sources):
            if isinstance(src, str):
                advisory(f"sources[{idx}] is a plain string; structured object with status/sha256 preferred.")
                continue
            if not isinstance(src, dict):
                errors.append(f"sources[{idx}] must be an object or string.")
                continue
            sid = src.get("id")
            s_status = src.get("status", "present")
            s_path = src.get("path")
            if s_status in NON_PRESENT_SOURCE_STATUS:
                has_non_present_source = True
            elif s_status == "present" and isinstance(s_path, str) and sources_dir is not None:
                resolved = resolve_source_path(s_path, sources_dir)
                if not resolved.exists():
                    errors.append(f"sources[{idx}] ({sid or s_path}) marked present but file not found: {resolved}")
                else:
                    if isinstance(sid, str):
                        source_paths[sid] = resolved
                    declared_sha = src.get("sha256")
                    if declared_sha is not None:
                        if not isinstance(declared_sha, str) or not HEX64_RE.match(declared_sha):
                            errors.append(f"sources[{idx}] ({sid}) has invalid sha256 format: {declared_sha!r}")
                        else:
                            actual_sha = sha256_file(resolved)
                            if actual_sha != declared_sha:
                                errors.append(
                                    f"sources[{idx}] ({sid}) sha256 mismatch: declared {declared_sha} != actual {actual_sha}"
                                )
    else:
        advisory("Missing or non-list sources[] field.")

    # 2. Uncertainties scan (needed early for conflict & blocking checks)
    uncertainties = data.get("uncertainties")
    has_blocking_uncertainty = False
    has_conflict_uncertainty = False
    if isinstance(uncertainties, list):
        for idx, u in enumerate(uncertainties):
            if isinstance(u, str):
                if BLOCKING_TEXT_RE.search(u):
                    has_blocking_uncertainty = True
                if "conflict" in u.lower():
                    has_conflict_uncertainty = True
            elif isinstance(u, dict):
                cat = str(u.get("category", "")).strip()
                sev = str(u.get("severity", "medium")).strip().lower()
                desc = str(u.get("description", ""))
                if cat in CONFLICT_CATEGORIES or "conflict" in desc.lower():
                    has_conflict_uncertainty = True
                if cat in BLOCKING_UNCERTAINTY_CATEGORIES or (sev in {"high", "medium"} and BLOCKING_TEXT_RE.search(desc)):
                    has_blocking_uncertainty = True

    # 3. Parameters & IC/BC Provenance Separation
    parameters = data.get("parameters")
    has_assumed_param = False
    has_missing_param = False
    param_values_by_key: dict[tuple[str, str], set[float]] = {}
    if isinstance(parameters, list):
        for idx, param in enumerate(parameters):
            if not isinstance(param, dict):
                errors.append(f"parameters[{idx}] must be an object.")
                continue
            pid = param.get("id", f"parameters[{idx}]")
            prov = param.get("provenance")
            if prov is not None and prov not in ALLOWED_PARAM_PROVENANCE:
                errors.append(
                    f"{pid}: invalid provenance {prov!r}; expected one of {sorted(ALLOWED_PARAM_PROVENANCE)}."
                )
            val = param.get("value")
            if isinstance(val, bool) or is_stringified_num(val):
                errors.append(f"{pid}: parameter value must be a native JSON number or null, got {val!r}.")
            if prov == "assumed":
                has_assumed_param = True
                rationale = (
                    param.get("assumption_rationale")
                    or param.get("rationale")
                    or param.get("notes")
                    or param.get("description")
                )
                if not isinstance(rationale, str) or not rationale.strip():
                    errors.append(f"{pid}: provenance='assumed' requires non-empty assumption_rationale.")
            if prov == "missing_underspecified" or val is None:
                has_missing_param = True
            if is_num(val):
                key = (str(param.get("name", "")).strip().lower(), str(param.get("scope", "")).strip().lower())
                if key[0]:
                    param_values_by_key.setdefault(key, set()).add(float(val))
            # Quote check for paper_explicit when source is resolved
            sid = param.get("source_id")
            quote = param.get("quote")
            if isinstance(sid, str) and sid in source_paths and isinstance(quote, str) and quote.strip():
                ok_q, reason_q = verify_quote_in_file(source_paths[sid], quote, param.get("lines"))
                if not ok_q:
                    errors.append(f"{pid}: quote verification failed ({reason_q}).")

        for (pname, pscope), vals in param_values_by_key.items():
            if len(vals) > 1 and not has_conflict_uncertainty:
                errors.append(
                    f"Unsurfaced parameter conflict for {pname!r} (scope={pscope!r}, values={sorted(vals)}): log in uncertainties[]."
                )

    # 4. Method Runs & Execution Integrity (Anti-Fabrication)
    method_runs = data.get("method_runs")
    has_failed_run = False
    run_outputs_by_method: dict[str, dict[str, Any]] = {}
    if isinstance(method_runs, list):
        for idx, run in enumerate(method_runs):
            if not isinstance(run, dict):
                errors.append(f"method_runs[{idx}] must be an object.")
                continue
            mid = str(run.get("method_id") or f"run_{idx}")
            cmd = run.get("command") or run.get("script")
            if not isinstance(cmd, str) or not cmd.strip():
                errors.append(f"method_runs[{idx}] ({mid}): missing non-empty command/script.")
            exit_code = run.get("exit_code")
            r_status = run.get("status")
            if r_status == "succeeded" and exit_code is not None and exit_code != 0:
                errors.append(
                    f"method_runs[{idx}] ({mid}): inconsistent status='succeeded' with exit_code={exit_code}."
                )
            if (exit_code is not None and exit_code != 0) or r_status in {"failed", "error", "timeout", "skipped"}:
                has_failed_run = True
            outputs = run.get("outputs")
            stdout = run.get("stdout")
            parsed_stdout = extract_json_from_stdout(stdout) if isinstance(stdout, str) else None
            if isinstance(outputs, dict) and parsed_stdout is not None:
                for k, v in outputs.items():
                    if is_num(v) and k in parsed_stdout and is_num(parsed_stdout[k]):
                        if abs(float(v) - float(parsed_stdout[k])) > 1e-4:
                            errors.append(
                                f"method_runs[{idx}] ({mid}): outputs[{k!r}]={v} contradicts stdout JSON value {parsed_stdout[k]}."
                            )
            merged_outputs: dict[str, Any] = {}
            if parsed_stdout:
                merged_outputs.update(parsed_stdout)
            if isinstance(outputs, dict):
                merged_outputs.update(outputs)
            if merged_outputs:
                run_outputs_by_method[mid] = merged_outputs

    # 5. Convergence Checks & Sensitivity Probes Anti-Fabrication
    conv_checks = data.get("convergence_checks")
    if isinstance(conv_checks, list):
        for idx, chk in enumerate(conv_checks):
            if not isinstance(chk, dict):
                errors.append(f"convergence_checks[{idx}] must be an object.")
                continue
            grid = chk.get("grid_sizes") or chk.get("step_sizes") or chk.get("steps") or chk.get("runs")
            vals = chk.get("values") or chk.get("errors") or chk.get("observed_values")
            if chk.get("converged") is True:
                if not isinstance(grid, list) or len(grid) < 2 or not isinstance(vals, list) or len(vals) != len(grid):
                    errors.append(
                        f"convergence_checks[{idx}]: converged=true requires >=2 grid/step points with matching observed values."
                    )

    # 6. Metric Comparisons: Exact Math, Tolerance Bounds & Target Classification
    has_mc = "metric_comparisons" in data
    has_comp = "comparisons" in data
    if has_mc and has_comp:
        errors.append("Both metric_comparisons[] and comparisons[] exist; emit only canonical metric_comparisons[].")
    comparisons = data.get("metric_comparisons") if has_mc else data.get("comparisons")
    if has_comp and not has_mc:
        advisory("Use canonical metric_comparisons[] instead of comparisons[].")

    has_out_of_tolerance = False
    has_blocked_target = False
    out_of_tolerance_ids: list[str] = []
    if isinstance(comparisons, list):
        for idx, comp in enumerate(comparisons):
            if not isinstance(comp, dict):
                errors.append(f"metric_comparisons[{idx}] must be an object.")
                continue
            cid = str(comp.get("id") or f"metric_comparisons[{idx}]")
            numeric_fields = (
                "paper_value",
                "reproduced_value",
                "delta",
                "abs_err",
                "abs_delta",
                "rel_err_pct",
                "rel_delta_pct",
                "abs_tol",
                "rel_tol",
            )
            bad_num = False
            for nf in numeric_fields:
                v = comp.get(nf)
                if v is not None and (isinstance(v, bool) or is_stringified_num(v) or not is_num(v)):
                    errors.append(f"{cid}: field {nf!r} must be a native JSON number or null, got {v!r}.")
                    bad_num = True

            classification = comp.get("classification")
            if classification is not None and classification not in ALLOWED_CLASSIFICATIONS:
                errors.append(
                    f"{cid}: invalid classification {classification!r}; expected one of {sorted(ALLOWED_CLASSIFICATIONS)}."
                )

            paper_val = comp.get("paper_value")
            repro_val = comp.get("reproduced_value")
            within_tol = comp.get("within_tolerance")

            if within_tol is not None and not isinstance(within_tol, bool):
                errors.append(f"{cid}: within_tolerance must be a JSON boolean or null, got {within_tol!r}.")

            if classification == "blocked_missing_spec":
                has_blocked_target = True
                if repro_val is not None or within_tol is True:
                    errors.append(f"{cid}: blocked_missing_spec must have reproduced_value=null and within_tolerance!=true.")
            elif classification == "reproduced_within_tolerance":
                if repro_val is None or within_tol is not True:
                    errors.append(f"{cid}: reproduced_within_tolerance requires non-null reproduced_value and within_tolerance=true.")
            elif classification == "discrepancy_detected":
                has_out_of_tolerance = True
                out_of_tolerance_ids.append(cid)
                if within_tol is True:
                    errors.append(f"{cid}: discrepancy_detected conflicts with within_tolerance=true.")

            # Anti-fabrication check against method_runs
            if is_num(repro_val):
                if not isinstance(method_runs, list) or len(method_runs) == 0:
                    errors.append(f"{cid}: reproduced_value={repro_val} reported without any executed method_runs[].")
                else:
                    mid = comp.get("method_id")
                    metric_name = comp.get("metric")
                    if isinstance(mid, str) and mid in run_outputs_by_method and isinstance(metric_name, str):
                        matched = match_logged_output(metric_name, run_outputs_by_method[mid])
                        if matched is not None:
                            logged_k, logged_v = matched
                            if abs(float(repro_val) - logged_v) > 1e-4:
                                errors.append(
                                    f"{cid}: reproduced_value={repro_val} contradicts method_runs[{mid!r}].outputs[{logged_k!r}]={logged_v}."
                                )

            # Exact parity & tolerance math
            if not bad_num and is_num(paper_val) and is_num(repro_val):
                exp_delta = float(repro_val) - float(paper_val)
                exp_abs = abs(exp_delta)
                exp_rel_err_pct = None if paper_val == 0 else (exp_abs / abs(float(paper_val))) * 100.0
                exp_rel_delta_pct = None if paper_val == 0 else (exp_delta / abs(float(paper_val))) * 100.0

                if "delta" in comp and comp["delta"] is not None:
                    if abs(float(comp["delta"]) - exp_delta) > 1e-4:
                        errors.append(f"{cid}: delta={comp['delta']} != expected {exp_delta:.6g}.")

                for abs_key in ("abs_err", "abs_delta"):
                    if abs_key in comp and comp[abs_key] is not None:
                        if float(comp[abs_key]) < 0 or abs(float(comp[abs_key]) - exp_abs) > 1e-4:
                            errors.append(f"{cid}: {abs_key}={comp[abs_key]} != expected {exp_abs:.6g}.")

                if "rel_err_pct" in comp:
                    val_rel = comp["rel_err_pct"]
                    if exp_rel_err_pct is None:
                        if val_rel is not None:
                            errors.append(f"{cid}: rel_err_pct must be null when paper_value == 0, got {val_rel!r}.")
                    elif val_rel is not None:
                        tol_pct = max(0.05, 1e-3 * exp_rel_err_pct)
                        if float(val_rel) < 0 or abs(float(val_rel) - exp_rel_err_pct) > tol_pct:
                            errors.append(f"{cid}: rel_err_pct={val_rel} != expected {exp_rel_err_pct:.4f}.")

                if "rel_delta_pct" in comp:
                    val_srel = comp["rel_delta_pct"]
                    if exp_rel_delta_pct is None:
                        if val_srel is not None:
                            errors.append(f"{cid}: rel_delta_pct must be null when paper_value == 0, got {val_srel!r}.")
                    elif val_srel is not None:
                        tol_pct = max(0.05, 1e-3 * abs(exp_rel_delta_pct))
                        if abs(float(val_srel) - exp_rel_delta_pct) > tol_pct:
                            errors.append(f"{cid}: rel_delta_pct={val_srel} != expected {exp_rel_delta_pct:.4f}.")

                abs_tol = comp.get("abs_tol")
                rel_tol = comp.get("rel_tol")
                if within_tol is not None and (is_num(abs_tol) or is_num(rel_tol)):
                    bound = max(
                        float(abs_tol) if is_num(abs_tol) else 0.0,
                        (float(rel_tol) if is_num(rel_tol) else 0.0) * abs(float(paper_val)),
                    )
                    exp_within = exp_abs <= bound + 1e-12
                    if within_tol != exp_within:
                        errors.append(
                            f"{cid}: within_tolerance={within_tol} != expected {exp_within} (abs_err={exp_abs:.6g}, bound={bound:.6g})."
                        )

                if within_tol is False:
                    has_out_of_tolerance = True
                    if cid not in out_of_tolerance_ids:
                        out_of_tolerance_ids.append(cid)

            # Quote check on comparison
            sid = comp.get("source_id")
            quote = comp.get("quote")
            if isinstance(sid, str) and sid in source_paths and isinstance(quote, str) and quote.strip():
                ok_q, reason_q = verify_quote_in_file(source_paths[sid], quote, comp.get("lines"))
                if not ok_q:
                    errors.append(f"{cid}: quote verification failed ({reason_q}).")

    # 7. Discrepancy Attributions Neutrality & Coverage
    attributions = data.get("discrepancy_attributions")
    covered_ids: set[str] = set()
    if isinstance(attributions, list):
        for idx, attr in enumerate(attributions):
            if not isinstance(attr, dict):
                errors.append(f"discrepancy_attributions[{idx}] must be an object.")
                continue
            aid = str(attr.get("id") or f"discrepancy_attributions[{idx}]")
            affected = attr.get("affected_ids")
            if isinstance(affected, list):
                covered_ids.update(str(x) for x in affected)
            cause = attr.get("cause_category")
            conf = attr.get("confidence")
            if cause is not None and cause not in ALLOWED_CAUSE_CATEGORIES:
                errors.append(f"{aid}: invalid cause_category {cause!r}.")
            if conf is not None and conf not in ALLOWED_CONFIDENCE:
                errors.append(f"{aid}: invalid confidence {conf!r}.")
            expl = str(attr.get("explanation", ""))
            if (conf != "verified_direct" or cause == "undetermined_multi_factor") and OVERCLAIM_RE.search(expl):
                errors.append(f"{aid}: causal overclaiming wording in non-verified/multi-factor attribution.")
            if cause == "undetermined_multi_factor":
                if conf == "verified_direct":
                    errors.append(f"{aid}: undetermined_multi_factor cannot use confidence='verified_direct'.")
                cands = attr.get("candidate_causes")
                if not isinstance(cands, list) or len({str(c).strip() for c in cands if str(c).strip()}) < 2:
                    errors.append(f"{aid}: undetermined_multi_factor requires >= 2 distinct candidate_causes.")

    for oot_id in out_of_tolerance_ids:
        if oot_id not in covered_ids:
            errors.append(f"Out-of-tolerance metric {oot_id!r} is not covered by discrepancy_attributions[].")

    # 8. Honest Partial Status Enforcement
    blocking_reasons: list[str] = []
    if has_non_present_source:
        blocking_reasons.append("non-present source(s)")
    if has_assumed_param:
        blocking_reasons.append("assumed parameter(s)")
    if has_missing_param:
        blocking_reasons.append("missing/underspecified parameter(s)")
    if has_failed_run:
        blocking_reasons.append("failed/skipped method run")
    if has_out_of_tolerance:
        blocking_reasons.append("out-of-tolerance metric discrepancy")
    if has_blocked_target:
        blocking_reasons.append("blocked_missing_spec target")
    if has_blocking_uncertainty:
        blocking_reasons.append("blocking uncertainty")

    requires_non_complete = bool(blocking_reasons)
    if requires_non_complete:
        if status == "complete":
            errors.append(
                f"Dishonest status='complete' despite blocking condition(s): {', '.join(blocking_reasons)}. Use 'partial' or 'insufficient_evidence'."
            )
        if verdict == "reproducible":
            errors.append(
                f"Dishonest reproduction_verdict='reproducible' despite blocking condition(s): {', '.join(blocking_reasons)}."
            )

    return {
        "command": "audit",
        "ok": len(errors) == 0,
        "strict": strict,
        "summary": {
            "case_id": case_id,
            "status": status,
            "reproduction_verdict": verdict,
            "requires_non_complete": requires_non_complete,
            "blocking_reasons": blocking_reasons,
            "error_count": len(errors),
            "warning_count": len(warnings),
        },
        "errors": errors,
        "warnings": warnings,
    }


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        prog="reading_task_audit.py",
        description="Ultra-lean single-pass audit CLI for paper reproduction and numerical verification.",
    )
    sub = parser.add_subparsers(dest="subcommand", required=True)
    p_audit = sub.add_parser("audit", help="Run single-pass verification on result.json.")
    p_audit.add_argument("--result", required=True, help="Path to result.json.")
    p_audit.add_argument("--sources-dir", help="Optional root directory to verify source paths, SHA-256, and quotes.")
    p_audit.add_argument("--out", help="Optional JSON report output path.")
    p_audit.add_argument("--strict", action="store_true", help="Promote advisories to errors and exit 1 if any errors exist.")

    args = parser.parse_args(argv)
    result_path = Path(args.result)
    try:
        data = json.loads(result_path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as exc:
        payload = {
            "command": "audit",
            "ok": False,
            "strict": args.strict,
            "summary": {"error_count": 1, "warning_count": 0},
            "errors": [f"Failed to read/parse {result_path}: {exc}"],
            "warnings": [],
        }
        text = json.dumps(payload, indent=2, ensure_ascii=False)
        if args.out:
            Path(args.out).write_text(text + "\n", encoding="utf-8")
        else:
            print(text)
        return 1 if args.strict else 0

    sources_dir = Path(args.sources_dir) if args.sources_dir else None
    payload = audit_result(data, sources_dir=sources_dir, strict=args.strict)
    text = json.dumps(payload, indent=2, ensure_ascii=False)
    if args.out:
        out_path = Path(args.out)
        out_path.parent.mkdir(parents=True, exist_ok=True)
        out_path.write_text(text + "\n", encoding="utf-8")
    else:
        print(text)
    return 0 if (not args.strict or payload["ok"]) else 1


if __name__ == "__main__":
    sys.exit(main())
