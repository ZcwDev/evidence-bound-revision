---
name: multi-database-federated-search
description: Fast 1-pass cross-DB federated search with 1:1 concept parity & Boolean-precedence translation (PubMed/Scopus/WoS/IEEE/arXiv/CNKI), PRISMA-S reproducibility & retraction accounting, full provenance & conflict preservation, citations gap analytics, DOI-less arbitration, and strict-null source-bound degradation.
---

# Multi-Database Federated Search & Reconciliation

Translate one unified conceptual strategy with strict 1:1 concept parity and explicit Boolean precedence into each target database's native syntax, normalize and deduplicate heterogeneous responses with 100% PRISMA-S flow conservation and end-to-end provenance (`DB -> query -> raw_id -> field_provenance -> dedup_match_rules -> conflicts`), preserve all substantive conflicts and coverage/field-gap analytics, and deliver `/app/output/result.json` honoring the case's native `output_contract` verbatim.

## Hard Invariants

- **Source-bound grounding & zero fabrication**: Read actual files under `/input/case.json`, `task.md`, and local DB snapshots. Every canonical `doi`/`pmid`/`arxiv_id`, hit count, abstract, and citation metric MUST come verbatim from `source_records[]` — never fabricate hits/IDs or claim live remote coverage or global novelty on local/degraded runs.
- **1:1 Concept Parity, Boolean Precedence & zero syntax leakage**: Never copy-paste one raw query across heterogeneous DBs. Keep `[MeSH]`/`[tiab]`/`[dp]` in PubMed, `TITLE-ABS-KEY`/`PUBYEAR`/`AND NOT` in Scopus, `TS=`/`PY=` in WoS, `"All Metadata":` in IEEE, `ti:`/`abs:`/`cat:`/`ANDNOT` in arXiv, and `SU=`/`TI=`/`AB=`/`KY=`/`YE=` in CNKI. Always parenthesize `OR` blocks (`(A OR B) AND (C OR D)`) — never mix `AND`/`OR` at the same nesting level (PubMed is left-to-right vs WoS/Scopus `AND`-first). Every free-text concept MUST appear equivalently across ALL enabled DBs (e.g., include `"hydrogen sulfide"[tiab]` alongside additive `"Hydrogen Sulfide"[MeSH]` in PubMed — never MeSH-only). Avoid `batter*` wildcards; enumerate singular+plural with `OR` in PubMed (no `*` in quotes).
- **Strict `null` on HTTP 401/403/429/5xx or offline DBs (NEVER `0`)**: Report `retrieved: null` and `per_db_retrieved[db]: null` — NEVER `0` or `"0 hits"`. Include every DB from `database_status[]` in `prisma_flow.per_db_retrieved` and set `status: "partial"` (or `"blocked"` if zero DBs succeed).
- **100% PRISMA-S conservation & retraction exclusion**: Sum `per_db_retrieved` ONLY over `ok` DBs (`sum(ok) == total_retrieved`; `total_retrieved - duplicates_removed == unique_records`; `included + excluded + needs_fulltext == unique_records`). Propagate `retracted: true` monotonically (`doc_type: "retracted"`) and exclude retracted records from `included` (`excluded_retracted`).
- **End-to-end provenance, conflicts & DOI-less arbitration**: Retain `raw_id`/`raw_ref` and raw snapshots in `source_records[]` (`pub_date`, `year`, `title`, `abstract`, `journal`, `authors`, `doi`, `citations`, `retracted`), `source_dbs[]`, `field_provenance`, and `dedup_match_rules[]`. Preserve ALL cross-DB conflicts in `conflicts[]` (`pub_date`, `year`, `title`, `abstract`, `retracted`, `doi`, `authors`, `journal`) with `values_by_db` and `source_ids_by_db`. Prefer full journal/author names over initials; route DOI-less Stage-2 fuzzy merges to `arbitration_queue[]` (`needs_arbitration: true`, `reason: "doi_less_fuzzy_match"`).
- **PRISMA-S query log, cutoff & `citations` gaps**: Log each DB's native query, date/cutoff bound, `snapshot_file`/`executed_at`, and `status`/`http_status`; quarantine post-cutoff records; verify `coverage.unique_contribution_by_db` matches single-DB canonical records and include `citations` in `coverage.systematic_field_gaps`; preserve native `output_contract` fields and `/input/...` paths verbatim.

## Fast 1-Pass Workflow

Write `/app/output/result.json` cleanly in one pass, then run ONE single non-blocking verification check at the end (no redundant multi-gate CLI loops):

1. **Scope, Roster & Contract**: Read `/input/case.json`, `task.md`, and all input snapshots; lock `case_id`, conceptual facets, `cutoff_date`, `coverage_scope` (local snapshot vs live), enabled/failed DB roster, and native `output_contract`.
2. **1:1 Concept-Parity & Precedence-Safe Native Queries** (`/skills/weekly-skill/references/db_syntax_and_mapping.md`): Translate each facet into native DB syntax with 1:1 free-text parity, parenthesized `(OR)` blocks, native negation (`AND NOT` in Scopus, `ANDNOT` in arXiv), additive-only `[MeSH]` paired with `[tiab]`, no over-broad wildcards (`batter*`), balanced parentheses/quotes, uppercase Boolean operators, and `cutoff_date` upper bounds.
3. **Standardize, Deduplicate & Merge**:
   - Standardize authors, venue/journal, integer `year`, `pub_date`, IDs (`doi`, `pmid`, `pmcid`, `arxiv_id`), `abstract`, `citations`, and `doc_type` (never zero-fill missing metadata or invent unbacked IDs).
   - Deduplicate deterministically: Stage 1 exact normalized DOI/PMID/PMCID/base arXiv ID; Stage 2 fuzzy normalized title + year (±1 yr) + first-author surname (`sim >= 0.90`, mandatory `arbitration_queue[]` if DOI-less); Stage 3 borderline pairs (`0.78 <= sim < 0.90` or distinct DOIs) to `arbitration_queue[]`.
   - Merge with peer-reviewed > preprint, full journal/author names > initials, then DB precedence (`crossref > pubmed > europepmc > wos > scopus > ieee > cnki > openalex > arxiv`). Preserve `source_records[]` (with `raw_id`), `field_provenance`, `dedup_match_rules[]`, and ALL substantive `conflicts[]` with `values_by_db` and `source_ids_by_db`.
   - Compute PRISMA-S flow (with `excluded_retracted` excluded from `included` and every DB from `database_status[]` present in `per_db_retrieved`), `unique_contribution_by_db` (all vs in-window), `overlap_matrix`, and `systematic_field_gaps` (including `citations`).
4. **Package `/app/output/result.json` & Single Non-Blocking Audit**:
   Include `case_id`, native `output_contract` fields, `status`, `cutoff_date`, `database_status[]`, `queries[]` (reproducibility log), `prisma_flow`, `coverage`, `records[]`, `conflicts[]`, `arbitration_queue[]`, `sources[]`, and `uncertainties[]`. Run ONE final check (exits `0` by default; `--strict` exits `1`):
```bash
python3 /skills/weekly-skill/scripts/multidb_audit.py verify-result \
  --result /app/output/result.json
```
   Resolve any reported `errors` in-place if needed.

## Edge Cases

- **HTTP 401/403/429/5xx or offline DBs**: Record exact `status` and `http_status` in `database_status[]`, keep `retrieved: null` and `per_db_retrieved[db]: null`, set `status: "partial"` (or `"blocked"`), and log the blind spot in `uncertainties[]` without claiming live global coverage.
- **Preprint-to-journal & retractions**: Keep peer-reviewed record as canonical (`preprint_superseded: true`); if any source marks a paper retracted, set `retracted: true`, `doc_type: "retracted"`, exclude from `included`, and log `retracted`/`title`/`abstract` conflicts.
- **Post-cutoff & field gaps**: Exclude post-cutoff records and report per-DB missing rates (including `citations`, `abstract`, `pmid`, `doi`) in `coverage.systematic_field_gaps`.
