---
name: scientific-data-cleaning-processing
description: Clean and audit scientific tabular data non-destructively from raw tables, data dictionaries, per-metric unit/QC rules and cleaning workorders, with measurement-scoped missing-value taxonomy, verified unit arithmetic, duplicate-key resolution, row conservation, reversible change logs, SHA-256 provenance and native output-contract compatibility.
---

# Scientific Data Cleaning & Processing (R3)

Work from `/input/case.json`, `task.md`, raw bytes, data dictionaries, per-metric unit/QC rules and cleaning workorders. Read actual files, never assume `quality-gold.md` exists, and treat `/input` as read-only. Transform in `/app/work`; deliver `/app/output/result.json` plus cleaned/quarantined tables, change log and quality report.

## 1. Contract and raw bytes
- Read `case_id`, `output_contract.required_fields`, dictionary and workorder before touching a cell; keep every field in `result.json`.
- Record raw SHA-256, BOM, line endings, delimiter, exact headers and `physical_line_count`.
- Decode UTF-8 strictly; per line fall back to Windows-1252 then Latin-1; log raw hex and the recovered character.
- Blank/whitespace-only physical lines are not records: exclude from `raw_rows`, report `blank_lines_skipped` and line numbers.
- Normalize header whitespace and log renames; quarantine ragged records (field count mismatch) instead of padding.

## 2. Missing-value taxonomy (measurement columns only)
Never scan `notes`/`comment`/`description`/`备注` for literal tokens. Classify each measurement cell before QC:
- `true_zero`: `0`, `0.0`.
- `below_lod`: `<LOD`, `BLQ`, `<0.05`, `<0.05 mg/L`, `低于检出限`; keep the censored token, strip only an explicitly ordered unit.
- `not_detected`: `ND`, `N.D.`, `not detected`, `未检出`.
- `entry_missing`: blank, `NA`, `N/A`, `n.a.`, `NaN`, dictionary sentinels such as `-999`.
- `invalid_token`: unparseable text; quarantine or flag with a rule id.
Never zero-fill, mean/median-impute or substitute censored/missing cells; emit explicit status columns when the workorder asks.

## 3. Units, keys and QC
- Convert before QC: `µg/mL` = `mg/L` (1:1); `K -> °C` = value - 273.15; log source/target unit, factor/offset and verify the arithmetic.
- Prefer dictionary `canonical_unit` over header-suffix guesses (`cond_uS_cm` is `uS/cm`, not `cm`).
- Normalize keys with strip + Unicode NFKC + case fold. Agreeing duplicates: keep the greater `run_id` and drop the rest.
- Conflicting duplicates: keep the greater `run_id` and quarantine earlier rows as `duplicate_conflict`.
- Apply dictionary QC ranges after taxonomy and unit conversion; quarantine out-of-range values, never clip.

## 4. Conservation, logs, report and result
- Enforce `raw_rows (non-blank records) == kept_rows + dropped_rows + quarantined_rows`; reconcile every report number with the actual tables.
- Log every edit/drop/quarantine with `row_id`, `column`, `action`, `before`, `after`, `reason`, `rule_id`; keep originals recoverable.
- Quality report must be self-contained: no `/app/work`, `work/`, `audit/` or `_audit.json` references.
- `result.json`: inline `cleaned_table`, `row_accounting`, `quality_report`, `change_records`, plus `sources` and `uncertainties`; add `provenance[]` with verified SHA-256.
- Declare gaps as `{id, category, severity, affected_ids, description}`; use `status: partial` when blocking gaps exist.

## 5. Audit CLI (optional, non-blocking)
`python3 /skills/weekly-skill/scripts/cleaning_audit.py <subcommand>` (Python 3.9+ stdlib only). It exits 0 by default with structured `errors`/`warnings`; add `--strict` only for CI. Use at most 3 calls per case.
```sh
python3 /skills/weekly-skill/scripts/cleaning_audit.py profile-raw --csv /input/raw.csv --key sample_id --dictionary /input/dictionary.json -o /app/work/raw_profile.json
python3 /skills/weekly-skill/scripts/cleaning_audit.py verify-cleaning --raw /input/raw.csv --cleaned /app/output/cleaned.csv --quarantined /app/output/quarantined.csv --log /app/output/change_log.jsonl --report /app/output/quality_report.json --key sample_id --dictionary /input/dictionary.json --status-columns conc_mg_L:conc_status -o /app/work/cleaning_audit.json
python3 /skills/weekly-skill/scripts/cleaning_audit.py verify-result --result /app/output/result.json --base-dir /app/output --input-dir /input --case /input/case.json -o /app/work/result_audit.json
```
Absolute `/input/...` and `/app/output/...` paths, plain-string `sources`/`uncertainties`, and omitted optional `sha256` are accepted for native contracts.

## 6. Boundaries
Out of scope: hypothesis testing, publication figures, database administration, experimental design, manuscript drafting, silent imputation, undocumented deletion. Package: UTF-8 text only, no symlinks, no external dependencies, <=50 files, <=500KB each.
