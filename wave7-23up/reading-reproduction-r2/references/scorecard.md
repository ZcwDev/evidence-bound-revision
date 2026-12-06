# Reproduction Verification Schema & Self-Audit Scorecard (R2)

## 1. Canonical `result.json` Structure

Every completed run writes `/app/output/result.json` preserving all original `output_contract` fields plus the following single-canonical structure (never emit a duplicate `comparisons[]` alias alongside `metric_comparisons[]`):

| Field | Type | Requirement |
|---|---|---|
| `case_id` | `string` | Verbatim from `/input/case.json`; non-empty, no placeholders (`TBD`/`TODO`/`FIXME`). |
| `status` | `enum` | `complete` \| `partial` \| `insufficient_evidence` \| `failed`. MUST NOT be `complete` if any source is non-present, any blocking uncertainty (high/medium) exists, any run failed, or any metric is out of tolerance. |
| `reproduction_verdict` | `enum` | `reproducible` \| `partially_reproducible` \| `not_reproducible` \| `insufficient_evidence`. MUST NOT be `reproducible` under any blocking gap/conflict/synthetic proxy scope. |
| `environment_snapshot` | `object` | Required runtime provenance: `{timestamp_utc, python_version, platform, python_implementation?, system?, machine?, packages?, seeds?}`. `timestamp_utc` MUST be valid ISO-8601 UTC (`YYYY-MM-DDTHH:MM:SSZ` or `+00:00`). |
| `sources` | `array` | Each item: `{id, path, status, sha256?}`. All `path` values MUST share one unified portable relative POSIX directory prefix (e.g., `sources/...`; no bare filenames, no mismatched prefixes, no `/`, `\`, or `..`). `present` entries MUST include verified 64-hex lowercase `sha256`. Non-present IDs MUST be referenced in `uncertainties[].affected_ids`. |
| `parameters` | `array` | Each item: `{id, name, scope?, value, raw_value, provenance, source_id, location, lines?, quote, paper_value?, code_default_value?}`. `provenance` in `paper_explicit \| code_inferred \| self_configured`. |
| `method_runs` | `array` | Actual executions of bundled candidate methods: `{method_id, command, exit_code, status, seed?, outputs?}` where `status` in `succeeded \| failed \| skipped`. |
| `metric_comparisons` | `array` | Single canonical comparison array. Each item: `{id, method_id, metric, scope?, source_id, location, lines?, quote, paper_value, paper_raw_value, reproduced_value, delta, abs_delta?, rel_delta_pct, abs_tol?, rel_tol?, within_tolerance}`. Recomputed: `delta = reproduced_value - paper_value`, `rel_delta_pct = (delta / |paper_value|) * 100` (`null` if `paper_value == 0`), `within_tolerance = |delta| <= max(abs_tol, rel_tol * |paper_value|)`. |
| `discrepancy_attributions` | `array` | Required for every out-of-tolerance metric: `{id, affected_ids, cause_category, confidence, candidate_causes?, evidence, explanation}`. |
| `claims` | `array` | Evidence-backed findings: `{id, statement, source_id, location, lines?, quote, measure?, scope?, value?, raw_value?, qualifier?, cohort?, dataset_split?}`. |
| `uncertainties` | `array` | Strictly typed objects: `{id, category, severity, affected_ids, description}`. |
| `change_records` | `array` | Chronological log of incremental saves and refinements. |

## 2. Taxonomies

- **Uncertainty `category`**:
  `missing_source`, `unreadable_source`, `missing_code`, `missing_data`, `missing_hyperparameter`, `missing_seed`, `cross_source_conflict`, `parameter_conflict`, `metric_discrepancy`, `environment_mismatch`, `synthetic_proxy_scope`, `paper_underspecification`, `execution_error`, `other`.
- **Uncertainty `severity`**: `high` | `medium` | `low`.
- **Discrepancy `cause_category`**:
  `environment`, `data_or_split`, `implementation`, `parameter_conflict`, `paper_underspecification`, `synthetic_proxy_scope`, `undetermined_multi_factor`.
- **Attribution `confidence`**: `verified_direct` | `plausible_unverified` | `undetermined`.

## 3. Hard 3-Gate Audit Rules (`scripts/reading_task_audit.py`)

1. **Single-Canonical Schema**: Rejects simultaneous `metric_comparisons` + `comparisons` alias arrays and bare `comparisons`.
2. **Unified Portable Provenance & SHA-256**: Rejects bare filenames, mismatched top-level prefixes, absolute/Windows/`..` paths, missing/invalid 64-hex `sha256`, and file hash mismatches.
3. **Timestamped Environment Provenance**: Requires `environment_snapshot` with valid ISO-8601 UTC `timestamp_utc`, `python_version`, and `platform`.
4. **Exact Locators, Verbatim Quotes & Zero Context Bleed**: Every claim, parameter, and comparison must cite an existing `source_id`, valid `location`/`lines`, and verbatim `quote` within that window; qualifiers cannot bleed across sources.
5. **Native Numeric Fields & Exact Delta/Tolerance Recomputation**: Rejects stringified numbers/booleans, requires verbatim `raw_value`/`paper_raw_value`, and recomputes `delta`, `abs_delta`, `rel_delta_pct`, and `within_tolerance`.
6. **Neutral, Evidence-Bounded Discrepancy Attribution**: Every out-of-tolerance metric must be covered in `discrepancy_attributions[]`. When `cause_category == "undetermined_multi_factor"`, requires `>= 2` `candidate_causes` and forbids `confidence == "verified_direct"`. Rejects overclaiming causal wording (`"proves that"`, `"definitely caused by"`, `"solely caused by"`) on non-verified or multi-factor attributions.
7. **Blocking-Uncertainty Honesty**: Non-present sources must be logged in `uncertainties[]`; any blocking uncertainty (missing code/data/hyperparams/seeds, conflicts, synthetic proxy scope, failed runs, out-of-tolerance metrics) forbids `status: "complete"` and `reproduction_verdict: "reproducible"`.
