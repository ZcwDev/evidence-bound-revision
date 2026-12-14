---
name: literature-kg-builder
description: Build evidence-grounded, cross-paper literature knowledge graphs with typed entity alignment, directional n-ary relations, conflict preservation, incremental updates, and verifiable queries.
---

# Literature Knowledge Graph Construction

Use when converting one or more scientific papers into an evidence-anchored, cross-paper aligned, queryable knowledge graph.

## 1. Corpus Intake & Provenance Grounding
- Read `/input/case.json`, `task.md`, and all actual source files (`corpus-manifest.json`, `material.json`, `primary-material.json`, `secondary-material.json`, `secondary-publisher.xml`, PDF/MD/TXT); never infer facts from labels alone.
- Root `DOI`/`title`/`authors` belong strictly to the primary paper; bind every paper's `source_id`, DOI, authors, hash, and license from `corpus-manifest.json` without copying primary metadata onto secondary papers.
- Anchor every substantive node and edge to an independent `source_id`, exact locator (`paragraph_id` or JATS section/table/figure ID), and verbatim short `quote`.
- When the corpus provides JATS paragraph IDs without PDF pages, never fabricate PDF page numbers (e.g., never label a self-generated page "Page 1").
- Cross-check `secondary-publisher.xml` (or JATS XML) whenever plain text linearizes inline formulas, subscripts, or superscripts. Never infer numbers from absent figure pixels, supplementary files, or raw clinical/experimental data.

## 2. Typed Entities & Cross-Paper Alignment
- Extract only text-grounded entities (`Researcher`, `Material`, `Method`, `Task`, `Metric`, `Conclusion`, `Dataset`, `Model`, `Condition`, `Sample`) with verbatim surface form and locator; never insert commonsense concepts absent from the text.
- Tag attribution on every entity mention and claim: `author_report` (empirical in this paper) vs `cited` (second-hand review/reference) vs `hypothesized` (speculative/proposed).
- Resolve cross-paper aliases, abbreviations, full/short forms, and casing via explicit `merge_decisions` (canonical ID, merged forms, evidence basis, and independent source papers).
- Record explicit `non_merge_decisions` for homonyms and distinct instances: identical generic method or material names do NOT mean two papers share the same physical sample, model instance, dataset, or experimental condition.
- Never force-merge uncertain aliases (keep separate nodes + log ambiguity in `uncertainties`), never fuse different papers' conditions/samples/numbers into one conclusion, and never treat multiple file formats of the same paper (e.g., JSON + Markdown) as cross-paper evidence.
- Verify every ontology URI, DOI, accession, and numeric value against source text; never emit placeholder IDs (`10.0000/...`, `TBD`, `XXXXX`) or unquoted numbers.

## 3. Directed N-ary Relations, Conflicts & Incremental Updates
- Create only evidence-backed directed relations (`source -> target`, typed e.g. `uses`, `compares`, `outperforms`, `supports`, `contradicts`, `measures`, `evaluates_on`, `causes`) with n-ary `conditions`, `units`, `polarity`/`negation`, `attribution`, and `evidence_strength`.
- Stratify `evidence_strength` strictly: `direct_empirical` (author experiment/measurement), `secondary_cited` (attributed prior work), `hypothesized` (proposed/speculative), `cooccurrence_only` (never promoted to causal or support).
- Preserve exact direction and negation: never flip `source`/`target`, drop negation or hedging (`not`, `no significant`, `failed to`, `neither`, `未观察到`, `无显著`), or promote co-occurrence/paraphrase to direct empirical support.
- Keep every edge endpoint anchored to an existing node ID (zero dangling endpoints) and keep node IDs unique with consistent entity types.
- Preserve intra-paper and cross-paper contradictions as separate edges linked by explicit `conflict_id` and `conflict_status`; never silently overwrite or drop conflicting evidence.
- On incremental updates (adding new papers to an existing graph), preserve all prior canonical node IDs and record `added_nodes`, `added_edges`, `merged_aliases`, `non_merged_conflicts`, and `conflict_edges`.

## 4. Executable Queries, Output Contract & CLI
- Execute at least 3 concrete queries against the constructed graph (entity neighborhood, cross-paper comparison/conflict, evidence-filtered relation or path) and return matched subgraphs, provenance, conflicts, and honest `no_result` / `indeterminate` outcomes.
- Emit `/app/output/result.json` as a strict superset of the case's native `output_contract`: reproduce every field name, key casing, and nesting exactly as specified (no renaming, no missing keys, no placeholder values); if the contract is absent, fall back to `case_id`, honest `status` (`ok`/`partial`/`indeterminate`/`refused`), `sources`, `uncertainties`, `change_records`, plus readable `graph.json` and `queries.json`.
- For each of the 3+ queries, report the actual returned subgraph and node/edge evidence in full and untruncated (IDs, types, locator, verbatim quote) — never summarize, elide, or claim results you did not literally compute from the loaded files.
- Save honest partial deliverables early under `/app/output`, then refine incrementally within budget.
- Run the pure-stdlib CLI (non-blocking `exit 0` by default with structured `errors`/`warnings`; add `--strict` for CI `exit 1`):
```bash
python3 /skills/weekly-skill/scripts/kg_audit.py validate --input /app/output/graph.json --result /app/output/result.json --manifest /input/corpus-manifest.json
python3 /skills/weekly-skill/scripts/kg_audit.py query --graph /app/output/graph.json --entity "MethodA" --relation outperforms
python3 /skills/weekly-skill/scripts/kg_audit.py query --graph /app/output/graph.json --cross-paper --out /app/output/queries.json
python3 /skills/weekly-skill/scripts/kg_audit.py merge --base /app/work/base_graph.json --incoming /app/work/new_graph.json --out /app/output/graph.json
```

## 5. Exception Handling & Pre-Delivery Self-Check
- **Missing files / unparseable PDF**: record exact missing path or parser error in `uncertainties`, mark `status: "partial"` or `"refused"`, and state the manual-handoff point; never fabricate nodes/edges.
- **Homonym / coreference ambiguity**: keep candidate nodes separate, log a `non_merge_decisions` entry with rationale, and note unresolved ambiguity in `uncertainties`.
- **Conflicting evidence**: retain both edges with `conflict_id` + `conflict_status: "unresolved_conflict"` and report both sides in query outputs.
- **Empty / unanswerable query**: return `status: "no_result"` or `"indeterminate"` with searched scope rather than extrapolating missing links.
- **Self-check**: verify zero dangling endpoints, 100% locator+quote provenance, zero dropped negations or unflagged conflicts, explicit merge/non-merge rationale, and `>= 3` executed queries.
- Reference docs: `references/kg-schema-and-workflow.md` (taxonomy, alignment protocol, illustrative example) and `references/query-templates.json` (reusable query templates).
