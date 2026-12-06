# Evaluation Scorecard & Quality Checklist

This reference maps the Skill workflow and `scripts/patent_search_audit.py` checks to the 100-point competition rubric and domain-specific failure modes.

## Rubric Alignment (100 Points)

| Dimension | Weight | How This Skill Addresses It |
|-----------|--------|-----------------------------|
| **Actual Effectiveness (实际效果)** | 40 | Enforces exact publication/kind-code normalization (`A1` vs `B2`), date separation (`priority`/`filing`/`publication`/`grant`), preserved `title`/`cpc`/`ipc`/`filing_date` across `families[].members` and `final_prior_art`, and official legal-status provenance with zero fabrication. |
| **Usage Gain (使用增益)** | 25 | Automates cross-source deduplication, conflict detection, quantitative `query_coverage` (`completed_count`, `required_count`, `coverage_ratio`, `complete`), and screening-log auditing so the Agent avoids manual drift and repeated lookups. |
| **Innovation Gain (创新增益)** | 15 | Provides deterministic kind-code/date conflict flagging, family-basis disambiguation (`simple_docdb` vs `extended_inpadoc` vs `observed_links_only`), structured typed `uncertainties`, and portable SHA-256 source digest verification. |
| **Reliability & Experience (可靠体验)** | 10 | Pure stdlib CLI with predictable JSON reports and exit codes; rejects plain-string uncertainties, duplicate alias keys, and ungrounded `access_tier` labels; enforces honest `partial` status when registries or queries degrade. |
| **Ecosystem Contribution (生态贡献)** | 10 | Reusable CLI, strict schema contracts, portable relative provenance, and synthetic end-to-end walkthrough in `example/`. |

## Domain Failure Modes Explicitly Prevented

1. **Conflating Pre-Grant (`A1`/`A2`) and Granted (`B1`/`B2`) Publications**: `dedup-patents` preserves kind codes, separates `doc_root` variants, and flags stage or kind-code mismatches.
2. **Conflating Priority, Filing, and Publication Dates**: Checks both chronological order (`priority_date <= filing_date <= publication_date`) and cross-record date disagreements.
3. **Dropping Metadata or Emitting Duplicate Alias Keys**: `verify-result` and `verify-screening` require `title`, `cpc`/`ipc`, and `filing_date` in both `families[].members` and `final_prior_art`, and reject duplicate alias keys (`record_id` vs `rid`, `canonical_publication_number` vs `publication_number`).
4. **Overclaiming Patent Family Completeness or Equal Claim Scope**: Explicitly tracks `family_basis` and warns whenever `observed_links_only` is used.
5. **Unstructured Uncertainties or Dishonest Completion**: `verify-result` rejects plain-string uncertainties, requires `{id, category, severity, affected_ids, description}`, requires quantitative `query_coverage`, and rejects `status: "completed"` whenever sources, queries, or official legal-status checks are incomplete.
6. **Ungrounded Access Tiers or Non-Portable Source Paths**: Rejects invented `access_tier` (`green`/`yellow`) labels not present in inputs, rejects absolute host paths, and requires portable relative `path` plus 64-hex `sha256` digests for accessed sources.

## Pre-Delivery Checklist

- [ ] Every patent record has one canonical `record_id` and `publication_number` (no duplicate alias keys), explicit `kind_code`, and separated dates.
- [ ] Both `families[].members` and `final_prior_art` preserve `title`, `cpc`/`ipc`, and `filing_date`.
- [ ] Every accessed source in `sources[]` uses a portable relative `path`, a 64-hex `sha256` digest, and no ungrounded `access_tier` label.
- [ ] `query_coverage` includes consistent `completed_count`, `required_count`, `coverage_ratio`, and `complete`.
- [ ] `uncertainties` contains structured objects `{id, category, severity, affected_ids, description}` (zero plain strings).
- [ ] `dedup-patents`, `verify-screening`, and `verify-result` all pass with honest `status: "partial"` whenever any database, query, or official legal-status check is unavailable.
