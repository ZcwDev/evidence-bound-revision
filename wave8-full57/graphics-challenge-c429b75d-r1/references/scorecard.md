# S05 Pre-Delivery Rubric Scorecard

Verify every item before finalizing `/app/output/result.json`:

1. **Per-Panel Calibration Fidelity**
   - Every subplot has independent `x` and `y` calibration with `>= 2` monotonic tick anchors.
   - `log10` axes use strictly positive tick values and bounds; `calibration_residual_px <= 2.0 px`.
2. **Multi-Series Data Recovery & Occlusion Honesty**
   - Every series in the source figure is recovered with matching series names and legend labels (1:1).
   - Zero `NaN`/`Inf` in measured points; occluded or missing intervals are flagged `status=occluded` with blank `y` (zero silent `0.0` fills).
3. **Explicit Digitization Uncertainty Bounds**
   - `uncertainty_x` and `uncertainty_y` are propagated from half-pixel quantization, stroke half-width, and calibration residual (with log10 multiplicative scaling where applicable).
4. **Editable Vector SVG & >=300 DPI PNG QA**
   - SVG has valid `viewBox`, true `<text>` nodes (`svg.fonttype="none"`), all text `>= 10 pt`, zero overlapping `<text>` boxes, and 1:1 legend labels.
   - PNG has `pHYs` DPI `>= 300`, non-blank pixel content, and zero clipped dark ink on extreme outer borders.
   - Overlay comparison verifies alignment between original raster and redrawn curves.
5. **Contract & Provenance Honesty**
   - Native `output_contract` fields preserved verbatim in `/app/output/result.json`.
   - `status` is `partial` or `insufficient_evidence` whenever required inputs cannot be calibrated or recovered.
