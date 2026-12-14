# Scientific Document Parsing Rubric Scorecard & Reference

## 1. 100-Point Rubric Mapping (`reading/product-arena-08-3027d350`)

| Dimension | Weight | Sub-Criteria | Enforcement in This Skill |
|---|---:|---|---|
| Actual Effect (`实际效果`) | 40 | Completion (15), Accuracy (15), Completeness (5), Verifiability (5) | Full structured extraction (`title`, `authors`, `abstract`, `sections`, `tables`, `equations`, `figures`, `references`, `footnotes`), verbatim numbers/symbols, uniform column-count tables, page/bbox provenance on every element. |
| Usage Gain (`使用增益`) | 25 | Quality Gain (15), Efficiency Gain (5), Verifiability (5) | Automated `inspect` -> `clean` -> `audit` pipeline eliminates manual de-noising and catches two-column interleaving, ragged tables, and LaTeX syntax errors before final delivery. |
| Innovation Gain (`创新增益`) | 15 | New Capability (5), Method Improvement (5), Evidence (5) | Layout-band bbox reading-order verifier, repeating header/footer/watermark detector, cross-page continuation table merging, and ToUnicode PUA garble detection with OCR fallback. |
| Reliable Experience (`可靠体验`) | 10 | Usability (3), Stability (4), Exception Handling (3) | Pure-stdlib CLI works from any `cwd`, handles encrypted/scanned/garbled/image-table/misordered-page PDFs with explicit `partial`/`unreadable` status and manual-handoff coordinates. |
| Ecosystem Contribution (`生态贡献`) | 10 | Documentation (3), Reusability (4), Shareability (3) | Complete `SKILL.md`, `README.md`, reusable `docparse_audit.py`, this scorecard, and synthetic worked example in `example/README.md`. |

## 2. Structural Fidelity Rules by Element

### A. Multi-Column Reading Order (`排得对`)
- **Spanning Elements**: Title, authors, affiliations, abstract, wide equations, and full-width tables/figures (`width > 58%` of page width) are read in top-to-bottom band order.
- **Column Bands**: Narrow text blocks (`width <= 58%`) are grouped by column (`x_center < mid_x` = Left, `>= mid_x` = Right). Emit the entire Left column top-to-bottom within a band before starting the Right column.
- **Cross-Page Stitching**: When the last sentence of page $p$ lacks terminal punctuation and continues at the top of page $p+1$, stitch the sentence cleanly while recording `pages: [p, p+1]`.

### B. Complex Tables (`拆得清 — Tables`)
- **Multi-Level Headers & Merged Cells**: Represent grouped headers either as flattened unambiguous column names (`Group / Sub-metric (unit)`) or a nested `headers: [[...], [...]]` array; preserve `rowspan`/`colspan` semantics without shifting subsequent cells left.
- **Cross-Page Continuation Tables**: Merge `Table N (continued)` rows into a single logical table object with `pages: [p1, p2]`, retaining original units and table footnotes (`table_notes`).
- **Uniform Column Count**: Every row in a Markdown pipe-table and every row in `rows[]` MUST match the header column count. Use `""` or `"not_reported"` for blank cells—never drop cells or zero-fill.
- **Image-Only Tables**: Render at 300 DPI + OCR if legible; otherwise record `status: "image_only_unparsed"` with exact `page` and `bbox` in `uncertainties`.

### C. Formulas & Special Characters (`拆得清 — Formulas`)
- Wrap inline math in `$...$` and display math in `$$...$$`, preserving superscripts (`^{...}`), subscripts (`_{...}`), fractions (`\frac{}{}`), Greek letters (`\alpha, \beta, \Delta, \mu, \sigma`), and operators (`\pm, \le, \ge, \times, \to`).
- Keep equation numbers (`(1)`, `(2a)`) anchored to their equation record (`equation_number`, `latex`, `page`, `bbox`).
- Verify balanced `$`, `$$`, and `\begin{...}` / `\end{...}` pairs; never leave unflagged `U+FFFD` or Private-Use-Area (`U+E000–U+F8FF`) garbled glyphs in a `complete` output.

### D. Figures, Captions, Footnotes & Bibliography (`提得全`)
- Separate footnotes from body paragraphs and anchor by superscript marker (`[1]`, `*`, `†`) + `page`.
- Anchor every figure/table caption (`Fig. 1`, `Table 2`) and cross-reference to its physical `page` and `bbox`.
- Parse bibliography/reference entries into structured fields (`ref_id`, `raw_text`, `authors`, `year`, `title`, `venue`, `doi`) with source `page`.

## 3. Scanned, Encrypted & Garbled-Font Triage Tree

| Condition Detected by `inspect` | Required Action | Required `status` |
|---|---|---|
| Clean digital text layer (`>=40` chars/page, `<2%` garbled glyphs) | Extract layout text (`pdftotext -layout` / `-bbox-layout`), run `clean`, reconstruct structure, run `audit`. | `"complete"` (if all pages parsed) |
| Low/empty text layer (scanned PDF) + `tesseract` & `pdftoppm` available | Render at 300 DPI (`pdftoppm -png -r 300`), run OCR (`tesseract --psm 6`), verify symbols/numbers, log `extraction_method: "ocr"`. | `"complete"` or `"partial"` (if low-confidence regions remain) |
| Garbled ToUnicode CMap (`>2%` `U+FFFD`/PUA glyphs) | Fallback to 300 DPI render + OCR on affected pages; if unrecoverable, flag affected spans. | `"partial"` (if any span unrecovered) |
| Encrypted PDF (`/Encrypt` dictionary, password-locked) or corrupted file | Do NOT guess or fabricate text. Log exact file/page state and manual-handoff note in `uncertainties`. | `"unreadable"` or `"failed"` |

## 4. Hard Errors vs. Warnings (`docparse_audit.py audit`)

- **Hard Errors (Law 5 — true structural/fidelity failures)**:
  - `interleaved_column_reading_order` / `interleaved_column_text_corruption`
  - `ragged_markdown_table`, `broken_markdown_table_separator`, `ragged_structured_table`, `empty_structured_table`
  - `running_header_footer_pollution`
  - `unbalanced_display_latex`, `unbalanced_inline_latex`, `unbalanced_latex_environment`, `unclosed_latex_environment`
  - `unflagged_garbled_font_glyphs`, `dropped_source_numerics`
  - `missing_section_provenance`, `missing_table_provenance`, `empty_or_trivial_parse_output`
  - `dishonest_complete_status_with_unreadable_pages`, `fabricated_text_on_unreadable_page`, `missing_uncertainties_on_non_complete_status`, `unreported_unreadable_pages_in_uncertainties`
  - `sha256_mismatch` (only when an explicit `sha256` is declared and mismatches the file on disk)
- **Warnings (non-blocking advisories)**:
  - `missing_sources_field`, `empty_sources`, `missing_status`, `missing_case_id`, `table_missing_bbox`, `equation_missing_provenance`.
