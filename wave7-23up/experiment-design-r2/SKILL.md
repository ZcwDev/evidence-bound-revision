---
name: bounded-param-optimization
description: Design source-grounded bounded experimental parameter optimization plans with intersected finite domains, orthogonal non-collinear DoE run matrices, 3 versioned candidate plans, exact prospective cost/time arithmetic, strict anti-fabrication epistemic boundaries, and deterministic result.json verification.
---

# Bounded Experimental Parameter Optimization

Read `/input/case.json`, `task.md`, and all original input files first (never infer values from labels or summaries). Preserve exact `case_id` and every required `output_contract` field. Write intermediate work to `/app/work` and final deliverables (`result.json` + audits) to `/app/output`. Never fabricate measurements, invent synthetic response predictions without baseline data, zero-fill missing cells, or present prospective plans as executed lab runs, vendor quotes, safety approvals, or measured future responses.

## 1. Source Inventory & Finite Parameter Domains
- Run `inventory` on `/input` first to record every source with a **portable relative POSIX path with directory prefix** (e.g., `inputs/case.json` — never bare filenames, leading `/`, Windows drives, or `..`) and a verified 64-hex `sha256`, plus CSV/JSON/XLSX summaries (including hidden sheets and blank cells).
- Extract exact parameter names, units, equipment ranges, material tolerance limits, safety thresholds, step sizes, and discrete `allowed_values` directly from source documents—never emit generic checklists disconnected from case hardware/materials.
- Intersect all bounds into an explicit **effective feasible domain** `[eff_min, eff_max]` per parameter noting the binding bound (`equipment`, `material`, `safety`, or `target`), and encode coupled linear or mutual-exclusion rules (`coupled_constraints`).
- If any parameter's effective domain is empty (`eff_min > eff_max`) or constraints conflict, **stop claiming a feasible optimum**, report `infeasible_domain` / `constraint_conflict`, and emit explicit degradation, escalation-to-human, or abort options.

## 2. Response Metrics, Grounded Modeling & Epistemic Boundaries
- Define every response metric with exact formula/readout method, unit, acceptable fluctuation, and optimization direction (`maximize` / `minimize`).
- **Forbid ungrounded synthetic response predictions:** Only report numeric predicted responses when historical/pilot response data or cited quantitative priors exist (`basis`: `historical_fit`, `surrogate_model`, or `literature_prior` with citation) and disclose quantitative uncertainty (`sd`, `uncertainty`, or `ci_low`+`ci_high`).
- When **no historical response data** is provided in inputs, set `has_historical_response_data: false`, set `estimate: null` with `basis: "unobserved_no_historical_data"`, and **never** invent synthetic yield indices (e.g., `72%/80%/86%`) or `+X%` gains; compare candidate plans on observable metrics (cost, runs, replication, factor coverage, orthogonality, safety margin).
- **No zero-filling:** Preserve blank/missing historical or replicate cells as `null` and log them in `uncertainties`; never replace missing values with `0`.
- **Prospective boundary:** Mark prospective resource/price/booking contracts and predictions as planning-stage estimates (`prospective_only: true`, `is_measured_future_response: false`). Separate missing materials, unresolvable judgments, and execution failures explicitly.

## 3. Orthogonal DoE Search Strategy & 3 Versioned Candidate Plans
- Produce **3 distinct versioned candidate plans** (`v1`, `v2`, `v3`) per case (e.g., low-cost screening, balanced replicated Pareto, high-information refinement), each with unique `plan_id`, `version`, explicit `run_matrix`, and `change_records` comparing versions.
- **Non-collinear DoE & factor coverage:** Construct each plan's `run_matrix` using orthogonal / fractional-factorial / space-filling combinations so pairwise Pearson `|r| < 0.95` across numeric factors both overall and within each categorical stratum (never confound main effects on a 1D diagonal), covering `>= 2` levels per numeric factor in screening plans. Every row must satisfy effective domains, step alignment, and `coupled_constraints`.
- Specify hypotheses, manipulated/controlled/nuisance variables, controls (baseline/positive/negative), step-by-step protocol, readout criteria, and `search_strategy` (`method`, `initial_points_rule`, batch update rule, explicit `stopping_criterion`).
- Compute **exact real arithmetic** from the organizer's prospective resource/price/booking contract:
  - `total_runs = design_points * replicates_per_point + control_runs + confirmation_runs + contingency_runs`
  - `batches = ceil(total_runs / parallel_slots)`, `machine_hours = setup_hours + total_runs * hours_per_run`, `wall_hours = setup_hours + batches * hours_per_run`
  - `total_cost = fixed_booking_fee + machine_hours * machine_cost_per_hour + total_runs * consumable_cost_per_run`
- Enforce all budget, machine-hour, and throughput caps; compute the Pareto frontier and state explicit trade-offs.

## 4. Risks, Exception Handling & Confirmation Gates
- Cite literature, equipment, historical, and contract evidence for every bound and trade-off.
- Maintain a risk register covering infeasible domains, constraint conflicts, missing data, equipment errors, contradictory metrics, and insufficient permissions, with concrete trigger thresholds and `degrade` / `escalate_human` / `abort` actions.
- Separate `confirmation_items` for safety, ethics, equipment availability, prospective vendor/booking terms, and expert sign-off; never write unconfirmed items as executable facts.

## 5. Deterministic CLI & Delivery Gate (Python 3.9+ Stdlib)
Run `scripts/exp_task_audit.py` concisely (budget-safe; never let a helper error block `result.json`):

```bash
python3 scripts/exp_task_audit.py inventory /input -o /app/work/inventory.json
python3 scripts/exp_task_audit.py verify-experiment /app/work/experiment_spec.json -o /app/work/experiment-audit.json
python3 scripts/exp_task_audit.py verify-result /app/output/result.json -o /app/output/result-audit.json
```

- **Typed uncertainties:** Log every gap in `uncertainties` as `{id, category, severity, affected_ids, description}` using controlled categories (`missing_data`, `infeasible_domain`, `constraint_conflict`, `design_collinearity`, `safety_confirmation`, `prospective_assumption`, etc.).
- **Honest status enforcement:** Whenever domains conflict, sources/replicates/baseline data are missing, budgets tighten, or safety/booking confirmations remain pending, set `status` to `partial`, `partial_with_conflicts`, or `insufficient_evidence` (never `complete`).
- **Final self-check:** Recompute runs and cost for one plan directly from raw contract numbers, confirm `|r| < 0.95` design orthogonality, verify zero fabricated response estimates and zero bare filenames in `sources[]`, complete `references/scorecard.md`, and pass `verify-result` (exit `0`).
- **References & templates:** See `references/scorecard.md` for the 100-point rubric checklist, `README.md` for CLI options, and `example/` for minimal synthetic orthogonal-DoE schemas (never treat `example/` as formal case answers).
