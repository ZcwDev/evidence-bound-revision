# Scientific Knowledge Base QA Self-Audit Scorecard

Use this checklist before finalizing `/app/output/result.json` to ensure complete coverage of the 6 library dimensions, verbatim evidence backlinking, and honest uncertainty handling.

## 1. Six Library Management Dimensions

| Dimension | Verification Question | Required Artifact Evidence |
|---|---|---|
| 1. File types (`file_types`) | Are all extensions inventoried, including binary/unreadable files? | `kb_index.json -> dimensions.file_types` |
| 2. Metadata fields (`metadata_fields`) | Are frontmatter, JSON keys, CSV columns, XML tags, and administrative notes captured? | `kb_index.json -> dimensions.metadata_fields_seen` & per-file `index.metadata_fields` |
| 3. Directory hierarchy (`directory_hierarchy`) | Are nested directories and UTF-8/Chinese paths preserved verbatim? | `kb_index.json -> dimensions.directory_hierarchy` & relative POSIX paths |
| 4. Duplicate files (`duplicate_groups`) | Are exact byte-identical duplicates grouped by SHA-256 without silent deletion? | `kb_index.json -> dimensions.duplicate_groups` |
| 5. Version differences (`version_groups`) | Are multi-version families (`v1`/`v2`, `draft`/`final`, aliases, superseded notes) linked and content divergence flagged? | `kb_index.json -> dimensions.version_groups` |
| 6. Permissions & provenance (`permissions_and_provenance`) | Are POSIX modes, SHA-256 hashes, mtimes, symlinks, and permission errors recorded? | `kb_index.json -> files[*].{mode,sha256,mtime_utc}` & `unreadable_files` |

## 2. Grounded QA & Evidence Backlinking Gates

- [ ] **Exact file resolution:** Every cited `path` exists under the actual KB root (no fabricated filenames, no path traversal).
- [ ] **Locator accuracy:** Every citation includes a non-empty `locator` (e.g., `L10-L14`); line ranges are within file bounds and contain the cited quote.
- [ ] **Verbatim quote match:** Every `quote` matches the actual file content (verified by `kb_qa_audit.py verify-answers`).
- [ ] **No silent version merge:** If a cited document has divergent version siblings in the KB, the answer explicitly surfaces the version relationship, superseding status, or conflict.
- [ ] **Honest unanswerable handling:** Questions without KB support have `status: "insufficient_evidence"` and list concrete `missing_evidence` / `uncertainties` without guessing from prior knowledge.

## 3. Result Contract & Honest Status Gates

- [ ] `case_id` matches `/input/case.json` exactly.
- [ ] All required `output_contract` fields from `/input/case.json` are preserved in `/app/output/result.json`.
- [ ] `sources` lists actual inspected files with SHA-256 and status (`readable`, `missing`, `unreadable`, etc.).
- [ ] `status` is **never** `"completed"` if:
  - any QA item has status `partial`, `insufficient_evidence`, `unanswerable`, or `conflict`;
  - any referenced source is missing, unreadable, or permission-denied; or
  - any blocking uncertainty or skipped/missing file affects the requested deliverable.
- [ ] `uncertainties`, `change_records`, and `recovery_records` allow an independent reviewer to reproduce the audit and understand every limit.
