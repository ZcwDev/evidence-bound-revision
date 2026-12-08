# Synthetic Example (Not a Formal Case Output)

> **NOTICE**: Every file in this `example/` directory is a minimal **synthetic illustration** showing the expected JSON schemas and CLI workflow for `/skills/weekly-skill/scripts/slides_audit.py`. It is **not** a formal test case answer or benchmark result.

## Files

- `slide_plan.json` — Minimal 3-slide academic talk plan (question, claim, layout, speaking time, source locator, page-number slot, shared grid).
- `evidence.json` — Matching slide-by-slide evidence map with source locators and numeric metrics for `verify-grounding`.
- `result.json` — Example Harbor-compliant `result.json` for `verify-result`, including `slide_numbering`.

## Illustrative CLI Commands

```bash
# 1. Inspect an edited deck and its rendered preview directory (non-blocking by default; pass --strict for exit 1 on errors)
python3 /skills/weekly-skill/scripts/slides_audit.py inspect-pptx \
  --pptx /app/output/example_deck.pptx \
  --preview-dir /app/output

# 2. Verify slide numeric claims and on-slide/footer source locators against evidence.json
python3 /skills/weekly-skill/scripts/slides_audit.py verify-grounding \
  --pptx /app/output/example_deck.pptx \
  --evidence /skills/weekly-skill/example/evidence.json

# 3. Validate result.json contract fields (honors native output_contract verbatim)
python3 /skills/weekly-skill/scripts/slides_audit.py verify-result \
  --result /skills/weekly-skill/example/result.json
```
