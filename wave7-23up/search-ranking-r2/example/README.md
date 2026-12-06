# Synthetic End-to-End Example (`r2-candidate`)

This directory contains a **clearly synthetic illustrative fixture** (`synthetic-sepsis-demo-01`) demonstrating the R2 single-canonical schema, 100% candidate conservation, deterministic tie-breaking, sensitivity ablation, verified SHA-256 source digests, and honest `partial` status.

> Note: All records (`SYN-01`..`SYN-06`) are synthetic placeholders and do not represent any formal competition test case.

## Files
- `sample_candidates.json`: 6 synthetic candidates covering direct/indirect inclusion, a superseded preprint duplicate (`SYN-04 -> SYN-01`), an out-of-population mouse study (`SYN-05`), and a missing-abstract record (`SYN-06`).
- `sample_weights.json`: 4-criterion weights summing to `1.0`, scale `[0, 5]`, and deterministic tie-breakers ending with `id asc`.
- `sample_decisions.json`: Single-canonical `screening_decisions[]`, `dedup_clusters[]`, and `ranked_included[]` (demonstrating a tie at `4.1` broken by `scores.question_relevance`).
- `sample_result.json`: Complete single-canonical Harbor `result.json` with verified 64-hex SHA-256 `sources[]`, typed `uncertainties[]`, `ranking_meta.sensitivity`, and `status: "partial"`.

## Run All 3 Audit Gates

From `submission/`:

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
