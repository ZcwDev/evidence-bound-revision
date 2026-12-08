#!/usr/bin/env python3
"""XRD Pattern Self-Audit & Publication-Grade Repair Renderer (R2).

Pure Python 3.9+ stdlib core with optional SciPy nonlinear multi-peak
Lorentzian/Pseudo-Voigt profile fitting, Matplotlib 600-DPI PNG + editable SVG
export, and a zero-dependency stdlib SVG fallback.

Features:
- Loads raw 2-column XRD scans (.csv, .xy, .txt, .dat, .asc) without altering peak 2theta.
- Nonlinear multi-peak Pseudo-Voigt / Lorentzian + smooth background fitting via
  scipy.optimize.curve_fit (honest fallback to discrete apex + local baseline if
  scipy is unavailable) with fit RMSE, net height, integrated area, FWHM, Bragg d,
  and Scherrer D (K=0.89 & K=0.90).
- Dual height/area phase fraction helper (Spurr-Myers 1957 for Anatase/Rutile).
- Guaranteed non-overlapping vertical offsets for stacked XRD patterns.
- Aligned PDF/ICDD/JCPDS reference stick panels with phase-coded markers and subtle (hkl).
- 5 deg major / 1 deg minor 2theta ticks, quantitative summary inset box,
  editable SVG (svg.fonttype='none', >=8.5 pt secondary / >=10 pt primary), and 600 DPI PNG.
"""

from __future__ import annotations

import argparse
import csv
import json
import math
import re
import sys
from pathlib import Path
from typing import Any, Dict, List, Optional, Sequence, Tuple

RADIATION_WAVELENGTHS_ANGSTROM: Dict[str, float] = {
    "Cu Ka": 1.5406,
    "Cu Kα": 1.5406,
    "Cu Ka1": 1.54056,
    "Cu Kα1": 1.54056,
    "Cu Kα₁": 1.54056,
    "Cu Ka2": 1.54439,
    "Cu Kα2": 1.54439,
    "Cu Kα₂": 1.54439,
    "Mo Ka": 0.71073,
    "Mo Kα": 0.71073,
    "Co Ka": 1.78897,
    "Co Kα": 1.78897,
    "Fe Ka": 1.93735,
    "Fe Kα": 1.93735,
    "Cr Ka": 2.29092,
    "Cr Kα": 2.29092,
    "Ag Ka": 0.56087,
    "Ag Kα": 0.56087,
}

PUB_PALETTE: List[str] = [
    "#1f4e79",  # deep navy
    "#c0392b",  # crimson
    "#1e8449",  # forest green
    "#7d3c98",  # purple
    "#d35400",  # burnt orange
    "#117a65",  # teal
    "#2c3e50",  # slate
    "#8e44ad",  # violet
]

REF_PALETTE: List[str] = [
    "#1f4e79",
    "#c0392b",
    "#1e8449",
    "#6c3483",
]


def resolve_wavelength(radiation: Optional[str], wavelength: Optional[float]) -> Tuple[str, float]:
    """Resolve X-ray radiation label and wavelength in Angstrom."""
    if wavelength is not None and wavelength > 0:
        label = radiation.strip() if radiation and radiation.strip() else f"λ = {wavelength:.4f} Å"
        return label, float(wavelength)
    if radiation:
        cleaned = radiation.strip()
        for key, val in RADIATION_WAVELENGTHS_ANGSTROM.items():
            if cleaned.lower() == key.lower():
                return key.replace("Ka", "Kα"), val
        m = re.search(r"([0-9]+\.[0-9]+)", cleaned)
        if m:
            return cleaned, float(m.group(1))
    return "Cu Kα", 1.5406


def bragg_d_spacing(two_theta_deg: float, wavelength_angstrom: float, order_n: int = 1) -> float:
    """Compute interplanar d-spacing (Angstrom) via Bragg's law: 2 d sin(theta) = n lambda."""
    if two_theta_deg <= 0.0 or two_theta_deg >= 180.0:
        raise ValueError(f"two_theta_deg out of physical range (0, 180): {two_theta_deg}")
    if wavelength_angstrom <= 0.0:
        raise ValueError(f"wavelength_angstrom must be > 0: {wavelength_angstrom}")
    sin_theta = math.sin(math.radians(two_theta_deg / 2.0))
    if sin_theta <= 0.0:
        raise ValueError(f"sin(theta) <= 0 for 2theta={two_theta_deg}")
    return (order_n * wavelength_angstrom) / (2.0 * sin_theta)


def bragg_two_theta(d_angstrom: float, wavelength_angstrom: float, order_n: int = 1) -> float:
    """Compute 2theta (degrees) from d-spacing (Angstrom) via Bragg's law."""
    if d_angstrom <= 0.0 or wavelength_angstrom <= 0.0:
        raise ValueError("d_angstrom and wavelength_angstrom must be > 0")
    ratio = (order_n * wavelength_angstrom) / (2.0 * d_angstrom)
    if ratio >= 1.0:
        raise ValueError(f"Unphysical Bragg ratio n*lambda/(2d) = {ratio:.4f} >= 1")
    return 2.0 * math.degrees(math.asin(ratio))


def scherrer_crystallite_size_nm(
    two_theta_deg: float,
    fwhm_deg: float,
    wavelength_angstrom: float,
    k_factor: float = 0.89,
) -> float:
    """Compute apparent Scherrer crystallite size D (nm): D = K * lambda / (beta * cos(theta)).

    Note: Without subtracting instrumental broadening (beta_instr from a standard such as
    LaB6/Si), beta = FWHM_obs yields an apparent lower bound on crystallite size.
    """
    if fwhm_deg <= 0.0 or wavelength_angstrom <= 0.0:
        raise ValueError("fwhm_deg and wavelength_angstrom must be > 0")
    beta_rad = math.radians(fwhm_deg)
    cos_theta = math.cos(math.radians(two_theta_deg / 2.0))
    if cos_theta <= 0.0:
        raise ValueError(f"cos(theta) <= 0 for 2theta={two_theta_deg}")
    d_angstrom = (k_factor * wavelength_angstrom) / (beta_rad * cos_theta)
    return d_angstrom / 10.0


def spurr_myers_phase_fraction(i_anatase: float, i_rutile: float) -> Dict[str, float]:
    """Compute Anatase/Rutile TiO2 weight fractions via Spurr & Myers (1957).

    W_R = 1 / (1 + 0.8 * (I_A / I_R)), W_A = 1 - W_R.
    Works for both net peak height and integrated peak area inputs.
    """
    if i_anatase < 0.0 or i_rutile < 0.0 or (i_anatase == 0.0 and i_rutile == 0.0):
        raise ValueError("Intensities must be non-negative and not both zero.")
    if i_rutile == 0.0:
        return {"rutile_wt_pct": 0.0, "anatase_wt_pct": 100.0}
    w_r = 1.0 / (1.0 + 0.8 * (i_anatase / i_rutile))
    return {
        "rutile_wt_pct": round(w_r * 100.0, 2),
        "anatase_wt_pct": round((1.0 - w_r) * 100.0, 2),
    }


def load_xrd_scan(path: Path) -> Tuple[List[float], List[float]]:
    """Load 2-column (2theta, intensity) XRD scan from CSV/XY/TXT/DAT/ASC."""
    xs: List[float] = []
    ys: List[float] = []
    text = path.read_text(encoding="utf-8-sig", errors="replace")
    for raw_line in text.splitlines():
        line = raw_line.strip()
        if not line or line.startswith(("#", ";", "//", "!", "_")):
            continue
        if "," in line:
            parts = [p.strip() for p in next(csv.reader([line])) if p.strip()]
        else:
            parts = re.split(r"[\s;]+", line)
        if len(parts) < 2:
            continue
        try:
            x_val = float(parts[0])
            y_val = float(parts[1])
        except ValueError:
            continue
        if math.isfinite(x_val) and math.isfinite(y_val):
            xs.append(x_val)
            ys.append(y_val)
    if len(xs) < 2:
        raise ValueError(f"Insufficient valid numeric (2theta, intensity) rows in {path}")
    paired = sorted(zip(xs, ys), key=lambda pair: pair[0])
    return [p[0] for p in paired], [p[1] for p in paired]


def detect_peaks(
    xs: Sequence[float],
    ys: Sequence[float],
    min_rel_height: float = 0.08,
    min_prominence_rel: float = 0.04,
    min_distance_deg: float = 0.4,
) -> List[Dict[str, float]]:
    """Detect local maxima directly on raw XRD data without altering 2theta positions."""
    n = len(xs)
    if n < 3:
        return []
    y_min = min(ys)
    y_max = max(ys)
    span = y_max - y_min
    if span <= 0.0:
        return []
    abs_height = y_min + min_rel_height * span
    abs_prom = min_prominence_rel * span

    candidates: List[Tuple[int, float, float]] = []
    for i in range(1, n - 1):
        yi = ys[i]
        if yi < abs_height:
            continue
        if yi >= ys[i - 1] and yi > ys[i + 1]:
            left_min = yi
            j = i - 1
            while j >= 0 and (xs[i] - xs[j]) <= 2.5:
                if ys[j] < left_min:
                    left_min = ys[j]
                if ys[j] > yi:
                    break
                j -= 1
            right_min = yi
            k = i + 1
            while k < n and (xs[k] - xs[i]) <= 2.5:
                if ys[k] < right_min:
                    right_min = ys[k]
                if ys[k] > yi:
                    break
                k += 1
            prom = yi - max(left_min, right_min)
            if prom >= abs_prom:
                candidates.append((i, xs[i], yi))

    candidates.sort(key=lambda item: item[2], reverse=True)
    selected: List[Tuple[int, float, float]] = []
    for cand in candidates:
        if all(abs(cand[1] - kept[1]) >= min_distance_deg for kept in selected):
            selected.append(cand)
    selected.sort(key=lambda item: item[1])
    return [
        {
            "two_theta": round(x_val, 4),
            "intensity": round(y_val, 4),
            "rel_intensity": round(((y_val - y_min) / span) * 100.0, 2),
        }
        for _, x_val, y_val in selected
    ]


def _discrete_apex_fallback(
    xs: Sequence[float],
    ys: Sequence[float],
    initial_peaks: Sequence[Dict[str, float]],
    wavelength_angstrom: float,
) -> Dict[str, Any]:
    """Honest fallback when scipy is unavailable: local baseline + half-max FWHM."""
    y_base = min(ys) if ys else 0.0
    fitted: List[Dict[str, Any]] = []
    for pk in initial_peaks:
        x0 = float(pk["two_theta"])
        idx = min(range(len(xs)), key=lambda i: abs(xs[i] - x0))
        y_apex = ys[idx]
        # Estimate local baseline from +/- 2.0 deg window minimum
        win_ys = [y for x, y in zip(xs, ys) if abs(x - x0) <= 2.5]
        local_base = min(win_ys) if win_ys else y_base
        net_h = max(y_apex - local_base, 1e-6)
        half_y = local_base + 0.5 * net_h
        # Find left/right half-max crossings
        x_left = xs[idx]
        for j in range(idx, 0, -1):
            if ys[j] >= half_y and ys[j - 1] < half_y:
                frac = (half_y - ys[j - 1]) / max(ys[j] - ys[j - 1], 1e-12)
                x_left = xs[j - 1] + frac * (xs[j] - xs[j - 1])
                break
        x_right = xs[idx]
        for j in range(idx, len(xs) - 1):
            if ys[j] >= half_y and ys[j + 1] < half_y:
                frac = (half_y - ys[j + 1]) / max(ys[j] - ys[j + 1], 1e-12)
                x_right = xs[j + 1] - frac * (xs[j + 1] - xs[j])
                break
        fwhm = max(x_right - x_left, 0.05)
        area = 1.064467 * net_h * fwhm  # Gaussian approximation
        d_val = bragg_d_spacing(xs[idx], wavelength_angstrom)
        fitted.append(
            {
                "two_theta": round(xs[idx], 4),
                "net_height": round(net_h, 4),
                "integrated_area": round(area, 4),
                "fwhm_deg": round(fwhm, 4),
                "d_angstrom": round(d_val, 4),
                "scherrer_d_nm_k089": round(
                    scherrer_crystallite_size_nm(xs[idx], fwhm, wavelength_angstrom, 0.89), 2
                ),
                "scherrer_d_nm_k090": round(
                    scherrer_crystallite_size_nm(xs[idx], fwhm, wavelength_angstrom, 0.90), 2
                ),
            }
        )
    return {
        "method": "discrete_apex_fallback",
        "fit_rmse": None,
        "peaks": fitted,
        "caveat": "scipy unavailable; discrete apex + local baseline fallback used. Scherrer D is an apparent lower bound without instrumental-broadening subtraction.",
    }


def fit_xrd_peaks(
    xs: Sequence[float],
    ys: Sequence[float],
    initial_peaks: Sequence[Dict[str, float]],
    wavelength_angstrom: float,
    profile: str = "pseudo_voigt",
    allow_scipy: bool = True,
) -> Dict[str, Any]:
    """Perform global multi-peak Pseudo-Voigt or Lorentzian + quadratic background fit.

    Uses scipy.optimize.curve_fit when available; falls back honestly to discrete apex
    + local baseline when scipy is unavailable or fitting fails to converge.
    """
    if not initial_peaks or len(xs) < 6:
        return {
            "method": "none",
            "fit_rmse": None,
            "peaks": [],
            "caveat": "Insufficient peaks or data points for profile fitting.",
        }

    if not allow_scipy:
        return _discrete_apex_fallback(xs, ys, initial_peaks, wavelength_angstrom)

    try:
        import numpy as np
        from scipy.optimize import curve_fit
    except ImportError:
        return _discrete_apex_fallback(xs, ys, initial_peaks, wavelength_angstrom)

    x_arr = np.asarray(xs, dtype=float)
    y_arr = np.asarray(ys, dtype=float)
    x_mid = 0.5 * (x_arr[0] + x_arr[-1])
    x_half = max(0.5 * (x_arr[-1] - x_arr[0]), 1.0)
    u_arr = (x_arr - x_mid) / x_half
    y_base = float(np.percentile(y_arr, 5))
    y_span = max(float(np.max(y_arr) - y_base), 1.0)

    n_peaks = len(initial_peaks)
    use_pv = profile.lower() != "lorentzian"
    params_per_peak = 4 if use_pv else 3

    def model(x: Any, *params: float) -> Any:
        u = (x - x_mid) / x_half
        out = params[0] + params[1] * u + params[2] * (u ** 2)
        for i in range(n_peaks):
            off = 3 + i * params_per_peak
            amp = params[off]
            cen = params[off + 1]
            fwhm = params[off + 2]
            half_w = 0.5 * fwhm
            lor = 1.0 / (1.0 + ((x - cen) / half_w) ** 2)
            if use_pv:
                eta = params[off + 3]
                gau = np.exp(-4.0 * math.log(2.0) * ((x - cen) / fwhm) ** 2)
                out = out + amp * (eta * lor + (1.0 - eta) * gau)
            else:
                out = out + amp * lor
        return out

    p0: List[float] = [y_base, 0.0, 0.0]
    lower: List[float] = [-abs(y_span), -y_span, -y_span]
    upper: List[float] = [float(np.max(y_arr)), y_span, y_span]

    for pk in initial_peaks:
        x0 = float(pk["two_theta"])
        amp0 = max(float(pk.get("intensity", y_span * 0.2)) - y_base, 1.0)
        p0.extend([amp0, x0, 0.45])
        lower.extend([0.0, max(float(x_arr[0]), x0 - 0.5), 0.04])
        upper.extend([y_span * 2.5, min(float(x_arr[-1]), x0 + 0.5), 4.0])
        if use_pv:
            p0.append(0.5)
            lower.append(0.0)
            upper.append(1.0)

    try:
        popt, _ = curve_fit(
            model,
            x_arr,
            y_arr,
            p0=p0,
            bounds=(lower, upper),
            maxfev=12000,
        )
    except Exception:
        return _discrete_apex_fallback(xs, ys, initial_peaks, wavelength_angstrom)

    y_fit = model(x_arr, *popt)
    rmse = float(np.sqrt(np.mean((y_arr - y_fit) ** 2)))
    g_area_factor = math.sqrt(math.pi / (4.0 * math.log(2.0)))
    l_area_factor = math.pi / 2.0

    fitted_peaks: List[Dict[str, Any]] = []
    for i in range(n_peaks):
        off = 3 + i * params_per_peak
        amp = float(popt[off])
        cen = float(popt[off + 1])
        fwhm = float(popt[off + 2])
        if use_pv:
            eta = float(popt[off + 3])
            area = amp * fwhm * (eta * l_area_factor + (1.0 - eta) * g_area_factor)
        else:
            eta = 1.0
            area = amp * fwhm * l_area_factor
        d_val = bragg_d_spacing(cen, wavelength_angstrom)
        fitted_peaks.append(
            {
                "two_theta": round(cen, 4),
                "net_height": round(amp, 4),
                "integrated_area": round(area, 4),
                "fwhm_deg": round(fwhm, 4),
                "eta_lorentz": round(eta, 3),
                "d_angstrom": round(d_val, 4),
                "scherrer_d_nm_k089": round(
                    scherrer_crystallite_size_nm(cen, fwhm, wavelength_angstrom, 0.89), 2
                ),
                "scherrer_d_nm_k090": round(
                    scherrer_crystallite_size_nm(cen, fwhm, wavelength_angstrom, 0.90), 2
                ),
            }
        )

    return {
        "method": "scipy_curve_fit_pseudo_voigt" if use_pv else "scipy_curve_fit_lorentzian",
        "fit_rmse": round(rmse, 4),
        "background_poly": [round(float(popt[0]), 4), round(float(popt[1]), 4), round(float(popt[2]), 4)],
        "peaks": fitted_peaks,
        "caveat": "Scherrer D reported for both K=0.89 and K=0.90; without standard-calibrated instrumental broadening (beta_instr) subtraction, D is an apparent lower bound.",
    }


def normalize_series_y(ys: Sequence[float], mode: str = "max100") -> List[float]:
    """Normalize intensity for clean stacked comparison while preserving relative ratios."""
    if not ys:
        return []
    y_min = min(ys)
    y_max = max(ys)
    if mode in ("none", "raw"):
        return list(ys)
    if mode == "minmax":
        span = y_max - y_min
        if span <= 0:
            return [0.0 for _ in ys]
        return [((v - y_min) / span) * 100.0 for v in ys]
    if y_max <= 0:
        return [0.0 for _ in ys]
    base = y_min if y_min < 0 else 0.0
    span = y_max - base
    if span <= 0:
        return [0.0 for _ in ys]
    return [((v - base) / span) * 100.0 for v in ys]


def compute_stacked_offsets(
    series_ys: Sequence[Sequence[float]],
    gap_ratio: float = 0.22,
    explicit_offsets: Optional[Sequence[Optional[float]]] = None,
) -> List[float]:
    """Compute guaranteed non-overlapping vertical offsets for stacked XRD patterns."""
    if not series_ys:
        return []
    offsets: List[float] = []
    running_top = 0.0
    for idx, ys in enumerate(series_ys):
        y_min = min(ys) if ys else 0.0
        y_max = max(ys) if ys else 1.0
        span = max(y_max - y_min, 1.0)
        if idx == 0:
            base = 0.0 - y_min if y_min < 0 else 0.0
        else:
            base = running_top + span * gap_ratio - y_min
        if explicit_offsets and idx < len(explicit_offsets) and explicit_offsets[idx] is not None:
            requested = float(explicit_offsets[idx])  # type: ignore[arg-type]
            base = max(base, requested)
        offsets.append(round(base, 4))
        running_top = base + y_max
    return offsets


def interpolate_y_at(xs: Sequence[float], ys: Sequence[float], target_x: float) -> float:
    """Interpolate intensity at a given 2theta (or local maximum within +/-0.15 deg)."""
    if not xs:
        return 0.0
    best_y = None
    for x_val, y_val in zip(xs, ys):
        if abs(x_val - target_x) <= 0.15:
            if best_y is None or y_val > best_y:
                best_y = y_val
    if best_y is not None:
        return best_y
    best_idx = min(range(len(xs)), key=lambda i: abs(xs[i] - target_x))
    return ys[best_idx]


def place_peak_labels(
    annotations: Sequence[Dict[str, Any]],
    x_min: float,
    x_max: float,
    y_span: float,
) -> List[Dict[str, Any]]:
    """Assign collision-free label positions above peak apexes with optional leader lines."""
    x_span = max(x_max - x_min, 1.0)
    min_dx = x_span * 0.048
    min_dy = y_span * 0.075
    base_lift = y_span * 0.045

    ordered = sorted(annotations, key=lambda a: float(a["two_theta"]))
    placed: List[Dict[str, Any]] = []
    for ann in ordered:
        x0 = float(ann["two_theta"])
        y0 = float(ann["peak_y"])
        lx = x0
        ly = y0 + base_lift
        for _ in range(8):
            conflict = False
            for prev in placed:
                if abs(lx - prev["label_x"]) < min_dx and abs(ly - prev["label_y"]) < min_dy:
                    conflict = True
                    ly = max(ly, prev["label_y"] + min_dy)
            if not conflict:
                break
        item = dict(ann)
        item["label_x"] = round(lx, 4)
        item["label_y"] = round(ly, 4)
        item["needs_leader"] = (ly - y0) > (base_lift * 1.45)
        placed.append(item)
    return placed


def _escape_xml(text: str) -> str:
    return (
        text.replace("&", "&amp;")
        .replace("<", "&lt;")
        .replace(">", "&gt;")
        .replace('"', "&quot;")
    )


def render_svg_stdlib(
    manifest: Dict[str, Any],
    series_data: List[Dict[str, Any]],
    references: List[Dict[str, Any]],
    placed_annotations: List[Dict[str, Any]],
    svg_path: Path,
) -> None:
    """Pure-stdlib editable SVG renderer (zero external deps, >=8.5 pt secondary / >=10 pt primary)."""
    width = 920.0
    has_ref = len(references) > 0
    height = 700.0 if has_ref else 540.0
    margin_left = 88.0
    margin_right = 36.0
    margin_top = 48.0
    margin_bottom = 72.0
    plot_w = width - margin_left - margin_right
    ref_h = max(115.0, 68.0 * len(references)) if has_ref else 0.0
    panel_gap = 18.0 if has_ref else 0.0
    main_h = height - margin_top - margin_bottom - ref_h - panel_gap

    x_min, x_max = manifest["x_range"]
    x_span = max(x_max - x_min, 1e-6)

    y_max_all = 1.0
    for s in series_data:
        offset = s["offset"]
        top = max(s["y_plot"]) + offset if s["y_plot"] else offset + 1.0
        y_max_all = max(y_max_all, top)
    for ann in placed_annotations:
        y_max_all = max(y_max_all, float(ann["label_y"]) + 12.0)
    y_min_all = 0.0
    y_max_all *= 1.15
    y_span = max(y_max_all - y_min_all, 1.0)

    def sx(x_val: float) -> float:
        return margin_left + ((x_val - x_min) / x_span) * plot_w

    def sy_main(y_val: float) -> float:
        return margin_top + main_h - ((y_val - y_min_all) / y_span) * main_h

    lines: List[str] = [
        '<?xml version="1.0" encoding="UTF-8"?>',
        f'<svg xmlns="http://www.w3.org/2000/svg" width="{int(width)}" height="{int(height)}" '
        f'viewBox="0 0 {int(width)} {int(height)}">',
        "  <style>",
        "    text { font-family: Arial, Helvetica, sans-serif; fill: #111111; }",
        "    .axis-label { font-size: 13pt; font-weight: bold; }",
        "    .tick-label { font-size: 10.5pt; }",
        "    .curve-label { font-size: 10.5pt; font-weight: bold; }",
        "    .hkl-label { font-size: 10pt; }",
        "    .ref-label { font-size: 9.5pt; }",
        "    .stick-hkl { font-size: 8.5pt; }",
        "    .meta-label { font-size: 9.5pt; fill: #222222; }",
        "  </style>",
        f'  <rect x="0" y="0" width="{int(width)}" height="{int(height)}" fill="#ffffff"/>',
    ]

    title = manifest.get("title") or ""
    rad_text = f"{manifest['radiation_label']} (λ = {manifest['wavelength_angstrom']:.4f} Å)"
    if title:
        lines.append(
            f'  <text x="{margin_left + plot_w / 2:.1f}" y="26" text-anchor="middle" '
            f'class="axis-label" font-size="13pt">{_escape_xml(title)}</text>'
        )

    summary_lines: List[str] = manifest.get("summary_box") or [rad_text]
    for s_idx, s_line in enumerate(summary_lines):
        lines.append(
            f'  <text x="{margin_left + plot_w - 8:.1f}" y="{margin_top + 18 + s_idx * 16:.1f}" '
            f'text-anchor="end" class="meta-label" font-size="9.5pt">{_escape_xml(str(s_line))}</text>'
        )

    lines.append(
        f'  <rect x="{margin_left:.1f}" y="{margin_top:.1f}" width="{plot_w:.1f}" '
        f'height="{main_h:.1f}" fill="none" stroke="#111111" stroke-width="1.4"/>'
    )

    for s in series_data:
        offset = s["offset"]
        pts = " ".join(f"{sx(x):.2f},{sy_main(y + offset):.2f}" for x, y in zip(s["x"], s["y_plot"]))
        lines.append(
            f'  <polyline fill="none" stroke="{s["color"]}" stroke-width="1.5" points="{pts}"/>'
        )
        lbl_y = sy_main(offset + max(s["y_plot"]) * 0.22)
        lines.append(
            f'  <text x="{margin_left + plot_w - 8:.1f}" y="{lbl_y:.1f}" text-anchor="end" '
            f'class="curve-label" font-size="10.5pt" fill="{s["color"]}">{_escape_xml(s["name"])}</text>'
        )

    for ann in placed_annotations:
        px = sx(float(ann["two_theta"]))
        py = sy_main(float(ann["peak_y"]))
        lx = sx(float(ann["label_x"]))
        ly = sy_main(float(ann["label_y"]))
        ann_color = ann.get("color") or "#111111"
        marker = str(ann.get("marker") or "")
        lbl_str = f"{marker} {ann['label']}".strip() if marker else str(ann["label"])
        if ann.get("needs_leader"):
            lines.append(
                f'  <line x1="{px:.2f}" y1="{py - 3:.2f}" x2="{lx:.2f}" y2="{ly + 4:.2f}" '
                f'stroke="#666666" stroke-width="0.8" stroke-dasharray="2,2"/>'
            )
        lines.append(
            f'  <text x="{lx:.2f}" y="{ly:.2f}" text-anchor="middle" '
            f'class="hkl-label" font-size="10pt" fill="{ann_color}">{_escape_xml(lbl_str)}</text>'
        )

    y_mid = margin_top + main_h / 2.0
    y_label = manifest.get("y_label", "Intensity (a.u.)")
    lines.append(
        f'  <text x="28" y="{y_mid:.1f}" text-anchor="middle" class="axis-label" font-size="13pt" '
        f'transform="rotate(-90 28 {y_mid:.1f})">{_escape_xml(y_label)}</text>'
    )

    bottom_y = margin_top + main_h
    if has_ref:
        ref_top = margin_top + main_h + panel_gap
        bottom_y = ref_top + ref_h
        lines.append(
            f'  <rect x="{margin_left:.1f}" y="{ref_top:.1f}" width="{plot_w:.1f}" '
            f'height="{ref_h:.1f}" fill="none" stroke="#111111" stroke-width="1.4"/>'
        )
        n_refs = len(references)
        band_h = ref_h / max(n_refs, 1)
        for r_idx, ref in enumerate(references):
            band_bottom = ref_top + (r_idx + 1) * band_h - 4.0
            usable_h = max(band_h - 18.0, 12.0)
            color = ref.get("color") or REF_PALETTE[r_idx % len(REF_PALETTE)]
            marker = str(ref.get("marker") or "")
            for peak in ref.get("peaks", []):
                pt = float(peak["two_theta"])
                if pt < x_min or pt > x_max:
                    continue
                rel_i = max(0.0, min(100.0, float(peak.get("rel_intensity", 50.0))))
                stick_top = band_bottom - (rel_i / 100.0) * usable_h
                lines.append(
                    f'  <line x1="{sx(pt):.2f}" y1="{band_bottom:.2f}" x2="{sx(pt):.2f}" '
                    f'y2="{stick_top:.2f}" stroke="{color}" stroke-width="1.5"/>'
                )
            prefix = f"{marker} " if marker else ""
            ref_lbl = f"{prefix}{ref.get('phase', 'Reference')} ({ref.get('pdf_card', 'PDF')})"
            lines.append(
                f'  <text x="{margin_left + plot_w - 8:.1f}" y="{ref_top + r_idx * band_h + 15:.1f}" '
                f'text-anchor="end" class="ref-label" font-size="9.5pt" fill="{color}">{_escape_xml(ref_lbl)}</text>'
            )

    # 5 deg major / 1 deg minor ticks for typical 10-80 deg scans
    major_step = 5.0 if x_span <= 90.0 else 10.0
    minor_step = 1.0 if major_step == 5.0 else 2.0
    mt = math.ceil(x_min / minor_step) * minor_step
    while mt <= x_max + 1e-6:
        tx = sx(mt)
        lines.append(
            f'  <line x1="{tx:.2f}" y1="{bottom_y:.1f}" x2="{tx:.2f}" y2="{bottom_y + 3.5:.1f}" '
            f'stroke="#444444" stroke-width="0.8"/>'
        )
        mt += minor_step

    t = math.ceil(x_min / major_step) * major_step
    while t <= x_max + 1e-6:
        tx = sx(t)
        lines.append(
            f'  <line x1="{tx:.2f}" y1="{bottom_y:.1f}" x2="{tx:.2f}" y2="{bottom_y + 6.5:.1f}" '
            f'stroke="#111111" stroke-width="1.2"/>'
        )
        lines.append(
            f'  <text x="{tx:.2f}" y="{bottom_y + 22:.1f}" text-anchor="middle" '
            f'class="tick-label" font-size="10.5pt">{t:.0f}</text>'
        )
        t += major_step

    x_label = manifest.get("x_label", "2θ (°)")
    lines.append(
        f'  <text x="{margin_left + plot_w / 2:.1f}" y="{bottom_y + 48:.1f}" text-anchor="middle" '
        f'class="axis-label" font-size="13pt">{_escape_xml(x_label)}</text>'
    )

    lines.append("</svg>")
    svg_path.parent.mkdir(parents=True, exist_ok=True)
    svg_path.write_text("\n".join(lines) + "\n", encoding="utf-8")


def render_matplotlib(
    manifest: Dict[str, Any],
    series_data: List[Dict[str, Any]],
    references: List[Dict[str, Any]],
    placed_annotations: List[Dict[str, Any]],
    svg_path: Optional[Path],
    png_path: Optional[Path],
    dpi: int = 600,
) -> None:
    """Render publication-grade XRD figure via Matplotlib (editable SVG + 600 DPI PNG)."""
    import matplotlib

    matplotlib.use("Agg")
    import matplotlib.pyplot as plt
    from matplotlib import gridspec
    from matplotlib.ticker import MultipleLocator

    plt.rcParams["svg.fonttype"] = "none"
    plt.rcParams["font.family"] = "sans-serif"
    plt.rcParams["font.sans-serif"] = ["DejaVu Sans", "Arial", "Helvetica"]
    plt.rcParams["font.size"] = 10.5
    plt.rcParams["axes.linewidth"] = 1.2

    has_ref = len(references) > 0
    fig_h = 6.4 if has_ref else 4.8
    fig = plt.figure(figsize=(8.4, fig_h), dpi=dpi)

    if has_ref:
        gs = gridspec.GridSpec(2, 1, height_ratios=[3.6, max(1.15, 0.72 * len(references))], hspace=0.06)
        ax_main = fig.add_subplot(gs[0])
        ax_ref = fig.add_subplot(gs[1], sharex=ax_main)
    else:
        ax_main = fig.add_subplot(1, 1, 1)
        ax_ref = None

    x_min, x_max = manifest["x_range"]
    x_span = max(x_max - x_min, 1.0)
    y_max_all = 1.0
    for s in series_data:
        offset = s["offset"]
        ys_shifted = [y + offset for y in s["y_plot"]]
        ax_main.plot(s["x"], ys_shifted, color=s["color"], linewidth=1.35, label=s["name"])
        top = max(ys_shifted) if ys_shifted else offset + 1.0
        y_max_all = max(y_max_all, top)
        if len(series_data) > 1:
            lbl_y = offset + (max(s["y_plot"]) * 0.18 if s["y_plot"] else 5.0)
            ax_main.text(
                x_max - x_span * 0.015,
                lbl_y,
                s["name"],
                color=s["color"],
                fontsize=10.0,
                fontweight="bold",
                ha="right",
                va="bottom",
            )

    for ann in placed_annotations:
        y_max_all = max(y_max_all, float(ann["label_y"]) + 10.0)
        ann_color = ann.get("color") or "#111111"
        marker = str(ann.get("marker") or "")
        lbl_str = f"{marker} {ann['label']}".strip() if marker else str(ann["label"])
        if ann.get("needs_leader"):
            ax_main.annotate(
                lbl_str,
                xy=(float(ann["two_theta"]), float(ann["peak_y"])),
                xytext=(float(ann["label_x"]), float(ann["label_y"])),
                ha="center",
                va="bottom",
                fontsize=10.0,
                color=ann_color,
                arrowprops={"arrowstyle": "-", "color": "#666666", "lw": 0.7, "ls": "--"},
            )
        else:
            ax_main.text(
                float(ann["label_x"]),
                float(ann["label_y"]),
                lbl_str,
                ha="center",
                va="bottom",
                fontsize=10.0,
                color=ann_color,
            )

    major_step = 5.0 if x_span <= 90.0 else 10.0
    minor_step = 1.0 if major_step == 5.0 else 2.0
    ax_main.xaxis.set_major_locator(MultipleLocator(major_step))
    ax_main.xaxis.set_minor_locator(MultipleLocator(minor_step))

    ax_main.set_xlim(x_min, x_max)
    ax_main.set_ylim(-y_max_all * 0.03, y_max_all * 1.18)
    ax_main.set_ylabel(manifest.get("y_label", "Intensity (a.u.)"), fontsize=12, fontweight="bold")
    if manifest.get("hide_y_ticks", len(series_data) > 1):
        ax_main.set_yticks([])
    ax_main.tick_params(axis="x", which="major", labelsize=10.5, direction="in", top=True, length=5.5)
    ax_main.tick_params(axis="x", which="minor", direction="in", top=True, length=3.0)
    ax_main.tick_params(axis="y", labelsize=10.5, direction="in", right=True)

    # Quantitative summary inset box (radiation, Scherrer D, phase wt%)
    rad_text = f"{manifest['radiation_label']} (λ = {manifest['wavelength_angstrom']:.4f} Å)"
    summary_lines = manifest.get("summary_box") or [rad_text]
    box_text = "\n".join(str(line) for line in summary_lines)
    ax_main.text(
        0.985,
        0.96,
        box_text,
        transform=ax_main.transAxes,
        ha="right",
        va="top",
        fontsize=9.2,
        color="#1a1a1a",
        bbox={"boxstyle": "round,pad=0.35", "facecolor": "#fafafa", "edgecolor": "#bbbbbb", "lw": 0.8},
    )

    if manifest.get("title"):
        ax_main.set_title(manifest["title"], fontsize=12.5, fontweight="bold", pad=10)

    x_label = manifest.get("x_label", "2θ (°)")

    if ax_ref is not None:
        plt.setp(ax_main.get_xticklabels(), visible=False)
        n_refs = len(references)
        band = 125.0
        for r_idx, ref in enumerate(references):
            base = (n_refs - 1 - r_idx) * band
            color = ref.get("color") or REF_PALETTE[r_idx % len(REF_PALETTE)]
            marker = str(ref.get("marker") or "")
            last_hkl_x = -1e9
            for peak in sorted(ref.get("peaks", []), key=lambda p: float(p["two_theta"])):
                pt = float(peak["two_theta"])
                if x_min <= pt <= x_max:
                    rel_i = max(0.0, min(100.0, float(peak.get("rel_intensity", 50.0))))
                    ax_ref.vlines(pt, base, base + rel_i, color=color, linewidth=1.35)
                    hkl = peak.get("hkl")
                    if hkl and (pt - last_hkl_x) >= x_span * 0.065 and rel_i >= 18.0:
                        ax_ref.text(
                            pt,
                            base + rel_i + 3.0,
                            str(hkl),
                            color=color,
                            fontsize=8.5,
                            ha="center",
                            va="bottom",
                        )
                        last_hkl_x = pt
            prefix = f"{marker} " if marker else ""
            ref_lbl = f"{prefix}{ref.get('phase', 'Reference')} ({ref.get('pdf_card', 'PDF')})"
            ax_ref.text(
                x_max - x_span * 0.015,
                base + 92.0,
                ref_lbl,
                color=color,
                fontsize=9.5,
                fontweight="bold",
                ha="right",
                va="top",
            )
        ax_ref.set_ylim(0, n_refs * band + 8.0)
        ax_ref.set_yticks([])
        ax_ref.set_ylabel("I/I₀", fontsize=11, fontweight="bold")
        ax_ref.set_xlabel(x_label, fontsize=12, fontweight="bold")
        ax_ref.xaxis.set_major_locator(MultipleLocator(major_step))
        ax_ref.xaxis.set_minor_locator(MultipleLocator(minor_step))
        ax_ref.tick_params(axis="x", which="major", labelsize=10.5, direction="in", top=True, length=5.5)
        ax_ref.tick_params(axis="x", which="minor", direction="in", top=True, length=3.0)
    else:
        ax_main.set_xlabel(x_label, fontsize=12, fontweight="bold")

    fig.subplots_adjust(left=0.11, right=0.97, top=0.91 if manifest.get("title") else 0.96, bottom=0.12)

    if svg_path is not None:
        svg_path.parent.mkdir(parents=True, exist_ok=True)
        fig.savefig(str(svg_path), format="svg", bbox_inches="tight", pad_inches=0.12)
    if png_path is not None:
        png_path.parent.mkdir(parents=True, exist_ok=True)
        fig.savefig(str(png_path), format="png", dpi=dpi, bbox_inches="tight", pad_inches=0.12)
    plt.close(fig)


def build_and_render(
    spec_path: Path,
    svg_out: Optional[Path],
    png_out: Optional[Path],
    manifest_out: Optional[Path],
    dpi: int = 600,
    backend: str = "auto",
) -> Dict[str, Any]:
    """Load XRD render spec, compute offsets/peaks/fits/d-spacings, and export figures + manifest."""
    spec = json.loads(_read_text_any(spec_path))
    base_dir = spec_path.parent

    rad_label, wavelength = resolve_wavelength(
        spec.get("radiation"),
        spec.get("wavelength_angstrom"),
    )
    normalize_mode = spec.get("normalize", "max100")
    gap_ratio = float(spec.get("stack_gap_ratio", 0.25))
    do_fit = bool(spec.get("fit_peaks", False))
    fit_profile = str(spec.get("fit_profile", "pseudo_voigt"))

    series_specs = spec.get("series", [])
    if not series_specs:
        raise ValueError("Spec must contain at least one entry in 'series'.")

    series_data: List[Dict[str, Any]] = []
    for idx, s_spec in enumerate(series_specs):
        raw_path_str = s_spec.get("data_path") or s_spec.get("path")
        if raw_path_str:
            p = Path(raw_path_str)
            if not p.is_absolute():
                p = (base_dir / p).resolve()
            xs, ys_raw = load_xrd_scan(p)
            resolved_path = str(raw_path_str)
        elif "two_theta" in s_spec and "intensity" in s_spec:
            xs = [float(v) for v in s_spec["two_theta"]]
            ys_raw = [float(v) for v in s_spec["intensity"]]
            resolved_path = None
        else:
            raise ValueError(f"Series[{idx}] requires 'data_path' or inline 'two_theta'+'intensity'.")

        ys_plot = normalize_series_y(ys_raw, mode=normalize_mode)
        detected = detect_peaks(xs, ys_raw)
        for pk in detected:
            pk["d_angstrom"] = round(bragg_d_spacing(pk["two_theta"], wavelength), 4)

        fit_report = None
        if do_fit and detected:
            fit_report = fit_xrd_peaks(xs, ys_raw, detected, wavelength, profile=fit_profile)

        series_data.append(
            {
                "id": s_spec.get("id") or f"series_{idx + 1}",
                "name": s_spec.get("name") or f"Sample {idx + 1}",
                "data_path": resolved_path,
                "color": s_spec.get("color") or PUB_PALETTE[idx % len(PUB_PALETTE)],
                "x": xs,
                "y_raw": ys_raw,
                "y_plot": ys_plot,
                "requested_offset": s_spec.get("offset"),
                "detected_peaks": detected,
                "profile_fit": fit_report,
            }
        )

    offsets = compute_stacked_offsets(
        [s["y_plot"] for s in series_data],
        gap_ratio=gap_ratio,
        explicit_offsets=[s["requested_offset"] for s in series_data],
    )
    for s, off in zip(series_data, offsets):
        s["offset"] = off

    if spec.get("x_range") and len(spec["x_range"]) == 2:
        x_min, x_max = float(spec["x_range"][0]), float(spec["x_range"][1])
    else:
        x_min = min(min(s["x"]) for s in series_data)
        x_max = max(max(s["x"]) for s in series_data)

    series_by_id = {s["id"]: s for s in series_data}
    series_by_name = {s["name"]: s for s in series_data}
    raw_anns = spec.get("annotations", [])
    prepared_anns: List[Dict[str, Any]] = []
    for ann in raw_anns:
        target_ref = ann.get("series_id") or ann.get("series")
        target_s = (
            series_by_id.get(target_ref)
            or series_by_name.get(target_ref)
            or series_data[-1]
        )
        tt = float(ann["two_theta"])
        y_local = interpolate_y_at(target_s["x"], target_s["y_plot"], tt)
        peak_y = y_local + target_s["offset"]
        d_val = ann.get("d_angstrom")
        if d_val is None:
            d_val = round(bragg_d_spacing(tt, wavelength), 4)
        prepared_anns.append(
            {
                "series_id": target_s["id"],
                "two_theta": tt,
                "d_angstrom": float(d_val),
                "label": str(ann.get("hkl") or ann.get("label") or ""),
                "kind": ann.get("kind", "hkl"),
                "marker": ann.get("marker", ""),
                "color": ann.get("color", ""),
                "peak_y": round(peak_y, 4),
            }
        )

    y_top = max((max(s["y_plot"]) + s["offset"] for s in series_data), default=100.0)
    placed_anns = place_peak_labels(prepared_anns, x_min, x_max, y_top)

    references = spec.get("references", [])
    hide_y_ticks = spec.get("hide_y_ticks", len(series_data) > 1)

    manifest: Dict[str, Any] = {
        "schema": "xrd_render_manifest_v2",
        "title": spec.get("title", ""),
        "radiation_label": rad_label,
        "wavelength_angstrom": wavelength,
        "x_label": spec.get("x_label", "2θ (°)"),
        "y_label": spec.get("y_label", "Intensity (a.u.)"),
        "x_range": [round(x_min, 4), round(x_max, 4)],
        "hide_y_ticks": bool(hide_y_ticks),
        "normalize": normalize_mode,
        "dpi": dpi,
        "summary_box": spec.get("summary_box"),
        "series": [
            {
                "id": s["id"],
                "name": s["name"],
                "data_path": s["data_path"],
                "color": s["color"],
                "offset": s["offset"],
                "y_min": round(min(s["y_plot"]), 4),
                "y_max": round(max(s["y_plot"]), 4),
                "point_count": len(s["x"]),
                "x_min": round(min(s["x"]), 4),
                "x_max": round(max(s["x"]), 4),
                "detected_peaks": s["detected_peaks"],
                "profile_fit": s["profile_fit"],
            }
            for s in series_data
        ],
        "references": references,
        "annotations": placed_anns,
        "outputs": {
            "svg": str(svg_out) if svg_out else None,
            "png": str(png_out) if png_out else None,
        },
    }

    use_mpl = backend == "matplotlib"
    if backend == "auto":
        try:
            import matplotlib  # noqa: F401

            use_mpl = True
        except ImportError:
            use_mpl = False

    if use_mpl:
        render_matplotlib(manifest, series_data, references, placed_anns, svg_out, png_out, dpi=dpi)
        manifest["backend_used"] = "matplotlib"
    else:
        if svg_out is not None:
            render_svg_stdlib(manifest, series_data, references, placed_anns, svg_out)
        if png_out is not None:
            raise RuntimeError("PNG export requires matplotlib; install matplotlib or omit --png.")
        manifest["backend_used"] = "stdlib_svg"

    if manifest_out is not None:
        manifest_out.parent.mkdir(parents=True, exist_ok=True)
        manifest_out.write_text(json.dumps(manifest, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")

    return manifest


def main(argv: Optional[Sequence[str]] = None) -> int:
    parser = argparse.ArgumentParser(description="XRD Pattern Publication Renderer & Profile Fitter (R2)")
    parser.add_argument("--spec", required=True, help="Path to XRD render spec JSON")
    parser.add_argument("--svg", help="Output editable SVG path")
    parser.add_argument("--png", help="Output 600 DPI PNG path")
    parser.add_argument("--manifest", "-o", help="Output render_manifest.json path")
    parser.add_argument("--dpi", type=int, default=600, help="PNG DPI (default: 600)")
    parser.add_argument(
        "--backend",
        choices=["auto", "matplotlib", "stdlib"],
        default="auto",
        help="Rendering backend (default: auto)",
    )
    args = parser.parse_args(argv)

    manifest = build_and_render(
        spec_path=Path(args.spec),
        svg_out=Path(args.svg) if args.svg else None,
        png_out=Path(args.png) if args.png else None,
        manifest_out=Path(args.manifest) if args.manifest else None,
        dpi=args.dpi,
        backend=args.backend,
    )
    print(json.dumps({"status": "ok", "backend": manifest["backend_used"], "series_count": len(manifest["series"])}))
    return 0




# --- real-scenario robustness (added 2026-12-09): encoding fallback for input text -------------
# UTF-8 is tried first, so every input that decoded before decodes to the identical string.
# Only when UTF-8 fails do we fall back to the encodings common in Chinese research files.
def _read_text_any(path, encoding="utf-8"):
    import io as _io
    raw = _io.open(path, "rb").read()
    try:
        return raw.decode("utf-8")
    except UnicodeDecodeError:
        pass
    for enc in ("gb18030", "cp1252", "latin-1"):
        try:
            return raw.decode(enc)
        except UnicodeDecodeError:
            continue
    return raw.decode("utf-8", errors="replace")


def _open_any(path, encoding="utf-8"):
    import io as _io
    return _io.StringIO(_read_text_any(path))
# --- end encoding fallback -------------------------------------------------------------------

if __name__ == "__main__":
    sys.exit(main())
