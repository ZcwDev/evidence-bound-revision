# Statistical Analysis & Result Interpretation — Pre-Delivery Scorecard

Use this checklist before finalizing `/app/output/result.json`. Never fabricate scores; record only verifiable execution evidence.

## 1. Actual Effect (40 pts)
- [ ] **Direct raw-data execution**: Actual files under `/input` were inspected (SHA-256 recorded), processed in `/app/work`, and deliverables written to `/app/output`.
- [ ] **Cleaning & denominator integrity**: Missing values, invalid numeric tokens, outliers, and exact duplicates were explicitly counted (`n_total == n_valid + n_missing + n_invalid`); missing values were never zero-filled or silently dropped.
- [ ] **Statistical accuracy**: Descriptive stats (n, mean/median, sample SD/IQR, range, units) and inferential stats (test statistic, df, exact p-value, effect size, 95% CI, multiple-testing adjustment) were deterministically recomputed and verified via `stats_audit.py verify-stats`.
- [ ] **Reproducibility**: All scripts, versions, random seeds, and audit JSONs are preserved so any headline number can be independently reproduced.

## 2. Usage Gain (25 pts)
- [ ] **Structured assumption checking**: Sample size, pairing, normality/variance homogeneity, zero-variance, and singleton (`n=1`) guards were checked prior to hypothesis testing.
- [ ] **Interpretation restraint**: Every claim pairs statistical significance with practical magnitude; observational designs avoid causal language (`correlation != causation`); non-significant results are never framed as equivalence without a formal equivalence test.
- [ ] **Budget discipline**: `stats_audit.py` invoked at most 3 times per case; non-zero audit exits logged as evidence without blocking honest delivery.

## 3. Innovation Gain (15 pts)
- [ ] **Zero-fill & p-value-only traps caught**: Automated recomputation rejects zero-filled missing values and p-value-only claims missing effect size or `n`.
- [ ] **Singleton & zero-variance safety**: Groups with `n_valid < 2` output `sample_sd: null`; zero-variance groups trigger explicit guards rather than division-by-zero crashes.
- [ ] **Encoding resilience**: Non-UTF-8 bytes and ragged CSV rows are logged in `encoding_anomalies` / `ragged_rows` without crashing profiling.

## 4. Reliable Experience (10 pts)
- [ ] **Read-only source safety**: Original input files are never modified.
- [ ] **Honest status contract**: `stats_audit.py verify-result` confirms `case_id`, portable relative `sources` with SHA-256, typed `uncertainties`, and `partial`/`insufficient_evidence` whenever raw data/variables are missing or assumptions fail.

## 5. Ecosystem Contribution (10 pts)
- [ ] **Zero-dependency stdlib tool**: `scripts/stats_audit.py` runs on stock Python 3.9+ without external packages.
- [ ] **Clean documentation & synthetic example**: `SKILL.md`, `README.md`, and `example/` match the shipped CLI and clearly label all example data as synthetic.
