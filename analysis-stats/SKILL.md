---
name: statistical-analysis-interpretation
description: Perform reproducible statistical analysis and restrained scientific result interpretation from raw tabular or SQLite data, enforcing assumption checks, effect sizes with 95% CIs, multiple-testing control, and honest uncertainty reporting.
---

# Statistical Analysis & Result Interpretation (R1)

Operate directly on `/input/case.json`, `task.md`, data dictionaries, and actual data bytes under `/input`. Work in `/app/work` and deliver final artifacts plus `/app/output/result.json`. Never infer values from dataset names, labels, or examples, and never fabricate missing raw data.

## Core Workflow

1. **Direct Raw Data & Dictionary Inspection.** Read `case_id`, `output_contract`, units, missing-value codes, grouping/pairing keys, and raw files before modeling. Record SHA-256 hashes and exact row/column counts. Distinguish exact duplicate rows, repeated keys, and legitimate repeated measures; never mutate source files.
2. **Assumption & Data-Quality Guards.** Before running any test, verify:
   - **Sample size & missingness**: Report `n_total`, `n_valid`, `n_missing`, `n_invalid` per group/variable. Never zero-fill missing values or silently drop rows.
   - **Singleton & zero-variance guards**: When `n_valid < 2`, report `sample_sd: null` and skip parametric tests. When group variance is zero (`sample_sd == 0`), flag `zero_variance` instead of dividing by zero.
   - **Design & distribution checks**: Respect pairing/clustering/repeated measures (never run unpaired tests on paired data, and never force 3+ groups into a 2-sample t-test). Assess normality and variance homogeneity; prefer Welch's t-test or rank/permutation methods when assumptions fail or `n` is small. Flag outliers (e.g., 1.5x IQR) and run sensitivity checks rather than deleting them silently.
3. **Deterministic Recomputation (Never P-Value-Only).** Execute reproducible scripts in `/app/work` with fixed seeds and logged package versions. Every descriptive summary reports `n`, center (mean/median), spread (sample SD/IQR), range, and units. Every inferential claim MUST pair `n`, test statistic, degrees of freedom, exact `p`-value, **effect size** (e.g., Cohen's d / Hedges' g / R^2 / Cramer's V with direction), and **95% confidence interval**. Apply and disclose multiple-testing adjustments (Holm-Bonferroni or Benjamini-Hochberg FDR) whenever testing multiple outcomes or pairwise contrasts.
4. **Strict Observational-vs-Causal & Interpretation Restraint.** Translate statistics into domain terms separating statistical significance from practical magnitude.
   - `correlation != causation`: On observational, cross-sectional, or retrospective designs, forbid causal verbs ("proves", "causes", "led to"); use associative language and note confounding.
   - `non-significant != equivalence`: Never claim "no difference" or "equivalent" from `p >= 0.05` alone without a formal equivalence/TOST bound or narrow CI.
   - Explain CIs accurately (interval estimate for the population parameter, not the range of individual observations).
5. **Honest Status & Portable Delivery.** Save `/app/output/result.json` early and update after verification. Preserve every `output_contract` field and `case_id`. If required raw data, columns, units, or assumptions fail, set `status` to `partial` or `insufficient_evidence` with structured typed `uncertainties`—never `completed`.

## Zero-Dependency Audit CLI (`scripts/stats_audit.py`)

Installed path: `python3 /skills/weekly-skill/scripts/stats_audit.py <subcommand>` (Python 3.9+ stdlib only).

**Budget-safe rule:** Invoke `stats_audit.py` at most **3 times per case** (e.g., once per subcommand). Non-zero exit codes (`1` = audit flag, `2` = I/O error) record structured evidence in JSON and must NEVER block honest delivery of `result.json`.

- **1. Profile raw CSV safely (encoding-safe, singleton-safe, outlier-aware):**
  ```sh
  python3 /skills/weekly-skill/scripts/stats_audit.py profile-data --csv /input/data.csv --group arm -o /app/work/profile.json
  ```
  Computes SHA-256, exact `n`/missing/invalid/duplicate counts (never zero-filling), mean, median, `sample_sd` (`null` if `n < 2`), IQR, min/max, Tukey outlier flags, group counts, and `encoding_anomalies` without crashing on non-UTF-8 bytes.
- **2. Recompute & audit statistical claims against raw CSV:**
  ```sh
  python3 /skills/weekly-skill/scripts/stats_audit.py verify-stats --report /app/work/stats_report.json --csv /input/data.csv -o /app/work/stats_audit.json
  ```
  Deterministically recomputes descriptive stats and two-group Welch/paired mean differences, Cohen's d, Hedges' g, and 95% CIs; flags arithmetic discrepancies, zero-filled missing values, p-value-only claims missing effect size or `n`, and causal overclaiming on observational designs.
- **3. Validate final `result.json` contract & honesty:**
  ```sh
  python3 /skills/weekly-skill/scripts/stats_audit.py verify-result --result /app/output/result.json -o /app/work/result_audit.json
  ```
  Checks `case_id`, `status`, portable relative `sources` with SHA-256, structured typed `uncertainties`, and enforces `partial`/`insufficient_evidence` whenever raw data/variables are missing or assumptions fail.

## References & Synthetic Example

- Full CLI documentation, schema & boundaries: [README.md](README.md)
- Pre-delivery rubric self-check scorecard: [references/scorecard.md](references/scorecard.md)
- Clearly synthetic end-to-end walkthrough (not a formal case): [example/README.md](example/README.md)

## Scope Boundaries

- Out of scope: experimental design, prospective sample-size/power calculation, manuscript writing, silent imputation, or automatic outlier deletion.
- Package guarantee: strictly UTF-8 text files, zero symlinks, zero external dependencies in `scripts/stats_audit.py`.
