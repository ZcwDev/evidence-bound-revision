# Synthetic Walkthrough — 1-Pass Multi-Round Local Edit (Text-Only)

> Clearly synthetic example illustrating a 2-round surgical edit (`v0 -> v1 -> v2`) on a scientific SVG figure (`figure_v0.svg`) with zero collateral mutation, boundary awareness, and a single-pass non-blocking audit at the end.

## Step 1: Lock Byte-Exact Baseline (`v0`) & Apply Scope-Locked Edits (`v1`, `v2`)

1. Copy `/input/figure_v0.svg` byte-for-byte to `/app/output/figure_v0_backup.svg` (`SHA-256 == original`).
2. **Round 1 (`v1`)**: Copy `figure_v0_backup.svg` to `/app/output/figure_v1.svg`; update ONLY `text#fig_title`. Leave `viewBox`, `<defs>`, `<style>`, transforms, axes, curves, and legend untouched.
3. **Round 2 (`v2`)**: Copy `figure_v1.svg` to `/app/output/figure_v2.svg`; update ONLY `rect#legend_bg` (`width`) and `text#leg_opt_txt`. Check `x + width` against BOTH `viewBox` and `x_axis x2`; if a minor `+2 px` axis overhang occurs, keep `x` unchanged to honor scope and document the tradeoff in `local_edit_report.md` and `result.json` `uncertainties`.

## Step 2: Write Clean `version_manifest.json`, Report & `result.json`

Write `/app/output/version_manifest.json` with clean relative paths, `parent_version`, `parent_sha256`, `sha256`, `size_bytes`, `target_ids`, `unchanged_ids`, structured `change_records[]`, `boundary_checks`, and executable `rollback_commands`. Write `/app/output/local_edit_report.md` and `/app/output/result.json` honoring `/input/case.json`'s `output_contract` verbatim.

## Step 3: Run Single-Pass Non-Blocking Audit (At Most 1 Call)

```sh
python3 /skills/weekly-skill/scripts/local_edit_audit.py audit \
  --original /input/figure_v0.svg \
  --backup /app/output/figure_v0_backup.svg \
  --manifest /app/output/version_manifest.json \
  --result /app/output/result.json \
  --contract /input/case.json \
  --report /app/output/local_edit_report.md \
  -o /app/work/audit_report.json
```

Exits `0` by default with structured `ok`/`errors`/`warnings`/`metrics` JSON (pass `--strict` in CI/tests to exit `1` on errors).
