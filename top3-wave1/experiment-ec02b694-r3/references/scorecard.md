# Self-Audit Scorecard (`bounded-param-optimization`, challenge-ec02b694, r3)

Complete this checklist before finalizing `/app/output/result.json`.

## A. Core Judging Gate (3 Essentials)
- [ ] **Feasible Domain, Constraint Slack & Orthogonal DoE:** Every recommended parameter and `run_matrix` row in all 3 versioned plans falls inside the intersected effective feasible domain (`equipment`, `material`, `safety`, `target`), satisfies coupled/mutex constraints, has non-negative slack (`margin = limit - actual >= 0`) on every budget/time/run/parameter/coupled bound, covers `>= 2` levels per numeric screening factor, and maintains pairwise Pearson `|r| < 0.95` overall and per stratum.
- [ ] **Pareto Rigor, Sensitivity & Confirmation Gate:** True Pareto frontier verified across feasible candidates (no dominated plan claimed Pareto-optimal); `sensitivity_analysis` identifies the tightest-tolerance parameter before violating a constraint; `confirmation_experiment` specifies a concrete prospective confirmation gate (`prospective_only: true`, zero fabricated outcomes).
- [ ] **Grounded Metrics, Cost Accounting & Reproducibility:** Exact recomputed real arithmetic (`total_runs`, `batches`, `machine_hours`, `wall_hours`, `total_cost`); numeric response estimates emitted ONLY when grounded (`historical_fit`/`surrogate_model`/`literature_prior` + uncertainty); portable directory-prefixed POSIX source paths (`inputs/...`) + 64-hex SHA-256 digests; native `output_contract` fields preserved without duplicating shared tables across plans.

## B. Rubric Alignment (100 pts)
1. **实际效果 (40 pts):** Actionable 3-version plans, zero negative slack, zero collinearity confounding, zero fabricated outcomes, verified Pareto frontier, sensitivity bounds, and confirmation-run specification.
2. **使用增益 (25 pts):** Eliminates infeasible/dominated/collinear candidates and budget overruns; quantifies explicit trade-offs and safety margins.
3. **创新增益 (15 pts):** Domain intersection + explicit slack accounting (`margin = limit - actual`) + Pareto-dominance verification + DoE collinearity audit + local sensitivity & confirmation gating.
4. **可靠体验 (10 pts):** Explicit handling of infeasible domains, conflicts, missing data (no zero-filling), equipment faults (`degrade`/`escalate_human`/`abort`), and strict prospective epistemic boundaries.
5. **生态贡献 (10 pts):** Lean UTF-8 text package, single-pass non-blocking Python 3.9+ stdlib CLI, synthetic `example/`, and documented schema/limits.

## C. Delivery Gate
- [ ] Single-pass audit: `python3 scripts/exp_task_audit.py verify-result /app/output/result.json -o /app/output/result-audit.json` (exits `0` by default; passes with `errors: []` and exits `0` under `--strict`).
- [ ] `status` is honest (`partial`, `needs_verification`, `partial_with_conflicts`, or `insufficient_evidence` whenever calibration/prior data is missing, conflicts exist, or confirmation gates remain pending).
- [ ] Every `uncertainties` item uses `{id, category, severity, affected_ids, description}`.
