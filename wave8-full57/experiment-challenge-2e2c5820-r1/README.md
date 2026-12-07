# Experimental Feasibility Assessment Skill

A source-grounded, deterministic-audit-backed Skill for multi-dimensional **Experimental Feasibility Assessment** (`实验方案可行性评估`).

## Scope & Boundaries
- **In Scope**: Auditing experimental protocols and 3-version candidate plans (`versioned_feasibility_review`) against 7 constraint categories (hypotheses/variables & first-principles validity, controls, 4-state equipment/materials, step-by-step time/cost/sample arithmetic, finite parameter domains & sensitivity, risk/exception fallback trees, and ethics/biosafety compliance), producing independently verifiable Go / Conditional-Go / No-Go / Insufficient-Information verdicts.
- **Out of Scope**: Executing lab runs, analyzing measured post-experiment datasets, writing literature reviews or manuscripts, or fabricating vendor quotes, lab inventories, or regulatory approvals.

## Package Contents
- `SKILL.md`: Concise domain-first operational workflow and CLI invocation contract.
- `scripts/feasibility_audit.py`: Pure Python 3.9+ standard-library deterministic auditor (`inventory`, `calc-check`, `verify`).
- `references/feasibility_checklist.md`: Detailed 7-category rubric, 4-state resource classification, arithmetic formulas, and verdict decision tree.
- `example/`: Minimal synthetic 3-version `versioned_feasibility_review` case and illustrative output (`synthetic_example: true`).

## Environment & Dependencies
- **Runtime**: Python 3.9+ standard library only (zero third-party pip packages required).
- **Non-Blocking Default**: `feasibility_audit.py` exits `0` by default and emits structured JSON (`ok`, `error_count`, `warning_count`, `errors`, `warnings`, `summary`). Pass `--strict` to exit `1` on hard scientific, arithmetic, domain, blocker-verdict, or anti-fabrication errors.

## Usage
```bash
# 1. Inventory all input files and SHA-256 digests
python3 /skills/weekly-skill/scripts/feasibility_audit.py inventory /input -o /app/work/inventory.json

# 2. Verify run/batch/schedule/cost/sample arithmetic and blocker calibration
python3 /skills/weekly-skill/scripts/feasibility_audit.py calc-check /app/output/result.json -o /app/work/calc-audit.json

# 3. Full feasibility verification against native case.json output_contract
python3 /skills/weekly-skill/scripts/feasibility_audit.py verify /app/output/result.json --contract /input/case.json -o /app/work/verify-audit.json
```

## Self-Check & Failure Handling
- Missing input files, omitted protocol parameters, or unprovided pricing/inventory are never assumed satisfied; they are logged in `uncertainties` and `confirmation_items` and reflected in honest `status` (`needs_verification`, `partial`, `partial_with_conflicts`, `insufficient_evidence`).
- Prospective organizer resource/price/booking contracts are strictly marked `prospective_only: true` and `is_measured_future_response: false`.
