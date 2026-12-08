# Synthetic Example (`is_example: true`)

This folder contains a **synthetic, illustrative example** (NOT a formal benchmark case or pre-baked answer) demonstrating end-to-end execution of `logic_review_audit.py`.

## Files
- `manuscript.txt`: Synthetic short manuscript with planted logical flaws (causal overclaim from cross-sectional data, Abstract vs. Results/Table 1 contradiction, `p = 0.14` misread as "no difference", unfulfilled age-moderation promise, missing Supplementary Table S2) alongside intentional false-positive traps (cited prior work, intentional control cohort, and an explicitly hedged sentence).
- `argument_map.json`: Structured argument-chain map, `FP-*` excluded non-flaws, six-facet coverage, sample-size conservation check, precision finding categories, 3-axis severity rationale, and structured `overall_verdict`.
- `result.json`: Illustrative final output JSON with structured `overall_verdict`, paired `conflicting_locator`/`conflicting_quote`, and plain-string `sources` and `uncertainties`.

## Run Locally
```bash
python3 ../scripts/logic_review_audit.py inventory --root .
python3 ../scripts/logic_review_audit.py verify-stats --checks argument_map.json --strict
python3 ../scripts/logic_review_audit.py verify-review --review argument_map.json --manuscript manuscript.txt --strict
python3 ../scripts/logic_review_audit.py verify-result --result result.json --manuscript manuscript.txt --strict
```
