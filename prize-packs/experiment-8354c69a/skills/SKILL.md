---
name: experimental-anomaly-audit
description: Interpret experimental outcomes from raw traces, multi-sheet workbooks, method scripts, and CV runs by isolating anomalies per record, testing leakage sensitivity, ranking evidence-backed causes, and planning budgeted follow-ups.
---

# Experimental Result Interpretation & Anomaly Audit

Read `/input/case.json`, `task.md`, and every source file before computing; treat filenames and previews as orientation only. Preserve the exact `case_id` and the native `output_contract`. Write scratch work to `/app/work` and final deliverables (`result.json` plus audits) to `/app/output`. Never fabricate wet measurements, causes, or replicates; never zero-fill missing cells or pool technical replicates as independent samples; retain unresolved unit, method, or threshold ambiguities explicitly.

## 1. Provenance, Multi-Format Inspection & Per-Record Isolation
- Trace every conclusion through six elements: hypotheses/variables, control setup, equipment/material batches, time/cost constraints, parameter ranges, and risks/anomalies.
- Record each source with path, sheet/cell/line locators, SHA-256 or version when computed, instrument/method, original unit, experimental unit, repeated-measure structure, batch, control, run order, and exclusions.
- For multi-sheet `.xlsx` workbooks, run `xlsx-manifest` first so every tab and hidden sheet is inventoried; reconcile raw instrument traces, method scripts, and accompanying papers against summary tables before joining.
- Reconcile raw readings against sample sheets/manifests via `reconcile-endpoints`; inspect non-numeric flags, saturation/out-of-range readings, missing coverage, unequal sampling, and duplicated IDs.
- **Per-record isolation:** never abort or discard clean rows because other rows have ID, time, unit, duplicate, or non-numeric conflicts—isolate bad rows in `conflicts` (source line, reasons, raw fields), emit every clean row in `verified_endpoints`, and keep blank or missing replicate cells isolated/null (never zero-fill).

## 2. Trends, Controls, Anomalies & Ranked Evidence Chains
- Quantify trends on matched intervals with direction, endpoints, inflection/plateau, magnitude, unit changes, support (`n`), fitting method, and estimation uncertainty.
- Apply an explicit domain acceptance threshold first. Only when none exists, distinguish descriptive departure from failure and validate assumptions before running `python3 /skills/weekly-skill/control_audit.py <normalized.csv> /app/work/control-audit.json --threshold <T>` (robust MAD screen on independent matched controls; never a substitute for a domain limit).
- Report conclusion sensitivity with vs without each flagged row, including mean, SD, and median shifts, and name the missing domain threshold when pass/fail cannot be assigned.
- For every anomaly flag report sample/batch/channel/time, source row(s), raw value, comparison cohort and `n`, baseline, signed departure, threshold, and what evidence would overturn it.
- Separate verified data/processing anomalies from candidate instrument, method, batch, or sample causes; rank candidates with `supporting_evidence`, `counterevidence`, `missing_evidence`, confounding risks, and the lowest-cost falsifiable check. Keep `rank` and `severity` consistent, or state an explicit ranking basis (for example, reproducibility impact outranks a local numeric deviation).

## 3. Computational CV & Numerical Solver Audits
- **Paired CV (`paired-cv`):** predeclare split/seed, estimator hyperparameters, and software versions; keep preprocessing/scaling/fitting strictly inside each training fold with zero cross-fold sample overlap.
- Report each fold score, keep paired fold-level deltas (`delta_b_minus_a`, wins/ties) separate from per-estimator unpaired mean/SD, and distinguish split variability from population uncertainty.
- When leakage is detected, quantify it twice: drop the duplicated sample row from the affected fold, then restrict to uncontaminated folds only; report whether the estimator advantage survives and at what magnitude.
- **NumPy `linalg.lstsq` (`/skills/weekly-skill/least_squares_call.py`):** add `/skills/weekly-skill` to `sys.path`, import `fit_lstsq`, and call `fit_lstsq(A, y)` omitting `rcond` for the library-default arm; label explicit `rcond=None`, numeric cutoffs, or precision changes separately on identical in-memory arrays.
- Record version, callable, signature, kwargs, array SHA-256, warnings, rank, singular values, and recomputed SSE in the task's units; empty solver residuals do not imply zero error.

## 4. Budgeted Follow-Up & Confirmation Gates
- Sequence immediate file/log reinspection (naming exact files, columns, logs, and pass/fail checks a second person can execute) before proposing new runs.
- Inventory confirmed devices, logs, holds, and reusable streams before budgeting; device presence or calibration does not establish an existing stream, timestamp alignment, or reuse permission.
- Count every new acquisition conservatively against resource caps (paired references, repeats, restoration verification, failed attempts); keep stronger designs exceeding the cap outside the base plan with incremental cost.
- Order the smallest safe experiment that crosses suspected factors while holding controls fixed; specify setup/settling time, parameters, thresholds, abort conditions, safe handback, predeclared outcomes, and design limits (a two-block swap cannot rule out time order, handling, or interactions).
- Place safety, ethics, unconfirmed calibrations, and unapproved changes in confirmation items, not executable facts.

## 5. Deterministic CLI & Delivery Gate (Python 3.9+ Stdlib)
Run the audit tools concisely (budget-safe; never let a helper error block `result.json`):

```bash
python3 /skills/weekly-skill/scripts/experiment_audit.py xlsx-manifest /input/<workbook.xlsx> -o /app/work/xlsx-manifest.json
python3 /skills/weekly-skill/scripts/experiment_audit.py reconcile-endpoints /app/work/<readings.csv> --manifest /app/work/<manifest.csv> -o /app/work/endpoints-audit.json
python3 /skills/weekly-skill/scripts/experiment_audit.py paired-cv /app/work/<fold_predictions.csv> --metric accuracy -o /app/work/cv-audit.json
python3 /skills/weekly-skill/scripts/experiment_audit.py verify-result /app/output/result.json -o /app/output/result-audit.json
```

- **Honest status:** set `status` to `partial`, `partial_with_conflicts`, `insufficient_evidence`, or `blocked` (never `complete`) whenever negative controls fail or are missing, endpoints conflict, CV leakage/pairing issues occur, or raw sheets/replicates are missing; document each limit in `uncertainties`.
- **Clean deliverable:** keep helper commands, flags, and `work/` artifacts out of `result.json`; report domain evidence and locations instead, and pass `verify-result` (exit `0`; `--strict` is only for local tests).
- **Final check:** review `/skills/weekly-skill/references/scorecard.md` and recompute at least one key number and one anomaly location directly from raw data before delivery.
