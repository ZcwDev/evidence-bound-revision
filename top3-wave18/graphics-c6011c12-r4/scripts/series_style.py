#!/usr/bin/env python3
"""Reusable deterministic scientific figure-series style engine & optional renderer.

Pure Python 3.9+ stdlib core for locked Okabe-Ito colorblind-safe tokens,
publication typography hierarchy, clean domain-exact axis bounds/ticks,
legend-to-series fidelity specs, and optional Matplotlib publication rendering.
"""
from __future__ import annotations

import json
import math
from pathlib import Path
from typing import Any, Dict, List, Optional, Sequence, Tuple

OKABE_ITO_SERIES_COLORS: List[str] = [
    "#0072B2",  # blue
    "#D55E00",  # vermilion
    "#009E73",  # bluish green
    "#56B4E9",  # sky blue
    "#E69F00",  # orange
    "#CC79A7",  # reddish purple
    "#000000",  # black
    "#F0E442",  # yellow (use with dark outline)
]

NEUTRAL_PALETTE: Dict[str, str] = {
    "text_primary": "#1A1A1A",
    "text_secondary": "#4D4D4D",
    "grid": "#D9D9D9",
    "missing_marker": "#7F7F7F",
    "background": "#FFFFFF",
}

DEFAULT_MARKERS: List[str] = ["o", "s", "^", "D", "v", "P"]
DEFAULT_LINESTYLES: List[str] = ["-", "--", "-.", ":"]


def build_default_style_config(
    series_id: str,
    series_names: Sequence[str],
    *,
    asset_mapping: Optional[Dict[str, Any]] = None,
    panel_label_style: str = "lowercase",
    dpi: int = 300,
    orientation: str = "landscape",
    figure_size_in: Tuple[float, float] = (7.0, 4.6),
) -> Dict[str, Any]:
    """Create a locked, reusable single-source-of-truth style_config.json dict."""
    if panel_label_style not in ("lowercase", "uppercase"):
        raise ValueError("panel_label_style must be 'lowercase' or 'uppercase'.")
    palette: Dict[str, str] = {}
    series_styles: Dict[str, Dict[str, Any]] = {}
    for idx, name in enumerate(series_names):
        color = OKABE_ITO_SERIES_COLORS[idx % len(OKABE_ITO_SERIES_COLORS)]
        marker = DEFAULT_MARKERS[idx % len(DEFAULT_MARKERS)]
        linestyle = DEFAULT_LINESTYLES[idx % len(DEFAULT_LINESTYLES)]
        palette[name] = color
        series_styles[name] = {
            "label": name.replace("_", " "),
            "color": color,
            "marker": marker,
            "linestyle": linestyle,
            "linewidth": 2.0,
            "marker_size": 6.5,
        }
    palette.update(NEUTRAL_PALETTE)
    return {
        "schema_version": "2.0",
        "series_id": series_id,
        "palette_name": "Okabe-Ito (colorblind-safe)",
        "palette": palette,
        "typography": {
            "font_family": "DejaVu Sans",
            "allowed_fonts": ["DejaVu Sans", "Arial", "Helvetica"],
            "min_font_pt": 10.0,
            "sizes_pt": {
                "panel_label": 13.0,
                "title": 12.0,
                "axis_label": 11.0,
                "tick_label": 10.0,
                "legend": 10.0,
                "annotation": 10.0,
                "caption": 10.0,
            },
        },
        "strokes": {
            "line_width": 2.0,
            "axis_linewidth": 1.1,
            "error_bar_linewidth": 1.4,
            "error_bar_capsize": 4.0,
            "marker_size": 6.5,
        },
        "panel_labels": {
            "style": panel_label_style,
            "weight": "bold",
            "alignment": "top_left_axes",
        },
        "series_styles": series_styles,
        "layout": {
            "figure_size_in": [float(figure_size_in[0]), float(figure_size_in[1])],
            "dpi": int(max(300, dpi)),
            "orientation": orientation,
            "despine_top_right": True,
            "tight_pad_in": 0.15,
        },
        "asset_mapping": dict(asset_mapping or {}),
    }


def _nice_step(span: float, target_ticks: int = 5) -> float:
    if span <= 0:
        return 1.0
    raw_step = span / max(1, target_ticks)
    exponent = math.floor(math.log10(raw_step))
    fraction = raw_step / (10.0 ** exponent)
    if fraction <= 1.0:
        nice_frac = 1.0
    elif fraction <= 2.0:
        nice_frac = 2.0
    elif fraction <= 2.5:
        nice_frac = 2.5
    elif fraction <= 5.0:
        nice_frac = 5.0
    else:
        nice_frac = 10.0
    return nice_frac * (10.0 ** exponent)


def compute_clean_axis_bounds(
    values: Sequence[Optional[float]],
    errors: Optional[Sequence[Optional[float]]] = None,
    *,
    unit: str = "",
    zero_origin: bool = True,
    headroom_frac: float = 0.12,
) -> Tuple[float, float, List[float]]:
    """Compute clean, non-clipped, monotonic axis limits and major ticks.

    For percentage units in [0, 100], avoids awkward truncated caps (e.g. 92%)
    and snaps to clean [0, 100] with 20% intervals when upper values >= 65%.
    """
    lows: List[float] = []
    highs: List[float] = []
    err_seq = list(errors) if errors is not None else [0.0] * len(values)
    for val, err in zip(values, err_seq):
        if val is None or (isinstance(val, float) and (math.isnan(val) or math.isinf(val))):
            continue
        e = 0.0 if (err is None or (isinstance(err, float) and (math.isnan(err) or math.isinf(err)))) else abs(float(err))
        lows.append(float(val) - e)
        highs.append(float(val) + e)

    if not lows or not highs:
        return 0.0, 1.0, [0.0, 0.5, 1.0]

    min_v = min(lows)
    max_v = max(highs)
    u = unit.strip().lower()

    if u in ("%", "pct", "percent") and min_v >= 0.0 and max_v <= 100.0:
        if max_v >= 65.0:
            return 0.0, 100.0, [0.0, 20.0, 40.0, 60.0, 80.0, 100.0]
        step = 10.0 if max_v <= 50.0 else 20.0
        upper = min(100.0, math.ceil((max_v * (1.0 + headroom_frac)) / step) * step)
        upper = max(upper, step * 2.0)
        ticks = [round(i * step, 6) for i in range(int(round(upper / step)) + 1)]
        return 0.0, float(upper), ticks

    lo = 0.0 if (zero_origin and min_v >= 0.0) else min_v
    span = max(1e-9, max_v - lo)
    step = _nice_step(span * (1.0 + headroom_frac), target_ticks=5)
    y_min = 0.0 if (zero_origin and min_v >= 0.0) else math.floor(lo / step) * step
    y_max = math.ceil((max_v + span * headroom_frac) / step) * step
    if y_max <= y_min:
        y_max = y_min + step

    n_steps = int(round((y_max - y_min) / step))
    ticks = [round(y_min + i * step, 6) for i in range(n_steps + 1)]
    return round(y_min, 6), round(y_max, 6), ticks


def build_legend_entries(
    series_names: Sequence[str],
    style_cfg: Dict[str, Any],
    *,
    label_suffix_map: Optional[Dict[str, str]] = None,
) -> List[Dict[str, Any]]:
    """Build legend descriptors guaranteed to match style_cfg.series_styles."""
    styles = style_cfg.get("series_styles") or {}
    default_lw = float((style_cfg.get("strokes") or {}).get("line_width", 2.0))
    entries: List[Dict[str, Any]] = []
    for idx, name in enumerate(series_names):
        st = styles.get(name, {})
        color = st.get("color") or (style_cfg.get("palette") or {}).get(
            name, OKABE_ITO_SERIES_COLORS[idx % len(OKABE_ITO_SERIES_COLORS)]
        )
        marker = st.get("marker", DEFAULT_MARKERS[idx % len(DEFAULT_MARKERS)])
        linestyle = st.get("linestyle", DEFAULT_LINESTYLES[idx % len(DEFAULT_LINESTYLES)])
        lw = float(st.get("linewidth", default_lw))
        base_label = st.get("label", name.replace("_", " "))
        suffix = (label_suffix_map or {}).get(name, "")
        entries.append(
            {
                "series": name,
                "label": f"{base_label}{suffix}",
                "color": color,
                "marker": marker,
                "linestyle": linestyle,
                "linewidth": lw,
            }
        )
    return entries


def apply_matplotlib_style(style_cfg: Dict[str, Any]) -> None:
    """Apply locked style_config.json tokens to Matplotlib rcParams."""
    try:
        import matplotlib as mpl  # type: ignore
    except ImportError as exc:
        raise RuntimeError("matplotlib is not installed in this environment.") from exc

    typo = style_cfg.get("typography") or {}
    sizes = typo.get("sizes_pt") or {}
    strokes = style_cfg.get("strokes") or {}
    pal = style_cfg.get("palette") or {}
    layout = style_cfg.get("layout") or {}

    font_family = typo.get("font_family", "DejaVu Sans")
    mpl.rcParams.update(
        {
            "font.family": "sans-serif",
            "font.sans-serif": [font_family] + list(typo.get("allowed_fonts", ["DejaVu Sans", "Arial"])),
            "font.size": float(sizes.get("tick_label", 10.0)),
            "axes.titlesize": float(sizes.get("title", 12.0)),
            "axes.titleweight": "bold",
            "axes.labelsize": float(sizes.get("axis_label", 11.0)),
            "axes.labelweight": "bold",
            "xtick.labelsize": float(sizes.get("tick_label", 10.0)),
            "ytick.labelsize": float(sizes.get("tick_label", 10.0)),
            "legend.fontsize": float(sizes.get("legend", 10.0)),
            "axes.linewidth": float(strokes.get("axis_linewidth", 1.1)),
            "lines.linewidth": float(strokes.get("line_width", 2.0)),
            "lines.markersize": float(strokes.get("marker_size", 6.5)),
            "text.color": pal.get("text_primary", "#1A1A1A"),
            "axes.labelcolor": pal.get("text_primary", "#1A1A1A"),
            "xtick.color": pal.get("text_primary", "#1A1A1A"),
            "ytick.color": pal.get("text_primary", "#1A1A1A"),
            "figure.facecolor": pal.get("background", "#FFFFFF"),
            "axes.facecolor": pal.get("background", "#FFFFFF"),
            "savefig.dpi": int(max(300, int(layout.get("dpi", 300)))),
            "svg.fonttype": "none",  # keep editable SVG text
        }
    )


def render_series_figure(
    spec: Dict[str, Any],
    style_cfg: Dict[str, Any],
    out_png: Path,
    *,
    out_svg: Optional[Path] = None,
    figure_index: int = 0,
) -> Dict[str, Any]:
    """Render a publication-grade quantitative line/errorbar figure with exact legend fidelity."""
    try:
        import matplotlib  # type: ignore

        matplotlib.use("Agg")
        import matplotlib.pyplot as plt  # type: ignore
        from matplotlib.lines import Line2D  # type: ignore
    except ImportError as exc:
        raise RuntimeError("matplotlib is required for render_series_figure.") from exc

    apply_matplotlib_style(style_cfg)
    layout = style_cfg.get("layout") or {}
    pal = style_cfg.get("palette") or {}
    typo = style_cfg.get("typography") or {}
    sizes = typo.get("sizes_pt") or {}
    strokes = style_cfg.get("strokes") or {}
    series_styles = style_cfg.get("series_styles") or {}

    fig_w, fig_h = layout.get("figure_size_in", [7.0, 4.6])
    dpi = int(max(300, int(layout.get("dpi", 300))))
    fig, ax = plt.subplots(figsize=(float(fig_w), float(fig_h)), dpi=dpi)

    series_list = spec.get("series") or []
    figures = spec.get("figures") or []
    fig_meta = figures[figure_index] if figure_index < len(figures) else {}

    all_y: List[Optional[float]] = []
    all_e: List[Optional[float]] = []
    x_values_seen: List[Any] = []
    legend_handles: List[Any] = []
    missing_notes: List[Tuple[str, Any]] = []

    for idx, s in enumerate(series_list):
        sname = str(s.get("name") or f"series_{idx}")
        st = series_styles.get(sname, {})
        color = st.get("color") or pal.get(sname, OKABE_ITO_SERIES_COLORS[idx % len(OKABE_ITO_SERIES_COLORS)])
        marker = st.get("marker", DEFAULT_MARKERS[idx % len(DEFAULT_MARKERS)])
        linestyle = st.get("linestyle", DEFAULT_LINESTYLES[idx % len(DEFAULT_LINESTYLES)])
        lw = float(st.get("linewidth", strokes.get("line_width", 2.0)))
        ms = float(st.get("marker_size", strokes.get("marker_size", 6.5)))

        pts = s.get("points") or []
        xs: List[float] = []
        ys: List[float] = []
        es: List[float] = []
        for p_idx, pt in enumerate(pts):
            xv = pt.get("x")
            yv = pt.get("y")
            ev = pt.get("error")
            if xv not in x_values_seen:
                x_values_seen.append(xv)
            if yv is None:
                missing_notes.append((st.get("label", sname), xv))
                xs.append(float(xv) if isinstance(xv, (int, float)) else float(p_idx))
                ys.append(float("nan"))
                es.append(0.0)
            else:
                xs.append(float(xv) if isinstance(xv, (int, float)) else float(p_idx))
                ys.append(float(yv))
                es.append(0.0 if ev is None else float(ev))
                all_y.append(float(yv))
                all_e.append(0.0 if ev is None else float(ev))

        # Plot line + markers + error bars cleanly; NaN preserves missing gaps without zero-fill
        ax.errorbar(
            xs,
            ys,
            yerr=es if any(e > 0 for e in es) else None,
            color=color,
            marker=marker,
            linestyle=linestyle,
            linewidth=lw,
            markersize=ms,
            markeredgecolor="#FFFFFF",
            markeredgewidth=0.7,
            elinewidth=float(strokes.get("error_bar_linewidth", 1.4)),
            capsize=float(strokes.get("error_bar_capsize", 4.0)),
            zorder=3,
        )
        rep_n = s.get("replicates_per_point") or s.get("n")
        err_t = (s.get("error_bar") or {}).get("type", "").upper() if isinstance(s.get("error_bar"), dict) else ""
        label_txt = st.get("label", sname.replace("_", " "))
        if err_t and rep_n:
            label_txt = f"{label_txt} (mean ± {err_t}, n={rep_n})"
        legend_handles.append(
            Line2D(
                [0],
                [0],
                color=color,
                marker=marker,
                linestyle=linestyle,
                linewidth=lw,
                markersize=ms,
                markeredgecolor="#FFFFFF",
                markeredgewidth=0.7,
                label=label_txt,
            )
        )

    unit = str(series_list[0].get("unit", "")) if series_list else ""
    y_limits = fig_meta.get("y_limits")
    y_ticks = fig_meta.get("y_ticks")
    if isinstance(y_limits, list) and len(y_limits) == 2 and isinstance(y_ticks, list) and y_ticks:
        ymin, ymax, ticks = float(y_limits[0]), float(y_limits[1]), [float(t) for t in y_ticks]
    else:
        ymin, ymax, ticks = compute_clean_axis_bounds(all_y, all_e, unit=unit, zero_origin=True)

    ax.set_ylim(ymin, ymax)
    ax.set_yticks(ticks)
    if all(isinstance(v, (int, float)) for v in x_values_seen) and x_values_seen:
        ax.set_xticks(sorted(set(float(v) for v in x_values_seen)))

    ax.grid(axis="y", color=pal.get("grid", "#D9D9D9"), linewidth=0.8, zorder=0)
    ax.set_axisbelow(True)
    if layout.get("despine_top_right", True):
        ax.spines["top"].set_visible(False)
        ax.spines["right"].set_visible(False)

    title = fig_meta.get("title") or spec.get("title") or ""
    if title:
        ax.set_title(title, loc="left", pad=12)

    panel_lbl = fig_meta.get("panel") or fig_meta.get("panel_label")
    if panel_lbl:
        ax.text(
            -0.10,
            1.04,
            str(panel_lbl),
            transform=ax.transAxes,
            fontsize=float(sizes.get("panel_label", 13.0)),
            fontweight="bold",
            va="bottom",
            ha="left",
            color=pal.get("text_primary", "#1A1A1A"),
        )

    ax.set_xlabel(fig_meta.get("x_label") or "X")
    ax.set_ylabel(fig_meta.get("y_label") or (f"Value ({unit})" if unit else "Value"))

    # Place legend cleanly above/inside without overlapping gridlines awkwardly
    ax.legend(
        handles=legend_handles,
        loc="upper left",
        frameon=True,
        facecolor="#FFFFFF",
        edgecolor=pal.get("grid", "#D9D9D9"),
        framealpha=0.95,
        handlelength=2.4,
    )

    caption = fig_meta.get("caption")
    if caption:
        fig.text(
            0.01,
            -0.04,
            str(caption),
            ha="left",
            va="top",
            fontsize=float(sizes.get("caption", 10.0)),
            color=pal.get("text_secondary", "#4D4D4D"),
        )

    out_png = Path(out_png)
    out_png.parent.mkdir(parents=True, exist_ok=True)
    pad = float(layout.get("tight_pad_in", 0.15))
    fig.savefig(str(out_png), dpi=dpi, bbox_inches="tight", pad_inches=pad)
    if out_svg is not None:
        out_svg = Path(out_svg)
        out_svg.parent.mkdir(parents=True, exist_ok=True)
        fig.savefig(str(out_svg), bbox_inches="tight", pad_inches=pad)
    plt.close(fig)

    return {
        "png_path": str(out_png),
        "svg_path": str(out_svg) if out_svg else None,
        "dpi": dpi,
        "y_limits": [ymin, ymax],
        "y_ticks": ticks,
        "missing_points_preserved": len(missing_notes),
    }


def save_style_config(style_cfg: Dict[str, Any], path: Path) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(style_cfg, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
