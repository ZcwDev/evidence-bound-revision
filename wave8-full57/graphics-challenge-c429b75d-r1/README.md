# Scientific Curve Image Digitization & Editable Redraw (S05)

Technical reference for `/skills/weekly-skill/scripts/curve_redraw.py` and `/skills/weekly-skill/scripts/digitize_audit.py`.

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
