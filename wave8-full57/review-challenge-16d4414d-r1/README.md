# Logic & Argument Review Skill (`logic-argument-review`)

A structured, evidence-grounded scientific manuscript review skill focused on **argument chains, logical fallacies, statistical interpretation, cross-section coherence, false-positive guardrails, severity calibration, and sentence-level actionable revisions**.

## Directory Contents

- `SKILL.md`: Agent-facing operational instructions (53 lines, domain-first).
- `scripts/logic_review_audit.py`: Pure Python 3.9+ stdlib deterministic audit CLI (`inventory`, `verify-review`, `verify-result`). Non-blocking by default (`exit 0`); pass `--strict` to exit `1` on hard errors.
- `references/rubric_and_taxonomy.md`: Full six-facet rubric, claim attribution checklist, canonical fallacy taxonomy, severity calibration rules, and revision standards.
- `example/`: Complete minimal synthetic example (`manuscript.txt`, `argument_map.json`, `result.json`, `README.md`) illustrating both true flaws and intentional false-positive traps (hedged associative statements, cited prior work, and intentional controls).

## Workflow Overview

1. **Inventory & Coverage Check (`inventory`)**:
   - Inspect `/input/case.json`, `task.md`, and all manuscript/supplementary files.
   - Extract PDF text via `pdftotext -layout` (preserving `\f` page breaks) into `/app/work/materials/`.
   - Run `inventory` to compute SHA-256 digests, map section headings with line numbers, and detect empty/scan-only PDFs or truncation markers.
2. **Claim Extraction & Attribution Tagging**:
   - Extract core claims across Abstract, Introduction, Methods, Results, Discussion, and Conclusion.
   - Tag every claim as `author_claim`, `cited_prior_work`, `hypothetical_or_limitation`, or `intentional_control` so hedged statements, controls, and other authors' views are never misreported as flaws.
3. **Argument-Chain & Cross-Section Audit**:
   - Map `premise -> evidence/method -> warrant/inference -> conclusion` for each core claim.
   - Check all 6 rubric facets (`factual_verification`, `citation_support`, `methodology_design`, `statistical_reporting`, `argument_chain`, `academic_norms`) and cross-section alignment (Abstract vs. Results, Intro promises vs. Methods/Results, text vs. tables/figures).
   - Attach verbatim quotes (both sides for contradictions), fine-grained locators (section + paragraph/page/line/table/figure), calibrated severity (`fatal`/`critical`/`major`/`minor`/`suggestion`), signal category (`factual_error`/`insufficient_evidence`/`reporting_norm`/`suggestion`), and sentence-level `revision_guidance`.
4. **Deterministic Self-Audit (`verify-review` & `verify-result`)**:
   - Run `verify-review` on `/app/work/argument_map.json` against the extracted manuscript text to catch ungrounded or fabricated quotes, coarse locators, false-positive misattributions, vague revisions, verdict-severity contradictions, and dishonest full-coverage claims.
   - Run `verify-result` on `/app/output/result.json` (honors native `output_contract` fields, `/input/...` & `/app/...` paths, and plain-string or object `sources`/`uncertainties`).

## CLI Usage

```bash
python3 /skills/weekly-skill/scripts/logic_review_audit.py inventory \
  --root /app/work/materials --output /app/output/inventory.json

python3 /skills/weekly-skill/scripts/logic_review_audit.py verify-review \
  --review /app/work/argument_map.json --manuscript /app/work/materials/manuscript.txt \
  --output /app/output/review-audit.json

python3 /skills/weekly-skill/scripts/logic_review_audit.py verify-result \
  --result /app/output/result.json --manuscript /app/work/materials/manuscript.txt \
  --output /app/output/result-audit.json
```

## Scope & Boundaries

- **In Scope**: Claim-evidence alignment, argument-chain integrity, logical/statistical fallacy detection, cross-section consistency, calibrated severity, verifiable locators/quotes, actionable sentence-level revisions, and honest abstention (`needs_review` / `partial`) when materials are missing or truncated.
- **Out of Scope**: Prose polishing/copyediting, plagiarism or misconduct adjudication, bibliography formatting checks, raw data re-analysis/recomputation, and journal selection/submission strategy.
