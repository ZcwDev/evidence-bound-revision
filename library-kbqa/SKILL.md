---
name: scientific-kb-qa-audit
description: Grounded scientific knowledge-base inventory, version/alias preservation, cited QA with verbatim evidence backlinking, and honest uncertainty/partial-status auditing for multi-file research libraries.
---

# Scientific Knowledge Base QA & Library Audit Skill

Use this Skill whenever a task requires organizing a scientific file library, maintaining metadata/version/alias relationships, answering research questions with verifiable citations, or auditing knowledge-base deliverables under the Harbor runtime contract.

## Core Principles (Non-Negotiable)

1. **Read actual files; never infer from labels.** Inspect `/input/case.json`, `task.md`, and the real files on disk. Do not invent missing original PDFs, private Zotero accounts, publisher revisions, or unverified facts from prior knowledge.
2. **Preserve all 6 library dimensions:** (1) file types, (2) metadata fields, (3) directory hierarchy, (4) exact duplicate files (by SHA-256), (5) version/alias differences & superseding notes, and (6) permissions & provenance.
3. **Every claim needs an exact backlink.** Each factual claim in a QA answer must cite `path` + `locator` (e.g., `L12-L16`, `section:...`, `row:...`) + verbatim `quote` verified against the actual file.
4. **Never silently merge versions or conflicts.** When multiple versions (`v1`/`v2`, `draft`/`final`, administrative version notes, aliases) or contradictory sources exist, explicitly surface both versions, their status/superseding relation, and any discrepancy.
5. **Honest `partial` / `insufficient_evidence` reporting.** If a question has no evidence in the KB, or if any referenced file is missing, unreadable, permission-denied, or a scanned PDF without extractable text, explicitly report `insufficient_evidence` or `partial` with concrete `uncertainties` and recovery steps—never mark `completed`.
6. **Budget discipline:** Under the Harbor budget (64 requests, 900s), write an honest partial `/app/output/result.json` early after inventory, then refine QA and verification incrementally.

## Standard Execution Workflow

All helper commands live in `scripts/kb_qa_audit.py` (pure Python 3 stdlib, zero external dependencies). Replace `<SKILL_DIR>` with the installed skill path (typically `/skills/weekly-skill`).

### Step 1: Read Task & Contract
- Read `/input/case.json` and `task.md` completely.
- Identify `case_id`, the exact KB root directory, all required `output_contract` fields, and any explicit recovery/repair/QA workorders.
- Use `/app/work` for intermediate indices and verification reports; write final deliverables under `/app/output`.

### Step 2: Deterministic KB Inventory & Indexing
Run `index-kb` directly on the actual KB directory to capture UTF-8/Chinese filenames, SHA-256 digests, POSIX permissions, directory tree, duplicate groups, version/alias families, text section/line indices, and unreadable/skipped files:

```bash
python3 <SKILL_DIR>/scripts/kb_qa_audit.py index-kb \
  --root <KB_ROOT> \
  --output /app/work/kb_index.json
```

- Inspect `/app/work/kb_index.json`:
  - Check `dimensions.duplicate_groups` (identical SHA-256) vs `dimensions.version_groups` (same family stem with divergent content or version/status markers).
  - Check `unreadable_files` and `issues`. For binary PDFs, use an authorized local parser (e.g., `pdftotext` or Python PDF library if installed) to check whether a text layer exists; if scanned/unreadable or missing, log it honestly in `uncertainties` and `recovery_records` instead of guessing.
  - If the task requires library repair/reorganization or alias/version notes, perform only organizer-authorized operations in `/app/output` (never destroy original `/input` files) and log every operation in `change_records`.

### Step 3: Grounded Multi-File Retrieval & Cited QA
For each question in the case:
1. Search across indexed files, metadata, and administrative version notes—checking all members of relevant `version_groups` and `duplicate_groups`.
2. Draft structured QA entries in `/app/work/answers.json` using this schema:
   ```json
   {
     "answers": [
       {
         "question_id": "Q1",
         "question": "...",
         "status": "answered | partial | insufficient_evidence | conflict",
         "answer": "...",
         "version_notes": "Explain active vs superseded versions if applicable",
         "citations": [
           {
             "path": "relative/path/to/file.md",
             "locator": "L10-L14",
             "quote": "Exact verbatim substring from lines 10-14",
             "version": "v2"
           }
         ],
         "conflicts": [],
         "uncertainties": [],
         "missing_evidence": []
       }
     ]
   }
   ```
3. Verify every citation, verbatim quote, line locator, and multi-version/conflict surfacing deterministically:

```bash
python3 <SKILL_DIR>/scripts/kb_qa_audit.py verify-answers \
  --answers /app/work/answers.json \
  --kb-root <KB_ROOT> \
  --output /app/work/answers_audit.json
```

- Fix every reported error (`quote_verification_failed`, `missing_locator`, `missing_cited_file`, `unsurfaced_version_or_conflict`, `ungrounded_answer`, `missing_gap_explanation`) until `verify-answers` exits `0`.

### Step 4: Assemble & Audit `/app/output/result.json`
Assemble `/app/output/result.json` preserving **all** `output_contract` fields from `/input/case.json` plus:
- `case_id`: exact input case ID
- `status`: `"completed"` | `"partial"` | `"insufficient_evidence"` | `"failed"`
- `sources`: list of grounded source records (`path`, `sha256`, `status`, `version`/`role`)
- `uncertainties`: explicit list of evidence gaps, missing/unreadable files, permission limits, or unresolved conflicts (with `type`, `severity`, `detail`, `recovery`)
- `inventory` / `manifest`: 6-dimension summary or reference to `/app/output/kb_index.json`
- `answers` / `qa_results`: verified QA items with verbatim citations
- `change_records` & `recovery_records`: exact log of library operations, skipped items, conflicts, and recovery steps

Run the final contract gate:

```bash
python3 <SKILL_DIR>/scripts/kb_qa_audit.py verify-result \
  --result /app/output/result.json \
  --kb-root <KB_ROOT> \
  --output /app/work/result_audit.json
```

Do not finish until `verify-result` exits `0` (or if genuinely blocked by runtime/input failure, record the exact failure in `result.json` with `status: "failed"` or `"partial"` and non-empty `uncertainties`).

## Failure & Edge-Case Handling

- **Empty directory / missing KB root:** Record `status: "insufficient_evidence"` or `"failed"`, document exact missing path in `uncertainties`, and do not fabricate answers.
- **Unreadable / permission-denied / scanned PDF:** Log exact path, SHA-256 (if readable), reason, and recovery action; downgrade overall `status` to `"partial"` or `"insufficient_evidence"` if any question depends on it.
- **Version conflict or superseded document:** Cite both the active and superseded files with exact locators/quotes, state which supersedes which (only if supported by file metadata/notes), and explicitly flag any unresolved contradiction.
- **Unanswerable question:** Set item `status: "insufficient_evidence"`, populate `missing_evidence` and `uncertainties`, and downgrade top-level `status` from `"completed"` to `"partial"` or `"insufficient_evidence"`.

## Additional Resources

- See `references/scorecard.md` for the 6-dimension & QA self-audit rubric.
- See `README.md` for CLI documentation and operational boundaries.
- See `example/` for a clearly labeled **synthetic** end-to-end demonstration.
