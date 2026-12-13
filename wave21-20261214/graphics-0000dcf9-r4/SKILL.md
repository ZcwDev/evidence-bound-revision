---
name: local-edit-version-protection
description: Perform surgical local edits on scientific figures (SVG, plotting scripts, or raster PNG) while strictly protecting untouched regions, canvas geometry, and scientific data, backed by immutable baseline snapshots, continuous version chains, and deterministic isolation diffs.
---

# Scientific Figure Local Edit & Continuous Version Protection (G03)

Operate directly on `/input/case.json`, `task.md`, `environment/resources.yaml`, and input figure/script assets under `/input`. Work in `/app/work` and deliver actual edited figure artifacts, immutable version snapshots, a verified version/rollback manifest, and `/app/output/result.json`. Never mutate `/input`, never overwrite the baseline in place, and never alter pixels, DOM nodes, or data outside the declared target edit scope. Use portable relative references (`/app/...`, `/input/...`) in artifacts; never write absolute host paths (e.g. `/home/...`, `C:\...`). Emit exactly one compact `result.json` (no duplicate copies).

## Surgical Local-Edit & Version-Protection Workflow

1. **Contract Extraction, Immutable Baseline Lock (`v0`) & SHA-256 Byte Lock.** Read `case_id`, native `output_contract` (preserve verbatim), target edit instructions, and any multi-round edit sequence (`v0 -> v1 -> v2 ...`). Immediately archive an immutable `v0` baseline copy in `/app/work/versions/` (or the contract's version directory) with a byte-exact copy (`cp -p`; preserve bytes, not a re-render). Compute and record the `v0` SHA-256 digest (`sha256sum` / Python `hashlib`) and canvas geometry (`width`, `height`, `viewBox`, DPI) before touching anything. Store `baseline_sha256` in the version manifest and `result.json`.
2. **Explicit Edit-Scope Declaration & Geometry Guard.** Before editing, map every requested change to a bounded, verifiable scope, and record the canvas geometry guard:
   - **SVG / Vector**: exact target element `id`s (`--allow-id` / `--allow-id-prefix`) or coordinate boxes (`--allow-bbox x,y,w,h`).
   - **Script Source (Python/Matplotlib/R)**: exact target function/symbol (`--allow-symbol`) or 1-indexed line span (`--allow-lines start:end`).
   - **Raster (PNG)**: exact pixel bounding box (`--allow-bbox x,y,w,h`) in native image coordinates.
   - **Guard**: assert no geometry overhang (all painted elements inside `viewBox`/canvas bounds), no axis tick/label/legend overhang beyond declared margins, and no placeholder text (`TODO`, `Lorem`, `XXX`, `N/A`) introduced or left in the edited scope.
3. **Modality-Specific Surgical Editing (Zero Collateral Drift).**
   - **SVG**: Patch only target DOM nodes; preserve root `width`, `height`, `viewBox`, aspect ratio, untouched panels, axes, ticks, legends, font families, colors, and data paths verbatim. Keep text editable (`svg.fonttype = "none"`); verify well-formed XML.
   - **Plotting Script**: Modify only the declared target panel/annotation block; freeze data loading, statistical transforms, random seeds, `figsize`, margins, DPI, and sibling panels so re-rendering reproduces untouched regions identically.
   - **Raster PNG**: Apply edits strictly through a hard pixel mask inside `--allow-bbox`; copy all outside pixels verbatim from the parent version; preserve exact pixel dimensions, aspect ratio, color mode, and `pHYs` DPI (no global resampling or lossy re-encoding).
   - **Guard check**: After editing, run the geometry-boundary / axis-overhang / placeholder-text guard. Fix in-scope overhangs cleanly; if impossible without out-of-scope edits, emit `status: "partial"` or `"blocked"` with exact pixel coordinates (`x,y,w,h`) for every detected overhang/placeholder.
4. **Continuous Multi-Round Version Chain & Rollback Integrity.** For every edit round `v_k` (`v1`, `v2`, ...), archive a new immutable artifact (never overwrite `v0` or `v_{k-1}`), link `parent_version: "v_{k-1}"`, record SHA-256 + per-edit changelog (`target_ids`/`target_bboxes`, rationale), verify the `v0` byte-exact SHA-256 lock still matches the original input, and confirm rollback to any earlier version restores its exact SHA-256 bytes. Record guard metrics (boundary/overhang/placeholder) in the manifest.
5. **Scientific Fidelity & Honesty Gate.** Never silently alter untouched experimental data, error bars, scale bars, or units. If the target region is ambiguous, a raster-only figure lacks editable source required for a structural/data change, the geometry guard fails without a clean in-scope fix, or the requested edit would falsify scientific data, do not fabricate: emit `status: "partial"` or `"blocked"` with explicit rationale and exact pixel coordinates in the single compact `/app/output/result.json`.

## Deterministic Audit CLI (`/skills/weekly-skill/scripts/local_edit_audit.py`)

Pure Python 3.9+ stdlib CLI (non-blocking by default: exits `0` with structured `errors`/`warnings`/`metrics` JSON; pass `--strict` in CI/tests to exit `1` on errors):

- **Archive Immutable Snapshot (`snapshot`)**:
  ```sh
  python3 /skills/weekly-skill/scripts/local_edit_audit.py snapshot --source /input/fig.svg --store-dir /app/work/versions --version v0 --baseline --manifest /app/work/versions/version_manifest.json
  ```
- **Verify Surgical Isolation (`diff-svg` / `diff-raster` / `diff-script`)**:
  ```sh
  python3 /skills/weekly-skill/scripts/local_edit_audit.py diff-svg --baseline /app/work/versions/v0_fig.svg --edited /app/output/fig_v1.svg --allow-id panel_b_title -o /app/work/svg_diff.json
  python3 /skills/weekly-skill/scripts/local_edit_audit.py diff-raster --baseline /app/work/versions/v0_fig.png --edited /app/output/fig_v1.png --allow-bbox 120,40,200,80 -o /app/work/raster_diff.json
  python3 /skills/weekly-skill/scripts/local_edit_audit.py diff-script --baseline /app/work/versions/v0_plot.py --edited /app/output/plot_v1.py --allow-symbol draw_panel_b -o /app/work/script_diff.json
  ```
  Hard-flags collateral edits outside allowed IDs/bboxes/symbols, in-place baseline overwrites, canvas/viewBox/DPI drift, geometry overhang, placeholder text, and broken XML/PNG/Python syntax.
- **Verify Version Chain, Rollback & Contract (`verify-versions` / `verify-result`)**:
  ```sh
  python3 /skills/weekly-skill/scripts/local_edit_audit.py verify-versions --manifest /app/work/versions/version_manifest.json --original /input/fig.svg --rollback-target v0 -o /app/work/versions_audit.json
  python3 /skills/weekly-skill/scripts/local_edit_audit.py verify-result --result /app/output/result.json --contract /input/case.json -o /app/work/result_audit.json
  ```
  Honors native `output_contract` verbatim, accepts `/input/...` and `/app/...` paths, plain-string or object `sources`/`uncertainties`, optional `sha256`, byte-exact `v0` lock, geometry guard metrics, and relative-path integrity. Emit a single compact `result.json`; reject duplicate copies and absolute host paths.

## References & Package Boundaries

- Full workflow & CLI reference: [README.md](README.md) | Pre-delivery G03 scorecard: [references/scorecard.md](references/scorecard.md) | Synthetic walkthrough: [example/README.md](example/README.md)
- Out of scope: mutating `/input`, overwriting baseline snapshots in place, fabricating unrequested data changes, or delivering advice instead of actual edited artifacts.
- Package guarantee: pure UTF-8 text files (`.md`, `.py`, `.json`, `.txt`, `.csv`), zero `.svg`/`.xml`/`.png`/binaries/symlinks/`__pycache__` in `submission/`.
- Mandatory submission docs: place `SUBMISSION.md` at package root with three titled sections (`好任务` / `好作品` / `好效果`), plus `GITHUB_URL.txt` whose first line is the public GitHub URL (optional second line: relative path of this work); never include credentials, tokens, or API keys.
- Per-round evidence: write a before/after comparison and concise change record (`.md`/`.json`/`.csv`) under `/app/output`; confirm the selected base version matches the case-specified version, inherits all prior confirmed edits, and that `result.json` includes `case_id` plus every mandatory `output_contract` field.
- Submission package is text-only; generated binary outputs under `/app/output` are allowed, but `.png`/`.pdf`/`.docx` and other binaries must not be placed in the submission package.
