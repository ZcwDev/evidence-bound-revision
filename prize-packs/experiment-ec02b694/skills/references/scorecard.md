# Self-Audit Scorecard (`bounded-param-optimization`, challenge-ec02b694, r2)

Complete this checklist before finalizing `/app/output/result.json`.

## A. Core Judging Gate (3 Essentials)
- [ ] **Feasible Domain & Orthogonal DoE Compliance:** Every recommended parameter and every `run_matrix` row in all 3 versioned candidate plans falls inside the intersected effective feasible domain (`equipment`, `material`, `safety`, `target` bounds), matches units, respects step granularity / `allowed_values`, satisfies all coupled/mutex constraints, covers `>= 2` levels per numeric screening factor, and maintains pairwise Pearson `|r| < 0.95` both overall and within each categorical stratum.
- [ ] **Grounded Metrics & Cost Accounting:** Every trade-off is supported by explicit response metric definitions (formula, unit, fluctuation, direction) and exact recomputed real arithmetic (`total_runs`, `batches`, `machine_hours`, `wall_hours`, `total_cost`). Numeric response estimates are ONLY emitted when grounded in historical data or cited priors; when `has_historical_response_data: false`, `estimate` is `null` (`unobserved_no_historical_data`) with zero synthetic yield predictions.
- [ ] **Independent Reproducibility:** Candidate generation, search strategy (`method`, `initial_points_rule`, update rule, `stopping_criterion`), version history (`v1`/`v2`/`v3`), portable prefixed source paths (`inputs/...`) + 64-hex SHA-256 digests, and deterministic CLI audits (`inventory`, `verify-experiment`, `verify-result`) can be re-run independently with identical results.

## B. Rubric Alignment (100 pts)
1. **实际效果 (40 pts):**
   - [ ] Task completeness (15): Full actionable plan with hypotheses, variables, controls, steps, parameters, `run_matrix`, resources, readout & stopping criteria.
   - [ ] Correctness (15): Zero out-of-bounds values, zero unit mismatches, zero collinearity confounding (`|r| < 0.95`), zero fabricated synthetic predictions, zero arithmetic drift, valid Pareto ranking.
   - [ ] Completeness (5): Covers key parameters, response metrics, search strategy, experimental cost, risks, and exceptions.
   - [ ] Verifiability (5): Portable directory-prefixed POSIX source paths (`inputs/...`, no bare filenames) + 64-hex SHA-256 digests + reproducible audit outputs.
2. **使用增益 (25 pts):**
   - [ ] Reduces infeasible candidates, confounded screening runs, manual rework, and budget overruns compared with ad-hoc experience lists.
   - [ ] Explicitly quantifies trade-offs across 3 versioned candidate plans using grounded or observable metrics.
3. **创新增益 (15 pts):**
   - [ ] Constraint-aware domain intersection (`effective_domains`) + coupled/mutex verification + DoE collinearity/coverage auditing + anti-fabrication gating + joint cost-response Pareto auditing.
4. **可靠体验 (10 pts):**
   - [ ] Explicit handling of infeasible domains, constraint conflicts, missing data (no zero-filling), equipment faults, and contradictory metrics (`degrade` / `escalate_human` / `abort`).
   - [ ] Strict epistemic boundary: prospective contracts and predicted responses are never claimed as executed lab runs, vendor quotes, safety approvals, or measured future responses.
5. **生态贡献 (10 pts):**
   - [ ] Clean UTF-8 text package, pure Python 3.9+ stdlib CLI, synthetic `example/`, and documented schema/limits.

## C. Delivery Gate
- [ ] `python3 scripts/exp_task_audit.py verify-result /app/output/result.json -o /app/output/result-audit.json` exits `0`.
- [ ] `status` is honest (`partial`, `partial_with_conflicts`, or `insufficient_evidence` whenever conflicts, missing data, or pending confirmation items exist).
- [ ] Every `uncertainties` item uses `{id, category, severity, affected_ids, description}`.
