---
name: multi-database-federated-search
description: Facet-by-facet 1:1 concept-parity cross-database query translation (PubMed, WoS, Scopus, IEEE Xplore, arXiv, Crossref, OpenAlex, Semantic Scholar, EuropePMC), recall-safe plural/wildcard discipline, canonical deduplication with full source provenance and substantive field-conflict preservation, DOI-less fuzzy arbitration, PRISMA conservation, and strict-null failure degradation.
---

# Multi-Database Federated Search & Reconciliation

Translate one unified conceptual search strategy cleanly with strict 1:1 concept parity into each target database's native syntax, normalize and deduplicate heterogeneous responses with 100% PRISMA flow conservation and field-level provenance, preserve all substantive cross-database conflicts, DOI-less fuzzy merges, and coverage/field-gap analytics transparently, and deliver `/app/output/result.json` honoring the case's native `output_contract` verbatim.

## Hard Invariants

- **Source-bound evidence & zero fabrication**: Read actual files under `/input/case.json`, `task.md`, and provided local database snapshots/responses. Never fabricate hit counts, DOIs, PMIDs, abstracts, citation metrics, or live remote coverage when offline or restricted.
- **Strict 1:1 cross-DB concept parity, zero syntax leakage & recall-safe phrasing**: Never copy-paste one raw query across heterogeneous DBs. Keep `[MeSH]`/`[tiab]`/`[dp]` in PubMed, `TITLE-ABS-KEY`/`PUBYEAR` in Scopus, `TS=`/`PY=` in WoS, `"All Metadata":` in IEEE, and `ti:`/`abs:`/`cat:` in arXiv. Every core concept/synonym present in one enabled DB query MUST have an equivalent free-text representation in ALL enabled target DBs (e.g., PubMed MUST include `"hydrogen sulfide"[tiab]` alongside any `[MeSH]` heading — never MeSH-only). Enumerate singular+plural with `OR` in PubMed (no `*` inside quotes) and use valid `*` truncation in Scopus/WoS.
- **Strict `null` on failed/offline DBs (NEVER `0` / `"0 hits"`)**: For any failed/blocked/offline DB (HTTP 401/403/429/5xx or `status != "ok"`), report `retrieved: null` and `per_db_retrieved[db]: null` — NEVER integer `0` and NEVER `"0 hits"` in prose. Set top-level `status: "partial"` (or `"blocked"` if zero DBs succeed).
- **100% PRISMA flow conservation**: Sum `per_db_retrieved` ONLY over `ok` DBs (ignoring `null` failed DBs): `sum(ok_db_retrieved) == total_retrieved` and `total_retrieved - duplicates_removed == unique_records` (plus `included + excluded + needs_fulltext == unique_records` when screening).
- **Full provenance, full substantive conflict preservation & mandatory DOI-less arbitration**: Preserve `source_dbs[]`, full `source_records[]` snapshots (including `pub_date`, `title`, `abstract`, `journal`/`venue`, `authors`, `doi`, `citations`, `retracted`), `field_provenance`, and `conflicts[]` on every canonical record. Preserve ALL substantive cross-DB conflicts in `conflicts[]` (`pub_date`, `year`, `title`, `abstract`, `retracted`, `doi`, `authors`, `journal`/`venue` with `values_by_db` and `source_ids_by_db`) — never silently drop `pub_date` or `year` mismatches. Prefer full unabbreviated journal names and full author given names over initials. Route every DOI-less Stage-2 fuzzy merge to `arbitration_queue[]` with `needs_arbitration: true` and `reason: "doi_less_fuzzy_match"`.
- **Cutoff compliance & native `output_contract` verbatim**: Enforce `cutoff_date` in queries and records; quarantine post-cutoff records; preserve every native contract field, path style (`/input/...`), and `sources[]`/`uncertainties[]` shape verbatim.

## Execution Workflow

Budget: 64 model requests / 900s. Save working files in `/app/work/`, write an honest `/app/output/result.json` early, then refine and audit.

1. **Lock Scope, Roster, Cutoff & Contract**: Read `/input/case.json`, `task.md`, and all input snapshots. Extract `case_id`, conceptual facets (`A AND B AND C`), `cutoff_date`, target database roster, per-DB access/quota constraints, and native `output_contract`.
2. **Facet-by-Facet 1:1 Concept-Parity Native Query Translation** (`/skills/weekly-skill/references/db_syntax_and_mapping.md`):
   - Decompose the research question into `conceptual_facets` with synonyms and controlled vocabulary (MeSH / Emtree / IEEE Terms).
   - Translate each facet into native DB syntax with 1:1 free-text concept parity across ALL enabled DBs (PubMed `[tiab]` + optional `[MeSH]`, Scopus `TITLE-ABS-KEY`, WoS `TS=`, OpenAlex/Semantic Scholar), balanced parentheses/quotes, uppercase Boolean operators (`AND`/`OR`/`NOT`), plural-safe phrasing/truncation, and explicit `cutoff_date` upper bounds. Save `/app/work/queries.json`.
3. **Field Standardization & Multi-Stage Deduplication**:
   - Standardize authors, venue/journal, integer `year` and `pub_date` (noting epub vs print), identifiers (`doi`, `pmid`, `pmcid`, `arxiv_id`), `abstract`, `citations`, and `doc_type`. Distinguish `missing` from `unknown`; never zero-fill missing metadata.
   - Cluster deterministically: Stage 1 exact normalized DOI/PMID/PMCID/base arXiv ID; Stage 2 fuzzy normalized title + year (±1 yr) + first-author surname (`sim >= 0.90`) — any Stage-2 merge lacking a verified shared DOI/PMID MUST emit an `arbitration_queue[]` entry (`needs_arbitration: true`, `reason: "doi_less_fuzzy_match"`, raw vs normalized title similarity, author/journal/abstract overlap); Stage 3 borderline pairs (`0.78 <= sim < 0.90` or high-title-similarity distinct DOIs) routed to `arbitration_queue[]`.
4. **Canonical Merge, Full Conflict Preservation & Coverage Analytics**:
   - Merge each cluster with peer-reviewed > preprint, preferring full unabbreviated journal names and full author given names over initials, then DB precedence (`crossref > pubmed > europepmc > wos > scopus > ieee > openalex > arxiv`), while retaining `source_dbs[]`, full `source_records[]`, `field_provenance`, `normalization_notes`, and `dedup_match_rules`.
   - Record ALL substantive cross-DB conflicts (`pub_date`, `year`, `title`, `abstract`, `retracted`, `doi`, `authors`, `journal`/`venue` with per-source values and source IDs) in `conflicts[]`, propagate `retracted: true` monotonically (`excluded_retracted`), and report `unique_contribution_by_db` (all vs in-window), pairwise `overlap_matrix`, and `systematic_field_gaps` (including `citations`) per DB.
5. **Contract-Friendly 3-Gate Automated Audit** (all three exit `0` by default; check `"ok": true` and resolve all `errors`):
```bash
python3 /skills/weekly-skill/scripts/multidb_audit.py audit-queries \
  --queries /app/work/queries.json
python3 /skills/weekly-skill/scripts/multidb_audit.py dedup \
  --input /app/work/raw_records.json --output /app/work/merged.json
python3 /skills/weekly-skill/scripts/multidb_audit.py verify-result \
  --result /app/output/result.json --queries /app/work/queries.json
```
6. **Package `/app/output/result.json`**: Include `case_id`, all native `output_contract` fields verbatim, `status`, `database_status[]`, `queries[]`, `prisma_flow`, `coverage`, canonical `records[]`, `conflicts[]`, `arbitration_queue[]`, `sources[]`, and `uncertainties[]` (documenting every failed/degraded DB with `null` counts, every arbitration pair, and systematic field gaps).

## Edge-Case Handling

- **HTTP 401/403/429/5xx, paywalled, or offline DBs**: Record exact `status` (`unauthorized`, `rate_limited`, `offline`, `failed`) and `http_status` in `database_status[]`, set `retrieved: null` and `per_db_retrieved[db]: null` (NEVER `0` or `"0 hits"`), set top-level `status: "partial"` (or `"blocked"`), and document the coverage blind spot in `uncertainties[]`.
- **Preprint-to-journal & retracted papers**: Keep the peer-reviewed record as canonical (`preprint_superseded: true`, retained preprint provenance); if any DB marks a paper retracted, set `retracted: true` and `doc_type: "retracted"` and log `retracted`, `title`, and `abstract` conflicts.
- **Post-cutoff records & systematic field gaps**: Quarantine or exclude records published after `cutoff_date` and explicitly report per-DB missing rates (e.g., arXiv missing PMIDs, Crossref missing abstracts, PubMed missing citations) in `coverage.systematic_field_gaps`.
