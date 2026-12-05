# Synthetic Interface Example

> **NOTICE (SYNTHETIC EXAMPLE ONLY)**: All files in this `example/` directory are synthetic demonstration fixtures constructed solely to illustrate the Skill's input/output schemas and `scripts/deep_research_audit.py` CLI usage. They are **not** formal competition test cases, whiteboards, or pre-written answers.

## Scenario Illustrated
- `sources/src_01_alpha_trial.txt` & `sources/src_02_alpha_followup.txt`: Two synthetic reports of the **same** underlying study (`STUDY-SYN-01`), illustrating study-level deduplication (`unique_study_count = 1` for these two records).
- `sources/src_03_beta_cohort.txt`: A second synthetic study (`STUDY-SYN-02`) reporting a conflicting outcome under different operating conditions, illustrating the explicit conflict matrix.
- `src_04_missing_appendix`: Declared as `unavailable` (missing file), blocked from supporting positive claims, and causing `result.json` to honestly report `status: "partial"`.
- `SQ-3`: Explicitly marked `insufficient_evidence` due to missing long-term durability data.

## Run Locally
```bash
python3 scripts/deep_research_audit.py intake --sources-dir example/sources
python3 scripts/deep_research_audit.py verify-synthesis --synthesis example/synthesis.json --sources-dir example/sources
python3 scripts/deep_research_audit.py verify-result --result example/result.json --synthesis example/synthesis.json
```
