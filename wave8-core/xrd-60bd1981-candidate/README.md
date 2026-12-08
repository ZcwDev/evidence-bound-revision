# XRD Figure Self-Audit & Publication-Grade Repair

This skill equips an agent to audit draft XRD scripts line-by-line, perform nonlinear multi-peak crystallographic profile fitting, and deliver journal-grade (Nature / Science / JACS / Angewandte / Advanced Materials) `600 DPI` PNG + editable SVG figures alongside a reproducible CLI script.

## 1. Line-Level Draft Defect Audit

When an input draft script (e.g., `plot_xrd_draft.py`) is provided, audit it line-by-line before rewriting and map each numbered line to its exact repair:
- **Peak-interior overlaps**: annotations, legends, or inset text colliding with peaks or adjacent labels.
- **Hardcoded paths**: absolute output paths (e.g., `/home/user/out.png`) or unparameterized input paths instead of `argparse` defaults relative to the input/script directory.
- **Missing or misaligned reference sticks**: absent PDF/ICDD/JCPDS panels or mismatched `2θ` x-limits (`sharex=True` required).
- **Mislabeled or erased impurities**: secondary phases (e.g., Rutile in Anatase `TiO₂`) omitted, misindexed, or lacking legend-matched phase markers.
- **Axis / tick / export defects**: inverted axes, sparse ticks (missing `5°` major / `1°` minor ticks), visible meaningless numeric y-ticks on arbitrarily stacked series, low DPI (`< 300`, target `600 DPI`), or outlined non-editable SVG text (`svg.fonttype != "none"`).

## 2. Nonlinear Multi-Peak Profile Fitting & Quantitative Reporting

Prefer global nonlinear least-squares fitting (`scipy.optimize.curve_fit`) with multi-peak Lorentzian or Pseudo-Voigt profiles plus a smooth polynomial background over raw discrete grid-apex reading (fall back honestly to discrete apex + local baseline only if `scipy` is unavailable):
- Avoids `2θ` grid quantization and neighboring-peak tail-overlap bias in height, integrated area, and `FWHM`.
- Computes Bragg `d = λ / (2 sin θ)` and Scherrer crystallite size `D = K λ / (β cos θ)` with `β` in radians.
- Reports global fit `RMSE`, dual height-based and area-based phase fractions (e.g., Spurr–Myers 1957 `W_R = 1 / (1 + 0.8 * I_A / I_R)` for Anatase `(101)` / Rutile `(110)`), `K = 0.89 vs 0.90` sensitivity, and explicit instrumental-broadening (`β_instr`) caveats (apparent `D` is a lower bound without standard-corrected `β_sample`).

## 3. Publication Typography & Visual Craft

- **Typography**: Proper chemical subscripts and symbols (`TiO₂`, `Cu Kα₁`, italic `2θ`, `I/I₀`, en-dashes `–`), phase-explicit title naming major + minor/impurity phases, and readable font floor (`>= 8.5 pt` secondary stick/inset labels, `>= 10 pt` primary labels/ticks).
- **Ticks & Panels**: `5°` major + `1°` minor `2θ` ticks for typical `10–80°` scans; `sharex=True` bottom PDF/ICDD/JCPDS stick panels with card numbers and subtle `(hkl)` labels; phase-coded markers (`♦`, `▲`, `*`, `●`) matching BOTH top legend and bottom stick panels.
- **Summary Inset & Export**: Non-overlapping quantitative summary inset box (radiation/wavelength, Scherrer `D`, phase wt%); `600 DPI` PNG + editable SVG (`rcParams["svg.fonttype"] = "none"`).

## 4. End-to-End Generator (`generate_xrd_figure.py`)

For a case that ships a raw scan plus reference cards, the bundled generator produces the deliverables in one command instead of only auditing a draft:

```sh
python3 /skills/weekly-skill/scripts/generate_xrd_figure.py \
  --input /input/scan.csv --cards /input/reference_cards.json \
  --draft /input/draft_plot.py --output-dir /app/output --work-dir /app/work
```

It screens peaks at 6σ prominence, assigns them to cards, fits a global Pseudo-Voigt + quadratic background model, computes Bragg `d`, Scherrer `D` (K = 0.89 and 0.90) and dual height/area Spurr–Myers fractions, then writes a 600 DPI PNG, an editable SVG, `result.json`, `plot_xrd_fixed.py` and `work/render_manifest.json`. It exits `3` with `status=insufficient_evidence` and no figure when fewer than 2 credible peaks pass, the fit fails, or no Anatase `(101)` / Rutile `(110)` anchor is found.

## 5. Lightweight Final QA & Helper CLI

All `xrd_audit.py` commands are non-blocking by default (exit `0` with `errors`/`warnings` JSON); pass `--strict` to exit `1` on errors.

```sh
# 1. Lightweight final QA directly on any plot_xrd_fixed.py outputs (no manifest required)
python3 /skills/weekly-skill/scripts/xrd_audit.py verify-figure \
  --svg /app/output/xrd_repaired.svg \
  --png /app/output/xrd_repaired.png

# 2. Optional built-in renderer + nonlinear peak fitter (600 DPI PNG + editable SVG + manifest)
python3 /skills/weekly-skill/scripts/xrd_render.py \
  --spec /app/work/xrd_spec.json \
  --svg /app/output/xrd_repaired.svg \
  --png /app/output/xrd_repaired.png \
  -o /app/work/render_manifest.json

# 3. Optional Gate 1 & Gate 3 checks
python3 /skills/weekly-skill/scripts/xrd_audit.py verify-data --spec /app/work/render_manifest.json
python3 /skills/weekly-skill/scripts/xrd_audit.py verify-result --result /app/output/result.json --base-dir /app/output
```
