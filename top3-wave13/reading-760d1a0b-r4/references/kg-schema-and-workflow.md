# Literature Knowledge Graph Schema, Alignment Protocol & Illustrative Example

## 1. Core Entity & Relation Taxonomy

### Entity Types
- `Researcher`: Named authors, labs, or cited research groups explicitly mentioned in the text.
- `Material`: Compounds, alloys, biological reagents, cell lines, or physical substrates.
- `Method`: Algorithms, experimental protocols, assays, or analytical techniques.
- `Task`: Scientific benchmarks, clinical endpoints, or computational problems.
- `Metric`: Quantitative evaluation measures (e.g., F1, IC50, RMSE, survival rate).
- `Conclusion`: Paper-level or section-level empirical claims or findings.
- `Dataset` / `Model` / `Condition` / `Sample`: Scoped experimental instances (keep paper-scoped unless exact identity is proven).

### Directed Relation Types
- `uses`, `evaluates_on`, `measures`, `has_property`, `compares`, `outperforms`, `supports`, `contradicts`, `causes`, `inhibits`, `derived_from`.
- Every edge MUST specify `source`, `target`, `relation`, `provenance` (`source_id`/`source_doc`, `paragraph_id`/`locator`/`section`/`page`/`line`, verbatim `quote`/`evidence_quote`), `polarity` (`positive` | `negative` | `neutral` | `no_effect`) / `negated`, `certainty`/`confidence` (`empirical` | `hedged` | `hypothesized`), `attribution` (`author_report` | `cited` | `hypothesized`), and `evidence_strength` (`direct_empirical` | `secondary_cited` | `hypothesized` | `cooccurrence_only`).
- Preserve negative, null, and refuted findings explicitly (`polarity: "negative" | "no_effect"`, `negated: true`) rather than omitting them.
- Comparative and quantitative edges SHOULD include `conditions` (dataset, sample, temperature, cohort, baseline) and `units`/`value` (where every numeric value is verbatim in the anchored quote or corpus). Keep experimental qualifiers in edge `conditions`, never in entity `aliases[]`.

## 2. Cross-Paper Alignment & Non-Merge Rules
1. **Merge (`merge_decisions`)**: Only merge across papers when canonical identity is supported by exact name, acronym expansion in text, or identical external identifier (DOI/accession/chemical formula verified in XML), AND entity types match, AND neither node is a distinct physical sample/dataset/experimental condition.
2. **Do Not Merge (`non_merge_decisions`)**: Keep separate nodes when:
   - Two papers share a generic method/material name (e.g., "CNN", "graphene sample", "control cohort") but use different physical samples, model weights, datasets, or experimental conditions.
   - An abbreviation is a homonym across papers or ambiguous in context.
   - Two files are merely different formats (e.g., `.json` and `.md`) of the *same* paper — never count same-paper format variants as cross-paper evidence.
3. **Metadata Isolation**: Read `corpus-manifest.json` to bind each paper's own `source_id`, DOI, authors, hash, and license. Never copy primary paper root metadata onto secondary papers.

## 3. Incremental Update, Conflict Preservation & Compact Output Contract
- Adding Paper 2 to Paper 1's graph via `kg_audit.py merge` preserves all Paper 1 canonical node IDs, remaps incoming edges onto merged canonical IDs, keeps homonyms/distinct instances separate, and preserves contradictory or value-conflicting edges side-by-side with shared `conflict_id`, `conflict_status: "unresolved_conflict"`, and bidirectional `conflicts_with[]`.
- `kg_audit.py query` scopes `supporting_evidence` strictly to matched edges when edges match (preventing hub-node provenance spillover from unrelated paragraphs) and returns `status: "no_result"` for unanswerable queries.
- Emit `/app/output/result.json` as a compact, single-copy native `output_contract` object (never duplicate `nodes`/`edges`/`queries` arrays inside redundant `result.*` wrappers). Mark `status: "partial"` (or `"refused"`) whenever source files are missing, unreadable, or corrupted.

## 4. Minimal Illustrative Example (ILLUSTRATIVE EXAMPLE — NOT A FORMAL CASE OUTPUT)

### Input Snippet (Synthetic Example)
- `paper_a` (`p1_s2`): `"Method Alpha outperformed Baseline Beta on Dataset X (F1 = 0.89 vs 0.81)."`
- `paper_b` (`p2_s4`): `"Under low-resource conditions, Method Alpha did not outperform Baseline Beta on Dataset Y."`

### CLI Invocation
```bash
python3 /skills/weekly-skill/scripts/kg_audit.py validate --input /app/output/graph.json --result /app/output/result.json --manifest /input/corpus-manifest.json
python3 /skills/weekly-skill/scripts/kg_audit.py query --graph /app/output/graph.json --entity "Method Alpha"
python3 /skills/weekly-skill/scripts/kg_audit.py query --graph /app/output/graph.json --cross-paper
```

### Illustrative Graph Output (Synthetic Example)
```json
{
  "nodes": [
    {
      "id": "n_alpha",
      "canonical_name": "Method Alpha",
      "aliases": ["MA"],
      "type": "Method",
      "provenance": [
        {"source_id": "paper_a", "paragraph_id": "p1_s2", "quote": "Method Alpha outperformed Baseline Beta on Dataset X (F1 = 0.89 vs 0.81)."},
        {"source_id": "paper_b", "paragraph_id": "p2_s4", "quote": "Under low-resource conditions, Method Alpha did not outperform Baseline Beta on Dataset Y."}
      ]
    },
    {
      "id": "n_beta",
      "canonical_name": "Baseline Beta",
      "type": "Method",
      "provenance": [
        {"source_id": "paper_a", "paragraph_id": "p1_s2", "quote": "Method Alpha outperformed Baseline Beta on Dataset X (F1 = 0.89 vs 0.81)."}
      ]
    }
  ],
  "edges": [
    {
      "id": "e1",
      "source": "n_alpha",
      "target": "n_beta",
      "relation": "outperforms",
      "negated": false,
      "polarity": "positive",
      "certainty": "empirical",
      "conditions": {"dataset": "Dataset X"},
      "value": 0.89,
      "units": "F1",
      "attribution": "author_report",
      "evidence_strength": "direct_empirical",
      "provenance": [{"source_id": "paper_a", "paragraph_id": "p1_s2", "quote": "Method Alpha outperformed Baseline Beta on Dataset X (F1 = 0.89 vs 0.81)."}]
    },
    {
      "id": "e2",
      "source": "n_alpha",
      "target": "n_beta",
      "relation": "outperforms",
      "negated": true,
      "polarity": "negative",
      "certainty": "empirical",
      "conditions": {"dataset": "Dataset Y", "regime": "low-resource"},
      "attribution": "author_report",
      "evidence_strength": "direct_empirical",
      "provenance": [{"source_id": "paper_b", "paragraph_id": "p2_s4", "quote": "Under low-resource conditions, Method Alpha did not outperform Baseline Beta on Dataset Y."}]
    }
  ],
  "merge_decisions": [
    {
      "canonical_id": "n_alpha",
      "merged_forms": ["Method Alpha"],
      "sources": ["paper_a", "paper_b"],
      "rationale": "Exact method name match across two independent papers."
    }
  ],
  "non_merge_decisions": [
    {
      "surface_form": "Dataset X vs Dataset Y",
      "reason": "Distinct evaluation datasets and experimental regimes; results kept separate."
    }
  ]
}
```
