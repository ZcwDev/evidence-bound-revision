# Experimental Anomaly Audit — R4 Self-Audit Scorecard

Use this checklist before finalizing `result.json` and any supporting artifacts. Every item must be backed by observable source evidence—never fabricated values.

## 1. Provenance & Contract Integrity
- [ ] `result.json` preserves exact `case_id` and all `output_contract` fields and types.
- [ ] Every source file used has path, SHA-256 (or version), and exact sheet/cell/line locators.
- [ ] Multi-sheet `.xlsx` inputs were inventoried (`xlsx-manifest`) so all tabs, hidden sheets, and row counts are accounted for.
- [ ] Units, experimental units, repeated-measure structure, and exclusions match the original materials (no silent pooling of technical replicates).
- [ ] At least one key numeric metric and one anomaly location were independently recomputed directly from raw data.

## 2. Per-Record Isolation & Anomaly Localization
- [ ] Endpoint reconciliation (`reconcile-endpoints`) isolates conflicting rows (`id_conflict`, `time_conflict`, `unit_conflict`, `duplicate_record_id`, `invalid_numeric_value`) into `conflicts` without discarding clean `verified_endpoints`.
- [ ] Every flagged anomaly specifies: sample/batch/channel/time, source row(s), raw value, comparison cohort and `n`, baseline, signed departure, explicit threshold (domain threshold first; robust MAD screen only if none is specified), and what evidence would overturn the flag.
- [ ] Sensitivity of the conclusion to excluding vs. retaining flagged records is explicitly stated.

## 3. Trend & Computational Experiment Integrity
- [ ] Trend statements include matched interval, direction, endpoints, magnitude, units, support (`n`), and estimation uncertainty.
- [ ] For computational / CV experiments (`paired-cv`):
  - [ ] Split/seed, estimator hyperparameters, and software versions are recorded.
  - [ ] Preprocessing/scaling/fitting occurred strictly inside each training fold (`leakage_free: true`, no cross-fold sample overlap).
  - [ ] Per-fold scores, across-fold mean/SD, and paired fold-level deltas (`delta_b_minus_a`) are reported; split variability is distinguished from population uncertainty.
- [ ] For NumPy `linalg.lstsq` comparisons (`least_squares_call.py`): default-omitted calls vs. explicit `rcond` calls are recorded separately with input array SHA-256, warnings, rank, singular values, and recomputed SSE.

## 4. Ranked Causes, Verification Steps & Follow-Up Plan
- [ ] Verified data/processing anomalies are separated from candidate instrument, method, batch, or sample causes.
- [ ] Candidate causes are ranked by discriminating evidence, each with: supporting evidence, counterevidence, missing evidence, and confounding/correlation-vs-causation risks.
- [ ] Immediate reinspection actions name exact files, columns/fields, logs, and pass/fail criteria executable by a second person.
- [ ] Follow-up experiments account conservatively for every new acquisition (including references, repeats, restoration checks, and abort conditions) within resource/budget caps.

## 5. Honest Status, Limits & Confirmation Gates
- [ ] Overall status honestly reflects coverage (`complete`, `partial`, `partial_with_conflicts`, or `blocked`).
- [ ] Safety, ethics, equipment availability, unconfirmed calibration, and unapproved parameter changes are explicitly placed in confirmation items rather than stated as executable facts.
- [ ] Helper scripts (`scripts/experiment_audit.py`) were run at most twice per case and never blocked delivery of valid outputs.
