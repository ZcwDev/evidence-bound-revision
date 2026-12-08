# Biological Experiment Sample Counts & Error Bars (S04)

Publication-grade skill and pure Python 3.9+ stdlib toolkit for summarizing biological measurements at the true experimental unit, plotting raw biological data alongside explicitly defined error bars, and auditing statistical & visual integrity.

## Architecture

- `SKILL.md` — Concise execution workflow and 3-gate non-blocking audit CLI instructions.
- `scripts/bio_plot_render.py` — Pure Python 3.9+ stdlib statistical summarizer + publication-grade SVG/PNG renderer (automatically collapses technical replicates by `bio_id`, computes exact `N`, mean, `SD` (`ddof=1`), `SEM`, exact Student-`t` `95% CI`, median, `IQR`, Welch's `t`-test + Holm-Bonferroni p-values, renders editable SVG with Okabe-Ito colors + jittered raw points + significance brackets, and exports `>= 300 DPI` PNG via Matplotlib when installed or a stdlib 300-DPI PNG fallback).
- `scripts/bio_plot_audit.py` — Pure Python 3.9+ stdlib 3-gate non-blocking audit CLI (`verify-stats`, `verify-figure`, `verify-result`). Exits `0` by default with structured `errors` and `warnings` JSON; pass `--strict` to exit `1` on errors.
- `scripts/generate_count_figure.py` — Deterministic one-command generator (Matplotlib + NumPy) that reads `case.json` + raw CSV and writes `figure.png` (`>= 300 DPI`), `figure.pdf`, editable `figure.svg`, contract-shaped `result.json`, `summary_stats.json`, and `plot_spec.json`. Native SVG `<circle>` raw points and `<text>` labels; byte-identical reruns; exits `3` with `status: insufficient_evidence` and no figure when a group has `< 2` biological replicates or too many missing values.
- `references/scorecard.md` — Pre-delivery publication checklist aligned with Nature/Cell/PLOS guidelines.
- `example/README.md` — Clearly synthetic text-only walkthrough demonstrating anti-pseudoreplication and exact error-bar verification.

## Quick Start

### 1. Summarize Raw Biological Data & Render Editable SVG + 300-DPI PNG

```sh
python3 /skills/weekly-skill/scripts/bio_plot_render.py \
  --raw-csv /input/experiment.csv \
  --group-col group \
  --value-col value \
  --bio-id-col animal_id \
  --plot-type bar \
  --error-metric sd \
  --y-label "Fluorescence Intensity (AU)" \
  --title "Drug Treatment Cytokine Response" \
  --svg /app/output/figure.svg \
  --png /app/output/figure.png \
  --summary-out /app/work/summary_stats.json \
  --spec-out /app/work/plot_spec.json
```

### 2. One-Command Generator: PNG + PDF + SVG + `result.json`

```sh
python3 /skills/weekly-skill/scripts/generate_count_figure.py \
  --case /input/case.json \
  --raw-csv /input/experiment.csv \
  --output-dir /app/output \
  --work-dir /app/work
```

Writes `figure.png` (`>= 300 DPI`), `figure.pdf`, editable `figure.svg`, `result.json`, `summary_stats.json`, and `plot_spec.json` in one deterministic pass. Exit `3` plus `status: insufficient_evidence` means a group had `< 2` biological replicates or too many missing values; no figure and no error bar are produced.

### 3. Run the 3-Gate Non-Blocking Audit CLI

```sh
python3 /skills/weekly-skill/scripts/bio_plot_audit.py verify-stats \
  --raw-csv /input/experiment.csv \
  --summary /app/work/summary_stats.json \
  -o /app/work/stats_audit.json

python3 /skills/weekly-skill/scripts/bio_plot_audit.py verify-figure \
  --spec /app/work/plot_spec.json \
  --svg /app/output/figure.svg \
  --png /app/output/figure.png \
  -o /app/work/figure_audit.json

python3 /skills/weekly-skill/scripts/bio_plot_audit.py verify-result \
  --result /app/output/result.json \
  --base-dir /app/output \
  -o /app/work/result_audit.json
```

## Key Statistical Definitions

- **Biological Replicate (`N`)**: Independent experimental unit (e.g., animal, patient, cell passage). Technical replicates (`k` wells/slides per biological unit) are collapsed to one summary value per `(group, bio_id)` before computing group statistics or p-values.
- **Sample SD**: $\sqrt{\frac{1}{N-1}\sum_{i=1}^N (x_i - \bar{x})^2}$ (`ddof=1`).
- **SEM**: $\mathrm{SD} / \sqrt{N}$.
- **95% CI**: $\bar{x} \pm t_{0.975, \, df=N-1} \cdot \mathrm{SEM}$ (exact Student's $t$ critical value, never hardcoded `1.96` for small biological `N`).
- **IQR**: $[Q_1, Q_3]$ (inclusive linear-interpolation quartiles) around the sample median.
- **Significance Stars**: `ns` ($p \ge 0.05$), `*` ($p < 0.05$), `**` ($p < 0.01$), `***` ($p < 0.001$), `****` ($p < 0.0001$).
