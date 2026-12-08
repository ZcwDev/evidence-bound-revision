# Synthetic End-to-End Example (NOT a Real Benchmark Case)

> **Disclaimer:** All records, assessments, and outputs in this directory are **synthetic illustrations** created solely to demonstrate the r2 canonical schema, uniform `sources[]`, structured `uncertainties[]`, and deterministic audit CLI. They are not official test cases or real scientific data.

## Files
- `synthetic_corpus.jsonl`: 6 synthetic prior-art records (`SYN-01`–`SYN-06`), including conflicting findings (`SYN-02` vs. `SYN-04`) and one record (`SYN-06`) missing `dataset`.
- `synthetic_assessment.json`: Canonical non-redundant assessment (`overlap_matrix`, `novelty_assessment.claims`, `feasibility.risks`, `feasibility.milestones`).
- `synthetic_result.json`: Harbor-compatible `result.json` with single canonical schema, uniform `sources[]` (portable relative POSIX paths + verified 64-hex SHA-256), structured typed `uncertainties[]`, and honest `partial` status.

## Reproduce the Audit Checks
Run from the Skill root directory:
```bash
python3 scripts/novelty_audit.py inventory-prior-art --corpus example/synthetic_corpus.jsonl
python3 scripts/novelty_audit.py verify-novelty --assessment example/synthetic_assessment.json --corpus example/synthetic_corpus.jsonl
python3 scripts/novelty_audit.py verify-result --result example/synthetic_result.json --expected-case-id SYNTH-CASE-001 --base-dir .
```
