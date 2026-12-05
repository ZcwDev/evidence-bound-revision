# Synthetic End-to-End Example (NOT a Real Benchmark Case)

> **Disclaimer:** All records, assessments, and outputs in this directory are **synthetic illustrations** created solely to demonstrate the Skill interface, JSON contracts, and deterministic audit CLI. They are not official test cases and must never be treated as real scientific data or formal evaluation answers.

## Files
- `synthetic_corpus.jsonl`: 6 synthetic prior-art records (`SYN-01` through `SYN-06`) including conflicting findings (`SYN-02` vs. `SYN-04`) and one record (`SYN-06`) with a missing `dataset` field to demonstrate coverage-limit detection.
- `synthetic_assessment.json`: Structured problem definition, prior-art comparison matrix, conflicting evidence log, corpus-bounded novelty claims, and conditional feasibility plan with falsifiable milestones.
- `synthetic_result.json`: Harbor-compatible `result.json` demonstrating honest `partial` status when an external cold-weather field slice is unavailable.

## Reproduce the Audit Checks
Run from the Skill root directory:
```bash
python3 scripts/novelty_audit.py inventory-prior-art --corpus example/synthetic_corpus.jsonl
python3 scripts/novelty_audit.py verify-novelty --assessment example/synthetic_assessment.json --corpus example/synthetic_corpus.jsonl
python3 scripts/novelty_audit.py verify-result --result example/synthetic_result.json --expected-case-id SYNTH-CASE-001
```
