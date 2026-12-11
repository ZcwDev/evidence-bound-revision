# Multi-Document Comparison Field Dictionary & Self-Audit Scorecard

This reference defines the uniform 7-group comparison field schema, the source-native locator rules, the comparability gate, the 4-way conflict attribution taxonomy, and the pre-delivery self-audit checklist.

---

## 1. Unified 7-Group Common-Field Dictionary (`对得齐`)

Every included paper row in `comparison_matrix[]` MUST share the same column set covering all relevant rubric groups (use `"not_reported"` for any dimension absent from a paper; never silently zero-fill):

| Group | Canonical Fields | Extraction & Unit-Pairing Rules |
|---|---|---|
| 1. Study Object & Target | `task`, `study_object`, `material`, `pollutant` / `dye` | Record exact target substance, organism, model family, or benchmark task; never collapse distinct dyes/pollutants or materials. Use `not_applicable` only when the axis genuinely does not apply. |
| 2. Data & Denominator | `dataset`, `dataset_version`, `sample_size`, `denominator`, `split`, `sample_source` | Always record exact $N$, split protocol, and population/cohort definition alongside values. `sample_source` may only repeat what the preparation sentence says; do not add supplier or origin qualifiers the paper does not state. |
| 3. Method & Baseline | `method`, `baseline`, `control_setup`, `measurement_method` | Distinguish proposed method from baseline/control; note whether baselines were re-run or copied from prior work. |
| 4. Conditions & Budget | `experimental_conditions`, `pressure`, `temperature`, `electrode`, `budget` | Record reaction time, temperature, pH, dosage, light power, GPU hours, epochs, token budget, or sample budget. **If a section heading names `budget`, the `budget` field must exist in every row**, with `not_reported` plus a whole-document absence locator when the paper gives no resource/compute budget. |
| 5. Metrics & Units | `metric`, `value`, `units`, `metric_definition`, `fit_basis`, `measurement_basis` | Pair every numeric value with its exact unit and definition (e.g., macro-F1 vs micro-F1, % removal vs rate constant $k$ in $\text{min}^{-1}$, bulk vs total conductivity). |
| 6. Conclusions & Direction | `main_conclusion`, `effect_direction` | Classify direction strictly from reported evidence. A within-paper contrast (same pellets, same temperature, bulk > total) may be stated with an explicit no-cross-paper qualifier; a cross-paper direction needs aligned metric, basis and conditions. |
| 7. Limitations & Provenance | `limitations`, `source_document_id`, `paragraph_id`, `locator`, `quote` | Capture author-stated limitations and bind every cell to `source_document_id` + `paragraph_id` + `locator` + a short verbatim quote. |

---

## 2. Locator Syntax & Absence Anchors (`查得回`)

Every matrix cell must carry a resolvable ground: reported cells carry **both** `paragraph_id` and `locator`; `not_reported` cells carry `paragraph_id: null` plus explicit absence evidence.

- **Reported cell**: `paragraph_id: "paper_a_zhang2023.md#L4"` — exactly one hash before `L`. Do not double the hash. A two-line span goes into `supporting_locators: ["paper_a_zhang2023.md#L5"]` while `paragraph_id` names the line that actually carries the quote.
- **Non-line-native sources** (DOCX paragraphs, CSV rows, PDF pages): use the native anchor (`P12`, `row:17`, `page:5`) and repeat it in `locator`.
- **Unreported cell**: `paragraph_id: null`, `locator: "full_document_searched: not_reported"`, plus `full_document_searched: true`, `document_scope` (e.g. `paper_a.md: entire supplied document (L1-L6)`), `absence_scope` and `checked_lines` (e.g. `L1-L6`). Never write an absence phrase into `paragraph_id`: it is an anchor field, not a scope field. Never attach a real line/section anchor to a value that does not exist.
- **Author-stated absence** (e.g. "long-term cycling was not tested"): set `paragraph_id` to the quoted sentence's real line anchor, repeat the same anchor in `author_statement_locator` and `locator`, keep the `full_document_searched` evidence, and make `quote` appear verbatim on that line. A quote whose only anchor is a non-standard field leaves a dangling citation for strict quote -> `paragraph_id` consumers.
- **Evidence cards**: one card per claim, with `source_document_id`, single-hash `paragraph_id`, `locator`, verbatim `quote`, and `units`/`fit_basis` for numeric cards.

---

## 3. Comparability Gate & Non-Pooling (`说得清`)

Before any cross-paper ranking, delta, or quantitative pooling, test pairwise comparability across all core axes + physical conditions + fit basis:

1. **`task` / endpoint**: Same scientific question and outcome definition?
2. **`metric`**: Identical mathematical definition (not macro- vs micro-F1, not AUC vs accuracy, not % degradation vs pseudo-first-order $k$)?
3. **`units` & `denominator`**: Identical units and $N$/concentration/dosage? If strictly convertible, record both raw and converted values plus an exact `unit_conversion_formula` such as `1 mg/L = 1 µg/mL` for the participating documents. Connect all reported units with exact equalities and preserve residual discrepancies and denominator differences.
4. **`material` / model family**: Same catalyst/substrate/architecture or explicitly compared variants?
5. **`pollutant` / `dye` / `dataset` / `budget`**: Same chemical target, benchmark version, split and resource budget? Never pool unlike dyes, datasets, or budgets.
6. **`fit_basis` / `measurement_basis`**: Bulk vs total, ITT vs per-protocol, raw vs normalized. Different basis means different metric, even when the unit string matches.

**Required output partition**: `comparable_subsets[]` for aligned groups and `noncomparable_items[]` naming the exact differing axis. Emit `pooling_decision` with `not_pooled` / `stratified_only` / `pooled`, a rationale, and `blocking_confounders[]`.

### Sensitivity bounds and convention labelling

When a physical condition differs (temperature, pH, concentration, electrode blocking, pressure), compute a diagnostic bound. If the source does not state its fit convention, compute **each convention separately** (for Arrhenius: simple $\ln\sigma$ vs $\ln(\sigma T)$), report each interval with its central value, and label any range that spans conventions as an **envelope across conventions, not a single-model interval**. Bounds never enter `comparison_matrix[]` and are never restated as measurements.

---

## 4. Cross-Document Consistency & Conflict Taxonomy

| Verdict | Criteria | Required Grounding |
|---|---|---|
| `consensus` | Comparable papers agree in effect direction and aligned scope. | Multi-doc evidence card citing `source_document_id` + `paragraph_id` for each agreeing paper. |
| `conditional_divergence` / `partially_consistent` | Direction or magnitude varies systematically with a documented condition (dosage, pH, dataset split, budget). | Pair each diverging paper with the exact differing condition and locator. |
| `contradiction` | Comparable papers report opposite directions or incompatible magnitudes, and the discrepancy can be attributed to sample, method, baseline, condition, or metric. | Explicit attribution factor + side-by-side locators for all conflicting papers. |
| `unattributable_conflict` | Papers directly contradict each other, but reported details are insufficient to isolate the cause. | Log in `uncertainties[]`; do not fabricate an explanation; downgrade `status` from `"complete"`. |

**One canonical block**: keep the detailed verdicts in `evidence_synthesis.verdicts`. A top-level `syntheses` array is a short index only (`verdict_id`, `verdict`, one-line summary, pointer to the canonical entry); it must not repeat the canonical objects verbatim.

---

## 5. Document Triage & Exception Rules

Account for **100%** of corpus files:
- `included`: Valid, in-scope primary study entered into `comparison_matrix[]`.
- `included_secondary_audit_only`: Secondary review restating primary values; audited for citation distortion, excluded from quantitative axes, zero double-counting.
- `duplicate_version`: Same study appearing as preprint + journal version—link versions and avoid double-counting.
- `out_of_scope`: Off-topic paper—list in `document_triage[]` with explicit exclusion reason.
- `unreadable`: Corrupted PDF, unreadable figure/table, or missing file—list in `document_triage[]` and `uncertainties[]`; downgrade `status` from `"complete"`.

---

## 6. Pre-Delivery Self-Audit Scorecard

Run `python3 /skills/weekly-skill/scripts/multidoc_audit.py audit --result /app/output/result.json --corpus-dir /input` and verify:

- [ ] **100% Corpus Coverage**: Zero silently dropped documents (`DOC_COVERAGE_MISSING = 0`).
- [ ] **True Multi-Doc Comparison**: Not a single-paper summary (`SINGLE_PAPER_SUMMARY = 0`).
- [ ] **Uniform Matrix & Zero Silent Zero-Fill**: Identical dimensions across rows (`MATRIX_DIMENSION_DRIFT = 0`) and `"not_reported"` for missing cells (`SILENT_ZERO_FILL = 0`).
- [ ] **Locator Completeness & Syntax**: Reported cells have single-hash `paragraph_id` + `locator`; `not_reported` cells have `full_document_searched` + `checked_lines` with `paragraph_id: null` unless an author absence sentence is anchored on its own line; no absence quote without that anchor; no doubled hash (`MISSING_LOCATOR = 0`, `MISSING_ABSENCE_LOCATOR = 0`, `SPURIOUS_NOT_REPORTED_LOCATOR = 0`, `ABSENCE_QUOTE_WITHOUT_ANCHOR = 0`, `ABSENCE_AUTHOR_ANCHOR_UNRESOLVED = 0`, `LOCATOR_SYNTAX_MALFORMED = 0`, `ABSENCE_PHRASE_IN_PARAGRAPH_ID = 0`).
- [ ] **Quote-Supported Values**: No qualifier that the quote lacks (`UNQUOTED_VALUE_QUALIFIER = 0`); zero cross-doc misattribution (`CROSS_DOC_MISATTRIBUTION = 0`).
- [ ] **Zero Silent Pooling**: No averaged/pooled numbers across mismatched axes (`SILENT_POOLING_INCOMPARABLE = 0`).
- [ ] **All Contradictions Surfaced**: Opposite directions explicitly reconciled or logged (`UNSURFACED_CONTRADICTION = 0`).
- [ ] **One Canonical Verdict Block**: No verbatim duplicate between `syntheses` and `evidence_synthesis.verdicts` (`DUPLICATE_SYNTHESIS_BLOCK = 0`).
- [ ] **Honest Status & Native Contract**: `status` downgraded whenever unreadable files, blocking uncertainties, unattributable conflicts, or ≥ 40% missingness occur (`DISHONEST_COMPLETE_STATUS = 0`); native `output_contract` fields and `case_id` preserved verbatim.
- [ ] **Portable Self-Audit Record**: the delivered `self_audit` block records `scope`, `note`, `outcome` and hand-verifiable counts only; it carries no install path and no command that points at a script outside the delivered package.
