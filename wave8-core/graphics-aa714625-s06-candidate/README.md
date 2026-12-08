# Scientific Figure Export & File Check

Entry point: `SKILL.md`. Journal presets: `references/journal_specs.json`.

## S06 journal requirements and existing plot

```bash
python3 scripts/export_artwork.py requirements.json provided_plot.py output/
```

The plotting module exposes `make_figure()` and returns a Matplotlib `Figure`. Run code
supplied with the task in its assigned environment. Relative data paths resolve from the
module's directory. `file_name` is a basename with a TIFF/PDF/EPS suffix. Supported
requirements include `format`, `size_mm` or `width_mm` and `height_mm`, `dpi`, `min_dpi`,
`color_mode`, TIFF `compression`, `transparent`, `embed_fonts`, `allow_type3_fonts`,
`preserve_vector`, `font_family`, `min_font_size_pt`, `min_line_width_pt` and file size caps
in bytes, KiB or MiB. Unknown technical keys are recorded as unchecked and fail the report.

- **TIFF.** Matplotlib renders at target DPI, then Pillow encodes the requested supported
  color mode and compression. TIFF is reopened to decode pixels and read its size, DPI
  and attributes. Rasterized text and strokes do not expose reliable point measurements.
  CMYK conversion uses Pillow's channel conversion. A specified ICC profile needs its own
  conversion and verification.
- **PDF and EPS.** The exporter keeps native Matplotlib paths and uses embedded TrueType
  where supported. PyMuPDF reads PDF structures and renders the page. For EPS, Ghostscript
  must be on PATH, DSC supplies dimensions, and Ghostscript interprets EPS into a PDF for
  geometry and render inspection. Embedded font evidence is checked with both the EPS
  font resources and that interpretation. EPS cannot preserve partial alpha. Vector pages
  do not have a single page-wide DPI. Vector colors are inspected and reported without
  automatic press-profile conversion. PDF with partial transparency on an opaque canvas
  is measured as opaque canvas. Validate any stricter transparency rule separately.
- **Reports.** `preflight.json` records each check and `all_pass`. `result.json` lists
  the local outcome, relative file paths and SHA-256. When supplied separately, apply the
  platform case's exact `output_contract` fields to that result and recheck the referenced
  files. Exit 0 means the configured local checks passed. All other outcomes exit 1.
  Reopen the output visually. Automatic canvas bounds and glyph warnings cannot establish
  perfect typography or third-party compatibility.

## Separate Arrhenius demonstration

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
