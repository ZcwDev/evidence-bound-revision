---
name: literature-translation
description: High-fidelity bilingual scientific literature translation with locked terminology enforcement, semantic paragraph alignment, numeric/unit/symbol/citation/math/polarity invariance, idiomatic scholarly prose, and single-pass non-blocking verification.
---

# Scientific Literature Translation Skill

## 1. Input Inspection & Boundary Identification
- Read `/input/case.json`, `/input/task.md`, and every source file (PDF, Markdown, TXT, DOCX, JSON, LaTeX) directly; never infer text from filenames or labels.
- For PDFs, extract text via `pdftotext -layout` (or Python PDF tools) preserving page markers; for two-column papers, verify left-then-right column order before segmentation.
- If a PDF lacks a text layer or shows garbled OCR, render (`pdftoppm -png -r 200`) and run `tesseract` or visual inspection; tag unreadable spans `[UNREADABLE / MISSING IN SOURCE]` or `[ILLEGIBLE]` instead of fabricating text.
- For DOCX/XML/LaTeX inputs, extract headings, paragraphs, tables, footnotes, and equations structurally without stripping inline math macros or citation keys.
- Identify exact scope (full paper vs. range), source/target languages, and native `output_contract.result_fields` in `/input/case.json`.

## 2. Four-Stage Translation Workflow

### Stage A — Structural Segmentation & Cross-Page Stitching
- Segment source text into semantic units (title, abstract, headings, body paragraphs, captions, table headers/cells, display equations, footnotes) with sequential IDs (`P001`, `P002`, ...) using the bundled CLI (resolve relative paths from this skill's directory):
  `python3 scripts/translation_audit.py segment --input <source> --output /app/work/segments.json`
- Repair line-break hyphenation (`algo-\nrithm` -> `algorithm`), strip running headers/footers and stray page numbers, and stitch paragraphs split across columns or page breaks before translating.
- Maintain strict 1-to-1 paragraph alignment with exact portable source locators (`<filename>#p1-P001`) and zero omitted, duplicated, or shifted segments.

### Stage B — Glossary Extraction & Locking (Terminology Stability)
- Extract domain-specific terms, abbreviations, and discipline-sensitive polysemes from title, abstract, methods, tables, and captions into `/app/work/glossary.json` (`source`, `target`, `locked: true`, `scope_sections`, `evidence_para`, `rationale`).
- Enforce the single locked translation across all sections (title, abstract, body, tables, captions, conclusions) with zero conflicting unscoped definitions. On first occurrence of an acronym, render `中文译名（Full English Term, ABBR）` (or target-language equivalent) and stay uniform thereafter.
- Keep untranslatable identifiers verbatim: DOIs, URLs, gene/protein symbols (`TP53`, `BRCA1`), chemical formulas (`H2O2`, `LiFePO4`, `Li6PS5Cl`), software/model/dataset names, accession IDs, and author surnames.
- For genuine cross-domain polysemes (*cell* as `细胞` vs. `电池`; *expression* as `表达` vs. `表达式`), record `scope_sections`-qualified entries with explicit disambiguation rationale.

### Stage C — Context-Carrying Idiomatic Bilingual Translation
- Translate sequentially in semantic chunks while carrying the locked glossary plus the preceding 1–2 paragraphs of context to resolve coreference (*this*, *these*, *the former*, *respectively*) accurately.
- Produce natural, idiomatic target-language scholarly prose (restructure English long modifiers/passive voice into fluent academic Chinese, or vice versa) with **zero translationese** and **zero meta-commentary** (`"Here is the translation:"`, `"以下是翻译："`, or inline notes inside `target`).
- Emit 1-to-1 aligned bilingual entries (`para_id`, `page`, `section`, `kind`, `source_ref`, `source`, `target`, `rationale`) for every required element—never summarize, drop qualifiers, or leave prose untranslated.
- Preserve formal academic register, sentence boundaries, table header hierarchy, footnote markers (`*`, `†`, `a, b`), statistical annotations (`mean ± SD`, `n = ...`, `95% CI`), and raw bibliography entries unless translation is explicitly requested.

### Stage D — Fidelity & Relation Preservation Rules
- **Numbers, Signs, Inequalities & Units**: Preserve every digit, decimal, negative sign (`-5 °C`), inequality (`<`, `>`, `≤`, `≥`, `±`, `~`, `≈`), percentage, scientific notation (`1.2×10^-4`), p-value, CI, `n = ...`, and SI/domain unit (`mg/kg`, `μM`, `kDa`, `mS cm^-1`, `eV`, `°C`, `K`, `V`, `MPa`) verbatim; never round, silently convert units, or hallucinate numbers.
- **Citations, Figures & Equations**: Preserve all citation keys (`[1, 3–5]`, `(Smith et al., 2023; Jones & Lee, 2021)`), cross-references (`Fig. 2a` -> `图2a`, `Table 1` -> `表1`, `Eq. (4)` -> `式(4)`), and LaTeX math (`$...$`, `$$...$$`, macros, subscripts/superscripts, Greek symbols) intact.
- **Negation, Hedging & Connectors**: Preserve exact polarity (`no significant difference`, `failed to`, `neither...nor`, `not observed`), scope qualifiers (`only when`, `at 4 °C`), contrast/concession (`although`, `whereas`, `in contrast to`), and epistemic hedging (`may`, `suggests`, `is associated with` must never be upgraded into `证明了`/`导致了`).

## 3. Exception Handling & Honest `partial` Status
- **Image-Only Equations/Tables**: Preserve numbering and caption; transcribe only clearly legible content, otherwise mark `[IMAGE_EQUATION_UNVERIFIED]` or `[IMAGE_TABLE_UNVERIFIED]` and log exact page/region in `uncertainties`.
- **OCR-Corrupted / Missing Spans or Ambiguity**: Never fabricate unreadable text; preserve `[UNREADABLE / MISSING IN SOURCE]` / `[ILLEGIBLE]` verbatim, tag ambiguous renderings `[UNCERTAIN]` with candidate alternatives, and list exact human-review locations in `uncertainties` and `manual_review_checklist`.
- **Unparseable References**: Preserve raw citation strings verbatim with `[REF_UNPARSED]`; never invent authors, years, journal titles, or DOIs.
- **Honest `partial` Completion**: Whenever any span is unreadable, truncated, or missing a text layer, set top-level `status` to `"partial"` (or `"unresolvable"`), set affected segment `status` to `"partial"`, save completed segments early under `/app/output/`, and state exact coverage limits.

## 4. Output Contract Hygiene & Single-Pass Audit
- Write `/app/output/result.json` honoring all native `output_contract.result_fields` verbatim plus `case_id`, `status`, `sources` (portable relative paths, no host absolute paths), `uncertainties`, aligned `paragraphs`, and `glossary`—with **zero redundant `result.*` array duplication**. Also write `/app/output/bilingual_translation.md`.
- Run **1** non-blocking fidelity audit (exits `0` by default; pass `--strict` to exit `1` on hard errors):
  `python3 scripts/translation_audit.py audit --result /app/output/result.json --source /app/work/segments.json --glossary /app/work/glossary.json --report /app/work/audit_report.json`
- Resolve every hard error (`NUMERIC_UNIT_DRIFT`, `HALLUCINATED_NUMERIC_CLAIM`, `SYMBOL_FORMULA_DRIFT`, `CITATION_DRIFT`, `LATEX_MATH_DRIFT`, `GLOSSARY_VIOLATION`, `NEGATION_POLARITY_FLIP`, `MODALITY_HEDGING_FLIP`, `PARAGRAPH_OMISSION`, `PARAGRAPH_DUPLICATION`, `UNTRANSLATED_RESIDUAL`, `DISHONEST_STATUS`) before finalizing.
- Consult `references/translation-protocol.md` for EN/ZH hedging mappings, glossary schema, and exception workflows.
