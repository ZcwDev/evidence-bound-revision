#!/usr/bin/env python3
"""Pure Python 3.9+ stdlib 3-gate non-blocking audit CLI for S04 (Bio Replicates & Error Bars).

Gates:
  - verify-stats  : Recompute biological N, mean, SD (ddof=1), SEM, Student-t 95% CI,
                    median, and IQR from raw CSV; catch pseudoreplication, silent zero-fills,
                    arithmetic drift, and significance-star vs p-value mismatches.
  - verify-figure : Audit explicit error-bar definition in BOTH legend and caption,
                    raw data point overlay (N <= 30), exact group n labels, non-truncated
                    y=0 baseline for bar charts, editable SVG (>= 10 pt text, viewBox,
                    zero text overlaps), and >= 300 DPI non-blank PNG.
  - verify-result : Contract-friendly provenance & honesty check accepting /input/... &
                    /app/... paths, plain-string or object sources/uncertainties, and
                    optional sha256 verification.

Non-blocking by default: exits 0 with structured JSON {status, gate, errors, warnings, metrics}.
Pass --strict to exit 1 when errors is non-empty.
"""

from __future__ import annotations

import argparse
import csv
import hashlib
import json
import math
import re
import struct
import sys
import xml.etree.ElementTree as ET
import zlib
from collections import OrderedDict
from pathlib import Path
from typing import Any, Dict, List, Optional, Sequence, Tuple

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

EXPLICIT_METRIC_PATTERNS: Dict[str, re.Pattern] = {
    "SD": re.compile(r"\b(sd|s\.d\.|standard\s+deviation)\b", re.IGNORECASE),
    "SEM": re.compile(r"\b(sem|s\.e\.m\.|standard\s+error(?:\s+of\s+the\s+mean)?)\b", re.IGNORECASE),
    "95% CI": re.compile(r"(95\s*%\s*ci|95\s*%\s*confidence\s+interval|\bci95\b|\bci\b)", re.IGNORECASE),
    "IQR": re.compile(r"\b(iqr|interquartile\s+range|q1\s*[–-]\s*q3)\b", re.IGNORECASE),
    "RANGE": re.compile(r"\b(min\s*[–-]\s*max|full\s+range)\b", re.IGNORECASE),
}

AMBIGUOUS_METRIC_WORDS = {"error", "variation", "variability", "spread", "uncertainty", "bars", "whiskers", ""}


def t_crit_95(df: int) -> float:
    if df < 1:
        return float("nan")
    if df in _T_CRIT_95_TABLE:
        return _T_CRIT_95_TABLE[df]
    if df < 120:
        knots = sorted(_T_CRIT_95_TABLE.keys())
        lo = max(k for k in knots if k < df)
        hi = min(k for k in knots if k > df)
        w = (1.0 / df - 1.0 / hi) / (1.0 / lo - 1.0 / hi)
        return _T_CRIT_95_TABLE[hi] + w * (_T_CRIT_95_TABLE[lo] - _T_CRIT_95_TABLE[hi])
    z = 1.959963984540054
    return z + (z**3 + z) / (4.0 * df) + (5.0 * z**5 + 16.0 * z**3 + 3.0 * z) / (96.0 * df * df)


def percentile_linear(sorted_vals: Sequence[float], q: float) -> float:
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
    return float(sorted_vals[lo] + (pos - lo) * (sorted_vals[hi] - sorted_vals[lo]))


def p_to_stars(p: float) -> str:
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


def detect_column(fieldnames: Sequence[str], explicit: Optional[str], candidates: Sequence[str]) -> Optional[str]:
    if explicit:
        if explicit in fieldnames:
            return explicit
        lm = {f.lower(): f for f in fieldnames}
        return lm.get(explicit.lower())
    lm = {f.lower().strip(): f for f in fieldnames}
    for cand in candidates:
        if cand in lm:
            return lm[cand]
    return None


def compute_stats(values: Sequence[float]) -> Dict[str, Optional[float]]:
    n = len(values)
    if n == 0:
        return {
            "n": 0,
            "mean": None,
            "sd": None,
            "sem": None,
            "ci95_half": None,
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
        sd = math.sqrt(sum((v - mean) ** 2 for v in sv) / (n - 1))
        sem = sd / math.sqrt(n)
        ci95_half = t_crit_95(n - 1) * sem
    else:
        sd = None
        sem = None
        ci95_half = None
    med = percentile_linear(sv, 0.5)
    q1 = percentile_linear(sv, 0.25)
    q3 = percentile_linear(sv, 0.75)
    return {
        "n": n,
        "mean": mean,
        "sd": sd,
        "sem": sem,
        "ci95_half": ci95_half,
        "median": med,
        "q1": q1,
        "q3": q3,
        "iqr": q3 - q1,
        "min": sv[0],
        "max": sv[-1],
    }


def load_raw_groups(
    csv_path: Path,
    group_col: Optional[str] = None,
    value_col: Optional[str] = None,
    bio_id_col: Optional[str] = None,
    agg: str = "mean",
) -> Tuple[Dict[str, Dict[str, Any]], int, Optional[str]]:
    with csv_path.open("r", encoding="utf-8-sig", newline="") as fh:
        reader = csv.DictReader(fh)
        if not reader.fieldnames:
            raise ValueError(f"Empty CSV or missing header: {csv_path}")
        fields = list(reader.fieldnames)
        g_col = detect_column(fields, group_col, ("group", "condition", "treatment", "cohort", "strain"))
        v_col = detect_column(fields, value_col, ("value", "measurement", "response", "y", "signal", "count", "concentration"))
        b_col = detect_column(fields, bio_id_col, BIO_ID_CANDIDATES)
        if not g_col or not v_col:
            raise ValueError(f"Could not detect group/value columns in {csv_path}; fields={fields}")

        raw_by_group: "OrderedDict[str, List[Tuple[str, float]]]" = OrderedDict()
        missing_by_group: Dict[str, int] = {}
        total_missing = 0

        for idx, row in enumerate(reader, start=2):
            grp = (row.get(g_col) or "").strip()
            raw_v = (row.get(v_col) or "").strip()
            if not grp:
                total_missing += 1
                continue
            if raw_v.lower() in MISSING_TOKENS:
                total_missing += 1
                missing_by_group[grp] = missing_by_group.get(grp, 0) + 1
                continue
            try:
                val = float(raw_v)
            except ValueError:
                total_missing += 1
                missing_by_group[grp] = missing_by_group.get(grp, 0) + 1
                continue
            if math.isnan(val) or math.isinf(val):
                total_missing += 1
                missing_by_group[grp] = missing_by_group.get(grp, 0) + 1
                continue
            b_key = (row.get(b_col) or "").strip() if b_col else f"__row_{idx}"
            if b_col and not b_key:
                b_key = f"__row_{idx}"
            raw_by_group.setdefault(grp, []).append((b_key, val))

    result: Dict[str, Dict[str, Any]] = OrderedDict()
    for grp, pairs in raw_by_group.items():
        by_bio: "OrderedDict[str, List[float]]" = OrderedDict()
        for bk, val in pairs:
            by_bio.setdefault(bk, []).append(val)
        tech_counts = [len(vs) for vs in by_bio.values()]
        has_tech = bool(b_col and any(c > 1 for c in tech_counts))
        bio_vals: List[float] = []
        for vs in by_bio.values():
            if agg == "median":
                bio_vals.append(percentile_linear(sorted(vs), 0.5))
            else:
                bio_vals.append(sum(vs) / len(vs))
        raw_vals = [v for _, v in pairs]
        zero_filled_vals = raw_vals + [0.0] * missing_by_group.get(grp, 0)
        result[grp] = {
            "bio_stats": compute_stats(bio_vals),
            "raw_stats": compute_stats(raw_vals),
            "zero_filled_stats": compute_stats(zero_filled_vals),
            "has_tech_replicates": has_tech,
            "n_bio": len(bio_vals),
            "n_raw": len(raw_vals),
            "n_missing": missing_by_group.get(grp, 0),
        }
    return result, total_missing, b_col


def _close(a: float, b: float, rel_tol: float = 1e-2, abs_tol: float = 1e-3) -> bool:
    return abs(a - b) <= max(abs_tol, rel_tol * max(abs(a), abs(b)))


def _add_issue(bucket: List[Dict[str, Any]], code: str, message: str, **extra: Any) -> None:
    item: Dict[str, Any] = {"code": code, "message": message}
    if extra:
        item.update(extra)
    bucket.append(item)


def gate_verify_stats(args: argparse.Namespace) -> Dict[str, Any]:
    errors: List[Dict[str, Any]] = []
    warnings: List[Dict[str, Any]] = []
    metrics: Dict[str, Any] = {}

    csv_path = Path(args.raw_csv)
    summary_path = Path(args.summary)
    if not csv_path.exists():
        _add_issue(errors, "RAW_CSV_NOT_FOUND", f"Raw CSV not found: {csv_path}")
        return {"gate": "verify-stats", "status": "fail", "errors": errors, "warnings": warnings, "metrics": metrics}
    if not summary_path.exists():
        _add_issue(errors, "SUMMARY_NOT_FOUND", f"Summary JSON not found: {summary_path}")
        return {"gate": "verify-stats", "status": "fail", "errors": errors, "warnings": warnings, "metrics": metrics}

    summary = json.loads(_read_text_any(summary_path))
    cols = summary.get("columns") if isinstance(summary.get("columns"), dict) else {}
    agg = args.agg or summary.get("technical_aggregation") or "mean"
    if agg not in ("mean", "median"):
        agg = "mean"

    raw_groups, total_missing, detected_bio_col = load_raw_groups(
        csv_path,
        group_col=args.group_col or cols.get("group"),
        value_col=args.value_col or cols.get("value"),
        bio_id_col=args.bio_id_col or cols.get("bio_id"),
        agg=agg,
    )
    metrics["raw_groups"] = len(raw_groups)
    metrics["total_missing_rows"] = total_missing
    metrics["detected_bio_id_col"] = detected_bio_col

    reported_groups = summary.get("groups", [])
    if isinstance(reported_groups, dict):
        reported_list = [{"group": k, **v} for k, v in reported_groups.items()]
    elif isinstance(reported_groups, list):
        reported_list = reported_groups
    else:
        reported_list = []

    reported_map = {str(g.get("group", g.get("name", ""))): g for g in reported_list if isinstance(g, dict)}
    metrics["reported_groups"] = len(reported_map)

    for grp, exp in raw_groups.items():
        if grp not in reported_map:
            _add_issue(errors, "GROUP_MISSING_IN_SUMMARY", f"Group '{grp}' present in raw CSV is missing from summary.")
            continue
        rep = reported_map[grp]
        rep_n = rep.get("n_bio", rep.get("n"))
        if rep_n is None:
            _add_issue(errors, "MISSING_GROUP_N", f"Group '{grp}' does not report sample size n.")
            continue
        try:
            rep_n_int = int(rep_n)
        except (TypeError, ValueError):
            _add_issue(errors, "INVALID_GROUP_N", f"Group '{grp}' has non-integer n={rep_n!r}.")
            continue

        # Pseudoreplication check
        if exp["has_tech_replicates"] and rep_n_int == exp["n_raw"] and exp["n_raw"] > exp["n_bio"]:
            _add_issue(
                errors,
                "PSEUDOREPLICATION_DETECTED",
                (
                    f"Group '{grp}' reports n={rep_n_int} (raw/technical row count) instead of "
                    f"true biological replicate count N={exp['n_bio']} (bio_id='{detected_bio_col}')."
                ),
                group=grp,
                reported_n=rep_n_int,
                expected_n_bio=exp["n_bio"],
                raw_rows=exp["n_raw"],
            )
        elif exp["n_missing"] > 0 and rep_n_int == exp["n_raw"] + exp["n_missing"]:
            _add_issue(
                errors,
                "SILENT_ZERO_FILL_OR_MISSING_MISCOUNT",
                (
                    f"Group '{grp}' reports n={rep_n_int}, which includes {exp['n_missing']} missing/NA rows "
                    f"(expected valid biological N={exp['n_bio']})."
                ),
                group=grp,
            )
        elif rep_n_int != exp["n_bio"]:
            _add_issue(
                errors,
                "GROUP_N_MISMATCH",
                f"Group '{grp}' reports n={rep_n_int}, expected biological N={exp['n_bio']}.",
                group=grp,
                reported_n=rep_n_int,
                expected_n_bio=exp["n_bio"],
            )

        # Recomputed statistics checks
        bio_st = exp["bio_stats"]
        for field in ("mean", "sd", "sem", "ci95_half", "median", "iqr"):
            rep_val = rep.get(field)
            exp_val = bio_st.get(field)
            if rep_val is None or exp_val is None:
                continue
            try:
                rv = float(rep_val)
            except (TypeError, ValueError):
                _add_issue(errors, "NON_NUMERIC_STAT", f"Group '{grp}' field '{field}' is non-numeric: {rep_val!r}.")
                continue
            if math.isnan(rv) or math.isinf(rv):
                _add_issue(errors, "NAN_OR_INF_STAT", f"Group '{grp}' field '{field}' is NaN/Inf.")
                continue
            if not _close(rv, float(exp_val), rel_tol=args.tol, abs_tol=max(1e-3, args.tol * 0.1)):
                hint = ""
                if field == "ci95_half" and bio_st["sem"] is not None:
                    z_ci = 1.96 * float(bio_st["sem"])
                    if _close(rv, z_ci, rel_tol=0.02, abs_tol=1e-2):
                        hint = " (looks like hardcoded z=1.96 instead of exact Student-t critical value for df=N-1)"
                if exp["n_missing"] > 0 and field == "mean" and exp["zero_filled_stats"]["mean"] is not None:
                    if _close(rv, float(exp["zero_filled_stats"]["mean"]), rel_tol=0.01, abs_tol=1e-2):
                        hint = " (matches silent zero-fill of missing/NA rows)"
                _add_issue(
                    errors,
                    "STAT_MISMATCH",
                    f"Group '{grp}' {field}={rv:.6g} disagrees with recomputed {float(exp_val):.6g}{hint}.",
                    group=grp,
                    field=field,
                    reported=rv,
                    expected=round(float(exp_val), 6),
                )

        # Scientific warnings
        if exp["n_bio"] < 3:
            _add_issue(
                warnings,
                "SMALL_SAMPLE_PARAMETRIC_CAUTION",
                f"Group '{grp}' has N={exp['n_bio']} (< 3); avoid parametric SEM/95% CI and show raw dots directly.",
                group=grp,
            )
        if bio_st["min"] is not None and bio_st["min"] > 0 and bio_st["mean"] is not None and bio_st["sd"] is not None:
            if float(bio_st["mean"]) - float(bio_st["sd"]) < 0:
                _add_issue(
                    warnings,
                    "POSSIBLE_SKEW_NEGATIVE_LOWER_SD",
                    f"Group '{grp}' has strictly positive raw data (min={bio_st['min']:.4g}) but mean-SD < 0; consider median+IQR or log scale.",
                    group=grp,
                )

    # Check significance star vs p-value parity
    comparisons = summary.get("comparisons") or summary.get("brackets") or []
    if isinstance(comparisons, list):
        metrics["comparisons_checked"] = len(comparisons)
        for idx, comp in enumerate(comparisons):
            if not isinstance(comp, dict):
                continue
            p_raw = comp.get("p_value", comp.get("p"))
            stars = comp.get("stars")
            if p_raw is None:
                continue
            try:
                pv = float(p_raw)
            except (TypeError, ValueError):
                _add_issue(errors, "INVALID_P_VALUE", f"Comparison #{idx} has non-numeric p_value={p_raw!r}.")
                continue
            if pv < 0.0 or pv > 1.0 or math.isnan(pv):
                _add_issue(errors, "OUT_OF_RANGE_P_VALUE", f"Comparison #{idx} has invalid p_value={pv}.")
                continue
            expected_stars = p_to_stars(pv)
            if stars is not None and str(stars).strip() != expected_stars:
                _add_issue(
                    errors,
                    "PVALUE_STAR_MISMATCH",
                    (
                        f"Comparison {comp.get('group_a')} vs {comp.get('group_b')}: "
                        f"p={pv:.6g} requires '{expected_stars}' but labeled '{stars}'."
                    ),
                    p_value=pv,
                    reported_stars=stars,
                    expected_stars=expected_stars,
                )
            label = str(comp.get("label", ""))
            m_star = re.search(r"\((\*{1,4}|ns)\)", label)
            if m_star and m_star.group(1) != expected_stars:
                _add_issue(
                    errors,
                    "PVALUE_STAR_MISMATCH",
                    (
                        f"Comparison {comp.get('group_a')} vs {comp.get('group_b')}: "
                        f"label '{label}' conflicts with p={pv:.6g} (expected '{expected_stars}')."
                    ),
                    p_value=pv,
                    reported_label=label,
                    expected_stars=expected_stars,
                )
        if len(comparisons) >= 3:
            has_mult = any(
                comp.get("multiplicity_adjustment")
                and "none" not in str(comp.get("multiplicity_adjustment")).lower()
                for comp in comparisons
                if isinstance(comp, dict)
            )
            if not has_mult:
                _add_issue(
                    warnings,
                    "MULTIPLICITY_UNDECLARED",
                    f"{len(comparisons)} pairwise comparisons reported without declared multiplicity adjustment (e.g., Holm-Bonferroni/Tukey).",
                )

    status = "pass" if not errors else "fail"
    return {"gate": "verify-stats", "status": status, "errors": errors, "warnings": warnings, "metrics": metrics}


def _detect_explicit_metric(text: str) -> Optional[str]:
    if not text:
        return None
    for name, pat in EXPLICIT_METRIC_PATTERNS.items():
        if pat.search(text):
            return name
    return None


def _parse_float_attr(val: Optional[str]) -> Optional[float]:
    if not val:
        return None
    m = re.match(r"^\s*([-+]?\d*\.?\d+)", val)
    return float(m.group(1)) if m else None


def _audit_svg(svg_path: Path, errors: List[Dict[str, Any]], warnings: List[Dict[str, Any]], metrics: Dict[str, Any]) -> Tuple[str, int]:
    """Audit editable SVG structure, viewBox, font sizes >= 10 pt, raw dots, and text overlaps."""
    raw_text = _read_text_any(svg_path)
    try:
        root = ET.fromstring(raw_text)
    except ET.ParseError as exc:
        _add_issue(errors, "SVG_INVALID_XML", f"SVG XML parse error: {exc}")
        return "", 0

    if not root.tag.endswith("svg"):
        _add_issue(errors, "SVG_INVALID_ROOT", f"Expected <svg> root element, got {root.tag}.")

    viewbox = root.attrib.get("viewBox")
    if not viewbox or len(viewbox.strip().split()) != 4:
        _add_issue(errors, "SVG_MISSING_VIEWBOX", "SVG is missing an explicit 4-number viewBox attribute.")

    text_nodes: List[ET.Element] = []
    circle_count = 0
    for elem in root.iter():
        tag = elem.tag.split("}")[-1]
        if tag == "text":
            text_nodes.append(elem)
        elif tag == "circle":
            circle_count += 1

    metrics["svg_text_nodes"] = len(text_nodes)
    metrics["svg_circle_nodes"] = circle_count

    if not text_nodes:
        _add_issue(errors, "SVG_NO_EDITABLE_TEXT", "SVG contains zero <text> nodes (text may have been converted to outlines).")
        return "", circle_count

    all_text_parts: List[str] = []
    boxes: List[Tuple[str, float, float, float, float]] = []
    min_font: Optional[float] = None

    for node in text_nodes:
        txt = "".join(node.itertext()).strip()
        if not txt:
            continue
        all_text_parts.append(txt)
        fs = _parse_float_attr(node.attrib.get("font-size"))
        if fs is None and "style" in node.attrib:
            m_fs = re.search(r"font-size\s*:\s*([0-9.]+)", node.attrib["style"])
            if m_fs:
                fs = float(m_fs.group(1))
        if fs is not None:
            min_font = fs if min_font is None else min(min_font, fs)
            if fs < 10.0:
                _add_issue(
                    errors,
                    "SVG_FONT_TOO_SMALL",
                    f"SVG <text> '{txt[:40]}' has font-size={fs} (< 10 pt minimum).",
                    font_size=fs,
                )
        # Approximate bounding box for unrotated text nodes
        if "rotate" not in node.attrib.get("transform", ""):
            x = _parse_float_attr(node.attrib.get("x"))
            y = _parse_float_attr(node.attrib.get("y"))
            if x is not None and y is not None:
                size = fs or 11.0
                est_w = max(len(txt) * size * 0.52, size)
                anchor = node.attrib.get("text-anchor", "start").strip()
                if anchor == "middle":
                    x0, x1 = x - est_w / 2.0, x + est_w / 2.0
                elif anchor == "end":
                    x0, x1 = x - est_w, x
                else:
                    x0, x1 = x, x + est_w
                y0, y1 = y - size * 0.85, y + size * 0.15
                boxes.append((txt, x0, y0, x1, y1))

    metrics["svg_min_font_pt"] = min_font

    # Check pairwise text overlaps
    overlap_pairs = 0
    for i in range(len(boxes)):
        t1, x10, y10, x11, y11 = boxes[i]
        for j in range(i + 1, len(boxes)):
            t2, x20, y20, x21, y21 = boxes[j]
            ox = min(x11, x21) - max(x10, x20)
            oy = min(y11, y21) - max(y10, y20)
            if ox > 3.0 and oy > 3.0:
                overlap_pairs += 1
                _add_issue(
                    errors,
                    "SVG_TEXT_OVERLAP",
                    f"SVG text nodes overlap: '{t1[:30]}' and '{t2[:30]}' (overlap {ox:.1f}x{oy:.1f}px).",
                )
    metrics["svg_text_overlap_pairs"] = overlap_pairs
    return " \n ".join(all_text_parts), circle_count


def _audit_png(png_path: Path, errors: List[Dict[str, Any]], warnings: List[Dict[str, Any]], metrics: Dict[str, Any]) -> None:
    """Audit PNG signature, dimensions, >= 300 DPI (pHYs), and non-blank pixel content."""
    data = png_path.read_bytes()
    if len(data) < 24 or data[:8] != b"\x89PNG\r\n\x1a\n":
        _add_issue(errors, "PNG_INVALID", f"Invalid PNG file signature: {png_path}")
        return

    pos = 8
    width = height = 0
    dpi_x: Optional[int] = None
    dpi_y: Optional[int] = None
    idat_chunks: List[bytes] = []

    while pos + 8 <= len(data):
        length = struct.unpack(">I", data[pos : pos + 4])[0]
        ctype = data[pos + 4 : pos + 8]
        cdata = data[pos + 8 : pos + 8 + length]
        pos += 12 + length
        if ctype == b"IHDR" and len(cdata) >= 8:
            width, height = struct.unpack(">II", cdata[:8])
        elif ctype == b"pHYs" and len(cdata) == 9:
            ppm_x, ppm_y, unit = struct.unpack(">IIB", cdata)
            if unit == 1:
                dpi_x = int(round(ppm_x * 0.0254))
                dpi_y = int(round(ppm_y * 0.0254))
        elif ctype == b"IDAT":
            idat_chunks.append(cdata)
        elif ctype == b"IEND":
            break

    metrics["png_width"] = width
    metrics["png_height"] = height
    metrics["png_dpi_x"] = dpi_x
    metrics["png_dpi_y"] = dpi_y

    if width <= 0 or height <= 0:
        _add_issue(errors, "PNG_INVALID_DIMENSIONS", f"PNG has invalid dimensions {width}x{height}.")
        return
    if dpi_x is None or dpi_y is None or min(dpi_x, dpi_y) < 299:
        _add_issue(
            errors,
            "PNG_LOW_DPI",
            f"PNG DPI is {dpi_x}x{dpi_y} (requires >= 300 DPI via pHYs metadata).",
            dpi_x=dpi_x,
            dpi_y=dpi_y,
        )

    # Check non-blank content by decompressing IDAT
    try:
        raw = zlib.decompress(b"".join(idat_chunks))
        # Sample up to 40,000 bytes across the image to verify non-uniform content
        step = max(1, len(raw) // 40000)
        sample = raw[::step]
        unique_bytes = len(set(sample))
        metrics["png_sample_unique_bytes"] = unique_bytes
        if unique_bytes <= 2:
            _add_issue(errors, "PNG_BLANK_IMAGE", "PNG appears blank or uniform single-color.")
    except Exception as exc:
        _add_issue(errors, "PNG_CORRUPT_IDAT", f"Could not decompress PNG IDAT payload: {exc}")


def gate_verify_figure(args: argparse.Namespace) -> Dict[str, Any]:
    errors: List[Dict[str, Any]] = []
    warnings: List[Dict[str, Any]] = []
    metrics: Dict[str, Any] = {}

    spec: Dict[str, Any] = {}
    if args.spec:
        sp = Path(args.spec)
        if not sp.exists():
            _add_issue(errors, "SPEC_NOT_FOUND", f"Plot spec JSON not found: {sp}")
        else:
            spec = json.loads(_read_text_any(sp))

    svg_text = ""
    svg_circles = 0
    if args.svg:
        svg_p = Path(args.svg)
        if not svg_p.exists():
            _add_issue(errors, "SVG_NOT_FOUND", f"SVG file not found: {svg_p}")
        else:
            svg_text, svg_circles = _audit_svg(svg_p, errors, warnings, metrics)

    if args.png:
        png_p = Path(args.png)
        if not png_p.exists():
            _add_issue(errors, "PNG_NOT_FOUND", f"PNG file not found: {png_p}")
        else:
            _audit_png(png_p, errors, warnings, metrics)

    if spec:
        plot_type = str(spec.get("plot_type", "")).lower().strip()
        err_metric = str(spec.get("error_metric", "")).strip()
        legend_text = str(spec.get("legend_text", "")).strip()
        caption = str(spec.get("caption", "")).strip()

        # 1. Explicit error-bar definition in BOTH legend/SVG and caption
        metric_in_spec = _detect_explicit_metric(err_metric)
        metric_in_legend = _detect_explicit_metric(legend_text) or _detect_explicit_metric(svg_text)
        metric_in_caption = _detect_explicit_metric(caption)

        if err_metric.lower() in AMBIGUOUS_METRIC_WORDS or not metric_in_spec:
            _add_issue(
                errors,
                "MISSING_OR_AMBIGUOUS_ERROR_BAR_DEF",
                f"Error-bar metric '{err_metric}' is missing or ambiguous; must explicitly specify SD, SEM, 95% CI, IQR, or min-max range.",
            )
        if not metric_in_legend or not metric_in_caption:
            _add_issue(
                errors,
                "ERROR_BAR_DEF_NOT_IN_BOTH_LEGEND_AND_CAPTION",
                (
                    "Error-bar definition must be explicitly disclosed in BOTH figure legend/annotation "
                    f"(found={metric_in_legend}) AND figure caption (found={metric_in_caption})."
                ),
            )

        # 2. Non-truncated y-axis for bar charts
        y_min = spec.get("y_min")
        if plot_type == "bar" and y_min is not None:
            try:
                y_min_f = float(y_min)
                if y_min_f > 0.0:
                    _add_issue(
                        errors,
                        "TRUNCATED_BAR_Y_AXIS",
                        f"Bar chart has truncated y-axis (y_min={y_min_f} > 0); bar charts MUST start at y=0.",
                        y_min=y_min_f,
                    )
            except (TypeError, ValueError):
                pass

        # 3. Individual raw data overlay when N <= 30
        groups = spec.get("groups", [])
        small_groups = [g for g in groups if isinstance(g, dict) and int(g.get("n_bio", g.get("n", 0)) or 0) <= 30]
        if small_groups:
            if spec.get("show_raw_points") is False:
                _add_issue(
                    errors,
                    "MISSING_RAW_DATA_OVERLAY",
                    "Groups with biological N <= 30 must overlay individual raw data points (show_raw_points=False).",
                )
            elif args.svg and Path(args.svg).exists() and svg_circles == 0:
                _add_issue(
                    errors,
                    "MISSING_RAW_DATA_OVERLAY",
                    "Groups with biological N <= 30 must overlay individual raw data points, but SVG contains 0 <circle> points.",
                )

        # 4. Exact n per group in SVG & caption
        for g in groups:
            if not isinstance(g, dict):
                continue
            gname = str(g.get("group", ""))
            n_val = g.get("n_bio", g.get("n"))
            if n_val is None:
                continue
            n_pat = re.compile(rf"\bn\s*=\s*{int(n_val)}\b", re.IGNORECASE)
            if args.svg and svg_text and not n_pat.search(svg_text):
                _add_issue(
                    errors,
                    "MISSING_EXACT_N_LABEL",
                    f"Exact sample size 'n={n_val}' for group '{gname}' not found in SVG labels.",
                    group=gname,
                    n=n_val,
                )
            if caption and not n_pat.search(caption):
                _add_issue(
                    errors,
                    "MISSING_EXACT_N_IN_CAPTION",
                    f"Exact sample size 'n={n_val}' for group '{gname}' not found in figure caption.",
                    group=gname,
                    n=n_val,
                )

        # 5. Colorblind-safe palette check (warning on red+green only)
        palette = [str(c).lower() for c in (spec.get("palette") or [])]
        if ("#ff0000" in palette or "red" in palette) and ("#00ff00" in palette or "green" in palette):
            _add_issue(
                warnings,
                "NON_COLORBLIND_SAFE_PALETTE",
                "Pure red/green color pair detected; use Okabe-Ito colorblind-safe palette.",
            )

    status = "pass" if not errors else "fail"
    return {"gate": "verify-figure", "status": status, "errors": errors, "warnings": warnings, "metrics": metrics}


def _resolve_path(path_str: str, base_dir: Path) -> Path:
    p = Path(path_str)
    if p.is_absolute():
        return p
    return base_dir / p


def _file_sha256(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as fh:
        for chunk in iter(lambda: fh.read(65536), b""):
            h.update(chunk)
    return h.hexdigest()


def gate_verify_result(args: argparse.Namespace) -> Dict[str, Any]:
    errors: List[Dict[str, Any]] = []
    warnings: List[Dict[str, Any]] = []
    metrics: Dict[str, Any] = {}

    res_path = Path(args.result)
    if not res_path.exists():
        _add_issue(errors, "RESULT_NOT_FOUND", f"Result JSON not found: {res_path}")
        return {"gate": "verify-result", "status": "fail", "errors": errors, "warnings": warnings, "metrics": metrics}

    base_dir = Path(args.base_dir) if args.base_dir else res_path.parent
    result = json.loads(_read_text_any(res_path))
    if not isinstance(result, dict):
        _add_issue(errors, "RESULT_NOT_OBJECT", "result.json root must be a JSON object.")
        return {"gate": "verify-result", "status": "fail", "errors": errors, "warnings": warnings, "metrics": metrics}

    # Native output_contract check (optional)
    if args.contract:
        cp = Path(args.contract)
        if cp.exists():
            cdata = json.loads(_read_text_any(cp))
            oc = cdata.get("output_contract", cdata) if isinstance(cdata, dict) else {}
            req_fields = oc.get("required_fields") or oc.get("required") or []
            if isinstance(req_fields, list):
                for rf in req_fields:
                    if rf not in result or result[rf] in (None, ""):
                        _add_issue(errors, "CONTRACT_FIELD_MISSING", f"Required output_contract field '{rf}' is missing or empty.")

    if not result.get("case_id"):
        _add_issue(warnings, "CASE_ID_MISSING", "case_id not present in result.json.")

    # Validate sources[] (accept plain strings OR structured objects; optional sha256)
    sources = result.get("sources")
    if sources is not None:
        if not isinstance(sources, list):
            _add_issue(errors, "INVALID_SOURCES_TYPE", "sources must be a list of strings or objects.")
        else:
            metrics["sources_count"] = len(sources)
            for idx, item in enumerate(sources):
                if isinstance(item, str):
                    if not item.strip():
                        _add_issue(warnings, "EMPTY_SOURCE_STRING", f"sources[{idx}] is an empty string.")
                elif isinstance(item, dict):
                    spath = item.get("path") or item.get("file") or item.get("uri")
                    declared_sha = item.get("sha256")
                    if spath and declared_sha:
                        resolved = _resolve_path(str(spath), base_dir)
                        if resolved.exists():
                            actual = _file_sha256(resolved)
                            if actual.lower() != str(declared_sha).lower():
                                _add_issue(
                                    errors,
                                    "SHA256_MISMATCH",
                                    f"sources[{idx}] sha256 mismatch for {spath}: declared={declared_sha}, actual={actual}.",
                                )
                        elif not str(spath).startswith("/input/"):
                            _add_issue(warnings, "SOURCE_PATH_NOT_LOCAL", f"sources[{idx}] path not found locally: {spath}")
                else:
                    _add_issue(errors, "INVALID_SOURCE_ITEM", f"sources[{idx}] must be string or object.")

    # Validate uncertainties[] (accept plain strings OR structured objects)
    uncertainties = result.get("uncertainties")
    if uncertainties is not None:
        if not isinstance(uncertainties, list):
            _add_issue(errors, "INVALID_UNCERTAINTIES_TYPE", "uncertainties must be a list of strings or objects.")
        else:
            metrics["uncertainties_count"] = len(uncertainties)
            for idx, item in enumerate(uncertainties):
                if not isinstance(item, (str, dict)):
                    _add_issue(errors, "INVALID_UNCERTAINTY_ITEM", f"uncertainties[{idx}] must be string or object.")

    # Validate declared output artifacts exist (and optional sha256)
    artifact_candidates: List[Tuple[str, Optional[str]]] = []
    for key in ("outputs", "artifacts", "figures"):
        val = result.get(key)
        if isinstance(val, list):
            for entry in val:
                if isinstance(entry, str):
                    artifact_candidates.append((entry, None))
                elif isinstance(entry, dict):
                    p = entry.get("path") or entry.get("file")
                    if p:
                        artifact_candidates.append((str(p), entry.get("sha256")))
        elif isinstance(val, dict):
            for _, v in val.items():
                if isinstance(v, str):
                    artifact_candidates.append((v, None))
                elif isinstance(v, dict) and (v.get("path") or v.get("file")):
                    artifact_candidates.append((str(v.get("path") or v.get("file")), v.get("sha256")))

    for single_key in ("svg_path", "png_path", "figure_svg", "figure_png", "summary_path"):
        if isinstance(result.get(single_key), str) and result[single_key].strip():
            artifact_candidates.append((result[single_key].strip(), None))

    metrics["artifacts_checked"] = len(artifact_candidates)
    missing_artifacts = 0
    for apath, declared_sha in artifact_candidates:
        resolved = _resolve_path(apath, base_dir)
        if not resolved.exists():
            # Allow /input/... references if /input is not mounted in a local test environment
            if apath.startswith("/input/") and not Path("/input").exists():
                continue
            missing_artifacts += 1
            _add_issue(errors, "MISSING_OUTPUT_ARTIFACT", f"Declared output artifact does not exist: {apath}")
        elif declared_sha:
            actual = _file_sha256(resolved)
            if actual.lower() != str(declared_sha).lower():
                _add_issue(
                    errors,
                    "SHA256_MISMATCH",
                    f"Output artifact sha256 mismatch for {apath}: declared={declared_sha}, actual={actual}.",
                )

    # Honesty gate
    status_val = str(result.get("status", "")).lower().strip()
    if status_val == "completed" and (missing_artifacts > 0 or errors):
        _add_issue(
            errors,
            "HONESTY_GATE_VIOLATION",
            "result.json declares status='completed' despite missing artifacts or blocking validation errors.",
        )

    status = "pass" if not errors else "fail"
    return {"gate": "verify-result", "status": status, "errors": errors, "warnings": warnings, "metrics": metrics}


def parse_args(argv: Optional[Sequence[str]] = None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        description="3-gate non-blocking audit CLI for S04 biological sample counts & error bars."
    )
    sub = parser.add_subparsers(dest="command", required=True)

    p1 = sub.add_parser("verify-stats", help="Gate 1: Raw CSV recomputation, anti-pseudoreplication & p-value parity.")
    p1.add_argument("--raw-csv", required=True, help="Raw CSV path.")
    p1.add_argument("--summary", required=True, help="summary_stats.json path.")
    p1.add_argument("--group-col", default=None)
    p1.add_argument("--value-col", default=None)
    p1.add_argument("--bio-id-col", default=None)
    p1.add_argument("--agg", choices=("mean", "median"), default=None)
    p1.add_argument("--tol", type=float, default=1e-2, help="Relative tolerance for statistic recomputation.")
    p1.add_argument("-o", "--output", default=None, help="Optional path to save audit JSON.")
    p1.add_argument("--strict", action="store_true", help="Exit 1 if errors is non-empty (default exits 0).")

    p2 = sub.add_parser("verify-figure", help="Gate 2: Error-bar disclosure, raw dots, y=0 bar baseline, SVG & PNG QA.")
    p2.add_argument("--spec", default=None, help="plot_spec.json path.")
    p2.add_argument("--svg", default=None, help="Editable SVG path.")
    p2.add_argument("--png", default=None, help=">=300 DPI PNG path.")
    p2.add_argument("-o", "--output", default=None, help="Optional path to save audit JSON.")
    p2.add_argument("--strict", action="store_true", help="Exit 1 if errors is non-empty (default exits 0).")

    p3 = sub.add_parser("verify-result", help="Gate 3: Native output_contract, provenance & honesty gate.")
    p3.add_argument("--result", required=True, help="result.json path.")
    p3.add_argument("--base-dir", default=None, help="Base directory for relative artifact paths.")
    p3.add_argument("--contract", default=None, help="Optional case.json / output_contract JSON path.")
    p3.add_argument("-o", "--output", default=None, help="Optional path to save audit JSON.")
    p3.add_argument("--strict", action="store_true", help="Exit 1 if errors is non-empty (default exits 0).")

    return parser.parse_args(argv)


def main(argv: Optional[Sequence[str]] = None) -> int:
    args = parse_args(argv)
    if args.command == "verify-stats":
        report = gate_verify_stats(args)
    elif args.command == "verify-figure":
        report = gate_verify_figure(args)
    elif args.command == "verify-result":
        report = gate_verify_result(args)
    else:
        raise ValueError(f"Unknown command: {args.command}")

    rendered = json.dumps(report, indent=2, ensure_ascii=False)
    if args.output:
        out_p = Path(args.output)
        out_p.parent.mkdir(parents=True, exist_ok=True)
        out_p.write_text(rendered + "\n", encoding="utf-8")
    print(rendered)

    if args.strict and report["errors"]:
        return 1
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
