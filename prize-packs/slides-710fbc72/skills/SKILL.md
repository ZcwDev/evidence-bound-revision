---
name: evidence-mapped-template-slides
description: Adapt academic presentations to a supplied PPTX/POTX template with publication-grade narrative arc, one shared layout grid, visible slide numbers on every editable page, clean source-only footers, native master/layout inheritance, real PDF/PNG visual QA, and non-blocking deterministic OOXML & grounding audits.
---

# Academic Template Slides & Evidence Mapping

## 1. Read Real Inputs & Native Output Contract
Read `/input/case.json`, `task.md`, and every referenced paper, figure, table, starter `.pptx`, or `.potx` template directly—never infer discipline, numbers, or layout from filenames. Extract before editing:
- Audience, talk duration, fixed slide count, mandatory slide types/layouts, recurring logos/footers/fonts.
- Starter deck vs. clean template and exact native `output_contract` fields (keep `/input` read-only; scratch in `/app/work`; deliverables in `/app/output`).
- Which pages the contract lets you edit. If it freezes pages, treat their slide XML as immutable and record the constraint in `result.json`.

## 2. Narrative Arc, 1-Message-Per-Slide & Evidence Map
Structure a clear storyline: **research question -> method/setup -> core results -> ablations/limitations -> takeaway**. Draft `/app/work/evidence.json` (internal only—never print this filename or path on a visible slide) before editing any slide:
- Slide number, target layout, audience question, and **one defensible core message** per slide.
- Full source locator (`file, Section X, Table/Fig Y, p.N`), exact metrics (values, units, denominators, cohorts, error bars, p-values), qualifiers, speaking budget. Keep that locator visible in the slide body or footer, citing the real paper/data source only; internal artifact names (`evidence.json`, `result.json`, `inputs/...`, `work/...`) must never appear on a visible page.
- Keep unsupported claims off slides. If PDF extraction mangles equations or multi-column tables, inspect rendered source pages and recompute derived deltas/ratios while preserving original units and scope limits.

## 3. Template Inheritance, One Grid & Layout Hygiene
Inventory slide dimensions, masters, layouts, placeholder `(idx, type, name)`, and theme fonts/colors.
- **Inherit native layouts**: reuse supplied layouts and native placeholders; edit tables, charts, and aspect-locked figures natively with `python-pptx` (no flattened text/table screenshots).
- **One left grid line**: title, accent rule, subtitle, body, table, and footer share the same left edge (e.g. `0.70 in`). Set `text_frame.margin_left = 0` on **every** text frame—placeholder defaults add ~0.1 in visual indents that bounding boxes do not show.
- **Visible slide number on every editable page**: put a standalone `12 pt` right-aligned number in one fixed bottom-right slot (e.g. `left=11.55 in, top=6.75 in, width=0.98 in`), identical on title and content pages, never inside the footer box or over content. For surgical contracts, number editable pages only, keep the same slot, and list exemptions in `result.json`.
- **Publication-grade readability**: `<= 6` body bullets, `<= 120` words / `<= 600` visible chars per slide, body/table `>= 12 pt`, WCAG contrast `>= 4.5:1` (`>= 3.0:1` large), unique titles, zero out-of-bounds/overlapping shapes, notes on `>= 80%` slides. Condense copy before shrinking fonts.

## 4. Visible-Page Hygiene vs. Internal Audit Trail
- Visible text and footers cite **real documents only**: `Source: paper_2026_catalyst.txt, Section 2.1, p.3`, `Source: lab_report_2026_table2.json, Table 2`.
- Never print internal artifact names or scratch paths on visible pages: no `evidence.json`, `result.json`, `slide_plan.json`, `inputs/...`, `work/...`, or `/app/...`.
- Put audit findings, removed draft values, renderer limits, and uncertainties in speaker notes or `result.json`—never on the slide body.
- Keep full page/table/figure/section locators visible; never demote `p.3` to speaker notes alone.

## 5. Render Real PDF/PNG Previews & Visual QA
Generate real previews in `/app/output` whenever LibreOffice/`pdftoppm` are available:
```bash
soffice --headless --convert-to pdf /app/output/deck.pptx --outdir /app/output
pdftoppm -png -r 150 /app/output/deck.pdf /app/output/slide
```
- Inspect every PNG for clipped text, overlapping shapes, font fallback, distorted figures, blank pages, footer/number drift, and grid misalignment; fix in `.pptx` and re-render.
- Optional PDF text cross-check: `python3 /skills/weekly-skill/check_render.py /app/output/deck.pdf /app/work/visible.json /app/work/render-review.json`.

## 6. Deterministic Audit (`/skills/weekly-skill/scripts/slides_audit.py`)
Pure-stdlib auditor; exits `0` by default with structured `errors`/`warnings`; `--strict` exits `1` on errors.
```bash
python3 /skills/weekly-skill/scripts/slides_audit.py inspect-pptx --pptx /app/output/deck.pptx --preview-dir /app/output --require-slide-numbers
python3 /skills/weekly-skill/scripts/slides_audit.py verify-grounding --pptx /app/output/deck.pptx --evidence /app/output/evidence.json
python3 /skills/weekly-skill/scripts/slides_audit.py verify-result --result /app/output/result.json --base-dir /app/output
```
- `inspect-pptx` checks ZIP/XML integrity, density, fonts, contrast, bounds/overlap, unique titles, notes coverage, placeholders, slide numbers (`--slide-number-exempt` for frozen pages), visible internal-artifact leaks, title-grid insets, and PNG integrity.
- `verify-grounding` flags ungrounded/contradictory numbers and missing on-slide locators; `verify-result` honors native contracts (`/input` paths, plain-string sources/uncertainties, optional `sha256`).

## 7. Deliver Native `result.json` & Report Gaps Honestly
Save early honest partial deliverables under `/app/output` and refine within budget. Populate `result.json` with `case_id`, all native `output_contract` fields verbatim, artifact and preview paths, `sources`, `uncertainties`, change/renderer log, `slide_numbering` (numbered vs. contract-exempt), and honest `status`. If an input, font, or renderer is missing, **never fabricate metrics or fake previews**—set `status: "partial"`/`"blocked"` and document exact verified vs. unverified items.
