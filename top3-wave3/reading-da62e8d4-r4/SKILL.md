---
name: paper-reproduction-method-verification
description: Fast single-pass paper reproduction and numerical method verification skill. Separates verbatim paper parameters/ICs/BCs from assumed or missing specs, runs real executable Python numerical code with convergence/seed sensitivity checks, computes exact abs_err/rel_err_pct against tolerances, classifies targets, and runs one non-blocking audit via /skills/weekly-skill/scripts/reading_task_audit.py.
---

# Paper Reproduction & Numerical Method Verification

Verify paper numerical methods and reported metrics strictly from `/input/` files in a **fast single pass**. Never infer content from labels, fabricate execution outputs/convergence curves, or present synthetic proxy trials as original author code or physical experiments.

## 1. Read Inputs & Separate Verbatim Specs from Assumptions

1. Read `/input/case.json`, `task.md`, `output_contract`, and all actual source files (paper/PDF, appendices, code, configs, logs). Honor all native `output_contract` keys, path conventions, and `case_id` verbatim.
2. Extract parameters, initial conditions (ICs), boundary conditions (BCs), equations, splits, and pre-declared tolerances into `parameters[]` with exact `location`, `lines`, and verbatim `quote`:
   - Label verbatim paper values as `provenance: "paper_explicit"`.
   - Explicitly separate code defaults (`code_default` / `code_inferred`), missing specs (`missing_underspecified`, `value: null`), and any inferred/assumed values (`provenance: "assumed"` with explicit `assumption_rationale`). **Never silently invent missing parameters.**
   - Record missing/unreadable files or repositories in `sources[]` (`missing`|`unreadable`|`external_unavailable`) and `uncertainties[]`; flag paper-vs-code conflicts and organizer synthetic proxy scope (`synthetic_proxy_scope`).

## 2. Run Real Numerical Code & Convergence / Sensitivity Checks

1. Write a clean, runnable Python verification script (`/app/output/verify_repro.py`, using `numpy`/`scipy` or stdlib) that executes the bundled/paper numerical methods under `/app/work`, captures real `environment_snapshot` (`python_version`, key libs, seeds, `timestamp_utc`), and logs `method_runs[]` (`method_id`, `command`, `exit_code`, `status`, `stdout`, `outputs`).
2. When applicable (PDE/ODE solvers, iterative methods, stochastic runs, or out-of-tolerance gaps), run a real grid/step-size convergence check (`convergence_checks[]`) or seed/parameter sensitivity probe (`sensitivity_probes[]`) inside the script and record actual observed values. Never copy paper numbers as run outputs or fabricate convergence curves.

## 3. Exact Error Math, Target Classification & Neutral Attribution

1. For each reported paper target in `metric_comparisons[]`, use native JSON numbers (never numeric strings; `0` stays `0`, unrun stays `null`) and compute:
   - `delta = reproduced_value - paper_value`, `abs_err = |delta|` (`abs_delta`), `rel_err_pct = (abs_err / |paper_value|) * 100` (`null` if `paper_value == 0`), and `within_tolerance = abs_err <= max(abs_tol, rel_tol * |paper_value|)`.
2. Classify every target explicitly:
   - `reproduced_within_tolerance`: executed and `within_tolerance: true`.
   - `discrepancy_detected`: executed and `within_tolerance: false` — add an evidence-bounded `discrepancy_attributions[]` entry (`verified_direct` ONLY with controlled probe/line-level proof; otherwise `undetermined_multi_factor` with `>= 2` concrete `candidate_causes` and neutral wording).
   - `blocked_missing_spec`: cannot execute faithfully due to missing equations, parameters, ICs/BCs, code, or data (`reproduced_value: null`).

## 4. Early Deliverable & Single Non-Blocking Audit

1. **Early Checkpoint**: Write an honest `/app/output/result.json` + runnable `/app/output/verify_repro.py` within 50% of the 64-request budget (`<= 32` requests / `<= 450s`), then refine if budget remains.
2. **Honest Status**: Set `status: "partial"` (or `insufficient_evidence`/`failed`, never `complete`) and `reproduction_verdict != "reproducible"` whenever any source/equation/parameter/data is missing, any parameter is `assumed`, any target is `discrepancy_detected` or `blocked_missing_spec`, any run fails, or only synthetic proxy trials exist. Never leave `TBD`/`TODO` placeholders or invent benchmark scores.
3. Run **at most 1** non-blocking audit at the end (exits `0` by default; `--strict` exits `1` on errors):
   ```bash
   python3 /skills/weekly-skill/scripts/reading_task_audit.py audit --result /app/output/result.json --sources-dir /input
   ```
4. Schema, checklist, and synthetic example: [README.md](README.md), [references/scorecard.md](references/scorecard.md), [example/README.md](example/README.md).
