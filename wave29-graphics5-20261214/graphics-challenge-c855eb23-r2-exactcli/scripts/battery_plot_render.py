#!/usr/bin/env python3
"""Publication-grade battery electrochemistry plotting & metrics CLI (S02).

Supports:
  - Galvanostatic Charge-Discharge (GCD) voltage-vs-specific-capacity curves
    with strictly separated charge/discharge branches
  - Dual-y-axis cycling stability (left: specific discharge capacity mAh g^-1,
    filled markers) + Coulombic efficiency (right: CE %, hollow markers) with
    color-coded axis/spine/tick matching and non-colliding y-axis zoom
  - Rate-capability step plots with C-rate plateau labels & recovery metrics
  - Editable SVG (rcParams["svg.fonttype"] = "none" or pure-stdlib SVG fallback)
    and >= 300 DPI PNG export

Compatible with Python 3.9+. Matplotlib is optional (pure-stdlib SVG fallback
and exact metrics computation work without third-party dependencies).
"""

from __future__ import annotations

import argparse
import csv
import json
import math
import os
import sys
from pathlib import Path
from typing import Any, Dict, List, Optional, Sequence, Tuple
from xml.sax.saxutils import escape as xml_escape

OKABE_ITO: List[str] = [
    "#0072B2",  # Blue
    "#D55E00",  # Vermilion
    "#009E73",  # Bluish green
    "#E69F00",  # Orange
    "#CC79A7",  # Reddish purple
    "#56B4E9",  # Sky blue
    "#000000",  # Black
]

MARKERS: List[str] = ["o", "s", "^", "D", "v", "P", "X"]

SAMPLE_ALIASES = ("sample", "cell", "material", "electrode", "series", "group")
CYCLE_ALIASES = ("cycle", "cycle_number", "cycle_idx", "cycle_id", "n_cycle")
BRANCH_ALIASES = ("branch", "half_cycle", "step", "mode", "state", "direction")
GCD_CAP_ALIASES = (
    "capacity_mah_g",
    "specific_capacity_mah_g",
    "capacity",
    "specific_capacity",
    "q_mah_g",
)
VOLTAGE_ALIASES = ("voltage_v", "voltage", "potential_v", "potential", "v")
CRATE_ALIASES = ("c_rate", "crate", "rate", "current_rate", "current_density")
CHG_CAP_ALIASES = (
    "charge_capacity_mah_g",
    "q_charge",
    "charge_capacity",
    "specific_charge_capacity",
    "chg_cap",
)
DCHG_CAP_ALIASES = (
    "discharge_capacity_mah_g",
    "q_discharge",
    "discharge_capacity",
    "specific_discharge_capacity",
    "dchg_cap",
    "capacity_mah_g",
    "capacity",
)
CE_ALIASES = (
    "ce_pct",
    "coulombic_efficiency_pct",
    "coulombic_efficiency",
    "ce",
    "efficiency_pct",
)


def _find_col(fieldnames: Sequence[str], aliases: Sequence[str]) -> Optional[str]:
    lower_map = {name.strip().lower(): name for name in fieldnames if name}
    for alias in aliases:
        if alias in lower_map:
            return lower_map[alias]
    return None


def _parse_float(val: Any) -> Optional[float]:
    if val is None:
        return None
    s = str(val).strip()
    if not s or s.lower() in {"na", "n/a", "nan", "null", "none", "-"}:
        return None
    try:
        num = float(s)
    except ValueError:
        return None
    return num if math.isfinite(num) else None


def _parse_int(val: Any) -> Optional[int]:
    num = _parse_float(val)
    if num is None:
        return None
    return int(round(num))


def _norm_branch(val: Any) -> str:
    s = str(val or "").strip().lower()
    if s in {"charge", "chg", "c", "charging", "delithiation", "oxidation"}:
        return "charge"
    if s in {"discharge", "dis", "dchg", "d", "discharging", "lithiation", "reduction"}:
        return "discharge"
    return s


def _read_csv_rows(path: Path) -> Tuple[List[str], List[Dict[str, str]]]:
    with path.open("r", encoding="utf-8-sig", newline="") as fh:
        reader = csv.DictReader(fh)
        fieldnames = list(reader.fieldnames or [])
        rows = [dict(row) for row in reader]
    return fieldnames, rows


def load_gcd_data(path: Path) -> Dict[str, Any]:
    fieldnames, rows = _read_csv_rows(path)
    sample_col = _find_col(fieldnames, SAMPLE_ALIASES)
    cycle_col = _find_col(fieldnames, CYCLE_ALIASES)
    branch_col = _find_col(fieldnames, BRANCH_ALIASES)
    cap_col = _find_col(fieldnames, GCD_CAP_ALIASES)
    volt_col = _find_col(fieldnames, VOLTAGE_ALIASES)
    crate_col = _find_col(fieldnames, CRATE_ALIASES)

    if not cap_col or not volt_col:
        raise ValueError(
            f"GCD CSV {path} missing required capacity or voltage columns: {fieldnames}"
        )

    samples: Dict[str, Dict[int, Dict[str, List[Tuple[float, float]]]]] = {}
    c_rates: List[str] = []
    v_min: Optional[float] = None
    v_max: Optional[float] = None

    for row in rows:
        sample = (row.get(sample_col, "") if sample_col else "").strip() or "Cell-1"
        cycle = _parse_int(row.get(cycle_col)) if cycle_col else 1
        if cycle is None:
            cycle = 1
        branch = _norm_branch(row.get(branch_col)) if branch_col else "unlabeled"
        cap = _parse_float(row.get(cap_col))
        volt = _parse_float(row.get(volt_col))
        if cap is None or volt is None:
            continue
        if crate_col:
            cr = (row.get(crate_col) or "").strip()
            if cr and cr not in c_rates:
                c_rates.append(cr)
        v_min = volt if v_min is None else min(v_min, volt)
        v_max = volt if v_max is None else max(v_max, volt)
        samples.setdefault(sample, {}).setdefault(cycle, {}).setdefault(branch, []).append(
            (cap, volt)
        )

    summary: Dict[str, Any] = {}
    for sample, cyc_map in samples.items():
        all_branches = sorted({b for bmap in cyc_map.values() for b in bmap.keys()})
        max_chg = max(
            (pt[0] for bmap in cyc_map.values() for pt in bmap.get("charge", [])),
            default=None,
        )
        max_dchg = max(
            (pt[0] for bmap in cyc_map.values() for pt in bmap.get("discharge", [])),
            default=None,
        )
        all_v = [
            pt[1]
            for bmap in cyc_map.values()
            for pts in bmap.values()
            for pt in pts
        ]
        summary[sample] = {
            "cycles": sorted(cyc_map.keys()),
            "branches": all_branches,
            "voltage_min_v": round(min(all_v), 4) if all_v else None,
            "voltage_max_v": round(max(all_v), 4) if all_v else None,
            "max_charge_capacity_mah_g": round(max_chg, 4) if max_chg is not None else None,
            "max_discharge_capacity_mah_g": round(max_dchg, 4) if max_dchg is not None else None,
        }

    return {
        "samples": samples,
        "summary": summary,
        "branches_separated": branch_col is not None,
        "c_rates": c_rates,
        "voltage_window_v": [round(v_min, 4), round(v_max, 4)]
        if v_min is not None and v_max is not None
        else None,
    }


def load_cycling_data(path: Path, ref_cycle: Optional[int] = None) -> Dict[str, Any]:
    fieldnames, rows = _read_csv_rows(path)
    sample_col = _find_col(fieldnames, SAMPLE_ALIASES)
    cycle_col = _find_col(fieldnames, CYCLE_ALIASES)
    chg_col = _find_col(fieldnames, CHG_CAP_ALIASES)
    dchg_col = _find_col(fieldnames, DCHG_CAP_ALIASES)
    ce_col = _find_col(fieldnames, CE_ALIASES)
    crate_col = _find_col(fieldnames, CRATE_ALIASES)

    if not cycle_col or not dchg_col:
        raise ValueError(
            f"Cycling CSV {path} missing cycle or discharge capacity columns: {fieldnames}"
        )

    samples: Dict[str, List[Dict[str, Any]]] = {}
    c_rates: List[str] = []

    for row in rows:
        sample = (row.get(sample_col, "") if sample_col else "").strip() or "Cell-1"
        cycle = _parse_int(row.get(cycle_col))
        dchg = _parse_float(row.get(dchg_col))
        chg = _parse_float(row.get(chg_col)) if chg_col else None
        ce_rep = _parse_float(row.get(ce_col)) if ce_col else None
        if cycle is None or dchg is None:
            continue
        if crate_col:
            cr = (row.get(crate_col) or "").strip()
            if cr and cr not in c_rates:
                c_rates.append(cr)

        ce_calc: Optional[float] = None
        if chg is not None and chg > 0:
            ce_calc = (dchg / chg) * 100.0
        ce_val = ce_calc if ce_calc is not None else ce_rep

        samples.setdefault(sample, []).append(
            {
                "cycle": cycle,
                "charge_capacity_mah_g": chg,
                "discharge_capacity_mah_g": dchg,
                "ce_pct": ce_val,
                "ce_reported_pct": ce_rep,
            }
        )

    summary: Dict[str, Any] = {}
    for sample, pts in samples.items():
        pts.sort(key=lambda item: item["cycle"])
        ref_pt = pts[0]
        if ref_cycle is not None:
            for pt in pts:
                if pt["cycle"] == ref_cycle:
                    ref_pt = pt
                    break
        last_pt = pts[-1]
        c_init = ref_pt["discharge_capacity_mah_g"]
        c_final = last_pt["discharge_capacity_mah_g"]
        retention = (c_final / c_init * 100.0) if c_init > 0 else None
        ce_vals = [pt["ce_pct"] for pt in pts if pt["ce_pct"] is not None]
        ce_above_100 = [
            pt["cycle"] for pt in pts if pt["ce_pct"] is not None and pt["ce_pct"] > 100.0
        ]
        summary[sample] = {
            "cycle_count": len(pts),
            "first_cycle": pts[0]["cycle"],
            "last_cycle": last_pt["cycle"],
            "ref_cycle": ref_pt["cycle"],
            "initial_discharge_mah_g": round(c_init, 4),
            "final_discharge_mah_g": round(c_final, 4),
            "retention_pct": round(retention, 4) if retention is not None else None,
            "ice_pct": round(ce_vals[0], 4) if ce_vals else None,
            "avg_ce_pct": round(sum(ce_vals) / len(ce_vals), 4) if ce_vals else None,
            "min_ce_pct": round(min(ce_vals), 4) if ce_vals else None,
            "max_ce_pct": round(max(ce_vals), 4) if ce_vals else None,
            "ce_above_100_cycles": ce_above_100,
        }

    return {"samples": samples, "summary": summary, "c_rates": c_rates}


def load_rate_data(path: Path) -> Dict[str, Any]:
    fieldnames, rows = _read_csv_rows(path)
    sample_col = _find_col(fieldnames, SAMPLE_ALIASES)
    cycle_col = _find_col(fieldnames, CYCLE_ALIASES)
    crate_col = _find_col(fieldnames, CRATE_ALIASES)
    dchg_col = _find_col(fieldnames, DCHG_CAP_ALIASES)

    if not cycle_col or not crate_col or not dchg_col:
        raise ValueError(
            f"Rate CSV {path} missing cycle, c_rate, or discharge capacity columns: {fieldnames}"
        )

    samples: Dict[str, List[Dict[str, Any]]] = {}
    all_rates: List[str] = []

    for row in rows:
        sample = (row.get(sample_col, "") if sample_col else "").strip() or "Cell-1"
        cycle = _parse_int(row.get(cycle_col))
        crate = (row.get(crate_col) or "").strip()
        dchg = _parse_float(row.get(dchg_col))
        if cycle is None or not crate or dchg is None:
            continue
        if crate not in all_rates:
            all_rates.append(crate)
        samples.setdefault(sample, []).append(
            {"cycle": cycle, "c_rate": crate, "discharge_capacity_mah_g": dchg}
        )

    summary: Dict[str, Any] = {}
    for sample, pts in samples.items():
        pts.sort(key=lambda item: item["cycle"])
        steps: List[Dict[str, Any]] = []
        for pt in pts:
            if not steps or steps[-1]["c_rate"] != pt["c_rate"]:
                steps.append(
                    {
                        "step_index": len(steps),
                        "c_rate": pt["c_rate"],
                        "cycles": [pt["cycle"]],
                        "values": [pt["discharge_capacity_mah_g"]],
                    }
                )
            else:
                steps[-1]["cycles"].append(pt["cycle"])
                steps[-1]["values"].append(pt["discharge_capacity_mah_g"])

        step_summaries: List[Dict[str, Any]] = []
        for st in steps:
            mean_val = sum(st["values"]) / len(st["values"])
            step_summaries.append(
                {
                    "step_index": st["step_index"],
                    "c_rate": st["c_rate"],
                    "start_cycle": st["cycles"][0],
                    "end_cycle": st["cycles"][-1],
                    "n_cycles": len(st["cycles"]),
                    "mean_discharge_mah_g": round(mean_val, 4),
                }
            )

        recovery_pct: Optional[float] = None
        initial_rate = step_summaries[0]["c_rate"] if step_summaries else None
        return_rate = step_summaries[-1]["c_rate"] if len(step_summaries) > 1 else None
        if (
            len(step_summaries) >= 2
            and initial_rate == return_rate
            and step_summaries[0]["mean_discharge_mah_g"] > 0
        ):
            recovery_pct = round(
                (
                    step_summaries[-1]["mean_discharge_mah_g"]
                    / step_summaries[0]["mean_discharge_mah_g"]
                )
                * 100.0,
                4,
            )

        summary[sample] = {
            "steps": step_summaries,
            "initial_rate": initial_rate,
            "return_rate": return_rate,
            "recovery_pct": recovery_pct,
        }

    return {"samples": samples, "summary": summary, "c_rates": all_rates}


def compute_ce_ylim(cycling_data: Dict[str, Any]) -> Tuple[float, float]:
    ce_vals = [
        pt["ce_pct"]
        for pts in cycling_data["samples"].values()
        for pt in pts
        if pt["ce_pct"] is not None
    ]
    if not ce_vals:
        return (0.0, 105.0)
    min_ce = min(ce_vals)
    max_ce = max(ce_vals)
    upper = max(102.0, math.ceil(max_ce + 1.5))
    if min_ce >= 85.0:
        return (80.0, upper)
    if min_ce >= 60.0:
        return (50.0, upper)
    return (0.0, max(105.0, upper))


def build_metrics_and_spec(
    gcd_data: Optional[Dict[str, Any]],
    cycling_data: Optional[Dict[str, Any]],
    rate_data: Optional[Dict[str, Any]],
    title: str,
    voltage_ref: str,
    mass_loading: Optional[str],
    dpi: int,
) -> Tuple[Dict[str, Any], Dict[str, Any]]:
    c_rates: List[str] = []
    for block in (gcd_data, cycling_data, rate_data):
        if block:
            for cr in block.get("c_rates", []):
                if cr not in c_rates:
                    c_rates.append(cr)

    metrics: Dict[str, Any] = {
        "metadata": {
            "voltage_ref": voltage_ref,
            "mass_loading": mass_loading,
            "voltage_window_v": gcd_data.get("voltage_window_v") if gcd_data else None,
            "c_rates": c_rates,
        }
    }
    if gcd_data:
        metrics["gcd"] = {"samples": gcd_data["summary"]}
    if cycling_data:
        metrics["cycling"] = {"samples": cycling_data["summary"]}
    if rate_data:
        metrics["rate"] = {"samples": rate_data["summary"]}

    panels: List[Dict[str, Any]] = []
    panel_letters = ["a", "b", "c", "d"]

    if gcd_data:
        panels.append(
            {
                "panel_id": panel_letters[len(panels)],
                "plot_type": "gcd",
                "x_label": "Specific Capacity (mAh g^-1)",
                "y_label": f"Voltage ({voltage_ref})",
                "branches_separated": bool(gcd_data["branches_separated"]),
                "series": list(gcd_data["samples"].keys()),
            }
        )
    if cycling_data:
        ce_ylim = compute_ce_ylim(cycling_data)
        panels.append(
            {
                "panel_id": panel_letters[len(panels)],
                "plot_type": "cycling_dual_y",
                "x_label": "Cycle Number",
                "y_left_label": "Specific Discharge Capacity (mAh g^-1)",
                "y_right_label": "Coulombic Efficiency (%)",
                "y_left_color": OKABE_ITO[0],
                "y_right_color": OKABE_ITO[1],
                "y_right_limits": [ce_ylim[0], ce_ylim[1]],
                "capacity_marker_style": "filled",
                "ce_marker_style": "hollow",
                "series": list(cycling_data["samples"].keys()),
            }
        )
    if rate_data:
        first_sample = next(iter(rate_data["summary"].values()), {})
        rate_labels = [st["c_rate"] for st in first_sample.get("steps", [])]
        panels.append(
            {
                "panel_id": panel_letters[len(panels)],
                "plot_type": "rate",
                "x_label": "Cycle Number",
                "y_label": "Specific Discharge Capacity (mAh g^-1)",
                "rate_labels": rate_labels,
                "series": list(rate_data["samples"].keys()),
            }
        )

    spec: Dict[str, Any] = {
        "title": title,
        "voltage_ref": voltage_ref,
        "mass_loading": mass_loading,
        "palette": "okabe-ito",
        "dpi": dpi,
        "panels": panels,
    }
    return metrics, spec


def _render_matplotlib(
    gcd_data: Optional[Dict[str, Any]],
    cycling_data: Optional[Dict[str, Any]],
    rate_data: Optional[Dict[str, Any]],
    spec: Dict[str, Any],
    svg_path: Optional[Path],
    png_path: Optional[Path],
    dpi: int,
) -> None:
    import matplotlib

    matplotlib.use("Agg")
    import matplotlib.pyplot as plt

    plt.rcParams.update(
        {
            "svg.fonttype": "none",
            "font.family": "sans-serif",
            "font.sans-serif": ["DejaVu Sans", "Arial", "Helvetica"],
            "font.size": 10.5,
            "axes.titlesize": 11.5,
            "axes.labelsize": 11.0,
            "xtick.labelsize": 10.0,
            "ytick.labelsize": 10.0,
            "legend.fontsize": 10.0,
            "axes.linewidth": 1.1,
            "lines.linewidth": 1.8,
        }
    )

    panels = spec["panels"]
    n_panels = len(panels)
    if n_panels == 0:
        raise ValueError("No data panels provided to render.")

    fig, axes = plt.subplots(
        1,
        n_panels,
        figsize=(5.6 * n_panels, 4.6),
        squeeze=False,
    )
    ax_list = list(axes[0])

    for idx, panel in enumerate(panels):
        ax = ax_list[idx]
        ptype = panel["plot_type"]
        label_prefix = f"({panel['panel_id']}) " if n_panels > 1 else ""

        if ptype == "gcd" and gcd_data is not None:
            color_idx = 0
            for sample, cyc_map in gcd_data["samples"].items():
                for cyc in sorted(cyc_map.keys()):
                    color = OKABE_ITO[color_idx % len(OKABE_ITO)]
                    bmap = cyc_map[cyc]
                    labeled = False
                    for branch_name, style in (("charge", "--"), ("discharge", "-")):
                        pts = bmap.get(branch_name)
                        if not pts:
                            continue
                        xs = [p[0] for p in pts]
                        ys = [p[1] for p in pts]
                        lbl = (
                            f"{sample} C{cyc} ({'chg/dchg'})"
                            if not labeled
                            else None
                        )
                        ax.plot(xs, ys, linestyle=style, color=color, label=lbl)
                        labeled = True
                    color_idx += 1
            ax.set_xlabel(panel["x_label"])
            ax.set_ylabel(panel["y_label"])
            ax.set_title(f"{label_prefix}GCD Voltage Profiles")
            ax.grid(True, linestyle=":", alpha=0.4)
            ax.legend(frameon=False, loc="best")

        elif ptype == "cycling_dual_y" and cycling_data is not None:
            ax_ce = ax.twinx()
            left_color = panel["y_left_color"]
            right_color = panel["y_right_color"]
            for s_idx, (sample, pts) in enumerate(cycling_data["samples"].items()):
                cap_color = left_color if s_idx == 0 else OKABE_ITO[(s_idx + 2) % len(OKABE_ITO)]
                ce_color = right_color if s_idx == 0 else cap_color
                marker = MARKERS[s_idx % len(MARKERS)]
                cycles = [pt["cycle"] for pt in pts]
                dchgs = [pt["discharge_capacity_mah_g"] for pt in pts]
                ces = [pt["ce_pct"] for pt in pts]

                ax.plot(
                    cycles,
                    dchgs,
                    color=cap_color,
                    marker=marker,
                    markersize=5.0,
                    markerfacecolor=cap_color,
                    markeredgecolor=cap_color,
                    label=f"{sample} Cap.",
                )
                ce_cycles = [c for c, v in zip(cycles, ces) if v is not None]
                ce_vals = [v for v in ces if v is not None]
                if ce_cycles:
                    ax_ce.plot(
                        ce_cycles,
                        ce_vals,
                        color=ce_color,
                        linestyle="--",
                        marker=marker,
                        markersize=5.0,
                        markerfacecolor="none",
                        markeredgecolor=ce_color,
                        markeredgewidth=1.2,
                        label=f"{sample} CE",
                    )

            ax.set_xlabel(panel["x_label"])
            ax.set_ylabel(panel["y_left_label"], color=left_color)
            ax.tick_params(axis="y", colors=left_color)
            ax.spines["left"].set_color(left_color)

            ax_ce.set_ylabel(panel["y_right_label"], color=right_color)
            ax_ce.tick_params(axis="y", colors=right_color)
            ax_ce.spines["right"].set_color(right_color)
            ax_ce.set_ylim(panel["y_right_limits"][0], panel["y_right_limits"][1])

            ax.set_title(f"{label_prefix}Cycling Stability & CE")
            ax.grid(True, linestyle=":", alpha=0.4)

            h1, l1 = ax.get_legend_handles_labels()
            h2, l2 = ax_ce.get_legend_handles_labels()
            ax.legend(h1 + h2, l1 + l2, frameon=False, loc="lower left")

        elif ptype == "rate" and rate_data is not None:
            y_all: List[float] = []
            for s_idx, (sample, pts) in enumerate(rate_data["samples"].items()):
                color = OKABE_ITO[s_idx % len(OKABE_ITO)]
                marker = MARKERS[s_idx % len(MARKERS)]
                cycles = [pt["cycle"] for pt in pts]
                caps = [pt["discharge_capacity_mah_g"] for pt in pts]
                y_all.extend(caps)
                ax.plot(
                    cycles,
                    caps,
                    color=color,
                    marker=marker,
                    markersize=5.0,
                    markerfacecolor=color,
                    label=sample,
                )
            first_summary = next(iter(rate_data["summary"].values()), {})
            y_max = max(y_all) if y_all else 200.0
            y_min = min(y_all) if y_all else 0.0
            span = max(y_max - y_min, 20.0)
            ax.set_ylim(max(0.0, y_min - 0.15 * span), y_max + 0.25 * span)
            for st in first_summary.get("steps", []):
                mid_x = 0.5 * (st["start_cycle"] + st["end_cycle"])
                ax.text(
                    mid_x,
                    st["mean_discharge_mah_g"] + 0.08 * span,
                    st["c_rate"],
                    ha="center",
                    va="bottom",
                    fontsize=10.0,
                )
            ax.set_xlabel(panel["x_label"])
            ax.set_ylabel(panel["y_label"])
            ax.set_title(f"{label_prefix}Rate Capability")
            ax.grid(True, linestyle=":", alpha=0.4)
            ax.legend(frameon=False, loc="lower left")

    subtitle_parts: List[str] = []
    if spec.get("title"):
        subtitle_parts.append(spec["title"])
    if spec.get("mass_loading"):
        subtitle_parts.append(f"Mass loading: {spec['mass_loading']}")
    if subtitle_parts:
        fig.suptitle(" | ".join(subtitle_parts), fontsize=12.0, y=0.98)

    fig.tight_layout(rect=[0.0, 0.0, 1.0, 0.93] if subtitle_parts else None)

    if svg_path is not None:
        svg_path.parent.mkdir(parents=True, exist_ok=True)
        fig.savefig(str(svg_path), format="svg")
    if png_path is not None:
        png_path.parent.mkdir(parents=True, exist_ok=True)
        fig.savefig(str(png_path), format="png", dpi=dpi)
    plt.close(fig)


def _render_svg_stdlib(
    gcd_data: Optional[Dict[str, Any]],
    cycling_data: Optional[Dict[str, Any]],
    rate_data: Optional[Dict[str, Any]],
    spec: Dict[str, Any],
    svg_path: Path,
) -> None:
    """Pure-stdlib editable SVG fallback (zero third-party dependencies)."""
    panels = spec["panels"]
    n_panels = len(panels)
    if n_panels == 0:
        raise ValueError("No data panels provided to render.")

    panel_w = 420.0
    panel_h = 320.0
    pad_l, pad_r, pad_t, pad_b = 72.0, 72.0, 56.0, 56.0
    total_w = panel_w * n_panels
    total_h = panel_h + 32.0

    elems: List[str] = [
        f'<svg xmlns="http://www.w3.org/2000/svg" width="{total_w:.1f}" height="{total_h:.1f}" '
        f'viewBox="0 0 {total_w:.1f} {total_h:.1f}">',
        '<rect x="0" y="0" width="100%" height="100%" fill="#ffffff"/>',
    ]

    header_parts = [p for p in (spec.get("title"), f"Mass loading: {spec['mass_loading']}" if spec.get("mass_loading") else None) if p]
    if header_parts:
        elems.append(
            f'<text x="{total_w / 2:.1f}" y="22.0" text-anchor="middle" '
            f'font-family="DejaVu Sans, Arial, sans-serif" font-size="12pt" font-weight="bold" fill="#111111">'
            f'{xml_escape(" | ".join(header_parts))}</text>'
        )

    def _map(val: float, vmin: float, vmax: float, p0: float, p1: float) -> float:
        if vmax <= vmin:
            return 0.5 * (p0 + p1)
        return p0 + (val - vmin) / (vmax - vmin) * (p1 - p0)

    for idx, panel in enumerate(panels):
        ox = idx * panel_w
        oy = 28.0
        x0, x1 = ox + pad_l, ox + panel_w - pad_r
        y0, y1 = oy + pad_t, oy + panel_h - pad_b
        ptype = panel["plot_type"]

        # Plot frame
        elems.append(
            f'<rect x="{x0:.1f}" y="{y0:.1f}" width="{x1 - x0:.1f}" height="{y1 - y0:.1f}" '
            f'fill="none" stroke="#333333" stroke-width="1.1"/>'
        )
        # X label
        elems.append(
            f'<text x="{0.5 * (x0 + x1):.1f}" y="{y1 + 38.0:.1f}" text-anchor="middle" '
            f'font-family="DejaVu Sans, Arial, sans-serif" font-size="11pt" fill="#111111">'
            f'{xml_escape(panel["x_label"])}</text>'
        )

        if ptype == "gcd" and gcd_data is not None:
            all_pts = [
                pt
                for cyc_map in gcd_data["samples"].values()
                for bmap in cyc_map.values()
                for pts in bmap.values()
                for pt in pts
            ]
            xmin = min(p[0] for p in all_pts)
            xmax = max(p[0] for p in all_pts)
            ymin = min(p[1] for p in all_pts)
            ymax = max(p[1] for p in all_pts)
            c_idx = 0
            for cyc_map in gcd_data["samples"].values():
                for cyc in sorted(cyc_map.keys()):
                    color = OKABE_ITO[c_idx % len(OKABE_ITO)]
                    for bname, dash in (("charge", "5,3"), ("discharge", "")):
                        pts = cyc_map[cyc].get(bname, [])
                        if len(pts) >= 2:
                            d = " ".join(
                                f'{"M" if i == 0 else "L"}{_map(p[0], xmin, xmax, x0, x1):.1f},{_map(p[1], ymin, ymax, y1, y0):.1f}'
                                for i, p in enumerate(pts)
                            )
                            dash_attr = f' stroke-dasharray="{dash}"' if dash else ""
                            elems.append(
                                f'<path d="{d}" fill="none" stroke="{color}" stroke-width="1.8"{dash_attr}/>'
                            )
                    c_idx += 1
            elems.append(
                f'<text x="{x0 - 46.0:.1f}" y="{0.5 * (y0 + y1):.1f}" text-anchor="middle" '
                f'transform="rotate(-90 {x0 - 46.0:.1f} {0.5 * (y0 + y1):.1f})" '
                f'font-family="DejaVu Sans, Arial, sans-serif" font-size="11pt" fill="#111111">'
                f'{xml_escape(panel["y_label"])}</text>'
            )
            elems.append(
                f'<text x="{0.5 * (x0 + x1):.1f}" y="{y0 - 16.0:.1f}" text-anchor="middle" '
                f'font-family="DejaVu Sans, Arial, sans-serif" font-size="11pt" fill="#111111">'
                f'GCD Voltage Profiles</text>'
            )

        elif ptype == "cycling_dual_y" and cycling_data is not None:
            left_color = panel["y_left_color"]
            right_color = panel["y_right_color"]
            all_pts = [pt for pts in cycling_data["samples"].values() for pt in pts]
            xmin = min(pt["cycle"] for pt in all_pts)
            xmax = max(pt["cycle"] for pt in all_pts)
            ymin = 0.0
            ymax = max(pt["discharge_capacity_mah_g"] for pt in all_pts) * 1.1
            ce_min, ce_max = panel["y_right_limits"]

            # Color-coded left/right spines
            elems.append(
                f'<line x1="{x0:.1f}" y1="{y0:.1f}" x2="{x0:.1f}" y2="{y1:.1f}" stroke="{left_color}" stroke-width="1.6"/>'
            )
            elems.append(
                f'<line x1="{x1:.1f}" y1="{y0:.1f}" x2="{x1:.1f}" y2="{y1:.1f}" stroke="{right_color}" stroke-width="1.6"/>'
            )

            for s_idx, pts in enumerate(cycling_data["samples"].values()):
                cap_color = left_color if s_idx == 0 else OKABE_ITO[(s_idx + 2) % len(OKABE_ITO)]
                ce_color = right_color if s_idx == 0 else cap_color
                cap_coords = [
                    (_map(pt["cycle"], xmin, xmax, x0, x1), _map(pt["discharge_capacity_mah_g"], ymin, ymax, y1, y0))
                    for pt in pts
                ]
                if len(cap_coords) >= 2:
                    d = " ".join(f'{"M" if i == 0 else "L"}{cx:.1f},{cy:.1f}' for i, (cx, cy) in enumerate(cap_coords))
                    elems.append(f'<path d="{d}" fill="none" stroke="{cap_color}" stroke-width="1.8"/>')
                for cx, cy in cap_coords:
                    elems.append(f'<circle cx="{cx:.1f}" cy="{cy:.1f}" r="3.2" fill="{cap_color}" stroke="{cap_color}"/>')

                ce_coords = [
                    (_map(pt["cycle"], xmin, xmax, x0, x1), _map(pt["ce_pct"], ce_min, ce_max, y1, y0))
                    for pt in pts
                    if pt["ce_pct"] is not None
                ]
                if len(ce_coords) >= 2:
                    d = " ".join(f'{"M" if i == 0 else "L"}{cx:.1f},{cy:.1f}' for i, (cx, cy) in enumerate(ce_coords))
                    elems.append(f'<path d="{d}" fill="none" stroke="{ce_color}" stroke-width="1.5" stroke-dasharray="4,3"/>')
                for cx, cy in ce_coords:
                    elems.append(f'<circle cx="{cx:.1f}" cy="{cy:.1f}" r="3.2" fill="none" stroke="{ce_color}" stroke-width="1.2"/>')

            elems.append(
                f'<text x="{x0 - 46.0:.1f}" y="{0.5 * (y0 + y1):.1f}" text-anchor="middle" '
                f'transform="rotate(-90 {x0 - 46.0:.1f} {0.5 * (y0 + y1):.1f})" '
                f'font-family="DejaVu Sans, Arial, sans-serif" font-size="11pt" fill="{left_color}">'
                f'{xml_escape(panel["y_left_label"])}</text>'
            )
            elems.append(
                f'<text x="{x1 + 48.0:.1f}" y="{0.5 * (y0 + y1):.1f}" text-anchor="middle" '
                f'transform="rotate(90 {x1 + 48.0:.1f} {0.5 * (y0 + y1):.1f})" '
                f'font-family="DejaVu Sans, Arial, sans-serif" font-size="11pt" fill="{right_color}">'
                f'{xml_escape(panel["y_right_label"])}</text>'
            )
            elems.append(
                f'<text x="{0.5 * (x0 + x1):.1f}" y="{y0 - 16.0:.1f}" text-anchor="middle" '
                f'font-family="DejaVu Sans, Arial, sans-serif" font-size="11pt" fill="#111111">'
                f'Cycling Stability &amp; CE</text>'
            )

        elif ptype == "rate" and rate_data is not None:
            all_pts = [pt for pts in rate_data["samples"].values() for pt in pts]
            xmin = min(pt["cycle"] for pt in all_pts)
            xmax = max(pt["cycle"] for pt in all_pts)
            ymin = 0.0
            ymax = max(pt["discharge_capacity_mah_g"] for pt in all_pts) * 1.2
            for s_idx, pts in enumerate(rate_data["samples"].values()):
                color = OKABE_ITO[s_idx % len(OKABE_ITO)]
                coords = [
                    (_map(pt["cycle"], xmin, xmax, x0, x1), _map(pt["discharge_capacity_mah_g"], ymin, ymax, y1, y0))
                    for pt in pts
                ]
                if len(coords) >= 2:
                    d = " ".join(f'{"M" if i == 0 else "L"}{cx:.1f},{cy:.1f}' for i, (cx, cy) in enumerate(coords))
                    elems.append(f'<path d="{d}" fill="none" stroke="{color}" stroke-width="1.8"/>')
                for cx, cy in coords:
                    elems.append(f'<circle cx="{cx:.1f}" cy="{cy:.1f}" r="3.0" fill="{color}"/>')
            first_summary = next(iter(rate_data["summary"].values()), {})
            for st in first_summary.get("steps", []):
                mx = _map(0.5 * (st["start_cycle"] + st["end_cycle"]), xmin, xmax, x0, x1)
                my = _map(st["mean_discharge_mah_g"], ymin, ymax, y1, y0) - 10.0
                elems.append(
                    f'<text x="{mx:.1f}" y="{my:.1f}" text-anchor="middle" '
                    f'font-family="DejaVu Sans, Arial, sans-serif" font-size="10pt" fill="#111111">'
                    f'{xml_escape(st["c_rate"])}</text>'
                )
            elems.append(
                f'<text x="{x0 - 46.0:.1f}" y="{0.5 * (y0 + y1):.1f}" text-anchor="middle" '
                f'transform="rotate(-90 {x0 - 46.0:.1f} {0.5 * (y0 + y1):.1f})" '
                f'font-family="DejaVu Sans, Arial, sans-serif" font-size="11pt" fill="#111111">'
                f'{xml_escape(panel["y_label"])}</text>'
            )
            elems.append(
                f'<text x="{0.5 * (x0 + x1):.1f}" y="{y0 - 16.0:.1f}" text-anchor="middle" '
                f'font-family="DejaVu Sans, Arial, sans-serif" font-size="11pt" fill="#111111">'
                f'Rate Capability</text>'
            )

    elems.append("</svg>")
    svg_path.parent.mkdir(parents=True, exist_ok=True)
    svg_path.write_text("\n".join(elems) + "\n", encoding="utf-8")


def main(argv: Optional[Sequence[str]] = None) -> int:
    parser = argparse.ArgumentParser(
        description="Publication-grade battery electrochemistry plot renderer & metrics CLI."
    )
    sub = parser.add_subparsers(dest="command", required=True)

    p_render = sub.add_parser("render", help="Render battery figures and compute exact metrics.")
    p_render.add_argument("--gcd", type=Path, default=None, help="Path to GCD CSV")
    p_render.add_argument("--cycling", type=Path, default=None, help="Path to cycling CSV")
    p_render.add_argument("--rate", type=Path, default=None, help="Path to rate-capability CSV")
    p_render.add_argument("--ref-cycle", type=int, default=None, help="Reference cycle for retention")
    p_render.add_argument("--title", default="Battery Electrochemical Performance", help="Figure title")
    p_render.add_argument("--voltage-ref", default="V vs. Li/Li+", help="Voltage reference label")
    p_render.add_argument("--mass-loading", default=None, help="Active mass loading (e.g. '8.4 mg cm^-2')")
    p_render.add_argument("--dpi", type=int, default=300, help="PNG DPI (default: 300)")
    p_render.add_argument("--svg", type=Path, default=None, help="Output editable SVG path")
    p_render.add_argument("--png", type=Path, default=None, help="Output >=300 DPI PNG path")
    p_render.add_argument("--metrics-out", type=Path, default=None, help="Output metrics JSON path")
    p_render.add_argument("--spec-out", type=Path, default=None, help="Output plot_spec JSON path")
    p_render.add_argument(
        "--backend",
        choices=("auto", "matplotlib", "svg-stdlib"),
        default="auto",
        help="Rendering backend (default: auto)",
    )

    p_metrics = sub.add_parser("compute-metrics", help="Compute exact electrochemistry metrics only.")
    p_metrics.add_argument("--gcd", type=Path, default=None)
    p_metrics.add_argument("--cycling", type=Path, default=None)
    p_metrics.add_argument("--rate", type=Path, default=None)
    p_metrics.add_argument("--ref-cycle", type=int, default=None)
    p_metrics.add_argument("--voltage-ref", default="V vs. Li/Li+")
    p_metrics.add_argument("--mass-loading", default=None)
    p_metrics.add_argument("-o", "--output", type=Path, default=None)

    args = parser.parse_args(argv)

    gcd_data = load_gcd_data(args.gcd) if args.gcd else None
    cycling_data = load_cycling_data(args.cycling, ref_cycle=args.ref_cycle) if args.cycling else None
    rate_data = load_rate_data(args.rate) if args.rate else None

    if not any((gcd_data, cycling_data, rate_data)):
        print(json.dumps({"ok": False, "error": "Provide at least one of --gcd, --cycling, or --rate."}))
        return 1

    title = getattr(args, "title", "Battery Electrochemical Performance")
    dpi = getattr(args, "dpi", 300)
    metrics, spec = build_metrics_and_spec(
        gcd_data=gcd_data,
        cycling_data=cycling_data,
        rate_data=rate_data,
        title=title,
        voltage_ref=args.voltage_ref,
        mass_loading=args.mass_loading,
        dpi=dpi,
    )

    if args.command == "compute-metrics":
        payload = json.dumps(metrics, indent=2, ensure_ascii=False)
        if args.output:
            args.output.parent.mkdir(parents=True, exist_ok=True)
            args.output.write_text(payload + "\n", encoding="utf-8")
        else:
            print(payload)
        return 0

    backend_used = "none"
    if args.svg or args.png:
        use_mpl = args.backend in ("auto", "matplotlib")
        if use_mpl:
            try:
                _render_matplotlib(
                    gcd_data=gcd_data,
                    cycling_data=cycling_data,
                    rate_data=rate_data,
                    spec=spec,
                    svg_path=args.svg,
                    png_path=args.png,
                    dpi=dpi,
                )
                backend_used = "matplotlib"
            except ImportError:
                if args.backend == "matplotlib":
                    raise
                use_mpl = False
        if not use_mpl:
            if args.svg:
                _render_svg_stdlib(
                    gcd_data=gcd_data,
                    cycling_data=cycling_data,
                    rate_data=rate_data,
                    spec=spec,
                    svg_path=args.svg,
                )
                backend_used = "svg-stdlib"

    if args.metrics_out:
        args.metrics_out.parent.mkdir(parents=True, exist_ok=True)
        args.metrics_out.write_text(json.dumps(metrics, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    if args.spec_out:
        args.spec_out.parent.mkdir(parents=True, exist_ok=True)
        args.spec_out.write_text(json.dumps(spec, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")

    result = {
        "ok": True,
        "backend": backend_used,
        "svg": str(args.svg) if args.svg else None,
        "png": str(args.png) if args.png else None,
        "metrics_out": str(args.metrics_out) if args.metrics_out else None,
        "spec_out": str(args.spec_out) if args.spec_out else None,
    }
    print(json.dumps(result, indent=2, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    sys.exit(main())
