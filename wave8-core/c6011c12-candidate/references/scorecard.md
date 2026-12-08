# Pre-Delivery Scorecard — Scientific Figure Series Unification (G01)

Verify every blocking gate before finalizing `/app/output/result.json`. If any required input, asset, style rule, or renderer is unavailable, record a structured typed uncertainty (`{id, category, severity, affected_ids, description}`) and set `status` to `partial` or `insufficient_evidence`.

## 1. Assigned Objects & Asset Reuse
- [ ] Every case-assigned scientific object/stage is mapped in `style_config.json` (`asset_mapping`) to its approved source asset.
- [ ] All assigned assets appear in generated figures at exact required counts (`node_count == expected_node_count`, `asset_counts == expected_asset_counts`).
- [ ] Newly added or replaced figures reuse the exact locked `style_config.json` and `asset_mapping` without ad-hoc icon substitution.

## 2. Series-Wide Visual Unification & Publication Polish
- [ ] All figures share one locked Okabe-Ito colorblind-safe palette with identical semantic color/marker/linestyle tokens per series.
- [ ] Typography is unified (single font family, all text `>= 10 pt`, strict hierarchy `panel_label >= title >= axis_label >= tick_label >= 10 pt`).
- [ ] Panel labels use one consistent case convention across the series (`a, b, c` or `A, B, C`), aligned cleanly to axes with zero duplicates.
- [ ] Axis scales and ticks are strictly monotonic, clean, and non-clipped (e.g. `0–100%` for percentage yields—no awkward truncated upper caps like `92`).
- [ ] Every legend entry matches its plotted series `color`, `marker`, and `linestyle` 1:1 with zero text/legend overlap.

## 3. Scientific Content Preservation & Data Parity
- [ ] Original scientific labels, layout orientation (`expected_orientation`), node counts, and preserved regions remain unaltered.
- [ ] Every plotted series point traces back to raw CSV/TSV/JSON within tolerance (`verify-series` passes with zero `fabricated_point` or `value_mismatch`).
- [ ] Missing, `NA`, `<LOD`, or sentinel values are preserved as gaps—never silently zero-filled or imputed.
- [ ] Units, sample sizes (`n`), self-contained captions, and explicit error-bar definitions (`sd`, `se`, `ci95`, `iqr`) are declared and consistent across shared metrics.

## 4. Rendered Deliverables & Visual QA
- [ ] Actual figure files are generated in `/app/output/` (editable `.svg` plus `>= 300 DPI` `.png` preview where required)—never prose-only suggestions.
- [ ] Every rendered `.png`/`.svg`/`.pdf` passes `inspect-figure --min-dpi 300` (non-zero bytes, valid headers/streams, non-blank pixels/drawables, `DPI >= 300`, clean aspect ratio, no outer-border clipping or colliding SVG text).
- [ ] Reusable `style_config.json` is saved in `/app/output/` with its SHA-256 recorded in `result.json`.

## 5. Result Contract, Portable Provenance & Honesty Gate
- [ ] `/app/output/result.json` contains `case_id` and every field required by `output_contract`.
- [ ] Every `sources[]` entry uses a directory-prefixed relative POSIX path (e.g. `inputs/case.json`, forward slashes only, no `/app/...`, no `..`, no bare filenames) with a verified 64-hex SHA-256 digest.
- [ ] `uncertainties[]` contains structured typed objects `{id, category, severity, affected_ids, description}`.
- [ ] If any required raw input, asset, style rule, or renderer is missing, `status` is `partial` or `insufficient_evidence` (never `completed`), verified by `verify-result`.
