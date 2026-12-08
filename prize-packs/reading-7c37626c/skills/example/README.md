# Synthetic Minimal Invocation Example

> **Notice:** All files in this directory are **synthetic illustrative examples** created solely to demonstrate CLI interfaces and expected schemas. They are **not** formal test cases or prepared competition answers.

## Files

- `sample-formulas.xml.txt`: minimal synthetic JATS/MathML XML with `\alpha_{\mathrm{eff}}`, `c_p`, `<msubsup>`, `<msqrt>`, and `<mfrac>`.
- `sample-vars.json`: synthetic variable table demonstrating definition provenance plus separate `units_provenance` and `domain_provenance` axes, including `dimensionally_inferred` and `inferred` cases.
- `sample-numeric-spec.json`: synthetic numeric spec covering a source-reported match with a `limiting_cases` spot check, `unit_mismatch`, `sign_flip`, a `null` input returning `insufficient_evidence`, and a negative example where a computed value is falsely tagged as reported (`misgrounded_reported_value`).
- `sample-result.json`: synthetic illustrative `result.json` with grounded `sources`, derivation `depends_on` parity, one source-reported check, one `computed_only` check with a limiting-case result, and honest `uncertainties`.

## Run the Example End-to-End

```bash
python3 /skills/weekly-skill/scripts/formula_audit.py parse-mathml --xml /skills/weekly-skill/example/sample-formulas.xml.txt --out /tmp/sample_formulas.json
python3 /skills/weekly-skill/scripts/formula_audit.py check-vars --formulas /tmp/sample_formulas.json --vars /skills/weekly-skill/example/sample-vars.json
python3 /skills/weekly-skill/scripts/formula_audit.py verify-numeric --spec /skills/weekly-skill/example/sample-numeric-spec.json
python3 /skills/weekly-skill/scripts/formula_audit.py check-refs --result /skills/weekly-skill/example/sample-result.json --formulas /tmp/sample_formulas.json
python3 /skills/weekly-skill/scripts/formula_audit.py verify-output --result /skills/weekly-skill/example/sample-result.json --formulas /tmp/sample_formulas.json
```

Expected: `parse-mathml` returns `status: "ok"`; `check-vars` passes with no warnings; `verify-numeric` returns `verified`, `unit_mismatch`, `mismatch` (sign flip), `insufficient_evidence`, and `misgrounded_reported_value` for the five checks; `check-refs` and `verify-output` pass. The example spec is intentionally non-strict so the negative cases do not stop the run.
