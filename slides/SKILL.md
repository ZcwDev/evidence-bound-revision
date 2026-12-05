---
name: evidence-mapped-template-slides
description: Adapt academic presentations to a supplied PPTX/POTX template while preserving native masters/layouts, generating rendered PDF/PNG previews, and auditing structure, scientific evidence grounding, and Harbor result.json outputs deterministically.
---

# Academic Template Slides & Evidence Mapping

## 1. Read Real Inputs First
Read `/input/case.json`, `task.md`, and every referenced paper, figure, table, starter `.pptx`, or `.potx` template. Never infer discipline, numbers, or template structure from filenames. Extract fixed constraints before editing:
- Audience, talk duration, fixed slide count, and mandatory slide types/layouts
- Starter deck vs. clean template (`.pptx` vs. `.potx`) and required recurring logos/footers/fonts
- Exact `output_contract` fields and output directory (default `/app/output`; scratch work in `/app/work`)

## 2. Build a Slide-by-Slide Claim & Evidence Map
Before modifying any slide, draft a structured plan + evidence JSON (`evidence.json` in `/app/work` or `/app/output`). For every slide record:
- Slide number, target layout name, audience question, and one defensible core claim
- Exact source locator (`file`, PDF page/section, figure panel, or table row)
- Exact numeric metrics (values, units, denominators, cohorts, error bars/p-values) and qualifiers
- Planned editable visual (native table, editable chart, or properly aspect-locked figure) and speaking time

Keep unsupported claims out of the deck. If extracted PDF text mangles symbols or multi-column tables, inspect the rendered source pages directly. Recompute any derived values and preserve original units and scope limits.

## 3. Adapt the Actual Template into a Real Editable `.pptx`
Inventory slide dimensions, masters, layouts, placeholder `(idx, type, name)`, theme fonts/colors, and fixed elements before editing. Keep original source files untouched.
- **Inherit native layouts**: Reuse the supplied starter deck or template layouts and fill native placeholders rather than drawing disconnected boxes over blank slides.
- **Optional helper scripts** (located in this skill directory):
  - Literal unique `{{MARKER}}` tokens in a starter deck: `python3 fill_template.py starter.pptx map.json final.pptx` (pure stdlib; preserves untouched ZIP parts, themes, masters, and rels). Never inject markers just to use this helper.
  - Empty or known-text native text placeholders + speaker notes: `python3 fill_placeholders.py starter.pptx native.json final.pptx` (uses `python-pptx`; fails fast if prior text or placeholder index does not match).
  - Charts, tables, and figures: edit natively with `python-pptx` or Office tooling; preserve aspect ratios, axis labels, and figure numbering; avoid flattened screenshots for text/tables that must remain editable.
- **Density discipline**: Shorten slide copy before shrinking font size. Put detailed derivations, full citations, and exact source locators in speaker notes while keeping essential qualifiers visible on the slide.

## 4. Render Real PDF/PNG Previews & Visually Inspect
Per the Harbor contract, every editable `.pptx` deliverable must be accompanied by real rendered previews in `/app/output` (e.g., `deck.pdf` and per-slide `slide-*.png`):
```bash
soffice --headless --convert-to pdf /app/output/deck.pptx --outdir /app/output
pdftoppm -png -r 150 /app/output/deck.pdf /app/output/slide
```
- Optional PDF text cross-check: `python3 check_render.py /app/output/deck.pdf /app/work/visible.json /app/work/render-review.json`.
- Inspect rendered pages for clipped text, overlapping elements, font fallback, distorted aspect ratios, missing images, and footer/logo drift. Fix density/layout issues in the `.pptx` and re-render until clean.

## 5. Run Deterministic Verification (`scripts/slides_audit.py`)
Run all three pure-stdlib audit gates before finalizing:
```bash
python3 scripts/slides_audit.py inspect-pptx --pptx /app/output/deck.pptx --preview-dir /app/output
python3 scripts/slides_audit.py verify-grounding --pptx /app/output/deck.pptx --evidence /app/output/evidence.json
python3 scripts/slides_audit.py verify-result --result /app/output/result.json --base-dir /app/output
```
- `inspect-pptx` checks slide count, titles, text boxes, speaker notes, tables, embedded images, overflow risk (char/bullet density), empty slides, placeholder strings (`TODO`/`TBD`/`Click to add`/`{{TOKEN}}`), and PDF/PNG preview presence.
- `verify-grounding` checks that key numeric claims on slides match `evidence.json` and flags ungrounded numbers or missing source locators.
- `verify-result` validates `case_id`, `status`, `sources`, `uncertainties`, and preview artifact references.

Fix every reported failure (exit code `1`) and re-run. See `references/scorecard.md` for the full 6-dimension checklist.

## 6. Deliver `result.json` & Report Partial/Missing Assets Honestly
Save early honest partial deliverables under `/app/output` and refine incrementally within the execution budget.
- Populate `/app/output/result.json` with `case_id`, all `output_contract` fields, editable `.pptx` and preview paths, `sources`, `uncertainties`, change/renderer log, and honest `status` (`completed`, `partial`, `failed`, or `blocked`).
- If a source file is missing, a figure is corrupt, a required font is unavailable, or no Office/PDF renderer is installed, **never fabricate scientific data, fake previews, or claim full completion**. Set `status: "partial"` (or `"blocked"`/`"failed"`), record the exact missing asset or failed step in `uncertainties`, and explain what was verified vs. unverified.
