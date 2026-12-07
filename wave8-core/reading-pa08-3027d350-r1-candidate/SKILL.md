---
name: scientific-document-parsing
description: Parse scientific PDFs and research documents into structurally faithful, verifiable outputs preserving multi-column reading order, section hierarchy, complex merged/cross-page tables, inline/display LaTeX formulas, figure/caption cross-references, bibliography entries, and page/bbox provenance while de-noising running headers/footers and honestly flagging scanned, encrypted, or garbled pages via /skills/weekly-skill/scripts/docparse_audit.py. Use when parsing PDFs, reconstructing document layout/tables/equations, or answering evidence-grounded document reading tasks.
---

# Scientific Literature Document Parsing

Read `/input/case.json`, `task.md`, and the actual PDF/document files under `/input` before parsing—never assume content from filenames or domain labels. Deliver verifiable structure (`提得全、排得对、拆得清、核得回`) rather than raw text dumps, and never hallucinate unreadable pages.

## 1. Input Triage & Tooling Probe

1. Inventory `/input` files, probe encryption, text layers, ToUnicode CMap garbling, and installed tools (`pdftotext`, `pdfinfo`, `pdffonts`, `pdftoppm`, `tesseract`):
   ```bash
   python3 /skills/weekly-skill/scripts/docparse_audit.py inspect --root /input --out /app/work/doc_inventory.json
   ```
2. Route each page by actual diagnostic state:
   - **Clean digital text layer**: extract layout-preserving text (`pdftotext -layout` / `pdftotext -bbox-layout` or Python PDF parser) into `/app/work`.
   - **Scanned / image-only pages** (empty or `<40` chars/page) or **garbled ToUnicode fonts** (`U+FFFD` / Private-Use-Area glyphs): render at 300 DPI (`pdftoppm -png -r 300`) and run OCR (`tesseract --psm 6` / `ocrmypdf`) with post-OCR spell/symbol verification; log `extraction_method: "ocr"` and confidence.
   - **Encrypted, corrupted, or un-OCRable pages**: NEVER guess or fabricate text. Record `status: "unreadable"` (or `"encrypted"`/`"corrupted"`) in `page_diagnostics` and document exact page ranges and manual-handoff points in `uncertainties`.

## 2. Multi-Column Reading Order & De-Noising (`排得对` & `提得全`)

1. **Column Segmentation**: Detect spanning regions (title, authors, abstract, wide tables/figures spanning `>58%` page width) vs. multi-column body bands. Read left column top-to-bottom completely before advancing to the right column—zero mid-sentence column interleaving (`串栏`) or accidental merging of adjacent paragraphs.
2. **Running Artifact Removal & Continuity**: Strip repeating running headers, footers, standalone page numbers, and watermarks (`DRAFT`, `CONFIDENTIAL`, `Downloaded from...`), repair soft line-break hyphenation (`optimiza-\ntion` → `optimization`), normalize PDF ligatures (`fi`, `fl`, `ffi`), and stitch cross-page sentences cleanly while preserving page-break locators:
   ```bash
   python3 /skills/weekly-skill/scripts/docparse_audit.py clean --input /app/work/raw_pages.txt --out /app/work/cleaned_pages.json
   ```
3. **Complete Coverage**: Extract body prose, footnotes (separated from body and anchored by marker), figure/table captions, and full bibliography/reference entries without dropping lines or paragraphs.

## 3. Structural Fidelity: Hierarchy, Tables, Formulas & References (`拆得清`)

1. **Metadata & Section Hierarchy**: Reconstruct title, authors, affiliations, abstract, multi-level numbered headings (`H1`–`H4`, e.g., `1`, `1.1`, `1.1.1`), paragraphs, and structured bibliography entries (ref number, authors, year, title, venue, DOI/URL).
2. **Complex Tables**: Preserve multi-level headers, `rowspan`/`colspan` merged cells, units, table footnotes, and cross-page continuation tables (`Table 2 (continued)`—merge rows while recording `pages: [p1, p2]`). Every Markdown pipe-table and structured `rows[]` array MUST have uniform column counts; mark blank cells explicitly (`""` or `"not_reported"`) rather than shifting columns or zero-filling. For image-only or rotated tables, render at 300 DPI + OCR or flag `status: "image_only_unparsed"` in `uncertainties`.
3. **Formulas & Special Symbols**: Recover inline (`$...$`) and display (`$$...$$`) LaTeX with exact superscripts/subscripts, Greek letters (`α, β, Δ, μ, σ`), operators (`±, ≤, ≥, ×, →`), and equation numbers `(1)` anchored to surrounding text. Keep all LaTeX delimiters and `\begin{...}/\end{...}` environments balanced; never drop or alter numerical values.
4. **Figures & Cross-References**: Anchor every figure/table caption and in-text cross-reference (`Fig. 1`, `Table 2`, `Eq. (3)`) to its physical `page` and `bbox`/`block_id`. Treat figures/equations as structural elements unless the task asks for interpretation.
5. **Multilingual & Misordered-Page Handling**: Preserve CJK/Latin mixed scripts verbatim in UTF-8 without mojibake, and record both physical PDF page index (`page`) and printed folio (`printed_page`) whenever front-matter Roman numerals or out-of-order scans diverge.

## 4. Provenance, Honest Status & Self-Audit (`核得回`)

1. **Exact Provenance**: Attach 1-indexed physical `page` (plus printed page if misordered/offset), `bbox` (`[x0, y0, x1, y1]`) or `block_id`/`span`, and `extraction_method` to every section, table, equation, figure, and key answer.
2. **Native Contract & Incremental Delivery**: Work in `/app/work`; write final deliverables to `/app/output/result.json` (plus companion Markdown/HTML/CSV if requested) honoring every native `output_contract` field, `case_id`, and path style (`/input/...` or relative) verbatim. Save an honest partial deliverable early within the 64-request / 900s / 16384-token budget.
3. **Non-Blocking Self-Audit** (exits `0` by default with structured `errors`/`warnings`; accepts plain-string or object `sources`/`uncertainties` and optional `sha256`; pass `--markdown` and `--source-text` when available to verify Markdown tables and numerical recall):
   ```bash
   python3 /skills/weekly-skill/scripts/docparse_audit.py audit --result /app/output/result.json --source-dir /input
   ```
   Pass `--strict` only in CI/unit tests when a non-zero exit code on hard errors is desired.
4. **Honest Status Rule**: Set `status` to `"partial"`, `"unreadable"`, or `"failed"` (never `"complete"`) whenever any page is encrypted, corrupted, un-OCRable, or has unrecovered garbled glyphs/image-only tables, and explain exact limits in `uncertainties`.
5. **Zero Fabrication & Verification**: Never backfill missing values from domain priors; verify that key extracted numbers, table row counts, and equation symbols match the raw PDF text/rendered image before finalizing.
6. Detailed rubric mapping, OCR/table/formula schemas, and synthetic worked example: [README.md](README.md), [references/scorecard.md](references/scorecard.md), [example/README.md](example/README.md).
