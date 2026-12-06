# Scientific Chart & Figure Parsing Scorecard & Field Specification (r2)

This reference defines the exact schema, precision rules, cross-source reconciliation checks, and exception-handling policies enforced by `SKILL.md` and `scripts/figure_audit.py`.

## 1. Precision Taxonomy & Native Numeric Types

All numeric readings in `values` or `x`/`y`/`z`/`value` MUST use native JSON `int`/`float` (never stringified numbers like `"1.42"`). Verbatim printed strings are preserved in `raw_value`.

| Canonical `precision_type` | Alias Accepted | Value Rule | Uncertainty / Raw Value Rule | Source Requirement |
|---|---|---|---|---|
| `exact_reported` | `exact_reported_value` | Native `int`/`float` matching printed table/caption/label/SVG `<text>` | Mandatory verbatim `raw_value` (string or per-axis dict) | `source_location` (table ID / paragraph ID / SVG node) |
| `visual_estimate` | — | Native `int`/`float` within `axis_limits ± uncertainty_bound`; NO fake 4+ decimal precision | Mandatory positive `uncertainty_bound` + `axis_scale` | `figure_id`, `panel`, `axis_units`, `axis_scale` |
| `unreadable` | `unreadable_or_missing` | MUST be `null` (never `0` or guessed) | N/A | Mandatory non-empty `reason` |
| `not_applicable` | — | Non-quantitative photograph/schematic; MUST NOT fabricate curve numbers | `quantitative_status: "not_applicable"` or `axis_scale: "not_applicable"` | Mandatory `figure_type` or `reason` |

## 2. Cross-Source Reconciliation (`reconcile-figure-table`)

- Every quantitative figure reading paired with a caption or literal source table entry is audited in `result.reconciliations[]`:
  - Required fields: `figure_id`, `figure_value` (native number), `figure_unit`, `figure_precision` (`exact_reported` | `visual_estimate`), `reference_source` (`caption` | `table` | `source_table` | `text`), `reference_id`, `reference_value` (native number), `reference_unit`, and `status` (`consistent` | `conflict` | `unit_converted`).
  - If `|figure_value - reference_value|` exceeds tolerance (or `figure_uncertainty_bound` for `visual_estimate`), `status` MUST be `"conflict"` with a non-empty `conflict_note` and a matching `category: "cross_source_conflict"` entry in `uncertainties`. Silently picking one value fails the audit.
  - Unit mismatches (`mV` vs `V`, `nm` vs `µm`) require either `status: "unit_converted"` (with `converted_reference_value` + `conversion_note`) or `status: "conflict"`.
- Non-quantitative figures (`photograph`, `schematic`, `cross-section`, `diagram`, `micrograph_qualitative`) MUST be explicitly classified as `not_applicable` and MUST NOT contain fabricated curve points (only `scale_bar` measurements or `not_applicable` entries are permitted).

## 3. `result.json` Output Contract

| Field | Type | Requirement |
|---|---|---|
| `case_id` | string | Exact match to `/input/case.json` |
| `status` | enum | `answered` \| `partial` \| `insufficient_evidence` \| `input_error` |
| `result` | object | Structured `figures`, `literal_tables`, `reconciliations`, and trends |
| `claims` | array | Unique `claim_id`, `kind`, distinct `statement` and `evidence`, `source_id` matching `sources[].id`, and `location` |
| `sources` | array | Unique `id`, portable relative `path` (no absolute paths, backslashes, or `..`), and valid 64-char lowercase hex `sha256` |
| `uncertainties` | array | Unreported quantities, cross-source conflicts, unreadable regions, and `unprovided_figure_out_of_scope` gaps |
| `change_records` | array | Concise log of scope corrections and self-audit fixes |

## 4. Status Enforcement Rules

- **`answered`**: Allowed ONLY when all in-scope required images and literal tables have been inspected, `sources` and `claims` are non-empty, and zero in-scope blocking issues (`unreadable_panel`, `missing_legend`, `missing_units`, `missing_source_data`, `corrupt_asset`) remain.
- **`partial`**: Required when some in-scope panels/tables are parsed but at least one in-scope panel/axis/legend/table is unreadable or incomplete.
- **`insufficient_evidence`**: Required when in-scope materials cannot answer the core question.
- **`input_error`**: Required when `/input/case.json` or required input files are missing or corrupt.
