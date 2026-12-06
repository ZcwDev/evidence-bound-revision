---
name: literature-screening-intelligent-ranking
description: Deterministic PRISMA-style literature screening, deduplication/conflict triage, transparent multi-criteria ranking with sensitivity analysis, and single-canonical Harbor packaging for finite candidate snapshots.
---

# Literature Screening & Intelligent Ranking

Screen a finite candidate literature snapshot with 100% record conservation, rank only verified `included` studies via reproducible weighted sub-scores and sensitivity checks, and deliver a single-canonical `/app/output/result.json`.

## Hard Invariants

- **Finite snapshot only**: Read actual files in `/input/case.json`, `task.md`, and provided materials. Never assume content from labels, query live databases, or fabricate abstracts, years, DOIs, metrics, or human reviews.
- **100% conservation & strict isolation**: Assign every input record to exactly one bucket (`included`, `excluded`, `needs_fulltext`). Zero dropped, duplicated, or fabricated IDs; never place `excluded` or `needs_fulltext` records in `ranked_included`.
- **No silent zero-fill**: Every ranked criterion sub-score must be a native JSON number (`int`/`float`) backed by evidence. Never silently zero-fill missing metrics or metadata; log missing signals in typed `uncertainties[]` and hold unjudgeable records in `needs_fulltext`.
- **Single-canonical schema**: Emit exactly one canonical array per concept (`screening_decisions[]` and top-level `ranked_included[]`). Never duplicate arrays under alias containers (e.g., `screening.*` alongside `screening_decisions`, or `ranking.ranked_included` alongside `ranked_included`) or emit formatted-string math breakdowns.
- **Honest `partial` status**: Set `status: "partial"` whenever `needs_fulltext` is non-empty, required ranking metrics are missing, or unresolved conflicts/missing abstracts block final inclusion decisions.

## Execution Workflow

Budget: 64 model requests / 900s. Persist working JSONs under `/app/work/` and write an honest `/app/output/result.json` early, then refine and audit.

1. **Inspect Inputs & Lock Contract**: Read `/input/case.json`, `task.md`, and all material files. Extract `case_id`, all original `output_contract` fields, eligibility rules, and unique candidate IDs into `/app/work/candidates.json`.
2. **Deduplication & Conflict Triage**: Cluster duplicates by DOI/arXiv ID, normalized title + first author, or preprint/journal pair. Keep the peer-reviewed/most-complete record as canonical; place superseded records in `excluded` (`EXC-DUP` / `EXC-PREPRINT-SUPERSEDED`, `duplicate_of`). Route unresolved reviewer/metadata conflicts to `needs_fulltext` (`NFT-CONFLICT`).
3. **Criterion-Mapped Screening** (full taxonomy in `references/scorecard.md`):
   - `included`: Meets all mandatory criteria; record `relevance_tier` (`direct`/`indirect`), `matched_criteria`, verbatim `evidence_quote`, `rationale`, `confidence`.
   - `excluded`: Fails >= 1 mandatory criterion or is a duplicate; require specific `reason_code` (`EXC-*`), `failed_criteria`, and evidence-backed `rationale`.
   - `needs_fulltext`: Missing abstract (`NFT-NO-ABS`), ambiguous method (`NFT-AMBIG-METHOD`), missing metadata (`NFT-MISSING-META`), or conflict (`NFT-CONFLICT`); specify exact `missing_info`.
   Save `/app/work/decisions.json`.
4. **Multi-Criteria Ranking & Sensitivity**: Define `/app/work/weights.json` with non-negative `weights` summing to `1.0` (adapt to case; default 4 criteria in `references/scorecard.md`: `question_relevance`, `methodological_rigor`, `evidence_specificity`, `recency_and_completeness`), `scale`, and ordered `tie_breakers` ending with `id asc`.
   - Assign native numeric `scores` per criterion for every `included` study (never `excluded`/`needs_fulltext`; optionally emit a separate `triage_priority` list for `needs_fulltext`).
   - Compute exact `composite_score` ($\sum_c w_c s_c$), sort strictly descending into contiguous ranks `1..N`, and record leave-one-criterion-out (LOCO) + `±0.10` perturbation stability (`top1_stable`, `rank_order_stable`, `kendall_tau_min`, `max_rank_shift`).
5. **Mandatory 3-Gate Automated Audit** (all three must exit `0` with `"ok": true`):
```bash
python3 /skills/weekly-skill/scripts/screening_rank_audit.py verify-screening \
  --candidates /app/work/candidates.json --decisions /app/work/decisions.json
python3 /skills/weekly-skill/scripts/screening_rank_audit.py verify-ranking \
  --weights /app/work/weights.json --ranked /app/work/decisions.json --check-sensitivity
python3 /skills/weekly-skill/scripts/screening_rank_audit.py verify-result \
  --result /app/output/result.json --base-dir /input
```
6. **Package `/app/output/result.json`**:
   - Core fields: `case_id`, all `output_contract` fields, `status`, `screening_decisions[]`, `dedup_clusters[]`, `ranking_meta` (`weights`, `scale`, `tie_breakers`, `sensitivity`), and top-level `ranked_included[]`.
   - Audit record: `audit` booleans (`verify_screening_ok`, `verify_ranking_ok`, `verify_result_ok`, `sensitivity_checked`) matching actual CLI output.
   - Portable `sources[]`: Objects `{path, sha256, description}` using directory-prefixed relative POSIX paths (no bare filenames, no absolute/Windows/`..` paths) and verified 64-hex lowercase SHA-256 digests.
   - Typed `uncertainties[]`: Objects `{id, category, severity, affected_ids, description}` (`severity` in `blocking|high|medium|low`), explicitly covering every `needs_fulltext` ID and any missing ranking signals.

## Edge-Case Handling

- **Empty/unreadable snapshot**: Never fabricate papers; return `status: "blocked"` or `"partial"` with blocking `uncertainties[]`.
- **Missing abstracts/metrics**: Hold unjudgeable records in `needs_fulltext` (`status: "partial"`); never zero-fill missing ranking dimensions.
- **Heavy ties & conflicting criteria**: Break ties deterministically via `tie_breakers` (`id asc` final); apply conservative inclusion boundaries and log conflicts in `uncertainties[]`.
