# Self-Audit Scorecard (`bounded-param-optimization`, challenge-ec02b694)

Complete this checklist before finalizing `/app/output/result.json`.

## A. Core Judging Gate (3 Essentials)
- [ ] **Feasible Domain Compliance:** Every recommended parameter in all 3 versioned candidate plans falls inside the intersected effective feasible domain (`equipment`, `material`, `safety`, `target` bounds), matches units, respects step granularity / `allowed_values`, and satisfies all coupled/mutex constraints.
- [ ] **Metric & Cost Accounting:** Every trade-off is supported by explicit response metric definitions (formula, unit, fluctuation, direction), prediction uncertainty, and exact recomputed real arithmetic (`total_runs`, `batches`, `machine_hours`, `wall_hours`, `total_cost`) under the organizer's prospective resource/price/booking contract.
- [ ] **Independent Reproducibility:** Candidate generation, search strategy (`method`, `initial_points_rule`, update rule, `stopping_criterion`), version history (`v1`/`v2`/`v3`), and deterministic CLI audits (`inventory`, `verify-experiment`, `verify-result`) can be re-run independently with identical results.

## B. Rubric Alignment (100 pts)
1. **实际效果 (40 pts):**
   - [ ] Task completeness (15): Full actionable plan with hypotheses, variables, controls, steps, parameters, resources, readout & stopping criteria.
   - [ ] Correctness (15): Zero out-of-bounds values, zero unit mismatches, zero arithmetic drift, valid Pareto ranking.
   - [ ] Completeness (5): Covers key parameters, response metrics, search strategy, experimental cost, risks, and exceptions.
   - [ ] Verifiability (5): Portable relative POSIX source paths + 64-hex SHA-256 digests + reproducible audit outputs.
2. **使用增益 (25 pts):**
   - [ ] Reduces infeasible candidates, manual rework, and budget overruns compared with ad-hoc experience lists.
   - [ ] Explicitly quantifies metric-vs-cost trade-offs across 3 versioned candidate plans.
3. **创新增益 (15 pts):**
   - [ ] Constraint-aware domain intersection (`effective_domains`) + coupled/mutex verification + joint cost-response Pareto auditing.
4. **可靠体验 (10 pts):**
   - [ ] Explicit handling of infeasible domains, constraint conflicts, missing data (no zero-filling), equipment faults, and contradictory metrics (degrade / escalate / abort).
   - [ ] Strict epistemic boundary: prospective contracts and predicted responses are never claimed as executed lab runs, vendor quotes, safety approvals, or measured future responses.
5. **生态贡献 (10 pts):**
   - [ ] Clean UTF-8 text package, pure Python 3.9+ stdlib CLI, synthetic `example/`, and documented schema/limits.

## C. Delivery Gate
- [ ] `python3 scripts/exp_task_audit.py verify-result /app/output/result.json -o /app/output/result-audit.json` exits `0`.
- [ ] `status` is honest (`partial`, `partial_with_conflicts`, or `insufficient_evidence` whenever conflicts, missing data, or pending confirmation items exist).
- [ ] Every `uncertainties` item uses `{id, category, severity, affected_ids, description}`.
