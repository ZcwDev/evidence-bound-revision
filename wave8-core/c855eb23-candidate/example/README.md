# Clearly Synthetic Walkthrough (Text-Only Example)

> **Synthetic Notice**: All numbers below are synthetic demonstration data created solely to illustrate CSV schemas and CLI invocations. No binary images or `.svg` files are stored in `submission/`.

## 1. Synthetic Input CSV Schemas

### `gcd.csv` (Galvanostatic Charge-Discharge)
```csv
sample,cycle,branch,c_rate,capacity_mah_g,voltage_v
NCM811-Baseline,1,charge,0.1C,0.0,3.20
NCM811-Baseline,1,charge,0.1C,110.0,3.82
NCM811-Baseline,1,charge,0.1C,215.0,4.30
NCM811-Baseline,1,discharge,0.1C,0.0,4.24
NCM811-Baseline,1,discharge,0.1C,100.0,3.76
NCM811-Baseline,1,discharge,0.1C,196.0,2.80
```

### `cycling.csv` (Cycling Stability + Coulombic Efficiency)
```csv
sample,cycle,c_rate,charge_capacity_mah_g,discharge_capacity_mah_g,ce_pct
NCM811-Baseline,1,0.5C,210.0,191.1,91.00
NCM811-Baseline,2,0.5C,192.5,190.0,98.70
NCM811-Baseline,50,0.5C,184.0,183.1,99.51
NCM811-Baseline,100,0.5C,176.2,175.5,99.60
```

### `rate.csv` (Rate Capability)
```csv
sample,cycle,c_rate,discharge_capacity_mah_g
NCM811-Baseline,1,0.1C,201.0
NCM811-Baseline,2,0.1C,200.2
NCM811-Baseline,6,0.5C,189.5
NCM811-Baseline,11,1C,178.4
NCM811-Baseline,16,2C,164.0
NCM811-Baseline,21,0.1C,197.8
```

## 2. End-to-End Render & 3-Gate Audit Commands

```sh
python3 /skills/weekly-skill/scripts/battery_plot_render.py render \
  --gcd /input/gcd.csv \
  --cycling /input/cycling.csv \
  --rate /input/rate.csv \
  --voltage-ref "V vs. Li/Li+" \
  --mass-loading "8.4 mg cm^-2" \
  --svg /app/output/battery_performance.svg \
  --png /app/output/battery_performance.png \
  --metrics-out /app/work/metrics.json \
  --spec-out /app/work/plot_spec.json

python3 /skills/weekly-skill/scripts/battery_plot_audit.py verify-data \
  --gcd /input/gcd.csv \
  --cycling /input/cycling.csv \
  --rate /input/rate.csv \
  --metrics /app/work/metrics.json \
  -o /app/work/data_audit.json

python3 /skills/weekly-skill/scripts/battery_plot_audit.py verify-figure \
  --spec /app/work/plot_spec.json \
  --svg /app/output/battery_performance.svg \
  --png /app/output/battery_performance.png \
  -o /app/work/figure_audit.json

python3 /skills/weekly-skill/scripts/battery_plot_audit.py verify-result \
  --result /app/output/result.json \
  --base-dir /app/output \
  -o /app/work/result_audit.json
```

Steps 1-3 can be replaced by the one-shot generator, which also writes `result.json`
and breaks the line at missing cycles instead of filling them:

```sh
python3 /skills/weekly-skill/scripts/generate_battery_figure.py \
  --case /input/case.json \
  --gcd /input/gcd.csv --cycling /input/cycling.csv --rate /input/rate.csv \
  --output-dir /app/output --work-dir /app/work
```
