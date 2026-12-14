# Nonlinear XRD Profile Fitting, Publication Craft & Reproducible CLI Reference

## 1. Nonlinear Multi-Peak Profile Fitting (`scipy.optimize.curve_fit`)

Avoid reading `2θ`, peak height, or `FWHM` solely from discrete scan grid points—grid spacing quantizes peak centers and neighboring peak tails bias heights, areas, and widths. Fit the full scan (or active `2θ` region) simultaneously with a smooth polynomial background plus `N` Lorentzian or Pseudo-Voigt peaks:

- **Lorentzian component**:
  `L(x; A, x0, γ) = A * γ² / ((x - x0)² + γ²)`, where `FWHM = 2 γ` and integrated area `Area_L = π A γ = (π / 2) A · FWHM`.
- **Pseudo-Voigt component** (`0 <= η <= 1`):
  `PV(x; A, x0, w, η) = A * [ η * (1 / (1 + ((x - x0)/(w/2))²)) + (1 - η) * exp(-4 ln(2) * ((x - x0)/w)²) ]`,
  where `w = FWHM` and `Area_PV = A * w * [ η * (π / 2) + (1 - η) * sqrt(π / (4 ln 2)) ]`.
- **Smooth background**: quadratic or cubic polynomial `b0 + b1*u + b2*u²` on normalized `u = (x - x_mid) / (x_span / 2)`.
- **Fit quality**: always compute and report `RMSE = sqrt(mean((y_obs - y_fit)²))` (and optionally `R²`).
- **Honest fallback**: if `scipy` is unavailable in the runtime, fall back explicitly to parabolic 3-point apex interpolation + local linear baseline subtraction and state the fallback in the report.

## 2. Bragg `d`-Spacing, Scherrer `D` & Dual Phase Fractions

- **Bragg's Law**: `d = λ / (2 sin θ)` with `θ = (2θ / 2) * π / 180`.
- **Scherrer Equation**: `D = K λ / (β cos θ)`, where `λ` is in Å (convert `1 nm = 10 Å`, so `D_nm = K * (λ_Å / 10) / (β_rad * cos θ)`), `β_rad = FWHM_deg * π / 180`.
  - Report `D` for `K = 0.89` (and note `K = 0.90` sensitivity, ~1.1% difference).
  - **Instrumental-broadening caveat**: without a standard reference material (e.g., `LaB₆` or `Si`) to subtract `β_instr`, `β_obs` overestimates true sample broadening `β_sample`, so the reported Scherrer `D` is an *apparent lower bound* on coherent crystallite domain size (and neglects microstrain).
- **Dual Height- & Area-Based Phase Fractions (Spurr–Myers 1957 for Anatase/Rutile `TiO₂`)**:
  - `W_R = 1 / (1 + 0.8 * (I_A(101) / I_R(110)))`, `W_A = 1 - W_R` (in wt% when multiplied by 100).
  - Compute and report **both** peak-height (`I = net_height`) and integrated-area (`I = integrated_area`) estimates; area-based fractions are more robust when phases have different crystallite sizes (`FWHM`).

## 3. Publication Typography & Matplotlib Visual Craft

```python
import matplotlib.pyplot as plt
from matplotlib.ticker import MultipleLocator

plt.rcParams.update({
    "svg.fonttype": "none",          # keep editable <text> in SVG
    "font.family": "sans-serif",
    "font.sans-serif": ["DejaVu Sans", "Arial", "Helvetica"],
    "font.size": 10.5,               # primary floor >= 10 pt; secondary >= 8.5 pt
    "axes.linewidth": 1.2,
    "xtick.direction": "in",
    "ytick.direction": "in",
})
```

- **Exact Symbols**: `TiO₂` (or `r"TiO$_2$"`), `Cu Kα₁ (λ = 1.54056 Å)` (or `Cu Kα (λ = 1.5406 Å)`), italic `2θ` (`r"$2\theta$ (°)"`), `I/I₀` (`r"$I/I_0$"`), and en-dashes (`10–80°`, `20–70°`, `Spurr–Myers`).
- **Phase-Explicit Title**: name both major and minor/impurity phases (e.g., `XRD Pattern of Annealed TiO₂ (Major Anatase + Minor Rutile Phase)`).
- **Ticks**: `ax.xaxis.set_major_locator(MultipleLocator(5))` and `ax.xaxis.set_minor_locator(MultipleLocator(1))` for typical `10–80°` scans.
- **Phase-Coded Markers & Stick `(hkl)`**: use identical marker symbol + color (e.g., navy `♦` for Anatase, crimson `▲` for Rutile) in BOTH the top legend and bottom `sharex=True` PDF stick panels, plus subtle `>= 8.5 pt` `(hkl)` labels on major sticks.
- **Quantitative Summary Inset Box**: place a clean, non-overlapping framed inset box (e.g., upper-right whitespace) summarizing radiation/wavelength, Scherrer `D`, and dual height/area phase wt%.
- **Exports**: save `600 DPI` PNG (`dpi=600, bbox_inches="tight"`) and editable SVG (`format="svg", bbox_inches="tight"`).

## 4. Reproducible `plot_xrd_fixed.py` CLI Pattern

Never hardcode absolute output paths. Resolve defaults relative to `--input` or `Path(__file__).resolve().parent`:

```python
import argparse
from pathlib import Path

def parse_args() -> argparse.Namespace:
    script_dir = Path(__file__).resolve().parent
    p = argparse.ArgumentParser(description="Publication-grade XRD fitting and plotting.")
    p.add_argument("--input", type=Path, default=script_dir / "xrd_data.csv", help="Raw XRD scan CSV/XY")
    p.add_argument("--out-dir", type=Path, default=None, help="Output directory (default: input parent)")
    p.add_argument("--dpi", type=int, default=600, help="PNG resolution (default: 600)")
    return p.parse_args()
```
