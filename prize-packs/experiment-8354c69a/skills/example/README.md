# Minimal Runnable Example (SYNTHETIC EXAMPLE — NOT A FORMAL CASE)

> **NOTICE:** All CSV/JSON files in this directory are **synthetic minimal examples** demonstrating CLI interfaces, per-record isolation, paired vs unpaired CV separation, leakage sensitivity, and contract-friendly `verify-result` audits. They do **not** represent formal evaluation cases.

## 1. Per-Record Endpoint Reconciliation (`reconcile-endpoints`)

`sample_endpoints.csv` has 5 rows; `R03` intentionally disagrees with `sample_manifest.csv` on `sample_id` (`S2` vs `S2_CTRL`) and `timepoint` (`15` vs `10`).

```bash
python3 /skills/weekly-skill/scripts/experiment_audit.py reconcile-endpoints \
  /skills/weekly-skill/example/sample_endpoints.csv \
  --manifest /skills/weekly-skill/example/sample_manifest.csv
```

Exit code is `0`: `R03` is isolated in `conflicts`, all 4 clean rows remain in `verified_endpoints`, `zero_filled_missing_cells` is `false`, and `status` is `partial_with_conflicts`.

## 2. Paired vs Unpaired 5-Fold CV Evaluation (`paired-cv`)

```bash
python3 /skills/weekly-skill/scripts/experiment_audit.py paired-cv \
  /skills/weekly-skill/example/sample_cv_predictions.csv \
  --metric accuracy
```

Emits separated `paired_metrics` (`paired_delta_b_minus_a_mean: 0.1`, `wins_b: 3`, `wins_a: 1`, `ties: 1`) and `unpaired_metrics` (`estimator_a_mean: 0.85`, `estimator_b_mean: 0.95`), with `leakage_free: true`. When a cross-fold `sample_id` overlap exists, recompute fold metrics after dropping the duplicated row and on uncontaminated folds only, and report both results in the deliverable.

## 3. Contract-Friendly Result Audit (`verify-result`)

```bash
python3 /skills/weekly-skill/scripts/experiment_audit.py verify-result \
  /skills/weekly-skill/example/sample_result.json
```

Exits `0` by default with structured `errors` and `warnings` (pass `--strict` to exit `2` when `errors` is non-empty). Accepts `/input/...` paths, plain-string or structured `sources`/`uncertainties`, optional `sha256`, and sibling `control_audit.py` / `least_squares_call.py` records.

## 4. Multi-Sheet `.xlsx` Manifest (`xlsx-manifest`)

```bash
python3 /skills/weekly-skill/scripts/experiment_audit.py xlsx-manifest /input/workbook.xlsx
```
