---
name: local-edit-version-protection
description: Perform scope-locked surgical local edits on scientific figures (SVG, plotting scripts, or PNG) with byte-exact baseline backups, continuous version lineage, geometry boundary analysis, and a single-pass non-blocking audit.
---

# Scientific Figure Local Edit & Continuous Version Protection (G03)

Read `/input/case.json`, `task.md`, `environment/resources.yaml`, and input assets under `/input`. Deliver all required edited artifacts, byte-exact `v0` backup, clean `version_manifest.json`, report, and `/app/output/result.json` honoring the native `output_contract` verbatim. Never mutate `/input` or overwrite any version in place.

## Fast 1-Pass Surgical Workflow

1. **Lock Byte-Exact Baseline (`v0`).** Before editing, copy the original asset byte-for-byte to the contract's `v0` backup path (`SHA-256 == original`) and record `width`, `height`, `viewBox`/DPI, and `size_bytes`.
2. **Scope-Locked Surgical Edit (Zero Collateral Mutation).**
   - **SVG**: Patch ONLY explicitly requested element IDs/regions; keep root `width`/`height`/`viewBox`, `<defs>`, `<style>`, transforms, sibling panels, axes, ticks, fonts, colors, and data paths byte-identical (verified by canonical non-target XML/attribute SHA-256). Keep text editable and XML well-formed.
   - **Script / Raster PNG**: Modify only the declared function/line span or hard pixel `--allow-bbox`; preserve untouched code, seeds, dimensions, aspect ratio, and `pHYs` DPI verbatim.
3. **Geometry & Layout Boundary Check (No Scope Creep).** Check every edited box/label against BOTH `viewBox` and plot/axis bounds (e.g., `x_axis x2`, vertical curve/axis clearances). If a requested edit causes a minor axis overhang (e.g., `+2 px`) or font-metric uncertainty, do **not** shift untouched coordinates out of scope — document the exact pixel geometry and tradeoff honestly in the report, `boundary_checks`, and `result.json` `uncertainties`.
4. **Clean Continuous Version Lineage (`v0 -> v1 -> v2 ...`).** Archive each round as an immutable file and write a clean, self-contained `version_manifest.json` using relative/contract paths with `version`, `parent_version`, `parent_sha256`, `sha256`, `size_bytes`, `target_ids`, `unchanged_ids`, structured `change_records[]`, and executable `rollback_command` / `rollback_commands`. Omit internal scaffolding noise (`work_snapshot_path`, `verified_via`, empty arrays, absolute temp paths).
5. **Honesty & Placeholder Gate.** Ensure zero leftover placeholders/typos (`TODO`, `TBD`, `FIXME`, `PLACEHOLDER`, `{{...}}`). If target scope is ambiguous, assets are missing, or a raster-only figure lacks editable source, never fabricate: emit `status: "partial"` or `"blocked"` with explicit rationale in `result.json`.

## Single-Pass Non-Blocking Audit (`/skills/weekly-skill/scripts/local_edit_audit.py`)

Write all deliverables + `result.json` first, then run **at most 1** single non-blocking audit call at the end (exits `0` by default; pass `--strict` in CI/tests to exit `1` on errors):

```sh
python3 /skills/weekly-skill/scripts/local_edit_audit.py audit \
  --original /input/figure_v0.svg \
  --backup /app/output/figure_v0_backup.svg \
  --manifest /app/output/version_manifest.json \
  --result /app/output/result.json \
  --contract /input/case.json \
  --report /app/output/local_edit_report.md
```

Verifies in one pass: backup SHA-256 identity, continuous `v0 -> v1 -> v2` lineage (`sha256`, `parent_sha256`, `size_bytes`), executable rollback records, canonical non-target SVG XML/attribute hash preservation, geometry/axis boundary checks, zero placeholders, and `result.json` contract/honesty compliance. Individual subcommands (`snapshot`, `diff-svg`, `diff-raster`, `diff-script`, `verify-versions`, `verify-result`) remain available when needed.

## References & Package Boundaries

- CLI & schema details: [README.md](README.md) | Scorecard: [references/scorecard.md](references/scorecard.md) | Synthetic walkthrough: [example/README.md](example/README.md)
- Pure UTF-8 text files only in `submission/` (no `__pycache__`, `GITHUB_URL.txt`, `.svg`, `.png`, binaries, or symlinks).
