# Synthetic Text-Only XRD Audit & Publication Repair Walkthrough

> Note: Synthetic illustration only (no binary images or `.svg` files are stored in the skill package).

## 1. Line-Level Draft Defect Audit Example

| Draft Line | Observed Defect | 1-to-1 Concrete Repair |
|---|---|---|
| L14 | Hardcoded `OUT = "/tmp/bad_out/xrd.png"` | Replace with `argparse` `--input` / `--out-dir` resolving relative to script/input dir |
| L28 | `plt.savefig(..., dpi=100)` + missing SVG | Export `600 DPI` PNG + editable SVG (`rcParams["svg.fonttype"] = "none"`) |
| L41 | Peak label `(101)` placed at `y * 0.9` inside peak | Place collision-free `(101)` above peak apex with phase-coded marker `♦` |
| L52 | Rutile `(110)` at `27.45°` unlabeled/omitted | Add Rutile `PDF#21-1276` stick panel + `▲` marker matching legend and sticks |
| L60 | `TiO2`, `Cu Ka`, `2theta`, sparse `20°` ticks | Use `TiO₂`, `Cu Kα₁`, italic `2θ`, `I/I₀`, en-dashes, `5°` major / `1°` minor ticks |

## 2. Example Spec for Optional Built-in Renderer (`/app/work/xrd_spec.json`)

```json
{
  "title": "Annealed TiO₂ XRD Pattern (Major Anatase + Minor Rutile Phase)",
  "radiation": "Cu Kα₁",
  "wavelength_angstrom": 1.54056,
  "x_label": "2θ (°)",
  "y_label": "Intensity (a.u.)",
  "x_range": [20.0, 70.0],
  "hide_y_ticks": true,
  "fit_peaks": true,
  "summary_box": [
    "Cu Kα₁ (λ = 1.54056 Å)",
    "Scherrer D(101) = 18.4 nm (K = 0.89)",
    "Rutile: 14.2 wt% (height) / 15.1 wt% (area)"
  ],
  "series": [
    {"id": "s1", "name": "500 °C Annealed TiO₂", "data_path": "/input/tio2_500c.csv"}
  ],
  "references": [
    {
      "phase": "Anatase TiO₂",
      "pdf_card": "PDF#21-1272",
      "marker": "♦",
      "color": "#1f4e79",
      "peaks": [
        {"two_theta": 25.28, "rel_intensity": 100, "hkl": "(101)"},
        {"two_theta": 37.80, "rel_intensity": 20, "hkl": "(004)"},
        {"two_theta": 48.05, "rel_intensity": 35, "hkl": "(200)"}
      ]
    },
    {
      "phase": "Rutile TiO₂",
      "pdf_card": "PDF#21-1276",
      "marker": "▲",
      "color": "#c0392b",
      "peaks": [
        {"two_theta": 27.45, "rel_intensity": 100, "hkl": "(110)"}
      ]
    }
  ],
  "annotations": [
    {"series_id": "s1", "two_theta": 25.28, "hkl": "(101)", "kind": "hkl", "marker": "♦", "color": "#1f4e79"},
    {"series_id": "s1", "two_theta": 27.45, "hkl": "(110)", "kind": "hkl", "marker": "▲", "color": "#c0392b"}
  ]
}
```

## 3. Reproducible CLI & Lightweight Final QA

```sh
# Run your repaired reproducible script
python3 /app/work/plot_xrd_fixed.py --input /input/tio2_500c.csv --out-dir /app/output

# Lightweight final QA check on rendered SVG + PNG (non-blocking by default)
python3 /skills/weekly-skill/scripts/xrd_audit.py verify-figure \
  --svg /app/output/xrd_repaired.svg \
  --png /app/output/xrd_repaired.png
```
