# Formula Parse & Audit Skill (`formula-parse-audit`)

A lightweight, pure Python 3 standard-library Skill for **scientific formula parsing, provenance-grounded variable documentation, step-by-step derivation analysis, safe numerical/unit verification, and honest missing-evidence handling**.

## Package Contents

```text
submission/
├── SKILL.md                  # Agent execution workflow & rules
├── README.md                 # Usage, CLI reference, limits, and self-check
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

- Python 3.9+ (uses only standard library: `xml.etree.ElementTree`, `ast`, `math`, `json`, `argparse`, `re`, `pathlib`).
- Zero external packages, zero network calls, zero raw `eval()`.

## CLI Reference (`scripts/formula_audit.py`)

### 1. `parse-mathml` — Deterministic MathML/JATS Formula Extraction
```bash
python3 scripts/formula_audit.py parse-mathml \
  --xml artifacts/source-formulas.xml \
  --out /app/work/formulas.json
```
- Converts `<mfrac>`, `<msup>`, `<msub>`, `<msubsup>`, `<msqrt>`, `<mroot>`, `<mover>`, `<munder>`, `<munderover>`, `<mtable>`, `<mfenced>`, and Greek/math Unicode symbols into clean LaTeX.
- Extracts normalized symbol inventories, checks balanced `{}` / `()` / `[]` / `\left`–`\right`, and preserves exact `formula_id`, `container_id`, `math_id`, `label`, and `xpath` locators.
- Handles empty or formula-free XML snapshots cleanly (`status: "no_formulas_found"`, `formula_count: 0`) without crashing.

### 2. `check-vars` — Variable Coverage & Provenance Audit
```bash
python3 scripts/formula_audit.py check-vars \
  --formulas /app/work/formulas.json \
  --vars /app/work/variables.json \
  --out /app/work/vars_audit.json \
  [--strict]
```
- Verifies that every symbol extracted from parsed formulas appears in the variable table.
- Enforces provenance tags: `explicit_source_definition`, `context_inferred`, or `unreported_in_source`.
- Flags any `explicit_source_definition` lacking a non-empty `source_locator` or `definition`.

### 3. `verify-numeric` — Safe AST Numerical & Unit Anomaly Verifier
```bash
python3 scripts/formula_audit.py verify-numeric \
  --spec /app/work/numeric_spec.json \
  --out /app/work/numeric_audit.json \
  [--strict]
```
- Safe AST evaluator supporting `+ - * / **` and `sqrt, exp, log, log10, sin, cos, tan, abs, pi, e` (blocks attribute access, imports, lambdas, and arbitrary calls).
- Compares computed values against reported values with configurable `rel_tol` / `abs_tol`.
- Automatically flags `sign_flip` and `order_of_magnitude_error` ($\ge 10\times$ discrepancy, e.g. unit conversion errors).
- Strictly returns `status: "insufficient_evidence"` whenever any required input is missing or `null` — **never substitutes `0`**.

### 4. `verify-output` — Output Contract Verification
```bash
python3 scripts/formula_audit.py verify-output \
  --result /app/output/result.json \
  --contract /input/case.json \
  --out /app/work/output_audit.json \
  [--strict]
```
- Verifies `case_id`, `status`, `sources` (with non-empty locators), `uncertainties`, and all required `output_contract` fields.
- Enforces that `partial` and `insufficient_evidence` results explicitly list missing items (`missing_items`) and uncertainties.

## Handling Missing-Material Cases (C02 Pattern)

When a snapshot omits formula representations, per-item predictions, or recomputable raw data:
1. Verify all explicitly reported metrics, conditions, and text claims with exact locators.
2. Set `status` to `"partial"` or `"insufficient_evidence"`.
3. Explicitly list every absent item in `missing_items` and `uncertainties`.
4. **Never** reverse-engineer hidden formulas or fill unknown inputs with `0`.

## Limitations & Failure Modes

- `parse-mathml` targets Presentation MathML and JATS XML (`<disp-formula>`, `<inline-formula>`, `<math>`, `<tex-math>`). Rasterized formula images inside PDFs require direct PDF reading/transcription before running `check-vars` and `verify-numeric`.
- `verify-numeric` evaluates scalar real-valued expressions; matrix/symbolic algebra should be decomposed into scalar check points before verification.

## Quick Self-Check (Synthetic Example)

```bash
python3 scripts/formula_audit.py parse-mathml --xml example/sample-formulas.xml.txt --out /tmp/ex_formulas.json
python3 scripts/formula_audit.py check-vars --formulas /tmp/ex_formulas.json --vars example/sample-vars.json --strict
python3 scripts/formula_audit.py verify-numeric --spec example/sample-numeric-spec.json
python3 scripts/formula_audit.py verify-output --result example/sample-result.json --strict
```
