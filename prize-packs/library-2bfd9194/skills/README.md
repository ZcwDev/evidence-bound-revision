# Research Archive & Library Verification Skill (`research-archive`)

A zero-dependency Python 3.9+ Skill for auditing, organizing, deduplicating, normalizing BibTeX/CSL-JSON bibliographic metadata, verifying, querying, and recovering local scientific file libraries with SHA-256 provenance, metadata-priority canonical selection, cross-version/lifecycle lineage, self-contained recovery instructions, and honest failure reporting.

## Requirements

- **Runtime**: Python 3.9+ (standard library only; no third-party packages required)
- **Install Path**: `/skills/weekly-skill/` in the Harbor sandbox
- **OS**: POSIX environment supporting `os.open` with `dir_fd`, `O_NOFOLLOW`, `os.fwalk`, and same-directory hard links (`os.link`) for `archive.py` / `handoff.py` / `paths.py`.

## Directory Layout

- `SKILL.md` — Agent execution instructions and contract.
- `paths.py` — Symlink-safe POSIX directory-descriptor file reader, SHA-256 hasher, atomic exclusive publisher, and optional directory `mtime` preservation.
- `bibmeta.py` — Zero-dependency BibTeX & CSL-JSON normalizer (author name standardization, DOI/arXiv/PMID canonicalization, acronym bracing `{DNA}`/`{LLM}`, fabricated DOI/year auditing, zero fabrication of missing fields).
- `archive.py` — Source-preserving archiver organizing files into `<project>/<type>/<sha256>/<filename>` (avoiding nested `archive/archive/`) with metadata/version-note-priority canonical selection, unified `supersedes`/`observed_version_order` version edge relations, scholarly `lifecycle_links` (`preprint_to_published`, `erratum_of`, `corrigendum_of`, `retraction_of`), `attachments`, `SHA256SUMS.txt`, and self-contained issue recovery notes.
- `handoff.py` — Verified archive query (`query --project / --text`, including deduplicated `aliases`) and controlled file recovery (`restore [--preserve-dir-mtime]`).
- `scripts/library_verify.py` — Contract-friendly, non-blocking-by-default (`exit 0`, optional `--strict`) verification & governance CLI with `inventory`, `normalize-meta`, `verify-archive`, and `verify-result` subcommands.
- `references/scorecard.md` — Self-check scorecard aligned with the library management rubric.
- `example/` — Minimal synthetic UTF-8 dataset, metadata mapping, sample result, and walkthrough (clearly marked as example, not a formal test case).

## CLI Usage

### 1. Pre-Archive Inventory (`inventory`)

```bash
python3 /skills/weekly-skill/scripts/library_verify.py inventory --root /path/to/source --output /app/work/inventory.json
```

### 2. Bibliographic Metadata Normalization (`normalize-meta`)

```bash
python3 /skills/weekly-skill/scripts/library_verify.py normalize-meta \
  --input /path/to/metadata.json \
  --bibtex /app/output/library.bib \
  --csl /app/output/library.csl.json
```

### 3. Verified Archiving (`archive.py`)

```bash
python3 /skills/weekly-skill/archive.py /path/to/source /path/to/new_archive --metadata /path/to/metadata.json
```

### 4. Archive & Lineage Verification (`verify-archive`)

```bash
python3 /skills/weekly-skill/scripts/library_verify.py verify-archive \
  --manifest /path/to/new_archive/result.json \
  --archive-root /path/to/new_archive \
  --source-root /path/to/source
```

### 5. Query & Controlled Recovery (`handoff.py`)

```bash
python3 /skills/weekly-skill/handoff.py /path/to/new_archive query --project demo_project
python3 /skills/weekly-skill/handoff.py /path/to/new_archive query --text "calibration"
python3 /skills/weekly-skill/handoff.py /path/to/new_archive restore "sub/file.txt" /path/to/recovery_root "restored/file.txt" --preserve-dir-mtime
```

### 6. Final Result Contract & Cross-Manifest Check (`verify-result`)

```bash
python3 /skills/weekly-skill/scripts/library_verify.py verify-result \
  --result /app/output/result.json \
  --archive-manifest /path/to/new_archive/result.json \
  --case /input/case.json
```

All verification subcommands exit `0` by default with structured `valid`, `errors`, and `warnings` JSON; pass `--strict` to exit `1` on errors.

## Scope & Limitations

- Does not modify source directories, follow symlinks, or automatically unpack compressed archives.
- Text search in `handoff.py` covers UTF-8 text files; PDFs, Office documents, spreadsheets, and images are reported in `unsearched` (`requires_document_reader`).
- Never fabricates missing private Zotero accounts, original PDFs, publisher revisions, DOIs, years, or unverified metadata fields.
