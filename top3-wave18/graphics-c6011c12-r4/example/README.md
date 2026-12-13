# Synthetic Example — Scientific Figure Series Unification (R2)

> **Notice:** All files in this directory are **clearly synthetic** text-only fixtures demonstrating the locked `style_config.json`, `figure_spec.json`, and `result.json` contracts. No real competition case data and no binary `.png`/`.svg`/`.xml` files are stored inside `submission/`.

## Files

- `synthetic_series_data.csv`: Synthetic kinetic yield dataset (`%`) with explicit `sd` and one `NA` measurement (`t=2 h`, `Catalyst_B`) demonstrating missing-value preservation without silent zero-fill.
- `synthetic_style_config.json`: Reusable single-source-of-truth style config (Okabe-Ito colorblind-safe palette, `DejaVu Sans` typography hierarchy `>= 10 pt`, `300 DPI` layout, `series_styles`, `panel_labels`, and `asset_mapping`).
- `synthetic_figure_spec.json`: Multi-panel figure-series specification with clean `0–100%` ticks, 1:1 `legend_entries`, consistent lowercase panel labels (`a`, `b`), self-contained captions, and exact data grounding.
- `synthetic_result.json`: Portable `result.json` with directory-prefixed relative POSIX `sources[]`, verified 64-hex SHA-256 digests, and structured typed `uncertainties[]` (`{id, category, severity, affected_ids, description}`).

## Verification Commands

```sh
python3 ../scripts/graphics_audit.py verify-series \
  --spec synthetic_figure_spec.json \
  --style-config synthetic_style_config.json \
  --data synthetic_series_data.csv

python3 ../scripts/graphics_audit.py verify-result \
  --result synthetic_result.json \
  --base-dir ..
```
