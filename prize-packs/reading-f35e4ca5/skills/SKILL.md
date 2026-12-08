---
name: scientific-chart-figure-parser
description: Parse scientific figures, multi-panel charts, spectra, statistical plots, micrographs, and literal source tables with strict axis/unit/error-bar verification, visual-vs-text cross-checking, three-tier precision labeling, and contract-friendly stdlib auditing via figure_audit.py.
---

# Scientific Chart & Figure Parsing Skill

Read `/input/case.json`, `/input/task.md` (if present), `material.json`, and every actual image or table file before reasoning. Never assume scientific domain, chart type, units, or numbers from stale labels.

## 1. Scope & Asset Inventory

1. Inventory all input assets and verify `organizer_supplied_scope` (v2) using the pure-stdlib CLI:
   ```bash
   python3 /skills/weekly-skill/scripts/figure_audit.py inspect-assets --dir /input --scope /input/case.json --out /app/work/asset_inventory.json
   ```
2. Enforce scope boundaries:
   - **Mandatory targets**: Parse every file in `required_actual_image_files` (verify SHA-256) and every literal table in `required_literal_source_table_ids`.
   - **Non-quantitative images**: For photographs, schematics, or cross-sections without quantitative axes/curves, record visible features, callouts, orientations, and scale bars, and mark quantitative curve fields `"not_applicable"`.
   - **Unprovided figures**: Figures referenced only in text/captions but absent from supplied images are out-of-scope gaps — list them in `uncertainties` (`scope: "unprovided_figure_out_of_scope"`) and NEVER fabricate their axes, points, or error bars.
3. Work under `/app/work`, checkpoint `/app/output/result.json` early, and refine within the 64-request / 900s budget.

## 2. Deep Figure & Table Reading Protocol

1. **Multi-panel decomposition**: Parse each panel (`A, B, C...`) independently so legends, units, and conditions never bleed across panels. Verify chart type, axis titles, tick spacing (`linear` vs `log10` vs `symlog`), axis multipliers (`×10^k`), dual-y-axis binding (which curve maps to left vs right axis), unit prefixes (`mV` vs `V`, `µm` vs `nm`, `%` vs fraction), legend color/marker mapping, and micrograph scale bars.
2. **Error bars & statistics**: Record exact error-bar semantics (`SD`, `SEM`, `95% CI`, `IQR`, `range`, or `"unreported"` — never guess), sample size `n`, significance markers (`*`, `**`, `***`, `ns`, exact `p`-values), and statistical test when stated.
3. **Literal tables**: Preserve exact multi-level headers, group hierarchies, footnotes, significance superscripts, and verbatim digits. Never swap columns, alter source numbers by intuition, or treat missing units as `"dimensionless"` (mark `"unreported"`). Check row/column sums and percentage totals to flag source anomalies in `uncertainties` without modifying verbatim values.
4. **Precision taxonomy** (every datum declares `figure_id`, `panel`, `axis_units`, `precision_type`):
   - `exact_reported`: printed verbatim in a table, caption, label, or SVG `<text>` — cite `source_location`.
   - `visual_estimate`: digitized from plotted axes/bars — state `axis_scale`, `axis_limits`, and explicit reading tolerance `uncertainty_bound` (typically `± half minor tick`); never fabricate 4+ decimal precision.
   - `unreadable`: occluded, clipped, low-res, or missing ticks/legend — value MUST be `null` (never `0`) with `reason`.
   - `not_applicable`: non-quantitative photo/schematic — no fabricated curve points.
5. **Visual-vs-text/table cross-check**: Actively compare plotted bars, curves, and peaks against captions, body text, and literal tables. When values, units, or trends disagree beyond reading tolerance, flag the contradiction explicitly with both locations — never silently pick one.

## 3. Contract-Friendly Self-Audit & Delivery

1. Run the non-blocking stdlib auditor on extractions, tables, and final output:
   ```bash
   python3 /skills/weekly-skill/scripts/figure_audit.py verify-extractions --extractions /app/work/extractions.json --out /app/work/extraction_audit.json
   python3 /skills/weekly-skill/scripts/figure_audit.py audit-tables --input /app/output/result.json --out /app/work/table_audit.json
   python3 /skills/weekly-skill/scripts/figure_audit.py verify-result --result /app/output/result.json --scope /input/case.json --out /app/work/result_audit.json
   ```
2. Resolve every reported figure/table error (unit/scale mismatches, non-positive log values, missing panel/axis/error-bar definitions, fabricated visual decimals, table sum/percentage inconsistencies, or unflagged text-vs-figure contradictions).
3. Deliver `/app/output/result.json` matching `/input/case.json`'s exact `output_contract`:
   - `case_id` (verbatim), honest `status` (`answered` | `partial` | `insufficient_evidence` | `input_error`; use `partial`/`insufficient_evidence` if any in-scope panel/asset is unreadable or missing units/legend/data), structured `result`, grounded `claims` (`kind`, `evidence`, `source_id`, `location`), `sources`, `uncertainties`, and `change_records`.
   - Distinguish `directly_readable`, `bounded_estimate`, `reasonable_inference`, and `unverifiable_or_unreported`.

## 4. References

- Reading checklist, precision rules, and rubric: [references/scorecard.md](references/scorecard.md)
- Synthetic CLI examples (illustrative only): [example/synthetic_case.json](example/synthetic_case.json), [example/synthetic_extractions.json](example/synthetic_extractions.json), [example/synthetic_result.json](example/synthetic_result.json)
