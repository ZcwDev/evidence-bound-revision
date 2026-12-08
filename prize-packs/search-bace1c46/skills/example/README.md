# Minimal Illustrative Example (示例)

> **Notice**: Files in this directory are **illustrative examples only** (`is_example: true`), provided to demonstrate the CLI interface, native-contract fields, per-paper evidence localization, and non-blocking audit flow. They are NOT formal evaluation case outputs.

## Run Locally

```bash
python3 /skills/weekly-skill/scripts/quality_audit.py route --design rct
python3 /skills/weekly-skill/scripts/quality_audit.py grade --design rct --downgrades 1 --upgrades 0
python3 /skills/weekly-skill/scripts/quality_audit.py audit /skills/weekly-skill/example/expected_output_example.json --input-case /skills/weekly-skill/example/input_sample.json --strict
```

The expected output shows a full-text RCT with all five RoB 2 domains and a native-contract `evidence_citations` list, plus an abstract-only ROBINS-I cohort with all seven domains marked `insufficient_information`, `status: "partial"`, and `pooling_decision: "not_pooled"`.
