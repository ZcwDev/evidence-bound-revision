#!/usr/bin/env python3
"""Zero-dependency scientific data visualization audit CLI (Python 3.9+ stdlib).

Subcommands:
  profile-data   Non-destructively profile CSV/TSV or SQLite tables and recommend
                 chart types, encodings, scale guards, and anti-patterns.
  verify-figure  Audit figure spec/manifest, raw-data numerical fidelity, scale &
                 encoding integrity, error-bar labeling, colorblind/grayscale
                 safety, publication export specs, and plotting script hygiene.
  verify-result  Contract-friendly audit of result.json honoring native
                 output_contract, /input & /app paths, plain-string or object
                 sources/uncertainties, optional sha256, and honest status.

By default, exits 0 with structured JSON containing `ok`, `errors`, `warnings`,
and diagnostic details (Meta-RSI Law 2). Pass `--strict` to exit 1 when hard
errors are detected.
"""

from __future__ import annotations

import argparse
import ast
import csv
import hashlib
import json
import math
import os
import re
import sqlite3
import statistics
import sys
from pathlib import Path
from typing import Any, Dict, List, Optional, Sequence, Tuple

MISSING_TOKENS = {
    "",
    "na",
    "n/a",
    "nan",
    "null",
    "none",
    "nd",
    "n.d.",
    "missing",
    "-",
    "--",
    ".",
    "?",
    "blq",
    "<lod",
    "below_lod",
    "not detected",
    "not_detected",
    "未检测",
    "缺失",
}
SENTINEL_NUMS = {-999.0, -9999.0, -99999.0, 99999.0, 999999.0}

BANNED_PALETTES = {
    "jet",
    "rainbow",
    "hsv",
    "gist_rainbow",
    "nipy_spectral",
    "spectral",
    "prism",
    "flag",
    "brg",
    "red-green",
    "red_green",
    "rg",
    "stoplight",
    "traffic_light",
}

APPROVED_PALETTES = {
    "okabe-ito",
    "okabe_ito",
    "okabeito",
    "viridis",
    "cividis",
    "plasma",
    "inferno",
    "magma",
    "batlow",
    "tol_bright",
    "tol_muted",
    "tol_high_contrast",
    "paul_tol",
    "colorblind",
    "rdbu",
    "puor",
    "brbg",
    "piyg",
    "prgn",
    "blues",
    "greens",
    "greys",
    "oranges",
    "purples",
    "ylgnbu",
    "ylorbr",
    "set2",
    "dark2",
    "paired",
    "tableau10",
    "tab10",
    "wong",
    "nature",
    "npg",
    "aaas",
    "lancet",
}

VALID_ERROR_BAR_TYPES = {
    "sd",
    "std",
    "standard deviation",
    "sem",
    "se",
    "standard error",
    "standard error of the mean",
    "ci",
    "95% ci",
    "90% ci",
    "99% ci",
    "confidence interval",
    "95% confidence interval",
    "iqr",
    "interquartile range",
    "mad",
    "range",
    "min-max",
    "bootstrap ci",
    "95% bootstrap ci",
}

VALID_STATUSES = {
    "completed",
    "complete",
    "ok",
    "success",
    "partial",
    "insufficient_evidence",
    "blocked",
    "failed",
    "error",
}

BLOCKING_SEVERITIES = {"blocking", "critical", "high", "fatal", "error"}

DATE_PATTERNS = [
    re.compile(r"^\d{4}-\d{2}-\d{2}(?:[T ]\d{2}:\d{2}(?::\d{2})?)?$"),
    re.compile(r"^\d{4}/\d{2}/\d{2}$"),
    re.compile(r"^\d{4}-\d{2}$"),
    re.compile(r"^(?:19|20)\d{2}$"),
]

CJK_RE = re.compile(r"[\u4e00-\u9fff]")
HEX_COLOR_RE = re.compile(r"^#?([0-9a-fA-F]{6})$")
HEX64_RE = re.compile(r"^[0-9a-fA-F]{64}$")

BAR_CHART_TYPES = {
    "bar",
    "barplot",
    "bar_chart",
    "column",
    "column_chart",
    "grouped_bar",
    "stacked_bar",
    "horizontal_bar",
    "hbar",
}
PIE_CHART_TYPES = {"pie", "pie_chart", "donut", "donut_chart", "3d_pie"}
DISTORTED_3D_TYPES = {"3d_bar", "3d_pie", "3d_column", "3d_line", "3d_area"}
VECTOR_FORMATS = {"pdf", "svg", "eps", "ps"}
RASTER_FORMATS = {"png", "tiff", "tif", "jpg", "jpeg", "webp", "bmp"}

MARKER_ALIASES = {
    "o": "circle",
    "circle": "circle",
    "s": "square",
    "square": "square",
    "^": "triangle_up",
    "triangle_up": "triangle_up",
    "v": "triangle_down",
    "triangle_down": "triangle_down",
    "<": "triangle_left",
    "triangle_left": "triangle_left",
    ">": "triangle_right",
    "triangle_right": "triangle_right",
    "d": "thin_diamond",
    "thin_diamond": "thin_diamond",
    "D": "diamond",
    "diamond": "diamond",
    "*": "star",
    "star": "star",
    "P": "plus_filled",
    "plus_filled": "plus_filled",
    "+": "plus",
    "plus": "plus",
    "X": "x_filled",
    "x_filled": "x_filled",
    "x": "x",
    "cross": "x",
    "h": "hexagon",
    "H": "hexagon",
    "hexagon": "hexagon",
    "p": "pentagon",
    "pentagon": "pentagon",
}

LINESTYLE_ALIASES = {
    "-": "solid",
    "solid": "solid",
    "--": "dashed",
    "dashed": "dashed",
    "-.": "dashdot",
    "dashdot": "dashdot",
    ":": "dotted",
    "dotted": "dotted",
}

LEGEND_ERROR_BAR_RE = re.compile(
    r"(?:\b(?:SD|SEM|SE|CI|IQR|MAD|standard deviation|standard error|confidence interval|min[-–—]max|range)\b|±|\+/-)",
    re.IGNORECASE,
)
LEGEND_WHISKER_RE = re.compile(
    r"(?:1\.5\s*[×x\*]?\s*IQR|\bwhiskers?\b|\bmin[-–—]max\b|\b\d+(?:st|nd|rd|th)?[-–—]\d+(?:st|nd|rd|th)?\s*(?:percentile|pct)|\bIQR\b)",
    re.IGNORECASE,
)
LOD_UNCERTAINTY_RE = re.compile(
    r"\b(?:lod|limit of detection|below[- ]?lod|blq|true[- ]?zero|zero[- ]?reading|zero[- ]?value|non[- ]?positive|below detection|0\.0)\b",
    re.IGNORECASE,
)
HARDCODED_STAT_ANNOTATION_RE = re.compile(
    r"(?:(?:±|\+/-)\s*\d|\b(?:mean|median|sd|sem|iqr|range|gap|jump|p|r2|r\^2|r²|h|u|t|f)\s*[:=]\s*[-+]?\d|\d+\.\d+\s*[-–—]\s*\d+\.\d+|\b\d+\.\d+\s*(?:s\^?-?1|s⁻¹|mpa|mg|ml|%|×))",
    re.IGNORECASE,
)
MACHINE_ABS_PATH_RE = re.compile(
    r"""['"]((?:/Users/|/home/|/var/folders/|/private/var/|[A-Za-z]:\\)[^'"]+)['"]"""
)
DATA_ABS_PATH_RE = re.compile(
    r"""['"](/[^'"]+\.(?:csv|tsv|json|sqlite|sqlite3|db|xlsx|parquet))['"]""",
    re.IGNORECASE,
)



def _xlsx_to_csv_text(path) -> str:
    """Read the first worksheet of a real .xlsx into CSV text with the stdlib only (shared strings
    resolved, inline numbers kept as written). Only used for .xlsx inputs; CSV/TSV paths are untouched."""
    import csv as _csv, io as _io, zipfile as _zipfile
    import xml.etree.ElementTree as _ET
    NS = "{http://schemas.openxmlformats.org/spreadsheetml/2006/main}"
    with _zipfile.ZipFile(path) as zf:
        shared = []
        if "xl/sharedStrings.xml" in zf.namelist():
            root = _ET.fromstring(zf.read("xl/sharedStrings.xml"))
            for si in root.iter(NS + "si"):
                shared.append("".join(t.text or "" for t in si.iter(NS + "t")))
        sheet = next((n for n in sorted(zf.namelist()) if re.match(r"xl/worksheets/sheet1\.xml$", n)), None) or next(n for n in sorted(zf.namelist()) if n.startswith("xl/worksheets/sheet"))
        root = _ET.fromstring(zf.read(sheet))
    buf = _io.StringIO(); w = _csv.writer(buf, lineterminator="\n")
    for row in root.iter(NS + "row"):
        cells = []
        for c in row.iter(NS + "c"):
            t = c.get("t"); v = c.find(NS + "v")
            if t == "s" and v is not None:
                cells.append(shared[int(v.text)])
            elif t == "inlineStr":
                cells.append("".join(x.text or "" for x in c.iter(NS + "t")))
            else:
                cells.append(v.text if v is not None and v.text is not None else "")
        w.writerow(cells)
    return buf.getvalue()

def _norm_marker(m: Any) -> str:
    s = str(m).strip()
    if s in MARKER_ALIASES:
        return MARKER_ALIASES[s]
    return MARKER_ALIASES.get(s.lower(), s.lower())


def _norm_linestyle(ls: Any) -> str:
    s = str(ls).strip().lower()
    return LINESTYLE_ALIASES.get(s, s)


def sha256_file(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as fh:
        for chunk in iter(lambda: fh.read(65536), b""):
            h.update(chunk)
    return h.hexdigest()


def is_missing(val: Any) -> bool:
    if val is None:
        return True
    s = str(val).strip()
    if s.lower() in MISSING_TOKENS:
        return True
    try:
        f = float(s)
        if math.isnan(f) or math.isinf(f) or f in SENTINEL_NUMS:
            return True
    except (ValueError, TypeError):
        pass
    return False


def try_float(val: Any) -> Optional[float]:
    if is_missing(val):
        return None
    try:
        f = float(str(val).strip())
        if math.isnan(f) or math.isinf(f):
            return None
        return f
    except (ValueError, TypeError):
        return None


def looks_like_date(val: str) -> bool:
    s = val.strip()
    return any(p.match(s) for p in DATE_PATTERNS)


def detect_delimiter(sample: str) -> str:
    if "\t" in sample and sample.count("\t") >= sample.count(","):
        return "\t"
    try:
        dialect = csv.Sniffer().sniff(sample, delimiters=",;\t|")
        return dialect.delimiter
    except csv.Error:
        return ","


def load_tabular_data(
    csv_path: Optional[str] = None,
    sqlite_path: Optional[str] = None,
    table_name: Optional[str] = None,
) -> Tuple[List[str], List[Dict[str, Any]], Dict[str, Any]]:
    """Load rows from CSV/TSV or SQLite table non-destructively."""
    meta: Dict[str, Any] = {}
    if csv_path:
        p = Path(csv_path)
        if not p.exists():
            raise FileNotFoundError(f"CSV file not found: {csv_path}")
        raw_bytes = p.read_bytes()
        meta["source_type"] = "xlsx" if p.suffix.lower() == ".xlsx" else "csv"
        if p.suffix.lower() == ".xlsx":
            raw_bytes = _xlsx_to_csv_text(p).encode("utf-8")
        meta["path"] = str(p)
        meta["sha256"] = hashlib.sha256(raw_bytes).hexdigest()
        meta["has_bom"] = raw_bytes.startswith(b"\xef\xbb\xbf")
        try:
            text = raw_bytes.decode("utf-8-sig")
            meta["encoding"] = "utf-8"
        except UnicodeDecodeError:
            text = raw_bytes.decode("latin-1")
            meta["encoding"] = "latin-1"
        lines = text.splitlines()
        sample = "\n".join(lines[:10])
        delim = detect_delimiter(sample)
        meta["delimiter"] = delim
        reader = csv.DictReader(lines, delimiter=delim)
        headers = list(reader.fieldnames or [])
        rows: List[Dict[str, Any]] = []
        ragged_rows = 0
        for r in reader:
            if None in r or any(v is None for v in r.values()):
                ragged_rows += 1
            clean_r = {k: ("" if v is None else v) for k, v in r.items() if k is not None}
            rows.append(clean_r)
        meta["ragged_rows"] = ragged_rows
        return headers, rows, meta

    if sqlite_path:
        p = Path(sqlite_path)
        if not p.exists():
            raise FileNotFoundError(f"SQLite file not found: {sqlite_path}")
        meta["source_type"] = "sqlite"
        meta["path"] = str(p)
        meta["sha256"] = sha256_file(p)
        conn = sqlite3.connect(f"file:{p.resolve()}?mode=ro", uri=True)
        try:
            cur = conn.cursor()
            tables = [
                r[0]
                for r in cur.execute(
                    "SELECT name FROM sqlite_master WHERE type='table' AND name NOT LIKE 'sqlite_%' ORDER BY name"
                ).fetchall()
            ]
            meta["available_tables"] = tables
            if not tables:
                raise ValueError("SQLite database contains no user tables.")
            target = table_name or tables[0]
            if target not in tables:
                raise ValueError(f"Table '{target}' not found in SQLite DB. Available: {tables}")
            meta["table"] = target
            safe_table = target.replace('"', '""')
            cur.execute(f'SELECT * FROM "{safe_table}"')
            headers = [desc[0] for desc in (cur.description or [])]
            fetched = cur.fetchall()
            rows = [dict(zip(headers, row)) for row in fetched]
            return headers, rows, meta
        finally:
            conn.close()

    raise ValueError("Must specify either --csv or --sqlite.")


def percentile(sorted_vals: Sequence[float], q: float) -> float:
    n = len(sorted_vals)
    if n == 0:
        return float("nan")
    if n == 1:
        return float(sorted_vals[0])
    pos = (n - 1) * q
    lo = int(math.floor(pos))
    hi = int(math.ceil(pos))
    if lo == hi:
        return float(sorted_vals[lo])
    return float(sorted_vals[lo] + (sorted_vals[hi] - sorted_vals[lo]) * (pos - lo))


def compute_stats(vals: Sequence[float]) -> Dict[str, Any]:
    n = len(vals)
    if n == 0:
        return {
            "n": 0,
            "mean": None,
            "median": None,
            "sd": None,
            "sem": None,
            "ci95_half": None,
            "min": None,
            "max": None,
            "q25": None,
            "q75": None,
            "iqr": None,
            "tukey_outliers": 0,
            "zero_count": 0,
            "negative_count": 0,
            "non_positive_count": 0,
        }
    sv = sorted(vals)
    mean_v = statistics.fmean(sv)
    med_v = statistics.median(sv)
    sd_v = statistics.stdev(sv) if n >= 2 else None
    sem_v = (sd_v / math.sqrt(n)) if sd_v is not None else None
    # Normal-approx or conservative t-approx for quick audit parity; use t_crit for small n
    t_crit = _t_crit_95(n - 1) if n >= 2 else None
    ci95_half = (t_crit * sem_v) if (t_crit is not None and sem_v is not None) else None
    q25 = percentile(sv, 0.25)
    q75 = percentile(sv, 0.75)
    iqr = q75 - q25
    lo_fence = q25 - 1.5 * iqr
    hi_fence = q75 + 1.5 * iqr
    outliers = sum(1 for v in sv if v < lo_fence or v > hi_fence)
    zero_cnt = sum(1 for v in sv if v == 0.0)
    neg_cnt = sum(1 for v in sv if v < 0.0)
    non_pos = zero_cnt + neg_cnt
    return {
        "n": n,
        "mean": round(mean_v, 6),
        "median": round(med_v, 6),
        "sd": round(sd_v, 6) if sd_v is not None else None,
        "sem": round(sem_v, 6) if sem_v is not None else None,
        "ci95_half": round(ci95_half, 6) if ci95_half is not None else None,
        "min": round(sv[0], 6),
        "max": round(sv[-1], 6),
        "q25": round(q25, 6),
        "q75": round(q75, 6),
        "iqr": round(iqr, 6),
        "tukey_outliers": outliers,
        "zero_count": zero_cnt,
        "negative_count": neg_cnt,
        "non_positive_count": non_pos,
    }


def _t_crit_95(df: int) -> float:
    table = {
        1: 12.7062, 2: 4.3027, 3: 3.1824, 4: 2.7764, 5: 2.5706,
        6: 2.4469, 7: 2.3646, 8: 2.3060, 9: 2.2622, 10: 2.2281,
        11: 2.2010, 12: 2.1788, 13: 2.1604, 14: 2.1448, 15: 2.1314,
        16: 2.1199, 17: 2.1098, 18: 2.1009, 19: 2.0930, 20: 2.0860,
        25: 2.0595, 30: 2.0423, 40: 2.0211, 60: 2.0003, 120: 1.9799,
    }
    if df <= 0:
        return 1.95996
    if df in table:
        return table[df]
    if df > 120:
        return 1.95996
    keys = sorted(table.keys())
    for i in range(len(keys) - 1):
        if keys[i] < df < keys[i + 1]:
            lo, hi = keys[i], keys[i + 1]
            frac = (df - lo) / (hi - lo)
            return table[lo] + frac * (table[hi] - table[lo])
    return 1.95996


def recommend_charts(
    col_profiles: Dict[str, Dict[str, Any]],
    n_rows: int,
    goal: Optional[str] = None,
) -> Dict[str, Any]:
    num_cols = [c for c, p in col_profiles.items() if p["inferred_type"] == "continuous"]
    cat_cols = [c for c, p in col_profiles.items() if p["inferred_type"] == "categorical"]
    dt_cols = [c for c, p in col_profiles.items() if p["inferred_type"] == "datetime"]

    recommended: List[Dict[str, str]] = []
    avoid: List[Dict[str, str]] = []
    encoding_notes: List[str] = []

    g = (goal or "auto").lower().strip()
    if g in ("auto", "distribution") and num_cols:
        if n_rows <= 50:
            recommended.append({
                "chart": "strip_or_swarm_with_boxplot",
                "reason": f"Small/moderate sample (n={n_rows}); show individual data points alongside median/IQR rather than hiding distribution in a bar.",
            })
            avoid.append({
                "chart": "bar_chart_for_distribution",
                "reason": "Dynamite/bar plots conceal skewness, bimodality, and outliers.",
            })
        else:
            recommended.append({
                "chart": "violin_or_boxplot_with_jitter",
                "reason": f"n={n_rows} supports full density/quartile summary plus jittered/alpha points.",
            })

    if g in ("auto", "comparison") and num_cols and cat_cols:
        max_card = max(col_profiles[c]["n_unique"] for c in cat_cols)
        if max_card > 8:
            recommended.append({
                "chart": "faceted_dot_or_lollipop_plot",
                "reason": f"High category count ({max_card} > 8); use ranked horizontal dot/lollipop or small multiples instead of crowded color legends.",
            })
            encoding_notes.append(f"Category cardinality={max_card} exceeds 8: facet or rank horizontally.")
        else:
            recommended.append({
                "chart": "grouped_box_violin_or_dot_with_ci",
                "reason": "Compares continuous outcome across categorical groups with explicit uncertainty (SD/SEM/95% CI).",
            })
        avoid.append({
            "chart": "pie_chart",
            "reason": "Human angle/area perception is inferior to aligned position/length for group comparisons.",
        })

    if g in ("auto", "correlation") and len(num_cols) >= 2:
        if n_rows > 200:
            recommended.append({
                "chart": "scatter_with_alpha_or_hexbin_2d_density",
                "reason": f"n={n_rows} > 200 risks overplotting; use alpha<=0.4, hexbin, or 2D KDE contours plus regression/CI band.",
            })
            encoding_notes.append(f"n={n_rows} > 200: guard against overplotting with alpha/hexbin.")
        else:
            recommended.append({
                "chart": "scatter_with_regression_and_ci",
                "reason": "Two or more continuous variables; encode via aligned x/y position and annotate r/R^2 and p-value.",
            })

    if g in ("auto", "trend") and dt_cols and num_cols:
        recommended.append({
            "chart": "line_plot_with_uncertainty_band",
            "reason": "Ordered temporal axis detected; connect sequential observations with lines and shaded CI/SD ribbon.",
        })
        avoid.append({
            "chart": "grouped_bar_for_time_series",
            "reason": "Grouped bars fragment temporal continuity and waste ink on long series.",
        })

    if g == "composition":
        recommended.append({
            "chart": "100pct_stacked_bar_or_marimekko",
            "reason": "Composition across groups is easier to compare via aligned lengths than pie slices.",
        })
        avoid.append({
            "chart": "pie_chart_gt_5_slices",
            "reason": "Pie charts fail beyond 3-5 slices or when comparing across multiple conditions.",
        })

    for c in num_cols:
        st = col_profiles[c]["stats"]
        if st["non_positive_count"] > 0:
            encoding_notes.append(
                f"Column '{c}' has {st['non_positive_count']} value(s) <= 0: do NOT apply raw log scale without explicit shift or symlog justification."
            )
        if st["min"] is not None and st["max"] is not None and st["min"] > 0 and st["max"] / st["min"] >= 100:
            encoding_notes.append(
                f"Column '{c}' spans >=2 orders of magnitude ({st['min']} to {st['max']}): consider log10 scale with explicit log tick labels."
            )

    return {
        "goal": g,
        "recommended_charts": recommended,
        "avoid_charts": avoid,
        "encoding_notes": encoding_notes,
        "recommended_palettes": {
            "categorical": "Okabe-Ito (#E69F00, #56B4E9, #009E73, #F0E442, #0072B2, #D55E00, #CC79A7, #000000)",
            "sequential": "Viridis or Cividis (perceptually uniform, grayscale-monotonic)",
            "diverging": "ColorBrewer RdBu or PuOr (centered at meaningful zero/reference)",
        },
    }


def cmd_profile_data(args: argparse.Namespace) -> Tuple[Dict[str, Any], int]:
    errors: List[Dict[str, Any]] = []
    warnings: List[Dict[str, Any]] = []

    try:
        headers, rows, meta = load_tabular_data(args.csv, args.sqlite, args.table)
    except Exception as exc:
        out = {
            "command": "profile-data",
            "ok": False,
            "errors": [{"code": "DATA_LOAD_ERROR", "message": str(exc)}],
            "warnings": [],
        }
        return out, (1 if args.strict else 0)

    n_rows = len(rows)
    if n_rows == 0:
        errors.append({"code": "EMPTY_DATASET", "message": "Dataset contains 0 data rows."})
    if meta.get("ragged_rows", 0) > 0:
        warnings.append({
            "code": "RAGGED_ROWS",
            "message": f"Detected {meta['ragged_rows']} ragged row(s) with mismatched column count.",
        })

    # Exact duplicate row detection
    row_sigs = [tuple(str(r.get(h, "")) for h in headers) for r in rows]
    n_exact_dups = len(row_sigs) - len(set(row_sigs))
    if n_exact_dups > 0:
        warnings.append({
            "code": "DUPLICATE_ROWS",
            "message": f"Detected {n_exact_dups} exact duplicate row(s); confirm deduplication policy before plotting.",
        })

    has_cjk_headers = any(CJK_RE.search(h) for h in headers)
    col_profiles: Dict[str, Dict[str, Any]] = {}
    has_cjk_values = False

    for h in headers:
        raw_vals = [r.get(h, "") for r in rows]
        n_missing = sum(1 for v in raw_vals if is_missing(v))
        non_missing = [v for v in raw_vals if not is_missing(v)]
        str_non_missing = [str(v).strip() for v in non_missing]
        if any(CJK_RE.search(s) for s in str_non_missing):
            has_cjk_values = True

        floats = [try_float(v) for v in non_missing]
        valid_floats = [f for f in floats if f is not None]
        n_valid_num = len(valid_floats)
        n_non_missing = len(non_missing)
        unique_strs = sorted(set(str_non_missing))
        n_unique = len(unique_strs)

        date_matches = sum(1 for s in str_non_missing if looks_like_date(s))
        if n_non_missing > 0 and date_matches / n_non_missing >= 0.85 and not (
            n_valid_num == n_non_missing and all(len(s) != 4 for s in str_non_missing)
        ):
            inferred = "datetime"
        elif n_non_missing > 0 and n_valid_num / n_non_missing >= 0.85:
            inferred = "continuous"
        elif n_unique <= max(20, int(0.3 * max(1, n_non_missing))):
            inferred = "categorical"
        else:
            inferred = "text_or_id"

        # Mixed type warning
        if inferred == "continuous" and n_valid_num < n_non_missing:
            warnings.append({
                "code": "MIXED_COLUMN_TYPES",
                "column": h,
                "message": f"Column '{h}' has {n_non_missing - n_valid_num} non-numeric token(s) among numeric values.",
            })

        col_info: Dict[str, Any] = {
            "inferred_type": inferred,
            "n_total": n_rows,
            "n_missing": n_missing,
            "n_valid": n_valid_num if inferred == "continuous" else n_non_missing,
            "n_unique": n_unique,
            "stats": compute_stats(valid_floats) if inferred == "continuous" else None,
            "sample_values": unique_strs[:6],
        }
        col_profiles[h] = col_info
        if inferred == "continuous" and col_info["stats"]:
            st = col_info["stats"]
            if st["non_positive_count"] > 0 and st["max"] is not None and st["max"] > 0:
                warnings.append({
                    "code": "ZERO_OR_BELOW_LOD_DETECTED",
                    "column": h,
                    "zero_count": st["zero_count"],
                    "negative_count": st["negative_count"],
                    "non_positive_count": st["non_positive_count"],
                    "message": (
                        f"Column '{h}' has {st['non_positive_count']} reading(s) <= 0 "
                        f"(zero={st['zero_count']}, negative={st['negative_count']}) alongside positive values: "
                        "keep on a linear scale (never silently drop on log scale) and document potential below-LOD / true-zero caveat in result.json uncertainties."
                    ),
                })

    if has_cjk_headers or has_cjk_values:
        warnings.append({
            "code": "CJK_TEXT_DETECTED",
            "message": "Chinese/CJK characters detected in headers or values; configure CJK font fallback and axes.unicode_minus=False to avoid mojibake.",
        })

    # Optional grouped stats summary
    group_summary: Dict[str, Any] = {}
    if args.group and args.group in headers:
        num_cols = [c for c, p in col_profiles.items() if p["inferred_type"] == "continuous"]
        grouped: Dict[str, List[Dict[str, Any]]] = {}
        for r in rows:
            gval = str(r.get(args.group, "")).strip() or "<MISSING>"
            grouped.setdefault(gval, []).append(r)
        for gval, grows in sorted(grouped.items()):
            group_summary[gval] = {"n_rows": len(grows)}
            for nc in num_cols:
                vals = [f for f in (try_float(r.get(nc)) for r in grows) if f is not None]
                group_summary[gval][nc] = compute_stats(vals)

    recs = recommend_charts(col_profiles, n_rows, args.goal)

    out = {
        "command": "profile-data",
        "ok": len(errors) == 0,
        "source": meta,
        "n_rows": n_rows,
        "n_columns": len(headers),
        "headers": headers,
        "n_exact_duplicates": n_exact_dups,
        "cjk_detected": has_cjk_headers or has_cjk_values,
        "columns": col_profiles,
        "group_summary": group_summary if group_summary else None,
        "recommendations": recs,
        "errors": errors,
        "warnings": warnings,
    }
    return out, (1 if (args.strict and errors) else 0)


def _is_red_green_pair(colors: Sequence[str]) -> bool:
    """Detect naive red+green pairs without safe separation."""
    has_pure_red = False
    has_pure_green = False
    for c in colors:
        s = str(c).strip().lower()
        if s in {"red", "r", "crimson", "darkred"}:
            has_pure_red = True
        elif s in {"green", "g", "lime", "darkgreen", "forestgreen"}:
            has_pure_green = True
        else:
            m = HEX_COLOR_RE.match(s)
            if m:
                hx = m.group(1)
                r, g, b = int(hx[0:2], 16), int(hx[2:4], 16), int(hx[4:6], 16)
                if r >= 180 and g <= 70 and b <= 70:
                    has_pure_red = True
                if g >= 160 and r <= 70 and b <= 70:
                    has_pure_green = True
    return has_pure_red and has_pure_green


def _resolve_artifact_path(raw_path: str, base_dirs: Sequence[Path]) -> Optional[Path]:
    p = Path(raw_path)
    if p.is_absolute():
        return p if p.exists() else None
    for bd in base_dirs:
        cand = bd / p
        if cand.exists():
            return cand
    return p if p.exists() else None


def _audit_plotting_script(
    script_path: Path,
    errors: List[Dict[str, Any]],
    warnings: List[Dict[str, Any]],
    expect_cjk: bool = False,
) -> Dict[str, Any]:
    if not script_path.exists():
        errors.append({"code": "SCRIPT_NOT_FOUND", "message": f"Plotting script not found: {script_path}"})
        return {"exists": False}
    text = script_path.read_text(encoding="utf-8", errors="replace")
    info: Dict[str, Any] = {
        "exists": True,
        "path": str(script_path),
        "sha256": sha256_file(script_path),
        "lines": len(text.splitlines()),
    }
    # Check banned colormaps in script
    banned_cmap_re = re.compile(
        r"""cmap\s*=\s*['"](jet|rainbow|hsv|gist_rainbow|nipy_spectral|spectral)['"]""",
        re.IGNORECASE,
    )
    m = banned_cmap_re.search(text)
    if m:
        errors.append({
            "code": "SCRIPT_BANNED_COLORMAP",
            "message": f"Plotting script uses non-colorblind-safe/perceptually distorted colormap '{m.group(1)}'.",
        })
    # Check low DPI in savefig
    dpi_matches = re.findall(r"dpi\s*=\s*(\d+)", text)
    for d_str in dpi_matches:
        d_val = int(d_str)
        if d_val < 300:
            errors.append({
                "code": "SCRIPT_LOW_DPI",
                "message": f"Plotting script exports with dpi={d_val} (< 300 dpi publication threshold).",
            })
    # Check PDF font embedding
    if ".pdf" in text.lower() and "fonttype" not in text:
        warnings.append({
            "code": "PDF_FONTTYPE_NOT_SET",
            "message": "Script saves PDF without setting rcParams['pdf.fonttype'] = 42 (TrueType embedding).",
        })
    # Check CJK handling
    if (expect_cjk or CJK_RE.search(text)) and "unicode_minus" not in text:
        warnings.append({
            "code": "CJK_UNICODE_MINUS_MISSING",
            "message": "CJK text present in figure/script without rcParams['axes.unicode_minus'] = False.",
        })
    # Check deterministic seed if randomness/jitter is used
    if re.search(r"\b(random|jitter|normal|uniform|choice|bootstrap)\b", text) and not re.search(
        r"\b(seed|default_rng|RandomState)\b", text
    ):
        warnings.append({
            "code": "MISSING_RANDOM_SEED",
            "message": "Script uses stochastic/jitter operations without an explicit fixed random seed.",
        })

    # Upgrade 3a: Portable CLI & hardcoded absolute input path audit
    has_cli_args = bool(re.search(r"\b(argparse|ArgumentParser|add_argument|sys\.argv|click|typer)\b", text))
    loads_data = bool(re.search(r"\b(read_csv|read_table|read_excel|DictReader|csv\.reader|sqlite3\.connect|json\.load)\b", text))
    seen_abs_paths: set[str] = set()
    for m_path in MACHINE_ABS_PATH_RE.findall(text):
        if m_path not in seen_abs_paths:
            seen_abs_paths.add(m_path)
            errors.append({
                "code": "SCRIPT_HARDCODED_ABS_PATH",
                "path": m_path,
                "message": f"Plotting script hardcodes non-portable machine path '{m_path}'; accept --input or relative paths.",
            })
    if not has_cli_args:
        for d_path in DATA_ABS_PATH_RE.findall(text):
            if d_path not in seen_abs_paths:
                seen_abs_paths.add(d_path)
                errors.append({
                    "code": "SCRIPT_HARDCODED_ABS_PATH",
                    "path": d_path,
                    "message": f"Plotting script hardcodes absolute data path '{d_path}' without CLI argument support (--input / argparse).",
                })
        if loads_data:
            warnings.append({
                "code": "SCRIPT_NO_CLI_INPUT_ARG",
                "message": "Plotting script loads data without portable CLI argument parsing (e.g., argparse --input).",
            })

    # Upgrade 3b: Zero-hardcode dynamic numeric annotation audit (AST-based)
    hardcoded_annotations: List[Dict[str, Any]] = []
    try:
        tree = ast.parse(text)
    except SyntaxError:
        tree = None
    if tree is not None:
        for node in ast.walk(tree):
            if not isinstance(node, ast.Call):
                continue
            func = node.func
            fname = func.attr if isinstance(func, ast.Attribute) else (func.id if isinstance(func, ast.Name) else "")
            if fname not in {"text", "annotate", "figtext", "suptitle"}:
                continue
            text_arg: Optional[ast.AST] = None
            if fname == "annotate":
                if node.args:
                    text_arg = node.args[0]
                else:
                    for kw in node.keywords:
                        if kw.arg == "text":
                            text_arg = kw.value
                            break
            elif fname in {"text", "figtext"}:
                if len(node.args) >= 3:
                    text_arg = node.args[2]
                else:
                    for kw in node.keywords:
                        if kw.arg == "s":
                            text_arg = kw.value
                            break
            elif fname == "suptitle":
                if node.args:
                    text_arg = node.args[0]
                else:
                    for kw in node.keywords:
                        if kw.arg == "t":
                            text_arg = kw.value
                            break
            if isinstance(text_arg, ast.Constant) and isinstance(text_arg.value, str):
                if HARDCODED_STAT_ANNOTATION_RE.search(text_arg.value):
                    snippet = text_arg.value.replace("\n", " ")[:100]
                    hardcoded_annotations.append({"line": node.lineno, "call": fname, "text": snippet})
                    errors.append({
                        "code": "SCRIPT_HARDCODED_ANNOTATION",
                        "line": node.lineno,
                        "call": fname,
                        "message": f"Line {node.lineno} ({fname}): hardcoded numeric annotation {snippet!r}; compute annotations dynamically from raw data.",
                    })
    info["has_cli_args"] = has_cli_args
    info["hardcoded_annotations"] = hardcoded_annotations
    return info


def cmd_verify_figure(args: argparse.Namespace) -> Tuple[Dict[str, Any], int]:
    errors: List[Dict[str, Any]] = []
    warnings: List[Dict[str, Any]] = []

    spec_path = Path(args.spec)
    if not spec_path.exists():
        out = {
            "command": "verify-figure",
            "ok": False,
            "errors": [{"code": "SPEC_NOT_FOUND", "message": f"Figure spec not found: {args.spec}"}],
            "warnings": [],
        }
        return out, (1 if args.strict else 0)

    try:
        spec = json.loads(_read_text_any(spec_path))
    except Exception as exc:
        out = {
            "command": "verify-figure",
            "ok": False,
            "errors": [{"code": "SPEC_INVALID_JSON", "message": f"Failed to parse spec JSON: {exc}"}],
            "warnings": [],
        }
        return out, (1 if args.strict else 0)

    # Support either a single figure spec dict or {"figures": [...]}
    figures = spec.get("figures") if isinstance(spec.get("figures"), list) else [spec]

    # Optional raw data load for numerical fidelity audit
    raw_headers: List[str] = []
    raw_rows: List[Dict[str, Any]] = []
    raw_meta: Dict[str, Any] = {}
    if args.csv or args.sqlite:
        try:
            raw_headers, raw_rows, raw_meta = load_tabular_data(args.csv, args.sqlite, args.table)
        except Exception as exc:
            errors.append({"code": "DATA_LOAD_ERROR", "message": str(exc)})

    base_dirs = [spec_path.parent, Path.cwd()]
    if args.base_dir:
        base_dirs.insert(0, Path(args.base_dir))

    checked_figures: List[Dict[str, Any]] = []

    for idx, fig in enumerate(figures):
        if not isinstance(fig, dict):
            errors.append({"code": "INVALID_FIGURE_ENTRY", "message": f"Figure entry #{idx} is not a JSON object."})
            continue

        fid = str(fig.get("figure_id") or fig.get("id") or f"fig_{idx + 1}")
        chart_type = str(fig.get("chart_type") or "").strip().lower()
        goal = str(fig.get("goal") or fig.get("analysis_goal") or "").strip().lower()
        caption = str(fig.get("caption") or "").strip()

        if not chart_type:
            errors.append({"code": "MISSING_CHART_TYPE", "figure_id": fid, "message": "Missing chart_type."})

        # 1. Distorted 3D charts
        if chart_type in DISTORTED_3D_TYPES:
            errors.append({
                "code": "DISTORTED_3D_CHART",
                "figure_id": fid,
                "message": f"Chart type '{chart_type}' introduces 3D perspective distortion; use a 2D representation.",
            })

        # 2. Pie chart misuse
        if chart_type in PIE_CHART_TYPES:
            n_cats = fig.get("n_categories")
            if n_cats is None and isinstance(fig.get("categories"), list):
                n_cats = len(fig["categories"])
            if goal in {"comparison", "trend", "correlation", "distribution"}:
                errors.append({
                    "code": "PIE_CHART_MISUSE",
                    "figure_id": fid,
                    "message": f"Pie/donut chart is inappropriate for '{goal}' tasks; use aligned bar/dot/line encodings.",
                })
            elif isinstance(n_cats, int) and n_cats > 5:
                errors.append({
                    "code": "PIE_TOO_MANY_SLICES",
                    "figure_id": fid,
                    "message": f"Pie/donut chart has {n_cats} slices (> 5); switch to horizontal bar or lollipop chart.",
                })
            if fig.get("has_negative_values"):
                errors.append({
                    "code": "PIE_NEGATIVE_VALUES",
                    "figure_id": fid,
                    "message": "Pie/donut chart cannot represent negative values.",
                })

        # 3. Grouped bar misuse on continuous time series
        if chart_type in {"grouped_bar", "bar", "column"} and (
            goal == "trend" or fig.get("x_type") in {"time", "datetime", "time_series"}
        ):
            n_tp = fig.get("n_timepoints") or fig.get("n_categories") or 0
            if isinstance(n_tp, int) and n_tp >= 5:
                errors.append({
                    "code": "BAR_FOR_TIME_SERIES",
                    "figure_id": fid,
                    "message": f"Grouped/bar chart used for continuous time series ({n_tp} timepoints); use a line plot.",
                })

        # 4. Axes, units, zero baseline, log-scale <= 0 trap, dual-axis
        axes = fig.get("axes") if isinstance(fig.get("axes"), dict) else {}
        x_axis = axes.get("x") if isinstance(axes.get("x"), dict) else {}
        y_axis = axes.get("y") if isinstance(axes.get("y"), dict) else {}

        for axis_name, ax in (("x", x_axis), ("y", y_axis)):
            label = str(ax.get("label") or "").strip()
            scale = str(ax.get("scale") or "linear").strip().lower()
            ax_type = str(ax.get("type") or "").strip().lower()
            unit = ax.get("unit")
            lim = ax.get("limits") or ax.get("range")
            data_min = ax.get("data_min")

            if not label:
                errors.append({
                    "code": "MISSING_AXIS_LABEL",
                    "figure_id": fid,
                    "axis": axis_name,
                    "message": f"Missing {axis_name}-axis label.",
                })
            # Quantitative axis must have explicit unit (or explicit dimensionless/count/ratio/index)
            if ax_type in {"continuous", "quantitative", "numeric"}:
                has_unit_in_label = bool(re.search(r"\([^)]+\)|\[[^\]]+\]", label))
                if (unit is None or str(unit).strip() == "") and not has_unit_in_label:
                    errors.append({
                        "code": "MISSING_AXIS_UNIT",
                        "figure_id": fid,
                        "axis": axis_name,
                        "message": f"Quantitative {axis_name}-axis '{label}' lacks explicit unit (set 'unit' or include '(unit)'/'(dimensionless)' in label).",
                    })

            # Log-scale <= 0 trap
            if scale in {"log", "log10", "log2", "ln"}:
                shifted = bool(ax.get("log_shift")) or bool(re.search(r"\+\s*\d", label))
                min_check = None
                if isinstance(data_min, (int, float)):
                    min_check = float(data_min)
                elif isinstance(lim, (list, tuple)) and len(lim) == 2 and isinstance(lim[0], (int, float)):
                    min_check = float(lim[0])
                if min_check is not None and min_check <= 0.0 and not shifted:
                    errors.append({
                        "code": "LOG_SCALE_NON_POSITIVE",
                        "figure_id": fid,
                        "axis": axis_name,
                        "message": f"Log-scale {axis_name}-axis has minimum value {min_check} <= 0 without documented shift or symlog.",
                    })

        # Truncated baseline on bar charts
        if chart_type in BAR_CHART_TYPES:
            val_axis = x_axis if chart_type in {"horizontal_bar", "hbar"} else y_axis
            baseline = val_axis.get("baseline")
            lim = val_axis.get("limits") or val_axis.get("range")
            if baseline is not None and float(baseline) != 0.0:
                errors.append({
                    "code": "TRUNCATED_BAR_BASELINE",
                    "figure_id": fid,
                    "message": f"Bar chart has non-zero baseline ({baseline}); bar lengths must start at 0.",
                })
            elif isinstance(lim, (list, tuple)) and len(lim) == 2 and all(isinstance(v, (int, float)) for v in lim):
                if lim[0] > 0 or lim[1] < 0:
                    errors.append({
                        "code": "TRUNCATED_BAR_BASELINE",
                        "figure_id": fid,
                        "message": f"Bar chart axis limits {list(lim)} exclude zero, distorting bar length ratios.",
                    })

        # Dual y-axis warning
        if axes.get("y2") or fig.get("dual_axis"):
            warnings.append({
                "code": "DUAL_AXIS_CAUTION",
                "figure_id": fid,
                "message": "Dual y-axis detected; verify scales cannot be misread or prefer small multiples/faceting.",
            })

        # 5. Error bar explicit definition check
        eb = fig.get("error_bars")
        has_eb = False
        eb_type = ""
        if isinstance(eb, bool):
            has_eb = eb
            eb_type = str(fig.get("error_bar_type") or "").strip()
        elif isinstance(eb, dict):
            has_eb = bool(eb.get("present", True))
            eb_type = str(eb.get("type") or eb.get("definition") or "").strip()
        elif isinstance(eb, str) and eb.strip():
            has_eb = True
            eb_type = eb.strip()

        if has_eb:
            if not eb_type or eb_type.lower() not in VALID_ERROR_BAR_TYPES:
                errors.append({
                    "code": "UNLABELED_ERROR_BARS",
                    "figure_id": fid,
                    "message": f"Error bars are present without a recognized explicit definition (SD, SEM, 95% CI, IQR); got '{eb_type}'.",
                })
            elif caption and not re.search(r"\b(SD|SEM|SE|CI|IQR|MAD|standard deviation|standard error|confidence interval)\b", caption, re.IGNORECASE):
                warnings.append({
                    "code": "ERROR_BAR_NOT_IN_CAPTION",
                    "figure_id": fid,
                    "message": f"Error bar type '{eb_type}' is declared in spec but not stated in figure caption.",
                })

        # 5b. In-figure legend self-containment check (Upgrade 1a)
        legend_obj = fig.get("legend")
        if legend_obj is None:
            legend_obj = fig.get("legend_entries")
        is_boxplot = "box" in chart_type
        if legend_obj is not None:
            legend_parts: List[str] = []
            if isinstance(legend_obj, list):
                legend_parts = [str(x) for x in legend_obj]
            elif isinstance(legend_obj, str):
                legend_parts = [legend_obj]
            elif isinstance(legend_obj, dict):
                for k_leg in ("entries", "items", "labels"):
                    v_leg = legend_obj.get(k_leg)
                    if isinstance(v_leg, list):
                        legend_parts.extend(str(x) for x in v_leg)
                for k_leg in ("whisker_definition", "error_bar_definition", "summary_definition", "text", "title"):
                    v_leg = legend_obj.get(k_leg)
                    if isinstance(v_leg, str) and v_leg.strip():
                        legend_parts.append(v_leg.strip())
            legend_text = " | ".join(legend_parts)
            if has_eb:
                eb_def_explicit_false = isinstance(legend_obj, dict) and legend_obj.get("defines_error_bars") is False
                eb_def_explicit_true = isinstance(legend_obj, dict) and legend_obj.get("defines_error_bars") is True
                if eb_def_explicit_false or (not eb_def_explicit_true and not LEGEND_ERROR_BAR_RE.search(legend_text)):
                    errors.append({
                        "code": "LEGEND_MISSING_ERROR_BAR_DEF",
                        "figure_id": fid,
                        "message": f"In-figure legend must explicitly define error bars/summary statistics (e.g., '{eb_type or 'Mean ± SD'}', '95% CI') rather than hiding them only in the caption.",
                    })
            if is_boxplot:
                wh_explicit_false = isinstance(legend_obj, dict) and legend_obj.get("defines_whiskers") is False
                wh_explicit_true = isinstance(legend_obj, dict) and legend_obj.get("defines_whiskers") is True
                if wh_explicit_false or (not wh_explicit_true and not LEGEND_WHISKER_RE.search(legend_text)):
                    errors.append({
                        "code": "LEGEND_MISSING_WHISKER_DEF",
                        "figure_id": fid,
                        "message": "In-figure legend for boxplot must explicitly define whiskers (e.g., '1.5×IQR' or 'Min–Max') rather than omitting them from the figure legend.",
                    })
        elif has_eb or is_boxplot:
            warnings.append({
                "code": "MISSING_IN_FIGURE_LEGEND_SPEC",
                "figure_id": fid,
                "message": "Spec omits 'legend' declaration; include in-figure legend entries explicitly defining summary stats and whiskers/error bars.",
            })

        # 6. Palette, colorblind safety & grayscale redundancy (Upgrade 1b & 1c)
        palette = str(fig.get("palette") or fig.get("colormap") or "").strip().lower()
        colors = fig.get("colors") if isinstance(fig.get("colors"), list) else []
        redundant = bool(fig.get("grayscale_safe") or fig.get("redundant_encoding"))

        enc = fig.get("encodings") if isinstance(fig.get("encodings"), dict) else {}
        raw_markers_val = (
            fig.get("raw_markers")
            or fig.get("series_markers")
            or fig.get("markers")
            or enc.get("raw_markers")
            or enc.get("series_markers")
            or enc.get("markers")
        )
        summary_markers_val = (
            fig.get("summary_markers")
            or fig.get("summary_marker")
            or enc.get("summary_markers")
            or enc.get("summary_marker")
        )
        line_styles_val = (
            fig.get("line_styles")
            or fig.get("linestyles")
            or enc.get("line_styles")
            or enc.get("linestyles")
        )

        raw_marker_list = (
            [raw_markers_val]
            if isinstance(raw_markers_val, str)
            else (list(raw_markers_val) if isinstance(raw_markers_val, list) else [])
        )
        summary_marker_list = (
            [summary_markers_val]
            if isinstance(summary_markers_val, str)
            else (list(summary_markers_val) if isinstance(summary_markers_val, list) else [])
        )
        if raw_marker_list and summary_marker_list:
            raw_norm_set = {_norm_marker(m) for m in raw_marker_list}
            sum_norm_set = {_norm_marker(m) for m in summary_marker_list}
            collisions = sorted(raw_norm_set & sum_norm_set)
            if collisions:
                errors.append({
                    "code": "SUMMARY_MARKER_COLLISION",
                    "figure_id": fid,
                    "colliding_markers": collisions,
                    "message": (
                        f"Summary overlay marker(s) {collisions} collide with raw-data series marker(s); "
                        "use a distinct shape not shared with any raw series (e.g., '*', 'P', 'X', or 'h')."
                    ),
                })

        distinct_linestyles = False
        if isinstance(line_styles_val, list) and len(line_styles_val) > 1:
            norm_ls = [_norm_linestyle(x) for x in line_styles_val]
            unique_ls = set(norm_ls)
            if len(unique_ls) == 1:
                errors.append({
                    "code": "NON_REDUNDANT_LINE_STYLES",
                    "figure_id": fid,
                    "line_styles": line_styles_val,
                    "message": (
                        f"All {len(line_styles_val)} series share identical line style '{norm_ls[0]}'; "
                        "pair color with distinct line styles ('-', '--', '-.', ':') for grayscale & CVD legibility."
                    ),
                })
            elif len(unique_ls) < len(norm_ls):
                warnings.append({
                    "code": "DUPLICATE_LINE_STYLES",
                    "figure_id": fid,
                    "message": f"Only {len(unique_ls)} distinct line styles for {len(norm_ls)} series; prefer unique line styles per series.",
                })
            else:
                distinct_linestyles = True

        if len(raw_marker_list) > 1:
            norm_rm = [_norm_marker(m) for m in raw_marker_list]
            if len(set(norm_rm)) == 1 and not distinct_linestyles:
                errors.append({
                    "code": "NON_REDUNDANT_SERIES_MARKERS",
                    "figure_id": fid,
                    "markers": raw_marker_list,
                    "message": (
                        f"All {len(raw_marker_list)} series share identical marker '{norm_rm[0]}' without distinct line styles; "
                        "assign distinct markers/line styles for grayscale & CVD legibility."
                    ),
                })

        if palette in BANNED_PALETTES:
            errors.append({
                "code": "BANNED_PALETTE",
                "figure_id": fid,
                "message": f"Palette '{palette}' is not colorblind-safe or perceptually uniform; use Okabe-Ito, Viridis, Cividis, or ColorBrewer RdBu/PuOr.",
            })
        elif _is_red_green_pair(colors) and not redundant:
            errors.append({
                "code": "RED_GREEN_NO_REDUNDANCY",
                "figure_id": fid,
                "message": "Red-green color pair detected without redundant shape/linestyle/hatching encoding (fails deuteranopia/protanopia).",
            })
        elif palette and palette not in APPROVED_PALETTES and not fig.get("colorblind_safe"):
            warnings.append({
                "code": "UNVERIFIED_PALETTE",
                "figure_id": fid,
                "message": f"Palette '{palette}' is not in the standard colorblind-safe list; verify deuteranopia and grayscale contrast.",
            })

        n_series = fig.get("n_series") or fig.get("n_categories") or len(colors)
        if isinstance(n_series, int) and n_series > 1 and not redundant:
            warnings.append({
                "code": "GRAYSCALE_REDUNDANCY_RECOMMENDED",
                "figure_id": fid,
                "message": "Multi-series figure relies on color alone; add distinct markers, line styles, or direct labels for grayscale readability.",
            })

        # 7. Overplotting & excessive categories
        n_points = fig.get("n_points")
        alpha = fig.get("alpha", 1.0)
        if chart_type in {"scatter", "scatter_plot", "strip", "swarm"} and isinstance(n_points, int) and n_points > 200:
            if isinstance(alpha, (int, float)) and alpha >= 0.8 and not fig.get("density_overlay"):
                warnings.append({
                    "code": "OVERPLOTTING_RISK",
                    "figure_id": fid,
                    "message": f"Scatter/point plot has {n_points} points with alpha={alpha}; reduce alpha (<=0.4) or use hexbin/2D density.",
                })

        if isinstance(n_series, int) and n_series > 8 and not fig.get("faceted"):
            warnings.append({
                "code": "TOO_MANY_CATEGORIES",
                "figure_id": fid,
                "message": f"Figure encodes {n_series} categories in a single panel (> 8); consider faceting (small multiples).",
            })

        # 8. Typography, multi-panel & caption self-containment
        min_font = fig.get("min_font_pt")
        if isinstance(min_font, (int, float)) and min_font < 6.0:
            warnings.append({
                "code": "SMALL_FONT_SIZE",
                "figure_id": fid,
                "message": f"Minimum font size {min_font} pt is below 6 pt publication legibility floor.",
            })
        min_lw = fig.get("min_line_width_pt")
        if isinstance(min_lw, (int, float)) and min_lw < 0.5:
            warnings.append({
                "code": "THIN_LINE_WIDTH",
                "figure_id": fid,
                "message": f"Minimum line width {min_lw} pt is below 0.5 pt print floor.",
            })

        panels = fig.get("panels")
        if isinstance(panels, list) and len(panels) > 1:
            missing_labels = [i for i, p in enumerate(panels) if isinstance(p, dict) and not p.get("panel_label")]
            if missing_labels:
                warnings.append({
                    "code": "MISSING_PANEL_LABELS",
                    "figure_id": fid,
                    "message": f"Multi-panel figure missing panel labels (A, B, ...) on panel indices {missing_labels}.",
                })

        if not caption:
            warnings.append({
                "code": "MISSING_CAPTION",
                "figure_id": fid,
                "message": "Figure lacks a self-contained caption.",
            })
        else:
            if not re.search(r"\bn\s*=", caption, re.IGNORECASE):
                warnings.append({
                    "code": "CAPTION_MISSING_SAMPLE_SIZE",
                    "figure_id": fid,
                    "message": "Figure caption does not state sample size (e.g., n = ...).",
                })

        # 9. Export resolution & artifact check
        export = fig.get("export") if isinstance(fig.get("export"), dict) else {}
        fmt = str(export.get("format") or "").strip().lower().lstrip(".")
        dpi = export.get("dpi")
        if fmt in RASTER_FORMATS:
            if dpi is None or (isinstance(dpi, (int, float)) and dpi < 300):
                errors.append({
                    "code": "LOW_EXPORT_DPI",
                    "figure_id": fid,
                    "message": f"Raster export '{fmt}' has dpi={dpi} (< 300 dpi publication requirement).",
                })
        elif fmt and fmt not in VECTOR_FORMATS:
            warnings.append({
                "code": "UNUSUAL_EXPORT_FORMAT",
                "figure_id": fid,
                "message": f"Export format '{fmt}' is non-standard; prefer PDF/SVG (vector) or >=300 dpi PNG/TIFF.",
            })

        export_path_str = export.get("path") or fig.get("output_path")
        if export_path_str:
            resolved = _resolve_artifact_path(str(export_path_str), base_dirs)
            if resolved is None:
                errors.append({
                    "code": "EXPORT_ARTIFACT_MISSING",
                    "figure_id": fid,
                    "message": f"Declared exported figure artifact not found: {export_path_str}",
                })
            elif resolved.stat().st_size == 0:
                errors.append({
                    "code": "EXPORT_ARTIFACT_EMPTY",
                    "figure_id": fid,
                    "message": f"Declared exported figure artifact is 0 bytes: {export_path_str}",
                })

        # 10. Anti-fabrication / raw-data numerical fidelity + axis-clipping + zero/LOD audit (Upgrade 2)
        fidelity_report: Dict[str, Any] = {"checked": False}
        data_binding = fig.get("data_binding") if isinstance(fig.get("data_binding"), dict) else {}
        claimed_summaries = fig.get("summary_values") or data_binding.get("summary_values")
        group_col = data_binding.get("group_col") or fig.get("group_col")
        val_col = data_binding.get("value_col") or fig.get("value_col")

        grouped_vals: Dict[str, List[float]] = {}
        grouped_raw_count: Dict[str, int] = {}
        if raw_rows and val_col and val_col in raw_headers:
            for r in raw_rows:
                gkey = str(r.get(group_col, "__ALL__")).strip() if group_col else "__ALL__"
                grouped_raw_count[gkey] = grouped_raw_count.get(gkey, 0) + 1
                fv = try_float(r.get(val_col))
                if fv is not None:
                    grouped_vals.setdefault(gkey, []).append(fv)

        if raw_rows and isinstance(claimed_summaries, list) and claimed_summaries:
            fidelity_report = {"checked": True, "comparisons": 0, "mismatches": []}
            tol = float(args.tol)

            if val_col and val_col in raw_headers:
                for item in claimed_summaries:
                    if not isinstance(item, dict):
                        continue
                    gkey = str(item.get("group", "__ALL__")).strip()
                    if gkey not in grouped_raw_count:
                        errors.append({
                            "code": "FABRICATED_GROUP",
                            "figure_id": fid,
                            "group": gkey,
                            "message": f"Plotted group '{gkey}' does not exist in raw source data.",
                        })
                        fidelity_report["mismatches"].append({"group": gkey, "reason": "missing_in_raw"})
                        continue

                    actual = compute_stats(grouped_vals.get(gkey, []))
                    # Check silent zero-fill if claimed n == total rows > valid n
                    if "n" in item and item["n"] is not None:
                        fidelity_report["comparisons"] += 1
                        if int(item["n"]) != actual["n"]:
                            msg = (
                                f"Group '{gkey}' plotted n={item['n']} != raw valid n={actual['n']} "
                                f"(raw total rows={grouped_raw_count[gkey]})."
                            )
                            errors.append({
                                "code": "DATA_FIDELITY_N_MISMATCH",
                                "figure_id": fid,
                                "group": gkey,
                                "message": msg,
                            })
                            fidelity_report["mismatches"].append({"group": gkey, "metric": "n", "claimed": item["n"], "actual": actual["n"]})

                    for metric in ("mean", "median", "sd", "sem", "min", "max"):
                        if metric in item and item[metric] is not None and actual[metric] is not None:
                            fidelity_report["comparisons"] += 1
                            claimed_v = float(item[metric])
                            actual_v = float(actual[metric])
                            diff = abs(claimed_v - actual_v)
                            rel = diff / max(1.0, abs(actual_v))
                            if diff > tol and rel > tol:
                                errors.append({
                                    "code": "DATA_FIDELITY_VALUE_MISMATCH",
                                    "figure_id": fid,
                                    "group": gkey,
                                    "metric": metric,
                                    "message": f"Group '{gkey}' plotted {metric}={claimed_v} diverges from raw {metric}={actual_v} (diff={diff:.6g}).",
                                })
                                fidelity_report["mismatches"].append({
                                    "group": gkey,
                                    "metric": metric,
                                    "claimed": claimed_v,
                                    "actual": actual_v,
                                })

        # Upgrade 2a: Exact data-bound axis-clipping check
        val_axis_name = "x" if chart_type in {"horizontal_bar", "hbar"} else "y"
        val_axis_obj = x_axis if val_axis_name == "x" else y_axis
        val_lim = val_axis_obj.get("limits") or val_axis_obj.get("range")
        seen_clips: set[Tuple[str, str, str]] = set()

        def _check_clip_bound(ax_name: str, grp: str, bound_desc: str, val: float, lim_pair: Sequence[Any]) -> None:
            ax_lo, ax_hi = float(lim_pair[0]), float(lim_pair[1])
            if val > ax_hi + 1e-9 and (ax_name, grp, "upper") not in seen_clips:
                seen_clips.add((ax_name, grp, "upper"))
                margin = round(val - ax_hi, 6)
                errors.append({
                    "code": "AXIS_CLIPPING_UPPER",
                    "figure_id": fid,
                    "axis": ax_name,
                    "group": grp,
                    "bound": bound_desc,
                    "value": round(val, 6),
                    "axis_limit": ax_hi,
                    "clip_margin": margin,
                    "message": f"Group '{grp}' {bound_desc} ({val:.4g}) > {ax_name}_max ({ax_hi:.4g}); clipped by {margin:.4g}.",
                })
            if val < ax_lo - 1e-9 and (ax_name, grp, "lower") not in seen_clips:
                seen_clips.add((ax_name, grp, "lower"))
                margin = round(ax_lo - val, 6)
                errors.append({
                    "code": "AXIS_CLIPPING_LOWER",
                    "figure_id": fid,
                    "axis": ax_name,
                    "group": grp,
                    "bound": bound_desc,
                    "value": round(val, 6),
                    "axis_limit": ax_lo,
                    "clip_margin": margin,
                    "message": f"Group '{grp}' {bound_desc} ({val:.4g}) < {ax_name}_min ({ax_lo:.4g}); clipped by {margin:.4g}.",
                })

        def _err_half_from_dict(d: Dict[str, Any]) -> Tuple[Optional[float], str]:
            eb_l = eb_type.lower()
            if "sem" in eb_l or eb_l in {"se", "standard error", "standard error of the mean"}:
                if d.get("sem") is not None:
                    return float(d["sem"]), "mean + SEM"
            if "sd" in eb_l or "std" in eb_l or "standard deviation" in eb_l:
                if d.get("sd") is not None:
                    return float(d["sd"]), "mean + SD"
            if "ci" in eb_l or "confidence" in eb_l:
                for k_ci in ("ci95_half", "ci_half", "ci"):
                    if isinstance(d.get(k_ci), (int, float)):
                        return float(d[k_ci]), "mean + 95% CI"
            for k_fb, lbl_fb in (("error", "mean + error_bar"), ("err", "mean + error_bar"), ("sem", "mean + SEM"), ("sd", "mean + SD")):
                if isinstance(d.get(k_fb), (int, float)):
                    return float(d[k_fb]), lbl_fb
            return None, ""

        for ax_nm, ax_obj in (("x", x_axis), ("y", y_axis)):
            ax_l = ax_obj.get("limits") or ax_obj.get("range")
            if isinstance(ax_l, (list, tuple)) and len(ax_l) == 2 and all(isinstance(v, (int, float)) for v in ax_l):
                if isinstance(ax_obj.get("data_max"), (int, float)):
                    _check_clip_bound(ax_nm, "__DATA__", "data_max", float(ax_obj["data_max"]), ax_l)
                if isinstance(ax_obj.get("data_min"), (int, float)):
                    _check_clip_bound(ax_nm, "__DATA__", "data_min", float(ax_obj["data_min"]), ax_l)

        if isinstance(val_lim, (list, tuple)) and len(val_lim) == 2 and all(isinstance(v, (int, float)) for v in val_lim):
            if isinstance(claimed_summaries, list):
                for item in claimed_summaries:
                    if not isinstance(item, dict):
                        continue
                    grp = str(item.get("group") or "__ALL__")
                    if isinstance(item.get("mean"), (int, float)):
                        err_h, err_lbl = _err_half_from_dict(item)
                        if has_eb and err_h is not None:
                            _check_clip_bound(val_axis_name, grp, err_lbl, float(item["mean"]) + err_h, val_lim)
                            _check_clip_bound(val_axis_name, grp, err_lbl.replace("+", "-"), float(item["mean"]) - err_h, val_lim)
                    if isinstance(item.get("upper"), (int, float)):
                        _check_clip_bound(val_axis_name, grp, "upper_bound", float(item["upper"]), val_lim)
                    if isinstance(item.get("lower"), (int, float)):
                        _check_clip_bound(val_axis_name, grp, "lower_bound", float(item["lower"]), val_lim)
                    if isinstance(item.get("max"), (int, float)):
                        _check_clip_bound(val_axis_name, grp, "max", float(item["max"]), val_lim)
                    if isinstance(item.get("min"), (int, float)):
                        _check_clip_bound(val_axis_name, grp, "min", float(item["min"]), val_lim)

            if grouped_vals:
                for grp, vals in grouped_vals.items():
                    if not vals:
                        continue
                    st_g = compute_stats(vals)
                    if has_eb and st_g["mean"] is not None:
                        err_h, err_lbl = _err_half_from_dict(st_g)
                        if err_h is not None:
                            _check_clip_bound(val_axis_name, grp, err_lbl, float(st_g["mean"]) + err_h, val_lim)
                            _check_clip_bound(val_axis_name, grp, err_lbl.replace("+", "-"), float(st_g["mean"]) - err_h, val_lim)
                    if st_g["max"] is not None:
                        _check_clip_bound(val_axis_name, grp, "raw_max", float(st_g["max"]), val_lim)
                    if st_g["min"] is not None:
                        _check_clip_bound(val_axis_name, grp, "raw_min", float(st_g["min"]), val_lim)

        # Upgrade 2b: Zero / below-LOD reading check in verify-figure
        observed_mins: List[float] = []
        observed_maxs: List[float] = []
        if isinstance(val_axis_obj.get("data_min"), (int, float)):
            observed_mins.append(float(val_axis_obj["data_min"]))
        if isinstance(val_axis_obj.get("data_max"), (int, float)):
            observed_maxs.append(float(val_axis_obj["data_max"]))
        if isinstance(claimed_summaries, list):
            for item in claimed_summaries:
                if isinstance(item, dict):
                    if isinstance(item.get("min"), (int, float)):
                        observed_mins.append(float(item["min"]))
                    if isinstance(item.get("max"), (int, float)):
                        observed_maxs.append(float(item["max"]))
        if grouped_vals:
            all_raw_v = [v for vs in grouped_vals.values() for v in vs]
            if all_raw_v:
                observed_mins.append(min(all_raw_v))
                observed_maxs.append(max(all_raw_v))

        if observed_mins and min(observed_mins) <= 0.0:
            val_scale = str(val_axis_obj.get("scale") or "linear").strip().lower()
            val_label = str(val_axis_obj.get("label") or "")
            shifted = bool(val_axis_obj.get("log_shift")) or bool(re.search(r"\+\s*\d", val_label))
            if val_scale in {"log", "log10", "log2", "ln"} and not shifted:
                if not any(e.get("code") == "LOG_SCALE_NON_POSITIVE" and e.get("figure_id") == fid for e in errors):
                    errors.append({
                        "code": "LOG_SCALE_NON_POSITIVE",
                        "figure_id": fid,
                        "axis": val_axis_name,
                        "message": f"Data contains non-positive value ({min(observed_mins)}) on log-scale {val_axis_name}-axis without documented shift or symlog; keep linear scale.",
                    })
            elif observed_maxs and max(observed_maxs) > 0.0:
                lod_noted = bool(fig.get("lod_documented") or fig.get("zero_caveat_documented")) or bool(
                    caption and LOD_UNCERTAINTY_RE.search(caption)
                )
                if not lod_noted:
                    warnings.append({
                        "code": "ZERO_READING_LOD_CAVEAT_RECOMMENDED",
                        "figure_id": fid,
                        "min_value": min(observed_mins),
                        "message": (
                            f"Positive physical measurement contains <= 0 reading (min={min(observed_mins)}); "
                            "keep linear scale and document potential below-LOD / true-zero caveat in caption & result.json uncertainties."
                        ),
                    })

        # Check fabricated/interpolated flag
        if fig.get("interpolated_missing") or fig.get("imputed_missing"):
            if not fig.get("imputation_explicitly_marked"):
                errors.append({
                    "code": "SILENT_INTERPOLATION",
                    "figure_id": fid,
                    "message": "Missing values were interpolated/imputed without explicit visual distinction and caption disclosure.",
                })

        checked_figures.append({
            "figure_id": fid,
            "chart_type": chart_type,
            "data_fidelity": fidelity_report,
        })

    # Optional plotting script hygiene check
    script_report: Optional[Dict[str, Any]] = None
    script_target = args.script or spec.get("script_path")
    if script_target:
        resolved_script = _resolve_artifact_path(str(script_target), base_dirs) or Path(str(script_target))
        expect_cjk = bool(CJK_RE.search(json.dumps(spec, ensure_ascii=False)))
        script_report = _audit_plotting_script(resolved_script, errors, warnings, expect_cjk=expect_cjk)

    out = {
        "command": "verify-figure",
        "ok": len(errors) == 0,
        "spec_path": str(spec_path),
        "raw_source": raw_meta if raw_meta else None,
        "figures_checked": checked_figures,
        "script_audit": script_report,
        "errors": errors,
        "warnings": warnings,
    }
    return out, (1 if (args.strict and errors) else 0)


def cmd_verify_result(args: argparse.Namespace) -> Tuple[Dict[str, Any], int]:
    errors: List[Dict[str, Any]] = []
    warnings: List[Dict[str, Any]] = []

    res_path = Path(args.result)
    if not res_path.exists():
        out = {
            "command": "verify-result",
            "ok": False,
            "errors": [{"code": "RESULT_NOT_FOUND", "message": f"result.json not found: {args.result}"}],
            "warnings": [],
        }
        return out, (1 if args.strict else 0)

    try:
        data = json.loads(_read_text_any(res_path))
    except Exception as exc:
        out = {
            "command": "verify-result",
            "ok": False,
            "errors": [{"code": "RESULT_INVALID_JSON", "message": f"Invalid JSON in result.json: {exc}"}],
            "warnings": [],
        }
        return out, (1 if args.strict else 0)

    if not isinstance(data, dict):
        errors.append({"code": "RESULT_NOT_OBJECT", "message": "Top-level result.json must be a JSON object."})
        return {"command": "verify-result", "ok": False, "errors": errors, "warnings": warnings}, (1 if args.strict else 0)

    # Core fields (honor native output_contract without rigid foreign walls)
    case_id = data.get("case_id")
    if not case_id or not str(case_id).strip():
        errors.append({"code": "MISSING_CASE_ID", "message": "Missing non-empty 'case_id'."})

    status = str(data.get("status") or "").strip().lower()
    if not status:
        errors.append({"code": "MISSING_STATUS", "message": "Missing 'status' field."})
    elif status not in VALID_STATUSES:
        warnings.append({"code": "NON_STANDARD_STATUS", "message": f"Unrecognized status '{status}'."})

    # Base dirs for optional file/sha256 resolution (Law 2: accept /input, /app, relative paths)
    base_dirs = [res_path.parent, Path.cwd()]
    if args.base_dir:
        base_dirs.insert(0, Path(args.base_dir))
    if args.input_dir:
        base_dirs.append(Path(args.input_dir))

    # Validate sources (accept plain strings OR dicts; verify optional sha256)
    sources = data.get("sources")
    checked_sources = 0
    verified_hashes = 0
    if sources is None:
        warnings.append({"code": "MISSING_SOURCES", "message": "No 'sources' field present in result.json."})
    elif not isinstance(sources, list):
        errors.append({"code": "INVALID_SOURCES_TYPE", "message": "'sources' must be a JSON list."})
    else:
        for i, src in enumerate(sources):
            checked_sources += 1
            if isinstance(src, str):
                if not src.strip():
                    warnings.append({"code": "EMPTY_SOURCE_STRING", "message": f"sources[{i}] is an empty string."})
                continue
            if isinstance(src, dict):
                path_val = src.get("path") or src.get("file") or src.get("uri") or src.get("source")
                sha_val = src.get("sha256")
                if sha_val is not None:
                    sha_s = str(sha_val).strip()
                    if not HEX64_RE.match(sha_s):
                        errors.append({
                            "code": "INVALID_SHA256_FORMAT",
                            "message": f"sources[{i}].sha256 is not a valid 64-hex digest.",
                        })
                    elif path_val:
                        resolved = _resolve_artifact_path(str(path_val), base_dirs)
                        if resolved is not None:
                            actual_sha = sha256_file(resolved)
                            if actual_sha.lower() != sha_s.lower():
                                errors.append({
                                    "code": "SHA256_MISMATCH",
                                    "message": f"sources[{i}] ({path_val}) sha256 mismatch: declared {sha_s[:12]}... != actual {actual_sha[:12]}...",
                                })
                            else:
                                verified_hashes += 1
            else:
                errors.append({"code": "INVALID_SOURCE_ITEM", "message": f"sources[{i}] must be a string or object."})

    # Validate uncertainties (accept plain strings OR dicts) & honest status check
    uncertainties = data.get("uncertainties")
    has_blocking_uncertainty = False
    if uncertainties is None:
        warnings.append({"code": "MISSING_UNCERTAINTIES", "message": "No 'uncertainties' field present; include [] if none."})
    elif not isinstance(uncertainties, list):
        errors.append({"code": "INVALID_UNCERTAINTIES_TYPE", "message": "'uncertainties' must be a JSON list."})
    else:
        for i, u in enumerate(uncertainties):
            if isinstance(u, str):
                if re.search(r"\b(blocking|fatal|missing required|cannot compute|failed to render)\b", u, re.IGNORECASE):
                    has_blocking_uncertainty = True
            elif isinstance(u, dict):
                sev = str(u.get("severity") or "").strip().lower()
                if sev in BLOCKING_SEVERITIES or u.get("blocking") is True:
                    has_blocking_uncertainty = True
            else:
                errors.append({"code": "INVALID_UNCERTAINTY_ITEM", "message": f"uncertainties[{i}] must be a string or object."})

    if has_blocking_uncertainty and status in {"completed", "complete", "ok", "success"}:
        errors.append({
            "code": "DISHONEST_COMPLETED_STATUS",
            "message": "status is 'completed' despite blocking/high-severity uncertainty; downgrade to 'partial' or 'insufficient_evidence'.",
        })

    # Upgrade 2b: Deterministic zero / below-LOD reading documentation check in uncertainties
    zero_lod_cols: List[str] = []
    if getattr(args, "csv", None) or getattr(args, "sqlite", None):
        try:
            r_headers, r_rows, _ = load_tabular_data(args.csv, args.sqlite, getattr(args, "table", None))
            for h in r_headers:
                nums = [f for f in (try_float(row.get(h)) for row in r_rows) if f is not None]
                if len(nums) >= 2 and min(nums) <= 0.0 and max(nums) > 0.0:
                    zero_lod_cols.append(h)
        except Exception as exc:
            warnings.append({"code": "RESULT_DATA_LOAD_WARNING", "message": f"Could not inspect raw data for zero/LOD audit: {exc}"})
    elif getattr(args, "profile", None):
        prof_path = Path(args.profile)
        if prof_path.exists():
            try:
                prof = json.loads(_read_text_any(prof_path))
                for col_name, cinfo in (prof.get("columns") or {}).items():
                    st = (cinfo or {}).get("stats") or {}
                    if (st.get("non_positive_count") or 0) > 0 and (st.get("max") or 0) > 0:
                        zero_lod_cols.append(str(col_name))
            except Exception as exc:
                warnings.append({"code": "RESULT_PROFILE_LOAD_WARNING", "message": f"Could not parse profile JSON: {exc}"})

    has_zero_flag = bool(data.get("has_zero_readings") or data.get("has_non_positive_readings") or zero_lod_cols)
    if has_zero_flag:
        unc_texts: List[str] = []
        if isinstance(uncertainties, list):
            for u in uncertainties:
                if isinstance(u, str):
                    unc_texts.append(u)
                elif isinstance(u, dict):
                    for k_u in ("description", "detail", "message", "note", "caveat", "title", "id"):
                        if isinstance(u.get(k_u), str):
                            unc_texts.append(u[k_u])
        combined_unc = " ".join(unc_texts)
        if not LOD_UNCERTAINTY_RE.search(combined_unc):
            col_hint = f" in column(s) {zero_lod_cols}" if zero_lod_cols else ""
            errors.append({
                "code": "UNDOCUMENTED_ZERO_LOD_READING",
                "columns": zero_lod_cols,
                "message": (
                    f"Dataset contains <= 0 reading(s){col_hint} in positive physical measurement(s), "
                    "but result.json 'uncertainties' does not document a potential below-LOD / true-zero caveat."
                ),
            })

    out = {
        "command": "verify-result",
        "ok": len(errors) == 0,
        "result_path": str(res_path),
        "case_id": case_id,
        "status": status,
        "sources_checked": checked_sources,
        "sha256_verified": verified_hashes,
        "zero_lod_columns_detected": zero_lod_cols,
        "errors": errors,
        "warnings": warnings,
    }
    return out, (1 if (args.strict and errors) else 0)


def write_output(payload: Dict[str, Any], out_path: Optional[str]) -> None:
    rendered = json.dumps(payload, ensure_ascii=False, indent=2) + "\n"
    if out_path:
        p = Path(out_path)
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text(rendered, encoding="utf-8")
    sys.stdout.write(rendered)


def build_parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(
        prog="viz_audit.py",
        description="Zero-dependency scientific data visualization audit CLI.",
    )
    sub = p.add_subparsers(dest="subcommand", required=True)

    p1 = sub.add_parser("profile-data", help="Profile CSV/TSV or SQLite table and recommend charts/encodings.")
    p1.add_argument("--csv", help="Path to raw CSV/TSV file.")
    p1.add_argument("--sqlite", help="Path to SQLite database.")
    p1.add_argument("--table", help="SQLite table name (defaults to first user table).")
    p1.add_argument("--group", help="Optional grouping column for per-group summary stats.")
    p1.add_argument("--goal", default="auto", help="Analytical goal: auto, distribution, comparison, correlation, trend, composition.")
    p1.add_argument("-o", "--output", help="Optional path to save JSON report.")
    p1.add_argument("--strict", action="store_true", help="Exit 1 on hard errors (default exits 0).")

    p2 = sub.add_parser("verify-figure", help="Verify figure spec, data fidelity, encodings, error bars, palette, and export specs.")
    p2.add_argument("--spec", required=True, help="Path to figure specification/manifest JSON.")
    p2.add_argument("--csv", help="Optional raw CSV/TSV for numerical fidelity verification.")
    p2.add_argument("--sqlite", help="Optional SQLite DB for numerical fidelity verification.")
    p2.add_argument("--table", help="SQLite table name.")
    p2.add_argument("--script", help="Optional plotting script path to audit for banned colormaps, low DPI, fonttype, and seeds.")
    p2.add_argument("--base-dir", help="Optional base directory to resolve relative artifact paths.")
    p2.add_argument("--tol", type=float, default=1e-3, help="Numerical tolerance for raw-vs-plotted fidelity checks (default 1e-3).")
    p2.add_argument("-o", "--output", help="Optional path to save JSON report.")
    p2.add_argument("--strict", action="store_true", help="Exit 1 on hard errors (default exits 0).")

    p3 = sub.add_parser("verify-result", help="Contract-friendly audit of result.json.")
    p3.add_argument("--result", required=True, help="Path to result.json.")
    p3.add_argument("--csv", help="Optional raw CSV/TSV for zero/below-LOD uncertainty verification.")
    p3.add_argument("--sqlite", help="Optional SQLite DB for zero/below-LOD uncertainty verification.")
    p3.add_argument("--table", help="SQLite table name.")
    p3.add_argument("--profile", help="Optional data_profile.json from profile-data for zero/below-LOD verification.")
    p3.add_argument("--base-dir", help="Optional base directory for relative output paths.")
    p3.add_argument("--input-dir", help="Optional input directory for raw source resolution.")
    p3.add_argument("-o", "--output", help="Optional path to save JSON report.")
    p3.add_argument("--strict", action="store_true", help="Exit 1 on hard errors (default exits 0).")

    return p


def main(argv: Optional[Sequence[str]] = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)
    if args.subcommand == "profile-data":
        payload, code = cmd_profile_data(args)
    elif args.subcommand == "verify-figure":
        payload, code = cmd_verify_figure(args)
    elif args.subcommand == "verify-result":
        payload, code = cmd_verify_result(args)
    else:
        parser.error(f"Unknown subcommand: {args.subcommand}")
        return 2
    write_output(payload, args.output)
    return code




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
