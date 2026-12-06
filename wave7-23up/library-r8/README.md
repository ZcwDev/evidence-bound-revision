# Research Archive & Library Verification Skill (`research-archive`)

A zero-dependency Python 3.9+ Skill for auditing, organizing, verifying, querying, and recovering local scientific file libraries with SHA-256 provenance, metadata-priority content deduplication, unified version/alias lineage, self-contained recovery instructions, and honest failure reporting.

## Requirements

- **Runtime**: Python 3.9+ (standard library only; no third-party packages required)
- **OS**: POSIX environment supporting `os.open` with `dir_fd`, `O_NOFOLLOW`, `os.fwalk`, and same-directory hard links (`os.link`) for `archive.py` / `handoff.py` / `paths.py`.

## Directory Layout

- `SKILL.md` — Agent execution instructions and contract.
- `paths.py` — Symlink-safe POSIX directory-descriptor file reader, SHA-256 hasher, atomic exclusive publisher, and optional directory `mtime` preservation.
- `archive.py` — Source-preserving archiver organizing files into `<project>/<type>/<sha256>/<filename>` (avoiding nested `archive/archive/`) with metadata/version-note-priority canonical selection, unified `supersedes`/`observed_version_order` version edge relations, `SHA256SUMS.txt`, and self-contained issue recovery notes.
- `handoff.py` — Verified archive query (`query --project / --text`) and controlled file recovery (`restore [--preserve-dir-mtime]`).
- `scripts/library_verify.py` — Independent verification CLI with `inventory`, `verify-archive`, and `verify-result` subcommands.
- `references/scorecard.md` — Self-check scorecard aligned with the library management rubric.
- `example/` — Minimal synthetic UTF-8 dataset, metadata mapping, sample result, and walkthrough (clearly marked as example, not a formal test case).

## CLI Usage

### 1. Pre-Archive Inventory (`scripts/library_verify.py inventory`)

```bash
python3 scripts/library_verify.py inventory --root /path/to/source --output /app/work/inventory.json
```

- Scans nested directories including UTF-8/Chinese and special-character filenames.
- Computes SHA-256, byte size, and UTC mtime for every readable regular file.
- Groups exact content duplicates by SHA-256 (never by filename).
- Flags same-filename / different-SHA-256 collisions as potential version-chain conflicts.
- Records unreadable files, unreadable directories, and symlinks honestly in `unreadable` and `issues` with recovery steps instead of silently skipping them.

### 2. Verified Archiving (`archive.py`)

```bash
python3 archive.py /path/to/source /path/to/new_archive --metadata /path/to/metadata.json
```

- Leaves the source directory untouched and refuses to write inside source or overwrite an existing destination directory.
- Performs two-phase true on-disk SHA-256 deduplication: only one canonical copy per unique SHA-256 is written to disk. Metadata/version-note-declared canonical paths (`canonical: true`, `alias_of` targets, version-note provenance, `group`-matching stems) always win over arbitrary aliases regardless of lexicographical order.
- Uses a unified, deterministic version edge relation vocabulary: `"supersedes"` when metadata explicitly declares `supersedes` between consecutive versions, and `"observed_version_order"` when inferred solely from numeric `version` order.
- Verifies SHA-256 before and after publishing each file and emits standard `SHA256SUMS.txt` at the archive root (`shasum -a 256 -c SHA256SUMS.txt`).
- Emits `/path/to/new_archive/result.json` with `counts`, `files`, `deduplicated`, `versions`, `issues` (with self-contained `recovery` notes), and `status: "partial"` whenever any issue is recorded.

### 3. Archive & Lineage Verification (`scripts/library_verify.py verify-archive`)

```bash
python3 scripts/library_verify.py verify-archive \
  --manifest /path/to/new_archive/result.json \
  --archive-root /path/to/new_archive \
  --source-root /path/to/source
```

- Verifies every archived file exists (without following symlinks) and matches its recorded SHA-256, and verifies `SHA256SUMS.txt`.
- Verifies no deduplicated file was accidentally copied onto disk as a duplicate file.
- Verifies no source file was silently dropped.
- Verifies version/alias lineage (`supersedes`, `alias_of`, and `versions` edges/aliases) has no cycles, no dangling targets, no alias hash mismatches, and only valid relation vocabulary (`supersedes` / `observed_version_order`).
- Exits `0` on pass, `1` on any integrity/lineage/drop violation.

### 4. Query & Controlled Recovery (`handoff.py`)

```bash
# Project projection
python3 handoff.py /path/to/new_archive query --project demo_project

# Full-text UTF-8 search with line numbers (non-UTF-8 files listed in unsearched)
python3 handoff.py /path/to/new_archive query --text "calibration"

# Controlled recovery (optional --preserve-dir-mtime for exclusive recovery root)
python3 handoff.py /path/to/new_archive restore "sub/file.txt" /path/to/recovery_root "restored/file.txt" --preserve-dir-mtime
```

### 5. Final Result Contract & Cross-Manifest Check (`scripts/library_verify.py verify-result`)

```bash
python3 scripts/library_verify.py verify-result \
  --result /app/output/result.json \
  --archive-manifest /path/to/new_archive/result.json
```

- Validates required fields: `case_id`, `status`, `sources`, `uncertainties`.
- Enforces honest status reporting: rejects `completed` / `complete` whenever `failed`, `errors`, `issues`, or unresolved `conflicts` are non-empty.
- Enforces self-contained `recovery_steps` and per-item `recovery`/`recovery_step`: rejects references to unbundled relative Skill script paths (`scripts/library_verify.py`, `archive.py`, `handoff.py`).
- Cross-checks top-level `result.json` against `archive/result.json` (via `--archive-manifest` or `archive_manifest` field) to guarantee matching `counts` and zero `relation` vocabulary drift.

## Scope & Limitations

- Does not modify source directories, follow symlinks, or automatically unpack compressed archives.
- Text search in `handoff.py` covers UTF-8 text files; PDFs, Office documents, spreadsheets, and images are reported in `unsearched` (`requires_document_reader`) and must be inspected with an appropriate reader.
- Never fabricates missing private Zotero accounts, original PDFs, publisher revisions, or unverified metadata fields.
