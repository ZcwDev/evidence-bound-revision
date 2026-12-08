---
name: bilingual-scientific-figure-text-repair
description: Repair garbled CJK/English text, broken scientific symbols/subscripts/superscripts, and bilingual typography in scientific figures (SVG/PNG) with bbox-tight replacement, CJK+Latin font fallback pairing, zero collateral artwork drift, strict numeric/unit/formula preservation, and a 3-gate non-blocking audit.
---

# Scientific Figure Text Repair & Bilingual Typesetting (G04)

## START HERE — run the generator, then audit

```sh
python3 /skills/weekly-skill/scripts/svg_text_repair.py harbor --case /input/case.json --output-dir /app/output
```

Applies the case's `repair_plan` (or `repair_plan.json` next to the case) to the source SVG, writes the repaired SVG + before/after ledger + PNG preview + contract-complete result.json; numbers and formulas are never altered. Public example: `skills/example_run.sh`.


Operate directly on `/input/case.json`, `task.md`, `environment/resources.yaml`, and all source figure/glossary files under `/input`. Work in `/app/work` and deliver repaired editable `.svg` (and `>= 300 DPI` `.png` when requested), a before->after repair ledger, and `/app/output/result.json`. Never mutate `/input`, never alter non-text artwork/data, and never fabricate illegible text.

## Bilingual Text Repair & Typesetting Workflow

1. **Contract, Defect Inventory & Font Probe.** Read `case_id`, native `output_contract` (preserve verbatim), target edit list, and any bilingual glossary. Inspect source SVG text with `/skills/weekly-skill/scripts/svg_text_repair.py inspect` and probe system CJK fonts via `check-fonts` before rasterizing. Classify every defect: tofu (`□`/`▯`/`\ufffd`), PUA/control chars, UTF-8/GBK mojibake, misspelled English/Chinese terms, and broken entities/scripts (`&amp;mu;`, `_{2}`, `uM`, `degC`).
2. **Scientific Symbol, Subscript/Superscript & Value Integrity.** Restore proper Unicode or `<tspan baseline-shift="sub|super">` notation for chemical formulas (`H₂O`, `CO₂`, `SO₄²⁻`, `Fe³⁺`, `TiO₂`), physical units (`μm`, `μM`, `°C`, `mA cm⁻²`, `mAh g⁻¹`, `10⁻³`), and Greek/math symbols (`α`, `β`, `γ`, `Δ`, `λ`, `Ω`, `±`, `×`, `≤`, `≥`, `Å`). Preserve every numeric value, tick, p-value, unit magnitude, and stoichiometry untouched unless the case explicitly authorizes a value fix (`allow_numeric_change: true`).
3. **Bilingual Terminology Consistency.** Build a single canonical `en <-> zh` glossary before editing and apply it identically across panel titles, axis labels, legends, callouts, and annotations. Never translate the same English term into two different Chinese terms (or vice versa) within a figure or multi-panel series.
4. **CJK+Latin Typography & Font Fallback Pairing.** Pair matching sans-serif (or serif) CJK and Latin families in `font-family` (e.g., `"Noto Sans CJK SC", "Source Han Sans SC", "PingFang SC", "Microsoft YaHei", "WenQuanYi Zen Hei", "DejaVu Sans", Arial, sans-serif`) and keep SVG `<text>` editable (`svg.fonttype = "none"`). Use balanced bilingual layouts — stacked (`中文\nEnglish`, `1.25–1.4em` line-height), inline (`中文 (English)`), or mirrored dual-version — respecting full-width CJK (`~1.0 em`) vs Latin (`~0.56 em`) metrics so no label clips outside `viewBox` or collides with data/neighboring text.
5. **Bbox-Tight Replacement & Zero Collateral Artwork Drift.** For vector SVGs, apply repairs via `/skills/weekly-skill/scripts/svg_text_repair.py apply` so ONLY designated `<text>`/`<tspan>` nodes change while all `<path>`, `<circle>`, `<rect>`, `<line>`, curves, axes, scale bars, and `viewBox` stay byte-identical structurally. For raster inputs, sample local background and replace strictly inside tight text bboxes while logging `[x, y, w, h]` in the repair ledger.
6. **Honest Partial / Needs-Verification Reporting.** If source raster text is too blurry/illegible to transcribe unambiguously, or headless PNG rendering lacks system CJK fonts (risking tofu in PNG), report `status` as `"partial"` or `"needs_verification"` and document the exact gap in `uncertainties[]`. Honor native `output_contract` fields verbatim in `/app/output/result.json` (accepting `/input/...`, `/app/...`, relative paths, plain-string or object `sources`/`uncertainties`, and optional `sha256`).

## 3-Gate Non-Blocking Audit CLI (`/skills/weekly-skill/scripts/text_repair_audit.py`)

Helper repair CLI: `python3 /skills/weekly-skill/scripts/svg_text_repair.py apply --input /input/figure.svg --plan /app/work/repair_plan.json --output /app/output/figure_repaired.svg --ledger /app/work/repair_ledger.json` (plus `inspect` and `check-fonts`).

Pure Python 3.9+ stdlib audit CLI (non-blocking by default: exits `0` with structured `errors`/`warnings` JSON; pass `--strict` in CI/tests to exit `1` on errors). Run at most **3 times per case**:

- **Gate 1 — Repair Ledger, Value/Unit/Formula & Terminology Audit (`verify-ledger`)**:
  ```sh
  python3 /skills/weekly-skill/scripts/text_repair_audit.py verify-ledger --ledger /app/work/repair_ledger.json -o /app/work/ledger_audit.json
  ```
  Verifies before->after ledger completeness, zero residual tofu/PUA/mojibake/raw-markup, zero unintended numeric/unit/formula drift, and strict bilingual glossary consistency.
- **Gate 2 — Repaired SVG/PNG Typography, Bbox & Artwork Preservation (`verify-figure`)**:
  ```sh
  python3 /skills/weekly-skill/scripts/text_repair_audit.py verify-figure --svg /app/output/figure_repaired.svg --source-svg /input/figure.svg --ledger /app/work/repair_ledger.json --png /app/output/figure_repaired.png -o /app/work/figure_audit.json
  ```
  Checks XML/viewBox validity, CJK+Latin font fallback, CJK-aware bbox clipping and text/data collisions, structural non-text artwork identity against `--source-svg`, and PNG `>= 300 DPI`.
- **Gate 3 — Contract, Provenance & Honesty Gate (`verify-result`)**:
  ```sh
  python3 /skills/weekly-skill/scripts/text_repair_audit.py verify-result --result /app/output/result.json --base-dir /app/output -o /app/work/result_audit.json
  ```
  Validates native `output_contract` fields, `/input/...` & `/app/...` paths, plain-string or object `sources`/`uncertainties`, optional `sha256`, repair ledger linkage, and honest `partial`/`needs_verification` status when illegible text or missing CJK fonts occur.

## References & Synthetic Example

- Full CLI & bilingual typography reference: [README.md](README.md)
- Pre-delivery G04 rubric scorecard: [references/scorecard.md](references/scorecard.md)
- Clearly synthetic text-only walkthrough: [example/README.md](example/README.md)

## Scope Boundaries

- Out of scope: altering plotted data/curves/axes, guessing illegible raster labels, silently shipping tofu boxes, or mutating `/input`.
- Package guarantee: pure UTF-8 text files (`.md`, `.py`), zero `.svg`/`.xml`/`.png`/binaries/symlinks/`__pycache__` in `submission/`.
