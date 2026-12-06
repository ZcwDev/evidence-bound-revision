---
name: statistical-analysis-interpretation
description: Perform reproducible statistical analysis and restrained scientific result interpretation from raw CSV/TSV or SQLite data, enforcing assumption checks, effect sizes with 95% CIs, multiple-testing control, anti-p-hacking gates, and honest uncertainty reporting.
---

# Statistical Analysis & Result Interpretation (R2)

Operate directly on `/input/case.json`, `task.md`, data dictionaries, and raw CSV/TSV/SQLite bytes under `/input`. Work in `/app/work` and deliver reproducible artifacts plus `/app/output/result.json`. Never infer numbers from dataset names, labels, or examples, and never fabricate missing data or p-values.

## Core Workflow

1. **Raw Data, Dictionary & SQLite Inspection.** Read `case_id`, `output_contract`, units, missing-value codes, grouping/pairing keys, and raw files or SQLite tables before modeling. Record 64-hex SHA-256 digests and exact row/column counts. Distinguish exact duplicates, repeated keys, and legitimate repeated measures; never mutate source files.
2. **Assumption & Data-Quality Gates.** Before running any test, verify and log:
   - **Denominators & missingness**: Report `n_total`, `n_valid`, `n_missing`, `n_invalid` as native JSON numbers. Never zero-fill missing values or silently drop rows.
   - **Singleton & zero-variance guards**: When `n_valid < 2`, report `sample_sd: null` and skip parametric tests. When variance is zero (`sample_sd == 0`), flag `zero_variance` instead of dividing by zero.
   - **Design, normality & homoscedasticity**: Match test to design—never force 3+ groups into a 2-sample t-test (use one-way ANOVA / Kruskal-Wallis + adjusted post-hoc), and never run unpaired tests on paired data. Check normality (skewness, kurtosis, Jarque-Bera) and variance homogeneity (Brown-Forsythe / variance ratio); justify test choice and run nonparametric/permutation sensitivity checks on small or non-normal samples. Flag Tukey 1.5x IQR outliers and run sensitivity checks rather than deleting them silently.
3. **Deterministic Recomputation, Multiplicity & Anti-P-Hacking.** Run deterministic scripts in `/app/work` with fixed seeds and logged package versions. Every descriptive summary reports `n`, mean/median, sample SD/IQR, range, and units. Every inferential test MUST pair `n`, statistic, `df`, exact `p_value`, **effect size** (`cohens_d`/`hedges_g`/`eta_squared`/`rank_biserial_r`/`r_squared` with direction), **95% CI**, `assumption_checks`, and `test_selection_justification`. Whenever testing `>= 2` contrasts, apply and report **Bonferroni, Holm-Bonferroni, or Benjamini-Hochberg FDR** `adjusted_p_value`. Never cherry-pick raw `p < 0.05` when adjusted `p >= 0.05` or claim significance without verified computation.
4. **Restrained Scientific Interpretation.** Separate statistical significance from practical magnitude:
   - `correlation != causation`: On observational, cross-sectional, or retrospective designs, forbid causal verbs ("proves", "causes", "led to"); use associative language and note confounding.
   - `non-significant != equivalence`: Never claim "no difference" or "equivalent" from `p >= 0.05` without a formal equivalence/TOST test.
   - Explain 95% CIs accurately (interval for the population parameter, never the range of individual observations).
5. **Honest Status & Portable Contract.** Save `/app/output/result.json` early and update after verification. Preserve `case_id` and all `output_contract` fields, native numeric JSON types, portable relative POSIX `sources[]` (`dir/file`, no bare filenames or `..`) with verified SHA-256, and structured `uncertainties[]` (`{id, category, severity, affected_ids, description}`). Set `status` to `partial` or `insufficient_evidence` (never `completed`) whenever blocking uncertainties, missing data/units, or failed assumptions occur.

## Zero-Dependency 3-Gate Audit CLI (`scripts/stats_audit.py`)

Installed path: `python3 /skills/weekly-skill/scripts/stats_audit.py <subcommand>` (Python 3.9+ stdlib only; supports `--csv` and `--sqlite <db> --table <table>`).

**Budget-safe rule:** Invoke `stats_audit.py` at most **3 times per case** (once per gate). Non-zero exit codes (`1` = audit flag, `2` = I/O error) record structured evidence in JSON and must NEVER block honest delivery of `result.json`.

- **Gate 1 — Profile raw CSV/SQLite safely (normality, homoscedasticity, encoding, singletons):**
  ```sh
  python3 /skills/weekly-skill/scripts/stats_audit.py profile-data --csv /input/data.csv --group arm -o /app/work/profile.json
  ```
  (For SQLite inputs, replace `--csv /input/data.csv` with `--sqlite /input/data.sqlite --table <table>`.)
  Computes SHA-256, exact `n`/missing/invalid/duplicate counts, mean, median, `sample_sd` (`null` if `n < 2`), IQR, Tukey outliers, skewness/kurtosis/Jarque-Bera normality, Brown-Forsythe homoscedasticity, and `encoding_anomalies`.
- **Gate 2 — Recompute & audit statistical claims (anti-p-hacking & multiplicity):**
  ```sh
  python3 /skills/weekly-skill/scripts/stats_audit.py verify-stats --report /app/work/stats_report.json --csv /input/data.csv -o /app/work/stats_audit.json
  ```
  Deterministically recomputes descriptive stats, `welch`, `paired`, `anova`, `mann_whitney`, `pearson`, `spearman`, effect sizes, 95% CIs, and Bonferroni/Holm/BH-FDR `adjusted_p_value`; rejects stringified numbers, zero-fill, missing assumption checks/justifications, 3-group t-test misuse, fabricated/contradictory p-values or CIs, cherry-picked significance, and causal/equivalence/CI overclaims.
- **Gate 3 — Validate final `result.json` contract, SHA-256 & honesty:**
  ```sh
  python3 /skills/weekly-skill/scripts/stats_audit.py verify-result --result /app/output/result.json --base-dir /input -o /app/work/result_audit.json
  ```
  Enforces `case_id`, `status`, portable relative POSIX `sources[]` with on-disk SHA-256 match, structured `{id, category, severity, affected_ids, description}` `uncertainties[]`, native numeric JSON fields, and blocking-uncertainty honesty.

## References & Synthetic Example

- Full CLI documentation, schema & boundaries: [README.md](README.md)
- Pre-delivery rubric self-check scorecard: [references/scorecard.md](references/scorecard.md)
- Clearly synthetic end-to-end walkthrough (not a formal case): [example/README.md](example/README.md)

## Scope Boundaries

- Out of scope: experimental protocol design, prospective power calculation, manuscript drafting, silent imputation, or automatic outlier deletion.
- Package guarantee: strictly UTF-8 text files, zero symlinks, zero external dependencies in `scripts/stats_audit.py`.
