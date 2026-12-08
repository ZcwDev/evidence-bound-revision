# Formula Audit Scorecard & Quality Gates (r4)

Maps the four evaluation pillars to deterministic checks in `SKILL.md` and `scripts/formula_audit.py`.

## Four Core Pillars

| Pillar | Requirement | Automated / Process Gate |
|---|---|---|
| **认得准 (Exact Fidelity)** | Every index, sub/superscript (`\mathrm{...}` multi-letter labels), sign, factor of $2$/$\pi$, integral/sum/expectation bound, and equation number/ID preserved verbatim. | `formula_audit.py parse-mathml` deterministic MathML-to-LaTeX + `balance_ok: true` + `equation_index` + `dangling_xml_xrefs` + `has_bounds`. |
| **讲得清 (Complete Symbol Glossary)** | 100% of formula symbols mapped to physical meaning, units (`dimensionless`/`unreported`), domain/constraints, and three provenance axes: definition, unit, domain. | `formula_audit.py check-vars --strict` enforces coverage, definition provenance, non-empty `source_locator` for explicit definitions, valid `units_provenance`/`domain_provenance`, and rejects "explicit" axes attached to unreported values. |
| **推得顺 (Checkable Derivation & Physics)** | Numbered algebraic steps citing cross-formula dependencies, LHS/RHS dimensional consistency, boundary/limiting cases, and implicit approximations (1D conductive-only scaling, steady state, small angle, linearization). | Structured derivation checklist + `check-refs` / `verify-output --formulas` checking label parity, dangling references, and trivial self-dependencies; `verify-numeric` executes the declared limits. |
| **算得回 (Reproducible Verification)** | Safe numerical, dimensional, and limiting-case spot checks catching sign errors, unit conflicts, order-of-magnitude errors ($\ge 10\times$), boundary failures, and provenance drift. | `formula_audit.py verify-numeric` safe AST evaluator + dimensional algebra + `limiting_cases`; returns `insufficient_evidence` on missing/null inputs (never zero-fills) and `misgrounded_reported_value` when a computed number is labelled as reported. |

## Provenance Axes (`variables.json`)

| Axis | Allowed values | Typical use |
|---|---|---|
| `provenance` | `explicit_source_definition`, `context_inferred`, `unreported_in_source` | Was the symbol's *definition* stated by the source? |
| `units_provenance` | `explicit_source_definition`, `dimensionally_inferred`, `context_inferred`, `unreported_in_source` | Is the unit written in the text, or only implied by dimensions? A metre obtained from `sqrt((m^2/s)*s)` is `dimensionally_inferred`, and `units: "unreported"` plus an explanation is also acceptable. |
| `domain_provenance` | `explicit_source_definition`, `inferred`, `unreported_in_source` | Are the bounds/positivity inequalities stated, or inferred from physics/physical positivity? |

An `explicit_source_definition` axis attached to an `unreported` value is rejected: that combination claims source evidence the snapshot does not contain.

## Reported-Value Grounding Gate (`verify-output`)

- `numeric_checks[*].reported_value` accepts only numbers the source states. Local recomputations and values propagated from a sibling check belong in `computed_value` with `reported_value: null` and `status: "computed_only"`.
- `reported_value_origin` (`source_reported` | `computed` | `propagated_from_prior_check` | ...) records where the baseline came from; `reported_value_source` points at the exact source span.
- Hard errors: a computed origin on a non-null `reported_value`; a non-null `reported_value` with `status: "computed_only"`; `verified`/`mismatch` with a null baseline; a "reported" value that exactly equals a sibling check's `computed_value` without a `reported_value_source`.
- Warnings: missing per-check `source_locator`, missing `rel_tol`/`abs_tol`, trivial derivation self-dependency.

## Contract-Friendly Output Gate

- Validates `case_id`, honest `status`, and every required field from `--contract /input/case.json`.
- Accepts any non-empty evidence locator in `sources[]` (strings or objects; `sha256` validated only if present) and any descriptive `uncertainties[]` entry (plain strings or structured objects), so it never fights a case's native `output_contract`.
- Runs `check-refs` internally when `--formulas /app/work/formulas.json` is supplied.

## Missing-Material Policy (C02 Pattern)

When source snapshots lack formula nodes, per-item predictions, or raw recomputable inputs:
- **Allowed**: Verify explicitly reported metrics, sample sizes, experimental conditions, and text claims with exact locators.
- **Forbidden**: Reverse-engineering unstated formulas, fabricating per-item numbers, or substituting `0` for missing inputs.
- **Required Output**: `status` = `"partial"` or `"insufficient_evidence"`, non-empty `missing_items` (values *and* missing governing relations), non-empty `uncertainties`, and concise `status_reason`.
