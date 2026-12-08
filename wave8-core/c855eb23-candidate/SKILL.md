---
name: battery-charge-discharge-cycling-plotting
description: Generate publication-grade battery electrochemistry figures (GCD voltage-vs-specific-capacity curves, dual-y-axis cycling stability + Coulombic efficiency, and rate-capability step plots) as editable SVG (>=10 pt text, Okabe-Ito palette) and >=300 DPI PNG with deterministic physics and arithmetic audits.
---

# Battery Charge-Discharge & Cycling Performance Plotting (S02)

## START HERE — run the generator, then audit

The platform grades **actually generated artifacts**, not audit reports. For every case, first run the one-shot generator (it reads `/input/case.json`, honours `output_contract.required_files` / `required_fields`, and never leaves the output directory without a `result.json`):

```sh
python3 /skills/weekly-skill/scripts/generate_battery_figure.py --case /input/case.json --gcd /input/gcd.csv --cycling /input/cycling.csv --rate /input/rate.csv --output-dir /app/output
```

Reads the case document and the raw cycler tables (column aliases accepted), renders the three panels as figure.png/.svg/.pdf, recomputes CE and retention, and writes a contract-complete result.json. Exit 3 + `status: insufficient_evidence` when a voltage window or a table is missing; render failures still leave a `status: failed` result.json. Public example: `example/run_example.sh`.

Then run the three audit gates below with `--strict` on the written files; if a gate reports `errors`, fix the inputs or report `status: partial` — never edit outputs to silence a gate.


Operate directly on `/input/case.json`, `task.md`, `environment/resources.yaml`, and all raw cycler datasets under `/input`. Work in `/app/work` and deliver actual editable `.svg` and `>= 300 DPI` `.png` figures, verified electrochemistry metrics, and `/app/output/result.json`. Never mutate `/input`, never fabricate missing cycles, never silently zero-fill gaps, and never distort or hide `CE > 100%` values.

## Publication-Grade Battery Electrochemistry Plotting Workflow

1. **Contract, Cycler Data & Metadata Audit.** Read `case_id`, native `output_contract` (preserve verbatim), active mass loading (`mg cm^-2`), voltage window, reference electrode (`V vs. Li/Li+`, `Na/Na+`, `K/K+`, `Zn/Zn2+`, or full cell), and C-rate/current density (`mA g^-1`). Normalize raw cycler CSV/TXT tables without dropping cycles or silently zero-filling gaps.
2. **Galvanostatic Charge-Discharge (GCD) Curves.** Plot `Voltage (V vs. Li/Li+)` against `Specific Capacity (mAh g^-1)` with strictly separated charge and discharge branches (`branch`/`half_cycle` split so end-of-charge never connects to start-of-discharge with a spurious vertical line). Label representative cycles (e.g., 1st, 2nd, 50th, 100th), voltage window, and C-rate cleanly.
3. **Dual-Y-Axis Cycling Stability & Coulombic Efficiency (CE).** Plot `Cycle Number` vs left-axis `Specific Discharge Capacity (mAh g^-1)` and right-axis `Coulombic Efficiency (%)`:
   - Recompute exact `CE (%) = (Q_discharge / Q_charge) * 100` and capacity retention `% = (C_N / C_1) * 100` (or declared post-formation reference cycle) from raw data; flag and annotate any `CE > 100%` side-reaction/temperature artifacts honestly without silent clipping.
   - Zoom the right y-axis cleanly (e.g., `80–102%` when `CE >= 85%`, or `0–105%` when initial CE is low) so CE points stay readable and separated from capacity curves.
   - Enforce color-coded axis/tick/spine matching (left axis matches capacity color; right axis matches CE color) and distinct **filled markers** (capacity) vs **hollow markers** (CE) with explicit legend labels.
4. **Rate-Capability Step Plots.** Plot `Specific Discharge Capacity (mAh g^-1)` across sequential C-rate plateaus (e.g., `0.1C -> 0.2C -> 0.5C -> 1C -> 2C -> 5C -> 0.1C`), annotate every C-rate step cleanly above its plateau, compute exact recovery (`C_recovery / C_initial * 100`), and separate samples with the Okabe-Ito colorblind-safe palette and distinct marker shapes.
5. **Publication Rendering (`>= 300 DPI` PNG + Editable SVG).** Run the one-shot generator `/skills/weekly-skill/scripts/generate_battery_figure.py` on the case document and the raw cycler tables; it draws all three panels, writes the SVG and PNG, and emits `metrics.json`, `plot_spec.json` and `result.json` in one pass (CLI below). Lower-level `battery_plot_render.py` stays available for single-panel work, or Matplotlib with `rcParams["svg.fonttype"] = "none"`: single sans-serif family (`>= 10 pt` axis/title labels, zero overlapping text), explicit `viewBox`, exact electrochemistry units (`mAh g^-1`, `V vs. Li/Li+`, `%`), mass-loading disclosure, unclipped margins, and `>= 300 DPI` PNG.
6. **Contract-Honest Delivery.** Write `/app/output/result.json` honoring all native `output_contract` fields verbatim (accepting `/input/...`, `/app/...`, or relative paths and plain-string or structured `sources`/`uncertainties`). Report `status` as `partial` or `insufficient_evidence` if cycler files are unreadable or incomplete.

## One-Shot Generator CLI (`/skills/weekly-skill/scripts/generate_battery_figure.py`)

```sh
python3 /skills/weekly-skill/scripts/generate_battery_figure.py \
  --case /input/case.json \
  --gcd /input/gcd.csv --cycling /input/cycling.csv --rate /input/rate.csv \
  --output-dir /app/output --work-dir /app/work
```

- Writes `battery_performance.svg`, `battery_performance.png` (`>= 300 DPI`), `result.json`, `/app/work/metrics.json`, `/app/work/plot_spec.json`; column aliases and the output names declared in `case.json` are honored.
- Charge and discharge are separate polylines, CE is recomputed from `Q_discharge/Q_charge`, a cycle missing from the export breaks the line instead of being filled, and `CE > 100%` is annotated and plotted unchanged.
- Refuses with exit `3`, `status = "insufficient_evidence"` and only `result.json` written when the declared voltage window is missing, when neither charge capacity nor CE exists for the cycling table, or when the GCD table carries no branch column. Stale figure files in the output directory are removed on refusal.

## 3-Gate Non-Blocking Audit CLI (`/skills/weekly-skill/scripts/battery_plot_audit.py`)

Pure Python 3.9+ stdlib CLI (non-blocking by default: exits `0` with structured `errors`/`warnings` JSON; pass `--strict` in CI/tests to exit `1` on errors). Run at most **3 times per case**:

- **Gate 1 — Electrochemistry Data, Retention & CE Audit (`verify-data`)**:
  ```sh
  python3 /skills/weekly-skill/scripts/battery_plot_audit.py verify-data --cycling /input/cycling.csv --gcd /input/gcd.csv --rate /input/rate.csv --metrics /app/work/metrics.json -o /app/work/data_audit.json
  ```
  Recomputes `retention_pct = C_N / C_1 * 100`, `CE = Q_discharge / Q_charge * 100`, and rate recovery; catches negative capacity, silent zero-fills, unseparated GCD branches, and `CE > 105%` distortion.
- **Gate 2 — Editable SVG, Dual-Y Encoding & 300-DPI PNG QA (`verify-figure`)**:
  ```sh
  python3 /skills/weekly-skill/scripts/battery_plot_audit.py verify-figure --spec /app/work/plot_spec.json --svg /app/output/battery_performance.svg --png /app/output/battery_performance.png -o /app/work/figure_audit.json
  ```
  Verifies SVG `viewBox`, editable `<text>` (`>= 10 pt`), zero label overlaps, electrochemistry units, dual-y axis & color-axis/filled-vs-hollow encoding, and PNG `>= 300 DPI`.
- **Gate 3 — Contract, Provenance & Honesty (`verify-result`)**:
  ```sh
  python3 /skills/weekly-skill/scripts/battery_plot_audit.py verify-result --result /app/output/result.json --base-dir /app/output -o /app/work/result_audit.json
  ```
  Validates `case_id`, native `output_contract` fields, `/input/...` & `/app/...` paths, plain-string or object `sources`/`uncertainties`, optional `sha256`, and the honesty gate.

## References & Synthetic Example

- Full electrochemistry plotting & CLI reference: [README.md](README.md)
- Pre-delivery S02 rubric scorecard: [references/scorecard.md](references/scorecard.md)
- Clearly synthetic text-only walkthrough: [example/README.md](example/README.md)

## Scope Boundaries

- Out of scope: fabricating missing cycles, silently clipping `CE > 100%`, mutating `/input`, or delivering prose instead of rendered SVG/PNG figures.
- Package guarantee: pure UTF-8 text files (`.md`, `.py`, `.json`, `.txt`, `.csv`), zero `.svg`/`.xml`/`.png`/binaries/symlinks/`__pycache__` in `submission/`.
