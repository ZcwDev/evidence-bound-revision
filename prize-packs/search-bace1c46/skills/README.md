# Literature Research Quality Appraisal Skill (r3)

Evidence-anchored critical appraisal for scientific literature (`文献研究质量评价`). The Skill routes each paper's actual study design to **RoB 2**, **ROBINS-I/NOS**, **AMSTAR 2**, **QUADAS-2** (dual risk-of-bias/applicability), or **SYRCLE**, separates reporting checklists (**CONSORT/STROBE/PRISMA/STARD/ARRIVE**), and enforces required domain coverage, native `output_contract` fields, four-state judgments, overall aggregation, GRADE–ROBINS-I equivalence, non-pooling, and integrity/granularity checks.

## Package Structure

- `SKILL.md` — Agent execution instructions and domain methodology (51 lines).
- `scripts/quality_audit.py` — Pure Python 3.9+ stdlib CLI (`route`, `grade`, `audit`). Zero external dependencies.
- `references/appraisal_frameworks.md` — Framework matrix, required-domain table, aggregation rules, native contract, per-paper isolation, integrity/granularity detectors, audit exit contract.
- `example/` — Minimal illustrative input/output pair (`is_example: true`).

## CLI Usage (Pure Python 3.9+ Stdlib)

```bash
# 1. Route a study design to formal frameworks, reporting checklists and required domains
python3 /skills/weekly-skill/scripts/quality_audit.py route --design rct

# 2. Compute deterministic GRADE certainty from design + framework + downgrades/upgrades
python3 /skills/weekly-skill/scripts/quality_audit.py grade --design cohort --framework ROBINS-I --downgrades 2 --upgrades 0

# 3. Audit an appraisal result.json (non-blocking by default: exits 0 with errors/warnings JSON)
python3 /skills/weekly-skill/scripts/quality_audit.py audit /app/output/result.json --input-case /input/case.json

# 4. Strict mode (exits 1 if hard methodological/fabrication/contract errors remain)
python3 /skills/weekly-skill/scripts/quality_audit.py audit /app/output/result.json --input-case /input/case.json --source-text /input/paper.txt --strict
```

## Hard Errors Checked by `quality_audit.py`

1. `framework_design_mismatch` / `reporting_checklist_mismatch` — Wrong appraisal framework or reporting checklist for the design; a reporting checklist used as the sole RoB tool.
2. `missing_required_domain` / `quadas2_missing_dual_assessment` / `quadas2_missing_flow_and_timing` — Missing RoB 2, ROBINS-I, AMSTAR 2, QUADAS-2 or SYRCLE domains; missing separate `risk_of_bias` + `applicability_concerns` for QUADAS-2 D1–D3 or the D4 flow/timing rating.
3. `output_contract_missing_field` / `invalid_status_value` / `invalid_judgment_value` — Missing native top-level/appraisal/domain fields or values outside the contract enums.
4. `overall_aggregation_mismatch` — Declared overall risk lower than the domain-derived RoB 2/ROBINS-I/AMSTAR 2/QUADAS-2 category.
5. `unsupported_judgment` / `isolated_overall_grade` — Definitive domain or overall rating without both a verbatim quote and a page/section/table locator.
6. `guessed_missing_evidence` / `status_partial_required` — Abstract-only paper rated on a methodological domain, or top-level `completed` while a record is abstract-only/abstained.
7. `ignored_integrity_red_flag` / `unaddressed_design_red_flag` — Undisclosed retraction, expression of concern, preprint, COI/industry funding, allocation-concealment failure, outcome switching, differential attrition, immortal time, exposure misclassification, causal/dose-response overclaim, case-control spectrum, absent external validation, different vendors, unblinded readers, missing protocol/search/RoB/publication-bias assessment, unaddressed retracted-study weight, or mixed-design pooling.
8. `undisclosed_granularity_impossibility` / `fabricated_statistics` — Percentage-vs-denominator impossibility (e.g. `99.1%` on `n=50`) in declared statistics or quoted paper text; impossible `p`, CI, `n`, attrition, or a sample size that is neither literal nor an arithmetic arm sum.
9. `grade_missing_domain_accounting` / `grade_domain_inconsistency` / `grade_starting_level_invalid` / `grade_robins_i_double_counting` / `grade_double_counting` — Bare GRADE label, arithmetic mismatch, RCT/QUADAS-2 starting below High, `Low` start plus a ROBINS-I `-2`, or the same bias penalized twice.
10. `missing_pooling_decision` / `pooling_decision_missing_rationale` / `invalid_heterogeneous_pooling` / `review_mixed_design_pooling_unaddressed` — Missing or unjustified pooling decision, incompatible designs pooled, or a review's own RCT+cohort pooling not flagged as an AMSTAR 2 critical flaw.
11. `fabricated_quote` / `sha256_mismatch` / `case_id_mismatch` — Claimed quote not found in that paper's own text, optional SHA-256 mismatch, or `case_id` mismatch.

## r3 Changes vs r2

- Added required-domain coverage, overall aggregation recomputation, native `output_contract` validation, status coherence, per-paper source isolation, record-level integrity flags, broader COI detection, text-level granularity scanning, QUADAS-2 D4/external-validation checks, retracted-included-study weight/action checks, and sample-size arm-sum acceptance.
- Kept r2's RoB 2/ROBINS-I/AMSTAR 2/QUADAS-2 dual/SYRCLE routing, four-state judgments, GRADE–ROBINS-I equivalence and anti-double-counting, non-pooling gate, and declared-statistics granularity check.
- Default audit remains non-blocking (`exit 0`); `--strict` exits `1` only on hard errors.

## Scope & Limitations

- Assists structured, reproducible critical appraisal and evidence localization; does **not** replace formal peer review, clinical/policy decisions, or independent statistical re-analysis of raw patient-level data.
- Operates strictly on local `/input/` documents and metadata snapshots; never fabricates live remote coverage or missing full text.
- A result that omits `--source-text` cannot be quote-verified or checked for design-specific red flags; the audit reports that limitation through warnings/summary fields.
