# Experimental Anomaly Audit — R7 Self-Audit Scorecard

Review this checklist and inspect the output of `python3 /skills/weekly-skill/scripts/experiment_audit.py verify-result /app/output/result.json` before finalizing. Every item must be backed by observable source evidence—never fabricated values.

## 1. Provenance, Multi-Format Coverage & Contract Integrity
- [ ] `result.json` preserves the exact `case_id`, an honest `status`, and all native `output_contract` fields and types verbatim.
- [ ] Sources record clear paths (`/input/...`, `/app/...`, or relative POSIX), sheet/cell/line locators, and SHA-256 or version when computed.
- [ ] Multi-sheet `.xlsx` inputs were inventoried via `xlsx-manifest` (all tabs, hidden sheets, row counts accounted for); workbook summary values were reconciled against the raw endpoint table, and raw traces/method scripts/papers were reconciled against summary tables.
- [ ] Experimental units, repeated-measure structure, units, and exclusions match source materials (no silent pooling of technical replicates; unresolved unit/method/threshold ambiguities retained explicitly).
- [ ] At least one key numeric metric and one anomaly location were independently recomputed directly from raw data.

## 2. Per-Record Isolation, Controls & Non-Zero-Filling
- [ ] `reconcile-endpoints` isolates bad rows (`id_conflict`, `time_conflict`, `unit_conflict`, `duplicate_record_id`, `invalid_numeric_value`) into `conflicts` while preserving all clean `verified_endpoints`.
- [ ] Blank or missing replicate cells are **never zero-filled** (`zero_filled_missing_cells: false`; missing cells remain isolated/null and documented).
- [ ] Every flagged anomaly specifies sample/batch/channel/time, source row(s), raw value, comparison cohort and `n`, baseline, signed departure, explicit threshold (domain threshold first; `/skills/weekly-skill/control_audit.py` MAD screen only if none exists), sensitivity with/without flagged rows, and overturn criteria.
- [ ] If no domain acceptance threshold exists, the deliverable says so and reports only descriptive departures instead of inventing a pass/fail limit.

## 3. Trend, Computational CV & Numerical Solver Integrity
- [ ] Trend statements include matched interval, direction, endpoints, inflection/plateau, magnitude, units, support (`n`), fitting method, and uncertainty.
- [ ] `paired-cv` results keep `paired_metrics` (fold-level `delta_b_minus_a`, wins/ties) separated from `unpaired_metrics` (per-estimator mean/SD); preprocessing/scaling/fitting occurred strictly inside each training fold, and split variability is distinguished from population uncertainty.
- [ ] Each detected leakage case is quantified twice: after dropping the duplicated sample row from the affected fold, and on uncontaminated folds only; the deliverable states whether the estimator advantage survives and at what magnitude.
- [ ] NumPy `linalg.lstsq` comparisons (`/skills/weekly-skill/least_squares_call.py`) keep the default-omitted `fit_lstsq(A, y)` separate from explicit `rcond` arms on identical in-memory arrays, with array SHA-256, warnings, rank, singular values, and recomputed residuals in task units.

## 4. Ranked Causes, Follow-Up Budget & Honest Status
- [ ] Data/processing anomalies are separated from candidate instrument/method/batch/sample causes; each candidate carries `supporting_evidence`, `counterevidence`, missing evidence, confounding/correlation-vs-causation risks, and a lowest-cost falsifiable check.
- [ ] `rank` and `severity` agree for every candidate, or an explicit ranking basis is written down (for example, reproducibility impact outranks a local numeric deviation).
- [ ] Immediate reinspection actions name exact files, columns/fields, logs, and pass/fail checks executable by a second person; follow-up plans count every new acquisition conservatively within resource caps, with safety/ethics/unconfirmed calibrations in confirmation items.
- [ ] Honest `partial` / `partial_with_conflicts` / `insufficient_evidence` / `blocked` status is enforced whenever negative controls fail/contaminate, controls are missing/insufficient, endpoints conflict, CV leakage/pairing issues exist, or raw sheets/replicates are missing.
- [ ] `result.json` contains no helper command lines, CLI flags, script names, or `work/` artifact references; only domain evidence and source locations.
- [ ] `verify-result` reports `errors: []` (`passed: true`), and helper scripts were run at most twice per case without blocking delivery.
