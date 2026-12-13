---
name: paper-to-academic-ppt
description: Convert a research paper (PDF, LaTeX, or Markdown) into a storyline-driven, evidence-grounded, template-conformant editable academic .pptx deck with speaker notes and programmatic density/fidelity QA.
---

# Paper-to-Academic-PPT Workflow

Transform continuous paper prose into discrete, speakable, evidence-traceable slides built for live academic presentation—never slice raw paragraphs into text boxes.

## 1. Digest Source & Extract Storyline
- Read the actual files in `/input/` (`case.json`, `task.md`, paper PDF/TeX/MD, `.pptx` template); never assume content from filenames or domain labels.
- Extract the core arc: **Title/Authors/Venue -> Research Question & Gap -> Core Method -> Key Quantitative Results & Ablations -> Limitations & Takeaways**.
- If the PDF is encrypted/unreadable or figures cannot be extracted, stop guessing and record honest `partial`/`blocked` status in `uncertainties`.

## 2. Architect Slide Budget & Word-Count Discipline
- Match main-deck count to talk duration and hard limits (5-min lightning: 5-7 slides; 15-min conference: 10-14; 30-min defense: 20-25); route overflow proofs/tables to `Backup` slides.
- Enforce **one core assertion (claim) per slide** in the title; rewrite prose into concise speakable points (`<=6` bullets/list, `<=12-15` words/bullet, and **strictly `<=120` total words/slide** including headers, badges, tables, and footers).
- Separate primary contributions from implementation details so the audience follows the causal thread with ample whitespace.

## 3. Ground Figures, Tables, Callouts & Attribution Strictly
- Attach exact source locators (`Fig. N`, `Table N`, `Eq. N`, `Sec. X`, `p. Y`) to every content slide and record exact per-slide `word_count` + `locator` in `/app/output/result.json`.
- Copy numbers, units, sample sizes, and conditions verbatim—every highlight/callout metric (speedup multipliers, accuracy deltas, throughput) must cite exact paper numbers, never loose prose approximations (e.g., avoid vague "multi-week cut to single-day" paraphrases).
- Badge non-empirical architecture/conceptual visuals explicitly (`SCHEMATIC · NOT EXPERIMENTAL DATA`) and tag baselines vs. contributions with `[Prior]` and `(Ours)` so prior work is never misattributed.
- Crop/embed paper figures preserving native aspect ratio (or rebuild concise native tables/charts highlighting key rows); if figures are missing, use an honest placeholder and mark `status: "partial"`.

## 4. Conform to Template & Layout Discipline
- Build directly on the provided `.pptx` template: preserve slide size, `slideMaster`, layouts, theme palette, and footer/page-number placeholders.
- Keep body text `>=12pt` (never `<10pt`), prevent text overflow, shape clipping, and >25% shape overlap; keep every slide natively editable (never flatten whole slides into raster images).
- Wrap long titles to `<=2` lines, cap side-by-side figures at 2 per slide with aligned captions, and distill large tables to `<=5` key rows/columns with bolded takeaways.

## 5. Write Non-Repetitive Speaker Notes
- Populate native PowerPoint speaker notes (`ppt/notesSlides/`) for every content slide with: (a) transition cue from the prior slide, (b) key emphasis & target speaking seconds, and (c) grounded Q&A backup evidence—never repeat on-slide bullets verbatim.

## 6. Single-Pass Audit, Optional Visual QA & Verification
- Probe installed fonts (`fc-list`); if template fonts are missing, map to metrically compatible fallbacks and log `font_substitutions` in `uncertainties`.
- If `soffice` and `pdftoppm` are installed, render `/app/output/<deck>.pptx` to PDF/PNG (`soffice --headless --convert-to pdf` + `pdftoppm -png -r 150`) for visual inspection; if absent, do not fail—disclose skipped rendering honestly in `uncertainties`.
- Emit `/app/output/result.json` honoring all native `output_contract` fields and `case_id` verbatim, including per-slide `word_count`, `locator`, `visual_type`, `result_origin`, `sources`, and `uncertainties`.
- Save an honest working deck early under `/app/output/`, then run one single non-blocking programmatic audit at the end (exits `0` by default; pass `--strict` for exit `1`), and sync exact `slide_word_counts` into `result.json` and any QA report before finishing:
```bash
python3 /skills/weekly-skill/scripts/audit_paper2ppt.py \
  --result /app/output/result.json \
  --pptx /app/output/presentation.pptx \
  --source /app/work/paper_text.txt \
  --template /input/template.pptx \
  --report /app/output/paper2ppt_report.md \
  --max-words-per-slide 120
```
- Detailed blueprints, fallback matrix, and audit schema: `/skills/weekly-skill/references/paper2ppt-guide.md` and `/skills/weekly-skill/references/output-schema.md`.
