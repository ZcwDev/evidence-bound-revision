---
name: patent-technical-literature-search
description: Reproducible patent and technical literature search with CPC/IPC Boolean query design, multi-jurisdiction identifier/family reconciliation, claim-by-claim element mapping, strict prior-art date cutoffs, official legal-status verification, and non-blocking stdlib auditing.
---

# Patent & Technical Literature Search Skill

Use this skill for patent prior-art search, patent-family reconciliation, claim-element comparison, legal-status verification, and technical/scientific literature discovery where every finding must be traceable to authorized sources and auditable by an independent reviewer.

## Runtime & Budget Contract
- **Read actual inputs**: Inspect `/input/case.json`, `task.md`, and all attached USPTO facsimiles, merged WO OCR PDFs, and scientific papers before drawing conclusions; never infer content from filenames or metadata labels.
- **Honor `output_contract`**: Work under `/app/work` and write `/app/output/result.json` preserving `case_id` and every required `output_contract` field verbatim—never break case schemas with unsolicited wrapper keys.
- **Budget discipline**: Respect the 64-request / 900s / 16384-token budget. Save an honest partial `result.json` early, refine incrementally, and run `scripts/patent_audit.py` before finishing.
- **Strict truthfulness & scope**: Never fabricate patent numbers, dates, claim text, or legal status. Never bypass paywalls or scrape login-gated databases. Never issue freedom-to-operate (FTO), infringement, or patent-valuation legal opinions.

## 5-Step Patent & Technical Literature Workflow

### 1. Scope, Authorization Tiers & Structured Query Design
1. Separate **patent literature** (publications, grants, claims, CPC/IPC, citations) from **scientific/technical literature** (journals, preprints, standards, DOIs/arXiv/PMIDs) using distinct query logic.
2. Classify each source by authorization tier and log `source`, `version`/`snapshot`, `query_date`, `access_tier`, and `status`:
   - **Green**: Provided local corpus/facsimiles or open official APIs (query directly).
   - **Yellow**: Rate-limited or metadata-only public endpoints (log field truncation and lag).
   - **Red**: Paywalled or login-gated commercial databases (do NOT bypass; log degradation and downgrade `status` to `partial`).
3. Formulate reproducible queries combining **CPC/IPC symbols** + **synonym/Boolean expansion** + **applicant/citation filters** across target jurisdictions (**US, EP, CN, WO, JP**), recording query strings and date cutoffs.

### 2. Identifier Normalization, Families & Facsimile/OCR Boundaries
1. Canonicalize patent IDs to `<CC><SERIAL><KIND>` (e.g., `US10123456B2`, `WO2021012345A1`). Keep pre-grant (`A1`/`A2`) strictly distinct from granted (`B1`/`B2`) and corrected (`C1`) publications.
2. Separate `priority_date`, `filing_date`, `publication_date`, and `grant_date`; flag chronological inversions or cross-source date conflicts.
3. State exact `family_basis` (`simple_docdb`, `extended_inpadoc`, or `observed_links_only`) and note continuations/divisionals. Observed links in a finite corpus are **not** exhaustive families and do **not** imply equal claim scope.
4. When parsing USPTO facsimiles or merged WO OCR PDFs, retain exact locators (`file`, `page`, `column/line`, `claim_number`), keep merged-document boundaries explicit, and log OCR ambiguities in `uncertainties`.

### 3. Claim-by-Claim Element Mapping & Prior-Art Cutoff
1. Decompose target claims into **independent vs. dependent claims** and anchor every claim-scope statement to a **source-located claim version** (e.g., `US10123456B2 granted Claim 1, col. 12 ll. 1-18`).
2. Distinguish **novelty** (single reference disclosing every element of an independent claim) from **inventive step / obviousness** (multi-reference combination with explicit motivation/gap notes).
3. **Strict temporal cutoff**: A reference qualifies as prior art only if its effective filing/priority/publication date is **strictly before** the target effective priority date. Exclude and flag post-priority-date records as temporal leakage.

### 4. Legal Status Verification & Screening Hygiene
1. Distinguish `pending`, `granted`, `expired`, and `abandoned`/`withdrawn`/`rejected`. Assert a definitive status **only** with authoritative official registry provenance (`status_source`, `effective_date`, `query_date`, noting lag)—never cite secondary aggregators as official status.
2. When official legal-status registries are offline or outside the corpus, set `legal_status: "unknown"`, record the gap in `uncertainties`, and never assert FTO clearance.
3. Separate `final_prior_art` from `excluded_records` with explicit `exclusion_reason` (`post_cutoff`, `duplicate_family_member`, `out_of_scope`, `expired_or_disqualified`, `unverifiable_ocr`); never leak excluded items into `final_prior_art`.

### 5. Non-Blocking Audit & Honest Finalization
Run the bundled stdlib CLI before finishing (non-blocking by default so it never conflicts with case `output_contract`; add `--strict` to enforce exit code `1` on errors):
```bash
python3 /skills/weekly-skill/scripts/patent_audit.py normalize --records /app/work/raw_records.json --out /app/work/normalized.json
python3 /skills/weekly-skill/scripts/patent_audit.py audit --result /app/output/result.json --out /app/work/audit_report.json
```
Set `status: "partial"` whenever any required database, official legal-status check, exhaustive family lookup, or OCR verification is unavailable or incomplete.

## Bundled Resources
- [scripts/patent_audit.py](scripts/patent_audit.py): Lean Python 3.9+ stdlib CLI for normalization/dedup and contract-friendly patent auditing.
- [references/patent_methodology.md](references/patent_methodology.md): CPC/IPC query matrix, kind-code table, claim-chart guide, and authorization rules.
- [README.md](README.md) & [example/README.md](example/README.md): CLI reference and synthetic walkthrough.
