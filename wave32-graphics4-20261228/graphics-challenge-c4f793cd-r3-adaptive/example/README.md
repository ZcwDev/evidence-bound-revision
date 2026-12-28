# Synthetic Walkthrough (S04 — Biological Replicates & Error Bars)

> **Note**: All numbers below are **clearly synthetic** illustration data created solely to demonstrate anti-pseudoreplication aggregation and the 3-gate audit CLI.

## Synthetic Scenario: Nested Mouse Cytokine ELISA

Suppose `/input/elisa_raw.csv` contains 27 rows across 3 groups (`Control`, `LowDose`, `HighDose`):
- Each group has **3 independent mice** (`bio_id`: `M1..M3`, `M4..M6`, `M7..M9`), so true biological sample size is **`N = 3` per group**.
- Each mouse was assayed in **technical triplicate** (`tech_id`: `W1..W3`), producing `3 x 3 = 9` rows per group.

```csv
group,bio_id,tech_id,value
Control,M1,W1,10.2
Control,M1,W2,10.5
Control,M1,W3,9.9
Control,M2,W1,11.8
Control,M2,W2,12.1
Control,M2,W3,11.5
Control,M3,W1,9.4
Control,M3,W2,9.7
Control,M3,W3,9.5
```

### Wrong (Pseudoreplication) vs Right (Biological Unit)
- **Wrong**: Treating all 9 rows as `n = 9` inflates sample size 3-fold, shrinks `SEM` by `sqrt(3)`, and triggers `PSEUDOREPLICATION_DETECTED` in Gate 1 (`verify-stats`).
- **Right**: Collapse technical wells to mouse means first (`M1 = 10.20`, `M2 = 11.80`, `M3 = 9.53`), giving `N = 3`, `mean = 10.51`, `SD = 1.16` (`ddof=1`), `SEM = 0.67`, `95% CI = ±2.89` (using `t_{0.975, df=2} = 4.303`, NOT `1.96`).

## End-to-End Commands

```sh
python3 /skills/weekly-skill/scripts/bio_plot_render.py \
  --raw-csv /input/elisa_raw.csv \
  --group-col group --value-col value --bio-id-col bio_id \
  --plot-type bar --error-metric sd \
  --y-label "IL-6 Concentration (pg/mL)" \
  --title "Cytokine Response by Treatment (N=3 mice/group, 3 tech wells each)" \
  --svg /app/output/cytokine_fig.svg \
  --png /app/output/cytokine_fig.png \
  --summary-out /app/work/summary_stats.json \
  --spec-out /app/work/plot_spec.json

python3 /skills/weekly-skill/scripts/bio_plot_audit.py verify-stats \
  --raw-csv /input/elisa_raw.csv --summary /app/work/summary_stats.json -o /app/work/stats_audit.json

python3 /skills/weekly-skill/scripts/bio_plot_audit.py verify-figure \
  --spec /app/work/plot_spec.json --svg /app/output/cytokine_fig.svg --png /app/output/cytokine_fig.png -o /app/work/figure_audit.json

python3 /skills/weekly-skill/scripts/bio_plot_audit.py verify-result \
  --result /app/output/result.json --base-dir /app/output -o /app/work/result_audit.json
```
