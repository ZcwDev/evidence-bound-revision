# Reading Annotations & Knowledge Synthesis Skill (`challenge-c050aaed`, r2)

A competition-grade Agent Skill and deterministic Python 3 standard-library audit CLI for **阅读批注与知识沉淀** (Reading Annotations & Knowledge Synthesis).

## Purpose & Scope

This Skill guides an Agent through an auditable, reproducible pipeline:
1. **Inventory & Provenance**: Hash every source and annotation file (64-hex SHA-256, UTF-8/Chinese safe), detect exact duplicates and multi-version families, and log missing/unreadable/binary files honestly.
2. **Three-Way Epistemic Separation & Explicit Card Status**:
   - `source_quote` (`is_source_fact: true`, `status: "verified"`): Verbatim author text with portable relative `source_path` and exact locator.
   - `reader_annotation` (`is_source_fact: false`, `status: "reader_opinion_only"`): Reader commentary, margin notes, handwritten marks, or hypotheses. Rejects `status: "verified"` on reader-opinion-only cards and requires `related_note_ids` (never `supporting_note_ids`) when linking to underlying source notes.
   - `inferred_synthesis` (`is_source_fact: false`): Cross-note synthesis grounded by `supporting_note_ids` or a verified `source_quote` (or marked `status: "insufficient_evidence"`).
3. **Locator & Conflict Auditing**: Mechanically verify every quote against its cited file and line/heading locator, block path traversal, and require explicit surfacing of cross-note/cross-version contradictions.
4. **Honest Delivery**: Enforce Harbor `result.json` contract compliance (`case_id`, `status`, portable relative `sources` with 64-hex SHA-256, structured typed `uncertainties` `{id, category, severity, affected_ids, description}`, and self-contained `recovery_steps` with no unbundled script paths).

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

### 2. Verify notes, epistemic status, locators & conflicts
```bash
python3 scripts/annotation_audit.py verify-notes \
  --notes ./example/sample_notes.json \
  --root ./example/corpus \
  --out /tmp/notes_audit.json
```
Checks:
- Every `source_quote` exists verbatim in portable relative `source_path` and within its cited `locator` (`line_start`/`line_end`, `line`, `heading`, `page`).
- `source_sha256` (when provided) is valid 64-hex and matches the file on disk.
- Opinion-only `reader_annotation` cards (`is_source_fact: false`) MUST set `status: "reader_opinion_only"` (rejecting `status: "verified"`) and use `related_note_ids` (rejecting `supporting_note_ids`).
- Every `inferred_synthesis` (unless `status: "insufficient_evidence"`) cites verified `supporting_note_ids` or a verified `source_quote`.
- Cross-note contradictions are explicitly declared in `conflicts` or linked via `superseded_by`.

### 3. Validate final Harbor `result.json`
```bash
python3 scripts/annotation_audit.py verify-result \
  --result ./example/sample_result.json \
  --out /tmp/result_audit.json
```
Checks:
- Required fields: `case_id`, `status`, portable relative `sources` (with 64-hex `sha256`), structured typed `uncertainties` (`{id, category, severity, affected_ids, description}`), and self-contained `recovery_steps` (no unbundled script paths).
- Card-level epistemic status (`status: "reader_opinion_only"` on `reader_annotation` cards) and `related_note_ids` linkage.
- Honest `partial` / `insufficient_evidence` enforcement whenever gaps exist.

## Quick Self-Check on Synthetic Example

```bash
python3 scripts/annotation_audit.py inventory --root example/corpus
python3 scripts/annotation_audit.py verify-notes --notes example/sample_notes.json --root example/corpus
python3 scripts/annotation_audit.py verify-result --result example/sample_result.json
```
All three commands exit with code `0` on the bundled synthetic example.
