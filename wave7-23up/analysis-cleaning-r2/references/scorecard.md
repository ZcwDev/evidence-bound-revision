# Scientific Data Cleaning & Processing — Pre-Delivery Scorecard (R2)

Use this checklist before finalizing `/app/output/result.json`. Never fabricate scores or hidden gold files; record only verifiable execution evidence.

## 1. Actual Effect (40 pts)
- [ ] **Direct raw-data & workorder execution**: Actual files under `/input` (raw tables, data dictionary, per-metric unit/QC rules, cleaning workorder) were inspected with SHA-256 recorded, processed in `/app/work`, and deliverables written to `/app/output`.
- [ ] **Measurement-scoped missing-value taxonomy**: `true_zero`, `below_lod`, `not_detected`, `entry_missing` (blank/NA/sentinels like `-999`), and `invalid_token` were distinguished on measurement columns only (excluding free-text `notes`/`comment`/`description` false positives); missing/invalid values were never silently zero-filled or imputed.
- [ ] **Row-conservation & report parity**: `raw_rows == kept_rows + dropped_rows + quarantined_rows` holds exactly, and every count/hash in the quality report reconciles against the actual output tables via `cleaning_audit.py verify-cleaning`.
- [ ] **Reproducible & reversible provenance**: Every cell edit, unit conversion, row drop, and quarantine is recorded with `before`, `after`, and `reason`/`rule_id` in `change_log.jsonl`.

## 2. Usage Gain (25 pts)
- [ ] **Near-duplicate & deterministic unit normalization**: Case/whitespace/unit-variant near-duplicates were detected and resolved deterministically; equivalent unit variants (`mg/L` vs `ug/mL`/`μg/mL`) were harmonized and recorded in `unit_summary`.
- [ ] **Outlier & QC transparency**: Physical/QC rule violations were quarantined or flagged with explicit rationale rather than silently deleted.
- [ ] **Budget discipline**: `cleaning_audit.py` invoked at most 3 times per case; non-zero audit exits logged as evidence without blocking honest delivery.

## 3. Innovation Gain (15 pts)
- [ ] **Zero-fill & silent-drop traps caught**: Automated audit rejects missing/sentinel-to-zero conversions, prohibited imputation, residual sentinel codes, and undocumented row drops.
- [ ] **Encoding & structure resilience**: Non-UTF-8 bytes, BOMs, mixed line endings, and ragged CSV rows are logged in `encoding_anomalies` / `ragged_rows` without crashing profiling.
- [ ] **Report-to-table self-verification**: Quality report numbers, `unit_summary`, and SHA-256 digests are cross-checked directly against the output CSVs rather than written from prose estimates.

## 4. Reliable Experience (10 pts)
- [ ] **Non-destructive raw safety**: Original input files under `/input` are never modified or overwritten in place.
- [ ] **Raw+output provenance & structured uncertainties**: `cleaning_audit.py verify-result` confirms `case_id`, portable relative POSIX `sources[]` containing both `role: "raw_input"` and generated outputs with verified 64-hex SHA-256, structured `{id, category, severity, affected_ids, description}` `uncertainties[]`, and `partial`/`insufficient_evidence` whenever blocking gaps exist.

## 5. Ecosystem Contribution (10 pts)
- [ ] **Zero-dependency stdlib tool**: `scripts/cleaning_audit.py` runs on stock Python 3.9+ without external packages.
- [ ] **Clear documentation & synthetic example**: `SKILL.md` (50–56 lines), `README.md`, and `example/` match the shipped CLI and clearly label all example files as synthetic.
