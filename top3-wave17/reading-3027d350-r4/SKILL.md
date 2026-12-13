---
name: scientific-document-parsing
description: Parse scientific PDFs and research documents into structurally faithful, verifiable outputs preserving two-column reading order without cross-column interleaving, section hierarchy, merged/cross-page tables with null/empty blank cells and bound footnotes, superscript/subscript/Greek/LaTeX equation integrity without mojibake, figure captions, bibliography, and page/bbox/block locators via /skills/weekly-skill/scripts/docparse_audit.py. Use when parsing PDFs, reconstructing layout/tables/equations, or answering evidence-grounded scientific reading tasks.
---

# Scientific Literature Document Parsing

Read `/input/case.json`, `task.md`, and the actual PDF/document files under `/input` before parsing—never assume content from filenames or domain labels. Deliver verifiable structure (`提得全、排得对、拆得清、核得回`) rather than raw text dumps, and never fabricate unreadable pages.

## 1. Input Triage & Single-Pass Reading-Order Extraction

1. Inventory `/input` files and probe encryption, text layers, ToUnicode CMap garbling, and installed tools (`pdftotext`, `pdfinfo`, `pdffonts`, `pdftoppm`, `tesseract`):
   ```bash
   python3 /skills/weekly-skill/scripts/docparse_audit.py inspect --root /input --out /app/work/doc_inventory.json
   ```
2. Route each page by actual diagnostic state:
   - **Clean digital text layer**: run single-pass two-column reading-order extraction (reconstructs full-width spanning bands vs. Left-before-Right column order from `pdftotext -bbox-layout`, strips repeating headers/footers/page numbers/watermarks, de-hyphenates, and emits `page`/`bbox`/`block_id` locators):
     ```bash
     python3 /skills/weekly-skill/scripts/docparse_audit.py extract --pdf /input/<file>.pdf --out /app/work/extracted_doc.json --markdown /app/work/extracted_draft.md
     ```
     If `pdftotext -bbox-layout` is unavailable, extract text via Python PDF parser and run `clean --input /app/work/raw_pages.txt --out /app/work/cleaned_pages.json`.
   - **Scanned / image-only pages** (`<40` chars/page) or **garbled ToUnicode fonts** (`U+FFFD`/PUA/mojibake): render at 300 DPI (`pdftoppm -png -r 300`) and run OCR (`tesseract --psm 6` / `ocrmypdf`) with post-OCR symbol/number verification; log `extraction_method: "ocr"` and confidence.
   - **Encrypted, corrupted, or un-OCRable pages**: NEVER guess or fabricate text. Record `status: "unreadable"` (or `"encrypted"`/`"corrupted"`) in `page_diagnostics` with empty text and exact page ranges + manual-handoff notes in `uncertainties`.

## 2. Two-Column Reading Order & De-Noising (`排得对` & `提得全`)

1. **Zero Cross-Column Interleaving**: Separate spanning regions (title, authors, abstract, wide tables/figures `>58%` page width) from multi-column body bands. Emit the entire Left column top-to-bottom within each band before advancing to the Right column—never interleave lines across columns (`串栏`) or merge distinct paragraphs.
2. **Artifact Isolation & Continuity**: Strip repeating running headers, footers, standalone page numbers, and watermarks (`DRAFT`, `CONFIDENTIAL`, `Downloaded from...`) into `removed_artifacts`—never into body prose. Repair soft line-break hyphenation (`optimiza-\ntion` → `optimization`) while preserving true compounds/units (`self-attention`, `X-ray`, `cm^-2`), normalize PDF ligatures (`fi`, `fl`, `ffi`), and stitch cross-page sentences with page-break locators.
3. **Complete Coverage**: Extract title, authors, affiliations, abstract, multi-level numbered sections (`H1`–`H4`), footnotes (separated from body and anchored by marker), figure/table captions, and full reference-list entries (`ref_id`, `authors`, `year`, `title`, `venue`, `doi`, `page`, `bbox`/`block_id`) without dropping lines or paragraphs. Preserve CJK/Latin UTF-8 verbatim and record both physical `page` and `printed_page` when offset or misordered.

## 3. Tables, Equations/Symbols & Figure/Reference Fidelity (`拆得清`)

1. **Complex Table Structure**: Preserve multi-level merged headers (`colspan`/`rowspan` or flattened `Group / Sub-metric (unit)`), units, error bars, and cross-page continuation tables (`Table 2 (continued)` merged with `pages: [p1, p2]`). Every Markdown pipe-table and `rows[]` array MUST have uniform column counts: preserve blank cells explicitly as `null` or `""` (never shift columns left or zero-fill as `0`). Bind every table footnote marker (`*`, `†`, `‡`, `a`) to `table_notes` on the table object. For image-only/rotated tables, render at 300 DPI + OCR or flag `status: "image_only_unparsed"` in `uncertainties`.
2. **Equation, Symbol & Super/Subscript Integrity**: Preserve exact superscripts/subscripts (`cm^-2`, `10^-6`, `H_2O`), inequalities (`p < 0.001`), Greek letters (`α, β, Δ, μ, σ, λ`), and operators (`±, ≤, ≥, ×, →`). Wrap inline (`$...$`) and display (`$$...$$`) math in balanced LaTeX (`\begin{...}`/`\end{...}` matched) with equation numbers `(1)` anchored to `page`/`bbox`; never emit garbled UTF-8 mojibake (`Â±`, `â‰¤`, `U+FFFD`). Keep currency (`$120`) as plain text.
3. **Figure Captions & References**: Anchor every figure/table caption, in-text cross-reference (`Fig. 1`, `Table 2`, `Eq. (3)`), and bibliography entry to physical `page` and `bbox`/`block_id`. Treat figures/equations as structural elements unless interpretation is requested.

## 4. Contract Hygiene, Honest Status & Non-Blocking Audit (`核得回`)

1. **Strict `output_contract.result_fields` & Portable Paths**: Work in `/app/work`; write `/app/output/result.json` (plus requested companion Markdown/CSV) early within the 64-request / 900s / 16384-token budget. Honor `case_id` and every native `output_contract.result_fields` key verbatim in a single canonical location—NEVER duplicate large `sections`/`tables`/`references` arrays both at top-level and under `result.*`. Use portable relative paths (e.g., `paper.pdf#page=1-3`, `parsed.md`); never leak `/Users/...`, `/home/...`, or `/app/work/...` absolute paths.
2. **Non-Blocking Self-Audit** (single-pass, exits `0` by default with structured `errors`/`warnings`; pass `--strict` only in CI/unit tests):
   ```bash
   python3 /skills/weekly-skill/scripts/docparse_audit.py audit --result /app/output/result.json --source-dir /input
   ```
   Pass `--markdown` and `--source-text` when available to check Markdown tables, mojibake, and numerical recall.
3. **Honest Status & Zero Fabrication**: Set `status` to `"partial"`, `"unreadable"`, or `"failed"` (never `"complete"`) whenever any page is encrypted, corrupted, scanned without OCR, or has unrecovered garbled glyphs/image-only tables, and document exact limits in `uncertainties`. Verify key numbers, table row counts, and equation symbols against raw PDF text before finalizing.
4. Full rubric scorecard, element schemas, and synthetic worked example: [README.md](README.md), [references/scorecard.md](references/scorecard.md), [example/README.md](example/README.md).

### R4 Precision Guards (Zero-Fabrication Tables, Clean Headers & Structured Footnotes)
- **Never fabricate multi-row merged headers** from a table caption on a single-row table; only emit multi-row/colspan headers when the source literally has stacked header rows.
- **Structured footnote bindings**: Whenever a column header or cell carries a footnote marker (`*`, `†`, `‡`), bind it explicitly in `tables[].footnote_bindings` (`{"marker", "target_column", "text"}`) in addition to `table_notes`.
- **Clean Markdown & bibliography fields**: Once repeating running headers/footers are stripped into `removed_artifacts`, **never re-inject the stripped header text inside HTML comments** in `parsed.md`, never echo raw source equations redundantly beside LaTeX, and keep `references[].venue` clean (journal name only—do not duplicate year/volume/pages inside `venue`).
