# Synthetic Walkthrough (Text-Only Reference)

> Clearly synthetic example illustrating a G04 bilingual text repair workflow without storing any binary or `.svg` files inside `submission/`.

## Scenario (Synthetic)
A source scientific figure (`/input/catalyst_plot.svg`) has:
1. Title `id="title"`: `"CO_{2} 催化转化率□□ (25 degC)"` (raw ASCII subscript, tofu glyphs, ASCII `degC`, Latin-only `font-family="Arial"`).
2. Y-axis `id="ylabel"`: `"Conversion Rate (%)"` (needs bilingual label `"转化率 (Conversion Rate, %)"`).
3. Legend `id="leg1"`: `"TiO2 催化剂 (Catalyst, 10 uM)"` (needs Unicode `TiO₂` and `10 μM`).

## Step 1: Repair Plan (`/app/work/repair_plan.json`)
```json
{
  "glossary": {
    "Conversion Rate": "转化率",
    "Catalyst": "催化剂"
  },
  "repairs": [
    {
      "id": "r1",
      "match_id": "title",
      "after": "CO₂ 催化转化率 (25 °C)",
      "edit_type": "tofu_and_symbol_repair",
      "reason": "Fix tofu glyphs, ASCII subscript, and degC unit"
    },
    {
      "id": "r2",
      "match_id": "ylabel",
      "after": "转化率 (Conversion Rate, %)",
      "edit_type": "bilingual_typesetting",
      "reason": "Add Chinese-English bilingual axis label"
    },
    {
      "id": "r3",
      "match_id": "leg1",
      "after": "TiO₂ 催化剂 (Catalyst, 10 μM)",
      "edit_type": "symbol_repair",
      "reason": "Restore subscript and Greek micro symbol"
    }
  ]
}
```

## Step 2: Apply & Audit
```sh
python3 /skills/weekly-skill/scripts/svg_text_repair.py apply \
  --input /input/catalyst_plot.svg \
  --plan /app/work/repair_plan.json \
  --output /app/output/catalyst_plot_repaired.svg \
  --ledger /app/work/repair_ledger.json

python3 /skills/weekly-skill/scripts/text_repair_audit.py verify-ledger \
  --ledger /app/work/repair_ledger.json -o /app/work/ledger_audit.json

python3 /skills/weekly-skill/scripts/text_repair_audit.py verify-figure \
  --svg /app/output/catalyst_plot_repaired.svg \
  --source-svg /input/catalyst_plot.svg \
  --ledger /app/work/repair_ledger.json -o /app/work/figure_audit.json

python3 /skills/weekly-skill/scripts/text_repair_audit.py verify-result \
  --result /app/output/result.json --base-dir /app/output -o /app/work/result_audit.json
```

All three gates return `ok: true`, `error_count: 0`, and `non_text_preserved: true`.
