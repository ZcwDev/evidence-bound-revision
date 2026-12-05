# Synthetic Minimal Invocation Example

> **Notice:** All files in this directory are **synthetic illustrative examples** created solely to demonstrate CLI interfaces and expected schemas. They are **not** formal test cases, whiteboards, or prepared competition answers.

## Files

- `sample-formulas.xml.txt`: Minimal synthetic JATS/MathML XML with a display equation (`eq-synth-1`) containing `<mfrac>`, `<msubsup>`, `<msqrt>`, and Greek symbols.
- `sample-vars.json`: Synthetic variable table showing `explicit_source_definition`, `context_inferred`, and `unreported_in_source`.
- `sample-numeric-spec.json`: Synthetic numeric verification spec covering an exact match, a sign flip, a 100x unit mismatch, and a `null` input returning `insufficient_evidence`.
- `sample-result.json`: Synthetic illustrative `result.json` passing `verify-output`.

## Run the Example End-to-End

```bash
python3 scripts/formula_audit.py parse-mathml --xml example/sample-formulas.xml.txt --out /tmp/sample_formulas.json
python3 scripts/formula_audit.py check-vars --formulas /tmp/sample_formulas.json --vars example/sample-vars.json --strict
python3 scripts/formula_audit.py verify-numeric --spec example/sample-numeric-spec.json
python3 scripts/formula_audit.py verify-output --result example/sample-result.json --strict
```
