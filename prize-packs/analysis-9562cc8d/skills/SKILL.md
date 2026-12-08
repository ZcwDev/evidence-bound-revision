---
name: scientific-data-visualization
description: Produce reproducible, publication-grade scientific figures from raw CSV/TSV or SQLite data, enforcing data-to-visual fidelity, formal hypothesis testing, zero-baseline/axis-clipping/LOD integrity, self-contained in-figure legends, distinct summary markers, CVD/grayscale redundant encoding, zero-hardcode CLI scripts, and 600 DPI journal-ready export.
---

# Scientific Data Visualization

Operate directly on `/input/case.json`, `task.md`, data dictionaries, and raw CSV/TSV or SQLite files under `/input`. Work in `/app/work` and save final figures, standalone plotting scripts, captions, and `/app/output/result.json` under `/app/output`. Never infer numbers from dataset names or labels, never fabricate or silently interpolate missing values, and always deliver real rendered figures plus reproducible code—never prose-only chart suggestions.

## Core Visualization Methodology

1. **Data Caliber, Zero/LOD & Anti-Fabrication.** Read `case_id`, native `output_contract`, data dictionary, units, and raw CSV/TSV or SQLite tables (read-only) before plotting. Record exact `n_total`, `n_valid`, `n_missing`, duplicates, Tukey outliers, and bimodality. Never silently zero-fill, impute, or drop rows; every plotted mean, median, SD/SEM/CI, count, or regression fit must match raw source values within floating-point tolerance. **Zero / below-LOD readings (`<= 0` in positive physical measurements)** MUST stay on a linear scale (never silently dropped on a log scale) and be documented in `uncertainties` as potential below-LOD vs. true-zero caveats.
2. **Chart-Type Selection & Formal Hypothesis Testing.** Match data structure and analytical goal explicitly and document why rejected types fail:
   - **Distribution & group comparison:** Strip/swarm + boxplot (`n <= 50`) or violin/boxplot + jitter (`n > 50`); avoid bar ("dynamite") plots that hide skewness, bimodality, or outliers. Use ranked horizontal dot/lollipop for `> 8` categories; forbid pie/donut charts for unordered comparisons or `> 5` slices. Pair group comparisons with formal hypothesis tests (**Kruskal–Wallis** omnibus + pairwise exact **Mann–Whitney U** with **Holm–Bonferroni** correction, or Welch's `t`-test when justified) plus exact **95% CIs**.
   - **Correlation, time series & composition:** Scatter + regression + 95% CI band (`n <= 200`; `alpha <= 0.4`, hexbin, or 2D KDE for `n > 200`); heatmaps with explicit colorbar range/units; line plots with shaded uncertainty bands for ordered time series (forbid grouped bars for `>= 5` timepoints); aligned 100% stacked bars for composition; forbid all 3D bar/pie charts.
3. **Scale, Lie-Factor & Axis-Clipping Integrity.** Prioritize aligned position and length over angle or area (`r ∝ sqrt(value)` for bubble area):
   - **Zero baseline & lie-factor audit:** Bar/column charts MUST start at `0` (quantify exact ratio distortion when auditing truncated baselines); any broken axis on non-bar plots must be explicitly marked and justified.
   - **Data-bound axis limits (zero clipping):** Verify `min(value, mean - err) >= y_min` and `max(value, mean + err) <= y_max`; flag exact clipping margins (e.g., `26.10 > 26.0`) and expand axis limits so no data point or error bar is clipped.
   - **Log scales & faceting:** Log scales strictly require all plotted values `> 0` (else keep linear, use symlog, or label `log10(x + c)` and disclose `c`). Avoid arbitrary dual y-axes and `> 8` categories in one panel; split into small multiples with shared axes.
4. **Self-Contained In-Figure Legends, Distinct Summary Markers & Captions.** Every figure MUST carry: axis titles with physical units (or `(dimensionless)`), colorbar range/units, exact per-group `n`, statistical test names with exact `p`-values / `R²`, and a self-contained caption. **The in-figure legend MUST explicitly define summary statistics and whisker/error-bar definitions** (e.g., `Whiskers: 1.5×IQR`, `Mean ± SD`, `95% CI`) rather than hiding them only in the caption. **Summary overlay markers** (e.g., `Mean ± SD`) MUST use a **distinct marker shape** not shared with any raw-data series.
5. **Colorblind-Safe, Grayscale Redundancy & Layout Hygiene.** Use Okabe-Ito (categorical `<= 8`), Viridis/Cividis (sequential), or ColorBrewer RdBu/PuOr (diverging); **forbid `jet`, `rainbow`, `hsv`, and unencoded red-green pairs**. Enforce **redundant encoding (color + distinct marker shape + distinct line style/hatching)** across multi-series plots for grayscale & CVD legibility. Maintain `>= 6–7 pt` font and `>= 0.5 pt` line width at native journal width (single-column `85–89 mm`, double-column `170–183 mm`), zero text/spine overlap, subtle/off gridlines, and top-left panel labels (`A`, `B`, `C`).
6. **Zero-Hardcode Dynamic Scripts, 600 DPI Export & Honest Degradation.** Export vector (`PDF`/`SVG`) and `>= 300 dpi` (`600 dpi` preferred for publication line art at native `183 mm` width) raster (`PNG`/`TIFF`) under `/app/output/`, setting `rcParams['pdf.fonttype'] = 42`, CJK fallbacks (`Noto Sans CJK SC`/`SimHei`/`DejaVu Sans`) with `axes.unicode_minus = False`, and a fixed random seed. Standalone `plot_*.py` MUST accept portable CLI `--input` / relative paths (zero hardcoded absolute machine paths) and compute ALL annotations and stats dynamically from raw data (zero hardcoded numeric callouts). Honor native `output_contract` in `/app/output/result.json`, save partial deliverables early, and downgrade `status` to `partial`/`insufficient_evidence` on blocking gaps.

## Zero-Dependency 3-Gate Audit CLI (`scripts/viz_audit.py`)

Installed path: `python3 /skills/weekly-skill/scripts/viz_audit.py <subcommand>` (Python 3.9+ stdlib only; supports `--csv` and `--sqlite <db> --table <table>`). Non-blocking by default (exits `0` with structured `errors`/`warnings` JSON; pass `--strict` to exit `1` on hard errors). Invoke at most **3 times per case** (once per gate).

- **Gate 1 — Profile raw CSV/SQLite, zero/LOD readings & recommend chart/encoding/scale guards:**
  ```sh
  python3 /skills/weekly-skill/scripts/viz_audit.py profile-data --csv /input/data.csv --group arm --goal comparison -o /app/work/data_profile.json
  ```
  (For SQLite inputs, replace `--csv /input/data.csv` with `--sqlite /input/data.sqlite --table <table>`.)
- **Gate 2 — Verify figure spec, raw fidelity, axis clipping, in-figure legend, marker/linestyle redundancy, dynamic script & export:**
  ```sh
  python3 /skills/weekly-skill/scripts/viz_audit.py verify-figure --spec /app/work/figure_spec.json --csv /input/data.csv --script /app/output/plot_fig1.py -o /app/work/figure_audit.json
  ```
- **Gate 3 — Contract-friendly audit of `/app/output/result.json` (honors native fields, optional `sha256`, zero/LOD uncertainty check, honest status):**
  ```sh
  python3 /skills/weekly-skill/scripts/viz_audit.py verify-result --result /app/output/result.json --csv /input/data.csv -o /app/work/result_audit.json
  ```

## References & Scope Boundaries

- CLI reference, journal export specs & palettes: [README.md](README.md)
- Pre-delivery rubric self-check scorecard: [references/scorecard.md](references/scorecard.md)
- Clearly synthetic end-to-end walkthrough (not a formal case): [example/README.md](example/README.md)
- Out of scope: experimental design, novel statistical method development, manuscript drafting, or artistic post-processing that alters data fidelity.
- Package guarantee: strictly UTF-8 text files, zero symlinks, zero external dependencies in `scripts/viz_audit.py`.
