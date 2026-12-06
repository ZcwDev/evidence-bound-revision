---
name: formula-parse-audit
description: Source-grounded scientific formula parsing, MathML-to-LaTeX structural reconstruction, provenance-tagged variable tables, step-by-step derivation analysis, safe AST numerical/dimensional verification, and honest missing-evidence handling for academic papers (XML/MathML/PDF).
---

# Formula Parsing, Derivation & Numerical Verification Skill

Parse scientific formulas, ground every symbol to source definitions, analyze derivations, and verify reported numbers/units strictly from `/input/` files. Never infer domain, equations, or units from stale labels, and never fabricate missing data.

## 1. Scope & Deterministic MathML Parsing

1. Read `/input/case.json`, `/input/task.md` (if present), and inventory all XML/PDF/text artifacts. Compute SHA-256 digests and record portable relative paths (no absolute paths or `..`).
2. Run the bundled pure-stdlib CLI (`/skills/weekly-skill/scripts/formula_audit.py` in Harness) on XML formula sources:
   ```bash
   python3 scripts/formula_audit.py parse-mathml --xml <path-to-xml> --out /app/work/formulas.json
   ```
3. Verify `balance_ok: true`, clean `\mathrm{...}` multi-letter sub/superscripts (e.g., `\alpha_{\mathrm{eff}}`), clean `base_symbols` (no leaked subscript tokens), and preserved `formula_id`/`label`/`xpath`. For PDF-only cases, transcribe directly with page/equation locators.
4. Work in `/app/work`, checkpoint `/app/output/result.json` early, and refine within the 64-request / 900s budget.

## 2. Variable Grounding, Derivation & Numerical/Unit Verification

1. **Variable table (`/app/work/variables.json`)**: Cover 100% of extracted symbols with `symbol`, `definition`, `units` (explicit, `"dimensionless"`, or `"unreported"`—never guess), `range_or_domain`, `provenance` (`explicit_source_definition` | `context_inferred` | `unreported_in_source`), and `source_locator` (mandatory for `explicit_source_definition`). Audit with:
   ```bash
   python3 scripts/formula_audit.py check-vars --formulas /app/work/formulas.json --vars /app/work/variables.json --out /app/work/vars_audit.json --strict
   ```
2. **Step-by-step derivation**: Break derivations into numbered algebraic/logical steps citing cross-formula dependencies, assumptions/approximations, boundary/validity conditions, and source locators. Label skipped intermediate algebra as reconstruction.
3. **Safe numerical & dimensional check**: Build `/app/work/numeric_spec.json` (`check_id`, `expression`, `inputs`, `input_units`, `reported_value`, `units`/`reported_units`, `rel_tol`) and run:
   ```bash
   python3 scripts/formula_audit.py verify-numeric --spec /app/work/numeric_spec.json --out /app/work/numeric_audit.json
   ```
   Report all `verified`, `mismatch`, `unit_mismatch`, `sign_flip`, `order_of_magnitude_error` ($\ge 10\times$), and `insufficient_evidence` findings honestly. Never substitute `0` for missing or `null` inputs.

## 3. Missing-Material Branch (C02 Pattern)

When `parse-mathml` returns `no_formulas_found`/`empty_file` or raw inputs/predictions are absent:
1. Verify all explicitly stated metrics, sample sizes, conditions, and text claims with exact locators.
2. Never reverse-engineer hidden equations, invent per-item numbers, or zero-fill missing inputs.
3. Set `status` to `"partial"` or `"insufficient_evidence"`, and populate `missing_items`, structured `uncertainties`, and `status_reason`.

## 4. Output Contract & Self-Audit

Run the strict contract verifier before finishing and fix every error until `passed: true`:
```bash
python3 scripts/formula_audit.py verify-output --result /app/output/result.json --contract /input/case.json --out /app/work/output_audit.json --strict
```

`/app/output/result.json` MUST contain:
- `case_id` (verbatim), honest `status` (`completed` | `answered` | `partial` | `insufficient_evidence`), and all `output_contract` required fields.
- `sources[]`: each object has portable relative `path` (no absolute paths or `..`), 64-hex `sha256`, and non-empty `locator`.
- `uncertainties[]`: structured objects `{id, category, severity, affected_ids, description}` (non-empty for `partial`/`insufficient_evidence`).
- `missing_items` and `status_reason` whenever `status` is `partial` or `insufficient_evidence`.

## 5. References

- Quality gates & schema details: [references/scorecard.md](references/scorecard.md)
- Synthetic examples (illustrative only): [example/README.md](example/README.md)
