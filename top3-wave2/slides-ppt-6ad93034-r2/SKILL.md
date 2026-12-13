---
name: academic-ppt-gen-edit
description: Generate and surgically edit academic PowerPoint (.pptx) decks from papers, data tables, and templates with 1-message-per-slide rigor, verbatim scientific qualifiers, literal source-anchored headers, full OOXML part-level preservation, optional LibreOffice visual QA, and a single-pass deterministic audit.
---

# Academic PPT Generation & Surgical Editing

## 1. Read Real Inputs & Classify Mode
Read `/input/case.json`, `task.md`, and every referenced paper, data table, figure, `.potx`/`.pptx` template, or starter deck directly—never infer discipline, numbers, or layout from labels. Extract:
- **Mode**: (a) **Greenfield generation** from paper/outline + template, or (b) **Surgical in-place edit** of an existing `.pptx` (compress, expand, adapt audience—advisor/reviewer/peer—or switch language on target slides).
- **Hard constraints**: Audience, talk duration, fixed/max slide count, mandatory layouts/masters, recurring footers/fonts/palette, and native `output_contract` fields verbatim (keep `/input` untouched; scratch in `/app/work`; final deliverables in `/app/output`).

## 2. Narrative Arc, Verbatim Qualifiers & Evidence Map
Build a crisp scientific arc (Experimental: Problem -> Setup -> Results -> Ablations -> Takeaway; Survey: Scope -> Matrix -> Trade-offs -> Gaps; Theory: Formulation -> Assumptions -> Main Result -> Proof Sketch -> Validation). Save `/app/work/evidence.json` (or `/app/output/evidence.json`) mapping each slide to:
- Narrative role, target layout, **one defensible takeaway**, and full source locator (`file#page=N, Section X, Table/Fig Y`).
- Exact unrounded metrics, derived deltas/ratios, units, error bars, and p-values. Never round from memory or put unsupported claims on slides.
- **Verbatim Qualifier & Literal Header Fidelity**: Preserve full sample-size and experimental qualifiers verbatim on-slide (e.g., `n = 3 cells/group`, never silently shortening to `n = 3`). Keep table headers strictly anchored to source JSON keys and units rather than inventing narrower abbreviations.

## 3. Surgical Editing, Native Visuals & Typography
Inventory `<p:sldSz>`, masters, layouts, placeholders, and theme fonts/colors before modifying anything:
- **Byte-identical backup & scope lock**: Copy the starter `.pptx` to a byte-identical backup (e.g., `/app/output/<name>_v0_backup.pptx` or `/app/work/v0_starter.pptx`) before editing and include an explicit rollback command in the edit report. Modify ONLY target slides; **preserve all untouched `slide*.xml`, `notesSlide*.xml`, `slideMaster*`, and `theme*` parts intact**.
- **Native PresentationML**: Edit via `python-pptx` reusing template layouts. Rebuild raw tables/metrics as native editable OOXML tables/charts; embed original microscopy/bitmap assets with locked aspect ratio and matching captions—never invent placeholder curves or flatten tables into screenshots.
- **Layout & legibility**: Enforce font `>= 12.0 pt` across all body, table, and footer text; **zero overlapping bounding boxes** (abut accent bars cleanly next to cards); balanced 16:9 margins; WCAG contrast `>= 4.5:1` (`>= 3.0:1` large text); unique claim-oriented titles; semantic shape names; Unicode SI/chemistry notation harmonized with the deck; `<= 6` bullets / `<= 120` words / `<= 600` chars; visible on-slide/footer source locators; speaker notes on `>= 80%` of slides; zero leftover `TODO`/`TBD`/`DRAFT`/`Placeholder` strings.

## 4. Optional Visual QA (LibreOffice / `pdftoppm`)
If `soffice` and `pdftoppm` are installed, render real previews in `/app/output` and inspect every PNG for clipping, overlap, font fallback overflow, or blank renders:
```bash
command -v soffice >/dev/null && soffice --headless --convert-to pdf /app/output/deck.pptx --outdir /app/output && pdftoppm -png -r 150 /app/output/deck.pdf /app/output/slide
```
If `soffice` or a template font is absent, **never fabricate previews**—disclose the exact gap honestly in the edit report and `result.json` `uncertainties`.

## 5. Single-Pass Deterministic Audit (`/skills/weekly-skill/scripts/ppt_edit_audit.py`)
Run ONE fast non-blocking audit call before finalizing (exits `0` by default with structured `errors`/`warnings` JSON; pass `--strict` to exit `1` on errors):
```bash
python3 /skills/weekly-skill/scripts/ppt_edit_audit.py audit --pptx /app/output/deck.pptx --before /input/starter.pptx --backup /app/output/deck_v0_backup.pptx --allowed-slides 3 --evidence /app/output/evidence.json --result /app/output/result.json --base-dir /app/output
```
Omit `--before`/`--backup`/`--allowed-slides` for greenfield decks, or add `--preview-dir /app/output` when PNG/PDF previews exist. The single pass verifies: (a) backup SHA-256 byte-identical to original, (b) all untouched `slide*.xml`, `notesSlide*.xml`, and `slideMaster*`/`theme*` XML hashes match original, (c) zero overlapping bounding boxes, (d) min font `>= 12.0 pt` & WCAG contrast, (e) zero leftover `TODO`/`TBD`/`DRAFT`/`Placeholder` strings, and (f) exact before/after SHA-256 hashes for modified slide/notes parts to record in the edit report. Fix every `error` and re-run; see `/skills/weekly-skill/references/rubric_checklist.md`.

## 6. Deliver `result.json` & 4-Surface Missing-Asset Disclosure
Populate `/app/output/result.json` with `case_id`, all native `output_contract` fields verbatim, consistent relative artifact paths (matching the edit report), `sources`, `uncertainties`, and honest `status` (`completed`, `partial`, `failed`, or `blocked`). When any requested figure, asset, or renderer is missing, **never fabricate data or curves**—disclose the omission consistently across **all 4 surfaces**:
1. **On-slide brief note** (e.g., `SEM image omitted (not provided)`),
2. **Speaker notes** (brief Q&A note on the missing asset),
3. **Edit report** (exact missing path + before/after SHA-256 hashes + rollback command), and
4. **`result.json` `uncertainties`** with `status: "partial"`.
