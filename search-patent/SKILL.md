---
name: patent-technical-literature-search
description: Reproducible patent and technical literature search, publication/family deduplication, IPC/CPC and claim-element alignment, legal-status verification, screening audit, and honest partial-status reporting under authorized source boundaries.
---

# Patent & Technical Literature Search Skill

Use this skill for patent prior-art search, patent-family reconciliation, legal-status verification, and technical/scientific literature discovery where every finding must be traceable to authorized sources and auditable by an independent reviewer.

## Runtime & Budget Contract

- **Inputs**: Read actual files in `/input/case.json`, `task.md`, and all attached patent facsimiles, PDFs, or text records. Never assume document content from filenames or metadata labels alone.
- **Workspace & Outputs**: Perform intermediate work under `/app/work`. Write final deliverables—including `/app/output/result.json` containing `case_id`, all required `output_contract` fields, `status`, `sources`, `uncertainties`, and screening/change records—under `/app/output`.
- **Budget discipline**: Respect the 64-request / 900-second / 16384-token budget. Save an honest partial `result.json` early, then refine incrementally and run `scripts/patent_search_audit.py` before finishing.
- **No fabrication / no unauthorized bypass**: Never invent publication numbers, claim text, dates, or legal status. Never bypass paywalls, scrape login-gated commercial databases, upload restricted data, or present secondary aggregator snippets as official registry records. Do not provide legal opinions, infringement rulings, FTO conclusions, or patent valuations.

## 5-Step Workflow

### 1. Define Scope & Source Authorization Boundaries
1. Separate **patent literature** (publication/application/grant records, claims, IPC/CPC codes, citations) from **scientific/technical literature** (journal articles, preprints, standards, DOIs/arXiv/PMIDs).
2. Classify every source by access tier before querying:
   - **Green**: Provided local corpus/facsimiles or open official/public APIs with clear reuse terms.
   - **Yellow**: Rate-limited or metadata-only public endpoints (record snapshot date and field limits).
   - **Red**: Login-gated, paywalled, or enterprise-restricted databases (do NOT bypass; log degradation and downgrade status).
3. Record `source`, `version`/`snapshot`, `query_date`, `access_tier`, and `access_status` for every queried or unavailable source.

### 2. Normalize Identifiers, Families & Dates
1. **Publication vs. family**: Canonicalize patent numbers to `<CC><SERIAL><KIND>` (e.g., `US10123456B2`, `WO2021012345A1`). Always distinguish:
   - **Document root / kind code**: Pre-grant publications (`A1`, `A2`) vs. granted patents (`B1`, `B2`) vs. corrected/reexamined (`C1`). Never conflate an `A1` application publication with a `B2` granted patent.
   - **Patent family**: State the exact family basis (`simple_docdb`, `extended_inpadoc`, or `observed_links_only`). Observed priority/citation links inside a finite corpus are **not** an exhaustive patent family and do **not** imply equal claim scope across members.
2. **Date separation**: Keep `priority_date`, `filing_date`, `publication_date`, and `grant_date` strictly separate. Flag chronological inversions (`filing_date < priority_date` or `publication_date < filing_date`) or cross-record date conflicts.
3. **OCR & facsimile boundaries**: When reading USPTO facsimiles or merged WO OCR PDFs, preserve exact source locators (`file`, `page`, `column/line` or `claim_number`), keep merged-document boundaries explicit, and log OCR ambiguities in `uncertainties`.

### 3. Align Queries, IPC/CPC Codes & Claim Elements
1. Construct reproducible queries with explicit keywords, Boolean logic, IPC/CPC symbols, applicant/assignee filters, and date cutoffs. Keep patent query logic distinct from technical literature query logic.
2. Anchor every technical comparison or claim-scope description to a **source-located claim version** (e.g., `"US10123456B2 granted Claim 1, col. 12 ll. 1-18"` vs. `"WO2021012345A1 published Claim 1"`).
3. Map each retained prior-art candidate to specific claim elements or research sub-questions with verbatim or tightly localized evidence.

### 4. Screen, Exclude & Verify Legal Status
1. Maintain a complete screening log separating `final_prior_art` from `excluded_records`. Record an explicit `exclusion_reason` for every excluded item (`duplicate_family_member`, `out_of_scope`, `post_cutoff`, `expired_or_withdrawn`, `unverifiable_ocr`, etc.).
2. Never allow an excluded, irrelevant, or policy-disqualified record into `final_prior_art`.
3. **Legal status rule**: Report `granted`, `expired`, `withdrawn`, `rejected`, or `pending` only when verified against an authoritative official registry with `effective_date`, `status_source`, and `query_date` (noting registry lag). If live official legal-status registries are offline, rate-limited, or outside the provided corpus, set `legal_status: "unknown"` and record the limitation in `uncertainties`.

### 5. Audit & Emit Honest Result
Run the bundled stdlib auditor (`scripts/patent_search_audit.py`) before finalizing `/app/output/result.json`:

```bash
python3 scripts/patent_search_audit.py dedup-patents --records /app/work/raw_records.json --out /app/work/dedup_report.json
python3 scripts/patent_search_audit.py verify-screening --plan /app/work/search_plan.json --results /app/work/screening_results.json --out /app/work/screening_audit.json
python3 scripts/patent_search_audit.py verify-result --result /app/output/result.json --out /app/work/result_audit.json
```

**Honest status rule**: Set `status: "partial"` whenever any required patent database, official legal-status check, exhaustive family lookup, or OCR verification is unavailable, rate-limited, or incomplete. Only use `status: "completed"` when all scoped sources and legal-status checks succeeded with zero unresolved blockers.

## Bundled Resources
- [scripts/patent_search_audit.py](scripts/patent_search_audit.py): Deterministic Python 3 stdlib CLI for patent/literature deduplication, screening verification, and final `result.json` auditing.
- [references/scorecard.md](references/scorecard.md): Evaluation rubric alignment and pre-delivery quality checklist.
- [README.md](README.md): CLI reference, schemas, and troubleshooting.
- [example/README.md](example/README.md): Clearly labeled synthetic walkthrough.
