# Formula Audit Scorecard & Quality Gates

This reference maps the four core evaluation pillars and output schema gates enforced by `SKILL.md` and `scripts/formula_audit.py`.

## Four Core Pillars

| Pillar | Requirement | Automated / Process Gate |
|---|---|---|
| **认得准 (Accurate Structure)** | Subscripts, superscripts, fractions, roots, matrices, fences, Greek symbols, and equation IDs preserved without merging or dropping terms. | `formula_audit.py parse-mathml` deterministic MathML-to-LaTeX with `\mathrm{...}` multi-letter sub/superscripts, clean `base_symbols`, `balance_ok: true`, and preserved `formula_id`, `label`, `xpath`. |
| **讲得清 (Grounded Variables)** | Every symbol mapped to source definition, units, and domain; explicit definitions distinguished from inference and unreported items. | `formula_audit.py check-vars --strict` enforces 100% symbol coverage, valid provenance (`explicit_source_definition` / `context_inferred` / `unreported_in_source`), and non-empty `source_locator`. |
| **推得顺 (Checkable Derivation)** | Multi-step derivation with explicit assumptions, approximations, boundary conditions, and cross-formula dependencies. | Numbered derivation steps citing dependency IDs, assumptions, bounds, and source locators; skipped algebra labeled as reconstruction. |
| **算得回 (Reproducible Verification)** | Safe numerical & dimensional recomputation catching sign errors, unit conflicts, and order-of-magnitude errors ($\ge 10\times$). | `formula_audit.py verify-numeric` safe AST evaluator + dimensional algebra checking `unit_mismatch`, `sign_flip`, `order_of_magnitude_error`, and `insufficient_evidence` on missing/null inputs. |

## Strict Output Schema (`verify-output --strict`)

1. **`sources[]`**: Non-empty list of objects, each requiring:
   - `path` (or `file`): portable relative path (no leading `/`, `\`, `~`, drive letters, `file://`, or `..` segments).
   - `sha256`: 64-character hexadecimal SHA-256 digest.
   - Non-empty locator (`locator`, `source_locator`, `xpath`, `page`, `section`, `formula_id`, or `id`).
2. **`uncertainties[]`**: JSON array of structured objects (non-empty for `partial` / `insufficient_evidence`):
   - `id`: unique non-empty string (e.g., `"U1"`).
   - `category`: one of `missing_source_material`, `unreported_variable`, `unreported_units`, `unit_mismatch`, `numeric_discrepancy`, `derivation_gap`, `context_inference`, `ocr_or_parse_ambiguity`, `scope_limitation`, `other`.
   - `severity`: one of `low`, `medium`, `high`, `critical`.
   - `affected_ids`: list of non-empty strings referencing affected formula/variable/check IDs.
   - `description`: non-empty explanation of the gap/conflict and its impact.

## Missing-Material / Non-Recomputable Policy (C02 Pattern)

When source materials lack formula nodes, per-item predictions, or raw recomputable inputs:
- **Allowed**: Verify explicitly stated aggregate metrics, sample sizes, experimental settings, and textual claims with exact locators.
- **Forbidden**: Reverse-engineering unstated formulas, fabricating intermediate numbers, or replacing `null`/missing inputs with `0`.
- **Required Output**: `status` = `"partial"` or `"insufficient_evidence"`, non-empty `missing_items`, non-empty structured `uncertainties`, and concise `status_reason`.
