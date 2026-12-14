# Pre-Delivery XRD Publication Rubric Scorecard

Check every item before finalizing deliverables:

| # | Dimension | Pass Criterion | Verification |
|---|---|---|---|
| 1 | **Line-Level Draft Audit** | Line-numbered defect table from input draft script mapped 1-to-1 to concrete fixes (overlaps, paths, sticks, impurities, axes, DPI) | Audit report |
| 2 | **Nonlinear Profile Fitting** | Multi-peak Lorentzian/Pseudo-Voigt + smooth background via `scipy.optimize.curve_fit` (or honest discrete-apex fallback if `scipy` absent); reports fit `RMSE` | Fitting table / `verify-data` |
| 3 | **Bragg `d`, Scherrer `D` & Phase wt%** | Exact `d = λ/(2 sin θ)`, `D = K λ/(β cos θ)` with `K=0.89 vs 0.90` & instrumental-broadening caveat, dual height- & area-based phase fractions (e.g., Spurr–Myers 1957) | Fitting table / `verify-data` |
| 4 | **Typography & Phase-Explicit Title** | Proper subscripts/symbols (`TiO₂`, `Cu Kα₁`, italic `2θ`, `I/I₀`, en-dashes `–`); title names major + minor/impurity phases; radiation & `λ` disclosed | Visual check / `verify-figure` |
| 5 | **Axes, Ticks & Stacked Offsets** | `5°` major + `1°` minor `2θ` ticks (for `10–80°` scans), `Intensity (a.u.)`, zero stacked collisions, hidden numeric y-ticks when arbitrarily stacked | `verify-figure` |
| 6 | **PDF Sticks, Markers & Inset** | Bottom `sharex=True` PDF sticks with card IDs & subtle `(hkl)` labels; phase-coded markers match BOTH top legend & bottom sticks; non-overlapping quantitative summary inset box | Visual check / `verify-figure` |
| 7 | **600 DPI PNG + Editable SVG** | `svg.fonttype="none"`, explicit `viewBox`, true `<text>` (`>= 8.5 pt` secondary, `>= 10 pt` primary), zero `<text>` overlaps, `600 DPI` non-blank unclipped PNG | `verify-figure` |
| 8 | **Reproducible CLI & Honesty** | `plot_xrd_fixed.py` uses `argparse` defaults relative to input/script dir (zero hardcoded output dirs); raw inputs untouched; `status != completed` if artifacts missing | CLI dry-run / `verify-result` |
