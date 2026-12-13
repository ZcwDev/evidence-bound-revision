---
name: paper-to-academic-ppt
description: Convert a research paper (PDF, LaTeX, or Markdown) into a storyline-driven, evidence-grounded, template-conformant editable academic .pptx deck with speaker notes and deterministic visual/provenance QA.
---

# Paper-to-Academic-PPT Workflow

Transform continuous paper prose into discrete, speakable, evidence-traceable slides built for live academic presentation—never slice raw paragraphs into text boxes.

## 1. Digest Source & Extract Academic Narrative Arc
- Read the actual files in `/input/` (`case.json`, `task.md`, paper PDF/TeX/MD, `.pptx` template); never assume content from filenames or domain labels.
- Extract the core academic arc: **Title/Authors/Venue -> Motivation & Gap -> Method Architecture -> Main Quantitative Results -> Ablation & Limitations -> Takeaways** (routing overflow proofs/tables to `Backup`).
- If the PDF is encrypted/unreadable or figures cannot be extracted, stop guessing and record honest `partial`/`blocked` status in `uncertainties`.

## 2. Architect Slide Budget & Assertion Hierarchy
- Match main-deck count to talk duration and hard limits (e.g., 5-min lightning: 5–7 slides; 15-min conference: 10–14; 30-min defense: 20–25); move overflow proofs/hyperparameters to `Backup` slides.
- Enforce **one core assertion (claim) per slide** in every content and takeaway slide title: never generic topic labels (`"Method"`, `"Results"`, `"Scope Boundaries"`); before finalizing, re-audit every slide title and rewrite any topic label into a concrete subject-verb claim.
- Rewrite prose into concise speakable points (3–5 bullets, `<=12–15` words/bullet); balance tall cards so no card has >20% trailing empty space (split into sub-bullets, add a grounded callout chip, or reduce card height—never pad with filler text).
- Separate primary paper contributions from supporting implementation details so the audience follows the causal thread from problem to evidence without reading walls of text.

## 3. Ground Figures, Tables, Equations & Provenance Strictly
- Attach exact source locators (`Fig. N`, `Table N`, `Eq. N`, `Sec. X`, `p. Y`) directly on every content slide and mirror them 1:1 in the slide-level `evidence_map` inside `/app/output/result.json`.
- Copy numbers, **units**, error bars (`±`), sample sizes (`N`), and experimental conditions verbatim—zero fabricated values, altered units (e.g., `ms` vs `s`), or nonexistent `Fig./Table/Eq.` numbers.
- Explicitly distinguish **schematic/architecture diagrams** from **experimental data**, and **prior-work baselines** from **this paper's results**.
- Before embedding any paper image, inspect its rendered pixels: **reject blank, 2-color placeholder, near-empty, or low-information images**—never embed a placeholder verbatim. When an input figure is blank/placeholder or unreadable, rebuild a crisp **native editable** chart/table strictly from verified `paper.md`/`paper_text.txt` values, label it `Reconstructed from paper values`, and disclose the blank source asset in `evidence_map`, speaker notes, and `uncertainties`.
- For valid paper figures/equations, crop and embed preserving native aspect ratio (zero stretching/squashing), or transcribe equations cleanly with uncertainty noted if blurry.

## 4. Conform to Template, Typography & Layout Discipline
- Build directly on the provided `.pptx` template: preserve slide size, `slideMaster`, layouts, theme palette, and footer/page-number placeholders.
- Maintain clear typography hierarchy: **`>=24pt` titles** and **`>=14pt` body text** (compact footnotes/axis captions `>=12pt`, hard floor `10pt` including after PowerPoint `normAutofit` scaling).
- Prevent text-box overflow, shape clipping, and >25% shape overlap; keep every slide natively editable (never flatten whole slides into raster images).
- Handle layout stress cleanly: wrap long titles to `<=2` lines, cap side-by-side figures at 2 per slide with aligned captions, distill large tables to `<=5` key rows/columns with bolded takeaways, and when template placeholders are scarce, adapt cleanly with template theme colors without overwriting master elements.

## 5. Write Concise, Non-Repetitive Speaker Notes
- Populate native PowerPoint speaker notes (`ppt/notesSlides/`) for every content slide with: (a) transition cue from the prior slide, (b) key emphasis & target speaking seconds, and (c) grounded Q&A backup evidence/conditions—never repeat on-slide bullets verbatim.
- Flag anticipated reviewer/audience questions tied to specific paper sections, controls, or ablations.

## 6. Visual QA, Honest Degradation & Single-Pass Audit
- Probe installed fonts (`fc-list`); if template fonts are missing, map to metrically compatible fallbacks and log `font_substitutions` in `uncertainties`.
- Render `/app/output/<deck>.pptx` to PDF and PNG (`soffice --headless --convert-to pdf` + `pdftoppm -png -r 150`) and visually inspect every slide for text-box overflow, clipping, overlap, or font collapse. If renderers/fonts/figures are unavailable, mark `status: "partial"` honestly and disclose in `uncertainties`.
- Emit `/app/output/result.json` honoring all native `output_contract` fields and `case_id` verbatim, including slide-level `evidence_map`, `render_artifacts`, font/version/change records, `sources`, and `uncertainties`.
- Save an honest working deck early under `/app/output/`, refine layout, notes, and visual QA iteratively, then run the single-pass non-blocking audit (`exit 0` default; add `--strict` for `exit 1`):
```bash
python3 /skills/weekly-skill/scripts/audit_paper2ppt.py \
  --result /app/output/result.json \
  --pptx /app/output/presentation.pptx \
  --source /app/work/paper_text.txt \
  --template /input/template.pptx
```
- Detailed blueprints, degradation matrix, and audit schema: `/skills/weekly-skill/references/paper2ppt-guide.md` and `/skills/weekly-skill/references/output-schema.md`.
