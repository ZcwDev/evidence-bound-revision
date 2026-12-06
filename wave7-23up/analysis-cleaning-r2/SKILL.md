---
name: scientific-data-cleaning-processing
description: Perform non-destructive, reproducible scientific data cleaning and processing from raw tables, data dictionaries, unit/QC rules, and cleaning workorders, enforcing measurement-scoped missing-value taxonomy, reversible change logs, row conservation, raw+output SHA-256 provenance, and structured uncertainties.
---

# Scientific Data Cleaning & Processing (R2)

Operate directly on `/input/case.json`, `task.md`, data dictionaries, per-metric unit/QC rules, cleaning workorders, and raw bytes under `/input`. Work in `/app/work` and write final artifacts plus `/app/output/result.json`. Never mutate raw files, never assume `quality-gold.md` exists, and never infer population statistics or impute missing/invalid source values.

## Core Workflow

1. **Non-Destructive Raw Inspection & Contract Read.** Read `case_id`, `output_contract`, data dictionary, unit/QC rules, and cleaning workorder before transforming any cell. Record SHA-256 digests, encoding/BOM/line-ending state, delimiter, exact headers, and `raw_rows`. Treat `/input` as strictly read-only.
2. **Measurement-Scoped Missing-Value Taxonomy (No Silent Zero-Fill).** Scan only measurement/numeric-like columns—exclude free-text `notes`/`comment`/`description` columns from literal `"below_lod"`/`"sentinel"` false positives. Preserve the semantic distinction among:
   - `true_zero` (`0`/`0.0`), `below_lod` (`<LOD`, `BLQ`, `<0.01`, `低于检出限`), `not_detected` (`ND`, `not measured`, `未检测`),
   - `entry_missing` (blank, `NA`, `NaN`, sentinels like `-999`/`-9999`), and `invalid_token` (corrupted/unparseable).
   Never zero-fill missing/sentinel/below-LOD cells, never mean/median impute, and never silently drop rows.
3. **Deterministic Normalization & Reversible Change Log.** Apply only dictionary/workorder-backed rules:
   - Normalize UTF-8 (strip BOM, flag non-UTF-8 bytes), delimiters, whitespace, ISO-8601 dates, and numeric precision; harmonize equivalent units (e.g., `mg/L` vs `ug/mL`/`μg/mL`) and verify deterministic `unit_summary`.
   - Resolve exact/near-duplicate keys deterministically, quarantine QC/physical outliers with rationale, and log every cell edit, unit conversion, drop, and quarantine in `/app/work/change_log.jsonl` (copied to `/app/output/`) with `row_id`, `column`, `action`, `before`, `after`, and `reason`/`rule_id`.
4. **Row-Conservation & Report Parity.** Enforce `raw_rows == kept_rows + dropped_rows + quarantined_rows`. Reconcile all counts, `unit_summary`, and SHA-256 digests in the quality report directly against actual output tables—never write hand-estimated figures.
5. **Honest Status, Raw+Output Provenance & Typed Uncertainties.** Write `/app/output/result.json` early and update after verification. Preserve `case_id` and every `output_contract` field. `sources[]` MUST list BOTH raw input file(s) (`role: "raw_input"`) AND generated output artifacts (`cleaned.csv`, `change_log.jsonl`, audit/quality reports) with portable relative POSIX paths (no `/`, `\`, `..`, or `file://`) and verified 64-hex SHA-256 digests. Report every gap or ambiguity as a structured object `{id, category, severity, affected_ids, description}` in `uncertainties[]`; when blocking gaps exist, set `status` to `partial` or `insufficient_evidence`—never `completed`.

## Zero-Dependency Audit CLI (`scripts/cleaning_audit.py`)

Installed path: `python3 /skills/weekly-skill/scripts/cleaning_audit.py <subcommand>` (Python 3.9+ stdlib only).

**Budget-safe rule:** Invoke `cleaning_audit.py` at most **3 times per case** (once per subcommand). Non-zero exits (`1` = violation, `2` = I/O error) record structured JSON evidence and must NEVER block honest delivery of `result.json`.

- **1. Profile raw table non-destructively (measurement-scoped taxonomy):**
  ```sh
  python3 /skills/weekly-skill/scripts/cleaning_audit.py profile-raw --csv /input/raw.csv --key sample_id -o /app/work/raw_profile.json
  ```
  Computes SHA-256, BOM/line endings, `encoding_anomalies`, `ragged_rows`, exact/near-duplicate keys, and measurement-column missing-value taxonomy while excluding free-text `notes`/`comment`/`description` columns from false positives.
- **2. Verify cleaning integrity, row conservation, `unit_summary` & report parity:**
  ```sh
  python3 /skills/weekly-skill/scripts/cleaning_audit.py verify-cleaning --raw /input/raw.csv --cleaned /app/output/cleaned.csv --quarantined /app/output/quarantined.csv --log /app/output/change_log.jsonl --report /app/output/quality_report.json --key sample_id --unit-column unit -o /app/work/cleaning_audit.json
  ```
  Audits non-destructive output, `raw_rows == kept + dropped + quarantined`, reversible change log, zero-fill/imputation prohibition, deterministic `unit_summary` (column units + detected normalizations), SHA-256 hashes, and report parity.
- **3. Validate final `result.json` provenance, typed uncertainties & honesty:**
  ```sh
  python3 /skills/weekly-skill/scripts/cleaning_audit.py verify-result --result /app/output/result.json --base-dir /app/output --input-dir /input -o /app/work/result_audit.json
  ```
  Enforces `case_id`, `status`, portable relative POSIX `sources[]` containing both `role: "raw_input"` and generated outputs with verified 64-hex SHA-256, structured `{id, category, severity, affected_ids, description}` `uncertainties[]`, and `row_accounting` conservation.

## References & Synthetic Example

- Full CLI documentation, taxonomy & boundaries: [README.md](README.md)
- Pre-delivery rubric self-check scorecard: [references/scorecard.md](references/scorecard.md)
- Clearly synthetic end-to-end walkthrough (not a formal case): [example/README.md](example/README.md)

## Scope Boundaries

- Out of scope: statistical hypothesis testing/modeling, publication figure styling, database administration, experimental design, manuscript drafting, or silent imputation/deletion.
- Package guarantee: strictly UTF-8 text files (`.md`, `.py`, `.json`, `.jsonl`, `.txt`, `.csv`), zero symlinks, zero external dependencies in `scripts/cleaning_audit.py`.
