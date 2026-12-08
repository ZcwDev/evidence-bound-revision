---
name: scientific-curve-digitization-redraw
description: Recover quantitative (x, y) curve data with explicit pixel-to-data uncertainty bounds from scientific plot images (linear and log10 axes, single or multi-panel) and redraw publication-grade editable SVG (>=10 pt text, zero overlaps) plus >=300 DPI PNG and overlay QA verification.
---

# Scientific Curve Image Digitization & Editable Redraw (S05)

## START HERE — run the generator, then audit

The platform grades **actually generated artifacts**, not audit reports. For every case, first run the one-shot generator (it reads `/input/case.json`, honours `output_contract.required_files` / `required_fields`, and never leaves the output directory without a `result.json`):

```sh
python3 /skills/weekly-skill/scripts/generate_digitized_curve.py --case /input/case.json --output-dir /app/output
```

Calibrates every panel's axes from declared tick anchors, separates series by colour (`hex` or `rgb`), writes recovered_data.csv with per-point uncertainty, calibration.json, redraw_spec.json, the redrawn SVG + >=300 DPI PNG (names follow `output_contract.required_files`), overlay_qa.png and result.json. Occluded columns stay blank — never filled. Public example: `example/run_example.sh`.

Then run the three audit gates below with `--strict` on the written files; if a gate reports `errors`, fix the inputs or report `status: partial` — never edit outputs to silence a gate.


Operate directly on `/input/case.json`, `task.md`, `environment/resources.yaml`, and all source curve images under `/input`. Work in `/app/work` and deliver actual recovered CSV tables, calibration metadata, editable `.svg` + `>= 300 DPI` `.png` redrawn figures, overlay QA verification, and `/app/output/result.json`. Never mutate `/input`, never fabricate occluded curve segments, and never substitute prose for real data and rendered figures.

## Core Digitization & Redraw Workflow

1. **Contract & Image Inventory.** Read `case_id`, `output_contract`, and source image paths under `/input`. Preserve the case's native `output_contract` schema verbatim. Identify panel count, axis scales (`linear` vs `log10`), units, axis labels, series count, legend entries, markers, and any occluded/overlapping regions before extracting coordinates.
2. **Per-Panel Pixel-to-Data Axis Calibration.** For every subplot independently, locate plot-box spines and at least 2–4 major tick marks per axis (preferring outer + interior ticks) and fit the mapping via `/skills/weekly-skill/scripts/curve_redraw.py`:
   - **Linear axis**: ordinary least-squares affine fit `v = a * px + b` (note inverted image y-axis: `px_y` decreases as `y` increases).
   - **Log10 axis**: fit `log10(v) = a * px + b` on strictly positive tick values (`v > 0`); verify monotonic pixel and tick-value ordering.
   - Record `calibration_residual_px` and `max_residual_px` (`<= 1.5 px` target; investigate skewed/rotated scans if `> 2.0 px`).
3. **Multi-Series Segmentation & Occlusion-Honest Extraction.** Isolate curves inside the calibrated plot box using LAB/RGB color distance, marker templates, and stroke continuity while masking gridlines, spines, text annotations, and legend boxes:
   - Resample cleanly along the independent axis without jitter; preserve multi-valued loops or parametric order when curves fold back.
   - **Never hallucinate occluded or dashed-gap segments**: mark unreadable/occluded x-positions as `occluded` with empty/`NA` y-values (never silently fill `0.0` or fabricate peaks).
4. **Explicit Digitization Uncertainty Bounds.** Propagate pixel quantization (`±0.5 px`), stroke half-width, and calibration residual into data-space bounds `uncertainty_x` and `uncertainty_y` for every measured point (using multiplicative `v * ln(10) * |a| * sigma_px` on `log10` axes). Export clean UTF-8 CSV (`panel_id,series,x,y,uncertainty_x,uncertainty_y,status`).
5. **Editable Vector Redraw & Overlay QA.** Call `/skills/weekly-skill/scripts/curve_redraw.py` (or Matplotlib with `rcParams["svg.fonttype"] = "none"`) to generate:
   - **Editable `.svg`**: true `<text>` nodes (`>= 10 pt`, single sans-serif family, zero overlaps), explicit `viewBox`, preserved axis scales/labels/units, 1:1 legend handles, and broken paths across `occluded`/`NA` gaps.
   - **`>= 300 DPI` `.png` + Overlay Verification**: export a `>= 300 DPI` PNG redraw and an overlay/comparison image aligning original vs redrawn curves to verify zero clipped borders, zero axis drift, and faithful peak/slope recovery.
6. **Contract-Honest Delivery.** Write `/app/output/result.json` honoring all native `output_contract` fields (accepting `/input/...`, `/app/...`, or relative POSIX paths and plain-string or structured `sources`/`uncertainties`). Report `status` as `partial` or `insufficient_evidence` if source images are unreadable or uncalibratable—never `completed` with unresolved blocking gaps.

**One-command runner.** `/skills/weekly-skill/scripts/generate_digitized_curve.py --case /input/case.json --output-dir /app/output` performs steps 2–6 end to end: it snaps the declared plot boxes onto the raster spines, refines each declared tick anchor to the measured ink centroid, fits per-axis linear/`log10` calibrations, colour-separates the series, and writes `recovered_data.csv` + `calibration.json` + `redraw_spec.json` + editable `redrawn.svg` + `>=300 DPI` `redrawn.png` + `overlay_qa.png` + `result.json`. It exits `2` with `status=insufficient_evidence` (and writes no figures) when an axis has fewer than 2 usable tick anchors, the raster is blank, the calibration residual or tick-anchor mismatch exceeds 2 px, or a series has too few matched pixels.

## 3-Gate Non-Blocking Audit CLI (`/skills/weekly-skill/scripts/digitize_audit.py`)

Pure Python 3.9+ stdlib CLI (non-blocking by default: exits `0` with structured `errors`/`warnings` JSON; pass `--strict` in CI/tests to exit `1` on errors). Run at most **3 times per case**:

- **Gate 1 — Axis Calibration & Scale Integrity (`verify-calibration`)**:
  ```sh
  python3 /skills/weekly-skill/scripts/digitize_audit.py verify-calibration --calibration /app/work/calibration.json -o /app/work/cal_audit.json
  ```
  Verifies per-panel linear/`log10` affine fits, monotonic tick order, positive log bounds, and `calibration_residual_px`.
- **Gate 2 — Recovered Data, Editable SVG & 300-DPI PNG QA (`verify-recovery`)**:
  ```sh
  python3 /skills/weekly-skill/scripts/digitize_audit.py verify-recovery --spec /app/work/redraw_spec.json --csv /app/output/recovered_data.csv --svg /app/output/redrawn.svg --png /app/output/redrawn.png -o /app/work/recovery_audit.json
  ```
  Checks zero NaN/silent zero-fills, explicit `uncertainty_x`/`uncertainty_y`, series & legend 1:1 parity, SVG `viewBox` / `<text>` `>= 10 pt` / zero overlaps, and PNG `>= 300 DPI` / non-blank / unclipped borders.
- **Gate 3 — Contract, Provenance & Honesty (`verify-result`)**:
  ```sh
  python3 /skills/weekly-skill/scripts/digitize_audit.py verify-result --result /app/output/result.json --base-dir /app/output -o /app/work/result_audit.json
  ```
  Validates `case_id`, native `output_contract` fields, `/input/...` & `/app/...` paths, plain-string or object `sources`/`uncertainties`, optional `sha256`, and the honesty gate.

## References & Synthetic Example

- Full calibration, extraction, redraw & CLI guide: [README.md](README.md)
- End-to-end generator (steps 2–6 in one CLI): [scripts/generate_digitized_curve.py](scripts/generate_digitized_curve.py)
- Pre-delivery S05 rubric scorecard: [references/scorecard.md](references/scorecard.md)
- Clearly synthetic text-only walkthrough: [example/README.md](example/README.md)

## Scope Boundaries

- Out of scope: hallucinating occluded curve points, mutating `/input`, or delivering prose instead of recovered CSV and rendered SVG/PNG figures.
- Package guarantee: pure UTF-8 text files (`.md`, `.py`, `.json`, `.txt`, `.csv`), zero `.svg`/`.xml`/`.png`/binaries/symlinks/`__pycache__` in `submission/`.
