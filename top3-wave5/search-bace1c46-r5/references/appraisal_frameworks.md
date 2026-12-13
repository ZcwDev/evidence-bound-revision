# Literature Research Quality Appraisal — Frameworks, Thresholds & Adjudication Reference

## 1. Study-Design-to-Framework Matrix

| Study Design | Methodological RoB Tool | Reporting Checklist (Separate!) | GRADE Starting Level | Aggregation Rule |
|---|---|---|---|---|
| RCT / Cluster-RCT / Crossover RCT | **RoB 2** (5 domains) | **CONSORT** | **High** | Any `High` → High; no `High` + ≥1 `Some concerns` → Some concerns; all `Low` → Low; missing full-text domains → `Unclear` |
| Cohort / Case-Control / Cross-Sectional | **ROBINS-I** (7 domains) or **NOS** | **STROBE** | **Low** | ROBINS-I: worst domain governs (`Critical > Serious > Moderate > Low`); NOS: report Selection/Comparability/Outcome sub-scores |
| Systematic Review / Meta-Analysis | **AMSTAR 2** (7 critical + 9 non-critical) or **ROBIS** | **PRISMA** | Depends on included designs | >1 critical flaw → Critically Low; 1 critical flaw → Low; >1 non-critical → Moderate; ≤1 non-critical → High |
| Diagnostic Accuracy | **QUADAS-2** (4 domains: RoB + Applicability) | **STARD** | **High** (cross-sectional/cohort DTA) | Separate RoB and Applicability; any domain `High` → High |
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

## 4. GRADE Certainty Ledger

Starting level: **High (4)** for RCTs; **Low (2)** for observational studies; **Very Low (1)** for case reports/series.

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

## 5. Statistical & Integrity Red-Flag Checklist

Always inspect and explicitly disclose:
- **Publication Integrity**: Retraction notice, Expression of Concern, Preprint (medRxiv/bioRxiv/arXiv/SSRN — not peer-reviewed), Predatory/unverified venue.
- **COI & Sponsorship**: Industry funding, sponsor involvement in study design/analysis/manuscript writing, undisclosed or conflicting COI statements.
- **Statistical & Design Red Flags**: Missing power/sample-size calculation; attrition >20% or differential attrition without ITT/sensitivity analysis; multiplicity without correction; post-hoc subgroup claims; protocol-vs-paper primary outcome switching; unadjusted confounding or immortal-time bias in observational cohorts; causal overclaims on non-randomized designs; impossible numbers (`p < 0` or `p > 1`, `CI_low > CI_high`, `n < 0`, `attrition > 100%`).
- **Anti-Bias Rule**: Journal Impact Factor, Q1 rank, publisher prestige, and citation counts are **forbidden** as quality proxies.

---

## 6. Dual-Reviewer Human Adjudication Protocol

To ensure reproducibility and continuous rubric refinement:
- Record `reviewer_checkpoints` listing borderline domains, `disagreement_reason_code` (`evidence_locator_gap`, `threshold_interpretation`, `design_reclassification`, `missing_protocol`), and `adjudication_rule` (e.g., independent second reviewer verifies verbatim quote & locator → consensus discussion → senior methodologist tie-break → update rubric threshold if systemic).
- Classify operational limits cleanly in `status` and `uncertainties`: `missing_material` (abstract-only / missing supplement), `unable_to_judge` (unparseable table/figure / untranslated non-English text), or `runtime_failure` (tool/parser crash).
