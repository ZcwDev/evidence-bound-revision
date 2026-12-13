#!/usr/bin/env python3
"""Reusable deterministic scientific figure-series style engine & renderers (G01).

Pure Python 3.9+ stdlib core for:
- Locked Okabe-Ito colorblind-safe palette & semantic tokens shared across BOTH
  quantitative data plots and schematic/flowchart/architecture diagrams.
- Publication typography hierarchy (panel_label >= title >= axis_label >= tick >= 10 pt).
- Clean domain-exact axis bounds/ticks (snapping percentage yields to 0-100%).
- 1:1 legend-to-series fidelity helpers.
- Direct pure-stdlib editable SVG schematic builder (`build_schematic_svg`) with
  matching >= 300 DPI Matplotlib PNG preview support.
- Single-panel (`render_series_figure`) and multi-panel (`render_multipanel_figure`)
  publication Matplotlib renderers exporting >= 300 DPI PNG + editable SVG.
"""
from __future__ import annotations

import json
import math
from pathlib import Path
from typing import Any, Dict, List, Optional, Sequence, Tuple
from xml.sax.saxutils import escape as xml_escape

OKABE_ITO_SERIES_COLORS: List[str] = [
    "#0072B2",  # blue
    "#D55E00",  # vermilion
    "#009E73",  # bluish green
    "#56B4E9",  # sky blue
    "#E69F00",  # orange
    "#CC79A7",  # reddish purple
    "#000000",  # black
    "#F0E442",  # yellow (pair with dark outline)
]

NEUTRAL_PALETTE: Dict[str, str] = {
    "text_primary": "#1A1A1A",
    "text_secondary": "#4D4D4D",
    "grid": "#D9D9D9",
    "missing_marker": "#7F7F7F",
    "background": "#FFFFFF",
}

SCHEMATIC_ROLE_STYLES: Dict[str, Dict[str, str]] = {
    "input": {"fill": "#E6F2FA", "stroke": "#0072B2"},
    "process": {"fill": "#E6F5F0", "stroke": "#009E73"},
    "model": {"fill": "#FDF0E6", "stroke": "#D55E00"},
    "detector": {"fill": "#F8ECF3", "stroke": "#CC79A7"},
    "output": {"fill": "#FDF6E6", "stroke": "#E69F00"},
    "highlight": {"fill": "#EAF6FC", "stroke": "#56B4E9"},
    "neutral": {"fill": "#F5F5F5", "stroke": "#4D4D4D"},
}

DEFAULT_SCHEMATIC_TOKENS: Dict[str, Any] = {
    "node_stroke_width": 1.6,
    "connector_stroke_width": 1.6,
    "corner_radius": 8.0,
    "arrow_head_length": 9.0,
    "arrow_head_width": 6.0,
    "node_width": 156.0,
    "node_height": 68.0,
    "node_spacing_x": 48.0,
    "node_spacing_y": 42.0,
    "padding": 40.0,
    "icon_size": 22.0,
    "role_styles": SCHEMATIC_ROLE_STYLES,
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
    """Create a locked, reusable single-source-of-truth style_config.json dict
    unifying BOTH quantitative plots and schematic/architecture diagrams."""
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
    for role_name, rs in SCHEMATIC_ROLE_STYLES.items():
        palette.setdefault(f"role_{role_name}_fill", rs["fill"])
        palette.setdefault(f"role_{role_name}_stroke", rs["stroke"])

    schematic_cfg = {
        k: (dict(v) if isinstance(v, dict) else v) for k, v in DEFAULT_SCHEMATIC_TOKENS.items()
    }
    schematic_cfg["role_styles"] = {k: dict(v) for k, v in SCHEMATIC_ROLE_STYLES.items()}

    typography_cfg = {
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
    }
    strokes_cfg = {
        "line_width": 2.0,
        "axis_linewidth": 1.1,
        "error_bar_linewidth": 1.4,
        "error_bar_capsize": 4.0,
        "marker_size": 6.5,
        "node_stroke_width": float(schematic_cfg["node_stroke_width"]),
        "connector_stroke_width": float(schematic_cfg["connector_stroke_width"]),
    }
    panel_labels_cfg = {
        "style": panel_label_style,
        "weight": "bold",
        "alignment": "top_left_axes",
    }
    margins_cfg = {
        "left_in": 0.75,
        "right_in": 0.25,
        "top_in": 0.35,
        "bottom_in": 0.65,
        "tight_pad_in": 0.15,
    }
    aspect_ratio_policy = {
        "preserve_embedded_aspect_ratio": True,
        "max_distortion_pct": 5.0,
        "svg_preserve_aspect_ratio": "xMidYMid meet",
    }

    return {
        "schema_version": "3.1",
        "series_id": series_id,
        "palette_name": "Okabe-Ito (colorblind-safe)",
        "series_style_tokens": {
            "palette": dict(palette),
            "typography": {
                "font_family": typography_cfg["font_family"],
                "allowed_fonts": list(typography_cfg["allowed_fonts"]),
                "min_font_pt": typography_cfg["min_font_pt"],
                "sizes_pt": dict(typography_cfg["sizes_pt"]),
            },
            "strokes": dict(strokes_cfg),
            "margins": dict(margins_cfg),
            "panel_labels": dict(panel_labels_cfg),
            "aspect_ratio_policy": dict(aspect_ratio_policy),
        },
        "palette": palette,
        "typography": typography_cfg,
        "strokes": strokes_cfg,
        "schematic": schematic_cfg,
        "panel_labels": panel_labels_cfg,
        "series_styles": series_styles,
        "layout": {
            "figure_size_in": [float(figure_size_in[0]), float(figure_size_in[1])],
            "dpi": int(max(300, dpi)),
            "orientation": orientation,
            "despine_top_right": True,
            "tight_pad_in": 0.15,
            "margins": dict(margins_cfg),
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
        e = (
            0.0
            if (err is None or (isinstance(err, float) and (math.isnan(err) or math.isinf(err))))
            else abs(float(err))
        )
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


def _resolve_schematic_tokens(style_cfg: Dict[str, Any]) -> Dict[str, Any]:
    raw = style_cfg.get("schematic") if isinstance(style_cfg.get("schematic"), dict) else {}
    tokens = dict(DEFAULT_SCHEMATIC_TOKENS)
    for k, v in raw.items():
        if k != "role_styles":
            tokens[k] = v
    role_styles = {k: dict(v) for k, v in SCHEMATIC_ROLE_STYLES.items()}
    if isinstance(raw.get("role_styles"), dict):
        for rk, rv in raw["role_styles"].items():
            if isinstance(rv, dict):
                role_styles[rk] = {**role_styles.get(rk, {}), **rv}
    tokens["role_styles"] = role_styles
    return tokens


def _layout_schematic_nodes(
    nodes: Sequence[Dict[str, Any]],
    tokens: Dict[str, Any],
    orientation: str,
    has_title: bool,
    has_caption: bool,
) -> Tuple[Dict[str, Dict[str, Any]], float, float, float, float]:
    nw = float(tokens["node_width"])
    nh = float(tokens["node_height"])
    sx = float(tokens["node_spacing_x"])
    sy = float(tokens["node_spacing_y"])
    pad = float(tokens["padding"])
    top_offset = pad + (34.0 if has_title else 14.0)
    bottom_extra = 32.0 if has_caption else 0.0

    is_vertical = orientation.strip().lower() in ("portrait", "vertical", "top_to_bottom")
    placed: Dict[str, Dict[str, Any]] = {}
    max_col = 0
    max_row = 0

    for idx, node in enumerate(nodes):
        nid = str(node.get("id") or f"node_{idx}")
        col = int(node["col"]) if "col" in node and node["col"] is not None else (0 if is_vertical else idx)
        row = int(node["row"]) if "row" in node and node["row"] is not None else (idx if is_vertical else 0)
        max_col = max(max_col, col)
        max_row = max(max_row, row)
        x = pad + col * (nw + sx)
        y = top_offset + row * (nh + sy)
        placed[nid] = {
            "id": nid,
            "label": str(node.get("label") or nid),
            "sublabel": str(node.get("sublabel") or "").strip(),
            "role": str(node.get("role") or "neutral").strip().lower(),
            "asset": str(node.get("asset") or "").strip(),
            "x": x,
            "y": y,
            "w": nw,
            "h": nh,
            "cx": x + nw / 2.0,
            "cy": y + nh / 2.0,
        }

    content_w = pad * 2.0 + (max_col + 1) * nw + max_col * sx
    content_h = top_offset + (max_row + 1) * nh + max_row * sy + pad + bottom_extra
    canvas_w = max(640.0, content_w)
    canvas_h = max(360.0, content_h)

    # Center node grid horizontally if canvas was expanded to minimum width
    dx = (canvas_w - content_w) / 2.0
    if dx > 0:
        for item in placed.values():
            item["x"] += dx
            item["cx"] += dx

    return placed, canvas_w, canvas_h, top_offset, pad


def _render_schematic_png_matplotlib(
    placed: Dict[str, Dict[str, Any]],
    edges: Sequence[Dict[str, Any]],
    canvas_w: float,
    canvas_h: float,
    pad: float,
    diagram_spec: Dict[str, Any],
    style_cfg: Dict[str, Any],
    tokens: Dict[str, Any],
    out_png: Path,
) -> bool:
    """Render a matching >= 300 DPI PNG schematic using Matplotlib patches."""
    try:
        import matplotlib  # type: ignore

        matplotlib.use("Agg")
        import matplotlib.pyplot as plt  # type: ignore
        from matplotlib.patches import FancyArrowPatch, FancyBboxPatch  # type: ignore
    except ImportError:
        return False

    apply_matplotlib_style(style_cfg)
    pal = style_cfg.get("palette") or {}
    typo = style_cfg.get("typography") or {}
    sizes = typo.get("sizes_pt") or {}
    layout = style_cfg.get("layout") or {}
    dpi = int(max(300, int(layout.get("dpi", 300))))
    role_styles = tokens["role_styles"]

    fig_w_in = max(6.4, canvas_w / 96.0)
    fig_h_in = max(3.6, canvas_h / 96.0)
    fig, ax = plt.subplots(figsize=(fig_w_in, fig_h_in), dpi=dpi)
    ax.set_xlim(0.0, canvas_w)
    ax.set_ylim(canvas_h, 0.0)  # match SVG top-down coordinates
    ax.axis("off")

    text_primary = pal.get("text_primary", "#1A1A1A")
    text_secondary = pal.get("text_secondary", "#4D4D4D")
    stroke_w = float(tokens["node_stroke_width"])
    conn_w = float(tokens["connector_stroke_width"])
    corner_r = float(tokens["corner_radius"])

    panel_lbl = diagram_spec.get("panel") or diagram_spec.get("panel_label")
    title = str(diagram_spec.get("title") or "").strip()
    if panel_lbl:
        ax.text(
            pad * 0.5,
            pad * 0.72,
            str(panel_lbl),
            fontsize=float(sizes.get("panel_label", 13.0)),
            fontweight="bold",
            color=text_primary,
            ha="left",
            va="center",
        )
    if title:
        ax.text(
            pad * 0.5 + (24.0 if panel_lbl else 0.0),
            pad * 0.72,
            title,
            fontsize=float(sizes.get("title", 12.0)),
            fontweight="bold",
            color=text_primary,
            ha="left",
            va="center",
        )

    for nid, n in placed.items():
        rs = role_styles.get(n["role"], role_styles["neutral"])
        box = FancyBboxPatch(
            (n["x"], n["y"]),
            n["w"],
            n["h"],
            boxstyle=f"round,pad=0,rounding_size={corner_r}",
            facecolor=rs["fill"],
            edgecolor=rs["stroke"],
            linewidth=stroke_w,
            zorder=2,
        )
        ax.add_patch(box)
        if n["sublabel"]:
            ax.text(
                n["cx"],
                n["cy"] - 9.0,
                n["label"],
                fontsize=float(sizes.get("axis_label", 11.0)),
                fontweight="bold",
                color=text_primary,
                ha="center",
                va="center",
                zorder=3,
            )
            ax.text(
                n["cx"],
                n["cy"] + 12.0,
                n["sublabel"],
                fontsize=float(sizes.get("annotation", 10.0)),
                color=text_secondary,
                ha="center",
                va="center",
                zorder=3,
            )
        else:
            ax.text(
                n["cx"],
                n["cy"],
                n["label"],
                fontsize=float(sizes.get("axis_label", 11.0)),
                fontweight="bold",
                color=text_primary,
                ha="center",
                va="center",
                zorder=3,
            )

    for edge in edges:
        src = placed.get(str(edge.get("source") or ""))
        dst = placed.get(str(edge.get("target") or ""))
        if not src or not dst:
            continue
        dx = dst["cx"] - src["cx"]
        dy = dst["cy"] - src["cy"]
        if abs(dx) >= abs(dy):
            x1 = src["x"] + src["w"] if dx >= 0 else src["x"]
            y1 = src["cy"]
            x2 = dst["x"] if dx >= 0 else dst["x"] + dst["w"]
            y2 = dst["cy"]
        else:
            x1 = src["cx"]
            y1 = src["y"] + src["h"] if dy >= 0 else src["y"]
            x2 = dst["cx"]
            y2 = dst["y"] if dy >= 0 else dst["y"] + dst["h"]
        ls = "--" if str(edge.get("style") or "").lower() == "dashed" else "-"
        arr = FancyArrowPatch(
            (x1, y1),
            (x2, y2),
            arrowstyle="-|>,head_length=7,head_width=4.5",
            color=text_primary,
            linewidth=conn_w,
            linestyle=ls,
            zorder=4,
        )
        ax.add_patch(arr)
        elbl = str(edge.get("label") or "").strip()
        if elbl:
            ax.text(
                (x1 + x2) / 2.0,
                (y1 + y2) / 2.0 - 12.0,
                elbl,
                fontsize=float(sizes.get("annotation", 10.0)),
                color=text_secondary,
                ha="center",
                va="center",
                zorder=5,
            )

    caption = str(diagram_spec.get("caption") or "").strip()
    if caption:
        ax.text(
            pad * 0.5,
            canvas_h - pad * 0.45,
            caption,
            fontsize=float(sizes.get("caption", 10.0)),
            color=text_secondary,
            ha="left",
            va="center",
        )

    out_png = Path(out_png)
    out_png.parent.mkdir(parents=True, exist_ok=True)
    fig.savefig(
        str(out_png),
        dpi=dpi,
        bbox_inches="tight",
        pad_inches=float(layout.get("tight_pad_in", 0.15)),
        facecolor=pal.get("background", "#FFFFFF"),
    )
    plt.close(fig)
    return True


def build_schematic_svg(
    diagram_spec: Dict[str, Any],
    style_cfg: Dict[str, Any],
    *,
    out_svg: Optional[Path] = None,
    out_png: Optional[Path] = None,
) -> Dict[str, Any]:
    """Deterministically build an editable SVG schematic/flowchart/architecture panel
    (pure Python stdlib) using the exact same locked Okabe-Ito palette, typography
    hierarchy, stroke widths, corner radii, and arrow heads as data plots.

    If `out_png` is supplied, also exports a matching >= 300 DPI PNG via Matplotlib.
    """
    tokens = _resolve_schematic_tokens(style_cfg)
    pal = style_cfg.get("palette") or {}
    typo = style_cfg.get("typography") or {}
    sizes = typo.get("sizes_pt") or {}
    font_family = str(typo.get("font_family", "DejaVu Sans"))
    text_primary = pal.get("text_primary", "#1A1A1A")
    text_secondary = pal.get("text_secondary", "#4D4D4D")
    bg_color = pal.get("background", "#FFFFFF")

    nodes = diagram_spec.get("nodes") if isinstance(diagram_spec.get("nodes"), list) else []
    edges = diagram_spec.get("edges") if isinstance(diagram_spec.get("edges"), list) else []
    orientation = str(
        diagram_spec.get("orientation")
        or (style_cfg.get("layout") or {}).get("orientation", "landscape")
    )
    title = str(diagram_spec.get("title") or "").strip()
    caption = str(diagram_spec.get("caption") or "").strip()
    panel_lbl = diagram_spec.get("panel") or diagram_spec.get("panel_label")

    placed, canvas_w, canvas_h, _, pad = _layout_schematic_nodes(
        nodes, tokens, orientation, bool(title or panel_lbl), bool(caption)
    )

    sw = float(tokens["node_stroke_width"])
    cw = float(tokens["connector_stroke_width"])
    rx = float(tokens["corner_radius"])
    ah_len = float(tokens["arrow_head_length"])
    ah_w = float(tokens["arrow_head_width"])
    role_styles = tokens["role_styles"]

    panel_pt = max(10.0, float(sizes.get("panel_label", 13.0)))
    title_pt = max(10.0, float(sizes.get("title", 12.0)))
    node_pt = max(10.0, float(sizes.get("axis_label", 11.0)))
    sub_pt = max(10.0, float(sizes.get("annotation", 10.0)))
    cap_pt = max(10.0, float(sizes.get("caption", 10.0)))

    lines: List[str] = [
        f'<svg xmlns="http://www.w3.org/2000/svg" width="{canvas_w:.1f}px" height="{canvas_h:.1f}px" '
        f'viewBox="0 0 {canvas_w:.1f} {canvas_h:.1f}">',
        "  <defs>",
        f'    <marker id="series-arrow" markerWidth="{ah_len:.1f}" markerHeight="{ah_w:.1f}" '
        f'refX="{ah_len - 1.0:.1f}" refY="{ah_w / 2.0:.1f}" orient="auto" markerUnits="userSpaceOnUse">',
        f'      <polygon points="0 0, {ah_len:.1f} {ah_w / 2.0:.1f}, 0 {ah_w:.1f}" fill="{text_primary}" />',
        "    </marker>",
        "  </defs>",
        f'  <rect x="0" y="0" width="{canvas_w:.1f}" height="{canvas_h:.1f}" fill="{bg_color}" />',
    ]

    if panel_lbl:
        lines.append(
            f'  <text x="{pad * 0.5:.1f}" y="{pad * 0.78:.1f}" font-family="{xml_escape(font_family)}" '
            f'font-size="{panel_pt:.1f}pt" font-weight="bold" fill="{text_primary}">'
            f"{xml_escape(str(panel_lbl))}</text>"
        )
    if title:
        tx = pad * 0.5 + (24.0 if panel_lbl else 0.0)
        lines.append(
            f'  <text x="{tx:.1f}" y="{pad * 0.78:.1f}" font-family="{xml_escape(font_family)}" '
            f'font-size="{title_pt:.1f}pt" font-weight="bold" fill="{text_primary}">'
            f"{xml_escape(title)}</text>"
        )

    used_colors = {bg_color.lower(), text_primary.lower(), text_secondary.lower()}
    assets_used: List[str] = []
    asset_counts: Dict[str, int] = {}

    for nid, n in placed.items():
        rs = role_styles.get(n["role"], role_styles["neutral"])
        used_colors.add(rs["fill"].lower())
        used_colors.add(rs["stroke"].lower())
        if n["asset"]:
            if n["asset"] not in assets_used:
                assets_used.append(n["asset"])
            asset_counts[n["asset"]] = asset_counts.get(n["asset"], 0) + 1

        lines.append(f'  <g id="node-{xml_escape(nid)}" data-role="{xml_escape(n["role"])}">')
        lines.append(
            f'    <rect x="{n["x"]:.1f}" y="{n["y"]:.1f}" width="{n["w"]:.1f}" height="{n["h"]:.1f}" '
            f'rx="{rx:.1f}" ry="{rx:.1f}" fill="{rs["fill"]}" stroke="{rs["stroke"]}" '
            f'stroke-width="{sw:.2f}" />'
        )
        # Small top-left accent dot unifying object identity
        lines.append(
            f'    <circle cx="{n["x"] + 12.0:.1f}" cy="{n["y"] + 12.0:.1f}" r="4.0" fill="{rs["stroke"]}" />'
        )
        if n["sublabel"]:
            lines.append(
                f'    <text x="{n["cx"]:.1f}" y="{n["cy"] - 5.0:.1f}" text-anchor="middle" '
                f'font-family="{xml_escape(font_family)}" font-size="{node_pt:.1f}pt" font-weight="bold" '
                f'fill="{text_primary}">{xml_escape(n["label"])}</text>'
            )
            lines.append(
                f'    <text x="{n["cx"]:.1f}" y="{n["cy"] + 15.0:.1f}" text-anchor="middle" '
                f'font-family="{xml_escape(font_family)}" font-size="{sub_pt:.1f}pt" '
                f'fill="{text_secondary}">{xml_escape(n["sublabel"])}</text>'
            )
        else:
            lines.append(
                f'    <text x="{n["cx"]:.1f}" y="{n["cy"] + 5.0:.1f}" text-anchor="middle" '
                f'font-family="{xml_escape(font_family)}" font-size="{node_pt:.1f}pt" font-weight="bold" '
                f'fill="{text_primary}">{xml_escape(n["label"])}</text>'
            )
        lines.append("  </g>")

    for e_idx, edge in enumerate(edges):
        src = placed.get(str(edge.get("source") or ""))
        dst = placed.get(str(edge.get("target") or ""))
        if not src or not dst:
            continue
        dx = dst["cx"] - src["cx"]
        dy = dst["cy"] - src["cy"]
        if abs(dx) >= abs(dy):
            x1 = src["x"] + src["w"] if dx >= 0 else src["x"]
            y1 = src["cy"]
            x2 = (dst["x"] - 2.0) if dx >= 0 else (dst["x"] + dst["w"] + 2.0)
            y2 = dst["cy"]
        else:
            x1 = src["cx"]
            y1 = src["y"] + src["h"] if dy >= 0 else src["y"]
            x2 = dst["cx"]
            y2 = (dst["y"] - 2.0) if dy >= 0 else (dst["y"] + dst["h"] + 2.0)
        dash = ' stroke-dasharray="6,4"' if str(edge.get("style") or "").lower() == "dashed" else ""
        lines.append(
            f'  <line id="edge-{e_idx}" x1="{x1:.1f}" y1="{y1:.1f}" x2="{x2:.1f}" y2="{y2:.1f}" '
            f'stroke="{text_primary}" stroke-width="{cw:.2f}"{dash} marker-end="url(#series-arrow)" />'
        )
        elbl = str(edge.get("label") or "").strip()
        if elbl:
            lines.append(
                f'  <text x="{(x1 + x2) / 2.0:.1f}" y="{(y1 + y2) / 2.0 - 10.0:.1f}" text-anchor="middle" '
                f'font-family="{xml_escape(font_family)}" font-size="{sub_pt:.1f}pt" '
                f'fill="{text_secondary}">{xml_escape(elbl)}</text>'
            )

    if caption:
        lines.append(
            f'  <text x="{pad * 0.5:.1f}" y="{canvas_h - pad * 0.38:.1f}" '
            f'font-family="{xml_escape(font_family)}" font-size="{cap_pt:.1f}pt" '
            f'fill="{text_secondary}">{xml_escape(caption)}</text>'
        )

    lines.append("</svg>")
    svg_text = "\n".join(lines) + "\n"

    svg_path_str: Optional[str] = None
    if out_svg is not None:
        p_svg = Path(out_svg)
        p_svg.parent.mkdir(parents=True, exist_ok=True)
        p_svg.write_text(svg_text, encoding="utf-8")
        svg_path_str = str(p_svg)

    png_path_str: Optional[str] = None
    png_rendered = False
    if out_png is not None:
        png_rendered = _render_schematic_png_matplotlib(
            placed, edges, canvas_w, canvas_h, pad, diagram_spec, style_cfg, tokens, Path(out_png)
        )
        if png_rendered:
            png_path_str = str(out_png)

    return {
        "svg_text": svg_text,
        "svg_path": svg_path_str,
        "png_path": png_path_str,
        "png_rendered": png_rendered,
        "width": canvas_w,
        "height": canvas_h,
        "node_count": len(placed),
        "edge_count": len(edges),
        "orientation": orientation,
        "assets_used": assets_used,
        "asset_counts": asset_counts,
        "palette": sorted(used_colors),
        "schematic_tokens": {
            "node_stroke_width": sw,
            "connector_stroke_width": cw,
            "corner_radius": rx,
            "arrow_head_length": ah_len,
            "arrow_head_width": ah_w,
            "node_spacing_x": float(tokens["node_spacing_x"]),
            "node_spacing_y": float(tokens["node_spacing_y"]),
        },
    }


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


def _plot_series_into_axis(
    ax: Any,
    series_list: Sequence[Dict[str, Any]],
    fig_meta: Dict[str, Any],
    style_cfg: Dict[str, Any],
    *,
    legend_loc: str = "best",
    show_legend: bool = True,
) -> Dict[str, Any]:
    from matplotlib.lines import Line2D  # type: ignore

    layout = style_cfg.get("layout") or {}
    pal = style_cfg.get("palette") or {}
    typo = style_cfg.get("typography") or {}
    sizes = typo.get("sizes_pt") or {}
    strokes = style_cfg.get("strokes") or {}
    series_styles = style_cfg.get("series_styles") or {}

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

    unit = str(fig_meta.get("y_unit") or (series_list[0].get("unit", "") if series_list else ""))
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

    title = fig_meta.get("title") or ""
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

    if show_legend and legend_handles:
        ax.legend(
            handles=legend_handles,
            loc=legend_loc,
            frameon=True,
            facecolor="#FFFFFF",
            edgecolor=pal.get("grid", "#D9D9D9"),
            framealpha=0.95,
            handlelength=2.4,
        )

    return {
        "y_limits": [ymin, ymax],
        "y_ticks": ticks,
        "missing_points_preserved": len(missing_notes),
    }


def render_series_figure(
    spec: Dict[str, Any],
    style_cfg: Dict[str, Any],
    out_png: Path,
    *,
    out_svg: Optional[Path] = None,
    figure_index: int = 0,
    legend_loc: str = "best",
) -> Dict[str, Any]:
    """Render a publication-grade quantitative line/errorbar figure with exact 1:1 legend fidelity."""
    try:
        import matplotlib  # type: ignore

        matplotlib.use("Agg")
        import matplotlib.pyplot as plt  # type: ignore
    except ImportError as exc:
        raise RuntimeError("matplotlib is required for render_series_figure.") from exc

    apply_matplotlib_style(style_cfg)
    layout = style_cfg.get("layout") or {}
    pal = style_cfg.get("palette") or {}
    typo = style_cfg.get("typography") or {}
    sizes = typo.get("sizes_pt") or {}

    fig_w, fig_h = layout.get("figure_size_in", [7.0, 4.6])
    dpi = int(max(300, int(layout.get("dpi", 300))))
    fig, ax = plt.subplots(figsize=(float(fig_w), float(fig_h)), dpi=dpi)

    series_list = spec.get("series") or []
    figures = spec.get("figures") or []
    fig_meta = dict(figures[figure_index]) if figure_index < len(figures) else {}
    if not fig_meta.get("title") and spec.get("title"):
        fig_meta["title"] = spec["title"]

    info = _plot_series_into_axis(ax, series_list, fig_meta, style_cfg, legend_loc=legend_loc)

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
        "y_limits": info["y_limits"],
        "y_ticks": info["y_ticks"],
        "missing_points_preserved": info["missing_points_preserved"],
    }


def render_multipanel_figure(
    panels: Sequence[Dict[str, Any]],
    style_cfg: Dict[str, Any],
    out_png: Path,
    *,
    out_svg: Optional[Path] = None,
    ncols: Optional[int] = None,
    caption: Optional[str] = None,
) -> Dict[str, Any]:
    """Render a unified multi-panel quantitative series figure (e.g. a, b, c) with
    locked Okabe-Ito tokens, aligned bold panel labels, >= 300 DPI PNG + editable SVG."""
    if not panels:
        raise ValueError("panels must be non-empty.")
    try:
        import matplotlib  # type: ignore

        matplotlib.use("Agg")
        import matplotlib.pyplot as plt  # type: ignore
    except ImportError as exc:
        raise RuntimeError("matplotlib is required for render_multipanel_figure.") from exc

    apply_matplotlib_style(style_cfg)
    layout = style_cfg.get("layout") or {}
    pal = style_cfg.get("palette") or {}
    typo = style_cfg.get("typography") or {}
    sizes = typo.get("sizes_pt") or {}

    n_panels = len(panels)
    cols = ncols if (ncols is not None and ncols > 0) else min(2, n_panels)
    rows = math.ceil(n_panels / cols)
    base_w, base_h = layout.get("figure_size_in", [7.0, 4.6])
    dpi = int(max(300, int(layout.get("dpi", 300))))

    fig, axes = plt.subplots(
        rows,
        cols,
        figsize=(float(base_w) * cols * 0.78, float(base_h) * rows * 0.88),
        dpi=dpi,
        squeeze=False,
    )
    flat_axes = [axes[r][c] for r in range(rows) for c in range(cols)]
    panel_results: List[Dict[str, Any]] = []

    for idx, panel_spec in enumerate(panels):
        ax = flat_axes[idx]
        p_series = panel_spec.get("series") or []
        p_meta = dict(panel_spec)
        if not p_meta.get("panel") and not p_meta.get("panel_label"):
            p_style = (style_cfg.get("panel_labels") or {}).get("style", "lowercase")
            base_ord = ord("A") if p_style == "uppercase" else ord("a")
            p_meta["panel"] = chr(base_ord + idx)
        info = _plot_series_into_axis(ax, p_series, p_meta, style_cfg, legend_loc="best")
        panel_results.append({"panel": p_meta.get("panel"), **info})

    for extra_ax in flat_axes[n_panels:]:
        extra_ax.set_visible(False)

    fig.tight_layout(w_pad=2.4, h_pad=2.2)
    if caption:
        fig.text(
            0.01,
            -0.03,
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
        "panel_count": n_panels,
        "panels": panel_results,
    }


def save_style_config(style_cfg: Dict[str, Any], path: Path) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(style_cfg, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
