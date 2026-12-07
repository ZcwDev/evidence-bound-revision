# Statistical Analysis & Result Interpretation Skill (R3)

Reproducible scientific statistical analysis and restrained result-interpretation Skill (`statistical-analysis-interpretation`) built for raw tabular CSV/TSV datasets and SQLite databases. Pairs a domain-first runtime workflow (`SKILL.md`) with a zero-dependency Python 3.9+ standard-library 3-gate audit CLI (`scripts/stats_audit.py`) that is **contract-friendly and non-blocking by default** (exits `0` with structured `errors`/`warnings` JSON; pass `--strict` to exit `2` on audit errors).

## Package Contents

| Path | Purpose | Dependencies |
|---|---|---|
| `SKILL.md` | Agent runtime workflow, assumption gates, OLS & ANOVA post-hoc methodology, and CLI contract | None |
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
  -o /tmp/r3_profile.json
```
Outputs raw `sha256`, `size_bytes`, exact `n_total`/`n_valid`/`n_missing`/`n_invalid`/`duplicate_row_count`, per-column `mean`, `median`, `sample_sd` (`null` when `n_valid < 2`), IQR, Tukey `1.5*IQR` `outlier_flags`, `normality` (skewness, excess kurtosis, Jarque-Bera), `homoscedasticity` (Brown-Forsythe median-Levene F-test & variance ratio), `encoding_anomalies`, and `ragged_rows`.

### Gate 2: `verify-stats`
Deterministically recomputes descriptive statistics and inferential tests directly from raw CSV or SQLite data:
- `welch`: Welch two-sample t-test (`mean_diff`, `t_stat`, `df`, `p_value`, `cohens_d`, `hedges_g`, `ci95`, group normality).
- `paired`: Paired t-test on complete pairs (`n_pairs`, `n_incomplete_pairs`, `mean_diff`, `t_stat`, `df`, `p_value`, `cohens_d`, `hedges_g`, `ci95`).
- `anova`: One-way ANOVA (`f_stat`, `df_between`, `df_within`, `p_value`, `eta_squared`, `omega_squared`) plus automatic **Holm-adjusted pairwise post-hoc Welch and Mann-Whitney** tables (`post_hoc_welch_holm`, `post_hoc_mann_whitney_holm`) and verification of reported `post_hoc` pairs.
- `post_hoc` (alias `pairwise_posthoc`): Standalone Holm/Bonferroni/BH-FDR pairwise Welch or Mann-Whitney post-hoc verification.
- `mann_whitney`: Two-sample Mann-Whitney U test with tie correction (`u_stat`, `z_stat`, `p_value`, `rank_biserial_r`).
- `pearson` / `spearman`: Correlation with `r`, `r_squared`, `t_stat`, `df`, `p_value`, and Fisher-z `ci95`.
- `ols` (aliases `linear_regression`, `ols_regression`): Simple OLS linear regression (`n`, `slope`, `intercept`, `r_squared`, `adj_r_squared`, `se_slope`, `se_intercept`, `residual_se`, `t_stat`, `df`, `p_value`, `ci95` for slope, `residual_normality`).
- Multiple-testing verification across `>= 2` contrasts (`bonferroni`, `holm`, `bh_fdr`).

```sh
python3 /skills/weekly-skill/scripts/stats_audit.py verify-stats \
  --report example/synthetic_report.json \
  --csv example/synthetic_cohort.csv \
  -o /tmp/r3_stats_audit.json
```

### Gate 3: `verify-result`
Contract-friendly audit of `/app/output/result.json`:
```sh
python3 /skills/weekly-skill/scripts/stats_audit.py verify-result \
  --result example/synthetic_result.json \
  --base-dir . \
  -o /tmp/r3_result_audit.json
```
- Honors native `output_contract` schemas: accepts `/input/...`, `/app/...`, and relative POSIX paths; accepts plain-string OR object `sources[]` and `uncertainties[]`; verifies optional 64-hex `sha256` digests when declared without failing when omitted.
- Flags true scientific/factual errors: invalid/missing `case_id`, missing/mismatched verified source files, stringified numeric fields, causal/equivalence/CI overclaims, and `status: "completed"` when blocking uncertainties or failed assumptions exist.

## Exit Codes

| Subcommand | Default (non-blocking) | `--strict` mode | I/O or JSON error |
|---|---|---|---|
| `profile-data` | `0` | `0` | `2` |
| `verify-stats` | `0` (errors/warnings in JSON) | `0` if `error_count == 0`, else `2` | `2` |
| `verify-result` | `0` (errors/warnings in JSON) | `0` if `error_count == 0`, else `2` | `2` |

## Scope & Boundaries

- **In scope**: Descriptive stats, normality & homoscedasticity checks, Welch/paired/ANOVA + Holm pairwise post-hoc/Mann-Whitney/Pearson/Spearman/OLS recomputation, effect sizes, 95% CIs, Bonferroni/Holm/BH-FDR multiplicity control, SQLite & CSV profiling, and restrained scientific interpretation.
- **Out of scope**: Experimental protocol design, prospective power/sample-size estimation, manuscript drafting, silent imputation, or automatic outlier deletion.
- **Package hygiene**: Strictly UTF-8 text files (`.md`, `.py`, `.json`, `.csv`), zero symlinks, zero external dependencies.
