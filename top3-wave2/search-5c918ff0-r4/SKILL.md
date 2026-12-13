---
name: multi-database-federated-search
description: Fast 1-pass cross-database federated search with 1:1 concept-parity query translation, full substantive conflict preservation, explicit PRISMA retraction exclusion, citations field-gap analytics, DOI-less fuzzy arbitration, and strict-null failure degradation.
---

# Multi-Database Federated Search & Reconciliation

Translate one unified conceptual strategy with strict 1:1 concept parity into each target database's native syntax, normalize and deduplicate heterogeneous responses with 100% PRISMA flow conservation and full provenance, preserve all substantive cross-DB conflicts and field-gap analytics, and deliver `/app/output/result.json` honoring the case's native `output_contract` verbatim.

## Hard Invariants

- **Source-bound evidence & zero fabrication**: Read actual files under `/input/case.json`, `task.md`, and provided local database snapshots. Never fabricate hit counts, DOIs, PMIDs, abstracts, citation metrics, or remote coverage.
- **1:1 Cross-DB Concept Parity & zero syntax leakage**: Never copy-paste one raw query across heterogeneous DBs. Keep `[MeSH]`/`[tiab]`/`[dp]` in PubMed, `TITLE-ABS-KEY`/`PUBYEAR` in Scopus, `TS=`/`PY=` in WoS, `"All Metadata":` in IEEE, and `ti:`/`abs:`/`cat:` in arXiv. Every free-text concept term MUST appear equivalently across ALL enabled DBs (e.g., always include `"hydrogen sulfide"[tiab]` alongside additive `"Hydrogen Sulfide"[MeSH]` in PubMed — never MeSH-only). Avoid over-broad standalone MeSH terms or `batter*` wildcards; enumerate singular+plural with `OR` in PubMed (no `*` inside quotes) and use precision-safe truncation in Scopus/WoS.
- **Strict `null` on HTTP 401/403/429/5xx or offline DBs (NEVER `0`)**: Report `retrieved: null` and `per_db_retrieved[db]: null` — NEVER integer `0` and NEVER `"0 hits"` in prose. Set top-level `status: "partial"` (or `"blocked"` if zero DBs succeed).
- **100% PRISMA conservation & explicit retraction exclusion**: Sum `per_db_retrieved` ONLY over `ok` DBs (`sum(ok) == total_retrieved`; `total_retrieved - duplicates_removed == unique_records`; `included + excluded + needs_fulltext == unique_records`). Propagate `retracted: true` monotonically from any source (`doc_type: "retracted"`) and explicitly exclude retracted records from `included` (`excluded_retracted`).
- **Full substantive conflict preservation & DOI-less arbitration**: Retain full raw source snapshots in `source_records[]` (`pub_date`, `year`, `title`, `abstract`, `journal`, `authors`, `doi`, `citations`, `retracted`), `source_dbs[]`, and `field_provenance`. Preserve ALL cross-DB conflicts in `conflicts[]` (`pub_date`, `year`, `title`, `abstract`, `retracted`, `doi`, `authors`, `journal`) with `values_by_db` and `source_ids_by_db`. Prefer full journal/author names over initials. Route every DOI-less Stage-2 fuzzy merge to `arbitration_queue[]` (`needs_arbitration: true`, `reason: "doi_less_fuzzy_match"`).
- **Cutoff compliance, `citations` gaps & native `output_contract`**: Enforce `cutoff_date` in queries and quarantine post-cutoff records; include `citations` in `coverage.systematic_field_gaps`; preserve every native contract field and `/input/...` path verbatim.

## Fast 1-Pass Workflow

Write `/app/output/result.json` cleanly in one pass, then run ONE single non-blocking verification check at the end (no redundant multi-gate CLI loops):

1. **Scope, Roster & Contract**: Read `/input/case.json`, `task.md`, and all input snapshots; lock `case_id`, conceptual facets, `cutoff_date`, enabled/failed DB roster, and native `output_contract`.
2. **1:1 Concept-Parity Native Queries** (`/skills/weekly-skill/references/db_syntax_and_mapping.md`): Translate each facet into native DB syntax with 1:1 free-text parity across all enabled DBs, additive-only `[MeSH]` paired with `[tiab]`, no over-broad wildcards (`batter*`), balanced parentheses/quotes, uppercase Boolean operators, and `cutoff_date` upper bounds.
3. **Standardize, Deduplicate & Merge**:
   - Standardize authors, venue/journal, integer `year`, `pub_date`, IDs (`doi`, `pmid`, `pmcid`, `arxiv_id`), `abstract`, `citations`, and `doc_type` (never zero-fill missing metadata).
   - Deduplicate deterministically: Stage 1 exact normalized DOI/PMID/PMCID/base arXiv ID; Stage 2 fuzzy normalized title + year (±1 yr) + first-author surname (`sim >= 0.90`, mandatory `arbitration_queue[]` if DOI-less); Stage 3 borderline pairs (`0.78 <= sim < 0.90` or distinct DOIs) to `arbitration_queue[]`.
   - Merge with peer-reviewed > preprint, full journal/author names > initials, then DB precedence (`crossref > pubmed > europepmc > wos > scopus > ieee > openalex > arxiv`). Preserve `source_records[]` and ALL substantive `conflicts[]` with `values_by_db` and `source_ids_by_db`.
   - Compute PRISMA flow (with `excluded_retracted` excluded from `included`), `unique_contribution_by_db` (all vs in-window), `overlap_matrix`, and `systematic_field_gaps` (including `citations`).
4. **Package `/app/output/result.json` & Single Non-Blocking Audit**:
   Include `case_id`, native `output_contract` fields, `status`, `database_status[]`, `queries[]`, `prisma_flow`, `coverage`, `records[]`, `conflicts[]`, `arbitration_queue[]`, `sources[]`, and `uncertainties[]`. Run ONE final check (exits `0` by default; `--strict` exits `1`):
```bash
python3 /skills/weekly-skill/scripts/multidb_audit.py verify-result \
  --result /app/output/result.json
```
   Resolve any reported `errors` in-place if needed.

## Edge Cases

- **HTTP 401/403/429/5xx or offline DBs**: Record exact `status` and `http_status` in `database_status[]`, keep `retrieved: null` and `per_db_retrieved[db]: null`, set `status: "partial"` (or `"blocked"`), and log the blind spot in `uncertainties[]`.
- **Preprint-to-journal & retractions**: Keep peer-reviewed record as canonical (`preprint_superseded: true`); if any source marks a paper retracted, set `retracted: true`, `doc_type: "retracted"`, exclude from `included`, and log `retracted`/`title`/`abstract` conflicts.
- **Post-cutoff & field gaps**: Exclude post-cutoff records and report per-DB missing rates (including `citations`, `abstract`, `pmid`, `doi`) in `coverage.systematic_field_gaps`.
