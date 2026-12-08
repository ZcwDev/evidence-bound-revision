---
name: literature-research-quality-appraisal
description: Evidence-anchored critical appraisal that routes each study to RoB 2, ROBINS-I, AMSTAR 2, QUADAS-2 dual RoB/applicability, or SYRCLE; enforces required domain coverage, per-paper source isolation, native output_contract fields, four-state judgments, overall aggregation, GRADE-ROBINS-I equivalence, non-pooling, and retraction/COI/granularity integrity checks.
---

# Literature Research Quality Appraisal

## 1. Source grounding, native contract and per-paper isolation
- Read the actual files under `/input/` (PDF text/tables, DOCX, XML, JSON, CSV, metadata) before judging; never appraise from title, abstract alone when full text exists, or domain assumptions.
- Evidence priority: full-text Methods/Results and primary tables > registry/protocol/supplements > structured metadata > abstract. Record conflicts between sources.
- For scanned or complex tables/figures, extract text/OCR and verify values directly; if unreadable, record `unparseable_tables_figures` instead of interpolating numbers.
- Map each appraisal to its own source via `source_file` or a `paper_id` matching the filename stem. Never apply one paper's retraction, preprint, COI or red flag to another paper.
- Never fabricate citations, full text, benchmark scores or live remote coverage; state what was actually read.
- Honor the case's native `output_contract`: required top-level fields (`case_id`, `status`, `appraisals`, `pooling_decision`, `uncertainties`, `sources`), appraisal fields (`study_design`, `framework`, `reporting_checklist`, `domains`, `overall_risk`, `overall_rule`, `grade`, `integrity_flags`, `evidence_citations`), domain fields, and enum values. Write `/app/output/result.json`; work in `/app/work`.
- Never equate journal prestige, Impact Factor, Q1 rank or citation count with methodological quality.

## 2. Design routing and required domain coverage
Match the actual design (verified from Methods) to the methodological tool and a separate reporting checklist. Report every required domain, even when the judgment is `insufficient_information`:
- **RCT/Cluster-RCT**: **RoB 2** (randomization process, deviations, missing outcome data, outcome measurement, selection of reported result) + **CONSORT**. Check allocation concealment, sequence generation/enrolment separation, outcome switching, differential attrition and ITT explicitly.
- **Cohort/Case-Control/Cross-Sectional**: **ROBINS-I** seven domains (confounding, selection, classification, deviations, missing data, measurement, reported result) or **NOS** + **STROBE**. Check immortal time, unmeasured confounding, exposure misclassification, exclusion for missing outcome, and causal/dose-response overclaims.
- **Systematic review/meta-analysis**: **AMSTAR 2** seven critical domains (protocol, comprehensive search, excluded-study list, RoB assessment, meta-analysis appropriateness, RoB in interpretation, publication bias) + **PRISMA**. Check retracted included studies and their pooled weight.
- **Diagnostic accuracy**: **QUADAS-2** + **STARD**. Emit separate `risk_of_bias` and `applicability_concerns` for D1–D3, plus D4 `risk_of_bias` for Flow & Timing. Check data-driven/test-set thresholds, case-control spectrum, absent external validation, different vendors and unblinded readers.
- **Animal/preclinical**: **SYRCLE** + **ARRIVE**. **Qualitative/mixed/computational/in-vitro**: CASP/JBI/MMAT or design-matched validity checks. Reporting completeness never implies low risk of bias.
- Score reporting completeness and methodological quality separately; a complete CONSORT/STROBE/PRISMA/STARD/ARRIVE checklist can coexist with high risk of bias.

## 3. Four-state judgments, evidence anchors and honest status
- Classify every item as `definite` (clearly present/high), `probable` (likely/some concerns), `no_indication` (adequately controlled/low), or `insufficient_information` (unclear/not evaluable).
- Anchor every non-missing judgment to an atomic verbatim `quote` AND a sentence/table-level `locator` (`page`, section, table/figure ID, paragraph). Missing either is an error, not a warning. Never emit a bare grade.
- For abstentions, state the exact missing material in `locator`; do not guess `low`. If any paper is abstract-only or missing blocking full text/protocol, set top-level `status: "partial"` and list the gap in `uncertainties`; use `insufficient_evidence` only when every record is abstained.
- Keep `evidence_citations` aligned with the non-missing domain judgments; each entry needs `quote` and `locator`.
- Include reviewer-checkable checkpoints, borderline calls, disagreement reason codes and tie-break rules so a second reviewer can reproduce each call.

## 4. Overall aggregation, GRADE and anti-double-counting
- **RoB 2**: any `definite/high` → overall high; no high + any `probable/some concerns` → some concerns; any unresolved full-text domain → unclear; all `no_indication/low` → low.
- **ROBINS-I**: worst domain governs (critical/serious > moderate > low); **AMSTAR 2**: >1 critical flaw → critically low, 1 → low, >1 non-critical → moderate, else high; **QUADAS-2**: worst RoB domain governs, applicability reported separately.
- RCTs and diagnostic-accuracy studies start GRADE at `High`. Under modern GRADE-ROBINS-I guidance, non-randomized studies assessed with ROBINS-I also start at `High` and are downgraded for confounding/selection (typically `-2`, equivalent to starting at `Low` with traditional tools). Never start at `Low` and also apply the `-2` ROBINS-I penalty; never penalize the same mechanism in both RoB and indirectness/imprecision/publication bias.
- Account for all five downgrade domains (RoB, inconsistency, indirectness, imprecision, publication bias) and three upgrade domains (large effect, dose-response, opposing confounding); final certainty must match the ledger.
- State the exact threshold rule in `overall_rule` and show how the domain judgments produce the declared overall.

## 5. Integrity, granularity, non-pooling and CLI
- Detect and disclose per paper: retraction, expression of concern, preprint, industry funding/author employment/consultants/speaker fees/stock options, retrospective registration. A top-level uncertainty never substitutes for a record-level `integrity_flags` entry.
- Statistical audit: power/sample size, attrition (>20% or differential without ITT), multiplicity, protocol-vs-paper outcomes, unadjusted confounding, immortal time, numeric validity (`0<=p<=1`, `CI_low<=estimate<=CI_high`, `n>=0`), and percentage-vs-denominator granularity impossibility (e.g. `99.1%` on `n=50` yields multiples of `2.0%`). Scan the paper's own quoted text, not only declared `statistics`.
- For a retracted included study, tie the retraction to its pooled weight and to an exclusion/sensitivity analysis; for a review pooling RCTs and cohorts, flag the meta-analysis-appropriateness critical flaw.
- Declare `pooling_decision` (`not_pooled` vs `pooled` + rationale) whenever designs, populations or outcomes differ; never pool incompatible designs. Keep cross-paper thresholds identical and explain exclusions.
- Classify operational limits in `uncertainties`: `missing_material` (abstract-only, missing supplement), `unable_to_judge` (unparseable table/figure, untranslated text), `runtime_failure` (tool/parser crash).
- Save an honest partial deliverable early; improve incrementally rather than delaying the first `result.json`.
- CLI (exits `0` by default with structured errors/warnings; `--strict` exits 1 on hard errors):
  - `python3 /skills/weekly-skill/scripts/quality_audit.py route --design <study_design>`
  - `python3 /skills/weekly-skill/scripts/quality_audit.py grade --design <study_design> [--framework ROBINS-I] --downgrades <int> --upgrades <int>`
  - `python3 /skills/weekly-skill/scripts/quality_audit.py audit /app/output/result.json --input-case /input/case.json --source-text /input/paper.txt`
  - `python3 /skills/weekly-skill/scripts/quality_audit.py audit /app/output/result.json --input-case /input/case.json --source-text /input/paper.txt --strict`
