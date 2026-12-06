# Minimal Runnable Example (SYNTHETIC EXAMPLE — NOT A FORMAL CASE)

> **NOTICE:** All CSV/JSON files in this directory are **synthetic minimal examples** demonstrating CLI interfaces, per-record isolation, paired vs unpaired CV separation, and `verify-result` contract checks. They do **not** represent formal evaluation cases.

## 1. Per-Record Endpoint Reconciliation (`reconcile-endpoints`)

`sample_endpoints.csv` has 5 rows; `R03` intentionally disagrees with `sample_manifest.csv` on `sample_id` (`S2` vs `S2_CTRL`) and `timepoint` (`15` vs `10`).

```bash
python3 scripts/experiment_audit.py reconcile-endpoints \
  example/sample_endpoints.csv \
  --manifest example/sample_manifest.csv
```

Exit code is `0`: `R03` is isolated in `conflicts`, all 4 clean rows remain in `verified_endpoints`, `zero_filled_missing_cells` is `false`, and `status` is `partial_with_conflicts`.

## 2. Paired vs Unpaired 5-Fold CV Evaluation (`paired-cv`)

```bash
python3 scripts/experiment_audit.py paired-cv \
  example/sample_cv_predictions.csv \
  --metric accuracy
```

Emits separated `paired_metrics` (`paired_delta_b_minus_a_mean: 0.1`, `wins_b: 3`, `wins_a: 1`, `ties: 1`) and `unpaired_metrics` (`estimator_a_mean: 0.85`, `estimator_b_mean: 0.95`), with `leakage_free: true`.

## 3. Result Contract Verification (`verify-result`)

```bash
python3 scripts/experiment_audit.py verify-result example/sample_result.json
```

Verifies `case_id`, `status`, portable relative paths + SHA-256 digests in `sources`, typed `uncertainties` (`{id, category, severity, affected_ids, description}`), honest `partial_with_conflicts` status, paired vs unpaired CV separation, and non-zero-filling of missing replicate cells.

## 4. Multi-Sheet `.xlsx` Manifest (`xlsx-manifest`)

```bash
python3 scripts/experiment_audit.py xlsx-manifest /path/to/workbook.xlsx
```
