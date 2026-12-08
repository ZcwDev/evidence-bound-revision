# Experimental Protocol Generation & Optimization (`experimental-protocol-gen-opt`)

A source-grounded Skill for generating, comparing, and iteratively optimizing executable, schedulable, peer-reviewable experimental protocols under real resource, parameter, control, and safety constraints.

## Scope & Boundaries
- **In scope**: Translating research objectives, scientific sources, and organizer prospective resource/price/booking contracts into testable hypotheses, operationalized variables, confounder-matched controls, executable steps, verified stoichiometry/dilution and schedule-cost arithmetic, 3 versioned candidate plans (`v1`/`v2`/`v3`) with before/after optimization deltas, QC checkpoints, hazard controls, and confirmation gates.
- **Out of scope**: Full literature reviews, downstream statistical modeling/data analysis, manuscript drafting, or replacing institutional biosafety/chemical-safety/IRB/IACUC approvals. Planning outputs are explicitly prospective (`prospective_only: true`) and never claimed as executed lab runs, vendor quotes, or measured future responses.

## Package Layout
- `SKILL.md` — Core domain instructions, edge-case rules, and sandbox CLI workflow.
- `scripts/protocol_audit.py` — Pure Python 3.9+ stdlib deterministic auditor (`inventory`, `calc-check`, `verify`).
- `references/rubric_checklist.md` — Reusable 6-element peer-review checklist and quantitative verification formulas.
- `example/` — Minimal synthetic 3-version protocol example (`sample_case.json`, `sample_result.json`, `README.md`) illustrating interface structure only.

## Deterministic CLI Usage
In the Harbor sandbox, invoke the auditor via its installed path:

```bash
python3 /skills/weekly-skill/scripts/protocol_audit.py inventory /input -o /app/work/inventory.json
python3 /skills/weekly-skill/scripts/protocol_audit.py calc-check /app/output/result.json -o /app/work/calc-audit.json
python3 /skills/weekly-skill/scripts/protocol_audit.py verify /app/output/result.json --contract /input/case.json -o /app/work/verify-audit.json
```

### Design Guarantees (Contract-Friendly & Non-Blocking)
- **Exit code**: Exits `0` by default with structured JSON `{ok, status, summary, errors, warnings}`. Pass `--strict` in CI/unit tests to exit `1` when hard errors exist.
- **Path & schema flexibility**: Accepts `/input/...`, `/app/...`, and relative POSIX paths; accepts plain-string or object entries in `sources[]` and `uncertainties[]`; honors native `output_contract` fields verbatim; verifies `sha256` only when declared.
- **Hard errors**: Reserved strictly for true scientific, calculation, safety, and executability failures (`C1V1=C2V2` or volume conservation errors, insufficient downstream stock volume `< 1.10x` demand without fresh per-plate batch spec, schedule/budget math mismatches, `RPM` without `RCF` or `rotor_radius_cm`, missing controls or controls with `n_tech < 3`, technical-vs-biological replicate conflation, cross-plate batches lacking drift-bridge justification, unresolved biochemical/matrix incompatibility, high-hazard EHS categories or lab hazard reagents lacking PPE/engineering/waste controls, vague non-executable steps, missing optimization delta rationale, or fabricated future responses).

## Exception Handling
- **Missing inputs / unverified specs**: Log in `uncertainties` and `confirmation_items`, set `status` to `needs_verification` or `partial`.
- **Constraint conflicts / infeasible domains**: Flag `infeasible_domain` or `budget_cap_exceeded` / `time_cap_exceeded`, set `feasible: false` and `status: "partial_with_conflicts"`, and provide explicit degradation/escalation/abort paths.
- **Runtime / tool failures**: Distinguish missing materials, unresolvable judgments, and execution failures explicitly in `uncertainties`.
