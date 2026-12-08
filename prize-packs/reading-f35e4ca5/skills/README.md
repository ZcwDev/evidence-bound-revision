# Scientific Chart & Figure Parsing Skill (`r3-candidate`)

A source-grounded, zero-dependency Skill for parsing scientific figures (multi-panel plots, curves, spectra, statistical bar/box plots, micrographs, schematics) and accompanying literal source tables into auditable, contract-compliant structured outputs.

## Contents

- `SKILL.md` — Concise 50-line agent execution protocol using exact `/skills/weekly-skill/scripts/figure_audit.py` paths.
- `scripts/figure_audit.py` — Lean Python 3.9+ stdlib CLI (non-blocking by default; `--strict` exits 2 on errors) for asset inventory, extraction auditing, literal table & reconciliation auditing, and contract-friendly `result.json` verification.
- `references/scorecard.md` — Deep figure/table reading checklist, three-tier precision rules, error-bar & table semantics, and status policy.
- `example/` — Clearly labeled **synthetic** input, extraction, and output examples demonstrating the interface (not official test cases or answers).

## Requirements & Installation

- **Python**: Python 3.9+ (standard library only; zero external dependencies).
- **Harbor installation path**: `/skills/weekly-skill/`.

## CLI Reference (`/skills/weekly-skill/scripts/figure_audit.py`)

All subcommands emit structured JSON diagnostics and return exit code `0` by default (pass `--strict` to exit `2` when audit errors are found; missing files or malformed JSON always exit `2`).

### 1. `inspect-assets`
Inventories supported assets (`.png`, `.jpg`/`.jpeg`, `.svg`, `.pdf`, `.xml`, `.csv`, `.tsv`, `.json`), computes SHA-256 digests, extracts pure-stdlib PNG/JPEG dimensions and SVG `viewBox`/`<text>` nodes, and verifies `organizer_supplied_scope` required image files and table IDs.

```bash
python3 /skills/weekly-skill/scripts/figure_audit.py inspect-assets \
  --dir /input --scope /input/case.json --out /app/work/asset_inventory.json
```

### 2. `verify-extractions`
Audits extracted figure/table points for panel/axis/unit completeness, unit/scale mismatches (`mV` vs `V`, `µm` vs `nm`), logarithmic axis positivity, dual-y-axis binding, error-bar semantics (`SD`/`SEM`/`95% CI`/`IQR`/`unreported`), fabricated 4+ decimal precision on `visual_estimate` points, and `unreadable`/`not_applicable` integrity.

```bash
python3 /skills/weekly-skill/scripts/figure_audit.py verify-extractions \
  --extractions /app/work/extractions.json --out /app/work/extraction_audit.json
```

### 3. `audit-tables`
Checks literal tables (header/row column alignment, `Total`/`Sum` row and column consistency, percentage partition sums, footnote/significance marker coverage) and cross-source figure-vs-text/table reconciliations (value, unit, and trend contradictions).

```bash
python3 /skills/weekly-skill/scripts/figure_audit.py audit-tables \
  --input /app/output/result.json --out /app/work/table_audit.json
```

### 4. `verify-result`
Contract-friendly audit of `/app/output/result.json`: accepts `/input/...` absolute or relative paths, plain-string or object `sources`/`uncertainties`, and case-declared `output_contract` fields, while running embedded figure, table, reconciliation, and honest-status checks.

```bash
python3 /skills/weekly-skill/scripts/figure_audit.py verify-result \
  --result /app/output/result.json --scope /input/case.json --out /app/work/result_audit.json
```
