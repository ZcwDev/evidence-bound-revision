# Scientific Data Cleaning & Processing Skill (R3)

Non-destructive, reproducible cleaning and auditing for scientific CSV/TSV tables shipped with data dictionaries, per-metric unit/QC rules and cleaning workorders. R3 keeps the R2 domain surface and fixes the parsing, taxonomy-boundary, unit-arithmetic, duplicate-key and native-contract gaps found on the adversarial CLN-HO-02 holdout.

## Package Contents

| Path | Purpose | Dependencies |
|---|---|---|
| `SKILL.md` | Agent runtime workflow (50 lines), taxonomy boundaries, unit/QC order, provenance rules, budget-safe CLI usage | None |
| `scripts/cleaning_audit.py` | Pure stdlib CLI (`profile-raw`, `verify-cleaning`, `verify-result`), non-blocking by default | Python 3.9+ stdlib only |
| `references/scorecard.md` | Pre-delivery self-check aligned with the five evaluation dimensions | None |
| `example/` | Clearly synthetic raw/cleaned/quarantined CSV, change log, quality report and result JSON | Python 3.9+ stdlib |

## What R3 Changes (and Why)

Every change below was reproduced on the CLN-HO-02 holdout (`BOM`, `CRLF`, blank lines, ragged rows, `0xE9` byte, `<0.05 mg/L`, `n.a.`, `-999`, `K`, `µg/mL`, duplicate/conflicting `sample_id`, notes containing `低于检出限`).

| R2 behavior | CLN-HO-02 evidence | R3 fix |
|---|---|---|
| Blank/whitespace-only physical lines counted as data rows | `raw_rows` reported 25 instead of 22, producing a false row-conservation failure and a false duplicate of two empty lines | Blank lines are excluded from `raw_rows`; `blank_lines_skipped`, line numbers and `physical_line_count` are reported |
| Invalid UTF-8 byte replaced with U+FFFD | The `0xE9` in `café` became lossy replacement text unless the agent parsed `raw_hex` by hand | Per-line fallback to Windows-1252 then Latin-1; `encoding_repairs` records raw hex, bytes and recovered text |
| `<0.05 mg/L` counted as `non_numeric_text`; `n.a.` missed | Below-LOD taxonomy undercounted and `n.a.` was not `entry_missing` | Threshold-with-unit regex, `≤`, `n.a.`, dictionary token sets and sentinel regex are first-class |
| Header `temp_C ` kept padded; free-text detection English-only | Header rename missed; Chinese notes columns could false-positive | Header whitespace normalized with logged renames; `备注/说明/注/评论/描述` treated as free text |
| Unit conversions only counted, never checked | `298.15 K -> 30.0` passed as `verified` | Known factor/offset pairs are recomputed and compared (`unit_conversion_arithmetic_mismatch`) |
| Header suffix guessed `cond_uS_cm` as `cm` | Silent wrong canonical unit in `unit_summary` | Dictionary `canonical_unit` wins; ambiguous short suffixes raise a warning |
| Duplicate keys reported without value conflicts | Agent could not tell exact from conflicting duplicates | Near-duplicate groups carry `value_conflict` and `differing_measurement_columns` |
| Taxonomy claims not compared with raw evidence | `<0.05 -> 0.001` substitution was invisible | Optional `--status-columns` cross-checks each cleaned status against raw cell classification |
| `verify-result` rejected `/input/...`, `/app/output/...`, plain-string sources/uncertainties and missing sha256 | A legitimate native-contract result produced 11 violations | Absolute POSIX paths, string/object sources and uncertainties are normalized; missing sha256 and unresolved native paths are warnings; declared digests are verified when resolvable |
| Exit 1 on every finding | Harness had to fight the auditor instead of the data | All subcommands exit 0 by default with `errors`/`warnings`; `--strict` gives exit 1 on errors and exit 2 on unreadable input |

R2 behavior is preserved where it was already correct: measurement-scoped taxonomy, no zero-fill/imputation, reversible logs, exact row conservation, report/table parity, SHA-256 provenance and structured uncertainties.

## Missing-Value Taxonomy (Measurement-Scoped)

Scan only measurement columns. Free-text columns (`notes`, `comment`, `description`, `remarks`, `备注`, etc.) and identifier/categorical flags are excluded from literal token counting.

| Category | Raw tokens | Cleaned handling |
|---|---|---|
| `true_zero` | `0`, `0.0`, `0.00` | Preserve as numeric zero |
| `below_lod` | `<LOD`, `BLQ`, `<0.05`, `<0.05 mg/L`, `低于检出限` | Keep censored token (`<LOD` or `<0.05`); never substitute zero or a small number |
| `not_detected` | `ND`, `N.D.`, `not detected`, `未检出` | Keep `ND` plus status |
| `entry_missing` | blank, `NA`, `N/A`, `n.a.`, `NaN`, `-999`, dictionary sentinels | Explicit empty cell plus status; never zero-fill |
| `invalid_token` | corrupted/unparseable text | Quarantine or flag with a rule id |

## CLI Reference (`scripts/cleaning_audit.py`)

All subcommands accept `--encoding auto|utf-8|cp1252|latin-1`, `-o/--output` and `--strict`. Output always contains `status`, `errors[]`, `warnings[]`, `error_count`, `warning_count`.

### 1. `profile-raw`
```sh
python3 scripts/cleaning_audit.py profile-raw \
  --csv example/synthetic_raw.csv \
  --key sample_id \
  --dictionary /input/dictionary.json \
  -o /app/work/raw_profile.json
```
Reports SHA-256, BOM, line endings, detected encoding, delimiter, `raw_rows` (non-blank data records), `physical_line_count`, `blank_lines_skipped`, header renames, ragged rows, encoding repairs, per-column role/taxonomy, and exact/near duplicate key groups with measurement value conflicts.

### 2. `verify-cleaning`
```sh
python3 scripts/cleaning_audit.py verify-cleaning \
  --raw /input/raw.csv \
  --cleaned /app/output/cleaned.csv \
  --quarantined /app/output/quarantined.csv \
  --log /app/output/change_log.jsonl \
  --report /app/output/quality_report.json \
  --key sample_id \
  --dictionary /input/dictionary.json \
  --status-columns conc_mg_L:conc_status,temp_C:temp_status \
  -o /app/work/cleaning_audit.json
```
Checks non-destructive output, cleaned-file hygiene, reversible change-log fields, row conservation on non-blank records, documented drops/quarantines, zero-fill/imputation/substitution, residual sentinels, unit consistency, unit-conversion arithmetic, dictionary QC ranges, taxonomy status vs raw evidence, cleaned key uniqueness, report/table parity, and report self-containment.

### 3. `verify-result`
```sh
python3 scripts/cleaning_audit.py verify-result \
  --result /app/output/result.json \
  --base-dir /app/output \
  --input-dir /input \
  --case /input/case.json \
  -o /app/work/result_audit.json
```
Accepts native `sources[]` strings or objects, absolute `/input/...`/`/app/output/...` paths, plain-string or object `uncertainties[]`, `source_id`/`detail` aliases, and omitted optional `sha256`. Verifies declared digests when the file is resolvable, optional `provenance[]` strictly, `output_contract.required_fields`, row accounting, and honest status.

## Exit Codes

| Subcommand | Default | `--strict` |
|---|---|---|
| `profile-raw` | `0` after writing JSON (including `input_error` / duplicate headers) | `1` on errors, `2` on unreadable input |
| `verify-cleaning` | `0` after writing JSON (including `audit_failed`) | `1` on errors, `2` on unreadable input |
| `verify-result` | `0` after writing JSON (including `invalid`) | `1` on errors, `2` on unreadable input |

## Scope & Boundaries

- **In scope**: non-destructive profiling, measurement-scoped missing taxonomy, exact/near/conflicting duplicate resolution, encoding/BOM/blank-line/ragged-row handling, reversible unit and numeric normalization with arithmetic checks, QC outlier quarantine, row conservation, report parity, raw+output provenance, native-contract result auditing.
- **Out of scope**: hypothesis testing/modeling, publication figures, database administration, experimental design, manuscript drafting, silent imputation, undocumented deletion.
- **Package hygiene**: UTF-8 text only (`.md`, `.py`, `.json`, `.jsonl`, `.txt`, `.csv`), zero symlinks, zero external dependencies, at most 50 files of 500KB each.
