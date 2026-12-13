---
name: bounded-param-optimization
description: Fast single-pass bounded experimental parameter optimization with intersected finite domains, explicit constraint slack/margins, Pareto-dominance verification, orthogonal DoE run matrices, local sensitivity bounds, prospective confirmation-run gates, and non-blocking result.json verification.
---

# Bounded Experimental Parameter Optimization

Read `/input/case.json`, `task.md`, and all original input files directly (never infer values from labels). **Native `output_contract` first:** preserve exact `case_id` and every native `output_contract` field verbatim; write final deliverables to `/app/output/result.json` (intermediate work under `/app/work`). Keep JSON concise—define shared `parameter_domains`, `coupled_constraints`, and `resource_contract` once at `experimental_plan` level instead of duplicating across plans. Never fabricate measurements, synthetic response predictions without baseline data, zero-filled missing cells, or measured future outcomes.

## 1. Finite Parameter Domains & Hard Constraint Slack
- Record every input source with a **portable directory-prefixed relative POSIX path** (e.g., `inputs/case.json`—never bare filenames, leading `/`, Windows drives, or `..`) and verified 64-hex `sha256`.
- Extract exact parameter names, units, equipment/material/safety bounds, step sizes, `allowed_values`, and coupled linear/mutex rules (`coupled_constraints`) directly from source files. Intersect bounds into `[eff_min, eff_max]` per parameter with the binding bound (`equipment`/`material`/`safety`/`target`).
- Explicitly compute **constraint slack / safety margin** (`margin = limit - actual`) for every budget, machine-hour, run-cap, safety/equipment parameter bound, and coupled linear constraint; any **negative slack (`margin < 0`) is infeasible**.
- If any effective domain is empty (`eff_min > eff_max`) or constraints conflict, stop claiming a feasible optimum, report `infeasible_domain` / `constraint_conflict`, and emit `degrade` / `escalate_human` / `abort` options.

## 2. Grounded Metrics, Epistemic Boundaries & Anti-Fabrication
- Define each response metric with formula/readout method, unit, acceptable fluctuation, and direction (`maximize`/`minimize`).
- Emit numeric response estimates ONLY when grounded in historical/pilot data or cited quantitative priors (`basis`: `historical_fit`/`surrogate_model`/`literature_prior` + uncertainty `sd`/`uncertainty`/`ci_low`+`ci_high`).
- When calibration data or prior response runs are missing, set `has_historical_response_data: false`, `estimate: null`, `basis: "unobserved_no_historical_data"`, and compare plans on observable metrics (cost, runs, replication, factor coverage, orthogonality, safety margin). Preserve blank cells as `null` (never zero-fill).
- Mark all prospective contracts, predictions, and confirmation gates `prospective_only: true`, `is_measured_future_response: false`.

## 3. Orthogonal DoE, 3 Versioned Plans & Pareto Rigor
- Produce **3 distinct versioned candidate plans** (`v1`, `v2`, `v3`) with unique `plan_id`, `version`, `run_matrix`, `search_strategy` (`method`, `initial_points_rule`, update rule, `stopping_criterion`), controls, protocol steps, and `change_records`.
- Ensure each `run_matrix` is feasible, covers `>= 2` levels per numeric screening factor, and maintains pairwise Pearson `|r| < 0.95` overall and within each categorical stratum.
- Recompute exact real arithmetic from the prospective contract:
  - `total_runs = design_points * replicates_per_point + control_runs + confirmation_runs + contingency_runs`
  - `batches = ceil(total_runs / parallel_slots)`, `machine_hours = setup_hours + total_runs * hours_per_run`, `wall_hours = setup_hours + batches * hours_per_run`, `total_cost = fixed_booking_fee + machine_hours * machine_cost_per_hour + total_runs * consumable_cost_per_run`
- **Pareto-dominance verification:** Compute the true Pareto frontier across all feasible candidate plans (objectives + cost, or observable proxies when unobserved). Never claim a plan is Pareto-optimal if another feasible candidate dominates it on all objectives.

## 4. Sensitivity Bounds, Confirmation Gate & Risks
- **Local sensitivity / robustness bounds (`sensitivity_analysis`):** Around the recommended optimum, report per-parameter tolerances and explicitly identify which parameter has the **tightest tolerance/margin** before violating a constraint.
- **Confirmation experiment gate (`confirmation_experiment`):** Specify a concrete prospective confirmation-run protocol (`prospective_only: true`, runs/replicates, acceptance criteria, zero fabricated experimental outcomes).
- Include source-grounded `evidence_and_risks` (triggers + `degrade`/`escalate_human`/`abort`), pending `confirmation_items` (safety, ethics, equipment, booking, expert sign-off), and typed `uncertainties` (`{id, category, severity, affected_ids, description}`).

## 5. Single-Pass Non-Blocking Audit & Honest Status
- Honestly set `status` to `"partial"` or `"needs_verification"` (or `"partial_with_conflicts"` / `"insufficient_evidence"`) whenever calibration/prior data is missing, domains conflict, or confirmation gates remain pending (never `"complete"`).
- Run at most **1** fast non-blocking audit call at the end (`exits 0` by default with structured `errors`/`warnings`; pass `--strict` to exit `1` on errors):

```bash
python3 scripts/exp_task_audit.py verify-result /app/output/result.json -o /app/output/result-audit.json
```

- Fix any reported `errors` (negative slack, Pareto dominance violations, collinearity, arithmetic drift, fabricated outcomes, dishonest status) before final delivery. See `references/scorecard.md`, `README.md`, and synthetic `example/`.
