# Synthetic Example (`example/`)

> **SYNTHETIC EXAMPLE NOTICE:** All files in `example/` are synthetic illustrations demonstrating the CLI interface, orthogonal DoE schema, and audit behavior. They do **not** represent formal evaluation cases, real laboratory measurements, actual vendor quotes, or granted safety approvals.

## Files
- `synthetic_historical_runs.csv`: Minimal synthetic historical table containing one blank replicate cell (`SYN-H04` `yield_pct`), preserved as blank (never zero-filled).
- `synthetic_spec.json`: Bounded parameter optimization specification with `has_historical_response_data: true`, intersected finite domains, linear and mutex coupled constraints, an explicit prospective resource/price/booking contract, and 3 versioned candidate plans (`v1`, `v2`, `v3`) with non-collinear `run_matrix` designs (`|r| < 0.95`).
- `synthetic_result.json`: Sample `result.json` passing `verify-result` with exit `0`, honest `status: "partial"`, portable directory-prefixed relative POSIX paths (`example/...`) with verified 64-hex SHA-256 digests, typed `uncertainties`, and pending `confirmation_items`.

## Quick Verification
```bash
python3 scripts/exp_task_audit.py inventory example
python3 scripts/exp_task_audit.py verify-experiment example/synthetic_spec.json
python3 scripts/exp_task_audit.py verify-result example/synthetic_result.json
```
