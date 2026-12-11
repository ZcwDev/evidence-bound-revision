# Reproduction Verification Protocol & Audit Scorecard (R3)

## 1. Native-Contract-First Policy

Always preserve all original `output_contract` fields, path conventions (including `/input/...`), and required shapes from `/input/case.json` verbatim. The R3 audit CLI (`scripts/reading_task_audit.py`) is **contract-friendly and non-blocking by default**:
- Accepts both `/input/...` absolute paths and relative POSIX paths.
- Accepts both plain-string and structured-object entries in `sources[]` and `uncertainties[]`.
- Accepts canonical `metric_comparisons[]` (preferred) as well as native `comparisons[]` (advisory warning only unless both exist simultaneously).
- Pass `--strict` only when enforcing the full structured provenance schema (e.g., CI or internal verification).

## 2. Structured Reproduction Checklist

| Stage | Required Capture | Provenance / Verification Rule |
|---|---|---|
| **1. Environment** | `timestamp_utc`, `python_version`, `platform`, `system`, `machine`, `cpu_count`, installed scientific `packages`, `seeds` | Captured automatically by `inventory` and `run-method`. Flag mismatches as `environment_mismatch`. |
| **2. Sources** | Present files with SHA-256 digests; missing/unreadable/external repos & datasets explicitly recorded | Never fabricate missing files. Flag organizer synthetic trials as `synthetic_proxy_scope`. |
| **3. Parameters** | Hyperparameters, preprocessing, data splits, evaluation metrics, tolerances | Label every parameter with provenance: `paper_explicit \| code_default \| code_inferred \| missing_underspecified \| self_configured`. Retain conflicting values with exact locators. |
| **4. Execution** | `method_runs[]`: `{method_id, command, cwd?, timestamp_utc?, duration_sec?, exit_code, status, seed?, stdout_sha256?, stdout?, stderr?, outputs?}` | Prefer `run-method` to record real execution telemetry. Never copy paper metrics into run outputs. |
| **5. Parity Math** | `metric_comparisons[]`: `paper_value`, `reproduced_value`, `delta = reproduced - paper`, `abs_delta`, `rel_delta_pct = (delta / |paper_value|) * 100` (`null` if `paper_value == 0`), `abs_tol`, `rel_tol`, `within_tolerance` | Native JSON numbers only (no stringified numbers). `reproduced_value` MUST match logged `method_runs[].outputs`. |
| **6. Sensitivity Probes** | `sensitivity_probes[]`: `{id, probe_type, target_metric_id?, affected_ids?, intervention, observed_value?, observed_delta?, outcome}` | Run when a metric deviates out of tolerance (`seed_variance`, `parameter_override`, `normalization_check`, `split_check`, `implementation_check`, `ablation`). |
| **7. Attribution** | `discrepancy_attributions[]`: `{id, affected_ids, cause_category, confidence, diagnostic_probe_id?, candidate_causes?, evidence, explanation}` | `verified_direct` ONLY with controlled probe or exact line-level code proof; otherwise `undetermined_multi_factor` with `>= 2` concrete `candidate_causes`. |

## 3. Taxonomies

- **Parameter `provenance`**: `paper_explicit` | `code_default` | `code_inferred` | `missing_underspecified` | `self_configured`
- **Probe `probe_type`**: `seed_variance` | `parameter_override` | `normalization_check` | `split_check` | `implementation_check` | `ablation` | `other`
- **Discrepancy `cause_category`**: `environment` | `data_or_split` | `implementation` | `parameter_conflict` | `paper_underspecification` | `synthetic_proxy_scope` | `undetermined_multi_factor`
- **Attribution `confidence`**: `verified_direct` | `plausible_unverified` | `undetermined`
- **Uncertainty `category`**: `missing_source`, `unreadable_source`, `missing_code`, `missing_data`, `missing_hyperparameter`, `missing_seed`, `cross_source_conflict`, `parameter_conflict`, `metric_discrepancy`, `environment_mismatch`, `synthetic_proxy_scope`, `paper_underspecification`, `execution_error`, `other`

## 4. Hard-Error vs Advisory-Warning Matrix

### Always Hard Errors (Reported in `errors[]`; Exit Code `0` by Default, Exit Code `1` under `--strict`)
1. **Arithmetic Parity Mismatches**: Wrong `delta`, `abs_delta`, `rel_delta_pct` (including non-null when `paper_value == 0`), or `within_tolerance`, or stringified numbers/booleans in numeric comparison fields.
2. **Fabricated or Inconsistent Run Logs**: `method_runs[]` claiming `status: "succeeded"` with `exit_code != 0`, missing `command`, or `metric_comparisons[].reproduced_value` contradicting logged `method_runs[].outputs`.
3. **Causal Overclaiming & Invalid Attribution**: Overclaiming wording (`"proves that"`, `"definitely caused by"`, `"solely caused by"`) on non-verified/multi-factor attributions; `undetermined_multi_factor` combined with `verified_direct` or fewer than 2 distinct `candidate_causes`; uncovered out-of-tolerance metrics.
4. **Dishonest Status / Verdict**: `status: "complete"` or `reproduction_verdict: "reproducible"` when any source is non-present, any run failed, any metric is out of tolerance, or any blocking uncertainty (structured OR plain-string) exists.
5. **Provenance Fraud**: Declared `sha256` mismatch against file on disk, missing file marked `present`, quote not found in cited source/line window, cross-source context bleed, unsurfaced cross-source/parameter conflicts, or `TBD`/`TODO`/`FIXME` placeholders.

### Non-Blocking Advisories (Warnings by Default; Errors Only with `--strict`)
- `/input/...` absolute paths, bare filenames, or multiple directory prefixes in `sources[]`.
- Plain-string `sources[]` or `uncertainties[]` entries matching a case's native `output_contract`.
- Optional omitted fields (`environment_snapshot`, `timestamp_utc`, `sha256`, `raw_value`, `source_id`, `quote`, `abs_tol`/`rel_tol`).

A supplied scalar that disagrees with its paired raw value or lacks whole-token grounding in the cited evidence produces an error in either mode. Native percentage/fraction conversion follows the explicit unit fields described in [README.md](../README.md).
- Native `comparisons[]` key used instead of `metric_comparisons[]` (when not duplicated).
