# Synthetic Example (Not a Formal Case Output)

> **NOTICE**: Every file in this `example/` directory is a minimal **synthetic illustration** showing the expected JSON schemas and CLI workflow for `scripts/slides_audit.py`. It is **not** a formal test case answer or benchmark result.

## Files

- `slide_plan.json` — Minimal 3-slide academic talk plan (question, claim, layout, speaking time, source locator).
- `evidence.json` — Matching slide-by-slide evidence map with source locators and numeric metrics for `verify-grounding`.
- `result.json` — Example Harbor-compliant `result.json` for `verify-result`.

## Illustrative CLI Commands

```bash
# 1. Inspect an edited deck and its rendered preview directory
python3 ../scripts/slides_audit.py inspect-pptx \
  --pptx /app/output/example_deck.pptx \
  --preview-dir /app/output

# 2. Verify slide numeric claims against evidence.json
python3 ../scripts/slides_audit.py verify-grounding \
  --pptx /app/output/example_deck.pptx \
  --evidence example/evidence.json

# 3. Validate result.json contract fields
python3 ../scripts/slides_audit.py verify-result \
  --result example/result.json
```
