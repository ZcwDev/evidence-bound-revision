# Multi-Database Federated Search Skill (`multi-database-federated-search`)

A reusable, deterministic Skill for cross-database academic literature search orchestration, 1:1 concept-parity recall-safe native query translation, canonical field standardization with full-name preference, explainable multi-stage deduplication with mandatory DOI-less fuzzy arbitration, full substantive field-conflict preservation (`pub_date`, `year`, `title`, `abstract`, `retracted`, `doi`, `authors`, `journal`/`venue`), PRISMA flow conservation, and strict-null failure degradation.

## Package Structure

- `SKILL.md` — Core execution contract and 6-step workflow for Agents.
- `references/db_syntax_and_mapping.md` — Cross-database syntax translation matrix (PubMed, WoS, Scopus, IEEE Xplore, arXiv, Crossref, OpenAlex, EuropePMC), plural/wildcard recall-safety guide, canonical field mapping table, dedup/merge precedence rules, and strict-null failure degradation taxonomy.
- `scripts/multidb_audit.py` — Pure Python 3.9+ stdlib CLI (`audit-queries`, `dedup`, `verify-result`), non-blocking by default (`exit 0` with structured JSON `errors`/`warnings`; `--strict` exits `1`).
- `example/` — Minimal illustrative input/output bundle (`sample_queries.json`, `sample_raw_records.json`, `sample_result.json`, `README.md`).

## Requirements & Installation

- **Runtime**: Python 3.9+ (standard library only; zero external dependencies).
- **Quotas & Authorization**: Does not bypass paywalls, API keys, or rate limits. When a target database returns HTTP 401/403/429/5xx or is offline/unavailable, the workflow records `retrieved: null` (never `0` or `"0 hits"`) and sets `status: "partial"` (or `"blocked"`).

## Quickstart & Self-Check

```bash
# 1. Audit native per-DB queries for syntax leakage, Boolean balance, plural/wildcard recall safety, and cutoff compliance
python3 /skills/weekly-skill/scripts/multidb_audit.py audit-queries \
  --queries /skills/weekly-skill/example/sample_queries.json

# 2. Run deterministic multi-stage deduplication, full-name merge, DOI-less fuzzy arbitration, and PRISMA accounting
python3 /skills/weekly-skill/scripts/multidb_audit.py dedup \
  --input /skills/weekly-skill/example/sample_raw_records.json \
  --output /tmp/merged.json --cutoff 2025-12-31

# 3. Verify final result.json against PRISMA, provenance, conflicts, arbitration, IDs, cutoff, and strict-null status
python3 /skills/weekly-skill/scripts/multidb_audit.py verify-result \
  --result /skills/weekly-skill/example/sample_result.json \
  --queries /skills/weekly-skill/example/sample_queries.json
```

Pass `--strict` to any command in CI or automated tests to return exit code `1` when hard errors are detected.

## Scope & Limitations

- Designed for multi-database query orchestration, field normalization, deduplication, provenance preservation, and coverage/gap reporting across both live-exported and source-bound local snapshots.
- Does not bypass service restrictions, perform single-DB full-text PDF reading, or fabricate missing database counts or remote coverage.
