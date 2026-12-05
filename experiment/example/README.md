# Minimal Runnable Example (SYNTHETIC EXAMPLE — NOT A FORMAL CASE)

> **NOTICE:** All CSV files and outputs in this directory are **synthetic minimal examples** created solely to demonstrate CLI interfaces and per-record isolation. They do **not** represent formal evaluation cases or benchmark results.

## 1. Per-Record Endpoint Reconciliation (`reconcile-endpoints`)

`sample_endpoints.csv` has 5 rows; `R03` intentionally disagrees with `sample_manifest.csv` on both `sample_id` (`S2` vs `S2_CTRL`) and `timepoint` (`15` vs `10`).

Run from the `submission/` root:

```bash
python3 scripts/experiment_audit.py reconcile-endpoints \
  example/sample_endpoints.csv \
  --manifest example/sample_manifest.csv
```

Illustrative example output (abbreviated):

```json
{
  "command": "reconcile-endpoints",
  "status": "partial_with_conflicts",
  "counts": {
    "total_rows": 5,
    "verified_count": 4,
    "conflict_count": 1
  },
  "verified_endpoints": [
    {"source_line": 2, "record_id": "R01", "sample_id": "S1", "timepoint": "0", "metric": "absorbance", "value": 0.12, "unit": "AU", "status": "verified"},
    {"source_line": 3, "record_id": "R02", "sample_id": "S1", "timepoint": "10", "metric": "absorbance", "value": 0.45, "unit": "AU", "status": "verified"},
    {"source_line": 5, "record_id": "R04", "sample_id": "S3", "timepoint": "0", "metric": "absorbance", "value": 0.11, "unit": "AU", "status": "verified"},
    {"source_line": 6, "record_id": "R05", "sample_id": "S3", "timepoint": "10", "metric": "absorbance", "value": 0.47, "unit": "AU", "status": "verified"}
  ],
  "conflicts": [
    {
      "source_line": 4,
      "record_id": "R03",
      "reasons": ["id_conflict", "time_conflict"]
    }
  ]
}
```

Notice that exit code is `0`: the 1 bad row is isolated in `conflicts` while all 4 clean endpoints remain verified.

## 2. Paired 5-Fold CV Evaluation (`paired-cv`)

`sample_cv_predictions.csv` contains synthetic 5-fold predictions for two estimators (`pred_a`, `pred_b`) with unique `sample_id`s per fold.

```bash
python3 scripts/experiment_audit.py paired-cv \
  example/sample_cv_predictions.csv \
  --metric accuracy
```

Illustrative example summary:
- `n_folds_evaluated`: `5`, `leakage_free`: `true`
- `estimator_a_mean`: `0.85` (`sd`: `0.13693064`)
- `estimator_b_mean`: `0.95` (`sd`: `0.1118034`)
- `paired_delta_b_minus_a_mean`: `+0.10` (`sd`: `0.2236068`), `wins_b: 3`, `wins_a: 1`, `ties: 1`

## 3. Multi-Sheet `.xlsx` Manifest (`xlsx-manifest`)

To inspect any multi-sheet `.xlsx` workbook without installing `openpyxl` or `pandas`:

```bash
python3 scripts/experiment_audit.py xlsx-manifest /path/to/workbook.xlsx
```

This emits workbook SHA-256, `sheet_count`, and per-sheet `name`, `state`, `dimension`, `row_count`, `non_empty_row_count`, `cell_count`, and `xml_sha256`.
