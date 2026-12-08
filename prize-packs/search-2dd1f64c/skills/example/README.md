# Synthetic End-to-End Example (`r3-candidate`)

This directory contains a **clearly synthetic illustrative fixture** (`synthetic-sepsis-demo-r3`) demonstrating PICO-traceable screening, study-design-calibrated `[0.0, 1.0]` ranking, deterministic tie-breaking, LOCO/perturbation rank-reversal diagnosis, verified SHA-256 digests, and honest `partial` status.

> Note: All records (`SYN-01`..`SYN-06`) are synthetic placeholders and do not represent any formal competition test case.

## Files
- `sample_candidates.json`: 6 synthetic candidates covering direct/indirect inclusion, a superseded preprint duplicate (`SYN-04 -> SYN-01`), an out-of-population mouse study (`SYN-05`), and a missing-abstract record (`SYN-06`).
- `sample_weights.json`: 4-criterion weights summing to `1.0`, calibrated `[0.0, 1.0]` scale, and deterministic tie-breakers ending with `id asc`.
- `sample_decisions.json`: PICO-mapped `screening_decisions[]` with verbatim `evidence_quote`, `dedup_clusters[]`, and `ranked_included[]` (demonstrating a tie at `0.825` broken by `scores.question_relevance`).
- `sample_result.json`: Complete Harbor `result.json` with verified SHA-256 `sources[]`, `uncertainties[]`, `ranking_meta.sensitivity.rank_reversals`, and `status: "partial"`.

## Run All 3 Audit Gates

From `submission/` (in Harbor runtime, replace `scripts/` with `/skills/weekly-skill/scripts/`):

```bash
python3 scripts/screening_rank_audit.py verify-screening \
  --candidates example/sample_candidates.json \
  --decisions example/sample_decisions.json

python3 scripts/screening_rank_audit.py verify-ranking \
  --weights example/sample_weights.json \
  --ranked example/sample_decisions.json \
  --check-sensitivity

python3 scripts/screening_rank_audit.py verify-result \
  --result example/sample_result.json \
  --base-dir .
```
