---
name: fluorescence-microscopy-panel-scalebar
description: Compose publication-grade multi-channel fluorescence microscopy figure panels with exact physical scale bars (bar_px = bar_um / um_per_px), colorblind-safe pseudocolor LUTs, strict cross-group linear contrast parity, synchronized merge/inset ROI zoom boxes, editable SVG, and >=300 DPI lossless PNG/TIFF.
---

# Fluorescence Microscopy Multi-Channel Panels & Scale Bars (S03)

## START HERE — run the generator, then audit

The platform grades **actually generated artifacts**, not audit reports. For every case, first run the one-shot generator (it reads `/input/case.json`, honours `output_contract.required_files` / `required_fields`, and never leaves the output directory without a `result.json`):

```sh
python3 /skills/weekly-skill/scripts/generate_microscopy_figure.py --case /input/case.json --output-dir /app/output
```

Writes figure.png (byte-exact panel pixels), figure.svg (editable), figure.pdf, panel_spec.json and a contract-complete result.json in one pass; refuses with `status: insufficient_evidence` (exit 2, still writing result.json with every required field) when `um_per_px`, a frame, or an inset scale-bar length is missing. Public example: `example/run_example.sh`.

Then run the three audit gates below with `--strict` on the written files; if a gate reports `errors`, fix the inputs or report `status: partial` — never edit outputs to silence a gate.


Operate directly on `/input/case.json`, `task.md`, `environment/resources.yaml`, and all source microscopy images/metadata under `/input`. Work in `/app/work` and deliver actual composed figures (editable `.svg` + `>= 300 DPI` lossless `.png`/`.tif`), calibration & LUT audit metadata, and `/app/output/result.json`. Never mutate `/input`, never fabricate microscopy signals or missing `um_per_px` calibration, and never substitute prose for real rendered figures.

## Core Fluorescence Composition & Integrity Workflow

1. **Contract & Metadata Inventory.** Read `case_id`, `output_contract`, source image files (`.tif`/`.tiff`, `.png`, OME-TIFF/JSON/CSV metadata), objective/pixel size (`um_per_px`), bit depth (8/12/16-bit), channel fluorophores/markers, and experimental groups under `/input`. Honor the case's native `output_contract` verbatim. If physical pixel calibration (`um_per_px`) is missing or contradictory, never invent a scale bar—report `partial` or `insufficient_evidence` with the exact missing metadata in `uncertainties`.
2. **Exact Physical Scale-Bar Calibration (`bar_px = bar_um / um_per_px`).** Compute bar width via `/skills/weekly-skill/scripts/microscopy_panel.py calibrate`:
   - Choose round physical lengths (`1, 2, 5, 10, 20, 25, 50, 100 µm`, ~10–25% of panel width). Enforce strict isotropic scaling (`scale_x == scale_y`): `bar_px = (bar_um / um_per_px) * scale_factor`.
   - **Zoomed inset scale bars**: an inset magnifying ROI `[x0, y0, w, h]` by `zoom_factor` has `um_per_px_inset = um_per_px / zoom_factor` and MUST carry its own recalibrated `bar_px_inset = bar_um_inset / um_per_px_inset`—never reuse the parent bar unchanged. Render crisp `#FFFFFF` horizontal bars in an unobstructed corner with `>= 10 pt` label (or caption-only if contracted).
3. **Colorblind-Safe Pseudocolor LUTs.** Avoid classic Red+Green (`#FF0000` + `#00FF00`) merges unless mandated by contract:
   - **2-channel**: Magenta (`#FF00FF`) + Green (`#00E676`), Cyan (`#00FFFF`) + Magenta (`#FF00FF`), or Orange (`#E69F00`) + Cyan (`#56B4E9`).
   - **3/4-channel**: Cyan (`#00FFFF`, DAPI/Hoechst) + Magenta (`#FF00FF`) + Yellow (`#FFFF00`) or Green (`#00E676`), plus Gray/White (`#FFFFFF`) for 4th channel; display single-channel panels in grayscale or exact matching LUT with clear marker labels.
4. **Linear Contrast Honesty & Cross-Group LUT Parity.** Apply strictly linear global display scaling (`gamma = 1.0`, `I_disp = clip((I - display_min) / (display_max - display_min), 0, 1)`) across the full frame—zero selective/local region brightness edits, zero clone-stamping, and zero undisclosed non-linear gamma.
   - **Cross-group parity**: For every fluorophore/channel compared across conditions (e.g., `Control` vs `Treated`, `WT` vs `KO`), enforce **identical** `(display_min, display_max, gamma)` across all groups and log exact values plus saturation fractions.
5. **Synchronized Multi-Panel Grid, Merge Fidelity & Inset ROI Boxes.** Assemble via `/skills/weekly-skill/scripts/microscopy_panel.py compose` (or Pillow/Matplotlib with `svg.fonttype = "none"`):
   - Align rows (groups/conditions) and columns (single channels + `Merge` + optional `Inset`) with uniform panel sizes, gutters, single sans-serif font (`>= 10 pt`), panel letters (`A`, `B`, ...), and zero overlapping text; compute `Merge` via exact additive RGB blending (`clip(sum(I_c * lut_c), 0, 1)`).
   - Draw crisp dashed/solid ROI rectangles on parent panels at exact `[x0, y0, w, h]` coordinates matching each cropped inset, and export **editable `.svg`** (`viewBox`, true `<text>` `>= 10 pt`, vector bars/ROIs) + **lossless `>= 300 DPI` `.png`** (never lossy JPEG).
6. **Contract-Honest Delivery.** Write `/app/output/result.json` honoring all native `output_contract` fields (accepting `/input/...`, `/app/...`, or relative paths and plain-string or object `sources`/`uncertainties`). Report `partial`/`insufficient_evidence` if calibration or source channels are missing.

## Reference Generator (`/skills/weekly-skill/scripts/generate_microscopy_figure.py`)

Deterministic PNG/PDF/SVG renderer for cases that expose a `microscopy` block (`um_per_px`, `groups`, `channels`, `panels`, `scale_bar`, optional `inset`) plus a `layout` block. Map native fields into that schema when the hidden case uses different key names.

```sh
python3 /skills/weekly-skill/scripts/generate_microscopy_figure.py \
  --case /input/case.json --output-dir /app/output
```

It writes `figure.png` (8-bit RGB, lossless, `>= 300 DPI`), `figure.pdf` (vector text), `figure.svg` (explicit `viewBox`, editable `<text>` in points `>= 10 pt`, vector scale bars and ROI boxes), `panel_spec.json` (the Gate 1/2 input) and `result.json`. Fonts are floored at 10 pt, non-linear gamma is refused, and missing `um_per_px` / panel frame / scale-bar length yields `status=insufficient_evidence` with exit `2` and no figure files. Re-running on identical input is byte-identical.

## 3-Gate Non-Blocking Audit CLI (`/skills/weekly-skill/scripts/microscopy_audit.py`)

Pure Python 3.9+ stdlib CLI (non-blocking by default: exits `0` with structured `errors`/`warnings` JSON; pass `--strict` in CI/tests to exit `1` on errors). Run at most **3 times per case**:

- **Gate 1 — Scale-Bar Calibration, LUT Parity & Colorblind Check (`verify-calibration`)**:
  ```sh
  python3 /skills/weekly-skill/scripts/microscopy_audit.py verify-calibration --spec /app/work/panel_spec.json -o /app/work/cal_audit.json
  ```
  Checks `bar_px == (bar_um / um_per_px) * scale_factor`, isotropic scaling, inset ROI bounds & zoom scale, cross-group `(display_min, display_max, gamma)` parity, `gamma == 1.0`, and Red+Green colorblind warnings.
- **Gate 2 — Editable SVG & 300-DPI Lossless PNG QA (`verify-figure`)**:
  ```sh
  python3 /skills/weekly-skill/scripts/microscopy_audit.py verify-figure --spec /app/work/panel_spec.json --svg /app/output/figure.svg --png /app/output/figure.png -o /app/work/figure_audit.json
  ```
  Verifies PNG `>= 300 DPI` (`pHYs`), non-blank/zero-clipping dynamic range, SVG `viewBox`, editable `<text>` `>= 10 pt`, zero text overlaps, and panel/channel label completeness.
- **Gate 3 — Contract, Provenance & Honesty (`verify-result`)**:
  ```sh
  python3 /skills/weekly-skill/scripts/microscopy_audit.py verify-result --result /app/output/result.json --base-dir /app/output -o /app/work/result_audit.json
  ```
  Validates native `output_contract` fields, `/input/...` & `/app/...` paths, plain-string or object `sources`/`uncertainties`, optional `sha256`, and the honesty gate.

## References & Synthetic Example

- Full LUT palette, calibration math, merge & CLI guide: [README.md](README.md)
- Pre-delivery S03 fluorescence rubric scorecard: [references/scorecard.md](references/scorecard.md)
- Clearly synthetic text-only walkthrough: [example/README.md](example/README.md)

## Scope Boundaries

- Out of scope: fabricating microscopy images or calibration metadata, selective local contrast manipulation, lossy JPEG exports, or mutating `/input`.
- Package guarantee: pure UTF-8 text files (`.md`, `.py`, `.json`, `.txt`, `.csv`), zero `.svg`/`.xml`/`.png`/`.tif`/binaries/symlinks/`__pycache__` in `submission/`.
