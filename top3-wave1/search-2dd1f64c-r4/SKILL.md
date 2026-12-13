---
name: literature-screening-intelligent-ranking
description: Ultra-lean single-pass PICO-traceable literature screening, deduplication/conflict arbitration, study-design-calibrated multi-criteria ranking with LOCO rank-reversal diagnosis, and native-contract-first Harbor packaging.
---

# Literature Screening & Intelligent Ranking

Screen a finite candidate snapshot with 100% record conservation, rank only verified `included` studies using calibrated study-design/RoB rubrics and sensitivity diagnosis, and deliver `/app/output/result.json` honoring the case's native `output_contract` verbatim in a single fast pass.

## Hard Invariants

- **Finite snapshot & primary evidence**: Read actual files under `/input/case.json`, `task.md`, and provided materials directly. Never assume content from labels, query live databases, or fabricate abstracts, DOIs, metrics, or human reviews.
- **100% conservation & strict isolation**: Assign every input record once (`included`, `excluded`, `needs_fulltext`). Zero dropped, duplicated, or fabricated IDs; never place `excluded` or `needs_fulltext` records in `ranked_included`.
- **No silent zero-fill**: Every ranked sub-score must be a native JSON number (`int`/`float`) backed by evidence. Never zero-fill missing metrics or metadata; record gaps in `uncertainties[]` and hold unjudgeable papers in `needs_fulltext`.
- **Native `output_contract` first, zero redundant containers**: Preserve every field and shape required by the case's `output_contract` verbatim (including `/input/...` paths or plain-string `sources`/`uncertainties` when specified). Emit one canonical container per concept (never duplicate `screening.*` alongside `screening_decisions` or stringified math breakdowns).
- **Honest `partial` status**: Set `status: "partial"` whenever `needs_fulltext` is non-empty, required ranking metrics are missing, or unresolved conflicts/missing abstracts block final inclusion decisions.

## Fast 1-Pass Workflow

Read `/input/` directly -> write canonical `/app/output/result.json` -> run 1 non-blocking audit. Do not waste turns creating intermediate `candidates.json`/`decisions.json`/`weights.json` files.

1. **Lock PICO & Contract**: Read `/input/case.json`, `task.md`, and all input materials directly. Lock `case_id`, exact native `output_contract` keys/shapes, PICO/eligibility rules (`P/I/C/O/D/T`), and every unique candidate ID.
2. **Deduplicate & Arbitrate**: Cluster duplicates by DOI/arXiv/PMID, normalized title + first author, or preprint/journal pair. Keep the peer-reviewed/most-complete record canonical; exclude superseded copies (`EXC-DUP` / `EXC-PREPRINT-SUPERSEDED`, direct `duplicate_of` to canonical ID, no chains) and log `dedup_clusters[]`. Arbitrate conflicting opinions strictly via verbatim primary text; escalate unresolved conflicts to `needs_fulltext` (`NFT-CONFLICT`).
3. **Screen Every Record** (taxonomy in `/skills/weekly-skill/references/scorecard.md`):
   - `included`: Meets all mandatory criteria; emit `relevance_tier` (`direct`/`indirect`), `matched_criteria`, verbatim `evidence_quote`, `rationale`, `confidence`.
   - `excluded`: Fails >= 1 criterion or is duplicate; emit explicit `reason_code` (`EXC-POP/INT/COMP/OUT/DES/TIME/LANG/DUP/PREPRINT-SUPERSEDED`), `failed_criteria`, verbatim `evidence_quote`, evidence-backed `rationale`.
   - `needs_fulltext`: `NFT-NO-ABS`, `NFT-AMBIG-METHOD`, `NFT-MISSING-META`, or `NFT-CONFLICT`; emit exact `missing_info` and verbatim `evidence_quote` (or `null` if abstract absent).
4. **Calibrated Ranking & Sensitivity**: Define non-negative `weights` summing to `1.0`, `scale` (`[0, 1]`, `[0, 5]`, or native scale), and `tie_breakers` ending with `id asc` inside `ranking_meta`.
   - Score every `included` study using calibrated anchors (`references/scorecard.md`), explicitly applying study-design hierarchy (`meta-analysis / multi-center RCT > prospective cohort > retrospective > case report > preprint`) plus sample-size (`n`) and risk-of-bias (RoB) weighting in `methodological_rigor` and `ranking_rationale`.
   - Compute exact native numeric `composite_score` ($\sum_c w_c s_c$), sort descending into contiguous ranks `1..N`, and report LOCO + `±0.10` perturbation sensitivity (`top1_stable`, `top_k_set_stable`, `rank_order_stable`, `kendall_tau_min`, `max_rank_shift`, and `rank_reversals[]` naming the driver criterion).
5. **Write `/app/output/result.json` & Run 1 Non-Blocking Audit**:
   - Emit `case_id`, all native `output_contract` fields verbatim, `status`, `screening_decisions[]`, `dedup_clusters[]`, `ranking_meta`, top-level `ranked_included[]`, `sources[]`, and `uncertainties[]` (covering every `needs_fulltext` ID and any top-k rank reversal).
```bash
python3 /skills/weekly-skill/scripts/screening_rank_audit.py verify-result \
  --result /app/output/result.json
```
   - Exits `0` by default with structured `ok`, `errors`, `warnings`, and deterministic `sensitivity` (pass `--strict` to exit `1` on errors; optional `--candidates /input/case.json` checks exact conservation). Patch any reported `errors` directly in `/app/output/result.json`.

## Edge-Case Handling

- **Empty/unreadable snapshot**: Never fabricate papers; return `status: "blocked"` or `"partial"` with explicit `uncertainties[]`.
- **Missing abstracts/metrics**: Hold unjudgeable records in `needs_fulltext` (`status: "partial"`); never zero-fill missing sub-scores.
- **Heavy ties & rank reversals**: Break ties deterministically via `tie_breakers` (`id asc` final); report any LOCO or `±0.10` top-k swap and driver criterion in `ranking_meta.sensitivity.rank_reversals` and `uncertainties[]`.
