# Synthetic Illustrative Example

> **Notice**: All records in this directory (`SYN-01` through `SYN-06`) are **100% synthetic illustrative fixtures** created solely to demonstrate the input/output schemas and deterministic audit CLI. They are NOT formal benchmark cases or expected competition answers.

## Scenario

- **Synthetic Research Question**: Evaluate machine-learning-assisted early sepsis detection models validated on adult human ICU cohorts (2020–2025) reporting AUROC or sensitivity/specificity.
- **Candidate Pool (`sample_candidates.json`)**: 6 synthetic records illustrating:
  - `SYN-01`: Direct primary clinical study (Rank 1, composite `4.875`)
  - `SYN-02` & `SYN-03`: Included studies with an exact composite tie (`4.100`), resolved deterministically by tie-breaker #1 (`scores.question_relevance`: `4.5 > 4.0`)
  - `SYN-04`: Preprint duplicate of `SYN-01` (`excluded`, `EXC-PREPRINT-SUPERSEDED`, `duplicate_of: "SYN-01"`)
  - `SYN-05`: Preclinical murine model (`excluded`, `EXC-POP`)
  - `SYN-06`: Missing abstract (`needs_fulltext`, `NFT-NO-ABS`), triggering honest `status: "partial"` in `sample_result.json`

## Run Verification

```bash
python3 ../scripts/screening_rank_audit.py verify-screening \
  --candidates sample_candidates.json \
  --decisions sample_decisions.json

python3 ../scripts/screening_rank_audit.py verify-ranking \
  --weights sample_weights.json \
  --ranked sample_decisions.json

python3 ../scripts/screening_rank_audit.py verify-result \
  --result sample_result.json
```
