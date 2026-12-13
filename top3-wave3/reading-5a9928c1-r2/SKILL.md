---
name: literature-translation
description: High-fidelity scientific literature translation with strict numeric/unit/sign/formula/citation/LaTeX preservation, locked cross-section terminology, epistemic polarity fidelity, honest partial-source handling, and single-pass non-blocking verification.
---

# Scientific Literature Translation Skill

## 1. Input Inspection & Scope
- Read `/input/case.json`, `/input/task.md`, and every referenced source file (PDF, Markdown, TXT, DOCX, JSON, LaTeX) directly; never infer content from filenames or domain labels.
- For PDFs, extract text via `pdftotext -layout` preserving page order (left column then right column for two-column papers); if a text layer is missing or garbled, render (`pdftoppm -png -r 200`) and run `tesseract` or visual inspection.
- Identify exact translation scope, source/target languages, and all native `output_contract` fields in `/input/case.json`.

## 2. Single-Pass High-Fidelity Translation Workflow
- **Structural Alignment**: Segment source into 1-to-1 semantic units (`P001`, `P002`, ...) covering title, abstract, headings, body paragraphs, captions, tables, equations, and footnotes. Repair cross-line hyphenation, strip running headers/page numbers, and record exact page/line source locators (`#L...`/`#p...`) without omitting, duplicating, or silently paraphrasing any paragraph.
- **Locked Terminology Glossary**: Extract domain terms, acronyms, and polysemes into `glossary[]` (`source`, `target`, `locked: true`, `scope_sections`, `evidence_para`, `rationale`). Enforce the exact same locked translation across title, abstract, body, captions, tables, and conclusions; on first domain-standard mention, optionally render `中文译名（Source Term, ABBR）` and stay uniform thereafter. Disambiguate true polysemes via `scope_sections`.
- **Numbers, Units, Signs & Formulas**: Preserve 100% of digits, decimals, signs (`+`, `-`), inequalities (`<`, `>`, `<=`, `>=`, `≤`, `≥`, `±`, `~`, `≈`), statistical values (`p`, `n`, `N`, `CI`, `r`), SI/domain units (`mg/kg`, `μM`, `kDa`, `mS cm^-1`, `eV`, `°C`, `K`, `V`, `MPa`), chemical formulas (`H2O2`, `Li6PS5Cl`, `LiFePO4`), gene/protein symbols (`TP53`, `BRCA1`), DOIs/URLs, and LaTeX math (`$...$`, `$$...$$`, macros, subscripts/superscripts, Greek symbols) verbatim. Never round, convert units, or invent numbers.
- **Citations & Cross-References**: Preserve every citation key (`[1]`, `[2, 5–7]`, `(Smith et al., 2023)`) and cross-reference (`Fig. 2a` -> `图2a`, `Table 1` -> `表1`, `Eq. (4)` -> `式(4)`) with exact numbering and sub-panel letters.
- **Hedging, Polarity & Logical Connectors**: Preserve exact negation (`no significant difference`, `failed to`, `neither...nor`, double negatives) and explicit contrast/concession (`In contrast to` -> `与……不同`, `whereas`, `although`). Never strengthen hedged claims (`may`, `suggests`, `was associated with`) into causal certainty (`证明了`, `导致了`).

## 3. Corrupted / Missing Source & Honest Partial Status
- Never fabricate missing text, truncated references, or OCR-garbled spans. Preserve explicit `[UNREADABLE / MISSING IN SOURCE]` markers (keeping any source corruption tags verbatim), tag ambiguous renderings `[UNCERTAIN]` with candidate alternatives, and mark unreadable image-only math/tables `[IMAGE_EQUATION_UNVERIFIED]` / `[IMAGE_TABLE_UNVERIFIED]`.
- Whenever any span is unreadable, missing, or truncated, set top-level `status` to `"partial"` (or `"unresolvable"`), set affected segment `status` to `"partial"`, log exact locations in `uncertainties[]`, and include a dedicated human-review section in `/app/output/bilingual_translation.md`.

## 4. Deliverables & Single Non-Blocking Audit
- Write `/app/output/result.json` (honoring all native `output_contract` fields verbatim plus `case_id`, `status`, `sources`, `uncertainties`, `glossary`, and 1-to-1 aligned `paragraphs`) and `/app/output/bilingual_translation.md` (strict 1-to-1 aligned blocks with source locators and review checklist).
- Run **1** non-blocking fidelity audit at the end (exits `0` by default; pass `--strict` to exit `1` on hard errors):
  `python3 /skills/weekly-skill/scripts/translation_audit.py audit --result /app/output/result.json --report /app/work/audit_report.json`
- Fix any reported hard errors (`NUMERIC_UNIT_DRIFT`, `HALLUCINATED_NUMERIC_CLAIM`, `SYMBOL_FORMULA_DRIFT`, `CITATION_DRIFT`, `LATEX_MATH_DRIFT`, `GLOSSARY_VIOLATION`, `NEGATION_POLARITY_FLIP`, `MODALITY_HEDGING_FLIP`, `PARAGRAPH_OMISSION`, `PARAGRAPH_DUPLICATION`, `UNTRANSLATED_RESIDUAL`, `DISHONEST_STATUS`) before finalizing.
- Consult `/skills/weekly-skill/references/translation-protocol.md` for EN/ZH hedging mappings, glossary schema, and exception workflows.
