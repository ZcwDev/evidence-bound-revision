# Experimental Anomaly Audit — R5 Self-Audit Scorecard

Complete this checklist and pass `scripts/experiment_audit.py verify-result` before finalizing `result.json`.

## 1. Provenance, Portable Paths & Contract Integrity
- [ ] `result.json` preserves exact `case_id`, valid `status`, and all `output_contract` fields/types.
- [ ] Every entry in `sources` uses a **portable relative path** (no `/Users/...`, `/tmp/...`, `C:\...`, or `..`) and a verified 64-hex `sha256` digest (unless explicitly marked `available: false`).
- [ ] Multi-sheet `.xlsx` inputs were inventoried via `xlsx-manifest` (all tabs, hidden sheets, row counts accounted for).
- [ ] Experimental units, repeated-measure structure, units, and exclusions match source materials (no silent pooling of technical replicates).
- [ ] At least one key numeric metric and one anomaly location were independently recomputed directly from raw data.

## 2. Per-Record Isolation & Non-Zero-Filling
- [ ] `reconcile-endpoints` isolates bad rows (`id_conflict`, `time_conflict`, `unit_conflict`, `duplicate_record_id`, `invalid_numeric_value`) into `conflicts` while preserving all clean `verified_endpoints`.
- [ ] Blank or missing replicate cells are **never zero-filled** (`zero_filled_missing_cells: false`; missing cells remain isolated/null and documented).
- [ ] Every flagged anomaly specifies sample/batch/channel/time, source row(s), raw value, comparison cohort and `n`, baseline, signed departure, explicit threshold (domain threshold first; `control_audit.py` MAD screen only if none exists), sensitivity with/without flagged rows, and overturn criteria.

## 3. Computational & Solver Integrity
- [ ] `paired-cv` results keep `paired_metrics` (fold-level `delta_b_minus_a`, wins/ties) **explicitly separated** from `unpaired_metrics` (per-estimator mean/SD across available folds).
- [ ] Scaling/fitting occurred strictly inside each training fold (`leakage_free: true`), and split variability is distinguished from population uncertainty.
- [ ] NumPy `linalg.lstsq` comparisons (`least_squares_call.py`) keep default-omitted `fit_lstsq(A, y)` separate from explicit `rcond` arms, with array SHA-256, warnings, rank, singular values, and recomputed SSE.

## 4. Ranked Causes, Follow-Up Budget & Honest Status
- [ ] Data/processing anomalies are separated from candidate instrument/method/batch/sample causes; causes are ranked by discriminating evidence (supporting, counterevidence, missing evidence, confounding).
- [ ] Follow-up plans count every new acquisition conservatively (paired references, repeats, restoration checks, aborts) within resource caps, and place safety/ethics/unconfirmed calibrations in confirmation items.
- [ ] Honest `partial` / `partial_with_conflicts` / `insufficient_evidence` status is enforced whenever negative controls fail, endpoints conflict, CV leakage/pairing issues exist, or raw sheets/replicates are missing.
- [ ] Every uncertainty in `uncertainties` is typed: `{id, category, severity, affected_ids, description}`.
- [ ] `python3 scripts/experiment_audit.py verify-result /app/output/result.json` exited `0` (`passed: true`).
