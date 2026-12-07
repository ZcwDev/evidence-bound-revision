# Synthetic Text-Only Walkthrough (S05 Curve Digitization & Redraw)

> NOTE: All numbers below are purely synthetic to illustrate the exact end-to-end CLI workflow without bundling binary/SVG/XML files inside `submission/`.

## Step 1 — Calibrate Linear X & Log10 Y Axes

Create `/app/work/ticks.json` from detected plot-box tick pixel coordinates:

```json
{
  "panels": [
    {
      "panel_id": "A",
      "x": {
        "scale": "linear",
        "ticks": [{"px": 100, "value": 0}, {"px": 300, "value": 50}, {"px": 500, "value": 100}]
      },
      "y": {
        "scale": "log10",
        "ticks": [{"px": 420, "value": 0.01}, {"px": 300, "value": 0.1}, {"px": 180, "value": 1.0}, {"px": 60, "value": 10.0}]
      }
    }
  ]
}
```

Run calibration and Gate 1 audit:

```sh
python3 /skills/weekly-skill/scripts/curve_redraw.py calibrate --input /app/work/ticks.json -o /app/work/calibration.json
python3 /skills/weekly-skill/scripts/digitize_audit.py verify-calibration --calibration /app/work/calibration.json -o /app/work/cal_audit.json
```

## Step 2 — Export Recovered CSV (with Uncertainty & Occlusion Gap) & Redraw

Recovered `/app/output/recovered_data.csv` (note occluded row keeps `y` blank — never `0.0`):

```csv
panel_id,series,x,y,uncertainty_x,uncertainty_y,status
A,Control,0.0,0.025,0.18,0.0005,measured
A,Control,50.0,,0.18,,occluded
A,Control,100.0,2.40,0.18,0.052,measured
```

Render editable SVG + 300-DPI PNG and run Gate 2 & Gate 3 audits:

```sh
python3 /skills/weekly-skill/scripts/curve_redraw.py redraw --spec /app/work/redraw_spec.json --csv /app/output/recovered_data.csv --svg /app/output/redrawn.svg --png /app/output/redrawn.png --dpi 300
python3 /skills/weekly-skill/scripts/digitize_audit.py verify-recovery --spec /app/work/redraw_spec.json --csv /app/output/recovered_data.csv --svg /app/output/redrawn.svg --png /app/output/redrawn.png -o /app/work/recovery_audit.json
python3 /skills/weekly-skill/scripts/digitize_audit.py verify-result --result /app/output/result.json --base-dir /app/output -o /app/work/result_audit.json
```
