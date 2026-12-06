# Screening & Intelligent Ranking Scorecard Reference (R2)

Standardized PRISMA-style screening taxonomy, deduplication/conflict arbitration rules, multi-criteria ranking & sensitivity protocol, and single-canonical Harbor `result.json` contract for `literature-screening-intelligent-ranking`.

---

## 1. Three-Tier Screening Taxonomy

Every candidate in the finite input snapshot MUST be assigned to exactly one bucket in `screening_decisions[]`:

| `decision` | Meaning | Allowed in `ranked_included`? | Required Audit Fields |
|---|---|---|---|
| `included` | Verifiably meets all mandatory inclusion criteria from provided metadata/abstract/text | **Yes** (100% of `included` appear once) | `id`, `decision`, `relevance_tier` (`direct`/`indirect`), `matched_criteria`, `evidence_quote`, `rationale`, `confidence` |
| `excluded` | Fails >= 1 mandatory criterion OR is a superseded/duplicate export | **Never** | `id`, `decision`, `reason_code`, `failed_criteria`, `rationale`, `duplicate_of` (required for `EXC-DUP` / `EXC-PREPRINT-SUPERSEDED`) |
| `needs_fulltext` | Borderline or unjudgeable without full text, missing abstract/metadata, or unresolved conflict | **Never** (optionally rank separately in `triage_priority`) | `id`, `decision`, `reason_code`, `missing_info`, `rationale`, `confidence` |

### Standard Exclusion Reason Codes (`EXC-*`)

| Code | Dimension | Usage |
|---|---|---|
| `EXC-POP` | Population / Research Object | Target population, organism, material system, or dataset does not match the research question. |
| `EXC-INT` | Intervention / Method | Method, model, treatment, or experimental paradigm is outside scope. |
| `EXC-OUT` | Outcome / Endpoint | Does not report or evaluate the required outcome/metric. |
| `EXC-DES` | Study Design / Publication Type | Wrong publication type (e.g., editorial, commentary, narrative review when primary empirical studies are required). |
| `EXC-TIME` | Time Window / Recency | Published outside declared date bounds. |
| `EXC-LANG` | Language Constraint | Violates explicit language scope (only when specified by case rubric). |
| `EXC-DUP` | Exact / Export Duplicate | Duplicate record of another candidate (`duplicate_of` mandatory). |
| `EXC-PREPRINT-SUPERSEDED` | Version Variant Duplicate | Preprint superseded by a peer-reviewed version in the same snapshot (`duplicate_of` mandatory). |

### Standard Full-Text / Triage Reason Codes (`NFT-*`)

| Code | Condition | Required Action |
|---|---|---|
| `NFT-NO-ABS` | Abstract missing/empty; title alone cannot confirm eligibility | Hold in `needs_fulltext`; log blocking uncertainty; `status = "partial"` |
| `NFT-AMBIG-METHOD` | Abstract omits key method, sample, or endpoint needed to judge eligibility | Hold in `needs_fulltext`; log blocking uncertainty; `status = "partial"` |
| `NFT-MISSING-META` | Required metadata (year, study type, cohort, etc.) absent | Hold in `needs_fulltext`; log blocking uncertainty; `status = "partial"` |
| `NFT-CONFLICT` | Conflicting reviewer labels or contradictory metadata unresolved by abstract | Hold in `needs_fulltext`; log blocking uncertainty; `status = "partial"` |

---

## 2. Deduplication & Conflict Arbitration Rules

1. **Duplicate Keys** (check in order): exact normalized DOI/arXiv/PMID -> normalized title + first author surname -> same-study multi-report pair (e.g., preprint vs. journal version).
2. **Canonical Selection**: Peer-reviewed formal publication > conference proceedings > preprint > incomplete stub; tie-break by metadata completeness, then smallest canonical `id`.
3. **100% Conservation**: Never drop duplicates. Place non-canonical duplicates in `screening_decisions[]` with `decision: "excluded"`, `reason_code: "EXC-DUP"` or `"EXC-PREPRINT-SUPERSEDED"`, and `duplicate_of: "<canonical_id>"`.
4. **Conflict Arbitration**: Resolve reviewer/export conflicts only with verbatim primary evidence from `/input`. Otherwise hold in `needs_fulltext` (`NFT-CONFLICT`) and log in `uncertainties[]`.

---

## 3. Multi-Criteria Ranking, No-Zero-Fill & Sensitivity Protocol

### Core Invariants
1. **Normalized Weights**: Non-negative finite numbers summing to `1.00` (tolerance `1e-4`).
2. **No Silent Zero-Fill**: Every criterion sub-score in `scores` MUST be a native JSON number (`int`/`float`) backed by evidence. Never substitute `0` or `0.0` for missing/unreported metrics; log missing signals in `uncertainties[]` and enforce `status: "partial"`.
3. **Exact Composite Score**: $\text{composite\_score} = \sum_c w_c \cdot s_c$, stored as a native number (never formatted-string math breakdowns).
4. **Deterministic Tie-Breaking Chain** (when `|score_a - score_b| <= 1e-4`):
   - Highest-weight primary relevance criterion (`desc`)
   - Methodological rigor criterion (`desc`)
   - Publication `year` (`desc`)
   - Canonical `id` (`asc`) — mandatory deterministic terminator

### Default 4-Criterion Rubric (Scale `[0, 5]`)

| Criterion Key | Default Weight | 5 (Highest) | 3 (Moderate) | 1 (Minimal) | 0 (Verified Absent) |
|---|---:|---|---|---|---|
| `question_relevance` | `0.40` | Directly answers core question (exact population, method, outcome) | Partially addresses question or secondary outcome | Tangential / background relevance only | Verified off-topic |
| `methodological_rigor` | `0.25` | Strong primary design, controls/baselines, external validation | Solid empirical design with minor limitations | Preliminary, small-scale, or weakly controlled | Verified anecdotal / no design |
| `evidence_specificity` | `0.20` | Quantitative metrics directly usable for synthesis | Mixed qualitative/quantitative findings | High-level claims without quantitative support | Verified zero empirical results |
| `recency_and_completeness` | `0.15` | Recent/seminal within target window with complete provenance | Within window with minor non-blocking gaps | Older boundary or sparse details | Verified obsolete/incomplete |

### Sensitivity & Ablation Check (`ranking_meta.sensitivity`)
Run deterministically via `screening_rank_audit.py verify-ranking --check-sensitivity`:
- **Leave-One-Criterion-Out (LOCO)**: Drop each criterion `c` with `0 < w_c < 1`, renormalize remaining weights, and recompute rank order.
- **Weight Perturbation (`±0.10`)**: Shift each criterion weight by `+0.10` and `-0.10` (clamped to `[0, 1]`), proportionally rescale remaining weights, and recompute rank order.
- Report `top1_stable`, `rank_order_stable`, `kendall_tau_min`, and `max_rank_shift`. If `top1_stable` is `false`, log a `ranking_sensitivity` uncertainty (`severity: "medium"`).

---

## 4. Single-Canonical Harbor `result.json` Contract

- **No Redundant Containers or Alias Keys**:
  - Use `screening_decisions[]` (never duplicate alongside `screening.*` or `decisions`).
  - Use top-level `ranked_included[]` and `ranking_meta` (never duplicate `ranking.ranked_included`).
  - Use canonical `id`, `decision`, `scores`, `composite_score` (never duplicate alias keys like `paper_id`, `sub_scores`, `weighted_score`, or stringified `score_breakdown`).
- **Portable `sources[]`**: Objects `{path, sha256, description}` where `path` is directory-prefixed relative POSIX (e.g. `inputs/candidates.json` — no bare filenames, no `/abs`, `C:\`, `./`, or `..`) and `sha256` is a verified 64-char lowercase hex digest.
- **Typed `uncertainties[]`**: Objects `{id, category, severity, affected_ids, description}` where `severity` is in `blocking | high | medium | low`. Every `needs_fulltext` ID MUST appear in at least one `affected_ids` array, and any blocking condition forces `status: "partial"`.
