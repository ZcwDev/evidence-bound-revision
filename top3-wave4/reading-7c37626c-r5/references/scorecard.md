# Formula Audit Scorecard & Quality Gates (r5)

This reference maps the four core evaluation pillars and output schema gates enforced by `SKILL.md` and `scripts/formula_audit.py`.

## Four Core Pillars

| Pillar | Requirement | Automated / Process Gate |
|---|---|---|
| **认得准 (Accurate Structure)** | Subscripts, superscripts, fractions, roots, matrices, Greek symbols, and elementary functions (`cos`, `sin`, `tan`, `exp`, `log`, `ln`, `sqrt`, `sinh`, `cosh`, `tanh`, `erf`) preserved verbatim without splitting into `c*o*s*x`. | `formula_audit.py parse-mathml` coalesces split `<mi>` function tokens, keeps `\mathrm{...}` multi-letter sub/superscripts, clean `base_symbols`, `balance_ok: true`, and preserved `formula_id`/`label`/`xpath`. |
| **讲得清 (Grounded Variables)** | Every symbol, constant, domain, and assumption anchored to verbatim paper locators (`section`/`page`/`eq_num`); explicit definitions distinguished from inference and unreported items. | `formula_audit.py check-vars` enforces 100% symbol coverage, valid provenance (`explicit_source_definition` / `context_inferred` / `unreported_in_source`), and non-empty `source_locator`. |
| **推得顺 (Checkable Derivation)** | Multi-step derivation with explicit assumptions, approximations, boundary conditions, cross-formula dependencies, and step-by-step SI & angle-unit consistency. | Numbered derivation steps citing dependency IDs, assumptions, bounds, and source locators; skipped algebra labeled as reconstruction. |
| **算得回 (Reproducible Verification)** | Executable numerical & dimensional recomputation tracking `rad` vs `deg` vs `dimensionless`, SI dimensions, sign flips, and $\ge 10\times$ order-of-magnitude errors. | `formula_audit.py verify-numeric` safe AST evaluator reports `reproduced_value`, `reported_value`, `abs_err`, `rel_err_pct`, `dimensional_check` (`pass`/`fail`/`unverifiable`), and flags split functions, `deg`-in-trig, `rad`-vs-`dimensionless`, and `missing_spec` (`partial`). |

## Single-Pass Non-Blocking Output Audit (`verify-output`)

- Default mode exits `0` with structured JSON diagnostics; `--strict` exits `1` on any error.
- Enforces verbatim `case_id`, honest `status`, all `output_contract` required fields, grounded `sources` (non-empty strings or portable relative-path objects with locators; 64-hex `sha256` validated when present), `uncertainties`, balanced LaTeX, and zero split-function corruption (`c*o*s`, `s*i*n`, `e*x*p`).
- When `status` is `"partial"` or `"insufficient_evidence"`, requires non-empty `missing_spec` (or `missing_items`) and `uncertainties`.
