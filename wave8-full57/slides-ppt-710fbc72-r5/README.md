# Academic Template Slides & Evidence Mapping (`evidence-mapped-template-slides`)

Skill package for adapting academic presentations to a supplied PowerPoint template (`.pptx` / `.potx`), enforcing publication-grade narrative arc and visual hierarchy, preserving native slide masters/layouts/placeholders, keeping full on-slide/footer source locators, generating non-blank rendered PDF/PNG previews, and auditing OOXML geometry, readability, numeric grounding, and Harbor `result.json` outputs deterministically.

## Directory Layout

- `SKILL.md` — Agent execution instructions and workflow contract (using absolute `/skills/weekly-skill/...` paths).
- `scripts/slides_audit.py` — Pure Python 3.9+ stdlib deterministic auditor (`inspect-pptx`, `verify-grounding`, `verify-result`). Non-blocking by default (`exit 0` with structured `errors` + `warnings`); pass `--strict` to exit `1` on errors.
- `fill_template.py` — Pure stdlib helper for replacing unique literal `{{TOKEN}}` markers in slide/notes XML without altering themes, masters, or relationships.
- `fill_placeholders.py` — `python-pptx` helper for populating verified native text placeholders and speaker notes by slide number and placeholder index.
- `check_render.py` — `pdftotext` helper for verifying that expected visible text chunks appear on each rendered PDF page.
- `references/scorecard.md` — 6-dimension academic slide quality and audit scorecard.
- `example/` — Minimal synthetic example (`slide_plan.json`, `evidence.json`, `result.json`, `README.md`) illustrating schemas and CLI usage (clearly marked as synthetic, not formal case output).

## Prerequisites

- **Required (always available)**: Python 3.9+ standard library (`scripts/slides_audit.py`, `fill_template.py`).
- **Recommended for editing & rendering**:
  - `python-pptx` (for `fill_placeholders.py` and native table/chart/placeholder manipulation)
  - LibreOffice (`soffice --headless --convert-to pdf`) for `.pptx` -> `.pdf` rendering
  - Poppler (`pdftoppm`, `pdftotext`) for `.pdf` -> `.png` previews and `check_render.py`

## Quick Usage

### 1. Edit / Adapt the Template
- **Literal marker tokens** (when starter deck already contains unique `{{MARKER}}` runs):
  ```bash
  python3 /skills/weekly-skill/fill_template.py starter.pptx map.json /app/output/deck.pptx
  ```
- **Unmarked native placeholders + speaker notes**:
  ```bash
  python3 /skills/weekly-skill/fill_placeholders.py starter.pptx native.json /app/output/deck.pptx
  ```

### 2. Render Previews
```bash
soffice --headless --convert-to pdf /app/output/deck.pptx --outdir /app/output
pdftoppm -png -r 150 /app/output/deck.pdf /app/output/slide
python3 /skills/weekly-skill/check_render.py /app/output/deck.pdf /app/work/visible.json /app/work/render-review.json
```

### 3. Run Deterministic Audits (`/skills/weekly-skill/scripts/slides_audit.py`)
```bash
# Structural, wall-of-text, font/contrast, out-of-bounds/overlap, notes coverage, and PNG integrity/non-blankness audit
python3 /skills/weekly-skill/scripts/slides_audit.py inspect-pptx \
  --pptx /app/output/deck.pptx \
  --preview-dir /app/output \
  --json-out /app/work/inspect-report.json

# Slide numeric claims & full on-slide/footer source locator grounding audit
python3 /skills/weekly-skill/scripts/slides_audit.py verify-grounding \
  --pptx /app/output/deck.pptx \
  --evidence /app/output/evidence.json \
  --json-out /app/work/grounding-report.json

# Harbor result.json contract & preview reference audit (honors native output_contract verbatim)
python3 /skills/weekly-skill/scripts/slides_audit.py verify-result \
  --result /app/output/result.json \
  --base-dir /app/output \
  --json-out /app/work/result-report.json
```

Exit codes for `scripts/slides_audit.py`:
- Default (non-blocking): always exits `0` with structured JSON containing `"status"`, `"errors"`, `"warnings"`, and `"issues"` (so agents can inspect findings without tool-loop friction).
- With `--strict`: exits `0` when `"errors"` is empty, `1` when one or more `"errors"` are present, `2` on invalid CLI arguments.

## Failure Handling & Limitations

- **Missing renderer (`soffice` / `pdftoppm`)**: Do not fake previews. Record the exact missing tool in `result.json -> uncertainties`, set `status: "partial"`, and still run `inspect-pptx` (without `--preview-dir`) and `verify-grounding`.
- **Missing or ambiguous source data**: Never invent numbers or labels. Mark unresolved items in `uncertainties` and keep unverified claims off the slides.
- **Visual checks remain necessary**: `slides_audit.py` catches structural, density, font-size, sRGB contrast, bounding-box overflow/overlap, duplicate-title, speaker-note coverage, placeholder, blank/corrupt PNG, and on-slide locator defects deterministically, but rendered PNG/PDF pages should still be visually inspected for chart legibility and font fallback.
