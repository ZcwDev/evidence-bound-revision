# Synthetic Walkthrough (Text-Only Reference)

> Synthetic example illustrating the 1-pass G04 r2 workflow without storing `.svg`/`.png` files in `submission/`.

## Step 1: Repair Plan (`/app/work/repair_plan.json`)
```json
{
  "glossary": {
    "Specific Capacity": "比容量",
    "Cycle Number": "循环次数"
  },
  "repairs": [
    {
      "id": "r1",
      "match_id": "title",
      "after": "LiNbO₃ 涂层电极比容量随温度变化 (25 °C)",
      "edit_type": "tofu_and_symbol_repair",
      "reason": "Restore subscript, degree symbol, and remove tofu"
    },
    {
      "id": "r2",
      "match_id": "y_label",
      "after": "比容量 (Specific Capacity, mAh g⁻¹)",
      "edit_type": "bilingual_typesetting",
      "reason": "Add bilingual axis label with exact superscript unit"
    }
  ]
}
```

## Step 2: Surgical Apply & Single-Pass Audit
```sh
python3 /skills/weekly-skill/scripts/svg_text_repair.py apply \
  --input /input/battery_plot.svg --plan /app/work/repair_plan.json \
  --output /app/output/battery_plot_repaired.svg --ledger /app/work/repair_ledger.json

python3 /skills/weekly-skill/scripts/text_repair_audit.py audit \
  --svg /app/output/battery_plot_repaired.svg --source-svg /input/battery_plot.svg \
  --result /app/output/result.json --ledger /app/work/repair_ledger.json \
  --base-dir /app/output -o /app/work/audit_report.json
```

Returns `ok: true`, `error_count: 0`, and `non_text_preserved: true`.
