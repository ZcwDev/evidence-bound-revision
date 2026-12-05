# Scientific Figure Series Asset Reuse & Style Unification (`r1-candidate`)

Reusable Skill package for **Bohrium 2026-12 Graphics Track — G01 (`challenge-c6011c12`, `ARMI:2612.000021v1`)**: guiding an AI agent to reuse assigned scientific assets and unify visual style across a multi-figure series while preserving original scientific content, exact data grounding, and reproducible visual verification.

## Harbor Runtime Contract

| Field | Contract |
|---|---|
| Entrypoint | `/app/submission/SKILL.md` (mounted at `/skills/weekly-skill`) |
| Inputs | `/input/case.json`, `task.md`, raw figures/assets/data tables, `environment/resources.yaml` |
| Workspace | `/app/work` (intermediate specs, audit JSONs, drafts) |
| Outputs | `/app/output/` (unified `.svg` + `.png`/`.pdf` previews, reusable `style_config.json` / `asset_mapping`, and `/app/output/result.json`) |
| Budget | 64 model requests, 900 s wall-clock, <= 16,384 tokens/response |
| Package Hygiene | <= 50 UTF-8 text files, <= 500 KB/file, <= 2 MB total, zero symlinks, no `.svg`/`.xml` inside `submission/` |

## Workflow Summary

1. **Non-Destructive Inventory & Asset Crosswalk**: Hash all raw inputs under `/input` (SHA-256) and map each scientific object/stage to its approved asset, required count, and preserved layout orientation.
2. **Single-Source Reusable Style System**: Lock `/app/output/style_config.json` with a colorblind-safe palette (e.g., Okabe-Ito), unified font family (`>= 10 pt` legible labels), stroke/arrow hierarchy, and explicit `asset_mapping` so newly added or replaced figures inherit identical styling.
3. **Publication-Grade Rendering**: Produce editable vector figures (`.svg`/`.pdf`) and high-DPI raster previews (`.png`, `>= 300 DPI` when print-targeted) using authorized image-generation/editing tools or deterministic `matplotlib`/Pillow/SVG-to-PNG pipelines.
4. **Visual & Data-Grounding Audit**: Run `scripts/graphics_audit.py` (at most 3 invocations per case) to verify non-blank renders, DPI/resolution/aspect ratio, legible typography, zero fabricated points, zero silent zero-fills of missing/`NA`/`<LOD` values, explicit error-bar definitions, and series-wide palette/font/asset consistency.
5. **Honest Portable Delivery**: Write `/app/output/result.json` with `case_id`, all `output_contract` fields, portable relative `sources` and preview artifact paths with SHA-256 digests, and structured typed `uncertainties`. If required inputs, assets, style rules, or renderers are missing, set `status` to `partial` or `insufficient_evidence`—never `completed`.

## Audit CLI (`scripts/graphics_audit.py`)

Pure Python 3.9+ standard library only (zero third-party dependencies). Exit codes: `0` (pass), `1` (audit violation), `2` (I/O or parse error).

### 1. `inspect-figure`
```sh
python3 /skills/weekly-skill/scripts/graphics_audit.py inspect-figure \
  --path /app/output/fig1.png --min-width 800 --min-height 400 --min-dpi 150 \
  -o /app/work/fig1_inspect.json
```
- **PNG**: Parses `IHDR`, `pHYs`, and `IDAT` via stdlib `zlib` with full PNG scanline unfiltering (`None`, `Sub`, `Up`, `Average`, `Paeth`) to verify non-blank pixel content, resolution, DPI, aspect ratio, and outer-border clipping heuristics.
- **SVG**: Parses XML via `xml.etree.ElementTree`, checks `width`/`height`/`viewBox`, drawable element count (`> 0`), explicit `<text>` font sizes (`>= 10 pt`), and hex palette extraction.
- **PDF**: Verifies `%PDF-` header, `%%EOF` trailer, `/MediaBox` geometry, `/Type /Page` count (`> 0`), and non-empty content streams.

### 2. `verify-data-grounding`
```sh
python3 /skills/weekly-skill/scripts/graphics_audit.py verify-data-grounding \
  --spec /app/work/figure_spec.json --data /input/series_data.csv \
  --style-config /app/output/style_config.json -o /app/work/grounding_audit.json
```
- Checks plotted series values against raw CSV/TSV/JSON data within `--tol`.
- Rejects fabricated keys/points, silent zero-fills or imputations of missing/`NA`/`<LOD`/sentinel cells, unit mismatches, sample-size (`n`) mismatches, and ambiguous/missing error-bar definitions (`sd`, `se`, `sem`, `ci95`, `iqr`, etc.).
- When `figures` and `style_config` are supplied, also checks preserved `node_count`, `orientation`, approved `asset_mapping`, and series-wide palette/font consistency.

### 3. `verify-result`
```sh
python3 /skills/weekly-skill/scripts/graphics_audit.py verify-result \
  --result /app/output/result.json --base-dir /app/output -o /app/work/result_audit.json
```
- Validates `case_id`, `status`, portable relative `sources` with 64-hex SHA-256 digests, rendered preview references, reusable `style_config` reference, and structured typed `uncertainties`.
- Enforces the honesty gate: rejects `status="completed"` whenever `missing_inputs`, `missing_assets`, or blocking uncertainties are present.

## Scope & Limitations

- Does not invent scientific findings, fabricate ungrounded data points, or mutate `/input`.
- Pixel-level clipping/overlap heuristics complement, rather than replace, visual inspection of rendered PNG previews.
- All files under `example/` are **clearly synthetic** and exist solely to demonstrate schema structure without referencing any real test case.
