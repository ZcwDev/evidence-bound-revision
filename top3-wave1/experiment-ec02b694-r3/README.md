# Bounded Experimental Parameter Optimization Skill (`bounded-param-optimization`, r3)

Competition Skill package for **Bohrium 2026-12 Experiment Track (`challenge-ec02b694`: 实验参数优化建议)**.

## Purpose & Scope
This Skill guides an AI Agent through a fast single-pass workflow converting fixed research goals, scientific sources, equipment/material/safety constraints, and organizer prospective resource/price/booking contracts into an actionable, independently auditable bounded parameter optimization package:
- Intersected **finite parameter domains** (`equipment`, `material`, `safety`, `target`), discrete sets, coupled linear/mutex rules, and explicit **constraint slack / safety margins** (`margin = limit - actual`, flagging negative slack as infeasible).
- **Orthogonal non-collinear DoE run matrices** (`|r| < 0.95` overall and per categorical stratum) across **3 versioned candidate plans** (`v1`, `v2`, `v3`) without duplicating shared domain/constraint/contract tables.
- **Exact real arithmetic** (`total_runs`, `batches`, `machine_hours`, `wall_hours`, `total_cost`) and **Pareto-dominance verification** (never claiming Pareto-optimal if another feasible candidate dominates on all objectives).
- **Parameter-space sensitivity / robustness bounds** (`sensitivity_analysis` identifying the tightest-tolerance parameter before violating a constraint) and a concrete **prospective confirmation-run gate** (`confirmation_experiment` with `prospective_only: true`, zero fabricated outcomes).
- **Anti-fabrication epistemic boundaries**: forbids ungrounded synthetic predictions when prior/calibration data is missing, forbids zero-filling missing cells, and enforces honest `status` (`partial` / `needs_verification` / `partial_with_conflicts` / `insufficient_evidence`).

## Package Layout
- `SKILL.md`: Ultra-lean single-pass agent workflow (`<= 52` lines, valid YAML frontmatter).
- `scripts/exp_task_audit.py`: Pure Python 3.9+ stdlib deterministic audit CLI (non-blocking by default: exits `0` with structured `errors`/`warnings`; pass `--strict` to exit `1` on errors).
- `references/scorecard.md`: Pre-delivery self-audit checklist mapped to the 100-point rubric.
- `example/`: Clearly labeled **synthetic** example inputs, spec, and verified `result.json` (never formal case answers).

## CLI Usage (`scripts/exp_task_audit.py`)
Requires Python 3.9+ (stdlib only; no external dependencies). Default mode is **non-blocking** (exits `0` with structured JSON `errors` and `warnings`); add `--strict` to exit `1` when errors exist.

1. **Single-pass final result audit (recommended 1-call workflow):**
   ```bash
   python3 scripts/exp_task_audit.py verify-result /app/output/result.json -o /app/output/result-audit.json
   ```
2. **Optional standalone subcommands:**
   ```bash
   python3 scripts/exp_task_audit.py inventory /input -o /app/work/inventory.json
   python3 scripts/exp_task_audit.py verify-experiment /app/work/experiment_spec.json -o /app/work/experiment-audit.json
   ```
   Add `--strict` to any subcommand to enforce exit code `1` on errors.

## Output Contract Summary (`result.json`)
Preserves `case_id` and all native `output_contract` fields verbatim, including:
- `status`: `complete`, `partial`, `needs_verification`, `partial_with_conflicts`, `insufficient_evidence`, or `failed`.
- `sources`: Portable directory-prefixed relative POSIX paths (e.g., `inputs/case.json`) + 64-hex SHA-256 digests.
- `experimental_plan`: Shared `parameter_domains`, `coupled_constraints`, `resource_contract`, `objectives`, 3 versioned `candidate_plans` (`v1`, `v2`, `v3`), `sensitivity_analysis`, and `confirmation_experiment` (`prospective_only: true`).
- `evidence_and_risks`, `confirmation_items`, typed `uncertainties`, and `change_records`.
