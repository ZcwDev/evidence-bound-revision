---
name: bounded-param-optimization
description: Source-grounded bounded experimental parameter optimization with intersected finite domains, worst-row run_matrix safety margins (never anchor-only), dual design-only and all-rows DoE orthogonality, collinearity-safe df>=2 modeling with leverage-adjusted SEs and missing-cell recovery, 3 versioned plans, Pareto verification, exact cost/time arithmetic, and non-blocking CLI audits.
---

# Bounded Experimental Parameter Optimization

Read `/input/case.json`, `task.md`, and all input files first (never infer values from summaries). Preserve exact `case_id` and native `output_contract` fields verbatim. Write intermediate work to `/app/work` and final deliverables (`result.json` + audits) to `/app/output`. Never fabricate measurements, invent predictions without baseline data, zero-fill missing cells, or claim prospective plans as executed runs, vendor quotes, safety approvals, or measured outcomes.

## 1. Source Inventory, Finite Domains & Constraint Slack
- Run `inventory` on `/input` first to record every source with a **portable relative POSIX path with directory prefix** (e.g., `inputs/case.json` — never bare filenames, leading `/`, Windows drives, or `..`), verified 64-hex `sha256`, and CSV/JSON/XLSX summaries (hidden sheets, blank cells).
- Extract exact parameter names, units, equipment/material/safety bounds, step sizes, and discrete `allowed_values` from source files—never emit generic checklists disconnected from case hardware/materials.
- Intersect bounds into an **effective feasible domain** `[eff_min, eff_max]` per parameter noting the binding bound (`equipment`/`material`/`safety`/`target`), and encode coupled linear or mutex rules (`coupled_constraints`).
- Compute **worst-row constraint slack / safety margins** (`margin = limit - actual`) across **EVERY row in `run_matrix`** (NEVER anchor-only!) for all parameter bounds (`min_temp_safety_margin`, `tightest_parameter`, `tightest_safety_margin`), coupled rules (`min_C1_margin`), and resource caps (`max_budget`, `max_machine_hours`, `max_wall_hours`, `max_runs`); any **negative slack (`margin < 0`) is infeasible**.
- If any effective domain is empty (`eff_min > eff_max`) or constraints conflict, **stop claiming a feasible optimum**, report `infeasible_domain`/`constraint_conflict`, and emit `degrade`, `escalate_human`, or `abort` options.

## 2. Response Metrics, Grounded Modeling & Epistemic Boundaries
- Define every response metric with formula/readout, unit (consistent across objectives & predictions), acceptable fluctuation, and direction (`maximize`/`minimize`).
- **Grounded & collinearity-safe modeling:** Emit numeric predictions ONLY with historical/pilot data or cited priors (`basis`: `historical_fit`/`surrogate_model`/`literature_prior`) plus uncertainty (`sd`/`uncertainty`/`ci_low`+`ci_high`). When historical inputs are strongly collinear (`|r| > 0.80`) or `n <= 5`, **NEVER** fit a `df = 1` overparameterized OLS with flat `±2*RMSE` intervals; use a parsimonious 1- or 2-factor model (`df >= 2`) with leverage-adjusted `se_pred` and exact `t_{0.975, df}` quantiles.
- When **no historical response data** exists, set `has_historical_response_data: false`, `estimate: null` (`basis: "unobserved_no_historical_data"`), and **never** invent yield indices or `+X%` gains; compare plans on observable metrics (cost, runs, replication, factor coverage, orthogonality, worst-row safety margin).
- **No zero-filling, missing-cell recovery & no fabricated outcomes:** Keep blank/missing historical or replicate cells as `null` (log in `uncertainties`; never zero-fill), include a **recovery run** in the refinement plan for any historical run with a missing response cell (e.g., `H05`), and never attach measured/actual outcome keys to prospective plans.
- **Prospective boundary:** Mark prospective contracts, predictions, and confirmation gates as planning estimates (`prospective_only: true`, `is_measured_future_response: false`). Separate missing materials, unresolvable judgments, and execution failures.

## 3. Orthogonal DoE Search Strategy, 3 Versioned Plans & Pareto Verification
- Produce **3 distinct versioned candidate plans** (`v1`, `v2`, `v3`) per case (e.g., low-cost screening, balanced replicated Pareto, high-information refinement), each with unique `plan_id`, `version`, explicit `run_matrix`, and `change_records` comparing versions.
- **Non-collinear DoE & dual `|r|` reporting:** Build each `run_matrix` via orthogonal / fractional-factorial / space-filling combinations so pairwise Pearson `|r| < 0.95` across numeric factors overall and per categorical stratum (covering `>= 2` levels per screening factor). Compute and report `max_abs_pearson_r` on **BOTH** design-only rows AND all-rows `run_matrix` (never claim `r = 0.0` for full `run_matrix` when control/confirmation rows introduce non-zero `r`). Every row must satisfy effective domains, unit/step alignment, and `coupled_constraints`.
- Specify hypotheses, manipulated/controlled/nuisance variables, controls (baseline/positive/negative), step-by-step protocol, readout criteria, and `search_strategy` (`method`, `initial_points_rule`, batch update rule, explicit `stopping_criterion`).
- Compute **exact real arithmetic** from the organizer's prospective resource/price/booking contract:
  - `total_runs = design_points * replicates_per_point + control_runs + confirmation_runs + contingency_runs`
  - `batches = ceil(total_runs / parallel_slots)`, `machine_hours = setup_hours + total_runs * hours_per_run`, `wall_hours = setup_hours + batches * hours_per_run`
  - `total_cost = fixed_booking_fee + machine_hours * machine_cost_per_hour + total_runs * consumable_cost_per_run`
- Enforce budget, machine-hour, wall-clock, and run caps; verify the true **Pareto frontier** across feasible plans (never claim an infeasible or strictly dominated plan is Pareto-optimal) and state trade-offs.

## 4. Sensitivity Margins, Risks, Exception Handling & Confirmation Gates
- Cite evidence for every bound and trade-off; identify the **worst-row tightest parameter/constraint margin** across `run_matrix` and specify a **prospective confirmation-run protocol** (`prospective_only: true`, runs/replicates, acceptance criteria, zero fabricated outcomes).
- Maintain a risk register (infeasible domains, conflicts, missing data, equipment faults, contradictory metrics, permissions) with trigger thresholds and `degrade` / `escalate_human` / `abort` actions.
- Separate `confirmation_items` for safety, ethics, equipment, prospective booking terms, and expert sign-off; never write unconfirmed items as facts.

## 5. Deterministic Non-Blocking CLI & Delivery Gate (Python 3.9+ Stdlib)
Run `scripts/exp_task_audit.py` (exits `0` by default with structured `errors`/`warnings`; pass `--strict` to exit `1` on errors):

```bash
python3 scripts/exp_task_audit.py inventory /input -o /app/work/inventory.json
python3 scripts/exp_task_audit.py verify-experiment /app/work/experiment_spec.json -o /app/work/experiment-audit.json
python3 scripts/exp_task_audit.py verify-result /app/output/result.json -o /app/output/result-audit.json
```

- **Typed uncertainties:** Log every gap in `uncertainties` as `{id, category, severity, affected_ids, description}` using controlled categories (`missing_data`, `infeasible_domain`, `constraint_conflict`, `design_collinearity`, `safety_confirmation`, `prospective_assumption`, etc.).
- **Honest status enforcement:** Whenever domains conflict, sources/replicates/baseline data are missing, budgets tighten, or confirmations remain pending, set `status` to `partial`, `partial_with_conflicts`, or `insufficient_evidence` (never `complete` or non-contract statuses).
- **Final self-check:** Fix every error in `result-audit.json` (`errors: []`), recompute runs/cost from raw contract numbers, verify worst-row `run_matrix` safety margins (never anchor-only), dual design-only + all-rows `max_abs_pearson_r`, `df >= 2` leverage-adjusted intervals when historical `|r| > 0.80` or `n <= 5`, missing-cell recovery runs, Pareto frontier, zero fabricated predictions, and prefixed `sources[]`; then complete `references/scorecard.md`.
- **References:** See `references/scorecard.md` (100-pt rubric), `README.md` (CLI), and `example/` (synthetic orthogonal-DoE templates; never formal case answers).
