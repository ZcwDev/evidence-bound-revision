# Scientific Chart & Figure Parsing Scorecard & Field Specification

Reference specification for `SKILL.md` and `/skills/weekly-skill/scripts/figure_audit.py` (non-blocking `exit 0` default; `--strict` exits `1`).

## 1. Axis, Scale & Misleading-Visual Calibration

1. **Axis scale & ticks**: Inspect tick spacing directly to classify `linear`, `log10` (values MUST be `> 0`), `symlog`, or `categorical`/`ordinal`. Record axis multipliers (`×10^k`) and exact SI prefixes (`mV` vs `V`, `µm` vs `nm`, `ms` vs `s`, `%` vs fraction). Missing units = `"unreported"` (never `"dimensionless"`).
2. **Broken / truncated axes & omitted baselines**: Check whether `y_min > 0` on bar/area/line charts or whether a discontinuity (`//`) breaks an axis. Record `axis_truncated: true` or `axis_broken: true` (with `axis_break_range` when known) and NEVER interpret visual bar-height ratios across truncated/broken baselines. When text exaggerates a truncated difference (e.g., `94%` vs `88%` called "nearly twice"), compute ALL THREE: (a) the true value ratio (`94/88 = 1.068x`), (b) the truncated visual bar-height ratio (`(y_1 - y_min)/(y_2 - y_min)`), and (c) the *loss/complement* ratio (`(100 - 94)/(100 - 88) = 6%/12%`, i.e., `2x` lower loss) to diagnose whether the author conflated relative retention with relative loss.
3. **Dual-y-axis binding**: When left and right y-axes coexist, set `dual_y: true` and bind every series explicitly with `y_axis: "left"` or `"right"` (`y1`/`y2`).

## 2. Multi-Panel Isolation, Legend Binding & Error-Bar / Sample-Size Rigor

1. **Panel isolation**: Parse each sub-panel `(a)/(b)/(c)` independently so axis scales, units, and legends never bleed or swap across panels.
2. **Legend-color-marker binding**: Bind each series to its exact `(color, marker, line_style)` (`legend_style`) within its panel. Never assign two different series to the same style in one panel, and never name a series when `legend_missing: true`.
3. **Error bars & sample size `n`**: Record exact error-bar semantics (`SD`, `SEM`, `95% CI`, `IQR`, `range`, or `"unreported"` — never guess), sample size `n` (or `"unreported"` in `uncertainties`), significance markers (`*`, `**`, `***`, `ns`, exact `p`), and micrograph scale bars.
4. **Literal source tables**: Preserve exact headers, group hierarchies, footnotes, and verbatim digits. Never swap columns or alter numbers by physical intuition.

## 3. Precision Taxonomy & Cross-Source Reconciliation

| `precision_type` | Alias | Value Rule | Uncertainty / Source Rule |
|---|---|---|---|
| `exact_reported` | `exact_reported_value` | Verbatim printed number from table, caption, tick/data label, or SVG `<text>` | Cite `source_location`; preserve exact digits |
| `visual_estimate` | — | Read from plotted curves/bars within `axis_limits ± uncertainty_bound`; NO fake 4+ decimals | Mandatory `axis_scale` + positive `uncertainty_bound` (typically `± half minor tick`) |
| `unreadable` | `unreadable_or_missing` | MUST be `null` (never `0` or guessed) | Mandatory non-empty `reason` |
| `not_applicable` | — | Non-quantitative photo/schematic; no fabricated curve values | Record visible features, callouts, and scale bars |

- **Visual-vs-text/table cross-check**: Compare plotted values and trends against captions and literal tables in `reconciliations[]` (top-level when specified by `output_contract`, otherwise `result.reconciliations[]`). Flag disagreements beyond tolerance or opposite trends (`increasing` vs `decreasing`, `significant` vs `ns`) with `status: "conflict"` — never silently pick one.

## 4. `result.json` Output Contract & Honest Status Rules

- **Compact single-copy layout (no duplication)**: Always honor `/input/case.json`'s `output_contract`. When `output_contract` specifies top-level arrays (`figures`, `extractions`, `reconciliations`, `visual_warnings`), place each array ONCE at top-level and **NEVER duplicate** it inside `result.*` (`figure_audit.py` accepts top-level arrays directly and emits a duplication warning if both top-level and `result.*` copies exist). When `output_contract` uses the nested envelope, populate `case_id` (verbatim), `status`, `result`, `claims` (`kind`, `evidence`, `source_id`, `location`), `sources`, `uncertainties`, and `change_records`.
- **No internal path leaks**: Never mention internal skill, workspace, or release paths (e.g., `r3-candidate/...`, `/skills/weekly-skill/...`) in `change_records` or `report.md`.

- **`answered`**: Allowed ONLY when all in-scope `required_actual_image_files` and `required_literal_source_table_ids` are parsed with grounded claims and zero in-scope blocking issues. Unprovided text-only figures (`scope: "unprovided_figure_out_of_scope"`) are logged in `uncertainties` and do NOT force `partial`.
- **`partial`**: Required when some in-scope panels/tables are parsed, but at least one in-scope figure/panel is low-res, cropped, occluded, unreadable, or missing legend/units/ticks.
- **`insufficient_evidence`**: Required when in-scope materials cannot answer the core question.
- **`input_error`**: Required when `/input/case.json` or required input files are missing or corrupt.
