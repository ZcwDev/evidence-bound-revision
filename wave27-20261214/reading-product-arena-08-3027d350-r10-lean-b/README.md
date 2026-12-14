# Scientific Literature Document Parsing (`scientific-document-parsing`)

A lightweight, pure-stdlib Skill and auditing workflow for high-fidelity scientific PDF and research-document parsing (`文献文档解析`) in the Bohrium Harbor runtime.

## Scope & Core Pillars

Designed around the four scientific document-parsing fidelity pillars:

1. **提得全 (Completeness & De-Noising)**: Extract body text, figure/table captions, footnotes, and bibliography/references verbatim while stripping repeating running headers, footers, page numbers, and watermarks.
2. **排得对 (Multi-Column Reading Order)**: Segment spanning regions (titles, abstracts, wide tables/figures) from two-column / multi-column body bands; eliminate column interleaving (`串栏`), misordered lines, and accidental paragraph merging; stitch cross-page continuations and repair soft line-break hyphenation.
3. **拆得清 (Structural Fidelity)**: Reconstruct multi-level section/heading hierarchies (`H1`–`H4`), complex tables (merged cells, `rowspan`/`colspan`, multi-level headers, cross-page continuation tables, units, footnotes), inline/display LaTeX equations (superscripts/subscripts, Greek letters, special symbols, equation numbers), figure/caption cross-references, and structured bibliography entries.
4. **核得回 (Provenance & Honest Degradation)**: Anchor every extracted element to physical `page` (and `printed_page` when offset/misordered), `bbox` or `block_id`, and `extraction_method` (`text_layer`, `ocr`, `hybrid`). Detect encrypted, corrupted, scanned/image-only, or ToUnicode-garbled pages and report `partial`/`unreadable` honestly instead of fabricating text.

## Directory Layout

- `SKILL.md` — Primary Agent skill instructions (40 lines, fast 1-pass scientific PDF parsing methodology + non-blocking self-audit).
- `scripts/docparse_audit.py` — Pure Python 3.9+ stdlib CLI (`inspect`, `clean`, `audit`), zero third-party pip dependencies required to run.
- `references/scorecard.md` — 100-point rubric mapping, element schemas, OCR/garble triage decision tree, and table/formula fidelity checklists.
- `example/README.md` — Minimal synthetic end-to-end worked example (not a formal case answer).

## Runtime Dependencies & Graceful Tooling

- **Required**: Python 3.9+ standard library only (for `scripts/docparse_audit.py`).
- **Preinstalled Harbor Runtime Tools (probed automatically by `inspect`)**:
  - Text extraction: `pdftotext`, `pdfinfo`, `pdffonts`, `mutool`
  - Page rendering: `pdftoppm`, `pdfimages`, `gs`
  - OCR for scanned/garbled pages: `tesseract`, `ocrmypdf`

## CLI Usage (Harbor Sandbox Paths)

```bash
# 1. Inventory /input files, probe PDF text layers, encryption, garbled fonts, and tools
python3 /skills/weekly-skill/scripts/docparse_audit.py inspect --root /input --out /app/work/doc_inventory.json

# 2. Strip repeating running headers/footers/page numbers/watermarks and de-hyphenate
python3 /skills/weekly-skill/scripts/docparse_audit.py clean --input /app/work/raw_pages.txt --out /app/work/cleaned_pages.json

# 3. Run non-blocking-by-default fidelity audit (exit 0; pass --strict for exit 1 on hard errors)
python3 /skills/weekly-skill/scripts/docparse_audit.py audit --result /app/output/result.json --source-dir /input
```

Optional flags on `audit`:
- `--markdown /app/output/parsed.md` — Also check companion Markdown file for ragged tables, broken LaTeX, and header/footer pollution.
- `--source-text /app/work/raw_pages.txt` — Cross-check numerical token recall against the raw extracted text.
- `--out /app/work/audit_report.json` — Save the structured JSON audit report.
- `--strict` — Exit `1` if any hard fidelity error is detected (default is `0` to avoid blocking native Harbor contracts).

## Contract Compatibility & Limitations

- **Native `output_contract` Preservation**: Preserves all case-specific keys, `case_id`, `/input/...` or relative POSIX paths, plain-string or object `sources[]`/`uncertainties[]`, and optional `sha256` digests.
- **Limitations**: `docparse_audit.py` is a pure-stdlib inspector, cleaner, and structural fidelity auditor; actual PDF rendering and OCR rely on preinstalled runtime tools (`pdftotext`, `pdftoppm`, `tesseract`). Password-protected encrypted PDFs cannot be decrypted without credentials and are always reported as `unreadable_encrypted`.
