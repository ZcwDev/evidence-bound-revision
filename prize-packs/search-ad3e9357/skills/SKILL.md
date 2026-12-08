---
name: patent-technical-literature-search
description: Reproducible patent and technical literature search with tiered facet-recall query plans, CPC/IPC Boolean sub-queries, multi-jurisdiction identifier/family reconciliation, claim-by-claim element mapping, strict prior-art date cutoffs, official legal-status verification, and non-blocking stdlib auditing.
---

# Patent & Technical Literature Search Skill

Use this skill for patent prior-art search, family reconciliation, claim-element comparison, legal-status verification, and technical literature discovery where every finding must be traceable to authorized sources and auditable by an independent reviewer.

## Runtime & Budget Contract
- **Read actual inputs**: Inspect `/input/case.json`, `task.md`, USPTO facsimiles, merged WO OCR PDFs, and papers before concluding; never infer content from filenames or metadata labels.
- **Honor `output_contract`**: Work under `/app/work`; write `/app/output/result.json` with `case_id` and every required field verbatim. Never add wrapper keys that break the case schema.
- **Budget discipline**: Respect 64 requests / 900 s / 16384 tokens. Save an honest partial `result.json` early, refine incrementally, and run the audit before finishing.
- **Truthful scope**: Never fabricate patent numbers, dates, claims, or legal status; never bypass paywalls; never issue FTO, infringement, validity, or valuation opinions.

## 1. Scope, Authorization Tiers & Tiered Facet Recall
1. Split **patent literature** (publications, grants, claims, CPC/IPC, citations) from **scientific literature** (journals, preprints, standards, DOIs/arXiv/PMIDs); use different query logic and vocabularies.
2. Log every source with `source`, `version`/`snapshot`, `query_date`, `access_tier`, `field_limits`, and `detail`: **Green** local corpus/open official APIs; **Yellow** rate-limited metadata endpoints (log truncation and lag); **Red** paywalled/login-gated (do not bypass; downgrade `status` to `partial`).
3. Decompose the invention into facets (subject, process, material, structure/thickness, performance, applicant/citation). Never AND all facets into one query: it collapses to zero when a synonym or facet is missing.
4. Build the executable plan with `query_plan.py plan`: one independent sub-query per facet and per synonym group, each carrying `jurisdictions` (US/EP/CN/WO/JP), CPC/IPC scope, and a strict date filter. Add classification-anchor, citation, and assignee tiers.
5. Merge with documented rules: union by canonical `<CC><SERIAL><KIND>` (NPL by DOI/arXiv/PMID), dedup exact duplicates, preserve distinct kind codes, fold families only after dedup, then apply the cutoff and **unique-facet** coverage ranking. Keep one canonical `facet_symbol_ownership` map under `coverage_scoring`; `query_strategy` and `coverage` only reference it. Credit rule: `coverage_count = |{facet_id : some matched sub-query for that facet has counts_toward_coverage=true}|`; a facet flag is true iff one of its sub-queries credits; a cross-facet anchor credits 0. Rank by `coverage_count` desc, then `cross_facet_symbol_count` asc, then earliest qualifying date asc; the declared order must equal `prior_art` order.
6. **Zero-hit guard**: if the all-facet AND is empty while facet sub-queries hit, discard the monolithic query, keep the tiered union, and report both counts. Zero hits from one string is not evidence of no prior art.

## 2. Identifier Normalization, Families & OCR Boundaries
1. Canonicalize IDs to `<CC><SERIAL><KIND>` (`US10123456B2`). Keep pre-grant (`A1`/`A2`), granted (`B1`/`B2`), and corrected (`C1`) publications distinct.
2. Separate `priority_date`, `filing_date`, `publication_date`, and `grant_date`; flag inversions and cross-source conflicts. A `B1`/`B2` kind code proves a grant publication, not a national validation or in-force date: keep `grant_date: null` when the corpus lacks it and explain why in `uncertainties`.
3. State `family_basis` (`simple_docdb`, `extended_inpadoc`, `observed_links_only`); note continuations/divisionals. Observed links in a finite corpus are not exhaustive families and do not imply equal claim scope.
4. For USPTO facsimiles and merged WO OCR, retain `file`, `page`, `column/line`, `claim_number`; keep document boundaries explicit and log OCR ambiguity in `uncertainties`.

## 3. Claim-by-Claim Mapping & Prior-Art Cutoff
1. Separate independent from dependent claims; anchor every scope statement to a source-located claim version (e.g. `US10123456B2 granted Claim 1, col. 12 ll. 1-18`).
2. Mark each element `disclosed`, `partial`, `not_disclosed`, or `unknown` with evidence and locator. If the substrate, process, or environment differs, use `partial`, not `disclosed` (e.g. ALD LiNbO3 on an oxide cathode does not disclose ALD LiNbO3 on a sulfide electrolyte). If a limitation (reference electrode, unit, substrate, process) is not stated in the snapshot, use `partial` or `not_verifiable_from_snapshot`, never `disclosed`.
3. Distinguish **novelty** (one reference discloses every element of an independent claim) from **inventive step** (multi-reference combination with explicit motivation and gap notes). Never claim novelty when any element is partial, missing, or unmapped.
4. **Strict cutoff**: prior art must have an effective priority/filing/publication date **strictly before** (`<`) the target priority date. Move on-or-after records to `excluded_records` with `exclusion_reason: "post_cutoff"` and `date_evidence`; keep their `matched_subqueries_before_date_exclusion` (recall hits before the cutoff filter, not pre-cutoff matches) and facet coverage. Set `date_filter_applied_at: after_merge` on every sub-query when the offline replay filters only after union; never claim per-sub-query date execution.

## 4. Legal Status, Screening & Honest Degradation
1. Assert `pending`, `granted`, `expired`, `abandoned`/`withdrawn`/`rejected` only with authoritative official registry provenance (`status_source`, `effective_date`, `query_date`, lag); never treat secondary aggregators as official.
2. If official registries are offline or outside the corpus, set `legal_status: "unknown"`, `status: "partial"`, record the gap, and never assert FTO clearance or infringement risk.
3. Keep `final_prior_art` separate from `excluded_records` with explicit reasons (`post_cutoff`, `duplicate_family_member`, `out_of_scope`, `expired_or_disqualified`, `unverifiable_ocr`).
4. End with `uncertainties` (null `grant_date` rationale, missing full claims, finite families) and a prioritized `human_review_checklist` naming what a human must verify before R&D use.

## 5. Non-Blocking Audit & Finalization
Run the bundled stdlib CLIs before finishing (exit `0` by default so they never fight the case contract; add `--strict` for CI):
```bash
python3 /skills/weekly-skill/scripts/query_plan.py plan --facets /app/work/facets.json --case /input/case.json --out /app/work/query_plan.json
python3 /skills/weekly-skill/scripts/query_plan.py merge --plan /app/work/query_plan.json --hits /app/work/hits.json --out /app/work/merged.json
python3 /skills/weekly-skill/scripts/patent_audit.py audit --result /app/output/result.json --out /app/work/audit_report.json
```
Fix every error; resolve or document every warning. Set `status: "partial"` whenever a required database, official status check, exhaustive family lookup, or OCR verification is unavailable.

## Bundled Resources
- [scripts/patent_audit.py](scripts/patent_audit.py): stdlib normalize/audit CLI for identifiers, cutoff leakage, claim coverage, legal status, and contract fidelity.
- [scripts/query_plan.py](scripts/query_plan.py): tiered facet-recall planner, plan checker, and merge/dedup CLI.
- [references/patent_methodology.md](references/patent_methodology.md): facet/sub-query matrix, kind codes, claim charts, and authorization tiers.
- [README.md](README.md) & [example/README.md](example/README.md): CLI reference and synthetic walkthrough.
