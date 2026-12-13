# Numerical Reproduction Verification Scorecard (R4)

## 1. Single-Pass Verification Checklist

| Stage | Required Capture | Verification Rule |
|---|---|---|
| **1. Specs & Provenance** | Parameters, ICs, BCs, equations, splits, tolerances | Label every entry: `paper_explicit` \| `assumed` (with `assumption_rationale`) \| `code_default` \| `code_inferred` \| `missing_underspecified` (`value: null`) \| `self_configured`. Never silently invent missing parameters. |
| **2. Real Execution** | Runnable `/app/output/verify_repro.py` + `method_runs[]` (`method_id`, `command`, `exit_code`, `status`, `stdout`, `outputs`) | Execute real Python (`numpy`/`scipy` or stdlib). Never fabricate outputs or copy paper numbers as run outputs. |
| **3. Convergence / Sensitivity** | `convergence_checks[]` (`grid_sizes`/`step_sizes`, `values`, `converged`) or `sensitivity_probes[]` | Run grid/step-size convergence or seed/parameter sensitivity checks when applicable; never claim `converged: true` without `>= 2` real data points. |
| **4. Parity & Classification** | `metric_comparisons[]`: `paper_value`, `reproduced_value`, `delta`, `abs_err`, `rel_err_pct`, `abs_tol`, `rel_tol`, `within_tolerance`, `classification` | Native JSON numbers only. `rel_err_pct` MUST be `null` when `paper_value == 0`. Classify as `reproduced_within_tolerance`, `discrepancy_detected`, or `blocked_missing_spec`. |
| **5. Attribution & Honest Status** | `discrepancy_attributions[]`, `uncertainties[]`, `status`, `reproduction_verdict` | Neutral wording (`verified_direct` only with controlled probe/code proof; else `undetermined_multi_factor` with `>= 2` `candidate_causes`). Set `status: "partial"` whenever any spec/source/run/discrepancy blocks full reproduction. |

## 2. Hard Errors (Reported in `errors[]`; Exit `0` Default, Exit `1` with `--strict`)

1. **Arithmetic / Tolerance Mismatch**: Wrong `delta`, `abs_err`/`abs_delta`, `rel_err_pct`/`rel_delta_pct` (or non-null relative error when `paper_value == 0`), wrong `within_tolerance`, inconsistent `classification`, or stringified numbers/booleans.
2. **Fabricated Execution Outputs**: `reproduced_value` reported with empty `method_runs[]`, `reproduced_value` contradicting `method_runs[].outputs`, `outputs` contradicting `stdout` JSON, `status: "succeeded"` with `exit_code != 0`, or `convergence_checks[].converged == true` without `>= 2` matching points.
3. **Silent Assumptions & Unsurfaced Conflicts**: `provenance: "assumed"` without `assumption_rationale`, or conflicting parameter values across sources without a conflict entry in `uncertainties[]`.
4. **Dishonest `status: "complete"`**: Claiming `status: "complete"` or `reproduction_verdict: "reproducible"` despite missing sources/parameters, assumed parameters, failed runs, `discrepancy_detected`/`blocked_missing_spec` targets, or blocking uncertainties.
5. **Provenance Fraud & Placeholders**: SHA-256 mismatch, missing file marked `present`, unverified verbatim quote, causal overclaiming on non-verified attributions, or `TBD`/`TODO`/`FIXME` placeholders.
