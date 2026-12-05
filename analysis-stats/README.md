# Statistical Analysis & Result Interpretation Skill (R1)

Reproducible scientific statistical analysis and restrained result-interpretation Skill (`statistical-analysis-interpretation`) built for raw tabular CSV/TSV datasets and SQLite inputs. Pairs a crisp runtime workflow (`SKILL.md`) with a zero-dependency Python 3.9+ standard-library audit CLI (`scripts/stats_audit.py`) so every descriptive metric, inferential claim, effect size, confidence interval, and uncertainty statement is deterministically verifiable against raw bytes.

## Package Contents

| Path | Purpose | Dependencies |
|---|---|---|
| `SKILL.md` | Agent runtime workflow, assumption guards, interpretation restraint, and budget-safe CLI rules | None |
| `scripts/stats_audit.py` | Pure stdlib CLI (`profile-data`, `verify-stats`, `verify-result`) | Python 3.9+ stdlib only |
| `references/scorecard.md` | Pre-delivery self-check rubric aligned with the 5 evaluation dimensions | None |
| `example/` | Clearly synthetic minimal cohort CSV, report JSON, and result JSON walkthrough | Python 3.9+ stdlib |

## CLI Reference (`scripts/stats_audit.py`)

### 1. `profile-data`
Profiles a raw CSV without mutating it or crashing on non-UTF-8 bytes, ragged rows, or singleton (`n=1`) groups.
```sh
python3 scripts/stats_audit.py profile-data \
  --csv example/synthetic_cohort.csv \
  --group arm \
  -o /tmp/r1_profile.json
```
Outputs:
- Raw file `sha256` and `size_bytes`
- Exact `n_total`, `n_valid`, `n_missing`, `n_invalid`, and `duplicate_row_count` (never zero-filling missing values)
- Per-column `mean`, `median`, `sample_sd` (`null` when `n_valid < 2`), `q1`, `q3`, `iqr`, `min`, `max`, `singleton`, `zero_variance`, and Tukey `1.5*IQR` `outlier_flags`
- `group_counts` and `grouped_numeric` summaries when `--group` is provided
- `encoding_anomalies` (line number + `raw_hex`) and `ragged_rows`

### 2. `verify-stats`
Deterministically recomputes descriptive statistics and two-group Welch (unpaired) or paired comparisons (mean difference, `t_stat`, `df`, exact Student-t two-sided `p_value`, Cohen's `d`, Hedges' `g`, and 95% CI) directly from the raw CSV and audits the report JSON.
```sh
python3 scripts/stats_audit.py verify-stats \
  --report example/synthetic_report.json \
  --csv example/synthetic_cohort.csv \
  -o /tmp/r1_stats_audit.json
```
Flags:
- `arithmetic_discrepancy` when reported numbers diverge from recomputed values beyond `--rel-tol` / `--abs-tol`
- `zero_filled_missing_values` when missing rows are silently replaced with `0` or counted in `n_valid`
- `p_value_only_claim` when a `p_value` is reported without effect size (`cohens_d`/`hedges_g`/`effect_size`) or sample size (`n`)
- `causal_overclaim_on_observational_design` when causal verbs appear on observational/cross-sectional/correlational designs
- `nonsignificant_claimed_as_equivalence` when `p >= 0.05` is interpreted as equivalence without an equivalence test
- `insufficient_sample_size` / `zero_variance` assumption guards

### 3. `verify-result`
Validates `/app/output/result.json` contract integrity and honesty:
```sh
python3 scripts/stats_audit.py verify-result \
  --result example/synthetic_result.json \
  --base-dir example \
  -o /tmp/r1_result_audit.json
```
Checks:
- Non-empty `case_id` and valid `status` (`completed`, `partial`, `insufficient_evidence`, `failed`)
- Portable relative `sources` (no leading `/`, `..`, `file://`, or Windows drive letters) with 64-hex `sha256`
- Structured typed `uncertainties` (objects with `type` and `detail`, never bare strings)
- Enforces `partial` or `insufficient_evidence` (rejects `completed`) whenever sources are empty, raw data/variables are missing, or critical assumptions fail

## Exit Codes

| Subcommand | Exit `0` | Exit `1` | Exit `2` |
|---|---|---|---|
| `profile-data` | `completed`, `completed_with_anomalies`, or `empty_table` | — | Missing file, duplicate header, invalid `--group` |
| `verify-stats` | `verified` (zero violations) | `audit_failed` (violations recorded in JSON) | Missing file, malformed JSON, I/O error |
| `verify-result` | `valid` (zero violations) | `invalid` (violations recorded in JSON) | Missing file, malformed JSON, I/O error |

## Scope & Boundaries

- **In scope**: Descriptive statistics, parametric/non-parametric assumption checks, two-group Welch & paired inferential verification, effect sizes (Cohen's d / Hedges' g), 95% CIs, multiple-testing disclosure, and restrained scientific interpretation.
- **Out of scope**: Experimental protocol design, prospective power/sample-size estimation, manuscript drafting, silent imputation, or automatic outlier deletion.
- **Package hygiene**: Strictly UTF-8 text files (`.md`, `.py`, `.json`, `.csv`), zero symlinks, zero external dependencies.
