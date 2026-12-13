---
name: literature-kg-builder
description: Build evidence-anchored, cross-paper literature knowledge graphs with strict entity canonicalization, polarity/certainty-faithful n-ary relations, conflict preservation, spillover-free queries, and single-pass non-blocking audit.
---

# Literature Knowledge Graph Construction

Use when converting one or more scientific papers into an evidence-grounded, cross-paper aligned, queryable knowledge graph.

## 1. Corpus Intake & Provenance Grounding
- Read `/input/case.json`, `task.md`, and all actual source files (`corpus-manifest.json`, `material.json`, `primary-material.json`, `secondary-material.json`, `secondary-publisher.xml`, PDF/MD/TXT); never infer facts from labels alone.
- Bind each paper's `source_id`, DOI, authors, hash, and license from `corpus-manifest.json`; root `DOI`/`title`/`authors` belong strictly to the primary paper—never copy onto secondary papers.
- Anchor every node and edge to exact `source_id`/`doc_id`, `locator` (`paragraph_id`, `section`, `line`, or JATS table/figure ID), and verbatim `evidence_quote`/`quote`. Never fabricate PDF page numbers for JATS corpora or infer values from absent figures/supplements.
- Cross-check `secondary-publisher.xml` (or JATS XML) when plain text linearizes formulas or subscripts/superscripts.

## 2. Strict Entity Resolution & Canonicalization
- Extract only text-grounded entities (`Researcher`, `Material`, `Method`, `Task`, `Metric`, `Conclusion`, `Dataset`, `Model`, `Condition`, `Sample`) with a single canonical node ID, typed ontology class, and explicit `aliases[]` (abbreviations, acronyms, casing variants). Keep experimental qualifiers (dose, thickness, temperature) in edge `conditions`, not entity `aliases[]`.
- Record cross-paper consolidations in `merge_decisions[]` (canonical ID, merged forms, independent sources, rationale) and homonyms/distinct instances in `non_merge_decisions[]` (distinct stoichiometries, material classes vs specific compounds, physical samples, datasets, or conditions).
- Never force-merge uncertain aliases (keep separate + log in `uncertainties`), never treat multiple formats of one paper as cross-paper evidence, and never emit placeholder IDs (`10.0000/...`, `TBD`, `XXXXX`) or orphan edges (every `source`/`target` MUST exist in `nodes[]`).

## 3. Evidence-Anchored Relations, Polarity, Certainty & Conflicts
- Use directional, semantically crisp predicates (e.g., `has_property`/`exhibits`, `uses`, `compares`, `outperforms`, `reacts_with`, `inhibits`, `causes`, `supports`, `contradicts`; never `Material --measures--> Metric`).
- Every edge MUST carry verbatim `evidence_quote`, exact `locator`, `polarity` (`positive` | `negative` | `neutral` | `no_effect`), `certainty` (`empirical` | `hedged` | `hypothesized`), `attribution` (`author_report` | `cited` | `hypothesized`), `evidence_strength` (`direct_empirical` | `secondary_cited` | `hypothesized` | `cooccurrence_only`), and experimental `conditions` (species/dose/temperature/method/baseline).
- Never flatten negative/no-effect findings (`not`, `does not`, `no significant`, `no effect`, `未观察到`) or hedged/speculative claims (`may`, `suggests`, `hypothesized`, `可能`, `推测`) into affirmative `empirical` causal edges.
- Preserve all disagreements (opposite polarity, contradictory predicates, or conflicting values under comparable conditions) as BOTH edges linked by `conflict_id`, `conflict_status: "unresolved_conflict"`, and bidirectional `conflicts_with[]`; never silently drop one side.
- On incremental updates, preserve all prior canonical node IDs and log `incremental_changelog` (`added_nodes`, `added_edges`, `merged_aliases`, `non_merged_conflicts`, `conflict_edges`).

## 4. Spillover-Free Queries, Output Contract & Single-Pass Audit
- Execute `>= 3` concrete queries (entity/alias neighborhood, cross-paper comparison/conflict, multi-hop directed path, and honest `no_result` negative control). Scope each query's `supporting_evidence` strictly to matched edges (no unrelated hub-node provenance spillover).
- Honor the native `output_contract` verbatim in `/app/output/result.json` (`case_id`, honest `status`: `ok`/`partial`/`indeterminate`/`refused`, `sources`, `uncertainties`) alongside `graph.json` and `queries.json`. Report `status: "partial"` (never `"ok"`) whenever source documents, identifiers, or experimental conditions are missing or unreadable, and flag missing conditions in `uncertainties`.
- Run ONE non-blocking audit call at the end (`exits 0` by default; add `--strict` for CI `exit 1`):
```bash
python3 /skills/weekly-skill/scripts/kg_audit.py validate --input /app/output/graph.json --result /app/output/result.json --manifest /input/corpus-manifest.json --corpus /input/material.json
```
- Optional query/merge helpers: `kg_audit.py query --graph /app/output/graph.json [--entity X | --cross-paper | --path A B]` and `kg_audit.py merge --base BASE --incoming NEW --out OUT`.
- Reference docs: `references/kg-schema-and-workflow.md` and `references/query-templates.json`.
