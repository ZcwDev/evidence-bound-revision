# Scientific Data Cleaning & Processing — Pre-Delivery Scorecard

Use this checklist before finalizing `/app/output/result.json`. Never fabricate scores or hidden gold files; record only verifiable execution evidence.

## 1. Actual Effect (40 pts)
- [ ] **Direct raw-data & workorder execution**: Actual files under `/input` (raw tables, data dictionary, per-metric unit/QC rules, cleaning workorder) were inspected with SHA-256 recorded, processed in `/app/work`, and deliverables written to `/app/output`.
- [ ] **Explicit missing-value taxonomy**: `true_zero`, `below_lod`, `not_detected`, `entry_missing` (blank/NA/sentinels like `-999`), and `invalid_token` were distinguished; missing/invalid values were never silently zero-filled or imputed.
- [ ] **Row-conservation & report parity**: `raw_rows == kept_rows + dropped_rows + quarantined_rows` holds exactly, and every count/hash in the quality report reconciles against the actual output tables via `cleaning_audit.py verify-cleaning`.
- [ ] **Reproducible & reversible provenance**: Every cell edit, unit conversion, row drop, and quarantine is recorded with `before`, `after`, and `reason`/`rule_id` in `change_log.jsonl`.

## 2. Usage Gain (25 pts)
- [ ] **Near-duplicate & unit normalization**: Case/whitespace/unit-variant near-duplicates were detected and resolved deterministically; equivalent unit variants (`mg/L` vs `ug/mL`/`μg/mL`) were harmonized without silent precision loss.
- [ ] **Outlier & QC transparency**: Physical/QC rule violations were quarantined or flagged with explicit rationale rather than silently deleted.
- [ ] **Budget discipline**: `cleaning_audit.py` invoked at most 3 times per case; non-zero audit exits logged as evidence without blocking honest delivery.

## 3. Innovation Gain (15 pts)
- [ ] **Zero-fill & silent-drop traps caught**: Automated audit rejects missing/sentinel-to-zero conversions, prohibited imputation, residual sentinel codes, and undocumented row drops.
- [ ] **Encoding & structure resilience**: Non-UTF-8 bytes, BOMs, mixed line endings, and ragged CSV rows are logged in `encoding_anomalies` / `ragged_rows` without crashing profiling.
- [ ] **Report-to-table self-verification**: Quality report numbers and SHA-256 digests are cross-checked directly against the output CSVs rather than written from prose estimates.

## 4. Reliable Experience (10 pts)
- [ ] **Non-destructive raw safety**: Original input files under `/input` are never modified or overwritten in place.
- [ ] **Honest status contract**: `cleaning_audit.py verify-result` confirms `case_id`, portable relative `sources` with SHA-256, typed `uncertainties`, and `partial`/`insufficient_evidence` whenever raw files, dictionary, units, or workorder rules are missing or unrecoverable.

## 5. Ecosystem Contribution (10 pts)
- [ ] **Zero-dependency stdlib tool**: `scripts/cleaning_audit.py` runs on stock Python 3.9+ without external packages.
- [ ] **Clear documentation & synthetic example**: `SKILL.md`, `README.md`, and `example/` match the shipped CLI and clearly label all example files as synthetic.
