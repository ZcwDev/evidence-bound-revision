---
name: academic-ppt-gen-edit
description: Generate and surgically edit academic PowerPoint (.pptx) decks from papers, data tables, and templates with assertion-driven 1-message-per-slide rigor, preserved masters/untouched slides & notes, native tables/charts, exact source locators, LibreOffice/pdftoppm visual QA, and single-pass non-blocking OOXML audits (text-box overflow, normAutofit font-collapse, image aspect-ratio distortion).
---

# Academic PPT Generation & Surgical Editing

## 1. Read Real Inputs & Classify Mode (Greenfield vs. Surgical Edit)
Read `/input/case.json`, `task.md`, and every referenced paper, data table, figure, `.potx`/`.pptx` template, or starter deck directly—never infer discipline, numbers, or layout from labels. Extract before editing:
- **Mode**: (a) **Greenfield generation** from paper/outline + template, or (b) **Surgical in-place edit** of an existing `.pptx` (compress, expand, adapt audience—advisor/reviewer/peer—or switch language on target slides).
- **Hard constraints**: Audience, talk duration, fixed/max slide count, mandatory layouts/masters, recurring footers/fonts/palette, and native `output_contract` fields verbatim (keep `/input` untouched; scratch in `/app/work`; final deliverables in `/app/output`).

## 2. Narrative Arc, 1-Message-Per-Slide & Evidence Map
Build a crisp scientific arc tailored to the paper type (Experimental: Problem -> Setup -> Results -> Ablations -> Takeaway; Survey: Scope -> Comparison Matrix -> Trade-offs -> Open Gaps; Theory: Formulation -> Assumptions -> Main Result -> Proof Sketch -> Validation).
Before writing slides, save `/app/work/evidence.json` (or `/app/output/evidence.json`) mapping each slide to:
- Narrative role, target layout, audience question, and **one defensible assertion title** per slide (claim-oriented headline, not a generic label like "Results").
- Full source locator (`file#page=N, Section X, Table/Fig Y`), exact unrounded metrics (values, units, denominators, full cohort/sample-size qualifiers verbatim, error bars, p-values), and speaking-time budget.
- Keep unsupported claims off slides and keep table headers/units anchored to source data keys. If PDF text extraction mangles multi-column tables or equations, inspect rendered source pages directly and recompute derived deltas/ratios while preserving original units and scope limits.
- When adapting audience or language, preserve exact mathematical symbols, terminology, and numeric fidelity; never round from memory.

## 3. Generation, Surgical Editing & Native Visuals
Inventory slide size (`<p:sldSz>`), masters, layouts, placeholder `(idx, type)`, and theme fonts/colors before modifying anything.
- **Surgical edit & version discipline**: Copy the starter `.pptx` to a byte-identical backup (`/app/work/v0_starter.pptx`) before editing so rollback is immediate (`cp /app/work/v0_starter.pptx /app/output/deck.pptx`). Modify ONLY target slides; **preserve untouched `slide*.xml`, `notesSlide*.xml`, slide masters, theme colors/fonts, `<p:sldSz>`, and footers intact**. Log per-round changes (`slide`, `what`, `why`, `rollback_ref`).
- **Audience & language adaptation**: Tailor technical depth to the target audience (advisor, reviewer, peer) or language while keeping exact mathematical notation, variable symbols, units, sample sizes, and numeric precision unchanged.
- **Native editable PresentationML**: Reuse template layouts/placeholders and edit with `python-pptx`. Reconstruct paper data tables and quantitative charts as native editable OOXML tables/charts when raw numbers exist; for bitmaps/microscopy/raw experimental images, embed the original asset with **locked natural aspect ratio** (never stretch/squash or crop off axis labels) and matching caption/numbering—**never invent placeholder curves or flatten text/tables into screenshots**.
- **Typography, fit, whitespace & notes**: Enforce body/table font `>= 12pt` (`14–16pt` preferred for body) with **no `<a:normAutofit>` font collapse below `12pt`** and **no text-box vertical overflow**. Keep generous whitespace (`<= 6` bullets, `<= 120` words, `<= 600` visible chars per slide), WCAG contrast `>= 4.5:1` (`>= 3.0:1` large text), unique assertion titles, zero overlapping/out-of-bounds shapes, substantive speaker notes (spoken transitions + caveat/Q&A cues) on `>= 80%` of slides, and visible on-slide/footer source locators (`Source: Section 3.2, Page 6, Table 2`) rather than hiding locators in notes alone. Condense copy before shrinking fonts.

## 4. Render Real PDF/PNG Previews & Visual QA
Render real previews in `/app/output` whenever LibreOffice and `pdftoppm` are available:
```bash
soffice --headless --convert-to pdf /app/output/deck.pptx --outdir /app/output
pdftoppm -png -r 150 /app/output/deck.pdf /app/output/slide
```
Inspect rendered PNGs for text clipping, overlapping shapes, font substitution overflow, aspect-ratio distortion, blank renders, missing images, and footer/master drift; fix in `.pptx` and re-render until clean. If a template font is absent in the container, verify post-fallback layout and log the substitution in `uncertainties`.

## 5. Single-Pass Deterministic Audit (`/skills/weekly-skill/scripts/ppt_edit_audit.py`)
Run the pure-stdlib auditor in one non-blocking pass before finalizing (exits `0` by default with structured `errors`/`warnings` JSON; pass `--strict` to exit `1` on errors; individual `inspect-pptx`, `diff-deck`, `verify-grounding`, `verify-result` subcommands also work):
```bash
python3 /skills/weekly-skill/scripts/ppt_edit_audit.py audit --pptx /app/output/deck.pptx --preview-dir /app/output --evidence /app/output/evidence.json --result /app/output/result.json --base-dir /app/output
# For surgical edits, add: --before /input/starter.pptx --backup /app/work/v0_starter.pptx --allowed-slides 2,4
```
- **Geometry, fit & media (`inspect-pptx`)**: OOXML validity, slide count (`--expected-slides`/`--max-slides`), `<p:sldSz>`/`<a:xfrm>` bounds & content-shape overlap, **XML text-box vertical overflow & `<a:normAutofit>` font-collapse**, **PNG/JPEG/GIF/BMP aspect-ratio distortion & broken media refs**, font `>= 12pt`, WCAG contrast, density, duplicate titles, placeholder leaks, speaker-note coverage, and PNG non-blankness.
- **Surgical preservation (`diff-deck`)**: Verifies byte-identical `--backup` SHA-256, slide count/size, master/theme preservation, and untouched `slide*.xml` + `notesSlide*.xml` outside `--allowed-slides`.
- **Grounding & contract (`verify-grounding`, `verify-result`)**: Cross-checks numeric claims + on-slide/footer locators and validates native `output_contract` fields verbatim. Fix every `error` and re-run; see `/skills/weekly-skill/references/rubric_checklist.md`.

## 6. Deliver Native `result.json` & Handle Missing Assets Honestly
Save early honest partial deliverables under `/app/output` and iterate within budget. Populate `/app/output/result.json` with `case_id`, all native `output_contract` fields verbatim, `.pptx`/preview paths, `sources`, `uncertainties`, version/diff record, and honest `status` (`completed`, `partial`, `failed`, or `blocked`). When requested figures/assets/fonts/renderers are missing, bitmap plots cannot yield exact numbers, or template slots are insufficient, **never fabricate data, curves, or fake previews**—set `status: "partial"` (or `"blocked"`/`"failed"`) and log exact verified vs. unverified items in `uncertainties`.
