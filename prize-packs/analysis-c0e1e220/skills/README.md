# Statistical Analysis & Result Interpretation Skill (R6)

Reproducible scientific statistical analysis and restrained result-interpretation Skill (`statistical-analysis-interpretation`) built for raw tabular CSV/TSV datasets and SQLite databases. Pairs a domain-first runtime workflow (`SKILL.md`) with a zero-dependency Python 3.9+ standard-library 3-gate audit CLI (`scripts/stats_audit.py`) that is **contract-friendly and non-blocking by default** (exits `0` with structured `errors`/`warnings` JSON; pass `--strict` to exit `2` on audit errors).

R6 keeps the complete R5 statistical surface (Welch/paired/classic ANOVA, Welch ANOVA, tie-corrected Kruskal-Wallis, exact small-N Mann-Whitney, within-stratum OLS, effect sizes, mean-difference/slope 95% CIs, covariate-matched sensitivity, native `output_contract`) and the five R5 precision fixes, then closes the two remaining reporting contradictions:

1. **Narrative p-values match the family map.** `interpretation` reports Welch ANOVA adjusted `p = 0.004668` and Kruskal-Wallis adjusted `p = 0.005917` (raw = adjusted, robustness only), never a Holm m = 2 value such as `0.00934`. Every narrative p-value is joinable to `family_adjusted_p_values`.
2. **The covariate-matched omnibus layer is not Holm-corrected.** Classic ANOVA, Welch ANOVA, and Kruskal-Wallis address one subset-specific null; the layer is an explicitly uncorrected declaration (`method: "none"`, adjusted `p` = raw `p`), mirroring the full-sample same-null policy. Both `verify-stats` and `verify-result` now reject a Holm/Bonferroni/BH family that contains both Welch ANOVA and Kruskal-Wallis even inside a nested matched bundle.

The five R5 fixes remain in force:

1. **Welch ANOVA and Kruskal-Wallis are never corrected as two independent hypotheses.** They test the same null on the same data. Declare one primary sensitivity and, if both are reported, mark the other as `method: "none"` robustness with `adjusted_p_value` equal to the raw value — either as separate singleton families or as one explicitly uncorrected declaration listing both (the shipped holdout uses the latter: `sensitivity_omnibus`, family_size 2, method `none`, adjusted `p` = raw `p` for Welch and Kruskal-Wallis). The audit accepts explicit `none`/`uncorrected` adjustments and rejects any Holm/Bonferroni/BH family that contains both tests.
2. **ANOVA normality is assessed on within-group residuals.** A Shapiro-Wilk over the pooled outcome mixes between-group mean shifts into the residual spread and is descriptive only. Result JSON labels pooled normality with `normality_role: "descriptive_only"`, ANOVA blocks carry `residual_normality` plus `normality_basis: "within_group_residuals"`, and the audit flags pooled normality presented as assumption evidence.
3. **Multiple-testing joins are programmatic.** `families[].tests` lists the exact comparison `id` strings, `family_size == len(tests)`, and `multiple_testing.family_adjusted_p_values[family_id]` has exactly those keys with recomputed values. The audit rejects missing/extra keys, size mismatches, unknown families, and value discrepancies; it also validates `post_hoc_families` metadata (per-pair ids or a legacy container plus its true pair count).
4. **Effect-size intervals are scoped honestly.** Cohen's `d` / Hedges' `g` are reported as point estimates; the 95% CI belongs to the mean difference (or slope/intercept), unless a genuine `hedges_g_ci95` is computed. The audit flags text that claims a Hedges' `g` 95% CI while only a point estimate exists.
5. **Reports end self-contained.** No local audit log, script path, work path, arm name, or tool chatter is appended; the final sentence is a scientific statement derived from the source table. `reproducibility` keeps only the language version and deterministic-computation note.

Report and JSON both keep the R5 winning substance: exact small-N Mann-Whitney with a stated minimum achievable `p`, the `60–90 °C` covariate-matched omnibus/post-hoc suite, cross-catalyst slope heterogeneity, Holm-adjusted pairwise contrasts, nine pre-declared families with unchanged `family_id` coverage, honest `status: "partial"`, and four graded uncertainties.

## Package Contents

| Path | Purpose | Dependencies |
|---|---|---|
| `SKILL.md` | Agent runtime workflow, assumption gates, OLS & ANOVA post-hoc methodology, family-aware multiplicity, and CLI contract | None |
| `scripts/stats_audit.py` | Pure stdlib 3-gate CLI (`profile-data`, `verify-stats`, `verify-result`) for CSV and SQLite | Python 3.9+ stdlib only |
| `references/scorecard.md` | Pre-delivery self-check rubric aligned with the 5 evaluation dimensions | None |
| `example/` | Clearly synthetic minimal cohort CSV, report JSON, and result JSON walkthrough | Python 3.9+ stdlib |

## CLI Reference (`scripts/stats_audit.py`)

Both `profile-data` and `verify-stats` accept either `--csv <file>` or `--sqlite <db> [--table <table>]`.

### Gate 1: `profile-data`
Profiles a raw CSV or SQLite table without mutating it or crashing on non-UTF-8 bytes, ragged rows, or singleton (`n=1`) groups.
```sh
python3 /skills/weekly-skill/scripts/stats_audit.py profile-data \
  --csv example/synthetic_cohort.csv \
  --group arm \
  -o /tmp/r6_profile.json
```
Outputs raw `sha256`, `size_bytes`, exact `n_total`/`n_valid`/`n_missing`/`n_invalid`/`duplicate_row_count`, per-column `mean`, `median`, `sample_sd` (`null` when `n_valid < 2`), IQR, Tukey `1.5*IQR` `outlier_flags`, `normality` (skewness, excess kurtosis, `shapiro_wilk_stat`, `shapiro_wilk_p` as the primary test, `jarque_bera_stat`, `jarque_bera_p` as sensitivity with a low-power note), `homoscedasticity` (Brown-Forsythe median-Levene F-test & variance ratio), `encoding_anomalies`, and `ragged_rows`. Pooled-profile normality is descriptive; ANOVA assumption checks must use the within-group residuals recorded by `verify-stats` or the result JSON.

### Gate 2: `verify-stats`
Deterministically recomputes descriptive statistics and inferential tests directly from raw CSV or SQLite data:
- `welch`: Welch two-sample t-test (`mean_diff`, `t_stat`, `df`, `p_value`, `cohens_d`, `hedges_g`, `ci95` for the mean difference, group normality).
- `paired`: Paired t-test on complete pairs (`n_pairs`, `n_incomplete_pairs`, `mean_diff`, `t_stat`, `df`, `p_value`, `cohens_d`, `hedges_g`, `ci95`).
- `anova`: One-way ANOVA (`f_stat`, `df_between`, `df_within`, `p_value`, `eta_squared`, `omega_squared`) plus automatic **Holm-adjusted pairwise post-hoc Welch and exact small-N Mann-Whitney** tables, and auto-computed Welch ANOVA / Kruskal-Wallis sensitivity. Provide `assumption_checks.residual_normality` (Shapiro-Wilk `W`, `p`) and `normality_basis: "within_group_residuals"`; a pooled-outcome basis is a hard error.
- `post_hoc` (alias `pairwise_posthoc`): Standalone Holm/Bonferroni/BH-FDR pairwise Welch or Mann-Whitney post-hoc verification.
- `mann_whitney`: Two-sample Mann-Whitney U test with tie correction and exact small-N permutation p-values (`n1 + n2 <= 20`).
- `pearson` / `spearman`: Correlation with `r`, `r_squared`, `t_stat`, `df`, `p_value`, and Fisher-z `ci95`.
- `ols` (aliases `linear_regression`, `ols_regression`): Simple OLS linear regression (`n`, `slope`, `intercept`, `r_squared`, `adj_r_squared`, `se_slope`, `se_intercept`, `residual_se`, `t_stat`, `df`, `p_value`, `ci95` for slope, `intercept_ci95`, `durbin_watson`, `residual_normality` with Shapiro-Wilk primary + Jarque-Bera sensitivity).
- `subset`: Any comparison may carry a declarative row filter, e.g. `{"temp_C": {"max": 90}}` or `[{"column": "temp_C", "lte": 90}]`, so covariate-matched cohorts are recomputed from the same raw table rather than hand-entered.
- **Family-aware multiplicity verification**: when `multiple_testing.families` is present, each comparison must carry a declared `family_id`; each family's raw p-values are Holm/Bonferroni/BH-FDR/`none` adjusted independently. The audit rejects missing/undeclared family ids, membership mismatches, duplicate families, `family_size != len(tests)`, unsupported methods, and a `family_adjusted_p_values` map whose keys do not exactly equal the declared test ids. `post_hoc_families` metadata must list per-pair test ids (or a legacy container whose true pair count matches `family_size`). Without a `families` block, the legacy single-family behavior is preserved.

```sh
python3 /skills/weekly-skill/scripts/stats_audit.py verify-stats \
  --report example/synthetic_report.json \
  --csv example/synthetic_cohort.csv \
  -o /tmp/r6_stats_audit.json
```

### Gate 3: `verify-result`
Contract-friendly audit of `/app/output/result.json`:
```sh
python3 /skills/weekly-skill/scripts/stats_audit.py verify-result \
  --result example/synthetic_result.json \
  --base-dir . \
  -o /tmp/r6_result_audit.json
```
- Honors native `output_contract` schemas: accepts `/input/...`, `/app/...`, and relative POSIX paths; accepts plain-string OR object `sources[]` and `uncertainties[]`; verifies optional 64-hex `sha256` digests when declared without failing when omitted.
- Validates nested `inferential_tests.multiple_testing`: resolves each `families[].tests` id to a result object with a numeric `p_value`, recomputes the within-family adjustment (including `none`), and requires the published `family_adjusted_p_values` keys and values to match exactly.
- Requires pooled-outcome normality to be labelled `normality_role: "descriptive_only"` and flags narrative text that claims a Hedges' `g` 95% CI without a `hedges_g_ci95` interval.
- Flags true scientific/factual errors: invalid/missing `case_id`, missing/mismatched verified source files, stringified numeric fields, causal/equivalence/CI overclaims, and `status: "completed"` when blocking uncertainties or failed assumptions exist.

## Exit Codes

| Subcommand | Default (non-blocking) | `--strict` mode | I/O or JSON error |
|---|---|---|---|
| `profile-data` | `0` | `0` | `2` |
| `verify-stats` | `0` (errors/warnings in JSON) | `0` if `error_count == 0`, else `2` | `2` |
| `verify-result` | `0` (errors/warnings in JSON) | `0` if `error_count == 0`, else `2` | `2` |

## Scope & Boundaries

- **In scope**: Descriptive stats, within-group residual Shapiro-Wilk primary + Jarque-Bera sensitivity, homoscedasticity checks, Welch/paired/ANOVA + Holm pairwise post-hoc/Mann-Whitney/Pearson/Spearman/OLS recomputation, effect sizes, correctly scoped 95% CIs, pre-declared family-aware Bonferroni/Holm/BH-FDR/`none` multiplicity control, covariate subset filters, SQLite & CSV profiling, and restrained scientific interpretation.
- **Out of scope**: Experimental protocol design, prospective power/sample-size estimation, manuscript drafting, silent imputation, or automatic outlier deletion.
- **Package hygiene**: Strictly UTF-8 text files (`.md`, `.py`, `.json`, `.csv`), zero symlinks, zero external dependencies.
