---
name: scientific-figure-export-audit
description: Export publication-grade scientific figures to exact physical dimensions, DPI, color modes, and editable vector/lossless raster formats, then run deterministic preflight and visual verification without altering scientific content.
---

# Scientific Figure Export & Preflight Audit

Follow the case input and `output_contract` verbatim: case-specified filenames, dimensions, units, DPI, color mode, background, fonts, and editability rules always override journal defaults.

## 1. Contract Extraction & Content-Preservation Lock
- Parse the runtime task and case JSON into an explicit spec checklist: output paths, formats, physical size (`mm`/`in`/`pt`), pixel dimensions, DPI, page count, color mode, opacity, font/editability rules, and `result.json` fields.
- If units or sizing conventions are ambiguous, document the exact ambiguity and provisional interpretation rather than guessing silently.
- Hash input source files before editing. Preserve scientific content verbatim: data values, normalization, axis ranges/transforms, labels/units, series styles, annotations, error bars, and panel order.
- When editable source code or vector art is absent, preserve native raster resolution and report editability limits explicitly; never wrap a low-DPI bitmap inside a PDF and claim it is vector.

## 2. Journal-Compliant Export Standards (Defaults When Unspecified)
| Journal / Preset | Single-Col | Double-Col | Max Height | Halftone DPI | Line/Combo DPI | Preferred Formats |
|---|---|---|---|---|---|---|
| Nature / Science | `89` / `55 mm` | `183` / `175 mm` | `247` / `230 mm` | `>= 300` | `>= 600–1200` | PDF, EPS, SVG, TIFF/PNG |
| Cell / IEEE / Generic | `85` / `88.9 mm` | `174` / `181.9 mm` | `225–240 mm` | `>= 300` | `>= 600` | PDF, EPS, SVG, TIFF/PNG |

- Consult `/skills/weekly-skill/references/journal_specs.json` for full presets (`mm`/`in`/`pt`).
- **Pixels & metadata**: compute exact pixels as `physical_inches * DPI`; write explicit resolution metadata (`pHYs` for PNG; `XResolution`/`YResolution`/`ResolutionUnit` for TIFF).
- **Lossless compression**: use `PNG` or LZW/Deflate-compressed `TIFF` (`compression="tiff_lzw"` or `"tiff_adobe_deflate"`); never use lossy `JPEG` for plots, text, or line art unless explicitly mandated.
- **File size & naming**: keep figures within journal limits (typically `<= 10 MB`) and use clean ASCII filenames (`fig1_panel_a.pdf`, no spaces).

## 3. Canvas Geometry, Typography, Color & Vector Editability
- **Exact canvas & zero clipping**: set explicit `figsize=(w_in, h_in)` and margins (`subplots_adjust` / `constrained_layout`); disable `bbox_inches="tight"` when exact physical canvas size is required, because auto-cropping silently alters final dimensions. Check all four edges for clipped labels, ticks, legends, or colorbars.
- **Vector editability & fonts**: set `matplotlib.rcParams.update({"pdf.fonttype": 42, "ps.fonttype": 42, "svg.fonttype": "none"})` so text exports as selectable, editable glyphs with embedded TrueType fonts (never `Type 3` bitmap fonts; outline text only when allowed). Use sans-serif (`Arial`/`Helvetica`/`DejaVu Sans`) at `>= 8–10 pt` (`>= 6–7 pt` floor for dense sub-labels) and strokes `>= 0.5 pt`.
- **Color mode & background**: export `RGB` (sRGB) for digital/standard journals and `CMYK` only when print-mandated (flag out-of-gamut neon colors). Enforce an opaque white background (`facecolor="white"`, `transparent=False`, RGB without unintended alpha) unless transparency is explicitly requested.
- **Multi-format parity & discernibility**: regenerate all required variants (`PDF`/`SVG`/`PNG`/`TIFF`) from the same source and layout. When individual observations must remain discernible, retain source row IDs, inspect physical mark spacing and panel boundaries, use an allowed labeled inset if dense, and report exact coincident coordinates without altering values or statistical denominators.

## 4. Deterministic Preflight Audit & Visual Verification
- Run the pure-stdlib preflight auditor on exported files, manifests, or `result.json` (non-blocking by default — exits `0` with structured `errors`/`warnings`; add `--strict` to exit `1` on errors):
  ```bash
  python3 /skills/weekly-skill/scripts/export_audit.py /app/output/fig1.png /app/output/fig1.pdf --min-dpi 300 --output /tmp/export_audit.json
  python3 /skills/weekly-skill/scripts/export_audit.py --spec /tmp/spec.json --result /app/output/result.json --output /tmp/export_audit.json
  ```
- Verify every mechanical invariant:
  - **Magic bytes & integrity**: confirm true file headers (catch misnamed formats, 0-byte or truncated files).
  - **PNG / TIFF**: verify `IHDR`/`pHYs` DPI or IFD resolution tags, pixel & physical mm/in size, lossless compression, color mode, opacity/alpha, blank-canvas detection, and border-clipping check.
  - **PDF / EPS**: verify `%PDF-`/`%%EOF`, page count, `/MediaBox` physical pt/mm size, embedded fonts (no `Type 3`), and vector-vs-raster composition (`pdf_raster: "forbid"` or `min_effective_ppi`).
  - **SVG**: verify well-formed XML, `viewBox` vs physical size, editable `<text>` vs outlined `<path>`, font sizes (`>= 8 pt` target, `< 6 pt` flag), and embedded raster `<image>` tags.
- Perform visual QA at 100% target size on rendered PDF (`pdftoppm -png -r 300`) and raster outputs: inspect text legibility, symbol overlap, margins, legends, colors, line joins, scale bars, and all four edges. Repair confirmed issues in source, re-export all variants, and re-audit.

## 5. Delivery & Output Contract Discipline
- Deliver actual generated figure files and `result.json` in the case output directory (keep scratch artifacts in `/tmp`).
- Honor the case's native `output_contract` verbatim (exact keys, types, `/input/...` or `/app/...` paths, string or object `sources`/`uncertainties`, optional `sha256`).
- Report mechanical checks separately from visual checks; never claim an unchecked or failed criterion passed.
