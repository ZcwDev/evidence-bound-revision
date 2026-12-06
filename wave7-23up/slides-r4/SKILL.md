---
name: evidence-mapped-template-slides
description: Adapt academic presentations to a supplied PPTX/POTX template while preserving native masters/layouts, enforcing full on-slide/footer source locators, generating non-blank rendered PDF/PNG previews, and auditing layout, readability, scientific grounding, and Harbor result.json outputs deterministically.
---

# Academic Template Slides & Evidence Mapping

## 1. Read Real Inputs First
Read `/input/case.json`, `task.md`, and every referenced paper, figure, table, starter `.pptx`, or `.potx` template. Never infer numbers, discipline, or template structure from filenames. Extract fixed constraints before editing:
- Audience, talk duration, fixed slide count, and mandatory slide types/layouts
- Starter deck vs. clean template (`.pptx` vs. `.potx`) and recurring logos/footers/fonts
- Exact `output_contract` fields and output directory (default `/app/output`; scratch in `/app/work`)

## 2. Build a Slide-by-Slide Claim & Evidence Map
Draft `evidence.json` (in `/app/work` or `/app/output`) before editing any slide. For every slide record:
- Slide number, target layout name, audience question, and one defensible core claim
- Full source locator (`file`, PDF page, section, figure panel, or table row — e.g., `paper.pdf#page=6, Section 3.2, Table 2`)
- Exact numeric metrics (values, units, denominators, cohorts, error bars/p-values) and qualifiers
- Planned editable visual (native table, editable chart, or aspect-locked figure) and speaking time

Keep unsupported claims out of the deck. If extracted PDF text mangles symbols or multi-column tables, inspect the rendered source pages directly. Recompute derived values and preserve original units and scope limits.

## 3. Adapt the Actual Template into a Real Editable `.pptx`
Inventory slide dimensions, masters, layouts, placeholder `(idx, type, name)`, theme fonts/colors, and fixed elements before editing. Keep original inputs untouched.
- **Inherit native layouts**: Reuse supplied starter/template layouts and fill native placeholders rather than drawing disconnected boxes over blank slides.
- **Optional helper scripts** (in this skill directory):
  - Unique literal `{{MARKER}}` tokens in a starter deck: `python3 fill_template.py starter.pptx map.json final.pptx` (pure stdlib; preserves untouched ZIP parts, themes, masters, and rels). Never inject markers just to use it.
  - Native text placeholders + speaker notes: `python3 fill_placeholders.py starter.pptx native.json final.pptx` (`python-pptx`; fails fast on index/text mismatch).
  - Charts, tables, and figures: edit natively with `python-pptx` or Office tooling; preserve aspect ratios, axis labels, and numbering; avoid flattened screenshots for editable text/tables.
- **Full on-slide/footer source locators**: Keep complete page/table/figure/section locators directly visible on the slide or its footer (e.g., `Source: Section 3.2, Page 6, Table 2`). Never shorten `Section 3.2, Page 6` to `Section 3.2` on-slide while moving `Page 6` only to speaker notes.
- **Visual layout & readability discipline**: Keep `<= 6` body bullets/slide, `<= 600` visible chars/slide, body/table font `>= 12pt`, WCAG contrast `>= 4.5:1` (`>= 3.0:1` for large text), unique titles across slides, and concise speaker notes (`>= 80%` slide coverage). Condense copy before shrinking fonts.

## 4. Render Real PDF/PNG Previews & Visually Inspect
Accompany every editable `.pptx` deliverable with real rendered previews in `/app/output` (`deck.pdf` and per-slide `slide-*.png`):
```bash
soffice --headless --convert-to pdf /app/output/deck.pptx --outdir /app/output
pdftoppm -png -r 150 /app/output/deck.pdf /app/output/slide
```
- Optional PDF text cross-check: `python3 check_render.py /app/output/deck.pdf /app/work/visible.json /app/work/render-review.json`.
- Inspect rendered pages for clipped text, overlaps, font fallback, distorted aspect ratios, missing images, blank renders, and footer/logo drift. Fix issues in the `.pptx` and re-render until clean.

## 5. Run Deterministic Verification (`scripts/slides_audit.py`)
Run all three pure-stdlib audit gates before finalizing:
```bash
python3 scripts/slides_audit.py inspect-pptx --pptx /app/output/deck.pptx --preview-dir /app/output
python3 scripts/slides_audit.py verify-grounding --pptx /app/output/deck.pptx --evidence /app/output/evidence.json
python3 scripts/slides_audit.py verify-result --result /app/output/result.json --base-dir /app/output
```
- `inspect-pptx` checks structure, overflow density (`<= 6` bullets, `<= 600` chars), body/table font `>= 12pt`, explicit sRGB contrast, slide-to-slide title uniqueness, speaker-note coverage, placeholder strings, and pure-Python PNG header/IDAT integrity & pixel non-blankness.
- `verify-grounding` checks slide numeric claims against `evidence.json` and verifies full page/table/figure/section source locators appear directly on visible slides or footers (not hidden only in speaker notes).
- `verify-result` validates `case_id`, `status`, `sources`, `uncertainties`, and preview artifact references.

Fix every failure (exit code `1`) and re-run. See `references/scorecard.md` for the full 6-dimension checklist.

## 6. Deliver `result.json` & Report Partial/Missing Assets Honestly
Save early honest partial deliverables under `/app/output` and refine incrementally within budget.
- Populate `/app/output/result.json` with `case_id`, all `output_contract` fields, `.pptx` and preview paths, `sources`, `uncertainties`, change/renderer log, and honest `status` (`completed`, `partial`, `failed`, or `blocked`).
- If a source file is missing, a figure is corrupt, a required font is unavailable, or no Office/PDF renderer is installed, **never fabricate data, fake previews, or claim full completion**. Set `status: "partial"` (or `"blocked"`/`"failed"`), log exact gaps in `uncertainties`, and separate verified from unverified items.
