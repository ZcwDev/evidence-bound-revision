---
name: nanopublication-reading
description: Ultra-lean single-pass Nanopublication extraction producing atomic, evidence-grounded 4-graph (head/assertion/provenance/pubinfo) JSON-LD/TriG assertions with strict CURIE prefix closure, negative/null/hedged claim fidelity, and honest provenance.
---

# Nanopublication Scientific Reading & Assertion Extraction

Read `/input/case.json`, `/input/task.md`, and all actual source files first (native PDF via `pdftotext`/`pypdf`, scanned PDF via `pdf-render-tool` + `ocr-tool`, XML/HTML/MD/CSV/tables); never infer facts from filenames or domain tags. Honor the native `output_contract` verbatim (`case_id`, required keys, requested JSON/JSON-LD/TriG serialization), writing intermediates to `/app/work` and final deliverables to `/app/output/result.json`.

## 1. Atomic Decomposition & Negative/Null/Hedged Fidelity (拆得细)
- Split conclusion paragraphs, parallel coordinations (`A and B`), and causal chains (`X induces Y, thereby reducing Z`) into single, independently falsifiable `(subject, predicate, object)` triples using controlled predicates (`increases`, `decreases`, `causes`, `inhibits`, `activates`, `correlates_with`, `associated_with`, `measured_as`, `outperforms`, `no_significant_effect_on`, `required_for`, `is_not_required_for`, `contradicts`, `supports`, `part_of`, `expressed_in`, `catalyzed_by`).
- Normalize canonical subjects across triples: place administration route, dose, species/model, comparator, and assay modifiers in `conditions`/`experimental_conditions`, not mixed inconsistently into subjects.
- Preserve **negative, null, and hedged fidelity**: set 3-way `polarity` (`positive`/`negative`/`null`) and `hedging` (`established`/`hedged`/`hypothesis`), and retain exact statistical qualifiers (`p`-value, `CI`, sample size `n`, units, species/model condition). Never flatten non-significant (`p > 0.05`) or hedged/correlational claims into affirmative causal triples, and NEVER pair inherently negative/null predicates (`no_significant_effect_on`, `does_not_affect`, `is_not_required_for`, `independent_of`) with `negated: true` (`DOUBLE_NEGATION_PREDICATE`).

## 2. Minimal Sufficient Evidence & Epistemic Separation (对得上)
- Anchor every assertion to its **minimal sufficient verbatim quote** (`evidence_span`) and exact `locator` (`page`, `section`, `line`, `paragraph`, `table_id/row/col`, `figure_id/panel`, `formula_id`), plus `confidence_basis`.
- Separate `claim_origin` (`primary_empirical` vs `cited_prior_work`) and `evidence_type` (`direct_evidence`, `indirect_inference`, `secondary_citation`). Claims with `claim_origin: "cited_prior_work"` MUST use `evidence_type: "secondary_citation"` (or `"cited_prior_work"`/`"quoted_background"`), NEVER `"direct_evidence"` (`CITED_WORK_DIRECT_EVIDENCE_CONTRADICTION`).
- Quarantine untested speculation out of primary empirical assertions; flag text-vs-table or cross-claim conflicts with `conflict: true`, structured `conflict_with`, and both verbatim spans + locators.

## 3. Strict 4-Graph TriG/JSON-LD Grounding & Honest Boundaries (追得回 · 读得懂)
- Maintain complete 4-graph linkage with zero orphan refs and clean, non-duplicated `np:`/`prov:`/`pav:`/`dcterms:` keys:
  1. `head`: unique `nanopub_id` linking `hasAssertion`, `hasProvenance`, `hasPublicationInfo`.
  2. `assertion`: atomic `statement`, `(subject, predicate, object)`, `quantitative_values`, `conditions`, `polarity`, `hedging`.
  3. `provenance`: `#provenance -> #assertion` back-link (`about_graph`), direct source URI (`prov:wasDerivedFrom` / `prov:wasQuotedFrom`), verbatim `evidence_span`, `locator`, `evidence_type`, `claim_origin`, `confidence_basis`.
  4. `pubinfo`: bibliographic `title`, `authors`, `year`, `version`, `venue`/`source_path`, `identifiers`.
- **Prefix closure & zero fabricated IDs**: declare every CURIE prefix used in JSON-LD (`@context`) or TriG (`@prefix`/`PREFIX`); verify balanced TriG `{ ... }` syntax; NEVER fabricate DOIs, PMIDs, ORCIDs, or ontology IDs — use honest `urn:local:...` or `"unverified"`/`"unreported"` when absent from `/input/`.
- **Honest partial status & reporting gaps**: when source metadata/identifiers are missing or OCR is illegible, report `status: "partial"` (or `"unsupported"`/`"unverifiable"`) with exact takeover points, and log structured `uncertainties[]` (including ambiguous `±` SD vs SEM, unlabeled group-order values like `1.12 vs 1.08`, omitted comparators, and unspecified sampling timepoints).

## 4. Ultra-Lean Single-Pass Non-Blocking Audit
- Execute in one clean pass and run **at most 1** non-blocking audit call before finalizing (`exit 0` default with structured `errors`/`warnings`; `--strict` exits `1`):
  ```bash
  python3 /skills/weekly-skill/scripts/nanopub_audit.py audit /app/output/result.json --source /input/paper.txt --out /app/work/audit_report.json
  ```
- Pass `--trig /app/output/nanopubs.trig` when emitting TriG, or run `dedupe` if merging duplicate assertions. Resolve hard errors (`undeclared_curie_prefix`, `malformed_trig_syntax`, `missing_graph_linkage`, `orphan_graph_ref`, `ungrounded_evidence_quote`, `fabricated_identifier`, `flattened_null_or_negative_claim`, `flattened_hedged_claim`, `DOUBLE_NEGATION_PREDICATE`, `CITED_WORK_DIRECT_EVIDENCE_CONTRADICTION`) before delivery.
- See `references/schema_and_vocab.md` (field dictionary, RDF/TriG rules, controlled predicates) and `references/examples_20_assertions.json` (20 illustrative examples).
