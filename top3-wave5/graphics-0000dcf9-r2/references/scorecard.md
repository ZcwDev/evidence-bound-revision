# Pre-Delivery Scorecard — G03 r2 Local Edit & Continuous Version Protection

Use this checklist before finalizing any local-edit figure delivery.

## 1. Byte-Exact Baseline & Clean Continuous Version Lineage
- [ ] Original `/input` figure/script was NEVER modified or overwritten in place.
- [ ] Immutable `v0` backup matches original byte-for-byte (`backup_sha256 == original_sha256`).
- [ ] Every round (`v0 -> v1 -> v2 ...`) is archived as a distinct file with `parent_version`, `parent_sha256`, `sha256`, `size_bytes`, `target_ids`, `unchanged_ids`, structured `change_records[]`, and executable `rollback_command` / `rollback_commands`.
- [ ] `version_manifest.json` uses clean relative/contract paths and omits internal scaffolding noise (`work_snapshot_path`, `verified_via`, empty arrays).

## 2. Surgical Edit Isolation (Zero Collateral Mutation)
- [ ] **SVG**: `non_target_preserved == true` (canonical XML/attribute SHA-256 over `<defs>`, `<style>`, transforms, sibling panels, axes, ticks, and data paths is identical), `collateral_change_count == 0`, exact `width`/`height`/`viewBox`/aspect ratio preserved, well-formed XML.
- [ ] **Raster PNG**: `changed_outside_pixels == 0`, exact pixel dimensions and `pHYs` DPI preserved.
- [ ] **Script**: `collateral_symbols == []` and `collateral_line_count == 0`, valid Python syntax.

## 3. Geometry / Layout Boundary Awareness & Zero Placeholders
- [ ] Every modified box/label checked against BOTH `viewBox` AND plot/axis bounds (e.g., `x_axis x2`, curve/axis clearances).
- [ ] Any minor axis overhang or font-metrics uncertainty is documented honestly in the report, `boundary_checks`, and `result.json` `uncertainties` without shifting untouched coordinates out of scope.
- [ ] Zero leftover placeholders/typos (`TODO`, `TBD`, `FIXME`, `PLACEHOLDER`, `{{...}}`) in SVGs, report, or `result.json`.

## 4. Native Output Contract & Honesty Gate
- [ ] `result.json` preserves all native `output_contract` keys and types verbatim; all declared outputs exist and match optional `sha256`.
- [ ] Ambiguous scope, missing assets, or raster-only limits honestly emit `status: "partial"` or `"blocked"` with explicit rationale.
- [ ] Single-pass `local_edit_audit.py audit` reports `ok: true` and `error_count: 0`.
