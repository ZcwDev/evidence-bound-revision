# Pre-Delivery Scorecard — Scientific Figure Series Unification (G01)

Use this checklist before finalizing `/app/output/result.json`. Every blocking gate must pass; if a required input, asset, or renderer is unavailable, record a typed uncertainty and set `status` to `partial` or `insufficient_evidence`.

## 1. Assigned Objects & Asset Reuse
- [ ] Every case-assigned scientific object/stage is mapped in `style_config.json` (`asset_mapping`) to its approved source asset.
- [ ] All assigned assets appear in the generated figures at the exact required counts (`node_count == expected_node_count`).
- [ ] No unapproved or ad-hoc icon substitutes are introduced when a case asset was provided.

## 2. Series-Wide Visual Unification
- [ ] All existing, newly added, and replaced figures share one locked colorblind-safe palette (e.g., Okabe-Ito hex tokens) with consistent semantic role mapping.
- [ ] Typography is unified across the series (single font family, all axis/panel/legend labels `>= 10 pt`, no overlapping or clipped text).
- [ ] Line weights, arrow styles, icon proportions, and panel-label conventions match across every figure in the series.

## 3. Scientific Content Preservation & Exact Data Grounding
- [ ] Original scientific labels, layout orientation (`expected_orientation`), node counts, and preserved regions remain intact and unaltered.
- [ ] Every plotted series value matches the raw input dataset within numeric tolerance (`verify-data-grounding` passes with zero `fabricated_point` or `value_mismatch` violations).
- [ ] Missing, `NA`, `<LOD`, or sentinel raw values are never silently zero-filled or imputed.
- [ ] Units, sample sizes (`n`), legends, and error-bar definitions (`sd`, `se`, `ci95`, `iqr`, etc.) are explicitly declared and consistent with raw data.

## 4. Rendered Preview & Configuration Delivery
- [ ] Actual figure files are generated in `/app/output/` (editable `.svg`/`.pdf` plus rendered `.png` preview where required)—never prose-only suggestions.
- [ ] Every rendered `.png`/`.svg`/`.pdf` passes `inspect-figure` (non-zero bytes, valid headers/streams, non-blank pixels/drawables, acceptable resolution/DPI and aspect ratio, no border clipping).
- [ ] Reusable `style_config.json` (and `asset_mapping`) is saved in `/app/output/` so future figure additions/replacements can reuse it without manual restyling.

## 5. Result Contract, Portability & Honesty Gate
- [ ] `/app/output/result.json` contains `case_id` and every field required by the case `output_contract`.
- [ ] All `sources`, rendered preview `figures`/`artifacts`, and `style_config` paths are portable relative paths (no `/app/...`, `/Users/...`, or `..`) accompanied by valid 64-hex SHA-256 digests.
- [ ] `uncertainties` is a list of structured typed objects (`type`, `severity`, `description`).
- [ ] If any required raw input, asset, style rule, or renderer is missing, `status` is `partial` or `insufficient_evidence` (never `completed`), verified by `verify-result`.
