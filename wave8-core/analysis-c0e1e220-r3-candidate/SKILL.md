---
name: statistical-analysis-interpretation
description: Perform reproducible statistical analysis and restrained scientific result interpretation from raw CSV/TSV or SQLite data, enforcing assumption checks, OLS regression, multi-group ANOVA with Holm pairwise post-hoc tests, effect sizes with 95% CIs, multiple-testing control, and honest uncertainty reporting.
---

# Statistical Analysis & Result Interpretation

Operate directly on `/input/case.json`, `task.md`, data dictionaries, and raw CSV/TSV/SQLite files under `/input`. Work in `/app/work` and write deliverables plus `/app/output/result.json`. Never infer numbers from dataset names, labels, or examples, and never fabricate missing data or p-values.

## Core Statistical Methodology

1. **Raw Data, Schema & SQLite Provenance.** Inspect `case_id`, native `output_contract`, units, missing-value codes, grouping/pairing keys, and raw CSV/TSV or SQLite tables (read-only) before modeling. Log exact row/column counts, table names, and 64-hex SHA-256 digests when applicable. Separate exact duplicates, repeated keys, and legitimate repeated measures; never mutate source files.
2. **Denominators, Missingness & Outlier Guards.** Always report `n_total`, `n_valid`, `n_missing`, `n_invalid` as native JSON numbers (`n_total == n_valid + n_missing + n_invalid`). Never zero-fill missing values or silently drop rows. When `n_valid < 2`, report `sample_sd: null` and skip parametric tests; when `sample_sd == 0`, flag `zero_variance`. Detect Tukey `1.5x IQR` outliers and run sensitivity checks rather than deleting points silently.
3. **Assumption Checks & Design-Matched Test Selection.** Verify normality (skewness, excess kurtosis, Jarque-Bera) and homoscedasticity (Brown-Forsythe median-Levene & variance ratio) before inference, and record `test_selection_justification`:
   - **2 independent groups:** Welch's unequal-variance t-test (plus Mann-Whitney U sensitivity if `n < 30` and non-normal); report `mean_diff`, `t_stat`, `df`, `p_value`, Cohen's `d` / Hedges' `g`, and 95% CI.
   - **Paired / repeated measures:** Paired t-test on complete pairs only (log `n_incomplete_pairs`); never run unpaired tests on paired data.
   - **3+ groups:** One-way ANOVA (`F`, `df_between`, `df_within`, `p_value`, `eta_squared`, `omega_squared`) followed by **Holm-adjusted pairwise post-hoc Welch or Mann-Whitney** contrasts; never force 3+ groups into unadjusted 2-sample t-tests.
   - **Continuous bivariate & regression:** Pearson `r` (or Spearman `rho` for monotonic/non-normal data) with Fisher-z 95% CI, plus **OLS linear regression** reporting `slope`, `intercept`, `r_squared`, `adj_r_squared`, `se_slope`, `t_stat`, `df`, `p_value`, 95% CI for slope, and residual normality.
   - **Small-N & heteroscedasticity sensitivity:** When `variance_ratio > 4` or group `n <= 10`, pair omnibus ANOVA with **Welch ANOVA** (`welch_anova`) + tie-corrected **Kruskal-Wallis H** (`kruskal_wallis`) and **exact small-N Mann-Whitney U** (`n1 + n2 <= 20`).
   - **Missingness & OLS diagnostics:** When covariate-linked missingness exists, run a **covariate-matched subset sensitivity check**; on OLS (overall or within-stratum via `group_col`/`group`), report `intercept_ci95` and **Durbin-Watson** (`durbin_watson`).
4. **Multiplicity Control & Anti-P-Hacking.** Run deterministic scripts in `/app/work` with fixed seeds and logged package versions. Whenever testing `>= 2` contrasts, apply and report **Bonferroni, Holm-Bonferroni, or Benjamini-Hochberg FDR** `adjusted_p_value`. Never cherry-pick raw `p < 0.05` when `adjusted_p_value >= 0.05`, and never report p-values without `n`, effect size, and 95% CI.
5. **Restrained Scientific Interpretation.** Distinguish statistical significance from practical magnitude:
   - `correlation != causation`: On observational, cross-sectional, or retrospective data, forbid causal verbs ("proves", "causes", "led to"); use associative language and note confounding.
   - `non-significant != equivalence`: Never claim "no difference" or "equivalent" from `p >= 0.05` without formal equivalence/TOST testing.
   - Explain 95% CIs accurately as intervals for the population parameter, never the range of individual observations.
6. **Native Contract & Honest Delivery.** Save `/app/output/result.json` early and update after verification. Honor the case's native `output_contract` verbatim (preserving `case_id`, native numeric JSON types, and required `sources`/`uncertainties` format). Set `status` to `partial` or `insufficient_evidence` (never `completed`) whenever blocking uncertainties, missing data/units, or failed assumptions occur.

## Zero-Dependency 3-Gate Audit CLI (`scripts/stats_audit.py`)

Installed path: `python3 /skills/weekly-skill/scripts/stats_audit.py <subcommand>` (Python 3.9+ stdlib only; supports `--csv` and `--sqlite <db> --table <table>`). Non-blocking by default (exits `0` with structured `errors`/`warnings` JSON; pass `--strict` to exit `2` on errors). Invoke at most **3 times per case** (once per gate).

- **Gate 1 — Profile raw CSV/SQLite (denominators, Jarque-Bera normality, Brown-Forsythe, singletons, encoding):**
  ```sh
  python3 /skills/weekly-skill/scripts/stats_audit.py profile-data --csv /input/data.csv --group arm -o /app/work/profile.json
  ```
  (For SQLite inputs, replace `--csv /input/data.csv` with `--sqlite /input/data.sqlite --table <table>`.)
- **Gate 2 — Recompute & audit stats (`welch`, `paired`, `anova` + Holm pairwise post-hoc, `welch_anova`, `kruskal_wallis`, `post_hoc`, `mann_whitney`, `pearson`, `spearman`, `ols`):**
  ```sh
  python3 /skills/weekly-skill/scripts/stats_audit.py verify-stats --report /app/work/stats_report.json --csv /input/data.csv -o /app/work/stats_audit.json
  ```
  Recomputes exact descriptive/inferential stats, overall or within-stratum OLS (`slope`, `intercept`, `intercept_ci95`, `durbin_watson`, `r_squared`, `adj_r_squared`, `se_slope`, `t_stat`, `p_value`, 95% CI), Welch ANOVA & Kruskal-Wallis sensitivity, exact small-N Mann-Whitney (`n1 + n2 <= 20`), Holm-adjusted pairwise post-hoc contrasts, and flags zero-filling, stringified numbers, 3-group t-test misuse, cherry-picked p-values, and causal/equivalence/CI overclaims.
- **Gate 3 — Contract-friendly audit of `/app/output/result.json` (accepts `/input/...`, plain-string or object `sources`/`uncertainties`, verifies optional `sha256`):**
  ```sh
  python3 /skills/weekly-skill/scripts/stats_audit.py verify-result --result /app/output/result.json -o /app/work/result_audit.json
  ```

## References & Scope Boundaries

- CLI reference, schema & exit codes: [README.md](README.md)
- Pre-delivery rubric self-check scorecard: [references/scorecard.md](references/scorecard.md)
- Clearly synthetic end-to-end walkthrough (not a formal case): [example/README.md](example/README.md)
- Out of scope: experimental protocol design, prospective power calculation, manuscript drafting, silent imputation, or automatic outlier deletion.
- Package guarantee: strictly UTF-8 text files, zero symlinks, zero external dependencies in `scripts/stats_audit.py`.
