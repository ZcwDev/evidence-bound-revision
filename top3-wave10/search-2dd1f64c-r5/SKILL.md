---
name: literature-screening-intelligent-ranking
description: Single-pass PICO-traceable literature screening with PRISMA conservation, citation/recency-bias guard, study-design-calibrated weighted ranking with LOCO rank-reversal diagnosis, and native-contract-first Harbor packaging.
---

# Literature Screening & Intelligent Ranking

Screen a finite candidate snapshot with 100% PRISMA record conservation, rank only verified `included` studies using fairness-guarded, study-design-calibrated rubrics and sensitivity diagnosis, and deliver `/app/output/result.json` honoring the case's native `output_contract` verbatim in a single fast pass.

## Hard Invariants

- **Finite snapshot & zero fabrication**: Read actual files under `/input/case.json`, `task.md`, and provided materials directly. Never query live databases or fabricate abstracts, years, DOIs, quotes, metrics, or human reviews.
- **100% PRISMA conservation & strict isolation**: Assign every input record once (`total = included + excluded + needs_fulltext`; `unique_after_dedup = total - duplicates_removed`). Zero dropped, duplicated, or fabricated IDs; never place `excluded` or `needs_fulltext` records in `ranked_included`.
- **No silent zero-fill**: Every ranked sub-score must be a native JSON number (`int`/`float`) backed by evidence. Never zero-fill missing metrics or metadata; hold unjudgeable papers in `needs_fulltext` and log gaps in `uncertainties[]`.
- **Citation/recency-bias & lexical-trap guard**: Balance seminal foundational papers and recent empirical studies fairly — cap combined recency/citation weight (`<= 0.20`, always `< question_relevance`), use age-normalized or seminal-authority anchors instead of raw citations, and never place `year`/`citations` ahead of primary relevance or rigor in `tie_breakers`. Verify PICO from abstract/methods (not title keywords) and separate reviews from primary studies.
- **Native `output_contract` first, honest `partial`**: Preserve every field/shape required by `output_contract` verbatim, using one canonical container per concept. Set `status: "partial"` whenever `needs_fulltext` is non-empty, required metrics are missing, or unresolved conflicts/missing abstracts block final decisions.

## Fast 1-Pass Workflow

Read `/input/` directly -> write canonical `/app/output/result.json` -> run 1 non-blocking audit (`--sync-computed` locks exact arithmetic, tie-breaks, `prisma_summary`, and LOCO sensitivity). Do not waste turns on intermediate work files.

1. **Lock PICO & Contract**: Read `/input/case.json`, `task.md`, and all input materials directly. Lock `case_id`, exact native `output_contract` keys/shapes, PICO/eligibility rules (`P/I/C/O/D/T`), and every unique candidate ID.
2. **Deduplicate & Arbitrate**: Cluster duplicates by DOI/arXiv/PMID, normalized title + first author, or preprint/journal pair. Keep the peer-reviewed/most-complete record canonical; exclude superseded copies (`EXC-DUP` / `EXC-PREPRINT-SUPERSEDED`, direct `duplicate_of` to canonical ID, no chains) and log `dedup_clusters[]`. Arbitrate conflicting opinions strictly via verbatim primary text; escalate unresolved conflicts to `needs_fulltext` (`NFT-CONFLICT`).
3. **Screen Every Record & Build Triage Queue** (taxonomy in `/skills/weekly-skill/references/scorecard.md`):
   - `included`: Meets all mandatory criteria; emit `relevance_tier` (`direct`/`indirect`), `matched_criteria`, verbatim `evidence_quote`, `rationale`, `confidence`.
   - `excluded`: Fails >= 1 criterion or is duplicate; emit explicit `reason_code` (`EXC-POP/INT/COMP/OUT/DES/TIME/LANG/DUP/PREPRINT-SUPERSEDED`), `failed_criteria`, verbatim `evidence_quote`, evidence-backed `rationale`.
   - `needs_fulltext`: `NFT-NO-ABS`, `NFT-AMBIG-METHOD`, `NFT-MISSING-META`, or `NFT-CONFLICT`; emit exact `missing_info` and verbatim `evidence_quote` (`null` if abstract absent). Order non-empty `needs_fulltext` in `triage_priority[]` with `action_needed` to cut human review time.
4. **Calibrated, Bias-Guarded Ranking & Sensitivity**: Define non-negative `weights` summing to `1.0` (recency/citation `<= 0.20`), `scale` (`[0, 1]`, `[0, 5]`, or native scale), and `tie_breakers` (`relevance -> rigor -> year -> id asc`) inside `ranking_meta`.
   - Score every `included` study using calibrated anchors (`references/scorecard.md`), explicitly applying study-design hierarchy (`meta-analysis / multi-center RCT > prospective cohort > retrospective > case report > preprint`) plus sample-size (`n`) and risk-of-bias (RoB) weighting in `methodological_rigor` and `ranking_rationale`.
   - Compute exact native numeric `composite_score` ($\sum_c w_c s_c$), sort descending into contiguous ranks `1..N`, and report LOCO + `±0.10` perturbation sensitivity (`top1_stable`, `top_k_set_stable`, `rank_order_stable`, `kendall_tau_min`, `max_rank_shift`, and `rank_reversals[]` naming the driver criterion).
5. **Write `/app/output/result.json` & Run 1 Non-Blocking Audit**:
   - Emit `case_id`, all native `output_contract` fields verbatim, `status`, `prisma_summary`, `screening_decisions[]`, `dedup_clusters[]`, `triage_priority[]` (when `needs_fulltext` non-empty), `ranking_meta`, top-level `ranked_included[]`, `sources[]`, and `uncertainties[]` (covering every `needs_fulltext` ID and any top-k rank reversal).
```bash
python3 /skills/weekly-skill/scripts/screening_rank_audit.py verify-result \
  --result /app/output/result.json --sync-computed
```
   - Exits `0` by default with structured `ok`, `prisma_summary`, `bias_guard`, `grounding`, `sensitivity`, `errors`, and `warnings` (pass `--strict` to exit `1` on errors; optional `--candidates <file>` checks exact conservation and metadata/quote grounding). Patch any reported `errors` directly in `/app/output/result.json`.

## Edge-Case Handling

- **Empty/unreadable snapshot**: Never fabricate papers; return `status: "blocked"` or `"partial"` with explicit `uncertainties[]`.
- **Missing abstracts/years/metrics**: Hold unjudgeable records in `needs_fulltext` (`status: "partial"`); never zero-fill missing sub-scores or invent years/quotes.
- **Heavy ties & rank reversals**: Break ties deterministically via `tie_breakers` (`id asc` final); report any LOCO, `±0.10`, or recency/citation-driven top-k swap in `ranking_meta.sensitivity.rank_reversals` and `uncertainties[]`.
