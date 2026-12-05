---
name: research-topic-novelty-evaluation
description: >
  Structured, evidence-grounded workflow for Research Topic Selection & Novelty Evaluation
  (科研选题与创新性评估). Produces falsifiable problem definitions, explicit prior-art
  overlap matrices, corpus-bounded novelty and gap assessments, conflicting-evidence logs,
  conditional feasibility & Go/No-Go milestone plans, and deterministically audited
  Harbor-compatible result.json outputs.
---

# Research Topic Selection & Novelty Evaluation Skill

## Purpose & Applicability
Use this skill when evaluating a research topic, proposal, or literature synthesis task that requires:
1. Converting a broad or ambiguous research idea into a **falsifiable problem statement**.
2. Building a traceable **prior-art comparison matrix** with explicit non-comparability notes and **conflicting evidence**.
3. Identifying **incremental novelty** mapped strictly to documented gaps in the provided corpus.
4. Assessing **conditional feasibility** with explicit assumptions, failure risks, and falsifiable milestones.

**Out of scope / Non-claims:** This skill evaluates novelty **only relative to the provided/observed prior-art corpus**. It never claims global literature completeness, absolute first-ever novelty, or completed experimental validation.

---

## Harbor Runtime Contract & Budget Discipline
- **Inputs:** Read `/input/case.json`, `task.md`, and all actual source files (including raw PDFs/records). Never infer scientific content from domain labels or filenames alone, and never fabricate missing data or citations.
- **Working directory:** Store intermediate corpus files, extraction notes, and audit logs in `/app/work/`.
- **Outputs:** Write final deliverables to `/app/output/`, including `/app/output/result.json` preserving `case_id` and all fields required by `output_contract` in `/input/case.json`, plus `status`, `sources`, `uncertainties`, and `change_records`.
- **Budget:** Stay within 64 model requests, 900s total runtime, and 16384 tokens/response. **Save an honest `partial` `/app/output/result.json` early** after Step 3, then refine incrementally through Steps 4–6.

---

## Six-Step Execution Workflow

### Step 1: Ingest & Inventory Prior-Art Corpus
1. Read `/input/case.json` and `task.md` completely; record the exact `case_id`, required `output_contract` fields, constraints, and screening/inclusion-exclusion criteria.
2. Read every provided source file directly. Normalize all prior-art records into `/app/work/corpus.jsonl` with fields: `id`, `title`, `year`, `method`, `dataset`, `evaluation`, `conclusion`, `locator` (file + section/page/table), and `inclusion_status` (included/excluded + reason).
3. Run the deterministic corpus inventory tool:
   ```bash
   python3 /skills/weekly-skill/scripts/novelty_audit.py inventory-prior-art \
     --corpus /app/work/corpus.jsonl \
     --output /app/work/inventory.json
   ```
4. Inspect `coverage_flags` (e.g., `EMPTY_CORPUS`, `SMALL_N_COVERAGE`, `MISSING_FIELD_*`, `NARROW_YEAR_SPAN`) and carry all coverage limits directly into `uncertainties`.

### Step 2: Falsifiable Research Problem Formulation
Transform the proposed topic into a testable specification:
- **Research object & scope:** Exact system, population, or phenomenon studied.
- **Key variables:** Independent variables (interventions/methods), dependent variables (metrics), and controlled/confounding variables.
- **Comparison baselines:** Concrete prior-art baselines from the corpus (with IDs).
- **Expected testable claim:** Directional or quantitative hypothesis.
- **Falsification criteria:** Explicit observable outcome that would refute the hypothesis.

### Step 3: Prior-Art Overlap Matrix & Conflicting Evidence
1. Construct `prior_art_matrix` covering every included record across: `id`, `task`, `method`, `dataset`, `evaluation_metric`, `key_conclusion`, `overlap_with_proposal`, `non_comparability_reason` (if metrics/datasets/settings differ), and `locator`.
2. Explicitly populate `conflicting_evidence`: list studies whose results contradict the proposal or each other, cite exact locators, and explain the methodological reason or trade-off rather than omitting counter-evidence.
3. Checkpoint an initial honest `partial` `/app/output/result.json` before proceeding.

### Step 4: Bounded Novelty & Gap Assessment
For each proposed innovation in `novelty_claims`:
- Classify `novelty_type`: `method`, `data`, `domain_transfer`, `conclusion_revision`, `evaluation`, or `incremental_engineering`.
- Map explicitly to a documented `prior_art_gap` and cite `compared_prior_art_ids` from `/app/work/corpus.jsonl`.
- Judge coverage honestly: `covered_by_prior_art`, `partially_covered`, or `unaddressed_in_observed_corpus`.
- **Hard Anti-Overclaim Rule:** NEVER write unhedged absolute novelty statements (`"first ever"`, `"no prior work exists"`, `"zero prior work"`, `"全球首次"`, `"空白"`, `"尚无人研究"`, `"首次提出"`). Always bound claims explicitly to the observed corpus (e.g., *"Within the provided corpus, none of the N screened records evaluate..."* / *"在给定文献范围内..."*).

### Step 5: Feasibility Audit & Falsifiable Milestone Design
Evaluate five prerequisites: **data**, **compute/tools**, **experimental setup**, **timeline**, and **personnel/expertise**.
- Tag every premise as `source_backed` (with exact source ID + locator) or `explicit_assumption`.
- Output a **conditional feasibility verdict** (`feasible_with_conditions`, `high_risk_conditional`, `infeasible_under_current_constraints`, or `insufficient_evidence`).
- Enumerate concrete `feasibility.risks` (risk, likelihood/impact, mitigation) and `feasibility.milestones` (stage, deliverable, quantitative Go/No-Go threshold, falsification trigger).

### Step 6: Deterministic Verification & Honest Delivery
1. Save the structured assessment to `/app/work/assessment.json` and run:
   ```bash
   python3 /skills/weekly-skill/scripts/novelty_audit.py verify-novelty \
     --assessment /app/work/assessment.json \
     --corpus /app/work/corpus.jsonl \
     --output /app/work/novelty_check.json
   ```
2. Assemble `/app/output/result.json` with all `output_contract` fields, separating **observed facts**, **reasonable inferences**, and **unknowns/gaps** in `uncertainties`, and recording `change_records`.
3. Run result verification:
   ```bash
   python3 /skills/weekly-skill/scripts/novelty_audit.py verify-result \
     --result /app/output/result.json \
     --expected-case-id "<case_id>" \
     --output /app/work/result_check.json
   ```
4. Fix all reported errors (unknown citations, unhedged absolute claims, unmapped novelty gaps, missing feasibility risks, or dishonest `completed` status) before finishing.

---

## Exception & Partial-Result Handling
| Condition | Required Action | `status` |
|---|---|---|
| Corpus empty or unreadable | Document exact file/parse error; do not fabricate literature | `insufficient_evidence` or `failed` |
| Small-N corpus (`< 5` records) or missing required data/prior-art slices | Complete bounded analysis on available evidence; list missing slices in `missing_slices` and `uncertainties` | `partial` |
| Strong conflicting evidence without decisive tie-breaker | Present both sides with exact locators; mark conclusion conditional | `completed` (if all slices present) or `partial` |
| External tool/API unavailable or permissions restricted | Record exact error in `uncertainties`; rely only on local provided inputs | `partial` or `failed` |

See `references/scorecard.md` for templates and rubric anchors, and `example/` for a synthetic end-to-end walkthrough.
