---
name: multidoc-comparison-synthesis
description: Compare and synthesize multiple scientific documents onto a unified common-field comparison matrix with exact source_document_id and paragraph_id grounding, whole-document absence locators for not_reported cells, measurement/fit-basis provenance, quantitative confounder sensitivity bounds, structured comparability_partition and pooling_decision declarations, primary-over-secondary authority hierarchy, and single-pass non-blocking audit via /skills/weekly-skill/scripts/multidoc_audit.py. Use when comparing multiple papers, building evidence matrices, reconciling conflicting findings, or integrating cross-document scientific claims.
---

# Multi-Document Comparison & Synthesis

Read all supplied corpus documents, `/input/case.json`, `task.md`, and `/input/comparison-workorder.json` (when present) in a single fast pass before synthesizing. Never infer content from filenames or domain labels, never conflate findings across papers, never silently zero-fill or extrapolate missing cells, and never pool incomparable metrics, fit bases, physical conditions, datasets, materials, pollutants, or dyes. A single-paper summary does not satisfy multi-document comparison.

## 1. Corpus Triage & Primary-over-Secondary Authority Hierarchy

1. Account for **100% of corpus documents**—zero silently dropped files. Classify each document as `included` (primary empirical study), `included_secondary_audit_only` (secondary review—enforce **primary-over-secondary authority hierarchy** and never double-count secondary review papers over primary studies; audit citation distortions and omitted error bars/sample sizes), `duplicate_version` (link preprint/journal revisions without double-counting), `out_of_scope` (explicit reason), or `unreadable` (corrupted PDF, unreadable table/figure, or missing file).
2. Extract text directly from actual PDFs (`pdftotext`/`pypdf`), tables, Markdown, DOCX, or JSON files under `/app/work`. Honor the case's native `output_contract` fields, path style (including `/input/...`), and `case_id` verbatim.

## 2. Common-Field Extraction Matrix & Absence Locator Hygiene

1. **Uniform Field Schema (`对得齐`)**: Map every included primary document onto the exact same comparison dimensions covering all 7 rubric groups: (a) study object / task & target material/pollutant, (b) data source / dataset version / sample size & denominator / split, (c) method & baseline setup, (d) experimental conditions & compute/resource budget, (e) evaluation metrics, units, control definitions & **measurement/fit-basis provenance** (e.g., bulk vs total conductivity, ITT vs PP, raw vs normalized), (f) main quantitative/qualitative conclusions & effect direction, (g) explicit limitations.
2. **Verbatim Attribution & Spread Preservation (`填得准` & `查得回`)**: Every reported matrix cell MUST carry its exact `source_document_id`, `paragraph_id` (plus page/section/table/figure locator), original `units`/denominator, `fit_basis`/`measurement_basis` when applicable, and short verbatim quote. Preserve reported spread (mean ± SD/SE, IQR, range) and denominators verbatim; double-check every number against its own paper to prevent cross-paper context bleed.
3. **Whole-Document Absence Locator Hygiene**: Any `"not_reported"` / `null` metric absent from a document (never `0`, `0.0`, borrowed, or extrapolated) MUST use `"full_document_searched: not_reported"` (or exact author-statement line `#L...` ONLY when the author explicitly states the metric was not measured); never assign a spurious line or section locator where the metric does not appear.

## 3. Comparability Partition, Pooling Decision & Confounder Sensitivity

1. Test pairwise and group comparability across `task`, `metric`, `fit_basis`/`measurement_basis` (bulk vs total, ITT vs PP, raw vs normalized), `units` & denominators ($N$, dosage, concentration), `material`/catalyst/model family, `pollutant`/dye/dataset/split, `budget`, and physical/experimental conditions (`temperature`, `pH`, `concentration`, blocking vs non-blocking EIS `electrode`, `pressure`).
2. **Explicit `comparability_partition` & `pooling_decision`**: Whenever conditions or fit bases prevent head-to-head ranking, emit top-level `comparability_partition` (`comparable_subsets[]`, `noncomparable_items[]` naming exact differing axes) AND `pooling_decision` (`"not_pooled"` | `"stratified_only"` | `"pooled"` with `rationale` and `blocking_confounders[]`). Never average/pool across unlike datasets, dyes, conditions, fit bases, denominators, or units (strictly convertible units require an explicit `unit_conversion_formula`).
3. **Quantitative Confounder Sensitivity & Fit-Basis Provenance**: When experimental conditions differ across primary studies (e.g., temperature $\Delta T$ via Arrhenius $E_a$ bound, concentration/pH, blocking vs non-blocking EIS), state exact measurement/fit basis (bulk vs total, ITT vs PP) and provide bounded sensitivity reasoning in `sensitivity_bounds[]` (recording formula, inputs, units, locators, or `"not_computable"` with missing-parameter reason) without fabricating or extrapolating missing measurements into `comparison_matrix[]`. Log unspecified fit bases in `uncertainties[]`.

## 4. Cross-Document Consensus, Contradiction & Attribution Synthesis

1. Classify cross-document findings as `consensus`, `conditional_divergence` / `partially_consistent`, `contradiction` (attributed to sample, method, baseline, condition, fit-basis, or metric), or `unattributable_conflict` (logged in `uncertainties[]`).
2. Ground every synthesis claim and conflict attribution in multi-document evidence cards citing exact `source_document_id` + `paragraph_id` for every participating paper.

## 5. Concise Canonical JSON, Single-Pass Non-Blocking Audit & Honest Status

1. Keep `/app/output/result.json` concise and canonical; honor native `output_contract` verbatim and NEVER emit internal `self_audit.command` runtime paths. Save an honest draft early and refine within the request/time/token budget.
2. Run **at most 1 single non-blocking audit call at the end**:
   ```bash
   python3 /skills/weekly-skill/scripts/multidoc_audit.py audit --result /app/output/result.json --corpus-dir /input
   ```
   Exits `0` by default with structured `errors[]`/`warnings[]` (`--strict` exits `1` in CI only, never as a delivery gate).
3. **Honest Status Rule**: Set `status` to `"partial"`, `"insufficient_evidence"`, or `"failed"` (never `"complete"`) whenever any input document or blocking figure/table is missing/unreadable, key dimensions are unreported, or noncomparability/unattributable conflicts block full quantitative synthesis.
4. Reference scorecard and synthetic walkthrough: [README.md](README.md), [references/scorecard.md](references/scorecard.md), [example/README.md](example/README.md).
