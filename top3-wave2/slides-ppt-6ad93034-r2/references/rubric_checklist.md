# Academic PPT Generation & Surgical Editing Checklist (R2)

## 1. Narrative Architecture & Verbatim Scientific Fidelity
- **Experimental / Empirical**: Title & Motivation -> Research Gap & Hypothesis -> Experimental Setup / Dataset -> Main Quantitative Results -> Ablations / Controls -> Limitations & Takeaway.
- **Survey / Review**: Scope & Taxonomy -> Comparison Matrix (native table) -> Key Trade-offs & Bottlenecks -> Open Challenges & Synthesis.
- **Theoretical / Method**: Problem Formulation -> Core Assumptions & Notation -> Main Theorem / Algorithm Intuition -> Complexity / Proof Sketch -> Empirical Validation & Boundaries.
- **1-Message-Per-Slide Rule**: Every slide must have a unique claim-oriented title and `<= 6` concise bullets (`<= 120` words, `<= 600` visible chars). Move equations, secondary caveats, and talking script to speaker notes.
- **Verbatim Qualifiers & Literal Headers**: Keep full sample-size and experimental qualifiers verbatim on-slide (e.g., `n = 3 cells/group`, never shorten to `n = 3`). Keep table headers strictly anchored to source JSON keys and units (e.g., `1st Cycle (mAh g⁻¹)` / `100th Cycle (mAh g⁻¹)` matching `c1_mAh_g`/`c100_mAh_g`). Harmonize Unicode chemistry/SI notation (`LiNbO₃`, `25 °C`, `Li/Li⁺`, `−3.0`) with untouched slides.

## 2. Surgical In-Place Editing & Full OOXML Preservation
- **Byte-Identical Backup First**: Copy starter `.pptx` to a backup file before editing and verify identical SHA-256. Include an explicit rollback command (`cp <backup.pptx> <edited.pptx>`) in the edit report.
- **Part-Level Scope Lock**: Edit ONLY target slides. Preserve all untouched `ppt/slides/slide*.xml`, `ppt/notesSlides/notesSlide*.xml`, `ppt/slideMasters/*`, `ppt/theme/*`, and `<p:sldSz>` byte-for-byte.
- **Complete Hash Audit**: Run `ppt_edit_audit.py audit --pptx <edited.pptx> --before <starter.pptx> --backup <backup.pptx> --allowed-slides <list>` in one pass and copy the exact before/after SHA-256 hashes of modified slide/notes parts (plus unchanged status of untouched slide/notes/master/theme parts) into the edit report.

## 3. Figures & Tables: Native Rebuild vs. Original Embed
| Source Asset | Action | Requirements |
|---|---|---|
| Paper data table / CSV / JSON metrics | Build native editable OOXML table or chart | Exact values, literal source-anchored headers/units, full sample sizes (`n = ...`), error bars/p-values, font `>= 12.0 pt` |
| Microscopy, gel, photo, schematic, complex bitmap plot | Embed original image asset with locked aspect ratio | Preserve caption, figure number (`Fig. X`), units, and source locator; never crop axis labels |
| Bitmap chart whose raw numbers are requested but unreadable | Do NOT guess/digitize from memory | Cite qualitative trend only or mark `status: "partial"` and log exact limitation in `uncertainties` |
| Requested figure missing from `/input` | Do NOT invent placeholder curves | Disclose across all 4 surfaces: on-slide brief note + speaker notes + edit report + `result.json` `uncertainties` (`status: "partial"`) |

## 4. Layout, Typography & Visual QA
- **Typography**: All body, table, and footer text `>= 12.0 pt` (`14–16 pt` preferred for body, `>= 22 pt` for titles). Condense copy rather than shrinking fonts below `12.0 pt`.
- **Contrast & Zero-Overlap Geometry**: WCAG sRGB contrast `>= 4.5:1` (`>= 3.0:1` large text). Zero shapes outside `<p:sldSz>` bounds and zero overlapping bounding boxes (abut accent bars cleanly next to cards). Use symmetric margins and clean semantic shape names (`Slide3_*`).
- **Zero Placeholder Leaks**: Eliminate every `TODO`, `TBD`, `DRAFT`, `Placeholder`, `FIXME`, `XXX`, `Click to add`, `Lorem ipsum`, and `{{TOKEN}}` string across slide text, tables, footers, and speaker notes.
- **Optional Visual Render QA**: If `soffice` and `pdftoppm` are installed, render PDF/PNG previews and inspect for wrap, clipping, overlap, or blank renders. If `soffice` is absent, honestly disclose in the edit report and `result.json` `uncertainties` without fabricating previews.
