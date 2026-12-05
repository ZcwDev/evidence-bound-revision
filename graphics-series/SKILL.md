---
name: scientific-figure-series-unification
description: Reuse assigned scientific figure assets and unify visual style across a multi-figure series (consistent object rendering, icons, colorblind-safe palette, typography, and layout) while preserving original scientific content, exact data grounding, rendered PNG/SVG/PDF preview verification, and honest partial reporting.
---

# Scientific Figure Series Asset Reuse & Style Unification (R1)

Operate directly on `/input/case.json`, `task.md`, existing/to-be-added figures, object/asset manifests, raw data tables, and style requirements under `/input`. Work in `/app/work` and deliver unified figures, reusable asset-mapping and style configuration, and `/app/output/result.json`. Never mutate `/input`, never fabricate scientific data points or node counts, and never deliver suggestions instead of actually generated figure files.

## Core Workflow

1. **Contract, Inventory & Asset Crosswalk.** Read `case_id`, `output_contract`, `environment/resources.yaml`, and all raw inputs under `/input`. Record SHA-256 digests for every source file. Build an explicit `asset_mapping` linking each case-assigned scientific object/stage to its approved source asset, required count, and preserved layout orientation.
2. **Reusable Style System (Single Source of Truth).** Lock one reusable style config (`/app/output/style_config.json`) shared across all existing, added, and replaced figures in the series:
   - **Palette & contrast**: colorblind-safe Okabe-Ito/high-contrast palette with exact hex tokens and semantic role bindings.
   - **Typography & strokes**: unified font family, legible text sizes (`>= 10 pt` at final print size), consistent line weights, arrow heads, icon proportions, and panel-label styling.
   - **Content preservation**: lock original scientific labels, units, layout orientation, node counts, and error-bar definitions (`sd`, `se`, `ci95`, `iqr`) from raw inputs—never silently zero-fill missing/`NA`/`<LOD` values or drop/invent data points.
3. **Publication-Grade Generation & Targeted Edits.** Generate or update every required figure as editable vector output (`.svg` / `.pdf`) plus high-DPI raster preview (`.png`, `>= 300 DPI` or case-specified resolution) using authorized image-generation/editing tools or deterministic `matplotlib`/Pillow/SVG-to-PNG pipelines. Reuse the locked `style_config.json` and `asset_mapping` identically when adding or replacing figures.
4. **Visual & Data-Grounding Audit.** Inspect every rendered PNG/SVG/PDF preview before delivery: confirm non-blank rendering, no clipped borders or overlapping labels, legible `>= 10 pt` typography, colorblind-safe contrast, clear units/legend/error-bar definitions, and exact cross-figure consistency in icons, palette, and fonts.
5. **Honest Status & Portable Delivery.** Write `/app/output/result.json` early and update after auditing. Preserve `case_id` and every `output_contract` field, use portable relative paths with SHA-256 digests for all `sources` and rendered previews, and set `status` to `partial` or `insufficient_evidence` with structured typed `uncertainties` whenever required raw data, assets, reference styles, or renderers are missing—never report `completed` with unresolved blocking gaps.

## Zero-Dependency Audit CLI (`scripts/graphics_audit.py`)

Installed path: `python3 /skills/weekly-skill/scripts/graphics_audit.py <subcommand>` (Python 3.9+ stdlib only).

**Budget-safe rule:** Invoke `graphics_audit.py` at most **3 times per case** (once per subcommand, or batching figures in one pass). Non-zero exits (`1` = audit violation, `2` = I/O error) record structured JSON evidence and must NEVER block honest delivery of `result.json`.

- **1. Inspect rendered figure geometry, non-blank pixels & metadata:**
  ```sh
  python3 /skills/weekly-skill/scripts/graphics_audit.py inspect-figure --path /app/output/fig1.png --min-width 800 --min-dpi 150 -o /app/work/fig1_inspect.json
  ```
  Computes SHA-256; parses PNG `IHDR`/`pHYs`/`IDAT` via pure stdlib `zlib` scanline unfiltering (non-blank pixel variance, resolution/DPI, aspect ratio, border-clipping heuristic) or SVG/PDF structure; rejects 0-byte, corrupt, empty, or blank renders.
- **2. Verify data grounding, units, error bars & series style rules:**
  ```sh
  python3 /skills/weekly-skill/scripts/graphics_audit.py verify-data-grounding --spec /app/work/figure_spec.json --data /input/series_data.csv --style-config /app/output/style_config.json -o /app/work/grounding_audit.json
  ```
  Checks plotted series values, units, sample sizes, explicit error-bar definitions, node/asset counts, and series-wide palette/font consistency against raw inputs—flagging fabricated points or silent zero-fills of missing/`NA`/`<LOD` values.
- **3. Validate final `result.json` contract, previews & honesty:**
  ```sh
  python3 /skills/weekly-skill/scripts/graphics_audit.py verify-result --result /app/output/result.json --base-dir /app/output -o /app/work/result_audit.json
  ```
  Validates `case_id`, `status`, portable relative `sources` with SHA-256, rendered preview artifact references, reusable `style_config` reference, typed `uncertainties`, and enforces `partial`/`insufficient_evidence` when blocking inputs/assets are missing.

## References & Synthetic Example

- Full CLI documentation, style rules & boundaries: [README.md](README.md)
- Pre-delivery rubric self-check scorecard: [references/scorecard.md](references/scorecard.md)
- Clearly synthetic end-to-end walkthrough (not a formal case): [example/README.md](example/README.md)

## Scope Boundaries

- Out of scope: inventing new scientific findings or ungrounded data points, mutating `/input` files, or substituting prose suggestions for rendered figure artifacts.
- Package guarantee: strictly UTF-8 text files (`.md`, `.py`, `.json`, `.jsonl`, `.txt`, `.csv`), zero `.svg`/`.xml` inside `submission/`, zero symlinks, zero external dependencies in `scripts/graphics_audit.py`.
