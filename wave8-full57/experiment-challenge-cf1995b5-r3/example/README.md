# Minimal Synthetic Invocation Example (Illustrative Only)

> **Notice**: All files in `example/` are synthetic illustrative examples demonstrating the interface, arithmetic verification, and 3-version candidate protocol structure. They are **not** formal case answers, real lab runs, vendor quotes, or safety approvals.

## Files
- `sample_case.json` — Minimal synthetic case input with `case_id`, prospective resource/price/booking contract, and `output_contract`.
- `sample_result.json` — Minimal synthetic illustrative output with 3 versioned candidate plans (`v1`, `v2`, `v3`), verified dilution & schedule/cost math, confounder-matched controls, QC gates, hazard controls, and `change_records`.

## Invocation Example (Harbor Sandbox)
```bash
python3 /skills/weekly-skill/scripts/protocol_audit.py verify \
  /skills/weekly-skill/example/sample_result.json \
  --contract /skills/weekly-skill/example/sample_case.json \
  --strict
```
