# Synthetic Example (Illustrative Only)

> **Notice**: All files in `example/` are **100% synthetic illustrations** created solely to demonstrate the R2 interface, workflow, and deterministic 3-gate audit CLI (`scripts/reading_task_audit.py`). They are **not** formal test cases, original author code, physical experiments, or official benchmark outputs.

## Files

- `sources/synthetic_paper_excerpt.txt` — Synthetic paper excerpt specifying hyperparameters (`learning_rate = 0.01`, `regularization_lambda = 0.05`, `seed = 42`) and Table 1 target metrics (`RMSE = 0.2450`, `R2 = 0.912`).
- `sources/synthetic_method_a.py` — Synthetic candidate numerical method A implementing the paper-explicit regularization (`0.05`).
- `sources/synthetic_method_b.py` — Synthetic candidate numerical method B whose code default uses `regularization_lambda = 0.50`, creating a verifiable parameter conflict and out-of-tolerance RMSE discrepancy.
- `synthetic_result.json` — Illustrative R2 `result.json` demonstrating single-canonical `metric_comparisons[]`, unified `sources/...` paths with verified 64-hex SHA-256 digests, timestamped `environment_snapshot`, exact signed `delta` and `rel_delta_pct`, evidence-bounded `discrepancy_attributions[]`, and honest `status: "partial"` / `reproduction_verdict: "partially_reproducible"`.

## Running the 3-Gate Audit CLI on This Example

From the submission root directory:
```bash
python3 scripts/reading_task_audit.py inventory --root example
python3 scripts/reading_task_audit.py verify-extraction --result example/synthetic_result.json --sources-dir example
python3 scripts/reading_task_audit.py verify-result --result example/synthetic_result.json
```
