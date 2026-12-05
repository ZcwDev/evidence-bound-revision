# Reading Annotations & Knowledge Synthesis Skill (`challenge-c050aaed`)

A competition-grade Agent Skill and deterministic Python 3 standard-library audit CLI for **阅读批注与知识沉淀** (Reading Annotations & Knowledge Synthesis).

## Purpose & Scope

This Skill guides an Agent through an auditable, reproducible pipeline:
1. **Inventory & Provenance**: Hash every source and annotation file (SHA-256, UTF-8/Chinese safe), detect exact duplicates and multi-version families, and log missing/unreadable/binary files honestly.
2. **Verbatim Extraction & Role Separation**: Strictly separate **author verbatim quotes** (`source_quote`), **reader annotations** (`reader_annotation` — highlights, underlines, margin notes, handwritten marks, clippings), and **inferred synthesis** (`inferred_synthesis`).
3. **Locator & Conflict Auditing**: Mechanically verify every quote against its cited file and line/heading locator, block path traversal, forbid passing off reader commentary as source fact, and require explicit surfacing of cross-note/cross-version contradictions.
4. **Honest Delivery**: Enforce Harbor `result.json` contract compliance (`case_id`, `status`, `sources`, `uncertainties`) and reject dishonest `"completed"` status whenever files are missing, unreadable, skipped, or unsupported.

## Dependencies

- **Python 3.9+** (standard library only — zero third-party packages required for `scripts/annotation_audit.py`).
- When runtime cases include binary PDFs, Office files, or scans, the Agent uses environment-installed extraction tools to materialize text/locators under `/app/work/` while retaining original binary SHA-256 provenance.

## Directory Layout

- `SKILL.md` — Agent Skill entrypoint with YAML frontmatter and Harbor execution workflow.
- `scripts/annotation_audit.py` — Pure stdlib CLI (`inventory`, `verify-notes`, `verify-result`).
- `references/scorecard.md` — Mapping from `task.md` rubric dimensions to verifiable audit checks.
- `example/` — Clearly marked synthetic corpus, sample `notes.json`, and sample `result.json`.

## CLI Usage

### 1. Inventory source & annotation files
```bash
python3 scripts/annotation_audit.py inventory --root ./example/corpus --out /tmp/inventory.json
```
Outputs file hashes (`sha256`), roles (`source_text`, `source_binary`, `annotation`, `other`), readability status, `missing_or_unreadable`, `duplicate_groups`, `version_families`, and `recommended_status`.

### 2. Verify notes, quotes, locators & conflicts
```bash
python3 scripts/annotation_audit.py verify-notes \
  --notes ./example/sample_notes.json \
  --root ./example/corpus \
  --out /tmp/notes_audit.json
```
Checks:
- Every `source_quote` exists verbatim in `source_path` and within its cited `locator` (`line_start`/`line_end`, `line`, `heading`, `page`).
- `source_sha256` (when provided) matches the file on disk.
- No path traversal (`..`) or absolute paths outside `--root`.
- No `reader_annotation` is passed off as a `source_quote` or author fact (`is_source_fact: true` on `reader_annotation`, `attributed_to: "author"` on `reader_annotation`, or quoting from an annotation file as primary author text).
- Every `inferred_synthesis` (unless `status: "insufficient_evidence"`) cites verified `supporting_note_ids` or a verified `source_quote`.
- Cross-note contradictions (differing `stance`, `asserted_value`, or `version` on the same `claim_key`/`topic`) are explicitly declared in `conflicts` or linked via `superseded_by`.

### 3. Validate final Harbor `result.json`
```bash
python3 scripts/annotation_audit.py verify-result \
  --result ./example/sample_result.json \
  --out /tmp/result_audit.json
```
Checks:
- Required fields: `case_id`, `status`, `sources`, `uncertainties`.
- Every readable source has a valid 64-hex `sha256`.
- Enforces honest `partial` / `insufficient_evidence` status when any source is missing/unreadable/encrypted/low-confidence OCR, or when `missing_files`, `skipped_or_failed`, or `insufficient_evidence` items exist.

## Quick Self-Check on Synthetic Example

```bash
python3 scripts/annotation_audit.py inventory --root example/corpus
python3 scripts/annotation_audit.py verify-notes --notes example/sample_notes.json --root example/corpus
python3 scripts/annotation_audit.py verify-result --result example/sample_result.json
```
All three commands exit with code `0` on the bundled synthetic example.

## Limitations & Failure Handling

- `annotation_audit.py` verifies UTF-8 text sources directly; binary PDFs/images are flagged `binary_unextracted` in `inventory` so the Agent never fabricates quotes from unread binaries.
- When OCR confidence is low or files are encrypted/permission-denied, mark the source status accordingly and downgrade `result.json` to `status: "partial"` with actionable recovery steps in `uncertainties`.
