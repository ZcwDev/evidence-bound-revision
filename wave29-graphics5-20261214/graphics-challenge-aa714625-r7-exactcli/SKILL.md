---
name: scientific-figure-export
description: Generate contract-compliant publication figures with a deterministic exporter, then preflight-audit the files and inspect the rendering.
---

## Primary Runtime Entrypoint (MANDATORY)
- Execute the exact runtime script immediately with positional arguments:
  `python3 /skills/weekly-skill/export_artwork.py ...` (`export_artwork.py <req.json> <plot_script.py> <out_dir>`)
- Verify every required output file (`result.json`, figure/preflight/issues artifacts) exists and is non-empty before finishing.


# Scientific Figure Export & File Check
Deliver files, not advice. Fixed order: read the contract, generate, audit, inspect visually.

## 1. Read the contract first
- `case.json` / `output_contract` is authoritative: names, size, DPI, formats, minimum font and
  required `result.json` fields; case values override `/skills/weekly-skill/references/journal_specs.json`.
  If a field is absent default to Nature single column (89 mm, <= 247 mm, 600 DPI, >= 8 pt) and record it.
- Accept `/input/...`, `/app/...` and relative paths without rewriting the contract; hash the
  inputs and keep the data verbatim (no smoothing, dropped rows, unit flips or sign changes).

## 2. Generate
```bash
python3 /skills/weekly-skill/scripts/export_figure.py --case /app/work/case.json \
  --input /input/<data>.csv --draft /input/draft_export.py --output-dir /app/work/output
```
- Schema is resolved at runtime: `inv_T`/`invT_1000`/`1000/T`, degC or K, `k*`/`rate_*` rate
  columns, `sd`/`std`/`stderr`/`sigma` uncertainties, plus any `column_map` in the case. Never
  hard-code column names, temperature grids, axis ranges or output directories.
- Fits ln(k) vs 1000/T by OLS and inverse-variance WLS (sigma_lnk ~ sigma_k/k) and annotates
  Ea +/- propagated SE, Delta Ea, R^2, a measured T(degC) secondary axis, visible error bars,
  data-driven axis limits and legend/note corners; every number is computed from the table.
- Writes opaque RGB PNG with pHYs DPI, PDF with Type 42 fonts (no Type 3), editable-text SVG,
  plus `result.json` and `export_qa_report.md` with real SHA-256 digests. Every `.py` named in
  `required_files` is mirrored under that exact neutral filename; ship all six contract files and
  give error-bar caps a darker ink than marker edges so hollow squares stay legible.
- `result.json.artifacts` lists every contract file with real size/SHA; result.json carries an exact self size and a self-hash note, because a file cannot embed its own final digest.
- `status: insufficient_evidence` (exit 0, or 3 with `--strict`) means no rate or temperature
  column, < 3 usable rows or zero x-variance. Report the detected columns and stop; never fake a figure.

## 3. Audit the written files
```bash
python3 /skills/weekly-skill/scripts/export_audit.py /app/work/output/*.png \
  /app/work/output/*.pdf /app/work/output/*.svg --journal nature --column single \
  --min-dpi 600 --result /app/work/output/result.json --output /app/work/export_audit.json
```
- Non-blocking by default: exit 0 with structured `errors`/`warnings`; `--strict` exits 1.
- Verifies magic bytes, PNG mode/alpha/pHYs/border clipping, PDF page size, Type 3 absence, SVG editable `<text>` and font floor.
  `layout_*`, `dpi`, `size` or `font` errors are real defects: fix the source, then re-run generator and audit.

## 4. Inspect visually
- Render the PDF with `pdftoppm -png -r 300`; view it and the PNG at 100% of final size.
- Check edges, tick/label collisions, legend over markers or fit lines, error-bar visibility,
  glyphs (K^-1, s^-1, +/- , sigma, Delta, deg, R^2) and a grayscale conversion.
- Re-run with `--visual-note "..."` so `export_qa_report.md` records what was actually seen.

## 5. Repair slips, never the physics
- Typical draft defects: oversized canvas/font collapse, lossy low-DPI JPEG, red/green-only
  encoding, legend outside canvas, missing error bars/fits/units; fix the source, not the numbers.
- Missing SD: no bars and say so. Bad cells: drop with a warning, never zero-fill. Record
  measured pHYs (599.9988 DPI for a 600 DPI target), pixel rounding, and basenames or `/app/...`
  paths in `result.json`/QA, never `/Users/...` or host build directories.
