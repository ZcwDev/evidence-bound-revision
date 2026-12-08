# Synthetic Minimal Walkthrough Example (R6)

> **Synthetic Notice:** All files in this directory (`synthetic_cohort.csv`, `synthetic_report.json`, `synthetic_result.json`) are purely synthetic illustrative examples created to demonstrate the CLI interface and audit workflow. They are **not** formal benchmark cases or answers.

## Files

- `synthetic_cohort.csv`: 12-row synthetic observational cohort with 3 arms (`exposed`, `unexposed`, and a `singleton_arm` with `n = 1`), one `NA` missing value (`SYN-06`), and paired `baseline_mg_l` / `followup_mg_l` columns.
- `synthetic_report.json`: Synthetic statistical report with native numeric JSON fields, `assumption_checks` using **Shapiro-Wilk as the primary normality test** plus Jarque-Bera as a labelled low-power sensitivity, Welch, paired, and OLS linear regression comparisons with effect sizes and 95% CIs. Its `multiple_testing.families` block pre-declares three independent singleton families (`primary_welch`, `paired_change`, `regression_slope`), each with an explicit `family_size == len(tests)`, each comparison carries a `family_id`, and `family_adjusted_p_values` publishes exactly those test keys with within-family adjustments (so each adjusted value equals its raw value here).
- `synthetic_result.json`: Synthetic final result contract with `sources[]`, verified 64-hex SHA-256, `uncertainties[]`, and honest `status: "partial"`.

## Run End-to-End (from the submission root)

```sh
python3 /skills/weekly-skill/scripts/stats_audit.py profile-data --csv example/synthetic_cohort.csv --group arm
python3 /skills/weekly-skill/scripts/stats_audit.py verify-stats --report example/synthetic_report.json --csv example/synthetic_cohort.csv --strict
python3 /skills/weekly-skill/scripts/stats_audit.py verify-result --result example/synthetic_result.json --base-dir . --strict
```

The example intentionally shows two small-sample pathologies: the paired differences are flagged non-normal by Shapiro-Wilk (`p = 0.0095`) even though Jarque-Bera is not significant, and the OLS residuals are similarly flagged (`p = 0.0144`). This is why R6 treats Shapiro-Wilk as primary and Jarque-Bera only as a low-power sensitivity. Every reported `ci95` is an interval for a mean difference or slope; `hedges_g` stays a point estimate.
