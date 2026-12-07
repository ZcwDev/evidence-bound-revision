# Clearly Synthetic Walkthrough (Text-Only Example)

> All numbers, filenames, and fluorescence conditions below are **100% synthetic** and provided solely to illustrate the workflow without bundling binary images or SVG files inside `submission/`.

## Synthetic Scenario
- **Groups**: `Control` vs `Treated (10 uM)`
- **Channels**: `DAPI` (`#00FFFF`, Cyan, display `[100, 3200]`, `gamma=1.0`), `alpha-Tubulin` (`#FF00FF`, Magenta, display `[150, 4095]`, `gamma=1.0`), plus `Merge` and a `2x` zoomed `Inset` of ROI `[160, 140, 128, 128]`.
- **Source calibration**: `512 x 512 px`, `um_per_px = 0.325`, displayed at `scale_factor = 0.5` (`256 x 256 px`).
- **Parent scale bar**: `20 um` -> `bar_px = (20 / 0.325) * 0.5 = 30.7692 px` (~12.0% of panel width).
- **Inset scale bar**: ROI `128 px` rendered at `256 px` -> `zoom_factor = 2.0`, `um_per_px_inset = 0.1625`, `5 um` bar -> `bar_px_inset = 5 / 0.1625 = 30.7692 px`.

## Step 1 — Compute Calibration
```sh
python3 /skills/weekly-skill/scripts/microscopy_panel.py calibrate \
  --um-per-px 0.325 --panel-width-px 512 --bar-um 20 --scale-factor 0.5 \
  --inset-roi 160,140,128,128 --inset-width-px 256 --inset-bar-um 5 \
  -o /app/work/cal_snippet.json
```

## Step 2 — Compose Editable SVG & 300-DPI PNG
```sh
python3 /skills/weekly-skill/scripts/microscopy_panel.py compose \
  --spec /app/work/panel_spec.json \
  --svg /app/output/fluorescence_grid.svg \
  --png /app/output/fluorescence_grid.png --dpi 300
```

## Step 3 — Run 3-Gate Non-Blocking Audit
```sh
python3 /skills/weekly-skill/scripts/microscopy_audit.py verify-calibration \
  --spec /app/work/panel_spec.json -o /app/work/cal_audit.json

python3 /skills/weekly-skill/scripts/microscopy_audit.py verify-figure \
  --spec /app/work/panel_spec.json \
  --svg /app/output/fluorescence_grid.svg \
  --png /app/output/fluorescence_grid.png -o /app/work/figure_audit.json

python3 /skills/weekly-skill/scripts/microscopy_audit.py verify-result \
  --result /app/output/result.json --base-dir /app/output -o /app/work/result_audit.json
```
