# Scientific Figure Export & File Check

Entry point: `SKILL.md`. Journal presets: `references/journal_specs.json`.

This skill has two scripts and one mandatory order:

1. `scripts/export_figure.py` reads `case.json` / `output_contract` plus the data table and
   writes the contract figure set (opaque RGB PNG at the contract DPI, Type 42 PDF, editable
   SVG), `result.json` and `export_qa_report.md`.
2. `scripts/export_audit.py` independently re-inspects the written files and the result JSON.

```bash
python3 /skills/weekly-skill/scripts/export_figure.py \
  --case /app/work/case.json --input /input/data.csv \
  --draft /input/draft_export.py --output-dir /app/work/output

python3 /skills/weekly-skill/scripts/export_audit.py /app/work/output/*.png \
  /app/work/output/*.pdf /app/work/output/*.svg --journal nature --column single \
  --min-dpi 600 --result /app/work/output/result.json --output /tmp/export_audit.json
```

## `export_figure.py` (generator, needs matplotlib + numpy)

- Output filenames, size, DPI, formats and required `result.json` fields come from the case;
  CLI flags override them for a single run. Nothing about a previous case is hard-coded.
- CSV schema is resolved at runtime (inverse temperature, degC/K, rate and SD columns) with
  name heuristics plus an optional explicit `column_map` in the case JSON.
- OLS and inverse-variance WLS Arrhenius fits with `sigma_ln k ~ sigma_k / k`; Ea +/- propagated
  SE, Delta Ea, R^2, chi2_nu, error bars and the T(degC) secondary axis are all computed.
- Self-measures every exported file (pixels, pHYs DPI, PDF fonts/Type 3, SVG `<text>`/font sizes,
  border clipping) and audits text/marker/fit-line layout collisions at the real renderer geometry.
  It reports the measured pHYs value (599.9988 for a 600 DPI target) beside the requested DPI and
  states the integer pixels-per-metre and pixel-rounding arithmetic.
- Writes `status: insufficient_evidence` (exit 0, `--strict` exit 3) instead of fabricating a
  figure when the table cannot support an honest fit. Missing matplotlib yields the same status
  with error code `missing_render_engine`.
- Every `.py` named in `required_files` is mirrored automatically into the output directory under
  that exact neutral filename (no case literals, no release labels); `--no-script-copy` suppresses
  it. `result.json.artifacts` then lists all contract files in contract order with real byte sizes
  and SHA-256 digests; result.json records its own exact size and a self-hash note because a file
  cannot embed the digest of its final bytes.
- Recorded provenance is portable: `result.json` and the QA report use basenames or `/app/...`
  paths, never host directories, `/tmp` audit paths or arm/release labels.
- Error-bar stems and caps use a darker ink than the marker edge, so the hollow orange square's
  caps stay visible at 100% scale as well as zoomed.

## `export_audit.py` (preflight, pure Python 3 standard library)

Exits `0` by default with structured `errors` / `warnings` JSON; `--strict` exits `1` on hard
errors. It runs in an isolated interpreter (`python3 -I`) because it has no third-party imports.
Checks: magic bytes, PNG (`IHDR`/`pHYs`, RGB/RGBA, opacity, blank canvas, border clipping), TIFF
(IFD tags, compression, DPI, colour mode), PDF (`%PDF-`, `/MediaBox`, pages, embedded fonts,
Type 3, raster vs vector), SVG (`viewBox`, editable `<text>`, font floor, embedded `<image>`),
EPS, optional `sha256`, and native `result.json` contracts (plain-string or object
`sources`/`uncertainties`). Visual inspection at 100% size remains mandatory and is recorded in
`export_qa_report.md`.
