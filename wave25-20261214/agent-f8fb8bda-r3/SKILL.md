---
name: deep-research-evidence-synthesis
description: Structured deep-research workflow for multi-source literature synthesis, prospective screening, study-level deduplication, conflict resolution, and audit-verified evidence back-linking with explicit uncertainty boundaries.
---

# Deep Research Evidence Synthesis Skill

Execute multi-source scientific research tasks (literature synthesis, systematic screening, trend analysis, or topic/proposal evaluation) with reproducible decomposition, verifiable claim-to-source back-linking, explicit conflict handling, and honest uncertainty boundaries.

## Scope & Boundaries

- **In scope**: Research question decomposition, search & prospective screening protocols, multi-step tool/read ledgers, comparable evidence extraction, study-level deduplication, conflict matrices, bounded synthesis, and evidence-grounded research gaps.
- **Out of scope**: Single-paper line-by-line reading, methodological peer review, full-text translation, or prose polishing.
- **Factuality invariant**: Actual input files and primary papers are the sole factual ground truth. Never fabricate data from domain labels, never claim global completeness/novelty or completed experiments, and never extrapolate past the provided evidence.

## Harbor Runtime Contract & Budget Discipline

- **Inputs**: Read `/input/case.json`, `task.md`, and all actual material files (including raw PDFs without pre-extracted answer layers). Inspect actual file contents instead of assuming content from filenames or domain tags.
- **Workspace & Outputs**: Place intermediate artifacts in `/app/work/`; write final deliverables to `/app/output/`, including `/app/output/result.json` preserving all original `output_contract` fields plus `case_id`, `status`, `sources`, `uncertainties`, and `change_records`.
- **Budget (64 requests / 900s / 16384 tokens per response)**: Save an honest partial `/app/output/result.json` early after Phase 3, then refine incrementally so a valid, audited deliverable always exists.
- **Audit CLI path**: Prefer `/skills/weekly-skill/scripts/deep_research_audit.py` (fallback: `scripts/deep_research_audit.py`).

## 5-Phase Reproducible Workflow

### Phase 1: Deterministic Source Intake
1. Run the intake audit on the case materials directory:
   ```bash
   python3 /skills/weekly-skill/scripts/deep_research_audit.py intake \
     --sources-dir <sources_dir> \
     --output /app/work/source_manifest.json
   ```
2. Record every source's `source_id`, `rel_path`, `sha256`, `status` (`readable`, `empty`, `unreadable`, `corrupted`, `missing`), and `dedup_key`.
3. For PDFs, extract text to `/app/work/<source_id>.txt` (or sidecar `<file>.txt`) using available PDF tools before synthesis; if extraction fails, mark the source `parse_failed` / `unavailable` and log the error.

### Phase 2: Structured Research Decomposition & Screening Protocol
1. Parse the research objective into atomic, independently verifiable sub-questions (`SQ-1`, `SQ-2`, ...) specifying:
   - Research objects, mechanisms, methods, comparators, time range, and required evidence type.
   - Dependency graph (`depends_on`: prerequisite vs parallelizable sub-questions).
2. Define a **prospective screening & search protocol** before extracting conclusions:
   - Explicit inclusion/exclusion criteria and stop conditions.
   - Maintain a **search/read/tool ledger** in `/app/work/ledger.json` logging each step's tool/action, parameters, source IDs read, outcome, and any retries/failures.

### Phase 3: Comparable Evidence Extraction & Study-Level Deduplication
1. Screen every record in the manifest (`included`, `excluded`, or `unavailable`) with explicit rationale.
2. Assign a canonical `study_id` to every included record. When multiple records/reports describe the same underlying study (e.g., primary paper + follow-up/reprint/secondary summary across N sources / M records), link them to the **same `study_id`** so multi-report double counting is prevented.
3. Extract comparable evidence fields into `/app/work/synthesis.json`:
   - Every factual or quantitative claim must carry `citations: [{source_id, locator, verbatim_snippet}]`.
   - `locator` must pinpoint section/page/table/line; `verbatim_snippet` must be copied verbatim from the actual source text.
   - Never cite `excluded`, `unavailable`, `missing`, or `unreadable` sources to support a positive claim.
   - **Provenance & triangulation**: Label every citation `primary` (original study/report/dataset) or `secondary` (review/reprint/summary), and require ≥2 independent primary sources with matching locators/snippets for any claim promoted to `observed_fact`; otherwise downgrade to `bounded_inference` or `insufficient_evidence`.
   - **Quantitative normalization & strict abstention**: Record for every numeric value its `unit`, `denominator basis` (e.g., active-material vs cell-level vs pack-level; per-mass vs per-area vs per-cell) and normalization basis; compare only same-basis values, and if the basis is unstated in the source, abstain — mark `insufficient_evidence` instead of converting, rescaling, or assuming a basis.

### Phase 4: Evidence-Bound Synthesis, Conflict Matrix & Bounded Proposals
1. For each sub-question, classify every statement as:
   - `observed_fact`: directly supported by verified verbatim citations.
   - `bounded_inference`: explicitly qualified synthesis within the observed evidence scope.
   - `insufficient_evidence`: explicitly marked when evidence is absent, unverified, or outside scope.
2. **Conflict Matrix**: Whenever sources disagree, do not pick one side or dismiss as "controversial". Populate `conflicts` with `supporting_sources`, `contradicting_sources`, and the concrete methodological, population, or condition drivers of divergence.
   - **Contradiction reconciliation**: Reconcile each conflict by triangulating concordant/discordant primary evidence and naming concrete moderators (population, method, time, dose, outcome definition); record whether it is resolved, narrowed to a boundary condition, or unresolved, with source locators.
   - **Basis-mismatch handling**: Divergent values traceable to differing unit/denominator bases are logged as basis artifacts, not substantive disagreements; never average, rank, or rescale across bases lacking source-stated conversion factors.
3. **Research Gaps & Bounded Proposals**: Ground every research gap in an observed search/evidence gap from the ledger. For constraint/proposal scenarios, state explicit assumptions, boundaries, and what remains unverified.

### Phase 5: Automated Audit & Final Output Assembly
1. Audit `/app/work/synthesis.json` against the actual source directory:
   ```bash
   python3 /skills/weekly-skill/scripts/deep_research_audit.py verify-synthesis \
     --synthesis /app/work/synthesis.json \
     --sources-dir <sources_dir> \
     --output /app/work/synthesis_audit.json
   ```
   Resolve every error (fabricated citations, snippet mismatches, blocked sources, `study_id` double-counting, unanswered sub-questions marked `answered`) until exit code `0`.
2. Assemble `/app/output/result.json` preserving all required `output_contract` fields from `/input/case.json`, plus `case_id`, `status`, `sources`, `sub_questions`, `evidence_matrix`, `conflicts`, `uncertainties`, and `change_records`.
3. Audit `/app/output/result.json`:
   ```bash
   python3 /skills/weekly-skill/scripts/deep_research_audit.py verify-result \
     --result /app/output/result.json \
     --synthesis /app/work/synthesis.json \
     --output /app/work/result_audit.json
   ```
   Confirm exit code `0` before finishing.

## Missing-Data & Exception Handling

| Condition | Required Action | `result.json` Status |
|---|---|---|
| Source missing, empty, unreadable, or PDF parse failed | Mark source `unavailable` / `parse_failed`; block from positive claims; document in `uncertainties` | `partial` or `insufficient_evidence` |
| Sub-question has no supporting evidence after protocol stop | Mark sub-question `insufficient_evidence`; cite ledger search gap; never extrapolate | `partial` or `insufficient_evidence` |
| Contradicting studies on same question | Preserve both sides in `conflicts` with methodological/scope drivers | `completed` (if all SQs & sources valid) or `partial` |
| Domain label conflicts with actual file content | Follow actual file content; log label discrepancy in `uncertainties` | Depends on coverage |
| Multiple records of the same study | Assign shared `study_id`; report unique study count and `deduplicated_study_ids` | Depends on coverage |
| Budget / timeout approaching | Write valid partial `/app/output/result.json` and run `verify-result` immediately | `partial` |

## Additional References

- Detailed rubric alignment and pre-submission red-flag checklist: [references/scorecard.md](references/scorecard.md)
- Minimal synthetic interface example (not formal test answers): [example/README.md](example/README.md)
