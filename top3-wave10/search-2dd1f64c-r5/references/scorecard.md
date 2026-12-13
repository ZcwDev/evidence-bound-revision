# Screening & Intelligent Ranking Scorecard Reference (R5)

Standardized PICO-traceable literature screening taxonomy, PRISMA conservation & triage queue, deduplication & conflict arbitration rules, citation/recency-bias guard, study-design-calibrated multi-criteria ranking rubric, LOCO/perturbation rank-reversal diagnosis, and native-contract-first Harbor packaging.

---

## 1. PICO / Eligibility Rule Traceability & Three-Tier Screening

Before screening, decompose the research question into explicit PICO/eligibility rules (`P`: Population/Object, `I`: Intervention/Method, `C`: Comparator/Baseline, `O`: Outcome/Endpoint, `D`: Study Design, `T`: Time Window). Assign every candidate in the finite snapshot to **exactly one** bucket:

| `decision` | Meaning | In `ranked_included`? | Required Audit Fields |
|---|---|---|---|
| `included` | Verifiably meets all mandatory PICO/eligibility criteria from actual provided text | **Yes** (100% appear once) | `id`, `decision`, `relevance_tier` (`direct`/`indirect`), `matched_criteria`, verbatim `evidence_quote`, `rationale`, `confidence` |
| `excluded` | Fails >= 1 mandatory criterion OR is a duplicate/superseded version | **Never** | `id`, `decision`, `reason_code` (`EXC-*`), `failed_criteria`, verbatim `evidence_quote`, `rationale`, `duplicate_of` (required for `EXC-DUP` / `EXC-PREPRINT-SUPERSEDED`) |
| `needs_fulltext` | Unjudgeable without full text, missing abstract/metadata, or unresolved conflict | **Never** (optionally rank separately in `triage_priority`) | `id`, `decision`, `reason_code` (`NFT-*`), `missing_info`, verbatim `evidence_quote` (or `null` if abstract absent), `rationale`, `confidence` |

### Standard Exclusion Reason Codes (`EXC-*`)

| Code | PICO / Dimension | Usage & Required Evidence |
|---|---|---|
| `EXC-POP` | Population / Object (`P`) | Target population, organism, material system, or dataset mismatches scope; quote the actual population from abstract/title. |
| `EXC-INT` | Intervention / Method (`I`) | Model, treatment, or experimental paradigm outside scope; quote the reported method. |
| `EXC-COMP` | Comparator / Baseline (`C`) | Fails mandatory comparator/control requirement; quote the missing/mismatched control design. |
| `EXC-OUT` | Outcome / Endpoint (`O`) | Does not report or evaluate the required endpoint/metric; quote the reported endpoints. |
| `EXC-DES` | Study Design (`D`) | Wrong publication/study type (e.g., editorial, narrative review, commentary when primary empirical studies are required); quote design/type. |
| `EXC-TIME` | Time Window (`T`) | Published outside declared date bounds; cite actual publication year. |
| `EXC-LANG` | Language Constraint | Violates explicit language scope (only when specified by case rubric). |
| `EXC-DUP` | Exact / Export Duplicate | Duplicate export of another candidate (`duplicate_of` mandatory; must point to canonical record, no chains). |
| `EXC-PREPRINT-SUPERSEDED` | Version Variant Duplicate | Preprint superseded by a peer-reviewed version in the same snapshot (`duplicate_of` mandatory). |

### Standard Full-Text / Triage Reason Codes (`NFT-*`)

| Code | Condition | Required Action |
|---|---|---|
| `NFT-NO-ABS` | Abstract missing/empty; title alone cannot confirm eligibility | Hold in `needs_fulltext`; log in `uncertainties[]`; `status = "partial"` |
| `NFT-AMBIG-METHOD` | Abstract omits key method, sample, or endpoint needed to judge eligibility | Quote ambiguous passage; hold in `needs_fulltext`; `status = "partial"` |
| `NFT-MISSING-META` | Required metadata (year, study design, cohort, etc.) absent | Hold in `needs_fulltext`; log exact missing fields; `status = "partial"` |
| `NFT-CONFLICT` | Conflicting reviewer labels or contradictory metadata unresolved by primary text | Quote conflicting evidence; escalate to `needs_fulltext`; `status = "partial"` |

### PRISMA-Style Conservation Ledger (`prisma_summary`) & Actionable Triage Queue (`triage_priority[]`)

- **Exact Conservation**: Emit `prisma_summary` verifying `total_candidates = included + excluded + needs_fulltext` and `unique_after_dedup = total_candidates - duplicates_removed`, plus `triage_rate = needs_fulltext / total_candidates`, `exclusion_by_code`, and `triage_by_code`.
- **Actionable Triage Queue (`triage_priority[]`)**: Whenever `needs_fulltext` is non-empty, emit an ordered `triage_priority[]` list (strictly isolated from `ranked_included[]`) containing `{priority, id, reason_code, action_needed}` so human reviewers resolve high-impact conflicts (`NFT-CONFLICT`) and high-relevance missing-abstract papers (`NFT-NO-ABS`) first.

---

## 2. Deduplication & Conflict Arbitration Rules

1. **Duplicate Matching Order**: Exact normalized DOI/arXiv/PMID -> normalized title + first author surname -> same-study multi-report pair (preprint vs. formal journal version).
2. **Canonical Record Selection**: Peer-reviewed journal publication > conference proceedings > preprint > incomplete export stub; tie-break by metadata completeness, then smallest canonical `id`.
3. **100% Conservation (Zero Drops)**: Never delete duplicates. Place non-canonical duplicates in `excluded` (`EXC-DUP` or `EXC-PREPRINT-SUPERSEDED`) with `duplicate_of` pointing directly to the canonical record, and record the cluster in `dedup_clusters[]`.
4. **Conflict Arbitration**: When input fixtures include conflicting reviewer opinions or duplicate export metadata, arbitrate strictly using verbatim primary abstract/metadata evidence from `/input`. If primary text definitively settles the conflict, document the arbitration rationale + quote; if insufficient, hold in `needs_fulltext` (`NFT-CONFLICT`) and never fabricate human consensus.

---

## 3. Calibrated Multi-Criteria Ranking Rubric & Study Design Hierarchy

### Core Invariants & Citation/Recency-Bias Guard
1. **Normalized Weights**: Non-negative finite numbers summing to `1.00` (tolerance `1e-4`). Adapt criteria and scale (`[0.0, 1.0]` or `[0, 5]` or native case scale) to the case's `output_contract`.
2. **Citation-Bias & Recency-Bias Fairness Guard**:
   - Cap combined recency/citation weights at `<= 0.20` (hard error above `0.35` or if equal to / exceeding primary relevance/rigor weight) so seminal foundational works are not buried by newer papers and recent high-rigor papers are not buried by raw citation counts.
   - Use age-normalized impact or seminal-authority + provenance-completeness anchors rather than raw citation counts.
   - Never place `year` or `citations` as tie-breaker #1 ahead of `question_relevance` or `methodological_rigor`.
   - **Lexical-Trap & Study-Type Guard**: Judge PICO match from abstract/methods rather than title keyword overlap; exclude secondary reviews (`EXC-DES`) when primary empirical studies are required.
3. **No Silent Zero-Fill & Zero Fabricated Metadata**: Every sub-score MUST be a native JSON number (`int`/`float`) backed by evidence. Never substitute `0` or `0.0` for missing/unreported metrics, and never invent publication years or abstract quotes when absent; log missing signals in `uncertainties[]` and enforce `status: "partial"`.
4. **Exact Composite Score**: $\text{composite\_score} = \sum_c w_c \cdot s_c$, stored as a native number (never formatted-string math breakdowns).
5. **Deterministic Tie-Breaking Chain** (when `|score_a - score_b| <= 1e-4`):
   - Highest-weight primary relevance criterion (`desc`)
   - `methodological_rigor` (`desc`)
   - Publication `year` (`desc`)
   - Canonical `id` (`asc`) — mandatory deterministic terminator

### Study Design Hierarchy & Sample-Size / Risk-of-Bias (RoB) Calibration for `methodological_rigor`

| Evidence Tier | `[0.0, 1.0]` Anchor | `[0, 5]` Anchor | Study Design & Validation Standard |
|---|---:|---:|---|
| **Tier 1 (Highest)** | `0.90–1.00` | `4.5–5.0` | Systematic review / meta-analysis OR multi-center RCT / prospective externally validated cohort with low RoB and adequate sample size |
| **Tier 2 (Strong)** | `0.70–0.89` | `3.5–4.4` | Single-center RCT, prospective cohort, or well-controlled retrospective/benchmark study with explicit comparator/baseline and moderate-to-large `n` |
| **Tier 3 (Moderate)** | `0.50–0.69` | `2.5–3.4` | Retrospective observational study, secondary analysis, or small-sample empirical study with moderate RoB or partial controls |
| **Tier 4 (Weak)** | `0.25–0.49` | `1.2–2.4` | Case series, case report, pilot/preliminary study, or high-RoB observational report without strong comparator |
| **Tier 5 (Minimal)** | `0.05–0.24` | `0.2–1.1` | Editorial, commentary, narrative opinion, or unrefereed preprint lacking empirical controls (`0.0` reserved strictly for verified-absent) |

- **Sample-Size & RoB Modifiers**: Within a design tier, adjust by `+0.05` (`+0.25` on `[0,5]`) for multi-center/external validation, pre-registration, or large powered `n`; adjust by `-0.05` to `-0.10` (`-0.25` to `-0.50` on `[0,5]`) for small single-center `n`, high confounding/selection bias, or missing baseline comparator (clamped to scale bounds). Cite the study design, `n`, and RoB factors in `ranking_rationale`.

### Default 4-Criterion Anchors (`[0.0, 1.0]` / `[0, 5]`)

| Criterion Key | Default Weight | High (`0.9–1.0` / `4.5–5.0`) | Moderate (`0.6–0.7` / `3.0–3.5`) | Low (`0.2–0.3` / `1.0–1.5`) |
|---|---:|---|---|---|
| `question_relevance` | `0.40` | Direct primary match across P, I, C, O | Secondary endpoint or partial PICO match | Tangential / background relevance only |
| `methodological_rigor` | `0.25` | Tier 1 design, low RoB, strong controls/validation | Tier 2–3 design with minor RoB/sample limits | Tier 4–5 design, small `n`, high RoB |
| `evidence_specificity` | `0.20` | Exact quantitative effect sizes/metrics usable for synthesis | Mixed quantitative/qualitative outcomes | High-level qualitative claims only |
| `recency_and_completeness` | `0.15` | Recent/seminal within window with complete provenance | Within window with minor non-blocking gaps | Older boundary or sparse metadata |

---

## 4. Sensitivity Analysis & Rank-Reversal Diagnosis

Run deterministically via `screening_rank_audit.py verify-result --result /app/output/result.json --sync-computed` (pass `--candidates <file>` to also verify exact conservation and zero-fabricated metadata/quote grounding):
- **Leave-One-Criterion-Out (LOCO)**: Drop each criterion `c` with `0 < w_c < 1`, renormalize remaining weights, and recompute rank order.
- **Weight Perturbation (`±0.10`)**: Shift each criterion weight by `+0.10` and `-0.10` (clamped to `[0, 1]`), proportionally rescale remaining weights, and recompute rank order.
- **Rank-Reversal Diagnosis**: Report `top1_stable`, `top_k_set_stable`, `top_k_order_stable`, `rank_order_stable`, `kendall_tau_min`, `max_rank_shift`, `most_influential_criterion`, and `rank_reversals[]` (exact swapped pairs and driver criterion). Whenever top-k or #1 is sensitive to weight choice, explicitly explain the rank reversal in `uncertainties[]`.

---

## 5. Native-Contract-First Harbor `result.json` Packaging

- **Honor `output_contract` Verbatim**: Preserve every top-level and nested key requested by `/input/case.json` and `task.md`. Use a single canonical container per concept (never emit duplicate alias containers like `screening.*` alongside `screening_decisions`, or `ranking.ranked_included` alongside top-level `ranked_included`).
- **Contract-Friendly `sources[]` & `uncertainties[]`**: Emit `sources[]` and `uncertainties[]` in the exact shape expected by the case's `output_contract` (plain strings including `/input/...` paths OR structured objects `{path, sha256?, description}` / `{id, category, severity, affected_ids, description}`). Every `needs_fulltext` ID must be explicitly covered in `uncertainties[]`.
- **Honest `partial` Status**: Set `status: "partial"` whenever `needs_fulltext` is non-empty, required ranking metrics are missing, or unresolved conflicts block final decisions.
