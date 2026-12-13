---
name: literature-research-quality-appraisal
description: Evidence-anchored critical appraisal of scientific literature matching study design to formal bias frameworks (RoB 2, ROBINS-I/NOS, AMSTAR 2, QUADAS-2, SYRCLE), separating reporting from methodological quality, computing transparent GRADE certainty, and flagging integrity or statistical red flags.
---

# Literature Research Quality Appraisal

## 1. Core Mandate & Multi-Format Source Grounding
- Read actual files under `/input/` (PDF text/tables, DOCX, XML, JSON, CSV, Crossref/EuropePMC metadata) before judging; never appraise from title, abstract alone when full text exists, or domain assumptions.
- Evidence priority order: (1) full-text Methods/Results & primary tables > (2) trial registry/protocol & supplementary files > (3) structured metadata (Crossref/EuropePMC) > (4) abstract. Record conflicts when sources disagree.
- For PDFs with scanned or complex tables/figures, extract text/OCR and verify values directly; if unreadable, record `unparseable_tables_figures` rather than interpolating numbers.
- Honor the case's native `output_contract` and `case_id` verbatim in `/app/output/result.json`; work in `/app/work`. Include verified input file SHA-256 digests (`path` + `sha256`) in `sources[]` for cryptographic provenance.
- Never equate journal prestige, Impact Factor, Q1 rank, or citation count with methodological quality or low risk of bias.

## 2. Study-Design-to-Framework Routing
Match every paper's actual study design (verified from Methods, not title) to its formal methodological tool AND separate reporting checklist:
- **RCT / Cluster-RCT**: Methodological RoB = **RoB 2** (randomization, deviations, missing outcome data, outcome measurement, selective reporting); Reporting = **CONSORT**.
- **Observational (Cohort / Case-Control / Cross-Sectional)**: Methodological RoB = **ROBINS-I** (7 domains: confounding, selection, classification, deviations, missing data, measurement, reporting) or **NOS**; Reporting = **STROBE**. Never apply RoB 2 to non-randomized studies, and flag causal overclaims on observational data.
- **Systematic Review / Meta-Analysis**: Methodological = **AMSTAR 2** (7 critical domains: protocol, comprehensive search, excluded-study list, RoB appraisal, meta-analysis appropriateness, RoB in interpretation, publication bias); Reporting = **PRISMA**.
- **Diagnostic Accuracy**: Methodological RoB = **QUADAS-2** (patient selection, index test, reference standard, flow & timing); rate BOTH `risk_of_bias` AND `applicability_concerns` for Domains 1–3 (distinguishing target-condition mismatch from D4 flow & timing); Reporting = **STARD**.
- **Animal / Preclinical**: Methodological RoB = **SYRCLE** (sequence generation, baseline similarity, allocation concealment, random housing/outcome assessment, blinding, attrition); Reporting = **ARRIVE**.
- **Qualitative / Mixed-Methods**: Methodological = **CASP** / **MMAT** / **JBI**.
- **Computational / Benchmark / In-Vitro**: Apply design-matched internal validity checks (data leakage, train/test split, ablation, replicate independence, controls); never mislabel as clinical RCT.
- **Reporting ≠ Methodological Quality**: Score reporting completeness separately; complete CONSORT/STROBE/PRISMA/ARRIVE reporting never implies low risk of bias.

## 3. Four-State Domain Judgments & Evidence Anchoring
Evaluate four core dimensions (**study design**, **evidence sufficiency/statistics**, **risk of bias**, **reporting completeness**) plus design-specific checkpoints:
- Classify every bias/quality item into 4 explicit states: `definite` (`high` risk / clearly present), `probable` (`some_concerns` / likely present), `no_indication` (`low` risk / adequately controlled), or `insufficient_information` (`unclear` / not evaluable).
- Anchor **every** non-missing judgment to a verbatim source quote (`quote`) AND precise locator (`page`, `section`, `table`/`figure` ID, or `paragraph`/`sentence`). Never emit bare grade labels without domain evidence.
- **Overall RoB Aggregation**: Derive overall risk transparently from domain ratings (e.g., RoB 2: any `high` → `high`; no `high` + any `some_concerns` → `some_concerns`; all `low` → `low`; ROBINS-I: worst domain governs) and state the exact threshold rule.
- **Honest Abstention**: When full text, protocol, supplement, or tables are missing or unparseable (e.g., abstract-only), mark full-text-dependent domains `insufficient_information` (`unclear`) and record the exact missing material—never guess `low` risk.
- **Cross-Paper Comparability**: When appraising multiple studies in a corpus, apply identical domain thresholds and explicitly explain ranking/screening decisions alongside excluded or un-appraisable papers.

## 4. Statistical Rigor, Red Flags & GRADE Certainty
- **Statistical & Design Audit**: Check sample-size/power justification, attrition (>20% or differential without ITT), multiplicity/p-hacking, protocol-vs-paper outcome switching, unadjusted confounding, immortal-time bias, numeric validity (`0 <= p <= 1`, `CI_low <= estimate <= CI_high`, `n >= 0`), and GRIM percentage-vs-denominator granularity (e.g., flag impossible `99.1%` on `n=50`). Preserve reported inequalities verbatim (e.g., store `"p < 0.001"` as `"< 0.001"`, never silently converting to exact `0.001`).
- **Pre-Registration & Version Audit**: Compare trial registry ID (NCT/ISRCTN/PROSPERO/OSF) and preprint-vs-published versions when supplied; flag unregistered primary outcomes or silent endpoint switching.
- **Integrity Red Flags**: Explicitly check and disclose **retraction**, **expression of concern**, **preprint (un-peer-reviewed)** status, **COI**, and **industry funding/sponsor role**; never silently drop detected flags from source metadata or full text. Attach concise `quote` + `locator` to every entry in top-level `red_flags[]`.
- **GRADE Certainty**: Start at `High` (RCT) or `Low` (observational)—under ROBINS-I, start at `High` and downgrade via RoB (noting equivalence to traditional `Low`); explicitly account for 5 downgrade domains (RoB, inconsistency, indirectness, imprecision, publication bias) and 3 upgrade domains (large effect, dose-response, opposing confounding) without double-counting the same bias across GRADE domains so final certainty (`High`/`Moderate`/`Low`/`Very Low`) matches the domain ledger.
- **Synthesis & Pooling Decision**: Explicitly declare `pooling_decision: "not_pooled"` with rationale whenever studies span incompatible designs, populations, or endpoints instead of forcing an invalid meta-analysis.
- **Human-Review Adjudication**: Include reviewer-checkable checkpoints, borderline calls, disagreement reason codes, and tie-break rules so a second reviewer can independently reproduce or adjudicate every judgment and feed rubric refinements back.

## 5. Edge Cases & Verification CLI
- Distinguish `missing_material` (paywall/abstract-only/missing supplement), `unable_to_judge` (unparseable figure/table, non-English without translation), and `runtime_failure` in `status` and `uncertainties`; never fabricate citations, full text, or live remote coverage.
- Save honest partial deliverables early in `/app/output/result.json` when evidence is incomplete, clearly separating completed vs. pending items; whenever any missing supplement/protocol/table leaves a domain `insufficient_information`, set top-level `"status": "partial"` (never `"completed"`).
- Do not fabricate benchmark scores, external citations, or live-web novelty claims; treat local `/input/` corpus and metadata snapshots as the sole ground truth.
- Consult `/skills/weekly-skill/references/appraisal_frameworks.md` for full domain checklists, thresholds, and adjudication rubrics.
- **Anti-Bloat & Single-Pass Audit**: Keep `/app/output/result.json` concise and canonical (never duplicate `study_appraisals` under legacy keys like `appraisals`), and run at most 1 non-blocking `quality_audit.py audit` check at the end.
- Helper & non-blocking audit CLI (exits `0` by default with structured advisory `warnings`/`errors`):
  - `python3 /skills/weekly-skill/scripts/quality_audit.py route --design <study_design>`
  - `python3 /skills/weekly-skill/scripts/quality_audit.py grade --design <study_design> --downgrades <int> --upgrades <int>`
  - `python3 /skills/weekly-skill/scripts/quality_audit.py audit /app/output/result.json --input-case /input/case.json`
