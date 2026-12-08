# Scientific Chart & Figure Parsing Scorecard & Reading Checklist

Reference specification for `SKILL.md` and `/skills/weekly-skill/scripts/figure_audit.py`.

## 1. Multi-Panel & Axis Verification Checklist

Before reading any numeric point from a figure panel (`A, B, C...`):
1. **Panel isolation**: Bind title, axes, legend, and units strictly to that panel; never carry panel A's scale or legend into panel B.
2. **Axis scale & ticks**: Inspect tick spacing directly to distinguish `linear`, `log10` (values MUST be `> 0`), `symlog`, and categorical/ordinal axes. Record axis multipliers (`×10^3`, `×10^-2`) and non-zero axis origins.
3. **Dual-y-axis binding**: When left and right y-axes coexist, record `y_axis: "left"` or `"right"` (or `y1`/`y2`) for every series using curve colors, arrows, or axis-colored tick labels.
4. **Units & prefixes**: Verify exact unit prefixes (`mV` vs `V`, `µm` vs `nm`, `ms` vs `s`, `M` vs `mM`, `%` vs fraction). Never treat missing units as `"dimensionless"` — record `"unreported"`.
5. **Error bars & statistics**: Record exact error-bar definition (`SD`, `SEM`, `95% CI`, `IQR`, `range`, or `"unreported"`), sample size `n`, significance markers (`*`, `**`, `***`, `ns`, exact `p`-values), and test name when reported.
6. **Micrographs & non-quantitative images**: For photographs, schematics, and cross-sections without quantitative curves, extract visible structures, callouts, orientations, and scale bars; mark quantitative curve fields `"not_applicable"`.

## 2. Literal Table Fidelity & Consistency Checks

1. Preserve multi-level headers, group hierarchies, footnotes, significance superscripts (`*`, `†`, `‡`), and verbatim cell text/digits.
2. Never swap columns or silently modify source numbers based on physical intuition.
3. Check row/column `Total`/`Sum` values and percentage partitions (`~100%`). If a source table's arithmetic or percentages do not sum consistently, **preserve the verbatim table** and report the discrepancy in `uncertainties`.

## 3. Three-Tier Precision Taxonomy

| `precision_type` | Alias | Value Rule | Uncertainty / Source Rule |
|---|---|---|---|
| `exact_reported` | `exact_reported_value` | Verbatim printed number from table, caption, label, or SVG `<text>` | Cite `source_location`; preserve exact digits |
| `visual_estimate` | — | Digitized from plotted axes/bars within `axis_limits ± uncertainty_bound` | Mandatory `axis_scale` + positive `uncertainty_bound` (`± half minor tick`); no fake 4+ decimal precision |
| `unreadable` | `unreadable_or_missing` | MUST be `null` (never `0` or guessed) | Mandatory non-empty `reason` |
| `not_applicable` | — | Non-quantitative photo/schematic; no fabricated curve values | Record `figure_type`/`reason` and visible features/scale bars |

## 4. Visual-vs-Text/Table Reconciliation

Compare plotted bars, curves, and peaks against captions, body text, and literal tables:
- **Consistent**: Values match within `uncertainty_bound` (for `visual_estimate`) or `tolerance` (for `exact_reported`), or match after an explicit SI unit conversion (`status: "unit_converted"`).
- **Conflict**: Values, units, or trend directions (`increasing` vs `decreasing`, `significant` vs `ns`) disagree beyond tolerance. Flag `status: "conflict"` with `conflict_note` and log in `uncertainties` — never silently pick one.

## 5. Honest Status & Scope Boundaries (`organizer_supplied_scope` v2)

- **`answered`**: All in-scope `required_actual_image_files` and `required_literal_source_table_ids` are parsed with grounded claims and zero in-scope blocking issues. Unprovided text-only figures (`scope: "unprovided_figure_out_of_scope"`) are logged in `uncertainties` and do NOT force `partial`.
- **`partial`**: Some in-scope panels/tables are parsed, but at least one in-scope panel/axis/legend/unit/table is unreadable or incomplete.
- **`insufficient_evidence`**: In-scope materials cannot answer the core question.
- **`input_error`**: Required input files are missing or corrupt.
