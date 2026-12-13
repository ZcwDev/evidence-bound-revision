---
name: bounded-param-optimization
description: Design source-grounded bounded experimental parameter optimization plans with intersected finite domains, 3 versioned candidate plans, real prospective cost/time/throughput arithmetic, Pareto trade-offs, risk/conflict handling, and deterministic result.json verification.
---

# Bounded Experimental Parameter Optimization

Read `/input/case.json`, `task.md`, and all original input files first (never infer values from labels or summaries). Preserve the exact `case_id` and every required `output_contract` field. Write intermediate work to `/app/work` and final deliverables (`result.json` + audits) to `/app/output`. Never fabricate measurements, zero-fill missing historical or replicate cells, or present prospective planning scenarios as executed lab runs, vendor quotes, safety approvals, or measured future responses.

## 1. Source Inventory & Finite Parameter Domains
- Run `inventory` on `/input` first to record every source with a **portable relative POSIX path** (no leading `/`, Windows drives, or `..`) and 64-hex `sha256`, plus CSV/JSON/XLSX summaries (including hidden tabs and blank cells).
- Extract exact parameter names, units, equipment ranges, material tolerance limits, safety thresholds, step sizes, and discrete allowed sets directly from source documents—never emit generic checklists disconnected from case hardware/materials.
- Intersect all bounds into an explicit **effective feasible domain** `[eff_min, eff_max]` per parameter, noting which bound is binding (`equipment`, `material`, `safety`, or `target`), and encode coupled linear or mutual-exclusion rules (`coupled_constraints`).
- If any parameter's effective domain is empty (e.g., `target_min > material_max`) or constraints conflict, **stop claiming a feasible optimum**, report `infeasible_domain` / `constraint_conflict`, and emit explicit degradation, escalation-to-human, or abort options.

## 2. Response Metrics, Surrogate Basis & Epistemic Boundaries
- Define every response metric with exact formula/readout method, unit, acceptable fluctuation, and optimization direction (`maximize` / `minimize`).
- State the exact prediction basis (`historical_fit`, `surrogate_model`, or `empirical_rule`) and disclose quantitative prediction uncertainty (`uncertainty`, `sd`, or `ci_low`/`ci_high`) for every predicted response.
- **No zero-filling:** Preserve blank/missing historical or replicate cells as missing/null and log them in `uncertainties`; never replace missing values with `0`.
- **Prospective boundary:** Mark prospective resource/price/booking contracts and predicted responses as planning-stage estimates (`prospective_only: true`, `is_measured_future_response: false`).
- Distinguish missing materials, unresolvable judgments, and execution failures explicitly instead of collapsing them into one generic note.

## 3. Search Strategy & 3 Versioned Candidate Plans
- Produce **3 distinct versioned candidate plans** (`v1`, `v2`, `v3`) per case (e.g., conservative/low-cost, balanced Pareto, high-information exploration), each with unique `plan_id`, `version`, and `change_records` comparing versions.
- **Per-plan feasibility gate:** For each `v1`/`v2`/`v3`, emit a check table listing every parameter's `eff_min`/`eff_max`, unit, step alignment, binding constraint, and pass/fail; exclude any failing plan from the Pareto set and mark it `infeasible` with the violated rule.
- For every plan, specify hypotheses, manipulated/controlled/nuisance variables, controls (baseline/positive/negative), step-by-step protocol, exact in-domain parameters aligned to step granularity, readout criteria, and search strategy (`method`, `initial_points_rule`, batch augmentation/update rule, and explicit `stopping_criterion`).
- Compute **exact real arithmetic** from the organizer's prospective resource/price/booking contract:
  - `total_runs = design_points * replicates_per_point + control_runs + confirmation_runs + contingency_runs`
  - `batches = ceil(total_runs / parallel_slots)`, `machine_hours = setup_hours + total_runs * hours_per_run`, `wall_hours = setup_hours + batches * hours_per_run`
  - `total_cost = fixed_booking_fee + machine_hours * machine_cost_per_hour + total_runs * consumable_cost_per_run`
- Enforce all budget, machine-hour, and throughput caps; compute the Pareto frontier across response metrics and cost, and state the explicit trade-off (acceptable metric sacrifice under budget caps).
- **Quantified Pareto trade-off:** Report non-dominated plans in a table with response values, cost, machine-hours, and acceptable metric loss versus the unconstrained best; name the selected plan and the reason, or mark the case infeasible.

## 4. Risks, Exception Handling & Confirmation Gates
- Cite literature, equipment, historical, and contract evidence for every parameter bound and trade-off decision.
- Maintain a risk register covering infeasible domains, constraint conflicts, missing data, equipment errors, contradictory metrics, and insufficient permissions, with concrete trigger thresholds and `degrade` / `escalate_human` / `abort` actions.
- Separate `confirmation_items` for safety, ethics, equipment availability, prospective vendor/booking terms, and expert sign-off; never write unconfirmed items as executable facts.

## 5. Deterministic CLI & Delivery Gate (Python 3.9+ Stdlib)
Run `scripts/exp_task_audit.py` concisely (budget-safe; never let a helper error block `result.json`):

```bash
python3 scripts/exp_task_audit.py inventory /input -o /app/work/inventory.json
python3 scripts/exp_task_audit.py verify-experiment /app/work/experiment_spec.json -o /app/work/experiment-audit.json
python3 scripts/exp_task_audit.py verify-result /app/output/result.json -o /app/output/result-audit.json
```

- **Typed uncertainties:** Log every gap in `uncertainties` as `{id, category, severity, affected_ids, description}` using controlled categories and severities.
- **Honest status enforcement:** Whenever domains conflict, sources/replicates are missing, budgets tighten, or safety/booking confirmations remain pending, set `status` to `partial`, `partial_with_conflicts`, or `insufficient_evidence` (never `complete`).
- **Final self-check:** Recompute total runs and cost for one candidate plan directly from raw contract numbers, complete `references/scorecard.md`, and pass `verify-result` (exit `0`). See `example/` and `README.md` for minimal schemas.
- **Numeric tie-out:** Recompute `total_runs`, `batches`, `machine_hours`, `wall_hours`, and `total_cost` for every plan from raw contract numbers, confirm exact equality in `result.json`, and record any mismatch as `arithmetic_mismatch` with status `partial`.
