---
name: academic-ppt-gen-edit
description: Generate and surgically edit academic PowerPoint (.pptx) decks from papers, data tables, and templates with 1-message-per-slide narrative rigor, preserved masters/untouched slides, native tables/charts, exact source locators, LibreOffice/pdftoppm visual QA, and non-blocking deterministic OOXML audits.
---

# Academic PPT Generation & Surgical Editing

## 1. Read Real Inputs & Classify Mode (Greenfield vs. Surgical Edit)
Read `/input/case.json`, `task.md`, and every referenced paper, data table, figure, `.potx`/`.pptx` template, or starter deck directly—never infer discipline, numbers, or layout from labels. Extract before editing:
- **Mode**: (a) **Greenfield generation** from paper/outline + template, or (b) **Surgical in-place edit** of an existing `.pptx` (compress, expand, adapt audience—advisor/reviewer/peer—or switch language on target slides).
- **Hard constraints**: Audience, talk duration, fixed/max slide count, mandatory layouts/masters, recurring footers/fonts/palette, and native `output_contract` fields verbatim (keep `/input` untouched; scratch in `/app/work`; final deliverables in `/app/output`).

## 2. Narrative Arc, 1-Message-Per-Slide & Evidence Map
Build a crisp scientific arc tailored to the paper type (Experimental: Problem -> Setup -> Results -> Ablations -> Takeaway; Survey: Scope -> Comparison Matrix -> Trade-offs -> Open Gaps; Theory: Formulation -> Assumptions -> Main Result -> Proof Sketch -> Validation).
Before writing slides, save `/app/work/evidence.json` (or `/app/output/evidence.json`) mapping each slide to:
- Narrative role, target layout, audience question, and **one defensible takeaway** per slide.
- Full source locator (`file#page=N, Section X, Table/Fig Y`), exact unrounded metrics (values, units, denominators, cohorts, error bars, p-values), and speaking-time budget.
- Keep unsupported claims off slides. If PDF text extraction mangles multi-column tables or equations, inspect rendered source pages directly and recompute derived deltas/ratios while preserving original units and scope limits.
- When adapting audience or language, preserve exact mathematical symbols, terminology, and numeric fidelity; never round from memory.

## 3. Generation, Surgical Editing & Native Visuals
Inventory slide size (`<p:sldSz>`), masters, layouts, placeholder `(idx, type)`, and theme fonts/colors before modifying anything.
- **Surgical edit & version discipline**: Snapshot the starter `.pptx` to `/app/work/v0_starter.pptx` before editing so rollback is immediate. Modify ONLY target slides; **preserve untouched slides, slide masters, theme colors/fonts, and footers intact**. Log per-round changes (`slide`, `what`, `why`, `rollback_ref`).
- **Audience & language adaptation**: Tailor technical depth to the target audience (advisor, reviewer, peer) or language while keeping exact mathematical notation, variable symbols, units, sample sizes, and numeric precision unchanged.
- **Native editable PresentationML**: Reuse template layouts/placeholders and edit with `python-pptx`. Reconstruct paper data tables and quantitative charts as native editable OOXML tables/charts when raw numbers exist; for bitmaps/microscopy/raw experimental images, embed the original asset with locked aspect ratio and matching caption/numbering—**never invent placeholder curves or flatten text/tables into screenshots**.
- **Typography, whitespace & locators**: Enforce body/table font `>= 12pt` (`14–16pt` preferred for body), generous whitespace (`<= 6` bullets, `<= 120` words, `<= 600` visible chars per slide), WCAG contrast `>= 4.5:1` (`>= 3.0:1` large text), unique slide titles, zero overlapping/out-of-bounds shapes, speaker notes on `>= 80%` of slides, and visible on-slide/footer source locators (`Source: Section 3.2, Page 6, Table 2`) rather than hiding locators in notes alone. Condense copy before shrinking fonts.
- **Exact numeric fidelity**: every number in a bullet, table, chart label, or caption must be copied character-for-character (value, unit, denominator, decimals, ±, p-value) from `evidence.json`/the source page—never round, rescale, recompute, or re-type from memory; re-check each numeric string against its locator before saving.

## 4. Render Real PDF/PNG Previews & Visual QA
Render real previews in `/app/output` whenever LibreOffice and `pdftoppm` are available:
```bash
soffice --headless --convert-to pdf /app/output/deck.pptx --outdir /app/output
pdftoppm -png -r 150 /app/output/deck.pdf /app/output/slide
```
Inspect rendered PNGs for text clipping, overlapping shapes, font substitution overflow, aspect-ratio distortion, blank renders, missing images, and footer/master drift; fix in `.pptx` and re-render until clean. If a template font is absent in the container, verify post-fallback layout and log the substitution in `uncertainties`.
**Pre-save visual gate**: do not finalize/save a slide until its rendered PNG shows no clipped/overlapping text and every displayed number matches `evidence.json` verbatim; on any mismatch, fix and re-render, and if unresolved, keep `status: "partial"` and log the exact slide plus verified-vs-unverified item in `uncertainties`.

## 5. Deterministic Audit (`/skills/weekly-skill/scripts/ppt_edit_audit.py`)
Run the pure-stdlib auditor before finalizing (exits `0` by default with structured `errors`/`warnings` JSON; pass `--strict` to exit `1` on errors):
```bash
python3 /skills/weekly-skill/scripts/ppt_edit_audit.py inspect-pptx --pptx /app/output/deck.pptx --preview-dir /app/output
python3 /skills/weekly-skill/scripts/ppt_edit_audit.py diff-deck --before /input/starter.pptx --after /app/output/deck.pptx --allowed-slides 2,4
python3 /skills/weekly-skill/scripts/ppt_edit_audit.py verify-grounding --pptx /app/output/deck.pptx --evidence /app/output/evidence.json
python3 /skills/weekly-skill/scripts/ppt_edit_audit.py verify-result --result /app/output/result.json --base-dir /app/output
```
- `inspect-pptx`: OOXML validity, slide count (`--expected-slides`/`--max-slides`), `<p:sldSz>`/`<a:xfrm>` bounds & shape overlap, font `>= 12pt`, WCAG contrast, wall-of-text density, duplicate titles, placeholder leaks (`TBD`/`Click to add`/`Lorem ipsum`/`{{TOKEN}}`), speaker-note coverage, and PNG non-blankness.
- `diff-deck`: For surgical edits/iterations—verifies slide-count, master/theme/size preservation, and catches accidental edits to untouched slides while generating a per-slide diff record.
- `verify-grounding` & `verify-result`: Cross-checks numeric claims + on-slide/footer locators, and validates native `output_contract` fields verbatim (accepting `/input/...` & `/app/...` paths, plain-string or object `sources`/`uncertainties`, and optional `sha256`). Fix every `error` and re-run; see `/skills/weekly-skill/references/rubric_checklist.md`.

## 6. Deliver Native `result.json` & Handle Missing Assets Honestly
Save early honest partial deliverables under `/app/output` and iterate within budget. Populate `/app/output/result.json` with `case_id`, all native `output_contract` fields verbatim, `.pptx`/preview paths, `sources`, `uncertainties`, version/diff record, and honest `status` (`completed`, `partial`, `failed`, or `blocked`). When requested figures/assets/fonts/renderers are missing, bitmap plots cannot yield exact numbers, or template slots are insufficient, **never fabricate data, curves, or fake previews**—set `status: "partial"` (or `"blocked"`/`"failed"`) and log exact verified vs. unverified items in `uncertainties`.
- **Schema lock**: copy `output_contract` keys, nesting, and types exactly (plus `case_id`); never rename, flatten, wrap, or omit required fields.
- **No silent truncation**: if budget or missing assets force incompleteness, emit an honest `partial`/`blocked` with exact remaining items—never delete slides/notes/previews to fake completeness.
