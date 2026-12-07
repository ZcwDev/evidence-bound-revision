---
name: evidence-mapped-template-slides
description: Adapt academic presentations to a supplied PPTX/POTX template with publication-grade narrative arc, visual hierarchy, native master/layout inheritance, full on-slide/footer source locators, real PDF/PNG visual QA, and non-blocking deterministic OOXML & grounding audits.
---

# Academic Template Slides & Evidence Mapping

## 1. Read Real Inputs & Native Output Contract
Read `/input/case.json`, `task.md`, and every referenced paper, figure, table, starter `.pptx`, or `.potx` template directly—never infer discipline, numbers, or layout from filenames. Extract before editing:
- Audience, talk duration, fixed slide count, mandatory slide types/layouts, and recurring logos/footers/fonts.
- Starter deck vs. clean template (`.pptx` vs. `.potx`) and exact native `output_contract` fields (keep `/input` untouched; scratch in `/app/work`; final deliverables in `/app/output`).

## 2. Narrative Arc, 1-Message-Per-Slide & Evidence Map
Structure a clear scientific storyline: **research question -> method/setup -> core results -> ablations/limitations -> takeaway**. Draft `/app/work/evidence.json` (or `/app/output/evidence.json`) before editing any slide:
- Slide number, target layout, audience question, and **one defensible core message** per slide.
- Full source locator (`file#page=N, Section X, Table/Fig Y`), exact numeric metrics (values, units, denominators, cohorts, error bars, p-values), qualifiers, and speaking-time budget.
- Keep unsupported claims off slides. If PDF text extraction mangles equations or multi-column tables, inspect rendered source pages directly and recompute derived deltas/ratios while preserving original units and scope limits.

## 3. Template Inheritance, Visual Hierarchy & Layout Hygiene
Inventory slide dimensions, masters, layouts, placeholder `(idx, type, name)`, and theme fonts/colors first.
- **Inherit native layouts**: Reuse supplied starter/template layouts and native placeholders instead of drawing disconnected boxes over blank slides; edit tables, charts, and aspect-locked figures natively with `python-pptx` (no flattened text/table screenshots).
- **Optional helpers**:
  - Literal unique `{{MARKER}}` tokens in a starter deck: `python3 /skills/weekly-skill/fill_template.py starter.pptx map.json /app/output/deck.pptx` (pure stdlib; preserves untouched ZIP parts/masters). Never inject markers just to use it.
  - Native text placeholders + notes: `python3 /skills/weekly-skill/fill_placeholders.py starter.pptx native.json /app/output/deck.pptx` (`python-pptx`; fails fast on index/text mismatch).
- **Publication-grade readability & whitespace**: Enforce `<= 6` body bullets, `<= 120` words / `<= 600` visible chars per slide, body/table font `>= 12pt`, WCAG contrast `>= 4.5:1` (`>= 3.0:1` large text), unique slide titles, zero out-of-bounds or overlapping shapes, and concise speaker notes (`>= 80%` slide coverage). Condense copy before shrinking fonts; move derivations to speaker notes.
- **Full on-slide/footer source locators**: Keep complete page/table/figure/section locators visible on each slide or footer (e.g., `Source: Section 3.2, Page 6, Table 2`)—never drop `Page 6` into speaker notes alone.

## 4. Render Real PDF/PNG Previews & Visual QA
Generate real rendered previews in `/app/output` whenever LibreOffice/`pdftoppm` are available:
```bash
soffice --headless --convert-to pdf /app/output/deck.pptx --outdir /app/output
pdftoppm -png -r 150 /app/output/deck.pdf /app/output/slide
```
- Optional PDF text cross-check: `python3 /skills/weekly-skill/check_render.py /app/output/deck.pdf /app/work/visible.json /app/work/render-review.json`.
- Inspect rendered PNGs for clipped text, overlapping shapes, font fallback, distorted aspect ratios, blank renders, missing images, and footer/logo drift; fix in `.pptx` and re-render until clean.

## 5. Deterministic Audit (`/skills/weekly-skill/scripts/slides_audit.py`)
Run the pure-stdlib auditor before finalizing (exits `0` by default with structured `errors`/`warnings` JSON; pass `--strict` to exit `1` on errors):
```bash
python3 /skills/weekly-skill/scripts/slides_audit.py inspect-pptx --pptx /app/output/deck.pptx --preview-dir /app/output
python3 /skills/weekly-skill/scripts/slides_audit.py verify-grounding --pptx /app/output/deck.pptx --evidence /app/output/evidence.json
python3 /skills/weekly-skill/scripts/slides_audit.py verify-result --result /app/output/result.json --base-dir /app/output
```
- `inspect-pptx` checks `.pptx` ZIP/XML integrity, wall-of-text density (`<= 120` words, `<= 600` chars, `<= 6` bullets), body/table font `>= 12pt`, WCAG sRGB contrast, out-of-bounds/overlapping shapes, title uniqueness, speaker-note coverage, placeholder leaks (`TBD`/`Click to add`/`Lorem ipsum`/`{{TOKEN}}`), and PNG integrity/non-blankness.
- `verify-grounding` flags ungrounded/contradictory numbers vs. `evidence.json` and missing on-slide/footer source locators.
- `verify-result` honors native `output_contract` fields verbatim (accepts `/input/...` paths, plain-string or object `sources`/`uncertainties`, and optional `sha256`). Fix every reported `error` and re-run; see `/skills/weekly-skill/references/scorecard.md`.

## 6. Deliver Native `result.json` & Report Gaps Honestly
Save early honest partial deliverables under `/app/output` and refine within budget. Populate `/app/output/result.json` with `case_id`, all native `output_contract` fields verbatim, `.pptx` and preview paths, `sources`, `uncertainties`, change/renderer log, and honest `status` (`completed`, `partial`, `failed`, or `blocked`). If an input, font, or renderer is missing, **never fabricate metrics or fake previews**—set `status: "partial"` (or `"blocked"`/`"failed"`) and document exact verified vs. unverified items in `uncertainties`.
