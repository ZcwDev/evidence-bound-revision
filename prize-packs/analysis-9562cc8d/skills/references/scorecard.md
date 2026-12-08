# Pre-Delivery Rubric Self-Check Scorecard

Aligned with `analysis/challenge-9562cc8d` ("科研数据可视化" / Scientific Data Visualization) evaluation dimensions.

## 1. Actual Effect (40 pts)
- **Task Completion (15 pts):** Delivered actual rendered figure artifact(s) (`PDF`/`SVG` and/or `>= 300 dpi` `PNG`), standalone reproducible plotting script (`plot_*.py`), and self-contained caption — never prose-only recommendations.
- **Result Correctness (15 pts):** Every plotted value (`n`, `mean`, `median`, `sd`/`sem`/`ci`, regression slope/`R²`), axis scale, unit, legend mapping, error-bar meaning, significance marker, and colorbar range matches raw CSV/TSV or SQLite data with zero fabrication or silent zero-fill.
- **Completeness (5 pts):** All required chart elements present: axis labels + units, ticks, self-contained in-figure legend (explicit whisker `1.5×IQR` & error-bar `Mean ± SD`/`95% CI` definitions), distinct summary overlay markers, statistical test (Kruskal–Wallis / Mann–Whitney U + Holm–Bonferroni) + `p`/effect size, colorbar range (if applicable), panel labels (`A`, `B`, ...), caption, and verified 183 mm / 600 DPI export.
- **Verifiability (5 pts):** Independent reviewer can re-run zero-hardcode portable CLI `plot_*.py --input ...` from raw `/input` data with fixed seed and reproduce identical numbers and figures.

## 2. Usage Gain (25 pts)
- **Quality Gain (15 pts):** Eliminates common baseline errors: truncated bar baselines, exact axis clipping (`mean + err > y_max`), unlabeled error bars or legend-omitted whiskers, summary-vs-raw marker collisions, solid-only multi-series lines, rainbow/jet colormaps, pie-chart misuse, log-scale `<= 0` crashes/silent drops, undocumented below-LOD zeros, missing units, and hardcoded numeric annotations.
- **Efficiency Gain (5 pts):** `profile-data` + `verify-figure` + `verify-result` catch data/encoding/export errors before final delivery in at most 3 CLI calls.
- **Verifiable Gain (5 pts):** Structured audit JSON records exact checks passed and any residual warnings/uncertainties.

## 3. Innovation & Methodological Rigor (15 pts)
- **Chart Selection & Encoding Guards:** Explicit recommendation + rejection rationale tailored to data cardinality, sample size, and scale span.
- **Automated Fidelity & Hygiene Verification:** Raw-data recomputation against figure spec plus static plotting-script checks (`cmap`, `dpi`, `pdf.fonttype`, `unicode_minus`, random seed).
- **Accessibility & Print Readiness:** Okabe-Ito / Viridis / Cividis / ColorBrewer palettes paired with grayscale-safe redundant markers/line styles and journal column widths.

## 4. Reliability & Edge-Case Handling (10 pts)
- **Multi-Format Robustness:** Handles CSV/TSV (wide & long, BOM, ragged rows, Chinese column names, datetime, mixed types) and read-only SQLite databases.
- **Honest Degradation:** Explicitly logs missing values, outliers, duplicates, small `n`, excessive categories, or font/export limits in `uncertainties` and downgrades `status` to `partial` or `insufficient_evidence` when blocking issues occur.

## 5. Ecosystem & Reusability (10 pts)
- Pure UTF-8 text package, zero symlinks, zero external dependencies in `scripts/viz_audit.py`.
- Complete documentation (`SKILL.md`, `README.md`, `references/scorecard.md`, and clearly marked synthetic walkthrough in `example/`).
