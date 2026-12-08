# Literature Research Quality Appraisal — Frameworks, Thresholds & Adjudication Reference

## 1. Study-Design-to-Framework Matrix

| Study Design | Methodological RoB Tool | Reporting Checklist (Separate!) | GRADE Starting Level | Aggregation Rule |
|---|---|---|---|---|
| RCT / Cluster-RCT / Crossover RCT | **RoB 2** (5 domains) | **CONSORT** | **High** | Any `High` → High; no `High` + ≥1 `Some concerns` → Some concerns; all `Low` → Low; missing full-text domains → `Unclear` |
| Cohort / Case-Control / Cross-Sectional | **ROBINS-I** (7 domains) or **NOS** | **STROBE** | **High** (with ROBINS-I, downgraded for confounding/selection) / **Low** (with NOS) | ROBINS-I: worst domain governs (`Critical > Serious > Moderate > Low`); NOS: report Selection/Comparability/Outcome sub-scores |
| Systematic Review / Meta-Analysis | **AMSTAR 2** (7 critical + 9 non-critical) or **ROBIS** | **PRISMA** | Depends on included designs | >1 critical flaw → Critically Low; 1 critical flaw → Low; >1 non-critical → Moderate; ≤1 non-critical → High |
| Diagnostic Accuracy | **QUADAS-2** (4 domains: D1–D3 dual `risk_of_bias` + `applicability_concerns`, D4 `risk_of_bias`) | **STARD** | **High** (cross-sectional/cohort DTA) | Separate `risk_of_bias` and `applicability_concerns` across D1–D3; flag data-driven thresholds (D2 RoB) and deployment/spectrum mismatches (D1–D3 Applicability) |
| Animal / Preclinical | **SYRCLE** (10 entries) | **ARRIVE** | **Low** | Report per-domain Yes/No/Unclear with quotes; no unweighted sum |
| Qualitative / Mixed-Methods | **CASP** / **JBI** / **MMAT** | **COREQ** / **SRQR** / **GRAMMS** | **GRADE-CERQual** / Low | Synthesize methodological limitations, coherence, adequacy, relevance |
| Computational / AI / Benchmark | **PROBAST** / **CLAIM** internal validity | **TRIPOD+AI** / **CLAIM** | **Low** | Data leakage or absent external validation → High risk regardless of benchmark metric |

> **Critical Rule — Reporting ≠ Methodological Quality**: A study can score 100% on CONSORT/STROBE/PRISMA/ARRIVE by transparently reporting high attrition, lack of blinding, or unadjusted confounding — its methodological Risk of Bias is still **High**.

---

## 2. Four-State Bias & Quality Scale

Every domain judgment MUST use one of four mutually exclusive states:
1. **`definite` (`high` / `serious` / `critical`)** — "明确存在": Direct verbatim evidence in the paper demonstrates the bias or flaw (e.g., open-label subjective outcome without blinded assessor; 34% differential attrition without ITT).
2. **`probable` (`some_concerns` / `moderate`)** — "可能存在": Partial or indirect evidence indicates plausible risk (e.g., randomization mentioned without allocation concealment method; partial covariate adjustment omitting key confounders).
3. **`no_indication` (`low`)** — "未见迹象": Direct verbatim evidence confirms adequate methodological control (e.g., central interactive web randomization with opaque allocation concealment; pre-registered NCT protocol matching primary endpoint).
4. **`insufficient_information` (`unclear` / `not_evaluable`)** — "证据不足": Required evidence is absent, paywalled (abstract-only), in an unavailable supplement/protocol, or in an unparseable table/figure. **Never guess `low` when evidence is missing.**

---

## 3. Evidence Localization Standard (Sentence / Table Level)

Every definitive judgment (`definite`, `probable`, `no_indication`) MUST include:
- **`quote`**: Exact verbatim excerpt copied from the source text or table cell.
- **`locator`**: Precise pointer (`p. 4, Methods §2.2, para 3` or `Table 2, row 'Primary Endpoint'` or `Supplement S1, p. 2`).
- **Evidence Priority Order**: (1) Full-text Methods/Results & primary tables > (2) Trial registry/protocol & supplementary files > (3) Structured Crossref/EuropePMC metadata > (4) Abstract. When sources conflict (e.g., abstract reports `n=240` while Table 1 sums to `n=218`), record the discrepancy explicitly.

---

## 4. GRADE–ROBINS-I Certainty Ledger & Anti-Double-Counting

- **Starting Level (Modern GRADE–ROBINS-I Guidance, Schünemann et al. 2019)**:
  - **High (4)** for RCTs and cross-sectional/cohort DTA studies.
  - **High (4)** for non-randomized studies assessed with **ROBINS-I**, followed by downgrading for confounding/selection bias (typically `-2` for lack of randomization, mathematically equivalent to starting at `Low` under traditional tools such as NOS). Explicitly note ROBINS-I equivalence in the ledger.
  - **Low (2)** for observational studies assessed with traditional non-ROBINS-I tools (e.g., NOS, JBI); **Very Low (1)** for case reports/series.
- **Anti-Double-Counting Gate**:
  1. Never start at `Low` AND ALSO downgrade `-2` for ROBINS-I confounding/selection bias (double-counts lack of randomization).
  2. Never penalize the exact same bias mechanism (e.g., confounding, selection bias, outcome switching, attrition) in both **Risk of Bias** and **Indirectness / Imprecision / Publication Bias**.

- **5 Downgrade Domains** (`0`, `-1` serious, `-2` very serious):
  1. Risk of bias (from RoB 2 / ROBINS-I / QUADAS-2)
  2. Inconsistency (unexplained heterogeneity, non-overlapping CIs, high $I^2$)
  3. Indirectness (PICO mismatch, surrogate endpoints, non-target population)
  4. Imprecision (small sample size, wide CI crossing null/decision threshold, low OIS)
  5. Publication bias (funnel asymmetry, selective reporting, industry-only corpus)
- **3 Upgrade Domains** (primarily observational studies without serious downgrades):
  1. Large magnitude of effect (`+1` for RR > 2 or < 0.5; `+2` for RR > 5 or < 0.2)
  2. Dose-response gradient (`+1`)
  3. Plausible residual confounding would reduce demonstrated effect (`+1`)
- **Final Certainty**: `clamp(start - sum(downgrades) + sum(upgrades), 1, 4)` mapped to `4=High, 3=Moderate, 2=Low, 1=Very Low`.

---

## 4b. QUADAS-2 Dual Assessment & Explicit Non-Pooling Rules

- **QUADAS-2 Dual Assessment**: Every diagnostic accuracy appraisal MUST emit separate explicit ratings for BOTH `risk_of_bias` AND `applicability_concerns` for:
  - **Domain 1 (Patient Selection)**: RoB (consecutive/random sampling, avoiding case-control) vs. Applicability (patient spectrum/setting matches review question).
  - **Domain 2 (Index Test)**: RoB (blinded interpretation, **pre-specified threshold** vs. data-driven cutoff) vs. Applicability (test conduct/deployment matches target clinical workflow).
  - **Domain 3 (Reference Standard)**: RoB (likely to correctly classify target condition, blinded to index test) vs. Applicability (target condition matches review question).
  - **Domain 4 (Flow & Timing)**: RoB only (appropriate interval, all patients received same reference standard, all included in analysis).
- **Explicit Non-Pooling & Heterogeneity Declaration**: Whenever appraised studies span heterogeneous study designs (e.g., RCT + observational/diagnostic), populations, or outcome definitions, declare an explicit `pooling_decision` (`{"decision": "not_pooled" | "pooled", "rationale": "..."}`). Never pool incompatible designs quantitatively or narratively.

---

## 5. Statistical & Integrity Red-Flag Checklist

Always inspect and explicitly disclose:
- **Publication Integrity**: Retraction notice, Expression of Concern, Preprint (medRxiv/bioRxiv/arXiv/SSRN — not peer-reviewed), Predatory/unverified venue.
- **COI & Sponsorship**: Industry funding, sponsor involvement in study design/analysis/manuscript writing, undisclosed or conflicting COI statements.
- **Statistical & Design Red Flags**: Missing power/sample-size calculation; attrition >20% or differential attrition without ITT/sensitivity analysis; multiplicity without correction; post-hoc subgroup claims; protocol-vs-paper primary outcome switching; unadjusted confounding or immortal-time bias in observational cohorts; causal overclaims on non-randomized designs; impossible numbers (`p < 0` or `p > 1`, `CI_low > CI_high`, `n < 0`, `attrition > 100%`) and percentage-vs-denominator granularity impossibility (e.g., `99.1%` reported on `n=50` where integer counts yield multiples of `2.0%`).
- **Anti-Bias Rule**: Journal Impact Factor, Q1 rank, publisher prestige, and citation counts are **forbidden** as quality proxies.

---

## 6. Dual-Reviewer Human Adjudication Protocol

To ensure reproducibility and continuous rubric refinement:
- Record `reviewer_checkpoints` listing borderline domains, `disagreement_reason_code` (`evidence_locator_gap`, `threshold_interpretation`, `design_reclassification`, `missing_protocol`), and `adjudication_rule` (e.g., independent second reviewer verifies verbatim quote & locator → consensus discussion → senior methodologist tie-break → update rubric threshold if systemic).
- Classify operational limits cleanly in `status` (use top-level `status: "partial"` when blocking supplementary tables, protocols, or full text are missing) and `uncertainties`: `missing_material` (abstract-only / missing supplement), `unable_to_judge` (unparseable table/figure / untranslated non-English text), or `runtime_failure` (tool/parser crash).

---

## 7. Required Domain Coverage (r3 Gate)

Every design-matched tool has a fixed domain set. Missing domains are hard errors even when the evidence is absent; the correct output is a domain entry with `insufficient_information`.

| Design | Required canonical domains |
|---|---|
| RCT | `randomization_process`, `deviations_from_intended_interventions`, `missing_outcome_data`, `measurement_of_outcome`, `selection_of_reported_result` |
| Cohort / case-control / cross-sectional | `confounding`, `selection_of_participants`, `classification_of_interventions_or_exposures`, `deviations_from_intended_interventions`, `missing_data`, `measurement_of_outcome`, `selection_of_reported_result` |
| Systematic review | `protocol_registration`, `comprehensive_literature_search`, `justification_of_exclusions`, `risk_of_bias_assessment_of_included_studies`, `appropriateness_of_meta_analytic_methods`, `rob_considered_in_interpretation`, `publication_bias_assessment` |
| Diagnostic accuracy | `patient_selection`, `index_test`, `reference_standard`, `flow_and_timing` (D1–D3 dual RoB + applicability; D4 RoB only) |
| Animal | `sequence_generation`, `baseline_characteristics`, `allocation_concealment`, `random_housing`, `blinding_investigators`, `random_outcome_assessment`, `blinding_outcome_assessor`, `incomplete_outcome_data`, `selective_outcome_reporting` |

### Overall Aggregation Rules

- **RoB 2**: any `definite/high` → `high`; no high + any `probable/some_concerns` → `some_concerns`; any unresolved full-text domain → `unclear`; all `no_indication/low` → `low`.
- **ROBINS-I**: worst domain governs (`critical/serious` > `moderate` > `low`); an `insufficient_information` domain prevents a `low` overall.
- **AMSTAR 2**: >1 critical flaw → `critically_low`; 1 critical flaw → low confidence; >1 non-critical weakness → `moderate`; otherwise high.
- **QUADAS-2**: worst `risk_of_bias` across D1–D4; `applicability_concerns` is a separate overall, not folded into RoB.
- The declared `overall_risk` must not be lower than the domain-derived category; state the rule in `overall_rule`.

---

## 8. Native Contract, Status Coherence and Per-Paper Isolation

- Read `output_contract` from `/input/case.json`. Required top-level fields (`case_id`, `status`, `appraisals`, `pooling_decision`, `uncertainties`, `sources`), appraisal fields (`paper_id`, `study_design`, `framework`, `reporting_checklist`, `domains`, `overall_risk`, `overall_rule`, `grade`, `integrity_flags`, `evidence_citations`) and domain fields (`domain`, `judgment`, `quote`, `locator`) are checked verbatim.
- Validate `judgment` against the contract's `judgment_values` and top-level `status` against `status_values`.
- `status: "partial"` requires a non-empty `uncertainties` list. Any abstract-only or missing-full-text record, or any record whose overall is `insufficient_information`, forces `partial` (or `insufficient_evidence` when all records abstain).
- Each paper's integrity/red-flag detection uses only that paper's source file. A shared `--source-text` list must never attribute one paper's retraction/preprint/COI to another. Top-level uncertainties are context, never a substitute for a record-level `integrity_flags` entry.
- `evidence_citations` must cover every non-missing domain judgment; each citation needs `quote` and `locator`.

---

## 9. r3 Integrity and Granularity Detectors

- **COI**: company suffixes (`Inc.`, `Ltd.`, `GmbH`, `Corp.`, `Pharma`, `Therapeutics`, `Diagnostics`, `Systems`), named industry sponsors, author employment/stock options, paid consultants, speaker fees, unrestricted grants and sponsor roles. A line that explicitly says `no industry funding` / `no conflicts of interest` is not a COI.
- **Retraction/preprint/EoC**: detect from the paper's own text and record metadata; disclose per paper.
- **Retracted included study**: a review must tie the retraction to the study's pooled weight/impact and to an exclusion or sensitivity analysis. A bare "retracted" flag is insufficient.
- **Mixed-design review pooling**: if a review includes RCTs and observational studies and pools them, the `appropriateness_of_meta_analytic_methods` AMSTAR 2 critical domain must be a substantive flaw.
- **Granularity**: scan quoted/rationale text and the paper's own text for `percentage + denominator` pairs, not only declared `statistics`. `99.1%` on `n=50` is impossible because integer counts yield multiples of `2.0%`; disclose a `granularity_impossibility` flag.
- **Sample-size totals**: a total that is the arithmetic sum of reported arm sizes (e.g. 300 cases + 300 controls = 600) is valid even when the literal total is absent; a total that is neither literal nor a sum is a fabrication error.

---

## 10. Audit Exit Contract

- `python3 /skills/weekly-skill/scripts/quality_audit.py audit <result.json> [--input-case <case.json>] [--source-text <paper.txt> ...]` exits `0` by default with structured `errors` and `warnings`.
- `--strict` exits `1` only when hard methodological/factual errors remain. Warnings (e.g. conservative overall, unresolved source mapping, abstention without locator) do not block.
- `route` and `grade` are deterministic helpers; they print JSON and exit `0`.

