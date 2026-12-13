# Formula Parse & Audit Skill (`formula-parse-audit`, r5)

An ultra-lean pure Python 3 standard-library Skill for **scientific formula parsing, elementary-function & angle/SI unit preservation, grounded variable/derivation analysis, executable numerical verification, and single-pass non-blocking output audit**.

## Package Contents

```text
submission/
├── SKILL.md                  # Ultra-lean (<= 48 lines) single-pass workflow & rules
├── README.md                 # CLI reference, schema gates, and quick self-check
├── scripts/
│   └── formula_audit.py      # Pure Python 3 stdlib CLI (4 subcommands, non-blocking default)
├── references/
│   └── scorecard.md          # Rubric-aligned quality gates & missing-spec policy
└── example/                  # Synthetic minimal invocation example (NOT a formal case)
    ├── README.md
    ├── sample-formulas.xml.txt
    ├── sample-vars.json
    ├── sample-numeric-spec.json
    └── sample-result.json
```

## Requirements

- Python 3.9+ (standard library only: `xml.etree.ElementTree`, `ast`, `math`, `json`, `argparse`, `re`, `pathlib`).
- Zero external packages, zero network calls, zero raw `eval()`.

## CLI Reference (`scripts/formula_audit.py`)

1. **`parse-mathml`**: Deterministic MathML/JATS XML to LaTeX extraction coalescing split elementary functions (`cos`, `sin`, `tan`, `exp`, `log`, `ln`, `sqrt`, `sinh`, `cosh`, `tanh`, `erf`), preserving `\mathrm{...}` multi-letter sub/superscripts, clean `base_symbols`, delimiter balance, and `formula_id`/`label`/`xpath`.
2. **`check-vars`**: 100% symbol coverage and provenance grounding (`explicit_source_definition`, `context_inferred`, `unreported_in_source`).
3. **`verify-numeric`**: Safe AST numeric evaluator + SI/angle dimensional engine tracking `rad` vs `deg` vs `dimensionless`, reporting `reproduced_value`, `reported_value`, `abs_err`, `rel_err_pct`, `dimensional_check` (`pass`|`fail`|`unverifiable`), flagging split functions (`c*o*s*x`), `unit_mismatch`, `sign_flip`, `order_of_magnitude_error`, and missing constants (`status: "partial"`, `missing_spec`).
4. **`verify-output`**: Non-blocking (exit `0` default; `--strict` exits `1`) output contract checker validating `case_id`, `status`, `sources`, `uncertainties`, `missing_spec`, LaTeX balance, and elementary-function integrity.

## Quick Self-Check (Synthetic Example)

```bash
python3 scripts/formula_audit.py parse-mathml --xml example/sample-formulas.xml.txt --out /tmp/ex_formulas.json
python3 scripts/formula_audit.py check-vars --formulas /tmp/ex_formulas.json --vars example/sample-vars.json
python3 scripts/formula_audit.py verify-numeric --spec example/sample-numeric-spec.json
python3 scripts/formula_audit.py verify-output --result example/sample-result.json
```
