# Scientific Data Visualization Skill

Reproducible, publication-grade scientific data visualization workflow and zero-dependency audit CLI (`scripts/viz_audit.py`) for converting raw CSV/TSV or SQLite datasets into journal-ready figures with verified data-to-visual fidelity.

## Scope & Design Principles

- **In Scope:** Data caliber inspection (including zero/below-LOD reading guards), chart-type selection with formal nonparametric/parametric hypothesis testing (Kruskal–Wallis, Mann–Whitney U with Holm–Bonferroni, Welch's `t`, 95% CIs), visual encoding & scale integrity (zero baseline, lie-factor audit, data-bound axis-clipping checks, log-scale `> 0`, faceting, overplotting mitigation), self-contained in-figure legends (explicit whisker & error-bar definitions), distinct summary overlay markers, colorblind-safe & grayscale-redundant palettes/markers/line styles, journal-width publication export (vector PDF/SVG and `>= 300–600 dpi` PNG/TIFF at native `89 mm`/`183 mm` width), and zero-hardcode portable CLI plotting scripts.
- **Out of Scope:** Experimental design, novel statistical method creation, full manuscript drafting, or artistic post-processing that distorts underlying measurements.

## Chart-Type Selection Matrix

| Analytical Goal | Data Structure | Recommended Chart | Anti-Patterns to Avoid |
|---|---|---|---|
| Distribution | 1 continuous (`n <= 50`) | Strip/swarm + boxplot | Bar ("dynamite") plots hiding skewness/outliers |
| Distribution | 1 continuous (`n > 50`) | Violin/boxplot + jittered points | Bar plots with mean ± SEM only |
| Group comparison | Continuous × categorical (`<= 8` groups) | Grouped box/violin/dot + explicit CI/SD | Pie/donut charts; truncated-axis bars |
| Group comparison | Continuous × categorical (`> 8` groups) | Ranked horizontal dot/lollipop or small multiples | Crowded 12-color single-panel legend |
| Correlation | 2 continuous (`n <= 200`) | Scatter + OLS/LOESS + 95% CI band | Unlabeled trend lines without `r`/`R²` & `p` |
| Correlation | 2 continuous (`n > 200`) | Scatter (`alpha <= 0.4`), hexbin, or 2D KDE | Opaque `alpha = 1.0` overplotted scatter |
| Time-series trend | Ordered datetime × continuous | Line plot + shaded SD/CI ribbon | Grouped bar chart for `>= 5` timepoints |
| Composition | Parts-of-whole across groups | 100% stacked bar / Marimekko | Pie chart with `> 5` slices or negative values |
| Matrix / Multivariate | 2D grid / correlation matrix | Heatmap with perceptually uniform colorbar & units | Rainbow/jet colormap; 3D surface bars |

## Colorblind-Safe & Grayscale Palettes

- **Categorical (`<= 8` classes, Okabe-Ito):** `#E69F00`, `#56B4E9`, `#009E73`, `#F0E442`, `#0072B2`, `#D55E00`, `#CC79A7`, `#000000`.
- **Sequential (continuous):** `viridis`, `cividis`, `plasma`, `magma` (perceptually uniform and monotonic in grayscale).
- **Diverging (centered at 0 or reference):** ColorBrewer `RdBu`, `PuOr`, `BrBG`.
- **Forbidden:** `jet`, `rainbow`, `hsv`, `gist_rainbow`, `spectral`, and unencoded red-green pairs without distinct marker shapes or line styles.

## Publication Export Specifications

| Parameter | Single-Column | Double-Column | Requirement |
|---|---|---|---|
| Width (Nature/Science/Cell) | `85–89 mm` (`3.35–3.5 in`) | `170–183 mm` (`6.7–7.2 in`) | Match canvas size directly; never shrink oversized plots |
| Raster resolution | `>= 300 dpi` (`>= 600 dpi` line art) | `>= 300 dpi` (`>= 600 dpi` line art) | Prefer vector `PDF`/`SVG` + `PNG` preview |
| Typography | `>= 6–7 pt` final size | `>= 6–7 pt` final size | `pdf.fonttype = 42`; CJK fallback + `axes.unicode_minus = False` |
| Line width | `>= 0.5 pt` | `>= 0.5 pt` | Avoid hairline strokes that vanish in print |

## Zero-Dependency CLI (`scripts/viz_audit.py`)

Requires Python 3.9+ standard library only (zero external packages). Installed path in Harbor: `/skills/weekly-skill/scripts/viz_audit.py`.

**Exit-code contract:**
- Default mode: exits `0` with structured JSON (`ok`, `errors`, `warnings`, diagnostics) so audit findings never block honest `result.json` delivery.
- Strict mode (`--strict`): exits `1` when one or more hard errors are present.

### 1. `profile-data`
```sh
python3 /skills/weekly-skill/scripts/viz_audit.py profile-data \
  --csv /input/data.csv --group treatment --goal comparison -o /app/work/data_profile.json
```
Supports `--sqlite /input/data.sqlite --table <table>` in place of `--csv`. Profiles missingness, sentinels, duplicates, Tukey outliers, non-positive values (log-scale guard), CJK headers/values, and recommends chart types and palettes.

### 2. `verify-figure`
```sh
python3 /skills/weekly-skill/scripts/viz_audit.py verify-figure \
  --spec /app/work/figure_spec.json --csv /input/data.csv \
  --script /app/output/plot_fig1.py -o /app/work/figure_audit.json
```
Checks raw-vs-plotted numerical fidelity (`n`, `mean`, `median`, `sd`, `sem`, `min`, `max`), zero baseline on bar charts, exact upper/lower data-bound axis clipping (e.g., `mean + error_bar > y_max`), log-scale `<= 0` & linear-scale LOD caveats, pie-chart/time-series/3D misuse, explicit error-bar & in-figure legend whisker definitions, summary-vs-raw marker collisions, colorblind/grayscale line-style & marker redundancy, axis units, export DPI/artifact existence, and zero-hardcode dynamic CLI plotting script hygiene.

### 3. `verify-result`
```sh
python3 /skills/weekly-skill/scripts/viz_audit.py verify-result \
  --result /app/output/result.json --csv /input/data.csv -o /app/work/result_audit.json
```
Honors native `output_contract` verbatim; accepts `/input/...`, `/app/...`, and relative paths; accepts plain-string or object `sources[]` and `uncertainties[]`; verifies optional `sha256` digests when present; verifies zero/below-LOD readings in positive physical data are documented in `uncertainties`; and enforces honest status downgrade when blocking uncertainties exist.
