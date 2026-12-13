---
name: bilingual-scientific-figure-text-repair
description: Surgical text-only SVG/vector scientific figure repair and CJK+Latin bilingual typesetting with byte-for-byte non-target geometry preservation, exact scientific notation/values, collision-free CJK+Latin typography, and a single-pass non-blocking audit.
---

# Scientific Figure Text Repair & Bilingual Typesetting (G04)

Operate directly on `/input/case.json`, `task.md`, `environment/resources.yaml`, and source figures under `/input`. Work in `/app/work` and deliver the repaired editable `.svg` (plus `>= 300 DPI` `.png` preview when a renderer is available) and `/app/output/result.json` honoring the native `output_contract` verbatim with an exact before/after text change log. Never mutate `/input` or alter non-target geometry.

## Surgical 1-Pass Repair & Bilingual Typesetting Workflow

1. **Inspect & Plan.** Read `case_id`, `output_contract`, target edits, and any bilingual glossary. Inspect source `<text>` nodes (`svg_text_repair.py inspect`) and classify every defect: tofu (`□`/`▯`/`\ufffd`), mojibake, typos, placeholders, and raw markup (`&amp;mu;`, `_{2}`, `degC`, `uM`).
2. **Surgical Text-Only SVG Edit & Zero Collateral Drift.** Apply edits via `/skills/weekly-skill/scripts/svg_text_repair.py apply` (which splices ONLY targeted `<text>`/`<tspan>` spans in raw SVG text). Strictly preserve ALL non-target SVG geometry (`<path>`, `<rect>`, `<circle>`, `<line>`, `<polygon>`, `<image>`, `viewBox`, coordinate transforms) byte-for-byte / attribute-for-attribute.
3. **Exact Scientific Notation & Values.** Restore clean Unicode subscripts/superscripts and symbols (`LiNbO₃`, `CO₂`, `H₂O`, `mAh g⁻¹`, `mA cm⁻²`, `°C`, `µm`, `±`, `α`, `β`, `Δ`). Preserve every numeric value, sign, tick, p-value, unit, and stoichiometry untouched unless explicitly authorized (`allow_numeric_change: true`).
4. **Bilingual CJK+Latin Typography & Collision-Free Layout.** Enforce a single canonical `en <-> zh` glossary across all labels. Apply an explicit CJK+Latin fallback stack (`'Noto Sans CJK SC', 'PingFang SC', 'Microsoft YaHei', 'DejaVu Sans', Arial, sans-serif`) so CJK glyphs never render as tofu (`□□□`). Maintain readable font sizes (`>= 8 pt` annotations, `>= 10 pt` axis labels) and size/anchor labels using CJK (`~1.0 em`) vs Latin (`~0.55 em`) width estimates so repaired text never clips outside `viewBox` or collides with neighboring labels/curves.
5. **Optional PNG Preview & Canonical `result.json`.** Pass `--render-png /app/output/<fig>.png --dpi 300` to `svg_text_repair.py apply` (uses `cairosvg`, `rsvg-convert`, or `inkscape` if available). Write `/app/output/result.json` using portable relative artifact paths, source SHA256 provenance, and the exact before/after text change log (`repairs[]` or `repair_ledger`). If source raster text is illegible or CJK fonts are unavailable for PNG rasterization, honestly report `status` as `"partial"` or `"needs_verification"` with `uncertainties[]`.

## Single-Pass Non-Blocking Audit (Run At Most Once)

Pure Python 3.9+ stdlib CLI (exits `0` by default with structured JSON `{ok, error_count, warning_count, errors, warnings, summary}`; pass `--strict` in CI/tests to exit `1` on errors):

```sh
python3 /skills/weekly-skill/scripts/svg_text_repair.py apply \
  --input /input/figure.svg --plan /app/work/repair_plan.json \
  --output /app/output/figure_repaired.svg --ledger /app/work/repair_ledger.json

python3 /skills/weekly-skill/scripts/text_repair_audit.py audit \
  --svg /app/output/figure_repaired.svg --source-svg /input/figure.svg \
  --result /app/output/result.json --ledger /app/work/repair_ledger.json \
  --base-dir /app/output -o /app/work/audit_report.json
```

This single audit verifies: non-target geometry SHA/count preservation, CJK+Latin font-stack presence, readable font sizes, zero leftover tofu/mojibake/markup/placeholders, zero `viewBox` clipping or label collisions, exact numeric/unit/formula preservation, bilingual glossary consistency, and `result.json` change-log & honesty compliance.

## References & Scope Boundaries

- CLI reference: [README.md](README.md) | Rubric: [references/scorecard.md](references/scorecard.md) | Synthetic walkthrough: [example/README.md](example/README.md)
- Out of scope: altering plotted data/curves/geometry, guessing illegible raster text, shipping tofu boxes, or mutating `/input`.
- Package boundary: pure UTF-8 text files (`.md`, `.py`) only; zero `.svg`/`.png`/binaries/symlinks/`__pycache__` in `submission/`.
