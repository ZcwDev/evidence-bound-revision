# Scientific Chart & Figure Parsing Skill (`scientific-chart-figure-parser`)

A self-contained, pure Python 3 standard-library Skill package for structured scientific chart, multi-panel figure, spectrum, statistical plot, micrograph, and literal source-table parsing under the Bohrium / Harbor runtime contract.

## Contents

- `SKILL.md` — Lean execution protocol covering axis/log/broken/dual-y calibration, multi-panel & legend-marker binding, error-bar (`SD`/`SEM`/`95% CI`) + sample-size `n` rigor, three-tier precision separation, and honest `partial` handling.
- `scripts/figure_audit.py` — Pure Python 3 stdlib CLI (zero third-party dependencies), **non-blocking by default (`exit 0`; `--strict` exits `1`)**, providing single-pass `audit` as well as `inspect-assets`, `verify-extractions`, and `verify-result`.
- `references/scorecard.md` — Field definitions, precision taxonomy, reconciliation rules, and honest status criteria.
- `example/` — Clearly labeled **synthetic** input, extraction, and output examples (illustrative only; not official test cases).

## Requirements & Installation

- **Python**: Python 3.8+ (standard library only: `argparse`, `csv`, `hashlib`, `json`, `math`, `pathlib`, `re`, `struct`, `sys`, `xml.etree.ElementTree`).
- **External dependencies**: None.
- **Harbor installation path**: `/skills/weekly-skill/`.

## CLI Reference (`scripts/figure_audit.py`)

All subcommands emit structured JSON and exit `0` by default (non-blocking). Pass `--strict` to exit `1` when `"passed": false`.

### 1. `audit` (Single-Pass Recommended)
Runs asset inspection (when `--dir` is given), embedded/standalone extraction verification, figure-vs-text/table reconciliation checks, and `result.json` contract/status enforcement in a single invocation:

```bash
python3 scripts/figure_audit.py audit \
  --result /app/output/result.json \
  --dir /input \
  --scope /input/case.json \
  --out /app/work/audit_report.json
```

### 2. `inspect-assets`
Inventories `.png`, `.jpg`/`.jpeg`, `.svg`, `.pdf`, `.xml`, `.csv`, `.tsv`, `.json` assets, computes SHA-256 checksums, extracts PNG/JPEG dimensions (flagging low-res `<150px` images) and SVG `viewBox` + `<text>` nodes, and checks `organizer_supplied_scope.required_actual_image_files`.

### 3. `verify-extractions`
Audits extracted data points for panel/axis/unit completeness, SI unit-prefix mismatches (`mV` vs `V`), log-axis positivity, broken-axis gap violations, omitted zero baselines on bar/area charts, dual-y-axis binding, per-panel legend-style collisions, error-bar semantics (`SD`/`SEM`/`95% CI`/`IQR`/`range`/`unreported`) + sample-size `n` warnings, `±half-tick` `uncertainty_bound`, false 4-decimal rejection, and unreadable/non-quantitative integrity.

### 4. `verify-result`
Validates `result.json` against `output_contract` (supporting both compact top-level `figures`/`extractions`/`reconciliations`/`visual_warnings` arrays and nested `result.*` envelopes, while warning on top-level/`result.*` duplication or leaked internal paths), checks figure-vs-text/table reconciliations, and enforces `partial`/`insufficient_evidence` whenever in-scope unreadable, low-res, cropped, or missing-legend/unit issues exist (while treating `unprovided_figure_out_of_scope` as non-blocking).

## Quick Self-Check Using Synthetic Examples

```bash
python3 scripts/figure_audit.py audit \
  --result example/synthetic_result.json \
  --extractions example/synthetic_extractions.json \
  --scope example/synthetic_case.json \
  --strict
```

Exits `0` with `"passed": true`.
