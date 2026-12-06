# Statistical Analysis & Result Interpretation Skill (R2)

Reproducible scientific statistical analysis and restrained result-interpretation Skill (`statistical-analysis-interpretation`) built for raw tabular CSV/TSV datasets and SQLite databases. Pairs a crisp runtime workflow (`SKILL.md`) with a zero-dependency Python 3.9+ standard-library 3-gate audit CLI (`scripts/stats_audit.py`) so every descriptive metric, assumption check, inferential test, effect size, 95% CI, multiple-testing adjustment, and uncertainty statement is deterministically verifiable against raw bytes.

## Package Contents

| Path | Purpose | Dependencies |
|---|---|---|
| `SKILL.md` | Agent runtime workflow, assumption gates, anti-p-hacking rules, and budget-safe CLI contract | None |
| `scripts/stats_audit.py` | Pure stdlib 3-gate CLI (`profile-data`, `verify-stats`, `verify-result`) for CSV and SQLite | Python 3.9+ stdlib only |
| `references/scorecard.md` | Pre-delivery self-check rubric aligned with the 5 evaluation dimensions | None |
| `example/` | Clearly synthetic minimal cohort CSV, report JSON, and result JSON walkthrough | Python 3.9+ stdlib |

## CLI Reference (`scripts/stats_audit.py`)

Both `profile-data` and `verify-stats` accept either `--csv <file>` or `--sqlite <db> [--table <table>]`.

### Gate 1: `profile-data`
Profiles a raw CSV or SQLite table without mutating it or crashing on non-UTF-8 bytes, ragged rows, or singleton (`n=1`) groups.
```sh
python3 scripts/stats_audit.py profile-data \
  --csv example/synthetic_cohort.csv \
  --group arm \
  -o /tmp/r2_profile.json
```
Outputs:
- Raw file `sha256` and `size_bytes` (plus SQLite `table`/`tables` when reading SQLite)
- Exact `n_total`, `n_valid`, `n_missing`, `n_invalid`, and `duplicate_row_count` (never zero-filling)
- Per-column `mean`, `median`, `sample_sd` (`null` when `n_valid < 2`), `q1`, `q3`, `iqr`, `min`, `max`, `singleton`, `zero_variance`, Tukey `1.5*IQR` `outlier_flags`, and `normality` (`skewness`, `excess_kurtosis`, `jarque_bera_stat`, `jarque_bera_p`, `normality_flag`)
- `group_counts`, `grouped_numeric`, and `homoscedasticity` (Brown-Forsythe median-Levene F-test & variance ratio) when `--group` is provided
- `encoding_anomalies` (line number + `raw_hex`) and `ragged_rows`

### Gate 2: `verify-stats`
Deterministically recomputes descriptive statistics and inferential tests (`welch`, `paired`, `anova`, `mann_whitney`, `pearson`, `spearman`) plus multiple-testing adjustments (`bonferroni`, `holm`, `bh_fdr`) directly from raw CSV or SQLite data.
```sh
python3 scripts/stats_audit.py verify-stats \
  --report example/synthetic_report.json \
  --csv example/synthetic_cohort.csv \
  -o /tmp/r2_stats_audit.json
```
Flags:
- `non_numeric_field_type` when numeric fields are stringified or booleans
- `arithmetic_discrepancy` and `zero_filled_missing_values`
- `missing_assumption_check`, `missing_test_justification`, `multi_group_forced_into_two_sample_test`, `parametric_on_non_normal_small_sample`
- `p_value_only_claim`, `missing_confidence_interval`, `missing_multiple_testing_correction`, `multiple_testing_discrepancy`
- Anti-p-hacking / anti-fabrication: `invalid_p_value`, `invalid_confidence_interval`, `ci_pvalue_contradiction`, `cherry_picked_p_value`, `unadjusted_significance_overclaim`, `unverified_significance_claim`
- Restraint: `causal_overclaim_on_observational_design`, `nonsignificant_claimed_as_equivalence`, `ci_misinterpretation_as_individual_range`

### Gate 3: `verify-result`
Validates `/app/output/result.json` contract integrity, portability, SHA-256 verification, and honesty:
```sh
python3 scripts/stats_audit.py verify-result \
  --result example/synthetic_result.json \
  --base-dir . \
  -o /tmp/r2_result_audit.json
```
Checks:
- Non-empty `case_id` and valid `status` (`completed`, `partial`, `insufficient_evidence`, `failed`)
- Portable relative POSIX `sources[]` with at least one directory segment (rejects bare filenames, backslashes, leading `/`, `~`, `file://`, Windows drive letters, `.` and `..`) plus verified 64-hex `sha256` (checked against disk bytes when `--base-dir` is given)
- Structured typed `uncertainties[]` (`{id, category, severity, affected_ids, description}`) with unique `id`s and valid `severity`
- Native numeric JSON fields across statistical blocks
- Blocking-uncertainty honesty: rejects `status: "completed"` whenever sources are missing/mismatched or any blocking uncertainty (`high`/`critical`/`blocking` severity or blocking category) or assumption failure is present

## Exit Codes

| Subcommand | Exit `0` | Exit `1` | Exit `2` |
|---|---|---|---|
| `profile-data` | `completed`, `completed_with_anomalies`, or `empty_table` | — | Missing file/table, duplicate header, invalid `--group` |
| `verify-stats` | `verified` (zero violations) | `audit_failed` (violations recorded in JSON) | Missing file/table, malformed JSON, I/O error |
| `verify-result` | `valid` (zero violations) | `invalid` (violations recorded in JSON) | Missing file, malformed JSON, I/O error |

## Scope & Boundaries

- **In scope**: Descriptive statistics, normality & homoscedasticity checks, Welch/paired/ANOVA/Mann-Whitney/Pearson/Spearman recomputation, effect sizes, 95% CIs, Bonferroni/Holm/BH-FDR multiplicity control, SQLite & CSV profiling, and restrained scientific interpretation.
- **Out of scope**: Experimental protocol design, prospective power/sample-size estimation, manuscript drafting, silent imputation, or automatic outlier deletion.
- **Package hygiene**: Strictly UTF-8 text files (`.md`, `.py`, `.json`, `.csv`), zero symlinks, zero external dependencies.
