# Bounded Experimental Parameter Optimization Skill (`bounded-param-optimization`, r5)

Competition Skill package for **Bohrium 2026-12 Experiment Track (`challenge-ec02b694`: 实验参数优化建议)**.

## Purpose & Scope
This Skill guides an AI Agent to convert fixed research goals, scientific sources, equipment/material/safety constraints, and organizer prospective resource/price/booking contracts into an actionable, independently auditable bounded parameter optimization package:
- Intersected **finite parameter domains** (equipment range, material tolerance, safety threshold, step size, discrete sets, coupled linear and mutual-exclusion constraints) with explicit **worst-row constraint slack / safety margins** (`margin = limit - actual`) computed across **EVERY row in `run_matrix`** (never anchor-only; rejects safety-margin inflation and negative slack).
- **Orthogonal non-collinear DoE run matrices & dual `|r|` reporting**: validates every row of each plan's `run_matrix` against domains and coupled constraints, audits factor coverage, rejects collinear designs (`|r| >= 0.95` overall or per categorical stratum), and computes `max_abs_pearson_r` on **BOTH** design-only rows and all-rows `run_matrix`.
- **Collinearity-safe modeling & missing-cell recovery**: when historical inputs have `|r| > 0.80` or `n <= 5`, requires a parsimonious 1- or 2-factor model (`df >= 2`) with leverage-adjusted `se_pred` and `t_{0.975, df}` quantiles (never `df = 1` OLS with flat `±2*RMSE`), plus a dedicated recovery run in the refinement plan for any historical run with a missing response cell (keeping the historical cell `null`).
- **3 versioned candidate plans** (`v1`, `v2`, `v3`) with explicit search strategies, update rules, stopping criteria, controls, step-by-step protocols, and **Pareto-dominance verification** (never claiming an infeasible or strictly dominated plan is Pareto-optimal).
- **Exact real arithmetic** for total runs (`design_points * replicates + controls + confirmation + contingency`), parallel batches, machine hours, wall-clock hours, and total cost against caps (`max_budget`, `max_machine_hours`, `max_wall_hours`, `max_runs`), plus objective/prediction unit consistency.
- **Anti-fabrication epistemic boundaries**: forbids ungrounded synthetic response predictions (e.g., invented yield indices or `+X%` gains) whenever no historical response data is provided (`has_historical_response_data: false`); forbids zero-filling missing cells and fabricated future outcome keys; never claims prospective plans or confirmation protocols as executed lab runs, vendor quotes, safety approvals, or measured future responses.
- **Portable source provenance**: enforces directory-prefixed relative POSIX paths (e.g., `inputs/case.json`, never bare filenames) and verified 64-hex SHA-256 digests.

## Package Layout
- `SKILL.md`: Concise agent workflow instructions (50–58 lines, YAML frontmatter).
- `scripts/exp_task_audit.py`: Pure Python 3.9+ standard-library deterministic audit CLI (zero external dependencies; non-blocking `exit 0` by default, `--strict` exits `1` on errors).
- `references/scorecard.md`: Pre-delivery self-audit checklist mapped to the 100-point rubric.
- `example/`: Clearly labeled **synthetic** example inputs, orthogonal spec, and verified `result.json` (never formal case answers).

## CLI Usage (`scripts/exp_task_audit.py`)
Requires Python 3.9+ (stdlib only; no `pip install` needed).

1. **Inventory inputs** (portable prefixed relative POSIX paths, 64-hex SHA-256, CSV blank-cell detection, JSON keys, XLSX hidden-sheet detection):
   ```bash
   python3 scripts/exp_task_audit.py inventory /input -o /app/work/inventory.json
   ```
   (Optional `--prefix <dir>` overrides the default `inputs` / directory-name prefix.)
2. **Verify experiment specification & 3 versioned candidate plans** (finite domains, coupled/mutex constraints, `run_matrix` row validity, DoE collinearity `|r| < 0.95` & factor coverage, real resource/cost/time arithmetic, Pareto frontier, anti-fabrication checks):
   ```bash
   python3 scripts/exp_task_audit.py verify-experiment /app/work/experiment_spec.json -o /app/work/experiment-audit.json
   ```
   (Also accepts `--spec <path>`.)
3. **Verify final `result.json`** (contract fields, portable prefixed SHA-256 sources, typed `uncertainties`, non-zero-filling, epistemic boundaries, embedded plan audit, honest `status` enforcement):
   ```bash
   python3 scripts/exp_task_audit.py verify-result /app/output/result.json -o /app/output/result-audit.json
   ```
   (Also accepts `--result <path>`.)

Exit codes: `0` by default (non-blocking, with structured `passed`, `errors`, `violations`, and `warnings` in JSON output); pass `--strict` to exit `1` when one or more errors/violations are detected.

## Output Contract Summary (`result.json`)
Every case emits a structured JSON object preserving `case_id` and all original `output_contract` fields, including:
- `status`: One of `complete`, `partial`, `partial_with_conflicts`, `insufficient_evidence`, `failed` (`complete` is rejected whenever conflicts, missing data, or pending confirmation items exist).
- `sources`: List of `{path, sha256, availability, ...}` using portable directory-prefixed relative POSIX paths (e.g., `inputs/case.json`) and 64-hex SHA-256 digests.
- `experimental_plan`: Hypotheses, variables, controls, protocol steps, `has_historical_response_data`, `parameter_domains`, `coupled_constraints`, `resource_contract`, `objectives`, and 3 versioned `candidate_plans` (`v1`, `v2`, `v3`) with non-collinear `run_matrix` designs.
- `evidence_and_risks`: Source-grounded rationale, risk register, conflict/infeasibility analysis, and abort/degradation/escalation triggers.
- `confirmation_items`: Explicit safety, ethics, equipment availability, vendor/booking, and expert sign-off gates (`status: "pending"` until confirmed).
- `uncertainties`: Typed list of `{id, category, severity, affected_ids, description}`.
- `change_records`: Versioned rationale comparing `v1`, `v2`, and `v3`.

## Limitations & Failure Handling
- **No historical response data**: When inputs provide zero historical response measurements, set `has_historical_response_data: false` and `estimate: null` with `basis: "unobserved_no_historical_data"`; `verify-experiment` rejects synthetic response estimates and evaluates Pareto trade-offs on observable planning metrics.
- **Infeasible domains / constraint conflicts**: When effective bounds are empty (`eff_min > eff_max`) or coupled constraints cannot be satisfied simultaneously, the CLI flags `infeasible_domain` and recommends `insufficient_evidence` instead of fabricating an optimum.
- **Collinear DoE designs**: Screening or multi-factor `run_matrix` designs with pairwise Pearson `|r| >= 0.95` (overall or within any categorical stratum) are rejected to prevent confounded main effects.
- **Missing data**: Blank historical or replicate cells are preserved and flagged; zero-filling is strictly forbidden and rejected by `verify-result`.
- **Non-applicable scope**: Does not execute physical laboratory instruments, issue legal/safety approvals, or replace domain-expert sign-off.
