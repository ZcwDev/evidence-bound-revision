# Research Topic Selection & Novelty Evaluation Scorecard (r2)

Reusable rubric anchors, canonical schema rules, taxonomies, and verification gates for `research-topic-novelty-evaluation`.

---

## 1. Core Deliverable Completeness Matrix

| Dimension | Canonical Field | Required Elements | Verification Check |
|---|---|---|---|
| **1. Problem Definition** | `problem_definition` | Research object, IV/DV/control variables, corpus-backed baselines, testable hypothesis, falsification criteria | Can an independent researcher run a pass/fail test? |
| **2. Overlap Comparison** | `overlap_matrix` | `id`, `task`, `method`, `dataset`, `evaluation_metric`, `key_conclusion`, `non_comparability_reason`, `locator` | Are all cited IDs in `corpus.jsonl`? No duplicate `prior_art_matrix`/`evidence_matrix`? |
| **3. Conflicting Evidence** | `conflicting_evidence` | Contradictory IDs, locators, trade-off explanation and resolution plan | Are counter-examples explicitly logged rather than omitted? |
| **4. Bounded Novelty** | `novelty_assessment.claims` | `claim_id`, `novelty_type`, corpus-scoped `claim`, `prior_art_gap`, `compared_prior_art_ids`, `coverage_judgment` | Zero unhedged absolute EN/ZH claims? No duplicate top-level `novelty_claims`? |
| **5. Conditional Feasibility** | `feasibility` | `verdict`, `premises` (`source_backed` vs `explicit_assumption`), `risks`, falsifiable Go/No-Go `milestones` | No duplicate top-level `milestones` or `feasibility_risks`? |
| **6. Provenance & Uncertainties** | `sources`, `uncertainties` | Uniform `{id, role, path, sha256, locator}` + typed `{id, category, severity, affected_ids, description}` | Portable relative POSIX paths, verified 64-hex SHA-256, honest `status`? |

---

## 2. Canonical Schema & Anti-Redundancy Rules

1. **Single canonical field per concept:**
   - Use `overlap_matrix` (NEVER emit both `overlap_matrix` and `prior_art_matrix`/`evidence_matrix`).
   - Use `novelty_assessment.claims` (NEVER duplicate into top-level `novelty_claims`).
   - Use `feasibility.milestones` and `feasibility.risks` (NEVER duplicate into top-level `milestones` or `feasibility_risks`).
2. **Uniform `sources[]` schema:**
   ```json
   {"id": "SRC-CORPUS", "role": "prior_art_corpus", "path": "example/synthetic_corpus.jsonl", "sha256": "<64-hex>", "locator": "lines:1-6"}
   ```
   - `path` MUST be a portable relative POSIX path (no leading `/`, `\`, `..`, drive letters, or URLs).
   - `sha256` MUST be a 64-char lowercase hex SHA-256 digest matching the file on disk.
3. **Structured typed `uncertainties[]` schema:**
   ```json
   {"id": "U-01", "category": "corpus_boundary", "severity": "medium", "affected_ids": ["CORPUS"], "description": "..."}
   ```
   - Allowed `category`: `corpus_boundary`, `missing_data`, `missing_slice`, `conflicting_evidence`, `non_comparability`, `methodological_assumption`, `feasibility_risk`, `external_validity`, `measurement_bias`, `tool_limitation`.
   - Allowed `severity`: `low`, `medium`, `high`, `critical`.

---

## 3. Novelty Classification Taxonomy

| `novelty_type` | Definition | Pitfall to Avoid |
|---|---|---|
| `method` | New algorithm, architecture, theoretical formulation, or experimental protocol | Do not label hyperparameter tuning or library swaps as `method`. |
| `data` | New curated dataset, measurement modality, annotation schema, or benchmark split | Verify whether existing records cover the same distribution. |
| `domain_transfer` | Established method applied to a distinct domain with new physical/statistical constraints | Do not claim theoretical novelty for cross-domain transfer. |
| `conclusion_revision` | Refuting, refining, or bounding a prior empirical/theoretical conclusion | Cite the exact prior conclusion and differing conditions. |
| `evaluation` | New diagnostic metric, ablation protocol, or stress-test benchmark | Explain why existing metrics miss the target failure mode. |
| `incremental_engineering` | Speed, memory, reproducibility, or deployment improvement | Label honestly as engineering rather than conceptual breakthrough. |

---

## 4. Anti-Overclaim Wording Guide (EN / ZH)

| Prohibited Phrasing | Acceptable Corpus-Bounded Phrasing |
|---|---|
| `"This is the first ever / first in the world study to..."` | `"Within the provided corpus (N=6), no included study evaluates..."` |
| `"No prior work exists on..."` | `"Among the screened records in this corpus, P01 and P03 address X but do not test Y."` |
| `"全球首次提出 / 填补领域空白 / 尚无人研究"` | `"在给定文献范围内（N=6），现有工作（P01、P03）尚未覆盖该条件下的对照验证。"` |
| `"Technical route is feasible."` | `"Feasible conditional on dataset D (explicit_assumption) and MCU budget (source_backed: SYN-05); primary risk is R1."` |

---

## 5. Automated Audit Gate (`scripts/novelty_audit.py`)

Before final delivery, all three subcommands must exit `0` (`ok: true`, `error_count: 0`):
1. `inventory-prior-art --corpus <path>`
2. `verify-novelty --assessment <path> --corpus <path>`
3. `verify-result --result <path> --expected-case-id <case_id> --base-dir <root>`
