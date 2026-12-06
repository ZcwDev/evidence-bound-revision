---
name: reading-annotations-knowledge-synthesis
description: >
  Extract, structure, link, and audit reading annotations (PDF highlights, underlines,
  margin notes, handwritten marks, web clippings, and text notes) with SHA-256 provenance,
  three-way epistemic separation, explicit reader_opinion_only status, and honest partial reporting.
---

# Reading Annotations & Knowledge Synthesis Skill

Organize reading notes/annotations into provenance-verified, conflict-aware knowledge items under the Harbor contract (`/input/case.json`, `task.md` -> `/app/work` -> `/app/output/result.json` with `case_id` and all `output_contract` fields). Save an honest partial deliverable early, then refine and audit.

## Core Epistemic & Provenance Rules

1. **Inspect Real Files Only**: Read actual source files and annotations directly. Never infer content from filenames or stale summaries. For PDFs/Office/scans, extract text/locators locally while retaining original SHA-256; flag low-confidence OCR or missing text layers honestly.
2. **Three-Way Separation & Explicit Card Status**:
   - `source_quote` (`is_source_fact: true`, `status: "verified"`): Verbatim author text anchored to portable relative `source_path`, 64-hex `source_sha256`, and concrete `locator` (`line_start`/`line_end`, `page`, `heading`, `bbox`).
   - `reader_annotation` (`is_source_fact: false`, **`status: "reader_opinion_only"`**): Reader commentary, margin notes, highlights, or hypotheses. **NEVER set `status: "verified"` on reader-opinion-only cards** (so downstream consumers never mistake a verified quote of a reader opinion for a verified scientific fact). Link to underlying source notes via **`related_note_ids`** (NEVER `supporting_note_ids`).
   - `inferred_synthesis` (`is_source_fact: false`): Cross-note synthesis; MUST cite verified `supporting_note_ids` or a verified `source_quote`, else set `status: "insufficient_evidence"`.
3. **Duplicates, Versions & Conflicts**: Group byte-identical duplicates by SHA-256 and version families without silent merging. Preserve conflicting claims/versions with exact locators and declare them in `conflicts` or `superseded_by`.
4. **Honest Partial Delivery**: Any missing, unreadable, encrypted, permission-denied, corrupted, or low-confidence OCR source forces top-level `status: "partial"` or `"insufficient_evidence"` (NEVER `"completed"`), structured typed `uncertainties`, and self-contained `recovery_steps`.

## Execution Workflow

### Step 1 — Inventory & Hash Materials
```bash
python3 scripts/annotation_audit.py inventory --root <materials_dir> --out /app/work/inventory.json
```
Review `missing_or_unreadable`, `duplicate_groups`, `version_families`, and `binary_files`. Extract readable text/page locators for binary files into `/app/work/extracted/` or log extraction gaps honestly.

### Step 2 — Structure `notes.json` & Verify
Write `/app/work/notes.json` (`notes`, `conflicts`) with `note_id`, `entry_type`, `status`, `is_source_fact`, portable relative `source_path`, 64-hex `source_sha256`, `locator`, `annotation_type`, `claim_key`, `stance`, `asserted_value`, `version`, `superseded_by`, `related_note_ids` (for `reader_annotation`), and `supporting_note_ids` (for `inferred_synthesis`). Audit with:
```bash
python3 scripts/annotation_audit.py verify-notes --notes /app/work/notes.json --root <materials_dir> --out /app/work/notes_audit.json
```
Fix all quote, locator, epistemic status (`reader_opinion_marked_verified`), `related_note_ids`, grounding, and conflict errors before proceeding.

### Step 3 — Assemble & Audit `result.json`
Write `/app/output/result.json` containing:
- `case_id`, `status` (`completed` | `partial` | `insufficient_evidence` | `failed`), `knowledge_items`/`notes`, `conflicts`, `skipped_or_failed`, `change_log`.
- `sources`: portable relative `path` (no `/abs` or `..`), `role`, `status`, and 64-hex `sha256` for every readable file.
- `uncertainties`: list of structured objects `{id, category, severity, affected_ids, description}` (NEVER plain strings).
- `recovery_steps`: self-contained actionable steps referencing ONLY standard actions or bundled `scripts/annotation_audit.py` (NEVER unbundled script paths or host-specific paths).

Validate before finishing:
```bash
python3 scripts/annotation_audit.py verify-result --result /app/output/result.json --out /app/work/result_audit.json
```
Resolve every non-zero exit error before delivery.

## References
- CLI & schema guide: [README.md](README.md)
- Rubric & audit gates: [references/scorecard.md](references/scorecard.md)
- Synthetic walkthrough: [example/README.md](example/README.md)
