---
name: nanopublication-reading
description: Decompose scientific papers into atomic, verifiable Nanopublication assertions with minimal sufficient evidence spans, exact source locators, full provenance chains, and machine-readable export.
---

# Nanopublication Scientific Reading & Assertion Extraction

Read `/input/case.json`, `/input/task.md`, and all actual source files first; never infer facts from filenames or domain tags. Honor the native `output_contract` verbatim (`case_id`, required keys, JSON/JSON-LD/TriG) in a **compact single-copy** `/app/output/result.json` (never duplicate `nanopublications`/`assertions` under both top-level and `result.*`; use portable relative paths, never host absolute paths); write intermediates under `/app/work`.

## 1. Input Triage & Document Localization
- Inspect every source format directly: native text PDFs (`pdftotext`/`pypdf`), scanned/image PDFs (`pdf-render-tool` + `ocr-tool`), XML/JATS/HTML, Markdown, CSV/tables, and figures.
- Build a stable locator index before extraction: `page`, `section`, `paragraph`, `table_id/row/col`, `figure_id/panel`, or `formula_id`.
- Extract document-level bibliographic metadata (`title`, `authors`, `year`, `version`, `venue`, `doi`/`pmid`/`arxiv`) directly from the paper header/frontmatter; mark absent fields `"unreported"`.

## 2. Atomic Assertion Decomposition (拆得细)
- Split conclusion paragraphs into single, independently falsifiable assertions; never dump an abstract or multi-claim paragraph into one field. Separate parallel coordinations (`A and B`) and causal chains (`X induces Y, reducing Z`) into linked assertions.
- Express each assertion as `(subject, predicate, object)` using controlled predicates (`increases`, `decreases`, `causes`, `inhibits`, `correlates_with`, `associated_with`, `measured_as`, `outperforms`, `no_significant_effect_on`, `required_for`, `is_not_required_for`, `contradicts`, `supports`, `part_of`, `expressed_in`, `catalyzed_by`) plus `conditions`, `scope`, `polarity` (`positive`/`negative`/`null`), `hedging` (`established`/`hedged`/`hypothesis`), and exact numbers + units.
- Normalize canonical subjects across triples: keep route/dose modifiers (`oral`, `i.v.`) in `conditions`/`experimental_conditions`, not mixed inconsistently into subjects. Never pair inherently negative/null predicates (`no_significant_effect_on`, `does_not_affect`, `is_not_required_for`, `independent_of`) with `negated: true`.
- Verify entity typing (`subject_type`, `object_type`) and direction (`A inhibits B` ≠ `B inhibits A`); preserve every negation, null result (`p >= 0.05` -> `polarity: "null"`, never flattened into affirmative triples), statistical qualifier (`p`, `CI`, `n`), condition, and hedging (`hedging: "hedged"`/`"hypothesis"`, never flattened to `"established"` or upgraded to causation).

## 3. Minimal Sufficient Evidence Binding (对得上)
- Bind each assertion to the **minimal sufficient verbatim quote** (`evidence_span`) that directly justifies it, paired with exact source locators (`page`, `section`, `paragraph`, `table`/`figure`).
- Distinguish `evidence_type`: `direct_evidence` (primary measurement/table/figure/text result), `indirect_inference` (multi-sentence or cross-table/figure synthesis; cite every locator), vs `secondary_citation` (or `cited_prior_work` / `quoted_background`).
- Distinguish `claim_origin`: `primary_empirical` (this paper's own results) vs `cited_prior_work` (attributed to references, e.g., `"Smith et al. showed"` or `"[12]"`). Claims with `claim_origin: "cited_prior_work"` MUST use `evidence_type: "secondary_citation"` (or `"cited_prior_work"`/`"quoted_background"`), NEVER `"direct_evidence"`.
- For cross-figure/cross-table evidence, bind both the prose anchor and the exact table cell or figure panel; record `confidence_basis` explaining why the span suffices.

## 4. Four-Graph Provenance & Machine-Readable Export (追得回 · 读得懂)
- Maintain complete 4-graph linkage (`Head`, `Assertion`, `Provenance`, `PublicationInfo`, or native contract mapping) with standard `np:`/`prov:`/`pav:`/`dcterms:` semantics:
  1. `head`: unique `nanopub_id` linking `hasAssertion`, `hasProvenance`, `hasPublicationInfo` (zero orphan refs).
  2. `assertion`: atomic claim, `(subject, predicate, object)`, quantitative values/units, `conditions`, `polarity`, `hedging`.
  3. `provenance`: `#provenance -> #assertion` back-link (`about_graph` / `prov:wasDerivedFrom` / `prov:wasQuotedFrom`), verbatim `evidence_span`, exact `locator` (`page`/`section`/`paragraph`/`table`/`figure`), `evidence_type`, `claim_origin`, `confidence_basis`, `generated_by`.
  4. `pubinfo`: `title`, `authors`, `year`, `version`, `source_path`/`venue`, `dcterms:`/`pav:` metadata, `identifiers` (DOI, PMID, arXiv, ontology CURIEs).
- **Zero fabrication & strict prefix closure**: never fabricate DOIs, PMIDs, ORCIDs, ontology URIs, or Trusty URIs (`RA...`); mark absent metadata `"unreported"` (use `urn:local:...` only when RDF/TriG requires a URI). When emitting JSON-LD (`@context`, `@graph`) or TriG, declare every used prefix (`@context` / `@prefix` ending `.`) and verify balanced `{ ... }` blocks.
- Log statistical reporting gaps in `uncertainties[]`: ambiguous `±` (SD vs SEM), unlabeled group-order values (`1.12 vs 1.08`), unspecified sampling timepoints. Deduplicate semantically identical assertions by merging `evidence_spans` and `locators` while preserving full provenance.

## 5. Exception, Conflict & Boundary Handling
- **Scanned/Unreadable PDF**: run OCR fallback first; if text remains illegible, report `status: "partial"` or `"unverifiable"` with exact page/figure takeover points.
- **Unsupported / Conflicting Claims**: if a claim has no supporting span, mark `status: "unsupported"` (never invent a quote); if text conflicts with a table/figure or another source, flag `conflict: true` and quote both spans with locators.
- **Missing Metadata / Materials / Wrong Labels**: when source metadata/DOIs are absent from `/input/`, set `status: "partial"` (or document gaps explicitly in `uncertainties[]`) rather than inventing identifiers; distinguish missing files, unverifiable claims, and runtime failures explicitly, and never fabricate data from mismatched domain tags.

## 6. Self-Audit & Verification CLI
- Run the stdlib auditor in a clean pass before finalizing (non-blocking `exit 0` by default with structured `errors`/`warnings`; add `--strict` for CI gating, and `--trig /app/output/nanopubs.trig` when emitting TriG):
  ```bash
  python3 /skills/weekly-skill/scripts/nanopub_audit.py audit /app/output/result.json --source /input/paper.txt --out /app/work/audit_report.json
  python3 /skills/weekly-skill/scripts/nanopub_audit.py dedupe /app/work/raw_nanopubs.json --out /app/output/result.json
  ```
- Resolve every hard error (orphan/missing 4-graph refs, undeclared CURIE prefixes, malformed TriG syntax, ungrounded quotes/numbers, fabricated IDs/Trusty URIs, prior-work conflation, `CITED_WORK_DIRECT_EVIDENCE_CONTRADICTION`, `DOUBLE_NEGATION_PREDICATE`, `flattened_null_or_negative_claim`, `flattened_hedged_claim`, dropped negation/hedging/conditions, bundled paragraphs) before final delivery.
- Reference `references/schema_and_vocab.md` for field definitions, controlled predicates, RDF namespaces, and dedupe rules, and `references/examples_20_assertions.json` for 20 reusable illustrative assertion examples.
