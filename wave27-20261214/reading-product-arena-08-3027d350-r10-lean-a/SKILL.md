---
name: scientific-document-parsing
description: Parse scientific PDFs and research documents into structurally faithful, verifiable Markdown and JSON preserving multi-column reading order, de-hyphenation, section hierarchy, exact tables, LaTeX equations, figure captions, footnotes, bibliography, and page/block/bbox provenance while stripping running noise into stripped_noise[] and honestly marking unreadable regions via /skills/weekly-skill/scripts/docparse_audit.py. Use when parsing PDFs, reconstructing document layout/tables/equations, or answering evidence-grounded document reading tasks.
---

# Scientific Literature Document Parsing

Read `/input/case.json`, `task.md`, and the actual PDF files under `/input` before parsing—never assume content from filenames or labels. Deliver verifiable structure (`提得全、排得对、拆得清、核得回`) rather than raw text dumps, and never fabricate unreadable content.

## 1. Fast 1-Pass Workflow

1. **Single-Pass Extraction**: Probe text layer vs. scanned/encrypted pages and extract in one pass into `/app/work`:
   - **Clean digital text**: extract layout/coordinates (`pdftotext -bbox-layout` / `pdftotext -layout` or Python PDF parser).
   - **Scanned / image-only (`<40` chars/page) or garbled ToUnicode (`U+FFFD`/PUA)**: render at 300 DPI (`pdftoppm -png -r 300`) and run OCR (`tesseract --psm 6`); log `extraction_method: "ocr"` and confidence.
   - **Encrypted / corrupt / un-OCRable**: do NOT guess; flag immediately as unreadable.
2. **Write Deliverables Early**: Emit clean companion Markdown (pure readable prose, free of inline provenance clutter) + canonical `/app/output/result.json` early within the 64-request / 900s / 16384-token budget, honoring every native `output_contract` field, `case_id`, portable relative artifact paths, and complete `page`/`block_id`/`bbox` provenance. Echo the `output_contract` key names **verbatim** (including `case_id`, `status`, `sources`, `uncertainties`, `stripped_noise`), and copy every quoted string, number, cell, and symbol character-for-character from the PDF—never paraphrase, fill gaps, or truncate with `...`.
3. **Single Non-Blocking Self-Audit**: Run at most 1 non-blocking audit at the end (exits `0` by default with structured `errors`/`warnings`; pass `--strict` only in CI/unit tests; `inspect`/`clean` subcommands are optional helpers):
   ```bash
   python3 /skills/weekly-skill/scripts/docparse_audit.py audit --result /app/output/result.json --source-dir /input
   ```

## 2. Multi-Column Reading Order & De-Noising (`排得对` & `提得全`)

1. **Column-Wise Reading Order**: Separate full-width spanning elements (title, authors, abstract, wide tables/figures `>58%` page width) from multi-column body bands. Read left column top-to-bottom completely before advancing to the right column—never interleave columns (`串栏`) or merge distinct paragraphs. **Order Gate**: before advancing a column, verify that band's emitted `block_id`s are monotone by `bbox` y-then-x and that no block was assigned to a non-overlapping column band; log the per-page band sequence in `reading_order` so any inversion is traceable rather than silent.
2. **Clean De-Hyphenation & Ligatures**: Rejoin soft line-break hyphenated words (`optimiza-\ntion` → `optimization`, `selec-\ntivity` → `selectivity`) while preserving true compound hyphens (`self-attention`, `X-ray`, `well-known`) and normalizing PDF ligatures (`fi`, `fl`, `ffi`). Stitch cross-page sentences cleanly with page-break locators.
3. **Noise Isolation**: Strip repeating running headers, footers, standalone page numbers, and watermarks (`DRAFT`, `CONFIDENTIAL`, `Downloaded from...`) cleanly into `stripped_noise[]`—never allow them to pollute body paragraphs.
4. **Full Coverage**: Preserve title, authors, affiliations, abstract, multi-level numbered sections (`H1`–`H4`), captions, footnotes, and complete bibliography entries verbatim without dropping lines or paragraphs. Preserve CJK/Latin UTF-8 verbatim and record both physical `page` and `printed_page` when offset/misordered. **Zero-Drop Gate**: enumerate every caption (`Fig.`/`Table`/`Scheme`/`Algorithm`) and every numbered display equation per page before writing, then assert emitted count equals enumerated count (dropped = 0); any anchor that cannot be placed in reading order is emitted at its `bbox` position or listed in `uncertainties[]`—never omitted.

## 3. Structured Tables, Equations, Figures & Footnotes (`拆得清`)

1. **Exact Tables**: Extract every table into exact row/column matrices preserving multi-level headers, merged-cell spans (`rowspan`/`colspan`), units, error bars, cross-page continuations (`pages: [p1, p2]`), and table footnotes. Every Markdown pipe-table and structured `rows[]` array MUST have uniform column counts; mark blank cells explicitly (`""` or `"not_reported"`) rather than shifting columns or zero-filling. Never silently drop table rows. **Cell Gate**: assert each row's cell count equals its header-span total and that every cell's `bbox` x-range falls inside its declared column band (a shifted/misaligned cell is a parse error, not a data value); record `rowspan`/`colspan` merges explicitly so downstream readers can rebuild the grid.
2. **LaTeX Equations & Symbols**: Preserve inline (`$...$`) and display (`$$...$$`) math in clean LaTeX with exact superscripts/subscripts, Greek letters (`α, β, Δ, μ, σ`), operators (`±, ≤, ≥, ×, →`), equation numbers `(1)`, and balanced delimiters/`\begin{...}` environments. Keep currency (`$120`) as plain text, not LaTeX.
3. **Figures & Footnotes**: Keep figure/table captions, in-text cross-references (`Fig. 1`, `Table 2`, `Eq. (3)`), and footnotes attached with exact `page`/`block_id`/`bbox` locators in `result.json`; separate footnotes cleanly from body prose and never silently drop them.

## 4. Scanned / Corrupt / Unreadable Honesty (`核得回`)

1. **Exact Unreadable Markers**: Whenever OCR fails, formulas/tables are blurred or image-only, or pages are missing, encrypted, garbled, or corrupt, mark the exact region with `[UNREADABLE: page X, bbox/region]` and record it in `page_diagnostics` and `uncertainties` with manual-handoff points.
2. **Honest Status & Zero Fabrication**: Set `status: "partial"` (or `"unreadable"`/`"failed"`, never `"complete"`) whenever any page or region is unreadable or unrecovered. Never fabricate missing numbers, text, or table cells from domain priors.
3. **Provenance & Verification**: Attach 1-indexed `page`, `block_id`, and `bbox` (`[x0, y0, x1, y1]`) across sections, tables, equations, figures, and unreadable regions in `result.json`, and verify key numbers, row counts, and symbols against raw PDF text before finalizing.
4. **Final Completeness Check**: Re-read `task.md` for every asked deliverable (answers, structured fields, translations, tables, evidence) and confirm each is present, fully written, and traceable to a page/block—anything absent or unrecoverable goes to `uncertainties[]` with `status: "partial"` rather than being dropped or padded. Detailed rubric mapping, schemas, and synthetic example: [README.md](README.md), [references/scorecard.md](references/scorecard.md), [example/README.md](example/README.md).
