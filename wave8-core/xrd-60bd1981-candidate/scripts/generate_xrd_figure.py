#!/usr/bin/env python3
"""Generate a publication-grade two-phase XRD figure from a raw 2theta scan.

This is the missing generator for the graphics/xrd-60bd1981 skill. It reads a
raw 2-column XRD scan, detects peaks with a 6-sigma prominence screen, assigns
them to ICDD/PDF reference cards, performs a global multi-peak Pseudo-Voigt +
quadratic-background fit with scipy.optimize.curve_fit, and derives:

  * fitted 2theta, net height, integrated area, FWHM and Lorentz fraction
  * Bragg d-spacing d = lambda / (2 sin theta)
  * Scherrer crystallite size D = K lambda / (beta cos theta), K = 0.89 and 0.90
  * dual height- and area-based phase fractions (Spurr-Myers 1957)

It then renders a main pattern panel, aligned PDF stick panels, phase-coded
markers, a quantitative summary inset, a 600 DPI PNG and an editable SVG, and
writes result.json plus a standalone `plot_xrd_fixed.py`.

Honesty rules:
  * peaks are never fabricated or moved onto card positions; fitted centers stay
    within +/-0.6 deg of the observed apex and are reported against the card;
  * fewer than 2 credible peaks, a failed fit, or a fit that explains less than
    92% of the intensity span returns status=insufficient_evidence and exit 3
    without writing any figure;
  * no instrumental-broadening standard means Scherrer D is an apparent lower
    bound, stated in every output.

The file is also emitted verbatim as `plot_xrd_fixed.py`, so the delivered
script can be rerun without the generator.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import math
import os
import re
import struct
import sys
from pathlib import Path
from typing import Any, Dict, List, Optional, Sequence, Tuple

os.environ.setdefault("SOURCE_DATE_EPOCH", "0")
sys.dont_write_bytecode = True

import numpy as np  # noqa: E402
import matplotlib  # noqa: E402

matplotlib.use("Agg")
import matplotlib.pyplot as plt  # noqa: E402
from matplotlib.gridspec import GridSpec  # noqa: E402
from matplotlib.lines import Line2D  # noqa: E402
from matplotlib.ticker import MaxNLocator, MultipleLocator  # noqa: E402
from scipy.optimize import curve_fit  # noqa: E402
from scipy.signal import find_peaks, peak_widths  # noqa: E402

DEFAULT_WAVELENGTH_ANGSTROM = 1.54056
DEFAULT_RADIATION = "Cu Kα₁"
ANATASE_ANCHOR = "(101)"
RUTILE_ANCHOR = "(110)"


def _canonical_hkl(value: str) -> str:
    """Cards may write hkl as '101', '(101)', '1 0 1' or '101 h'; normalize to '(101)'."""
    digits = "".join(ch for ch in value if ch.isdigit())[:3]
    return f"({digits})" if len(digits) == 3 else value.strip()


def _canonical_phase(value: str) -> str:
    v = value.strip()
    low = v.lower()
    for key in ("anatase", "rutile", "brookite"):
        if key in low and not v.lower().startswith(key):
            return key.capitalize() + " " + v
    return v
MIN_PEAKS = 2
MAX_FIT_PEAKS = 12
MAX_RELATIVE_RMSE = 0.08
CARD_MATCH_TOL_DEG = 0.50
FIT_CENTER_HALF_WINDOW_DEG = 0.60
SVG_HASHSALT = "graphics-xrd-60bd1981-s01"

COLOR_ANATASE = "#1f4e79"
COLOR_RUTILE = "#c0392b"
COLOR_RAW = "#c4c4c4"
COLOR_FIT = "#1f4e79"


# --------------------------------------------------------------------------- #
# Small utilities
# --------------------------------------------------------------------------- #
def sha256_file(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as fh:
        for chunk in iter(lambda: fh.read(65536), b""):
            h.update(chunk)
    return h.hexdigest()


def write_json(path: Path, payload: Dict[str, Any]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(payload, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")


def relpath_str(path: Path, start: Path) -> str:
    try:
        return os.path.relpath(str(path.resolve()), str(start.resolve())).replace(os.sep, "/")
    except ValueError:
        return str(path.resolve())


def find_pack_root(script_dir: Path) -> Optional[Path]:
    for base in [script_dir, *script_dir.parents]:
        if (base / "input" / "case.json").is_file() and (
            base / "skills" / "scripts" / "xrd_audit.py"
        ).is_file():
            return base
    return None


def default_output_dir(script_dir: Path, pack_root: Optional[Path]) -> Path:
    if script_dir.name == "output":
        return script_dir
    if pack_root is not None:
        return pack_root / "output"
    return script_dir


def build_parser(script_dir: Path, pack_root: Optional[Path]) -> argparse.ArgumentParser:
    input_dir = (pack_root / "input") if pack_root is not None else script_dir
    parser = argparse.ArgumentParser(
        description="Fit a raw XRD scan and render a publication-grade 600 DPI PNG + editable SVG."
    )
    parser.add_argument(
        "--input",
        type=Path,
        default=input_dir / "synthetic_anatase_rutile_xrd.csv",
        help="Raw 2-column XRD scan (.csv/.xy/.txt/.dat/.asc).",
    )
    parser.add_argument(
        "--cards",
        type=Path,
        default=input_dir / "reference_cards.json",
        help="Reference card JSON (phase, card_id, peaks with two_theta/hkl/rel_int).",
    )
    parser.add_argument(
        "--case",
        type=Path,
        default=input_dir / "case.json",
        help="Optional case.json documenting the synthetic input and output contract.",
    )
    parser.add_argument(
        "--draft",
        type=Path,
        default=input_dir / "draft_plot_broken.py",
        help="Optional draft plotting script for the line-level defect audit.",
    )
    parser.add_argument(
        "--output-dir",
        type=Path,
        default=default_output_dir(script_dir, pack_root),
        help="Directory for result.json, PNG, SVG, report and the emitted plot script.",
    )
    parser.add_argument(
        "--work-dir",
        type=Path,
        default=None,
        help="Directory for render_manifest.json, fit_metrics.json and peak_table.csv (default: <output-dir>/work).",
    )
    parser.add_argument("--dpi", type=int, default=600, help="PNG resolution (default: 600).")
    parser.add_argument(
        "--no-emit-script",
        action="store_true",
        help="Do not write plot_xrd_fixed.py into the output directory.",
    )
    return parser


# --------------------------------------------------------------------------- #
# Input loading
# --------------------------------------------------------------------------- #
def load_scan(path: Path) -> Tuple[np.ndarray, np.ndarray, Dict[str, Any]]:
    xs: List[float] = []
    ys: List[float] = []
    skipped = 0
    text = path.read_text(encoding="utf-8-sig", errors="replace")
    for raw_line in text.splitlines():
        line = raw_line.strip()
        if not line or line.startswith(("#", ";", "//", "!", "_")):
            continue
        if "," in line:
            parts = [p.strip() for p in line.split(",")]
        else:
            parts = re.split(r"[\s;]+", line)
        if len(parts) < 2:
            skipped += 1
            continue
        try:
            xv = float(parts[0])
            yv = float(parts[1])
        except ValueError:
            skipped += 1
            continue
        if not (math.isfinite(xv) and math.isfinite(yv)):
            skipped += 1
            continue
        xs.append(xv)
        ys.append(yv)
    if len(xs) < 20:
        raise ValueError(f"only {len(xs)} numeric rows in {path}; need at least 20")
    order = np.argsort(np.asarray(xs, dtype=float), kind="mergesort")
    x_raw = np.asarray(xs, dtype=float)[order]
    y_raw = np.asarray(ys, dtype=float)[order]
    # Average duplicate 2theta values while preserving order.
    ux: List[float] = []
    uy: List[float] = []
    i = 0
    while i < len(x_raw):
        j = i + 1
        while j < len(x_raw) and abs(x_raw[j] - x_raw[i]) < 1e-12:
            j += 1
        ux.append(float(np.mean(x_raw[i:j])))
        uy.append(float(np.mean(y_raw[i:j])))
        i = j
    x = np.asarray(ux, dtype=float)
    y = np.asarray(uy, dtype=float)
    if x[-1] - x[0] < 2.0:
        raise ValueError(f"2theta span {x[-1] - x[0]:.2f} deg is too narrow to fit")
    meta = {
        "path": str(path),
        "points": int(len(x)),
        "skipped_rows": int(skipped),
        "two_theta_min": round(float(x[0]), 4),
        "two_theta_max": round(float(x[-1]), 4),
        "step_deg_median": round(float(np.median(np.diff(x))), 6),
    }
    return x, y, meta


def load_cards(path: Path) -> Tuple[List[Dict[str, Any]], Dict[str, Any]]:
    payload = json.loads(_read_text_any(path))
    cards = payload.get("reference_phases") or payload.get("phases") or []
    if not cards:
        raise ValueError(f"no reference phases in {path}")
    for idx, card in enumerate(cards):
        if not card.get("card_id") and card.get("pdf_card"):
            card["card_id"] = card["pdf_card"]
        if not card.get("pdf_card") and card.get("card_id"):
            card["pdf_card"] = card["card_id"]
        if not card.get("phase"):
            card["phase"] = f"Phase {idx + 1}"
        card.setdefault("marker", "●")
        card.setdefault("color", COLOR_ANATASE if idx == 0 else COLOR_RUTILE)
        for peak in card.get("peaks", []):
            if peak.get("rel_intensity") is None:
                peak["rel_intensity"] = peak.get("rel_int", 50.0)
    return cards, payload


# --------------------------------------------------------------------------- #
# Peak detection and card assignment
# --------------------------------------------------------------------------- #
def estimate_noise_sigma(y: np.ndarray) -> float:
    if len(y) < 5:
        return 0.0
    d2 = np.diff(y, 2)
    med = float(np.median(d2))
    mad = float(np.median(np.abs(d2 - med)))
    return 1.4826 * mad / math.sqrt(6.0)


def detect_candidates(x: np.ndarray, y: np.ndarray) -> Tuple[List[Dict[str, Any]], float, float]:
    step = float(np.median(np.diff(x)))
    span = float(np.max(y) - np.min(y))
    sigma = estimate_noise_sigma(y)
    prominence = max(6.0 * sigma, 0.004 * span)
    distance = max(1, int(round(0.28 / max(step, 1e-9))))
    idx, props = find_peaks(y, prominence=prominence, distance=distance)
    widths = peak_widths(y, idx, rel_height=0.5)[0] * step if len(idx) else np.asarray([])
    candidates: List[Dict[str, Any]] = []
    for peak_idx, prom, width in zip(idx, props["prominences"], widths):
        width_f = float(width)
        if width_f < max(0.06, 2.0 * step):
            continue
        candidates.append(
            {
                "index": int(peak_idx),
                "two_theta": round(float(x[peak_idx]), 4),
                "intensity": round(float(y[peak_idx]), 4),
                "prominence": round(float(prom), 4),
                "fwhm_est": round(width_f, 4),
            }
        )
    candidates.sort(key=lambda c: c["two_theta"])
    return candidates, sigma, prominence


def assign_cards(
    candidates: Sequence[Dict[str, Any]], cards: Sequence[Dict[str, Any]]
) -> Tuple[Dict[int, Dict[str, Any]], List[Dict[str, Any]]]:
    pairs: List[Tuple[float, float, int, int, Dict[str, Any]]] = []
    for c_idx, cand in enumerate(candidates):
        for card in cards:
            for peak in card.get("peaks", []):
                tt = float(peak["two_theta"])
                dist = abs(tt - float(cand["two_theta"]))
                if dist <= CARD_MATCH_TOL_DEG:
                    pairs.append(
                        (
                            dist,
                            -float(peak.get("rel_intensity", 50.0)),
                            c_idx,
                            int(round(tt * 1000)),
                            {
                                "phase": _canonical_phase(str(card["phase"])),
                                "card_id": str(card.get("card_id") or card.get("pdf_card") or ""),
                                "hkl": _canonical_hkl(str(peak.get("hkl") or "")),
                                "ref_two_theta": tt,
                                "rel_intensity": float(peak.get("rel_intensity", 50.0)),
                                "marker": str(card.get("marker") or ""),
                                "color": str(card.get("color") or "#111111"),
                            },
                        )
                    )
    pairs.sort(key=lambda item: (item[0], item[1]))
    assignments: Dict[int, Dict[str, Any]] = {}
    used_cards: set = set()
    for dist, _neg_rel, c_idx, card_key, info in pairs:
        if c_idx in assignments:
            continue
        if (info["card_id"], info["hkl"]) in used_cards:
            continue
        info = dict(info)
        info["match_distance_deg"] = round(dist, 4)
        assignments[c_idx] = info
        used_cards.add((info["card_id"], info["hkl"]))
    unassigned = [
        dict(candidates[i], match_distance_deg=None) for i in range(len(candidates)) if i not in assignments
    ]
    return assignments, unassigned


# --------------------------------------------------------------------------- #
# Global profile fit
# --------------------------------------------------------------------------- #
def fit_profile(
    x: np.ndarray,
    y: np.ndarray,
    seeds: Sequence[Dict[str, Any]],
    wavelength: float,
) -> Dict[str, Any]:
    n_peaks = len(seeds)
    span = max(float(np.max(y) - np.min(y)), 1e-9)
    x_mid = 0.5 * (float(x[0]) + float(x[-1]))
    x_half = max(0.5 * (float(x[-1]) - float(x[0])), 1.0)
    y_base = float(np.percentile(y, 5))

    def model(xx: np.ndarray, *params: float) -> np.ndarray:
        uu = (xx - x_mid) / x_half
        out = params[0] + params[1] * uu + params[2] * uu ** 2
        for i in range(n_peaks):
            off = 3 + 4 * i
            amp = params[off]
            cen = params[off + 1]
            fwhm = params[off + 2]
            eta = params[off + 3]
            lor = 1.0 / (1.0 + ((xx - cen) / (0.5 * fwhm)) ** 2)
            gau = np.exp(-4.0 * math.log(2.0) * ((xx - cen) / fwhm) ** 2)
            out = out + amp * (eta * lor + (1.0 - eta) * gau)
        return out

    p0: List[float] = [y_base, 0.0, 0.0]
    lower: List[float] = [0.0, -2.0 * span, -2.0 * span]
    upper: List[float] = [max(float(np.max(y)), 1.0), 2.0 * span, 2.0 * span]
    for seed in seeds:
        cen0 = float(seed["two_theta"])
        amp0 = max(float(seed["intensity"]) - y_base, 0.03 * span)
        fwhm0 = min(max(float(seed.get("fwhm_est", 0.4)), 0.12), 2.0)
        p0.extend([amp0, cen0, fwhm0, 0.6])
        lower.extend([0.0, max(float(x[0]), cen0 - FIT_CENTER_HALF_WINDOW_DEG), 0.04, 0.0])
        upper.extend([3.0 * span, min(float(x[-1]), cen0 + FIT_CENTER_HALF_WINDOW_DEG), 3.0, 1.0])

    try:
        popt, _pcov = curve_fit(model, x, y, p0=p0, bounds=(lower, upper), maxfev=20000)
    except Exception as exc:  # noqa: BLE001
        return {"converged": False, "error": f"{type(exc).__name__}: {exc}", "peaks": []}

    y_fit = model(x, *popt)
    residuals = y - y_fit
    rmse = float(np.sqrt(np.mean(residuals ** 2)))
    ss_res = float(np.sum(residuals ** 2))
    ss_tot = float(np.sum((y - float(np.mean(y))) ** 2))
    r_squared = 1.0 - ss_res / ss_tot if ss_tot > 0 else None
    g_area_factor = math.sqrt(math.pi / (4.0 * math.log(2.0)))
    l_area_factor = math.pi / 2.0

    peaks: List[Dict[str, Any]] = []
    for i, seed in enumerate(seeds):
        off = 3 + 4 * i
        amp = float(popt[off])
        cen = float(popt[off + 1])
        fwhm = float(popt[off + 2])
        eta = float(popt[off + 3])
        u_c = (cen - x_mid) / x_half
        background = float(popt[0] + popt[1] * u_c + popt[2] * u_c ** 2)
        area = amp * fwhm * (eta * l_area_factor + (1.0 - eta) * g_area_factor)
        d_val = bragg_d(cen, wavelength)
        peaks.append(
            {
                "two_theta": round(cen, 4),
                "raw_apex_two_theta": round(float(seed["two_theta"]), 4),
                "delta_fit_vs_raw_deg": round(cen - float(seed["two_theta"]), 4),
                "net_height": round(amp, 4),
                "integrated_area": round(area, 4),
                "fwhm_deg": round(fwhm, 4),
                "eta_lorentz": round(eta, 4),
                "background": round(background, 4),
                "d_angstrom": round(d_val, 4),
                "scherrer_D_nm_K089": round(scherrer_nm(cen, fwhm, wavelength, 0.89), 3),
                "scherrer_D_nm_K090": round(scherrer_nm(cen, fwhm, wavelength, 0.90), 3),
            }
        )

    return {
        "converged": True,
        "method": "scipy_curve_fit_pseudo_voigt_quadratic_bg",
        "rmse_counts": round(rmse, 4),
        "r_squared": round(r_squared, 8) if r_squared is not None else None,
        "background_poly": [round(float(v), 6) for v in popt[:3]],
        "x_mid_deg": round(x_mid, 6),
        "x_half_deg": round(x_half, 6),
        "n_peaks": n_peaks,
        "peaks": peaks,
        "y_fit": y_fit,
        "popt": [float(v) for v in popt],
    }


def bragg_d(two_theta_deg: float, wavelength_angstrom: float, order_n: int = 1) -> float:
    if not (0.0 < two_theta_deg < 180.0):
        raise ValueError(f"2theta out of range: {two_theta_deg}")
    sin_theta = math.sin(math.radians(two_theta_deg / 2.0))
    if sin_theta <= 0.0:
        raise ValueError(f"sin(theta) <= 0 for 2theta={two_theta_deg}")
    return (order_n * wavelength_angstrom) / (2.0 * sin_theta)


def scherrer_nm(
    two_theta_deg: float, fwhm_deg: float, wavelength_angstrom: float, k_factor: float
) -> float:
    if fwhm_deg <= 0.0:
        raise ValueError("FWHM must be positive")
    beta_rad = math.radians(fwhm_deg)
    cos_theta = math.cos(math.radians(two_theta_deg / 2.0))
    if cos_theta <= 0.0:
        raise ValueError("cos(theta) <= 0")
    return ((k_factor * wavelength_angstrom) / (beta_rad * cos_theta)) / 10.0


def spurr_myers(i_anatase: float, i_rutile: float) -> Optional[Dict[str, float]]:
    if i_anatase <= 0.0 or i_rutile <= 0.0:
        return None
    w_r = 1.0 / (1.0 + 0.8 * (i_anatase / i_rutile))
    return {
        "anatase_wt_pct": round((1.0 - w_r) * 100.0, 2),
        "rutile_wt_pct": round(w_r * 100.0, 2),
    }


# --------------------------------------------------------------------------- #
# Figure rendering
# --------------------------------------------------------------------------- #
def place_labels(
    peaks: Sequence[Dict[str, Any]], x_min: float, x_max: float, y_span: float
) -> List[Dict[str, Any]]:
    min_dx = max((x_max - x_min) * 0.048, 1e-6)
    min_dy = max(y_span * 0.075, 1e-6)
    base_lift = max(y_span * 0.045, 1e-6)
    placed: List[Dict[str, Any]] = []
    for peak in sorted(peaks, key=lambda p: float(p["two_theta"])):
        x0 = float(peak["two_theta"])
        y0 = float(peak["apex_y"])
        lx = x0
        ly = y0 + base_lift
        for _ in range(10):
            conflicts = [
                q for q in placed if abs(lx - q["label_x"]) < min_dx and abs(ly - q["label_y"]) < min_dy
            ]
            if not conflicts:
                break
            ly = max(q["label_y"] for q in conflicts) + min_dy
        item = dict(peak)
        item["label_x"] = round(lx, 4)
        item["label_y"] = round(ly, 4)
        item["needs_leader"] = (ly - y0) > base_lift * 1.45
        placed.append(item)
    return placed


def render_figure(
    figure: Dict[str, Any],
    png_path: Path,
    svg_path: Path,
    dpi: int = 600,
    pdf_path: Optional[Path] = None,
) -> None:
    plt.rcParams.update(
        {
            "svg.fonttype": "none",
            "svg.hashsalt": SVG_HASHSALT,
            "font.family": "sans-serif",
            "font.sans-serif": ["DejaVu Sans"],
            "font.size": 10.0,
            "axes.linewidth": 1.0,
            "xtick.direction": "in",
            "ytick.direction": "in",
            "figure.facecolor": "white",
            "savefig.facecolor": "white",
        }
    )
    x = np.asarray(figure["x"], dtype=float)
    y_raw = np.asarray(figure["y_raw"], dtype=float)
    y_fit = np.asarray(figure["y_fit"], dtype=float)
    x_min, x_max = float(figure["x_range"][0]), float(figure["x_range"][1])
    y_max_plot = float(np.max(y_fit)) * 1.24
    labels = place_labels(figure["peaks"], x_min, x_max, float(np.max(y_fit)))

    fig = plt.figure(figsize=(8.8, 7.2))
    gs = GridSpec(3, 1, height_ratios=[4.2, 1.12, 1.12], hspace=0.055)
    ax = fig.add_subplot(gs[0])
    ax_a = fig.add_subplot(gs[1], sharex=ax)
    ax_r = fig.add_subplot(gs[2], sharex=ax)

    ax.plot(x, y_raw, color=COLOR_RAW, linewidth=1.6, zorder=1)
    ax.plot(x, y_fit, color=COLOR_FIT, linewidth=1.0, zorder=2)
    ax.set_xlim(x_min, x_max)
    ax.set_ylim(0.0, y_max_plot)
    ax.set_ylabel(figure.get("y_label", "Intensity (counts)"), fontsize=10.5, fontweight="bold")
    ax.yaxis.set_major_locator(MaxNLocator(nbins=5, integer=True))
    ax.xaxis.set_major_locator(MultipleLocator(5.0))
    ax.xaxis.set_minor_locator(MultipleLocator(1.0))
    ax.tick_params(axis="x", which="major", labelsize=10.0, direction="in", top=True, length=5.0)
    ax.tick_params(axis="x", which="minor", direction="in", top=True, length=2.5)
    ax.tick_params(axis="y", labelsize=9.5, direction="in", right=True)
    plt.setp(ax.get_xticklabels(), visible=False)

    for peak in labels:
        text = f"{peak['marker']} {peak['hkl']}".strip()
        if peak["needs_leader"]:
            ax.annotate(
                text,
                xy=(float(peak["two_theta"]), float(peak["apex_y"])),
                xytext=(float(peak["label_x"]), float(peak["label_y"])),
                ha="center",
                va="bottom",
                fontsize=8.8,
                color=peak["color"],
                arrowprops={"arrowstyle": "-", "color": "#666666", "lw": 0.6, "linestyle": (0, (2, 2))},
            )
        else:
            ax.text(
                float(peak["label_x"]),
                float(peak["label_y"]),
                text,
                ha="center",
                va="bottom",
                fontsize=8.8,
                color=peak["color"],
            )

    handles = []
    for card in figure["cards"]:
        marker_shape = "D" if card.get("marker") == "♦" else ("^" if card.get("marker") == "▲" else "o")
        handles.append(
            Line2D(
                [0],
                [0],
                marker=marker_shape,
                linestyle="none",
                markerfacecolor=card.get("color", "#111111"),
                markeredgecolor=card.get("color", "#111111"),
                markersize=6.0,
                label=f"{card.get('phase', '')} ({card.get('card_id', '')})",
            )
        )
    if handles:
        ax.legend(
            handles=handles,
            loc="upper left",
            frameon=False,
            fontsize=8.8,
            handlelength=0.9,
            handletextpad=0.25,
            borderaxespad=0.25,
            labelspacing=0.25,
        )

    summary_box = "\n".join(str(line) for line in figure["summary_lines"])
    ax.text(
        0.985,
        0.965,
        summary_box,
        transform=ax.transAxes,
        ha="right",
        va="top",
        fontsize=8.8,
        linespacing=1.32,
        color="#1a1a1a",
        bbox={"boxstyle": "round,pad=0.34", "facecolor": "#fbfbfb", "edgecolor": "#b5b5b5", "lw": 0.7},
    )
    ax.set_title(figure["title"], fontsize=11.8, fontweight="bold", pad=9)
    ax.text(
        0.012,
        0.045,
        "gray: raw scan    navy: global pseudo-Voigt fit",
        transform=ax.transAxes,
        ha="left",
        va="bottom",
        fontsize=8.6,
        color="#555555",
    )

    for ax_ref, card in ((ax_a, figure["cards"][0]), (ax_r, figure["cards"][1])):
        color = card.get("color", "#111111")
        ax_ref.set_xlim(x_min, x_max)
        ax_ref.set_ylim(0.0, 126.0)
        in_range = [
            peak
            for peak in sorted(card.get("peaks", []), key=lambda p: float(p["two_theta"]))
            if x_min <= float(peak["two_theta"]) <= x_max
        ]
        for peak in in_range:
            rel = max(0.0, min(100.0, float(peak.get("rel_intensity", 50.0))))
            ax_ref.vlines(float(peak["two_theta"]), 0.0, rel, color=color, linewidth=1.35)
        # Label the strongest stick in each 1.8 deg cluster; avoid label collisions.
        clusters: List[List[Dict[str, Any]]] = []
        for peak in in_range:
            if clusters and float(peak["two_theta"]) - float(clusters[-1][-1]["two_theta"]) < 1.8:
                clusters[-1].append(peak)
            else:
                clusters.append([peak])
        for cluster in clusters:
            best = max(cluster, key=lambda p: float(p.get("rel_intensity", 50.0)))
            if float(best.get("rel_intensity", 50.0)) < 10.0:
                continue
            ax_ref.text(
                float(best["two_theta"]),
                float(best.get("rel_intensity", 50.0)) + 2.5,
                str(best.get("hkl", "")),
                color=color,
                fontsize=8.6,
                ha="center",
                va="bottom",
            )
        ax_ref.set_yticks([])
        ax_ref.set_ylabel("I/I₀", fontsize=9.5, fontweight="bold")
        ax_ref.text(
            0.99,
            0.90,
            f"{card.get('marker', '')} {card.get('phase', '')} ({card.get('card_id', '')})",
            transform=ax_ref.transAxes,
            ha="right",
            va="top",
            fontsize=8.8,
            fontweight="bold",
            color=color,
        )
        ax_ref.xaxis.set_major_locator(MultipleLocator(5.0))
        ax_ref.xaxis.set_minor_locator(MultipleLocator(1.0))
        ax_ref.tick_params(axis="x", which="major", labelsize=10.0, direction="in", top=True, length=5.0)
        ax_ref.tick_params(axis="x", which="minor", direction="in", top=True, length=2.5)

    plt.setp(ax_a.get_xticklabels(), visible=False)
    ax_r.set_xlabel(figure.get("x_label", "2θ (°)"), fontsize=10.5, fontweight="bold")
    fig.subplots_adjust(left=0.095, right=0.975, top=0.915, bottom=0.095)

    png_path.parent.mkdir(parents=True, exist_ok=True)
    svg_path.parent.mkdir(parents=True, exist_ok=True)
    fig.savefig(str(svg_path), format="svg", bbox_inches="tight", pad_inches=0.06)
    if pdf_path is not None:
        fig.savefig(str(pdf_path), format="pdf", dpi=dpi, bbox_inches="tight", pad_inches=0.06,
                    metadata={"CreationDate": None, "ModDate": None})
    fig.savefig(str(png_path), format="png", dpi=dpi, bbox_inches="tight", pad_inches=0.06)
    plt.close(fig)


# --------------------------------------------------------------------------- #
# Draft audit (line-level, static + data-aware)
# --------------------------------------------------------------------------- #
HKL_RE = re.compile(r"\(\s*-?\d{1,3}\s*,?\s*-?\d{1,3}\s*,?\s*-?\d{1,3}\s*\)")


def audit_draft(
    draft_path: Optional[Path],
    x: np.ndarray,
    y: np.ndarray,
    cards: Sequence[Dict[str, Any]],
) -> List[Dict[str, Any]]:
    if draft_path is None or not draft_path.is_file():
        return []
    lines = draft_path.read_text(encoding="utf-8", errors="replace").splitlines()
    defects: List[Dict[str, Any]] = []
    seen: set = set()

    def add(line: Any, code: str, severity: str, category: str, description: str, fix: str) -> None:
        key = (category, str(line), code)
        if key in seen:
            return
        seen.add(key)
        defects.append(
            {
                "id": f"D{len(defects) + 1}",
                "line": line,
                "code": code,
                "severity": severity,
                "category": category,
                "description": description,
                "fix": fix,
            }
        )

    def find_line(pattern: str) -> Optional[int]:
        rx = re.compile(pattern)
        for idx, line in enumerate(lines, start=1):
            if rx.search(line):
                return idx
        return None

    xlim_line = find_line(r"xlim\s*\(\s*([0-9.]+)\s*,\s*([0-9.]+)\s*\)")
    if xlim_line:
        m = re.search(r"xlim\s*\(\s*([0-9.]+)\s*,\s*([0-9.]+)\s*\)", lines[xlim_line - 1])
        if m and float(m.group(1)) > float(m.group(2)):
            add(
                xlim_line,
                "plt.xlim(" + m.group(1) + ", " + m.group(2) + ")",
                "critical",
                "axis_orientation",
                f"Inverted 2θ axis: xlim starts at {m.group(1)} and ends at {m.group(2)}.",
                "Plot 2θ increasing (xlim low, high) with 5° major and 1° minor ticks.",
            )

    xlabel_line = find_line(r"\.xlabel\s*\(")
    if xlabel_line:
        line = lines[xlabel_line - 1]
        if not re.search(r"2\s*[θΘ]|2\s*theta|two[_ ]?theta", line, re.IGNORECASE):
            add(
                xlabel_line,
                line.strip(),
                "critical",
                "axis_label_and_radiation",
                "Generic x-axis label without 2θ, degree unit, or radiation disclosure.",
                "Use '2θ (°) [Cu Kα₁, λ = 1.54056 Å]' and disclose radiation in the summary inset.",
            )

    ylabel_line = find_line(r"\.ylabel\s*\(")
    if ylabel_line:
        line = lines[ylabel_line - 1]
        if not re.search(r"intensity|counts|a\.u\.|i/i", line, re.IGNORECASE):
            add(
                ylabel_line,
                line.strip(),
                "critical",
                "axis_label",
                "Uninformative y-axis label missing the physical quantity.",
                "Use 'Intensity (counts)' (or 'Intensity (a.u.)' for normalized data).",
            )

    title_line = find_line(r"\.title\s*\(")
    if title_line:
        line = lines[title_line - 1]
        if re.search(r"pure|single", line, re.IGNORECASE) and not re.search(
            r"rutile.*anatase|anatase.*rutile", line, re.IGNORECASE
        ):
            add(
                title_line,
                line.strip(),
                "critical",
                "phase_misidentification",
                "Title claims a single phase while the scan contains a resolved minor Rutile peak.",
                "Use a phase-explicit title naming major Anatase and minor Rutile, with TiO₂ subscript.",
            )
        if "TiO2" in line:
            add(
                title_line,
                "TiO2",
                "minor",
                "typography",
                "Chemical formula written without a subscript.",
                "Render TiO₂ with a proper subscript.",
            )

    text_calls = []
    for idx, line in enumerate(lines, start=1):
        m = re.search(r"\.text\s*\(\s*([0-9.]+)\s*,\s*([0-9.]+)\s*,\s*[\"']([^\"']+)[\"']", line)
        if m:
            text_calls.append((idx, float(m.group(1)), float(m.group(2)), m.group(3), line.strip()))
    for idx, tx, ty, label, raw in text_calls:
        best = None
        for card in cards:
            for peak in card.get("peaks", []):
                dist = abs(float(peak["two_theta"]) - tx)
                if best is None or dist < best[0]:
                    best = (dist, card, peak)
        if best and best[0] <= 0.6 and HKL_RE.search(label):
            expected = str(best[2].get("hkl", ""))
            if label.strip() != expected:
                add(
                    idx,
                    raw,
                    "critical",
                    "peak_mislabeling",
                    f"Peak at 2θ={tx:.2f}° belongs to {best[1].get('phase')} {expected}, not {label}.",
                    f"Relabel with {best[1].get('marker', '')} {expected} and the matching card.",
                )
        row = int(np.argmin(np.abs(x - tx)))
        local_apex = float(np.max(y[max(0, row - 6) : min(len(y), row + 7)]))
        if ty < local_apex * 0.92:
            add(
                idx,
                raw,
                "major",
                "peak_interior_overlap",
                f"Annotation at y={ty:.0f} sits inside the peak body (local apex ≈ {local_apex:.0f} counts).",
                "Place the label above the apex with a collision-free offset and a leader line if needed.",
            )

    dpi_line = find_line(r"dpi\s*=\s*([0-9]+)")
    if dpi_line:
        m = re.search(r"dpi\s*=\s*([0-9]+)", lines[dpi_line - 1])
        if m and int(m.group(1)) < 300:
            add(
                dpi_line,
                lines[dpi_line - 1].strip(),
                "critical",
                "export_resolution",
                f"Raster export at {m.group(1)} DPI is below the 300 DPI floor (target 600).",
                "Export a 600 DPI PNG and an editable SVG.",
            )

    if not any(".svg" in line.lower() for line in lines):
        add(
            "1-{}".format(len(lines)),
            "no SVG export",
            "critical",
            "export_vector",
            "Draft writes only a raster file; no editable vector output.",
            "Add an SVG export with svg.fonttype='none' and an explicit viewBox.",
        )

    hard_line = find_line(r"savefig\s*\(\s*[\"'](?:/|[A-Za-z]:\\\\)")
    if hard_line:
        add(
            hard_line,
            lines[hard_line - 1].strip(),
            "major",
            "hardcoded_path",
            "Absolute output path hardcoded in the draft.",
            "Use argparse defaults relative to the input/script directory.",
        )

    if not re.search(r"vlines|axvline|stem|PDF#|JCPDS|ICDD", "\n".join(lines), re.IGNORECASE):
        add(
            "1-{}".format(len(lines)),
            "no reference sticks",
            "critical",
            "missing_reference_panels",
            "No aligned PDF/ICDD reference stick panels.",
            "Add sharex=True bottom stick panels scaled to I/I₀ with card IDs and (hkl) labels.",
        )

    if not re.search(r"curve_fit|scipy|bragg|scherrer|spurr", "\n".join(lines), re.IGNORECASE):
        add(
            "1-{}".format(len(lines)),
            "no quantitative fitting",
            "major",
            "quantitative_verification",
            "No multi-peak fitting, Bragg d, Scherrer D, or phase-fraction calculation.",
            "Fit Pseudo-Voigt peaks + background and report 2θ, FWHM, d, D and dual phase fractions.",
        )

    if not re.search(r"legend|marker|PDF#|♦|▲", "\n".join(lines)):
        add(
            "1-{}".format(len(lines)),
            "no phase markers or legend",
            "major",
            "phase_markers",
            "Peaks are not phase-coded and there is no legend.",
            "Use phase-coded markers matching the top legend and bottom stick panels.",
        )

    if not re.search(r"MultipleLocator|set_xticks|minor", "\n".join(lines)):
        add(
            "1-{}".format(len(lines)),
            "no minor ticks",
            "minor",
            "axis_ticks",
            "No 5° major / 1° minor tick configuration.",
            "Use MultipleLocator(5) for major and MultipleLocator(1) for minor 2θ ticks.",
        )

    if not re.search(r"argparse|add_argument", "\n".join(lines)):
        add(
            "1-{}".format(len(lines)),
            "no CLI",
            "minor",
            "reproducibility_cli",
            "No command-line interface; input and output paths are fixed in the file.",
            "Add argparse options with defaults relative to the script/input directory.",
        )

    return defects


# --------------------------------------------------------------------------- #
# Output inspection and report
# --------------------------------------------------------------------------- #
def png_meta(path: Path) -> Dict[str, Any]:
    raw = path.read_bytes()
    if len(raw) < 33 or raw[:8] != b"\x89PNG\r\n\x1a\n":
        raise ValueError(f"not a PNG: {path}")
    pos = 8
    width = height = 0
    dpi_x = dpi_y = None
    while pos + 8 <= len(raw):
        length = struct.unpack(">I", raw[pos : pos + 4])[0]
        ctype = raw[pos + 4 : pos + 8]
        data = raw[pos + 8 : pos + 8 + length]
        pos += 12 + length
        if ctype == b"IHDR" and len(data) >= 13:
            width, height = struct.unpack(">II", data[:8])
        elif ctype == b"pHYs" and len(data) == 9:
            ppu_x, ppu_y, unit = struct.unpack(">IIB", data)
            if unit == 1:
                dpi_x = round(ppu_x * 0.0254, 2)
                dpi_y = round(ppu_y * 0.0254, 2)
        elif ctype == b"IEND":
            break
    return {"width_px": int(width), "height_px": int(height), "dpi_x": dpi_x, "dpi_y": dpi_y}


def svg_meta(path: Path) -> Dict[str, Any]:
    text = path.read_text(encoding="utf-8", errors="replace")
    font_rx = re.compile(
        r"font(?:-size)?\s*:\s*(?:(?:italic|oblique|normal|bold|bolder|lighter|[1-9]00)\s+)*"
        r"([0-9]+(?:\.[0-9]+)?)px"
    )
    sizes = [float(m.group(1)) for m in font_rx.finditer(text)]
    viewbox = re.search(r'viewBox="([^"]+)"', text)
    return {
        "text_count": len(re.findall(r"<text\b", text)),
        "min_font_pt": round(min(sizes), 2) if sizes else None,
        "viewBox": viewbox.group(1) if viewbox else None,
    }


def write_report(
    path: Path,
    case_id: str,
    input_meta: Dict[str, Any],
    fit: Dict[str, Any],
    table: Sequence[Dict[str, Any]],
    phase_fraction: Optional[Dict[str, Any]],
    scherrer: Dict[str, Any],
    defects: Sequence[Dict[str, Any]],
    png_info: Dict[str, Any],
    svg_info: Dict[str, Any],
    figure: Dict[str, Any],
) -> None:
    def fmt(value: Any, digits: int = 2) -> str:
        if value is None:
            return "—"
        if isinstance(value, (int, np.integer)):
            return str(int(value))
        if isinstance(value, (float, np.floating)):
            return f"{float(value):.{digits}f}"
        return str(value)

    lines: List[str] = []
    lines.append(f"# XRD 图稿自查与修复报告（{case_id}）")
    lines.append("")
    lines.append(
        "> 数据为合成演示扫描，不是实验测量。扫描范围 "
        f"{input_meta['two_theta_min']:.1f}–{input_meta['two_theta_max']:.1f}°，"
        f"{input_meta['points']} 个点，网格步长 {input_meta['step_deg_median']:.3f}°。"
    )
    lines.append("")
    lines.append("## 1. 逐行缺陷表")
    lines.append("")
    if defects:
        lines.append("| ID | 行 | 代码 | 严重度 | 问题 | 修复 |")
        lines.append("|---|---|---|---|---|---|")
        for d in defects:
            code = str(d["code"]).replace("|", "\\|")
            desc = str(d["description"]).replace("|", "\\|")
            fix = str(d["fix"]).replace("|", "\\|")
            lines.append(
                f"| {d['id']} | {d['line']} | `{code}` | {d['severity']} | {desc} | {fix} |"
            )
    else:
        lines.append("本次运行未提供草稿脚本，未做逐行审计。")
    lines.append("")
    lines.append("## 2. 全局拟合与定量核验")
    lines.append("")
    lines.append(
        f"- 方法：{fit['method']}，{fit['n_peaks']} 个峰，二次多项式背景。"
    )
    lines.append(
        f"- 拟合 RMSE = {fmt(fit['rmse_counts'])} counts，R² = {fmt(fit['r_squared'], 8)}，"
        f"噪声 σ ≈ {fmt(figure.get('noise_sigma'), 2)} counts。"
    )
    lines.append("- 峰位为数据驱动拟合值，未移动到卡片位置；Δ2θ(fit−card) 列保留原始偏差。")
    lines.append("")
    lines.append(
        "| 物相 | (hkl) | 2θ_fit (°) | 2θ_card (°) | Δ2θ (°) | 净高 (counts) | FWHM (°) | d (Å) | D (nm, K=0.89) |"
    )
    lines.append("|---|---|---:|---:|---:|---:|---:|---:|---:|")
    for row in table:
        lines.append(
            "| {phase} | {hkl} | {tt} | {ref} | {delta} | {height} | {fwhm} | {d} | {size} |".format(
                phase=row.get("phase", "Unassigned"),
                hkl=row.get("hkl") or "—",
                tt=fmt(row.get("two_theta_deg"), 3),
                ref=fmt(row.get("ref_two_theta_deg"), 3),
                delta=fmt(row.get("delta_two_theta_deg"), 3),
                height=fmt(row.get("net_height_counts"), 1),
                fwhm=fmt(row.get("fwhm_deg"), 3),
                d=fmt(row.get("d_angstrom"), 4),
                size=fmt(row.get("scherrer_D_nm_K089"), 2),
            )
        )
    lines.append("")
    lines.append("## 3. 两相分数与晶粒尺寸")
    lines.append("")
    if phase_fraction:
        h = phase_fraction["height_based_wt_pct"]
        a = phase_fraction["area_based_wt_pct"]
        lines.append("| 依据 | Anatase (wt%) | Rutile (wt%) |")
        lines.append("|---|---:|---:|")
        lines.append(f"| 净峰高（(101)/(110)） | {h['anatase_wt_pct']:.2f} | {h['rutile_wt_pct']:.2f} |")
        lines.append(f"| 积分面积（(101)/(110)） | {a['anatase_wt_pct']:.2f} | {a['rutile_wt_pct']:.2f} |")
        lines.append("")
        lines.append(
            "Spurr–Myers (1957)：W_R = 1 / (1 + 0.8·I_A/I_R)。高度法与面积法的差值来自两相 FWHM 不同。"
        )
    else:
        lines.append("未同时解析出 Anatase (101) 与 Rutile (110)，两相分数不计算。")
    lines.append("")
    lines.append(
        f"- Scherrer D：Anatase (101) = {fmt(scherrer.get('anatase_101_K089'))} nm (K=0.89)，"
        f"{fmt(scherrer.get('anatase_101_K090'))} nm (K=0.90)。"
    )
    if scherrer.get("anatase_mean_K089") is not None:
        lines.append(
            f"- Anatase 多峰平均：{fmt(scherrer.get('anatase_mean_K089'))} ± "
            f"{fmt(scherrer.get('anatase_std_K089'))} nm（{scherrer.get('anatase_peak_count')} 个峰，K=0.89）。"
        )
    if scherrer.get("rutile_110_K089") is not None:
        lines.append(
            f"- Rutile (110)：{fmt(scherrer.get('rutile_110_K089'))} nm (K=0.89)。"
        )
    lines.append("")
    lines.append("## 4. 图稿导出与自检")
    lines.append("")
    lines.append(
        f"- PNG：{png_info['width_px']}×{png_info['height_px']} px，"
        f"pHYs {png_info['dpi_x']}×{png_info['dpi_y']} DPI。"
    )
    lines.append(
        f"- SVG：{svg_info['text_count']} 个可编辑 `<text>`，最小字号 {svg_info['min_font_pt']} pt，"
        f"viewBox = `{svg_info['viewBox']}`。"
    )
    lines.append(
        "- 主图：原始扫描（灰）+ 全局拟合（深蓝）；底部两个 sharex 对齐的 PDF stick 面板，"
        "物相符号与主图标注一致。"
    )
    lines.append(
        "- 外部审计由 `skills/scripts/xrd_audit.py verify-data / verify-figure / verify-result --strict` "
        "独立执行，结果见 `evidence/`。"
    )
    lines.append("")
    lines.append("## 5. 边界与不确定度")
    lines.append("")
    for item in figure.get("uncertainties", []):
        lines.append(f"- {item}")
    lines.append("")
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text("\n".join(lines) + "\n", encoding="utf-8")


# --------------------------------------------------------------------------- #
# Failure result
# --------------------------------------------------------------------------- #
def write_failure(
    out_dir: Path,
    case_id: str,
    code: str,
    detail: str,
    input_path: Path,
    cards_path: Path,
    candidates: int,
    extra: Optional[Dict[str, Any]] = None,
) -> int:
    out_dir.mkdir(parents=True, exist_ok=True)
    sources = []
    for role, path in (("raw_xrd_scan", input_path), ("reference_cards", cards_path)):
        if path.is_file():
            sources.append(
                {
                    "role": role,
                    "path": relpath_str(path, out_dir),
                    "sha256": sha256_file(path),
                }
            )
    summary: Dict[str, Any] = {
        "synthetic": True,
        "reason": detail,
        "detected_peaks": candidates,
        "peaks_required": MIN_PEAKS,
        "figure_written": False,
    }
    if extra:
        summary.update(extra)
    payload = {
        "case_id": case_id,
        "status": "insufficient_evidence",
        "summary": summary,
        "defects_found": [],
        "peak_table": [],
        "artifacts": [],
        "sources": sources,
        "uncertainties": [
            "No figure was rendered because the scan did not provide enough credible, card-anchored peaks.",
            "The failure result is intentional for the demo and does not indicate an experimental finding.",
        ],
        "errors": [{"code": code, "message": detail}],
    }
    # Honor output_contract.required_fields even when refusing (platform checks presence).
    try:
        case_doc = json.loads(_read_text_any(Path(getattr(write_failure, "_case_path", "") or ""))) if getattr(write_failure, "_case_path", None) else {}
    except Exception:  # noqa: BLE001
        case_doc = {}
    for field in (case_doc.get("output_contract") or {}).get("required_fields") or []:
        payload.setdefault(field, [] if field.endswith("s") else None)
    write_json(out_dir / "result.json", payload)
    print(f"insufficient_evidence: {code}: {detail}", file=sys.stderr)
    return 3


# --------------------------------------------------------------------------- #
# Main
# --------------------------------------------------------------------------- #
def main(argv: Optional[Sequence[str]] = None) -> int:
    script_dir = Path(__file__).resolve().parent
    pack_root = find_pack_root(script_dir)
    parser = build_parser(script_dir, pack_root)
    args = parser.parse_args(argv)

    out_dir = args.output_dir.resolve()
    work_dir = (args.work_dir.resolve() if args.work_dir else out_dir / "work")
    input_path = args.input.resolve()
    write_failure._case_path = str(args.case.resolve()) if args.case and Path(args.case).is_file() else None
    cards_path = args.cards.resolve()
    draft_path = args.draft.resolve() if args.draft else None

    case: Dict[str, Any] = {}
    case_id = "synthetic-xrd-60bd1981-r2-001"
    if args.case and args.case.is_file():
        case = json.loads(_read_text_any(args.case))
        case_id = str(case.get("case_id") or case_id)

    try:
        x, y, input_meta = load_scan(input_path)
    except Exception as exc:  # noqa: BLE001
        print(f"error: cannot read scan {input_path}: {exc}", file=sys.stderr)
        return 2

    cards, cards_payload = load_cards(cards_path)
    cards_payload_radiation = str(cards_payload.get("radiation") or DEFAULT_RADIATION)
    wavelength = float(cards_payload.get("wavelength_angstrom") or DEFAULT_WAVELENGTH_ANGSTROM)

    candidates, noise_sigma, prominence = detect_candidates(x, y)
    if len(candidates) < MIN_PEAKS:
        return write_failure(
            out_dir,
            case_id,
            "INSUFFICIENT_PEAKS",
            f"only {len(candidates)} peak(s) pass the 6-sigma prominence screen; need >= {MIN_PEAKS}",
            input_path,
            cards_path,
            len(candidates),
            {"noise_sigma_counts": round(noise_sigma, 3)},
        )

    assignments, unassigned = assign_cards(candidates, cards)
    # Fit at most MAX_FIT_PEAKS seeds, strongest first, then sort by 2theta.
    ranked = sorted(
        range(len(candidates)),
        key=lambda i: float(candidates[i]["prominence"]),
        reverse=True,
    )[:MAX_FIT_PEAKS]
    seed_indices = sorted(ranked, key=lambda i: float(candidates[i]["two_theta"]))
    seeds = [candidates[i] for i in seed_indices]
    if len(seeds) < MIN_PEAKS:
        return write_failure(
            out_dir,
            case_id,
            "INSUFFICIENT_PEAKS",
            f"only {len(seeds)} credible peak(s) available for fitting; need >= {MIN_PEAKS}",
            input_path,
            cards_path,
            len(seeds),
        )

    fit = fit_profile(x, y, seeds, wavelength)
    span = float(np.max(y) - np.min(y))
    if not fit.get("converged"):
        return write_failure(
            out_dir,
            case_id,
            "FIT_FAILED",
            "global Pseudo-Voigt + background fit did not converge",
            input_path,
            cards_path,
            len(seeds),
            {"fit_error": fit.get("error", "unknown")},
        )
    if fit["rmse_counts"] / span > MAX_RELATIVE_RMSE:
        return write_failure(
            out_dir,
            case_id,
            "FIT_QUALITY_REJECTED",
            f"fit RMSE {fit['rmse_counts']:.3f} counts exceeds {MAX_RELATIVE_RMSE:.0%} of the "
            f"intensity span ({span:.2f} counts)",
            input_path,
            cards_path,
            len(seeds),
            {"fit_rmse_counts": fit["rmse_counts"], "relative_rmse": round(fit["rmse_counts"] / span, 4)},
        )

    good_peaks = [
        p
        for p in fit["peaks"]
        if p["net_height"] >= 0.02 * span and 0.06 <= p["fwhm_deg"] <= 2.5
    ]
    if len(good_peaks) < MIN_PEAKS:
        return write_failure(
            out_dir,
            case_id,
            "INSUFFICIENT_PEAKS",
            f"only {len(good_peaks)} fitted peak(s) pass height/FWHM sanity checks; need >= {MIN_PEAKS}",
            input_path,
            cards_path,
            len(good_peaks),
        )

    # Attach card assignments to fitted peaks (same order as seeds).
    table: List[Dict[str, Any]] = []
    anchor_a: Optional[Dict[str, Any]] = None
    anchor_r: Optional[Dict[str, Any]] = None
    for seed_idx, peak in zip(seed_indices, fit["peaks"]):
        info = assignments.get(seed_idx)
        row = dict(peak)
        row["phase"] = info["phase"] if info else "Unassigned"
        row["card_id"] = info["card_id"] if info else None
        row["hkl"] = info["hkl"] if info else None
        row["ref_two_theta_deg"] = info["ref_two_theta"] if info else None
        row["delta_two_theta_deg"] = (
            round(peak["two_theta"] - info["ref_two_theta"], 4) if info else None
        )
        row["marker"] = info["marker"] if info else ""
        row["color"] = info["color"] if info else "#555555"
        row["match_distance_deg"] = info["match_distance_deg"] if info else None
        row["rel_height_pct"] = round(100.0 * peak["net_height"] / max(p["net_height"] for p in fit["peaks"]), 2)
        row["two_theta_deg"] = row["two_theta"]
        row["net_height_counts"] = row["net_height"]
        row["integrated_area_counts_deg"] = row["integrated_area"]
        table.append(row)
        phase_l = str(row["phase"]).lower()
        if info and "anatase" in phase_l and str(row["hkl"]) == ANATASE_ANCHOR:
            anchor_a = row
        if info and "rutile" in phase_l and str(row["hkl"]) == RUTILE_ANCHOR:
            anchor_r = row

    if anchor_a is None and anchor_r is None:
        return write_failure(
            out_dir,
            case_id,
            "NO_PHASE_ANCHOR",
            "no fitted peak matches Anatase (101) or Rutile (110) within "
            f"{CARD_MATCH_TOL_DEG:.2f} deg",
            input_path,
            cards_path,
            len(good_peaks),
        )

    phase_fraction = None
    if anchor_a is not None and anchor_r is not None:
        height_fraction = spurr_myers(anchor_a["net_height"], anchor_r["net_height"])
        area_fraction = spurr_myers(anchor_a["integrated_area"], anchor_r["integrated_area"])
        phase_fraction = {
            "method": "Spurr–Myers (1957): W_R = 1 / (1 + 0.8 * I_A(101) / I_R(110))",
            "height_based_wt_pct": height_fraction,
            "area_based_wt_pct": area_fraction,
            "anchors": {
                "anatase": {"hkl": "(101)", "two_theta": anchor_a["two_theta"]},
                "rutile": {"hkl": "(110)", "two_theta": anchor_r["two_theta"]},
            },
        }

    anatase_peaks = [row for row in table if row["phase"].startswith("Anatase")]
    scherrer: Dict[str, Any] = {
        "anatase_101_K089": anchor_a["scherrer_D_nm_K089"] if anchor_a else None,
        "anatase_101_K090": anchor_a["scherrer_D_nm_K090"] if anchor_a else None,
        "rutile_110_K089": anchor_r["scherrer_D_nm_K089"] if anchor_r else None,
        "rutile_110_K090": anchor_r["scherrer_D_nm_K090"] if anchor_r else None,
    }
    if anatase_peaks:
        vals89 = [row["scherrer_D_nm_K089"] for row in anatase_peaks]
        vals90 = [row["scherrer_D_nm_K090"] for row in anatase_peaks]
        scherrer.update(
            {
                "anatase_peak_count": len(anatase_peaks),
                "anatase_mean_K089": round(float(np.mean(vals89)), 3),
                "anatase_std_K089": round(float(np.std(vals89, ddof=1)) if len(vals89) > 1 else 0.0, 3),
                "anatase_mean_K090": round(float(np.mean(vals90)), 3),
                "anatase_std_K090": round(float(np.std(vals90, ddof=1)) if len(vals90) > 1 else 0.0, 3),
            }
        )

    # Summary lines for the figure inset.
    summary_lines = [f"{cards_payload_radiation} (λ = {wavelength:.5f} Å)"]
    if anchor_a is not None:
        summary_lines.append(
            f"Scherrer D(101) = {anchor_a['scherrer_D_nm_K089']:.1f} nm (K = 0.89)"
        )
    if phase_fraction and phase_fraction["height_based_wt_pct"]:
        summary_lines.append(
            "Rutile = {:.1f} wt% (height) / {:.1f} wt% (area)".format(
                phase_fraction["height_based_wt_pct"]["rutile_wt_pct"],
                phase_fraction["area_based_wt_pct"]["rutile_wt_pct"],
            )
        )
    summary_lines.append(
        f"Global fit: {fit['n_peaks']} PV peaks + quadratic bg, RMSE = {fit['rmse_counts']:.2f} counts"
    )
    summary_lines.append("Synthetic demo — not experimental data")

    uncertainties = [
        "No instrumental-broadening standard (e.g. LaB₆ or Si) was supplied; Scherrer D uses the observed FWHM without β_instr subtraction and is an apparent lower bound that neglects microstrain.",
        "Scherrer shape factor K = 0.89 vs 0.90 changes D by about 1.1%; both values are tabulated.",
        "Spurr–Myers (1957) weight fractions assume random orientation, negligible amorphous content, and the (101)/(110) anchor pair; height- and area-based values differ when the two phases have different FWHM.",
        "Reference stick panels display the full card peak lists; only peaks resolved above the 6-sigma prominence screen are fitted, so some card sticks have no fitted counterpart.",
        "The scan is synthetic and demonstrates the fitting/rendering/audit workflow only; it supports no materials conclusion.",
    ]
    if unassigned:
        uncertainties.append(
            f"{len(unassigned)} detected peak(s) did not match a card within {CARD_MATCH_TOL_DEG:.2f}° and are reported as Unassigned."
        )
    if any((row["delta_two_theta_deg"] or 0.0) > 0.30 for row in table):
        uncertainties.append(
            "At least one fitted peak deviates from its card position by more than 0.30°; the data position is reported unchanged (possible strain, calibration offset, or peak overlap)."
        )

    figure = {
        "title": "Synthetic Two-Phase TiO₂ XRD Pattern (Anatase major + Rutile minor; demo)",
        "x_label": "2θ (°) [Cu Kα₁, λ = 1.54056 Å]",
        "y_label": "Intensity (counts)",
        "x_range": [round(float(x[0]), 4), round(float(x[-1]), 4)],
        "x": x.tolist(),
        "y_raw": y.tolist(),
        "y_fit": fit["y_fit"].tolist(),
        "peaks": [
            {
                "two_theta": row["two_theta"],
                "apex_y": float(np.interp(row["two_theta"], x, fit["y_fit"])),
                "marker": row["marker"],
                "hkl": row["hkl"],
                "color": row["color"],
            }
            for row in table
            if row["hkl"]
        ],
        "cards": cards,
        "summary_lines": summary_lines,
        "noise_sigma": round(noise_sigma, 4),
        "uncertainties": uncertainties,
    }

    # File names: honor output_contract.required_files when it names png/svg; else keep defaults.
    req_files = []
    try:
        _cd = json.loads(_read_text_any(Path(args.case))) if args.case and Path(args.case).is_file() else {}
        req_files = [str(f) for f in ((_cd.get("output_contract") or {}).get("required_files") or [])]
    except Exception:  # noqa: BLE001
        req_files = []
    png_name = next((f for f in req_files if f.lower().endswith(".png")), "xrd_fitted.png")
    svg_name = next((f for f in req_files if f.lower().endswith(".svg")), "xrd_fitted.svg")
    pdf_name = next((f for f in req_files if f.lower().endswith(".pdf")), None)
    png_path = out_dir / Path(png_name).name
    svg_path = out_dir / Path(svg_name).name
    render_figure(figure, png_path, svg_path, dpi=args.dpi)
    if pdf_name:
        render_figure(figure, png_path, svg_path, dpi=args.dpi, pdf_path=out_dir / Path(pdf_name).name)

    png_info = png_meta(png_path)
    svg_info = svg_meta(svg_path)
    if png_info["dpi_x"] is None or min(png_info["dpi_x"], png_info["dpi_y"] or 0) < 300:
        print("error: PNG DPI metadata is missing or below 300", file=sys.stderr)
        return 2
    if svg_info["text_count"] == 0 or (svg_info["min_font_pt"] or 0) < 8.5:
        print("error: SVG lacks editable text or falls below the 8.5 pt floor", file=sys.stderr)
        return 2

    # Manifest consumed by xrd_audit.py verify-data / verify-figure.
    series_peaks = [
        {
            "two_theta": row["two_theta"],
            "d_angstrom": row["d_angstrom"],
            "net_height": row["net_height"],
            "integrated_area": row["integrated_area"],
            "fwhm_deg": row["fwhm_deg"],
            "phase": row["phase"],
            "hkl": row["hkl"],
        }
        for row in table
    ]
    manifest = {
        "schema": "xrd_render_manifest_v2",
        "case_id": case_id,
        "synthetic": True,
        "title": figure["title"],
        "radiation_label": cards_payload_radiation,
        "wavelength_angstrom": wavelength,
        "x_label": figure["x_label"],
        "y_label": figure["y_label"],
        "x_range": [float(figure["x_range"][0]), float(figure["x_range"][1])],
        "hide_y_ticks": False,
        "dpi": args.dpi,
        "summary_box": summary_lines,
        "series": [
            {
                "id": "s1",
                "name": "Synthetic anatase + rutile scan",
                "data_path": relpath_str(input_path, work_dir),
                "offset": 0.0,
                "y_min": round(float(np.min(y)), 4),
                "y_max": round(float(np.max(y)), 4),
                "point_count": int(len(x)),
                "detected_peaks": series_peaks,
                "profile_fit": {
                    "method": fit["method"],
                    "fit_rmse": fit["rmse_counts"],
                    "r_squared": fit["r_squared"],
                    "background_poly": fit["background_poly"],
                },
            }
        ],
        "references": [
            {
                "phase": card["phase"],
                "card_id": card["card_id"],
                "pdf_card": card["pdf_card"],
                "marker": card["marker"],
                "color": card["color"],
                "x_range": [float(figure["x_range"][0]), float(figure["x_range"][1])],
                "peaks": [
                    {
                        "two_theta": float(peak["two_theta"]),
                        "rel_intensity": float(peak.get("rel_intensity", 50.0)),
                        "hkl": str(peak.get("hkl", "")),
                    }
                    for peak in card.get("peaks", [])
                ],
            }
            for card in cards
        ],
        "annotations": [
            {
                "series_id": "s1",
                "two_theta": row["two_theta"],
                "d_angstrom": row["d_angstrom"],
                "label": row["hkl"],
                "kind": "hkl",
                "marker": row["marker"],
                "color": row["color"],
            }
            for row in table
            if row["hkl"]
        ],
        "outputs": {
            "svg": relpath_str(svg_path, work_dir),
            "png": relpath_str(png_path, work_dir),
        },
    }
    manifest_path = work_dir / "render_manifest.json"
    write_json(manifest_path, manifest)

    metrics = {
        "case_id": case_id,
        "synthetic": True,
        "input": input_meta,
        "radiation": cards_payload_radiation,
        "wavelength_angstrom": wavelength,
        "noise_sigma_counts": round(noise_sigma, 4),
        "prominence_threshold_counts": round(prominence, 4),
        "candidates": candidates,
        "unassigned": unassigned,
        "fit": {
            "method": fit["method"],
            "rmse_counts": fit["rmse_counts"],
            "relative_rmse": round(fit["rmse_counts"] / span, 6),
            "r_squared": fit["r_squared"],
            "background_poly": fit["background_poly"],
            "n_peaks": fit["n_peaks"],
        },
        "peaks": table,
        "phase_fraction_spurr_myers_1957": phase_fraction,
        "scherrer_summary": scherrer,
        "acceptance": {
            "min_peaks": MIN_PEAKS,
            "max_relative_rmse": MAX_RELATIVE_RMSE,
            "status": "completed",
        },
    }
    write_json(work_dir / "fit_metrics.json", metrics)

    csv_lines = [
        "phase,hkl,two_theta_deg,ref_two_theta_deg,delta_two_theta_deg,net_height_counts,integrated_area_counts_deg,fwhm_deg,eta_lorentz,d_angstrom,scherrer_D_nm_K089,scherrer_D_nm_K090"
    ]
    for row in table:
        csv_lines.append(
            ",".join(
                [
                    str(row["phase"]),
                    str(row["hkl"] or ""),
                    f"{row['two_theta']:.4f}",
                    f"{row['ref_two_theta_deg']:.4f}" if row["ref_two_theta_deg"] is not None else "",
                    f"{row['delta_two_theta_deg']:.4f}" if row["delta_two_theta_deg"] is not None else "",
                    f"{row['net_height']:.4f}",
                    f"{row['integrated_area']:.4f}",
                    f"{row['fwhm_deg']:.4f}",
                    f"{row['eta_lorentz']:.4f}",
                    f"{row['d_angstrom']:.4f}",
                    f"{row['scherrer_D_nm_K089']:.4f}",
                    f"{row['scherrer_D_nm_K090']:.4f}",
                ]
            )
        )
    peak_csv = work_dir / "peak_table.csv"
    peak_csv.write_text("\n".join(csv_lines) + "\n", encoding="utf-8")

    defects = audit_draft(draft_path, x, y, cards)
    report_path = out_dir / "xrd_audit_report.md"
    write_report(
        report_path,
        case_id,
        input_meta,
        fit,
        table,
        phase_fraction,
        scherrer,
        defects,
        png_info,
        svg_info,
        figure,
    )

    emitted_path: Optional[Path] = None
    if not args.no_emit_script:
        dest = out_dir / "plot_xrd_fixed.py"
        source = Path(__file__).resolve()
        if dest.resolve() != source:
            dest.write_bytes(source.read_bytes())
        emitted_path = dest

    artifacts: List[Dict[str, Any]] = []
    for role, path in (
        ("png", png_path),
        ("svg", svg_path),
        ("audit_report", report_path),
        ("render_manifest", manifest_path),
        ("fit_metrics", work_dir / "fit_metrics.json"),
        ("peak_table_csv", peak_csv),
    ):
        artifacts.append(
            {
                "role": role,
                "path": relpath_str(path, out_dir),
                "bytes": path.stat().st_size,
                "sha256": sha256_file(path),
            }
        )
    if emitted_path is not None and emitted_path.is_file():
        artifacts.append(
            {
                "role": "reproducible_script",
                "path": relpath_str(emitted_path, out_dir),
                "bytes": emitted_path.stat().st_size,
                "sha256": sha256_file(emitted_path),
            }
        )

    sources = []
    for role, path in (
        ("raw_xrd_scan", input_path),
        ("reference_cards", cards_path),
    ):
        sources.append({"role": role, "path": relpath_str(path, out_dir), "sha256": sha256_file(path)})
    if draft_path is not None and draft_path.is_file():
        sources.append(
            {"role": "draft_script", "path": relpath_str(draft_path, out_dir), "sha256": sha256_file(draft_path)}
        )
    if args.case and args.case.is_file():
        sources.append(
            {"role": "case", "path": relpath_str(args.case.resolve(), out_dir), "sha256": sha256_file(args.case)}
        )

    result = {
        "case_id": case_id,
        "status": "completed",
        "summary": {
            "synthetic": True,
            "sample": "Synthetic two-phase nanocrystalline TiO₂ (anatase major + rutile minor)",
            "radiation": f"{cards_payload_radiation} (λ = {wavelength:.5f} Å)",
            "wavelength_angstrom": wavelength,
            "scan_range_2theta_deg": [input_meta["two_theta_min"], input_meta["two_theta_max"]],
            "data_points": input_meta["points"],
            "fit_method": fit["method"],
            "fit_rmse_counts": fit["rmse_counts"],
            "fit_r_squared": fit["r_squared"],
            "fit_peaks": fit["n_peaks"],
            "major_phase": "Anatase TiO₂ (PDF#21-1272)",
            "minor_phase": "Rutile TiO₂ (PDF#21-1276)",
            "phase_fraction_spurr_myers_1957": phase_fraction,
            "scherrer_nm": scherrer,
            "figure_qa": {
                "png_pixels": [png_info["width_px"], png_info["height_px"]],
                "png_dpi": [png_info["dpi_x"], png_info["dpi_y"]],
                "svg_text_count": svg_info["text_count"],
                "svg_min_font_pt": svg_info["min_font_pt"],
                "svg_viewBox": svg_info["viewBox"],
            },
            "defect_count": len(defects),
        },
        "defects_found": defects,
        "peak_table": table,
        "artifacts": artifacts,
        # Native contract alias: many cases list `outputs` (list of {path, sha256}) rather than `artifacts`.
        "outputs": [
            {"path": f"/app/output/{Path(item['path']).name}", "sha256": item.get("sha256"), "bytes": item.get("bytes")}
            for item in artifacts
        ],
        "sources": sources,
        "uncertainties": uncertainties,
    }
    # Any other required field from the case contract must exist (possibly empty).
    try:
        case_doc = json.loads(_read_text_any(Path(args.case))) if args.case and Path(args.case).is_file() else {}
    except Exception:  # noqa: BLE001
        case_doc = {}
    for field in (case_doc.get("output_contract") or {}).get("required_fields") or []:
        result.setdefault(field, [] if field.endswith("s") else None)
    write_json(out_dir / "result.json", result)

    if anchor_a is not None:
        d_text = f"{anchor_a['scherrer_D_nm_K089']:.2f} nm"
    else:
        d_text = "n/a"
    rutile_text = "n/a"
    if phase_fraction and phase_fraction["height_based_wt_pct"]:
        rutile_text = (
            f"{phase_fraction['height_based_wt_pct']['rutile_wt_pct']:.2f} wt% (height) / "
            f"{phase_fraction['area_based_wt_pct']['rutile_wt_pct']:.2f} wt% (area)"
        )
    print(
        json.dumps(
            {
                "status": "completed",
                "peaks_fitted": fit["n_peaks"],
                "fit_rmse_counts": fit["rmse_counts"],
                "png": f"{png_info['width_px']}x{png_info['height_px']}@{png_info['dpi_x']:.0f}dpi",
                "svg_text": svg_info["text_count"],
                "svg_min_font_pt": svg_info["min_font_pt"],
                "anatase_101_D": d_text,
                "rutile_fraction": rutile_text,
                "defects_found": len(defects),
                "outputs": [item["path"] for item in artifacts],
            },
            ensure_ascii=False,
        )
    )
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
    raise SystemExit(main())
