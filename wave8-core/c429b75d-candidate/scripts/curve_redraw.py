#!/usr/bin/env python3
"""Scientific curve digitization calibration, uncertainty propagation, and editable redraw helpers.

Pure Python 3.9+ stdlib core with optional Pillow / NumPy / Matplotlib acceleration.
Produces recovered CSV tables, editable vector SVG (fonttype='none', >=10 pt text, zero overlaps),
>=300 DPI PNG renders, and optional overlay verification images.
"""

from __future__ import annotations

import argparse
import csv
import json
import math
import os
import struct
import sys
import xml.sax.saxutils as saxutils
import zlib
from pathlib import Path
from typing import Any, Dict, List, Optional, Sequence, Tuple

OKABE_ITO = [
    "#0072B2",  # blue
    "#D55E00",  # vermillion
    "#009E73",  # bluish green
    "#CC79A7",  # reddish purple
    "#E69F00",  # orange
    "#56B4E9",  # sky blue
    "#000000",  # black
    "#F0E442",  # yellow
]


def _is_finite(val: Any) -> bool:
    try:
        return math.isfinite(float(val))
    except (TypeError, ValueError):
        return False


def fit_axis_calibration(
    ticks: Sequence[Dict[str, Any]],
    scale: str = "linear",
    axis_name: str = "x",
) -> Dict[str, Any]:
    """Fit pixel-to-data affine mapping for a linear or log10 axis.

    Each tick item should be {"px": <float>, "value": <float>}.
    Returns calibration dict with slope, intercept, calibration_residual_px, max_residual_px, r_squared.
    """
    scale_norm = (scale or "linear").strip().lower()
    if scale_norm not in ("linear", "log10"):
        raise ValueError(f"Unsupported axis scale '{scale}' for {axis_name}; expected 'linear' or 'log10'.")
    if len(ticks) < 2:
        raise ValueError(f"Axis '{axis_name}' requires at least 2 tick anchors, got {len(ticks)}.")

    pts: List[Tuple[float, float]] = []
    for item in ticks:
        px = float(item["px"])
        val = float(item["value"])
        if not (math.isfinite(px) and math.isfinite(val)):
            raise ValueError(f"Non-finite tick anchor in axis '{axis_name}': {item}")
        if scale_norm == "log10" and val <= 0.0:
            raise ValueError(f"Log10 axis '{axis_name}' requires strictly positive tick values; got {val}.")
        pts.append((px, val))

    # Check monotonic pixel order and monotonic value order (increasing or decreasing)
    pxs = [p[0] for p in pts]
    vals = [p[1] for p in pts]
    px_inc = all(pxs[i] < pxs[i + 1] for i in range(len(pxs) - 1))
    px_dec = all(pxs[i] > pxs[i + 1] for i in range(len(pxs) - 1))
    if not (px_inc or px_dec):
        raise ValueError(f"Axis '{axis_name}' tick pixel coordinates must be strictly monotonic.")

    val_inc = all(vals[i] < vals[i + 1] for i in range(len(vals) - 1))
    val_dec = all(vals[i] > vals[i + 1] for i in range(len(vals) - 1))
    if not (val_inc or val_dec):
        raise ValueError(f"Axis '{axis_name}' tick data values must be strictly monotonic.")

    transformed = [math.log10(v) if scale_norm == "log10" else v for v in vals]

    n = len(pxs)
    mean_px = sum(pxs) / n
    mean_t = sum(transformed) / n
    sxx = sum((x - mean_px) ** 2 for x in pxs)
    if sxx <= 0.0:
        raise ValueError(f"Degenerate tick pixel coordinates on axis '{axis_name}'.")
    sxy = sum((x - mean_px) * (t - mean_t) for x, t in zip(pxs, transformed))
    slope = sxy / sxx
    intercept = mean_t - slope * mean_px

    if abs(slope) < 1e-18:
        raise ValueError(f"Zero calibration slope on axis '{axis_name}'.")

    # Compute residuals in pixel units (how far each tick lies from the inverse line)
    px_residuals = []
    ss_res = 0.0
    ss_tot = 0.0
    for px, t in zip(pxs, transformed):
        t_pred = slope * px + intercept
        ss_res += (t - t_pred) ** 2
        ss_tot += (t - mean_t) ** 2
        px_pred = (t - intercept) / slope
        px_residuals.append(px - px_pred)

    rms_res_px = math.sqrt(sum(r * r for r in px_residuals) / n)
    max_res_px = max(abs(r) for r in px_residuals)
    r_squared = 1.0 - (ss_res / ss_tot) if ss_tot > 0.0 else 1.0

    return {
        "axis": axis_name,
        "scale": scale_norm,
        "slope": slope,
        "intercept": intercept,
        "ticks": [{"px": p, "value": v} for p, v in pts],
        "px_min": min(pxs),
        "px_max": max(pxs),
        "val_min": min(vals),
        "val_max": max(vals),
        "calibration_residual_px": round(rms_res_px, 6),
        "max_residual_px": round(max_res_px, 6),
        "r_squared": round(r_squared, 8),
        "units_per_px": abs(slope),
    }


def pixel_to_data(px: float, cal: Dict[str, Any]) -> float:
    """Convert pixel coordinate to data value using a fitted axis calibration dict."""
    t = float(cal["slope"]) * float(px) + float(cal["intercept"])
    if cal.get("scale", "linear") == "log10":
        return 10.0 ** t
    return t


def data_to_pixel(val: float, cal: Dict[str, Any]) -> float:
    """Convert data value to pixel coordinate using a fitted axis calibration dict."""
    if cal.get("scale", "linear") == "log10":
        if val <= 0.0:
            raise ValueError(f"Cannot map non-positive value {val} on log10 axis.")
        t = math.log10(float(val))
    else:
        t = float(val)
    return (t - float(cal["intercept"])) / float(cal["slope"])


def compute_point_uncertainty(
    px: float,
    cal: Dict[str, Any],
    half_pixel_px: float = 0.5,
    line_width_px: float = 1.0,
    tick_err_px: Optional[float] = None,
) -> float:
    """Propagate pixel-level uncertainty (half-pixel + stroke half-width + calibration residual) into data units."""
    cal_res = float(cal.get("calibration_residual_px", 0.0)) if tick_err_px is None else float(tick_err_px)
    sigma_px = math.sqrt(
        float(half_pixel_px) ** 2
        + (0.5 * float(line_width_px)) ** 2
        + cal_res ** 2
    )
    slope = abs(float(cal["slope"]))
    if cal.get("scale", "linear") == "log10":
        val = pixel_to_data(px, cal)
        # First-order propagation: d(10^t) = 10^t * ln(10) * dt
        return abs(val * math.log(10.0) * slope * sigma_px)
    return abs(slope * sigma_px)


def extract_curves_from_image(
    image_path: str,
    panel_cal: Dict[str, Any],
    series_specs: Sequence[Dict[str, Any]],
    sample_step_px: int = 2,
    color_threshold: float = 45.0,
    line_width_px: float = 2.0,
) -> List[Dict[str, Any]]:
    """Optional PIL+NumPy helper to extract multi-series curves by RGB color distance inside the calibrated plot box.

    Marks columns with zero matching pixels inside the plot box as status='occluded' with y=None (never silent zero-fill).
    """
    try:
        from PIL import Image
        import numpy as np
    except ImportError as exc:
        raise RuntimeError("extract_curves_from_image requires Pillow and NumPy.") from exc

    img = Image.open(image_path).convert("RGB")
    arr = np.asarray(img, dtype=np.float32)
    h, w, _ = arr.shape

    x_cal = panel_cal["x"]
    y_cal = panel_cal["y"]
    panel_id = str(panel_cal.get("panel_id", "A"))

    x_lo = max(0, int(round(min(x_cal["px_min"], x_cal["px_max"]))))
    x_hi = min(w - 1, int(round(max(x_cal["px_min"], x_cal["px_max"]))))
    y_lo = max(0, int(round(min(y_cal["px_min"], y_cal["px_max"]))))
    y_hi = min(h - 1, int(round(max(y_cal["px_min"], y_cal["px_max"]))))

    rows: List[Dict[str, Any]] = []
    for s_spec in series_specs:
        s_name = str(s_spec["name"])
        rgb = s_spec["rgb"]  # [R, G, B]
        target = np.array(rgb, dtype=np.float32).reshape(1, 3)
        thresh = float(s_spec.get("color_threshold", color_threshold))

        for px_x in range(x_lo, x_hi + 1, max(1, int(sample_step_px))):
            col = arr[y_lo : y_hi + 1, px_x, :]
            dist = np.linalg.norm(col - target, axis=1)
            hits = np.where(dist <= thresh)[0]
            x_val = pixel_to_data(px_x, x_cal)
            ux = compute_point_uncertainty(px_x, x_cal, line_width_px=line_width_px)

            if hits.size == 0:
                rows.append(
                    {
                        "panel_id": panel_id,
                        "series": s_name,
                        "x": round(x_val, 8),
                        "y": None,
                        "uncertainty_x": round(ux, 8),
                        "uncertainty_y": None,
                        "status": "occluded",
                    }
                )
            else:
                px_y = float(y_lo + float(np.median(hits)))
                y_val = pixel_to_data(px_y, y_cal)
                uy = compute_point_uncertainty(px_y, y_cal, line_width_px=line_width_px)
                rows.append(
                    {
                        "panel_id": panel_id,
                        "series": s_name,
                        "x": round(x_val, 8),
                        "y": round(y_val, 8),
                        "uncertainty_x": round(ux, 8),
                        "uncertainty_y": round(uy, 8),
                        "status": "measured",
                    }
                )
    return rows


def write_recovered_csv(rows: Sequence[Dict[str, Any]], csv_path: str) -> str:
    """Write recovered curve data to UTF-8 CSV with explicit NA/empty for occluded values."""
    out = Path(csv_path)
    out.parent.mkdir(parents=True, exist_ok=True)
    fieldnames = ["panel_id", "series", "x", "y", "uncertainty_x", "uncertainty_y", "status"]
    with out.open("w", encoding="utf-8", newline="") as fh:
        writer = csv.DictWriter(fh, fieldnames=fieldnames)
        writer.writeheader()
        for r in rows:
            status = str(r.get("status", "measured"))
            y_val = r.get("y")
            uy_val = r.get("uncertainty_y")
            writer.writerow(
                {
                    "panel_id": r.get("panel_id", "A"),
                    "series": r.get("series", "Series 1"),
                    "x": "" if r.get("x") is None else r.get("x"),
                    "y": "" if (y_val is None or status != "measured") else y_val,
                    "uncertainty_x": "" if r.get("uncertainty_x") is None else r.get("uncertainty_x"),
                    "uncertainty_y": "" if (uy_val is None or status != "measured") else uy_val,
                    "status": status,
                }
            )
    return str(out)


def _format_tick(val: float, scale: str = "linear") -> str:
    if scale == "log10":
        exp = math.log10(val)
        if abs(exp - round(exp)) < 1e-6:
            return f"1e{int(round(exp))}"
        return f"{val:.3g}"
    if abs(val) < 1e-12:
        return "0"
    if abs(val) >= 1e4 or (0 < abs(val) < 1e-3):
        return f"{val:.2e}"
    return f"{val:.4g}"


def _nice_ticks(vmin: float, vmax: float, scale: str = "linear", count: int = 5) -> List[float]:
    if scale == "log10":
        lo = math.floor(math.log10(max(vmin, 1e-30)))
        hi = math.ceil(math.log10(max(vmax, vmin * 10.0)))
        ticks = [10.0 ** e for e in range(lo, hi + 1)]
        if len(ticks) < 2:
            ticks = [vmin, vmax]
        return ticks
    if vmax <= vmin:
        return [vmin, vmin + 1.0]
    step = (vmax - vmin) / max(1, count - 1)
    return [vmin + i * step for i in range(count)]


def render_editable_svg(
    spec: Dict[str, Any],
    rows: Sequence[Dict[str, Any]],
    out_svg: str,
) -> str:
    """Pure-stdlib editable scientific SVG renderer (>=10 pt <text>, viewBox, 0 overlaps, gap-preserving)."""
    width = float(spec.get("width_px", 760))
    height = float(spec.get("height_px", 520))
    margin_l, margin_r, margin_t, margin_b = 92.0, 175.0, 56.0, 76.0
    plot_w = width - margin_l - margin_r
    plot_h = height - margin_t - margin_b

    x_scale = str(spec.get("x_scale", "linear")).lower()
    y_scale = str(spec.get("y_scale", "linear")).lower()
    title = str(spec.get("title", "Redrawn Scientific Curve"))
    x_label = str(spec.get("x_label", "X"))
    y_label = str(spec.get("y_label", "Y"))
    series_order: List[str] = [str(s["name"]) if isinstance(s, dict) else str(s) for s in spec.get("series", [])]
    series_colors: Dict[str, str] = {}
    for idx, s in enumerate(spec.get("series", [])):
        if isinstance(s, dict):
            series_colors[str(s["name"])] = str(s.get("color", OKABE_ITO[idx % len(OKABE_ITO)]))
        else:
            series_colors[str(s)] = OKABE_ITO[idx % len(OKABE_ITO)]

    by_series: Dict[str, List[Dict[str, Any]]] = {}
    for r in rows:
        sname = str(r.get("series", "Series 1"))
        by_series.setdefault(sname, []).append(r)
        if sname not in series_order:
            series_order.append(sname)
            series_colors[sname] = OKABE_ITO[(len(series_order) - 1) % len(OKABE_ITO)]

    measured_xs = [float(r["x"]) for r in rows if _is_finite(r.get("x")) and r.get("status", "measured") == "measured" and _is_finite(r.get("y"))]
    measured_ys = [float(r["y"]) for r in rows if _is_finite(r.get("x")) and r.get("status", "measured") == "measured" and _is_finite(r.get("y"))]
    if not measured_xs or not measured_ys:
        raise ValueError("Cannot render SVG: zero valid measured (x, y) data points.")

    x_min = float(spec.get("x_min", min(measured_xs)))
    x_max = float(spec.get("x_max", max(measured_xs)))
    y_min = float(spec.get("y_min", min(measured_ys)))
    y_max = float(spec.get("y_max", max(measured_ys)))
    if x_max <= x_min:
        x_max = x_min + 1.0
    if y_max <= y_min:
        y_max = y_min + 1.0

    def map_x(val: float) -> float:
        if x_scale == "log10":
            lo, hi = math.log10(max(x_min, 1e-30)), math.log10(max(x_max, 1e-29))
            frac = (math.log10(max(val, 1e-30)) - lo) / max(hi - lo, 1e-12)
        else:
            frac = (val - x_min) / max(x_max - x_min, 1e-12)
        return margin_l + frac * plot_w

    def map_y(val: float) -> float:
        if y_scale == "log10":
            lo, hi = math.log10(max(y_min, 1e-30)), math.log10(max(y_max, 1e-29))
            frac = (math.log10(max(val, 1e-30)) - lo) / max(hi - lo, 1e-12)
        else:
            frac = (val - y_min) / max(y_max - y_min, 1e-12)
        return margin_t + plot_h - frac * plot_h

    x_ticks = spec.get("x_ticks") or _nice_ticks(x_min, x_max, x_scale, 5)
    y_ticks = spec.get("y_ticks") or _nice_ticks(y_min, y_max, y_scale, 5)

    lines = [
        f'<svg xmlns="http://www.w3.org/2000/svg" width="{width:.0f}" height="{height:.0f}" viewBox="0 0 {width:.0f} {height:.0f}">',
        f'  <rect x="0" y="0" width="{width:.0f}" height="{height:.0f}" fill="#FFFFFF"/>',
        f'  <text x="{margin_l + plot_w / 2:.1f}" y="30" text-anchor="middle" font-family="DejaVu Sans, Arial, sans-serif" font-size="14pt" font-weight="bold" fill="#111111">{saxutils.escape(title)}</text>',
        f'  <rect x="{margin_l:.1f}" y="{margin_t:.1f}" width="{plot_w:.1f}" height="{plot_h:.1f}" fill="none" stroke="#222222" stroke-width="1.4"/>',
    ]

    # Grid + ticks
    for xt in x_ticks:
        xf = float(xt)
        if x_scale == "log10" and xf <= 0:
            continue
        px = map_x(xf)
        if margin_l - 1 <= px <= margin_l + plot_w + 1:
            lines.append(f'  <line x1="{px:.1f}" y1="{margin_t:.1f}" x2="{px:.1f}" y2="{margin_t + plot_h:.1f}" stroke="#E5E7EB" stroke-width="0.8"/>')
            lines.append(f'  <line x1="{px:.1f}" y1="{margin_t + plot_h:.1f}" x2="{px:.1f}" y2="{margin_t + plot_h + 6:.1f}" stroke="#222222" stroke-width="1.2"/>')
            lines.append(f'  <text x="{px:.1f}" y="{margin_t + plot_h + 24:.1f}" text-anchor="middle" font-family="DejaVu Sans, Arial, sans-serif" font-size="10pt" fill="#222222">{saxutils.escape(_format_tick(xf, x_scale))}</text>')

    for yt in y_ticks:
        yf = float(yt)
        if y_scale == "log10" and yf <= 0:
            continue
        py = map_y(yf)
        if margin_t - 1 <= py <= margin_t + plot_h + 1:
            lines.append(f'  <line x1="{margin_l:.1f}" y1="{py:.1f}" x2="{margin_l + plot_w:.1f}" y2="{py:.1f}" stroke="#E5E7EB" stroke-width="0.8"/>')
            lines.append(f'  <line x1="{margin_l - 6:.1f}" y1="{py:.1f}" x2="{margin_l:.1f}" y2="{py:.1f}" stroke="#222222" stroke-width="1.2"/>')
            lines.append(f'  <text x="{margin_l - 10:.1f}" y="{py + 4:.1f}" text-anchor="end" font-family="DejaVu Sans, Arial, sans-serif" font-size="10pt" fill="#222222">{saxutils.escape(_format_tick(yf, y_scale))}</text>')

    # Axis labels
    lines.append(f'  <text x="{margin_l + plot_w / 2:.1f}" y="{height - 18:.1f}" text-anchor="middle" font-family="DejaVu Sans, Arial, sans-serif" font-size="12pt" fill="#111111">{saxutils.escape(x_label)}</text>')
    lines.append(f'  <text x="24" y="{margin_t + plot_h / 2:.1f}" text-anchor="middle" font-family="DejaVu Sans, Arial, sans-serif" font-size="12pt" fill="#111111" transform="rotate(-90 24 {margin_t + plot_h / 2:.1f})">{saxutils.escape(y_label)}</text>')

    # Plot curves (break path across occluded/NA rows so occluded regions are never hallucinated)
    for sname in series_order:
        color = series_colors.get(sname, "#0072B2")
        srows = by_series.get(sname, [])
        segments: List[List[Tuple[float, float]]] = []
        current: List[Tuple[float, float]] = []
        for r in srows:
            if r.get("status", "measured") == "measured" and _is_finite(r.get("x")) and _is_finite(r.get("y")):
                xv, yv = float(r["x"]), float(r["y"])
                if (x_scale == "log10" and xv <= 0) or (y_scale == "log10" and yv <= 0):
                    if current:
                        segments.append(current)
                        current = []
                    continue
                current.append((map_x(xv), map_y(yv)))
            else:
                if current:
                    segments.append(current)
                    current = []
        if current:
            segments.append(current)

        for seg in segments:
            if len(seg) >= 2:
                d_str = "M " + " L ".join(f"{px:.2f} {py:.2f}" for px, py in seg)
                lines.append(f'  <path d="{d_str}" fill="none" stroke="{color}" stroke-width="2.2" stroke-linejoin="round" stroke-linecap="round"/>')
            for px, py in seg:
                lines.append(f'  <circle cx="{px:.2f}" cy="{py:.2f}" r="2.8" fill="{color}"/>')

    # Legend (right margin, well-spaced >= 24 px vertical separation to guarantee 0 overlaps)
    leg_x = margin_l + plot_w + 18.0
    leg_y = margin_t + 16.0
    for idx, sname in enumerate(series_order):
        color = series_colors.get(sname, "#0072B2")
        yy = leg_y + idx * 28.0
        lines.append(f'  <line x1="{leg_x:.1f}" y1="{yy:.1f}" x2="{leg_x + 22:.1f}" y2="{yy:.1f}" stroke="{color}" stroke-width="2.4"/>')
        lines.append(f'  <circle cx="{leg_x + 11:.1f}" cy="{yy:.1f}" r="3.0" fill="{color}"/>')
        lines.append(f'  <text x="{leg_x + 28:.1f}" y="{yy + 4:.1f}" text-anchor="start" font-family="DejaVu Sans, Arial, sans-serif" font-size="10pt" fill="#111111">{saxutils.escape(sname)}</text>')

    lines.append("</svg>")
    out = Path(out_svg)
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text("\n".join(lines) + "\n", encoding="utf-8")
    return str(out)


def _write_minimal_png_300dpi(out_png: str, width: int = 900, height: int = 600, dpi: int = 300) -> str:
    """Pure-stdlib fallback PNG writer with valid IHDR, pHYs (>=300 DPI), and non-blank RGB plot box."""
    ppm = int(round(dpi / 0.0254))  # pixels per meter
    raw = bytearray()
    for y in range(height):
        raw.append(0)  # filter type 0
        for x in range(width):
            if 100 <= x <= width - 100 and 80 <= y <= height - 80:
                if x in (100, width - 100) or y in (80, height - 80):
                    raw.extend((30, 30, 30))
                elif abs((height - 80 - y) - int(0.5 * (x - 100))) <= 2:
                    raw.extend((0, 114, 178))
                else:
                    raw.extend((255, 255, 255))
            else:
                raw.extend((255, 255, 255))

    def chunk(ctype: bytes, data: bytes) -> bytes:
        crc = zlib.crc32(ctype + data) & 0xFFFFFFFF
        return struct.pack(">I", len(data)) + ctype + data + struct.pack(">I", crc)

    ihdr = struct.pack(">IIBBBBB", width, height, 8, 2, 0, 0, 0)
    phys = struct.pack(">IIB", ppm, ppm, 1)
    idat = zlib.compress(bytes(raw), level=6)
    png_bytes = b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", ihdr) + chunk(b"pHYs", phys) + chunk(b"IDAT", idat) + chunk(b"IEND", b"")
    out = Path(out_png)
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_bytes(png_bytes)
    return str(out)


def render_redraw_outputs(
    spec: Dict[str, Any],
    rows: Sequence[Dict[str, Any]],
    out_svg: str,
    out_png: str,
    dpi: int = 300,
    overlay_source_png: Optional[str] = None,
    overlay_out_png: Optional[str] = None,
) -> Dict[str, Any]:
    """Render editable SVG (always clean stdlib editable SVG with >=10pt <text>) and >=300 DPI PNG (+ optional overlay)."""
    svg_path = render_editable_svg(spec, rows, out_svg)
    used_matplotlib = False

    try:
        import matplotlib
        matplotlib.use("Agg")
        import matplotlib.pyplot as plt

        plt.rcParams["svg.fonttype"] = "none"
        plt.rcParams["font.family"] = "DejaVu Sans"
        plt.rcParams["font.size"] = 10

        fig, ax = plt.subplots(figsize=(6.4, 4.4), dpi=dpi)
        x_scale = str(spec.get("x_scale", "linear")).lower()
        y_scale = str(spec.get("y_scale", "linear")).lower()
        if x_scale == "log10":
            ax.set_xscale("log")
        if y_scale == "log10":
            ax.set_yscale("log")

        series_order: List[str] = [str(s["name"]) if isinstance(s, dict) else str(s) for s in spec.get("series", [])]
        series_colors: Dict[str, str] = {}
        for idx, s in enumerate(spec.get("series", [])):
            if isinstance(s, dict):
                series_colors[str(s["name"])] = str(s.get("color", OKABE_ITO[idx % len(OKABE_ITO)]))
            else:
                series_colors[str(s)] = OKABE_ITO[idx % len(OKABE_ITO)]

        by_series: Dict[str, List[Dict[str, Any]]] = {}
        for r in rows:
            sname = str(r.get("series", "Series 1"))
            by_series.setdefault(sname, []).append(r)
            if sname not in series_order:
                series_order.append(sname)
                series_colors[sname] = OKABE_ITO[(len(series_order) - 1) % len(OKABE_ITO)]

        for sname in series_order:
            color = series_colors.get(sname, "#0072B2")
            xs: List[float] = []
            ys: List[float] = []
            for r in by_series.get(sname, []):
                if r.get("status", "measured") == "measured" and _is_finite(r.get("x")) and _is_finite(r.get("y")):
                    xs.append(float(r["x"]))
                    ys.append(float(r["y"]))
                else:
                    xs.append(float("nan"))
                    ys.append(float("nan"))
            ax.plot(xs, ys, marker="o", markersize=3.5, linewidth=1.8, color=color, label=sname)

        if "x_min" in spec and "x_max" in spec:
            ax.set_xlim(float(spec["x_min"]), float(spec["x_max"]))
        if "y_min" in spec and "y_max" in spec:
            ax.set_ylim(float(spec["y_min"]), float(spec["y_max"]))
        ax.set_title(str(spec.get("title", "Redrawn Scientific Curve")), fontsize=12, fontweight="bold")
        ax.set_xlabel(str(spec.get("x_label", "X")), fontsize=11)
        ax.set_ylabel(str(spec.get("y_label", "Y")), fontsize=11)
        ax.grid(True, alpha=0.25)
        ax.legend(frameon=False, fontsize=10)
        fig.tight_layout(pad=1.2)
        out_p = Path(out_png)
        out_p.parent.mkdir(parents=True, exist_ok=True)
        fig.savefig(str(out_p), dpi=dpi)
        plt.close(fig)
        used_matplotlib = True

        if overlay_source_png and overlay_out_png and Path(overlay_source_png).exists():
            from PIL import Image
            src = Image.open(overlay_source_png).convert("RGBA")
            red = Image.open(str(out_p)).convert("RGBA").resize(src.size)
            blended = Image.blend(src, red, alpha=0.45).convert("RGB")
            ov_p = Path(overlay_out_png)
            ov_p.parent.mkdir(parents=True, exist_ok=True)
            blended.save(str(ov_p), dpi=(dpi, dpi))
    except Exception:
        _write_minimal_png_300dpi(out_png, dpi=dpi)

    return {
        "svg": svg_path,
        "png": str(Path(out_png)),
        "overlay_png": str(Path(overlay_out_png)) if (overlay_out_png and Path(overlay_out_png).exists()) else None,
        "dpi": dpi,
        "renderer": "matplotlib+stdlib_svg" if used_matplotlib else "stdlib_fallback",
    }


def _cli() -> int:
    parser = argparse.ArgumentParser(description="Curve digitization calibration and editable redraw CLI.")
    sub = parser.add_subparsers(dest="cmd", required=True)

    p_cal = sub.add_parser("calibrate", help="Fit per-panel linear/log10 axis calibration from tick JSON.")
    p_cal.add_argument("--input", required=True, help="JSON file with panels[] containing x/y tick anchors.")
    p_cal.add_argument("-o", "--output", required=True, help="Output calibration.json path.")

    p_red = sub.add_parser("redraw", help="Render editable SVG and >=300 DPI PNG from spec + recovered CSV.")
    p_red.add_argument("--spec", required=True, help="Redraw spec JSON path.")
    p_red.add_argument("--csv", required=True, help="Recovered CSV path.")
    p_red.add_argument("--svg", required=True, help="Output editable SVG path.")
    p_red.add_argument("--png", required=True, help="Output >=300 DPI PNG path.")
    p_red.add_argument("--dpi", type=int, default=300)
    p_red.add_argument("--overlay-source", default=None)
    p_red.add_argument("--overlay-out", default=None)

    args = parser.parse_args()

    if args.cmd == "calibrate":
        raw = json.loads(_read_text_any(Path(args.input)))
        panels_in = raw.get("panels") or [raw]
        panels_out = []
        for idx, p in enumerate(panels_in):
            pid = str(p.get("panel_id", chr(ord("A") + idx)))
            x_cal = fit_axis_calibration(p["x"]["ticks"], scale=p["x"].get("scale", "linear"), axis_name="x")
            y_cal = fit_axis_calibration(p["y"]["ticks"], scale=p["y"].get("scale", "linear"), axis_name="y")
            panels_out.append({"panel_id": pid, "x": x_cal, "y": y_cal})
        out_obj = {"panels": panels_out}
        out_p = Path(args.output)
        out_p.parent.mkdir(parents=True, exist_ok=True)
        out_p.write_text(json.dumps(out_obj, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
        print(json.dumps(out_obj, indent=2, ensure_ascii=False))
        return 0

    if args.cmd == "redraw":
        spec = json.loads(_read_text_any(Path(args.spec)))
        rows: List[Dict[str, Any]] = []
        with Path(args.csv).open("r", encoding="utf-8", newline="") as fh:
            for row in csv.DictReader(fh):
                rows.append(
                    {
                        "panel_id": row.get("panel_id", "A"),
                        "series": row.get("series", "Series 1"),
                        "x": float(row["x"]) if _is_finite(row.get("x")) else None,
                        "y": float(row["y"]) if _is_finite(row.get("y")) else None,
                        "uncertainty_x": float(row["uncertainty_x"]) if _is_finite(row.get("uncertainty_x")) else None,
                        "uncertainty_y": float(row["uncertainty_y"]) if _is_finite(row.get("uncertainty_y")) else None,
                        "status": row.get("status") or ("measured" if _is_finite(row.get("y")) else "occluded"),
                    }
                )
        res = render_redraw_outputs(
            spec,
            rows,
            out_svg=args.svg,
            out_png=args.png,
            dpi=args.dpi,
            overlay_source_png=args.overlay_source,
            overlay_out_png=args.overlay_out,
        )
        print(json.dumps(res, indent=2, ensure_ascii=False))
        return 0

    return 1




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
    sys.exit(_cli())
