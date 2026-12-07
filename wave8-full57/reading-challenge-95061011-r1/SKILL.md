---
name: multidoc-comparison-synthesis
description: Compare and synthesize multiple scientific documents onto a unified common-field comparison matrix with exact source_document_id and paragraph_id grounding, explicit comparability testing across task/metric/units/material/pollutant/budget/population/denominators, consensus-vs-contradiction attribution, and anti-pooling audit via /skills/weekly-skill/scripts/multidoc_audit.py. Use when comparing multiple papers, building evidence matrices, reconciling conflicting findings, or integrating cross-document scientific claims.
---

# Multi-Document Comparison & Synthesis

Read all actual corpus documents, `/input/case.json`, `task.md`, and `/input/comparison-workorder.json` (when present) before synthesizing. Never infer content from filenames or domain labels, never conflate findings across papers, never silently zero-fill missing cells, and never pool incomparable metrics, datasets, materials, pollutants, or dyes. A single-paper summary does not satisfy multi-document comparison.

## 1. Corpus Inventory, Scope & Version Triage

1. Inventory every supplied file and workorder entry first:
   ```bash
   python3 /skills/weekly-skill/scripts/multidoc_audit.py inventory --root /input --out /app/work/inventory.json
   ```
2. Account for **100% of corpus documents**—zero silently dropped files. Classify each document as `included`, `duplicate_version` (same study preprint/journal revision—link versions instead of double-counting), `out_of_scope` (off-topic paper with explicit reason), or `unreadable` (corrupted PDF, unreadable table/figure, or missing file).
3. Extract text directly from actual PDFs (`pdftotext`/`pypdf`), tables, Markdown, DOCX, or JSON files under `/app/work`. Record SHA-256 digests when helpful and preserve the case's native `output_contract` fields, path style (including `/input/...`), and `case_id` verbatim.

## 2. Two-Level Common-Field Extraction Matrix

1. **Level 1 — Uniform Field Schema (`对得齐`)**: Map every included document onto the exact same comparison dimensions covering all 7 rubric field groups: (a) study object / task & target material/pollutant, (b) data source / dataset version / sample size & denominator / split, (c) method & baseline setup, (d) experimental conditions & compute/resource budget, (e) evaluation metrics, units & control definitions, (f) main quantitative/qualitative conclusions & effect direction, (g) explicit limitations.
2. **Verbatim Attribution & Unit Pairing (`填得准` & `查得回`)**: Every matrix cell MUST carry its exact `source_document_id`, `paragraph_id` (plus page/section/table/figure locator), original `units`/denominator, and short verbatim quote so any reader can audit or recompute the cell. Double-check every number against its own paper to eliminate cross-paper context bleed.
3. **Honest Missingness**: When a paper does not report a dimension, record `"not_reported"` (never `0`, `0.0`, `"N/A"` cast to zero, or borrowed values from another paper).

## 3. Strict Apples-to-Apples Comparability Gate

Before any quantitative synthesis, ranking, or cross-paper delta calculation, test pairwise and group comparability across **all 6 core axes + study design**:
- `task` / target endpoint, `metric` definition (e.g., macro-F1 vs micro-F1, removal % vs rate constant $k$), `units` & denominators ($N$, dosage, concentration), `material` / catalyst / model family, `pollutant` / dye / dataset split, and `budget` (epochs, tokens, reaction time, illumination power).
- Partition papers into explicit **`comparable_subsets[]`** (sharing aligned axes) and **`noncomparable_items[]`** (explicitly stating which axis differs).
- **Zero Silent Pooling**: NEVER average, pool, or compute cross-paper means/ranges across unlike datasets, pollutants, dyes, populations, units, or budgets. If units are strictly convertible (e.g., mg/L vs µg/mL), show the exact conversion formula alongside both raw and normalized values; otherwise retain separate rows.

## 4. Cross-Document Consensus, Contradiction & Attribution Synthesis

1. For each synthesis theme or research question, classify cross-document findings into one of four explicit verdicts (`说得清`):
   - `consensus` (consistent direction and aligned scope across comparable papers),
   - `conditional_divergence` / `partially_consistent` (direction or magnitude shifts systematically with an identified condition),
   - `contradiction` (direct conflict under comparable conditions, attributed to sample, method, baseline, condition, or metric),
   - `unattributable_conflict` (mutually contradictory findings with insufficient reported detail to isolate the cause—log explicitly in `uncertainties`).
2. Ground every synthesis claim and conflict attribution in multi-document evidence cards citing exact `source_document_id` + `paragraph_id` for every participating paper—never detach a conclusion from its source locators.

## 5. Contract-Friendly Audit, Incremental Delivery & Honest Status

1. Work in `/app/work`; save an honest partial `/app/output/result.json` early and refine within the 64-request / 900s / 16384-token budget so the comparison table remains reproducible and extensible for future papers.
2. Run the non-blocking-by-default self-audit (accepts `/input/...` & `/app/...` paths, plain-string or object `sources`/`uncertainties`, optional `sha256`; catches dropped documents, single-paper summaries, silent zero-filling, cross-paper quote/number misattribution, silent pooling of incomparable axes, unsurfaced contradictions, and dishonest status):
   ```bash
   python3 /skills/weekly-skill/scripts/multidoc_audit.py audit --result /app/output/result.json --corpus-dir /input
   ```
3. **Honest Status Rule**: Set `status` to `"partial"`, `"insufficient_evidence"`, or `"failed"` (never `"complete"`) whenever any input document is missing/unreadable, key comparison dimensions are unreported across sources, or noncomparability/unattributable conflicts prevent full quantitative synthesis.
4. Full rubric scorecard, field dictionary, comparability checklist, and synthetic example: [README.md](README.md), [references/scorecard.md](references/scorecard.md), [example/README.md](example/README.md).
