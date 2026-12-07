---
name: scientific-data-visualization
description: Produce reproducible, publication-grade scientific figures from raw CSV/TSV or SQLite data, enforcing data-to-visual fidelity, chart-type selection, zero-baseline and log-scale integrity, explicit error-bar and statistical annotations, colorblind/grayscale-safe design, and journal-ready export.
---

# Scientific Data Visualization

Operate directly on `/input/case.json`, `task.md`, data dictionaries, and raw CSV/TSV or SQLite files under `/input`. Work in `/app/work` and save final figures, standalone plotting scripts, captions, and `/app/output/result.json` under `/app/output`. Never infer numbers from dataset names or labels, never fabricate or silently interpolate missing values, and always deliver real rendered figures plus reproducible code—never prose-only chart suggestions.

## Core Visualization Methodology

1. **Data Caliber & Anti-Fabrication.** Read `case_id`, native `output_contract`, data dictionary, units, and raw CSV/TSV or SQLite tables (read-only) before plotting. Record exact `n_total`, `n_valid`, `n_missing`, duplicates, Tukey outliers, and wide/long structure. Never silently zero-fill, impute, or drop rows; every plotted mean, median, SD/SEM/CI, count, or regression fit must match raw source values within floating-point tolerance.
2. **Chart-Type Selection & Anti-Patterns.** Match data structure and analytical goal explicitly and document why rejected types fail:
   - **Distribution:** Strip/swarm + boxplot (`n <= 50`) or violin/boxplot + jitter (`n > 50`); avoid bar ("dynamite") plots that hide skewness, bimodality, and outliers.
   - **Group comparison:** Grouped boxplot/violin/dot plot with explicit uncertainty, or ranked horizontal dot/lollipop for `> 8` categories; forbid pie/donut charts for unordered comparisons or `> 5` slices.
   - **Correlation & multivariate:** Scatter with regression + 95% CI band (`n <= 200`); for `n > 200`, prevent overplotting via `alpha <= 0.4`, hexbin, or 2D KDE contours; use heatmaps with explicit colorbar units/range for matrices.
   - **Time series & composition:** Line plots with shaded uncertainty bands for ordered time series (forbid grouped bars for `>= 5` timepoints); aligned 100% stacked bars for multi-group composition. Forbid all 3D bar/pie charts.
3. **Scale & Encoding Integrity.** Prioritize aligned position and length over angle or area (`r ∝ sqrt(value)` for bubble area):
   - **Zero baseline:** Bar/column charts MUST start at `0` (never truncate the value axis to exaggerate differences); any broken axis on non-bar plots must be explicitly marked and justified.
   - **Log scales:** Strictly require all plotted values `> 0`; if zeros or negatives exist, never silently drop or add undocumented offsets—use linear, symlog, or explicitly label `log10(x + c)` and disclose `c`.
   - **Faceting over clutter:** Avoid arbitrary dual y-axes with unrelated scales and avoid cramming `> 8` categories into one color legend; split into small multiples with shared axes.
4. **Annotations & Self-Contained Captions.** Every figure MUST carry: axis titles with physical units (or `(dimensionless)`), complete legend and colorbar range/units, **explicit error-bar definitions** (`SD`, `SEM`, `95% CI`, or `IQR`—unlabeled error bars are forbidden), exact per-group sample sizes `n`, statistical test names with exact `p`-values / `R²` and significance thresholds, and a self-contained caption readable without the main text.
5. **Colorblind-Safe, Grayscale-Readable & Layout Hygiene.** Use Okabe-Ito (categorical `<= 8`), Viridis/Cividis (sequential), or ColorBrewer RdBu/PuOr (diverging); **forbid `jet`, `rainbow`, `hsv`, and unencoded red-green pairs**. Pair color with redundant marker shapes, line styles, or hatching for grayscale printing. Maintain `>= 6–7 pt` readable font and `>= 0.5 pt` line width at final journal width (single-column `85–89 mm`, double-column `170–183 mm`), subtle/off gridlines, clear whitespace, and top-left panel labels (`A`, `B`, `C`) on multi-panel figures.
6. **Publication Export, Reproducibility & Honest Degradation.** Export vector (`PDF`/`SVG`) and/or `>= 300 dpi` raster (`PNG`/`TIFF`) previews under `/app/output/`, setting `rcParams['pdf.fonttype'] = 42` (TrueType embedding), CJK font fallbacks (`Noto Sans CJK SC`/`SimHei`/`DejaVu Sans`) with `axes.unicode_minus = False`, and a fixed random seed in standalone `plot_*.py`. Honor the native `output_contract` in `/app/output/result.json`, save partial deliverables early, and downgrade `status` to `partial` or `insufficient_evidence` (never `completed`) if blocking data gaps, malformed inputs, or export failures occur.

## Zero-Dependency 3-Gate Audit CLI (`scripts/viz_audit.py`)

Installed path: `python3 /skills/weekly-skill/scripts/viz_audit.py <subcommand>` (Python 3.9+ stdlib only; supports `--csv` and `--sqlite <db> --table <table>`). Non-blocking by default (exits `0` with structured `errors`/`warnings` JSON; pass `--strict` to exit `1` on hard errors). Invoke at most **3 times per case** (once per gate).

- **Gate 1 — Profile raw CSV/SQLite & recommend chart/encoding/scale guards:**
  ```sh
  python3 /skills/weekly-skill/scripts/viz_audit.py profile-data --csv /input/data.csv --group arm --goal comparison -o /app/work/data_profile.json
  ```
  (For SQLite inputs, replace `--csv /input/data.csv` with `--sqlite /input/data.sqlite --table <table>`.)
- **Gate 2 — Verify figure spec, raw-data fidelity, encodings, error bars, palette, script & export:**
  ```sh
  python3 /skills/weekly-skill/scripts/viz_audit.py verify-figure --spec /app/work/figure_spec.json --csv /input/data.csv --script /app/output/plot_fig1.py -o /app/work/figure_audit.json
  ```
- **Gate 3 — Contract-friendly audit of `/app/output/result.json` (accepts `/input/...`, `/app/...`, plain-string or object `sources`/`uncertainties`, optional `sha256`):**
  ```sh
  python3 /skills/weekly-skill/scripts/viz_audit.py verify-result --result /app/output/result.json -o /app/work/result_audit.json
  ```

## References & Scope Boundaries

- CLI reference, journal export specs & palettes: [README.md](README.md)
- Pre-delivery rubric self-check scorecard: [references/scorecard.md](references/scorecard.md)
- Clearly synthetic end-to-end walkthrough (not a formal case): [example/README.md](example/README.md)
- Out of scope: experimental design, novel statistical method development, manuscript drafting, or artistic post-processing that alters data fidelity.
- Package guarantee: strictly UTF-8 text files, zero symlinks, zero external dependencies in `scripts/viz_audit.py`.
