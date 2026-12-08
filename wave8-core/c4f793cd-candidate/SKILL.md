---
name: bio-experiment-sample-counts-errorbars
description: Summarize biological experiment measurements by true biological replicates (never pseudoreplicating technical replicates), overlay raw data points (n <= 30), label exact group n and explicit SD/SEM/95% CI/IQR error bars in both legend and caption, verify significance brackets against exact p-values, and deliver publication-grade editable SVG + >=300 DPI PNG figures.
---

# Biological Experiment Sample Counts & Error Bars (S04)

## START HERE — run the generator, then audit

The platform grades **actually generated artifacts**, not audit reports. For every case, first run the one-shot generator (it reads `/input/case.json`, honours `output_contract.required_files` / `required_fields`, and never leaves the output directory without a `result.json`):

```sh
python3 /skills/weekly-skill/scripts/generate_count_figure.py --case /input/case.json --output-dir /app/output
```

Collapses technical replicates by `(group, bio_id)`, computes exact N/mean/SD/SEM/95% CI and Welch/Holm p-values, renders figure.png/.svg/.pdf, and writes summary_stats.json, plot_spec.json and a contract-shaped result.json. Exit 3 + `status: insufficient_evidence` (no figure) when any group has < 2 biological replicates. Public example: `example/run_example.sh`.

Then run the three audit gates below with `--strict` on the written files; if a gate reports `errors`, fix the inputs or report `status: partial` — never edit outputs to silence a gate.


Operate directly on `/input/case.json`, `task.md`, `environment/resources.yaml`, and all raw data files under `/input`. Work in `/app/work` and deliver verified summary tables, publication-grade editable `.svg` + `>= 300 DPI` `.png` figures, and `/app/output/result.json`. Never mutate `/input`, never pseudoreplicate technical replicates, and never deliver prose in place of real computed statistics and rendered figures.

## Core Biological Replicate & Error-Bar Workflow

1. **Contract & Experimental-Unit Audit.** Read `case_id`, `output_contract`, and raw data paths under `/input`. Honor the native `output_contract` schema verbatim. Identify the true **biological replicate** unit (`N`: independent animals, donors, cell passages, cultures, or runs) versus **technical replicates** (`k`: repeated wells, qPCR triplicates, or fields per slide).
2. **Anti-Pseudoreplication Aggregation.** Whenever multiple technical rows share a `(group, bio_id)` key, collapse technical replicates to each biological unit's summary (mean or median) *before* computing group `N`, dispersion, or hypothesis tests. Report both biological `N` and technical `k` explicitly (e.g., `N = 6 mice, 3 wells/mouse`), and never silently drop rows or zero-fill `NA`/`BLQ` values.
3. **Exact Dispersion & Error-Bar Selection.** Recompute group `N`, mean, sample `SD` (`ddof=1`), `SEM` (`SD/sqrt(N)`), `95% CI` (using exact `t_{0.975, df=N-1} * SEM`, never hardcoded `1.96` for small `N`), median, and `IQR` (`Q1–Q3`) via `/skills/weekly-skill/scripts/bio_plot_render.py`:
   - Prefer `mean ± SD` for descriptive spread, `median + IQR` for skewed/log-scale or outlier-heavy readouts, and `95% CI` for mean precision.
   - Explicitly declare **both** center and error-bar metric (`mean ± SD`, `mean ± SEM`, `mean ± 95% CI`, or `median (IQR)`) in **both** the figure legend/annotation and the figure caption—never write unlabeled or vague "error" bars.
4. **Individual Raw Data Overlay & Exact `n` Disclosure.** Never hide small samples behind bar-only ("dynamite") plots:
   - For every group with biological `N <= 30`, overlay individual biological-replicate points (deterministic jitter/beeswarm; SuperPlot color/shape by batch when applicable). For `N < 5`, prefer dot/strip plots + mean/SD over boxplots.
   - Display exact biological sample size (`n = X`) for every group on the x-axis tick labels (or group header) **and** in the figure caption.
5. **Non-Truncated Bar Baseline & Statistical Brackets.** Bar charts encode magnitude by bar length and MUST start at `y = 0` (`y_min == 0`); if dynamic range is narrow around a high baseline, switch to a dot/strip plot, boxplot, or log10 axis instead of truncating bars. Compute exact two-sided p-values (Welch's `t`-test / Mann-Whitney U / ANOVA + Holm-Bonferroni or Tukey multiplicity adjustment for `>= 3` groups) and ensure every significance bracket (`ns`, `*`, `**`, `***`, `****`) matches its exact p-value without overlapping data or error bars.
6. **Colorblind-Safe Editable Vector & 300-DPI Export.** Render via `/skills/weekly-skill/scripts/bio_plot_render.py` (or Matplotlib with `rcParams["svg.fonttype"] = "none"`) using the **Okabe-Ito** palette (`#0072B2`, `#E69F00`, `#009E73`, `#D55E00`, `#CC79A7`, `#56B4E9`):
   - **Editable `.svg`**: true `<text>` nodes (`>= 10 pt`, single sans-serif family, zero overlaps), explicit `viewBox`, crisp capped error bars, and jittered raw points.
   - **`>= 300 DPI` `.png`**: crisp non-blank raster matching the SVG layout with unclipped margins, labels, and legend.
7. **Contract-Honest Delivery.** Write `/app/output/result.json` honoring all native `output_contract` fields (accepting `/input/...`, `/app/...`, or relative POSIX paths and plain-string or structured `sources`/`uncertainties`). Report `status` as `partial` or `insufficient_evidence` if raw replicates are missing or unidentifiable—never `completed` with unresolved blocking gaps.

## 3-Gate Non-Blocking Audit CLI (`/skills/weekly-skill/scripts/bio_plot_audit.py`)

Pure Python 3.9+ stdlib CLI (non-blocking by default: exits `0` with structured `errors`/`warnings` JSON; pass `--strict` in CI/tests to exit `1` on errors). Run at most **3 times per case**:

- **Gate 1 — Replicate Unit, Raw CSV Recomputation & P-Value Parity (`verify-stats`)**:
  ```sh
  python3 /skills/weekly-skill/scripts/bio_plot_audit.py verify-stats --raw-csv /input/data.csv --summary /app/work/summary_stats.json -o /app/work/stats_audit.json
  ```
  Recomputes biological `N`, `mean`, `SD`, `SEM`, `95% CI`, `median`, and `IQR` from raw CSV; flags pseudoreplication, arithmetic drift, silent zero-fills, and star vs p-value mismatches.
- **Gate 2 — Error-Bar Disclosure, Raw Dots, Non-Truncated Axis & SVG/PNG QA (`verify-figure`)**:
  ```sh
  python3 /skills/weekly-skill/scripts/bio_plot_audit.py verify-figure --spec /app/work/plot_spec.json --svg /app/output/figure.svg --png /app/output/figure.png -o /app/work/figure_audit.json
  ```
  Verifies explicit error-bar definitions in legend + caption, raw point overlay (`N <= 30`), exact group `n` labels, `y_min == 0` for bars, SVG `viewBox` / `<text>` `>= 10 pt` / zero overlaps, and PNG `>= 300 DPI`.
- **Gate 3 — Contract, Provenance & Honesty (`verify-result`)**:
  ```sh
  python3 /skills/weekly-skill/scripts/bio_plot_audit.py verify-result --result /app/output/result.json --base-dir /app/output -o /app/work/result_audit.json
  ```
  Validates `case_id`, native `output_contract` fields, `/input/...` & `/app/...` paths, plain-string or object `sources`/`uncertainties`, optional `sha256`, and the honesty gate.

## One-Command Generator (`scripts/generate_count_figure.py`)

`/skills/weekly-skill/scripts/generate_count_figure.py` wraps the same replicate-aware statistics in a single command that also emits a PDF and a contract-shaped `result.json`:

```sh
python3 /skills/weekly-skill/scripts/generate_count_figure.py \
  --case /input/case.json --raw-csv /input/data.csv \
  --output-dir /app/output --work-dir /app/work
```

- Reads group/value/`bio_id`/`tech_id` columns and `plot.error_metric` (`sd`, `sem`, `ci95`) from `case.json`; draws individual biological replicates, mean bars, explicitly defined error bars and exact `n` with Matplotlib (Okabe-Ito palette, `>= 10 pt` text, `>= 300 DPI`).
- Emits `figure.png`, `figure.pdf`, editable `figure.svg`, `result.json`, plus `summary_stats.json` and `plot_spec.json` for the three gates above. Raw points ship as native SVG `<circle>` nodes and text as real `<text>` nodes.
- Deterministic: identical inputs produce byte-identical outputs (fixed `SOURCE_DATE_EPOCH`, fixed SVG hash salt, no timestamps or absolute paths).
- Refuses to fabricate: if any group has `< 2` biological replicates, no valid values, or more than half its rows missing, it writes only `result.json` with `"status": "insufficient_evidence"`, prints the reason to stderr, and exits `3`.

## References & Synthetic Example

- Full replicate-aware plotting, statistics & CLI guide: [README.md](README.md)
- Pre-delivery S04 publication rubric scorecard: [references/scorecard.md](references/scorecard.md)
- Clearly synthetic text-only walkthrough: [example/README.md](example/README.md)

## Scope Boundaries

- Out of scope: pseudoreplicating technical wells as biological `N`, truncating bar-chart y-axes, hiding `N <= 30` raw points behind bar-only plots, mutating `/input`, or delivering prose instead of rendered figures.
- Package guarantee: pure UTF-8 text files (`.md`, `.py`, `.json`, `.txt`, `.csv`), zero `.svg`/`.xml`/`.png`/binaries/symlinks/`__pycache__` in `submission/`.
