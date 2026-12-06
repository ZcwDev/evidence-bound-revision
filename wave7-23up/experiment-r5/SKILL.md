---
name: experimental-anomaly-audit
description: Interpret experimental outcomes with per-record isolation, provenance digests, paired vs unpaired CV audits, ranked anomaly evidence chains, budgeted follow-up plans, and deterministic result.json verification.
---

# Experimental Anomaly Audit

Read `/input/case.json`, `task.md`, and all original files first. Preserve the exact `case_id` and `output_contract`. Write intermediate work to `/app/work` and final deliverables (`result.json` + audits) to `/app/output`. Never fabricate measurements, zero-fill missing replicate cells, or pool technical replicates as independent samples.

## 1. Provenance & Per-Record Isolation
- Record every source with a **portable relative path** (no host absolute paths or `..`), 64-hex `sha256`, sheet/row/cell locators, instrument/method, original unit, experimental unit, repeated-measure structure, batch, control, run order, and exclusions.
- For multi-sheet `.xlsx` workbooks, run `xlsx-manifest` first so no tab or hidden sheet is missed.
- Reconcile raw readings against sample sheets/manifests via `reconcile-endpoints`.
- **Per-record isolation:** Never abort or discard clean rows when some rows conflict. Isolate bad/missing/non-numeric rows in `conflicts` (with source line, reasons, raw fields) and emit all clean rows in `verified_endpoints`.
- **No zero-filling:** Leave blank or missing replicate cells isolated/null; never replace them with `0`.
- For split readings, sample tables, and equipment logs, build per-flag joins keyed by ID and traceable time/channel, separate disagreement from missing fields, check sensitivity across defensible joins, and state non-crossed effects the design cannot separate.

## 2. Controls, Trends & Ranked Evidence Chains
- State trends on matched intervals with direction, endpoints, magnitude, units, support (`n`), and estimation uncertainty.
- Apply explicit domain acceptance thresholds first; only if none exist, distinguish descriptive flags from failure and validate assumptions before using `control_audit.py` (MAD screen on independent control cohorts).
- Report conclusion sensitivity with vs without flagged rows.
- For each flag, report sample/batch/channel/time, source row(s), raw value, comparison cohort and `n`, baseline, signed departure, threshold, and what evidence would overturn the flag.
- Separate verified data/processing anomalies from candidate instrument, method, batch, or sample causes.
- Rank candidate causes by discriminating evidence: supporting evidence, counterevidence, missing evidence, confounding risks, and the lowest-cost falsifiable check with expected outcomes under each competing explanation.

## 3. Computational & Solver Audits
- **Paired vs unpaired CV (`paired-cv`):** Predeclare split/seed, hyperparameters, and software versions; keep scaling/fitting strictly inside each training fold.
- Report per-fold scores and **explicitly separate** `paired_metrics` (fold-level `delta_b_minus_a`, wins/ties) from `unpaired_metrics` (per-estimator mean/SD); distinguish split variability from population uncertainty.
- **NumPy `linalg.lstsq` (`least_squares_call.py`):** Call `fit_lstsq(A, y)` omitting `rcond` for library-default primary arms.
- Label explicit `rcond=None`, numeric cutoffs, or solver/precision changes separately; reuse identical in-memory arrays and record version, signature, kwargs, array SHA-256, warnings, rank, singular values, and recomputed SSE (empty solver residuals do not imply zero error).

## 4. Budgeted Follow-Up & Confirmation Gates
- Inventory confirmed devices, logs, holds, and reusable streams before budgeting; confirm timestamp alignment and reuse permission before crediting pre-existing references.
- Count every new acquisition conservatively (paired references, repeats, restoration verification, failed/discarded attempts) against resource caps.
- Sequence immediate log/data reinspection before new runs; design the smallest safe experiment crossing suspected factors while holding controls fixed.
- Specify setup/settling time, parameters, thresholds, abort conditions, safe handback, and predeclared outcomes (note limits, e.g., a 2-block swap cannot rule out time order or interactions).
- Place safety, ethics, unconfirmed calibrations, and unapproved changes in confirmation items.

## 5. Deterministic CLI & Delivery Gate (Python 3.9+ Stdlib)
Run `scripts/experiment_audit.py` concisely (budget-safe; never let a helper error block `result.json`):

```bash
python3 scripts/experiment_audit.py xlsx-manifest <workbook.xlsx> -o /app/work/xlsx-manifest.json
python3 scripts/experiment_audit.py reconcile-endpoints <readings.csv> --manifest <manifest.csv> -o /app/work/endpoints-audit.json
python3 scripts/experiment_audit.py paired-cv <fold_predictions.csv> --metric <accuracy|macro_f1|rmse|mae> -o /app/work/cv-audit.json
python3 scripts/experiment_audit.py verify-result /app/output/result.json -o /app/output/result-audit.json
```

- **Honest status enforcement:** Whenever negative controls fail, endpoints conflict, CV leakage/pairing issues occur, or raw sheets/replicates are missing, set `status` to `partial`, `partial_with_conflicts`, or `insufficient_evidence` (never `complete`).
- **Typed uncertainties:** Log every gap in `uncertainties` as `{id, category, severity, affected_ids, description}`.
- **Final self-check:** Recompute at least one key number and one anomaly location directly from raw data, complete `references/scorecard.md`, and pass `verify-result` (exit `0`). See `example/` and `README.md` for minimal schemas.
