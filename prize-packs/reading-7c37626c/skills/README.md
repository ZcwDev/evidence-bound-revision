# Formula Parse & Audit Skill (`formula-parse-audit`, r4)

A pure Python 3.9+ standard-library Skill for **exact scientific formula parsing, provenance-grounded symbol glossaries, step-by-step derivation analysis with limiting-case checks, safe numerical/dimensional verification, and honest missing-evidence handling**.

r4 keeps r2's provenance discipline (`is_reconstruction`, XPath locators, `reported_value: null` for computed-only results, structured `uncertainties`) and adds r3's limiting-case/scaling engine, with these corrections:

- `reported_value` is never populated with a locally recomputed number. The CLI returns `misgrounded_reported_value`, and `verify-output` flags a "reported" value that exactly matches a sibling check's `computed_value` without a `reported_value_source`.
- Units and domains carry separate provenance axes (`units_provenance`, `domain_provenance`), so a dimensionally inferred metre and an inferred positivity domain cannot be sold as explicit source statements.
- Every numeric check is expected to carry `source_locator`, `rel_tol`, and `abs_tol`; `verify-output` warns when one is missing.
- Derivation self-dependencies are reported, and `missing_inputs` must list missing governing relations as well as missing values.

## Package Contents

```text
submission/
├── SKILL.md                  # 48-56 line execution workflow & rules
├── README.md                 # CLI reference, gates, limits, and self-check
├── scripts/
│   └── formula_audit.py      # Pure Python 3.9+ stdlib CLI (5 subcommands)
├── references/
│   └── scorecard.md          # Pillar-to-gate scorecard & missing-material policy
└── example/                  # Synthetic illustrative example (not a formal case)
    ├── README.md
    ├── sample-formulas.xml.txt
    ├── sample-vars.json
    ├── sample-numeric-spec.json
    └── sample-result.json
```

## Requirements

- Python 3.9+ (standard library only: `xml.etree.ElementTree`, `ast`, `math`, `json`, `argparse`, `re`, `pathlib`).
- Zero external packages, zero network calls, zero raw `eval()`.
- The evaluator installs the Skill under `/skills/weekly-skill`; every command below uses that absolute path.

## CLI Reference (`/skills/weekly-skill/scripts/formula_audit.py`)

1. **`parse-mathml`** — MathML/JATS to LaTeX with `\mathrm{...}` multi-letter sub/superscripts, clean `base_symbols`, balanced-delimiter checks, `equation_index`, `has_bounds`, and `<xref>` parity.
   ```bash
   python3 /skills/weekly-skill/scripts/formula_audit.py parse-mathml --xml /input/artifacts/source-formulas.xml --out /app/work/formulas.json
   ```
2. **`check-vars`** — 100% symbol coverage, definition provenance (`explicit_source_definition` | `context_inferred` | `unreported_in_source`), separate `units_provenance`/`domain_provenance` axes, and mandatory `source_locator` for explicit definitions.
   ```bash
   python3 /skills/weekly-skill/scripts/formula_audit.py check-vars --formulas /app/work/formulas.json --vars /app/work/variables.json --out /app/work/vars_audit.json
   ```
3. **`verify-numeric`** — safe AST evaluation, dimensional algebra, and optional `limiting_cases` (zero limits, linear doubling, `t -> 4t => L -> 2L`). Statuses: `verified`, `computed_only`, `mismatch`, `unit_mismatch`, `misgrounded_reported_value`, `insufficient_evidence`. Every result echoes `limiting_case_summary`.
   ```bash
   python3 /skills/weekly-skill/scripts/formula_audit.py verify-numeric --spec /app/work/numeric_spec.json --out /app/work/numeric_audit.json
   ```
4. **`check-refs`** — equation-label parity, LaTeX brace balance, dangling cross-formula references, and trivial derivation self-dependencies.
   ```bash
   python3 /skills/weekly-skill/scripts/formula_audit.py check-refs --result /app/output/result.json --formulas /app/work/formulas.json --out /app/work/refs_audit.json
   ```
5. **`verify-output`** — contract-friendly verifier for `case_id`, `status`, required `output_contract` fields, `sources[]` (strings or objects; `sha256` validated only if present), `uncertainties[]` (strings or objects), `missing_items` for partial cases, reference parity, and reported-value grounding.
   ```bash
   python3 /skills/weekly-skill/scripts/formula_audit.py verify-output --result /app/output/result.json --contract /input/case.json --formulas /app/work/formulas.json --out /app/work/output_audit.json
   ```

## Non-Blocking Defaults

Every audit exits `0` by default and prints structured JSON with `errors` and `warnings`. Missing or malformed input files return an error object instead of a traceback. Add `--strict` only in CI or unit tests, where an audit failure should stop the pipeline.

## Quick Self-Check (Synthetic Example)

```bash
python3 /skills/weekly-skill/scripts/formula_audit.py parse-mathml --xml /skills/weekly-skill/example/sample-formulas.xml.txt --out /tmp/ex_formulas.json
python3 /skills/weekly-skill/scripts/formula_audit.py check-vars --formulas /tmp/ex_formulas.json --vars /skills/weekly-skill/example/sample-vars.json
python3 /skills/weekly-skill/scripts/formula_audit.py verify-numeric --spec /skills/weekly-skill/example/sample-numeric-spec.json
python3 /skills/weekly-skill/scripts/formula_audit.py check-refs --result /skills/weekly-skill/example/sample-result.json --formulas /tmp/ex_formulas.json
python3 /skills/weekly-skill/scripts/formula_audit.py verify-output --result /skills/weekly-skill/example/sample-result.json --formulas /tmp/ex_formulas.json
```

## Scope & Limitations

- Deterministic MathML parsing needs XML/MathML input (`source-formulas.xml` or `publisher-source.xml`); scanned PDF-only formulas are transcribed by the Agent with page/equation locators.
- Dimensional algebra covers standard SI base/derived units, metric prefixes, and common scientific units; unknown custom units are reported cleanly instead of crashing.
- Never fabricates missing formulas or zero-fills missing numeric inputs.
