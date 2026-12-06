# Formula Parse & Audit Skill (`formula-parse-audit`, r2)

A pure Python 3 standard-library Skill for **scientific formula parsing, provenance-grounded variable documentation, step-by-step derivation analysis, safe numerical/dimensional verification, and honest missing-evidence handling**.

## Package Contents

```text
submission/
├── SKILL.md                  # Crisp 50-60 line execution workflow & rules
├── README.md                 # CLI reference, schema gates, and quick self-check
├── scripts/
│   └── formula_audit.py      # Pure Python 3 stdlib CLI (4 subcommands)
├── references/
│   └── scorecard.md          # Rubric-aligned quality gates & C02 missing-data policy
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

1. **`parse-mathml`**: Deterministic MathML/JATS XML to LaTeX extraction (`\mathrm{...}` multi-letter sub/superscripts, clean `base_symbols`, delimiter balance check, preserved `formula_id`/`label`/`xpath`).
2. **`check-vars`**: 100% symbol coverage and provenance grounding (`explicit_source_definition`, `context_inferred`, `unreported_in_source`).
3. **`verify-numeric`**: Safe AST numeric evaluator + dimensional/unit consistency engine flagging `unit_mismatch`, `sign_flip`, `order_of_magnitude_error`, and `insufficient_evidence` (never substituting `0`).
4. **`verify-output`**: Output contract checker enforcing portable relative `sources` with 64-hex `sha256` digests, structured typed `uncertainties` (`{id, category, severity, affected_ids, description}`), and `partial`/`insufficient_evidence` gap reporting.

## Quick Self-Check (Synthetic Example)

```bash
python3 scripts/formula_audit.py parse-mathml --xml example/sample-formulas.xml.txt --out /tmp/ex_formulas.json
python3 scripts/formula_audit.py check-vars --formulas /tmp/ex_formulas.json --vars example/sample-vars.json --strict
python3 scripts/formula_audit.py verify-numeric --spec example/sample-numeric-spec.json
python3 scripts/formula_audit.py verify-output --result example/sample-result.json --strict
```
