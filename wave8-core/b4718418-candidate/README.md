# Fluorescence Microscopy Multi-Channel Panels & Scale Bars (S03)

Reusable scientific-plotting Skill for composing publication-grade multi-channel fluorescence microscopy figure panels with exact physical scale bars, colorblind-safe pseudocolor LUTs, strict cross-group linear contrast parity, synchronized merge/inset ROI zoom boxes, editable SVG, and lossless `>= 300 DPI` PNG/TIFF outputs.

## 1. Physical Scale-Bar Calibration Formulas

- **Source-pixel length**:
  $$\text{bar\_px}_{\text{source}} = \frac{\text{bar\_um}}{\text{um\_per\_px}}$$
- **Isotropically scaled panel length** (`scale_x == scale_y == scale_factor`):
  $$\text{bar\_px} = \frac{\text{bar\_um}}{\text{um\_per\_px}} \times \text{scale\_factor}$$
- **Zoomed inset panel** (crop ROI `[x0, y0, w, h]` rendered at `inset_rendered_width_px`):
  $$\text{zoom\_factor} = \frac{\text{inset\_rendered\_width\_px}}{w}, \quad \text{um\_per\_px}_{\text{inset}} = \frac{\text{um\_per\_px}}{\text{zoom\_factor}}, \quad \text{bar\_px}_{\text{inset}} = \frac{\text{bar\_um}_{\text{inset}}}{\text{um\_per\_px}_{\text{inset}}}$$

Never stretch panels non-uniformly (`scale_x != scale_y`), never copy a parent scale bar unchanged onto a zoomed inset, and never invent `um_per_px` when calibration metadata is absent.

## 2. Recommended Colorblind-Safe Pseudocolor LUTs

Avoid Red (`#FF0000`) + Green (`#00FF00`) dual-channel merges unless explicitly mandated by the case contract.

| Channels | Recommended Pseudocolor LUTs | Typical Biological Mapping |
| :--- | :--- | :--- |
| 1-channel | Grayscale / Inverted Grayscale (`#FFFFFF`) | Single marker (maximum dynamic-range perception) |
| 2-channel | Magenta (`#FF00FF`) + Green (`#00E676`) | Protein A + Protein B (colocalization appears white) |
| 2-channel (alt) | Cyan (`#00FFFF`) + Magenta (`#FF00FF`) | Nuclei + Target marker |
| 2-channel (alt) | Orange (`#E69F00`) + Sky Blue (`#56B4E9`) | High-contrast deuteranopia/protanopia safe |
| 3-channel | Cyan (`#00FFFF`) + Magenta (`#FF00FF`) + Yellow (`#FFEB3B`) | DAPI/Hoechst + Marker 1 + Marker 2 |
| 4-channel | Gray/White (`#FFFFFF`) + Cyan + Magenta + Yellow | Brightfield/Nuclei + 3 fluorescent markers |

## 3. Linear Contrast Honesty & Cross-Group LUT Parity

- Apply global linear display mapping only: $I_{\text{disp}} = \text{clip}\!\left(\frac{I - \text{display\_min}}{\text{display\_max} - \text{display\_min}}, 0, 1\right)$ with `gamma = 1.0`.
- Across all comparable experimental groups (`Control` vs `Treated`, `WT` vs `KO`, time series) for the same fluorophore/channel, enforce **identical** `(display_min, display_max, gamma)`.
- Log exact `display_min`, `display_max`, `gamma`, `bit_depth`, and saturation fraction in `panel_spec.json` and `result.json`.

## 4. CLI Usage

### Generator (`scripts/generate_microscopy_figure.py`)
Deterministic end-to-end renderer for cases exposing the `microscopy` schema below. Writes `figure.png` / `figure.pdf` / `figure.svg`, `panel_spec.json` and `result.json`:

```sh
python3 /skills/weekly-skill/scripts/generate_microscopy_figure.py \
  --case /input/case.json --output-dir /app/output
```

Expected case fields (native names may be mapped into this block):

```json
{
  "case_id": "...",
  "synthetic": true,
  "microscopy": {
    "um_per_px": 0.325, "bit_depth": 16,
    "source_width_px": 512, "source_height_px": 512,
    "groups":   [{"id": "control", "label": "Control"}],
    "channels": [{"name": "DAPI", "label": "DAPI", "lut": "#00FFFF",
                  "display_min": 100, "display_max": 3200, "gamma": 1.0}],
    "comparison_set": "control-vs-treated",
    "panels":   [{"group": "control", "channel": "DAPI", "file": "panels/control_dapi.npy"}],
    "scale_bar": {"bar_um": 20, "inset_bar_um": 5},
    "inset":    {"roi": [160, 140, 150, 150], "rendered_width_px": 300}
  },
  "layout": {"panel_render_px": 300, "gutter_px": 30, "dpi": 300, "font_pt": {"header": 11}}
}
```

Missing `um_per_px`, a declared frame, or a scale-bar length produces `status=insufficient_evidence`, exit `2`, and no figure files.

### Helper (`scripts/microscopy_panel.py`)
```sh
python3 /skills/weekly-skill/scripts/microscopy_panel.py calibrate \
  --um-per-px 0.325 --panel-width-px 512 --bar-um 20 --scale-factor 0.5 \
  --inset-roi 160,140,128,128 --inset-width-px 256 --inset-bar-um 5 \
  -o /app/work/calibration_snippet.json

python3 /skills/weekly-skill/scripts/microscopy_panel.py compose \
  --spec /app/work/panel_spec.json \
  --svg /app/output/figure.svg \
  --png /app/output/figure.png --dpi 300
```

### 3-Gate Non-Blocking Audit CLI (`scripts/microscopy_audit.py`)
Pure Python 3.9+ stdlib. Exits `0` by default with structured `errors`/`warnings`/`metrics` JSON; pass `--strict` to exit `1` on errors.

```sh
python3 /skills/weekly-skill/scripts/microscopy_audit.py verify-calibration \
  --spec /app/work/panel_spec.json -o /app/work/cal_audit.json

python3 /skills/weekly-skill/scripts/microscopy_audit.py verify-figure \
  --spec /app/work/panel_spec.json --svg /app/output/figure.svg \
  --png /app/output/figure.png -o /app/work/figure_audit.json

python3 /skills/weekly-skill/scripts/microscopy_audit.py verify-result \
  --result /app/output/result.json --base-dir /app/output \
  -o /app/work/result_audit.json
```
