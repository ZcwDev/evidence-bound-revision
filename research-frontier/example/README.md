# Synthetic Example Walkthrough (NOT a Formal Evaluation Case)

> **IMPORTANT**: All files in this `example/` directory are **synthetic** fixtures created solely to demonstrate the Skill's CLI interface, evidence provenance structure, and honest `"partial"` status handling. They do not represent any formal challenge case or ground-truth answer.

## Files
- `synthetic_corpus.jsonl`: 8 synthetic records (7 included, 1 excluded homonym `SYN-08`; 1 missing publication year `SYN-07`; calendar year `2022` intentionally unobserved).
- `synthetic_claims.json`: 3 provenance-backed claims with exact `evidence_ids`, verbatim excerpts, and verifiable `metrics`.
- `synthetic_result.json`: Example Harbor-compatible output demonstrating honest `status: "partial"` when missing year metadata and an unobserved calendar window exist.

## Run Locally

```bash
python3 scripts/trend_audit.py compute-trends --corpus example/synthetic_corpus.jsonl
python3 scripts/trend_audit.py verify-claims --claims example/synthetic_claims.json --corpus example/synthetic_corpus.jsonl
python3 scripts/trend_audit.py verify-result --result example/synthetic_result.json --corpus example/synthetic_corpus.jsonl
```
