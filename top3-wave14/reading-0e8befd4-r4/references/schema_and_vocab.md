# Nanopublication Field Dictionary, Controlled Vocabulary & Audit Rules

This reference defines the reusable data model, controlled relation vocabulary, granularity criteria, evidence localization conventions, and deduplication rules for scientific Nanopublication extraction.

---

## 1. Four-Graph Nanopublication Structure (and Native Contract Mapping)

Always honor the task's native `output_contract` verbatim. When the task requests standard Nanopublications (JSON, JSON-LD, or TriG), structure each record around four linked named graphs:

| Graph | Purpose | Core Fields |
|---|---|---|
| `head` | Links the four graphs under a single Nanopublication identifier | `id` (or `@id`), `hasAssertion`, `hasProvenance`, `hasPublicationInfo` |
| `assertion` | The atomic, independently falsifiable scientific claim | `id`, `statement`, `subject`, `subject_type`, `predicate`, `object`, `object_type`, `quantitative_values`, `conditions`, `scope`, `polarity`, `hedging` |
| `provenance` | Minimal sufficient evidence span, exact locator, and epistemic grounding | `id`, `about_graph` (explicit `#provenance -> #assertion` back-link), `evidence_span` (or `evidence_spans`), `locator` (or `locators`), `evidence_type`, `claim_origin`, `confidence_basis`, `conflict`, `generated_by` |
| `pubinfo` | Bibliographic provenance and persistent identifiers | `id`, `title`, `authors`, `year`, `version`, `venue`, `source_path`, `identifiers` (`doi`, `pmid`, `arxiv`, `orcid`, ontology CURIEs), `created_at` |

**Linkage & Standard RDF Semantics**:
- Every graph ID declared in `head` (`hasAssertion`, `hasProvenance`, `hasPublicationInfo`) MUST exactly match the `id` / `@id` of its corresponding graph object. Orphan references are hard errors.
- Include explicit `#provenance -> #assertion` back-links via `about_graph` (mapping to `prov:wasDerivedFrom` / `prov:wasGeneratedBy` targeting `#assertion`).
- When emitting JSON-LD or TriG, bind standard Nanopublication namespaces: `np: <http://www.nanopub.org/nschema#>`, `prov: <http://www.w3.org/ns/prov#>`, `pav: <http://purl.org/pav/>`, and `dcterms: <http://purl.org/dc/terms/>` (e.g., `np:hasAssertion`, `np:hasProvenance`, `np:hasPublicationInfo`, `prov:wasDerivedFrom`, `prov:wasQuotedFrom`, `pav:createdBy`, `dcterms:created`).
- **Prefix Closure, Single-Copy Contract & Zero Fabrication**: Every CURIE prefix used in JSON-LD (`@context`) or TriG (`@prefix` ending `.` / `PREFIX`) MUST be declared (`undeclared_curie_prefix` is a hard error); keep a compact single-copy native `output_contract` (never duplicate `nanopublications`/`assertions` under both top-level and `result.*`) with portable relative paths; NEVER fabricate DOIs, PMIDs, ORCIDs, ontology URIs, or Trusty URIs (`RA...`) — mark absent metadata `"unreported"` (and use honest `urn:local:...` only when RDF/TriG syntax requires a URI).

---

## 2. Field Dictionary

| Field | Type | Required | Definition & Boundaries |
|---|---|---|---|
| `nanopub_id` / `id` | string | Yes | Unique stable ID within the extraction batch (e.g., `np:paper01:001`). |
| `statement` / `assertion` | string | Yes | Single, atomic, self-contained, falsifiable scientific claim (`<= 280` chars recommended; never a multi-claim paragraph). |
| `subject` | string or object | Yes | Directed source entity (`{label, type, curie}` or string). Active agent/intervention/independent variable. Use canonical subject normalization across triples: keep administration route/dose modifiers (e.g., `oral`, `i.v.`) in `conditions`/`experimental_conditions`, not mixed into some subjects and omitted in others. |
| `predicate` | string | Yes | Controlled relation predicate from Section 3. Direction is strictly `subject -> object`. Never pair inherently negative/null predicates (`no_significant_effect_on`, `does_not_affect`, `is_not_required_for`, `independent_of`) with `negated: true` (`DOUBLE_NEGATION_PREDICATE`). |
| `object` | string or object | Yes | Directed target entity (`{label, type, curie}` or string). Affected entity/outcome/measured property. |
| `conditions` | list/object/string | Conditional | Experimental, clinical, physical, or mathematical qualifiers (`temperature`, `pH`, `species`, `cohort`, `dose`, `in vitro`, `only in ...`). Mandatory whenever present in evidence. |
| `polarity` | enum | Yes | `positive` (affirmative), `negative` (explicit negation/inhibition/absence), `null` (no statistically significant effect/difference). |
| `hedging` | enum | Yes | `established` (direct measurement/demonstration), `hedged` (tentative/correlational/suggestive), `hypothesis` (proposed mechanism/speculation). |
| `quantitative_values` | list[object] | Optional | Exact numbers, units, uncertainty/CI, `n`, and `p`-values copied verbatim from evidence (`{metric, value, unit, stats}`). Never fabricated. |
| `evidence_span` | string / list[string] | Yes* | Minimal sufficient verbatim excerpt(s) from the source material (*optional only when `status` is `unsupported`/`unverifiable`). |
| `locator` | object / list[object] | Yes* | Exact source coordinates: `page`, `section`, `paragraph`, `table`, `row`, `col`, `figure`, `panel`, `formula`, `line`. |
| `evidence_type` | enum | Yes | `direct_evidence` (primary empirical observation/table/figure value), `indirect_inference` (synthesis across multiple sentences/tables/figures), or `secondary_citation` (or `cited_prior_work` / `quoted_background`). Any claim with `claim_origin: "cited_prior_work"` MUST NOT use `evidence_type: "direct_evidence"` (`CITED_WORK_DIRECT_EVIDENCE_CONTRADICTION`). |
| `claim_origin` | enum | Yes | `primary_empirical` (this paper's own empirical results) vs `cited_prior_work` (attributed to cited references; requires `evidence_type: "secondary_citation"` / `"cited_prior_work"` / `"quoted_background"`). |
| `confidence_basis` | string | Recommended | Brief reproducible justification of why the bound evidence span suffices (or why confidence is reduced). |
| `identifiers` | object | Optional | Verified persistent IDs (`doi`, `pmid`, `arxiv`, `orcid`, ontology CURIEs). Absent IDs MUST be `"unreported"`, NEVER fabricated. |
| `conflict` | boolean | Optional | `true` when assertion conflicts with another table/figure/text passage; include both conflicting spans and locators. |

---

## 3. Controlled Relation Predicate Vocabulary

Use these standardized predicates to ensure machine-readable interoperability and preserve relation direction:

| Category | Predicate | Direction (`S -> O`) | Symmetry | Usage Notes |
|---|---|---|---|---|
| **Causal / Perturbation** | `causes` | `S` causally produces `O` | Asymmetric | Use ONLY for interventional/causal evidence; never for pure correlation. |
| | `increases` | `S` raises magnitude/rate of `O` | Asymmetric | Preserve quantitative delta/fold-change and conditions. |
| | `decreases` | `S` lowers magnitude/rate of `O` | Asymmetric | Preserve quantitative delta and conditions. |
| | `inhibits` | `S` blocks/suppresses activity of `O` | Asymmetric | Biochemical, physiological, or physical inhibition. |
| | `activates` | `S` triggers/upregulates `O` | Asymmetric | Biochemical/signaling activation. |
| | `induces` | `S` initiates state/expression `O` | Asymmetric | Experimental induction. |
| | `reduces` | `S` diminishes level/risk of `O` | Asymmetric | Clinical/experimental reduction. |
| | `suppresses` | `S` attenuates/prevents `O` | Asymmetric | Suppression of phenotype/signal. |
| | `promotes` | `S` facilitates/accelerates `O` | Asymmetric | Positive facilitation. |
| | `regulates` | `S` modulates `O` (direction unspecified) | Asymmetric | Use when direction is context-dependent. |
| | `required_for` | `S` is necessary/required for `O` | Asymmetric | Use when knockout/depletion/necessity experiments show `S` is required for `O`. |
| | `is_not_required_for` | `S` is not necessary/required for `O` | Asymmetric | Inherently negative/null predicate: set `polarity: "null"` or `"negative"`, NEVER `negated: true`. |
| **Statistical / Observational** | `correlates_with` | `S` statistically correlates with `O` | Symmetric | Preserve `r`/`rho`, `p`-value, and direction (`polarity`). |
| | `associated_with` | `S` shows observational association with `O` | Symmetric | Use instead of `causes` for observational/cohort studies. |
| | `predicts` | `S` is a predictive biomarker/feature for `O` | Asymmetric | Record AUC/R²/validation cohort. |
| | `no_significant_effect_on` | `S` has no statistically significant effect on `O` | Asymmetric | Inherently negative/null predicate: set `polarity: "null"`, record `p`-value / CI, NEVER `negated: true`. |
| **Quantitative / Comparative** | `measured_as` | `S` has measured value `O` | Asymmetric | Exact property/parameter measurement with unit. |
| | `outperforms` | `S` achieves better metric than `O` | Asymmetric | Specify benchmark dataset, metric, and margin. |
| | `underperforms` | `S` achieves worse metric than `O` | Asymmetric | Specify benchmark dataset and metric. |
| | `equivalent_to` | `S` is statistically equivalent to `O` | Symmetric | Specify equivalence margin/test. |
| | `differs_from` | `S` differs significantly from `O` | Symmetric | Use when direction is non-scalar. |
| **Structural / Biological** | `part_of` | `S` is a component/subunit of `O` | Asymmetric | Anatomical, molecular, or system hierarchy. |
| | `expressed_in` | `S` (gene/protein) is expressed in `O` (tissue/cell) | Asymmetric | Specify species and developmental stage. |
| | `catalyzed_by` | `S` (reaction) is catalyzed by `O` (enzyme/catalyst) | Asymmetric | Specify temperature/pH/cofactors. |
| | `binds_to` | `S` physically binds `O` | Symmetric | Record `Kd`/`Ki` if reported. |
| | `interacts_with` | `S` interacts with `O` | Symmetric | Physical or genetic interaction. |
| | `localized_in` | `S` is localized within `O` | Asymmetric | Subcellular or spatial localization. |
| **Discourse / Epistemic** | `supports` | `S` provides supporting evidence for `O` | Asymmetric | Meta-scientific support relation. |
| | `contradicts` | `S` conflicts with `O` | Symmetric | Flag `conflict: true` and cite both locators. |

---

## 4. Granularity & Minimal Sufficient Evidence Criteria

1. **Atomicity Test (拆得细)**:
   - An assertion passes if it can be assigned a single truth value (`True` / `False` / `Unverifiable`) independently.
   - Split parallel coordinations (`"X increased A by 12% and decreased B by 8%"` -> 2 assertions).
   - Split causal chains (`"X activates Y, which inhibits Z"` -> 2 linked assertions).
   - Never merge background citations and primary empirical results into one assertion.
2. **Minimal Sufficiency Test (对得上)**:
   - The `evidence_span` must be **sufficient** (removing it leaves the assertion unsupported, and every quantitative value/condition in the assertion appears in it) AND **minimal** (typically 1–2 verbatim sentences or exact table cell + caption, not an entire section).
   - For cross-modal evidence (text + Table/Figure), include both the text excerpt and the exact table row/column or figure panel value as separate entries in `evidence_spans` and `locators`.
3. **Negative/Null/Hedged Fidelity & Statistical Reporting-Gap Hygiene**:
   - Preserve non-significant results (`p >= 0.05` -> `polarity: "null"`, never flattened into affirmative/positive triples: `flattened_null_or_negative_claim`) and hedged/correlational certainty (`hedging: "hedged"`/`"hypothesis"`, never flattened to `"established"`: `flattened_hedged_claim`).
   - Explicitly record reporting gaps in `uncertainties[]` (and set `status: "partial"` when source metadata/DOIs are absent): ambiguous `±` / `+/-` dispersion where SD vs SEM is unspecified, ambiguous group-order comparisons (e.g., `1.12 vs 1.08` without explicit group labels), and unspecified sampling timepoints.

---

## 5. Deduplication & Merging Rules

Two assertions are canonical duplicates when their normalized tuple `(subject, predicate, object, polarity, conditions)` matches:
1. Retain the earliest `nanopub_id` as canonical.
2. Merge all distinct verbatim `evidence_spans` and `locators` into list fields (`evidence_spans[]`, `locators[]`) without dropping any source reference.
3. Record all absorbed IDs in `merged_from[]`.
4. Do NOT merge assertions that differ in `conditions` (e.g., `in vitro` vs `in vivo`, or `25 °C` vs `37 °C`), `polarity`, or `claim_origin`.
