# Synthetic Example — Scientific Figure Series Unification (R3)

> **Notice:** All files in this directory are **clearly synthetic** text-only fixtures demonstrating the locked v3.0 `style_config.json` (plots + schematics), `figure_spec.json`, and `result.json` contracts. No real competition case data and no binary `.png`/`.svg`/`.xml` files are stored inside `submission/`.

## Files

- `synthetic_series_data.csv`: Synthetic kinetic yield dataset (`%`) with explicit `sd` and one `NA` measurement (`t=2 h`, `Catalyst_B`) demonstrating missing-value preservation without silent zero-fill.
- `synthetic_style_config.json`: Reusable single-source-of-truth v3.0 style config (Okabe-Ito colorblind-safe palette, `DejaVu Sans` typography hierarchy `>= 10 pt`, `300 DPI` layout, `series_styles`, unified `schematic` geometry/role tokens, `panel_labels`, and `asset_mapping`).
- `synthetic_figure_spec.json`: Multi-panel figure-series specification combining a quantitative plot (`a`) with clean `0–100%` ticks and 1:1 `legend_entries` plus a schematic workflow (`b`) sharing locked `schematic_tokens` and `asset_mapping`.
- `synthetic_result.json`: Contract-friendly `result.json` with verified SHA-256 digests and structured uncertainties.

## Verification Commands

```sh
python3 /skills/weekly-skill/scripts/graphics_audit.py verify-series \
  --spec synthetic_figure_spec.json \
  --style-config synthetic_style_config.json \
  --data synthetic_series_data.csv --strict

python3 /skills/weekly-skill/scripts/graphics_audit.py verify-result \
  --result synthetic_result.json \
  --base-dir .. --strict
```
