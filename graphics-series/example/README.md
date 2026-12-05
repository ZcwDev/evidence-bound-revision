# Synthetic Example — Scientific Figure Series Unification

> **Notice:** All files in this directory are **clearly synthetic** demonstration fixtures created solely to illustrate data-grounding specs, reusable style configurations, and `result.json` contracts. They do not represent any real competition test case, and no binary `.png` or `.svg` files are stored inside `submission/`.

## Files

- `synthetic_series_data.csv`: Synthetic raw time-series measurements (`mg/L`) with standard deviation (`sd`) and one explicit `NA` cell (`t=40`) to illustrate the no-silent-zero-fill rule.
- `synthetic_style_config.json`: Reusable series-level style configuration (Okabe-Ito colorblind-safe palette, `DejaVu Sans` typography `>= 10 pt`, stroke rules, and `asset_mapping`).
- `synthetic_figure_spec.json`: Synthetic figure-series specification grounded in `synthetic_series_data.csv` and bound to `synthetic_style_config.json`.
- `synthetic_result.json`: Portable `result.json` demonstrating relative `sources` with SHA-256 digests, rendered preview references, reusable `style_config` reference, and structured typed `uncertainties` (with `status: "partial"` because no binary preview file is bundled inside the text-only Skill package).

## Verification Commands

```sh
python3 ../scripts/graphics_audit.py verify-data-grounding \
  --spec synthetic_figure_spec.json \
  --data synthetic_series_data.csv \
  --style-config synthetic_style_config.json

python3 ../scripts/graphics_audit.py verify-result \
  --result synthetic_result.json
```
