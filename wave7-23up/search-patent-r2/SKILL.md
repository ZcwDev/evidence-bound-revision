---
name: patent-technical-literature-search
description: Reproducible patent and technical literature search, publication/family deduplication, IPC/CPC and claim-element alignment, legal-status verification, screening audit, structured uncertainty reporting, and portable SHA-256 provenance under authorized source boundaries.
---

# Patent & Technical Literature Search Skill

Use this skill for patent prior-art search, patent-family reconciliation, legal-status verification, and technical/scientific literature discovery where every finding must be traceable to authorized sources and auditable by an independent reviewer.

## Runtime & Budget Contract

- **Inputs**: Read actual files in `/input/case.json`, `task.md`, and all attached patent facsimiles, PDFs, or text records. Never assume document content from filenames or metadata labels alone.
- **Workspace & Outputs**: Perform intermediate work under `/app/work`. Write `/app/output/result.json` with `case_id`, all required `output_contract` fields, `status`, `sources`, `query_coverage`, `uncertainties`, and screening/change records.
- **Budget discipline**: Respect the 64-request / 900-second / 16384-token budget. Save an honest partial `result.json` early, refine incrementally, and run `scripts/patent_search_audit.py` before finishing.
- **No fabrication / no unauthorized bypass**: Never invent publication numbers, claim text, dates, legal status, or ungrounded `access_tier` (`green`/`yellow`) labels absent from inputs. Never bypass paywalls, scrape login-gated commercial databases, or offer legal/FTO opinions.

## 5-Step Workflow

### 1. Define Scope & Portable Source Provenance
1. Separate **patent literature** (publication/application/grant records, claims, IPC/CPC codes, citations) from **scientific/technical literature** (journal articles, preprints, standards, DOIs/arXiv/PMIDs).
2. Record every queried or unavailable source with `source`, `status` (`ok`, `offline`, `timeout`, `rate_limited`, `paywalled`, `unavailable`), and `query_date` (or `null` if absent in input). Do **not** attach ungrounded `access_tier` labels unless explicitly provided in inputs.
3. For every accessed local/input source, record a **portable relative `path`** (no leading `/`, `~`, or `..`) and its **64-character lowercase hex `sha256`** digest.

### 2. Normalize Identifiers, Families & Preserved Metadata
1. **Publication vs. kind code**: Canonicalize patent numbers to `<CC><SERIAL><KIND>` (e.g., `US10123456B2`, `WO2021012345A1`). Keep pre-grant (`A1`/`A2`) distinct from granted (`B1`/`B2`) and corrected (`C1`) publications.
2. **No duplicate alias keys**: Use one canonical key per identifier (`record_id`, `publication_number`) across `families[].members`, `final_prior_art`, and `excluded_records`; never emit duplicate aliases (`rid` alongside `record_id`, or `canonical_publication_number` alongside `publication_number`).
3. **Metadata preservation & family basis**: Preserve `title`, `cpc`/`ipc`, and `filing_date` inside **both** `families[].members` and `final_prior_art`. State `family_basis` (`simple_docdb`, `extended_inpadoc`, or `observed_links_only`); observed corpus links are never exhaustive families or equal claim scope.
4. **Date & OCR boundaries**: Keep `priority_date`, `filing_date`, `publication_date`, and `grant_date` separate; flag inversions or cross-record conflicts. Preserve exact source locators (`file`, `page`, `column/line`, `claim_number`) and merged-OCR boundaries.

### 3. Align Queries, IPC/CPC Codes & Quantitative Coverage
1. Construct reproducible patent and literature queries with explicit keywords, Boolean logic, IPC/CPC symbols, applicant filters, and date cutoffs.
2. Anchor claim comparisons to a **source-located claim version** and map retained prior art to specific claim elements with verbatim or tightly localized evidence.
3. Always emit quantitative `query_coverage` with numeric `completed_count`, `required_count`, `coverage_ratio`, and boolean `complete` (consistent with `completed_count / required_count`).

### 4. Screen, Exclude & Verify Legal Status
1. Separate `final_prior_art` from `excluded_records`, recording an explicit `exclusion_reason` for every excluded item (`duplicate_family_member`, `out_of_scope`, `post_cutoff`, `expired_or_withdrawn`, `unverifiable_ocr`). Never leak excluded or irrelevant items into `final_prior_art`.
2. **Legal status rule**: Assert `granted`, `expired`, `withdrawn`, `rejected`, or `pending` only with an authoritative official registry (`effective_date`, `status_source`, `query_date`). When official registries are offline or timed out, set `legal_status: "unknown"`.

### 5. Emit Structured Uncertainties & Run Audit CLI
1. **Typed uncertainties only**: Every entry in `uncertainties` MUST be a structured object `{id, category, severity, affected_ids, description}` (`severity` in `low|medium|high|critical`); plain string uncertainties are rejected.
2. **Honest status rule**: Set `status: "partial"` whenever any required source, query (`query_coverage.complete == false`), exhaustive family check, or official legal-status verification is unavailable or incomplete.
3. Run `scripts/patent_search_audit.py` before finalizing `/app/output/result.json`:

```bash
python3 scripts/patent_search_audit.py dedup-patents --records /app/work/raw_records.json --out /app/work/dedup_report.json
python3 scripts/patent_search_audit.py verify-screening --plan /app/work/search_plan.json --results /app/work/screening_results.json --out /app/work/screening_audit.json
python3 scripts/patent_search_audit.py verify-result --result /app/output/result.json --out /app/work/result_audit.json
```

## Bundled Resources
- [scripts/patent_search_audit.py](scripts/patent_search_audit.py): Deterministic Python 3 stdlib CLI for deduplication, screening coverage, and final `result.json` auditing.
- [references/scorecard.md](references/scorecard.md): Evaluation rubric alignment and pre-delivery quality checklist.
- [README.md](README.md): CLI reference, schemas, and troubleshooting.
- [example/README.md](example/README.md): Clearly labeled synthetic walkthrough.
