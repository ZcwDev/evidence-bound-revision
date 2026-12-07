# Scientific Figure Export & Preflight Audit

Entry point: `SKILL.md`. Journal presets: `references/journal_specs.json`.

## Preflight Audit CLI (`scripts/export_audit.py`)

Pure Python 3.9+ stdlib (zero third-party dependencies). Exits `0` by default with structured `errors` and `warnings` JSON; pass `--strict` to exit `1` when hard errors are detected.

```bash
# Audit individual exported figures with a minimum DPI and journal preset
python3 /skills/weekly-skill/scripts/export_audit.py /app/output/fig1.png /app/output/fig1.pdf \
  --journal nature --column single --min-dpi 300 --output /tmp/export_audit.json

# Audit a spec manifest and/or case result.json
python3 /skills/weekly-skill/scripts/export_audit.py \
  --spec /tmp/spec.json --result /app/output/result.json --output /tmp/export_audit.json
```

### Example `spec.json`
```json
[
  {
    "path": "/app/output/fig1.pdf",
    "format": "PDF",
    "pages": 1,
    "size_mm": [89.0, 65.0],
    "embedded_fonts": true,
    "pdf_raster": "forbid"
  },
  {
    "path": "/app/output/fig1.tiff",
    "format": "TIFF",
    "pixels": [1051, 768],
    "dpi": [300, 300],
    "mode": "RGB",
    "opaque": true
  },
  {
    "path": "/app/output/fig1.svg",
    "format": "SVG",
    "editable_text": true,
    "forbid_raster": true
  }
]
```

Automated checks cover file integrity, magic bytes, PNG (`IHDR`/`pHYs` DPI, opacity, blank canvas, border clipping), TIFF (IFD tags, compression, DPI, color mode), PDF (`%PDF-`, `/MediaBox`, page count, embedded fonts, vector vs raster composition), SVG (`viewBox`, `<text>` editability, font sizes, embedded `<image>`), EPS, and optional `sha256` verification. Visual inspection at 100% target size remains required before final acceptance.
