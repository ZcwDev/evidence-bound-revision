---
name: literature-screening-intelligent-ranking
description: PICO-traceable literature screening, deduplication/conflict arbitration, study-design-calibrated multi-criteria ranking with LOCO rank-reversal diagnosis, and native-contract-first Harbor packaging.
---

# Literature Screening & Intelligent Ranking

Screen a finite candidate literature snapshot with 100% record conservation, rank only verified `included` studies using calibrated study-design/RoB rubrics and sensitivity diagnosis, and deliver `/app/output/result.json` honoring the case's native `output_contract` verbatim.

## Hard Invariants

- **Finite snapshot & primary evidence**: Read actual files under `/input/case.json`, `task.md`, and provided materials. Never assume content from labels, query live databases, or fabricate abstracts, DOIs, metrics, or human reviews.
- **100% conservation & strict isolation**: Assign every input record once (`included`, `excluded`, `needs_fulltext`). Zero dropped, duplicated, or fabricated IDs; never place `excluded` or `needs_fulltext` records in `ranked_included`.
- **No silent zero-fill**: Every ranked sub-score must be a native JSON number (`int`/`float`) backed by evidence. Never zero-fill missing metrics or metadata; record gaps in `uncertainties[]` and hold unjudgeable papers in `needs_fulltext`.
- **Native `output_contract` first, zero redundant containers**: Preserve every field and shape required by the case's `output_contract` verbatim (including `/input/...` paths or plain-string `sources`/`uncertainties` when specified). Emit one canonical container per concept (never duplicate `screening.*` alongside `screening_decisions` or stringified math breakdowns).
- **Honest `partial` status**: Set `status: "partial"` whenever `needs_fulltext` is non-empty, required ranking metrics are missing, or unresolved conflicts/missing abstracts block final inclusion decisions.

## Execution Workflow

Budget: 64 model requests / 900s. Persist working JSONs under `/app/work/`, save an honest `/app/output/result.json` early, then refine and audit.

1. **Inspect Inputs & Lock PICO + Contract**: Read `/input/case.json`, `task.md`, and all materials. Extract `case_id`, exact `output_contract` fields, PICO/eligibility rules (`P/I/C/O/D/T`), and unique candidate IDs into `/app/work/candidates.json`.
2. **Deduplication & Conflict Arbitration**: Cluster duplicates by DOI/arXiv/PMID, normalized title + first author, or preprint/journal pair. Keep the peer-reviewed/most-complete record as canonical; mark superseded copies `excluded` (`EXC-DUP` / `EXC-PREPRINT-SUPERSEDED`, direct `duplicate_of` to canonical ID, no chains) and log `dedup_clusters[]`. Arbitrate conflicting opinions strictly via verbatim primary text; escalate unresolved conflicts to `needs_fulltext` (`NFT-CONFLICT`).
3. **PICO-Traceable Screening** (taxonomy in `/skills/weekly-skill/references/scorecard.md`):
   - `included`: Meets all mandatory criteria; record `relevance_tier` (`direct`/`indirect`), `matched_criteria`, verbatim `evidence_quote`, `rationale`, `confidence`.
   - `excluded`: Fails >= 1 mandatory criterion or is duplicate; map to explicit `reason_code` (`EXC-POP/INT/COMP/OUT/DES/TIME/LANG/DUP/PREPRINT-SUPERSEDED`), `failed_criteria`, verbatim `evidence_quote`, and evidence-backed `rationale`.
   - `needs_fulltext`: `NFT-NO-ABS`, `NFT-AMBIG-METHOD`, `NFT-MISSING-META`, or `NFT-CONFLICT`; cite exact `missing_info` and verbatim `evidence_quote` (or `null` if abstract absent).
   Save `/app/work/decisions.json`.
4. **Calibrated Multi-Criteria Ranking & Sensitivity Diagnosis**: Define `/app/work/weights.json` with non-negative `weights` summing to `1.0`, `scale` (`[0, 1]`, `[0, 5]`, or native case scale), and ordered `tie_breakers` ending with `id asc`.
   - Score every `included` study on calibrated anchors (`references/scorecard.md`), explicitly applying study-design hierarchy (`meta-analysis / multi-center RCT > prospective cohort > retrospective > case report > editorial/preprint`) plus sample-size (`n`) and risk-of-bias (RoB) weighting in `methodological_rigor` and `ranking_rationale`.
   - Compute exact native numeric `composite_score` ($\sum_c w_c s_c$), sort descending into contiguous ranks `1..N`, and run LOCO + `±0.10` perturbation sensitivity to report `top1_stable`, `top_k_set_stable`, `rank_order_stable`, `kendall_tau_min`, `max_rank_shift`, and exact `rank_reversals[]` diagnosing which criterion drives any top-k swap.
5. **Contract-Friendly 3-Gate Automated Audit** (all three must exit `0` with `"ok": true`):
```bash
python3 /skills/weekly-skill/scripts/screening_rank_audit.py verify-screening \
  --candidates /app/work/candidates.json --decisions /app/work/decisions.json
python3 /skills/weekly-skill/scripts/screening_rank_audit.py verify-ranking \
  --weights /app/work/weights.json --ranked /app/work/decisions.json --check-sensitivity
python3 /skills/weekly-skill/scripts/screening_rank_audit.py verify-result \
  --result /app/output/result.json
```
6. **Package `/app/output/result.json`**:
   - Include `case_id`, all native `output_contract` fields verbatim, `status`, `screening_decisions[]`, `dedup_clusters[]`, `ranking_meta` (weights, scale, tie-breakers, sensitivity & rank-reversal diagnosis), top-level `ranked_included[]`, and `audit` booleans matching CLI output.
   - Emit `sources[]` and `uncertainties[]` in the case's native `output_contract` shape (accepts `/input/...` paths and plain strings or structured objects; if SHA-256 digests are included, verify them on disk; cover every `needs_fulltext` ID and any top-k rank reversal in `uncertainties[]`).

## Edge-Case Handling

- **Empty/unreadable snapshot**: Never fabricate papers; return `status: "blocked"` or `"partial"` with explicit `uncertainties[]`.
- **Missing abstracts/metrics**: Hold unjudgeable records in `needs_fulltext` (`status: "partial"`); never zero-fill missing sub-scores.
- **Heavy ties & weight sensitivity**: Break ties deterministically via `tie_breakers` (`id asc` final); whenever LOCO or `±0.10` perturbation triggers a top-k rank reversal, report the swapped pair and driver criterion in `ranking_meta.sensitivity.rank_reversals` and `uncertainties[]`.
