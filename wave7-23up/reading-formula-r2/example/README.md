# Synthetic Minimal Invocation Example

> **Notice:** All files in this directory are **synthetic illustrative examples** created solely to demonstrate CLI interfaces and expected schemas. They are **not** formal test cases or prepared competition answers.

## Files

- `sample-formulas.xml.txt`: Minimal synthetic JATS/MathML XML with `\alpha_{\mathrm{eff}}`, `c_p`, `<msubsup>`, `<msqrt>`, and `<mfrac>`.
- `sample-vars.json`: Synthetic variable table demonstrating `explicit_source_definition`, `context_inferred`, and `unreported_in_source`.
- `sample-numeric-spec.json`: Synthetic numeric verification spec covering exact match with units, `unit_mismatch`, `sign_flip`, and `null` input returning `insufficient_evidence`.
- `sample-result.json`: Synthetic illustrative `result.json` with portable relative `sources` + 64-hex `sha256` and structured typed `uncertainties`.

## Run the Example End-to-End

```bash
python3 scripts/formula_audit.py parse-mathml --xml example/sample-formulas.xml.txt --out /tmp/sample_formulas.json
python3 scripts/formula_audit.py check-vars --formulas /tmp/sample_formulas.json --vars example/sample-vars.json --strict
python3 scripts/formula_audit.py verify-numeric --spec example/sample-numeric-spec.json
python3 scripts/formula_audit.py verify-output --result example/sample-result.json --strict
```
