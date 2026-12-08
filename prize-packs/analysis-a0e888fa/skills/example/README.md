# Synthetic Cleaning Walkthrough (Example Only — R3)

> **Notice:** All files in `example/` are **clearly synthetic** minimal illustrations of the CLI interface and end-to-end cleaning contract. They are not formal test cases, holdout answers or benchmark results.

## Files

- `synthetic_raw.csv`: 6-row synthetic analyte table with an ISO-date variant (`2026/01/05`), a unit variant (`ug/mL` vs `mg/L`), a near-duplicate whitespace/case key (` s-002 `), a true zero (`0.0`), an instrument sentinel (`-999`), a physically impossible negative value (`-15.0`), and a free-text `notes` column.
- `synthetic_cleaned.csv`: 4 kept rows with ISO-8601 dates, canonical `mg/L`, preserved `true_zero`, and explicit `missing_flag=entry_missing` (never zero-filled).
- `synthetic_quarantined.csv`: 1 quarantined row (`S-005`) with an explicit physical lower-bound reason.
- `synthetic_change_log.jsonl`: reversible `before`/`after`/`reason` entries for the date normalization, unit harmonization, duplicate drop, sentinel mapping and quarantine.
- `synthetic_quality_report.json`: reconciled counts (`6 == 4 + 1 + 1`) and SHA-256 digests.
- `synthetic_result.json`: relative POSIX `sources[]` with verified 64-hex SHA-256, `row_accounting`, and `uncertainties: []`.

## Run End-to-End Verification

Use the installed path (the Skill is mounted at `/skills/weekly-skill` on the platform):

```sh
python3 /skills/weekly-skill/scripts/cleaning_audit.py profile-raw \
  --csv example/synthetic_raw.csv \
  --key sample_id

python3 /skills/weekly-skill/scripts/cleaning_audit.py verify-cleaning \
  --raw example/synthetic_raw.csv \
  --cleaned example/synthetic_cleaned.csv \
  --quarantined example/synthetic_quarantined.csv \
  --log example/synthetic_change_log.jsonl \
  --report example/synthetic_quality_report.json \
  --key sample_id \
  --unit-column unit

python3 /skills/weekly-skill/scripts/cleaning_audit.py verify-result \
  --result example/synthetic_result.json \
  --base-dir example
```

All three commands exit `0` by default. Add `--strict` to turn recorded errors into exit `1`; this example has zero errors, so `--strict` also exits `0`.
