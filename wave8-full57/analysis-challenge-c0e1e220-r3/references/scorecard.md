# Statistical Analysis & Result Interpretation — Pre-Delivery Scorecard (R3)

Use this checklist before finalizing `/app/output/result.json`. Never fabricate scores; record only verifiable execution evidence.

## 1. Actual Effect (40 pts)
- [ ] **Direct raw-data / SQLite execution**: Actual files or SQLite tables under `/input` were inspected read-only, processed in `/app/work`, and deliverables written to `/app/output`.
- [ ] **Cleaning & denominator integrity**: Missing values, invalid numeric tokens, outliers, and exact duplicates were explicitly counted (`n_total == n_valid + n_missing + n_invalid`); missing values were never zero-filled or silently dropped.
- [ ] **Statistical accuracy & native types**: Descriptive stats (`n`, mean/median, sample SD/IQR, range, units) and inferential stats (statistic, `df`, exact `p_value`, effect size, 95% CI, OLS slope/R2/adj-R2, ANOVA Holm post-hoc pairs, multiple-testing `adjusted_p_value`) use native JSON numbers and pass `stats_audit.py verify-stats`.
- [ ] **Reproducibility**: All scripts, package versions, random seeds, and audit JSONs are preserved so any headline number can be independently reproduced.

## 2. Usage Gain (25 pts)
- [ ] **Assumption & design gates**: Normality (skewness/kurtosis/Jarque-Bera), homoscedasticity (Brown-Forsythe/variance ratio), sample size, pairing, zero-variance, and singleton (`n=1`) guards were checked prior to hypothesis testing, with explicit `test_selection_justification`.
- [ ] **Multiplicity & anti-p-hacking**: Bonferroni, Holm-Bonferroni, or BH-FDR adjustments are applied whenever `>= 2` contrasts (or ANOVA pairwise post-hoc contrasts) are tested; raw `p < 0.05` is never cherry-picked when `adjusted_p_value >= 0.05`.
- [ ] **Interpretation restraint**: Every claim pairs statistical significance with practical magnitude; observational designs avoid causal language (`correlation != causation`); non-significant results are never framed as equivalence without TOST/equivalence testing; 95% CIs are never misread as individual observation ranges.
- [ ] **Budget discipline**: `stats_audit.py` invoked at most 3 times per case (non-blocking by default).

## 3. Innovation Gain (15 pts)
- [ ] **Multi-design deterministic recomputation**: Supports CSV and SQLite directly for `welch`, `paired`, `anova` + Holm pairwise post-hoc Welch/Mann-Whitney, `mann_whitney`, `pearson`, `spearman`, and `ols` linear regression with exact pure-stdlib math.
- [ ] **Anti-fabrication & misuse traps caught**: Automated audit flags stringified numbers, zero-filled missing values, 3+ groups stuffed into 2-sample t-tests, contradictory p-values/CIs, unverified significance claims, and p-value-only claims.
- [ ] **Singleton, zero-variance & encoding resilience**: Groups with `n_valid < 2` output `sample_sd: null`; zero-variance groups trigger explicit guards; non-UTF-8 bytes and ragged CSV rows are logged without crashing.

## 4. Reliable Experience (10 pts)
- [ ] **Read-only source safety**: Original input files and SQLite databases are opened read-only and never modified.
- [ ] **Native contract & honest status**: `stats_audit.py verify-result` honors the case's native `output_contract` verbatim (accepting `/input/...` paths, plain-string or object `sources`/`uncertainties`, and verifying optional `sha256` when declared), and enforces `partial`/`insufficient_evidence` whenever blocking issues or assumption failures occur.

## 5. Ecosystem Contribution (10 pts)
- [ ] **Zero-dependency stdlib tool**: `scripts/stats_audit.py` runs on stock Python 3.9+ without external packages.
- [ ] **Clean documentation & synthetic example**: `SKILL.md`, `README.md`, and `example/` match the shipped CLI and clearly label all example data as synthetic.
