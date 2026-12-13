---
name: scientific-chart-figure-parser
description: Parse scientific figures, multi-panel charts, spectra, statistical plots, micrographs, and literal source tables with strict axis/log/broken/dual-y calibration, legend-marker & error-bar (SD/SEM/95% CI, n) binding, three-tier precision labeling, and single-pass non-blocking auditing via figure_audit.py.
---

# Scientific Chart & Figure Parsing Skill

Read `/input/case.json`, `/input/task.md` (if present), `material.json`, and every actual image or table file before reasoning. Never assume chart type, domain, units, or numbers from stale labels or prior knowledge.

## 1. Scope & Asset Discovery

1. Inventory input assets and verify `organizer_supplied_scope` (v2) using the pure-stdlib auditor:
   ```bash
   python3 /skills/weekly-skill/scripts/figure_audit.py inspect-assets --dir /input --scope /input/case.json --out /app/work/asset_inventory.json
   ```
2. Respect `organizer_supplied_scope` (v2) when present:
   - **Mandatory targets**: Parse every file in `required_actual_image_files` (verify SHA-256) and every literal table in `required_literal_source_table_ids`.
   - **Non-quantitative images**: For photographs, schematics, or cross-sections without quantitative axes/curves, record visible features, callouts, and scale bars, and mark quantitative curve fields `"not_applicable"`.
   - **Unprovided figures**: Figures mentioned only in text/captions but absent from supplied images are out-of-scope — log in `uncertainties` (`scope: "unprovided_figure_out_of_scope"`) and NEVER fabricate data.
3. Work under `/app/work`, checkpoint `/app/output/result.json` early, and refine within budget.

## 2. Scientific Figure & Table Reading Protocol

### A. Axis Scale, Truncation, Dual-Y & Unit Calibration
- Inspect tick spacing directly to classify `linear`, `log10` (values MUST be `> 0`), `symlog`, or `categorical`. Record axis multipliers (`×10^k`) and exact SI prefixes (`mV` vs `V`, `µm` vs `nm`, `ms` vs `s`, `%` vs fraction). Missing units = `"unreported"` (never `"dimensionless"`).
- **Broken / truncated axes**: Flag `axis_truncated: true` / `axis_broken: true` when `y_min != 0` on bar/area/line charts or an axis break (`//`) occurs; never infer visual height ratios across truncated baselines. When text exaggerates a truncated difference (e.g., `94%` vs `88%` called "nearly twice"), compute the true ratio (`94/88 = 1.068x`), the truncated visual height ratio, AND check if retained value was conflated with *loss/complement* (`6%` vs `12%` = `2x` lower loss).
- **Dual-y-axis binding**: When left and right y-axes coexist, bind every series explicitly (`y_axis: "left"` or `"right"`) using curve colors, arrows, or axis-colored tick labels.

### B. Multi-Panel Isolation, Legend Binding & Error-Bar / Sample-Size Rigor
- **Multi-panel `(a)/(b)/(c)` isolation**: Parse each sub-panel independently so scales, units, and legends never bleed across panels.
- **Legend-color-marker binding**: Map each series explicitly to its `(color, marker, line_style)` in that panel; never silently guess a series when the legend is missing or ambiguous.
- **Error bars & sample size `n`**: Record exact error-bar semantics (`SD`, `SEM`, `95% CI`, `IQR`, `range`, or `"unreported"` — never guess), sample size `n` (flag missing `n` in `uncertainties`), significance markers (`*`, `**`, `***`, `ns`, exact `p`), and micrograph scale bars.
- **Literal source tables**: Preserve exact headers, group hierarchies, footnotes, and verbatim digits. Never swap columns or alter numbers by physical intuition.

### C. Precision Separation, Cross-Checking & Honest `partial` Handling
Every extracted datum declares `figure_id`, `panel`, `axis_units`, and `precision_type`:
- `exact_reported`: Printed verbatim in a table, caption, tick/data label, or SVG `<text>` — cite `source_location` and preserve verbatim digits.
- `visual_estimate`: Read from plotted curves/bars — MUST include `axis_scale`, `axis_limits`, and explicit positive `uncertainty_bound` (typically `± half minor tick`). Never fabricate 4+ decimal precision.
- `unreadable`: Low-res, cropped, occluded, overexposed, or missing ticks/legend — value MUST be `null` (never `0`) with non-empty `reason`.
- `not_applicable`: Non-quantitative photo/schematic — no fabricated curve values.
- **Visual-vs-text/table cross-check**: Compare plotted readings against captions and literal tables; flag contradictions beyond tolerance explicitly with both locations — never silently pick one.

## 3. Single-Pass Non-Blocking Audit & Delivery

1. Assemble `/app/output/result.json` matching `/input/case.json`'s `output_contract`:
   - Include `case_id` (verbatim) and `status` (`answered` | `partial` | `insufficient_evidence` | `input_error`). When `output_contract` specifies top-level arrays (`figures`, `extractions`, `reconciliations`, `visual_warnings`), store them ONCE at top-level — NEVER duplicate inside `result.*`. Otherwise populate `result`, `claims` (`kind`, `evidence`, `source_id`, `location`), `sources`, `uncertainties`, and `change_records`. Never leak internal skill/release paths in `change_records` or `report.md`.
   - Distinguish claim `kind`: `directly_readable`, `bounded_estimate`, `reasonable_inference`, `unverifiable_or_unreported`.
   - If any **in-scope** required figure/panel is low-res, cropped, unreadable, or missing legend/units/ticks, `status` MUST be `partial` or `insufficient_evidence` (never `answered`).
2. Run the single-pass non-blocking auditor (`exit 0` by default; `--strict` exits `1` on errors) and resolve reported errors:
   ```bash
   python3 /skills/weekly-skill/scripts/figure_audit.py audit --result /app/output/result.json --dir /input --scope /input/case.json --out /app/work/audit_report.json
   ```

## 4. References

- Rubric, precision taxonomy, and field schema: [references/scorecard.md](references/scorecard.md)
- Synthetic examples (illustrative only): [example/synthetic_case.json](example/synthetic_case.json), [example/synthetic_extractions.json](example/synthetic_extractions.json), [example/synthetic_result.json](example/synthetic_result.json)
