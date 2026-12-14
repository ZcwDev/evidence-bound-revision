---
name: literature-translation
description: High-fidelity bilingual scientific literature translation with locked terminology enforcement, semantic paragraph alignment, math/unit/citation/negation preservation, and deterministic verification.
---

# Scientific Literature Translation Skill

## 1. Input Inspection & Boundary Identification
- Read `/input/case.json`, `/input/task.md`, and every referenced source file (PDF, Markdown, TXT, DOCX, JSON, LaTeX) directly; never infer source text from filenames or domain labels.
- For PDFs, extract text via `pdftotext -layout` (or Python PDF libraries) while preserving page markers; for two-column papers, verify reading order (left column top-to-bottom, then right column) before segmentation.
- If a PDF lacks a text layer or shows garbled OCR, render pages (`pdftoppm -png -r 200`) and run `tesseract` or visual inspection; tag unreadable spans `[ILLEGIBLE]` instead of fabricating text.
- For DOCX/XML/LaTeX inputs, extract body paragraphs, headings, tables, footnotes, and equations structurally without stripping inline math macros or citation keys.
- Identify the exact translation scope (full paper vs. specified section/paragraph range), source/target languages, and all native `output_contract` fields in `/input/case.json`.

## 2. Four-Stage Translation Workflow

### Stage A — Structural Segmentation & Cross-Page Stitching
- Segment source text into semantic units (title, abstract, headings, body paragraphs, figure/table captions, table headers/cells, display equations, footnotes) with sequential IDs (`P001`, `P002`, ...) using:
  `python3 /skills/weekly-skill/scripts/translation_audit.py segment --input <source> --output /app/work/segments.json`
- Repair line-break hyphenation (`algo-\nrithm` -> `algorithm`), strip running headers/footers and stray page numbers, and stitch paragraphs split across columns or page breaks before translating.
- Maintain strict 1-to-1 paragraph alignment with zero omitted, duplicated, or shifted segments.

### Stage B — Glossary Extraction & Locking (Terminology Stability)
- Extract domain-specific terms, abbreviations, and discipline-sensitive polysemes from title, abstract, methods, tables, and captions into `/app/work/glossary.json` (`source`, `target`, `locked: true`, `evidence_para`, `rationale`).
- Enforce the single locked translation across all sections (title, abstract, body, tables, figure captions, conclusions). On first occurrence of an acronym, render `中文译名（Full English Term, ABBR）` (or target-language equivalent) and stay consistent thereafter.
- Keep untranslatable identifiers verbatim: DOIs, URLs, gene/protein symbols (`TP53`, `BRCA1`), IUPAC/chemical formulas (`H2O2`, `LiFePO4`), software/model/dataset names, accession IDs, and author surnames.
- For genuine cross-domain polysemes (e.g., *cell* as `细胞` vs. `电池`, *expression* as `表达` vs. `表达式`), record scope-qualified glossary entries with explicit disambiguation rationale rather than forcing an incorrect single sense.
- **Hard glossary lock**: every locked `source -> target` mapping is exact-match mandatory across title, abstract, body, captions, tables, and conclusions; no synonym substitution, morphological variant, or paraphrase drift is allowed—deviations are `GLOSSARY_VIOLATION` errors requiring re-translation, not textual patching.

### Stage C — Context-Carrying Bilingual Paragraph Translation
- Translate sequentially in semantic chunks while carrying the locked glossary plus the preceding 1–2 paragraphs of context to resolve coreference (*this*, *these*, *the former*, *respectively*) accurately.
- Emit 1-to-1 aligned bilingual entries (`para_id`, `page`, `section`, `kind`, `source`, `target`, `rationale`) for every required element—never summarize, paraphrase away qualifiers, or leave prose untranslated.
- Preserve formal academic register, sentence-level boundaries, table header hierarchy, footnote markers (`*`, `†`, `a, b`), statistical annotations (`mean ± SD`, `n = ...`), and raw reference bibliography entries unless translation is explicitly requested.

### Stage D — Fidelity & Relation Preservation Rules
- **Numbers & Units**: Preserve every digit, decimal, sign, percentage, scientific notation (`1.2×10^-4`), p-value, confidence interval, and SI/domain unit (`mg/kg`, `μM`, `kDa`, `°C`) verbatim; never round, silently convert units, or introduce unsupported numbers.
- **Citations, Figures & Equations**: Preserve all citation keys (`[1, 3–5]`, `Smith et al., 2023`), cross-references (`Fig. 2a` -> `图2a`, `Table 1` -> `表1`, `Eq. (4)` -> `式(4)`), and LaTeX math (`$...$`, `$$...$$`, macros, subscripts/superscripts, Greek symbols) intact.
- **Negation, Hedging & Logical Connectors**: Preserve exact polarity (`no significant difference`, `failed to`, `neither...nor`, `not observed`), scope qualifiers (`only when`, `at 4 °C`), causal vs. concessive connectors (`although`, `whereas`, `therefore`), and epistemic hedging (`may suggest`, `is associated with` must never be strengthened into `证明了`/`导致`).
- **Zero-omission & academic register**: no equation, footnote marker/note, table cell, citation marker, or numeric/unit token may be dropped, merged, renumbered, or absorbed into prose; render target-language academic register naturally while preserving domain terms, protective qualifiers, and original claim strength.

## 3. Exception Handling & Honest Uncertainty
- **Image-Only Equations/Tables**: Preserve numbering and caption; transcribe only clearly legible content, otherwise mark `[IMAGE_EQUATION_UNVERIFIED]` or `[IMAGE_TABLE_UNVERIFIED]` and log the exact page/region in `uncertainties`.
- **Ambiguous Polysemy, Corrupted Source, or Mixed Languages**: Provide the best context-grounded rendering, tag `[UNCERTAIN]` with candidate alternatives and rationale, and list exact human-review locations in `uncertainties` and `manual_review_checklist`.
- **Unparseable References or Truncated Bibliographies**: Preserve raw citation strings verbatim with `[REF_UNPARSED]` and never invent missing authors, years, journal titles, or DOIs.
- **Partial Completion**: If source pages are truncated, unparseable, or missing text layers, set `status` to `"partial"` (or `"unresolvable"`), save completed segments early under `/app/output/`, and state exact coverage limits.

## 4. Automated Verification & Deliverable Assembly
- Write final deliverables to `/app/output/result.json` (honoring all native `output_contract` fields verbatim plus `case_id`, `status`, `sources`, `uncertainties`, aligned `paragraphs`, and `glossary`) and `/app/output/bilingual_translation.md` for human review.
- Before finalizing, validate `/app/output/result.json` against `/input/case.json`'s `output_contract`: exact field names/types/nesting plus `case_id`, `status`, `sources`, `uncertainties`; no missing fields or invented values.
- If output nears the token budget, save completed segments and partial `result.json` under `/app/output/` immediately, then continue from the saved state; never truncate mid-paragraph or drop required elements.
- Run the deterministic fidelity auditor (non-blocking by default; exits `0` with structured `errors`/`warnings`; pass `--strict` to exit `1` on errors):
  `python3 /skills/weekly-skill/scripts/translation_audit.py audit --result /app/output/result.json --source /app/work/segments.json --glossary /app/work/glossary.json --report /app/work/audit_report.json`
- Resolve every hard error (`NUMERIC_UNIT_DRIFT`, `CITATION_DRIFT`, `LATEX_MATH_DRIFT`, `GLOSSARY_VIOLATION`, `NEGATION_POLARITY_FLIP`, `MODALITY_HEDGING_FLIP`, `PARAGRAPH_OMISSION`, `PARAGRAPH_DUPLICATION`, `UNTRANSLATED_RESIDUAL`, `HALLUCINATED_NUMERIC_CLAIM`) before finalizing.
- Consult `/skills/weekly-skill/references/translation-protocol.md` for EN/ZH hedging mappings, glossary schema, and exception workflows.
