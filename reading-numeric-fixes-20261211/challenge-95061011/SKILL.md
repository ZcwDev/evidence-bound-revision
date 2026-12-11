---
name: multidoc-comparison-synthesis
description: Compare and synthesize multiple scientific documents onto a unified common-field comparison matrix with exact source_document_id and single-hash paragraph_id grounding (path.md#L4), whole-document absence locators for not_reported cells, quote-supported sample provenance, measurement/fit-basis provenance, per-convention confounder sensitivity bounds, structured comparability_partition and pooling_decision declarations, primary-over-secondary authority hierarchy, and deterministic audit via /skills/weekly-skill/scripts/multidoc_audit.py. Use when comparing multiple papers, building evidence matrices, reconciling conflicting findings, or integrating cross-document scientific claims.
---

# Multi-Document Comparison & Synthesis

Read all actual corpus documents, `/input/case.json`, `task.md`, and `/input/comparison-workorder.json` (when present) before synthesizing. Never infer content from filenames or domain labels, never conflate findings across papers, never silently zero-fill or extrapolate missing cells, and never pool incomparable metrics, fit bases, physical conditions, datasets, materials, pollutants, or dyes. A single-paper summary does not satisfy multi-document comparison.

## 1. Corpus Inventory, Authority Hierarchy & Version Triage

1. Inventory every supplied file and workorder entry first: `python3 /skills/weekly-skill/scripts/multidoc_audit.py inventory --root /input --out /app/work/inventory.json` (absolute path; never bare `scripts/...`).
2. Account for **100% of corpus documents**—zero silently dropped files. Classify each as `included` (primary empirical study), `included_secondary_audit_only` (secondary review—enforce **primary-over-secondary authority hierarchy**, zero double-counting, and audit citation distortions plus omitted error bars or sample sizes), `duplicate_version` (link preprint/journal revisions without double-counting), `out_of_scope` (explicit reason), or `unreadable` (corrupted/missing).
3. Extract text from actual PDFs (`pdftotext`/`pypdf`), tables, Markdown, DOCX or JSON under `/app/work`. Verify title, author and every cited line number against the real file. Preserve the case's native `output_contract` fields, `/input/...` path style, and `case_id` verbatim; keep `sources[]` homogeneous objects (never mix a bare string into the source list).

## 2. Two-Level Common-Field Matrix, Locator Syntax & Absence Hygiene

1. **Level 1 — Uniform Field Schema (`对得齐`)**: map every included primary document onto the exact same dimensions covering all 7 rubric groups: (a) study object/target, (b) data source/dataset/sample size & denominator/split, (c) method & baseline/control setup, (d) experimental conditions **and resource/compute `budget`**, (e) metrics, units, definitions & measurement/fit-basis provenance, (f) conclusions & effect direction, (g) limitations. Any heading that names `budget` requires a matching `budget` field in every row.
2. **Locator syntax**: reported cells use one single-hash line anchor (`paper_a_zhang2023.md#L4`) plus `locator`; `not_reported` cells use `paragraph_id: null` unless the author states the absence on a real line, then `paragraph_id` and `locator` name that line, with `full_document_searched: true`, `document_scope` and `checked_lines` kept alongside; otherwise `locator: full_document_searched: not_reported`—never a phrase in `paragraph_id`. Never double the hash before `L`; put a two-line span in `supporting_locators[]`. Cells also carry `source_document_id`, `units`/`denominator`, `fit_basis`/`measurement_basis` when applicable, and a verbatim quote that appears on the cited line.
3. **Sourced-only values (`填得准`)**: a cell may not add a qualifier the quote lacks. Write "powders; cold-pressed at 360 MPa" only because the sentence says so; never invent a sample-origin qualifier (supplier, purchased vs synthesized) the paper does not state, and never quote a nearby result sentence as a metric definition.
4. **Honest Missingness**: when a dimension is unreported, write `not_reported` (never `0`, `0.0`, borrowed values or extrapolations), set `paragraph_id: null` (never a phrase in an anchor field), use the whole-document absence locator above, and add `absence_scope` + `checked_lines`. If the author says "not tested/not reported", anchor `paragraph_id` to that sentence's real line (`paper_a_zhang2023.md#L6`), keep the whole-document fields and the same anchor in `author_statement_locator`, and make `quote` sit verbatim on that line so quote and anchor share one source. Use `not_applicable` only when the axis genuinely does not apply, and keep the exact mean ± SD/SE/IQR, sample size and denominator notation.

## 3. Strict Comparability Gate, Confounder Sensitivity & Non-Pooling

1. Before any quantitative synthesis, ranking or cross-paper delta, test `task`, `metric`, `fit_basis`/`measurement_basis`, `units`/denominators, `material`, `pollutant`/dye/dataset/split, `budget`, and physical conditions (`temperature`, `pH`, `concentration`, blocking/non-blocking `electrode`, `pressure`).
2. **Structured Partition & Pooling Decision**: emit top-level `comparability_partition` (`comparable_subsets[]`, `noncomparable_items[]` naming exact differing axes) AND `pooling_decision` (`not_pooled`/`stratified_only`/`pooled` + rationale + `blocking_confounders[]`) to block invalid rankings and silent pooling.
3. **Quantitative Sensitivity Bounds**: when conditions differ, report `sensitivity_bounds[]` with formula, inputs, units, source locators and the varied condition, or `not_computable` plus the missing parameter. When the source omits its fit convention (e.g. ln σ vs ln σT), compute **each convention separately**, report each interval, and label any combined range explicitly as an **envelope across conventions, not a single-model interval**. Never extrapolate a bound into `comparison_matrix[]` or restate it as measured.
4. **Zero Silent Pooling**: never average across unlike datasets, dyes, conditions, fit bases or denominators. For strictly convertible units, put the participating `source_document_ids` and exact `unit_conversion_formula` (e.g. `1 mg/L = 1 µg/mL`) on the synthesis entry. Provide a list of exact equalities when more than two unit labels must be connected. Preserve the original values and units in the matrix, then show the converted values separately and report any remaining difference. Unsupported or ambiguous units stay separate with the reason in `noncomparable_items[]`.

## 4. Cross-Document Consensus, Contradiction & Attribution

1. Classify findings as `consensus`, `conditional_divergence`/`partially_consistent`, `contradiction` (attributed to sample, method, baseline, condition, fit-basis or metric), or `unattributable_conflict` (logged in `uncertainties[]`).
2. Ground every claim in evidence cards citing exact `source_document_id` + single-hash `paragraph_id` + quote for each participating paper.
3. **Direction Claims Stay Inside a Fit Basis**: bulk-vs-total, ITT-vs-per-protocol or raw-vs-normalized pairs are diagnostic only and must be labelled not head-to-head. A within-paper direction (same pellets, same temperature, bulk > total) is allowed with an explicit no-cross-paper qualifier; a cross-paper direction claim needs aligned metric, basis and conditions.
4. **One canonical verdict block**: keep the detailed verdicts in `evidence_synthesis.verdicts`; any top-level `syntheses` must be a short index (`verdict_id`, `verdict`, one-line summary, pointer), never a verbatim duplicate. Report relative 1σ/CI and denominators when discussing spread.

## 5. Contract-Friendly Audit, Incremental Delivery & Honest Status

1. Work in `/app/work`; save an honest partial `/app/output/result.json` early and refine within the delivery budget.
2. Run the non-blocking-by-default self-audit: `python3 /skills/weekly-skill/scripts/multidoc_audit.py audit --result /app/output/result.json --corpus-dir /input`. The CLI exits `0` by default with structured `errors[]`/`warnings[]`; use `--strict` in CI only, never as a delivery gate.
3. **Self-contained report**: the human-readable report must stand alone—state counts, locators and interval conventions directly, and never explain internal script regexes or private engineering tokens.
4. **Honest Status Rule**: set `status` to `partial`, `insufficient_evidence` or `failed` (never `complete`) whenever an input document or blocking supplement is missing, key dimensions are unreported, or noncomparability/unattributable conflicts block full synthesis.
5. Field dictionary, comparability checklist and synthetic example: [README.md](README.md), [references/scorecard.md](references/scorecard.md), [example/README.md](example/README.md).

## 6. Pre-Delivery Checklist

- Coverage: N/N documents triaged; matrix rows share one dimension set; reported cells have single-hash `paragraph_id` + `locator` with no `##`; `not_reported` cells carry `full_document_searched` + `checked_lines`, `paragraph_id: null` unless an author absence sentence is anchored on its own line, and no absence quote without that anchor.
- Provenance: every quote verified on its cited line; title/author anchors checked against the real file; zero cross-document values; no inferred sample origins.
- Discipline: diagnostics live only in `sensitivity_bounds[]`; no averaging or ranking across non-aligned bases; report is self-contained and `status` matches the evidence.
