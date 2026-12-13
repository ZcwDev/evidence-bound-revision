---
name: paper-to-academic-ppt
description: Convert a research paper (PDF, LaTeX, or Markdown) into a storyline-driven, evidence-grounded, template-conformant editable academic .pptx deck with speaker notes and visual QA.
---

# Paper-to-Academic-PPT Workflow

Transform continuous paper prose into discrete, speakable, evidence-traceable slides built for live academic presentation—never slice raw paragraphs into text boxes.

## 1. Digest Source & Extract Storyline
- Read the actual files in `/input/` (`case.json`, `task.md`, paper PDF/TeX/MD, `.pptx` template); never assume content from filenames or domain labels.
- Extract the core arc: **Title/Authors/Venue -> Research Question & Gap -> Core Method -> Key Quantitative Results & Ablations -> Limitations & Takeaways**.
- If the PDF is encrypted/unreadable or figures cannot be extracted, stop guessing and record honest `partial`/`blocked` status in `uncertainties`.

## 2. Architect Slide Budget & Hierarchy
- Match main-deck count to talk duration and hard limits (e.g., 5-min lightning: 5-7 slides; 15-min conference: 10-14; 30-min defense: 20-25); move overflow proofs/tables to `Backup` slides.
- Enforce **one core assertion (claim) per slide** in the title; rewrite prose into concise speakable phrases (3-5 bullets, <=12-15 words/bullet, ample whitespace).
- Separate primary paper contributions from supporting implementation details so the audience follows the causal thread from problem to evidence without reading walls of text.

## 3. Ground Figures, Tables & Numbers Strictly
- Attach exact source locators (`Fig. N`, `Table N`, `Eq. N`, `Sec. X`, `p. Y`) to every content slide and keep a slide-level evidence map in `/app/output/result.json`.
- Copy numbers, units, sample sizes, and conditions verbatim—zero fabricated values, altered units, or non-existent figure/table numbers.
- Explicitly separate **schematic/architecture diagrams** from **experimental data**, and **prior-work baselines** from **this paper's results**.
- Crop/embed paper figures preserving native aspect ratio (or rebuild concise native tables/charts highlighting key rows rather than dumping dense raw tables); if equations are images, crop cleanly or transcribe with uncertainty noted if blurry.

## 4. Conform to Template & Layout Discipline
- Build directly on the provided `.pptx` template: preserve slide size, `slideMaster`, layouts, theme palette, and footer/page-number placeholders.
- Keep body text `>=12pt` (never `<10pt>`), prevent text overflow, shape clipping, and >25% shape overlap; keep every slide natively editable (never flatten whole slides into raster images).
- Handle layout stress cleanly: shorten long titles to <=2 lines, cap side-by-side figures at 2 per slide with aligned captions, and distill large tables to <=5 key rows/columns with bolded takeaways.
- When template placeholders are scarce, adapt cleanly with template theme colors without overwriting master elements.
- Preserve native charts, tables, fonts and master-slide styling with zero placeholder substitution: fill real placeholders in place, never replace them with free-floating text boxes or re-themed shapes.

## 5. Write Non-Repetitive Speaker Notes
- Populate native PowerPoint speaker notes (`ppt/notesSlides/`) for every content slide with: (a) transition cue from the prior slide, (b) key emphasis & pacing, and (c) Q&A backup evidence/conditions—never repeat on-slide bullets verbatim.
- Record target speaking seconds per slide and flag anticipated reviewer/audience questions tied to specific paper sections or ablations.

## 6. Visual QA, Honest Degradation & Verification
- Probe installed fonts (`fc-list`); if template fonts are missing, map to metrically compatible fallbacks and log `font_substitutions` in `uncertainties`.
- Render `/app/output/<deck>.pptx` to PDF and PNG (`soffice --headless --convert-to pdf` + `pdftoppm -png -r 150`) and visually inspect every slide for clipping, overlap, or font collapse. If renderers/fonts/figures are unavailable, mark `status: "partial"` honestly.
- Verify the rendered slide images show zero clipping/overlap and intact master styling before delivery; fix and re-render any failing slide, then log the check in change records.
- Emit `/app/output/result.json` honoring all native `output_contract` fields and `case_id` verbatim, including slide-level evidence map, render/font/change records, `sources`, and `uncertainties`.
- Save an honest working deck early under `/app/output/`, then refine layout, notes, and visual QA iteratively before final audit.
- Run the non-blocking quality audit (add `--strict` for hard-gate checks):
```bash
python3 /skills/weekly-skill/scripts/audit_paper2ppt.py \
  --result /app/output/result.json \
  --pptx /app/output/presentation.pptx \
  --source /app/work/paper_text.txt \
  --template /input/template.pptx
```
- Detailed blueprints, fallback matrix, and worked example: `/skills/weekly-skill/references/paper2ppt-guide.md` and `/skills/weekly-skill/references/output-schema.md`.
