# Research Topic Selection & Novelty Evaluation Scorecard

This reference provides reusable templates, taxonomies, and verification anchors for the `research-topic-novelty-evaluation` skill.

---

## 1. Core Deliverable Completeness Matrix

Every evaluation must satisfy all **4 deliverables** and **6 evidence categories**:

| Dimension | Required Elements | Verification Check |
|---|---|---|
| **1. Research Problem Definition** | Research object, independent/dependent/control variables, corpus-backed baselines, testable hypothesis, explicit falsification criteria | Can an independent researcher design a pass/fail test from the statement? |
| **2. Screening & Prior-Art Comparison** | Search/screening scope, inclusion/exclusion rules, comparison matrix (`task`, `method`, `dataset`, `evaluation_metric`, `key_conclusion`, `locator`), explicit `non_comparability_reason` | Are all cited IDs verified in `corpus.jsonl` with exact locators? |
| **3. Conflicting Evidence & Traceability** | Dedicated `conflicting_evidence` log citing contradictory studies, locators, and resolution/trade-off reasoning | Are counter-examples explicitly logged rather than omitted? |
| **4. Novelty & Gap Identification** | Novelty type classification, explicit mapping to `prior_art_gap` + `compared_prior_art_ids`, coverage judgment (`covered_by_prior_art` / `partially_covered` / `unaddressed_in_observed_corpus`) | Are all claims strictly bounded to the observed corpus (zero unhedged absolute claims)? |
| **5. Feasibility & Milestones** | Audit of data, compute/tools, experimental setup, timeline, personnel; every premise tagged `source_backed` or `explicit_assumption`; concrete `risks` + falsifiable Go/No-Go `milestones` | Does every feasibility premise have either a source locator or an explicit assumption tag? |
| **6. Synthesis & Uncertainties** | Clear separation of observed facts, reasonable inferences, and unknowns/gaps; honest `status` (`completed` / `partial` / `insufficient_evidence` / `failed`) | If required slices are missing, is `status` set to `partial` or `insufficient_evidence`? |

---

## 2. Novelty Classification Taxonomy

Use one of the following standardized `novelty_type` labels for each claim:

| `novelty_type` | Definition | Common Pitfall to Avoid |
|---|---|---|
| `method` | New algorithm, model architecture, theoretical formulation, or experimental protocol | Do not label hyperparameter tuning or library swaps as method innovation. |
| `data` | New curated dataset, measurement modality, annotation schema, or benchmark split | Verify whether an existing dataset already covers the same distribution. |
| `domain_transfer` | Applying an established method to a distinct domain with new physical/statistical constraints | Do not claim theoretical novelty when the contribution is cross-domain transfer. |
| `conclusion_revision` | Refuting, refining, or bounding an existing empirical/theoretical conclusion | Must cite the specific prior conclusion being revised and why conditions differ. |
| `evaluation` | New diagnostic metric, ablation protocol, or stress-test benchmark | Must explain why existing metrics fail to capture the target failure mode. |
| `incremental_engineering` | Practical speed, memory, reproducibility, or deployment improvement | Label honestly as engineering improvement rather than conceptual breakthrough. |

---

## 3. Anti-Overclaim Wording Guide

| Prohibited Unhedged Phrasing | Acceptable Corpus-Bounded Phrasing |
|---|---|
| `"This is the first ever study to..."` | `"Within the provided corpus (N=9), no included study evaluates..."` |
| `"No prior work exists on..."` | `"Among the screened records in this corpus, prior work addresses X (P01, P03) but does not test Y."` |
| `"全球首次提出 / 填补领域空白 / 尚无人研究"` | `"在给定文献范围内（N=9），现有工作（P01、P03）尚未覆盖该条件下的对照验证。"` |
| `"Technical route is feasible."` | `"Feasible conditional on obtaining dataset D (assumption A1) and GPU budget B (source S2); primary risk is R1."` |

---

## 4. Feasibility & Falsifiable Milestone Template

Each feasibility evaluation should include:
- **Prerequisites table:** `(resource_category, requirement, status, premise_type: source_backed | explicit_assumption, locator_or_rationale)`
- **Risks list:** `(risk_id, description, severity, mitigation, fallback_plan)`
- **Falsifiable Go/No-Go Milestones:**
  - `M1 (Data & Baseline Reproduction)`: Replicate baseline metric within tolerance `±δ` on subset `S`. **No-Go trigger:** baseline cannot be reproduced or required data slice is unavailable.
  - `M2 (Ablation & Core Hypothesis Test)`: Test primary variable against baseline under matched evaluation protocol. **No-Go trigger:** effect size falls below pre-registered threshold or contradicts core assumption.
  - `M3 (Stress Test & Conflict Resolution)`: Evaluate on edge-case / conflicting-evidence regime. **No-Go trigger:** failure modes invalidate the scoped claim.

---

## 5. Automated Audit Gate (`scripts/novelty_audit.py`)

Before final delivery, all three subcommands must be executed and recorded:
1. `inventory-prior-art --corpus <path>` -> `ok: true` (or explicit `insufficient_evidence` if corpus is empty).
2. `verify-novelty --assessment <path> --corpus <path>` -> `ok: true`, `error_count: 0`.
3. `verify-result --result <path>` -> `ok: true`, `error_count: 0`.
