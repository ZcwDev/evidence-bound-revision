---
name: scientific-chart-figure-parser
description: Parse scientific figures, charts, spectra, statistical plots, micrographs, and accompanying literal source tables with strict coordinate/unit calibration, three-tier precision labeling (exact_reported_value, visual_estimate, unreadable_or_missing), source-grounded claims, and deterministic JSON auditing via figure_audit.py.
---

# Scientific Chart & Figure Parsing Skill

Parse real scientific figures and accompanying source tables into auditable, structured outputs grounded strictly in the provided input files. Never assume chart type, scientific domain, units, or numeric values from stale labels or prior knowledge.

## 1. Runtime Contract & Scope Discovery

1. Read `/input/case.json`, `/input/task.md` (if present), and any `material.json` or `organizer_supplied_scope` block directly before forming any hypothesis.
2. Inventory all actual input assets using the bundled pure-stdlib auditor:
   ```bash
   python3 scripts/figure_audit.py inspect-assets --dir /input --scope /input/case.json --out /app/work/asset_inventory.json
   ```
   (When installed by the harness, the script path is `/skills/weekly-skill/scripts/figure_audit.py`.)
3. With explicit v2 targets, run `python3 scripts/figure_audit.py source-map --scope /input/case.json --out /app/work/map.json`. Read `unresolved` first. Reuse verified literal data in the draft by copying the objects in `tables.values()` to `result.literal_tables`. Check against the original, retaining cell types, headers, conditions, units and footnotes. For each table declare a source with its table ID, path `material.json` and file SHA-256. Never reconstruct missing tables from another source. Other layouts require manual comparison.
4. Respect `organizer_supplied_scope` (v2) when present:
   - **Mandatory targets**: Every file in `required_actual_image_files` (verify SHA-256) and every literal table in `required_literal_source_table_ids` inside `material.json`.
   - **Non-quantitative images**: If a supplied image is a photograph, schematic, or cross-section without quantitative axes/data curves, record its visible features, labels, scale bars (if any), and explicitly mark quantitative curve/axis fields as `not_applicable`.
   - **Unprovided figures**: Figures referenced only in paper text/captions but absent from `required_actual_image_files` are **out-of-scope gaps** — list them explicitly in `uncertainties` with `scope: "unprovided_figure_out_of_scope"`, and NEVER fabricate their axes, points, error bars, or raw data.
5. Work under `/app/work` and save deliverables to `/app/output/result.json` (plus any extracted CSVs under `/app/output/`). Save an honest partial draft early and refine incrementally within the 64-request / 900s budget.

## 2. Figure & Table Extraction Protocol

### A. Read Before Interpreting
- **Raster images (PNG/JPEG)**: Inspect dimensions, resolution, panel labels (`A`, `B`, ...), axis titles, tick marks, scale type (`linear`, `log10`, dual-axis), units and magnitude prefixes (`mV` vs `V`, `µm` vs `nm`), legend symbols/colors, error bars (note whether SD/SEM/95% CI/IQR or unreported), significance markers (`*`, `p`-values), and scale bars.
- **Vector/Source files (SVG/XML/CSV/PDF/JSON)**: Prefer exact printed text/values from `<text>` nodes, XML tables, CSVs, or `material.json` literal tables over visual estimation.
- **Literal source tables**: Preserve exact headers, group names, conditions, and verbatim numbers. Never swap columns, alter numbers by physical intuition, or treat missing units as dimensionless (`"unreported"` != `"dimensionless"`).

### B. Three-Tier Precision Taxonomy (Mandatory)
Every extracted datum MUST declare `figure_id`, `panel`, `axis_units`, and `precision_type`:

| `precision_type` | When to use | Mandatory requirements |
|---|---|---|
| `exact_reported` (`exact_reported_value`) | Value is explicitly printed in a literal table, caption, figure label, or SVG `<text>` node. | Provide `source_location` (e.g., `C01-P041 row 3 col 2` or `Fig1A SVG text`). Keep verbatim digits. |
| `visual_estimate` | Value is read from plotted axes, curves, bars, or scale bars. | MUST include `axis_scale`, `axis_units`, `axis_limits` (when ticks exist), and positive `uncertainty_bound` (`+/-`). Never output fake 4+ decimal precision without an exact source. |
| `unreadable` (`unreadable_or_missing`) | Occluded, clipped, low-res, overexposed, overlapping curves, missing legend, or missing axis ticks/units. | Value MUST be `null` (never `0` or fabricated). Provide non-empty `reason`. |

### C. Source-Grounded Claims & Boundaries
- Distinguish clearly between:
  1. `directly_readable` (printed or directly visible in the figure/table),
  2. `bounded_estimate` (visual reading with explicit `+/-` uncertainty),
  3. `reasonable_inference` (trend/comparison directly supported by plotted evidence),
  4. `unverifiable_or_unreported` (missing error-bar definition, missing units, unprovided figure, or conflicting text vs. table).
- Every entry in `claims` MUST include `kind`, `evidence` (short verbatim quote or exact reading + conditions), `source_id`, and `location` (e.g., `paragraph_id`, table ID, or `figure_id/panel`).

## 3. Deterministic Self-Audit Before Finalizing

1. Write extracted points to `/app/work/extractions.json` and run:
   ```bash
   python3 scripts/figure_audit.py verify-extractions --extractions /app/work/extractions.json --out /app/work/extraction_audit.json
   ```
   Fix every reported error (missing `uncertainty_bound`, false precision, out-of-range values, non-positive log-axis values, missing `axis_units`, zero-filled unreadable points, or legend conflicts).
2. Assemble `/app/output/result.json` containing all `output_contract` fields:
   - `case_id` (verbatim from `/input/case.json`)
   - `status`: `answered` | `partial` | `insufficient_evidence` | `input_error`
   - `result`: structured figures, panels, literal tables, extracted points, and trends
   - `claims`: source-grounded claim list (`kind`, `evidence`, `source_id`, `location`)
   - `sources`: unique source IDs, exact input paths, and file SHA-256. A figure's `source_id` (default `figure_id`) must link to the image itself. Open its pixels, map the panels and record concrete observations before interpreting. Cite each claim by source ID and location. Use the supplied contract for the final presentation.
   - `uncertainties`: unreported items, conflicts, unreadable regions, and out-of-scope unprovided figures
   - `change_records`: concise log of scope corrections or audit fixes
3. Run the final contract verifier:
   ```bash
   python3 scripts/figure_audit.py verify-result --result /app/output/result.json --scope /input/case.json --out /app/work/result_audit.json
   ```
   The scope check reopens the supplied files. A pass does not establish that visual readings or scientific statements are correct. Check those on the actual figure. If any **in-scope** required panel/asset is unreadable, missing legend/units, or missing source data, `status` MUST be `partial` or `insufficient_evidence` (never `answered`).

## 4. Additional References

- Detailed rubric, precision rules, and field schema: [references/scorecard.md](references/scorecard.md)
- Synthetic end-to-end example (illustrative only): [example/synthetic_case.json](example/synthetic_case.json), [example/synthetic_extractions.json](example/synthetic_extractions.json), [example/synthetic_result.json](example/synthetic_result.json)
