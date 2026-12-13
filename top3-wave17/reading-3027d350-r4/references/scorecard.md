# Scientific Document Parsing Rubric Scorecard & Reference

## 1. 100-Point Rubric Mapping (`reading/product-arena-08-3027d350`)

| Dimension | Weight | Sub-Criteria | Enforcement in This Skill |
|---|---:|---|---|
| Actual Effect (`实际效果`) | 40 | Completion (15), Accuracy (15), Completeness (5), Verifiability (5) | Full structured extraction (`title`, `authors`, `abstract`, `sections`, `tables`, `equations`, `figures`, `references`, `footnotes`), verbatim numbers/symbols (`cm^-2`, `p < 0.001`), merged/uniform tables with `null`/`""` blanks and bound `table_notes`, page/bbox/block provenance on every element. |
| Usage Gain (`使用增益`) | 25 | Quality Gain (15), Efficiency Gain (5), Verifiability (5) | Single-pass `inspect` -> `extract` -> `audit` pipeline deterministically reconstructs two-column reading order without cross-column interleaving and catches ragged tables, mojibake, and LaTeX syntax errors before final delivery. |
| Innovation Gain (`创新增益`) | 15 | New Capability (5), Method Improvement (5), Evidence (5) | Pure-stdlib `pdftotext -bbox-layout` band/gutter two-column reading-order reconstructor, repeating header/footer/watermark isolation, merged-header `colspan` & footnote-binding checks, and ToUnicode/mojibake triage with OCR fallback. |
| Reliable Experience (`可靠体验`) | 10 | Usability (3), Stability (4), Exception Handling (3) | Pure-stdlib CLI works from any `cwd`, exits `0` by default (`--strict` exits `1`), enforces portable relative paths and zero redundant array duplication, and handles encrypted/scanned/garbled/image-table PDFs with honest `partial`/`unreadable` status. |
| Ecosystem Contribution (`生态贡献`) | 10 | Documentation (3), Reusability (4), Shareability (3) | Complete `SKILL.md`, `README.md`, reusable `docparse_audit.py`, this scorecard, synthetic worked example in `example/README.md`, and `GITHUB_URL.txt`. |

## 2. Structural Fidelity Rules by Element

### A. Two-Column Reading Order (`排得对`)
- **Spanning Elements**: Title, authors, affiliations, abstract, wide equations, and full-width tables/figures (`width > 58%` of page width or crossing `[0.42W, 0.58W]`) are emitted as band separators in top-to-bottom order.
- **Column Bands**: Narrow text blocks (`width <= 58%`) between spanning bands are grouped by column (`x_center < 0.5W` = Left, `>= 0.5W` = Right). Emit the entire Left column top-to-bottom within each band before starting the Right column (`extract` does this deterministically).
- **Cross-Page Stitching**: When the last sentence of page $p$ lacks terminal punctuation and continues at the top of page $p+1$, stitch the sentence cleanly while recording `pages: [p, p+1]`.

### B. Complex Tables (`拆得清 — Tables`)
- **Multi-Level Headers & Merged Cells**: Represent grouped headers either as flattened unambiguous column names (`Group / Sub-metric (unit)`) or a nested `headers: [[...], [...]]` array with `{"label": "...", "colspan": N}`; `audit` sums `colspan` widths so valid merged headers pass cleanly.
- **Blank Cells & Footnote Binding**: Every row in a Markdown pipe-table and `rows[]` MUST match the header column count. Preserve blank cells explicitly as `null` or `""` (never shift columns left or zero-fill as `0`). Bind every footnote marker (`*`, `†`, `‡`, `a`) in headers/cells to `table_notes[]` on the table object.
- **Cross-Page Continuation & Image-Only Tables**: Merge `Table N (continued)` rows into one logical table with `pages: [p1, p2]`. Render image-only/rotated tables at 300 DPI + OCR if legible; otherwise record `status: "image_only_unparsed"` with exact `page` and `bbox` in `uncertainties`.

### C. Equations, Superscripts/Subscripts & Symbols (`拆得清 — Formulas`)
- Preserve exact units and superscripts/subscripts (`cm^-2` / `$\mathrm{cm}^{-2}$`, `10^-6`, `H_2O`), statistical inequalities (`p < 0.001`), Greek letters (`α, β, γ, Δ, μ, σ, λ`), and operators (`±, ≤, ≥, ×, →`).
- Wrap inline math in `$...$` and display math in `$$...$$`, keeping equation numbers (`(1)`, `(2a)`) anchored to `(equation_number, latex, page, bbox, block_id)`. Keep currency (`$120`) as plain text.
- Verify balanced `$`, `$$`, and `\begin{...}` / `\end{...}` pairs; never leave unflagged `U+FFFD`, Private-Use-Area (`U+E000–U+F8FF`), or UTF-8-as-Latin1 mojibake (`Â±`, `â‰¤`, `âˆ’`, `Î±`) in a `complete` output.

### D. Figures, Captions, Footnotes & Reference List (`提得全`)
- Separate footnotes from body paragraphs and anchor by marker (`[1]`, `*`, `†`) + `page`.
- Anchor every figure/table caption (`Fig. 1`, `Table 2`) and cross-reference to physical `page`, `bbox`, and `block_id`.
- Parse reference-list entries into structured fields (`ref_id`, `raw_text`, `authors`, `year`, `title`, `venue`, `doi`, `page`, `bbox`/`block_id`).

## 3. Scanned, Encrypted & Garbled-Font Triage Tree

| Condition Detected by `inspect` / `extract` | Required Action | Required `status` |
|---|---|---|
| Clean digital text layer (`>=40` chars/page, `<2%` garbled glyphs) | Run `extract --pdf ...`, reconstruct structured JSON/Markdown, run `audit`. | `"complete"` (if all pages parsed) |
| Low/empty text layer (scanned PDF) + `tesseract` & `pdftoppm` available | Render at 300 DPI (`pdftoppm -png -r 300`), run OCR (`tesseract --psm 6`), verify symbols/numbers, log `extraction_method: "ocr"`. | `"complete"` or `"partial"` (if low-confidence regions remain) |
| Garbled ToUnicode CMap (`>2%` `U+FFFD`/PUA or mojibake) | Fallback to 300 DPI render + OCR on affected pages; if unrecoverable, flag affected spans. | `"partial"` (if any span unrecovered) |
| Encrypted PDF (`/Encrypt` dictionary, password-locked) or corrupted file | Do NOT guess or fabricate text. Log exact file/page state and manual-handoff note in `uncertainties`. | `"unreadable"` or `"failed"` |

## 4. Hard Errors vs. Warnings (`docparse_audit.py audit`)

- **Hard Errors (true structural/fidelity failures)**:
  - `interleaved_column_reading_order`, `interleaved_column_text_corruption`
  - `ragged_markdown_table`, `broken_markdown_table_separator`, `ragged_structured_table`, `ragged_merged_table_header`, `empty_structured_table`
  - `running_header_footer_pollution`
  - `unbalanced_display_latex`, `unbalanced_inline_latex`, `unbalanced_latex_environment`, `unclosed_latex_environment`
  - `unflagged_garbled_font_glyphs`, `garbled_mojibake_symbols`, `dropped_source_numerics`
  - `missing_section_provenance`, `missing_table_provenance`, `empty_or_trivial_parse_output`
  - `dishonest_complete_status_with_unreadable_pages`, `fabricated_text_on_unreadable_page`, `missing_uncertainties_on_non_complete_status`, `unreported_unreadable_pages_in_uncertainties`
  - `sha256_mismatch` (only when an explicit `sha256` is declared and mismatches the file on disk)
- **Warnings (non-blocking advisories)**:
  - `missing_sources_field`, `empty_sources`, `missing_status`, `missing_case_id`, `table_missing_bbox`, `table_footnote_marker_unbound`, `equation_missing_provenance`, `figure_missing_provenance`, `reference_missing_provenance`, `absolute_path_leak`, `redundant_nested_array_duplication`.
