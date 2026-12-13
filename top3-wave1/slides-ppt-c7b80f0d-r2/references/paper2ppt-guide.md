# Paper-to-Academic-PPT Domain Guide

## 1. Talk-Duration & Slide-Budget Blueprints

| Talk Format | Duration | Main Slides | Pacing Target | Recommended Arc |
|---|---|---|---|---|
| Lightning / Spotlight | 5 min | 5–7 | ~0.7–1.0 min/slide | Title (1) -> Problem/Gap (1) -> Core Method (1–2) -> Headline Result (1–2) -> Takeaway & Limits (1) |
| Conference Oral | 12–15 min | 10–14 | ~1.0–1.4 min/slide | Title (1) -> Motivation/Gap (1–2) -> Method Overview + Key Mechanism (3–4) -> Setup & Main Results (2–3) -> Ablation/Analysis (1–2) -> Limitations & Conclusion (1–2) + Backup |
| Seminar / Defense | 25–30 min | 20–25 | ~1.1–1.5 min/slide | Title & Roadmap (2) -> Background & Related Work (2–3) -> Formalization & Method Details (5–7) -> Experimental Protocol & Main Results (4–6) -> Ablations, Failure Cases & Discussion (3–4) -> Limitations, Impact & Future Work (2) + Backup |

Always honor an explicit `max_slides` or `slide_budget` in `/input/case.json` or `task.md`. Route secondary derivations, full hyperparameter tables, and extra ablations to `Backup` slides.

## 2. Six-Breakthrough Execution Checklist

1. **Storyline Extraction**: Anchor every slide to the paper's causal arc (Why -> How -> Evidence -> So What / Limits). Never mirror raw section headings mechanically when a conceptual grouping communicates the contribution more clearly.
2. **Slide Structure & Hierarchy**:
   - Use an **assertion title** ("Sparse routing cuts latency 2.4x with <=0.2% accuracy drop") instead of a generic label ("Results").
   - Limit body text to 3–5 concise bullets (`<=6` bullets/list, `<=12–15` words/bullet, and strictly `<=120` total words/slide including titles, badges, tables, and footers).
   - Maintain `>=12pt` body typography (hard floor `10pt` only for compact citations/axis notes).
3. **Figure/Table Grounding & Attribution**:
   - Every content slide must carry an exact paper locator (`Fig. N`, `Table N`, `Eq. N`, `Sec. X.Y`, `p. Z`).
   - Preserve exact numbers, units, error bars (`±`), sample sizes (`N`), and dataset conditions—every highlight/callout metric must cite exact paper numbers, never loose prose approximations.
   - Badge **schematics/conceptual diagrams** explicitly (`SCHEMATIC · NOT EXPERIMENTAL DATA`) so they are never mistaken for empirical results; tag **prior-work/baseline** (`[Prior]`) vs **this paper's** (`(Ours)`) results.
   - Preserve image aspect ratio when cropping figures from PDF (`pdfimages` or `pdftoppm` + crop). For large tables (>6 rows or >5 columns), extract only the decision-critical subset natively and cite the full table locator.
4. **Non-Repetitive Speaker Notes**:
   - Write native notes in `ppt/notesSlides/` containing:
     - **Transition**: one sentence bridging from the previous slide.
     - **Delivery**: key emphasis + target speaking time (e.g., `~60s`).
     - **Q&A Backup**: exact paper details, caveats, or control metrics likely to be questioned.
5. **Template & Layout Adaptation**:
   - Load the provided `.pptx` template directly with `python-pptx` rather than creating a blank deck from scratch.
   - Respect `slideMaster`, layouts, color palette, margins, and footer/page-number placeholders.
   - Keep `<=2` figures side-by-side per slide; wrap long titles to `<=2` lines; verify zero shape clipping and zero unintended shape overlap.
6. **Visual QA & Editability**:
   - Probe fonts with `fc-list`; record any font substitution in `result.json` `uncertainties`.
   - Convert `.pptx` -> `.pdf` -> `.png` via `soffice --headless --convert-to pdf` and `pdftoppm -png -r 150`; inspect rendered PNGs for text overflow, broken bullets, or clipped charts.
   - Keep all slides natively editable (text boxes, native tables/charts, cropped figure assets—never rasterize whole slides as images).

## 3. Edge-Case & Degradation Matrix

| Condition | Detection | Required Handling |
|---|---|---|
| Encrypted / locked PDF | `pdfinfo` / `pdftotext` fails with password error | Set `status: "blocked"` (or `"partial"` if supplementary text exists); disclose in `uncertainties`; do NOT fabricate content. |
| Figures unextractable | `pdfimages` returns empty or corrupt streams | Render page via `pdftoppm` and crop preserving aspect ratio, OR rebuild native chart/table from paper numbers with explicit locator; if impossible, use structured placeholder and set `status: "partial"`. |
| Equations as raster images | Missing text layer for math blocks | Crop cleanly with preserved aspect ratio, OR transcribe carefully if legible and note transcription check in `uncertainties`. |
| Missing template fonts | Font absent in `fc-list` | Map to metrically compatible installed font (e.g., Liberation Sans / Noto Sans CJK), re-check overflow in PDF/PNG, and log in `uncertainties`. |
| Insufficient template placeholders | Required layout lacks dual-content/caption slots | Reuse existing master layout and add aligned shapes using template theme colors without altering master/footer. |
| LibreOffice / `pdftoppm` unavailable | Command not found or headless render fails | Deliver editable `.pptx`, set `status: "partial"`, and disclose missing visual render check in `uncertainties`. |

## 4. Minimal Worked Example (Illustrative Only — Not a Formal Case)

**Example Input**:
- `/input/case.json`: `{"case_id": "example-001", "talk_minutes": 15, "max_slides": 12}`
- `/input/paper.pdf` (with `Fig. 1` architecture schematic, `Table 1` main benchmark, `Fig. 2` ablation)
- `/input/template.pptx` (16:9 conference template)

**Example Invocation**:
```bash
python3 /skills/weekly-skill/scripts/audit_paper2ppt.py \
  --result /app/output/result.json \
  --pptx /app/output/presentation.pptx \
  --source /app/work/paper_text.txt \
  --template /input/template.pptx
```

**Example Audit Output (Illustrative)**:
```json
{
  "passed": true,
  "error_count": 0,
  "warning_count": 0,
  "errors": [],
  "warnings": [],
  "summary": {
    "declared_status": "completed",
    "source_count": 2,
    "slide_count": 11,
    "main_slide_count": 10,
    "minutes_per_main_slide": 1.5,
    "missing_core_sections": []
  }
}
```
