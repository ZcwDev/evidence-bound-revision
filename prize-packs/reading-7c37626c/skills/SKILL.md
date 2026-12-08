---
name: formula-parse-audit
description: Source-grounded scientific formula parsing, exact MathML-to-LaTeX fidelity, symbol glossary with separate definition/unit/domain provenance axes, step-by-step derivation with limiting-case checks, safe AST numerical/dimensional verification, and honest missing-evidence handling.
---

# Formula Parsing, Derivation & Verification Skill

Read `/input/case.json`, `/input/task.md`, and the actual artifacts (`artifacts/source-formulas.xml`, `artifacts/publisher-source.xml`, PDFs, tables) before reasoning. Never infer domain, equations, or units from stale labels, and never fabricate missing data.

## 1. Exact LaTeX & Symbolic Fidelity

1. Inventory inputs and run the stdlib CLI on XML formula sources:
   ```bash
   python3 /skills/weekly-skill/scripts/formula_audit.py parse-mathml --xml <path-to-xml> --out /app/work/formulas.json
   ```
2. Preserve every index, sub/superscript (`\mathrm{...}` multi-letter labels), sign, factor of $2$/$\pi$, integral/sum bound, and equation ID verbatim. Inspect `balance_ok`, `equation_index`, `dangling_xml_xrefs`, and `has_bounds`.
3. For PDF-only inputs transcribe verbatim with page/equation locators. Checkpoint `/app/output/result.json` early; stay within the 64-request / 900 s budget.

## 2. Symbol Glossary with Three Provenance Axes

1. Build `/app/work/variables.json` covering 100% of extracted symbols. Each entry records `definition`, `units`, `range_or_domain`, `provenance` (`explicit_source_definition` | `context_inferred` | `unreported_in_source`), and `source_locator`.
2. Tag units and domains on their own axes: `units_provenance` (`explicit_source_definition` | `dimensionally_inferred` | `context_inferred` | `unreported_in_source`) and `domain_provenance` (`explicit_source_definition` | `inferred` | `unreported_in_source`). When the source never writes a unit, use `units: "unreported"` or an explicitly `dimensionally_inferred` unit plus the dimension argument in `definition`; never call it `explicit_source_definition`. Positivity/inequality domains inferred from physics are `inferred`.
3. Audit coverage and grounding (exit 0 by default; `--strict` is optional):
   ```bash
   python3 /skills/weekly-skill/scripts/formula_audit.py check-vars --formulas /app/work/formulas.json --vars /app/work/variables.json --out /app/work/vars_audit.json
   ```

## 3. Derivation, Assumptions & Limiting Cases

1. Break each derivation into numbered steps with `is_reconstruction`, cross-formula `dependencies` (never depend on the step's own formula), LHS/RHS dimensional checks, source locators, and named assumptions. State the physical regime explicitly: e.g. 1D conductive-only scaling with constant properties and no convective/radiative coupling behind $L_d=\sqrt{4\alpha_{\mathrm{eff}}t}$.
2. Verify the textbook limits and scalings that apply to each formula: zero driving term, linear doubling of a factor, zero time, zero diffusivity, and $t\to4t\Rightarrow L_d\to2L_d$. Record the numeric outcomes in both `derivation_steps[*].limiting_cases` and `numeric_checks[*].limiting_case_results`.
3. When a reported number conflicts with a recomputation, keep both root causes open: a typo in the reported quantity (wrong power of ten) or an error in an input parameter. State what evidence would disambiguate them; do not silently pick one.

## 4. Numerical & Dimensional Audit

1. Build `/app/work/numeric_spec.json`; every check carries `check_id`, `expression`, `inputs`, `input_units`, `reported_value`, `reported_value_origin`, `reported_value_source`, `units`, `rel_tol`, `abs_tol`, `source_locator`, and optional `limiting_cases`. Run:
   ```bash
   python3 /skills/weekly-skill/scripts/formula_audit.py verify-numeric --spec /app/work/numeric_spec.json --out /app/work/numeric_audit.json
   ```
2. `reported_value` is reserved for numbers the source actually states. A value you recomputed, or propagated from another check, is never "reported": use `reported_value: null`, `status: "computed_only"`, and describe the comparison in `description`/`notes`. The CLI returns `misgrounded_reported_value` when a computed value is tagged as reported.
3. Report every `verified`, `mismatch`, `unit_mismatch`, `sign_flip`, `order_of_magnitude_error` ($\ge10\times$), `limiting_case_mismatch`, and `insufficient_evidence` honestly. Convert unit factors explicitly ($10^{-3}$, $\%$, ms$\leftrightarrow$s); never substitute 0 for missing or null inputs.

## 5. Missing-Material Branch

When formulas, governing relations, or inputs are absent (e.g. a coefficient named in prose with no equation and a missing ambient temperature):
1. Verify what the text does state, with exact locators.
2. Never invent the relation, reverse-engineer it, or zero-fill. List every missing input and every missing governing formula separately in `missing_inputs`/`missing_items` (for example both `T_inf` and the `h_c` correlation).
3. Emit `status: "partial"` or `"insufficient_evidence"` with non-empty `uncertainties` (plain strings or `{id, category, severity, affected_ids, description}`) and a concise `status_reason`.

## 6. Output Contract & Self-Audit

Write `/app/output/result.json` with the case's exact `output_contract` fields, honest `status`, grounded `sources` (strings or objects; `sha256` only when the contract or snapshot supplies it), and per-check `source_locator`/`rel_tol`/`abs_tol`. Audits exit 0 by default with structured JSON; add `--strict` only for CI. Run:
```bash
python3 /skills/weekly-skill/scripts/formula_audit.py verify-output --result /app/output/result.json --contract /input/case.json --formulas /app/work/formulas.json --out /app/work/output_audit.json
```
Fix every error (missing contract fields, ungrounded sources, duplicate/mismatched labels, unbalanced LaTeX, dangling references, echoed computed values) until `passed: true`. Quality gates: [references/scorecard.md](references/scorecard.md); synthetic CLI examples: [example/README.md](example/README.md).
