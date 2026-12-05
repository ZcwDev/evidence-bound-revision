# Traceable Scientific Data Analysis Skill (R5)

Reproducible multi-step scientific data analysis Skill (`traceable-data-analysis`) for CSV/TSV tables, Excel workbooks, and SQLite databases. Designed to pair explicit data-dictionary rules with zero-dependency audit scripts so every reported number, plot, and anomaly is traceable back to raw bytes.

## Contents

| Path | Purpose | Dependencies |
|---|---|---|
| `SKILL.md` | Agent workflow & runtime contract (5-step analysis + budget-safe audit rules) | None |
| `scripts/parity_audit.py` | Multivariate CSV profiler (`profile-csv`), encoding-safe SQLite inspector (`sqlite-safe-inspect`), and CSV-vs-SQLite parity reconciler (`reconcile`) | Python 3.9+ stdlib only |
| `table_audit.py` | Single-metric CSV/TSV descriptive pipeline (snapshot, clean CSV, events JSONL, summary JSON, Markdown report, optional plot) and read-only SQLite query runner | Python 3.9+ stdlib (optional Matplotlib 3.6+ for `--plot`) |
| `join_audit.py` | Pre-merge CSV key cardinality & projected row-count auditor (`one-to-one`, `many-to-one`, `one-to-many`, `many-to-many`) | Python 3.9+ stdlib only |
| `references/scorecard.md` | Pre-delivery verification scorecard aligned with the 5 rubric dimensions | None |
| `example/` | Self-contained minimal CSV + SQLite seed example (strictly illustrative, not a formal test case) | Python 3.9+ stdlib / `sqlite3` |

## What's New in R5

1. **Multivariate CSV profiling (`scripts/parity_audit.py profile-csv`)**: Profiles all numeric and categorical columns in one pass, with exact row counts, missing counts, denominator reconciliation, and graceful `sample_sd: null` whenever `n_valid < 2` (so singleton `n=1` groups never crash `statistics.stdev`).
2. **Non-UTF-8 safe SQLite inspection (`scripts/parity_audit.py sqlite-safe-inspect`)**: Reads every cell via `typeof(col)` and `CASE WHEN typeof(col) IN ('text','blob') THEN CAST(col AS BLOB) ELSE col END`, preventing Python `sqlite3` UTF-8 decode crashes on corrupted `TEXT` bytes and logging all invalid UTF-8 `TEXT` and `BLOB` cells with `row_id`, `column`, `storage_type`, and `raw_hex` under `encoding_anomalies`.
3. **CSV-vs-SQLite parity verification (`scripts/parity_audit.py reconcile`)**: Verifies row count, schema (names and order), SQLite encoding cleanliness, and numeric column `n_valid` / `mean` / `sum` within configurable tolerances (`--rel-tol`, `--abs-tol`).
4. **Budget-safe integration**: `SKILL.md` caps `parity_audit.py` invocations at **at most 2 per case** and mandates that audit warnings/exits never block honest delivery of `result.json`.

## Quickstart

### 1. Multivariate CSV Profile (with Grouping)
```sh
python3 scripts/parity_audit.py profile-csv example/sample_measurements.csv \
  --group cohort -o /tmp/r5_profile.json
```

### 2. Build the Minimal Example SQLite DB & Run Safe Inspection
```sh
python3 -c "import sqlite3, pathlib; conn=sqlite3.connect('/tmp/sample.sqlite'); conn.executescript(pathlib.Path('example/sample_seed.sql').read_text()); conn.close()"
python3 scripts/parity_audit.py sqlite-safe-inspect /tmp/sample.sqlite \
  -o /tmp/r5_sqlite_inspect.json
```

### 3. Reconcile CSV vs SQLite
```sh
python3 scripts/parity_audit.py reconcile example/sample_measurements.csv /tmp/sample.sqlite \
  --table measurements --rel-tol 1e-6 -o /tmp/r5_reconcile.json
```

### 4. Single-Column Descriptive Pipeline & Pre-Join Key Audit (Preserved from R4)
```sh
python3 table_audit.py profile example/sample_measurements.csv /tmp/r5_table_audit \
  --value strength_mpa --group cohort --missing NA --unit MPa

python3 join_audit.py left.csv right.csv /tmp/r5_join_check.json \
  --key sample_id ref_id --relationship many-to-one
```

## Exit Codes & Failure Handling

| Script / Subcommand | Exit `0` | Exit `1` | Exit `2` |
|---|---|---|---|
| `parity_audit.py profile-csv` | Completed (or `empty_table`) | — | Missing file, malformed CSV, duplicate header, invalid column |
| `parity_audit.py sqlite-safe-inspect` | Completed (including `completed_with_anomalies` when bad UTF-8 or BLOB cells are flagged cleanly) | — | Missing DB, unreadable SQLite file, missing requested table, source changed mid-read |
| `parity_audit.py reconcile` | `parity_passed` (all checks within tolerance) | `parity_mismatch` (JSON report still written with exact mismatch details) | Fatal I/O, CSV, or SQLite error |
| `table_audit.py` | Completed | — | Input/SQL/BLOB/output error |
| `join_audit.py` | Relationship & constraints passed | Relationship violation (JSON audit written) | Input/output error |

## Scope & Boundaries

- **In scope**: Tabular CSV/TSV files, SQLite databases (read-only), explicit missing-token accounting, descriptive statistics, cross-source parity checks, and pre-join cardinality audits.
- **Out of scope**: Automatic imputation, silent outlier removal, modifying source databases, or replacing domain-specific statistical modeling (regression, classification, hypothesis testing), which should be written in `/app/work` scripts and verified against the same audit checkpoints.
- **Resource contract**: All files in this Skill package are UTF-8 text files (no binary blobs, no symlinks) for clean Harbor installation under `/skills/weekly-skill`.
