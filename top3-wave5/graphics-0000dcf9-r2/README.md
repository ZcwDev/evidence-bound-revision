# Local Edit & Continuous Version Protection (G03 r2)

Reusable Skill for scope-locked surgical local editing of scientific figures and plotting scripts with byte-exact baseline backups, continuous multi-round version lineage, canonical non-target XML/attribute hash verification, geometry boundary analysis, and a single-pass non-blocking audit CLI.

## Architecture

- `SKILL.md` — concise 1-pass execution workflow and single-pass audit entrypoint (`<= 46` lines).
- `scripts/local_edit_audit.py` — pure Python 3.9+ stdlib CLI (zero third-party dependencies; exits `0` by default, `--strict` exits `1` on errors).
- `references/scorecard.md` — pre-delivery G03 r2 checklist and boundary/hygiene gates.
- `example/README.md` — clearly synthetic text-only walkthrough of the 1-pass `v0 -> v1 -> v2` workflow.

## CLI Subcommands (`/skills/weekly-skill/scripts/local_edit_audit.py`)

| Subcommand | Purpose | Key Hard Errors Caught |
|---|---|---|
| `audit` | **Single-pass all-in-one audit** across backup, manifest, every `v_{k-1} -> v_k` step, report, and `result.json` | `backup_sha256_mismatch`, `collateral_svg_edit`, `canvas_geometry_changed`, `broken_version_chain`, `parent_sha256_mismatch`, `version_digest_mismatch`, `missing_rollback_record`, `leftover_placeholder`, `missing_contract_fields`, `missing_honesty_rationale` |
| `snapshot` | Archive an immutable versioned copy (`v0`, `v1`, `v2`...) with `parent_sha256`, `size_bytes`, and `rollback_command` | `snapshot_exists_refused`, `duplicate_version_id`, `missing_source` |
| `diff-svg` | Compare baseline vs edited SVG DOM, canonical non-target XML/attribute SHA-256, canvas geometry, and axis/viewBox boundary checks | `collateral_svg_edit`, `canvas_geometry_changed`, `baseline_overwritten_in_place`, `broken_svg_xml`, `leftover_placeholder` |
| `diff-raster` | Pure-stdlib PNG decoder & pixel-exact bbox isolation diff | `collateral_raster_edit`, `canvas_geometry_changed`, `dpi_changed`, `broken_png` |
| `diff-script` | Python AST symbol & line-range isolation diff | `collateral_script_edit`, `broken_script_syntax`, `baseline_overwritten_in_place` |
| `verify-versions` | Audit continuous version chain, `parent_sha256`, `size_bytes`, backup SHA-256, and rollback readiness | `broken_version_chain`, `parent_sha256_mismatch`, `version_digest_mismatch`, `backup_sha256_mismatch`, `missing_rollback_record` |
| `verify-result` | Audit `result.json` honoring native `output_contract` verbatim, placeholder scan, and honesty rationale | `missing_contract_fields`, `missing_declared_output`, `output_sha256_mismatch`, `leftover_placeholder`, `missing_honesty_rationale` |

## Contract & Honesty Guarantees

- Produces clean, self-contained manifests (explicit `parent_sha256`, `size_bytes`, `change_records[]`, `unchanged_ids`, and executable `rollback_command`, with zero internal scaffolding noise).
- Flags axis/viewBox boundary overhangs on edited elements as structured `boundary_checks` warnings so tradeoffs are documented honestly without violating edit scope.
- Reports `status: "partial"` or `"blocked"` with explicit rationale when assets/instructions are missing, ambiguous, or raster-only without editable source.
