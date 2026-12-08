---
name: statistical-analysis-interpretation
description: Perform reproducible statistical analysis and restrained scientific result interpretation from raw CSV/TSV or SQLite data, enforcing within-group residual Shapiro-Wilk assumption checks, OLS regression, multi-group ANOVA with pre-declared family-aware Holm post-hoc tests, effect sizes with correctly scoped 95% CIs, and honest uncertainty reporting.
---

# Statistical Analysis & Result Interpretation

Operate directly on `/input/case.json`, `task.md`, data dictionaries, and raw CSV/TSV/SQLite files under `/input`. Work in `/app/work` and write deliverables plus `/app/output/result.json`. Never infer numbers from dataset names, labels, or examples, and never fabricate missing data or p-values.

## Core Statistical Methodology

1. **Raw Data, Schema & SQLite Provenance.** Inspect `case_id`, native `output_contract`, units, missing-value codes, grouping/pairing keys, and raw CSV/TSV or SQLite tables (read-only) before modeling. Log exact row/column counts, table names, and 64-hex SHA-256 digests when applicable. Separate exact duplicates, repeated keys, and legitimate repeated measures; never mutate source files.
2. **Denominators, Missingness & Outlier Guards.** Always report `n_total`, `n_valid`, `n_missing`, `n_invalid` as native JSON numbers (`n_total == n_valid + n_missing + n_invalid`). Never zero-fill missing values or silently drop rows. When `n_valid < 2`, report `sample_sd: null` and skip parametric tests; when `sample_sd == 0`, flag `zero_variance`. Detect Tukey `1.5x IQR` outliers and run sensitivity checks rather than deleting points silently.
3. **Assumption Checks & Design-Matched Test Selection.** Report skewness/kurtosis and run **Shapiro-Wilk as the primary normality test** (`W`, exact `p`) on **within-group ANOVA residuals** and small groups (`n >= 3`); a Shapiro-Wilk on the pooled outcome is descriptive only and is never ANOVA normality evidence. Treat **Jarque-Bera as sensitivity only** and label its low power when `n < 30`. Check homoscedasticity with Brown-Forsythe median-Levene and `variance_ratio`, then record `test_selection_justification`:
   - **2 independent groups:** Welch's unequal-variance t-test (plus Mann-Whitney U sensitivity if `n < 30` and non-normal); report `mean_diff`, `t_stat`, `df`, `p_value`, Cohen's `d` / Hedges' `g` point estimates, and the 95% CI for `mean_diff` (never label `g` as interval-bearing unless a `g` interval was actually computed).
   - **Paired / repeated measures:** Paired t-test on complete pairs only (log `n_incomplete_pairs`); never run unpaired tests on paired data.
   - **3+ groups:** One-way ANOVA (`F`, `df_between`, `df_within`, `p_value`, `eta_squared`, `omega_squared`) followed by **Holm-adjusted pairwise post-hoc Welch or exact small-N Mann-Whitney** contrasts; never force 3+ groups into unadjusted 2-sample t-tests.
   - **Continuous bivariate & regression:** Pearson `r` (or Spearman `rho`) with Fisher-z 95% CI, plus **within-stratum OLS** via `group_col`/`group`: `slope`, `intercept`, `r_squared`, `adj_r_squared`, `se_slope`, `se_intercept`, `t_stat`, `df`, `p_value`, `ci95`, `intercept_ci95`, `durbin_watson`, and residual normality (Shapiro-Wilk primary, Jarque-Bera sensitivity).
   - **Small-N & heteroscedasticity sensitivity:** When `variance_ratio > 4` or group `n <= 10`, pair omnibus ANOVA with **Welch ANOVA** (`welch_anova`), tie-corrected **Kruskal-Wallis H** (`kruskal_wallis`), and **exact small-N Mann-Whitney U** (`n1 + n2 <= 20`); add a **covariate-matched subset** check (e.g. `60-90 C`) when missingness is covariate-linked, and diagnose cross-stratum slope heterogeneity before pooling.
4. **Multiplicity Control with Pre-Declared Families.** Run deterministic scripts in `/app/work` with fixed seeds and logged package versions. Whenever testing `>= 2` contrasts, **pre-declare independent families** in `multiple_testing.families` (each with `family_id`, `method`, `tests`, `family_size`, `rationale`) and tag every comparison with its `family_id`. Apply **Bonferroni, Holm-Bonferroni, or BH-FDR only within each family**; never pool across families. Keep the **primary omnibus (classic ANOVA) separate from sensitivity omnibus**; Welch ANOVA and Kruskal-Wallis test the same null, so never Holm-correct them as two independent hypotheses — declare one primary sensitivity and, at most, the other as `method: "none"` robustness with adjusted `p` equal to raw `p` (separate singleton families, or one explicitly uncorrected declaration listing both). The same rule applies to a covariate-matched omnibus layer, where classic ANOVA, Welch ANOVA, and Kruskal-Wallis all address one subset-specific null: declare that layer explicitly uncorrected (`method: "none"`) or split it into singleton/`none` entries; never apply Holm m = 3 to the trio. Keep **OLS slope separate from the algebraically equivalent Pearson `r`**. Every `families[].tests` id must equal a comparison `id`, `family_size` must equal `len(tests)`, and `family_adjusted_p_values` keys must match those ids exactly so programmatic joins never break. Report raw `p_value` and family-adjusted `adjusted_p_value` side by side; never cherry-pick raw `p < 0.05` when `adjusted_p_value >= 0.05`, and never report p-values without `n`, effect size, and 95% CI.
5. **Restrained Scientific Interpretation.** Distinguish statistical significance from practical magnitude:
   - `correlation != causation`: On observational, cross-sectional, or retrospective data, forbid causal verbs ("proves", "causes", "led to"); use associative language and note confounding.
   - `non-significant != equivalence`: Never claim "no difference" or "equivalent" from `p >= 0.05` without formal equivalence/TOST testing.
   - Explain 95% CIs accurately as intervals for the population parameter, never the range of individual observations.
6. **Native Contract & Honest Delivery.** Save `/app/output/result.json` early and update after verification. Honor the case's native `output_contract` verbatim (preserving `case_id`, native numeric JSON types, and required `sources`/`uncertainties` format). Set `status` to `partial` or `insufficient_evidence` (never `completed`) whenever blocking uncertainties, missing data/units, or failed assumptions occur. End the report on a self-contained scientific statement; never append local audit logs, script paths, arm names, or tool chatter.

## Zero-Dependency 3-Gate Audit CLI (`scripts/stats_audit.py`)

Installed path: `python3 /skills/weekly-skill/scripts/stats_audit.py <subcommand>` (Python 3.9+ stdlib only; supports `--csv` and `--sqlite <db> --table <table>`). Non-blocking by default (exits `0` with structured `errors`/`warnings` JSON; pass `--strict` to exit `2` on errors). Invoke at most **3 times per case** (once per gate).

- **Gate 1 — Profile raw CSV/SQLite (denominators, Shapiro-Wilk primary + Jarque-Bera sensitivity, Brown-Forsythe, singletons, encoding):**
  ```sh
  python3 /skills/weekly-skill/scripts/stats_audit.py profile-data --csv /input/data.csv --group arm -o /app/work/profile.json
  ```
  (For SQLite inputs, replace `--csv /input/data.csv` with `--sqlite /input/data.sqlite --table <table>`.)
- **Gate 2 — Recompute & audit stats (`welch`, `paired`, `anova` + family-aware Holm post-hoc, `welch_anova`, `kruskal_wallis`, `post_hoc`, `mann_whitney`, `pearson`, `spearman`, `ols`):**
  ```sh
  python3 /skills/weekly-skill/scripts/stats_audit.py verify-stats --report /app/work/stats_report.json --csv /input/data.csv -o /app/work/stats_audit.json
  ```
  Recomputes exact descriptive/inferential stats, overall or within-stratum OLS (`slope`, `intercept`, `intercept_ci95`, `durbin_watson`, `r_squared`, `adj_r_squared`, `se_slope`, `t_stat`, `p_value`, 95% CI), Welch ANOVA & Kruskal-Wallis sensitivity, exact small-N Mann-Whitney (`n1 + n2 <= 20`), pre-declared family Holm/Bonferroni/BH-FDR or `none` adjustments, `subset` row filters for covariate-matched strata, and residual Shapiro-Wilk + Jarque-Bera sensitivity; flags missing `family_id`, undeclared families, pooled primary/sensitivity or OLS/Pearson equivalences, same-null Welch-vs-Kruskal-Wallis co-correction in top-level or covariate-matched families, `family_size`/`tests` mismatches, broken `family_adjusted_p_values` joins, pooled-outcome normality presented as ANOVA evidence, zero-filling, stringified numbers, 3-group t-test misuse, cherry-picked p-values, and causal/equivalence/CI overclaims.
- **Gate 3 — Contract-friendly audit of `/app/output/result.json` (accepts `/input/...`, plain-string or object `sources`/`uncertainties`, verifies optional `sha256`, checks nested family joins, same-null co-correction, and pooled-normality roles):**
  ```sh
  python3 /skills/weekly-skill/scripts/stats_audit.py verify-result --result /app/output/result.json -o /app/work/result_audit.json
  ```

## References & Scope Boundaries

- CLI reference, schema & exit codes: [README.md](README.md)
- Pre-delivery rubric self-check scorecard: [references/scorecard.md](references/scorecard.md)
- Clearly synthetic end-to-end walkthrough (not a formal case): [example/README.md](example/README.md)
- Out of scope: experimental protocol design, prospective power calculation, manuscript drafting, silent imputation, or automatic outlier deletion.
- Package guarantee: strictly UTF-8 text files, zero symlinks, zero external dependencies in `scripts/stats_audit.py`.
