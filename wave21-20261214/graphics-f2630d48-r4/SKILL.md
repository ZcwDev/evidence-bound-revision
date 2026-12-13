---
name: bilingual-scientific-figure-text-repair
description: Repair garbled CJK/English text, broken scientific symbols/subscripts/superscripts, and bilingual typography in scientific figures (SVG/PNG) with bbox-tight replacement, CJK+Latin font fallback pairing, bilingual width-collision control, zero collateral artwork drift, strict numeric/unit/formula preservation, portable outputs, and a 3-gate non-blocking audit.
---

# Scientific Figure Text Repair & Bilingual Typesetting (G04)

Operate directly on `/input/case.json`, `task.md`, `environment/resources.yaml`, and all source figure/glossary files under `/input`. Work in `/app/work` and deliver repaired editable `.svg` plus mandatory `>= 300 DPI` `.png` whenever requested, a before->after repair ledger, and exactly one canonical compact `/app/output/result.json`. Never mutate `/input`, never alter non-text artwork/data, and never fabricate illegible text.

## Bilingual Text Repair & Typesetting Workflow

1. **Contract, Defect Inventory & Font Probe.** Read `case_id`, native `output_contract` (preserve verbatim), target edit list, and any bilingual glossary. Inspect source SVG text with `/skills/weekly-skill/scripts/svg_text_repair.py inspect` and run the `check-fonts` pre-render probe before rasterizing. Classify every defect: tofu (`□`/`▯`/`\ufffd`), PUA/control chars, UTF-8/GBK mojibake, misspelled English/Chinese terms, and broken entities/scripts (`&amp;mu;`, `_{2}`, `uM`, `degC`).
   - **Language contract:** Confirm requested output language version(s) from `case.json`/`task.md` before editing; emit exactly zh/en/bilingual requested and never convert an English-fixed figure to Chinese just because the prompt is Chinese.
2. **Scientific Symbol, Subscript/Superscript & Value Integrity.** Restore proper Unicode or `<tspan baseline-shift="sub|super">` notation for formulas (`H₂O`, `CO₂`, `SO₄²⁻`, `Fe³⁺`, `TiO₂`), units (`μm`, `μM`, `°C`, `mA cm⁻²`, `mAh g⁻¹`, `10⁻³`), and Greek/math symbols (`α`, `β`, `γ`, `Δ`, `λ`, `Ω`, `±`, `×`, `≤`, `≥`, `Å`). Preserve every numeric value, tick, p-value, unit magnitude, and stoichiometry unless `allow_numeric_change: true`.
3. **Bilingual Terminology Consistency.** Build one canonical `en <-> zh` glossary before editing and apply it identically to panel titles, axis labels, legends, callouts, and annotations. Never translate the same term into two different Chinese/English variants within a figure or multi-panel series.
   - **Fidelity guard:** Use only the provided/confirmed glossary for translations; never invent scientific translations and never shorten labels by dropping scientific qualifiers or units.
4. **CJK+Latin Fallback Stack & Bilingual Width-Expansion Check.** Set an explicit fallback stack `font-family="'Noto Sans CJK SC','PingFang SC','DejaVu Sans',Arial,sans-serif"` and keep SVG `<text>` editable (`svg.fonttype="none"`). Before delivery, run a bilingual width-expansion collision check on every label: estimate CJK `~1.0em` vs Latin `~0.56em`, cover stacked (`1.25–1.4em` line-height), inline, and mirrored layouts, expand the text bbox for both languages, and verify no overflow outside `viewBox` and no overlap with axis tick labels, legend boxes, neighboring text, or data.
5. **Bbox-Tight Replacement & Zero Collateral Artwork Drift.** For vector SVGs, apply repairs via `/skills/weekly-skill/scripts/svg_text_repair.py apply` so ONLY designated `<text>`/`<tspan>` nodes change while all `<path>`, `<circle>`, `<rect>`, `<line>`, curves, axes, scale bars, and `viewBox` stay byte-identical structurally. For raster inputs, sample local background and replace strictly inside tight text bboxes while logging `[x, y, w, h]`.
6. **Honest Partial / Needs-Verification Reporting.** If raster text is too blurry/illegible to transcribe unambiguously, or headless PNG rendering lacks CJK fonts, report `status` as `"partial"` or `"needs_verification"` with the exact gap in `uncertainties[]`. Honor native `output_contract` fields verbatim, including plain-string or object `sources`/`uncertainties` and optional `sha256`.
7. **Portable Paths & Compact Single-Copy `result.json`.** Write exactly one canonical compact `/app/output/result.json`; do not create duplicate result copies or embed host-specific absolute paths. Prefer relative deliverable paths, resolving `/input/...` or `/app/...` only where the native contract requires them, and keep ledger/output references portable.
8. **`case_id` & Native Contract Fields.** Ensure exactly one canonical compact `/app/output/result.json` includes `case_id` plus every native `output_contract` field with contract-prescribed types, names, and shapes.

## 3-Gate Non-Blocking Audit CLI (`/skills/weekly-skill/scripts/text_repair_audit.py`)

Helper repair CLI: `python3 /skills/weekly-skill/scripts/svg_text_repair.py apply --input /input/figure.svg --plan /app/work/repair_plan.json --output /app/output/figure_repaired.svg --ledger /app/work/repair_ledger.json` (plus `inspect` and `check-fonts`).

Pure Python 3.9+ stdlib audit CLI (non-blocking by default: exits `0` with structured `errors`/`warnings` JSON; pass `--strict` in CI/tests to exit `1` on errors). Run at most **3 times per case**:

- **Gate 1 — Repair Ledger, Value/Unit/Formula & Terminology Audit (`verify-ledger`)**:
  ```sh
  python3 /skills/weekly-skill/scripts/text_repair_audit.py verify-ledger --ledger /app/work/repair_ledger.json -o /app/work/ledger_audit.json
  ```
  Verifies before->after ledger completeness, zero residual tofu/PUA/mojibake/raw-markup, zero unintended numeric/unit/formula drift, and bilingual glossary consistency.
- **Gate 2 — Repaired SVG/PNG Typography, Bbox & Artwork Preservation (`verify-figure`)**:
  ```sh
  python3 /skills/weekly-skill/scripts/text_repair_audit.py verify-figure --svg /app/output/figure_repaired.svg --source-svg /input/figure.svg --ledger /app/work/repair_ledger.json --png /app/output/figure_repaired.png -o /app/work/figure_audit.json
  ```
  Checks XML/viewBox validity, explicit CJK+Latin font fallback, bilingual width-expansion clipping/collision against ticks and legend boxes, structural non-text artwork identity, and PNG `>= 300 DPI`.
- **Gate 3 — Contract, Provenance, Portability & Honesty Gate (`verify-result`)**:
  ```sh
  python3 /skills/weekly-skill/scripts/text_repair_audit.py verify-result --result /app/output/result.json --base-dir /app/output -o /app/work/result_audit.json
  ```
  Validates native `output_contract` fields, contract-appropriate `/input`/`/app` or relative paths, no absolute host-path leaks, compact single-copy `result.json`, `sources`/`uncertainties` shapes, optional `sha256`, ledger linkage, and honest `partial`/`needs_verification` status.

## References & Synthetic Example

- Full CLI & bilingual typography reference: [README.md](README.md)
- Pre-delivery G04 rubric scorecard: [references/scorecard.md](references/scorecard.md)
- Clearly synthetic text-only walkthrough: [example/README.md](example/README.md)

## Scope Boundaries

- Out of scope: altering plotted data/curves/axes, guessing illegible raster labels, silently shipping tofu boxes, or mutating `/input`.
- Package guarantee: pure UTF-8 text files (`.md`, `.py`), zero `.svg`/`.xml`/`.png`/binaries/symlinks/`__pycache__` in `submission/`.
- **Submission package root:** Mandatory `SUBMISSION.md` (好任务/好作品/好效果) and `GITHUB_URL.txt` with the public GitHub work link on its first line (optional relative path on line 2).
- **Text-only package & credentials:** Accepted text types include `.md`, `.txt`, `.json`, `.yaml/.yml`, `.toml`, `.csv`, `.tex`, `.py`, `.sh`, `.js`, `.html`, `.css`, `.svg`, and `LICENSE`; no binary/image files and no secrets/API keys.
