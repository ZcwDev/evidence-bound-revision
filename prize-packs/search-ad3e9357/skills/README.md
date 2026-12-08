# Patent & Technical Literature Search Skill

Reproducible patent and technical literature search skill with **tiered facet-recall query plans**, CPC/IPC sub-queries, claim-by-claim element mapping, strict prior-art cutoff enforcement, legal-status verification, and lean, contract-friendly Python 3.9+ stdlib CLIs.

## Package Structure

```text
.
├── SKILL.md                              # Concise 5-step workflow & runtime contract
├── README.md                             # Usage, CLI reference, and scope boundaries
├── references/
│   └── patent_methodology.md             # Facet/sub-query matrix, kind codes, claim charts, auth tiers
├── scripts/
│   ├── patent_audit.py                   # stdlib normalize & audit CLI
│   └── query_plan.py                     # tiered facet-recall planner, checker, merger
└── example/
    ├── README.md                         # Clearly labeled synthetic walkthrough
    ├── sample_records.json               # Synthetic raw records for normalize
    ├── sample_result.json                # Synthetic result.json for audit
    ├── sample_query_facets.json          # Synthetic facet spec for query_plan
    └── sample_hits.json                  # Synthetic per-sub-query hits for merge
```

## Dependencies

- Python **3.9+** standard library only (zero third-party packages required).

## Why Tiered Recall

A single query that ANDs every facet (`sulfide AND ALD AND LiNbO3 AND 2-5 nm AND 4.5 V`) returns zero when any synonym or facet is absent, even when relevant prior art exists. `query_plan.py` splits the topic into one independent sub-query per facet and per synonym group, then unions and dedups the hits.

### 1. Build the Query Plan (`plan`)

```bash
python3 /skills/weekly-skill/scripts/query_plan.py plan \
  --facets example/sample_query_facets.json \
  --case /input/case.json \
  --out /app/work/query_plan.json
```

Each sub-query carries `query`, `facet_id`, `tier` (`classification_anchor` or `keyword_synonym_group`), `cpc_ipc`, `jurisdictions`, and a strict `date_filter` (`operator: "<"`). Every `date_filter` also states `date_filter_applied_at: "after_merge"` when the offline replay filters only after the union; per-sub-query `hits_retrieved` are recall counts before the cutoff filter, not date-filtered counts. The plan also contains `merge_and_dedup`, `zero_hit_guard`, and the canonical `coverage_scoring`.

### 2. Check the Plan (`check`)

```bash
python3 /skills/weekly-skill/scripts/query_plan.py check --plan /app/work/query_plan.json
```

Non-blocking by default. Warnings cover cross-facet `AND` sub-queries, missing date/jurisdiction/CPC fields, non-strict cutoff operators, and missing merge/zero-hit policy. `--strict` exits `1` on structural errors only (missing queries, duplicate ids, non-independent sub-queries).

### 3. Merge Hits (`merge`)

```bash
python3 /skills/weekly-skill/scripts/query_plan.py merge \
  --plan /app/work/query_plan.json \
  --hits /app/work/hits.json \
  --out /app/work/merged.json
```

Union by canonical `<CC><SERIAL><KIND>` (NPL by DOI/arXiv/PMID), dedup exact duplicates, preserve distinct kind codes, union `matched_subqueries` and provenance, score **unique-facet** `facet_coverage_count`, rank retained records, and move on-or-after-cutoff records to `excluded_post_cutoff` with `exclusion_reason: "post_cutoff"`, `date_evidence`, and their `matched_subqueries_before_date_exclusion` intact.

Facet coverage is counted once per facet id, not once per matching symbol. `query_strategy.coverage_scoring.facet_symbol_ownership` is the **only** ownership map; `query_strategy` and the top-level `coverage` object reference it. The single count rule is:

```text
coverage_count(record) = |{ facet_id f : some q in matched_subqueries(record) has
                            q.facet_id == f and q.counts_toward_coverage == true }|
# Excluded records: use matched_subqueries_before_date_exclusion as the matched set.
```

A facet's `counts_toward_coverage` is true iff at least one of its sub-queries credits coverage. If two facets share a CPC/IPC symbol (e.g. `C23C16/455` for both ALD process and layer thickness), the symbol has one `primary_facet`; the other facet's anchor sets `counts_toward_coverage: false` and adds zero facet credits, while that facet can still earn credit through its own keyword group. Each record reports `unique_facets_matched`, `unique_facet_count`, per-facet `facet_credit`, and `cross_facet_symbol_count`; the three levels always resolve to the same number.

## Normalize Raw Records (`patent_audit.py normalize`)

Canonicalizes patent publication numbers and DOIs, merges exact duplicates while preserving provenance, groups patent families without collapsing distinct kind codes (`A1` vs `B2`), and flags malformed/synthetic numbers, kind-code mismatches, and date inversions/conflicts.

```bash
python3 /skills/weekly-skill/scripts/patent_audit.py normalize \
  --records /app/work/raw_records.json \
  --out /app/work/normalized.json
```

## Audit the Final Result (`patent_audit.py audit`)

Audits `/app/output/result.json` **without** requiring extra wrapper fields or conflicting with a case's `output_contract`. **Non-blocking by default** (exit `0` with a structured JSON report so the agent is never trapped in validator-schema friction); pass `--strict` to exit `1` when `error_count > 0`.

```bash
python3 /skills/weekly-skill/scripts/patent_audit.py audit \
  --result /app/output/result.json \
  --out /app/work/audit_report.json
```

Optional flags:
- `--target-priority-date YYYY-MM-DD`: supply/override the target priority date for strict cutoff checking.
- `--corpus-ids /path/to/ids.json`: allowlist of valid corpus patent numbers to detect ungrounded citations.
- `--strict`: exit `1` if any domain error is found.

### Real Patent-Domain Errors Caught by `audit`

1. **Post-priority-date leakage**: flags any prior-art candidate whose earliest qualifying date is `>= target_priority_date`, plus chronological inversions.
2. **Fabricated / malformed patent numbers**: validates `<CC><SERIAL><KIND>` across major offices, rejects synthetic/placeholder serials (`US00000000A1`, `US12345678B2`, `USXXXXXXX`), and optionally checks `--corpus-ids`.
3. **Kind-code / stage conflation**: flags pre-grant publications (`A1`/`A2`) mislabeled `granted`.
4. **Missing claim coverage & invalid novelty claims**: detects unmapped independent elements and flags single-reference novelty assertions with unmet or `partial` elements.
5. **Unverified legal status & FTO overclaims**: flags definitive statuses without official registry provenance or citing secondary aggregators, and blocks FTO/clearance claims when status is unknown.
6. **Excluded-record leakage, family overclaiming, dishonest `completed` status**: catches excluded records in `final_prior_art`, `observed_links_only` families claiming exhaustiveness/equal scope, and `completed` when sources or registries are unavailable.
7. **Query-design and provenance warnings**: monolithic all-facet `AND` queries, incomplete facet sub-queries, missing merge/dedup rules, Green sources without `field_limits`, sources without `detail`, unexplained `null` `grant_date` on granted kinds, and missing/unsorted `human_review_checklist` on partial results.

## Scope & Limitations

- Supports reproducible search scoping, facet/sub-query design, identifier/family reconciliation, claim-element mapping, legal-status provenance, and technical literature alignment.
- Does **not** perform patent drafting, infringement rulings, freedom-to-operate (FTO) legal opinions, or patent valuation.
- Never bypasses paywalls, scrapes login-gated databases, or fabricates missing registry or facsimile data.
- Offline snapshots cannot verify live legal status, exhaustive families, full claim text, or NPL coverage; set `status: "partial"`, record the gaps, and surface a prioritized human-review checklist.
