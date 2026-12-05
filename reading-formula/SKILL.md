---
name: formula-parse-audit
description: Source-grounded scientific formula parsing, MathML-to-LaTeX structural reconstruction, provenance-tagged variable tables, step-by-step derivation analysis, safe AST numerical/unit verification, and honest missing-evidence handling for academic papers (XML/MathML/PDF).
---

# Formula Parsing, Derivation & Numerical Verification Skill

Use this skill whenever reading a scientific paper or case bundle to parse mathematical formulas, ground symbols to source definitions, explain derivations with explicit assumptions/boundaries, or numerically verify reported equations and metrics.

## Core Principles

1. **Read actual files first**: Never infer paper domain, formulas, or definitions from old labels or prior assumptions. Inspect `/input/case.json`, `task.md`, `artifacts/publisher-source.xml`, `artifacts/source-formulas.xml`, and any provided PDF/text files directly.
2. **Deterministic tooling over mental math**: Run `scripts/formula_audit.py` (located in this skill directory, e.g. `/skills/weekly-skill/scripts/formula_audit.py`) for MathML parsing, variable-table auditing, numerical substitution, and final output contract checking.
3. **Never fabricate missing evidence**: When formula representations, per-item predictions, or recomputable raw data are absent from the source snapshot, NEVER reverse-engineer hidden equations or fill unknown inputs with `0`.

## End-to-End Workflow

### Step 1: Inventory Inputs & Scope (`/app/work`)
1. Read `/input/case.json` and `task.md` to capture `case_id`, exact question requirements, and every required field in `output_contract`.
2. List all files in the input/artifacts directory (`artifacts/source-formulas.xml`, `artifacts/publisher-source.xml`, PDFs, tables, text files).
3. Record exact file paths as primary evidence sources. If `artifacts/source-formulas.xml` or `artifacts/publisher-source.xml` is present, treat it as the authoritative structural source for equations (note: `source-formulas.xml` is a formula-node subset preserving MathML and source IDs, not a linearized answer).

### Step 2: Deterministic MathML-to-LaTeX & Symbol Extraction
Run `parse-mathml` on `artifacts/source-formulas.xml` (and/or `artifacts/publisher-source.xml` for full section context):
```bash
python3 /skills/weekly-skill/scripts/formula_audit.py parse-mathml \
  --xml <path-to-xml> \
  --out /app/work/formulas.json
```
- Preserves `<mfrac>`, `<msup>`, `<msub>`, `<msubsup>`, `<msqrt>`, `<mroot>`, `<mover>`, `<munder>`, `<munderover>`, `<mtable>`, `<mfenced>`, Greek symbols, balanced braces/brackets, and exact `formula_id`, `container_id`, `label`, and `xpath` locators.
- Inspect `balance_ok` and `warnings` in `/app/work/formulas.json`.
- If the case only provides PDF/text (no XML formulas), extract formulas directly from the PDF pages and cite exact page/section/equation numbers; if **no formula representation exists in the snapshot**, immediately follow **Step 6 (Missing-Material Branch)**.

### Step 3: Source-Grounded Variable Table & Provenance Audit
Build `/app/work/variables.json` covering every symbol appearing in the target formulas. Every variable entry MUST include:
- `symbol`: exact LaTeX symbol matching the formula
- `definition`: meaning from the source (or `null` if unreported)
- `units`: explicit units from the source, `"dimensionless"`, or `"unreported"` (NEVER guess units)
- `range_or_domain`: domain/bounds if stated, else `"unreported"`
- `provenance`: strictly one of:
  - `explicit_source_definition` (requires non-empty `source_locator`, e.g. `publisher-source.xml#sec2-p3` or `paper.pdf#p4-eq2`)
  - `context_inferred` (inferred from surrounding prose/equations; cite supporting locator and mark uncertainty)
  - `unreported_in_source` (symbol appears in formula but definition/units are absent in provided material)
- `source_locator`: exact XML ID/XPath, section/paragraph, or PDF page/table reference

Validate coverage and grounding:
```bash
python3 /skills/weekly-skill/scripts/formula_audit.py check-vars \
  --formulas /app/work/formulas.json \
  --vars /app/work/variables.json \
  --out /app/work/vars_audit.json
```
Fix all `missing_symbols`, `invalid_provenance`, and `ungrounded_explicit_definitions` before proceeding.

### Step 4: Step-by-Step Derivation & Dependency Mapping
For each derivation requested by the task:
1. Break the derivation into numbered, checkable algebraic/logical steps.
2. At each step, explicitly state:
   - **Inputs / Cross-formula dependencies** (e.g., substituting `eq-1` into `eq-3`).
   - **Assumptions & approximations** (e.g., independence, linearization, small-angle, steady-state, Gaussian noise).
   - **Boundary / validity conditions** (e.g., $n > 1$, $\sigma > 0$, $x \in [0, 1]$).
   - **Source locator** for where the paper states or skips the step.
3. If the paper skips intermediate algebra, label the bridge explicitly as an algebraic reconstruction rather than a verbatim quote.

### Step 5: Safe Numerical & Dimensional Verification
Whenever a formula has reported numerical inputs and a reported output/metric:
1. Check dimensional consistency across both sides of the equation and convert units explicitly (never silently drop unit factors like $10^{-3}$, $\%$, or $\text{ms}\leftrightarrow\text{s}$).
2. Create `/app/work/numeric_spec.json` with `checks` entries (`check_id`, `expression`, `inputs`, `reported_value`, `rel_tol`, `units`) and run:
```bash
python3 /skills/weekly-skill/scripts/formula_audit.py verify-numeric \
  --spec /app/work/numeric_spec.json \
  --out /app/work/numeric_audit.json
```
- The verifier uses a safe AST evaluator (no raw `eval`), supporting `+ - * / **` and `sqrt, exp, log, log10, sin, cos, tan, abs, pi, e`.
- Inspect `status` (`verified`, `mismatch`, `insufficient_evidence`, `math_domain_error`) and `anomalies` (`sign_flip`, `order_of_magnitude_error` for $\ge 10\times$ discrepancies).
- If any required input is missing or `null`, the tool returns `insufficient_evidence` instead of substituting `0`. Record that honestly in the final output.

### Step 6: Missing-Material / Non-Recomputable Branch (C02 Pattern)
Trigger this branch whenever `parse-mathml` reports `no_formulas_found` / `empty_file`, or when the provided snapshot lacks explicit formula representations, per-item predictions, or recomputable raw data required by the prompt:
1. **Verify what IS present**: Check all explicitly reported metrics, summary statistics, experimental conditions, sample sizes, and text claims, citing exact source locators.
2. **Do NOT fabricate**: NEVER reverse-engineer unstated equations, invent per-item numbers, or substitute `0` for missing variables.
3. **Set honest status**: Emit `status: "partial"` (when some sub-questions were verified from explicit text/tables) or `status: "insufficient_evidence"` (when the core requested derivation/recomputation cannot be performed).
4. **Explicitly enumerate gaps**: Populate `missing_items`, `uncertainties`, and `status_reason` with the exact absent artifacts/inputs and what would be required for full verification.

### Step 7: Output Contract Verification & Early Checkpointing
1. Write a clean partial `/app/output/result.json` early, then refine it before finishing so budget limits (64 requests / 900s) never leave an empty output.
2. Ensure `/app/output/result.json` contains `case_id`, every required field in `output_contract`, `status`, `sources` (with non-empty locators), `uncertainties`, and (for `partial`/`insufficient_evidence`) `missing_items` and `status_reason`.
3. Run the contract verifier before concluding:
```bash
python3 /skills/weekly-skill/scripts/formula_audit.py verify-output \
  --result /app/output/result.json \
  --contract /input/case.json \
  --out /app/work/output_audit.json \
  --strict
```
Fix every reported error until `passed: true`.
