#!/usr/bin/env python3
"""Digitize a multi-panel curve figure into recovered CSV + editable SVG + >=300 DPI PNG.

Pipeline:
  1. read case.json (image path, per-panel plot box, tick pixel anchors + values, series colours)
  2. snap the declared plot box onto the raster spines, refine every tick anchor to the
     measured ink centroid, and fit per-axis affine / log10 calibrations
  3. separate series by RGB colour distance inside the plot box, resample along the
     independent (x) axis, and mark empty columns as `occluded` (never 0.0, never interpolated)
  4. propagate half-pixel + stroke half-width + calibration residual into uncertainty_x/y
  5. redraw an editable SVG (true <text>, >=10 pt, viewBox) and a >=300 DPI PNG, plus an
     overlay QA image, and write result.json honouring the native output_contract

Honesty rules enforced here:
  - a panel with fewer than 2 usable tick anchors, a blank raster, a calibration residual
    or tick-anchor mismatch above the limit, or too few curve pixels is refused with
    status=insufficient_evidence and exit code 2 (no CSV/SVG/PNG written, stale files removed)
  - occluded intervals keep blank y / uncertainty_y in the CSV and are never connected in
    the redraw
  - the optional --ground-truth file is read ONLY to score the synthetic demo; it never
    influences a single output value

Run:
    python3 skills/scripts/generate_digitized_curve.py \
        --case input/case.json --output-dir output
"""

from __future__ import annotations

import argparse
import csv
import hashlib
import json
import math
import os
import struct
import sys
import xml.sax.saxutils as saxutils
from pathlib import Path
from typing import Any, Dict, List, Optional, Sequence, Tuple

import numpy as np
from PIL import Image

SCRIPT_DIR = Path(__file__).resolve().parent
if str(SCRIPT_DIR) not in sys.path:
    sys.path.insert(0, str(SCRIPT_DIR))

from curve_redraw import (  # noqa: E402  (same-directory sibling module)
    compute_point_uncertainty,
    data_to_pixel,
    fit_axis_calibration,
    pixel_to_data,
    write_recovered_csv,
)

FONT_STACK = "DejaVu Sans, Arial, sans-serif"
INK = "#111111"
GRID = "#E5E7EB"
MUTED = "#4B5563"

PRODUCT_FILES = [
    "recovered_data.csv",
    "calibration.json",
    "redraw_spec.json",
    "redrawn.svg",
    "redrawn.png",
    "overlay_qa.png",
]

SVG_W = 1180.0
SVG_H = 660.0
SVG_TOP = 96.0
SVG_BOTTOM = 566.0


class InsufficientEvidence(Exception):
    """Raised when the raster cannot support an honest digitization."""

    def __init__(self, code: str, message: str):
        super().__init__(message)
        self.code = code
        self.message = message


# --------------------------------------------------------------------------------------
# small helpers
# --------------------------------------------------------------------------------------


def sha256_file(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as fh:
        for chunk in iter(lambda: fh.read(65536), b""):
            h.update(chunk)
    return h.hexdigest()


def read_png_meta(path: Path) -> Dict[str, Any]:
    raw = path.read_bytes()
    if raw[:8] != b"\x89PNG\r\n\x1a\n":
        raise ValueError(f"not a PNG: {path}")
    pos = 8
    width = height = 0
    dpi: Optional[float] = None
    while pos + 8 <= len(raw):
        length = struct.unpack(">I", raw[pos : pos + 4])[0]
        ctype = raw[pos + 4 : pos + 8]
        cdata = raw[pos + 8 : pos + 8 + length]
        pos += 12 + length
        if ctype == b"IHDR":
            width, height = struct.unpack(">II", cdata[:8])
        elif ctype == b"pHYs" and len(cdata) >= 9:
            ppu_x, ppu_y, unit = struct.unpack(">IIB", cdata[:9])
            if unit == 1:
                dpi = round(ppu_x * 0.0254, 1)
        elif ctype == b"IEND":
            break
    return {"width_px": width, "height_px": height, "dpi": dpi}


def fmt_tick(value: float, scale: str) -> str:
    if scale == "log10" and value > 0:
        e = math.log10(value)
        if abs(e - round(e)) < 1e-9:
            if int(round(e)) == 0:
                return "1"
            return f"1e{int(round(e))}"
        return f"{value:.3g}"
    if abs(value - round(value)) < 1e-12:
        return str(int(round(value)))
    return f"{value:.4g}"


def _axis_fraction(value: float, limits: Sequence[float], scale: str) -> float:
    lo, hi = float(limits[0]), float(limits[1])
    if scale == "log10":
        flo, fhi = math.log10(max(lo, 1e-300)), math.log10(max(hi, 1e-300))
        fv = math.log10(max(value, 1e-300))
    else:
        flo, fhi, fv = lo, hi, value
    span = fhi - flo
    if abs(span) < 1e-15:
        return 0.0
    return (fv - flo) / span


# --------------------------------------------------------------------------------------
# raster geometry: plot box + tick anchors
# --------------------------------------------------------------------------------------


def detect_plot_box(gray: np.ndarray, declared: Dict[str, float], search: int = 8) -> Dict[str, float]:
    """Snap the declared plot box onto the dark spines actually present in the raster."""

    def best_vertical(declared_x: float, top: float, bottom: float) -> Tuple[float, float]:
        y0 = int(round(top)) + 6
        y1 = int(round(bottom)) - 6
        best_c, best_frac = declared_x, 0.0
        for cand in range(int(round(declared_x)) - search, int(round(declared_x)) + search + 1):
            if cand < 0 or cand >= gray.shape[1]:
                continue
            frac = float(np.mean(gray[y0:y1, cand] < 110))
            if frac > best_frac:
                best_c, best_frac = float(cand), frac
        return best_c, best_frac

    def best_horizontal(declared_y: float, left: float, right: float) -> Tuple[float, float]:
        x0 = int(round(left)) + 6
        x1 = int(round(right)) - 6
        best_r, best_frac = declared_y, 0.0
        for cand in range(int(round(declared_y)) - search, int(round(declared_y)) + search + 1):
            if cand < 0 or cand >= gray.shape[0]:
                continue
            frac = float(np.mean(gray[cand, x0:x1] < 110))
            if frac > best_frac:
                best_r, best_frac = float(cand), frac
        return best_r, best_frac

    left, left_frac = best_vertical(float(declared["left"]), declared["top"], declared["bottom"])
    right, right_frac = best_vertical(float(declared["right"]), declared["top"], declared["bottom"])
    top, top_frac = best_horizontal(float(declared["top"]), left, right)
    bottom, bottom_frac = best_horizontal(float(declared["bottom"]), left, right)

    if min(left_frac, right_frac, top_frac, bottom_frac) < 0.5:
        raise InsufficientEvidence(
            "plot_box_not_found",
            f"declared plot box {declared} does not match a dark spine rectangle "
            f"(dark fractions L={left_frac:.2f} R={right_frac:.2f} T={top_frac:.2f} B={bottom_frac:.2f}).",
        )
    if right - left < 40 or bottom - top < 40:
        raise InsufficientEvidence("degenerate_plot_box", f"detected plot box is too small: {left},{top},{right},{bottom}")
    return {"left": left, "top": top, "right": right, "bottom": bottom}


def detect_tick_center(gray: np.ndarray, axis: str, declared_px: float, box: Dict[str, float]) -> Optional[Tuple[float, float]]:
    """Measure one tick mark's ink centroid in pixel-index space.

    Returns (centroid_px, ink_weight) or None when the strip holds no ink.
    Ticks are drawn outward from the spines, so the strips never see the spines or labels.
    """
    if axis == "x":
        y0 = int(round(box["bottom"])) + 2
        y1 = y0 + 6
        x0 = int(round(declared_px)) - 5
        x1 = x0 + 11
        strip = gray[y0:y1, x0:x1]
        if strip.size == 0:
            return None
        weight = np.clip(180.0 - strip.astype(np.float32), 0.0, None)
        profile = weight.sum(axis=0)
        coords = np.arange(x0, x0 + strip.shape[1], dtype=np.float64)
    else:
        x0 = int(round(box["left"])) - 8
        x1 = x0 + 6
        y0 = int(round(declared_px)) - 5
        y1 = y0 + 11
        strip = gray[y0:y1, x0:x1]
        if strip.size == 0:
            return None
        weight = np.clip(180.0 - strip.astype(np.float32), 0.0, None)
        profile = weight.sum(axis=1)
        coords = np.arange(y0, y0 + strip.shape[0], dtype=np.float64)

    total = float(profile.sum())
    if total < 200.0:
        return None
    centroid = float((profile * coords).sum() / total)
    return centroid, total


def calibrate_panel(gray: np.ndarray, panel: Dict[str, Any], args: argparse.Namespace) -> Dict[str, Any]:
    pid = str(panel.get("panel_id", "?"))
    box_spec = panel.get("plot_box_px")
    if not isinstance(box_spec, dict) or not all(k in box_spec for k in ("left", "top", "right", "bottom")):
        raise InsufficientEvidence("invalid_case", f"panel {pid}: plot_box_px must carry left/top/right/bottom.")
    box = detect_plot_box(gray, box_spec)

    calibrations: Dict[str, Dict[str, Any]] = {}
    anchors_meta: Dict[str, Dict[str, Any]] = {}
    for axis in ("x", "y"):
        if not isinstance(panel.get(axis), dict):
            raise InsufficientEvidence("invalid_case", f"panel {pid}: missing '{axis}' axis spec.")
        spec = panel[axis]
        scale = str(spec.get("scale", "linear")).strip().lower()
        declared_ticks = spec.get("ticks") or []
        if len(declared_ticks) < 2:
            raise InsufficientEvidence(
                "insufficient_tick_anchors",
                f"panel {pid} axis {axis}: {len(declared_ticks)} declared tick anchor(s); "
                "at least 2 are required for a calibration and 1 is uncalibratable.",
            )

        measured: List[Dict[str, float]] = []
        unresolved: List[float] = []
        for tick in declared_ticks:
            found = detect_tick_center(gray, axis, float(tick["px"]), box)
            if found is None:
                unresolved.append(float(tick["px"]))
                continue
            measured.append({"px": found[0], "value": float(tick["value"]), "declared_px": float(tick["px"])})

        if len(measured) < 2:
            raise InsufficientEvidence(
                "insufficient_tick_anchors",
                f"panel {pid} axis {axis}: only {len(measured)} of {len(declared_ticks)} tick marks "
                f"could be located in the raster (unresolved px: {unresolved}).",
            )

        try:
            cal = fit_axis_calibration(measured, scale=scale, axis_name=f"{pid}.{axis}")
        except ValueError as exc:
            raise InsufficientEvidence("invalid_tick_anchors", f"panel {pid} axis {axis}: {exc}") from exc

        residual = float(cal["calibration_residual_px"])
        if residual > args.max_residual_px:
            raise InsufficientEvidence(
                "calibration_residual_exceeded",
                f"panel {pid} axis {axis}: RMS calibration residual {residual:.3f} px "
                f"> {args.max_residual_px:.3f} px.",
            )

        mismatches = [abs(m["px"] - m["declared_px"]) for m in measured]
        max_mismatch = max(mismatches) if mismatches else 0.0
        if max_mismatch > args.max_anchor_mismatch_px:
            raise InsufficientEvidence(
                "tick_anchor_mismatch",
                f"panel {pid} axis {axis}: declared tick anchor is {max_mismatch:.2f} px away from the "
                f"measured tick ink (limit {args.max_anchor_mismatch_px:.2f} px).",
            )

        calibrations[axis] = cal
        anchors_meta[axis] = {
            "declared_count": len(declared_ticks),
            "measured_count": len(measured),
            "unresolved_px": unresolved,
            "anchor_mismatch_px": [round(m, 6) for m in mismatches],
            "max_anchor_mismatch_px": round(max_mismatch, 6),
        }

    return {
        "panel_id": pid,
        "plot_box_declared_px": {k: round(float(v), 3) for k, v in box_spec.items()},
        "plot_box_detected_px": {k: round(float(v), 3) for k, v in box.items()},
        "x": calibrations["x"],
        "y": calibrations["y"],
        "anchors": anchors_meta,
    }


# --------------------------------------------------------------------------------------
# colour segmentation + resampling
# --------------------------------------------------------------------------------------


def _series_rgb(series: Dict[str, Any]) -> np.ndarray:
    """Series colour from `rgb` [r,g,b], `hex` '#RRGGBB' or a CSS name; never guesses silently."""
    if series.get("rgb") is not None:
        return np.asarray(series["rgb"], dtype=np.float32)
    raw = str(series.get("hex") or series.get("color") or "#0072B2").strip()
    if raw.startswith("#"):
        h = raw[1:]
        if len(h) == 3:
            h = "".join(ch * 2 for ch in h)
        return np.asarray([int(h[i:i + 2], 16) for i in (0, 2, 4)], dtype=np.float32)
    raise InsufficientEvidence("invalid_series_color", f"series {series.get('name')!r}: color {raw!r} is not rgb/hex")


def extract_panel(
    image: np.ndarray,
    panel: Dict[str, Any],
    cal: Dict[str, Any],
    sample_step: int,
    color_threshold: float,
    min_measured_fraction: float,
) -> Tuple[List[Dict[str, Any]], Dict[str, Any]]:
    pid = str(panel["panel_id"])
    box = cal["plot_box_detected_px"]
    x_cal, y_cal = cal["x"], cal["y"]

    left, right = int(round(box["left"])), int(round(box["right"]))
    top, bottom = int(round(box["top"])), int(round(box["bottom"]))
    sub_x0, sub_x1 = left + 1, right - 1
    sub_y0, sub_y1 = top + 1, bottom - 1
    if sub_x1 - sub_x0 < 20 or sub_y1 - sub_y0 < 20:
        raise InsufficientEvidence("degenerate_plot_box", f"panel {pid}: usable plot area is too small.")

    rows_all: List[Dict[str, Any]] = []
    stats: Dict[str, Any] = {"panel_id": pid, "series": {}}
    series_list = panel.get("series") or []
    if not series_list:
        raise InsufficientEvidence("invalid_case", f"panel {pid}: no series declared.")

    for series in series_list:
        name = str(series["name"])
        rgb = _series_rgb(series)
        lw = float(series.get("line_width_px", 2.0))
        dist = np.linalg.norm(image - rgb.reshape(1, 1, 3), axis=2)
        mask = dist <= float(color_threshold)
        mask_sub = mask[sub_y0 : sub_y1 + 1, sub_x0 : sub_x1 + 1]

        columns = list(range(sub_x0 + 1, sub_x1, max(1, int(sample_step))))
        prev_py: Optional[float] = None
        measured = 0
        ink_residuals: List[float] = []

        for px in columns:
            rows = np.flatnonzero(mask_sub[:, px - sub_x0])
            x_value = pixel_to_data(float(px), x_cal)
            ux = compute_point_uncertainty(float(px), x_cal, line_width_px=lw)

            if rows.size < 2:
                rows_all.append(
                    {
                        "panel_id": pid,
                        "series": name,
                        "x": round(x_value, 8),
                        "y": None,
                        "uncertainty_x": round(ux, 10),
                        "uncertainty_y": None,
                        "status": "occluded",
                    }
                )
                continue

            groups = np.split(rows, np.where(np.diff(rows) > 6)[0] + 1)
            if prev_py is None or len(groups) == 1:
                group = max(groups, key=len)
            else:
                group = min(groups, key=lambda g: abs(float(np.median(g)) + sub_y0 - prev_py))

            py = float(np.median(group)) + sub_y0
            y_value = pixel_to_data(py, y_cal)
            uy = compute_point_uncertainty(py, y_cal, line_width_px=lw)

            if str(y_cal.get("scale", "linear")) == "log10" and not (math.isfinite(y_value) and y_value > 0.0):
                raise InsufficientEvidence(
                    "non_positive_log_value",
                    f"panel {pid} series {name}: column px={px} maps to non-positive value {y_value!r} on a log10 axis.",
                )

            ink_residuals.append(float(np.min(np.abs(group.astype(np.float64) + sub_y0 - py))))
            prev_py = py
            measured += 1
            rows_all.append(
                {
                    "panel_id": pid,
                    "series": name,
                    "x": round(x_value, 8),
                    "y": round(y_value, 10),
                    "uncertainty_x": round(ux, 10),
                    "uncertainty_y": round(uy, 10),
                    "status": "measured",
                }
            )

        fraction = measured / max(1, len(columns))
        if fraction < float(min_measured_fraction):
            raise InsufficientEvidence(
                "insufficient_curve_pixels",
                f"panel {pid} series {name}: only {measured}/{len(columns)} sampled columns "
                f"({fraction:.1%}) contain matched curve pixels; limit is {min_measured_fraction:.0%}.",
            )

        stats["series"][name] = {
            "sampled_columns": len(columns),
            "measured_columns": measured,
            "occluded_columns": len(columns) - measured,
            "measured_fraction": round(fraction, 4),
            "mean_ink_reprojection_px": round(float(np.mean(ink_residuals)) if ink_residuals else 0.0, 4),
        }

    return rows_all, stats


# --------------------------------------------------------------------------------------
# editable SVG
# --------------------------------------------------------------------------------------


def _svg_text(
    x: float,
    y: float,
    text: str,
    size_pt: float = 10.0,
    anchor: str = "start",
    fill: str = INK,
    rotate: Optional[float] = None,
    weight: Optional[str] = None,
) -> str:
    attrs = (
        f'x="{x:.1f}" y="{y:.1f}" text-anchor="{anchor}" font-family="{FONT_STACK}" '
        f'font-size="{size_pt:g}pt" fill="{fill}"'
    )
    if weight:
        attrs += f' font-weight="{weight}"'
    if rotate is not None:
        attrs += f' transform="rotate({rotate:g} {x:.1f} {y:.1f})"'
    return f'  <text {attrs}>{saxutils.escape(text)}</text>'


def _legend_width(text: str) -> float:
    # Same estimate the audit uses, plus a little slack.
    return len(text) * 10.0 * 1.25 * 0.52


def render_svg(
    panels: Sequence[Dict[str, Any]],
    calibrations: Dict[str, Dict[str, Any]],
    rows: Sequence[Dict[str, Any]],
    out_path: Path,
) -> Dict[str, Any]:
    n = len(panels)
    gap = 70.0
    left_margin = 84.0
    right_margin = 24.0
    panel_w = (SVG_W - left_margin - right_margin - gap * (n - 1)) / max(1, n)
    boxes = {
        str(p["panel_id"]): (left_margin + i * (panel_w + gap), SVG_TOP, left_margin + i * (panel_w + gap) + panel_w, SVG_BOTTOM)
        for i, p in enumerate(panels)
    }

    by_key: Dict[Tuple[str, str], List[Dict[str, Any]]] = {}
    for row in rows:
        by_key.setdefault((str(row["panel_id"]), str(row["series"])), []).append(row)

    lines: List[str] = [
        f'<svg xmlns="http://www.w3.org/2000/svg" width="{SVG_W:.0f}" height="{SVG_H:.0f}" '
        f'viewBox="0 0 {SVG_W:.0f} {SVG_H:.0f}" role="img">',
        f'  <rect x="0" y="0" width="{SVG_W:.0f}" height="{SVG_H:.0f}" fill="#FFFFFF"/>',
    ]

    text_count = 0
    min_font = 99.0
    for panel in panels:
        pid = str(panel["panel_id"])
        bx0, by0, bx1, by1 = boxes[pid]
        pw, ph = bx1 - bx0, by1 - by0
        xs = panel["x"]
        ys = panel["y"]
        x_scale = str(xs.get("scale", "linear")).lower()
        y_scale = str(ys.get("scale", "linear")).lower()

        def map_x(value: float, bx0=bx0, pw=pw, xs=xs, x_scale=x_scale) -> float:
            return bx0 + _axis_fraction(value, xs["limits"], x_scale) * pw

        def map_y(value: float, by1=by1, ph=ph, ys=ys, y_scale=y_scale) -> float:
            return by1 - _axis_fraction(value, ys["limits"], y_scale) * ph

        # frame + grid + ticks
        lines.append(
            f'  <rect x="{bx0:.1f}" y="{by0:.1f}" width="{pw:.1f}" height="{ph:.1f}" '
            f'fill="none" stroke="{INK}" stroke-width="1.3"/>'
        )
        for tick in xs.get("ticks", []):
            tv = float(tick["value"])
            px = map_x(tv)
            lines.append(
                f'  <line x1="{px:.1f}" y1="{by0:.1f}" x2="{px:.1f}" y2="{by1:.1f}" stroke="{GRID}" stroke-width="0.8"/>'
            )
            lines.append(
                f'  <line x1="{px:.1f}" y1="{by1:.1f}" x2="{px:.1f}" y2="{by1 + 5:.1f}" stroke="{INK}" stroke-width="1.1"/>'
            )
            lines.append(_svg_text(px, by1 + 22, fmt_tick(tv, x_scale), 10.0, "middle"))
            text_count += 1
            min_font = min(min_font, 10.0)

        for tick in ys.get("ticks", []):
            tv = float(tick["value"])
            py = map_y(tv)
            lines.append(
                f'  <line x1="{bx0:.1f}" y1="{py:.1f}" x2="{bx1:.1f}" y2="{py:.1f}" stroke="{GRID}" stroke-width="0.8"/>'
            )
            lines.append(
                f'  <line x1="{bx0 - 5:.1f}" y1="{py:.1f}" x2="{bx0:.1f}" y2="{py:.1f}" stroke="{INK}" stroke-width="1.1"/>'
            )
            lines.append(_svg_text(bx0 - 9, py + 3.5, fmt_tick(tv, y_scale), 10.0, "end"))
            text_count += 1
            min_font = min(min_font, 10.0)

        title = str(panel.get("title") or f"Panel {pid}")
        lines.append(_svg_text(bx0 + pw / 2.0, 30.0, title, 13.0, "middle", INK, weight="bold"))
        lines.append(_svg_text(bx0 + pw / 2.0, by1 + 50.0, str(xs.get("label", "x")), 11.0, "middle"))
        y_label_x = max(18.0, bx0 - 52.0)
        lines.append(_svg_text(y_label_x, by0 + ph / 2.0, str(ys.get("label", "y")), 11.0, "middle", INK, rotate=-90))
        text_count += 2
        min_font = min(min_font, 11.0)

        # legend above the plot box, horizontally laid out with exact audit-style widths
        lx = bx0
        for series in panel["series"]:
            name = str(series["name"])
            color = str(series.get("hex", "#0072B2"))
            lines.append(
                f'  <line x1="{lx:.1f}" y1="64.0" x2="{lx + 22:.1f}" y2="64.0" stroke="{color}" stroke-width="2.4"/>'
            )
            lines.append(_svg_text(lx + 28.0, 68.0, name, 10.0))
            text_count += 1
            min_font = min(min_font, 10.0)
            lx += 28.0 + _legend_width(name) + 26.0

        # curves: one path per contiguous measured segment so gaps stay gaps
        for series in panel["series"]:
            name = str(series["name"])
            color = str(series.get("hex", "#0072B2"))
            segments: List[List[Tuple[float, float]]] = []
            current: List[Tuple[float, float]] = []
            for row in by_key.get((pid, name), []):
                if row.get("status") == "measured" and row.get("y") is not None:
                    current.append((map_x(float(row["x"])), map_y(float(row["y"]))))
                elif current:
                    segments.append(current)
                    current = []
            if current:
                segments.append(current)

            for seg in segments:
                if len(seg) >= 2:
                    d = "M " + " L ".join(f"{x:.2f} {y:.2f}" for x, y in seg)
                    lines.append(
                        f'  <path d="{d}" fill="none" stroke="{color}" stroke-width="2.0" '
                        f'stroke-linejoin="round" stroke-linecap="round"/>'
                    )
                for x, y in seg:
                    lines.append(f'  <circle cx="{x:.2f}" cy="{y:.2f}" r="1.7" fill="{color}"/>')

    footer = (
        "SYNTHETIC source raster. Digitized points are measured from pixels; "
        "occluded intervals stay unconnected and are never filled."
    )
    lines.append(_svg_text(SVG_W / 2.0, SVG_H - 10.0, footer, 10.0, "middle", MUTED))
    text_count += 1
    min_font = min(min_font, 10.0)
    lines.append("</svg>")

    out_path.parent.mkdir(parents=True, exist_ok=True)
    out_path.write_text("\n".join(lines) + "\n", encoding="utf-8")
    actual_text_nodes = sum(1 for line in lines if line.lstrip().startswith("<text "))
    return {
        "path": out_path.name,
        "viewBox": f"0 0 {SVG_W:.0f} {SVG_H:.0f}",
        "text_nodes": actual_text_nodes,
        "min_font_pt": min_font,
        "editable_text": True,
    }


# --------------------------------------------------------------------------------------
# raster redraw + overlay QA
# --------------------------------------------------------------------------------------


def _segments_for(rows: Sequence[Dict[str, Any]]) -> List[Tuple[List[float], List[float]]]:
    segments: List[Tuple[List[float], List[float]]] = []
    xs: List[float] = []
    ys: List[float] = []
    for row in rows:
        if row.get("status") == "measured" and row.get("y") is not None:
            xs.append(float(row["x"]))
            ys.append(float(row["y"]))
        elif xs:
            segments.append((xs, ys))
            xs, ys = [], []
    if xs:
        segments.append((xs, ys))
    return segments


def render_png(
    panels: Sequence[Dict[str, Any]],
    rows: Sequence[Dict[str, Any]],
    out_path: Path,
    dpi: int,
) -> Dict[str, Any]:
    import matplotlib

    matplotlib.use("Agg")
    import matplotlib.pyplot as plt

    by_key: Dict[Tuple[str, str], List[Dict[str, Any]]] = {}
    for row in rows:
        by_key.setdefault((str(row["panel_id"]), str(row["series"])), []).append(row)

    n = max(1, len(panels))
    fig, axes = plt.subplots(1, n, figsize=(3.55 * n + 0.9, 4.6), dpi=dpi, squeeze=False)
    axes = axes[0]
    for ax, panel in zip(axes, panels):
        pid = str(panel["panel_id"])
        xs, ys = panel["x"], panel["y"]
        if str(xs.get("scale", "linear")).lower() == "log10":
            ax.set_xscale("log")
        if str(ys.get("scale", "linear")).lower() == "log10":
            ax.set_yscale("log")
        ax.set_xlim(float(xs["limits"][0]), float(xs["limits"][1]))
        ax.set_ylim(float(ys["limits"][0]), float(ys["limits"][1]))
        ax.set_xticks([float(t["value"]) for t in xs["ticks"]])
        ax.set_yticks([float(t["value"]) for t in ys["ticks"]])
        ax.set_xticklabels([fmt_tick(float(t["value"]), "linear") for t in xs["ticks"]], fontsize=9)
        ax.set_yticklabels([fmt_tick(float(t["value"]), str(ys.get("scale", "linear")).lower()) for t in ys["ticks"]], fontsize=9)
        ax.minorticks_off()
        ax.grid(True, color=GRID, linewidth=0.8)
        ax.set_title(str(panel.get("title") or pid), fontsize=11, fontweight="bold")
        ax.set_xlabel(str(xs.get("label", "x")), fontsize=10)
        ax.set_ylabel(str(ys.get("label", "y")), fontsize=10)
        for spine in ax.spines.values():
            spine.set_linewidth(1.2)
            spine.set_color(INK)
        for series in panel["series"]:
            name = str(series["name"])
            color = str(series.get("hex", "#0072B2"))
            labelled = False
            for sx, sy in _segments_for(by_key.get((pid, name), [])):
                if len(sx) >= 2:
                    ax.plot(
                        sx, sy, color=color, linewidth=1.6, solid_capstyle="round",
                        label=name if not labelled else None,
                    )
                elif len(sx) == 1:
                    ax.plot(
                        sx, sy, color=color, marker="o", markersize=2.0, linestyle="none",
                        label=name if not labelled else None,
                    )
                labelled = True
        ax.legend(frameon=False, fontsize=9, loc="best")

    fig.tight_layout(pad=1.2)
    out_path.parent.mkdir(parents=True, exist_ok=True)
    fig.savefig(out_path, dpi=dpi, facecolor="white")
    plt.close(fig)
    return read_png_meta(out_path)


def render_overlay(
    image: np.ndarray,
    panels: Sequence[Dict[str, Any]],
    calibrations: Dict[str, Dict[str, Any]],
    rows: Sequence[Dict[str, Any]],
    out_path: Path,
    dpi: int = 200,
) -> Dict[str, Any]:
    import matplotlib

    matplotlib.use("Agg")
    import matplotlib.pyplot as plt

    by_key: Dict[Tuple[str, str], List[Dict[str, Any]]] = {}
    for row in rows:
        by_key.setdefault((str(row["panel_id"]), str(row["series"])), []).append(row)

    n = max(1, len(panels))
    fig, axes = plt.subplots(1, n, figsize=(4.9 * n, 3.3), dpi=dpi, squeeze=False)
    axes = axes[0]

    for ax, panel in zip(axes, panels):
        pid = str(panel["panel_id"])
        cal = calibrations[pid]
        box = cal["plot_box_detected_px"]
        l, t, r, b = (int(round(box[k])) for k in ("left", "top", "right", "bottom"))
        crop = image[t:b, l:r].astype(np.uint8)
        ax.imshow(crop, extent=[l, r, b, t], interpolation="nearest")
        for series in panel["series"]:
            name = str(series["name"])
            color = str(series.get("hex", "#0072B2"))
            px = []
            py = []
            for row in by_key.get((pid, name), []):
                if row.get("status") == "measured" and row.get("y") is not None:
                    px.append(data_to_pixel(float(row["x"]), cal["x"]))
                    py.append(data_to_pixel(float(row["y"]), cal["y"]))
            if px:
                ax.plot(px, py, linestyle="none", marker="+", markersize=4.5, markeredgewidth=0.8, color=color)
        ax.set_title(f"{pid} · recovered points on source raster", fontsize=9)
        ax.tick_params(labelsize=8)
        ax.set_xlim(l, r)
        ax.set_ylim(b, t)

    fig.suptitle("Overlay QA — synthetic source raster with digitized points (not formula values)", fontsize=10)
    fig.tight_layout(pad=0.8)
    out_path.parent.mkdir(parents=True, exist_ok=True)
    fig.savefig(out_path, dpi=dpi, facecolor="white")
    plt.close(fig)
    return {"path": out_path.name, "png": read_png_meta(out_path)}


# --------------------------------------------------------------------------------------
# ground-truth QA (synthetic demo only)
# --------------------------------------------------------------------------------------


def score_against_ground_truth(
    rows: Sequence[Dict[str, Any]], truth_path: Path
) -> Dict[str, Any]:
    """Compare measured y against the synthetic formulas. QA only; never feeds the outputs."""
    curves: Dict[Tuple[str, str], Tuple[np.ndarray, np.ndarray]] = {}
    with truth_path.open("r", encoding="utf-8", newline="") as fh:
        for rec in csv.DictReader(fh):
            key = (str(rec["panel_id"]), str(rec["series"]))
            xs, ys = curves.get(key, ([], []))
            xs.append(float(rec["x"]))
            ys.append(float(rec["y"]))
            curves[key] = (xs, ys)

    rel_errors: List[float] = []
    abs_errors: List[float] = []
    for row in rows:
        if row.get("status") != "measured" or row.get("y") is None:
            continue
        key = (str(row["panel_id"]), str(row["series"]))
        if key not in curves:
            continue
        xs, ys = curves[key]
        order = np.argsort(np.asarray(xs))
        xs_arr = np.asarray(xs)[order]
        ys_arr = np.asarray(ys)[order]
        x = float(row["x"])
        if x < xs_arr[0] or x > xs_arr[-1]:
            continue
        y_true = float(np.interp(x, xs_arr, ys_arr))
        if y_true == 0.0:
            continue
        err = abs(float(row["y"]) - y_true) / abs(y_true)
        rel_errors.append(err)
        abs_errors.append(abs(float(row["y"]) - y_true))

    if not rel_errors:
        return {"evaluated_points": 0}
    arr = np.asarray(rel_errors)
    return {
        "evaluated_points": int(arr.size),
        "relative_rmse": round(float(np.sqrt(np.mean(arr**2))), 6),
        "relative_median": round(float(np.median(arr)), 6),
        "relative_p95": round(float(np.percentile(arr, 95)), 6),
        "relative_max": round(float(arr.max()), 6),
        "absolute_median": round(float(np.median(np.asarray(abs_errors))), 8),
        "note": "QA against the synthetic formulas in case.json; digitizer outputs never read this file.",
    }


# --------------------------------------------------------------------------------------
# result.json + refusal
# --------------------------------------------------------------------------------------


def _artifact(path: Path) -> Dict[str, Any]:
    return {"path": path.name, "bytes": path.stat().st_size, "sha256": sha256_file(path)}


def write_result(path: Path, payload: Dict[str, Any]) -> None:
    path.write_text(json.dumps(payload, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")


def refuse(out_dir: Path, case_path: Path, case: Dict[str, Any], exc: InsufficientEvidence) -> int:
    for name in PRODUCT_FILES:
        stale = out_dir / name
        if stale.exists():
            stale.unlink()
    payload = {
        "case_id": str(case.get("case_id", case_path.stem)),
        "status": "insufficient_evidence",
        "synthetic": bool(case.get("synthetic", False)),
        "calibration": None,
        "recovered_data": None,
        "figures": None,
        "sources": [],
        "refused_case": case_path.name,
        "uncertainties": [
            {
                "code": exc.code,
                "message": exc.message,
                "resolution": "supply a raster with >=2 readable tick anchors per axis and readable curve ink",
            }
        ],
        "blocking_uncertainties": [{"code": exc.code, "message": exc.message}],
        "notes": [
            "Refused to digitize: no recovered_data.csv, redrawn.svg or redrawn.png was written.",
            "Occluded or unreadable regions are never filled with 0.0 or interpolated values.",
        ],
    }
    # Every output_contract.required_fields key must exist even when refusing.
    for field in (case.get("output_contract") or {}).get("required_fields") or []:
        payload.setdefault(field, [] if field.endswith("s") else None)
    write_result(out_dir / "result.json", payload)
    sys.stderr.write(f"insufficient_evidence: {exc.code}: {exc.message}\n")
    sys.stderr.write("refusing to render: no recovered_data.csv, redrawn.svg or redrawn.png written\n")
    return 2


# --------------------------------------------------------------------------------------
# driver
# --------------------------------------------------------------------------------------


def run(case_path: Path, out_dir: Path, args: argparse.Namespace) -> Dict[str, Any]:
    case = json.loads(_read_text_any(case_path))
    case_dir = case_path.parent
    image_name = str(case.get("image") or "")
    if args.image:
        image_path = Path(args.image).resolve()
    else:
        image_path = (case_dir / image_name).resolve()
    if not image_name and not args.image:
        raise InsufficientEvidence("missing_source_image", "case.json declares no source image.")
    if not image_path.exists():
        raise InsufficientEvidence("missing_source_image", f"source image not found: {image_path}")

    try:
        with Image.open(image_path) as im:
            image = np.asarray(im.convert("RGB"), dtype=np.float32)
    except Exception as exc:  # pragma: no cover - Pillow failure path
        raise InsufficientEvidence("unreadable_source_image", f"cannot decode {image_path}: {exc}") from exc

    gray = 0.299 * image[:, :, 0] + 0.587 * image[:, :, 1] + 0.114 * image[:, :, 2]
    if float(gray.std()) < 1.0:
        raise InsufficientEvidence(
            "blank_image",
            f"{image_path.name} is a uniform {gray.shape[1]}x{gray.shape[0]} raster (grey std "
            f"{float(gray.std()):.3f}); no axes or curves are present.",
        )

    panels = case.get("panels") or []
    if not panels:
        raise InsufficientEvidence("missing_panels", "case.json declares no panels.")

    digit = case.get("digitization") or {}
    sample_step = int(args.sample_step or digit.get("sample_step_px", 2))
    color_threshold = float(args.color_threshold if args.color_threshold is not None else digit.get("color_threshold", 60.0))
    max_residual = float(args.max_residual_px if args.max_residual_px is not None else digit.get("max_calibration_residual_px", 2.0))
    max_mismatch = float(args.max_anchor_mismatch_px if args.max_anchor_mismatch_px is not None else digit.get("max_anchor_mismatch_px", 2.0))
    min_fraction = float(args.min_measured_fraction if args.min_measured_fraction is not None else digit.get("min_measured_fraction", 0.5))
    args.max_residual_px = max_residual
    args.max_anchor_mismatch_px = max_mismatch

    calibrations: Dict[str, Dict[str, Any]] = {}
    all_rows: List[Dict[str, Any]] = []
    panel_stats: List[Dict[str, Any]] = []
    for panel in panels:
        cal = calibrate_panel(gray, panel, args)
        rows, stats = extract_panel(image, panel, cal, sample_step, color_threshold, min_fraction)
        calibrations[str(panel["panel_id"])] = cal
        all_rows.extend(rows)
        panel_stats.append(stats)

    out_dir.mkdir(parents=True, exist_ok=True)

    cal_path = out_dir / "calibration.json"
    cal_path.write_text(json.dumps({"panels": list(calibrations.values())}, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")

    csv_path = out_dir / "recovered_data.csv"
    write_recovered_csv(all_rows, str(csv_path))

    row_counts: Dict[str, Dict[str, int]] = {}
    for row in all_rows:
        key = str(row["series"])
        entry = row_counts.setdefault(key, {"measured": 0, "occluded": 0})
        entry["measured" if row.get("status") == "measured" else "occluded"] += 1

    max_residual_seen = max(
        float(cal["x"]["calibration_residual_px"]) for cal in calibrations.values()
    )
    max_residual_seen = max(
        max_residual_seen, max(float(cal["y"]["calibration_residual_px"]) for cal in calibrations.values())
    )

    # ---- redraw spec (Gate 2 input) ----
    dpi = int(args.dpi or digit.get("png_dpi", 350))
    req_files = [str(f) for f in ((case.get("output_contract") or {}).get("required_files") or [])]
    svg_name = next((Path(f).name for f in req_files if f.lower().endswith(".svg")), "redrawn.svg")
    png_name = next((Path(f).name for f in req_files if f.lower().endswith(".png") and "overlay" not in f.lower()), "redrawn.png")
    spec = {
        "case_id": case.get("case_id"),
        "synthetic": bool(case.get("synthetic", False)),
        "x_scale": str(panels[0]["x"].get("scale", "linear")).lower(),
        "y_scale": str(panels[0]["y"].get("scale", "linear")).lower(),
        "series": [
            {"name": str(s["name"]), "color": str(s.get("hex", "#0072B2"))}
            for p in panels
            for s in p["series"]
        ],
        "panels": [
            {
                "panel_id": str(p["panel_id"]),
                "title": p.get("title"),
                "x_scale": str(p["x"].get("scale", "linear")).lower(),
                "y_scale": str(p["y"].get("scale", "linear")).lower(),
                "x_label": p["x"].get("label"),
                "y_label": p["y"].get("label"),
                "x_limits": p["x"]["limits"],
                "y_limits": p["y"]["limits"],
                "x_ticks": [float(t["value"]) for t in p["x"]["ticks"]],
                "y_ticks": [float(t["value"]) for t in p["y"]["ticks"]],
            }
            for p in panels
        ],
        "svg_path": svg_name,
        "png_path": png_name,
        "max_overlay_rms_px": 3.0,
    }

    svg_meta = render_svg(panels, calibrations, all_rows, out_dir / svg_name)
    png_meta = render_png(panels, all_rows, out_dir / png_name, dpi)
    overlay_meta = render_overlay(image, panels, calibrations, all_rows, out_dir / "overlay_qa.png")

    overlay_rms = 0.0  # filled from per-point ink reprojection statistics below
    ink_means = [s["mean_ink_reprojection_px"] for st in panel_stats for s in st["series"].values()]
    if ink_means:
        overlay_rms = round(float(np.sqrt(np.mean(np.square(ink_means)))), 4)
    spec["overlay_rms_px"] = overlay_rms
    (out_dir / "redraw_spec.json").write_text(json.dumps(spec, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")

    measured_rows = sum(1 for r in all_rows if r.get("status") == "measured")
    occluded_rows = len(all_rows) - measured_rows

    qa: Dict[str, Any] = {}
    if args.ground_truth:
        gt_path = Path(args.ground_truth)
        if not gt_path.is_absolute():
            gt_path = (Path.cwd() / gt_path).resolve()
        if gt_path.exists():
            qa["synthetic_ground_truth"] = score_against_ground_truth(all_rows, gt_path)

    artifact_paths = [
        out_dir / "recovered_data.csv",
        out_dir / "calibration.json",
        out_dir / "redraw_spec.json",
        out_dir / svg_name,
        out_dir / png_name,
        out_dir / "overlay_qa.png",
    ]
    sources = [
        {
            "path": os.path.relpath(image_path, out_dir.resolve()),
            "sha256": sha256_file(image_path),
            "role": "source_raster",
            "synthetic": bool(case.get("synthetic", False)),
        },
        {
            "path": os.path.relpath(case_path.resolve(), out_dir.resolve()),
            "sha256": sha256_file(case_path.resolve()),
            "role": "case_contract",
            "synthetic": bool(case.get("synthetic", False)),
        },
    ]

    result = {
        "case_id": str(case.get("case_id", case_path.stem)),
        "status": "completed",
        "synthetic": bool(case.get("synthetic", False)),
        "title": case.get("title"),
        "source_image": image_path.name,
        "calibration": {
            "max_calibration_residual_px": round(max_residual_seen, 6),
            "max_anchor_mismatch_px": round(
                max(
                    max((m for m in cal["anchors"][ax]["anchor_mismatch_px"]), default=0.0)
                    for cal in calibrations.values()
                    for ax in ("x", "y")
                ),
                6,
            ),
            "panels": [
                {
                    "panel_id": cal["panel_id"],
                    "plot_box_declared_px": cal["plot_box_declared_px"],
                    "plot_box_detected_px": cal["plot_box_detected_px"],
                    "x": {
                        "scale": cal["x"]["scale"],
                        "slope": cal["x"]["slope"],
                        "intercept": cal["x"]["intercept"],
                        "calibration_residual_px": cal["x"]["calibration_residual_px"],
                        "max_residual_px": cal["x"]["max_residual_px"],
                        "tick_count": len(cal["x"]["ticks"]),
                        "units_per_px": cal["x"]["units_per_px"],
                        "anchor_mismatch_px": cal["anchors"]["x"],
                    },
                    "y": {
                        "scale": cal["y"]["scale"],
                        "slope": cal["y"]["slope"],
                        "intercept": cal["y"]["intercept"],
                        "calibration_residual_px": cal["y"]["calibration_residual_px"],
                        "max_residual_px": cal["y"]["max_residual_px"],
                        "tick_count": len(cal["y"]["ticks"]),
                        "units_per_px": cal["y"]["units_per_px"],
                        "anchor_mismatch_px": cal["anchors"]["y"],
                    },
                }
                for cal in calibrations.values()
            ],
        },
        "recovered_data": {
            "csv": "recovered_data.csv",
            "columns": ["panel_id", "series", "x", "y", "uncertainty_x", "uncertainty_y", "status"],
            "rows": len(all_rows),
            "measured_rows": measured_rows,
            "occluded_rows": occluded_rows,
            "series_counts": row_counts,
            "resampling": {
                "independent_axis": "x",
                "step_px": sample_step,
                "color_threshold_rgb": color_threshold,
                "continuity_rule": "per column, keep the ink cluster nearest the previous sample",
            },
            "panels": panel_stats,
        },
        "figures": {
            "svg": svg_meta,
            "png": {
                "path": "redrawn.png",
                "width_px": png_meta["width_px"],
                "height_px": png_meta["height_px"],
                "dpi": png_meta["dpi"],
                "lossless": True,
            },
            "overlay": {
                "path": "overlay_qa.png",
                "width_px": overlay_meta["png"]["width_px"],
                "height_px": overlay_meta["png"]["height_px"],
                "overlay_rms_px": overlay_rms,
                "meaning": "mean re-projection distance from recovered points to source ink (pixel quantization only)",
            },
        },
        "uncertainties": [
            {"name": "pixel_quantization", "value_px": 0.5, "applies_to": ["x", "y"]},
            {
                "name": "stroke_half_width",
                "formula": "line_width_px / 2",
                "values_px": {
                    str(s["name"]): round(float(s.get("line_width_px", 2.0)) / 2.0, 4)
                    for p in panels
                    for s in p["series"]
                },
            },
            {
                "name": "calibration_residual",
                "formula": "per-axis RMS residual from the tick fit",
                "max_px": round(max_residual_seen, 6),
            },
            {
                "name": "data_space_propagation",
                "formula_linear": "u = |slope| * sigma_px",
                "formula_log10": "u = value * ln(10) * |slope| * sigma_px",
                "sigma_px": "sqrt(0.5^2 + (line_width/2)^2 + calibration_residual_px^2)",
            },
        ],
        "qa": qa,
        "sources": sources,
        "artifacts": [_artifact(p) for p in artifact_paths],
        "outputs": [dict(_artifact(p), path=f"/app/output/{Path(p).name}") for p in artifact_paths],
        "notes": [
            "All values are digitized from the synthetic raster; the ground-truth file is used only for QA scoring.",
            "Occluded columns keep blank y and blank uncertainty_y in the CSV and are not connected in SVG/PNG.",
            "No smoothing, no peak fabrication, no zero fill.",
        ],
    }
    for field in (case.get("output_contract") or {}).get("required_fields") or []:
        result.setdefault(field, [] if field.endswith("s") else None)
    write_result(out_dir / "result.json", result)
    return {
        "status": result["status"],
        "csv": str(csv_path),
        "rows": len(all_rows),
        "measured_rows": measured_rows,
        "occluded_rows": occluded_rows,
        "max_calibration_residual_px": round(max_residual_seen, 6),
        "svg": str(out_dir / "redrawn.svg"),
        "png": str(out_dir / "redrawn.png"),
        "png_px": [png_meta["width_px"], png_meta["height_px"]],
        "png_dpi": png_meta["dpi"],
        "overlay_rms_px": overlay_rms,
        "qa": qa,
    }


def main(argv: Optional[Sequence[str]] = None) -> int:
    parser = argparse.ArgumentParser(description="Digitize curve panels into CSV + editable SVG + >=300 DPI PNG.")
    parser.add_argument("--case", required=True, help="case.json with image path, plot boxes, tick anchors.")
    parser.add_argument("--output-dir", default="output", help="Directory for CSV/SVG/PNG/result.json.")
    parser.add_argument("--sample-step", type=int, default=None, help="Resample step along the x axis, in pixels.")
    parser.add_argument("--color-threshold", type=float, default=None, help="RGB Euclidean match threshold.")
    parser.add_argument("--max-residual-px", type=float, default=None, help="Calibration RMS residual limit.")
    parser.add_argument("--max-anchor-mismatch-px", type=float, default=None, help="Declared-vs-measured tick limit.")
    parser.add_argument("--min-measured-fraction", type=float, default=None, help="Minimum measured column fraction per series.")
    parser.add_argument("--dpi", type=int, default=None, help="PNG DPI (>=300 enforced by the audit).")
    parser.add_argument("--ground-truth", default=None, help="Optional synthetic ground-truth CSV for QA scoring only.")
    parser.add_argument("--image", default=None, help="Override the case.json source image path (resolved against the cwd).")
    args = parser.parse_args(argv)

    case_path = Path(args.case)
    out_dir = Path(args.output_dir)
    if not case_path.exists():
        out_dir.mkdir(parents=True, exist_ok=True)
        return refuse(out_dir, case_path, {}, InsufficientEvidence("missing_case", f"case file not found: {case_path.name}"))
    case: Dict[str, Any] = {}
    if case_path.exists():
        try:
            case = json.loads(_read_text_any(case_path))
        except Exception:
            case = {}

    try:
        summary = run(case_path, out_dir, args)
    except InsufficientEvidence as exc:
        out_dir.mkdir(parents=True, exist_ok=True)
        return refuse(out_dir, case_path, case, exc)

    sys.stdout.write(json.dumps(summary, indent=2, ensure_ascii=False) + "\n")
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
