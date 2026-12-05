# Screening & Intelligent Ranking Scorecard Reference

This reference defines the standardized PRISMA-style screening reason codes, multi-criteria ranking rubric, deduplication/conflict arbitration rules, and Harbor output contract checks used by `literature-screening-intelligent-ranking`.

---

## 1. Three-Tier Screening Taxonomy

Every candidate in the finite input snapshot MUST be assigned to exactly one bucket:

| Bucket | Meaning | Allowed in `ranked_included`? | Required Audit Fields |
|---|---|---|---|
| `included` | Verifiably meets all mandatory inclusion criteria from provided metadata/abstract/text | **Yes** (100% of `included` must appear once) | `id`, `relevance_tier` (`direct` / `indirect`), `matched_criteria`, `rationale`, `evidence_quote`, `confidence` |
| `excluded` | Fails >= 1 mandatory criterion OR is a superseded/duplicate export | **Never** | `id`, `reason_code`, `failed_criteria`, `rationale`, `duplicate_of` (if duplicate) |
| `needs_fulltext` | Borderline or unjudgeable without full text, missing abstract/metadata, or unresolved reviewer conflict | **Never** (rank separately in `triage_priority` if helpful) | `id`, `reason_code`, `missing_info`, `rationale`, `confidence` |

### Standard Exclusion Reason Codes (`EXC-*`)

| Code | Criterion Dimension | Usage |
|---|---|---|
| `EXC-POP` | Population / Research Object | Target population, organism, material system, or dataset does not match the research question. |
| `EXC-INT` | Intervention / Method / Exposure | Method, model, treatment, or experimental paradigm is outside scope. |
| `EXC-OUT` | Outcome / Endpoint | Does not report or evaluate the required outcome/metric. |
| `EXC-DES` | Study Design / Publication Type | Wrong publication type (e.g., editorial, commentary, narrative review when primary empirical studies are required). |
| `EXC-TIME` | Time Window / Recency | Published outside the specified date bounds. |
| `EXC-LANG` | Language / Accessibility Constraint | Violates explicit language scope (only when specified by case rubric). |
| `EXC-DUP` | Exact / Export Duplicate | Duplicate record of another candidate in the snapshot (`duplicate_of` required). |
| `EXC-PREPRINT-SUPERSEDED` | Version Variant Duplicate | Preprint (e.g., arXiv/bioRxiv/medRxiv) superseded by a formal peer-reviewed version present in the same snapshot (`duplicate_of` required). |

### Standard Full-Text / Triage Reason Codes (`NFT-*`)

| Code | Condition | Action |
|---|---|---|
| `NFT-NO-ABS` | Abstract missing or empty; title alone cannot confirm inclusion/exclusion | Hold in `needs_fulltext`; set `result.status = "partial"` |
| `NFT-AMBIG-METHOD` | Abstract does not specify key method, sample, or endpoint needed to judge eligibility | Hold in `needs_fulltext`; set `result.status = "partial"` |
| `NFT-MISSING-META` | Required metadata (year, study type, cohort, etc.) absent from provided record | Hold in `needs_fulltext`; set `result.status = "partial"` |
| `NFT-CONFLICT` | Conflicting reviewer annotations or contradictory export metadata unresolved by abstract | Hold in `needs_fulltext`; document conflict in `uncertainties`; set `result.status = "partial"` |

---

## 2. Deduplication & Conflict Arbitration Rules

1. **Duplicate Detection Keys** (check in order):
   - Exact normalized DOI or arXiv/PMID identifier.
   - Exact normalized title (lowercased, punctuation/whitespace collapsed) + first author surname.
   - Same-study multi-report pair (e.g., preprint vs. journal article with overlapping authors, cohort, and findings).
2. **Canonical Selection Priority**:
   - Peer-reviewed formal publication > conference proceedings > preprint > incomplete stub.
   - Among equal publication tiers, prefer the record with more complete metadata/abstract; break ties by smallest canonical `id`.
3. **Conservation Guarantee**:
   - Never delete duplicate records from the screening ledger. Move non-canonical duplicates to `excluded` with `reason_code: "EXC-DUP"` or `"EXC-PREPRINT-SUPERSEDED"` and `duplicate_of: "<canonical_id>"`.
4. **Reviewer / Metadata Conflicts**:
   - If two reviewers or export sources disagree, verify against the actual abstract/text in `/input`.
   - If the text clearly resolves the factual question, record the resolution with a verbatim quote.
   - If the text is insufficient or genuinely ambiguous, route to `needs_fulltext` (`NFT-CONFLICT`) rather than guessing.

---

## 3. Transparent Multi-Criteria Ranking Rubric

Adapt criteria and weights to the specific case prompt while preserving two invariants:
1. Weights are non-negative and sum to **1.00** (tolerance `1e-4`).
2. Composite score is strictly the deterministic weighted sum: $\text{composite\_score} = \sum_c w_c \cdot s_c$.

### Default 4-Criterion Rubric (Scale `0` to `5`)

| Criterion Key | Default Weight | 5 (Highest) | 3 (Moderate) | 1 (Minimal) | 0 (Absent) |
|---|---:|---|---|---|---|
| `question_relevance` | `0.40` | Directly answers core research question (exact population, method, outcome) | Partially addresses question or secondary outcome | Tangential / background relevance only | Off-topic |
| `methodological_rigor` | `0.25` | Strong primary design, controls/baselines, clear validation & sample size | Solid empirical design with minor limitations | Preliminary, small-scale, or weakly controlled | Unverifiable / anecdotal |
| `evidence_specificity` | `0.20` | Quantitative results & metrics directly usable for synthesis | Mixed qualitative/quantitative findings | High-level claims without quantitative support | No empirical evidence |
| `recency_and_completeness` | `0.15` | Recent/seminal within target window with complete verifiable metadata | Within window with minor metadata gaps | Older boundary or sparse abstract | Missing key provenance |

### Deterministic Tie-Breaking Chain

When two included papers have equal `composite_score` within `1e-4`, break ties in strict order:
1. `scores.question_relevance` (`desc`) — highest-weight primary relevance criterion first
2. `scores.methodological_rigor` (`desc`) — stronger evidence quality second
3. `year` (`desc`) — newer publication year third
4. `id` (`asc`) — lexicographical canonical ID for 100% cross-run determinism

---

## 4. Harbor `result.json` Self-Check Checklist

- [ ] `case_id` matches `/input/case.json`.
- [ ] All original `output_contract` fields are preserved.
- [ ] `status` is `"partial"` whenever `needs_fulltext` is non-empty or missing abstracts/full-text/unresolved conflicts block final inclusion decisions.
- [ ] `sources` lists actual inspected input files/record locators (never fabricated).
- [ ] `uncertainties` explicitly lists all missing abstracts, missing metadata, duplicate clusters, unresolved conflicts, and finite-snapshot limitations.
- [ ] `screening_rank_audit.py verify-screening`, `verify-ranking`, and `verify-result` all exit `0` with `"ok": true`.
