# Synthetic Example Walkthrough (Illustrative Only)

> **Notice:** Every file in `example/` is **100% synthetic** and exists solely to demonstrate the CLI interface and audit workflow. It is not a formal benchmark case or precomputed answer.

## Files

- `synthetic_cohort.csv`: 12-row synthetic observational cohort with 3 arms (`exposed` with 1 `NA` value, `unexposed`, and `singleton_arm` with `n = 1`) plus paired `baseline_mg_l` and `followup_mg_l` columns.
- `synthetic_report.json`: Illustrative statistical report containing descriptive summaries, a two-group Welch comparison, a paired comparison (with effect sizes and 95% CIs), and restrained non-causal claims.
- `synthetic_result.json`: Illustrative `result.json` with `case_id`, `status`, portable relative `sources` + SHA-256, and structured typed `uncertainties`.

## Run All 3 Audit Subcommands

From the Skill submission root directory:

```sh
python3 scripts/stats_audit.py profile-data \
  --csv example/synthetic_cohort.csv \
  --group arm

python3 scripts/stats_audit.py verify-stats \
  --report example/synthetic_report.json \
  --csv example/synthetic_cohort.csv

python3 scripts/stats_audit.py verify-result \
  --result example/synthetic_result.json \
  --base-dir example
```

All three commands should exit with code `0` (`completed`, `verified`, `valid`).
