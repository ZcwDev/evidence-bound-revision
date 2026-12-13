# Pre-Delivery Scorecard — Scientific Figure Series Unification (G01)

Verify every gate before finalizing `/app/output/result.json`. If any required input, asset, style rule, or renderer is unavailable, record the gap in `uncertainties` and set `status` to `partial` or `insufficient_evidence`.

## 1. Assigned Objects, Asset Reuse & Geometry Fidelity
- [ ] Every case-assigned scientific object/stage is mapped in `style_config.json` (`asset_mapping`) to its approved source asset.
- [ ] All assigned assets appear in generated figures at exact required counts (`node_count == expected_node_count`, `asset_counts == expected_asset_counts`), with SVG `<image>` references counted once per element (never double-counting `href` + `xlink:href`).
- [ ] Every embedded raster/vector motif or micrograph preserves its exact natural aspect ratio (`<= 5%` distortion, `preserveAspectRatio="xMidYMid meet"` — never `"none"`).
- [ ] Missing assets are never fabricated; they are declared honestly in `missing_assets`/`asset_mapping` and force `status: "partial"`.
- [ ] Newly added or replaced figures reuse the exact locked `series_style_tokens` (`style_config.json`) and `asset_mapping` without ad-hoc substitution.

## 2. Unified Plot + Schematic Visual System
- [ ] All data plots and schematic/architecture panels share one locked Okabe-Ito colorblind-safe palette (identical series `color`/`marker`/`linestyle` and matching schematic `role_styles` fill/stroke pairs).
- [ ] Schematic panels share identical `node_stroke_width`, `connector_stroke_width`, `corner_radius`, `arrow_head_length`/`width`, and `node_spacing_x`/`y` tokens across the entire series.
- [ ] Typography is unified (single font family, all text `>= 10 pt`, strict hierarchy `panel_label >= title >= axis_label >= tick_label >= 10 pt`).
- [ ] Panel labels use one consistent bold case convention (`a, b, c` or `A, B, C`), aligned cleanly with zero duplicates.
- [ ] Axis scales and ticks are strictly monotonic, clean, and non-clipped (`0–100%` for percentage yields—no awkward caps like `92`).
- [ ] Every legend entry matches its plotted series `color`, `marker`, and `linestyle` 1:1 with zero text/legend overlap.

## 3. Scientific Content Preservation & Data Parity
- [ ] Original scientific labels, layout orientation (`expected_orientation`), node counts, and preserved regions remain unaltered.
- [ ] Every plotted series point traces back to raw CSV/TSV/JSON within tolerance (`verify-series` reports zero `fabricated_point` or `value_mismatch`).
- [ ] Missing, `NA`, `<LOD`, or sentinel values are preserved as gaps—never silently zero-filled or imputed.
- [ ] Units, sample sizes (`n`), self-contained captions, and explicit error-bar definitions (`sd`, `se`, `ci95`, `iqr`) are declared and consistent across shared metrics.

## 4. Rendered Deliverables & Visual QA
- [ ] Actual figure files are generated in `/app/output/` (editable `.svg` plus `>= 300 DPI` `.png` preview where required)—never prose-only suggestions.
- [ ] Every rendered `.png`/`.svg`/`.pdf` passes `inspect-figure --min-dpi 300` (non-zero bytes, valid headers/streams, non-blank pixels/drawables, `DPI >= 300`, clean aspect ratio, zero outer-border clipping or colliding SVG text).
- [ ] Reusable `style_config.json` is saved in `/app/output/`.

## 5. Native Output Contract & Honesty Gate
- [ ] `/app/output/result.json` preserves `case_id` and every field required by the case's native `output_contract` verbatim.
- [ ] All referenced paths are valid POSIX paths (`/input/...`, `/app/...`, or relative POSIX) with zero `..` traversal or backslashes; any declared `sha256` digest matches the file on disk.
- [ ] If any required raw input, asset, style rule, or renderer is missing, `status` is `partial` or `insufficient_evidence` (never `completed`), verified by `verify-result`.
