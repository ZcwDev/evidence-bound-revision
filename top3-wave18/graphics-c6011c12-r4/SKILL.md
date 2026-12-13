---
name: scientific-figure-series-unification
description: Reuse assigned scientific assets and unify visual style across a multi-figure series (locked Okabe-Ito colorblind-safe palette, typography hierarchy >=10 pt, aligned panel labels, clean axis ticks, 1:1 legend fidelity, aspect-ratio/distortion guard, >=300 DPI PNG + editable SVG) while preserving scientific content, data parity, and honest provenance.
---

# Scientific Figure Series Asset Reuse & Style Unification (G01)

Operate directly on `/input/case.json`, `task.md`, `environment/resources.yaml`, and all raw figures, assets, and data tables under `/input`. Work in `/app/work` and deliver actual unified figures (editable `.svg` + `>= 300 DPI` `.png` previews), reusable `/app/output/style_config.json`, and `/app/output/result.json`. Never mutate `/input`, never fabricate data points or node counts, and never substitute prose suggestions for rendered figure files.

## Core Workflow

1. **Contract, Inventory & Asset Crosswalk.** Read `case_id`, `output_contract`, and `/input` resources; record 64-hex SHA-256 digests with directory-prefixed relative POSIX paths (e.g. `inputs/case.json`). Map every case-assigned scientific object/stage in `asset_mapping` to its approved source asset, required count, and preserved layout orientation.
2. **Locked Series Style System (`style_config.json`).** Build one reusable single-source-of-truth config via `scripts/series_style.py` shared across all existing, newly added, and replaced figures:
   - **Colorblind-safe palette & series tokens**: Okabe-Ito hex palette with identical `color`, `marker`, `linestyle`, and `linewidth` per semantic series/object across every figure.
   - **Typography & panel labels**: single font family (`DejaVu Sans` / `Arial`), strict hierarchy (`panel_label >= title >= axis_label >= tick_label >= 10 pt`), consistent bold panel labels (`a, b, c` or `A, B, C` aligned cleanly to axes—never mixed case or detached).
   - **Aspect ratio & distortion guard**: every panel keeps its intended `width:height` ratio (`<= 5%` interpolation distortion), SVG keeps `preserveAspectRatio` intact (no `none`/stretch), and no panel is stretched, squashed, letterboxed, or has clipped/mis-cropped axis labels or tick text—verify per-panel geometry, not just file-level DPI.
   - **Axes, legends & captions**: domain-exact monotonic ticks without clipped/awkward caps (e.g. `0–100%` for percentage yields), 1:1 legend line+marker fidelity matching plotted series, zero overlapping text, and self-contained captions with units, `n`, and error-bar definitions (`sd`, `se`, `ci95`, `iqr`).
   - **Content preservation**: retain original scientific labels, node counts, layout orientation, and missing/`NA`/`<LOD` gaps—never silently zero-fill or drop valid points.
3. **Publication-Grade Rendering & Reuse.** For schematic/asset-reuse figures, call authorized image-generation/editing tools (per `environment/resources.yaml`) or deterministic SVG builders using the locked `asset_mapping` and `style_config.json`. For quantitative plots, import `scripts/series_style.py` (`build_default_style_config`, `compute_clean_axis_bounds`, `build_legend_entries`, `render_series_figure`) to export `>= 300 DPI` `.png` + editable `.svg` with exact legend handles, aligned panel labels, aspect-preserving `viewBox`/`preserveAspectRatio`, and zero clipping. Reuse the exact same `style_config.json` when adding or replacing figures.
4. **Honest Status & Portable Delivery.** Write `/app/output/result.json` early and update after auditing. Preserve `case_id` and all `output_contract` fields, emit directory-prefixed relative POSIX `sources[]` with 64-hex SHA-256 digests, and set `status` to `partial` or `insufficient_evidence` with structured typed `uncertainties[]` whenever required inputs, assets, style rules, or renderers are missing—never `completed` with unresolved blocking gaps. Keep `result.json` compact and portable: **no absolute local paths** (`/app/...`, `/home/...`, drive letters) in any string field, and **no redundant duplication**—never emit parallel `result.*` arrays duplicating `sources[]`, `uncertainties[]`, or `output_contract`; reference each record once, single-copy.

## 3-Gate Audit CLI (`scripts/graphics_audit.py`)

Installed path: `python3 /skills/weekly-skill/scripts/graphics_audit.py <subcommand>` (Python 3.9+ stdlib, graceful optional Pillow check).
**Budget-safe rule:** Invoke at most **3 times per case** (once per gate). Non-zero exits (`1` = audit violation, `2` = I/O error) record structured JSON evidence and must NEVER block honest delivery of `/app/output/result.json`.

- **Gate 1 — Visual & File QA (`inspect-figure`)**:
  ```sh
  python3 /skills/weekly-skill/scripts/graphics_audit.py inspect-figure --path /app/output/fig1.png --min-dpi 300 -o /app/work/fig1_inspect.json
  ```
  Verifies SHA-256, PNG `IHDR`/`pHYs`/`IDAT` scanlines (`DPI >= 300`, non-blank pixels, border-clipping) or SVG/PDF drawables, `>= 10 pt` text, SVG text-overlap heuristics, and aspect-ratio distortion (`<= 5%` vs. intended ratio, `preserveAspectRatio` not `none`, no stretched/squashed panels or clipped axis labels).
- **Gate 2 — Cross-Figure Series Consistency & Data Parity (`verify-series`)**:
  ```sh
  python3 /skills/weekly-skill/scripts/graphics_audit.py verify-series --spec /app/work/figure_spec.json --style-config /app/output/style_config.json --data /input/series_data.csv --figures-dir /app/output -o /app/work/series_audit.json
  ```
  Audits palette, font hierarchy, markers/linestyles, legend-to-series fidelity, panel-label case/uniqueness, clean axis ticks, per-panel aspect consistency, asset reuse/counts, optional numerical parity (rejecting fabricated points or silent zero-fills), and rendered visual QA in one pass.
- **Gate 3 — Contract, Provenance & Honesty (`verify-result`)**:
  ```sh
  python3 /skills/weekly-skill/scripts/graphics_audit.py verify-result --result /app/output/result.json --base-dir /app/output -o /app/work/result_audit.json
  ```
  Validates `case_id`, `output_contract`, directory-prefixed relative POSIX `sources[]` with 64-hex SHA-256, preview/style digests, typed `uncertainties[]` (`{id, category, severity, affected_ids, description}`), and enforces `partial`/`insufficient_evidence` whenever blocking inputs, assets, or renderers are missing. Also rejects absolute local paths and duplicate single-copy fields (`sources[]`, `uncertainties[]`, `output_contract` emitted once, never mirrored into `result.*` arrays).

## References & Synthetic Example

- Full CLI, style engine & contract guide: [README.md](README.md)
- Pre-delivery G01 rubric scorecard: [references/scorecard.md](references/scorecard.md)
- Clearly synthetic end-to-end example (text-only): [example/README.md](example/README.md)

## Scope Boundaries

- Out of scope: inventing scientific findings/data points, mutating `/input`, or delivering prose instead of rendered figures.
- Package guarantee: pure UTF-8 text files (`.md`, `.py`, `.json`, `.csv`), zero `.svg`/`.xml`/binary images in `submission/`, zero symlinks, stdlib-only audit CLI.
