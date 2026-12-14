# Deep Research Self-Audit Scorecard

Use this checklist before finalizing `/app/output/result.json` to ensure full alignment with the 6 core evaluation dimensions and Harbor runtime requirements.

## 1. Six Required Coverage Dimensions

| Dimension | Verification Question | Evidence Artifact |
|---|---|---|
| **1. 问题拆解 (Question Decomposition)** | Is the main research question split into atomic sub-questions (`SQ-1`, `SQ-2`, ...) with explicit objects, methods, time range, comparators, evidence criteria, and `depends_on` graph? | `sub_questions` in `synthesis.json` & `result.json` |
| **2. 检索覆盖 (Search & Screening Coverage)** | Are inclusion/exclusion rules, source scope, stop conditions, and tool/read steps logged with parameters and outcomes? | `/app/work/source_manifest.json` & `/app/work/ledger.json` |
| **3. 证据回链 (Evidence Back-Linking)** | Does every factual/quantitative claim cite verified `source_id` + exact `locator` + `verbatim_snippet` passing `verify-synthesis`? | `claims` & `evidence_matrix` |
| **4. 冲突证据 (Conflict Matrix)** | Are contradicting findings explicitly paired (`supporting_sources` vs `contradicting_sources`) with methodological/population/condition drivers instead of picking one side or writing "尚存争议"? | `conflicts` |
| **5. 综合结论 (Bounded Synthesis)** | Are multi-report records of the same study deduplicated by `study_id`? Are facts separated from bounded inferences? Are constraints/assumptions explicit? | `summary.unique_study_count`, `claim_type`, `deduplicated_study_ids` |
| **6. 研究空白 (Evidence-Grounded Gaps)** | Is every gap tied to an observed search/evidence gap in the ledger rather than generic boilerplate? | `uncertainties` & `insufficient_evidence` sub-questions |

## 2. Automated Audit Gate Checklist

1. `deep_research_audit.py intake` executed on actual input directory; SHA-256 and `unavailable` / duplicate files recorded.
2. `deep_research_audit.py verify-synthesis` exits `0` with `errors: []`.
3. `deep_research_audit.py verify-result` exits `0` with `errors: []`.
4. All original `output_contract` fields and `case_id` from `/input/case.json` are preserved in `/app/output/result.json`.

## 3. Disqualifying Red Flags (Must Never Occur)

- **Fabricated or unverified citations**: Citing a `source_id` not present on disk or a `verbatim_snippet` not found in the actual file.
- **Label-driven fabrication**: Inventing domain facts from folder/file labels when the actual file says something else or is unreadable.
- **Blocked source leakage**: Using an `excluded`, `unavailable`, `missing`, or `parse_failed` source to support a positive claim.
- **Study double-counting**: Counting two reports/records of the same underlying study (`study_id`) as 2 independent studies.
- **Premature `completed` status**: Returning `status: "completed"` when any source is unavailable or any sub-question lacks evidence (`insufficient_evidence` / `partial`).
- **Overclaiming**: Claiming global literature completeness, global novelty, or completed experiments not present in the provided materials.
