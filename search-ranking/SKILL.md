---
name: literature-screening-intelligent-ranking
description: Deterministic PRISMA-style literature screening, deduplication/conflict triage, transparent multi-criteria ranking, and auditable Harbor result packaging for finite research candidate snapshots.
---

# Literature Screening & Intelligent Ranking

Use this skill to screen a finite candidate literature snapshot against explicit research criteria, separate `included` / `needs_fulltext` / `excluded` records with 100% candidate conservation, rank included studies using reproducible weighted sub-scores and deterministic tie-breakers, and deliver an auditable `/app/output/result.json`.

## Scope & Hard Constraints

- **Finite snapshot only**: Read actual files in `/input/case.json`, `task.md`, and provided candidate/material files. Never assume content from folder/field labels, never query unprovided live databases, and never fabricate missing abstracts, years, DOIs, or human reviews.
- **100% candidate conservation**: Every record in the input snapshot must be assigned to exactly one of `included`, `excluded`, or `needs_fulltext` (`included + excluded + needs_fulltext == total`). Zero dropped, duplicated, or fabricated IDs.
- **No opaque scores**: Every ranked score must be deterministically recomputable from explicit weights (summing to `1.0`) and per-criterion sub-scores on a declared scale.
- **Honest `partial` status**: Whenever missing abstracts, missing full-text, incomplete required metadata, or unresolved reviewer/version conflicts block final inclusion decisions (`needs_fulltext` > 0 or unresolved blocking gaps), report `status: "partial"` and document each gap in `uncertainties`.
- **Budget & incremental safety**: Harbor budget is 64 model requests / 900s. Write intermediate JSON artifacts under `/app/work/` and persist an honest `/app/output/result.json` early, then refine and audit.

## Execution Workflow

### Step 1: Inspect Inputs & Lock Output Contract
1. Read `/input/case.json`, `task.md`, and all referenced candidate/material files.
2. Extract:
   - `case_id` and all required `output_contract` keys.
   - Research question, population/object, intervention/method, outcomes, study-design scope, time/language constraints, and any provided rubric or reviewer notes.
   - Exact candidate inventory with unique record IDs (if input lacks IDs, assign deterministic sequential IDs mapped 1-to-1 to source row/file locators).
3. Save normalized candidate inventory to `/app/work/candidates.json`.

### Step 2: Deduplication, Version Canonicalization & Conflict Detection
1. Cluster duplicates across exact DOI/arXiv ID, normalized title + first author, or same-study multi-report exports (e.g., preprint vs. peer-reviewed version).
2. Canonicalization rule:
   - Retain the peer-reviewed formal publication (or most complete record) as the canonical candidate for screening.
   - Keep every duplicate/superseded record in `excluded` with an explicit reason code (`EXC-DUP` or `EXC-PREPRINT-SUPERSEDED`) and `duplicate_of: "<canonical_id>"` so candidate conservation remains 100%.
3. Conflict detection:
   - If the input contains conflicting reviewer labels/opinions or contradictory metadata across exports, record the conflict explicitly.
   - Resolve only when primary source evidence in the provided abstract/text settles it; otherwise route the candidate to `needs_fulltext` with code `NFT-CONFLICT` and log the conflict in `uncertainties`.

### Step 3: Deterministic PRISMA-Style Screening
Screen every canonical candidate against the explicit inclusion/exclusion rubric (see `references/scorecard.md`):
- **`included`**: Meets all mandatory inclusion criteria based on verifiable evidence in the provided metadata/abstract/text. Record `matched_criteria`, evidence quote/locator, relevance tier (`direct` / `indirect`), and `confidence`.
- **`excluded`**: Fails at least one mandatory criterion OR is a canonicalized duplicate. Record mandatory `reason_code` (e.g., `EXC-POP`, `EXC-INT`, `EXC-OUT`, `EXC-DES`, `EXC-TIME`, `EXC-DUP`, `EXC-PREPRINT-SUPERSEDED`), `failed_criteria`, and a substantive `rationale` quoting/citing the exact evidence.
- **`needs_fulltext`**: Borderline or unjudgeable from title/abstract alone (e.g., missing abstract `NFT-NO-ABS`, ambiguous methodology/population `NFT-AMBIG-METHOD`, missing required year/design `NFT-MISSING-META`, or unresolved reviewer conflict `NFT-CONFLICT`). Never guess inclusion; specify exact `missing_info` needed for human/full-text triage.

Save screening output to `/app/work/decisions.json`.

### Step 4: Transparent Multi-Criteria Ranking
Rank **only** the `included` set (never place `excluded` or `needs_fulltext` records into `ranked_included`; if useful, output a separate `triage_priority` list for `needs_fulltext`).
1. Define `/app/work/weights.json` with:
   - `weights`: non-negative criteria weights summing to `1.0` (adapt criteria to the case; default rubric in `references/scorecard.md`).
   - `scale`: `[0, 5]` (or case-specified scale).
   - `tie_breakers`: ordered deterministic list, e.g.:
     1. Primary relevance criterion sub-score (`desc`)
     2. Methodological/evidence rigor sub-score (`desc`)
     3. Publication year (`desc`)
     4. Canonical record `id` (`asc`)
2. For each `included` paper, assign integer/half-point sub-scores with a short evidence note per criterion, then compute:
   $$\text{composite\_score} = \sum_{c} w_c \cdot s_c$$
3. Sort strictly descending by `composite_score`, breaking ties using `tie_breakers`, and assign contiguous ranks `1..N`.
4. Save to `/app/work/ranked_included.json` (and embed in `decisions.json`).

### Step 5: Mandatory Automated Audit
Run the bundled stdlib verifier (`scripts/screening_rank_audit.py`) before finalizing:

```bash
python3 /skills/weekly-skill/scripts/screening_rank_audit.py verify-screening \
  --candidates /app/work/candidates.json \
  --decisions /app/work/decisions.json \
  --ranked /app/work/ranked_included.json

python3 /skills/weekly-skill/scripts/screening_rank_audit.py verify-ranking \
  --weights /app/work/weights.json \
  --ranked /app/work/ranked_included.json

python3 /skills/weekly-skill/scripts/screening_rank_audit.py verify-result \
  --result /app/output/result.json
```

All three commands must exit `0` with `"ok": true`. Fix any conservation, reason-code, arithmetic, rank-order, tie-break, or dishonest-status errors immediately.

### Step 6: Package `/app/output/result.json`
Write `/app/output/result.json` containing:
- `case_id` (matching `/input/case.json`) and all original `output_contract` fields.
- `status`: `"completed"` only if every candidate reached a final verified decision with zero blocking gaps; `"partial"` whenever any candidate is in `needs_fulltext` or missing abstracts/full-text/conflicts block final inclusion; `"failed"`/`"blocked"` if input is empty or unreadable.
- `sources`: list of actual input files/locators inspected.
- `uncertainties`: explicit list of missing abstracts/full-text, unresolved conflicts, duplicate clusters, or finite-snapshot limits (mandatory non-empty when `status == "partial"`).
- `screening` (`included`, `excluded`, `needs_fulltext`, `counts`, `dedup_clusters`), `ranking` (`weights`, `scale`, `tie_breakers`, `ranked_included`), and `audit` summary.

## Edge-Case Handling
- **Empty candidate set**: Do not fabricate papers; return `status: "partial"` or `"blocked"` with explicit explanation in `uncertainties`.
- **Missing abstracts or metadata**: Route affected records to `needs_fulltext` (`NFT-NO-ABS` / `NFT-MISSING-META`) and set top-level `status: "partial"`.
- **Heavy score ties**: Rely on the explicit `tie_breakers` chain so repeated runs produce identical, reproducible rankings.
- **Conflicting criteria in prompt**: Document the conflict in `uncertainties`, apply the most conservative screening boundary (route ambiguous items to `needs_fulltext`), and never silently drop records.
