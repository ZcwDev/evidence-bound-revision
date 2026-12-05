# Evaluation Scorecard & Quality Checklist

This reference maps the Skill workflow and `scripts/patent_search_audit.py` checks to the 100-point competition rubric and domain-specific failure modes.

## Rubric Alignment (100 Points)

| Dimension | Weight | How This Skill Addresses It |
|-----------|--------|-----------------------------|
| **Actual Effectiveness (实际效果)** | 40 | Enforces exact publication/kind-code normalization (`A1` vs `B2`), date separation (`priority` vs `filing` vs `publication`), source-located claim versions, and official legal-status provenance with zero fabrication. |
| **Usage Gain (使用增益)** | 25 | Automates cross-source deduplication, conflict detection, IPC/CPC coverage verification, and screening-log auditing so the Agent avoids manual drift and repeated lookups. |
| **Innovation Gain (创新增益)** | 15 | Provides deterministic kind-code/date conflict flagging, family-basis disambiguation (`simple_docdb` vs `extended_inpadoc` vs `observed_links_only`), and automated Green/Yellow/Red source degradation enforcement. |
| **Reliability & Experience (可靠体验)** | 10 | Pure stdlib CLI with predictable JSON reports and exit codes; gracefully handles offline registries, rate limits, OCR boundaries, and missing metadata by enforcing honest `partial` status. |
| **Ecosystem Contribution (生态贡献)** | 10 | Reusable CLI, clear schemas, authorization tier guide, and synthetic end-to-end walkthrough in `example/`. |

## Domain Failure Modes Explicitly Prevented

1. **Conflating Pre-Grant (`A1`/`A2`) and Granted (`B1`/`B2`) Publications**: `dedup-patents` preserves kind codes, separates `doc_root` variants, and flags stage or kind-code mismatches.
2. **Conflating Priority, Filing, and Publication Dates**: Checks both chronological order (`priority_date <= filing_date <= publication_date`) and cross-record date disagreements.
3. **Overclaiming Patent Family Completeness or Equal Claim Scope**: Explicitly tracks `family_basis` and warns whenever `observed_links_only` is used, ensuring observed links in a finite corpus are never misrepresented as an exhaustive patent family or identical claim scope.
4. **Citing Stale Secondary Aggregators as Official Legal Status**: `verify-result` rejects `status: "completed"` whenever official legal-status registries are unavailable or any patent has `legal_status: "unknown"`.
5. **Leaking Excluded, Expired, or Irrelevant Records into Final Prior Art**: `verify-screening` cross-checks `final_prior_art` against `excluded_records`, relevance labels, active-status policy, and date cutoffs.
6. **Ignoring Merged OCR / Facsimile Boundaries**: Requires source-located locators (`file`, `page`, `column/line`, `claim_number`) and explicit uncertainty entries for OCR ambiguity.

## Pre-Delivery Checklist

- [ ] Every patent record has a canonical publication number, explicit `kind_code`, and separated dates.
- [ ] Every claim-scope statement cites a specific source-located claim version.
- [ ] `dedup-patents` has been run and all conflicts resolved or documented in `uncertainties`.
- [ ] `verify-screening` passes with 100% planned query and IPC/CPC coverage and zero excluded records in `final_prior_art`.
- [ ] `verify-result` passes with honest `status: "partial"` whenever any database or official legal-status endpoint was unavailable.
