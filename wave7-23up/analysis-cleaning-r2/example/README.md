# Synthetic Cleaning Walkthrough (Example Only — R2)

> **Notice:** All files in `example/` are **clearly synthetic** minimal illustrations created to demonstrate the CLI interface and end-to-end cleaning contract. They are not formal test cases or pre-computed answers.

## Files

- `synthetic_raw.csv`: 6-row synthetic analyte table containing an ISO-date format variant (`2026/01/05`), a unit variant (`ug/mL` vs `mg/L`), a near-duplicate whitespace/case key (` s-002 `), a true zero (`0.0`), an instrument sentinel (`-999`), a physically impossible negative value (`-15.0`), and a free-text `notes` column.
- `synthetic_cleaned.csv`: 4 kept rows normalized to UTF-8, ISO-8601 dates, canonical `mg/L` units, preserved `true_zero`, and explicit `missing_flag=entry_missing` (never zero-filled).
- `synthetic_quarantined.csv`: 1 quarantined row (`S-005`) flagged for physical lower-bound QC violation.
- `synthetic_change_log.jsonl`: Reversible `before`/`after`/`reason` log covering all 5 cleaning actions (including 1 deduplicated drop, 1 unit normalization, and 1 quarantine).
- `synthetic_quality_report.json`: Reconciled quality summary matching actual table row counts (`6 == 4 + 1 + 1`) and SHA-256 digests.
- `synthetic_result.json`: Portable `result.json` with relative POSIX `sources[]` (both `role: "raw_input"` and generated output/report artifacts with verified 64-hex SHA-256), `row_accounting`, and structured `uncertainties: []`.

## Run End-to-End Verification

From the submission root directory:

```sh
python3 scripts/cleaning_audit.py profile-raw \
  --csv example/synthetic_raw.csv \
  --key sample_id

python3 scripts/cleaning_audit.py verify-cleaning \
  --raw example/synthetic_raw.csv \
  --cleaned example/synthetic_cleaned.csv \
  --quarantined example/synthetic_quarantined.csv \
  --log example/synthetic_change_log.jsonl \
  --report example/synthetic_quality_report.json \
  --key sample_id \
  --unit-column unit

python3 scripts/cleaning_audit.py verify-result \
  --result example/synthetic_result.json \
  --base-dir example
```

All three commands should exit with status `0`.
