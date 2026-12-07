# Pre-Delivery Rubric Scorecard (S02 Battery Electrochemistry Plotting)

Check every item before finalizing `/app/output/result.json`:

## 1. Scientific & Quantitative Fidelity
- [ ] **Exact Capacity Retention**: `retention_pct = (C_N / C_ref) * 100` matches raw cycling CSV within `<= 0.15` percentage points, and `C_ref` (cycle 1 or post-formation cycle) is explicitly stated.
- [ ] **Exact Coulombic Efficiency**: `CE_i = (Q_discharge,i / Q_charge,i) * 100` matches raw CSV; initial CE (`ICE`) and average CE (`avg_ce_pct`) are exact.
- [ ] **Zero Fabrication or Silent Distortion**: No fabricated cycles, no silent `0.0` fills on missing cycles, no negative capacities, and no silent clipping of `CE > 100%` values.
- [ ] **Rate Recovery Verification**: Return-to-baseline C-rate recovery (`C_recovery / C_initial * 100`) is accurately computed and reported.
- [ ] **Electrochemistry Metadata**: Voltage reference (`V vs. Li/Li+`, `Na/Na+`, `Zn/Zn2+`, or full cell), voltage window, C-rate / current density (`mA g^-1`), and active mass loading (`mg cm^-2`) are disclosed.

## 2. Plot-Type Correctness
- [ ] **GCD Curves**: Charge and discharge branches are strictly separated (no vertical jump connecting end-of-charge to start-of-discharge); representative cycles and C-rate are clearly labeled.
- [ ] **Dual-Y Cycling + CE**: Left axis (`Specific Discharge Capacity (mAh g^-1)`) and right axis (`Coulombic Efficiency (%)`) have color-matched spines/ticks/labels, filled markers for capacity vs hollow markers for CE, and appropriate right-axis zoom (`80–102%` or `0–105%`) without visual collision.
- [ ] **Rate Capability**: Sequential C-rate steps are clearly labeled above each plateau; multi-sample comparisons use distinct Okabe-Ito hues and marker shapes.

## 3. Publication Typography, Export & Contract
- [ ] **Editable SVG**: Valid XML, explicit `viewBox`, true `<text>` nodes (`>= 10 pt` axis/title labels), single sans-serif family, zero overlapping text.
- [ ] **High-Resolution PNG**: `>= 300 DPI` (`pHYs` metadata verified), non-blank, unclipped margins and legends.
- [ ] **Native `output_contract`**: `/app/output/result.json` preserves all required contract fields verbatim, resolves all declared artifact paths, and passes `battery_plot_audit.py` with zero errors.
