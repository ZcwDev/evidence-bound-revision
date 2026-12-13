# Scientific Literature Translation Skill (`literature-translation`)

A reusable, verifiable scientific literature translation Skill designed for bilingual academic translation with locked terminology enforcement, semantic paragraph alignment, math/unit/citation/negation preservation, and deterministic fidelity auditing.

## Package Structure
- `SKILL.md` — Core agent workflow and domain execution rules (installed at `/skills/weekly-skill/SKILL.md`).
- `scripts/translation_audit.py` — Pure Python 3.9+ stdlib CLI providing:
  - `segment`: Deterministic semantic segmentation, cross-line de-hyphenation, and `P001..Pnnn` alignment indexing.
  - `audit`: Non-blocking-by-default (`exit 0`, `--strict` exits `1`) fidelity auditor covering numbers/units/signs/inequalities/error bars, chemical formulas & gene/protein symbols, citations & cross-references, LaTeX math, locked glossary consistency, negation/hedging polarity, paragraph completeness, hallucinated numeric claims, and honest `status: "partial"`.
- `references/translation-protocol.md` — Glossary schema, EN/ZH hedging & negation mapping, untranslatable identifier rules, and exception handling matrix.
- `example/` — Minimal illustrative input/output example (`[EXAMPLE ONLY]`).

## Dependencies & Runtime Requirements
- **Required**: Python 3.9+ standard library only (`scripts/translation_audit.py` has zero third-party dependencies).
- **Optional (for PDF / scanned inputs)**: `pdftotext`, `pdftoppm`, `tesseract` (preinstalled in the Harbor evaluation environment).

## CLI Usage

```bash
# 1. Segment source text/markdown/JSON into semantic P001..Pnnn units
python3 /skills/weekly-skill/scripts/translation_audit.py segment \
  --input /input/paper.txt \
  --output /app/work/segments.json \
  --case-id case-001

# 2. Audit bilingual translation result.json (exits 0 by default; add --strict for CI)
python3 /skills/weekly-skill/scripts/translation_audit.py audit \
  --result /app/output/result.json \
  --source /app/work/segments.json \
  --glossary /app/work/glossary.json \
  --report /app/work/audit_report.json
```

## Contract Compatibility & Limitations
- Honors any native `output_contract` fields verbatim (`paragraphs`, `aligned_paragraphs`, `bilingual_paragraphs`, `translations`, `segments`, or nested `sections`).
- Accepts `/input/...`, `/app/...`, and relative paths; accepts plain-string or object `sources[]` and `uncertainties[]`; verifies `sha256` only when declared on an accessible file.
- **Limitations**: Automated checks catch structural, numeric, unit, citation, LaTeX, glossary, and clear negation/hedging failures, but nuanced domain-specific semantic shifts or blurry image-only equations still require human confirmation via `manual_review_checklist`.
