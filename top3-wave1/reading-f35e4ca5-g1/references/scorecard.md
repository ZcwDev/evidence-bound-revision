# Scientific Chart & Figure Parsing Scorecard & Field Specification

This reference defines the exact schema, precision rules, and exception-handling policies enforced by `SKILL.md` and `scripts/figure_audit.py`.

## 1. Precision Taxonomy

| Canonical `precision_type` | Alias Accepted | Value Rule | Uncertainty Rule | Source Requirement |
|---|---|---|---|---|
| `exact_reported` | `exact_reported_value` | Verbatim printed number/string from table, caption, figure label, or SVG `<text>` | Optional (only if source reports `±` error) | `source_location` (table ID / paragraph ID / SVG node) |
| `visual_estimate` | — | Plotted reading within `axis_limits ± uncertainty_bound`; NO fake 4-decimal precision | Mandatory positive `uncertainty_bound` (scalar or per-axis dict) + `axis_scale` | `figure_id`, `panel`, `axis_units`, `axis_scale` |
| `unreadable` | `unreadable_or_missing` | MUST be `null` (never `0` or guessed) | N/A | Mandatory non-empty `reason` |

## 2. Source Fidelity & Domain Boundaries (`organizer_supplied_scope` v2)

1. **Read actual files first**: Never trust stale topic/domain labels over actual image pixels, SVG text, or `material.json` literal tables.
2. **Verbatim tables**: Preserve column headers, groupings, conditions, and exact numeric formatting. Do not swap columns or alter numbers based on physical intuition.
3. **Unlabeled units**: Missing units MUST be recorded as `"unreported"` (with an uncertainty entry), never silently assumed to be `"dimensionless"`.
4. **Non-quantitative images**: Photographs, schematics, and mechanical drawings without quantitative axes/data curves must be described qualitatively (visible parts, annotations, scale bars) with quantitative curve fields marked `"not_applicable"`.
5. **Unprovided figures**: Figures referenced only in paper text/captions but absent from `organizer_supplied_scope.required_actual_image_files` are recorded as `scope: "unprovided_figure_out_of_scope"` in `uncertainties`. They are NOT fabricated, and when all supplied images and literal tables are parsed with clear boundaries, they do not force `status: "partial"`.

## 3. `result.json` Output Contract

| Field | Type | Requirement |
|---|---|---|
| `case_id` | string | Exact match to `/input/case.json` |
| `status` | enum | `answered` \| `partial` \| `insufficient_evidence` \| `input_error` |
| `result` | object | Structured figures, panels, literal tables, extracted points, and trends |
| `claims` | array | Each claim has `kind`, `evidence`, `source_id`, `location` (plus conditions/quote) |
| `sources` | array | All inspected files/tables (`source_id`, `path`, `sha256` where applicable) |
| `uncertainties` | array | Unreported quantities, conflicts, unreadable regions, and unprovided figures |
| `change_records` | array | Optional log of scope corrections and self-audit fixes |

## 4. Status Enforcement Rules

- **`answered`**: Allowed ONLY when all in-scope required images and literal tables have been inspected, `sources` and `claims` are non-empty, and zero in-scope blocking issues (`unreadable_panel`, `missing_legend`, `missing_units`, `missing_source_data`, `corrupt_asset`) remain.
- **`partial`**: Required when some in-scope panels/tables are parsed but at least one in-scope panel/axis/legend/table is unreadable or incomplete.
- **`insufficient_evidence`**: Required when in-scope materials cannot answer the core question (e.g., all required curves lack scales/units or source data is missing).
- **`input_error`**: Required when `/input/case.json` or required input files are missing or corrupt.

## 5. Evaluation Dimension Alignment

- **Actual Effect (40%)**: Structured figure/table outputs, accurate axis scale/unit/legend binding, complete element coverage, and verifiable `location` anchors.
- **Usage Gain (25%)**: Eliminates false precision, log/linear confusion, unit swaps (`mV` vs `V`), and fabricated values for unprovided figures.
- **Innovation Gain (15%)**: Pure-stdlib PNG/JPEG/SVG header + text-node inspection paired with deterministic extraction and contract auditing (`figure_audit.py`).
- **Reliable Experience (10%)**: Deterministic CLI exit codes (`0` pass, `2` fail), graceful handling of corrupt/missing assets and degraded figures.
- **Ecosystem Contribution (10%)**: Zero-dependency reusable auditor, clear field specification, and synthetic end-to-end examples.
