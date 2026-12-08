# Evaluation Scorecard & Audit Checklist (`challenge-c050aaed`, r2)

Maps the 5 rubric dimensions in `task.md` (100 points total) and the Harbor runtime contract to concrete, verifiable gates.

| Dimension | Points | Key Criteria (`task.md`) | Enforced By This Skill |
|---|---:|---|---|
| 实际效果 (Effectiveness) | 40 | Completion (15), Correctness (15), Completeness (5), Verifiability (5) | Full `inventory -> extract/structure -> verify-notes -> verify-result` loop; verbatim substring + locator verification; portable relative SHA-256 provenance; coverage of annotation types, colors, duplicates, versions, permissions. |
| 使用增益 (Usage Gain) | 25 | Quality gain (15), Efficiency gain (5), Verifiable gain (5) | Eliminates anchor drift, reader-opinion-as-verified-fact confusion (`status: "reader_opinion_only"`), `supporting_note_ids` misuse (`related_note_ids`), and silent version overwrites via deterministic CLI checks. |
| 创新增益 (Innovation Gain) | 15 | New capability (5), Method improvement (5), Innovation evidence (5) | Three-way epistemic schema with explicit card-level epistemic status + structured typed `uncertainties` + automated detection of unbundled script paths in `recovery_steps`. |
| 可靠体验 (Reliability) | 10 | Usability (3), Stability (4), Exception handling (3) | Zero-dependency Python 3 stdlib CLI; UTF-8/Chinese path & text safety; explicit handling of missing, permission-denied, binary, corrupted, empty, and low-confidence OCR files; self-contained `recovery_steps`. |
| 生态贡献 (Ecosystem) | 10 | Documentation (3), Reusability (4), Shareability (3) | Crisp `SKILL.md` (50–58 lines), `README.md`, reusable `annotation_audit.py`, this scorecard, and a self-contained synthetic `example/` walkthrough. |

## Pre-Delivery Audit Gates

1. **Inventory Gate (`inventory`)**:
   - Every file under the material root has a recorded 64-hex `sha256` (or explicit error status) and portable relative path.
   - Exact duplicates (`duplicate_groups`) and multi-version files (`version_families`) are identified without silently discarding any copy.
2. **Epistemic & Locator Gate (`verify-notes`)**:
   - `failed_quotes == 0`: every `source_quote` matches verbatim in portable relative `source_path` at the cited locator.
   - `role_separation_violations == 0` and `epistemic_status_violations == 0`: opinion-only `reader_annotation` cards (`is_source_fact: false`) MUST use `status: "reader_opinion_only"` (never `"verified"`).
   - `invalid_link_field_violations == 0`: `reader_annotation` cards link to source notes via `related_note_ids` (never `supporting_note_ids`).
   - `ungrounded_syntheses == 0` and `unsurfaced_conflicts == 0`.
3. **Harbor Result & Honesty Gate (`verify-result`)**:
   - `sources` use portable relative paths and 64-hex `sha256` digests.
   - `uncertainties` entries are structured typed objects `{id, category, severity, affected_ids, description}`.
   - `recovery_steps` are self-contained and reference no unbundled script paths or host-specific absolute paths.
   - `dishonest_completed_status` never occurs.
4. **Package Hygiene**:
   - Only allowed UTF-8 text extensions (`.md`, `.py`, `.json`, `.txt`, `.csv`).
   - Strictly <= 50 files, < 500 KB per file, < 2 MB total, no symlinks, no `GITHUB_URL.txt`.
