---
name: scientific-data-cleaning-processing
description: Perform non-destructive, reproducible scientific data cleaning and processing from raw tables, data dictionaries, unit/QC rules, and cleaning workorders, enforcing explicit missing-value taxonomy, reversible change logs, row-conservation accounting, and honest partial reporting.
---

# Scientific Data Cleaning & Processing (R1)

Operate directly on `/input/case.json`, `task.md`, data dictionaries, per-metric unit/QC rules, cleaning workorders, and raw bytes under `/input`. Work in `/app/work` and write final artifacts plus `/app/output/result.json`. Never mutate raw files, never assume `quality-gold.md` exists, and never infer population statistics or impute missing/invalid source values on published aggregate table transcriptions.

## Core Workflow

1. **Non-Destructive Raw Inspection & Contract Read.** Read `case_id`, `output_contract`, data dictionary, per-metric unit/QC rules, and cleaning workorder before transforming any cell. Record SHA-256 digests, encoding/BOM/line-ending state, delimiter, exact headers, and `raw_rows`. Treat raw inputs under `/input` as strictly read-only.
2. **Explicit Missing-Value Taxonomy (No Silent Zero-Fill).** Classify and preserve the semantic distinction among:
   - `true_zero` (`0` / `0.0` measured value),
   - `below_lod` (`<LOD`, `BLQ`, `<0.01`, `低于检出限`),
   - `not_detected` (`ND`, `N.D.`, `not measured`, `未检测`),
   - `entry_missing` (blank, `NA`, `N/A`, `NaN`, sentinel codes like `-999`/`-9999`),
   - `invalid_token` (corrupted/unparseable value).
   Never zero-fill missing/sentinel/below-LOD cells, never apply column-mean/median imputation, and never silently drop rows.
3. **Deterministic Normalization with Reversible Change Log.** Apply only rules backed by the dictionary and cleaning workorder:
   - **Encoding & format**: Normalize UTF-8 (strip BOM, repair/flag mojibake or non-UTF-8 bytes), delimiters, whitespace padding, ISO-8601 dates/timezones, scientific notation, and numeric precision without silent truncation.
   - **Units**: Convert equivalent unit variants (e.g., `mg/L` vs `ug/mL`/`μg/mL`) to the dictionary target unit using explicit conversion factors and preserve an explicit mapping/change record.
   - **Duplicates & outliers**: Identify exact and near-duplicate keys (case/whitespace/unit variants) and specify deterministic keep/drop precedence. Flag outliers against dictionary physical/QC bounds and quarantine or annotate with explicit rationale rather than silent deletion.
   - **Reversible log**: Record every cell edit, unit conversion, row drop, and row quarantine in `/app/work/change_log.jsonl` (and copy to `/app/output/`) with `row_id`, `column`, `action`, `before`, `after`, and `reason`/`rule_id`.
4. **Row-Conservation & Report Parity.** Enforce exact row conservation: `raw_rows == kept_rows + dropped_rows + quarantined_rows`. Reconcile every count and SHA-256 in the data quality report directly against the generated cleaned and quarantined tables—never write hand-estimated report counts.
5. **Honest Status & Portable Delivery.** Write `/app/output/result.json` early and update after verification. Preserve every `output_contract` field and `case_id`. If raw files, schema/dictionary, units, or workorder rules are missing, ambiguous, or unrecoverably corrupted, set `status` to `partial` or `insufficient_evidence` with structured typed `uncertainties`—never `completed`.

## Zero-Dependency Audit CLI (`scripts/cleaning_audit.py`)

Installed path: `python3 /skills/weekly-skill/scripts/cleaning_audit.py <subcommand>` (Python 3.9+ stdlib only).

**Budget-safe rule:** Invoke `cleaning_audit.py` at most **3 times per case** (once per subcommand). Non-zero exits (`1` = audit violation, `2` = I/O error) record structured evidence in JSON and must NEVER block honest delivery of `result.json`.

- **1. Profile raw table non-destructively (encoding-safe, taxonomy-aware):**
  ```sh
  python3 /skills/weekly-skill/scripts/cleaning_audit.py profile-raw --csv /input/raw.csv --key sample_id -o /app/work/raw_profile.json
  ```
  Computes SHA-256, BOM/line endings, `encoding_anomalies`, `ragged_rows`, per-column missing-value taxonomy (`blank`, `na_token`, `sentinel_code`, `below_lod`, `not_detected`, `true_zero`, `unit_embedded`), and exact/near-duplicate key groups.
- **2. Verify cleaning integrity, row conservation & report parity:**
  ```sh
  python3 /skills/weekly-skill/scripts/cleaning_audit.py verify-cleaning --raw /input/raw.csv --cleaned /app/output/cleaned.csv --quarantined /app/output/quarantined.csv --log /app/output/change_log.jsonl --report /app/output/quality_report.json --key sample_id --unit-column unit -o /app/work/cleaning_audit.json
  ```
  Audits non-destructive output, `raw_rows == kept + dropped + quarantined`, reversible `before`/`after`/`reason` change log, zero-fill/imputation prohibition, unit/encoding consistency, SHA-256 hashes, and report-to-table parity.
- **3. Validate final `result.json` contract & honesty:**
  ```sh
  python3 /skills/weekly-skill/scripts/cleaning_audit.py verify-result --result /app/output/result.json --base-dir /app/output -o /app/work/result_audit.json
  ```
  Checks `case_id`, `status`, portable relative `sources` with SHA-256, typed `uncertainties`, `row_accounting` conservation, and enforces `partial`/`insufficient_evidence` when blocking gaps exist.

## References & Synthetic Example

- Full CLI documentation, taxonomy & boundaries: [README.md](README.md)
- Pre-delivery rubric self-check scorecard: [references/scorecard.md](references/scorecard.md)
- Clearly synthetic end-to-end walkthrough (not a formal case): [example/README.md](example/README.md)

## Scope Boundaries

- Out of scope: statistical hypothesis testing/modeling, publication figure styling, database administration, experimental design, manuscript drafting, or silent imputation/deletion.
- Package guarantee: strictly UTF-8 text files (`.md`, `.py`, `.json`, `.jsonl`, `.txt`, `.csv`), zero symlinks, zero external dependencies in `scripts/cleaning_audit.py`.
