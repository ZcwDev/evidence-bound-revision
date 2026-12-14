---
name: research-frontier-trend-analysis
description: Conducts verifiable research frontier and trend analysis from concrete literature corpora—producing deterministic temporal/topic statistics, topic evolution phases, stage-balanced representative works, evidence-backed research gaps, and strict provenance-verified Harbor result.json outputs without fabricated counts or overclaiming.
---

# Research Frontier & Trend Analysis Skill

Use this skill for literature-based **research frontier and trend analysis** (`研究前沿与趋势分析`), synthesizing temporal trends, topic evolution, representative works, and research gaps with strict evidence provenance and explicit uncertainty boundaries.

## Core Principles (Anti-Failure Guardrails)

1. **Actual Files Are Ground Truth**: Inspect `/input/case.json`, `task.md`, and every actual source file (PDF, JSON/JSONL, CSV, metadata) directly. Never infer or fabricate data from folder names or potentially inaccurate domain labels.
2. **Deterministic Quantification Only**: Compute all per-year counts, topic/cluster shares, time-window shares, and YoY deltas strictly via `scripts/trend_audit.py`. Never invent missing calendar years, citation counts, or future projections.
3. **Small-N & 口径 Honesty**: Flag small samples (`n < 5`) explicitly; state date basis (`published`, `online_first`, `preprint`, or `missing`) and how corpus boundaries affect trend interpretation.
4. **No Baseline Anti-Patterns**:
   - Do NOT treat top-k retrieved items as the "frontier".
   - Do NOT equate keyword frequency hype with a real "trend".
   - Do NOT mistake terminology rebranding/drift or homonyms (`术语漂移/同名异义`) for a new subfield.
   - Do NOT pick representative works solely by total citation count (preserve long-tail method-originating works across stages).
   - Do NOT equate "not retrieved" with a "research gap" — gaps require explicit scope, recurring unresolved problems, method failure boundaries, or unresolved conflicts.
   - Do NOT claim global completeness/novelty or completed experiments when operating on a bounded corpus.
5. **Strict Provenance & Honest Status**: Every frontier, evolution, inflection, representative-work, and gap claim must cite exact `record_id`s and verbatim excerpts. Whenever time windows, corpora, or metadata are missing/unavailable, document them in `uncertainties` and set `status` to `"partial"` or `"insufficient_evidence"` (never `"complete"`).
6. **Observed ≠ Forecast**: Tag every count, share, and delta as `observed` (computed by `trend_audit.py` from the actual corpus) or `extrapolated` (speculative inference); never present an extrapolation as a measured statistic.

## Execution Workflow (Harbor Runtime: `/skills/weekly-skill`)

Work under `/app/work` and write final deliverables to `/app/output`. Respect the runtime budget (64 requests / 900s): **save an honest partial `/app/output/result.json` early**, then refine and verify incrementally.

### Step 1: Inspect Inputs & Contract
1. Read `/input/case.json` and `task.md` completely.
2. Extract `case_id`, the exact research question, all required `output_contract` fields, and the actual file list under `/input/`.
3. Inspect actual source files (for PDFs, extract text from the actual PDF; never rely on pre-labeled guesses). Record file paths and SHA-256 digests.

### Step 2: Screen & Normalize the Corpus
1. Write explicit inclusion/exclusion rules grounded in the case's research question.
2. Build `/app/work/corpus_normalized.jsonl` (one JSON object per record) containing only facts verified from the actual files:
   - `record_id`: exact stable source ID
   - `title`, `year` (integer, or `null` if genuinely missing — never imputed), `date_basis` (`published` / `online_first` / `preprint` / `unknown`)
   - `cluster` (canonicalized topic/subfield label; record any synonym merge or polysemy disambiguation rules separately)
   - `screening_status`: `"included"` or `"excluded"` (with `exclusion_reason` if excluded; retain excluded records so gap claims have exclusion evidence)
   - `excerpts`: short verbatim quotes with page/section locators
3. Keep material facts, reasonable inferences, and indeterminate items strictly separated.

### Step 3: Run Deterministic Trend Quantification
Run the bundled stdlib script (adjust path to `/skills/weekly-skill/scripts/trend_audit.py` in Harbor):

```bash
python3 /skills/weekly-skill/scripts/trend_audit.py compute-trends \
  --corpus /app/work/corpus_normalized.jsonl \
  --window-size 2 \
  --small-n 5 \
  --output /app/work/trend_stats.json
```

Inspect `/app/work/trend_stats.json`:
- Verify `corpus_sha256`, `included_records`, `excluded_records`, `observed_years`, `missing_calendar_years`, `missing_year_ids`, and `warnings`.
- Copy exact numbers from `by_year`, `by_cluster`, and `time_windows` into your synthesis; never compute counts by hand or extrapolate across `missing_calendar_years`.

### Step 4: Synthesize the Four Verifiable Pillars
Populate the required `output_contract` fields in `/app/output/result.json` (plus a readable markdown synthesis if requested) covering:
1. **Temporal Trends (`时间趋势`)**: Annual and time-window counts, shares, YoY deltas, `date_basis` distribution, distinguishing discrete small-N fluctuations (`n < 5`) from genuine inflection points.
   - **Frontier-trend signals**: Report growth inflection (sign change in YoY delta vs. prior window), citation/venue concentration (top-record/top-venue share; HHI if computable), and maturity-vs-hype separation (sustained multi-year output + method/benchmark consolidation vs. one-year term spikes); mark `n < 5` cells exploratory.
2. **Topic Evolution (`主题演化`)**: Chronological phases showing emergence, merge, split, and decline; explicitly document terminology drift, synonym merging rules, and homonym exclusions.
3. **Representative Works (`代表性工作`)**: Representative records per phase with explicit selection criteria (e.g., methodological origin, paradigm shift, benchmark/evaluation turning point, conflict anchor) and coverage across stages.
4. **Research Gaps & Evidence Matrix (`研究空白与证据矩阵`)**: Structured evidence matrix (`record_id`, screening decision, comparable fields, verbatim excerpt/locator) and bounded gaps grounded in unresolved recurring problems, failure regimes, or conflicting evidence—never "absence of search hits".
5. **Uncertainties & Boundaries (`不确定性与边界`)**: Explicitly separate:
   - Missing materials/metadata/time slices (`缺失`)
   - Indeterminate/conflicting judgments (`无法判断`)
   - Tool/runtime errors (`运行失败`)
6. **Falsifiable Next-12-Month Milestones (`可证伪的12个月里程碑`)**: For each frontier/gap claim, add `next_12m_milestones` with ≥1 observable, testable prediction (e.g., target venue/benchmark adoption, replication/failure report, dataset/scale extension) and its disconfirming condition; mark predictions as speculative inference, not observed fact.
   - Every predicted trend must ship with an explicit `kill_condition` (the concrete observation that would falsify it) and `falsification_window`; a prediction without a stated kill-condition is inadmissible and must be dropped or downgraded to `observed`.

### Step 5: Verify Claims & Result Before Finalizing
1. Export structured claims with `evidence_ids`, verbatim `excerpts`, and `metrics` to `/app/work/claims.json`, then verify:

```bash
python3 /skills/weekly-skill/scripts/trend_audit.py verify-claims \
  --claims /app/work/claims.json \
  --corpus /app/work/corpus_normalized.jsonl \
  --output /app/work/claims_audit.json
```

Fix any `FABRICATED_RECORD_ID`, `EXCLUDED_RECORD_CITED`, `QUANTITATIVE_MISMATCH`, or `UNSUPPORTED_YOY_CLAIM` errors before proceeding.

2. Validate `/app/output/result.json`:

```bash
python3 /skills/weekly-skill/scripts/trend_audit.py verify-result \
  --result /app/output/result.json \
  --corpus /app/work/corpus_normalized.jsonl \
  --output /app/work/result_audit.json
```

Confirm:
- All original `output_contract` fields and `case_id` are present.
- `status` is `"partial"` or `"insufficient_evidence"` whenever missing time windows, corpora, or metadata are recorded in `uncertainties`.
- `sources` and `change_records` are honest and reproducible.

## Exception Handling Quick Reference

| Condition | Required Action | `status` |
|---|---|---|
| Empty corpus / zero included records | Record exact search/screening scope in `uncertainties`; do not invent trends | `insufficient_evidence` |
| Missing years / calendar gaps / missing metadata | Keep `year: null` (no imputation); report `missing_year_ids` and `missing_calendar_years` in `uncertainties` | `partial` |
| Severe terminology ambiguity / homonyms | Document disambiguation rules and excluded ambiguous IDs; flag unresolved cases in `uncertainties` | `partial` (if unresolved) |
| Conflicting evidence across sources | Present both sides with exact `record_id` + verbatim excerpts; do not force a consensus | `complete` or `partial` |
| Unreadable file / permission error | Record exact path and error under runtime failures in `uncertainties`; proceed with readable files | `partial` or `failed` |

## Additional Resources
- Detailed rubric alignment & self-check checklist: `references/scorecard.md`
- Usage guide, schema specification & CLI reference: `README.md`
- Clearly labeled synthetic walkthrough: `example/`
