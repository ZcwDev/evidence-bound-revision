# Analysis Skill R5 Self-Check Scorecard

Use this checklist before finalizing `/app/output/result.json` on any scientific data analysis case. Do not invent scores; record only verifiable execution evidence.

## 1. Actual Effect (40 pts)
- [ ] **End-to-end execution**: Raw inputs read from actual files under `/input`, processed in `/app/work`, deliverables written to `/app/output`.
- [ ] **Numerical & rule accuracy**: Cleaning rules (missing tokens, invalid numerics, duplicates) match the data dictionary and executed script; denominator identity `n_total == n_valid + n_missing + n_invalid` holds for every reported group and column.
- [ ] **Completeness**: All `output_contract` fields and exact `case_id` are present in `/app/output/result.json`; every referenced file path exists and is non-empty.
- [ ] **Verifiability**: Raw input SHA-256, SQL queries, scripts, and intermediate audit JSONs are preserved so any headline number can be recomputed.

## 2. Usage Gain (25 pts)
- [ ] **Single-pass multivariate coverage**: `parity_audit.py profile-csv` used once (where appropriate) to profile all columns without hand-coding boilerplate loops.
- [ ] **Budget discipline**: `parity_audit.py` invoked at most **2 times**; no redundant rescans or blocking retries.
- [ ] **Honest partial delivery**: Early `result.json` saved; any incomplete or blocked step is transparently marked rather than fabricated.

## 3. Innovation Gain (15 pts)
- [ ] **Singleton-safe statistics**: Groups with `n_valid < 2` report `sample_sd: null` (or `NA`) instead of throwing `StatisticsError`.
- [ ] **Lossless non-UTF-8 SQLite handling**: `sqlite-safe-inspect` reads via `typeof(col)` + `CAST(col AS BLOB)` so invalid UTF-8 `TEXT` bytes and `BLOB` cells are flagged in `encoding_anomalies` with `raw_hex` without crashing.
- [ ] **Cross-source parity**: When both CSV and SQLite are provided, `reconcile` verifies row count, schema, encoding cleanliness, and numeric means/sums within tolerance.

## 4. Reliable Experience (10 pts)
- [ ] **Read-only safety**: Source files and SQLite databases are never mutated; active `-wal` files are hashed and checked for mid-read changes.
- [ ] **Explicit anomaly reporting**: Missing values, non-numeric tokens, encoding anomalies, and join cardinality violations are surfaced in structured JSON rather than silently dropped.
- [ ] **Graceful degradation**: Non-zero audit exit codes (e.g., `parity_mismatch` exit 1) are logged as evidence and never halt delivery of the primary analysis.

## 5. Ecosystem Contribution (10 pts)
- [ ] **Self-contained documentation**: `README.md`, `SKILL.md`, and `example/` match the shipped scripts and CLI flags.
- [ ] **Zero external dependencies**: Core audit scripts (`parity_audit.py`, `table_audit.py`, `join_audit.py`) run on stock Python 3.9+ stdlib.
- [ ] **Clean package hygiene**: Strictly UTF-8 text files, no symlinks, no fabricated benchmark numbers or formal case answers.
