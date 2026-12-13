---
name: formula-parse-audit
description: Ultra-lean source-grounded scientific formula parsing, elementary-function & angle/SI unit preservation, step-by-step symbolic/numerical verification, honest missing-spec handling, and single-pass non-blocking audit.
---

# Formula Parsing, Derivation & Verification Skill

Read `/input/case.json`, `/input/task.md`, and actual XML/PDF artifacts before reasoning. Never infer equations, units, or constants from stale labels, and never fabricate missing data.

## 1. Formula Parsing & Elementary-Function Integrity

1. For XML/MathML sources, optionally extract exact LaTeX and symbols via the pure-stdlib CLI:
   ```bash
   python3 /skills/weekly-skill/scripts/formula_audit.py parse-mathml --xml <path-to-xml> --out /app/work/formulas.json
   ```
2. **Never split elementary functions**: preserve `cos`, `sin`, `tan`, `exp`, `log`, `ln`, `sqrt`, `sinh`, `cosh`, `tanh`, `erf` as explicit function calls in both LaTeX (`\cos`, `\exp`, `\operatorname{erf}`) and Python/SymPy—never as implicit multiplication (`c*o*s*x`).
3. Preserve all subscripts/superscripts (`\mathrm{...}` for multi-letter labels), signs, bounds, and `eq_id`/`formula_id` verbatim with paper locators (`section`/`page`/`eq_num`).

## 2. Grounded Variables, Derivations & Angle/SI Unit Consistency

1. Anchor every `eq_id`, symbol definition, domain/assumption, and input constant to verbatim paper locators (`section`/`page`/`eq_num`), distinguishing explicit source definitions from context inference or unreported items.
2. Break derivations into numbered algebraic/logical steps with cross-formula dependencies, assumptions, approximations, and boundary conditions; label reconstructed intermediate steps explicitly.
3. **Strict angle & SI dimensional consistency**: track `dimensionless` vs angle units (`rad` vs `deg`) and SI dimensions at every step. Never plug degrees into `math.cos`/`sin`/`tan` without converting (`radians(...)` or `* pi / 180`), and never assign `rad` to a dimensionless efficiency or ratio.

## 3. Executable Numerical Verification & Honest Missing Specs

1. Run real executable Python verification (`math`/`sympy`/`numpy` or `formula_audit.py verify-numeric`) on paper benchmark values. Report exact `reproduced_value`, `reported_value`, `abs_err`, `rel_err_pct`, and `dimensional_check` (`"pass"` | `"fail"` | `"unverifiable"`). Flag `unit_mismatch`, `sign_flip`, and `order_of_magnitude_error` ($\ge 10\times$) honestly.
2. **Missing-material / C02 branch**: when formulas, constants, assumptions, or boundary conditions are absent, verify explicitly stated metrics/claims with locators, never reverse-engineer or zero-fill missing inputs, and emit `status: "partial"` (or `"insufficient_evidence"`) with non-empty `missing_spec`, `uncertainties`, and `status_reason`.

## 4. Fast Single-Pass Output & Non-Blocking Audit

1. Write canonical `/app/output/result.json` early within 50% of the 64-request / 900s budget, including verbatim `case_id`, honest `status`, all `output_contract` fields, grounded `sources`, and `uncertainties`.
2. Run **at most 1** single non-blocking audit call at the end (exits `0` by default; `--strict` exits `1`):
   ```bash
   python3 /skills/weekly-skill/scripts/formula_audit.py verify-output --result /app/output/result.json --contract /input/case.json --out /app/work/output_audit.json
   ```
3. Fix any reported errors (missing contract fields, split functions, unbalanced LaTeX, ungrounded sources, missing `missing_spec` on `partial`). References: [references/scorecard.md](references/scorecard.md), [example/README.md](example/README.md).
