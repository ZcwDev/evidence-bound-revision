# Local Edit & Continuous Version Protection (G03)

Reusable Skill for surgical local editing of scientific figures and plotting scripts with immutable baseline snapshots, continuous multi-round version protection, deterministic isolation diffs, and rollback verification.

## Architecture

- `SKILL.md` — concise domain execution workflow and CLI entrypoints.
- `scripts/local_edit_audit.py` — pure Python 3.9+ stdlib CLI (zero third-party dependencies, non-blocking by default; `--strict` exits 1 on hard errors).
- `references/scorecard.md` — pre-delivery G03 verification checklist and failure taxonomy.
- `example/README.md` — clearly synthetic end-to-end walkthrough (text-only).

## CLI Subcommands (`/skills/weekly-skill/scripts/local_edit_audit.py`)

| Subcommand | Purpose | Key Hard Errors Caught |
|---|---|---|
| `snapshot` | Archive an immutable versioned copy (`v0`, `v1`, `v2`...) and append to `version_manifest.json` | Overwriting existing snapshot (`snapshot_exists_refused`), duplicate version ID, missing source |
| `diff-svg` | Compare baseline vs edited SVG DOM & canvas geometry | Collateral edits outside `--allow-id`/`--allow-id-prefix`/`--allow-bbox` (`collateral_svg_edit`), canvas/viewBox/aspect drift (`canvas_geometry_changed`), in-place overwrite (`baseline_overwritten_in_place`), broken XML (`broken_svg_xml`) |
| `diff-raster` | Pure-stdlib PNG decoder & pixel-exact bbox isolation diff | Modified pixels outside `--allow-bbox` (`collateral_raster_edit`), dimension/DPI drift (`canvas_geometry_changed`, `dpi_changed`), in-place overwrite, corrupted PNG |
| `diff-script` | Python AST symbol & line-range isolation diff | Modified symbols/lines outside `--allow-symbol`/`--allow-lines` (`collateral_script_edit`), Python syntax errors (`broken_script_syntax`), in-place overwrite |
| `verify-versions` | Audit continuous version chain, SHA-256 digests, and rollback | Broken `parent_version` chain, SHA-256 mismatch (`version_digest_mismatch`), baseline overwrite, missing archived artifacts, invalid rollback target |
| `verify-result` | Audit `result.json` honoring native `output_contract` verbatim | Missing required contract fields, missing declared outputs, declared `sha256` mismatch |

## Contract & Honesty Guarantees

- Accepts `/input/...`, `/app/...`, and relative POSIX paths without hardcoding `--base-dir`.
- Accepts plain-string or object entries in `sources[]` and `uncertainties[]`; verifies `sha256` only when declared.
- Never mutates `/input`; reports `status: "partial"` or `"blocked"` honestly if target scope is ambiguous, raster-only lacks editable source, or a requested edit would corrupt scientific data.
