# Bounded Experimental Parameter Optimization Skill (`bounded-param-optimization`)

Competition Skill package for **Bohrium 2026-12 Experiment Track (`challenge-ec02b694`: 实验参数优化建议)**.

## Purpose & Scope
This Skill guides an AI Agent to convert fixed research goals, scientific sources, equipment/material/safety constraints, and organizer prospective resource/price/booking contracts into an actionable, independently auditable bounded parameter optimization package:
- Intersected **finite parameter domains** (equipment range, material tolerance, safety threshold, step size, discrete sets, coupled linear and mutual-exclusion constraints).
- **3 versioned candidate plans** (`v1`, `v2`, `v3`) with explicit search strategies, update rules, stopping criteria, controls, and step-by-step protocols.
- **Exact real arithmetic** for total runs (design points × replicates + controls + confirmation + contingency), parallel batches, machine hours, wall-clock hours, and total cost against caps.
- **Pareto trade-off analysis** across response metrics and cost, with disclosed prediction basis and uncertainty.
- **Strict epistemic honesty**: prospective planning scenarios are never claimed as executed lab runs, actual vendor quotes, granted safety approvals, or measured future responses; missing historical/replicate cells are never zero-filled.

## Package Layout
- `SKILL.md`: Concise agent workflow instructions (50–65 lines, YAML frontmatter).
- `scripts/exp_task_audit.py`: Pure Python 3.9+ standard-library deterministic audit CLI (zero external dependencies).
- `references/scorecard.md`: Pre-delivery self-audit checklist mapped to the 100-point rubric.
- `example/`: Clearly labeled **synthetic** example inputs, spec, and verified `result.json` (never formal case answers).

## CLI Usage (`scripts/exp_task_audit.py`)
Requires Python 3.9+ (stdlib only; no `pip install` needed).

1. **Inventory inputs** (portable relative POSIX paths, 64-hex SHA-256, CSV blank-cell detection, JSON keys, XLSX hidden-sheet detection):
   ```bash
   python3 scripts/exp_task_audit.py inventory /input -o /app/work/inventory.json
   ```
2. **Verify experiment specification & 3 versioned candidate plans** (finite domains, coupled/mutex constraints, real resource/cost/time arithmetic, Pareto frontier, epistemic checks):
   ```bash
   python3 scripts/exp_task_audit.py verify-experiment /app/work/experiment_spec.json -o /app/work/experiment-audit.json
   ```
   (Also accepts `--spec <path>`.)
3. **Verify final `result.json`** (contract fields, portable SHA-256 sources, typed `uncertainties`, non-zero-filling, epistemic boundaries, embedded plan audit, honest `status` enforcement):
   ```bash
   python3 scripts/exp_task_audit.py verify-result /app/output/result.json -o /app/output/result-audit.json
   ```
   (Also accepts `--result <path>`.)

Exit codes: `0` = passed with zero violations; `2` = one or more violations detected (details in JSON `violations`).

## Output Contract Summary (`result.json`)
Every case emits a structured JSON object preserving `case_id` and all original `output_contract` fields, including:
- `status`: One of `complete`, `partial`, `partial_with_conflicts`, `insufficient_evidence`, `failed` (`complete` is rejected whenever conflicts, missing data, or pending confirmation items exist).
- `sources`: List of `{path, sha256, availability, ...}` using portable relative POSIX paths and 64-hex SHA-256 digests.
- `experimental_plan`: Hypotheses, variables, controls, protocol steps, `parameter_domains`, `coupled_constraints`, `resource_contract`, `objectives`, and 3 versioned `candidate_plans` (`v1`, `v2`, `v3`).
- `evidence_and_risks`: Source-grounded rationale, risk register, conflict/infeasibility analysis, and abort/degradation/escalation triggers.
- `confirmation_items`: Explicit safety, ethics, equipment availability, vendor/booking, and expert sign-off gates (`status: "pending"` until confirmed).
- `uncertainties`: Typed list of `{id, category, severity, affected_ids, description}`.
- `change_records`: Versioned rationale comparing `v1`, `v2`, and `v3`.

## Limitations & Failure Handling
- **Infeasible domains / constraint conflicts**: When effective bounds are empty (`eff_min > eff_max`) or coupled constraints cannot be satisfied simultaneously, the CLI flags `infeasible_domain` and recommends `insufficient_evidence` instead of fabricating an optimum.
- **Missing data**: Blank historical or replicate cells are preserved and flagged; zero-filling is strictly forbidden and rejected by `verify-result`.
- **Non-applicable scope**: Does not execute physical laboratory instruments, issue legal/safety approvals, or replace domain-expert sign-off.
