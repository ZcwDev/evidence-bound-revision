# Scientific Figure Series Asset Reuse & Style Unification (`r3-candidate`)

Reusable Skill package for **Bohrium 2026-12 Graphics Track — G01 (`challenge-c6011c12`, `ARMI:2612.000021v1`)**: guiding an AI agent to reuse assigned scientific assets and unify visual style across BOTH quantitative data plots and schematic/architecture/flowchart diagrams in a multi-figure series while preserving original scientific content, exact data parity, visual QA (`>= 300 DPI` PNG + editable SVG, zero clipping/overlap, 1:1 legend fidelity), and contract-friendly provenance.

## Harbor Runtime Contract

| Field | Contract |
|---|---|
| Entrypoint | `/app/submission/SKILL.md` (mounted at `/skills/weekly-skill`) |
| Inputs | `/input/case.json`, `task.md`, raw figures/assets/data tables, `environment/resources.yaml` |
| Workspace | `/app/work` (intermediate specs, audit JSONs, drafts) |
| Outputs | `/app/output/` (editable `.svg` + `>= 300 DPI` `.png` previews, reusable `style_config.json`, and `/app/output/result.json`) |
| Budget | 64 model requests, 900 s wall-clock, <= 16,384 tokens/response |
| Package Hygiene | <= 50 UTF-8 text files, <= 500 KB/file, <= 2 MB total, zero symlinks, no `.svg`/`.xml`/binaries/`__pycache__` inside `submission/` |

## Unified Series Style & Schematic Engine (`/skills/weekly-skill/scripts/series_style.py`)

Pure Python 3.9+ stdlib core (including direct editable SVG schematic generation) with optional `matplotlib` publication raster/vector rendering:
- `build_default_style_config(series_id, series_names, asset_mapping, panel_label_style, dpi)`: generates locked `style_config.json` (v3.0) unifying Okabe-Ito palette, `DejaVu Sans` typography hierarchy (`panel_label >= title >= axis_label >= tick_label >= 10 pt`), plot `series_styles`, AND schematic geometry tokens (`node_stroke_width`, `connector_stroke_width`, `corner_radius`, `arrow_head_length`, `arrow_head_width`, `node_spacing_x`, `node_spacing_y`, and Okabe-Ito `role_styles`).
- `build_schematic_svg(diagram_spec, style_cfg, out_svg=None, out_png=None)`: pure-stdlib deterministic SVG builder for schematic/flowchart/architecture panels with locked strokes, corner radii, arrow heads, node spacing, bold panel labels, and `>= 10 pt` non-overlapping text; optionally renders a matching `>= 300 DPI` PNG preview via Matplotlib patches.
- `compute_clean_axis_bounds(values, errors, unit)`: monotonic, non-clipped axis bounds and ticks (snapping percentage yields to clean `0–100%` `[0, 20, 40, 60, 80, 100]`).
- `build_legend_entries(series_names, style_cfg)`: 1:1 legend descriptors matching plotted `color`, `marker`, `linestyle`, and `linewidth`.
- `render_series_figure(spec, style_cfg, out_png, out_svg=None)` & `render_multipanel_figure(panels, style_cfg, out_png, out_svg=None)`: exports `>= 300 DPI` PNG and editable SVG (`svg.fonttype="none"`) with aligned bold panel labels, exact `Line2D` legend handles, preserved `NA` gaps, and self-contained captions.

## Single-Pass Non-Blocking Audit CLI (`/skills/weekly-skill/scripts/graphics_audit.py`)

Pure Python 3.9+ stdlib only. **Non-blocking by default** (`exit 0` with structured `ok`, `errors`, `warnings` JSON; pass `--strict` to exit `1` on audit errors; `2` on I/O/parse error). Run at most **1** unified call per case:

### Single-Pass: `audit-all` (Recommended)
```sh
python3 /skills/weekly-skill/scripts/graphics_audit.py audit-all \
  --result /app/output/result.json --style-config /app/output/style_config.json \
  --spec /app/work/figure_spec.json --figures-dir /app/output -o /app/work/audit_report.json
```
- Combines figure visual/SVG QA (deduplicating SVG `<image>` `href` + `xlink:href` references, flagging embedded aspect-ratio distortion `> 5%` or `preserveAspectRatio="none"`), cross-figure `series_style_tokens` consistency (font family, Okabe-Ito palette, uniform stroke widths), optional data parity, and `result.json` native `output_contract` + missing-asset honesty (`status: "partial"`) in ONE pass.

### Individual Gate Subcommands (`inspect-figure`, `verify-series`, `verify-result`)

### Gate 1: `inspect-figure`
```sh
python3 /skills/weekly-skill/scripts/graphics_audit.py inspect-figure \
  --path /app/output/fig1.png --min-dpi 300 -o /app/work/fig1_inspect.json
```
- **PNG**: Parses `IHDR`, `pHYs`, and `IDAT` via stdlib `zlib` scanline unfiltering to verify `DPI >= 300`, resolution, non-blank pixels, aspect ratio, and outer-border clipping.
- **SVG**: Parses XML via `xml.etree.ElementTree`, verifying dimensions/`viewBox`, drawables (`> 0`), `>= 10 pt` text (handling both `pt` and Matplotlib user-unit `px` scales), palette hexes, and text-overlap heuristics.
- **PDF**: Verifies `%PDF-`, `%%EOF`, `/MediaBox`, `/Type /Page` (`> 0`), and non-empty streams.

### Gate 2: `verify-series`
```sh
python3 /skills/weekly-skill/scripts/graphics_audit.py verify-series \
  --spec /app/work/figure_spec.json --style-config /app/output/style_config.json \
  --data /input/series_data.csv --figures-dir /app/output -o /app/work/series_audit.json
```
- Audits palette (including schematic `role_styles`), font family & size hierarchy (`>= 10 pt`), series `color`/`marker`/`linestyle`, schematic geometry tokens (`schematic_token_drift`), 1:1 legend fidelity, panel-label case/uniqueness, clean monotonic axis ticks, preserved `node_count`/`orientation`, approved `asset_mapping`/counts, optional raw-data numerical parity, and rendered visual QA.

### Gate 3: `verify-result`
```sh
python3 /skills/weekly-skill/scripts/graphics_audit.py verify-result \
  --result /app/output/result.json --base-dir /app/output -o /app/work/result_audit.json
```
- Contract-friendly validator honoring native `output_contract` fields: accepts `/input/...`, `/app/...`, and relative POSIX paths, plain-string or object `sources[]`/`uncertainties[]`, optional `sha256` (strictly verified when declared), and enforces the honesty gate (`partial`/`insufficient_evidence` whenever blocking gaps exist).

## Scope & Limitations

- Does not invent scientific findings, fabricate data points, or mutate `/input`.
- All files under `example/` are **clearly synthetic** text-only fixtures demonstrating the v3.0 schema without referencing any real test case.
