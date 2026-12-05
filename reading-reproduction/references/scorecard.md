# Reproduction Verification Schema & Self-Audit Scorecard

## 1. Required `result.json` Structure

Every completed run writes `/app/output/result.json` preserving all original `output_contract` fields plus the following core structure:

| Field | Type | Requirement |
|---|---|---|
| `case_id` | `string` | Verbatim from `/input/case.json`; non-empty, no placeholders (`TBD`/`TODO`). |
| `status` | `enum` | `complete` \| `partial` \| `insufficient_evidence` \| `failed`. MUST be `partial`, `insufficient_evidence`, or `failed` if any source is missing/unreadable, any medium/high conflict or scope uncertainty exists, any method run failed, or any metric is out of tolerance. |
| `reproduction_verdict` | `enum` | `reproducible` \| `partially_reproducible` \| `not_reproducible` \| `insufficient_evidence`. Cannot be `reproducible` when missing sources, synthetic proxy scope, failed runs, or out-of-tolerance metrics exist. |
| `sources` | `array` | Each item: `{id, path, status, sha256?}`. `path` MUST be portable POSIX relative (no leading `/`, no `..`, no `\`). `status` in `present \| missing \| unreadable \| external_unavailable`. `present` entries MUST include 64-hex `sha256`. |
| `environment_snapshot` | `object` | Actual runtime capture: `{python_version, platform, system?, machine?, packages?, seeds?}`. |
| `parameters` | `array` | Each item: `{id, name, scope?, value, raw_value, provenance, source_id, location, lines?, quote, paper_value?, code_default_value?}`. `provenance` in `paper_explicit \| code_inferred \| self_configured`. |
| `method_runs` | `array` | Actual executions of bundled candidate methods: `{method_id, command, exit_code, status, seed?, outputs?}` where `status` in `succeeded \| failed \| skipped`. |
| `metric_comparisons` | `array` | Each item: `{id, method_id, metric, scope?, source_id, location, lines?, quote, paper_value, paper_raw_value, reproduced_value, abs_tol?, rel_tol?, within_tolerance}`. Tolerance check: `|reproduced_value - paper_value| <= max(abs_tol, rel_tol * |paper_value|)`. |
| `discrepancy_attributions` | `array` | Verifiable cause entries for each out-of-tolerance metric or conflict: `{id, affected_ids, cause_category, evidence, explanation}`. |
| `claims` | `array` | Evidence-backed findings: `{id, statement, source_id, location, lines?, quote, measure?, scope?, value?, raw_value?, qualifier?, cohort?, dataset_split?}`. |
| `uncertainties` | `array` | Strictly typed objects: `{id, category, severity, affected_ids, description}`. |
| `change_records` | `array` | Chronological log of incremental saves and refinements. |

## 2. Taxonomies

- **Uncertainty `category`**:
  `missing_source`, `unreadable_source`, `cross_source_conflict`, `parameter_conflict`, `metric_discrepancy`, `environment_mismatch`, `synthetic_proxy_scope`, `paper_underspecification`, `execution_error`, `other`.
- **Uncertainty `severity`**: `high` | `medium` | `low`.
- **Discrepancy `cause_category`**:
  `environment`, `data_or_split`, `implementation`, `parameter_conflict`, `paper_underspecification`, `synthetic_proxy_scope`.

## 3. Hard Audit Gates (Enforced by `scripts/reading_task_audit.py`)

1. **Portable Provenance**: No host absolute paths or `..`; every `source_id` resolves to `sources[].id`; SHA-256 verified for every `present` source.
2. **Exact Locators & Verbatim Evidence**: Every claim, parameter, and metric comparison has `location` and/or `lines` within file bounds and a verbatim `quote` found inside the cited line range.
3. **Native JSON Numbers + Verbatim `raw_value`**: Numeric fields MUST be JSON `int`/`float` (never numeric strings like `"0.245"` or booleans) paired with a verbatim string `raw_value` grounded in the cited quote/source.
4. **Zero Cross-Source Context Bleed**: Quotes and qualifiers (`qualifier`, `cohort`, `dataset_split`, `denominator`, `context_terms`) MUST belong to the cited `source_id`, never silently transplanted from another source file.
5. **Explicit Conflict Surfacing**: Conflicting values across distinct sources (or `paper_value` vs `code_default_value`, or `within_tolerance: false`) MUST be surfaced in `uncertainties[]` referencing affected IDs.
6. **Honest Status & Scope**: Missing original data/repos, synthetic proxy trials, failed runs, or unresolved discrepancies MUST downgrade `status` to `partial`/`insufficient_evidence`/`failed` and prevent a false `reproducible` verdict.
