---
name: nanopublication-reading
description: Decompose scientific papers into atomic, verifiable Nanopublication assertions with minimal sufficient evidence spans, exact source locators, full provenance chains, and machine-readable export.
---

# Nanopublication Scientific Reading & Assertion Extraction

Read `/input/case.json`, `/input/task.md`, and all actual source files first; never infer facts from filenames or domain tags. Honor the case's native `output_contract` verbatim (preserve `case_id`, required top-level keys, and requested serialization such as JSON, JSON-LD, or TriG) while writing working files under `/app/work` and final deliverables under `/app/output/result.json`.

Deliver one valid, untruncated `/app/output/result.json` per case carrying `case_id`, `status`, `sources`, `uncertainties`, and **every `output_contract` field under its exact contract name and type** — never omit, rename, or truncate a required field; write an honest partial result early, then improve it incrementally.

## 1. Input Triage & Document Localization
- Inspect every source format directly: native text PDFs (`pdftotext`/`pypdf`), scanned/image PDFs (`pdf-render-tool` + `ocr-tool`), XML/JATS/HTML, Markdown, CSV/tables, and figures.
- Build a stable locator index before extraction: `page`, `section`, `paragraph`, `table_id/row/col`, `figure_id/panel`, or `formula_id`.
- Extract document-level bibliographic metadata (`title`, `authors`, `year`, `version`, `venue`, `doi`/`pmid`/`arxiv`) directly from the paper header/frontmatter; mark absent fields `"unreported"`.

## 2. Atomic Assertion Decomposition (拆得细)
- Split conclusion paragraphs into single, independently falsifiable scientific assertions; never dump an entire abstract or multi-claim paragraph into one `assertion` field.
- Decompose compound sentences: separate parallel coordinations (`A and B`) and causal chains (`X induces Y, thereby reducing Z`) into distinct linked assertions.
- Express each assertion as a directed triple `(subject, predicate, object)` using controlled predicates (`increases`, `decreases`, `causes`, `inhibits`, `correlates_with`, `associated_with`, `measured_as`, `outperforms`, `no_significant_effect_on`, `contradicts`, `supports`, `part_of`, `expressed_in`, `catalyzed_by`) plus `conditions`, `scope`, `polarity` (`positive`/`negative`/`null`), `hedging` (`established`/`hedged`/`hypothesis`), and exact quantitative values + units.
- Verify entity typing (`subject_type`, `object_type`) and relation direction (`A inhibits B` ≠ `B inhibits A`); never swap active/passive subjects or conflate entities across cohorts.
- Preserve every negation, statistical qualifier (`p`, `CI`, `n`), experimental condition (temperature, pH, species, cohort, dose, `in vitro` vs `in vivo`), and hedging verb; never upgrade correlation or speculation into unqualified causation.

## 3. Minimal Sufficient Evidence Binding (对得上)
- Bind each assertion to the **minimal sufficient verbatim quote** (`evidence_span`) that directly justifies it, paired with exact source locators (`page`, `section`, `paragraph`, `table`/`figure`).
- Fidelity rule: every number, unit, entity name, and quoted fragment in an assertion must appear **verbatim** in its bound `evidence_span` and be re-findable at the cited locator; if it cannot be re-found there, mark the assertion `unsupported` instead of paraphrasing or inventing a quote.
- Distinguish `evidence_type`: `direct_evidence` (explicit measurement, table value, figure readout, or text result) vs `indirect_inference` (multi-sentence synthesis or cross-table/figure derivation; cite every constituent locator).
- Distinguish `claim_origin`: `primary_empirical` (this paper's own results) vs `cited_prior_work` (attributed to references, e.g., `"Smith et al. showed"` or `"[12]"`). Never present cited background work as the paper's own empirical finding.
- For cross-figure/cross-table evidence, bind both the prose anchor and the exact table cell or figure panel; record `confidence_basis` explaining why the span suffices.

## 4. Four-Graph Provenance & Machine-Readable Export (追得回 · 读得懂)
- Maintain complete Nanopublication linkage across all four graphs (or map cleanly into the native contract):
  1. `head`: unique `nanopub_id` linking `hasAssertion`, `hasProvenance`, and `hasPublicationInfo` with zero orphan references.
  2. `assertion`: atomic claim text, `(subject, predicate, object)`, quantitative values/units, `conditions`, `polarity`, `hedging`.
  3. `provenance`: verbatim `evidence_span`, exact `locator`, `evidence_type`, `claim_origin`, `confidence_basis`, and `generated_by`.
  4. `pubinfo`: paper `title`, `authors`, `year`, `version`, `source_path`/`venue`, and `identifiers` (DOI, PMID, arXiv, ontology CURIEs).
- Never fabricate DOIs, PMIDs, ORCIDs, ontology URIs, or missing numbers; record absent metadata as `"unreported"` and list gaps in `uncertainties`.
- Deduplicate semantically identical assertions by merging their `evidence_spans` and `locators` while preserving full provenance trails.
- When the task requests RDF/JSON-LD/TriG serialization, emit syntactically valid JSON-LD (`@context`, `@graph`) or TriG named graphs alongside `result.json` so downstream parsers require zero manual cleaning.

## 5. Exception, Conflict & Boundary Handling
- **Scanned/Unreadable PDF**: run OCR fallback first; if text remains illegible, report `status: "partial"` or `"unverifiable"` with exact page/figure takeover points.
- **Unsupported / Conflicting Claims**: if a claim has no supporting span, mark `status: "unsupported"` (never invent a quote); if text conflicts with a table/figure or another source, flag `conflict: true` and quote both spans with locators.
- **Missing Materials / Wrong Labels**: distinguish missing files, unverifiable claims, and runtime failures explicitly; never fabricate data from mismatched domain tags.

## 6. Self-Audit & Verification CLI
- Run the stdlib auditor before finalizing (non-blocking `exit 0` by default with structured `errors`/`warnings`; add `--strict` for CI gating):
  ```bash
  python3 /skills/weekly-skill/scripts/nanopub_audit.py audit /app/output/result.json --source /input/paper.txt --out /app/work/audit_report.json
  python3 /skills/weekly-skill/scripts/nanopub_audit.py dedupe /app/work/raw_nanopubs.json --out /app/output/result.json
  ```
- Resolve every hard error (orphan graph refs, ungrounded quotes/numbers, fabricated IDs, prior-work conflation, dropped negation/hedging/conditions, bundled paragraphs) before final delivery.
- Reference `references/schema_and_vocab.md` for field definitions, controlled predicates, and dedupe rules, and `references/examples_20_assertions.json` for 20 reusable illustrative assertion examples.

Output strictly:
### DIAGNOSIS
- ...
### UPGRADED_SKILL_MD
```markdown
<full 99%-verbatim strict-superset SKILL.md, <= 53 lines>
```
