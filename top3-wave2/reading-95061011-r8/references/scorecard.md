# Multi-Document Comparison Field Dictionary & Self-Audit Scorecard

This reference defines the uniform 7-group comparison field schema, the 6-axis comparability gate, the 4-way conflict attribution taxonomy, and the pre-delivery self-audit checklist.

---

## 1. Unified 7-Group Common-Field Dictionary (`对得齐`)

Every included paper row in `comparison_matrix[]` MUST share the same column set covering all relevant rubric groups (use `"not_reported"` for any dimension absent from a paper; never silently zero-fill):

| Group | Canonical Fields | Extraction & Unit-Pairing Rules |
|---|---|---|
| 1. Study Object & Target | `task`, `study_object`, `material`, `pollutant` / `dye` | Record exact target substance, organism, model family, or benchmark task; never collapse distinct dyes/pollutants or materials. |
| 2. Data & Denominator | `dataset`, `dataset_version`, `sample_size`, `denominator`, `split` | Always record exact $N$, split protocol (train/val/test, k-fold), and population/cohort definition alongside values. |
| 3. Method & Baseline | `method`, `baseline`, `control_setup` | Distinguish proposed method from baseline/control; note whether baselines were re-run or copied from prior work. |
| 4. Conditions & Budget | `experimental_conditions`, `budget` | Record reaction time, temperature, pH, dosage, light power, GPU hours, epochs, token budget, or sample budget. |
| 5. Metrics & Units | `metric`, `value`, `units`, `metric_definition` | Pair every numeric value with its exact unit and definition (e.g., macro-F1 vs micro-F1, % removal vs rate constant $k$ in $\text{min}^{-1}$). |
| 6. Conclusions & Direction | `main_conclusion`, `effect_direction` | Classify direction (`positive`, `negative`, `neutral`, `mixed`) and magnitude strictly from reported evidence; avoid causal overclaims on observational data. |
| 7. Limitations & Provenance | `limitations`, `source_document_id`, `paragraph_id` | Capture author-stated limitations and bind every reported cell to `source_document_id` + `paragraph_id` (plus page/section/table/figure locator and short verbatim quote). |

---

## 2. Two-Level Alignment & 6-Axis Comparability Gate (`说得清`)

Before any cross-paper ranking, delta, or quantitative pooling, test pairwise comparability across all 6 core axes + denominator:

1. **`task` / endpoint**: Same scientific question and outcome definition?
2. **`metric`**: Identical mathematical definition (not macro- vs micro-F1, not AUC vs accuracy, not % degradation vs pseudo-first-order $k$)?
3. **`units` & `denominator`**: Identical units and $N$/concentration/dosage? If strictly convertible (e.g., `mg/L` ↔ `µg/mL`), record both raw and converted values plus the exact `unit_conversion_formula`.
4. **`material` / model family**: Same catalyst/substrate/architecture or explicitly compared variants?
5. **`pollutant` / `dye` / `dataset`**: Same chemical target, benchmark version, and split? Never pool unlike dyes (e.g., methylene blue vs rhodamine B) or datasets.
6. **`budget` / conditions**: Comparable compute/time/dosage/illumination budget?

**Required Output Partition**:
- `comparable_subsets[]`: Groups of papers sharing aligned axes where direct quantitative comparison or synthesis is valid.
- `noncomparable_items[]`: Papers or dimensions retained separately with the exact differing axis named.

---

## 3. Cross-Document Consistency & Conflict Taxonomy

| Verdict | Criteria | Required Grounding |
|---|---|---|
| `consensus` | Comparable papers agree in effect direction and aligned scope. | Multi-doc evidence card citing `source_document_id` + `paragraph_id` for each agreeing paper. |
| `conditional_divergence` / `partially_consistent` | Direction or magnitude varies systematically with a documented condition (dosage, pH, dataset split, budget). | Pair each diverging paper with the exact differing condition and locator. |
| `contradiction` | Comparable papers report opposite directions or incompatible magnitudes, and the discrepancy can be attributed to sample, method, baseline, condition, or metric. | Explicit attribution factor + side-by-side locators for all conflicting papers. |
| `unattributable_conflict` | Papers directly contradict each other, but reported details are insufficient to isolate the cause. | Log in `uncertainties[]`; do not fabricate an explanation; downgrade `status` from `"complete"`. |

---

## 4. Document Triage & Exception Rules

Account for **100%** of corpus files:
- `included`: Valid, in-scope primary study entered into `comparison_matrix[]`.
- `duplicate_version`: Same study appearing as preprint + journal version—link versions and avoid double-counting.
- `out_of_scope`: Off-topic paper—list in `document_triage[]` with explicit exclusion reason.
- `unreadable`: Corrupted PDF, unreadable figure/table, or missing file—list in `document_triage[]` and `uncertainties[]`; downgrade `status` from `"complete"`.

---

## 5. Pre-Delivery Self-Audit Scorecard

Run `python3 /skills/weekly-skill/scripts/multidoc_audit.py audit --result /app/output/result.json --corpus-dir /input` and verify:

- [ ] **100% Corpus Coverage**: Zero silently dropped documents (`DOC_COVERAGE_MISSING = 0`).
- [ ] **True Multi-Doc Comparison**: Not a single-paper summary (`SINGLE_PAPER_SUMMARY = 0`).
- [ ] **Uniform Matrix & Zero Silent Zero-Fill**: Identical dimensions across rows (`MATRIX_DIMENSION_DRIFT = 0`) and `"not_reported"` for missing cells (`SILENT_ZERO_FILL = 0`).
- [ ] **Zero Cross-Doc Misattribution**: Every quote and distinctive number belongs to its attributed paper (`CROSS_DOC_MISATTRIBUTION = 0`) with valid locators (`MISSING_LOCATOR = 0`).
- [ ] **Zero Silent Pooling**: No averaged/pooled numbers across mismatched axes (`SILENT_POOLING_INCOMPARABLE = 0`).
- [ ] **All Contradictions Surfaced**: Opposite directions explicitly reconciled or logged (`UNSURFACED_CONTRADICTION = 0`).
- [ ] **Honest Status & Native Contract**: `status` downgraded whenever unreadable files, blocking uncertainties, unattributable conflicts, or ≥ 40% missingness occur (`DISHONEST_COMPLETE_STATUS = 0`); native `output_contract` fields and `case_id` preserved verbatim.
