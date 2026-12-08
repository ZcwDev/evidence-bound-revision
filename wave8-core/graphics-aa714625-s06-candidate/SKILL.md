---
name: scientific-figure-export
description: Export journal artwork from a Matplotlib make_figure() script into TIFF, PDF or EPS, then inspect the actual file against the case requirements.
---

# Scientific Figure Export & File Check
## S06 task entry

Read the task and identify the supplied requirements JSON, the plotting module that defines
`make_figure()`, and the requested output directory. If a separate case manifest is present,
also read its `case_id` and `output_contract`. Use the declared paths and keep the figure's
data, transformations, labels and scientific comparisons intact.

```bash
python3 /skills/weekly-skill/scripts/export_artwork.py \
  /input/requirements.json /input/plot.py /app/work/output
```

- Use a clean output directory. The command calls `make_figure()` in the input script's directory,
  writes the exact `file_name`, reopens the resulting TIFF/PDF/EPS, and writes `preflight.json`
  and `result.json`. Each preflight check provides `required`, `measured`, `pass` and its method.
  Exit 1 means a check failed or could not be measured. Read the checked file and JSON before
  deciding whether to revise an export setting or report a limitation.
- Inspect a rendered copy at final size. Check text and symbols, annotations, all margins,
  legend overlaps and every panel. If a separate `output_contract` is supplied, complete and
  validate `result.json` against those case fields and result filenames. Use real artifact
  paths and observations. Keep failed or unverified checks explicit.
- Runtime uses Matplotlib and Pillow, PyMuPDF for PDF and EPS, and Ghostscript (`gs`) to
  execute EPS. Confirm availability with an actual render. EPS with partial alpha and
  requirements that cannot be measured from the artifact are reported as failures.

## Arrhenius case demonstration

Use the following path for the separate Arrhenius CSV and draft-script example.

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
