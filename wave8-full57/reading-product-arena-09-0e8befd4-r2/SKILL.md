---
name: nanopublication-reading
description: Decompose scientific papers into atomic, verifiable Nanopublication assertions with minimal sufficient evidence spans, exact source locators, full provenance chains, and machine-readable export.
---

# Nanopublication Scientific Reading & Assertion Extraction

Read `/input/case.json`, `/input/task.md`, and all actual source files first; never infer facts from filenames or domain tags. Honor the case's native `output_contract` verbatim (preserve `case_id`, required top-level keys, and requested serialization such as JSON, JSON-LD, or TriG) while writing working files under `/app/work` and final deliverables under `/app/output/result.json`.

## 1. Input Triage & Document Localization
- Inspect every source format directly: native text PDFs (`pdftotext`/`pypdf`), scanned/image PDFs (`pdf-render-tool` + `ocr-tool`), XML/JATS/HTML, Markdown, CSV/tables, and figures.
- Build a stable locator index before extraction: `page`, `section`, `paragraph`, `table_id/row/col`, `figure_id/panel`, or `formula_id`.
- Extract document-level bibliographic metadata (`title`, `authors`, `year`, `version`, `venue`, `doi`/`pmid`/`arxiv`) directly from the paper header/frontmatter; mark absent fields `"unreported"`.

## 2. Atomic Assertion Decomposition (拆得细)
- Split conclusion paragraphs into single, independently falsifiable scientific assertions; never dump an entire abstract or multi-claim paragraph into one `assertion` field.
- Decompose compound sentences: separate parallel coordinations (`A and B`) and causal chains (`X induces Y, thereby reducing Z`) into distinct linked assertions.
- Express each assertion as a directed triple `(subject, predicate, object)` using controlled predicates (`increases`, `decreases`, `causes`, `inhibits`, `correlates_with`, `associated_with`, `measured_as`, `outperforms`, `no_significant_effect_on`, `required_for`, `is_not_required_for`, `contradicts`, `supports`, `part_of`, `expressed_in`, `catalyzed_by`) plus `conditions`, `scope`, `polarity` (`positive`/`negative`/`null`), `hedging` (`established`/`hedged`/`hypothesis`), and exact quantitative values + units.
- Normalize canonical subjects consistently across triples: keep administration route/dose modifiers (e.g., `oral`, `i.v.`) in `experimental_conditions`/`conditions`, not mixed into some subjects and omitted in others.
- Avoid double-negation ambiguity: when using inherently negative/null predicates (`no_significant_effect_on`, `does_not_affect`, `is_not_required_for`, `independent_of`), NEVER set `negated: true`.
- Verify entity typing (`subject_type`, `object_type`) and relation direction (`A inhibits B` ≠ `B inhibits A`); preserve every negation, statistical qualifier (`p`, `CI`, `n`), experimental condition, and hedging verb without upgrading correlation to causation.

## 3. Minimal Sufficient Evidence Binding (对得上)
- Bind each assertion to the **minimal sufficient verbatim quote** (`evidence_span`) that directly justifies it, paired with exact source locators (`page`, `section`, `paragraph`, `table`/`figure`).
- Distinguish `evidence_type`: `direct_evidence` (primary measurement/table/figure/text result), `indirect_inference` (multi-sentence or cross-table/figure synthesis; cite every locator), vs `secondary_citation` (or `cited_prior_work` / `quoted_background`).
- Distinguish `claim_origin`: `primary_empirical` (this paper's own results) vs `cited_prior_work` (attributed to references, e.g., `"Smith et al. showed"` or `"[12]"`). Claims with `claim_origin: "cited_prior_work"` MUST use `evidence_type: "secondary_citation"` (or `"cited_prior_work"`/`"quoted_background"`), NEVER `"direct_evidence"`.
- For cross-figure/cross-table evidence, bind both the prose anchor and the exact table cell or figure panel; record `confidence_basis` explaining why the span suffices.

## 4. Four-Graph Provenance & Machine-Readable Export (追得回 · 读得懂)
- Maintain complete Nanopublication linkage across all four graphs (or map cleanly into the native contract) following standard `np:`/`prov:`/`pav:`/`dcterms:` RDF semantics:
  1. `head`: unique `nanopub_id` linking `hasAssertion`, `hasProvenance`, and `hasPublicationInfo` with zero orphan references.
  2. `assertion`: atomic claim text, `(subject, predicate, object)`, quantitative values/units, `conditions`, `polarity`, `hedging`.
  3. `provenance`: explicit `#provenance -> #assertion` back-link (`about_graph` / `prov:wasDerivedFrom`), verbatim `evidence_span`, exact `locator`, `evidence_type`, `claim_origin`, `confidence_basis`, and `generated_by`.
  4. `pubinfo`: paper `title`, `authors`, `year`, `version`, `source_path`/`venue`, `dcterms:`/`pav:` metadata, and `identifiers` (DOI, PMID, arXiv, ontology CURIEs).
- Never fabricate DOIs, PMIDs, ORCIDs, ontology URIs, or missing numbers; record absent metadata as `"unreported"`.
- Flag statistical reporting gaps in `uncertainties[]`: ambiguous `+/-` (`±`) dispersion (SD vs SEM unspecified), ambiguous group-order values (e.g., `1.12 vs 1.08` without explicit group labels), and unspecified sampling timepoints.
- Deduplicate semantically identical assertions by merging their `evidence_spans` and `locators` while preserving full provenance trails; when RDF/JSON-LD/TriG is requested, emit syntactically valid `np:`/`prov:`/`pav:`/`dcterms:` JSON-LD (`@context`, `@graph`) or TriG alongside `result.json`.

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
- Resolve every hard error (orphan graph refs, ungrounded quotes/numbers, fabricated IDs, prior-work conflation, `CITED_WORK_DIRECT_EVIDENCE_CONTRADICTION`, `DOUBLE_NEGATION_PREDICATE`, dropped negation/hedging/conditions, bundled paragraphs) before final delivery.
- Reference `references/schema_and_vocab.md` for field definitions, controlled predicates, RDF namespaces, and dedupe rules, and `references/examples_20_assertions.json` for 20 reusable illustrative assertion examples.
