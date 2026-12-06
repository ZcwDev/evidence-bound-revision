---
name: scientific-chart-figure-parser
description: Parse scientific figures, charts, spectra, micrographs, and literal source tables with strict axis/unit calibration, three-tier precision labeling, cross-source figure/caption/table reconciliation, and deterministic JSON auditing via figure_audit.py.
---

# Scientific Chart & Figure Parsing Skill

Parse real scientific figures and literal source tables into auditable structured outputs grounded strictly in `/input/` files. Never infer domain, chart type, units, or numbers from stale labels.

## 1. Scope & Asset Inventory

1. Read `/input/case.json`, `/input/task.md` (if present), and `material.json` before interpreting any image.
2. Inventory input assets with the bundled pure-stdlib CLI (`/skills/weekly-skill/scripts/figure_audit.py` in Harness):
   ```bash
   python3 scripts/figure_audit.py inspect-assets --dir /input --scope /input/case.json --out /app/work/asset_inventory.json
   ```
3. Enforce `organizer_supplied_scope` (v2):
   - **Mandatory targets**: Every file in `required_actual_image_files` (verify SHA-256) and every literal table in `required_literal_source_table_ids`.
   - **Non-quantitative images**: Classify photographs, schematics, and cross-sections as `quantitative_status: "not_applicable"` (or `axis_scale: "not_applicable"`). Record visible labels/scale bars only; never fabricate curve points.
   - **Unprovided figures**: Figures mentioned only in text/captions are `scope: "unprovided_figure_out_of_scope"` in `uncertainties`; never fabricate axes or data.
4. Work in `/app/work`, save `/app/output/result.json` early, and refine incrementally within the 64-request / 900s budget.

## 2. Extraction & Cross-Source Reconciliation

1. **Read before interpreting**: Verify panel IDs, axis scale (`linear`, `log10`, dual-axis), ticks, units (`mV` vs `V`, `µm` vs `nm`), error-bar definition (SD/SEM/95% CI/unreported), significance markers, and scale bars. Prefer exact SVG `<text>`, CSV/XML, or `material.json` literal tables over visual estimates. Preserve literal table headers, groups, and verbatim digits; mark missing units `"unreported"` (never `"dimensionless"`).
2. **Precision taxonomy & native types**: Every numeric datum MUST use native JSON `int`/`float` (never numeric strings) and declare `figure_id`, `panel`, `axis_units`, and `precision_type`:
   - `exact_reported`: printed in table, caption, label, or SVG text; MUST include verbatim `raw_value` and `source_location`.
   - `visual_estimate`: read from plotted axes/bars; MUST include `axis_scale`, `axis_limits`, and positive `uncertainty_bound` (`±`); no fake 4+ decimal precision.
   - `unreadable`: occluded/clipped/missing legend or ticks; value MUST be `null` (never `0`) with non-empty `reason`.
   - `not_applicable`: non-quantitative photo/schematic with no fabricated curve values.
3. **Cross-source reconciliation**: Compare figure readings against accompanying captions and literal tables in `result.reconciliations[]`. When values or units disagree beyond tolerance/uncertainty, flag `status: "conflict"` with `conflict_note` and log `category: "cross_source_conflict"` in `uncertainties` — never silently pick one.

## 3. Deterministic Self-Audit & Output Contract

Run all three verification gates before finishing and fix every reported error:
```bash
python3 scripts/figure_audit.py verify-extractions --extractions /app/work/extractions.json --out /app/work/extraction_audit.json
python3 scripts/figure_audit.py reconcile-figure-table --input /app/output/result.json --out /app/work/reconcile_audit.json
python3 scripts/figure_audit.py verify-result --result /app/output/result.json --scope /input/case.json --out /app/work/result_audit.json
```

`/app/output/result.json` MUST contain:
- `case_id` (verbatim from `/input/case.json`) and honest `status` (`answered` | `partial` | `insufficient_evidence` | `input_error`; use `partial`/`insufficient_evidence` if any in-scope panel/asset is unreadable or missing legend/units/source data).
- `result`: structured `figures`, `literal_tables`, `reconciliations`, and trends.
- `claims`: each entry has unique `claim_id`, `kind` (`directly_readable` | `bounded_estimate` | `reasonable_inference` | `unverifiable_or_unreported`), distinct `statement` and `evidence`, `source_id` matching `sources[].id`, and `location`.
- `sources`: each entry has unique `id`, portable relative `path` (no absolute paths or `..`), and 64-hex `sha256`.
- `uncertainties` (gaps, conflicts, unprovided figures) and `change_records`.

## 4. Guardrails & References

- Never assume missing units are dimensionless, never zero-fill unreadable values, and never invent numbers for unprovided figures or non-quantitative photos/schematics.
- Field schema & rubric: [references/scorecard.md](references/scorecard.md)
- Synthetic examples (illustrative only): [example/synthetic_case.json](example/synthetic_case.json), [example/synthetic_extractions.json](example/synthetic_extractions.json), [example/synthetic_result.json](example/synthetic_result.json)
