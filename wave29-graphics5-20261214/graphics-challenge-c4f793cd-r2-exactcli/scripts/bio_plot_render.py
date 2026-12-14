#!/usr/bin/env python3
"""Publication-grade biological replicate summarizer & editable SVG / 300-DPI PNG renderer.

Pure Python 3.9+ standard library core with optional Matplotlib PNG rendering.
Automatically separates biological replicates from technical replicates to prevent
pseudoreplication, computes exact SD (ddof=1), SEM, Student-t 95% CI, median, IQR,
and Welch's t-test + Holm-Bonferroni p-values, and renders Okabe-Ito figures with
jittered raw points, exact group n labels, and non-overlapping significance brackets.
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
import zlib
from collections import OrderedDict
from html import escape
from pathlib import Path
from typing import Any, Dict, List, Optional, Sequence, Tuple

OKABE_ITO_PALETTE: List[str] = [
    "#0072B2",  # Blue
    "#E69F00",  # Orange
    "#009E73",  # Bluish green
    "#D55E00",  # Vermilion
    "#CC79A7",  # Reddish purple
    "#56B4E9",  # Sky blue
    "#F0E442",  # Yellow
    "#000000",  # Black
]

MISSING_TOKENS = {"", "na", "n/a", "nan", "null", "none", "blq", "nd", "lod", "-"}

BIO_ID_CANDIDATES = (
    "bio_id",
    "biological_replicate",
    "bio_rep",
    "subject_id",
    "animal_id",
    "donor_id",
    "mouse_id",
    "patient_id",
    "sample_id",
    "replicate_id",
    "unit_id",
)

TECH_ID_CANDIDATES = (
    "tech_id",
    "technical_replicate",
    "tech_rep",
    "well_id",
    "well",
    "measurement_id",
    "repeat_id",
)

# Exact two-sided 95% Student-t critical values (t_{0.975, df})
_T_CRIT_95_TABLE: Dict[int, float] = {
    1: 12.706204736432095,
    2: 4.302652729911275,
    3: 3.182446305284263,
    4: 2.7764451051977987,
    5: 2.5705818366147395,
    6: 2.4469118487916806,
    7: 2.3646242510102993,
    8: 2.3060041350333704,
    9: 2.2621571627409915,
    10: 2.2281388519649385,
    11: 2.200985160082949,
    12: 2.1788128296634177,
    13: 2.1603686564610127,
    14: 2.1447866879169273,
    15: 2.131449545559323,
    16: 2.1199052992210112,
    17: 2.1098155778331806,
    18: 2.10092204024096,
    19: 2.093024054408263,
    20: 2.0859634472658364,
    21: 2.079613844727662,
    22: 2.0738730679040147,
    23: 2.0686576104190406,
    24: 2.0638985616280205,
    25: 2.059538552753294,
    26: 2.055529438642871,
    27: 2.0518305164802833,
    28: 2.048407141795244,
    29: 2.045229642132703,
    30: 2.0422724563012373,
    40: 2.0210753829953374,
    60: 2.0002978210582616,
    120: 1.9799304050527766,
}


def t_crit_95(df: int) -> float:
    """Return exact (or high-precision interpolated) two-sided 95% Student-t critical value."""
    if df < 1:
        return float("nan")
    if df in _T_CRIT_95_TABLE:
        return _T_CRIT_95_TABLE[df]
    if df < 120:
        knots = sorted(_T_CRIT_95_TABLE.keys())
        lo = max(k for k in knots if k < df)
        hi = min(k for k in knots if k > df)
        # Linear interpolation in 1/df is accurate to <1e-5
        w = (1.0 / df - 1.0 / hi) / (1.0 / lo - 1.0 / hi)
        return _T_CRIT_95_TABLE[hi] + w * (_T_CRIT_95_TABLE[lo] - _T_CRIT_95_TABLE[hi])
    z = 1.959963984540054
    return z + (z**3 + z) / (4.0 * df) + (5.0 * z**5 + 16.0 * z**3 + 3.0 * z) / (96.0 * df * df)


def _betacf(a: float, b: float, x: float) -> float:
    """Evaluate continued fraction for incomplete beta function using modified Lentz's method."""
    max_iter = 200
    eps = 3.0e-12
    fpmin = 1.0e-30
    qab = a + b
    qap = a + 1.0
    qam = a - 1.0
    c = 1.0
    d = 1.0 - qab * x / qap
    if abs(d) < fpmin:
        d = fpmin
    d = 1.0 / d
    h = d
    for m in range(1, max_iter + 1):
        m2 = 2 * m
        aa = m * (b - m) * x / ((qam + m2) * (a + m2))
        d = 1.0 + aa * d
        if abs(d) < fpmin:
            d = fpmin
        c = 1.0 + aa / c
        if abs(c) < fpmin:
            c = fpmin
        d = 1.0 / d
        h *= d * c
        aa = -(a + m) * (qab + m) * x / ((a + m2) * (qap + m2))
        d = 1.0 + aa * d
        if abs(d) < fpmin:
            d = fpmin
        c = 1.0 + aa / c
        if abs(c) < fpmin:
            c = fpmin
        d = 1.0 / d
        delta = d * c
        h *= delta
        if abs(delta - 1.0) < eps:
            break
    return h


def regularized_incomplete_beta(x: float, a: float, b: float) -> float:
    """Compute regularized incomplete beta function I_x(a, b)."""
    if x <= 0.0:
        return 0.0
    if x >= 1.0:
        return 1.0
    bt = math.exp(
        math.lgamma(a + b) - math.lgamma(a) - math.lgamma(b) + a * math.log(x) + b * math.log(1.0 - x)
    )
    if x < (a + 1.0) / (a + b + 2.0):
        return bt * _betacf(a, b, x) / a
    return 1.0 - bt * _betacf(b, a, 1.0 - x) / b


def welch_ttest_pvalue(xs: Sequence[float], ys: Sequence[float]) -> Tuple[float, float, float]:
    """Two-sided Welch's t-test. Returns (t_stat, df, p_value)."""
    n1, n2 = len(xs), len(ys)
    if n1 < 2 or n2 < 2:
        return float("nan"), float("nan"), float("nan")
    m1 = sum(xs) / n1
    m2 = sum(ys) / n2
    v1 = sum((v - m1) ** 2 for v in xs) / (n1 - 1)
    v2 = sum((v - m2) ** 2 for v in ys) / (n2 - 1)
    se2 = v1 / n1 + v2 / n2
    if se2 <= 0.0:
        if m1 == m2:
            return 0.0, float(n1 + n2 - 2), 1.0
        return float("inf") if m1 > m2 else float("-inf"), float(n1 + n2 - 2), 0.0
    t_stat = (m1 - m2) / math.sqrt(se2)
    denom = ((v1 / n1) ** 2) / (n1 - 1) + ((v2 / n2) ** 2) / (n2 - 1)
    df = (se2 * se2) / denom if denom > 0.0 else float(n1 + n2 - 2)
    x = df / (df + t_stat * t_stat)
    p_val = regularized_incomplete_beta(x, 0.5 * df, 0.5)
    return t_stat, df, max(0.0, min(1.0, p_val))


def holm_bonferroni(p_values: Sequence[float]) -> List[float]:
    """Holm-Bonferroni step-down multiplicity adjustment."""
    m = len(p_values)
    if m == 0:
        return []
    indexed = sorted(enumerate(p_values), key=lambda kv: (math.isnan(kv[1]), kv[1]))
    adj = [float("nan")] * m
    running_max = 0.0
    for rank, (orig_idx, p) in enumerate(indexed):
        if math.isnan(p):
            adj[orig_idx] = float("nan")
            continue
        val = min(1.0, p * (m - rank))
        running_max = max(running_max, val)
        adj[orig_idx] = running_max
    return adj


def p_to_stars(p: float) -> str:
    """Standard publication significance stars from exact p-value."""
    if math.isnan(p):
        return "NA"
    if p < 0.0001:
        return "****"
    if p < 0.001:
        return "***"
    if p < 0.01:
        return "**"
    if p < 0.05:
        return "*"
    return "ns"


def format_p_label(p: float) -> str:
    """Format exact p-value plus significance star."""
    if math.isnan(p):
        return "p = NA"
    stars = p_to_stars(p)
    if p < 0.0001:
        return f"p < 0.0001 ({stars})"
    if p < 0.001:
        return f"p = {p:.4f} ({stars})"
    return f"p = {p:.3f} ({stars})"


def percentile_linear(sorted_vals: Sequence[float], q: float) -> float:
    """Linear-interpolation percentile (numpy/R type 7) for q in [0, 1]."""
    n = len(sorted_vals)
    if n == 0:
        return float("nan")
    if n == 1:
        return float(sorted_vals[0])
    pos = q * (n - 1)
    lo = int(math.floor(pos))
    hi = int(math.ceil(pos))
    if lo == hi:
        return float(sorted_vals[lo])
    frac = pos - lo
    return float(sorted_vals[lo] + frac * (sorted_vals[hi] - sorted_vals[lo]))


def compute_group_stats(values: Sequence[float]) -> Dict[str, Any]:
    """Compute exact biological-unit group statistics."""
    n = len(values)
    if n == 0:
        return {
            "n": 0,
            "mean": None,
            "sd": None,
            "sem": None,
            "ci95_half": None,
            "ci95_low": None,
            "ci95_high": None,
            "median": None,
            "q1": None,
            "q3": None,
            "iqr": None,
            "min": None,
            "max": None,
        }
    sv = sorted(float(v) for v in values)
    mean = sum(sv) / n
    if n >= 2:
        var = sum((v - mean) ** 2 for v in sv) / (n - 1)
        sd = math.sqrt(var)
        sem = sd / math.sqrt(n)
        tc = t_crit_95(n - 1)
        ci_half = tc * sem
        ci_low = mean - ci_half
        ci_high = mean + ci_half
    else:
        sd = None
        sem = None
        ci_half = None
        ci_low = None
        ci_high = None
    med = percentile_linear(sv, 0.5)
    q1 = percentile_linear(sv, 0.25)
    q3 = percentile_linear(sv, 0.75)
    return {
        "n": n,
        "mean": round(mean, 6),
        "sd": round(sd, 6) if sd is not None else None,
        "sem": round(sem, 6) if sem is not None else None,
        "ci95_half": round(ci_half, 6) if ci_half is not None else None,
        "ci95_low": round(ci_low, 6) if ci_low is not None else None,
        "ci95_high": round(ci_high, 6) if ci_high is not None else None,
        "median": round(med, 6),
        "q1": round(q1, 6),
        "q3": round(q3, 6),
        "iqr": round(q3 - q1, 6),
        "min": round(sv[0], 6),
        "max": round(sv[-1], 6),
    }


def detect_column(fieldnames: Sequence[str], explicit: Optional[str], candidates: Sequence[str]) -> Optional[str]:
    if explicit:
        if explicit in fieldnames:
            return explicit
        lower_map = {f.lower(): f for f in fieldnames}
        if explicit.lower() in lower_map:
            return lower_map[explicit.lower()]
        return None
    lower_map = {f.lower().strip(): f for f in fieldnames}
    for cand in candidates:
        if cand in lower_map:
            return lower_map[cand]
    return None


def summarize_raw_csv(
    csv_path: Path,
    group_col: Optional[str] = None,
    value_col: Optional[str] = None,
    bio_id_col: Optional[str] = None,
    tech_id_col: Optional[str] = None,
    agg: str = "mean",
) -> Dict[str, Any]:
    """Load raw CSV, collapse technical replicates per biological unit, and compute stats."""
    with csv_path.open("r", encoding="utf-8-sig", newline="") as fh:
        reader = csv.DictReader(fh)
        if not reader.fieldnames:
            raise ValueError(f"Empty CSV or missing header: {csv_path}")
        fields = list(reader.fieldnames)
        g_col = detect_column(fields, group_col, ("group", "condition", "treatment", "cohort", "strain"))
        v_col = detect_column(fields, value_col, ("value", "measurement", "response", "y", "signal", "count", "concentration"))
        b_col = detect_column(fields, bio_id_col, BIO_ID_CANDIDATES)
        t_col = detect_column(fields, tech_id_col, TECH_ID_CANDIDATES)
        if not g_col or not v_col:
            raise ValueError(
                f"Could not resolve group/value columns in {csv_path}; available columns: {fields}"
            )

        raw_by_group: "OrderedDict[str, List[Tuple[str, float]]]" = OrderedDict()
        missing_rows: List[Dict[str, Any]] = []
        total_rows = 0

        for row_idx, row in enumerate(reader, start=2):
            total_rows += 1
            grp = (row.get(g_col) or "").strip()
            raw_val = (row.get(v_col) or "").strip()
            if not grp:
                missing_rows.append({"row": row_idx, "reason": "missing_group", "raw_value": raw_val})
                continue
            if raw_val.lower() in MISSING_TOKENS:
                missing_rows.append({"row": row_idx, "group": grp, "reason": "missing_or_blq", "raw_value": raw_val})
                continue
            try:
                val = float(raw_val)
            except ValueError:
                missing_rows.append({"row": row_idx, "group": grp, "reason": "non_numeric", "raw_value": raw_val})
                continue
            if math.isnan(val) or math.isinf(val):
                missing_rows.append({"row": row_idx, "group": grp, "reason": "nan_or_inf", "raw_value": raw_val})
                continue
            bio_key = (row.get(b_col) or "").strip() if b_col else f"__row_{row_idx}"
            if b_col and not bio_key:
                bio_key = f"__row_{row_idx}"
            raw_by_group.setdefault(grp, []).append((bio_key, val))

    groups_out: List[Dict[str, Any]] = []
    any_tech_collapsed = False
    bio_series: Dict[str, List[float]] = {}

    for grp, pairs in raw_by_group.items():
        by_bio: "OrderedDict[str, List[float]]" = OrderedDict()
        for b_key, val in pairs:
            by_bio.setdefault(b_key, []).append(val)
        tech_counts = [len(vs) for vs in by_bio.values()]
        collapsed = bool(b_col and any(c > 1 for c in tech_counts))
        if collapsed:
            any_tech_collapsed = True
        bio_vals: List[float] = []
        for b_key, vs in by_bio.items():
            if agg == "median":
                bio_vals.append(percentile_linear(sorted(vs), 0.5))
            else:
                bio_vals.append(sum(vs) / len(vs))
        bio_series[grp] = bio_vals
        st = compute_group_stats(bio_vals)
        groups_out.append(
            {
                "group": grp,
                "n_bio": st["n"],
                "n": st["n"],
                "n_raw_rows": len(pairs),
                "tech_replicates_collapsed": collapsed,
                "tech_per_bio_min": min(tech_counts) if tech_counts else 0,
                "tech_per_bio_max": max(tech_counts) if tech_counts else 0,
                "bio_values": [round(v, 6) for v in bio_vals],
                **st,
            }
        )

    # Pairwise Welch's t-tests with Holm-Bonferroni adjustment
    group_names = [g["group"] for g in groups_out]
    raw_comps: List[Dict[str, Any]] = []
    p_raw_list: List[float] = []
    for i in range(len(group_names)):
        for j in range(i + 1, len(group_names)):
            g1, g2 = group_names[i], group_names[j]
            t_stat, df, p_raw = welch_ttest_pvalue(bio_series[g1], bio_series[g2])
            raw_comps.append(
                {
                    "group_a": g1,
                    "group_b": g2,
                    "test": "Welch's two-sided t-test",
                    "t_stat": round(t_stat, 6) if not math.isnan(t_stat) and not math.isinf(t_stat) else None,
                    "df": round(df, 4) if not math.isnan(df) else None,
                    "p_raw": round(p_raw, 8) if not math.isnan(p_raw) else None,
                }
            )
            p_raw_list.append(p_raw)

    p_adj_list = holm_bonferroni(p_raw_list) if len(p_raw_list) > 1 else p_raw_list
    multiplicity = "Holm-Bonferroni" if len(p_raw_list) > 1 else "none (single comparison)"
    for comp, p_adj in zip(raw_comps, p_adj_list):
        p_use = p_adj if not math.isnan(p_adj) else float("nan")
        comp["multiplicity_adjustment"] = multiplicity
        comp["p_value"] = round(p_use, 8) if not math.isnan(p_use) else None
        comp["stars"] = p_to_stars(p_use)
        comp["label"] = format_p_label(p_use)

    return {
        "source_csv": str(csv_path),
        "columns": {"group": g_col, "value": v_col, "bio_id": b_col, "tech_id": t_col},
        "experimental_unit": b_col or "row (no bio_id column provided)",
        "technical_aggregation": agg if any_tech_collapsed else "none",
        "technical_replicates_collapsed": any_tech_collapsed,
        "total_raw_rows": total_rows,
        "missing_rows_count": len(missing_rows),
        "missing_rows": missing_rows,
        "groups": groups_out,
        "comparisons": raw_comps,
    }


def _metric_labels(error_metric: str) -> Tuple[str, str, str]:
    """Return (canonical_metric, center_metric, human_legend_text)."""
    m = error_metric.lower().strip()
    if m == "sd":
        return "SD", "mean", "Bars/points: mean ± SD (biological replicates)"
    if m == "sem":
        return "SEM", "mean", "Bars/points: mean ± SEM (biological replicates)"
    if m in ("ci95", "95ci", "95% ci", "ci"):
        return "95% CI", "mean", "Bars/points: mean ± 95% CI (Student-t, df=N-1)"
    if m == "iqr":
        return "IQR", "median", "Box/whiskers: median (IQR, Q1–Q3; biological replicates)"
    raise ValueError(f"Unsupported error_metric: {error_metric}")


def _deterministic_jitter(group_name: str, idx: int, count: int, half_width: float) -> float:
    """Deterministic reproducible horizontal jitter in [-half_width, +half_width]."""
    if count <= 1:
        return 0.0
    digest = hashlib.sha256(f"{group_name}:{idx}".encode("utf-8")).digest()
    u = int.from_bytes(digest[:4], "big") / 0xFFFFFFFF  # [0, 1]
    # Blend stratified spacing with deterministic micro-jitter to avoid overlap
    strat = (idx + 0.5) / count - 0.5
    blended = 0.65 * strat + 0.35 * (u - 0.5)
    return max(-half_width, min(half_width, blended * 2.0 * half_width))


def _nice_ticks(y_min: float, y_max: float, target: int = 5) -> List[float]:
    span = max(y_max - y_min, 1e-9)
    raw_step = span / max(target, 1)
    mag = 10.0 ** math.floor(math.log10(raw_step))
    norm = raw_step / mag
    if norm <= 1.5:
        step = 1.0 * mag
    elif norm <= 3.0:
        step = 2.0 * mag
    elif norm <= 7.0:
        step = 5.0 * mag
    else:
        step = 10.0 * mag
    start = math.floor(y_min / step) * step
    ticks: List[float] = []
    cur = start
    while cur <= y_max + 1e-9 * step:
        if cur >= y_min - 1e-9 * step:
            ticks.append(round(cur, 8))
        cur += step
        if len(ticks) > 20:
            break
    return ticks


def _group_center_and_bounds(g: Dict[str, Any], canonical_metric: str) -> Tuple[float, float, float]:
    """Return (center, low, high) for plotting error bars."""
    if canonical_metric == "IQR":
        return float(g["median"]), float(g["q1"]), float(g["q3"])
    mean = float(g["mean"])
    if canonical_metric == "SD":
        half = float(g["sd"] or 0.0)
    elif canonical_metric == "SEM":
        half = float(g["sem"] or 0.0)
    else:
        half = float(g["ci95_half"] or 0.0)
    return mean, mean - half, mean + half


def build_plot_spec(
    summary: Dict[str, Any],
    plot_type: str,
    error_metric: str,
    title: str,
    y_label: str,
    svg_path: Optional[Path],
    png_path: Optional[Path],
    show_all_brackets: bool = False,
) -> Dict[str, Any]:
    """Build structured plot specification synchronized with summary_stats."""
    canonical_metric, center_metric, legend_text = _metric_labels(error_metric)
    groups = summary["groups"]
    if not groups:
        raise ValueError("No valid groups found in raw CSV.")

    # Compute y bounds
    all_vals: List[float] = []
    upper_pts: List[float] = []
    for g in groups:
        vals = [float(v) for v in g["bio_values"]]
        all_vals.extend(vals)
        center, lo, hi = _group_center_and_bounds(g, canonical_metric)
        all_vals.extend([center, lo, hi])
        upper_pts.append(max(vals + [hi]))

    data_min = min(all_vals)
    data_max = max(all_vals)
    if plot_type == "bar":
        y_min = 0.0 if data_min >= 0.0 else data_min * 1.1
    else:
        pad = max((data_max - data_min) * 0.12, 0.5)
        y_min = 0.0 if (data_min >= 0.0 and data_min - pad < 0.0) else (data_min - pad)

    # Select brackets (all comparisons if <= 3, otherwise significant ones unless requested)
    comps = summary.get("comparisons", [])
    selected_brackets = [
        c for c in comps if show_all_brackets or len(comps) <= 3 or (c.get("p_value") is not None and c["p_value"] < 0.05)
    ]
    base_span = max(data_max - y_min, 1.0)
    bracket_headroom = base_span * (0.14 + 0.13 * len(selected_brackets))
    y_max = data_max + bracket_headroom

    n_summary = ", ".join(f"{g['group']} (n={g['n_bio']})" for g in groups)
    tech_note = (
        f" Technical replicates collapsed by {summary['technical_aggregation']} per {summary['experimental_unit']}."
        if summary.get("technical_replicates_collapsed")
        else ""
    )
    test_note = ""
    if selected_brackets:
        mult = selected_brackets[0].get("multiplicity_adjustment", "none")
        test_note = f" Statistical comparisons: Welch's two-sided t-test ({mult} adjusted)."
    caption = (
        f"{title}. Data shown as {center_metric} ± {canonical_metric}"
        if canonical_metric != "IQR"
        else f"{title}. Data shown as median with IQR (Q1–Q3)"
    )
    caption += f" with individual biological replicates overlaid (n <= 30): {n_summary}.{tech_note}{test_note}"

    palette = [OKABE_ITO_PALETTE[i % len(OKABE_ITO_PALETTE)] for i in range(len(groups))]
    max_n = max(g["n_bio"] for g in groups)

    return {
        "title": title,
        "y_label": y_label,
        "plot_type": plot_type,
        "center_metric": center_metric,
        "error_metric": canonical_metric,
        "legend_text": legend_text,
        "caption": caption,
        "y_min": round(y_min, 6),
        "y_max": round(y_max, 6),
        "show_raw_points": max_n <= 30,
        "palette_name": "Okabe-Ito",
        "palette": palette,
        "svg_path": str(svg_path) if svg_path else None,
        "png_path": str(png_path) if png_path else None,
        "groups": groups,
        "brackets": selected_brackets,
    }


def render_svg(spec: Dict[str, Any], svg_path: Path) -> None:
    """Render publication-grade editable SVG using pure Python stdlib."""
    width = 760
    height = 540
    margin_left = 88
    margin_right = 36
    margin_top = 86
    margin_bottom = 116
    plot_w = width - margin_left - margin_right
    plot_h = height - margin_top - margin_bottom

    y_min = float(spec["y_min"])
    y_max = float(spec["y_max"])
    y_span = max(y_max - y_min, 1e-9)

    def y_px(val: float) -> float:
        return margin_top + plot_h * (1.0 - (val - y_min) / y_span)

    groups = spec["groups"]
    n_groups = len(groups)
    col_w = plot_w / max(n_groups, 1)
    bar_w = min(col_w * 0.48, 76.0)
    jitter_hw = min(bar_w * 0.34, 24.0)
    palette = spec["palette"]
    plot_type = spec["plot_type"]
    canonical_metric = spec["error_metric"]

    lines: List[str] = [
        '<?xml version="1.0" encoding="UTF-8"?>',
        f'<svg xmlns="http://www.w3.org/2000/svg" width="{width}" height="{height}" viewBox="0 0 {width} {height}">',
        '  <rect x="0" y="0" width="100%" height="100%" fill="#FFFFFF"/>',
        '  <style>',
        '    text { font-family: "DejaVu Sans", Arial, Helvetica, sans-serif; fill: #111827; }',
        '  </style>',
        f'  <text x="{width / 2:.1f}" y="28" text-anchor="middle" font-size="15" font-weight="bold">{escape(spec["title"])}</text>',
        f'  <text x="{width / 2:.1f}" y="50" text-anchor="middle" font-size="11" fill="#374151">{escape(spec["legend_text"])}</text>',
    ]

    # Gridlines & Y-axis ticks
    ticks = _nice_ticks(y_min, y_max, target=5)
    for t in ticks:
        py = y_px(t)
        if margin_top - 1 <= py <= margin_top + plot_h + 1:
            lines.append(
                f'  <line x1="{margin_left}" y1="{py:.2f}" x2="{margin_left + plot_w}" y2="{py:.2f}" stroke="#E5E7EB" stroke-width="1"/>'
            )
            lines.append(
                f'  <line x1="{margin_left - 5}" y1="{py:.2f}" x2="{margin_left}" y2="{py:.2f}" stroke="#111827" stroke-width="1.2"/>'
            )
            lbl = f"{t:g}"
            lines.append(
                f'  <text x="{margin_left - 10}" y="{py + 4:.2f}" text-anchor="end" font-size="11">{escape(lbl)}</text>'
            )

    # Axes spines
    x_axis_y = y_px(0.0) if (y_min <= 0.0 <= y_max) else (margin_top + plot_h)
    lines.append(
        f'  <line x1="{margin_left}" y1="{margin_top}" x2="{margin_left}" y2="{margin_top + plot_h}" stroke="#111827" stroke-width="1.5"/>'
    )
    lines.append(
        f'  <line x1="{margin_left}" y1="{margin_top + plot_h}" x2="{margin_left + plot_w}" y2="{margin_top + plot_h}" stroke="#111827" stroke-width="1.5"/>'
    )

    # Y-axis label
    lines.append(
        f'  <text x="24" y="{margin_top + plot_h / 2:.1f}" text-anchor="middle" font-size="12" font-weight="bold" transform="rotate(-90 24 {margin_top + plot_h / 2:.1f})">{escape(spec["y_label"])}</text>'
    )

    group_centers_x: Dict[str, float] = {}
    group_tops_y: Dict[str, float] = {}

    for idx, g in enumerate(groups):
        cx = margin_left + (idx + 0.5) * col_w
        group_centers_x[g["group"]] = cx
        color = palette[idx % len(palette)]
        center, lo, hi = _group_center_and_bounds(g, canonical_metric)
        vals = [float(v) for v in g["bio_values"]]
        group_tops_y[g["group"]] = max(vals + [hi])

        if plot_type == "bar":
            top_y = min(y_px(center), x_axis_y)
            bot_y = max(y_px(center), x_axis_y)
            lines.append(
                f'  <rect x="{cx - bar_w / 2:.2f}" y="{top_y:.2f}" width="{bar_w:.2f}" height="{max(bot_y - top_y, 1.0):.2f}" fill="{color}" fill-opacity="0.32" stroke="{color}" stroke-width="1.6"/>'
            )
        elif plot_type == "box":
            q1_y = y_px(float(g["q1"]))
            q3_y = y_px(float(g["q3"]))
            med_y = y_px(float(g["median"]))
            lines.append(
                f'  <rect x="{cx - bar_w / 2:.2f}" y="{q3_y:.2f}" width="{bar_w:.2f}" height="{max(q1_y - q3_y, 1.5):.2f}" fill="{color}" fill-opacity="0.30" stroke="{color}" stroke-width="1.6"/>'
            )
            lines.append(
                f'  <line x1="{cx - bar_w / 2:.2f}" y1="{med_y:.2f}" x2="{cx + bar_w / 2:.2f}" y2="{med_y:.2f}" stroke="#111827" stroke-width="2.2"/>'
            )
        else:  # dot plot
            cy = y_px(center)
            lines.append(
                f'  <line x1="{cx - bar_w * 0.42:.2f}" y1="{cy:.2f}" x2="{cx + bar_w * 0.42:.2f}" y2="{cy:.2f}" stroke="#111827" stroke-width="2.4"/>'
            )

        # Error bars (always explicit caps)
        lo_y = y_px(lo)
        hi_y = y_px(hi)
        cap_hw = min(bar_w * 0.24, 14.0)
        lines.append(
            f'  <line x1="{cx:.2f}" y1="{hi_y:.2f}" x2="{cx:.2f}" y2="{lo_y:.2f}" stroke="#111827" stroke-width="1.8" data-role="error-bar"/>'
        )
        lines.append(
            f'  <line x1="{cx - cap_hw:.2f}" y1="{hi_y:.2f}" x2="{cx + cap_hw:.2f}" y2="{hi_y:.2f}" stroke="#111827" stroke-width="1.8"/>'
        )
        lines.append(
            f'  <line x1="{cx - cap_hw:.2f}" y1="{lo_y:.2f}" x2="{cx + cap_hw:.2f}" y2="{lo_y:.2f}" stroke="#111827" stroke-width="1.8"/>'
        )

        # Individual biological data points (N <= 30)
        if spec.get("show_raw_points", True):
            for pt_i, v in enumerate(vals):
                dx = _deterministic_jitter(g["group"], pt_i, len(vals), jitter_hw)
                px = cx + dx
                py = y_px(v)
                lines.append(
                    f'  <circle cx="{px:.2f}" cy="{py:.2f}" r="4.0" fill="{color}" stroke="#111827" stroke-width="1.0" fill-opacity="0.90" data-role="raw-point"/>'
                )

        # X-axis group label + exact biological n
        lines.append(
            f'  <text x="{cx:.2f}" y="{margin_top + plot_h + 22:.2f}" text-anchor="middle" font-size="11.5" font-weight="bold">{escape(g["group"])}</text>'
        )
        lines.append(
            f'  <text x="{cx:.2f}" y="{margin_top + plot_h + 38:.2f}" text-anchor="middle" font-size="10.5" fill="#374151">(n={g["n_bio"]})</text>'
        )

    # Significance brackets (stacked without overlap)
    brackets = spec.get("brackets", [])
    if brackets:
        global_top_val = max(group_tops_y.values())
        tier_step = y_span * 0.11
        tick_h = y_span * 0.025
        for b_idx, comp in enumerate(brackets):
            g1, g2 = comp["group_a"], comp["group_b"]
            if g1 not in group_centers_x or g2 not in group_centers_x:
                continue
            x1, x2 = group_centers_x[g1], group_centers_x[g2]
            if x1 > x2:
                x1, x2 = x2, x1
            y_bar_val = global_top_val + y_span * 0.06 + b_idx * tier_step
            y_bar = y_px(y_bar_val)
            y_tip = y_px(y_bar_val - tick_h)
            lines.append(
                f'  <path d="M {x1:.2f} {y_tip:.2f} L {x1:.2f} {y_bar:.2f} L {x2:.2f} {y_bar:.2f} L {x2:.2f} {y_tip:.2f}" fill="none" stroke="#111827" stroke-width="1.3" data-role="sig-bracket"/>'
            )
            lines.append(
                f'  <text x="{(x1 + x2) / 2:.2f}" y="{y_bar - 5:.2f}" text-anchor="middle" font-size="10.5">{escape(comp["label"])}</text>'
            )

    # Bottom caption line (concise summary inside SVG; full caption in spec/result)
    n_line = " | ".join(f"{g['group']}: n={g['n_bio']}" for g in groups)
    footer = f"{spec['center_metric']} ± {spec['error_metric']} | {n_line}" if canonical_metric != "IQR" else f"median (IQR) | {n_line}"
    lines.append(
        f'  <text x="{margin_left}" y="{height - 20}" text-anchor="start" font-size="10.5" fill="#4B5563">{escape(footer)}</text>'
    )

    lines.append("</svg>")
    svg_path.parent.mkdir(parents=True, exist_ok=True)
    svg_path.write_text("\n".join(lines) + "\n", encoding="utf-8")


def _png_chunk(chunk_type: bytes, data: bytes) -> bytes:
    crc = zlib.crc32(chunk_type + data) & 0xFFFFFFFF
    return struct.pack(">I", len(data)) + chunk_type + data + struct.pack(">I", crc)


def _hex_to_rgb(hex_color: str) -> Tuple[int, int, int]:
    h = hex_color.lstrip("#")
    return int(h[0:2], 16), int(h[2:4], 16), int(h[4:6], 16)


def render_png_stdlib(spec: Dict[str, Any], png_path: Path, dpi: int = 300) -> None:
    """Pure Python stdlib 300-DPI RGB PNG fallback renderer (valid pHYs chunk, non-blank)."""
    w, h = 900, 640
    bg = (255, 255, 255)
    # Row-major RGB bytearray
    buf = bytearray([255] * (w * h * 3))

    def set_px(x: int, y: int, rgb: Tuple[int, int, int]) -> None:
        if 0 <= x < w and 0 <= y < h:
            idx = (y * w + x) * 3
            buf[idx] = rgb[0]
            buf[idx + 1] = rgb[1]
            buf[idx + 2] = rgb[2]

    def fill_rect(x0: int, y0: int, x1: int, y1: int, rgb: Tuple[int, int, int]) -> None:
        x0, x1 = max(0, min(x0, x1)), min(w - 1, max(x0, x1))
        y0, y1 = max(0, min(y0, y1)), min(h - 1, max(y0, y1))
        for yy in range(y0, y1 + 1):
            base = yy * w * 3
            for xx in range(x0, x1 + 1):
                i = base + xx * 3
                buf[i] = rgb[0]
                buf[i + 1] = rgb[1]
                buf[i + 2] = rgb[2]

    def draw_circle(cx: int, cy: int, r: int, rgb: Tuple[int, int, int]) -> None:
        r2 = r * r
        for dy in range(-r, r + 1):
            for dx in range(-r, r + 1):
                if dx * dx + dy * dy <= r2:
                    set_px(cx + dx, cy + dy, rgb)

    ml, mr, mt, mb = 90, 40, 70, 90
    pw, ph = w - ml - mr, h - mt - mb
    y_min, y_max = float(spec["y_min"]), float(spec["y_max"])
    y_span = max(y_max - y_min, 1e-9)

    def y_px(val: float) -> int:
        return int(round(mt + ph * (1.0 - (val - y_min) / y_span)))

    # Axes
    fill_rect(ml - 2, mt, ml, mt + ph, (17, 24, 39))
    fill_rect(ml, mt + ph, ml + pw, mt + ph + 2, (17, 24, 39))

    groups = spec["groups"]
    col_w = pw / max(len(groups), 1)
    bar_w = int(min(col_w * 0.46, 90))
    palette = spec["palette"]
    canonical_metric = spec["error_metric"]

    for idx, g in enumerate(groups):
        cx = int(round(ml + (idx + 0.5) * col_w))
        rgb = _hex_to_rgb(palette[idx % len(palette)])
        light_rgb = tuple(int(c * 0.35 + 255 * 0.65) for c in rgb)
        center, lo, hi = _group_center_and_bounds(g, canonical_metric)
        if spec["plot_type"] == "bar":
            fill_rect(cx - bar_w // 2, y_px(center), cx + bar_w // 2, y_px(0.0), light_rgb)
        elif spec["plot_type"] == "box":
            fill_rect(cx - bar_w // 2, y_px(float(g["q3"])), cx + bar_w // 2, y_px(float(g["q1"])), light_rgb)
        # Error bar
        fill_rect(cx - 1, y_px(hi), cx + 1, y_px(lo), (17, 24, 39))
        fill_rect(cx - 12, y_px(hi) - 1, cx + 12, y_px(hi) + 1, (17, 24, 39))
        fill_rect(cx - 12, y_px(lo) - 1, cx + 12, y_px(lo) + 1, (17, 24, 39))
        # Raw points
        if spec.get("show_raw_points", True):
            vals = [float(v) for v in g["bio_values"]]
            for pt_i, v in enumerate(vals):
                dx = int(round(_deterministic_jitter(g["group"], pt_i, len(vals), bar_w * 0.34)))
                draw_circle(cx + dx, y_px(v), 5, rgb)

    # Encode PNG with pHYs chunk for exact DPI
    raw_scanlines = bytearray()
    row_bytes = w * 3
    for yy in range(h):
        raw_scanlines.append(0)  # Filter type 0 (None)
        start = yy * row_bytes
        raw_scanlines.extend(buf[start : start + row_bytes])

    ppm = int(round(dpi / 0.0254))  # 300 DPI -> 11811 px/m
    ihdr = struct.pack(">IIBBBBB", w, h, 8, 2, 0, 0, 0)
    phys = struct.pack(">IIB", ppm, ppm, 1)
    idat = zlib.compress(bytes(raw_scanlines), level=6)

    png_bytes = (
        b"\x89PNG\r\n\x1a\n"
        + _png_chunk(b"IHDR", ihdr)
        + _png_chunk(b"pHYs", phys)
        + _png_chunk(b"IDAT", idat)
        + _png_chunk(b"IEND", b"")
    )
    png_path.parent.mkdir(parents=True, exist_ok=True)
    png_path.write_bytes(png_bytes)


def render_png_matplotlib(spec: Dict[str, Any], png_path: Path, dpi: int = 300) -> bool:
    """Attempt Matplotlib 300-DPI PNG rendering; return False if Matplotlib is unavailable."""
    try:
        import matplotlib

        matplotlib.use("Agg")
        import matplotlib.pyplot as plt
    except Exception:
        return False

    plt.rcParams["svg.fonttype"] = "none"
    plt.rcParams["font.family"] = "DejaVu Sans"
    plt.rcParams["font.size"] = 11

    fig, ax = plt.subplots(figsize=(7.6, 5.4), dpi=dpi)
    groups = spec["groups"]
    palette = spec["palette"]
    canonical_metric = spec["error_metric"]
    plot_type = spec["plot_type"]

    xs = list(range(len(groups)))
    tops: List[float] = []

    for idx, g in enumerate(groups):
        color = palette[idx % len(palette)]
        center, lo, hi = _group_center_and_bounds(g, canonical_metric)
        vals = [float(v) for v in g["bio_values"]]
        tops.append(max(vals + [hi]))

        if plot_type == "bar":
            ax.bar(idx, center, width=0.52, color=color, alpha=0.35, edgecolor=color, linewidth=1.6, zorder=2)
        elif plot_type == "box":
            ax.boxplot(
                [vals],
                positions=[idx],
                widths=0.46,
                patch_artist=True,
                boxprops={"facecolor": color, "alpha": 0.35, "edgecolor": color, "linewidth": 1.6},
                medianprops={"color": "#111827", "linewidth": 2.0},
                whiskerprops={"color": "#111827", "linewidth": 1.4},
                capprops={"color": "#111827", "linewidth": 1.4},
                showfliers=False,
                zorder=2,
            )
        else:
            ax.hlines(center, idx - 0.22, idx + 0.22, colors="#111827", linewidth=2.4, zorder=3)

        if plot_type != "box":
            ax.errorbar(
                idx,
                center,
                yerr=[[max(center - lo, 0.0)], [max(hi - center, 0.0)]],
                fmt="none",
                ecolor="#111827",
                elinewidth=1.7,
                capsize=6,
                capthick=1.7,
                zorder=4,
            )

        if spec.get("show_raw_points", True):
            jxs = [idx + _deterministic_jitter(g["group"], pt_i, len(vals), 0.16) for pt_i in range(len(vals))]
            ax.scatter(jxs, vals, s=38, color=color, edgecolors="#111827", linewidths=0.9, alpha=0.9, zorder=5)

    # Significance brackets
    y_min = float(spec["y_min"])
    y_max = float(spec["y_max"])
    y_span = max(y_max - y_min, 1e-9)
    name_to_x = {g["group"]: i for i, g in enumerate(groups)}
    brackets = spec.get("brackets", [])
    if brackets:
        global_top = max(tops)
        for b_idx, comp in enumerate(brackets):
            if comp["group_a"] not in name_to_x or comp["group_b"] not in name_to_x:
                continue
            x1, x2 = name_to_x[comp["group_a"]], name_to_x[comp["group_b"]]
            if x1 > x2:
                x1, x2 = x2, x1
            yb = global_top + y_span * 0.06 + b_idx * y_span * 0.11
            yt = yb - y_span * 0.025
            ax.plot([x1, x1, x2, x2], [yt, yb, yb, yt], color="#111827", linewidth=1.3, zorder=6)
            ax.text((x1 + x2) / 2.0, yb + y_span * 0.015, comp["label"], ha="center", va="bottom", fontsize=10.5)

    ax.set_xticks(xs)
    ax.set_xticklabels([f"{g['group']}\n(n={g['n_bio']})" for g in groups], fontsize=11)
    ax.set_ylim(y_min, y_max)
    ax.set_ylabel(spec["y_label"], fontsize=12, fontweight="bold")
    ax.set_title(f"{spec['title']}\n{spec['legend_text']}", fontsize=12, fontweight="bold", pad=12)
    ax.spines["top"].set_visible(False)
    ax.spines["right"].set_visible(False)
    ax.yaxis.grid(True, color="#E5E7EB", linewidth=0.8, zorder=0)
    ax.set_axisbelow(True)

    fig.tight_layout()
    png_path.parent.mkdir(parents=True, exist_ok=True)
    fig.savefig(str(png_path), dpi=dpi)
    plt.close(fig)
    return True


def parse_args(argv: Optional[Sequence[str]] = None) -> argparse.Namespace:
    p = argparse.ArgumentParser(
        description="Summarize biological replicates and render publication-grade editable SVG + 300-DPI PNG."
    )
    p.add_argument("--raw-csv", required=True, help="Path to raw biological measurements CSV.")
    p.add_argument("--group-col", default=None, help="Group/treatment column name (auto-detected if omitted).")
    p.add_argument("--value-col", default=None, help="Numeric measurement column name (auto-detected if omitted).")
    p.add_argument("--bio-id-col", default=None, help="Biological unit ID column (prevents pseudoreplication).")
    p.add_argument("--tech-id-col", default=None, help="Optional technical replicate column name.")
    p.add_argument("--agg", choices=("mean", "median"), default="mean", help="Aggregation across technical replicates.")
    p.add_argument("--plot-type", choices=("bar", "dot", "box"), default="bar", help="Plot type (bar forces y_min=0).")
    p.add_argument("--error-metric", choices=("sd", "sem", "ci95", "iqr"), default="sd", help="Error bar definition.")
    p.add_argument("--title", default="Biological Experiment Comparison", help="Figure title.")
    p.add_argument("--y-label", default="Measured Response", help="Y-axis label with units.")
    p.add_argument("--dpi", type=int, default=300, help="PNG output DPI (>= 300 required).")
    p.add_argument("--svg", default=None, help="Output editable SVG path.")
    p.add_argument("--png", default=None, help="Output >=300 DPI PNG path.")
    p.add_argument("--summary-out", default=None, help="Output summary_stats.json path.")
    p.add_argument("--spec-out", default=None, help="Output plot_spec.json path.")
    p.add_argument("--show-all-brackets", action="store_true", help="Display all pairwise significance brackets.")
    p.add_argument("--no-matplotlib", action="store_true", help="Force pure-Python stdlib PNG fallback.")
    return p.parse_args(argv)


def main(argv: Optional[Sequence[str]] = None) -> int:
    args = parse_args(argv)
    csv_path = Path(args.raw_csv)
    summary = summarize_raw_csv(
        csv_path=csv_path,
        group_col=args.group_col,
        value_col=args.value_col,
        bio_id_col=args.bio_id_col,
        tech_id_col=args.tech_id_col,
        agg=args.agg,
    )
    svg_path = Path(args.svg) if args.svg else None
    png_path = Path(args.png) if args.png else None

    spec = build_plot_spec(
        summary=summary,
        plot_type=args.plot_type,
        error_metric=args.error_metric,
        title=args.title,
        y_label=args.y_label,
        svg_path=svg_path,
        png_path=png_path,
        show_all_brackets=args.show_all_brackets,
    )

    if svg_path:
        render_svg(spec, svg_path)
    png_backend = None
    if png_path:
        used_mpl = (not args.no_matplotlib) and render_png_matplotlib(spec, png_path, dpi=max(args.dpi, 300))
        if used_mpl:
            png_backend = "matplotlib"
        else:
            render_png_stdlib(spec, png_path, dpi=max(args.dpi, 300))
            png_backend = "stdlib"

    if args.summary_out:
        out_p = Path(args.summary_out)
        out_p.parent.mkdir(parents=True, exist_ok=True)
        out_p.write_text(json.dumps(summary, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")

    if args.spec_out:
        out_p = Path(args.spec_out)
        out_p.parent.mkdir(parents=True, exist_ok=True)
        out_p.write_text(json.dumps(spec, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")

    report = {
        "status": "ok",
        "groups": len(summary["groups"]),
        "technical_replicates_collapsed": summary["technical_replicates_collapsed"],
        "svg": str(svg_path) if svg_path else None,
        "png": str(png_path) if png_path else None,
        "png_backend": png_backend,
    }
    print(json.dumps(report, indent=2, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    sys.exit(main())
