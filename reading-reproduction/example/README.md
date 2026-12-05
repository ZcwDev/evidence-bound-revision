# Synthetic Example (Illustrative Only)

> **Notice**: All files in `example/` are **100% synthetic illustrations** created solely to demonstrate the interface, workflow, and deterministic audit CLI (`scripts/reading_task_audit.py`). They are **not** formal test cases, original author code, physical experiments, or official benchmark outputs.

## Files

- `sources/synthetic_paper_excerpt.txt` — Synthetic paper excerpt specifying hyperparameters (`learning_rate = 0.01`, `regularization_lambda = 0.05`, `seed = 42`) and Table 1 target metrics (`RMSE = 0.2450`, `R2 = 0.912`).
- `sources/synthetic_method_a.py` — Synthetic candidate numerical method A implementing the paper-explicit regularization (`0.05`).
- `sources/synthetic_method_b.py` — Synthetic candidate numerical method B whose code default uses `regularization_lambda = 0.50`, creating a verifiable parameter conflict and out-of-tolerance RMSE discrepancy.
- `synthetic_result.json` — Illustrative `result.json` demonstrating honest `status: "partial"` and `reproduction_verdict: "partially_reproducible"` (because the full original dataset `sources/original_pmlb_full.csv` is missing and Method B exhibits a parameter-induced discrepancy).

## Running the Audit CLI on This Example

From the submission root directory:
```bash
python3 scripts/reading_task_audit.py inventory --root example
python3 scripts/reading_task_audit.py verify-extraction --result example/synthetic_result.json --sources-dir example
python3 scripts/reading_task_audit.py verify-result --result example/synthetic_result.json
```
