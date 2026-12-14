# S04 Pre-Delivery Publication Scorecard

Verify every item before finalizing `/app/output/result.json`:

## 1. Replicate Integrity & Sample Counting
- [ ] **Biological vs Technical Replicates Separated**: Multiple technical rows per `(group, bio_id)` are collapsed to biological-unit summaries prior to computing group `N`, dispersion, and p-values (zero pseudoreplication).
- [ ] **Exact `n` Per Group Disclosed**: Every group shows its exact biological sample size (`n = X`) on the x-axis label (or group header) AND in the figure caption. Never use vague `n >= 3` or omit uneven group sizes.
- [ ] **Missing / Excluded Data Transparent**: `NA`, empty, or `BLQ` rows are never silently zero-filled; any exclusions are logged in `uncertainties` and caption.

## 2. Error-Bar Clarity & Statistical Accuracy
- [ ] **Explicit Error-Bar Metric in BOTH Legend and Caption**: Both the center (`mean` or `median`) and error-bar definition (`SD`, `SEM`, `95% CI`, `IQR`, or `range`) are explicitly named in both the figure legend/annotation and the caption.
- [ ] **Exact Small-Sample Formulas**: Sample `SD` uses `ddof=1`; `SEM = SD / sqrt(N)`; `95% CI` uses exact `t_{0.975, df=N-1} * SEM` (not `1.96`).
- [ ] **Significance Brackets Match Exact P-Values**: Every bracket (`ns`, `*`, `**`, `***`, `****`) matches its computed exact p-value, names the statistical test and multiplicity adjustment (for `>= 3` groups), and does not collide with error bars or data points.

## 3. Visual & Vector-Graphics Rigor
- [ ] **Raw Individual Data Overlaid (`N <= 30`)**: Individual biological-replicate data points are plotted with deterministic jitter/beeswarm on top of bars/boxes/violins (no dynamite bar-only plots).
- [ ] **Non-Truncated Bar Baseline**: Bar charts start strictly at `y = 0` (`y_min == 0`); narrow high-baseline ranges use dot/strip or boxplots instead.
- [ ] **Colorblind-Safe Okabe-Ito Palette**: Uses Okabe-Ito (`#0072B2`, `#E69F00`, `#009E73`, `#D55E00`, `#CC79A7`, `#56B4E9`) with distinct contrast and optional shape redundancy.
- [ ] **Editable SVG + `>= 300 DPI` PNG**: SVG contains real `<text>` elements (`>= 10 pt`, single sans-serif family, zero overlaps) and explicit `viewBox`; PNG is `>= 300 DPI`, non-blank, and unclipped.

## 4. Contract & Provenance Honesty
- [ ] **Native `output_contract` Honored Verbatim**: All required fields and output artifacts exist; `status` is `partial` or `insufficient_evidence` if raw replicate data is incomplete or unreadable.
