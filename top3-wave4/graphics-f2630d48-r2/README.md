# Bilingual Scientific Figure Text Repair & Typesetting (G04 r2)

Ultra-lean, deterministic **bilingual (Chinese/English) text repair and typesetting** Skill for scientific figures (`SVG` / optional `PNG` preview). Surgically patches ONLY targeted `<text>`/`<tspan>` spans in raw SVG text so 100% of non-target vector geometry remains byte-for-byte identical.

## Components

| File | Purpose |
| --- | --- |
| `SKILL.md` | Ultra-lean 1-pass workflow and single-call non-blocking audit instructions. |
| `scripts/svg_text_repair.py` | Pure Python 3.9+ stdlib helper: `inspect`, `check-fonts`, and surgical raw-span `apply` (with structured `before_attrs`/`after_attrs`, CJK+Latin font fallback, and optional `--render-png`). |
| `scripts/text_repair_audit.py` | Pure Python 3.9+ stdlib single-pass non-blocking `audit` CLI (exits `0` default; `--strict` exits `1` on errors). |
| `references/scorecard.md` | Pre-delivery G04 quality checklist. |
| `example/README.md` | Text-only synthetic walkthrough. |

## CLI Reference (Sandbox Absolute Paths)

1. **Inspect source SVG text & defects**:
   ```sh
   python3 /skills/weekly-skill/scripts/svg_text_repair.py inspect --input /input/figure.svg -o /app/work/text_inventory.json
   ```
2. **Apply surgical text-only SVG repairs (+ optional 300 DPI PNG preview) & emit ledger**:
   ```sh
   python3 /skills/weekly-skill/scripts/svg_text_repair.py apply \
     --input /input/figure.svg --plan /app/work/repair_plan.json \
     --output /app/output/figure_repaired.svg --ledger /app/work/repair_ledger.json
   ```
3. **Run Single-Pass Non-Blocking Audit (at most once)**:
   ```sh
   python3 /skills/weekly-skill/scripts/text_repair_audit.py audit \
     --svg /app/output/figure_repaired.svg --source-svg /input/figure.svg \
     --result /app/output/result.json --ledger /app/work/repair_ledger.json \
     --base-dir /app/output -o /app/work/audit_report.json
   ```

## Recommended Bilingual Font Fallback Stacks

- **Sans-serif (default)**: `'Noto Sans CJK SC', 'PingFang SC', 'Microsoft YaHei', 'DejaVu Sans', Arial, sans-serif`
- **Serif**: `'Noto Serif CJK SC', 'Songti SC', 'SimSun', 'DejaVu Serif', 'Times New Roman', serif`

## Error Codes (`text_repair_audit.py`)

- `COLLATERAL_ARTWORK_DRIFT`: Non-target SVG geometry (`<path>`, `<rect>`, `<circle>`, `<line>`, `<polygon>`, `<image>`, `viewBox`, transforms) SHA or element count changed.
- `MISSING_CJK_FONT_FALLBACK`: CJK `<text>` node lacks a CJK fallback font.
- `VIEWBOX_CLIPPING` / `TEXT_COLLISION` / `DATA_COLLISION`: Repaired text clips outside `viewBox` or overlaps neighboring labels/data.
- `RESIDUAL_TOFU_OR_PUA` / `RESIDUAL_MOJIBAKE` / `BROKEN_MARKUP_OR_SUBSCRIPT` / `RESIDUAL_PLACEHOLDER`: Leftover tofu, mojibake, raw ASCII markup, or placeholder tokens.
- `NUMERIC_DRIFT` / `UNIT_DRIFT` / `FORMULA_DRIFT`: Unintended mutation of numeric values, signs, units, or chemical formulas.
- `TERMINOLOGY_INCONSISTENCY` / `MISSING_CHANGE_LOG` / `HONESTY_GATE_VIOLATION` / `BROKEN_SVG_XML` / `BROKEN_RESULT_JSON`.
