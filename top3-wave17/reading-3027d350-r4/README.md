# Scientific Literature Document Parsing (`scientific-document-parsing`)

A lightweight, pure-stdlib Skill and auditing workflow for high-fidelity scientific PDF and research-document parsing (`文献文档解析`) in the Bohrium Harbor runtime.

## Scope & Core Pillars

Designed around the four scientific document-parsing fidelity pillars:

1. **提得全 (Completeness & De-Noising)**: Extract body text, figure/table captions, footnotes, and bibliography/references verbatim while stripping repeating running headers, footers, page numbers, and watermarks.
2. **排得对 (Two-Column Reading Order)**: Deterministically segment spanning regions (titles, abstracts, wide tables/figures `>58%` width) from two-column body bands via `extract` (`pdftotext -bbox-layout` XML), emitting Left-before-Right column order with zero cross-column interleaving (`串栏`), clean de-hyphenation, and ligature normalization.
3. **拆得清 (Structural Fidelity)**: Reconstruct multi-level section hierarchies (`H1`–`H4`), complex tables (merged `colspan`/`rowspan` headers, blank cells preserved as `null`/`""` never shifted or zero-filled, cross-page continuation tables, bound `table_notes`), superscript/subscript/Greek/LaTeX equations (`cm^-2`, `p < 0.001`) without mojibake, figure/caption cross-references, and structured bibliography entries.
4. **核得回 (Provenance & Honest Degradation)**: Anchor every extracted element to physical `page` (and `printed_page` when offset/misordered), `bbox`, and `block_id`. Detect encrypted, corrupted, scanned/image-only, or ToUnicode-garbled pages and report `partial`/`unreadable` honestly with zero fabricated text.

## Directory Layout

- `SKILL.md` — Primary Agent skill instructions (domain-first methodology + single-pass sandbox CLI commands).
- `scripts/docparse_audit.py` — Pure Python 3.9+ stdlib CLI (`inspect`, `extract`, `clean`, `audit`), zero third-party pip dependencies required to run.
- `references/scorecard.md` — 100-point rubric mapping, element schemas, OCR/garble triage decision tree, and table/formula fidelity checklists.
- `example/README.md` — Minimal synthetic end-to-end worked example using portable relative paths (not a formal case answer).
- `GITHUB_URL.txt` — Public GitHub link to the Skill source.

## Runtime Dependencies & Graceful Tooling

- **Required**: Python 3.9+ standard library only (for `scripts/docparse_audit.py`).
- **Preinstalled Harbor Runtime Tools (probed automatically by `inspect`)**:
  - Text & layout extraction: `pdftotext` (`-bbox-layout`, `-layout`), `pdfinfo`, `pdffonts`, `mutool`
  - Page rendering: `pdftoppm`, `pdfimages`, `gs`
  - OCR for scanned/garbled pages: `tesseract`, `ocrmypdf`

## CLI Usage (Harbor Sandbox Paths)

```bash
# 1. Inventory /input files, probe PDF text layers, encryption, garbled fonts, and tools
python3 /skills/weekly-skill/scripts/docparse_audit.py inspect --root /input --out /app/work/doc_inventory.json

# 2. Single-pass two-column reading-order extraction with bbox/block_id provenance & de-noising
python3 /skills/weekly-skill/scripts/docparse_audit.py extract --pdf /input/paper.pdf --out /app/work/extracted_doc.json --markdown /app/work/extracted_draft.md

# 3. Fallback cleaner for raw text extracts when pdftotext -bbox-layout is unavailable
python3 /skills/weekly-skill/scripts/docparse_audit.py clean --input /app/work/raw_pages.txt --out /app/work/cleaned_pages.json

# 4. Run non-blocking-by-default fidelity audit (exit 0; pass --strict for exit 1 on hard errors)
python3 /skills/weekly-skill/scripts/docparse_audit.py audit --result /app/output/result.json --source-dir /input
```

Optional flags on `audit`:
- `--markdown /app/output/parsed.md` — Also check companion Markdown file for ragged tables, broken LaTeX, mojibake, and header/footer pollution.
- `--source-text /app/work/raw_pages.txt` — Cross-check numerical token recall against the raw extracted text.
- `--out /app/work/audit_report.json` — Save the structured JSON audit report.
- `--strict` — Exit `1` if any hard fidelity error is detected (default is `0` to avoid blocking native Harbor contracts).

## Contract Compatibility & Limitations

- **Native `output_contract.result_fields` Hygiene**: Preserves all case-specific keys and `case_id` in a single canonical location (no redundant top-level vs. `result.*` array duplication), enforces portable relative paths, accepts plain-string or object `sources[]`/`uncertainties[]`, and verifies `sha256` only when explicitly declared.
- **Limitations**: `docparse_audit.py` is a pure-stdlib inspector, bbox reading-order extractor, cleaner, and structural fidelity auditor; actual PDF rendering and OCR rely on preinstalled runtime tools (`pdftotext`, `pdftoppm`, `tesseract`). Password-protected encrypted PDFs cannot be decrypted without credentials and are always reported as `unreadable_encrypted`.
