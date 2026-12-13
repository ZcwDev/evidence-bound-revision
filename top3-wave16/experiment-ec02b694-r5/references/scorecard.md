# Self-Audit Scorecard (`bounded-param-optimization`, challenge-ec02b694, r5)

Complete this checklist before finalizing `/app/output/result.json`.

## A. Core Judging Gate (3 Essentials)
- [ ] **Feasible Domain, Worst-Row Constraint Slack & Dual Orthogonal DoE Compliance:** Every recommended parameter and every `run_matrix` row in all 3 versioned candidate plans falls inside the intersected effective feasible domain (`equipment`, `material`, `safety`, `target` bounds), matches units, respects step granularity / `allowed_values`, satisfies all coupled/mutex constraints with non-negative **worst-row slack** (`margin = limit - actual >= 0`) computed across **EVERY row in `run_matrix`** (NEVER anchor-only!) for parameter bounds, coupled rules, and resource caps (`max_budget`, `max_machine_hours`, `max_wall_hours`, `max_runs`), identifies the worst-row tightest parameter/constraint margin without inflation, covers `>= 2` levels per numeric screening factor, maintains pairwise Pearson `|r| < 0.95` overall and per categorical stratum, and explicitly reports `max_abs_pearson_r` on **BOTH** design-only rows AND all-rows `run_matrix`.
- [ ] **Grounded Collinearity-Safe Modeling, Missing-Cell Recovery, Pareto & Cost Accounting:** Every trade-off is supported by explicit response metric definitions (formula, unit consistent across objectives/predictions, fluctuation, direction), verified non-dominated Pareto frontier, prospective confirmation-run protocol (`prospective_only: true`, zero fabricated outcomes), and exact recomputed real arithmetic (`total_runs`, `batches`, `machine_hours`, `wall_hours`, `total_cost`). When historical inputs are strongly collinear (`|r| > 0.80`) or small-sample (`n <= 5`), NEVER fit a `df = 1` overparameterized OLS with flat `±2*RMSE` intervals—use a parsimonious 1- or 2-factor model (`df >= 2`) with leverage-adjusted `se_pred` and exact `t_{0.975, df}` quantiles. Include a dedicated **recovery run** in the refinement plan for any historical run with a missing response cell (e.g., `H05`) while keeping the historical cell `null` (never zero-filled). When `has_historical_response_data: false`, `estimate` is `null` (`unobserved_no_historical_data`) with zero synthetic yield predictions.
- [ ] **Independent Reproducibility:** Candidate generation, search strategy (`method`, `initial_points_rule`, update rule, `stopping_criterion`), version history (`v1`/`v2`/`v3`), portable prefixed source paths (`inputs/...`) + 64-hex SHA-256 digests, and deterministic CLI audits (`inventory`, `verify-experiment`, `verify-result`) can be re-run independently with identical results.

## B. Rubric Alignment (100 pts)
1. **实际效果 (40 pts):**
   - [ ] Task completeness (15): Full actionable plan with hypotheses, variables, controls, steps, parameters, `run_matrix`, resources, readout & stopping criteria.
   - [ ] Correctness (15): Zero out-of-bounds values, zero unit mismatches, zero anchor-only safety-margin inflation, dual design-only + all-rows `max_abs_pearson_r` (`|r| < 0.95`), `df >= 2` leverage-adjusted intervals when historical `|r| > 0.80` or `n <= 5`, zero fabricated predictions, zero arithmetic drift, valid Pareto ranking.
   - [ ] Completeness (5): Covers key parameters, response metrics, search strategy, experimental cost, risks, and exceptions.
   - [ ] Verifiability (5): Portable directory-prefixed POSIX source paths (`inputs/...`, no bare filenames) + 64-hex SHA-256 digests + reproducible audit outputs.
2. **使用增益 (25 pts):**
   - [ ] Reduces infeasible candidates, confounded screening runs, manual rework, and budget overruns compared with ad-hoc experience lists.
   - [ ] Explicitly quantifies trade-offs across 3 versioned candidate plans using grounded or observable metrics.
3. **创新增益 (15 pts):**
   - [ ] Constraint-aware domain intersection (`effective_domains`) + coupled/mutex verification + DoE collinearity/coverage auditing + anti-fabrication gating + joint cost-response Pareto auditing.
4. **可靠体验 (10 pts):**
   - [ ] Explicit handling of infeasible domains, constraint conflicts, missing data (keep `null`, never zero-fill, plus missing-cell recovery run in refinement plan), equipment faults, and contradictory metrics (`degrade` / `escalate_human` / `abort`).
   - [ ] Strict epistemic boundary: prospective contracts and predicted responses are never claimed as executed lab runs, vendor quotes, safety approvals, or measured future responses.
5. **生态贡献 (10 pts):**
   - [ ] Clean UTF-8 text package, pure Python 3.9+ stdlib CLI, synthetic `example/`, and documented schema/limits.

## C. Delivery Gate
- [ ] `python3 scripts/exp_task_audit.py verify-result /app/output/result.json -o /app/output/result-audit.json --strict` exits `0` (`errors: []`; default invocation without `--strict` is non-blocking `exit 0`).
- [ ] `status` is honest (`partial`, `partial_with_conflicts`, or `insufficient_evidence` whenever conflicts, missing data, or pending confirmation items exist).
- [ ] Every `uncertainties` item uses `{id, category, severity, affected_ids, description}`.
