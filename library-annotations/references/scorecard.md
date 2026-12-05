# Evaluation Scorecard & Audit Checklist (`challenge-c050aaed`)

Maps the 5 rubric dimensions in `task.md` (100 points total) and the Harbor runtime contract to concrete, verifiable gates.

| Dimension | Points | Key Criteria (`task.md`) | Enforced By This Skill |
|---|---:|---|---|
| 实际效果 (Effectiveness) | 40 | Completion (15), Correctness (15), Completeness (5), Verifiability (5) | Full `inventory -> extract/structure -> verify-notes -> verify-result` loop; verbatim substring + locator verification; SHA-256 provenance; coverage of annotation types, colors, duplicates, versions, permissions. |
| 使用增益 (Usage Gain) | 25 | Quality gain (15), Efficiency gain (5), Verifiable gain (5) | Eliminates anchor drift, mixed quote/annotation roles, and silent version overwrites via deterministic CLI checks before final output. |
| 创新增益 (Innovation Gain) | 15 | New capability (5), Method improvement (5), Innovation evidence (5) | Three-way epistemic schema (`source_quote` / `reader_annotation` / `inferred_synthesis`) + automated detection of annotation-as-source-fact and unsurfaced cross-version conflicts. |
| 可靠体验 (Reliability) | 10 | Usability (3), Stability (4), Exception handling (3) | Zero-dependency Python 3 stdlib CLI; UTF-8/Chinese path & text safety; explicit handling of missing, permission-denied, binary, corrupted, empty, and low-confidence OCR files; honest `partial` enforcement. |
| 生态贡献 (Ecosystem) | 10 | Documentation (3), Reusability (4), Shareability (3) | Complete `SKILL.md`, `README.md`, reusable `annotation_audit.py`, this scorecard, and a self-contained synthetic `example/` walkthrough. |

## Pre-Delivery Audit Gates

1. **Inventory Gate (`inventory`)**:
   - Every file under the material root has a recorded `sha256` (or explicit error status).
   - Exact duplicates (`duplicate_groups`) and multi-version files (`version_families`) are identified without silently discarding any copy.
2. **Epistemic & Locator Gate (`verify-notes`)**:
   - `failed_quotes == 0`: every `source_quote` matches verbatim in `source_path` at the cited locator.
   - `role_separation_violations == 0`: no `reader_annotation` is misrepresented as a `source_quote` or author fact.
   - `ungrounded_syntheses == 0`: every `inferred_synthesis` cites verified supporting notes or is honestly marked `insufficient_evidence`.
   - `unsurfaced_conflicts == 0`: every cross-note or cross-version contradiction is explicitly declared in `conflicts` or `superseded_by`.
3. **Harbor Result & Honesty Gate (`verify-result`)**:
   - `case_id`, `status`, `sources`, and `uncertainties` are present and valid.
   - `dishonest_completed_status` never occurs: any missing/unreadable/skipped/low-confidence item forces `status: "partial"` or `"insufficient_evidence"` with non-empty `uncertainties`.
4. **Package Hygiene**:
   - Only allowed UTF-8 text extensions (`.md`, `.py`, `.json`, `.jsonl`, `.txt`, `.csv`).
   - Strictly <= 50 files, < 500 KB per file, < 2 MB total, no symlinks.
