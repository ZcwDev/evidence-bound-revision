# Logic & Argument Review: Rubric, Fallacy Taxonomy, and Calibration Reference

## 1. Six Review Facets (六类审查面)

Every full review should explicitly cover (or record N/A / missing-material reason for) all six facets plus cross-section claim-evidence alignment:

| Facet ID | Chinese Name | Core Audit Questions |
|---|---|---|
| `factual_verification` | 事实核验 | Do reported numbers, directions, units, and descriptions match tables, figures, and internal text? |
| `citation_support` | 引用支持 | Does the cited literature actually support the specific claim, scope, and strength attributed to it? (Mark `needs_review` if cited text is unavailable.) |
| `methodology_design` | 方法设计 | Can the study design, baselines, controls, and ablations actually answer the stated research question? |
| `statistical_reporting` | 统计报告 | Are p-values, sample sizes, arm sums, confidence intervals, multiple comparisons, base rates, and effect sizes internally consistent and validly interpreted? |
| `argument_chain` | 论证链 | Does each core claim trace cleanly from `premise -> evidence/method -> warrant/inference -> conclusion` without hidden assumptions, leaps, or unaddressed confounders? |
| `academic_norms` | 学术规范 | Are limitations, scope qualifiers, negative/null results, and prior-work attributions reported transparently without cherry-picking? |

## 2. Claim Attribution & False-Positive Exclusion Checklist (`FP-*`)

Before flagging ANY sentence as a flaw, classify its attribution and log intentional non-flaws under `excluded_non_flaws` (`FP-01`, `FP-02`, ...):

1. `author_claim`: Direct assertion, inference, or conclusion endorsed by the authors.
2. `cited_prior_work`: Summary or quotation of another study's finding/opinion (e.g., "Prior work [12] suggested..."). Do NOT flag as author self-contradiction unless the authors misrepresent the citation or endorse it inconsistently.
3. `hypothetical_or_limitation`: Explicitly marked assumption, thought experiment, boundary condition, or limitation (e.g., "Assuming linear response...", "Because this is an observational cohort, causality cannot be established...").
4. `intentional_control`: Deliberately constructed control arm, negative control, placebo, or ablation baseline. Do NOT flag an expected null/degraded control result as a contradiction with the treatment effect.

## 3. Precision Finding Categorization (`category`) & Fallacy Taxonomy (`flaw_type`)

### Signal Categories (`category`) — Crisp Boundary Rules
- `factual_error`: Verifiably false empirical, numeric, or unit claim (e.g., wrong arithmetic or false empirical statement) that the manuscript text or arithmetic alone can disprove. **NEVER use bare `factual_error` for logical fallacies or causal overclaims.**
- `logical_fallacy`: Invalid inference structure (`circular_reasoning`, `non_sequitur`, `hasty_generalization`, `overgeneralization`, `scope_drift`, `hidden_assumption`, `unaddressed_alternative_hypothesis`).
- `causal_overclaim`: Treating correlational/observational evidence as causal proof (`correlation_as_causation`).
- `statistical_error`: Mathematical or inferential statistical mistake (`p_value_recomputation_mismatch`, `sample_size_inconsistency`, `p_gt_005_as_no_effect`, `multiple_testing_blindness`, `base_rate_neglect`, `statistical_misinterpretation`).
- `internal_contradiction`: Cross-section or text-vs-table/figure conflict supported by paired `locator`/`verbatim_quote` and `conflicting_locator`/`conflicting_quote` (`cross_section_contradiction`, `text_table_figure_mismatch`, `unfulfilled_promise`).
- `insufficient_evidence`: Missing controls/ablations/baselines, absent supplementary tables, or unverified citations (`missing_baseline_control_ablation`, `missing_evidence_needs_review`, `unsupported_citation`, `cherry_picking`, `method_question_mismatch`).
- `reporting_norm`: Missing disclosure of limitations, protocol details, or unfulfilled framing promises.
- `suggestion`: Constructive enhancement that strengthens clarity or rigor without invalidating existing claims.

**Category decision rule (apply in order):**
1. Can the sentence be disproved by arithmetic, a table/figure value, or another verbatim passage? -> `factual_error` or `internal_contradiction` / `statistical_error`.
2. Is the inferential step invalid (correlation treated as causation, population extrapolation, circular premise, hidden assumption)? -> `causal_overclaim` or `logical_fallacy`.
3. Is required evidence absent rather than contradicted (no baseline/control/ablation, omitted outcomes, unavailable source text)? -> `insufficient_evidence` (use `missing_evidence_needs_review` when the gap is material unavailability).
4. Is the defect only disclosure/framing quality? -> `reporting_norm`; optional improvement -> `suggestion`.

Worked example: "Because sleep-score improvement correlated with exam scores, we prove that SmartSleep causally enhances long-term memory across all adult age groups" is `category: causal_overclaim`, `flaw_type: correlation_as_causation` (not `factual_error`; the individual correlation value may be arithmetically checkable, but the flagged defect is the causal inference).

**Deliverable self-containment:** in `result.json` and the report, express the category decision as one self-contained sentence a reviewer can verify without the skill package (e.g., "correlation_as_causation is a causal_overclaim, not a factual_error falsifiable by the text or arithmetic"). Never cite `references/rubric_and_taxonomy.md`, `SKILL.md`, or any other skill-package file as the basis inside the deliverable.

### Canonical Logical & Scientific Fallacy Taxonomy (`flaw_type`)

| `flaw_type` | Recommended `category` | Description & Typical Red Flag |
|---|---|---|
| `correlation_as_causation` | `causal_overclaim` / `logical_fallacy` | Infers causal mechanism or intervention efficacy from observational/correlational data without causal identification. |
| `overgeneralization` | `logical_fallacy` | Extrapolates beyond tested species, population, dataset, dose, model scale, or time horizon. |
| `hasty_generalization` | `logical_fallacy` | Draws broad conclusion from an unrepresentative or tiny sample without justification. |
| `scope_drift` | `logical_fallacy` | Qualifiers present in Methods/Results quietly disappear in Abstract/Conclusion. |
| `circular_reasoning` | `logical_fallacy` | Assumes the conclusion within the premise, metric definition, or data selection. |
| `non_sequitur` | `logical_fallacy` | Conclusion does not logically follow from the stated premises or evidence. |
| `hidden_assumption` | `logical_fallacy` | Unstated critical assumption required for the inference to hold (e.g., i.i.d., linearity, no unmeasured confounding). |
| `unaddressed_alternative_hypothesis` | `logical_fallacy` / `insufficient_evidence` | Obvious confounder or rival mechanism explains the observation equally well and is neither controlled nor discussed. |
| `cherry_picking` | `insufficient_evidence` | Highlights favorable subsets/metrics while ignoring pre-specified primary outcomes or adverse/null results. |
| `missing_baseline_control_ablation` | `insufficient_evidence` | Claims superiority or mechanism without an appropriate baseline, control group, or component ablation. |
| `cross_section_contradiction` | `internal_contradiction` | Direct factual, directional, or methodological conflict across sections (attach paired `conflicting_locator` + `conflicting_quote`). |
| `text_table_figure_mismatch` | `internal_contradiction` | Narrative text contradicts values, signs, error bars, or trends shown in tables/figures. |
| `unfulfilled_promise` | `internal_contradiction` / `reporting_norm` | Research question, hypothesis, or experiment promised in Introduction is never delivered in Methods/Results. |
| `p_value_recomputation_mismatch` | `statistical_error` | Reported p-value is mathematically inconsistent with reported `r`/`t`/`df`/`n` (e.g., `t = r * sqrt((n-2)/(1-r^2))`). |
| `sample_size_inconsistency` | `statistical_error` / `internal_contradiction` | Arm/group counts do not sum to declared total `N`, or totals disagree across Abstract/Methods/Tables without attrition explanation. |
| `p_gt_005_as_no_effect` | `statistical_error` | Treats non-significant p-value (`p > 0.05`) as proof of zero effect or equivalence without TOST/equivalence test or power analysis. |
| `multiple_testing_blindness` | `statistical_error` | Reports nominal `p < 0.05` across `m >= 3` tests/subgroups without Bonferroni or BH-FDR correction. |
| `base_rate_neglect` | `statistical_error` | Confuses sensitivity/specificity with positive predictive value or ignores low prevalence. |
| `statistical_misinterpretation` | `statistical_error` | Conflates statistical significance with practical/clinical magnitude, confuses relative vs. absolute risk, or misreads CIs. |
| `unsupported_citation` | `insufficient_evidence` | Cited reference does not support the claim or contradicts it (when source text is available). |
| `method_question_mismatch` | `insufficient_evidence` | Chosen experimental protocol or metric cannot measure the target construct in the research question. |
| `missing_evidence_needs_review` | `insufficient_evidence` | Supplement, raw table, or cited reference needed to verify a claim is absent from the input snapshot. |

## 4. Quantitative Statistical Re-Verification Standards (`verify-stats`)

1. **Correlation-vs-n p-value sanity**: Recompute `t = r * sqrt((n - 2) / (1 - r^2))` with `df = n - 2` and compare exact two-tailed/one-tailed Student-t p-values against the reported `p`. If mismatched, test whether total `N` (instead of subgroup `n`) explains the error.
2. **Sample-size & arm-sum conservation**: Verify `sum(arm_counts) == declared_total` (accounting for explicit attrition) and check equality across Abstract, Methods, Results, and Tables.
3. **Multiplicity correction (`m >= 3`)**: Compute `FWER = 1 - (1 - alpha)^m`, `Bonferroni alpha = alpha / m`, and Benjamini-Hochberg FDR `q`-values. Flag uncorrected nominal `p < 0.05` claims that fail BH-FDR. Report BH `q` as exact only when all `m` p-values are published; when only the minimum p and an inequality for the remaining tests are available, label the value as an upper bound (`q <= ...`) rather than an exact q.
4. **Effect-size vs p-value calibration**: Flag trivial effect sizes (e.g., `|r| < 0.10`, `|d| < 0.20`) with `p < 0.05` in large samples (`n >= 500`) framed as practically large, and flag `p >= alpha` framed as proven equivalence/no effect.

## 5. Severity Calibration & Structured `overall_verdict`

### Severity Tiers (`severity`) & 3-Axis `severity_rationale`
Every finding should specify 3-axis `severity_rationale`: `affects_main_conclusion`, `fixability`, and `affects_reproducibility`:
- `fatal` / `critical`: Directly invalidates a primary conclusion, relies on a fabricated/impossible core statistic, or breaks the central causal/methodological foundation.
- `major`: Substantially weakens a key claim, leaves a major confounder/baseline unaddressed, or materially impairs reproducibility; requires revision or additional evidence before acceptance.
- `minor`: Localized overstatement, minor scope drift, or secondary reporting ambiguity that does not overturn core conclusions.
- `suggestion`: Optional improvement; zero impact on validity of conclusions.

### Structured `overall_verdict` Object
```json
{
  "decision": "accept | minor_revision | major_revision | reject",
  "confidence": "high | medium | low",
  "rationale": "One paragraph linking the decisive findings to the decision and the fatal/critical/major counts.",
  "severity_summary": {"fatal": 2, "critical": 0, "major": 1, "minor": 2, "suggestion": 0},
  "decisive_findings": ["F-01", "F-02"],
  "conditions_for_reconsideration": [
    "Concrete requirement 1...",
    "Concrete requirement 2..."
  ]
}
```
- If `fatal`/`critical`/`major` count > 0 -> `decision` MUST NOT be `accept`/`pass`/`sound`.
- If `fatal`/`critical`/`major` count == 0 (and `status != "partial"`) -> `decision` MUST NOT be `reject`/`major_revision`.
- Every ID in `decisive_findings` MUST match an actual finding ID in `findings`.
- `severity_summary` must equal the actual finding counts; the auditor checks it when present.

**Native contract adaptation (never break the platform schema):** read `output_contract` before writing. If it declares `overall_verdict` as a string/enum, emit the exact string there and place the full object above in a sibling `overall_verdict_detail`. If it leaves the type open (field list only), emit the object directly. The auditor accepts either layout and still enforces decision/confidence/severity consistency.

### ID Provenance (`case_id` vs `task_id`)
- Prefer the native `case_id`. If the input exposes only `task_id` (common in Harbor snapshots), copy that exact value into `case_id`, keep `task_id` as a mirror, and set `case_id_source: "<file>:<field>"` so a reviewer can trace the mapping. Never invent a new identifier or silently rename the native one.

### Facet-Coverage Consistency
- The `facet_coverage.argument_chain` description MUST match the actual `argument_map` length. If six chains are delivered, write `AC-01` through `AC-06` (not `AC-05`); a self-description that contradicts the payload is a contract defect even when every chain itself is sound.

### Citation Boundary Rule
- When a cited paper's full text is not in the input packet, verify only what the manuscript itself shows: attribution, quotation wording, hedges, and scope. Record the missing source as `needs_review` with `flaw_type: missing_evidence_needs_review` and state the boundary in `uncertainties`.
- Do NOT emit `unsupported_citation` for an unavailable source: absence of the source is not evidence that the citation is wrong. The auditor rejects `unsupported_citation` when `source_text_available` is false.

## 6. Actionable Sentence-Level Revision Standard

Every non-pass finding MUST specify:
1. **What to add or verify** (e.g., specific ablation, equivalence test, multiplicity correction, or missing supplement table), AND/OR
2. **Exact drop-in replacement sentence** (which sentence to change, and concrete replacement wording that downgrades claim strength to match the actual evidence).

Banned vague boilerplate: `"建议补充论证"`, `"建议加强逻辑"`, `"improve logic"`, `"add more evidence"`, `"strengthen argument"`.
