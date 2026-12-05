# Scientific Data Cleaning & Processing Skill (R1)

Non-destructive, reproducible scientific data cleaning and processing Skill (`scientific-data-cleaning-processing`) built for tabular CSV/TSV datasets accompanied by data dictionaries, per-metric unit/QC rules, and cleaning workorders. Pairs a concise runtime workflow (`SKILL.md`) with a zero-dependency Python 3.9+ standard-library audit CLI (`scripts/cleaning_audit.py`) so every cleaning transformation, row count, SHA-256 digest, and quality report figure is deterministically verifiable against raw bytes.

## Package Contents

| Path | Purpose | Dependencies |
|---|---|---|
| `SKILL.md` | Agent runtime workflow, missing-value taxonomy, row-conservation rules, and budget-safe CLI usage | None |
| `scripts/cleaning_audit.py` | Pure stdlib CLI (`profile-raw`, `verify-cleaning`, `verify-result`) | Python 3.9+ stdlib only |
| `references/scorecard.md` | Pre-delivery self-check rubric aligned with the 5 evaluation dimensions | None |
| `example/` | Clearly synthetic minimal raw/cleaned/quarantined CSV, change log, quality report, and result JSON walkthrough | Python 3.9+ stdlib |

## Missing-Value Taxonomy

Never conflate distinct missingness semantics or silently zero-fill missing cells:

| Category | Typical Raw Tokens | Required Handling |
|---|---|---|
| `true_zero` | `0`, `0.0`, `0.00` | Preserve as valid numeric `0` |
| `below_lod` | `<LOD`, `BLQ`, `<0.01`, `低于检出限` | Preserve censored status flag; never replace with `0` unless explicitly mandated by workorder |
| `not_detected` | `ND`, `N.D.`, `not measured`, `未检测` | Preserve as unmeasured/ND; never replace with `0` or column mean |
| `entry_missing` | `""`, `NA`, `N/A`, `NaN`, `-999`, `-9999` | Normalize sentinel/NA tokens to explicit missing representation with reversible log entry |
| `invalid_token` | Corrupted/non-numeric tokens in numeric fields | Quarantine or flag with explicit rationale; never silently coerce or impute |

## CLI Reference (`scripts/cleaning_audit.py`)

### 1. `profile-raw`
Non-destructively profiles a raw CSV/TSV without mutating it or crashing on non-UTF-8 bytes, BOMs, or ragged rows.
```sh
python3 scripts/cleaning_audit.py profile-raw \
  --csv example/synthetic_raw.csv \
  --key sample_id \
  -o /tmp/r1_raw_profile.json
```
Outputs:
- Raw file `sha256`, `size_bytes`, `has_utf8_bom`, `line_endings`, and detected `delimiter`
- `raw_rows`, `column_count`, `headers`, `exact_duplicate_rows`, `encoding_anomalies`, and `ragged_rows`
- Per-column missing-value taxonomy (`blank`, `na_token`, `sentinel_code`, `below_lod`, `not_detected`) and value taxonomy (`numeric_valid`, `true_zero`, `date_like`, `unit_embedded`, `non_numeric_text`, `whitespace_padded`)
- Exact and near-duplicate (case/whitespace-folded) primary key groups when `--key` is provided

### 2. `verify-cleaning`
Audits cleaning integrity between raw input, cleaned output, optional quarantined rows, reversible change log, and optional quality report.
```sh
python3 scripts/cleaning_audit.py verify-cleaning \
  --raw example/synthetic_raw.csv \
  --cleaned example/synthetic_cleaned.csv \
  --quarantined example/synthetic_quarantined.csv \
  --log example/synthetic_change_log.jsonl \
  --report example/synthetic_quality_report.json \
  --key sample_id \
  --unit-column unit \
  -o /tmp/r1_cleaning_audit.json
```
Checks:
- Non-destructive output (`raw` and `cleaned` are distinct files; SHA-256 recorded for all artifacts)
- Exact row conservation: `raw_rows == kept_rows + dropped_rows + quarantined_rows`
- Reversible change log entries (`row_id`/`raw_row_index`, `action`, `before`, `after`, `reason`/`rule_id`) covering every drop and quarantine
- Zero-fill and imputation prohibition (flags `silent_zero_fill_detected`, `prohibited_imputation_or_zero_fill`, `residual_sentinel_in_cleaned`)
- Cleaned UTF-8 hygiene (no BOM, no encoding anomalies, no ragged rows, no padded headers) and unit consistency (`inconsistent_unit_variants`)
- Exact parity between `quality_report.json` counts/hashes and actual tables (`report_table_mismatch`, `report_sha256_mismatch`)

### 3. `verify-result`
Validates `/app/output/result.json` contract integrity and honest status reporting:
```sh
python3 scripts/cleaning_audit.py verify-result \
  --result example/synthetic_result.json \
  --base-dir example \
  -o /tmp/r1_result_audit.json
```
Checks:
- Non-empty `case_id` and valid `status` (`completed`, `partial`, `insufficient_evidence`, `failed`)
- Portable relative `sources` (no leading `/`, `..`, `file://`, or Windows drive letters) with 64-hex `sha256`
- Structured typed `uncertainties` (objects with `type` and `detail`, never bare strings)
- Enforces `partial` or `insufficient_evidence` (rejects `completed`) when `sources` is empty or blocking uncertainties (missing raw data, dictionary, units, workorder, corrupted input) are present
- Validates `row_accounting` conservation when present

## Exit Codes

| Subcommand | Exit `0` | Exit `1` | Exit `2` |
|---|---|---|---|
| `profile-raw` | `completed`, `completed_with_anomalies`, or `empty_table` | — | Missing file, duplicate header, invalid `--key` |
| `verify-cleaning` | `verified` (zero violations) | `audit_failed` (violations recorded in JSON) | Missing file, malformed JSON/JSONL, I/O error |
| `verify-result` | `valid` (zero violations) | `invalid` (violations recorded in JSON) | Missing file, malformed JSON, I/O error |

## Scope & Boundaries

- **In scope**: Non-destructive raw profiling, explicit missing-value taxonomy, exact/near-duplicate resolution, encoding/date/unit/precision normalization, QC outlier quarantining, reversible change logs, row-conservation accounting, and report-to-table parity auditing.
- **Out of scope**: Statistical hypothesis testing/modeling, publication figure styling, database administration, experimental design, manuscript drafting, silent imputation, or undocumented row deletion.
- **Package hygiene**: Strictly UTF-8 text files (`.md`, `.py`, `.json`, `.jsonl`, `.txt`, `.csv`), zero symlinks, zero external dependencies.
