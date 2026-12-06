# Scientific Chart & Figure Parsing Skill (`scientific-chart-figure-parser`)

A self-contained, pure Python 3 standard-library Skill package for structured scientific chart, figure, micrograph, and literal source-table parsing under the Bohrium / Harbor runtime contract.

## Contents

- `SKILL.md` — Concise agent execution protocol grounded in the official task and Harbor runtime contract.
- `scripts/figure_audit.py` — Pure Python 3 stdlib CLI (zero third-party dependencies) providing deterministic asset inspection, extraction verification, cross-source figure/caption/table reconciliation, and `result.json` contract enforcement.
- `references/scorecard.md` — Field definitions, precision taxonomy, reconciliation rules, and status enforcement policy.
- `example/` — Clearly labeled **synthetic** input, extraction, and output examples demonstrating the full interface (not official test cases or answers).

## Requirements & Installation

- **Python**: Python 3.8+ (standard library only; zero external dependencies).
- **Harbor installation path**: `/skills/weekly-skill/`.

## CLI Reference (`scripts/figure_audit.py`)

### 1. `inspect-assets`
Inventories supported assets (`.png`, `.jpg`/`.jpeg`, `.svg`, `.pdf`, `.xml`, `.csv`, `.tsv`, `.json`) in `--dir`, computes SHA-256 digests, extracts PNG/JPEG dimensions and SVG `viewBox` + `<text>` nodes, and verifies `organizer_supplied_scope.required_actual_image_files`.

```bash
python3 scripts/figure_audit.py inspect-assets --dir /input --scope /input/case.json --out /app/work/asset_inventory.json
```

### 2. `verify-extractions`
Audits extracted data points in `--extractions <json>`:
- Enforces native JSON `int`/`float` values (rejects numeric strings) and mandatory verbatim `raw_value` on `exact_reported` points.
- Enforces `figure_id`, `panel`, `axis_units`, and `precision_type` (`exact_reported` | `visual_estimate` | `unreadable` | `not_applicable`).
- Requires positive `uncertainty_bound` and `axis_scale` on `visual_estimate`, rejects false 4+ decimal precision, rejects fabricated/zero-filled `unreadable` or `not_applicable` values, checks `axis_limits`, rejects `<= 0` on log axes, and validates `error_bar` and `legend_missing` consistency.

```bash
python3 scripts/figure_audit.py verify-extractions --extractions /app/work/extractions.json --out /app/work/extraction_audit.json
```

### 3. `reconcile-figure-table`
Cross-checks numbers extracted from figure panels against accompanying captions or literal source tables, and verifies non-quantitative photos/schematics are explicitly classified as `not_applicable`:
- Rejects unflagged numeric discrepancies (must set `status: "conflict"` with `conflict_note` instead of silently picking one).
- Rejects unit mismatches (`mV` vs `V`, `nm` vs `µm`) unless explicitly `unit_converted` (with `converted_reference_value` and `conversion_note`) or flagged as `conflict`.
- Rejects non-quantitative photographs/schematics that omit `not_applicable` or fabricate curve points.

```bash
python3 scripts/figure_audit.py reconcile-figure-table --input /app/output/result.json --out /app/work/reconcile_audit.json
```

### 4. `verify-result`
Validates `/app/output/result.json` against the Harbor `output_contract`:
- Enforces unique `claims[].claim_id`, distinct `statement` and `evidence`, `source_id -> sources[].id` referential integrity, and `location`.
- Enforces unique `sources[].id`, portable relative `path` (no absolute paths or `..`), and valid 64-hex `sha256` on all source assets.
- Enforces native numeric types + verbatim `raw_value` on embedded `figures[].data_points` and runs reconciliation/non-quantitative checks.
- Enforces `status` in `{"partial", "insufficient_evidence", "input_error"}` whenever in-scope blocking issues exist.

```bash
python3 scripts/figure_audit.py verify-result --result /app/output/result.json --scope /input/case.json --out /app/work/result_audit.json
```

## Quick Self-Check Using Synthetic Examples

```bash
python3 scripts/figure_audit.py verify-extractions --extractions example/synthetic_extractions.json
python3 scripts/figure_audit.py reconcile-figure-table --input example/synthetic_result.json
python3 scripts/figure_audit.py verify-result --result example/synthetic_result.json --scope example/synthetic_case.json
```

All three commands exit `0` with `"passed": true`.
