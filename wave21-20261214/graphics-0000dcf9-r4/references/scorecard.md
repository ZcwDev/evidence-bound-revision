# Pre-Delivery Scorecard — G03 Local Edit & Continuous Version Protection

Use this checklist before finalizing any local-edit figure delivery.

## 1. Immutable Baseline & Continuous Version Chain
- [ ] Original `/input` figure/script was NEVER modified or overwritten in place.
- [ ] Baseline `v0` snapshot archived before the first edit with verified SHA-256 and canvas geometry (`width`, `height`, `viewBox`, DPI).
- [ ] Every sequential round (`v1`, `v2`, ...) archived as a distinct immutable file with `parent_version`, SHA-256, target scope (`target_ids`/`target_bboxes`), and changelog.
- [ ] Rollback to `v0` or any intermediate `v_k` verified via `verify-versions --rollback-target <ver>`.

## 2. Surgical Edit Isolation (Zero Collateral Drift)
- [ ] **SVG**: `diff-svg` reports `collateral_change_count == 0`, exact `width`/`height`/`viewBox`/aspect ratio preserved, well-formed XML, and untouched panels/axes/legends/fonts/colors/data paths unchanged.
- [ ] **Raster PNG**: `diff-raster` reports `changed_outside_pixels == 0`, exact pixel dimensions and `pHYs` DPI preserved, and pixels inside `--allow-bbox` updated as requested.
- [ ] **Script**: `diff-script` reports `collateral_symbols == []` and `collateral_line_count == 0`, valid Python syntax, and untouched data-loading/statistics/sibling-panel functions preserved.

## 3. Scientific Fidelity & Honesty Gate
- [ ] No unrequested edits to experimental data points, error bars, scale bars, p-values, or axis units.
- [ ] Ambiguous target region, raster-only editability limits, or data-corrupting requests are honestly reported with `status: "partial"` or `"blocked"` and clear rationale.

## 4. Native Output Contract Compliance
- [ ] `result.json` preserves all native `output_contract` keys and types verbatim.
- [ ] All declared output paths exist and match their optional `sha256` digests (`verify-result` passes).
