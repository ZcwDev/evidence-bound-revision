# Scientific Figure Series Asset Reuse & Style Unification (`r2-candidate`)

Reusable Skill package for **Bohrium 2026-12 Graphics Track — G01 (`challenge-c6011c12`, `ARMI:2612.000021v1`)**: guiding an AI agent to reuse assigned scientific assets and unify visual style across a multi-figure series while preserving original scientific content, exact data parity, visual QA (`>= 300 DPI`, zero clipping/overlap, 1:1 legend fidelity), and honest portable provenance.

## Harbor Runtime Contract

| Field | Contract |
|---|---|
| Entrypoint | `/app/submission/SKILL.md` (mounted at `/skills/weekly-skill`) |
| Inputs | `/input/case.json`, `task.md`, raw figures/assets/data tables, `environment/resources.yaml` |
| Workspace | `/app/work` (intermediate specs, audit JSONs, drafts) |
| Outputs | `/app/output/` (editable `.svg` + `>= 300 DPI` `.png` previews, reusable `style_config.json`, and `/app/output/result.json`) |
| Budget | 64 model requests, 900 s wall-clock, <= 16,384 tokens/response |
| Package Hygiene | <= 50 UTF-8 text files, <= 500 KB/file, <= 2 MB total, zero symlinks, no `.svg`/`.xml`/binary images inside `submission/` |

## Reusable Series Style Engine (`scripts/series_style.py`)

Pure Python 3.9+ stdlib core with graceful optional `matplotlib` rendering hooks:
- `build_default_style_config(series_id, series_names, asset_mapping, panel_label_style, dpi)`: generates a locked `style_config.json` with Okabe-Ito colorblind-safe palette, `DejaVu Sans` typography hierarchy (`panel_label >= title >= axis_label >= tick_label >= 10 pt`), consistent marker/linestyle/linewidth tokens, and `asset_mapping`.
- `compute_clean_axis_bounds(values, errors, unit)`: computes monotonic, non-clipped axis limits and major ticks (snapping percentage yields to clean `0–100%` `[0, 20, 40, 60, 80, 100]` instead of truncated caps like `92`).
- `build_legend_entries(series_names, style_cfg)`: generates legend descriptors guaranteed to match plotted `color`, `marker`, `linestyle`, and `linewidth`.
- `render_series_figure(spec, style_cfg, out_png, out_svg=None)`: exports publication-grade `>= 300 DPI` PNG and editable SVG with aligned panel labels, exact `Line2D` legend handles, preserved missing/`NA` gaps, and self-contained captions.

## 3-Gate Audit CLI (`scripts/graphics_audit.py`)

Pure Python 3.9+ standard library only (graceful optional Pillow DPI fallback). Exit codes: `0` (pass), `1` (audit violation), `2` (I/O or parse error). Invoke at most **3 times per case**.

### Gate 1: `inspect-figure`
```sh
python3 /skills/weekly-skill/scripts/graphics_audit.py inspect-figure \
  --path /app/output/fig1.png --min-dpi 300 -o /app/work/fig1_inspect.json
```
- **PNG**: Parses `IHDR`, `pHYs`, and `IDAT` via stdlib `zlib` with full scanline unfiltering (`None`, `Sub`, `Up`, `Average`, `Paeth`) to verify `DPI >= 300`, resolution, non-blank pixel variance, aspect ratio, and outer-border clipping (`--strict-clipping`).
- **SVG**: Parses XML via `xml.etree.ElementTree`, verifying dimensions/`viewBox`, drawable count (`> 0`), `<text>` font sizes (`>= 10 pt`), hex palette, and colliding text-node overlap heuristics.
- **PDF**: Verifies `%PDF-` header, `%%EOF` trailer, `/MediaBox`, `/Type /Page` (`> 0`), and non-empty streams.

### Gate 2: `verify-series`
```sh
python3 /skills/weekly-skill/scripts/graphics_audit.py verify-series \
  --spec /app/work/figure_spec.json --style-config /app/output/style_config.json \
  --data /input/series_data.csv --figures-dir /app/output -o /app/work/series_audit.json
```
- Audits cross-figure series consistency: locked palette, font family & size hierarchy (`>= 10 pt`), per-series `color`/`marker`/`linestyle` tokens, 1:1 legend-to-series fidelity, panel-label case/uniqueness, clean monotonic axis ticks (catching clipped data or truncated percentage caps), preserved `node_count`/`orientation`, approved `asset_mapping`/counts, and cross-series unit consistency.
- When `--data` is supplied, verifies numerical parity for every plotted point against raw CSV/TSV/JSON (rejecting `fabricated_point`, `silent_zero_fill`, `imputed_missing_value`, `value_mismatch`, `unit_mismatch`, `sample_size_mismatch`, and `ambiguous_error_bar`).
- When `--figures-dir` is supplied, runs visual QA (`DPI >= 300`, non-blank, clipping, aspect ratio) on every referenced rendered figure.

### Gate 3: `verify-result`
```sh
python3 /skills/weekly-skill/scripts/graphics_audit.py verify-result \
  --result /app/output/result.json --base-dir /app/output -o /app/work/result_audit.json
```
- Validates `case_id`, `status`, optional `--require-fields`, directory-prefixed relative POSIX `sources[]` (e.g. `inputs/case.json`) with verified 64-hex SHA-256 digests, rendered preview references, reusable `style_config` reference, and structured typed `uncertainties[]` (`{id, category, severity, affected_ids, description}`).
- Enforces the honesty gate: rejects `status="completed"` whenever `missing_inputs`, `missing_assets`, or blocking uncertainties exist.

## Scope & Limitations

- Does not invent scientific findings, fabricate data points, or mutate `/input`.
- Automated pixel/SVG checks complement visual inspection of rendered previews.
- All files under `example/` are **clearly synthetic** text-only fixtures demonstrating the schema without referencing any real test case.
