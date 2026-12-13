# Synthetic Example (Illustrative Only)

> **Notice**: All files in `example/` are **100% synthetic illustrations** created solely to demonstrate the R4 interface, numerical verification schema, and single-pass `audit` CLI (`scripts/reading_task_audit.py`). They are **not** formal test cases, original author code, physical experiments, or official benchmark outputs.

## Files

- `sources/synthetic_paper_excerpt.txt` — Synthetic paper excerpt specifying hyperparameters (`learning_rate = 0.01`, `regularization_lambda = 0.05`, `seed = 42`) and Table 1 target metrics (`RMSE = 0.2450`, `R2 = 0.912`).
- `sources/synthetic_method_a.py` — Synthetic candidate numerical method A implementing the paper-explicit regularization (`0.05`).
- `sources/synthetic_method_b.py` — Synthetic candidate numerical method B whose code default uses `regularization_lambda = 0.50`, creating a verifiable parameter conflict and out-of-tolerance RMSE discrepancy.
- `synthetic_result.json` — Illustrative R4 `result.json` demonstrating verbatim vs `assumed`/`missing_underspecified` parameter separation, logged `method_runs[]`, `convergence_checks[]` & `sensitivity_probes[]`, exact `abs_err` & `rel_err_pct`, target classifications (`reproduced_within_tolerance`, `discrepancy_detected`, `blocked_missing_spec`), evidence-bounded `discrepancy_attributions[]`, and honest `status: "partial"`.

## Running the Single-Pass R4 Audit CLI on This Example

From the submission root directory:
```bash
python3 scripts/reading_task_audit.py audit --result example/synthetic_result.json --sources-dir example --strict
```
