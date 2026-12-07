# Synthetic End-to-End Walkthrough (Illustrative Only)

> **Disclaimer:** All files in `example/` are synthetic toy data created solely to illustrate the CLI interface and audit workflow. They are **not** formal evaluation cases or prepared benchmark answers.

## Files

- `synthetic_experiment.csv` — Toy 2-arm dataset (`Control` `n=5`, `Treated` `n=5` valid + 1 `NA` row).
- `synthetic_figure_spec.json` — Figure manifest declaring chart type, Okabe-Ito palette, explicit `SD` error bars, units (`MPa`), exact raw summary values, and 300 dpi PDF export.
- `synthetic_plot.py` — Reproducible Matplotlib script with `pdf.fonttype = 42`, `axes.unicode_minus = False`, fixed seed (`42`), and grayscale-redundant markers.
- `synthetic_result.json` — Example `result.json` demonstrating contract-friendly `sources` and `uncertainties`.

## Commands

```sh
python3 /skills/weekly-skill/scripts/viz_audit.py profile-data \
  --csv example/synthetic_experiment.csv --group arm --goal comparison

python3 /skills/weekly-skill/scripts/viz_audit.py verify-figure \
  --spec example/synthetic_figure_spec.json \
  --csv example/synthetic_experiment.csv \
  --script example/synthetic_plot.py

python3 /skills/weekly-skill/scripts/viz_audit.py verify-result \
  --result example/synthetic_result.json
```
