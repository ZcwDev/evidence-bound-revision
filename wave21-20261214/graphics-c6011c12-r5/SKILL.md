---
name: scientific-figure-series-unification
description: Reuse assigned scientific assets and unify visual style across an entire multi-figure series via shared series_style_tokens (Okabe-Ito CVD-safe palette, consistent typography >=8 pt ticks / >=12 pt titles & panel tags, uniform strokes/margins, exact embedded-asset aspect ratios, >=300 DPI PNG + editable SVG) with a fast single-pass non-blocking audit.
---

# Scientific Figure Series Asset Reuse & Style Unification (G01)

Operate directly on `/input/case.json`, `task.md`, `environment/resources.yaml`, and all raw figures, assets, and data under `/input`. Work in `/app/work` and deliver actual unified figures (editable `.svg` + `>= 300 DPI` `.png` previews), reusable `/app/output/style_config.json`, and `/app/output/result.json`. Never mutate `/input`, never fabricate missing assets or experimental data, and never substitute prose suggestions for rendered figures.

## Fast 1-Pass Workflow (Write Early, Audit Once)

1. **Inventory & Lock `series_style_tokens` (`style_config.json`).** Read `case_id`, `output_contract`, and `/input` files. Map every case-assigned object/stage in `asset_mapping` to its approved source asset, required count, and preserved layout orientation. Build ONE shared `style_config.json` via `/skills/weekly-skill/scripts/series_style.py` (`build_default_style_config`) reused across ALL existing, newly added, and replaced figures:
   - **Colorblind-safe palette**: locked Okabe-Ito hex mapping with identical `color`, `marker`, `linestyle`, and `linewidth` per condition/series across every panel, plus matching `role_styles` for schematics.
   - **Typography & panel tags**: single font family (`DejaVu Sans` / `Arial`), strict hierarchy (`panel_label >= title >= 12 pt`, `axis_label >= tick_label >= 8 pt`, default `>= 10 pt`), uniform bold panel tags (`a, b, c` or `A, B, C`) aligned cleanly with zero overlap.
   - **Strokes, margins & axes**: uniform `line_width`, `axis_linewidth`, `node_stroke_width`, `connector_stroke_width`, consistent margins, clean monotonic ticks (snap percentage yields to `0–100%`), 1:1 legend handles, and preserved `NA`/`<LOD` gaps.
2. **Asset-Fidelity Rendering & Reuse.**
   - **Schematics / motifs / micrographs**: use authorized image-gen/edit tools (per `environment/resources.yaml`) or `build_schematic_svg` from `series_style.py`. Preserve **exact aspect ratios** of every embedded raster/vector motif (`<= 5%` distortion, `preserveAspectRatio="xMidYMid meet"` — never `"none"`), zero clipped axes or colliding labels, and exact node counts/orientation. Reuse identical bytes/digests wherever a role recurs.
   - **Quantitative plots**: call `render_series_figure` / `render_multipanel_figure` in `series_style.py` to export `>= 300 DPI` `.png` + editable `.svg` (`svg.fonttype="none"`).
3. **Deliver Early & Honestly (Within 50% Budget).** Write all rendered figures, `style_config.json`, and `/app/output/result.json` (honoring `case_id` and native `output_contract` verbatim) within the first half of the budget. If any required asset, input, or renderer is missing, mark it honestly in `missing_assets`/`asset_mapping`/`uncertainties` and set `status: "partial"` (or `"insufficient_evidence"`) — never fabricate missing assets or report `"completed"`.
4. **Single-Pass Non-Blocking Audit (At Most 1 Call).** Run ONE unified audit at the end (pure Python 3.9+ stdlib; exits `0` by default so it never blocks delivery; pass `--strict` in CI/tests to exit `1` on errors):
   ```sh
   python3 /skills/weekly-skill/scripts/graphics_audit.py audit-all \
     --result /app/output/result.json --style-config /app/output/style_config.json \
     --spec /app/work/figure_spec.json --figures-dir /app/output -o /app/work/audit_report.json
   ```
   Verifies deduplicated SVG `<image>` placement counts (never double-counting `href` + `xlink:href`), embedded aspect-ratio distortion (`<= 5%`), cross-figure palette/font/stroke consistency, PNG DPI `>= 300`, optional data parity, and native `output_contract` + missing-asset honesty in ONE pass. Fix any flagged errors if budget remains and update `result.json`.

## Cross-Panel Layout, Readability & Data-Fidelity Guard

- **Identical canvas per series**: same figure width/height, panel grid order, and margins for every figure; panels showing the same quantity share identical axis limits, tick steps, and category order (never re-sort or re-bin).
- **Zero label overlap**: no text may intersect data marks, axes, or other labels — re-space/bump/tighten or shorten instead of clipping, hide stray borders, and give every axis a unit-bearing label with panel tags fixed to one corner.
- **Data fidelity**: plotted values, node/edge counts, condition names, units, and `NA`/`<LOD` gaps must match the source exactly (no smoothing, rounding drift, or invented points).

## References & Boundaries

- Full style engine & CLI reference: [README.md](README.md) | Rubric: [references/scorecard.md](references/scorecard.md) | Walkthrough: [example/README.md](example/README.md)
- Out of scope: fabricating scientific data/assets, mutating `/input`, or delivering prose instead of rendered figures.
- Package guarantee: pure UTF-8 text files (`.md`, `.py`, `.json`, `.csv`), zero `.svg`/`.png`/binaries/symlinks/`__pycache__` in `submission/`.
