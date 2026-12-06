---
name: research-topic-novelty-evaluation
description: >
  Evidence-grounded workflow for Research Topic Selection & Novelty Evaluation (科研选题与创新性评估):
  falsifiable problem statements, canonical overlap matrices, corpus-bounded novelty claims,
  conditional feasibility milestones, and deterministic Harbor result.json auditing.
---

# Research Topic Selection & Novelty Evaluation Skill

## Scope & Runtime Contract
- **Corpus-bounded only:** Novelty is judged strictly against the provided prior-art corpus; never claim global primacy, absolute first-ever novelty, or completed experimental validation.
- **Inputs & paths:** Read `/input/case.json`, `task.md`, and all raw source files directly. Never infer content from filenames or fabricate data/citations. Put intermediates in `/app/work/`; write final deliverables to `/app/output/result.json` preserving `case_id` and `output_contract`.
- **Budget & checkpointing:** Stay within 64 requests / 900s. Save an honest `partial` `/app/output/result.json` after Step 3, then refine incrementally through Steps 4–6 and log edits in `change_records[]`.

## Canonical Output Schema Rules (Hard Gate)
1. **Zero schema redundancy:** Emit ONE canonical structure—never duplicate `overlap_matrix` into `prior_art_matrix`/`evidence_matrix`, never duplicate `novelty_assessment.claims` into top-level `novelty_claims`, and never duplicate `feasibility.milestones` or `feasibility.risks` at top level.
2. **Uniform `sources[]`:** Every entry MUST be `{id, role, path, sha256, locator}` where `path` is a portable relative POSIX path (no leading `/`, `\`, `..`, drive letters, or URLs) and `sha256` is the verified 64-char lowercase hex digest of the referenced file.
3. **Structured `uncertainties[]`:** Every entry MUST be `{id, category, severity, affected_ids, description}` (no bare strings).
   - Allowed `category`: `corpus_boundary`, `missing_data`, `missing_slice`, `conflicting_evidence`, `non_comparability`, `methodological_assumption`, `feasibility_risk`, `external_validity`, `measurement_bias`, `tool_limitation`.
   - Allowed `severity`: `low`, `medium`, `high`, `critical`; `affected_ids` must be a non-empty list of IDs or scopes (e.g., `["CORPUS"]`, `["SYN-02", "SYN-04"]`).
4. **Anti-overclaim discipline (EN/ZH):** Reject global claims (`first in the world`, `全球首次`, `填补领域空白`) outright, and reject unhedged absolutes (`first ever`, `no prior work`, `zero prior work`, `尚无人研究`, `首次提出`, `空白`) unless explicitly bounded to the provided/observed corpus.

## Six-Step Execution Workflow
1. **Ingest & Inventory:** Normalize all prior-art records into `/app/work/corpus.jsonl` (`id`, `title`, `year`, `method`, `dataset`, `evaluation`, `conclusion`, `locator`, `inclusion_status`). Run:
   ```bash
   python3 /skills/weekly-skill/scripts/novelty_audit.py inventory-prior-art \
     --corpus /app/work/corpus.jsonl --output /app/work/inventory.json
   ```
   Carry all `coverage_flags` (`EMPTY_CORPUS`, `SMALL_N_COVERAGE`, `MISSING_FIELD_*`, `NARROW_YEAR_SPAN`) into typed `uncertainties[]`.
2. **Falsifiable Problem Definition (`problem_definition`):** Specify `research_object`, `independent_variables`, `dependent_variables`, `control_variables`, corpus-backed `baselines`, `expected_outcome`, and observable `falsification_criteria`.
3. **Overlap Matrix & Conflicts:** Build canonical `overlap_matrix` (`id`, `task`, `method`, `dataset`, `evaluation_metric`, `key_conclusion`, `non_comparability_reason`, `locator`) and `conflicting_evidence` (contradictory IDs, locators, trade-off resolution). Write an honest `partial` `/app/output/result.json` checkpoint.
4. **Bounded Novelty (`novelty_assessment`):** Populate `novelty_assessment.claims[]` with `claim_id`, `novelty_type` (`method`, `data`, `domain_transfer`, `conclusion_revision`, `evaluation`, `incremental_engineering`), corpus-scoped `claim`, explicit `prior_art_gap`, `compared_prior_art_ids`, and `coverage_judgment` (`covered_by_prior_art`, `partially_covered`, `unaddressed_in_observed_corpus`).
5. **Conditional Feasibility (`feasibility`):** Audit data, compute/tools, experimental setup, timeline, and expertise. Tag each premise `source_backed` (with `source_id` + `locator`) or `explicit_assumption`; output `verdict`, concrete `risks[]`, and falsifiable Go/No-Go `milestones[]`.
6. **Deterministic Verification & Delivery:** Assemble `/app/output/result.json` with canonical top-level keys (`case_id`, `status`, `research_product`, `problem_definition`, `overlap_matrix`, `conflicting_evidence`, `novelty_assessment`, `feasibility`, `sources`, `uncertainties`, `change_records`) and run both gates:
   ```bash
   python3 /skills/weekly-skill/scripts/novelty_audit.py verify-novelty \
     --assessment /app/work/assessment.json --corpus /app/work/corpus.jsonl --output /app/work/novelty_check.json
   python3 /skills/weekly-skill/scripts/novelty_audit.py verify-result \
     --result /app/output/result.json --expected-case-id "<case_id>" --base-dir / --output /app/work/result_check.json
   ```
   Fix all reported errors before finishing.

## Exception & Honest Status Matrix
| Condition | Required Action | `status` |
|---|---|---|
| Empty or unreadable corpus | Record exact I/O or parse error in `uncertainties[]`; never fabricate literature | `insufficient_evidence` or `failed` |
| Missing required prior-art/data slices or small-N (`< 5`) | Complete bounded analysis; list gaps in `missing_slices` and `uncertainties[]` | `partial` |
| Unresolved conflicting evidence | Report both sides with exact locators and conditional resolution | `completed` (if complete) or `partial` |
| External tool/API unavailable | Log error in `uncertainties[]` (`tool_limitation`); rely only on local inputs | `partial` or `failed` |

See `references/scorecard.md` for rubric templates and `example/` for a synthetic canonical walkthrough.
