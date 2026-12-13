---
name: literature-kg-builder
description: Build evidence-grounded, cross-paper literature knowledge graphs with strict canonical entity alignment, polarity/certainty-faithful n-ary relations, negative-finding and conflict preservation, spillover-free queries, and compact single-copy output contracts.
---

# Literature Knowledge Graph Construction

Use when converting scientific papers into an evidence-anchored, cross-paper aligned, queryable knowledge graph.

## 1. Corpus Intake & Provenance Grounding
- Read `/input/case.json`, `task.md`, and all source files (`corpus-manifest.json`, `material.json`, `primary-material.json`, `secondary-material.json`, `secondary-publisher.xml`, PDF/MD/TXT); never infer facts from labels alone.
- Root `DOI`/`title`/`authors` belong strictly to the primary paper; bind every paper's `source_id`, DOI, authors, hash, and license from `corpus-manifest.json` without copying primary metadata onto secondary papers.
- Anchor every substantive node and edge to triple-level provenance: independent `source_id`/`source_doc`, exact locator (`paragraph_id`, JATS section/table/figure ID, or `section`/`page`/`line`), and verbatim short `quote`/`evidence_quote`.
- When JATS paragraph IDs exist without PDF pages, never fabricate PDF page numbers (e.g., never emit "Page 1").
- Cross-check `secondary-publisher.xml`/JATS XML when plain text linearizes formulas, subscripts, or superscripts. Never infer numbers from absent figure pixels, supplementary files, or raw data.

## 2. Typed Entities & Canonical Cross-Paper Alignment
- Extract text-grounded entities (`Researcher`, `Material`, `Method`, `Task`, `Metric`, `Conclusion`, `Dataset`, `Model`, `Condition`, `Sample`) with one `canonical_id`, ontology class, verbatim surface form, and `aliases[]` (abbreviations, casing variants); keep experimental qualifiers (dose, temperature, dataset) in edge `conditions`, never in `aliases[]`.
- Tag attribution on every entity mention and claim: `author_report` (empirical in this paper) vs `cited` (second-hand review/reference) vs `hypothesized` (speculative/proposed).
- Resolve cross-paper aliases, abbreviations, and casing via explicit `merge_decisions[]` (`canonical_id`, `merged_forms`, `sources`, `rationale`) with zero unmerged duplicate entity collisions.
- Record explicit `non_merge_decisions[]` for homonyms and distinct instances: identical generic method or material names do NOT mean two papers share the same physical sample, model instance, dataset, stoichiometry, or experimental condition.
- Never force-merge uncertain aliases (keep separate nodes + log ambiguity in `uncertainties`), never fuse different papers' conditions/samples/numbers into one conclusion, and never treat multiple file formats of the same paper (e.g., JSON + Markdown) as cross-paper evidence.
- Verify every ontology URI, DOI, accession, and numeric value against source text; never emit placeholder IDs (`10.0000/...`, `TBD`, `XXXXX`) or unquoted numbers.

## 3. Directed N-ary Relations, Negative Findings, Conflicts & Incremental Updates
- Create evidence-backed directed relations (`source -> target`, crisp predicates e.g. `uses`, `compares`, `outperforms`, `supports`, `contradicts`, `has_property`, `measures`, `evaluates_on`, `causes`, `inhibits`) with n-ary `conditions`, `units`/`value`, `polarity` (`positive|negative|neutral|no_effect`), `negated`, `certainty`/`confidence` (`empirical|hedged|hypothesized`), `attribution`, and `evidence_strength`.
- Stratify `evidence_strength` strictly: `direct_empirical` (author experiment/measurement), `secondary_cited` (attributed prior work), `hypothesized` (proposed/speculative), `cooccurrence_only` (never promoted to causal or support).
- Preserve negative, null, and refuted findings (`polarity: "negative"|"no_effect"`, `negated: true`) as first-class edges: never drop them, flip `source`/`target`, strip negation/hedging (`not`, `no significant`, `no effect`, `failed to`, `neither`, `未观察到`, `无显著`), or promote co-occurrence/paraphrase to direct empirical support.
- Keep every edge endpoint anchored to an existing node ID (zero dangling endpoints) and keep node IDs unique with consistent entity types.
- Preserve intra-paper and cross-paper contradictions (opposing polarity, contradictory predicates, or conflicting values under comparable conditions) as separate edges with shared `conflict_id`, `conflict_status: "unresolved_conflict"`, and bidirectional `conflicts_with[]`; never overwrite or drop one side.
- On incremental updates, preserve all prior canonical node IDs and record `incremental_changelog` (`preserved_node_ids`, `added_nodes`, `added_edges`, `merged_aliases`, `non_merged_conflicts`, `conflict_edges`).

## 4. Executable Queries, Compact Output Contract & Single-Pass CLI
- Execute `>= 3` concrete queries against the constructed graph (entity/alias neighborhood, cross-paper alignment/conflict, evidence-filtered relation or directed path, plus honest `no_result` when disconnected) with spillover-free edge-scoped provenance.
- Honor `output_contract` verbatim in `/app/output/result.json` (`case_id`, honest `status`: `ok|partial|indeterminate|refused`, `sources`, `uncertainties`) alongside `kg.json`/`graph.json` and `queries.json`. When `output_contract.result_fields` is given, keep `result.json` strictly to those contracted top-level keys (keep `merge_decisions`/`non_merge_decisions`/`missing_sources` in `kg.json`, never bloat `result.json` with uncontracted keys or duplicate `nodes`/`edges`/`queries` in `result.*` wrappers).
- Use portable relative paths (e.g., `paper1_tanaka2024.txt` or `inputs/...`) in `sources[].path` and `missing_sources[].expected_path`; NEVER emit machine-local absolute paths (`/Users/...`, `/home/...`, `C:\...`).
- Save honest partial deliverables early under `/app/output`, then refine incrementally within budget.
- Run the pure-stdlib CLI in one pass (non-blocking `exit 0` default with `errors`/`warnings`; `--strict` exits `1`):
```bash
python3 /skills/weekly-skill/scripts/kg_audit.py validate --input /app/output/graph.json --result /app/output/result.json --manifest /input/corpus-manifest.json
python3 /skills/weekly-skill/scripts/kg_audit.py query --graph /app/output/graph.json --entity "MethodA" --relation outperforms
python3 /skills/weekly-skill/scripts/kg_audit.py query --graph /app/output/graph.json --cross-paper --out /app/output/queries.json
python3 /skills/weekly-skill/scripts/kg_audit.py merge --base /app/work/base_graph.json --incoming /app/work/new_graph.json --out /app/output/graph.json
```

## 5. Exception Handling & Pre-Delivery Self-Check
- **Missing / corrupted / unparseable papers**: record portable relative missing path or parser error in `uncertainties` (and `kg.json` `missing_sources`), mark `status: "partial"` (or `"refused"` if no readable inputs remain), and state manual-handoff; never fabricate nodes/edges or claim `status: "ok"`. Log unreported author parameters as `"unreported"` in `conditions`/`uncertainties`.
- **Homonym / coreference ambiguity**: keep candidate nodes separate, log a `non_merge_decisions[]` entry with rationale, and note unresolved ambiguity in `uncertainties`.
- **Conflicting evidence**: retain both edges with `conflict_id`, `conflict_status: "unresolved_conflict"`, and bidirectional `conflicts_with[]`, and report both sides in query outputs.
- **Empty / unanswerable query**: return `status: "no_result"` or `"indeterminate"` with searched scope rather than extrapolating missing links.
- **Self-check**: verify zero dangling endpoints, zero duplicate entity collisions, 100% verbatim locator+quote provenance, zero dropped negative/null findings or unflagged conflicts, portable relative paths, strict contracted single-copy `result.json`, explicit merge/non-merge rationale, and `>= 3` queries.
- Reference docs: `references/kg-schema-and-workflow.md` and `references/query-templates.json`.
