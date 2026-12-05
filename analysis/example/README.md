# Minimal CSV + SQLite Example (Illustrative Example Only)

> **Notice**: All files in `example/` are synthetic, minimal illustrations designed solely to demonstrate the CLI interface and output schema of `scripts/parity_audit.py`. They are **not** formal test cases or formal evaluation outputs.

## Files
- `sample_measurements.csv`: 5-row multivariate CSV with 2 numeric columns (`strength_mpa`, `age_days`), 3 categorical columns (`sample_id`, `cohort`, `note`), 1 missing value (`NA`), and 1 singleton group (`cohort = C`, `n = 1`).
- `sample_seed.sql`: Pure UTF-8 SQL seed script that creates an equivalent SQLite database table (`measurements`) without shipping binary `.sqlite` files inside the UTF-8 Skill package.
- `expected_reconcile_example.json`: Illustrative output from running `reconcile` on `sample_measurements.csv` and the database created from `sample_seed.sql`.

## Run Locally

```sh
# 1. Profile all columns at once (cohort C has n=1 -> sample_sd is null, no crash)
python3 scripts/parity_audit.py profile-csv example/sample_measurements.csv \
  --group cohort -o /tmp/example_profile.json

# 2. Materialize the minimal example SQLite database
python3 -c "import sqlite3, pathlib; c=sqlite3.connect('/tmp/sample_measurements.sqlite'); c.executescript(pathlib.Path('example/sample_seed.sql').read_text(encoding='utf-8')); c.close()"

# 3. Inspect SQLite safely (typeof + CAST AS BLOB)
python3 scripts/parity_audit.py sqlite-safe-inspect /tmp/sample_measurements.sqlite \
  -o /tmp/example_sqlite_inspect.json

# 4. Reconcile CSV vs SQLite (exits 0 with status: parity_passed)
python3 scripts/parity_audit.py reconcile example/sample_measurements.csv /tmp/sample_measurements.sqlite \
  --table measurements -o /tmp/example_reconcile.json
```
