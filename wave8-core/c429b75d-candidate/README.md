# Scientific Curve Image Digitization & Editable Redraw (S05)

Technical reference for `/skills/weekly-skill/scripts/curve_redraw.py`, `generate_digitized_curve.py` and `digitize_audit.py`.

## 0. End-to-End Runner (`generate_digitized_curve.py`)

```sh
python3 /skills/weekly-skill/scripts/generate_digitized_curve.py \
  --case /input/case.json --output-dir /app/output [--ground-truth qa.csv]
```

Reads `case.json` (source image, per-panel plot box, tick pixel anchors + values, series colours), then:

1. snaps the declared plot box onto the raster spines (±8 px search) and refines every declared tick anchor to the measured ink centroid;
2. fits `v = a*px + b` (linear) or `log10(v) = a*px + b` (log10) from the measured anchors and reports RMS residual plus declared-vs-measured anchor mismatch;
3. separates series by RGB distance inside the plot box, resamples every `--sample-step` columns along x, and picks the ink cluster nearest the previous sample;
4. writes `recovered_data.csv` (7 columns), `calibration.json`, `redraw_spec.json`, editable `redrawn.svg`, `>=300 DPI` `redrawn.png`, `overlay_qa.png` and `result.json`.

Refusal contract: exit `2`, `status=insufficient_evidence`, no CSV/SVG/PNG, stale products removed. Codes: `insufficient_tick_anchors`, `blank_image`, `calibration_residual_exceeded`, `tick_anchor_mismatch`, `insufficient_curve_pixels`, `missing_source_image`, `plot_box_not_found`.

Useful flags: `--sample-step`, `--color-threshold`, `--max-residual-px`, `--max-anchor-mismatch-px`, `--min-measured-fraction`, `--dpi`, `--image` (override the case image path), `--ground-truth` (QA scoring only; never affects outputs).

## 1. Axis Calibration Math (`curve_redraw.py`)

- **Linear axis**: Ordinary least-squares fit `v = slope * px + intercept` across `>= 2` tick anchors (`px`, `value`). Image y-axes are inverted (`slope < 0` as `px_y` increases downward).
- **Log10 axis**: Ordinary least-squares fit `log10(v) = slope * px + intercept` on strictly positive tick values (`v > 0`). Inverse mapping is `v = 10^(slope * px + intercept)`.
- **Residual QA**: `calibration_residual_px` is the RMS distance (in pixels) between each anchor's observed pixel position and the fitted inverse pixel position `(t - intercept) / slope`. Target `<= 1.5 px`; audit threshold `<= 2.0 px`.
- **Uncertainty Propagation**:
  - Combined pixel error: `sigma_px = sqrt(half_pixel_px^2 + (line_width_px / 2)^2 + calibration_residual_px^2)`.
  - Linear data uncertainty: `u = |slope| * sigma_px`.
  - Log10 data uncertainty (first-order): `u = v * ln(10) * |slope| * sigma_px`.

## 2. Occlusion Honesty & CSV Schema

Recovered CSV columns:
`panel_id,series,x,y,uncertainty_x,uncertainty_y,status`

- Measured points use `status=measured` with finite `x`, `y`, and non-negative `uncertainty_x`, `uncertainty_y`.
- Occluded, dashed-gap, or unreadable curve intervals use `status=occluded` with empty `y` and `uncertainty_y` (never silently filled with `0.0`).
- Editable SVG and Matplotlib redraws break the polyline across `occluded` rows rather than connecting across missing intervals.

## 3. Non-Blocking 3-Gate Audit CLI (`digitize_audit.py`)

All subcommands use pure Python 3.9+ stdlib and exit `0` by default (emitting structured `errors`, `warnings`, `metrics` JSON). Pass `--strict` in CI/tests to exit `1` on errors.

1. `verify-calibration --calibration <json> [--max-residual-px 2.0]`
2. `verify-recovery --spec <json> --csv <csv> [--svg <svg>] [--png <png>] [--min-dpi 300]`
3. `verify-result --result <json> [--base-dir <dir>] [--contract <json>]`
