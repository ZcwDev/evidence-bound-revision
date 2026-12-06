# Synthetic Minimal Walkthrough Example (R2)

> **Synthetic Notice:** All files in this directory (`synthetic_cohort.csv`, `synthetic_report.json`, `synthetic_result.json`) are purely synthetic illustrative examples created to demonstrate the CLI interface and audit workflow. They are **not** formal benchmark cases or answers.

## Files

- `synthetic_cohort.csv`: 12-row synthetic observational cohort with 3 arms (`exposed`, `unexposed`, and a `singleton_arm` with `n = 1`), one `NA` missing value (`SYN-06`), and paired `baseline_mg_l` / `followup_mg_l` columns.
- `synthetic_report.json`: Synthetic statistical report with native numeric JSON fields, `assumption_checks`, `test_selection_justification`, Welch & paired comparisons with Hedges' `g` and 95% CIs, and Holm-Bonferroni `adjusted_p_value` across the 2-contrast family.
- `synthetic_result.json`: Synthetic final result contract with portable relative POSIX `sources[]` (`example/synthetic_cohort.csv`), verified 64-hex SHA-256, structured `{id, category, severity, affected_ids, description}` `uncertainties[]`, and honest `status: "partial"`.

## Run End-to-End (from the submission root)

```sh
python3 scripts/stats_audit.py profile-data --csv example/synthetic_cohort.csv --group arm
python3 scripts/stats_audit.py verify-stats --report example/synthetic_report.json --csv example/synthetic_cohort.csv
python3 scripts/stats_audit.py verify-result --result example/synthetic_result.json --base-dir .
```
