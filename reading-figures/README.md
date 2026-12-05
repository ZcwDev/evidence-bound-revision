# Scientific Chart & Figure Parsing Skill (`scientific-chart-figure-parser`)

A self-contained, pure Python 3 standard-library Skill package for structured scientific chart, figure, micrograph, and literal source-table parsing under the Bohrium / Harbor runtime contract.

## Contents

- `SKILL.md` — Agent execution instructions grounded in the official task and Harbor runtime contract.
- `scripts/figure_audit.py` — Pure Python 3 stdlib CLI (zero third-party dependencies) providing deterministic asset inspection, extraction verification, and `result.json` contract enforcement.
- `references/scorecard.md` — Field definitions, precision taxonomy, error-handling rules, and alignment with the 5 evaluation dimensions.
- `example/` — Clearly labeled **synthetic** input, extraction, and output examples demonstrating the complete interface (not official test cases or answers).

## Requirements & Installation

- **Python**: Python 3.8+ (uses standard library only: `argparse`, `csv`, `hashlib`, `json`, `math`, `pathlib`, `re`, `struct`, `sys`, `xml.etree.ElementTree`).
- **External dependencies**: None.
- **Harbor installation path**: Installed automatically at `/skills/weekly-skill/`.

## CLI Reference (`scripts/figure_audit.py`)

### 1. `inspect-assets`
Inventories all supported assets (`.png`, `.jpg`/`.jpeg`, `.svg`, `.pdf`, `.xml`, `.csv`, `.tsv`, `.json`) in `--dir`, computes SHA-256 checksums, extracts PNG/JPEG dimensions and SVG `viewBox` + `<text>` nodes using pure stdlib, and flags corrupt, zero-byte, unreadable, or missing files honestly. When `--scope /input/case.json` is provided, it also verifies every file listed in `organizer_supplied_scope.required_actual_image_files` against both presence and SHA-256.

```bash
python3 scripts/figure_audit.py inspect-assets \
  --dir /input \
  --scope /input/case.json \
  --out /app/work/asset_inventory.json
```

### 2. `verify-extractions`
Audits extracted figure/table points in `--extractions <json>`:
- Requires `figure_id`, `panel`, `axis_units`, and `precision_type` (`exact_reported` | `visual_estimate` | `unreadable`).
- Requires explicit positive `uncertainty_bound` and `axis_scale` for every `visual_estimate`.
- Rejects fake 4-decimal false precision on `visual_estimate` points without an exact source.
- Rejects fabricated or zero-filled numeric values on `unreadable` points (must be `null` + `reason`).
- Validates numeric ranges against `axis_limits`, rejects `<= 0` on logarithmic axes, validates `error_bar` structure, and catches `legend_missing` contradictions.

```bash
python3 scripts/figure_audit.py verify-extractions \
  --extractions /app/work/extractions.json \
  --out /app/work/extraction_audit.json
```

### 3. `verify-result`
Validates `/app/output/result.json` against the Harbor `output_contract`:
- Required fields: `case_id`, `status`, `result`, `claims` (each with `kind`, `evidence`, `source_id`, `location`), `sources`, and `uncertainties`.
- Enforces `status` in `{"partial", "insufficient_evidence", "input_error"}` whenever in-scope unreadable panels, missing legends/units, or missing source data exist.
- Distinguishes in-scope blocking gaps from out-of-scope unprovided figures (`scope: "unprovided_figure_out_of_scope"`).

```bash
python3 scripts/figure_audit.py verify-result \
  --result /app/output/result.json \
  --scope /input/case.json \
  --out /app/work/result_audit.json
```

## Quick Self-Check Using Synthetic Examples

```bash
python3 scripts/figure_audit.py verify-extractions --extractions example/synthetic_extractions.json
python3 scripts/figure_audit.py verify-result --result example/synthetic_result.json --scope example/synthetic_case.json
```

Both commands exit `0` with `"passed": true`.

## Limitations & Failure Handling

- `figure_audit.py` performs deterministic structural, provenance, range, and consistency verification; visual reading of raster images relies on the multimodal Agent inspecting the actual image files.
- When an input image is cropped, low-resolution, overexposed, or lacks axis ticks/units/legend, the Skill never fabricates values: it emits `precision_type: "unreadable"` with `null` values, documents the reason in `uncertainties`, and sets `status` to `partial` or `insufficient_evidence`.
