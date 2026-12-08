# Battery Charge-Discharge & Cycling Performance Plotting (S02)

Reusable publication-grade scientific plotting Skill for battery electrochemistry datasets:
1. **Galvanostatic Charge-Discharge (GCD) Curves**: `Voltage (V vs. Li/Li+)` vs `Specific Capacity (mAh g^-1)` with separated charge/discharge branches, cycle labels, voltage window, and C-rate annotation.
2. **Dual-Y-Axis Cycling Stability + Coulombic Efficiency (CE)**: `Cycle Number` vs left-axis `Specific Discharge Capacity (mAh g^-1)` (filled markers) and right-axis `Coulombic Efficiency (%)` (hollow markers) with color-coded axis/spine/tick matching and non-colliding y-axis zoom.
3. **Rate-Capability Step Plots**: `Specific Discharge Capacity (mAh g^-1)` across sequential C-rate steps with plateau labels and return-to-baseline recovery verification.

## Quantitative Formulas & Physical Guardrails

- **Coulombic Efficiency (CE)**:
  `CE_i (%) = (Q_discharge,i / Q_charge,i) * 100`
  - Compute directly from raw charge and discharge capacities.
  - Never silently clamp or hide `CE > 100%` values (e.g., from temperature drift or parasitic side reactions). Report exact raw values, flag `100.5% < CE <= 105%` as a documented warning, and reject physically impossible values (`CE <= 0%` or `CE > 105%`) as data errors.
- **Capacity Retention**:
  `Retention (%) = (C_N / C_ref) * 100`
  where `C_ref` is cycle 1 discharge capacity (`C_1`) by default or an explicitly declared post-formation reference cycle (e.g., cycle 2 or cycle 5).
- **Rate Recovery Ratio**:
  `Recovery (%) = (C_return_baseline / C_initial_baseline) * 100`
  evaluated at the matching initial and final baseline C-rate plateaus.
- **Units & Test-Condition Disclosure**:
  - Specific capacity: `mAh g^-1` (or `mAh cm^-2` for areal capacity, explicitly declared).
  - Potential: `V vs. Li/Li+`, `V vs. Na/Na+`, `V vs. K/K+`, `V vs. Zn/Zn2+`, or `Voltage (V)` for full cells.
  - Current rate: `C-rate` (e.g., `0.5 C`) and/or `mA g^-1`, plus active mass loading (`mg cm^-2`) when provided in the case metadata.
- **Missing Cycles**: Never silently fill missing cycles with `0.0`. Leave gaps explicit or mark missing rows clearly.

## Visual & Colorblind-Safe Encoding Standards

- **Palette**: Okabe-Ito colorblind-safe palette (`#0072B2` blue, `#D55E00` vermilion, `#009E73` bluish green, `#E69F00` orange, `#CC79A7` reddish purple, `#56B4E9` sky blue, `#000000` black).
- **Dual-Y-Axis Disambiguation**:
  - Left axis (`Specific Discharge Capacity (mAh g^-1)`): matches capacity curve color on spine, ticks, tick labels, and axis title; uses **filled** markers (`markerfacecolor = color`).
  - Right axis (`Coulombic Efficiency (%)`): matches CE color on spine, ticks, tick labels, and axis title; uses **hollow** markers (`markerfacecolor = "none"`, `markeredgecolor = color`).
  - Right y-axis range: `80–102%` (or `85–102%`) when all CE values exceed `85%`, or `0–105%` when initial CE is low (e.g., hard carbon or silicon anodes), preventing overlap with capacity curves.
- **Typography & Export**:
  - Single sans-serif font family (`DejaVu Sans` / `Arial` / `Helvetica`), `>= 10 pt` axis labels and titles, `>= 8.5 pt` ticks.
  - Editable `.svg` (`rcParams["svg.fonttype"] = "none"`, explicit `viewBox`, true `<text>` elements, zero overlapping labels).
  - High-resolution `.png` at `>= 300 DPI` with unclipped margins.

## One-Shot Generator (recommended entry point)

`generate_battery_figure.py` reads the case document and the raw cycler tables and
produces the complete deliverable: three-panel SVG + `>= 300 DPI` PNG, `result.json`,
and the `metrics.json` / `plot_spec.json` files consumed by the audit CLI.

```sh
python3 /skills/weekly-skill/scripts/generate_battery_figure.py \
  --case /input/case.json \
  --gcd /input/gcd.csv --cycling /input/cycling.csv --rate /input/rate.csv \
  --output-dir /app/output --work-dir /app/work
```

- Column aliases are resolved from the headers, so `capacity_mah_g` / `voltage_v` /
  `branch` tables from a cycler export work without renaming.
- The generator enforces the rules the audit later checks: separated branches,
  recomputed CE, no zero-filled cycles, unclipped `CE > 100%`, a `>= 10 pt`
  single-family SVG, explicit `viewBox`, and Okabe-Ito color-coded dual axes.
- When the declared voltage window is missing, or the cycling table has neither a
  charge-capacity nor a CE column, or the GCD table has no branch column, it writes
  only `result.json` with `status = "insufficient_evidence"`, prints the reason on
  stderr and exits `3`. No figure is fabricated from incomplete evidence.

## CLI Reference

All commands use absolute sandbox paths:

1. **Render figures + compute exact metrics**:
   ```sh
   python3 /skills/weekly-skill/scripts/battery_plot_render.py render \
     --gcd /input/gcd.csv \
     --cycling /input/cycling.csv \
     --rate /input/rate.csv \
     --title "NCM811 || Li Half-Cell Electrochemical Performance" \
     --voltage-ref "V vs. Li/Li+" \
     --mass-loading "8.4 mg cm^-2" \
     --svg /app/output/battery_performance.svg \
     --png /app/output/battery_performance.png \
     --metrics-out /app/work/metrics.json \
     --spec-out /app/work/plot_spec.json
   ```
2. **Gate 1 — Audit raw data & metrics**:
   ```sh
   python3 /skills/weekly-skill/scripts/battery_plot_audit.py verify-data \
     --gcd /input/gcd.csv \
     --cycling /input/cycling.csv \
     --rate /input/rate.csv \
     --metrics /app/work/metrics.json \
     -o /app/work/data_audit.json
   ```
3. **Gate 2 — Audit editable SVG & >=300 DPI PNG**:
   ```sh
   python3 /skills/weekly-skill/scripts/battery_plot_audit.py verify-figure \
     --spec /app/work/plot_spec.json \
     --svg /app/output/battery_performance.svg \
     --png /app/output/battery_performance.png \
     -o /app/work/figure_audit.json
   ```
4. **Gate 3 — Audit result.json contract & provenance**:
   ```sh
   python3 /skills/weekly-skill/scripts/battery_plot_audit.py verify-result \
     --result /app/output/result.json \
     --base-dir /app/output \
     -o /app/work/result_audit.json
   ```

By default, `battery_plot_audit.py` exits `0` and emits structured JSON (`ok`, `errors`, `warnings`, `metrics`). Pass `--strict` in automated tests or CI to exit `1` when any error is present.
