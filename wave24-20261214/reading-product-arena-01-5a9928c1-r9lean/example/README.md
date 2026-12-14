# Minimal Illustrative Example (`[EXAMPLE ONLY]`)

> **Notice**: All files in this directory are synthetic illustrative examples demonstrating the CLI interface, glossary locking, and bilingual paragraph alignment format. They are NOT formal benchmark answers.

## Files
- `input_sample.json`: Minimal 3-paragraph synthetic scientific excerpt with a chemical formula, p-value, unit, citation, and LaTeX equation.
- `expected_output_example.json`: Illustrative bilingual aligned output matching the input sample.

## Running the Example Audit

```bash
python3 /skills/weekly-skill/scripts/translation_audit.py audit \
  --result example/expected_output_example.json \
  --source example/input_sample.json \
  --strict
```
