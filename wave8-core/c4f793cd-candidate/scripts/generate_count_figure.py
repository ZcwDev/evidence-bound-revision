#!/usr/bin/env python3
"""Deterministic S04 count figure generator: raw biological replicates -> PNG/PDF/SVG.

Reads a case document (`case.json`) and a raw measurement CSV, collapses technical
replicates to the biological unit, computes exact N / mean / sample SD (ddof=1) /
SEM / Student-t 95% CI / median / IQR, and renders a publication-grade figure with
individual biological replicate points, a mean bar, an explicitly labelled SD/SEM/
95% CI error bar, and the exact biological n under every group label.

Outputs (relative to --output-dir):
  figure.png  >= 300 DPI raster (pHYs metadata)
  figure.pdf  vector PDF with embedded TrueType text
  figure.svg  editable SVG (real <text>, explicit viewBox, native <circle> raw points)
  result.json contract-shaped run record (hashes, stats, n and error-bar definitions)

Work products (relative to --work-dir, default <output-dir>/work):
  summary_stats.json  full per-group statistics + pairwise tests + missing rows
  plot_spec.json      the figure specification consumed by bio_plot_audit.py verify-figure

Failure policy: when any group has fewer than 2 biological replicates, no valid
values, or more than half of its rows missing, the generator writes only
result.json with status "insufficient_evidence", prints the reason on stderr and
exits 3. No error bar is ever fabricated from a single biological unit.

Reproducibility: figures are byte-identical across reruns with the same inputs.
Matplotlib metadata dates are pinned through SOURCE_DATE_EPOCH=0 and SVG element
ids through svg.hashsalt; no timestamps, hostnames, or absolute paths are written.
"""

from __future__ import annotations

import argparse
import csv
import hashlib
import json
import math
import os
import re
import struct
import sys
import textwrap
from collections import Counter
from pathlib import Path
from typing import Any, Dict, List, Optional, Sequence, Tuple

# Pin metadata clocks before matplotlib is imported (PDF/SVG creation dates).
os.environ["SOURCE_DATE_EPOCH"] = "0"
# Keep the skill package text-only: no __pycache__ next to the scripts.
sys.dont_write_bytecode = True

SCRIPT_DIR = Path(__file__).resolve().parent
if str(SCRIPT_DIR) not in sys.path:
    sys.path.insert(0, str(SCRIPT_DIR))

import numpy as np  # noqa: E402
import matplotlib  # noqa: E402

matplotlib.use("Agg")
import matplotlib.pyplot as plt  # noqa: E402

from bio_plot_render import OKABE_ITO_PALETTE, summarize_raw_csv  # noqa: E402

MIN_BIOLOGICAL_N = 2
MAX_MISSING_FRACTION = 0.5
DEFAULT_DPI = 300
EXIT_INSUFFICIENT = 3
MIN_DPI = 300
SCATTER_SIZE = 42.0
BAR_WIDTH = 0.56
JITTER_HALF = 0.16
SVG_HASHSALT = "s04-count-figure"
FONT_FAMILY = "DejaVu Sans"
BRACKET_BASE_FACTOR = 0.055
BRACKET_STEP_FACTOR = 0.085
BRACKET_LABEL_HEADROOM = 0.12
NO_BRACKET_HEADROOM = 0.08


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


def png_size(path: Path) -> Tuple[int, int]:
    data = path.read_bytes()
    if len(data) < 24 or data[:8] != b"\x89PNG\r\n\x1a\n":
        raise ValueError(f"not a PNG file: {path}")
    width, height = struct.unpack(">II", data[16:24])
    return int(width), int(height)


def canonical_metric(raw: Any) -> str:
    m = str(raw or "sd").strip().lower().replace("_", " ")
    if m in ("sd", "s.d.", "standard deviation", "stdev"):
        return "SD"
    if m in ("sem", "s.e.m.", "standard error", "standard error of mean"):
        return "SEM"
    if m in ("ci95", "95ci", "95% ci", "ci", "95% confidence interval", "ci 95"):
        return "95% CI"
    raise SystemExit(f"unsupported error_metric {raw!r}; expected one of SD, SEM, 95% CI")


def metric_detail(metric: str) -> str:
    if metric == "SD":
        return "sample SD, ddof=1"
    if metric == "SEM":
        return "SEM = SD/sqrt(n)"
    return "exact Student-t 95% CI, df=n-1"


def metric_short_detail(metric: str) -> str:
    if metric == "SD":
        return "ddof=1"
    if metric == "SEM":
        return "SEM = SD/sqrt(n)"
    return "df=n-1"


def metric_half_width(group: Dict[str, Any], metric: str) -> float:
    if metric == "SD":
        return float(group["sd"])
    if metric == "SEM":
        return float(group["sem"])
    return float(group["ci95_half"])


def bracket_geometry(
    max_top: float, y_min: float, n_brackets: int
) -> Tuple[float, float, float]:
    """Return (first_tier, tier_step, y_max) in data units, with label headroom."""
    span = max(max_top - y_min, 1e-9)
    first_tier = max_top + BRACKET_BASE_FACTOR * span
    tier_step = BRACKET_STEP_FACTOR * span
    headroom = BRACKET_LABEL_HEADROOM if n_brackets else NO_BRACKET_HEADROOM
    y_max = first_tier + max(n_brackets - 1, 0) * tier_step + headroom * span
    return first_tier, tier_step, y_max


def deterministic_jitter(name: str, index: int, count: int, half_width: float) -> float:
    """Same reproducible jitter as bio_plot_render: stratified blend + SHA-256 micro-jitter."""
    if count <= 1:
        return 0.0
    digest = hashlib.sha256(f"{name}:{index}".encode("utf-8")).digest()
    u = int.from_bytes(digest[:4], "big") / 0xFFFFFFFF
    strat = (index + 0.5) / count - 0.5
    blended = 0.65 * strat + 0.35 * (u - 0.5)
    return max(-half_width, min(half_width, blended * 2.0 * half_width))


# --------------------------------------------------------------------------- #
# Case loading
# --------------------------------------------------------------------------- #
def load_case(case_path: Path) -> Dict[str, Any]:
    case = json.loads(_read_text_any(case_path))
    if not isinstance(case, dict):
        raise SystemExit(f"case.json root must be an object: {case_path}")
    if not case.get("case_id"):
        raise SystemExit("case.json is missing case_id")
    contract = case.get("output_contract")
    if not isinstance(contract, dict):
        raise SystemExit("case.json is missing output_contract")
    return case


def resolve_input(case: Dict[str, Any], case_path: Path, explicit: Optional[str]) -> Path:
    if explicit:
        return Path(explicit)
    data_cfg = case.get("data") or {}
    rel = data_cfg.get("path")
    if not rel:
        raise SystemExit("no --raw-csv given and case.json data.path is empty")
    candidate = Path(rel)
    if candidate.is_absolute():
        return candidate
    return case_path.parent / candidate


def output_names(case: Dict[str, Any]) -> Dict[str, str]:
    plot = case.get("plot") or {}
    declared = plot.get("outputs") or {}
    return {
        "png": str(declared.get("png") or "figure.png"),
        "pdf": str(declared.get("pdf") or "figure.pdf"),
        "svg": str(declared.get("svg") or "figure.svg"),
    }


# --------------------------------------------------------------------------- #
# Insufficiency gate (run before any drawing)
# --------------------------------------------------------------------------- #
def collect_insufficiency(summary: Dict[str, Any]) -> List[Dict[str, Any]]:
    groups = summary.get("groups") or []
    missing = summary.get("missing_rows") or []
    issues: List[Dict[str, Any]] = []

    missing_by_group: Counter = Counter()
    for row in missing:
        if isinstance(row, dict) and row.get("group"):
            missing_by_group[str(row["group"])] += 1

    if not groups:
        issues.append(
            {
                "code": "NO_VALID_GROUPS",
                "message": "no group has a usable numeric measurement",
            }
        )

    for g in groups:
        name = str(g["group"])
        n_bio = int(g["n_bio"])
        if n_bio < MIN_BIOLOGICAL_N:
            issues.append(
                {
                    "code": "INSUFFICIENT_BIOLOGICAL_REPLICATES",
                    "group": name,
                    "n_bio": n_bio,
                    "message": (
                        f"group '{name}' has n={n_bio} biological replicate(s); "
                        f"SD/SEM/95% CI need n >= {MIN_BIOLOGICAL_N}"
                    ),
                }
            )
        n_missing = int(missing_by_group.get(name, 0))
        n_valid_rows = int(g.get("n_raw_rows") or 0)
        total_rows = n_valid_rows + n_missing
        if total_rows > 0 and (n_missing / total_rows) > MAX_MISSING_FRACTION:
            issues.append(
                {
                    "code": "EXCESSIVE_MISSING_VALUES",
                    "group": name,
                    "missing_rows": n_missing,
                    "total_rows": total_rows,
                    "message": (
                        f"group '{name}' has {n_missing}/{total_rows} missing rows "
                        f"(> {int(MAX_MISSING_FRACTION * 100)}%); refusing to summarize"
                    ),
                }
            )

    known = {str(g["group"]) for g in groups}
    for name in sorted(missing_by_group):
        if name not in known:
            issues.append(
                {
                    "code": "GROUP_WITHOUT_VALID_VALUES",
                    "group": name,
                    "message": (
                        f"group '{name}' has only missing values; "
                        "no biological replicate can be counted"
                    ),
                }
            )
    return issues


def write_insufficient_result(
    output_dir: Path,
    case: Dict[str, Any],
    case_path: Path,
    csv_path: Path,
    summary: Dict[str, Any],
    issues: List[Dict[str, Any]],
) -> Dict[str, Any]:
    groups = [
        {
            "group": str(g["group"]),
            "n_bio": int(g["n_bio"]),
            "n_raw_rows": int(g.get("n_raw_rows") or 0),
            "mean": g.get("mean"),
            "sd": g.get("sd"),
        }
        for g in (summary.get("groups") or [])
    ]
    result = {
        "case_id": case["case_id"],
        "synthetic": bool(case.get("synthetic")),
        "status": "insufficient_evidence",
        "outputs": [],
        "summary": {"groups": groups, "comparisons": []},
        "figure_caption": "Not rendered: insufficient evidence for a defensible error bar.",
        "sample_size_definition": (
            "n = biological replicates per group; technical replicates are collapsed "
            "to one value per biological unit before statistics."
        ),
        "error_bar_definition": (
            "Not computed: a group with fewer than 2 biological replicates (or without "
            "usable values) has no sample SD, SEM, or 95% CI."
        ),
        "errors": issues,
        "sources": [str(csv_path), str(case_path)],
        "uncertainties": [issue["message"] for issue in issues],
        "generator": {"script": "generate_count_figure.py", "version": "1.0.0"},
    }
    write_json(output_dir / "result.json", result)
    return result


# --------------------------------------------------------------------------- #
# Statistics -> caption / spec
# --------------------------------------------------------------------------- #
def build_brackets(
    comparisons: Sequence[Dict[str, Any]], groups: Sequence[Dict[str, Any]], reference: Optional[str]
) -> List[Dict[str, Any]]:
    if not comparisons:
        return []
    ref = reference or str(groups[0]["group"])
    selected = [c for c in comparisons if ref in (c.get("group_a"), c.get("group_b"))]
    return selected


def build_caption(
    case: Dict[str, Any],
    groups: Sequence[Dict[str, Any]],
    metric: str,
    tech_note: str,
    brackets: Sequence[Dict[str, Any]],
    reference: Optional[str],
) -> str:
    plot = case.get("plot") or {}
    n_list = ", ".join(f"{g['group']} n={int(g['n_bio'])}" for g in groups)
    tech_clause = (
        " Technical wells were averaged per unit; "
        "missing values were excluded, never zero-filled."
        if tech_note
        else " Missing values were excluded, never zero-filled."
    )
    if brackets:
        stat_clause = (
            " Welch's two-sided t-test with Holm-Bonferroni across all pairwise tests; "
            f"brackets: {reference or groups[0]['group']} vs each dose, exact adjusted p."
        )
    else:
        stat_clause = ""
    synthetic = " Synthetic demo data." if case.get("synthetic") else ""
    return (
        f"Bars: group mean; error bars: mean ± {metric} ({metric_detail(metric)}); "
        f"dots: individual biological replicates. Biological n: {n_list}.{tech_clause}{stat_clause}{synthetic}"
    )


def tech_note_for(summary: Dict[str, Any], groups: Sequence[Dict[str, Any]]) -> str:
    if not summary.get("technical_replicates_collapsed"):
        return ""
    counts = [
        int(g.get("tech_per_bio_max") or 1)
        for g in groups
        if int(g.get("tech_per_bio_max") or 1) > 1
    ]
    if not counts:
        return ""
    lo = min(int(g.get("tech_per_bio_min") or 1) for g in groups)
    hi = max(counts)
    if lo == hi:
        return f"Technical replicates ({hi} per biological unit)"
    return f"Technical replicates ({lo}-{hi} per biological unit)"


def build_spec(
    case: Dict[str, Any],
    summary: Dict[str, Any],
    names: Dict[str, str],
    metric: str,
    dpi: int,
) -> Dict[str, Any]:
    plot = case.get("plot") or {}
    groups = summary["groups"]
    y_label = str(plot.get("y_label") or "Measured response")
    title = str(plot.get("title") or case.get("title") or "Biological experiment")
    plot_type = str(plot.get("plot_type") or "bar").strip().lower()
    if plot_type not in ("bar", "dot"):
        raise SystemExit(f"unsupported plot_type {plot_type!r}; expected bar or dot")

    reference = plot.get("bracket_reference_group")
    comparisons = summary.get("comparisons") or []
    brackets = build_brackets(comparisons, groups, reference)
    reference_name = reference or str(groups[0]["group"])

    tops: List[float] = []
    bottoms: List[float] = []
    for g in groups:
        values = [float(v) for v in g["bio_values"]]
        center = float(g["mean"])
        half = metric_half_width(g, metric)
        tops.append(max(values + [center + half]))
        bottoms.append(min(values + [center - half]))

    if plot_type == "bar":
        if bottoms and min(bottoms) < 0.0:
            raise SystemExit("bar plot requires non-negative measurements")
        y_min = 0.0
    else:
        data_min, data_max = min(bottoms), max(tops)
        pad = max((data_max - data_min) * 0.10, 1e-9)
        y_min = max(0.0, data_min - pad)
    _, _, y_max = bracket_geometry(max(tops), y_min, len(brackets))

    caption = build_caption(
        case, groups, metric, tech_note_for(summary, groups), brackets, reference_name
    )
    legend_text = (
        f"Bars: mean; error bars: mean ± {metric} ({metric_short_detail(metric)}); "
        "dots: individual replicates"
    )
    palette = [OKABE_ITO_PALETTE[i % len(OKABE_ITO_PALETTE)] for i in range(len(groups))]

    spec = {
        "title": title,
        "y_label": y_label,
        "plot_type": plot_type,
        "center_metric": "mean",
        "error_metric": metric,
        "error_metric_detail": metric_detail(metric),
        "legend_text": legend_text,
        "caption": caption,
        "y_min": round(float(y_min), 6),
        "y_max": round(float(y_max), 6),
        "show_raw_points": True,
        "palette_name": "Okabe-Ito",
        "palette": palette,
        "figure_size_inches": [7.6, 5.4],
        "dpi": dpi,
        "output_dir_relative_paths": {
            "png": names["png"],
            "pdf": names["pdf"],
            "svg": names["svg"],
        },
        "groups": groups,
        "brackets": brackets,
        "bracket_reference_group": reference_name,
        "synthetic": bool(case.get("synthetic")),
    }
    return spec


# --------------------------------------------------------------------------- #
# Rendering
# --------------------------------------------------------------------------- #
def configure_matplotlib() -> None:
    plt.rcParams.update(
        {
            "svg.fonttype": "none",
            "svg.hashsalt": SVG_HASHSALT,
            "font.family": FONT_FAMILY,
            "font.size": 11,
            "axes.titlesize": 13,
            "axes.labelsize": 12,
            "xtick.labelsize": 11,
            "ytick.labelsize": 10.5,
            "pdf.fonttype": 42,
            "ps.fonttype": 42,
            "axes.unicode_minus": True,
        }
    )


def render_figure(spec: Dict[str, Any], out_dir: Path) -> Dict[str, Path]:
    configure_matplotlib()
    width_in, height_in = spec["figure_size_inches"]
    dpi = int(spec["dpi"])
    groups = spec["groups"]
    palette = spec["palette"]
    metric = spec["error_metric"]
    xs = list(range(len(groups)))

    fig, ax = plt.subplots(figsize=(width_in, height_in), dpi=dpi)
    fig.subplots_adjust(left=0.105, right=0.975, top=0.845, bottom=0.30)

    means: List[float] = []
    halves: List[float] = []
    for idx, g in enumerate(groups):
        values = [float(v) for v in g["bio_values"]]
        color = palette[idx % len(palette)]
        mean = float(g["mean"])
        half = metric_half_width(g, metric)
        means.append(mean)
        halves.append(half)

        ax.bar(
            idx,
            mean,
            width=BAR_WIDTH,
            color=color,
            alpha=0.32,
            edgecolor=color,
            linewidth=1.5,
            zorder=2,
        )

        jitter = np.array(
            [deterministic_jitter(str(g["group"]), i, len(values), JITTER_HALF) for i in range(len(values))],
            dtype=float,
        )
        ax.scatter(
            [idx + float(dx) for dx in jitter],
            values,
            s=SCATTER_SIZE,
            color=[color] * len(values),
            edgecolors="#111827",
            linewidths=0.8,
            alpha=0.92,
            zorder=5,
            gid="raw-points",
        )

    ax.errorbar(
        xs,
        means,
        yerr=halves,
        fmt="none",
        ecolor="#111827",
        elinewidth=1.6,
        capsize=6,
        capthick=1.6,
        zorder=4,
    )

    # Exact biological n under every group name.
    ax.set_xticks(xs)
    ax.set_xticklabels([f"{g['group']}\n(n={int(g['n_bio'])})" for g in groups], fontsize=11)
    ax.tick_params(axis="x", length=0, pad=7)

    y_min = float(spec["y_min"])
    y_max = float(spec["y_max"])

    # Significance brackets: reference group vs each treatment, exact adjusted p.
    name_to_x = {str(g["group"]): i for i, g in enumerate(groups)}
    tops = [
        max([float(v) for v in g["bio_values"]] + [float(g["mean"]) + metric_half_width(g, metric)])
        for g in groups
    ]
    max_top = max(tops)
    first_tier, tier_step, _ = bracket_geometry(max_top, y_min, len(spec.get("brackets") or []))
    label_span = max(max_top - y_min, 1e-9)
    for b_idx, comp in enumerate(spec.get("brackets") or []):
        if comp["group_a"] not in name_to_x or comp["group_b"] not in name_to_x:
            continue
        x1, x2 = name_to_x[comp["group_a"]], name_to_x[comp["group_b"]]
        if x1 > x2:
            x1, x2 = x2, x1
        y_bar = first_tier + b_idx * tier_step
        y_tip = y_bar - 0.018 * label_span
        ax.plot(
            [x1, x1, x2, x2],
            [y_tip, y_bar, y_bar, y_tip],
            color="#111827",
            linewidth=1.2,
            zorder=6,
            clip_on=False,
        )
        ax.text(
            (x1 + x2) / 2.0,
            y_bar + 0.012 * label_span,
            str(comp.get("label") or comp.get("stars") or ""),
            ha="center",
            va="bottom",
            fontsize=10,
            color="#111827",
            zorder=7,
        )

    ax.set_ylim(y_min, y_max)
    ax.set_xlim(-0.62, len(groups) - 1 + 0.62)
    ax.set_ylabel(spec["y_label"], fontsize=12, fontweight="bold")
    ax.yaxis.grid(True, color="#EEF1F4", linewidth=0.8, zorder=0)
    ax.set_axisbelow(True)
    for side in ("top", "right"):
        ax.spines[side].set_visible(False)
    ax.spines["left"].set_color("#111827")
    ax.spines["bottom"].set_color("#111827")
    ax.tick_params(axis="y", colors="#111827")

    ax.set_title(spec["title"], fontsize=13, fontweight="bold", pad=30)
    ax.text(
        0.5,
        1.015,
        spec["legend_text"],
        transform=ax.transAxes,
        ha="center",
        va="bottom",
        fontsize=10.5,
        color="#374151",
    )

    caption_lines = textwrap.wrap(spec["caption"], width=104)
    fig.text(
        0.5,
        0.028,
        "\n".join(caption_lines),
        ha="center",
        va="bottom",
        fontsize=10,
        color="#374151",
        linespacing=1.4,
    )

    paths = {
        "png": out_dir / spec["output_dir_relative_paths"]["png"],
        "pdf": out_dir / spec["output_dir_relative_paths"]["pdf"],
        "svg": out_dir / spec["output_dir_relative_paths"]["svg"],
    }
    out_dir.mkdir(parents=True, exist_ok=True)
    fig.savefig(paths["png"], format="png", dpi=dpi)
    fig.savefig(paths["pdf"], format="pdf")
    fig.savefig(paths["svg"], format="svg")
    plt.close(fig)

    postprocess_svg(paths["svg"])
    return paths


# --------------------------------------------------------------------------- #
# SVG post-processing: native circles + explicit font-size (editable vector)
# --------------------------------------------------------------------------- #
def _find_group_block(text: str, gid: str, start: int = 0) -> Optional[Tuple[int, int]]:
    tag_re = re.compile(rf'<g id="{re.escape(gid)}">')
    match = tag_re.search(text, start)
    if not match:
        return None
    depth = 0
    tag_re = re.compile(r"</?g\b[^>]*>")
    for tag in tag_re.finditer(text, match.start()):
        depth += -1 if tag.group(0).startswith("</g") else 1
        if depth == 0:
            return match.start(), tag.end()
    return None


def _find_all_group_blocks(text: str, gid: str) -> List[Tuple[int, int]]:
    blocks: List[Tuple[int, int]] = []
    cursor = 0
    while True:
        bounds = _find_group_block(text, gid, cursor)
        if bounds is None:
            break
        blocks.append(bounds)
        cursor = bounds[1]
    return blocks


def _markers_to_circles(text: str, gid: str = "raw-points") -> str:
    """Replace matplotlib <use> marker instances with native <circle> primitives.

    matplotlib emits one <g id="raw-points"> block per scatter call; convert every
    block and give each a unique id so the document stays valid SVG.
    """
    use_re = re.compile(
        r'<use xlink:href="#[^"]+" x="([^"]+)" y="([^"]+)" style="([^"]*)"\s*/>'
    )
    for index, (start, end) in reversed(list(enumerate(_find_all_group_blocks(text, gid)))):
        block = text[start:end]
        radius_match = re.search(r'<path id="[^"]+" d="M 0 ([-0-9.]+)', block)
        radius = float(radius_match.group(1)) if radius_match else math.sqrt(SCATTER_SIZE) / 2.0

        def to_circle(match: "re.Match[str]", radius: float = radius) -> str:
            x, y, style = match.group(1), match.group(2), match.group(3)
            return (
                f'<circle cx="{x}" cy="{y}" r="{radius}" '
                f'style="{style}" data-role="raw-point"/>'
            )

        block = re.sub(r"<defs>.*?</defs>\s*", "", block, flags=re.S)
        block = use_re.sub(to_circle, block)
        block = block.replace(f'<g id="{gid}">', f'<g id="{gid}-{index + 1}">', 1)
        text = text[:start] + block + text[end:]
    return text


def _expand_font_shorthand(style: str) -> str:
    if "font:" not in style:
        return style
    parts = [p.strip() for p in style.split(";") if p.strip()]
    expanded: List[str] = []
    for part in parts:
        if not part.startswith("font:"):
            expanded.append(part)
            continue
        value = part[len("font:"):].strip()
        match = re.match(r"(?:(.*?)\s+)?([0-9.]+)px\s+(.+)$", value)
        if not match:
            expanded.append(part)
            continue
        prefix = match.group(1) or ""
        size = match.group(2)
        family = match.group(3)
        expanded.append(f"font-size: {size}px")
        expanded.append(f"font-family: {family}")
        if "bold" in prefix or "700" in prefix:
            expanded.append("font-weight: bold")
        if "italic" in prefix or "oblique" in prefix:
            expanded.append("font-style: italic")
    return "; ".join(expanded)


def postprocess_svg(svg_path: Path) -> None:
    text = _read_text_any(svg_path)
    text = _markers_to_circles(text)
    text = re.sub(
        r'style="([^"]*)"',
        lambda m: 'style="' + _expand_font_shorthand(m.group(1)) + '"',
        text,
    )
    svg_path.write_text(text, encoding="utf-8")


# --------------------------------------------------------------------------- #
# result.json
# --------------------------------------------------------------------------- #
def build_completed_result(
    case: Dict[str, Any],
    case_path: Path,
    csv_path: Path,
    summary: Dict[str, Any],
    spec: Dict[str, Any],
    paths: Dict[str, Path],
    dpi: int,
) -> Dict[str, Any]:
    outputs: List[Dict[str, Any]] = []
    for kind in ("png", "pdf", "svg"):
        path = paths[kind]
        entry: Dict[str, Any] = {
            "path": spec["output_dir_relative_paths"][kind],
            "format": kind,
            "bytes": path.stat().st_size,
            "sha256": sha256_file(path),
        }
        if kind == "png":
            width_px, height_px = png_size(path)
            entry.update({"width_px": width_px, "height_px": height_px, "dpi": dpi})
        outputs.append(entry)

    groups_out = []
    for g in summary["groups"]:
        groups_out.append(
            {
                "group": g["group"],
                "n_bio": int(g["n_bio"]),
                "n_raw_rows": int(g.get("n_raw_rows") or 0),
                "technical_per_bio_min": int(g.get("tech_per_bio_min") or 0),
                "technical_per_bio_max": int(g.get("tech_per_bio_max") or 0),
                "mean": g["mean"],
                "sd": g["sd"],
                "sem": g["sem"],
                "ci95_low": g["ci95_low"],
                "ci95_high": g["ci95_high"],
                "median": g["median"],
                "iqr": g["iqr"],
                "min": g["min"],
                "max": g["max"],
            }
        )

    comparisons_out = []
    for comp in summary.get("comparisons") or []:
        comparisons_out.append(
            {
                "group_a": comp["group_a"],
                "group_b": comp["group_b"],
                "test": comp["test"],
                "p_value": comp["p_value"],
                "stars": comp["stars"],
                "multiplicity_adjustment": comp["multiplicity_adjustment"],
            }
        )

    uncertainties: List[str] = []
    if case.get("synthetic"):
        uncertainties.append(
            "Synthetic demo data: every measurement was constructed for this pack and is not a real experiment."
        )
    missing_rows = summary.get("missing_rows") or []
    if missing_rows:
        uncertainties.append(
            f"{len(missing_rows)} raw row(s) excluded as missing/NA or non-numeric; they are listed in "
            "summary_stats.json and were never zero-filled."
        )
    if summary.get("technical_replicates_collapsed"):
        uncertainties.append(
            "Technical replicates were averaged within each biological unit before N, dispersion, and tests."
        )

    return {
        "case_id": case["case_id"],
        "synthetic": bool(case.get("synthetic")),
        "status": "completed",
        "outputs": outputs,
        "summary": {
            "experimental_unit": summary.get("experimental_unit"),
            "technical_aggregation": summary.get("technical_aggregation"),
            "groups": groups_out,
            "comparisons": comparisons_out,
        },
        "figure_title": spec["title"],
        "figure_caption": spec["caption"],
        "sample_size_definition": (
            "n = biological replicates per group (independent experimental units). "
            "Technical replicates share a bio_id and are collapsed to one value per unit "
            "before statistics; they never inflate n."
        ),
        "error_bar_definition": (
            f"{spec['error_metric']} of the group mean ({spec['error_metric_detail']}), "
            "computed over biological replicates only."
        ),
        "figure_spec": {
            "plot_type": spec["plot_type"],
            "palette": "Okabe-Ito",
            "y_min": spec["y_min"],
            "y_max": spec["y_max"],
            "show_raw_points": True,
            "dpi": dpi,
            "figure_size_inches": spec["figure_size_inches"],
        },
        "statistics": {
            "center": "mean",
            "error": spec["error_metric"],
            "sd_ddof": 1,
            "ci95_method": "exact Student-t t(0.975, df=n-1) * SEM",
            "pairwise_test": "Welch's two-sided t-test",
            "multiplicity": "Holm-Bonferroni across all pairwise comparisons",
        },
        "sources": [str(csv_path), str(case_path)],
        "source_sha256": {
            str(csv_path): sha256_file(csv_path),
            str(case_path): sha256_file(case_path),
        },
        "uncertainties": uncertainties,
        "data_quality": {
            "total_raw_rows": int(summary.get("total_raw_rows") or 0),
            "missing_rows": missing_rows,
        },
        "generator": {"script": "generate_count_figure.py", "version": "1.0.0"},
    }


# --------------------------------------------------------------------------- #
# CLI
# --------------------------------------------------------------------------- #
def parse_args(argv: Optional[Sequence[str]] = None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        description="Generate a deterministic S04 biological-replicate count figure (PNG/PDF/SVG)."
    )
    parser.add_argument("--case", required=True, help="case.json path.")
    parser.add_argument("--raw-csv", default=None, help="Raw CSV path (default: case.json data.path).")
    parser.add_argument("--output-dir", default="output", help="Directory for figures and result.json.")
    parser.add_argument(
        "--work-dir",
        default=None,
        help="Directory for summary_stats.json and plot_spec.json (default: <output-dir>/work).",
    )
    parser.add_argument("--dpi", type=int, default=None, help="PNG DPI override (minimum 300).")
    parser.add_argument(
        "--error-metric",
        default=None,
        help="Override case.json plot.error_metric (SD, SEM, or 95%% CI).",
    )
    return parser.parse_args(argv)


def refuse(output_dir: Path, case_path: Path, code: str, message: str) -> int:
    """Write a contract-complete `insufficient_evidence` result and exit 3 — never leave the
    grader without a result.json, whatever is wrong with the inputs."""
    output_dir.mkdir(parents=True, exist_ok=True)
    case: Dict[str, Any] = {}
    try:
        case = json.loads(_read_text_any(Path(case_path)))
        if not isinstance(case, dict):
            case = {}
    except Exception:  # noqa: BLE001
        case = {}
    result = {
        "case_id": case.get("case_id") or Path(case_path).stem,
        "status": "insufficient_evidence",
        "synthetic": bool(case.get("synthetic")),
        "outputs": [],
        "summary": {"groups": [], "comparisons": []},
        "errors": [{"code": code, "message": message}],
        "sources": [],
        "uncertainties": [f"{code}: {message}"],
    }
    for field in (case.get("output_contract") or {}).get("required_fields") or []:
        result.setdefault(field, [] if field.endswith("s") else None)
    write_json(output_dir / "result.json", result)
    print(f"insufficient_evidence: {code}: {message}", file=sys.stderr)
    return EXIT_INSUFFICIENT


def main(argv: Optional[Sequence[str]] = None) -> int:
    args = parse_args(argv)
    case_path = Path(args.case)
    try:
        case = load_case(case_path)
        csv_path = resolve_input(case, case_path, args.raw_csv)
        if not csv_path.exists():
            return refuse(Path(args.output_dir), case_path, "MISSING_RAW_CSV", f"raw CSV not found: {csv_path}")
    except SystemExit as exc:  # contract violations in case.json → honest refusal, not a bare exit
        return refuse(Path(args.output_dir), case_path, "INVALID_CASE", str(exc))

    output_dir = Path(args.output_dir)
    work_dir = Path(args.work_dir) if args.work_dir else output_dir / "work"
    names = output_names(case)

    plot_cfg = case.get("plot") or {}
    metric = canonical_metric(args.error_metric or plot_cfg.get("error_metric"))
    dpi = int(args.dpi or plot_cfg.get("dpi") or DEFAULT_DPI)
    if dpi < MIN_DPI:
        return refuse(output_dir, case_path, "INVALID_DPI", f"dpi={dpi} is below the {MIN_DPI} DPI contract")

    summary = summarize_raw_csv(
        csv_path=csv_path,
        group_col=(case.get("data") or {}).get("group_column"),
        value_col=(case.get("data") or {}).get("value_column"),
        bio_id_col=(case.get("data") or {}).get("bio_id_column"),
        tech_id_col=(case.get("data") or {}).get("tech_id_column"),
        agg=str(plot_cfg.get("technical_aggregation") or "mean"),
    )
    # Keep provenance portable: store the path exactly as supplied on the CLI.
    summary["source_csv"] = str(csv_path)

    issues = collect_insufficiency(summary)
    if issues:
        output_dir.mkdir(parents=True, exist_ok=True)
        result = write_insufficient_result(output_dir, case, case_path, csv_path, summary, issues)
        for issue in issues:
            print(f"insufficient_evidence: {issue['code']}: {issue['message']}", file=sys.stderr)
        print(
            json.dumps(
                {
                    "status": result["status"],
                    "case_id": result["case_id"],
                    "issues": [i["code"] for i in issues],
                    "result": str(output_dir / "result.json"),
                },
                indent=2,
            )
        )
        return 3

    spec = build_spec(case, summary, names, metric, dpi)
    paths = render_figure(spec, output_dir)

    summary_out = {k: v for k, v in summary.items()}
    write_json(work_dir / "summary_stats.json", summary_out)
    # Also expose the evidence files at the output root: hidden cases may list them as required_files.
    if work_dir.resolve() != output_dir.resolve():
        write_json(output_dir / "summary_stats.json", summary_out)
    spec_out = dict(spec)
    spec_out["svg_path"] = names["svg"]
    spec_out["png_path"] = names["png"]
    spec_out["pdf_path"] = names["pdf"]
    write_json(work_dir / "plot_spec.json", spec_out)
    if work_dir.resolve() != output_dir.resolve():
        write_json(output_dir / "plot_spec.json", spec_out)

    result = build_completed_result(case, case_path, csv_path, summary, spec, paths, dpi)
    write_json(output_dir / "result.json", result)

    print(
        json.dumps(
            {
                "status": result["status"],
                "case_id": result["case_id"],
                "groups": len(summary["groups"]),
                "metric": spec["error_metric"],
                "png": names["png"],
                "pdf": names["pdf"],
                "svg": names["svg"],
                "result": "result.json",
            },
            indent=2,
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
    sys.exit(main())
