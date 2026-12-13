# Library Repair & Archive Verification Scorecard

Use this checklist before finalizing `/app/output/result.json`.

## 1. Inventory & Provenance (Actual Effect)
- [ ] Ran `scripts/library_verify.py inventory --root SOURCE` on the real input directory.
- [ ] All UTF-8 / Chinese / space / special-character filenames and nested subdirectories are accounted for.
- [ ] Unreadable files/directories and symlinks are explicitly logged with `reason` and self-contained `recovery` (never silently dropped).
- [ ] Every archived file is verified by SHA-256 (`archive.py` + `verify-archive` + `SHA256SUMS.txt`).

## 2. Deduplication, Canonical Priority & Unified Version Lineage
- [ ] Exact duplicates are grouped strictly by SHA-256 content hash, not by filename, with only one canonical copy written to disk.
- [ ] Metadata/version-note-declared canonical paths (`canonical: true`, `alias_of` targets, version-note provenance) win canonical selection over arbitrary aliases.
- [ ] Same-filename, different-SHA-256 collisions are flagged and inspected rather than overwritten.
- [ ] Version chains (`versions`, `version_chain`, `supersedes`, `alias_of`) have zero cycles, zero dangling targets, matching hashes for all aliases, and unified `relation` vocabulary (`supersedes` vs `observed_version_order`) across both `archive/result.json` and top-level `result.json`.
- [ ] `intervening_range` and `unavailable_declarations` are checked honestly without inferring unverified approvals or replacements.

## 3. Metadata, Search & Controlled Recovery
- [ ] Every metadata field records its provenance (`metadata_origin`); unverified fields are left blank and noted in `uncertainties`.
- [ ] No private Zotero state, original PDF content, publisher revision, or gold answer is fabricated.
- [ ] Text queries via `handoff.py query --text` cite exact file paths and line numbers; non-UTF-8 files in `unsearched` are inspected with appropriate readers or explicitly flagged.
- [ ] Controlled recovery via `handoff.py restore` verifies destination SHA-256, respects recovery-root boundaries, and applies/verifies `--preserve-dir-mtime` when requested.
- [ ] All `recovery_steps` and per-item `recovery`/`recovery_step` instructions are self-contained (e.g., `shasum -a 256 -c SHA256SUMS.txt` + file-level handoff instructions) with zero references to unbundled relative Skill scripts.

## 4. Honesty & Final Contract (Reliability)
- [ ] `scripts/library_verify.py verify-archive` exits `0`.
- [ ] `scripts/library_verify.py verify-result --result /app/output/result.json --archive-manifest ARCHIVE/result.json` exits `0`.
- [ ] `result.json` includes original `case_id`, `status`, `sources`, `uncertainties`, and all `output_contract` fields.
- [ ] If any item is in `failed`, `errors`, `issues`, or unresolved `conflicts`, `status` is `partial` (never `completed`/`complete`).
