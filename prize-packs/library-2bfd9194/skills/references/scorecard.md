# Library Repair & Archive Verification Scorecard

Use this checklist before finalizing `/app/output/result.json`.

## 1. Inventory & Provenance (Actual Effect)
- [ ] Ran `/skills/weekly-skill/scripts/library_verify.py inventory --root SOURCE` on the real input directory.
- [ ] All UTF-8 / Chinese / space / special-character filenames and nested subdirectories are accounted for.
- [ ] Unreadable files/directories and symlinks are explicitly logged with `reason` and self-contained `recovery` (never silently dropped).
- [ ] Every archived file is verified by SHA-256 (`archive.py` + `verify-archive` + `SHA256SUMS.txt`).

## 2. Deduplication, Canonical Priority & Cross-Version Lineage
- [ ] Exact duplicates are grouped strictly by SHA-256 content hash, not by filename, with only one canonical copy written to disk and zero nested `archive/archive/` directories.
- [ ] Metadata/version-note-declared canonical paths (`canonical: true`, `alias_of` targets, version-note provenance) win canonical selection over arbitrary aliases.
- [ ] Unique attachments, annotations, and supplements with distinct SHA-256 hashes are preserved without loss.
- [ ] Same-filename, different-SHA-256 collisions are flagged and inspected rather than overwritten.
- [ ] Version chains (`versions`, `version_chain`, `supersedes`, `alias_of`) and scholarly `lifecycle_links` (`preprint_to_published`, `erratum_of`, `corrigendum_of`, `retraction_of`) have zero cycles, zero dangling targets, matching hashes for all aliases, and unified `relation` vocabulary (`supersedes` vs `observed_version_order`).
- [ ] `intervening_range` and `unavailable_declarations` are checked honestly without inferring unverified approvals or replacements.

## 3. Metadata Governance, Search & Controlled Recovery
- [ ] Every metadata field records its provenance (`metadata_origin`); unverified fields are left blank and noted in `uncertainties`.
- [ ] Bibliographic exports (BibTeX / CSL-JSON via `normalize-meta`) canonicalize authors, DOI/arXiv/PMID, and protect acronyms (`{DNA}`, `{LLM}`) with zero fabricated DOIs or years.
- [ ] Text queries via `handoff.py query --text` cite exact file paths, line numbers, and deduplicated `aliases`; non-UTF-8 files in `unsearched` are inspected with appropriate readers or explicitly flagged.
- [ ] Controlled recovery via `handoff.py restore` verifies destination SHA-256, respects recovery-root boundaries, and applies/verifies `--preserve-dir-mtime` when requested.
- [ ] All `recovery_steps` and per-item `recovery`/`recovery_step` instructions are self-contained (e.g., `shasum -a 256 -c SHA256SUMS.txt`) with zero references to unbundled Skill scripts.

## 4. Honesty & Native Contract Compliance (Reliability)
- [ ] `verify-archive` reports `valid: true` (`errors: []`).
- [ ] `verify-result --result /app/output/result.json --archive-manifest ARCHIVE/result.json --case /input/case.json` reports `valid: true` (`errors: []`).
- [ ] `result.json` preserves original `case_id`, all native `output_contract` fields verbatim, `/input/...` sources, `uncertainties`, and `status: "partial"` whenever any item is in `failed`, `errors`, `issues`, or unresolved `conflicts`.
