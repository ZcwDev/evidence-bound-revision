---
name: reading-annotations-knowledge-synthesis
description: >
  Extract, structure, link, and audit reading annotations (PDF highlights, underlines,
  margin notes, handwritten marks, web clippings, and markdown/text notes) into
  provenance-verified knowledge structures with SHA-256 hashes, exact source locators,
  strict separation of author verbatim quotes vs. reader annotations vs. inferred
  synthesis, explicit cross-version conflict surfacing, and honest partial reporting.
---

# Reading Annotations & Knowledge Synthesis Skill

Use this Skill whenever a task involves organizing reading notes/annotations, extracting highlights or margin notes from source materials, structuring notes into retrievable knowledge items, resolving multi-version or duplicate documents, and producing auditable research deliverables.

## Core Principles (Non-Negotiable)

1. **Inspect Real Files Directly**: Always read actual input files (`/input/case.json`, `task.md`, PDFs, scans, Word docs, clippings, notes). Never infer source content from filenames, folder labels, or stale summaries. For PDFs/Office/scans, extract actual text/annotations/coordinates first; if no text layer exists or OCR confidence is low, record it explicitly.
2. **Strict Three-Way Epistemic Separation**:
   - `source_quote`: Verbatim author text from a primary source document, anchored to an exact locator (`source_path`, `source_sha256`, `page`/`line_start`/`line_end`/`heading`/`bbox`).
   - `reader_annotation`: Reader-authored commentary, margin notes, handwritten marks, or color/label interpretations (`annotation_type`: `highlight` | `underline` | `margin_note` | `handwritten` | `clipping` | `comment` | `bookmark`). **Never pass off a `reader_annotation` as a `source_quote` or author fact.**
   - `inferred_synthesis`: Cross-note synthesis, structured takeaway, or open question. Every synthesis claim MUST cite verified `supporting_note_ids` (or a verified `source_quote`), or else be marked `status: "insufficient_evidence"`.
3. **Preserve Provenance, Duplicates & Version Lineage**: Compute SHA-256 for every file. Group exact byte-identical duplicates by hash and group multi-version files (e.g., `v1` vs `v2`, `draft` vs `final`, re-downloaded copies) into version families without silently merging their annotations.
4. **Surface Contradictions & Superseded Notes**: When two notes or document versions disagree on a claim, value, or stance, preserve both with their exact locators and record the relationship explicitly in `conflicts` and/or `superseded_by`. Never silently overwrite an older or conflicting note.
5. **Honest Status & Recovery**: If any required source is missing, unreadable, permission-denied, encrypted, corrupted, or low-confidence OCR, log it in `missing_or_unreadable` / `skipped_or_failed` and `uncertainties`, and set top-level `status` to `"partial"` or `"insufficient_evidence"` (NEVER `"completed"`).

## Standard Execution Workflow (Harbor Contract)

Runtime paths: inputs in `/input/case.json` and `task.md`; scratch/intermediate work in `/app/work`; final deliverables in `/app/output/` including `/app/output/result.json` with all `output_contract` fields and `case_id`. Budget: 64 requests, 900s, 16384 tokens/response — save an honest partial deliverable early, then refine and audit.

### Step 1 — Inventory & Hash All Materials
Run the bundled stdlib audit tool on the material directory to record SHA-256 provenance, UTF-8/Chinese readability, duplicate groups, version families, and unreadable/binary files:
```bash
python3 scripts/annotation_audit.py inventory \
  --root <materials_dir> \
  --out /app/work/inventory.json
```
- Inspect `missing_or_unreadable`, `duplicate_groups`, `version_families`, and `binary_files`.
- For `binary_unextracted` files (PDF, DOCX, scanned images), run actual local extraction tools (e.g., `pypdf`/`pdfplumber`/`fitz`/`pdftotext` or OCR if installed) into `/app/work/extracted/` with page-level locators, preserving original file SHA-256. If extraction fails or confidence is low, log it honestly.

### Step 2 — Extract & Structure Annotations into `notes.json`
Produce `/app/work/notes.json` (and copy/integrate into `/app/output/`) with top-level keys `notes` and `conflicts`. Each entry in `notes` must include:
- `note_id`: Unique stable ID (e.g., `N-001`).
- `entry_type`: `"source_quote"` | `"reader_annotation"` | `"inferred_synthesis"`.
- `source_path`: Relative path under `<materials_dir>` (no absolute paths or `..`).
- `source_sha256`: 64-hex SHA-256 of `source_path`.
- `locator`: Object with at least one concrete anchor (`line_start`/`line_end`, `line`, `page`, `heading`, `section`, or `bbox`).
- `annotation_type` (when applicable): `highlight` | `underline` | `margin_note` | `handwritten` | `clipping` | `comment` | `bookmark` | `other`, plus `color` / `tags` if present in source.
- `source_quote` (exact verbatim substring from `source_path`, for quotes), `reader_annotation` (reader text), `inferred_synthesis` (synthesis text + `supporting_note_ids`).
- `claim_key` / `topic`, `stance` (`supports` | `contradicts` | `neutral` | `uncertain`), `asserted_value`, `version`, and `superseded_by` (when a newer version supersedes an older note).

### Step 3 — Verify Verbatim Quotes, Role Separation & Conflicts
Run `verify-notes` to mechanically verify every verbatim quote, locator, SHA-256, role separation, and conflict surfacing:
```bash
python3 scripts/annotation_audit.py verify-notes \
  --notes /app/work/notes.json \
  --root <materials_dir> \
  --out /app/work/notes_audit.json
```
Fix any reported `quote_not_found_in_source`, `quote_not_in_cited_line_range`, `annotation_passed_as_source_fact`, `ungrounded_inferred_synthesis`, or `unsurfaced_conflicts` before proceeding.

### Step 4 — Build Retrievable Knowledge Output & `result.json`
Assemble `/app/output/result.json` (plus any case-required index/table/markdown deliverables under `/app/output/`):
- Include all original `output_contract` fields and `case_id`.
- Populate `status` (`"completed"` | `"partial"` | `"insufficient_evidence"` | `"failed"`), `sources` (with `path`, `sha256`, `status`), `uncertainties`, `skipped_or_failed`, `conflicts`, `knowledge_items` / `notes`, and `change_log`.
- Provide retrieval facets (by `topic`/`claim_key`, `tags`, `source_path`, `version`, `annotation_type`, `entry_type`) and document recall/precision limitations.

### Step 5 — Final Contract & Honesty Gate
Validate `/app/output/result.json` before finishing:
```bash
python3 scripts/annotation_audit.py verify-result \
  --result /app/output/result.json \
  --out /app/work/result_audit.json
```
If exit code is non-zero, resolve every error (especially `dishonest_completed_status` or missing SHA-256/uncertainties) and re-verify.

## Failure & Edge-Case Handling
- **Encrypted / Corrupted / Permission-Denied / Missing Files**: Record in `skipped_or_failed` and `uncertainties` with exact path and error; set `status: "partial"`; document recovery steps.
- **No-Text-Layer Scans / Low-Confidence OCR**: Flag `status: "ocr_low_confidence"` on the source; do not present uncertain OCR text as verified verbatim quotes.
- **Duplicate Downloads & Version Drift**: Keep canonical SHA-256 mapping, link duplicates to one canonical entry, and record version-specific locators separately with `superseded_by` or `conflicts`.
- **Unanswerable / Unsupported Queries**: Return `status: "insufficient_evidence"` for affected items rather than fabricating quotes or extrapolating beyond evidence.

## References
- CLI & schema reference: [README.md](README.md)
- Rubric alignment & audit checklist: [references/scorecard.md](references/scorecard.md)
- Synthetic walkthrough & sample JSONs: [example/README.md](example/README.md)
