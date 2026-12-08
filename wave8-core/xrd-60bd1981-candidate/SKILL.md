---
name: xrd-pattern-audit-repair
description: Self-audit and repair X-ray diffraction (XRD) figures to publication quality with nonlinear multi-peak Lorentzian/Pseudo-Voigt fitting, Bragg d & Scherrer D with caveats, dual height/area phase wt%, line-level draft defect audit, 600 DPI PNG + editable SVG, and lightweight QA.
---

# Scientific Plotting: XRD Figure Self-Audit & Publication Repair

## START HERE — run the generator, then audit

The platform grades **actually generated artifacts**, not audit reports. For every case, first run the one-shot generator (it reads `/input/case.json`, honours `output_contract.required_files` / `required_fields`, and never leaves the output directory without a `result.json`):

```sh
python3 /skills/weekly-skill/scripts/generate_xrd_figure.py --input /input/scan.csv --cards /input/reference_cards.json --case /input/case.json --draft /input/draft_plot_broken.py --output-dir /app/output
```

Detects peaks (6-sigma prominence), assigns them to reference cards (hkl written as `101` or `(101)`, phase names in any case), fits a global pseudo-Voigt profile, computes Scherrer size and Spurr-Myers phase fractions, audits the draft script line by line, and writes figure.png/.svg/.pdf + fit_metrics.json + peak_table.csv + result.json. Output file names follow `output_contract.required_files`. Public example: `example/run_example.sh`.

Then run the three audit gates below with `--strict` on the written files; if a gate reports `errors`, fix the inputs or report `status: partial` — never edit outputs to silence a gate.


Operate directly on raw XRD scans (`.csv`, `.xy`, `.txt`, `.dat`, `.asc`), draft plotting scripts, and any `/input/case.json` or `task.md`. Deliver actual repaired `600 DPI` `.png` + editable `.svg` figures, a reproducible `plot_xrd_fixed.py`, quantitative fitting tables, and line-level audit reports without mutating inputs or fabricating/shifting peaks.

## Core Scientific Fitting & Visual Craft Workflow

1. **Line-Level Draft Defect Audit.** Inspect any input draft script line-by-line and produce a line-numbered defect table (catching peak-interior label/legend overlaps, hardcoded paths, missing/misaligned PDF stick panels, mislabeled impurities, inverted axes, low DPI, non-editable SVG) mapped 1-to-1 to concrete fixes.
2. **Nonlinear Multi-Peak Profile Fitting.** Fit experimental patterns with a global multi-peak Lorentzian or Pseudo-Voigt + smooth polynomial background model via `scipy.optimize.curve_fit` (honestly fall back to discrete apex + local baseline only if `scipy` is unavailable) so `2θ`, net height, integrated area, `FWHM`, Bragg `d = λ / (2 sin θ)`, and Scherrer `D = K λ / (β cos θ)` avoid grid-quantization and tail-overlap bias. Report fit RMSE, dual height- and area-based phase fractions (e.g., Spurr–Myers 1957 for Anatase/Rutile), `K = 0.89 vs 0.90`, and instrumental-broadening (`β_instr`) caveats.
3. **Publication Typography & Axes.** Use proper subscripts and symbols (`TiO₂`, `Cu Kα₁`, italic `2θ`, `I/I₀`, en-dashes `–`), a phase-explicit title naming major + minor/impurity phases, and explicit radiation/wavelength disclosure (`Cu Kα₁, λ = 1.54056 Å`, `Cu Kα, λ = 1.5406 Å`, `Mo Kα`, etc.). Use `5°` major + `1°` minor `2θ` ticks for typical `10–80°` scans, `Intensity (a.u.)` y-axis, and deterministic non-overlapping stacked offsets with hidden numeric y-ticks when stacking multiple scans.
4. **Aligned PDF Sticks, Phase Markers & Summary Inset.** Place PDF/ICDD/JCPDS reference patterns in bottom `sharex=True` panels scaled to `I/I₀` (0–100%) with card IDs and subtle `(hkl)` stick labels. Use phase-coded markers (`♦`, `▲`, `*`, `●`) matching BOTH top legend and bottom stick panels, collision-free `(hkl)` peak labels, and a clean non-overlapping quantitative summary inset box (radiation, Scherrer `D`, phase wt%).
5. **Reproducible CLI Script & Publication Export.** Author `plot_xrd_fixed.py` with clean `argparse` CLI defaults resolving relative to input/script directories (never hardcoded absolute output dirs). Export `600 DPI` `.png` and editable-font `.svg` (`rcParams["svg.fonttype"] = "none"`, explicit `viewBox`, font floor `>= 8.5 pt` secondary / `>= 10 pt` primary, zero `<text>` overlaps).

## End-to-End Generator (`generate_xrd_figure.py`)

When the case supplies a raw scan and reference cards, the bundled generator runs the whole path in one command: 6σ-prominence peak screening, card assignment, global multi-peak Pseudo-Voigt + quadratic-background fitting, Bragg `d` / Scherrer `D` / dual Spurr–Myers fractions, a 600 DPI PNG + editable SVG, `result.json`, and a standalone `plot_xrd_fixed.py`.

```sh
python3 /skills/weekly-skill/scripts/generate_xrd_figure.py \
  --input /input/scan.csv --cards /input/reference_cards.json \
  --draft /input/draft_plot.py --output-dir /app/output --work-dir /app/work
```

It exits `0` with `status=completed`, or exits `3` with `status=insufficient_evidence` and no figure when fewer than 2 credible peaks pass the screen, the global fit fails, or no Anatase `(101)` / Rutile `(110)` anchor is found. It never fabricates or moves peaks onto card positions.

## Lightweight Final QA & Helper CLI (Craft Over Ceremony)

Invest primary effort in scientific fitting and visual craft; run the stdlib CLI as a lightweight final QA check (non-blocking exit `0` by default with `errors`/`warnings` JSON; pass `--strict` to exit `1` on errors):

- **Final Figure QA (runs directly on `plot_xrd_fixed.py` SVG/PNG — no manifest ceremony required)**:
  ```sh
  python3 /skills/weekly-skill/scripts/xrd_audit.py verify-figure --svg <fig.svg> --png <fig.png>
  ```
  Verifies editable `<text>`, font floor (`>= 8.5 pt`), zero `<text>` overlaps, `viewBox`, and `>= 300 DPI` (target `600 DPI`) non-blank unclipped PNG; add `--spec <manifest.json>` when auditing stacked offsets, PDF sticks, and `(hkl)` syntax.
- **Optional Raw Peak Parity & Bragg Check (`verify-data`)**:
  ```sh
  python3 /skills/weekly-skill/scripts/xrd_audit.py verify-data --spec <manifest.json>
  ```
- **Optional Contract & Honesty Check (`verify-result`)**:
  ```sh
  python3 /skills/weekly-skill/scripts/xrd_audit.py verify-result --result <result.json> --base-dir <out_dir>
  ```
- **Optional Built-in Renderer & Nonlinear Peak Fitter (`xrd_render.py`)**:
  ```sh
  python3 /skills/weekly-skill/scripts/xrd_render.py --spec <xrd_spec.json> --svg <fig.svg> --png <fig.png> -o <manifest.json>
  ```

## References & Walkthrough

- Nonlinear fitting, Spurr–Myers, typography & `plot_xrd_fixed.py` CLI pattern: [references/fitting_and_craft.md](references/fitting_and_craft.md)
- Pre-delivery publication rubric scorecard: [references/scorecard.md](references/scorecard.md)
- Full defect checklist & CLI guide: [README.md](README.md) | Synthetic walkthrough: [example/README.md](example/README.md)

## Scope Boundaries

- Out of scope: fabricating or shifting peaks, over-smoothing away FWHM/shoulders, mutating raw inputs, or delivering prose without rendered SVG/PNG figures.
- Package guarantee: pure UTF-8 text files (`.md`, `.py`, `.json`, `.txt`, `.csv`), zero `.svg`/`.xml`/`.png`/binaries/symlinks/`__pycache__` in `submission/`.
