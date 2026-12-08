# Bilingual Scientific Figure Text Repair & Typesetting (G04)

This Skill guides an AI agent through deterministic **bilingual (Chinese/English) text repair and typesetting** in scientific figures (`SVG` and `PNG`) while strictly preserving scientific values, physical units, chemical formulas, bilingual terminology consistency, and non-text vector/raster artwork.

## Components

| File | Purpose |
| --- | --- |
| `SKILL.md` | Domain-first operational workflow and 3-gate audit instructions. |
| `scripts/svg_text_repair.py` | Pure Python 3.9+ stdlib helper: `inspect`, `check-fonts`, and bbox-tight `apply` with automatic CJK+Latin font-fallback injection and before->after repair ledger export. |
| `scripts/text_repair_audit.py` | Pure Python 3.9+ stdlib 3-gate non-blocking audit CLI (`verify-ledger`, `verify-figure`, `verify-result`). Exits `0` by default; pass `--strict` to exit `1` on errors. |
| `references/scorecard.md` | Pre-delivery G04 quality checklist covering typography, scientific fidelity, geometry, and honesty. |
| `example/README.md` | Text-only synthetic walkthrough illustrating the repair plan, ledger, and 3-gate audit. |

## CLI Reference (Sandbox Absolute Paths)

1. **Inspect source SVG text & defects**:
   ```sh
   python3 /skills/weekly-skill/scripts/svg_text_repair.py inspect --input /input/figure.svg -o /app/work/text_inventory.json
   ```
2. **Probe system CJK fonts before rasterizing to PNG**:
   ```sh
   python3 /skills/weekly-skill/scripts/svg_text_repair.py check-fonts -o /app/work/font_probe.json
   ```
3. **Apply bbox-tight SVG text repairs & emit before->after ledger**:
   ```sh
   python3 /skills/weekly-skill/scripts/svg_text_repair.py apply --input /input/figure.svg --plan /app/work/repair_plan.json --output /app/output/figure_repaired.svg --ledger /app/work/repair_ledger.json
   ```
4. **Run 3-Gate Non-Blocking Audit**:
   ```sh
   python3 /skills/weekly-skill/scripts/text_repair_audit.py verify-ledger --ledger /app/work/repair_ledger.json -o /app/work/ledger_audit.json
   python3 /skills/weekly-skill/scripts/text_repair_audit.py verify-figure --svg /app/output/figure_repaired.svg --source-svg /input/figure.svg --ledger /app/work/repair_ledger.json -o /app/work/figure_audit.json
   python3 /skills/weekly-skill/scripts/text_repair_audit.py verify-result --result /app/output/result.json --base-dir /app/output -o /app/work/result_audit.json
   ```

## Recommended Bilingual Font Fallback Stacks

- **Sans-serif (default for plots & diagrams)**:
  `"Noto Sans CJK SC", "Source Han Sans SC", "PingFang SC", "Microsoft YaHei", "WenQuanYi Zen Hei", "DejaVu Sans", Arial, sans-serif`
- **Serif (for formal publication captions/tables)**:
  `"Noto Serif CJK SC", "Source Han Serif SC", "Songti SC", "SimSun", "DejaVu Serif", "Times New Roman", serif`

## Hard Error Codes (`text_repair_audit.py`)

- `RESIDUAL_TOFU_OR_PUA`: Residual `□`, `▯`, `⬜`, `\ufffd`, Private Use Area, or control character.
- `RESIDUAL_MOJIBAKE`: Residual UTF-8/GBK/Latin-1 mojibake byte pattern.
- `BROKEN_MARKUP_OR_SUBSCRIPT`: Unrendered HTML entity (`&amp;mu;`) or raw ASCII `_{2}`/`^{2}`.
- `NUMERIC_DRIFT` / `UNIT_DRIFT` / `FORMULA_DRIFT`: Unintended mutation of numbers, physical units, or chemical formulas during text repair (unless `allow_numeric_change: true`).
- `TERMINOLOGY_INCONSISTENCY`: Same English term mapped to multiple Chinese translations (or vice versa) across labels, legends, or titles.
- `MISSING_CJK_FONT_FALLBACK`: CJK `<text>` node lacks a CJK font family fallback.
- `VIEWBOX_CLIPPING` / `TEXT_COLLISION` / `DATA_COLLISION`: Text bounding box clips outside `viewBox` or overlaps another text label or protected data region.
- `COLLATERAL_ARTWORK_DRIFT`: Non-text SVG vector artwork (`<path>`, `<circle>`, `<rect>`, `<line>`, `viewBox`, etc.) changed between source and repaired SVG.
- `MISSING_REPAIR_LEDGER` / `BROKEN_SVG_XML` / `BROKEN_RESULT_JSON` / `HONESTY_GATE_VIOLATION`.
