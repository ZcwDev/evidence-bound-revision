# Formula Audit Scorecard & Quality Gates

This reference maps the four core evaluation pillars and five scoring dimensions to concrete, verifiable gates enforced by `SKILL.md` and `scripts/formula_audit.py`.

## Four Core Pillars

| Pillar | Requirement | Automated / Process Gate |
|---|---|---|
| **认得准 (Accurate Structure)** | Subscripts, superscripts, fractions, roots, matrices, fences, Greek symbols, and equation IDs preserved without merging or dropping terms. | `formula_audit.py parse-mathml` deterministic MathML-to-LaTeX + `balance_ok: true` + preserved `formula_id`, `label`, `xpath`. |
| **讲得清 (Grounded Variables)** | Every symbol mapped to source definition, units, and domain; explicit definitions distinguished from inference and unreported items. | `formula_audit.py check-vars` enforces 100% symbol coverage, valid provenance (`explicit_source_definition` / `context_inferred` / `unreported_in_source`), and non-empty `source_locator`. |
| **推得顺 (Checkable Derivation)** | Multi-step derivation with explicit assumptions, approximations, boundary conditions, and cross-formula dependencies. | Structured step list in `SKILL.md` Step 4 requiring dependency IDs, assumptions, bounds, and source locators per step. |
| **算得回 (Reproducible Verification)** | Safe numerical recomputation catching sign errors, unit conversion mismatches, and order-of-magnitude errors ($\ge 10\times$). | `formula_audit.py verify-numeric` safe AST evaluator with `sign_flip`, `order_of_magnitude_error`, and `insufficient_evidence` on missing/null inputs. |

## Missing-Material / Non-Recomputable Policy (C02 Pattern)

When source materials lack formula nodes, per-item predictions, or raw recomputable inputs:
- **Allowed**: Verify explicitly stated aggregate metrics, sample sizes, experimental settings, and textual claims with exact locators.
- **Forbidden**: Reverse-engineering unstated formulas, fabricating intermediate numbers, or replacing `null`/missing inputs with `0`.
- **Required Output**:
  - `status`: `"partial"` or `"insufficient_evidence"`
  - `missing_items`: explicit list of absent formulas/data/inputs
  - `uncertainties`: non-empty list explaining impact on reproducibility
  - `status_reason`: concise explanation of what was verified vs. blocked

## Pre-Submission / Runtime Checklist

1. `parse-mathml` run on all available XML artifacts (`source-formulas.xml`, `publisher-source.xml`).
2. `check-vars --strict` passes with zero ungrounded explicit definitions and zero missing symbols.
3. `verify-numeric` executed for every recomputable quantitative claim; all `mismatch` / `sign_flip` / `order_of_magnitude_error` / `insufficient_evidence` findings reported honestly.
4. `verify-output --result /app/output/result.json --contract /input/case.json --strict` passes with `passed: true`.
5. No fabricated data, no guessed units, no assumed domain content from old labels.
