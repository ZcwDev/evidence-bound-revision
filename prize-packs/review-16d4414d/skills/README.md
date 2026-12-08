# Logic & Argument Review Skill (`logic-argument-review`)

A structured, evidence-grounded scientific manuscript review skill focused on **argument chains, precision fallacy categorization, quantitative statistical self-consistency re-verification, cross-section coherence, false-positive guardrails, 3-axis severity calibration, structured verdicts, and drop-in sentence-level revisions**.

## Directory Contents

- `SKILL.md`: Agent-facing operational instructions (53 lines, domain-first).
- `scripts/logic_review_audit.py`: Pure Python 3.9+ stdlib deterministic audit CLI (`inventory`, `verify-stats`, `verify-review`, `verify-result`). Non-blocking by default (`exit 0`); pass `--strict` to exit `1` on hard errors. `verify-result` also validates optional `overall_verdict_detail` objects, `case_id`/`task_id` provenance, `unsupported_citation` boundaries, and native `--case` contract fields.
- `references/rubric_and_taxonomy.md`: Full six-facet rubric, `FP-*` claim attribution checklist, precision signal categories, category decision rule, canonical fallacy taxonomy, quantitative statistical re-verification standards, structured verdict schema with native-contract adaptation, ID provenance and citation boundary rules, and drop-in revision standards.
- `example/`: Complete minimal synthetic example (`manuscript.txt`, `argument_map.json`, `result.json`, `README.md`) illustrating true flaws, structured `overall_verdict` with rationale and severity summary, quantitative checks, and intentional false-positive traps.

## r4 Delta (targeted fixes)

- **Self-contained deliverables**: the category rationale is inlined as one verifiable sentence and never cites `references/`, `SKILL.md`, or any out-of-package file.
- **Chain-count consistency**: `facet_coverage.argument_chain` states the actual chain count (`AC-01` through `AC-06` for six chains) and matches `argument_map`.
- **BH-FDR upper bound**: when only the smallest p-value is published, BH `q` is reported as an upper bound (`q <= 0.912`); Bonferroni-adjusted p and all recomputed values stay unchanged.

## Workflow Overview

1. **Inventory & Coverage Check (`inventory`)**:
   - Inspect `/input/case.json`, `task.md`, and all manuscript/supplementary files.
   - Extract PDF text via `pdftotext -layout` (preserving `\f` page breaks) into `/app/work/materials/`.
   - Run `inventory` to compute SHA-256 digests, map section headings with line numbers, and detect empty/scan-only PDFs or truncation markers.
2. **Claim Extraction & Attribution Tagging (`FP-*`)**:
   - Extract core claims across Abstract, Introduction, Methods, Results, Discussion, and Conclusion.
   - Tag every claim as `author_claim`, `cited_prior_work`, `hypothetical_or_limitation`, or `intentional_control`, logging intentional non-flaw exclusions (`FP-01`, `FP-02`, ...).
3. **Argument-Chain, Precision Categorization & Statistical Re-Verification (`verify-stats`)**:
   - Map `premise -> evidence/method -> warrant/inference -> conclusion` for each core claim.
   - Distinguish `factual_error`, `logical_fallacy` / `causal_overclaim`, `statistical_error`, `internal_contradiction`, `insufficient_evidence`, `reporting_norm`, and `suggestion` (never misclassifying logical/causal fallacies as bare `factual_error`).
   - Run deterministic statistical checks (`verify-stats`): correlation-vs-`n` p-value recomputation (`t = r * sqrt((n-2)/(1-r^2))`), sample-size/arm-sum conservation, Bonferroni/BH-FDR multiplicity (`m >= 3`), and effect-size vs p-value calibration.
   - Attach verbatim quotes (paired `conflicting_locator` + `conflicting_quote` for contradictions), fine-grained locators (Section+Paragraph+Line), 3-axis `severity_rationale`, structured `overall_verdict`, and drop-in replacement sentences.
4. **Deterministic Self-Audit (`verify-review` & `verify-result`)**:
   - Run `verify-review` on `/app/work/argument_map.json` and `verify-result` on `/app/output/result.json` (honors native `output_contract` fields, `/input/...` & `/app/...` paths, structured or legacy string `overall_verdict`, and plain-string or object `sources`/`uncertainties`).

## CLI Usage

```bash
python3 /skills/weekly-skill/scripts/logic_review_audit.py inventory \
  --root /app/work/materials --output /app/output/inventory.json

python3 /skills/weekly-skill/scripts/logic_review_audit.py verify-stats \
  --checks /app/work/statistical_checks.json --output /app/output/stats-audit.json

python3 /skills/weekly-skill/scripts/logic_review_audit.py verify-review \
  --review /app/work/argument_map.json --manuscript /app/work/materials/manuscript.txt \
  --output /app/output/review-audit.json

python3 /skills/weekly-skill/scripts/logic_review_audit.py verify-result \
  --result /app/output/result.json --manuscript /app/work/materials/manuscript.txt \
  --output /app/output/result-audit.json
```

## Scope & Boundaries

- **In Scope**: Claim-evidence alignment, argument-chain integrity, precision logical/causal/statistical fallacy detection, in-text statistical self-consistency verification, cross-section consistency, 3-axis severity calibration, structured verdicts, verifiable locators/quotes, drop-in sentence-level revisions, and honest abstention (`needs_review` / `partial`) when materials are missing or truncated.
- **Out of Scope**: Prose polishing/copyediting, plagiarism or misconduct adjudication, bibliography formatting checks, raw microdata re-analysis, and journal selection/submission strategy.
