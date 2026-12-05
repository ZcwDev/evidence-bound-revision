#!/usr/bin/env python3
"""Zero-dependency statistical analysis & result audit CLI (Python 3.9+ stdlib).

Subcommands:
  profile-data   Safely profile a raw CSV (SHA-256, exact n/missing/invalid/duplicates,
                 mean, median, singleton-safe sample SD, IQR, min/max, Tukey outliers,
                 group counts, and non-UTF-8 encoding anomaly logging).
  verify-stats   Deterministically recompute summary stats and two-group Welch / paired
                 mean differences, Cohen's d, Hedges' g, and 95% CIs; flag arithmetic
                 discrepancies, zero-filled missing values, p-value-only claims, and
                 causal overclaiming on observational designs.
  verify-result  Validate result.json contract: case_id, status, portable relative
                 sources with SHA-256, structured typed uncertainties, and honest
                 partial/insufficient_evidence enforcement.
"""

from __future__ import annotations

import argparse
import csv
import hashlib
import io
import json
import math
import re
import sys
from pathlib import Path
from typing import Any, Dict, List, Optional, Sequence, Tuple

DEFAULT_MISSING_TOKENS = {"", "na", "n/a", "nan", "null", "none", ".", "-"}

OBSERVATIONAL_DESIGNS = {
    "observational",
    "cross_sectional",
    "cross-sectional",
    "retrospective",
    "cohort",
    "case_control",
    "case-control",
    "correlational",
    "survey",
    "ecological",
    "descriptive",
}

BLOCKING_UNCERTAINTY_TYPES = {
    "missing_raw_data",
    "missing_variable",
    "missing_column",
    "missing_columns",
    "missing_units",
    "assumption_violation",
    "zero_variance",
    "insufficient_sample_size",
    "data_corruption",
    "unverified_source",
}

ALLOWED_RESULT_STATUSES = {
    "completed",
    "partial",
    "insufficient_evidence",
    "failed",
}

CAUSAL_POSITIVE_RE = re.compile(
    r"(?i)(?:\b(?:proves?|proved|causes?|caused|causing|causal\s+effect|"
    r"led\s+to|leads\s+to|results?\s+in|triggers?|directly\s+drives?|"
    r"demonstrates?\s+causation)\b|"
    r"证明有效|证明了因果|导致了|直接造成|因果关系成立)"
)

CAUSAL_NEGATION_RE = re.compile(
    r"(?i)(?:\b(?:does\s+not|do\s+not|did\s+not|cannot|can't|not|no|never|"
    r"without|insufficient\s+to|fails?\s+to)\s+(?:prove|cause|establish|demonstrate)|"
    r"correlation\s*(?:!=|is\s+not|does\s+not\s+imply)\s*causation|"
    r"不能证明|不证明|并非因果|不代表因果|不等同于因果)"
)

EQUIV_OVERCLAIM_RE = re.compile(
    r"(?i)(?:\b(?:proves?\s+no\s+difference|proves?\s+equivalence|"
    r"are\s+equivalent|shows?\s+no\s+effect\s+exists|identical\s+effect)\b|"
    r"证明无差异|完全等价|证明没有效果)"
)

EQUIV_NEGATION_RE = re.compile(
    r"(?i)(?:non-?significant\s*(?:!=|is\s+not|does\s+not\s+mean)\s*equivalence|"
    r"does\s+not\s+prove\s+(?:no\s+difference|equivalence)|不等于无差异|不代表等价)"
)

HEX64_RE = re.compile(r"^[0-9a-fA-F]{64}$")
WIN_DRIVE_RE = re.compile(r"^[A-Za-z]:")


# ---------------------------------------------------------------------------
# Pure-stdlib math helpers (quantiles, Student-t p-value and critical value)
# ---------------------------------------------------------------------------


def _sha256_bytes(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def _quantile_sorted(sorted_vals: Sequence[float], p: float) -> float:
    n = len(sorted_vals)
    if n == 0:
        raise ValueError("Cannot compute quantile of empty sequence")
    if n == 1:
        return float(sorted_vals[0])
    idx = p * (n - 1)
    lo = math.floor(idx)
    hi = math.ceil(idx)
    if lo == hi:
        return float(sorted_vals[lo])
    frac = idx - lo
    return float(sorted_vals[lo] + frac * (sorted_vals[hi] - sorted_vals[lo]))


def _sample_mean(vals: Sequence[float]) -> float:
    return math.fsum(vals) / len(vals)


def _sample_sd(vals: Sequence[float], mean: Optional[float] = None) -> Optional[float]:
    n = len(vals)
    if n < 2:
        return None
    m = _sample_mean(vals) if mean is None else mean
    ss = math.fsum((x - m) ** 2 for x in vals)
    return math.sqrt(ss / (n - 1))


def _betacf(a: float, b: float, x: float) -> float:
    """Continued fraction for incomplete beta function (Lentz's method)."""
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


def _reg_inc_beta(a: float, b: float, x: float) -> float:
    """Regularized incomplete beta function I_x(a, b)."""
    if x <= 0.0:
        return 0.0
    if x >= 1.0:
        return 1.0
    ln_bt = (
        math.lgamma(a + b)
        - math.lgamma(a)
        - math.lgamma(b)
        + a * math.log(x)
        + b * math.log(1.0 - x)
    )
    bt = math.exp(ln_bt)
    if x < (a + 1.0) / (a + b + 2.0):
        return bt * _betacf(a, b, x) / a
    return 1.0 - bt * _betacf(b, a, 1.0 - x) / b


def _student_t_two_sided_p(t_stat: float, df: float) -> float:
    """Exact two-sided p-value for Student's t distribution."""
    if df <= 0.0:
        return float("nan")
    if math.isinf(t_stat):
        return 0.0
    x = df / (df + t_stat * t_stat)
    p = _reg_inc_beta(0.5 * df, 0.5, x)
    return max(0.0, min(1.0, p))


def _student_t_crit_95(df: float) -> float:
    """Two-sided 95% critical value t_{0.975, df} via bisection."""
    if df <= 0.0:
        return float("nan")
    lo = 0.0
    hi = 10.0
    while _student_t_two_sided_p(hi, df) > 0.05:
        hi *= 2.0
        if hi > 1e6:
            break
    for _ in range(80):
        mid = 0.5 * (lo + hi)
        if _student_t_two_sided_p(mid, df) > 0.05:
            lo = mid
        else:
            hi = mid
    return 0.5 * (lo + hi)


def _approx_equal(
    reported: float,
    recomputed: float,
    rel_tol: float = 1e-3,
    abs_tol: float = 1e-4,
) -> bool:
    return math.isclose(reported, recomputed, rel_tol=rel_tol, abs_tol=abs_tol)


# ---------------------------------------------------------------------------
# Safe CSV reader (never crashes on non-UTF-8 bytes or ragged rows)
# ---------------------------------------------------------------------------


def _parse_missing_tokens(raw_tokens: Optional[List[str]]) -> set[str]:
    tokens = set(DEFAULT_MISSING_TOKENS)
    if raw_tokens:
        for tok in raw_tokens:
            tokens.add(tok.strip().lower())
    return tokens


def _is_missing(cell: Optional[str], missing_tokens: set[str]) -> bool:
    if cell is None:
        return True
    return cell.strip().lower() in missing_tokens


def _try_parse_float(cell: str) -> Optional[float]:
    try:
        val = float(cell.strip())
    except (ValueError, AttributeError):
        return None
    if math.isnan(val) or math.isinf(val):
        return None
    return val


def _load_csv_safe(
    csv_path: Path,
    delimiter: str = ",",
) -> Dict[str, Any]:
    raw_bytes = csv_path.read_bytes()
    sha256 = _sha256_bytes(raw_bytes)
    size_bytes = len(raw_bytes)

    # Strip UTF-8 BOM if present
    work_bytes = raw_bytes[3:] if raw_bytes.startswith(b"\xef\xbb\xbf") else raw_bytes
    raw_lines = work_bytes.splitlines(keepends=True)

    decoded_lines: List[str] = []
    encoding_anomalies: List[Dict[str, Any]] = []
    for idx, raw_line in enumerate(raw_lines, start=1):
        try:
            decoded_lines.append(raw_line.decode("utf-8"))
        except UnicodeDecodeError as exc:
            encoding_anomalies.append(
                {
                    "line_number": idx,
                    "reason": str(exc),
                    "raw_hex": raw_line[:128].hex(),
                }
            )
            decoded_lines.append(raw_line.decode("utf-8", errors="replace"))

    text = "".join(decoded_lines)
    reader = csv.reader(io.StringIO(text), delimiter=delimiter)
    all_rows = list(reader)

    if not all_rows:
        return {
            "sha256": sha256,
            "size_bytes": size_bytes,
            "headers": [],
            "rows": [],
            "encoding_anomalies": encoding_anomalies,
            "ragged_rows": [],
            "duplicate_row_count": 0,
            "duplicate_headers": [],
        }

    headers = [h.strip() for h in all_rows[0]]
    seen_h: set[str] = set()
    dup_headers: List[str] = []
    for h in headers:
        if h in seen_h:
            dup_headers.append(h)
        seen_h.add(h)

    n_cols = len(headers)
    rows: List[Tuple[int, List[str]]] = []
    ragged_rows: List[Dict[str, Any]] = []
    seen_row_tuples: set[Tuple[str, ...]] = set()
    duplicate_row_count = 0

    for row_idx, raw_row in enumerate(all_rows[1:], start=2):
        # Skip completely empty trailing lines
        if len(raw_row) == 0 or (len(raw_row) == 1 and raw_row[0].strip() == ""):
            continue
        if len(raw_row) != n_cols:
            ragged_rows.append(
                {
                    "row_number": row_idx,
                    "expected_cols": n_cols,
                    "actual_cols": len(raw_row),
                }
            )
            if len(raw_row) < n_cols:
                padded = list(raw_row) + [""] * (n_cols - len(raw_row))
            else:
                padded = list(raw_row[:n_cols])
        else:
            padded = list(raw_row)

        row_tuple = tuple(padded)
        if row_tuple in seen_row_tuples:
            duplicate_row_count += 1
        else:
            seen_row_tuples.add(row_tuple)
        rows.append((row_idx, padded))

    return {
        "sha256": sha256,
        "size_bytes": size_bytes,
        "headers": headers,
        "rows": rows,
        "encoding_anomalies": encoding_anomalies,
        "ragged_rows": ragged_rows,
        "duplicate_row_count": duplicate_row_count,
        "duplicate_headers": dup_headers,
    }


def _summarize_numeric_values(
    indexed_vals: Sequence[Tuple[int, float]],
    n_total: int,
    n_missing: int,
    n_invalid: int,
) -> Dict[str, Any]:
    vals = [v for _, v in indexed_vals]
    n_valid = len(vals)
    if n_valid == 0:
        return {
            "n_total": n_total,
            "n_valid": 0,
            "n_missing": n_missing,
            "n_invalid": n_invalid,
            "mean": None,
            "median": None,
            "sample_sd": None,
            "q1": None,
            "q3": None,
            "iqr": None,
            "min": None,
            "max": None,
            "singleton": False,
            "zero_variance": False,
            "outlier_flags": {
                "method": "tukey_1.5_iqr",
                "count": 0,
                "lower_fence": None,
                "upper_fence": None,
                "flagged_rows": [],
            },
        }

    sorted_vals = sorted(vals)
    mean = _sample_mean(vals)
    sd = _sample_sd(vals, mean)
    q1 = _quantile_sorted(sorted_vals, 0.25)
    median = _quantile_sorted(sorted_vals, 0.50)
    q3 = _quantile_sorted(sorted_vals, 0.75)
    iqr = q3 - q1

    flagged_rows: List[Dict[str, Any]] = []
    lower_fence: Optional[float] = None
    upper_fence: Optional[float] = None
    if n_valid >= 4:
        lower_fence = q1 - 1.5 * iqr
        upper_fence = q3 + 1.5 * iqr
        for rnum, v in indexed_vals:
            if v < lower_fence or v > upper_fence:
                flagged_rows.append({"row_number": rnum, "value": v})

    return {
        "n_total": n_total,
        "n_valid": n_valid,
        "n_missing": n_missing,
        "n_invalid": n_invalid,
        "mean": mean,
        "median": median,
        "sample_sd": sd,
        "q1": q1,
        "q3": q3,
        "iqr": iqr,
        "min": sorted_vals[0],
        "max": sorted_vals[-1],
        "singleton": n_valid == 1,
        "zero_variance": (n_valid >= 2 and sd == 0.0),
        "outlier_flags": {
            "method": "tukey_1.5_iqr",
            "count": len(flagged_rows),
            "lower_fence": lower_fence,
            "upper_fence": upper_fence,
            "flagged_rows": flagged_rows[:50],
        },
    }


def _profile_column(
    rows: Sequence[Tuple[int, List[str]]],
    col_idx: int,
    missing_tokens: set[str],
) -> Dict[str, Any]:
    n_total = len(rows)
    n_missing = 0
    numeric_vals: List[Tuple[int, float]] = []
    non_numeric_tokens: List[str] = []
    cat_counts: Dict[str, int] = {}

    for rnum, row in rows:
        cell = row[col_idx] if col_idx < len(row) else ""
        if _is_missing(cell, missing_tokens):
            n_missing += 1
            continue
        stripped = cell.strip()
        cat_counts[stripped] = cat_counts.get(stripped, 0) + 1
        num = _try_parse_float(stripped)
        if num is not None:
            numeric_vals.append((rnum, num))
        else:
            non_numeric_tokens.append(stripped)

    n_non_missing = n_total - n_missing
    is_numeric = len(numeric_vals) > 0 and len(numeric_vals) >= len(non_numeric_tokens)

    if is_numeric:
        summary = _summarize_numeric_values(
            numeric_vals,
            n_total=n_total,
            n_missing=n_missing,
            n_invalid=len(non_numeric_tokens),
        )
        summary["inferred_type"] = "numeric"
        return summary

    top_items = sorted(cat_counts.items(), key=lambda kv: (-kv[1], kv[0]))[:20]
    return {
        "inferred_type": "categorical",
        "n_total": n_total,
        "n_valid": n_non_missing,
        "n_missing": n_missing,
        "n_invalid": 0,
        "n_unique": len(cat_counts),
        "top_counts": {k: v for k, v in top_items},
    }


# ---------------------------------------------------------------------------
# Subcommand 1: profile-data
# ---------------------------------------------------------------------------


def cmd_profile_data(args: argparse.Namespace) -> int:
    csv_path = Path(args.csv)
    if not csv_path.is_file():
        return _emit_error(f"CSV file not found: {csv_path}", args.out)

    missing_tokens = _parse_missing_tokens(args.missing)
    try:
        parsed = _load_csv_safe(csv_path, delimiter=args.delimiter)
    except OSError as exc:
        return _emit_error(f"Failed to read CSV: {exc}", args.out)

    headers = parsed["headers"]
    rows = parsed["rows"]

    if parsed["duplicate_headers"]:
        return _emit_error(
            f"Duplicate CSV header names detected: {parsed['duplicate_headers']}",
            args.out,
        )

    if not headers:
        payload = {
            "command": "profile-data",
            "status": "empty_table",
            "source": {
                "path": str(csv_path),
                "sha256": parsed["sha256"],
                "size_bytes": parsed["size_bytes"],
            },
            "n_rows": 0,
            "n_cols": 0,
            "columns": {},
            "encoding_anomalies": parsed["encoding_anomalies"],
            "ragged_rows": [],
            "duplicate_row_count": 0,
        }
        _write_output(payload, args.out)
        return 0

    group_col: Optional[str] = args.group
    if group_col is not None and group_col not in headers:
        return _emit_error(
            f"Requested group column '{group_col}' not found in headers: {headers}",
            args.out,
        )

    columns_summary: Dict[str, Any] = {}
    for idx, col in enumerate(headers):
        columns_summary[col] = _profile_column(rows, idx, missing_tokens)

    group_counts: Dict[str, int] = {}
    grouped_numeric: Dict[str, Dict[str, Any]] = {}
    if group_col is not None:
        g_idx = headers.index(group_col)
        buckets: Dict[str, List[Tuple[int, List[str]]]] = {}
        for rnum, row in rows:
            raw_g = row[g_idx] if g_idx < len(row) else ""
            g_label = "<MISSING>" if _is_missing(raw_g, missing_tokens) else raw_g.strip()
            buckets.setdefault(g_label, []).append((rnum, row))
        group_counts = {k: len(v) for k, v in sorted(buckets.items())}

        numeric_cols = [
            c for c, info in columns_summary.items()
            if info.get("inferred_type") == "numeric" and c != group_col
        ]
        for g_label, g_rows in sorted(buckets.items()):
            grouped_numeric[g_label] = {}
            for col in numeric_cols:
                c_idx = headers.index(col)
                g_num_vals: List[Tuple[int, float]] = []
                g_miss = 0
                g_inv = 0
                for rnum, row in g_rows:
                    cell = row[c_idx] if c_idx < len(row) else ""
                    if _is_missing(cell, missing_tokens):
                        g_miss += 1
                    else:
                        v = _try_parse_float(cell)
                        if v is None:
                            g_inv += 1
                        else:
                            g_num_vals.append((rnum, v))
                grouped_numeric[g_label][col] = _summarize_numeric_values(
                    g_num_vals,
                    n_total=len(g_rows),
                    n_missing=g_miss,
                    n_invalid=g_inv,
                )

    status = "empty_table" if len(rows) == 0 else (
        "completed_with_anomalies"
        if (parsed["encoding_anomalies"] or parsed["ragged_rows"])
        else "completed"
    )

    payload = {
        "command": "profile-data",
        "status": status,
        "source": {
            "path": str(csv_path),
            "sha256": parsed["sha256"],
            "size_bytes": parsed["size_bytes"],
        },
        "n_rows": len(rows),
        "n_cols": len(headers),
        "headers": headers,
        "duplicate_row_count": parsed["duplicate_row_count"],
        "encoding_anomalies": parsed["encoding_anomalies"],
        "ragged_rows": parsed["ragged_rows"],
        "columns": columns_summary,
        "group_column": group_col,
        "group_counts": group_counts,
        "grouped_numeric": grouped_numeric,
    }
    _write_output(payload, args.out)
    return 0


# ---------------------------------------------------------------------------
# Subcommand 2: verify-stats
# ---------------------------------------------------------------------------


def _extract_column_values(
    rows: Sequence[Tuple[int, List[str]]],
    headers: Sequence[str],
    value_col: str,
    missing_tokens: set[str],
    group_col: Optional[str] = None,
    group_val: Optional[str] = None,
) -> Tuple[List[Tuple[int, float]], int, int, int]:
    v_idx = headers.index(value_col)
    g_idx = headers.index(group_col) if group_col is not None else None

    indexed_vals: List[Tuple[int, float]] = []
    n_total = 0
    n_missing = 0
    n_invalid = 0

    for rnum, row in rows:
        if g_idx is not None:
            raw_g = row[g_idx] if g_idx < len(row) else ""
            if _is_missing(raw_g, missing_tokens):
                continue
            if raw_g.strip() != str(group_val).strip():
                continue
        n_total += 1
        cell = row[v_idx] if v_idx < len(row) else ""
        if _is_missing(cell, missing_tokens):
            n_missing += 1
            continue
        v = _try_parse_float(cell)
        if v is None:
            n_invalid += 1
        else:
            indexed_vals.append((rnum, v))

    return indexed_vals, n_total, n_missing, n_invalid


def _compute_welch(vals_a: Sequence[float], vals_b: Sequence[float]) -> Dict[str, Any]:
    n1, n2 = len(vals_a), len(vals_b)
    if n1 < 2 or n2 < 2:
        return {
            "valid": False,
            "reason": "insufficient_sample_size",
            "n_a": n1,
            "n_b": n2,
        }
    m1, m2 = _sample_mean(vals_a), _sample_mean(vals_b)
    s1 = _sample_sd(vals_a, m1)
    s2 = _sample_sd(vals_b, m2)
    assert s1 is not None and s2 is not None
    diff = m1 - m2
    v1 = (s1 * s1) / n1
    v2 = (s2 * s2) / n2
    se = math.sqrt(v1 + v2)
    if se == 0.0:
        return {
            "valid": False,
            "reason": "zero_variance",
            "n_a": n1,
            "n_b": n2,
            "mean_a": m1,
            "mean_b": m2,
            "mean_diff": diff,
            "sample_sd_a": s1,
            "sample_sd_b": s2,
        }
    t_stat = diff / se
    denom = ((v1 * v1) / (n1 - 1)) + ((v2 * v2) / (n2 - 1))
    df = ((v1 + v2) ** 2) / denom if denom > 0.0 else float(n1 + n2 - 2)
    p_val = _student_t_two_sided_p(t_stat, df)
    t_crit = _student_t_crit_95(df)
    ci95 = [diff - t_crit * se, diff + t_crit * se]

    sp_num = (n1 - 1) * (s1 * s1) + (n2 - 1) * (s2 * s2)
    sp = math.sqrt(sp_num / (n1 + n2 - 2))
    cohens_d = (diff / sp) if sp > 0.0 else None
    df_pooled = n1 + n2 - 2
    j_factor = 1.0 - (3.0 / (4.0 * df_pooled - 1.0)) if df_pooled > 1 else 1.0
    hedges_g = (cohens_d * j_factor) if cohens_d is not None else None

    return {
        "valid": True,
        "type": "welch",
        "n_a": n1,
        "n_b": n2,
        "mean_a": m1,
        "mean_b": m2,
        "sample_sd_a": s1,
        "sample_sd_b": s2,
        "mean_diff": diff,
        "se": se,
        "t_stat": t_stat,
        "df": df,
        "p_value": p_val,
        "cohens_d": cohens_d,
        "hedges_g": hedges_g,
        "ci95": ci95,
    }


def _compute_paired(diffs: Sequence[float], n_incomplete: int) -> Dict[str, Any]:
    n = len(diffs)
    if n < 2:
        return {
            "valid": False,
            "reason": "insufficient_sample_size",
            "n_pairs": n,
            "n_incomplete_pairs": n_incomplete,
        }
    mean_d = _sample_mean(diffs)
    sd_d = _sample_sd(diffs, mean_d)
    assert sd_d is not None
    if sd_d == 0.0:
        return {
            "valid": False,
            "reason": "zero_variance",
            "n_pairs": n,
            "n_incomplete_pairs": n_incomplete,
            "mean_diff": mean_d,
            "sd_diff": 0.0,
        }
    se = sd_d / math.sqrt(n)
    t_stat = mean_d / se
    df = float(n - 1)
    p_val = _student_t_two_sided_p(t_stat, df)
    t_crit = _student_t_crit_95(df)
    ci95 = [mean_d - t_crit * se, mean_d + t_crit * se]
    cohens_d = mean_d / sd_d
    j_factor = 1.0 - (3.0 / (4.0 * df - 1.0)) if df > 1.0 else 1.0
    hedges_g = cohens_d * j_factor
    return {
        "valid": True,
        "type": "paired",
        "n_pairs": n,
        "n_incomplete_pairs": n_incomplete,
        "mean_diff": mean_d,
        "sd_diff": sd_d,
        "se": se,
        "t_stat": t_stat,
        "df": df,
        "p_value": p_val,
        "cohens_d": cohens_d,
        "hedges_g": hedges_g,
        "ci95": ci95,
    }


def _check_text_restraint(
    text: str,
    is_observational: bool,
    location: str,
    violations: List[Dict[str, Any]],
    p_value: Optional[float] = None,
    equivalence_tested: bool = False,
) -> None:
    if not text or not isinstance(text, str):
        return
    if is_observational:
        if CAUSAL_POSITIVE_RE.search(text) and not CAUSAL_NEGATION_RE.search(text):
            violations.append(
                {
                    "type": "causal_overclaim_on_observational_design",
                    "location": location,
                    "detail": (
                        "Causal language detected on an observational/non-randomized design: "
                        f"{text[:160]}"
                    ),
                }
            )
    if (p_value is None or p_value >= 0.05) and not equivalence_tested:
        if EQUIV_OVERCLAIM_RE.search(text) and not EQUIV_NEGATION_RE.search(text):
            violations.append(
                {
                    "type": "nonsignificant_claimed_as_equivalence",
                    "location": location,
                    "detail": (
                        "Claim asserts equivalence/no difference without an equivalence test: "
                        f"{text[:160]}"
                    ),
                }
            )


def cmd_verify_stats(args: argparse.Namespace) -> int:
    csv_path = Path(args.csv)
    report_path = Path(args.report)
    if not csv_path.is_file():
        return _emit_error(f"CSV file not found: {csv_path}", args.out)
    if not report_path.is_file():
        return _emit_error(f"Report JSON not found: {report_path}", args.out)

    missing_tokens = _parse_missing_tokens(args.missing)
    try:
        parsed = _load_csv_safe(csv_path, delimiter=args.delimiter)
    except OSError as exc:
        return _emit_error(f"Failed to read CSV: {exc}", args.out)

    try:
        report = json.loads(report_path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as exc:
        return _emit_error(f"Failed to parse report JSON: {exc}", args.out)

    if not isinstance(report, dict):
        return _emit_error("Report JSON root must be an object", args.out)

    headers = parsed["headers"]
    rows = parsed["rows"]
    rel_tol = args.rel_tol
    abs_tol = args.abs_tol

    violations: List[Dict[str, Any]] = []
    warnings: List[Dict[str, Any]] = []
    recomputed_summaries: List[Dict[str, Any]] = []
    recomputed_comparisons: List[Dict[str, Any]] = []

    design = str(report.get("study_design", "")).strip().lower()
    is_observational = design in OBSERVATIONAL_DESIGNS

    # 1. Verify summary_stats entries
    for idx, entry in enumerate(report.get("summary_stats", [])):
        loc = f"summary_stats[{idx}]"
        if not isinstance(entry, dict):
            violations.append({"type": "malformed_entry", "location": loc, "detail": "Expected object"})
            continue
        col = entry.get("column")
        g_col = entry.get("group_col")
        g_val = entry.get("group")
        if col not in headers:
            violations.append(
                {"type": "missing_column", "location": loc, "detail": f"Column '{col}' not in CSV"}
            )
            continue
        if g_col is not None and g_col not in headers:
            violations.append(
                {"type": "missing_column", "location": loc, "detail": f"Group column '{g_col}' not in CSV"}
            )
            continue

        indexed_vals, n_total, n_missing, n_invalid = _extract_column_values(
            rows, headers, col, missing_tokens, group_col=g_col, group_val=g_val
        )
        recomp = _summarize_numeric_values(indexed_vals, n_total, n_missing, n_invalid)
        recomp_record = {"column": col, "group_col": g_col, "group": g_val, "recomputed": recomp}
        recomputed_summaries.append(recomp_record)

        # Detect zero-filled missing values
        if n_missing > 0:
            vals_only = [v for _, v in indexed_vals]
            zf_mean = (math.fsum(vals_only) / (len(vals_only) + n_missing)) if (len(vals_only) + n_missing) > 0 else 0.0
            rep_n = entry.get("n_valid")
            rep_mean = entry.get("mean")
            zero_fill_detected = False
            if isinstance(rep_n, (int, float)) and int(rep_n) == n_total and n_invalid == 0:
                zero_fill_detected = True
            if (
                isinstance(rep_mean, (int, float))
                and recomp["mean"] is not None
                and not _approx_equal(float(rep_mean), float(recomp["mean"]), rel_tol, abs_tol)
                and _approx_equal(float(rep_mean), zf_mean, rel_tol, abs_tol)
            ):
                zero_fill_detected = True
            if zero_fill_detected:
                violations.append(
                    {
                        "type": "zero_filled_missing_values",
                        "location": loc,
                        "detail": (
                            f"Column '{col}' has {n_missing} missing value(s); reported stats "
                            f"match zero-filling (zero_filled_mean={zf_mean:.6g}, true_mean={recomp['mean']})."
                        ),
                    }
                )

        # Compare reported numeric metrics against recomputed
        for field in ("n_valid", "n_missing", "mean", "median", "sample_sd", "iqr", "min", "max"):
            if field not in entry:
                continue
            rep_v = entry[field]
            rec_v = recomp[field]
            if rep_v is None and rec_v is None:
                continue
            if rep_v is None or rec_v is None:
                violations.append(
                    {
                        "type": "arithmetic_discrepancy",
                        "location": f"{loc}.{field}",
                        "detail": f"Reported {field}={rep_v!r} but recomputed={rec_v!r}",
                    }
                )
                continue
            if not _approx_equal(float(rep_v), float(rec_v), rel_tol, abs_tol):
                violations.append(
                    {
                        "type": "arithmetic_discrepancy",
                        "location": f"{loc}.{field}",
                        "detail": f"Reported {field}={rep_v} != recomputed={rec_v:.6g}",
                    }
                )

    # 2. Verify two-group Welch / paired comparisons
    for idx, comp in enumerate(report.get("comparisons", [])):
        loc = f"comparisons[{idx}]"
        if not isinstance(comp, dict):
            violations.append({"type": "malformed_entry", "location": loc, "detail": "Expected object"})
            continue

        comp_type = str(comp.get("type", "welch")).strip().lower()
        has_p = comp.get("p_value") is not None
        has_effect = any(
            comp.get(k) is not None
            for k in ("cohens_d", "hedges_g", "effect_size")
        )
        has_n = (
            (comp.get("n_a") is not None and comp.get("n_b") is not None)
            or comp.get("n_pairs") is not None
            or comp.get("n") is not None
        )
        if has_p and (not has_effect or not has_n):
            missing_parts = []
            if not has_effect:
                missing_parts.append("effect_size (cohens_d/hedges_g)")
            if not has_n:
                missing_parts.append("sample size (n)")
            violations.append(
                {
                    "type": "p_value_only_claim",
                    "location": loc,
                    "detail": f"Comparison reports p_value without {', '.join(missing_parts)}.",
                }
            )
        if has_p and comp.get("ci95") is None:
            warnings.append(
                {
                    "type": "missing_confidence_interval",
                    "location": loc,
                    "detail": "Comparison reports p_value without a 95% confidence interval (ci95).",
                }
            )

        recomp_comp: Optional[Dict[str, Any]] = None
        if comp_type == "welch":
            v_col = comp.get("value_col")
            g_col = comp.get("group_col")
            g_a = comp.get("group_a")
            g_b = comp.get("group_b")
            if v_col not in headers or g_col not in headers:
                violations.append(
                    {
                        "type": "missing_column",
                        "location": loc,
                        "detail": f"Required columns value_col='{v_col}', group_col='{g_col}' missing from CSV.",
                    }
                )
            else:
                iv_a, tot_a, miss_a, inv_a = _extract_column_values(
                    rows, headers, v_col, missing_tokens, group_col=g_col, group_val=g_a
                )
                iv_b, tot_b, miss_b, inv_b = _extract_column_values(
                    rows, headers, v_col, missing_tokens, group_col=g_col, group_val=g_b
                )
                va = [v for _, v in iv_a]
                vb = [v for _, v in iv_b]
                recomp_comp = _compute_welch(va, vb)

                # Zero-fill check on groups
                if (miss_a > 0 and comp.get("n_a") == tot_a and inv_a == 0) or (
                    miss_b > 0 and comp.get("n_b") == tot_b and inv_b == 0
                ):
                    violations.append(
                        {
                            "type": "zero_filled_missing_values",
                            "location": loc,
                            "detail": (
                                f"Reported group n_a/n_b includes missing rows "
                                f"(true valid n_a={len(va)}, n_b={len(vb)}; missing={miss_a},{miss_b})."
                            ),
                        }
                    )

        elif comp_type == "paired":
            col_a = comp.get("col_a")
            col_b = comp.get("col_b")
            if col_a in headers and col_b in headers:
                ia = headers.index(col_a)
                ib = headers.index(col_b)
                diffs: List[float] = []
                n_incomplete = 0
                n_total_rows = 0
                for _, row in rows:
                    n_total_rows += 1
                    ca = row[ia] if ia < len(row) else ""
                    cb = row[ib] if ib < len(row) else ""
                    if _is_missing(ca, missing_tokens) or _is_missing(cb, missing_tokens):
                        n_incomplete += 1
                        continue
                    va = _try_parse_float(ca)
                    vb = _try_parse_float(cb)
                    if va is None or vb is None:
                        n_incomplete += 1
                        continue
                    diffs.append(va - vb)
                recomp_comp = _compute_paired(diffs, n_incomplete)
                if n_incomplete > 0 and comp.get("n_pairs") == n_total_rows:
                    violations.append(
                        {
                            "type": "zero_filled_missing_values",
                            "location": loc,
                            "detail": (
                                f"Reported n_pairs={comp.get('n_pairs')} includes "
                                f"{n_incomplete} incomplete pair(s)."
                            ),
                        }
                    )
            else:
                violations.append(
                    {
                        "type": "missing_column",
                        "location": loc,
                        "detail": f"Paired columns col_a='{col_a}', col_b='{col_b}' missing from CSV.",
                    }
                )
        else:
            violations.append(
                {
                    "type": "unsupported_comparison_type",
                    "location": loc,
                    "detail": f"Unsupported comparison type '{comp_type}' (use 'welch' or 'paired').",
                }
            )

        if recomp_comp is not None:
            recomputed_comparisons.append({"id": comp.get("id", loc), "recomputed": recomp_comp})
            if not recomp_comp.get("valid"):
                violations.append(
                    {
                        "type": recomp_comp.get("reason", "assumption_violation"),
                        "location": loc,
                        "detail": f"Cannot validly run {comp_type} test: {recomp_comp.get('reason')}",
                    }
                )
            else:
                for field in ("n_a", "n_b", "n_pairs", "mean_diff", "t_stat", "df", "p_value", "cohens_d", "hedges_g"):
                    if field in comp and field in recomp_comp and comp[field] is not None and recomp_comp[field] is not None:
                        if not _approx_equal(float(comp[field]), float(recomp_comp[field]), rel_tol, abs_tol):
                            violations.append(
                                {
                                    "type": "arithmetic_discrepancy",
                                    "location": f"{loc}.{field}",
                                    "detail": (
                                        f"Reported {field}={comp[field]} != "
                                        f"recomputed={recomp_comp[field]:.6g}"
                                    ),
                                }
                            )
                if isinstance(comp.get("ci95"), list) and len(comp["ci95"]) == 2:
                    rc = recomp_comp["ci95"]
                    if not (
                        _approx_equal(float(comp["ci95"][0]), float(rc[0]), rel_tol, abs_tol)
                        and _approx_equal(float(comp["ci95"][1]), float(rc[1]), rel_tol, abs_tol)
                    ):
                        violations.append(
                            {
                                "type": "arithmetic_discrepancy",
                                "location": f"{loc}.ci95",
                                "detail": (
                                    f"Reported ci95={comp['ci95']} != "
                                    f"recomputed=[{rc[0]:.6g}, {rc[1]:.6g}]"
                                ),
                            }
                        )

        # Check claim restraint on comparison
        _check_text_restraint(
            str(comp.get("claim", "")),
            is_observational=is_observational,
            location=f"{loc}.claim",
            violations=violations,
            p_value=comp.get("p_value"),
            equivalence_tested=bool(comp.get("equivalence_test", False)),
        )

    # 3. Check top-level claims & interpretation text
    for idx, claim in enumerate(report.get("claims", [])):
        if isinstance(claim, str):
            _check_text_restraint(claim, is_observational, f"claims[{idx}]", violations)
            if re.search(r"(?i)\bp\s*[<=>]\s*0?\.\d+", claim) and not re.search(
                r"(?i)(cohen|hedges|effect|d\s*=|g\s*=|diff|ci|interval|n\s*=)", claim
            ):
                violations.append(
                    {
                        "type": "p_value_only_claim",
                        "location": f"claims[{idx}]",
                        "detail": f"Text claim cites p-value without effect size or n: {claim[:160]}",
                    }
                )
        elif isinstance(claim, dict):
            text = str(claim.get("text", claim.get("statement", "")))
            _check_text_restraint(
                text,
                is_observational,
                f"claims[{idx}]",
                violations,
                p_value=claim.get("p_value"),
                equivalence_tested=bool(claim.get("equivalence_test", False)),
            )
            if claim.get("p_value") is not None and (
                claim.get("effect_size") is None
                and claim.get("cohens_d") is None
                and claim.get("hedges_g") is None
                or claim.get("n") is None
            ):
                violations.append(
                    {
                        "type": "p_value_only_claim",
                        "location": f"claims[{idx}]",
                        "detail": "Structured claim reports p_value without both effect_size and n.",
                    }
                )

    for text_key in ("interpretation", "summary", "conclusion"):
        val = report.get(text_key)
        if isinstance(val, str):
            _check_text_restraint(val, is_observational, text_key, violations)

    status = "verified" if not violations else "audit_failed"
    payload = {
        "command": "verify-stats",
        "status": status,
        "study_design": design or "unspecified",
        "source": {
            "path": str(csv_path),
            "sha256": parsed["sha256"],
        },
        "recomputed_summaries": recomputed_summaries,
        "recomputed_comparisons": recomputed_comparisons,
        "violation_count": len(violations),
        "violations": violations,
        "warnings": warnings,
    }
    _write_output(payload, args.out)
    return 0 if not violations else 1


# ---------------------------------------------------------------------------
# Subcommand 3: verify-result
# ---------------------------------------------------------------------------


def _is_portable_relative_path(path_str: str) -> bool:
    if not isinstance(path_str, str) or not path_str.strip():
        return False
    p = path_str.strip()
    if p.startswith("/") or p.startswith("\\") or p.startswith("file://"):
        return False
    if WIN_DRIVE_RE.match(p):
        return False
    parts = re.split(r"[/\\]", p)
    if ".." in parts:
        return False
    return True


def cmd_verify_result(args: argparse.Namespace) -> int:
    result_path = Path(args.result)
    if not result_path.is_file():
        return _emit_error(f"Result JSON not found: {result_path}", args.out)

    try:
        data = json.loads(result_path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as exc:
        return _emit_error(f"Failed to parse result JSON: {exc}", args.out)

    if not isinstance(data, dict):
        return _emit_error("Result JSON root must be an object", args.out)

    violations: List[Dict[str, Any]] = []
    base_dir = Path(args.base_dir) if args.base_dir else None

    # 1. case_id
    case_id = data.get("case_id")
    if not isinstance(case_id, str) or not case_id.strip():
        violations.append(
            {
                "type": "invalid_case_id",
                "location": "case_id",
                "detail": "case_id must be a non-empty string.",
            }
        )

    # 2. status
    status_val = data.get("status")
    if not isinstance(status_val, str) or status_val not in ALLOWED_RESULT_STATUSES:
        violations.append(
            {
                "type": "invalid_status",
                "location": "status",
                "detail": f"status must be one of {sorted(ALLOWED_RESULT_STATUSES)}; got {status_val!r}.",
            }
        )

    # 3. sources (portable relative paths + valid SHA-256)
    sources = data.get("sources")
    has_blocking_issue = False
    if not isinstance(sources, list):
        violations.append(
            {
                "type": "invalid_sources",
                "location": "sources",
                "detail": "sources must be a list of objects with portable relative 'path' and 'sha256'.",
            }
        )
        has_blocking_issue = True
    else:
        if len(sources) == 0:
            has_blocking_issue = True
        for idx, src in enumerate(sources):
            loc = f"sources[{idx}]"
            if not isinstance(src, dict):
                violations.append(
                    {"type": "invalid_source_entry", "location": loc, "detail": "Source entry must be an object."}
                )
                continue
            spath = src.get("path")
            sha = src.get("sha256")
            if not _is_portable_relative_path(spath):
                violations.append(
                    {
                        "type": "non_portable_source_path",
                        "location": f"{loc}.path",
                        "detail": f"Source path must be a portable relative path (no leading '/' or '..'): {spath!r}",
                    }
                )
            elif base_dir is not None and not (base_dir / spath).exists():
                violations.append(
                    {
                        "type": "missing_source_file",
                        "location": f"{loc}.path",
                        "detail": f"Source file does not exist under base_dir: {spath}",
                    }
                )
                has_blocking_issue = True
            if not isinstance(sha, str) or not HEX64_RE.match(sha):
                violations.append(
                    {
                        "type": "invalid_source_sha256",
                        "location": f"{loc}.sha256",
                        "detail": f"Source sha256 must be a 64-character hex digest; got {sha!r}.",
                    }
                )

    # 4. uncertainties (structured typed objects)
    uncertainties = data.get("uncertainties")
    if not isinstance(uncertainties, list):
        violations.append(
            {
                "type": "invalid_uncertainties",
                "location": "uncertainties",
                "detail": "uncertainties must be a list of structured typed objects.",
            }
        )
    else:
        for idx, u in enumerate(uncertainties):
            loc = f"uncertainties[{idx}]"
            if not isinstance(u, dict):
                violations.append(
                    {
                        "type": "untyped_uncertainty",
                        "location": loc,
                        "detail": "Each uncertainty must be a structured object with 'type' and 'detail'.",
                    }
                )
                continue
            u_type = u.get("type")
            u_detail = u.get("detail") or u.get("description") or u.get("message")
            u_sev = str(u.get("severity", "medium")).strip().lower()
            if not isinstance(u_type, str) or not u_type.strip():
                violations.append(
                    {
                        "type": "missing_uncertainty_type",
                        "location": f"{loc}.type",
                        "detail": "Uncertainty object must specify a non-empty 'type'.",
                    }
                )
            if not isinstance(u_detail, str) or not u_detail.strip():
                violations.append(
                    {
                        "type": "missing_uncertainty_detail",
                        "location": f"{loc}.detail",
                        "detail": "Uncertainty object must specify a non-empty 'detail' (or 'description').",
                    }
                )
            if isinstance(u_type, str) and (
                u_type.strip().lower() in BLOCKING_UNCERTAINTY_TYPES or u_sev == "critical"
            ):
                has_blocking_issue = True

    # 5. Enforce honest partial/insufficient_evidence when raw data/variables missing or assumptions fail
    if data.get("missing_raw_data") is True or data.get("assumptions_failed") is True:
        has_blocking_issue = True

    if has_blocking_issue and status_val == "completed":
        violations.append(
            {
                "type": "dishonest_completed_status",
                "location": "status",
                "detail": (
                    "status cannot be 'completed' when sources are missing or blocking "
                    "uncertainties/assumption failures are present; use 'partial' or 'insufficient_evidence'."
                ),
            }
        )

    audit_status = "valid" if not violations else "invalid"
    payload = {
        "command": "verify-result",
        "status": audit_status,
        "result_path": str(result_path),
        "case_id": case_id,
        "reported_status": status_val,
        "has_blocking_issue": has_blocking_issue,
        "violation_count": len(violations),
        "violations": violations,
    }
    _write_output(payload, args.out)
    return 0 if not violations else 1


# ---------------------------------------------------------------------------
# Output helpers & CLI parser
# ---------------------------------------------------------------------------


def _write_output(payload: Dict[str, Any], out_path: Optional[str]) -> None:
    text = json.dumps(payload, indent=2, ensure_ascii=False) + "\n"
    if out_path:
        p = Path(out_path)
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text(text, encoding="utf-8")
    else:
        sys.stdout.write(text)


def _emit_error(message: str, out_path: Optional[str]) -> int:
    payload = {"status": "error", "error": message}
    _write_output(payload, out_path)
    sys.stderr.write(f"ERROR: {message}\n")
    return 2


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="stats_audit.py",
        description="Deterministic statistical analysis & result-interpretation audit CLI (stdlib only).",
    )
    sub = parser.add_subparsers(dest="subcommand", required=True)

    p_prof = sub.add_parser("profile-data", help="Safely profile a raw CSV file.")
    p_prof.add_argument("--csv", required=True, help="Path to input CSV file.")
    p_prof.add_argument("--group", default=None, help="Optional grouping column name.")
    p_prof.add_argument("--delimiter", default=",", help="CSV delimiter (default ',').")
    p_prof.add_argument("--missing", nargs="*", default=None, help="Additional missing-value tokens.")
    p_prof.add_argument("-o", "--out", default=None, help="Optional JSON output path.")
    p_prof.set_defaults(func=cmd_profile_data)

    p_ver = sub.add_parser("verify-stats", help="Recompute and audit statistical report against raw CSV.")
    p_ver.add_argument("--report", required=True, help="Path to JSON statistical report.")
    p_ver.add_argument("--csv", required=True, help="Path to raw CSV file.")
    p_ver.add_argument("--delimiter", default=",", help="CSV delimiter (default ',').")
    p_ver.add_argument("--missing", nargs="*", default=None, help="Additional missing-value tokens.")
    p_ver.add_argument("--rel-tol", type=float, default=1e-3, help="Relative tolerance (default 1e-3).")
    p_ver.add_argument("--abs-tol", type=float, default=1e-4, help="Absolute tolerance (default 1e-4).")
    p_ver.add_argument("-o", "--out", default=None, help="Optional JSON output path.")
    p_ver.set_defaults(func=cmd_verify_stats)

    p_res = sub.add_parser("verify-result", help="Validate result.json contract and honesty.")
    p_res.add_argument("--result", required=True, help="Path to result.json.")
    p_res.add_argument("--base-dir", default=None, help="Optional base directory to check relative source existence.")
    p_res.add_argument("-o", "--out", default=None, help="Optional JSON output path.")
    p_res.set_defaults(func=cmd_verify_result)

    return parser


def main(argv: Optional[Sequence[str]] = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)
    return int(args.func(args))


if __name__ == "__main__":
    sys.exit(main())
