#!/usr/bin/env python3
"""Zero-dependency statistical analysis & result audit CLI (Python 3.9+ stdlib).

Three deterministic audit gates (contract-friendly & non-blocking by default;
pass --strict to exit 2 on audit errors):
  profile-data   Safely profile a raw CSV or SQLite table (SHA-256, exact
                 n_total/n_valid/n_missing/n_invalid/duplicates, mean, median,
                 singleton-safe sample SD, IQR, min/max, Tukey outliers,
                 skewness, excess kurtosis, Jarque-Bera normality check,
                 Brown-Forsythe homoscedasticity check, and non-UTF-8/ragged
                 row logging).
  verify-stats   Deterministically recompute descriptive stats and inferential
                 tests (welch, paired, anova + Holm pairwise post-hoc Welch /
                 Mann-Whitney, post_hoc, mann_whitney, pearson, spearman, ols)
                 with effect sizes, 95% CIs, and multiple-testing corrections
                 (Bonferroni, Holm-Bonferroni, BH-FDR); enforce native numeric
                 JSON fields, assumption checks, test-selection justification,
                 anti-p-hacking/anti-fabrication gates, and restrained wording.
  verify-result  Validate result.json contract without rejecting native Harbor
                 output_contract schemas: accepts /input/... and /app/... paths
                 alongside relative POSIX paths, plain-string or object
                 sources[] and uncertainties[], verifies optional 64-hex SHA-256
                 when declared, checks native numeric JSON fields, narrative
                 restraint, and blocking-uncertainty honesty.
"""

from __future__ import annotations

import argparse
import csv
import hashlib
import io
import json
import math
import re
import sqlite3
import sys
from pathlib import Path
from typing import Any, Dict, List, Optional, Sequence, Set, Tuple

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

BLOCKING_UNCERTAINTY_CATEGORIES = {
    "missing_raw_data",
    "missing_variable",
    "missing_column",
    "missing_columns",
    "missing_units",
    "assumption_violation",
    "zero_variance",
    "insufficient_sample_size",
    "insufficient_power",
    "data_corruption",
    "unverified_source",
    "database_error",
}

ALLOWED_SEVERITIES = {"low", "medium", "high", "critical", "blocking"}
BLOCKING_SEVERITIES = {"high", "critical", "blocking"}

ALLOWED_RESULT_STATUSES = {
    "completed",
    "partial",
    "insufficient_evidence",
    "failed",
    "ok",
    "success",
    "error",
}

COMPLETED_LIKE_STATUSES = {"completed", "ok", "success"}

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

SIGNIFICANCE_POSITIVE_RE = re.compile(
    r"(?i)(?:\b(?:statistically\s+significant|significant\s+(?:difference|effect|association|increase|decrease|correlation|slope|trend)|"
    r"significantly\s+(?:higher|lower|greater|different|associated|correlated|predicted))\b|"
    r"具有统计学显著|统计显著差异|显著高于|显著低于)"
)

SIGNIFICANCE_NEGATION_RE = re.compile(
    r"(?i)(?:\b(?:not\s+statistically\s+significant|no\s+statistically\s+significant|"
    r"non-?significant|not\s+significant|did\s+not\s+reach\s+(?:statistical\s+)?significance|"
    r"fails?\s+to\s+reach\s+significance|lost\s+significance)\b|"
    r"不具有统计学显著|无统计学显著|未达到显著|不显著)"
)

CI_INDIVIDUAL_RANGE_RE = re.compile(
    r"(?i)(?:95%\s*(?:ci|confidence\s+interval)[^.]{0,80}\b(?:individual|patients?|subjects?|observations?|samples?)\s+"
    r"(?:fall|lie|range|values?)\s+(?:within|between)|"
    r"95%\s*of\s+(?:individual|patients?|subjects?|observations?)\s+(?:fall|lie|are)\s+(?:within|between)|"
    r"置信区间表示个体取值范围|95%的个体落在置信区间内)"
)

CI_INDIVIDUAL_NEGATION_RE = re.compile(
    r"(?i)(?:\bnot\s+(?:the\s+)?(?:range|spread)\s+of\s+individual|"
    r"rather\s+than\s+(?:the\s+)?(?:range|spread)\s+of\s+individual|"
    r"而非个体取值范围|不是个体取值范围)"
)

HEX64_RE = re.compile(r"^[0-9a-fA-F]{64}$")
WIN_DRIVE_RE = re.compile(r"^[A-Za-z]:")


# ---------------------------------------------------------------------------
# Pure-stdlib math helpers (quantiles, normality, t, F, z, multiple testing)
# ---------------------------------------------------------------------------


def _sha256_bytes(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def _is_native_number(val: Any) -> bool:
    return isinstance(val, (int, float)) and not isinstance(val, bool)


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


def _skewness_kurtosis_jb(vals: Sequence[float], mean: float, sd: Optional[float]) -> Dict[str, Any]:
    n = len(vals)
    if n < 3 or sd is None or sd == 0.0:
        return {
            "skewness": None,
            "excess_kurtosis": None,
            "jarque_bera_stat": None,
            "jarque_bera_p": None,
            "normality_flag": "insufficient_or_zero_variance",
        }
    m2 = math.fsum((x - mean) ** 2 for x in vals) / n
    m3 = math.fsum((x - mean) ** 3 for x in vals) / n
    m4 = math.fsum((x - mean) ** 4 for x in vals) / n
    if m2 <= 0.0:
        return {
            "skewness": None,
            "excess_kurtosis": None,
            "jarque_bera_stat": None,
            "jarque_bera_p": None,
            "normality_flag": "insufficient_or_zero_variance",
        }
    g1_raw = m3 / (m2 ** 1.5)
    skew = (math.sqrt(n * (n - 1)) / (n - 2)) * g1_raw

    excess_kurt: Optional[float] = None
    jb_stat: Optional[float] = None
    jb_p: Optional[float] = None
    if n >= 4:
        k_raw = (m4 / (m2 * m2)) - 3.0
        excess_kurt = ((n - 1) / ((n - 2) * (n - 3))) * ((n + 1) * k_raw + 6.0)
        jb_stat = (n / 6.0) * (g1_raw * g1_raw + 0.25 * (k_raw * k_raw))
        jb_p = math.exp(-0.5 * jb_stat)

    if n < 8:
        flag = "small_sample"
    elif (jb_p is not None and jb_p < 0.05) or abs(skew) > 2.0:
        flag = "non_normal_suspected"
    else:
        flag = "normal_plausible"

    return {
        "skewness": skew,
        "excess_kurtosis": excess_kurt,
        "jarque_bera_stat": jb_stat,
        "jarque_bera_p": jb_p,
        "normality_flag": flag,
    }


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
    if df <= 0.0:
        return float("nan")
    if math.isinf(t_stat):
        return 0.0
    x = df / (df + t_stat * t_stat)
    p = _reg_inc_beta(0.5 * df, 0.5, x)
    return max(0.0, min(1.0, p))


def _f_upper_tail_p(f_stat: float, df1: float, df2: float) -> float:
    """Exact upper-tail p-value P(F_{df1, df2} >= f_stat)."""
    if df1 <= 0.0 or df2 <= 0.0 or f_stat < 0.0:
        return float("nan")
    if f_stat == 0.0:
        return 1.0
    if math.isinf(f_stat):
        return 0.0
    x = df2 / (df2 + df1 * f_stat)
    p = _reg_inc_beta(0.5 * df2, 0.5 * df1, x)
    return max(0.0, min(1.0, p))


def _normal_two_sided_p(z_stat: float) -> float:
    if math.isinf(z_stat):
        return 0.0
    return max(0.0, min(1.0, math.erfc(abs(z_stat) / math.sqrt(2.0))))


def _chi2_upper_tail_p(x: float, df: float) -> float:
    """Exact upper-tail chi-square p-value P(Chi2_df >= x) via regularized upper incomplete gamma Q(df/2, x/2)."""
    if df <= 0.0 or x < 0.0:
        return float("nan")
    if x == 0.0:
        return 1.0
    if math.isinf(x):
        return 0.0
    a = 0.5 * df
    z = 0.5 * x
    log_prefactor = -z + a * math.log(z) - math.lgamma(a)
    if z < a + 1.0:
        # Series expansion for lower regularized gamma P(a, z)
        ap = a
        term = 1.0 / a
        total = term
        for _ in range(300):
            ap += 1.0
            term *= z / ap
            total += term
            if abs(term) < abs(total) * 1.0e-13:
                break
        p_lower = total * math.exp(log_prefactor)
        return max(0.0, min(1.0, 1.0 - p_lower))
    # Continued fraction (Lentz) for upper regularized gamma Q(a, z)
    fpmin = 1.0e-30
    b = z + 1.0 - a
    c = 1.0 / fpmin
    d = 1.0 / b
    h = d
    for i in range(1, 301):
        an = -i * (i - a)
        b += 2.0
        d = an * d + b
        if abs(d) < fpmin:
            d = fpmin
        c = b + an / c
        if abs(c) < fpmin:
            c = fpmin
        d = 1.0 / d
        delta = d * c
        h *= delta
        if abs(delta - 1.0) < 1.0e-13:
            break
    q_upper = math.exp(log_prefactor) * h
    return max(0.0, min(1.0, q_upper))


def _student_t_crit_95(df: float) -> float:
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


def _rank_average_ties(vals: Sequence[float]) -> Tuple[List[float], List[int]]:
    """Return 1-based average ranks and tie group sizes."""
    indexed = sorted(enumerate(vals), key=lambda kv: kv[1])
    n = len(vals)
    ranks = [0.0] * n
    tie_sizes: List[int] = []
    i = 0
    while i < n:
        j = i + 1
        while j < n and indexed[j][1] == indexed[i][1]:
            j += 1
        count = j - i
        if count > 1:
            tie_sizes.append(count)
        avg_rank = 0.5 * ((i + 1) + j)
        for k in range(i, j):
            ranks[indexed[k][0]] = avg_rank
        i = j
    return ranks, tie_sizes


def _adjust_p_values(p_values: Sequence[float], method: str) -> List[float]:
    m = len(p_values)
    if m == 0:
        return []
    meth = method.strip().lower().replace("-", "_")
    if meth in ("bonferroni", "bonf"):
        return [min(1.0, p * m) for p in p_values]
    if meth in ("holm", "holm_bonferroni"):
        order = sorted(range(m), key=lambda i: p_values[i])
        adj = [0.0] * m
        running_max = 0.0
        for rank_idx, orig_idx in enumerate(order):
            val = min(1.0, p_values[orig_idx] * (m - rank_idx))
            running_max = max(running_max, val)
            adj[orig_idx] = running_max
        return adj
    if meth in ("bh", "bh_fdr", "fdr_bh", "benjamini_hochberg", "fdr"):
        order = sorted(range(m), key=lambda i: p_values[i])
        adj = [0.0] * m
        running_min = 1.0
        for rank_idx in range(m - 1, -1, -1):
            orig_idx = order[rank_idx]
            val = min(1.0, p_values[orig_idx] * m / (rank_idx + 1))
            running_min = min(running_min, val)
            adj[orig_idx] = running_min
        return adj
    raise ValueError(f"Unsupported multiple-testing method: {method}")


# ---------------------------------------------------------------------------
# Safe CSV & SQLite loaders (never crash on non-UTF-8 bytes or ragged rows)
# ---------------------------------------------------------------------------


def _parse_missing_tokens(raw_tokens: Optional[List[str]]) -> Set[str]:
    tokens = set(DEFAULT_MISSING_TOKENS)
    if raw_tokens:
        for tok in raw_tokens:
            tokens.add(tok.strip().lower())
    return tokens


def _is_missing(cell: Optional[str], missing_tokens: Set[str]) -> bool:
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


def _load_csv_safe(csv_path: Path, delimiter: str = ",") -> Dict[str, Any]:
    raw_bytes = csv_path.read_bytes()
    sha256 = _sha256_bytes(raw_bytes)
    size_bytes = len(raw_bytes)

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
            "source_kind": "csv",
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
    seen_h: Set[str] = set()
    dup_headers: List[str] = []
    for h in headers:
        if h in seen_h:
            dup_headers.append(h)
        seen_h.add(h)

    n_cols = len(headers)
    rows: List[Tuple[int, List[str]]] = []
    ragged_rows: List[Dict[str, Any]] = []
    seen_row_tuples: Set[Tuple[str, ...]] = set()
    duplicate_row_count = 0

    for row_idx, raw_row in enumerate(all_rows[1:], start=2):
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
        "source_kind": "csv",
        "sha256": sha256,
        "size_bytes": size_bytes,
        "headers": headers,
        "rows": rows,
        "encoding_anomalies": encoding_anomalies,
        "ragged_rows": ragged_rows,
        "duplicate_row_count": duplicate_row_count,
        "duplicate_headers": dup_headers,
    }


def _load_sqlite_safe(db_path: Path, table_name: Optional[str]) -> Dict[str, Any]:
    raw_bytes = db_path.read_bytes()
    sha256 = _sha256_bytes(raw_bytes)
    size_bytes = len(raw_bytes)

    uri = f"file:{db_path.resolve().as_posix()}?mode=ro"
    conn = sqlite3.connect(uri, uri=True)
    try:
        cur = conn.cursor()
        tables = [
            r[0]
            for r in cur.execute(
                "SELECT name FROM sqlite_master WHERE type IN ('table', 'view') "
                "AND name NOT LIKE 'sqlite_%' ORDER BY name"
            ).fetchall()
        ]
        if not tables:
            return {
                "source_kind": "sqlite",
                "sha256": sha256,
                "size_bytes": size_bytes,
                "tables": [],
                "table": table_name,
                "headers": [],
                "rows": [],
                "encoding_anomalies": [],
                "ragged_rows": [],
                "duplicate_row_count": 0,
                "duplicate_headers": [],
            }
        chosen = table_name or tables[0]
        if chosen not in tables:
            raise ValueError(f"Table '{chosen}' not found in SQLite DB. Available: {tables}")
        quoted = '"' + chosen.replace('"', '""') + '"'
        cur.execute(f"SELECT * FROM {quoted}")
        headers = [desc[0] for desc in (cur.description or [])]
        raw_rows = cur.fetchall()
    finally:
        conn.close()

    rows: List[Tuple[int, List[str]]] = []
    seen_row_tuples: Set[Tuple[str, ...]] = set()
    duplicate_row_count = 0
    for idx, r in enumerate(raw_rows, start=1):
        str_row = ["" if v is None else str(v) for v in r]
        rt = tuple(str_row)
        if rt in seen_row_tuples:
            duplicate_row_count += 1
        else:
            seen_row_tuples.add(rt)
        rows.append((idx, str_row))

    return {
        "source_kind": "sqlite",
        "sha256": sha256,
        "size_bytes": size_bytes,
        "tables": tables,
        "table": chosen,
        "headers": headers,
        "rows": rows,
        "encoding_anomalies": [],
        "ragged_rows": [],
        "duplicate_row_count": duplicate_row_count,
        "duplicate_headers": [],
    }


def _load_data_source(args: argparse.Namespace) -> Tuple[Optional[Dict[str, Any]], Optional[str], Optional[Path]]:
    csv_arg = getattr(args, "csv", None)
    sqlite_arg = getattr(args, "sqlite", None)
    if bool(csv_arg) == bool(sqlite_arg):
        return None, "Provide exactly one of --csv or --sqlite.", None
    if csv_arg:
        p = Path(csv_arg)
        if not p.is_file():
            return None, f"CSV file not found: {p}", None
        try:
            return _load_csv_safe(p, delimiter=args.delimiter), None, p
        except OSError as exc:
            return None, f"Failed to read CSV: {exc}", None
    p = Path(sqlite_arg)
    if not p.is_file():
        return None, f"SQLite file not found: {p}", None
    try:
        return _load_sqlite_safe(p, table_name=getattr(args, "table", None)), None, p
    except (OSError, sqlite3.Error, ValueError) as exc:
        return None, f"Failed to read SQLite database: {exc}", None


# ---------------------------------------------------------------------------
# Profiling & assumption diagnostics
# ---------------------------------------------------------------------------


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
            "normality": _skewness_kurtosis_jb([], 0.0, None),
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
    norm = _skewness_kurtosis_jb(vals, mean, sd)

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
        "normality": norm,
        "outlier_flags": {
            "method": "tukey_1.5_iqr",
            "count": len(flagged_rows),
            "lower_fence": lower_fence,
            "upper_fence": upper_fence,
            "flagged_rows": flagged_rows[:50],
        },
    }


def _compute_anova_raw(groups: Dict[str, Sequence[float]]) -> Dict[str, Any]:
    valid_groups = {k: list(v) for k, v in groups.items() if len(v) >= 2}
    k = len(valid_groups)
    n_total = sum(len(v) for v in valid_groups.values())
    if k < 2 or n_total <= k:
        return {
            "valid": False,
            "reason": "insufficient_sample_size",
            "k_groups": k,
            "n_total": n_total,
        }
    all_vals = [x for vals in valid_groups.values() for x in vals]
    grand_mean = _sample_mean(all_vals)
    ss_between = math.fsum(
        len(vals) * ((_sample_mean(vals) - grand_mean) ** 2)
        for vals in valid_groups.values()
    )
    ss_within = math.fsum(
        math.fsum((x - _sample_mean(vals)) ** 2 for x in vals)
        for vals in valid_groups.values()
    )
    df_between = float(k - 1)
    df_within = float(n_total - k)
    ms_between = ss_between / df_between
    ms_within = ss_within / df_within
    ss_total = ss_between + ss_within
    if ms_within == 0.0:
        return {
            "valid": False,
            "reason": "zero_variance",
            "k_groups": k,
            "n_total": n_total,
            "df_between": df_between,
            "df_within": df_within,
        }
    f_stat = ms_between / ms_within
    p_val = _f_upper_tail_p(f_stat, df_between, df_within)
    eta_sq = (ss_between / ss_total) if ss_total > 0.0 else 0.0
    omega_sq = (
        max(0.0, (ss_between - df_between * ms_within) / (ss_total + ms_within))
        if (ss_total + ms_within) > 0.0
        else 0.0
    )
    return {
        "valid": True,
        "type": "anova",
        "k_groups": k,
        "n_total": n_total,
        "group_ns": {g: len(v) for g, v in sorted(valid_groups.items())},
        "f_stat": f_stat,
        "df_between": df_between,
        "df_within": df_within,
        "p_value": p_val,
        "eta_squared": eta_sq,
        "omega_squared": omega_sq,
    }


def _compute_welch_anova(groups: Dict[str, Sequence[float]]) -> Dict[str, Any]:
    """Pure-stdlib Welch's unequal-variance one-way ANOVA (Welch 1951)."""
    valid_groups = {k: list(v) for k, v in groups.items() if len(v) >= 2}
    k = len(valid_groups)
    n_total = sum(len(v) for v in valid_groups.values())
    if k < 2 or n_total <= k:
        return {
            "valid": False,
            "reason": "insufficient_sample_size",
            "type": "welch_anova",
            "k_groups": k,
            "n_total": n_total,
        }
    ns: List[int] = []
    means: List[float] = []
    weights: List[float] = []
    for g in sorted(valid_groups.keys()):
        vals = valid_groups[g]
        n_i = len(vals)
        m_i = _sample_mean(vals)
        sd_i = _sample_sd(vals, m_i)
        if sd_i is None or sd_i == 0.0:
            return {
                "valid": False,
                "reason": "zero_variance",
                "type": "welch_anova",
                "k_groups": k,
                "n_total": n_total,
                "group_ns": {grp: len(v) for grp, v in sorted(valid_groups.items())},
            }
        var_i = sd_i * sd_i
        ns.append(n_i)
        means.append(m_i)
        weights.append(n_i / var_i)

    w_sum = math.fsum(weights)
    grand_w_mean = math.fsum(w * m for w, m in zip(weights, means)) / w_sum
    num = math.fsum(w * ((m - grand_w_mean) ** 2) for w, m in zip(weights, means)) / (k - 1.0)
    lam = math.fsum(((1.0 - (w / w_sum)) ** 2) / (n_i - 1.0) for w, n_i in zip(weights, ns))
    denom = 1.0 + (2.0 * (k - 2.0) / (k * k - 1.0)) * lam
    f_stat = num / denom
    df1 = float(k - 1)
    df2 = ((k * k - 1.0) / (3.0 * lam)) if lam > 0.0 else float("inf")
    p_val = _f_upper_tail_p(f_stat, df1, df2)
    return {
        "valid": True,
        "type": "welch_anova",
        "k_groups": k,
        "n_total": n_total,
        "group_ns": {g: len(v) for g, v in sorted(valid_groups.items())},
        "f_stat": f_stat,
        "df1": df1,
        "df2": df2,
        "p_value": p_val,
    }


def _compute_kruskal_wallis(groups: Dict[str, Sequence[float]]) -> Dict[str, Any]:
    """Pure-stdlib tie-corrected Kruskal-Wallis H test across k >= 2 independent groups."""
    valid_groups = {k: list(v) for k, v in groups.items() if len(v) >= 1}
    k = len(valid_groups)
    n_total = sum(len(v) for v in valid_groups.values())
    if k < 2 or n_total <= k:
        return {
            "valid": False,
            "reason": "insufficient_sample_size",
            "type": "kruskal_wallis",
            "k_groups": k,
            "n_total": n_total,
        }
    ordered_names = sorted(valid_groups.keys())
    all_vals: List[float] = []
    slices: List[Tuple[str, int, int]] = []
    pos = 0
    for g in ordered_names:
        vals = valid_groups[g]
        all_vals.extend(vals)
        slices.append((g, pos, pos + len(vals)))
        pos += len(vals)

    ranks, tie_sizes = _rank_average_ties(all_vals)
    sum_r2_over_n = math.fsum(
        (math.fsum(ranks[start:end]) ** 2) / (end - start)
        for _, start, end in slices
    )
    h_raw = (12.0 / (n_total * (n_total + 1.0))) * sum_r2_over_n - 3.0 * (n_total + 1.0)
    tie_corr_sum = math.fsum(t * t * t - t for t in tie_sizes)
    denom = 1.0 - (tie_corr_sum / (n_total * n_total * n_total - n_total))
    if denom <= 0.0:
        return {
            "valid": False,
            "reason": "zero_variance",
            "type": "kruskal_wallis",
            "k_groups": k,
            "n_total": n_total,
            "group_ns": {g: len(v) for g, v in sorted(valid_groups.items())},
        }
    h_stat = max(0.0, h_raw / denom)
    df = float(k - 1)
    p_val = _chi2_upper_tail_p(h_stat, df)
    epsilon_sq = max(0.0, (h_stat - k + 1.0) / (n_total - k)) if n_total > k else 0.0
    return {
        "valid": True,
        "type": "kruskal_wallis",
        "k_groups": k,
        "n_total": n_total,
        "group_ns": {g: len(v) for g, v in sorted(valid_groups.items())},
        "h_stat": h_stat,
        "df": df,
        "p_value": p_val,
        "tie_correction_factor": denom,
        "epsilon_squared": epsilon_sq,
    }


def _compute_brown_forsythe(groups: Dict[str, Sequence[float]]) -> Dict[str, Any]:
    """Brown-Forsythe homoscedasticity test (ANOVA on absolute deviations from group medians)."""
    valid_groups = {k: list(v) for k, v in groups.items() if len(v) >= 2}
    if len(valid_groups) < 2:
        return {"valid": False, "reason": "insufficient_groups"}
    sds = []
    abs_devs: Dict[str, List[float]] = {}
    for g, vals in valid_groups.items():
        sd = _sample_sd(vals)
        if sd is not None:
            sds.append(sd)
        med = _quantile_sorted(sorted(vals), 0.5)
        abs_devs[g] = [abs(x - med) for x in vals]
    var_ratio: Optional[float] = None
    if sds:
        min_var = min(s * s for s in sds)
        max_var = max(s * s for s in sds)
        var_ratio = (max_var / min_var) if min_var > 0.0 else None
    bf = _compute_anova_raw(abs_devs)
    if not bf.get("valid"):
        return {
            "valid": False,
            "reason": bf.get("reason", "zero_variance"),
            "variance_ratio": var_ratio,
        }
    return {
        "valid": True,
        "method": "brown_forsythe_median_levene",
        "f_stat": bf["f_stat"],
        "df_between": bf["df_between"],
        "df_within": bf["df_within"],
        "p_value": bf["p_value"],
        "variance_ratio": var_ratio,
        "homoscedastic_at_0_05": bf["p_value"] >= 0.05,
    }


def _profile_column(
    rows: Sequence[Tuple[int, List[str]]],
    col_idx: int,
    missing_tokens: Set[str],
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
    missing_tokens = _parse_missing_tokens(args.missing)
    parsed, err, src_path = _load_data_source(args)
    if err or parsed is None or src_path is None:
        return _emit_error(err or "Failed to load data source", args.out)

    headers = parsed["headers"]
    rows = parsed["rows"]

    if parsed["duplicate_headers"]:
        return _emit_error(
            f"Duplicate header names detected: {parsed['duplicate_headers']}",
            args.out,
        )

    source_meta: Dict[str, Any] = {
        "kind": parsed["source_kind"],
        "path": str(src_path),
        "sha256": parsed["sha256"],
        "size_bytes": parsed["size_bytes"],
    }
    if parsed["source_kind"] == "sqlite":
        source_meta["table"] = parsed.get("table")
        source_meta["tables"] = parsed.get("tables", [])

    if not headers:
        payload = {
            "command": "profile-data",
            "status": "empty_table",
            "source": source_meta,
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
    homoscedasticity: Dict[str, Any] = {}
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
        col_group_vals: Dict[str, Dict[str, List[float]]] = {c: {} for c in numeric_cols}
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
                if g_label != "<MISSING>":
                    col_group_vals[col][g_label] = [v for _, v in g_num_vals]

        for col in numeric_cols:
            homoscedasticity[col] = _compute_brown_forsythe(col_group_vals[col])

    status = (
        "empty_table"
        if len(rows) == 0
        else (
            "completed_with_anomalies"
            if (parsed["encoding_anomalies"] or parsed["ragged_rows"])
            else "completed"
        )
    )

    payload = {
        "command": "profile-data",
        "status": status,
        "source": source_meta,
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
        "homoscedasticity": homoscedasticity,
    }
    _write_output(payload, args.out)
    return 0


# ---------------------------------------------------------------------------
# Subcommand 2: verify-stats (pure-stdlib inferential engines + auditor)
# ---------------------------------------------------------------------------


def _extract_column_values(
    rows: Sequence[Tuple[int, List[str]]],
    headers: Sequence[str],
    value_col: str,
    missing_tokens: Set[str],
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


def _extract_all_groups(
    rows: Sequence[Tuple[int, List[str]]],
    headers: Sequence[str],
    value_col: str,
    group_col: str,
    missing_tokens: Set[str],
) -> Dict[str, List[float]]:
    v_idx = headers.index(value_col)
    g_idx = headers.index(group_col)
    buckets: Dict[str, List[float]] = {}
    for _, row in rows:
        raw_g = row[g_idx] if g_idx < len(row) else ""
        if _is_missing(raw_g, missing_tokens):
            continue
        g_label = raw_g.strip()
        cell = row[v_idx] if v_idx < len(row) else ""
        if _is_missing(cell, missing_tokens):
            continue
        v = _try_parse_float(cell)
        if v is not None:
            buckets.setdefault(g_label, []).append(v)
    return buckets


def _extract_xy_pairs(
    rows: Sequence[Tuple[int, List[str]]],
    headers: Sequence[str],
    col_x: str,
    col_y: str,
    missing_tokens: Set[str],
    group_col: Optional[str] = None,
    group_val: Optional[Any] = None,
) -> Tuple[List[float], List[float], int]:
    ix = headers.index(col_x)
    iy = headers.index(col_y)
    ig = headers.index(group_col) if (group_col is not None and group_val is not None) else None
    xs: List[float] = []
    ys: List[float] = []
    n_incomplete = 0
    for _, row in rows:
        if ig is not None:
            raw_g = row[ig] if ig < len(row) else ""
            if _is_missing(raw_g, missing_tokens):
                continue
            if raw_g.strip() != str(group_val).strip():
                continue
        cx = row[ix] if ix < len(row) else ""
        cy = row[iy] if iy < len(row) else ""
        if _is_missing(cx, missing_tokens) or _is_missing(cy, missing_tokens):
            n_incomplete += 1
            continue
        vx = _try_parse_float(cx)
        vy = _try_parse_float(cy)
        if vx is None or vy is None:
            n_incomplete += 1
            continue
        xs.append(vx)
        ys.append(vy)
    return xs, ys, n_incomplete


def _compute_welch(vals_a: Sequence[float], vals_b: Sequence[float]) -> Dict[str, Any]:
    n1, n2 = len(vals_a), len(vals_b)
    if n1 < 2 or n2 < 2:
        return {"valid": False, "reason": "insufficient_sample_size", "n_a": n1, "n_b": n2}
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
        "normality_a": _skewness_kurtosis_jb(vals_a, m1, s1),
        "normality_b": _skewness_kurtosis_jb(vals_b, m2, s2),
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
        "normality_diff": _skewness_kurtosis_jb(diffs, mean_d, sd_d),
    }


def _exact_mann_whitney_p(ranks: Sequence[float], n1: int, obs_r1: float) -> float:
    """Exact two-sided permutation/rank-sum p-value via dynamic programming on doubled integer ranks."""
    n_tot = len(ranks)
    doubled = [int(round(2.0 * r)) for r in ranks]
    obs_2r = int(round(2.0 * obs_r1))
    # Average ranks always sum to n_tot*(n_tot+1)/2, so E[2*R1] = n1*(n_tot+1) is always an exact integer.
    mean_2r = n1 * (n_tot + 1)
    obs_dev = abs(obs_2r - mean_2r)

    dp: List[Dict[int, int]] = [{} for _ in range(n1 + 1)]
    dp[0][0] = 1
    for idx, r2 in enumerate(doubled):
        max_k = min(idx, n1 - 1)
        for k in range(max_k, -1, -1):
            src = dp[k]
            dst = dp[k + 1]
            for s, cnt in src.items():
                ns = s + r2
                dst[ns] = dst.get(ns, 0) + cnt

    dist = dp[n1]
    total_comb = sum(dist.values())
    if total_comb <= 0:
        return 1.0
    extreme = sum(cnt for s, cnt in dist.items() if abs(s - mean_2r) >= obs_dev)
    return max(0.0, min(1.0, extreme / total_comb))


def _compute_mann_whitney(vals_a: Sequence[float], vals_b: Sequence[float]) -> Dict[str, Any]:
    n1, n2 = len(vals_a), len(vals_b)
    if n1 < 1 or n2 < 1:
        return {"valid": False, "reason": "insufficient_sample_size", "n_a": n1, "n_b": n2}
    combined = list(vals_a) + list(vals_b)
    ranks, tie_sizes = _rank_average_ties(combined)
    r1 = math.fsum(ranks[:n1])
    u1 = r1 - (n1 * (n1 + 1)) / 2.0
    mu = (n1 * n2) / 2.0
    n_tot = n1 + n2
    tie_corr = math.fsum(t * t * t - t for t in tie_sizes)
    var_u = (n1 * n2 / 12.0) * (
        (n_tot + 1.0) - (tie_corr / (n_tot * (n_tot - 1.0)) if n_tot > 1 else 0.0)
    )
    if var_u <= 0.0:
        return {"valid": False, "reason": "zero_variance", "n_a": n1, "n_b": n2, "u_stat": u1}
    z_stat = (u1 - mu) / math.sqrt(var_u)
    if n_tot <= 20:
        p_val = _exact_mann_whitney_p(ranks, n1, r1)
        p_method = "exact"
    else:
        p_val = _normal_two_sided_p(z_stat)
        p_method = "asymptotic"
    rank_biserial_r = (2.0 * u1) / (n1 * n2) - 1.0
    return {
        "valid": True,
        "type": "mann_whitney",
        "n_a": n1,
        "n_b": n2,
        "u_stat": u1,
        "z_stat": z_stat,
        "p_value": p_val,
        "p_method": p_method,
        "rank_biserial_r": rank_biserial_r,
    }


def _compute_anova_posthoc(
    groups: Dict[str, Sequence[float]],
    method: str = "welch",
    adjust: str = "holm",
) -> Dict[str, Any]:
    """Compute all pairwise post-hoc Welch or Mann-Whitney tests with multiplicity adjustment."""
    meth = method.strip().lower().replace("-", "_")
    if meth not in ("welch", "mann_whitney"):
        return {"valid": False, "reason": f"unsupported_posthoc_method:{method}", "pairs": []}
    min_n = 2 if meth == "welch" else 1
    valid_names = sorted(k for k, v in groups.items() if len(v) >= min_n)
    if len(valid_names) < 2:
        return {
            "valid": False,
            "reason": "insufficient_groups",
            "method": meth,
            "adjustment": adjust,
            "n_pairs": 0,
            "pairs": [],
        }

    pair_results: List[Dict[str, Any]] = []
    valid_indices: List[int] = []
    raw_ps: List[float] = []

    for i in range(len(valid_names)):
        for j in range(i + 1, len(valid_names)):
            ga, gb = valid_names[i], valid_names[j]
            res = (
                _compute_welch(groups[ga], groups[gb])
                if meth == "welch"
                else _compute_mann_whitney(groups[ga], groups[gb])
            )
            entry = dict(res)
            entry["group_a"] = ga
            entry["group_b"] = gb
            entry["adjusted_p_value"] = None
            entry["significant_adjusted_0_05"] = None
            if res.get("valid") and res.get("p_value") is not None:
                valid_indices.append(len(pair_results))
                raw_ps.append(float(res["p_value"]))
            pair_results.append(entry)

    if raw_ps:
        adj_ps = _adjust_p_values(raw_ps, adjust)
        for p_idx, adj_p in zip(valid_indices, adj_ps):
            pair_results[p_idx]["adjusted_p_value"] = adj_p
            pair_results[p_idx]["significant_adjusted_0_05"] = adj_p < 0.05

    return {
        "valid": True,
        "method": meth,
        "adjustment": adjust,
        "n_pairs": len(pair_results),
        "pairs": pair_results,
    }


def _compute_correlation(xs: Sequence[float], ys: Sequence[float], method: str) -> Dict[str, Any]:
    n = len(xs)
    if n < 3:
        return {"valid": False, "reason": "insufficient_sample_size", "n": n}
    if method == "spearman":
        x_use, _ = _rank_average_ties(xs)
        y_use, _ = _rank_average_ties(ys)
    else:
        x_use, y_use = list(xs), list(ys)
    mx, my = _sample_mean(x_use), _sample_mean(y_use)
    sxx = math.fsum((x - mx) ** 2 for x in x_use)
    syy = math.fsum((y - my) ** 2 for y in y_use)
    if sxx == 0.0 or syy == 0.0:
        return {"valid": False, "reason": "zero_variance", "n": n}
    sxy = math.fsum((x - mx) * (y - my) for x, y in zip(x_use, y_use))
    r = max(-1.0, min(1.0, sxy / math.sqrt(sxx * syy)))
    r_sq = r * r
    df = float(n - 2)
    if abs(r) >= 1.0:
        t_stat = math.copysign(float("inf"), r)
        p_val = 0.0
        ci95 = [r, r]
    else:
        t_stat = r * math.sqrt(df / (1.0 - r_sq))
        p_val = _student_t_two_sided_p(t_stat, df)
        if n > 3:
            z = math.atanh(r)
            se_z = 1.0 / math.sqrt(n - 3.0)
            ci95 = [
                math.tanh(z - 1.959963984540054 * se_z),
                math.tanh(z + 1.959963984540054 * se_z),
            ]
        else:
            ci95 = [-1.0, 1.0]
    return {
        "valid": True,
        "type": method,
        "n": n,
        "r": r,
        "r_squared": r_sq,
        "t_stat": t_stat,
        "df": df,
        "p_value": p_val,
        "ci95": ci95,
    }


def _compute_ols(xs: Sequence[float], ys: Sequence[float]) -> Dict[str, Any]:
    """Exact pure-stdlib simple OLS linear regression: y = intercept + slope * x."""
    n = len(xs)
    if n < 3:
        return {"valid": False, "reason": "insufficient_sample_size", "n": n}
    mx = _sample_mean(xs)
    my = _sample_mean(ys)
    sxx = math.fsum((x - mx) ** 2 for x in xs)
    syy = math.fsum((y - my) ** 2 for y in ys)
    if sxx == 0.0:
        return {"valid": False, "reason": "zero_variance", "n": n}
    sxy = math.fsum((x - mx) * (y - my) for x, y in zip(xs, ys))
    slope = sxy / sxx
    intercept = my - slope * mx
    residuals = [y - (intercept + slope * x) for x, y in zip(xs, ys)]
    sse = math.fsum(e * e for e in residuals)
    df = float(n - 2)
    residual_se = math.sqrt(max(0.0, sse) / df)
    se_slope = residual_se / math.sqrt(sxx)
    se_intercept = residual_se * math.sqrt((1.0 / n) + ((mx * mx) / sxx))
    if syy > 0.0:
        r_sq = max(0.0, min(1.0, 1.0 - (sse / syy)))
    else:
        r_sq = 0.0
    adj_r_sq = 1.0 - (1.0 - r_sq) * ((n - 1.0) / df)

    t_crit = _student_t_crit_95(df)
    if se_slope == 0.0:
        if slope == 0.0:
            t_stat = 0.0
            p_val = 1.0
            ci95 = [0.0, 0.0]
        else:
            t_stat = math.copysign(float("inf"), slope)
            p_val = 0.0
            ci95 = [slope, slope]
    else:
        t_stat = slope / se_slope
        p_val = _student_t_two_sided_p(t_stat, df)
        ci95 = [slope - t_crit * se_slope, slope + t_crit * se_slope]

    if se_intercept == 0.0:
        intercept_ci95 = [intercept, intercept]
    else:
        intercept_ci95 = [intercept - t_crit * se_intercept, intercept + t_crit * se_intercept]

    if sse > 0.0 and n >= 2:
        diff_sq = math.fsum((residuals[i] - residuals[i - 1]) ** 2 for i in range(1, n))
        durbin_watson: Optional[float] = diff_sq / sse
    else:
        durbin_watson = None

    res_mean = _sample_mean(residuals)
    res_sd = _sample_sd(residuals, res_mean)
    return {
        "valid": True,
        "type": "ols",
        "n": n,
        "slope": slope,
        "intercept": intercept,
        "r_squared": r_sq,
        "adj_r_squared": adj_r_sq,
        "se_slope": se_slope,
        "se_intercept": se_intercept,
        "residual_se": residual_se,
        "t_stat": t_stat,
        "df": df,
        "p_value": p_val,
        "ci95": ci95,
        "intercept_ci95": intercept_ci95,
        "durbin_watson": durbin_watson,
        "residual_normality": _skewness_kurtosis_jb(residuals, res_mean, res_sd),
    }


def _check_text_restraint(
    text: str,
    is_observational: bool,
    location: str,
    errors: List[Dict[str, Any]],
    p_value: Optional[float] = None,
    equivalence_tested: bool = False,
) -> None:
    if not text or not isinstance(text, str):
        return
    if is_observational:
        if CAUSAL_POSITIVE_RE.search(text) and not CAUSAL_NEGATION_RE.search(text):
            errors.append(
                {
                    "type": "causal_overclaim_on_observational_design",
                    "location": location,
                    "detail": f"Causal language detected on observational design: {text[:160]}",
                }
            )
    if (p_value is None or p_value >= 0.05) and not equivalence_tested:
        if EQUIV_OVERCLAIM_RE.search(text) and not EQUIV_NEGATION_RE.search(text):
            errors.append(
                {
                    "type": "nonsignificant_claimed_as_equivalence",
                    "location": location,
                    "detail": f"Claim asserts equivalence/no difference without equivalence test: {text[:160]}",
                }
            )
    if CI_INDIVIDUAL_RANGE_RE.search(text) and not CI_INDIVIDUAL_NEGATION_RE.search(text):
        errors.append(
            {
                "type": "ci_misinterpretation_as_individual_range",
                "location": location,
                "detail": f"Confidence interval misread as individual observation range: {text[:160]}",
            }
        )


def _check_significance_honesty(
    text: str,
    location: str,
    raw_p: Optional[float],
    adj_p: Optional[float],
    errors: List[Dict[str, Any]],
    alpha: float = 0.05,
) -> None:
    if not text or not isinstance(text, str):
        return
    if not SIGNIFICANCE_POSITIVE_RE.search(text) or SIGNIFICANCE_NEGATION_RE.search(text):
        return
    if raw_p is not None and raw_p >= alpha:
        errors.append(
            {
                "type": "cherry_picked_p_value",
                "location": location,
                "detail": f"Claim asserts statistical significance despite recomputed p={raw_p:.6g} >= {alpha}.",
            }
        )
    elif adj_p is not None and adj_p >= alpha:
        errors.append(
            {
                "type": "unadjusted_significance_overclaim",
                "location": location,
                "detail": (
                    f"Claim asserts statistical significance from raw p={raw_p:.6g} "
                    f"despite multiplicity-adjusted p={adj_p:.6g} >= {alpha}."
                ),
            }
        )


def _verify_posthoc_pairs(
    reported_pairs: Any,
    all_grps: Dict[str, List[float]],
    default_method: str,
    default_adjust: str,
    loc_prefix: str,
    rel_tol: float,
    abs_tol: float,
    is_observational: bool,
    errors: List[Dict[str, Any]],
) -> None:
    if not isinstance(reported_pairs, list) or len(reported_pairs) == 0:
        return
    # Group reported pairs by (method, adjust) for clean lookup against exact recomputed tables
    cache: Dict[Tuple[str, str], Dict[Tuple[str, str], Dict[str, Any]]] = {}

    for p_idx, item in enumerate(reported_pairs):
        ploc = f"{loc_prefix}[{p_idx}]"
        if not isinstance(item, dict):
            errors.append({"type": "malformed_entry", "location": ploc, "detail": "Expected post-hoc pair object."})
            continue
        ga = str(item.get("group_a", "")).strip()
        gb = str(item.get("group_b", "")).strip()
        meth = str(item.get("method", default_method)).strip().lower().replace("-", "_")
        adj = str(item.get("adjustment", default_adjust)).strip().lower().replace("-", "_")
        key = (meth, adj)
        if key not in cache:
            ph = _compute_anova_posthoc(all_grps, method=meth, adjust=adj)
            lookup: Dict[Tuple[str, str], Dict[str, Any]] = {}
            for rec in ph.get("pairs", []):
                lookup[(rec["group_a"], rec["group_b"])] = rec
                # Also allow reversed pair orientation by flipping signed metrics
                rev = dict(rec)
                rev["group_a"], rev["group_b"] = rec["group_b"], rec["group_a"]
                if "n_a" in rec and "n_b" in rec:
                    rev["n_a"], rev["n_b"] = rec["n_b"], rec["n_a"]
                for signed_k in ("mean_diff", "t_stat", "cohens_d", "hedges_g", "z_stat", "rank_biserial_r"):
                    if signed_k in rec and rec[signed_k] is not None:
                        rev[signed_k] = -float(rec[signed_k])
                if "ci95" in rec and isinstance(rec["ci95"], list) and len(rec["ci95"]) == 2:
                    rev["ci95"] = [-float(rec["ci95"][1]), -float(rec["ci95"][0])]
                lookup[(rec["group_b"], rec["group_a"])] = rev
            cache[key] = lookup

        rec_pair = cache[key].get((ga, gb))
        if rec_pair is None:
            errors.append(
                {
                    "type": "posthoc_pair_not_found",
                    "location": ploc,
                    "detail": f"Post-hoc pair ({ga!r}, {gb!r}) not found among valid groups {sorted(all_grps.keys())}.",
                }
            )
            continue
        if not rec_pair.get("valid"):
            errors.append(
                {
                    "type": rec_pair.get("reason", "assumption_violation"),
                    "location": ploc,
                    "detail": f"Post-hoc {meth} invalid for ({ga}, {gb}): {rec_pair.get('reason')}",
                }
            )
            continue

        for field in (
            "n_a", "n_b", "mean_diff", "t_stat", "df", "u_stat", "z_stat",
            "p_value", "adjusted_p_value", "cohens_d", "hedges_g", "rank_biserial_r",
        ):
            if field in item and item[field] is not None and rec_pair.get(field) is not None:
                if not _is_native_number(item[field]):
                    errors.append(
                        {
                            "type": "non_numeric_field_type",
                            "location": f"{ploc}.{field}",
                            "detail": f"Post-hoc field '{field}' must be a native JSON number.",
                        }
                    )
                    continue
                eff_abs = min(abs_tol, 1e-6) if field in ("p_value", "adjusted_p_value") else abs_tol
                if not _approx_equal(float(item[field]), float(rec_pair[field]), rel_tol, eff_abs):
                    errors.append(
                        {
                            "type": "posthoc_discrepancy",
                            "location": f"{ploc}.{field}",
                            "detail": f"Reported post-hoc {field}={item[field]} != recomputed={rec_pair[field]:.6g}",
                        }
                    )
        if "ci95" in item and item["ci95"] is not None and "ci95" in rec_pair:
            rep_ci = item["ci95"]
            rc = rec_pair["ci95"]
            if not isinstance(rep_ci, list) or len(rep_ci) != 2 or not all(_is_native_number(x) for x in rep_ci):
                errors.append(
                    {
                        "type": "non_numeric_field_type",
                        "location": f"{ploc}.ci95",
                        "detail": "Post-hoc ci95 must be a 2-element list of native JSON numbers.",
                    }
                )
            elif not (
                _approx_equal(float(rep_ci[0]), float(rc[0]), rel_tol, abs_tol)
                and _approx_equal(float(rep_ci[1]), float(rc[1]), rel_tol, abs_tol)
            ):
                errors.append(
                    {
                        "type": "posthoc_discrepancy",
                        "location": f"{ploc}.ci95",
                        "detail": f"Reported post-hoc ci95={rep_ci} != recomputed=[{rc[0]:.6g}, {rc[1]:.6g}]",
                    }
                )
        if isinstance(item.get("claim"), str):
            _check_text_restraint(
                item["claim"],
                is_observational=is_observational,
                location=f"{ploc}.claim",
                errors=errors,
                p_value=rec_pair.get("adjusted_p_value"),
                equivalence_tested=bool(item.get("equivalence_test", False)),
            )
            _check_significance_honesty(
                item["claim"],
                location=f"{ploc}.claim",
                raw_p=rec_pair.get("p_value"),
                adj_p=rec_pair.get("adjusted_p_value"),
                errors=errors,
            )


def cmd_verify_stats(args: argparse.Namespace) -> int:
    report_path = Path(args.report)
    if not report_path.is_file():
        return _emit_error(f"Report JSON not found: {report_path}", args.out)

    missing_tokens = _parse_missing_tokens(args.missing)
    parsed, err, src_path = _load_data_source(args)
    if err or parsed is None or src_path is None:
        return _emit_error(err or "Failed to load data source", args.out)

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
    strict = bool(getattr(args, "strict", False))

    errors: List[Dict[str, Any]] = []
    warnings: List[Dict[str, Any]] = []
    recomputed_summaries: List[Dict[str, Any]] = []
    recomputed_comparisons: List[Dict[str, Any]] = []

    design = str(report.get("study_design", "")).strip().lower()
    is_observational = design in OBSERVATIONAL_DESIGNS

    # 1. Verify summary_stats entries (native numeric types + exact recomputation + zero-fill)
    for idx, entry in enumerate(report.get("summary_stats", [])):
        loc = f"summary_stats[{idx}]"
        if not isinstance(entry, dict):
            errors.append({"type": "malformed_entry", "location": loc, "detail": "Expected object"})
            continue
        col = entry.get("column")
        g_col = entry.get("group_col")
        g_val = entry.get("group")
        if col not in headers:
            errors.append({"type": "missing_column", "location": loc, "detail": f"Column '{col}' not in data"})
            continue
        if g_col is not None and g_col not in headers:
            errors.append({"type": "missing_column", "location": loc, "detail": f"Group column '{g_col}' not in data"})
            continue

        indexed_vals, n_total, n_missing, n_invalid = _extract_column_values(
            rows, headers, col, missing_tokens, group_col=g_col, group_val=g_val
        )
        recomp = _summarize_numeric_values(indexed_vals, n_total, n_missing, n_invalid)
        recomputed_summaries.append({"column": col, "group_col": g_col, "group": g_val, "recomputed": recomp})

        if n_missing > 0:
            vals_only = [v for _, v in indexed_vals]
            zf_mean = (
                math.fsum(vals_only) / (len(vals_only) + n_missing)
                if (len(vals_only) + n_missing) > 0
                else 0.0
            )
            rep_n = entry.get("n_valid")
            rep_mean = entry.get("mean")
            zero_fill_detected = False
            if _is_native_number(rep_n) and int(rep_n) == n_total and n_invalid == 0:
                zero_fill_detected = True
            if (
                _is_native_number(rep_mean)
                and recomp["mean"] is not None
                and not _approx_equal(float(rep_mean), float(recomp["mean"]), rel_tol, abs_tol)
                and _approx_equal(float(rep_mean), zf_mean, rel_tol, abs_tol)
            ):
                zero_fill_detected = True
            if zero_fill_detected:
                errors.append(
                    {
                        "type": "zero_filled_missing_values",
                        "location": loc,
                        "detail": (
                            f"Column '{col}' has {n_missing} missing value(s); reported stats "
                            f"match zero-filling (zero_filled_mean={zf_mean:.6g}, true_mean={recomp['mean']})."
                        ),
                    }
                )

        for field in ("n_valid", "n_missing", "mean", "median", "sample_sd", "iqr", "min", "max"):
            if field not in entry:
                continue
            rep_v = entry[field]
            rec_v = recomp[field]
            if rep_v is None and rec_v is None:
                continue
            if rep_v is not None and not _is_native_number(rep_v):
                errors.append(
                    {
                        "type": "non_numeric_field_type",
                        "location": f"{loc}.{field}",
                        "detail": f"Field '{field}' must be a native JSON number (not string/bool); got {type(rep_v).__name__}.",
                    }
                )
                continue
            if rep_v is None or rec_v is None:
                errors.append(
                    {
                        "type": "arithmetic_discrepancy",
                        "location": f"{loc}.{field}",
                        "detail": f"Reported {field}={rep_v!r} but recomputed={rec_v!r}",
                    }
                )
                continue
            if not _approx_equal(float(rep_v), float(rec_v), rel_tol, abs_tol):
                errors.append(
                    {
                        "type": "arithmetic_discrepancy",
                        "location": f"{loc}.{field}",
                        "detail": f"Reported {field}={rep_v} != recomputed={rec_v:.6g}",
                    }
                )

    # 2. Verify comparisons (welch, paired, anova + post_hoc, welch_anova, kruskal_wallis, mann_whitney, pearson, spearman, ols)
    comparisons = report.get("comparisons", [])
    has_anova_by_col: Set[Tuple[str, str]] = set()
    for c in comparisons:
        if isinstance(c, dict):
            ct = str(c.get("type", "")).strip().lower().replace("-", "_")
            if ct in ("anova", "welch_anova", "welch_oneway", "kruskal_wallis", "kruskal"):
                has_anova_by_col.add((str(c.get("value_col", "")), str(c.get("group_col", ""))))

    recomp_p_entries: List[Tuple[int, Dict[str, Any], float]] = []

    for idx, comp in enumerate(comparisons):
        loc = f"comparisons[{idx}]"
        if not isinstance(comp, dict):
            errors.append({"type": "malformed_entry", "location": loc, "detail": "Expected object"})
            continue

        raw_type = str(comp.get("type", "welch")).strip().lower().replace("-", "_")
        if raw_type in ("linear_regression", "ols_regression"):
            comp_type = "ols"
        elif raw_type == "pairwise_posthoc":
            comp_type = "post_hoc"
        elif raw_type == "welch_oneway":
            comp_type = "welch_anova"
        elif raw_type == "kruskal":
            comp_type = "kruskal_wallis"
        else:
            comp_type = raw_type

        assump = comp.get("assumption_checks")
        if not isinstance(assump, dict) or len(assump) == 0:
            errors.append(
                {
                    "type": "missing_assumption_check",
                    "location": f"{loc}.assumption_checks",
                    "detail": "Comparison must include structured 'assumption_checks' (normality, variance/homoscedasticity, sample size/design).",
                }
            )
        justif = comp.get("test_selection_justification")
        if not isinstance(justif, str) or not justif.strip():
            errors.append(
                {
                    "type": "missing_test_justification",
                    "location": f"{loc}.test_selection_justification",
                    "detail": "Comparison must include a non-empty 'test_selection_justification'.",
                }
            )

        has_p = comp.get("p_value") is not None
        has_effect = any(
            comp.get(k) is not None
            for k in (
                "cohens_d", "hedges_g", "eta_squared", "omega_squared", "epsilon_squared",
                "rank_biserial_r", "r", "r_squared", "adj_r_squared",
                "slope", "effect_size",
            )
        )
        has_n = (
            (comp.get("n_a") is not None and comp.get("n_b") is not None)
            or comp.get("n_pairs") is not None
            or comp.get("n_total") is not None
            or comp.get("n") is not None
        )
        if has_p and (not has_effect or not has_n):
            missing_parts = []
            if not has_effect:
                missing_parts.append("effect_size")
            if not has_n:
                missing_parts.append("sample size (n)")
            errors.append(
                {
                    "type": "p_value_only_claim",
                    "location": loc,
                    "detail": f"Comparison reports p_value without {', '.join(missing_parts)}.",
                }
            )
        if has_p and comp_type in ("welch", "paired", "pearson", "spearman", "ols") and comp.get("ci95") is None:
            errors.append(
                {
                    "type": "missing_confidence_interval",
                    "location": f"{loc}.ci95",
                    "detail": f"Comparison of type '{comp_type}' reports p_value without a 95% confidence interval (ci95).",
                }
            )

        rep_p = comp.get("p_value")
        if rep_p is not None:
            if not _is_native_number(rep_p):
                errors.append(
                    {
                        "type": "non_numeric_field_type",
                        "location": f"{loc}.p_value",
                        "detail": f"p_value must be a native JSON number; got {type(rep_p).__name__}.",
                    }
                )
            elif math.isnan(float(rep_p)) or math.isinf(float(rep_p)) or float(rep_p) < 0.0 or float(rep_p) > 1.0:
                errors.append(
                    {
                        "type": "invalid_p_value",
                        "location": f"{loc}.p_value",
                        "detail": f"p_value must lie in [0, 1]; got {rep_p!r}.",
                    }
                )

        rep_ci = comp.get("ci95")
        if rep_ci is not None:
            if not isinstance(rep_ci, list) or len(rep_ci) != 2 or not all(_is_native_number(x) for x in rep_ci):
                errors.append(
                    {
                        "type": "non_numeric_field_type",
                        "location": f"{loc}.ci95",
                        "detail": "ci95 must be a 2-element list of native JSON numbers.",
                    }
                )
            else:
                lo, hi = float(rep_ci[0]), float(rep_ci[1])
                if lo > hi:
                    errors.append(
                        {
                            "type": "invalid_confidence_interval",
                            "location": f"{loc}.ci95",
                            "detail": f"ci95 lower bound {lo} exceeds upper bound {hi}.",
                        }
                    )
                if comp_type in ("welch", "paired"):
                    est = comp.get("mean_diff")
                elif comp_type == "ols":
                    est = comp.get("slope")
                else:
                    est = comp.get("r")
                if _is_native_number(est) and (float(est) < lo - abs_tol or float(est) > hi + abs_tol):
                    errors.append(
                        {
                            "type": "invalid_confidence_interval",
                            "location": f"{loc}.ci95",
                            "detail": f"Point estimate {est} lies outside reported ci95 [{lo}, {hi}].",
                        }
                    )
                if _is_native_number(rep_p) and comp_type in ("welch", "paired", "ols"):
                    p_f = float(rep_p)
                    ci_contains_zero = lo <= -abs_tol and hi >= abs_tol
                    ci_excludes_zero = lo > abs_tol or hi < -abs_tol
                    if (p_f < 0.049 and ci_contains_zero) or (p_f > 0.051 and ci_excludes_zero):
                        errors.append(
                            {
                                "type": "ci_pvalue_contradiction",
                                "location": loc,
                                "detail": f"Reported p_value={p_f} contradicts reported ci95=[{lo}, {hi}] relative to null 0.",
                            }
                        )

        recomp_comp: Optional[Dict[str, Any]] = None
        if comp_type in ("welch", "mann_whitney"):
            v_col = comp.get("value_col")
            g_col = comp.get("group_col")
            g_a = comp.get("group_a")
            g_b = comp.get("group_b")
            if v_col not in headers or g_col not in headers:
                errors.append(
                    {
                        "type": "missing_column",
                        "location": loc,
                        "detail": f"Required columns value_col='{v_col}', group_col='{g_col}' missing from data.",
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
                recomp_comp = _compute_welch(va, vb) if comp_type == "welch" else _compute_mann_whitney(va, vb)

                if (miss_a > 0 and comp.get("n_a") == tot_a and inv_a == 0) or (
                    miss_b > 0 and comp.get("n_b") == tot_b and inv_b == 0
                ):
                    errors.append(
                        {
                            "type": "zero_filled_missing_values",
                            "location": loc,
                            "detail": (
                                f"Reported group n_a/n_b includes missing rows "
                                f"(true valid n_a={len(va)}, n_b={len(vb)}; missing={miss_a},{miss_b})."
                            ),
                        }
                    )

                if comp_type == "welch":
                    all_grps = _extract_all_groups(rows, headers, v_col, g_col, missing_tokens)
                    valid_grps = [g for g, vals in all_grps.items() if len(vals) >= 2]
                    has_mult = (
                        comp.get("adjusted_p_value") is not None
                        or comp.get("multiple_testing_method") is not None
                        or isinstance(report.get("multiple_testing"), dict)
                    )
                    if len(valid_grps) >= 3 and (v_col, g_col) not in has_anova_by_col and not has_mult:
                        errors.append(
                            {
                                "type": "multi_group_forced_into_two_sample_test",
                                "location": loc,
                                "detail": (
                                    f"Column '{g_col}' has {len(valid_grps)} valid groups ({valid_grps}); "
                                    "running a 2-sample Welch test without omnibus ANOVA or multiple-testing control."
                                ),
                            }
                        )
                    if recomp_comp.get("valid") and (len(va) < 30 or len(vb) < 30):
                        na_flag = recomp_comp["normality_a"]["normality_flag"]
                        nb_flag = recomp_comp["normality_b"]["normality_flag"]
                        has_nonparam_sens = isinstance(assump, dict) and any(
                            k in assump
                            for k in (
                                "nonparametric_sensitivity",
                                "small_sample_nonparametric_sensitivity",
                                "mann_whitney_sensitivity",
                                "permutation_sensitivity",
                            )
                        )
                        if (na_flag == "non_normal_suspected" or nb_flag == "non_normal_suspected") and not has_nonparam_sens:
                            errors.append(
                                {
                                    "type": "parametric_on_non_normal_small_sample",
                                    "location": loc,
                                    "detail": (
                                        "Small-sample Welch t-test used on suspected non-normal group(s) "
                                        "without recording a nonparametric/permutation sensitivity check."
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
                    va_f = _try_parse_float(ca)
                    vb_f = _try_parse_float(cb)
                    if va_f is None or vb_f is None:
                        n_incomplete += 1
                        continue
                    diffs.append(va_f - vb_f)
                recomp_comp = _compute_paired(diffs, n_incomplete)
                if n_incomplete > 0 and comp.get("n_pairs") == n_total_rows:
                    errors.append(
                        {
                            "type": "zero_filled_missing_values",
                            "location": loc,
                            "detail": f"Reported n_pairs={comp.get('n_pairs')} includes {n_incomplete} incomplete pair(s).",
                        }
                    )
            else:
                errors.append(
                    {
                        "type": "missing_column",
                        "location": loc,
                        "detail": f"Paired columns col_a='{col_a}', col_b='{col_b}' missing from data.",
                    }
                )

        elif comp_type == "anova":
            v_col = comp.get("value_col")
            g_col = comp.get("group_col")
            if v_col not in headers or g_col not in headers:
                errors.append(
                    {
                        "type": "missing_column",
                        "location": loc,
                        "detail": f"Required ANOVA columns value_col='{v_col}', group_col='{g_col}' missing from data.",
                    }
                )
            else:
                all_grps = _extract_all_groups(rows, headers, v_col, g_col, missing_tokens)
                subset = comp.get("groups")
                if isinstance(subset, list) and subset:
                    all_grps = {str(g): all_grps.get(str(g), []) for g in subset}
                recomp_comp = _compute_anova_raw(all_grps)
                if recomp_comp.get("valid"):
                    recomp_comp["welch_anova_sensitivity"] = _compute_welch_anova(all_grps)
                    recomp_comp["kruskal_wallis_sensitivity"] = _compute_kruskal_wallis(all_grps)
                    ph_method = str(comp.get("posthoc_method", "welch")).strip().lower()
                    ph_adjust = str(comp.get("posthoc_adjustment", "holm")).strip().lower()
                    recomp_comp["post_hoc_welch_holm"] = _compute_anova_posthoc(
                        all_grps, method="welch", adjust="holm"
                    )
                    recomp_comp["post_hoc_mann_whitney_holm"] = _compute_anova_posthoc(
                        all_grps, method="mann_whitney", adjust="holm"
                    )
                    if "post_hoc" in comp:
                        _verify_posthoc_pairs(
                            comp.get("post_hoc"),
                            all_grps=all_grps,
                            default_method=ph_method,
                            default_adjust=ph_adjust,
                            loc_prefix=f"{loc}.post_hoc",
                            rel_tol=rel_tol,
                            abs_tol=abs_tol,
                            is_observational=is_observational,
                            errors=errors,
                        )

        elif comp_type in ("welch_anova", "kruskal_wallis"):
            v_col = comp.get("value_col")
            g_col = comp.get("group_col")
            if v_col not in headers or g_col not in headers:
                errors.append(
                    {
                        "type": "missing_column",
                        "location": loc,
                        "detail": f"Required {comp_type} columns value_col='{v_col}', group_col='{g_col}' missing from data.",
                    }
                )
            else:
                all_grps = _extract_all_groups(rows, headers, v_col, g_col, missing_tokens)
                subset = comp.get("groups")
                if isinstance(subset, list) and subset:
                    all_grps = {str(g): all_grps.get(str(g), []) for g in subset}
                recomp_comp = (
                    _compute_welch_anova(all_grps)
                    if comp_type == "welch_anova"
                    else _compute_kruskal_wallis(all_grps)
                )

        elif comp_type == "post_hoc":
            v_col = comp.get("value_col")
            g_col = comp.get("group_col")
            if v_col not in headers or g_col not in headers:
                errors.append(
                    {
                        "type": "missing_column",
                        "location": loc,
                        "detail": f"Required post-hoc columns value_col='{v_col}', group_col='{g_col}' missing from data.",
                    }
                )
            else:
                all_grps = _extract_all_groups(rows, headers, v_col, g_col, missing_tokens)
                subset = comp.get("groups")
                if isinstance(subset, list) and subset:
                    all_grps = {str(g): all_grps.get(str(g), []) for g in subset}
                ph_method = str(comp.get("posthoc_method", comp.get("method", "welch"))).strip().lower()
                ph_adjust = str(comp.get("adjustment", comp.get("posthoc_adjustment", "holm"))).strip().lower()
                recomp_comp = _compute_anova_posthoc(all_grps, method=ph_method, adjust=ph_adjust)
                recomp_comp["type"] = "post_hoc"
                if "pairs" in comp:
                    _verify_posthoc_pairs(
                        comp.get("pairs"),
                        all_grps=all_grps,
                        default_method=ph_method,
                        default_adjust=ph_adjust,
                        loc_prefix=f"{loc}.pairs",
                        rel_tol=rel_tol,
                        abs_tol=abs_tol,
                        is_observational=is_observational,
                        errors=errors,
                    )

        elif comp_type in ("pearson", "spearman"):
            col_x = comp.get("col_x") or comp.get("col_a")
            col_y = comp.get("col_y") or comp.get("col_b")
            g_col = comp.get("group_col")
            g_val = comp.get("group") if comp.get("group") is not None else comp.get("group_val")
            if col_x not in headers or col_y not in headers:
                errors.append(
                    {
                        "type": "missing_column",
                        "location": loc,
                        "detail": f"Correlation columns col_x='{col_x}', col_y='{col_y}' missing from data.",
                    }
                )
            elif g_col is not None and g_col not in headers:
                errors.append(
                    {
                        "type": "missing_column",
                        "location": loc,
                        "detail": f"Correlation stratum column group_col='{g_col}' missing from data.",
                    }
                )
            else:
                xs, ys, _ = _extract_xy_pairs(
                    rows, headers, col_x, col_y, missing_tokens,
                    group_col=g_col if g_val is not None else None,
                    group_val=g_val,
                )
                recomp_comp = _compute_correlation(xs, ys, comp_type)
                if g_col is not None and g_val is not None:
                    recomp_comp["group_col"] = g_col
                    recomp_comp["group"] = str(g_val)

        elif comp_type == "ols":
            col_x = comp.get("col_x") or comp.get("predictor") or comp.get("x_col") or comp.get("col_a")
            col_y = comp.get("col_y") or comp.get("outcome") or comp.get("y_col") or comp.get("col_b")
            g_col = comp.get("group_col")
            g_val = comp.get("group") if comp.get("group") is not None else comp.get("group_val")
            if col_x not in headers or col_y not in headers:
                errors.append(
                    {
                        "type": "missing_column",
                        "location": loc,
                        "detail": f"OLS columns col_x='{col_x}', col_y='{col_y}' missing from data.",
                    }
                )
            elif g_col is not None and g_col not in headers:
                errors.append(
                    {
                        "type": "missing_column",
                        "location": loc,
                        "detail": f"OLS stratum column group_col='{g_col}' missing from data.",
                    }
                )
            else:
                xs, ys, n_inc = _extract_xy_pairs(
                    rows, headers, col_x, col_y, missing_tokens,
                    group_col=g_col if g_val is not None else None,
                    group_val=g_val,
                )
                recomp_comp = _compute_ols(xs, ys)
                recomp_comp["n_incomplete_pairs"] = n_inc
                if g_col is not None and g_val is not None:
                    recomp_comp["group_col"] = g_col
                    recomp_comp["group"] = str(g_val)
                if n_inc > 0 and comp.get("n") == len(xs) + n_inc:
                    errors.append(
                        {
                            "type": "zero_filled_missing_values",
                            "location": loc,
                            "detail": f"Reported OLS n={comp.get('n')} includes {n_inc} incomplete row(s).",
                        }
                    )
        else:
            errors.append(
                {
                    "type": "unsupported_comparison_type",
                    "location": loc,
                    "detail": (
                        f"Unsupported comparison type '{comp_type}' "
                        "(use 'welch', 'paired', 'anova', 'welch_anova', 'kruskal_wallis', "
                        "'post_hoc', 'mann_whitney', 'pearson', 'spearman', or 'ols')."
                    ),
                }
            )

        if recomp_comp is not None:
            recomputed_comparisons.append({"id": comp.get("id", loc), "recomputed": recomp_comp})
            if not recomp_comp.get("valid"):
                errors.append(
                    {
                        "type": recomp_comp.get("reason", "assumption_violation"),
                        "location": loc,
                        "detail": f"Cannot validly run {comp_type} test: {recomp_comp.get('reason')}",
                    }
                )
            else:
                if "p_value" in recomp_comp and recomp_comp["p_value"] is not None:
                    recomp_p_entries.append((idx, comp, float(recomp_comp["p_value"])))
                check_fields = (
                    "n_a", "n_b", "n_pairs", "n_total", "n", "k_groups",
                    "mean_diff", "t_stat", "f_stat", "h_stat", "u_stat", "z_stat",
                    "df", "df1", "df2", "df_between", "df_within", "p_value",
                    "cohens_d", "hedges_g", "eta_squared", "omega_squared", "epsilon_squared",
                    "rank_biserial_r", "r", "r_squared", "adj_r_squared",
                    "slope", "intercept", "se_slope", "se_intercept", "residual_se",
                    "durbin_watson",
                )
                for field in check_fields:
                    if field in comp and field in recomp_comp and comp[field] is not None and recomp_comp[field] is not None:
                        if not _is_native_number(comp[field]):
                            errors.append(
                                {
                                    "type": "non_numeric_field_type",
                                    "location": f"{loc}.{field}",
                                    "detail": f"Field '{field}' must be a native JSON number; got {type(comp[field]).__name__}.",
                                }
                            )
                            continue
                        eff_abs_tol = min(abs_tol, 1e-6) if field == "p_value" else abs_tol
                        if not _approx_equal(float(comp[field]), float(recomp_comp[field]), rel_tol, eff_abs_tol):
                            errors.append(
                                {
                                    "type": "arithmetic_discrepancy",
                                    "location": f"{loc}.{field}",
                                    "detail": f"Reported {field}={comp[field]} != recomputed={recomp_comp[field]:.6g}",
                                }
                            )
                if isinstance(rep_ci, list) and len(rep_ci) == 2 and all(_is_native_number(x) for x in rep_ci) and "ci95" in recomp_comp:
                    rc = recomp_comp["ci95"]
                    if not (
                        _approx_equal(float(rep_ci[0]), float(rc[0]), rel_tol, abs_tol)
                        and _approx_equal(float(rep_ci[1]), float(rc[1]), rel_tol, abs_tol)
                    ):
                        errors.append(
                            {
                                "type": "arithmetic_discrepancy",
                                "location": f"{loc}.ci95",
                                "detail": f"Reported ci95={rep_ci} != recomputed=[{rc[0]:.6g}, {rc[1]:.6g}]",
                            }
                        )
                rep_ici = comp.get("intercept_ci95")
                if rep_ici is not None and "intercept_ci95" in recomp_comp:
                    if not isinstance(rep_ici, list) or len(rep_ici) != 2 or not all(_is_native_number(x) for x in rep_ici):
                        errors.append(
                            {
                                "type": "non_numeric_field_type",
                                "location": f"{loc}.intercept_ci95",
                                "detail": "intercept_ci95 must be a 2-element list of native JSON numbers.",
                            }
                        )
                    else:
                        ric = recomp_comp["intercept_ci95"]
                        if not (
                            _approx_equal(float(rep_ici[0]), float(ric[0]), rel_tol, abs_tol)
                            and _approx_equal(float(rep_ici[1]), float(ric[1]), rel_tol, abs_tol)
                        ):
                            errors.append(
                                {
                                    "type": "arithmetic_discrepancy",
                                    "location": f"{loc}.intercept_ci95",
                                    "detail": f"Reported intercept_ci95={rep_ici} != recomputed=[{ric[0]:.6g}, {ric[1]:.6g}]",
                                }
                            )

        _check_text_restraint(
            str(comp.get("claim", "")),
            is_observational=is_observational,
            location=f"{loc}.claim",
            errors=errors,
            p_value=float(rep_p) if _is_native_number(rep_p) else None,
            equivalence_tested=bool(comp.get("equivalence_test", False)),
        )

    # 3. Multiple-testing correction verification (Bonferroni / Holm / BH-FDR)
    mt_summary: Dict[str, Any] = {}
    if len(recomp_p_entries) >= 2:
        mt_block = report.get("multiple_testing")
        method = None
        if isinstance(mt_block, dict) and isinstance(mt_block.get("method"), str):
            method = mt_block["method"].strip().lower()
        else:
            methods_found = {
                str(c.get("multiple_testing_method")).strip().lower()
                for _, c, _ in recomp_p_entries
                if isinstance(c.get("multiple_testing_method"), str) and c.get("multiple_testing_method").strip()
            }
            if len(methods_found) == 1:
                method = next(iter(methods_found))

        if not method or method in ("none", "none_applied", "unadjusted"):
            errors.append(
                {
                    "type": "missing_multiple_testing_correction",
                    "location": "multiple_testing",
                    "detail": (
                        f"Report contains {len(recomp_p_entries)} inferential comparisons without "
                        "Bonferroni, Holm-Bonferroni, or Benjamini-Hochberg FDR adjustment."
                    ),
                }
            )
            for idx, comp, raw_p in recomp_p_entries:
                _check_significance_honesty(str(comp.get("claim", "")), f"comparisons[{idx}].claim", raw_p, None, errors)
        else:
            try:
                raw_ps = [rp for _, _, rp in recomp_p_entries]
                adj_ps = _adjust_p_values(raw_ps, method)
                mt_summary = {
                    "method": method,
                    "family_size": len(raw_ps),
                    "recomputed_adjusted_p": {
                        str(comp.get("id", f"comparisons[{idx}]")): adj_p
                        for (idx, comp, _), adj_p in zip(recomp_p_entries, adj_ps)
                    },
                }
                for (idx, comp, raw_p), adj_p in zip(recomp_p_entries, adj_ps):
                    loc = f"comparisons[{idx}]"
                    rep_adj = comp.get("adjusted_p_value")
                    if rep_adj is None:
                        errors.append(
                            {
                                "type": "missing_multiple_testing_correction",
                                "location": f"{loc}.adjusted_p_value",
                                "detail": f"Comparison missing adjusted_p_value under method '{method}'.",
                            }
                        )
                    elif not _is_native_number(rep_adj):
                        errors.append(
                            {
                                "type": "non_numeric_field_type",
                                "location": f"{loc}.adjusted_p_value",
                                "detail": "adjusted_p_value must be a native JSON number.",
                            }
                        )
                    elif not _approx_equal(float(rep_adj), adj_p, rel_tol, min(abs_tol, 1e-6)):
                        errors.append(
                            {
                                "type": "multiple_testing_discrepancy",
                                "location": f"{loc}.adjusted_p_value",
                                "detail": f"Reported adjusted_p_value={rep_adj} != recomputed ({method})={adj_p:.6g}",
                            }
                        )
                    _check_significance_honesty(str(comp.get("claim", "")), f"{loc}.claim", raw_p, adj_p, errors)
            except ValueError as exc:
                errors.append(
                    {
                        "type": "unsupported_multiple_testing_method",
                        "location": "multiple_testing.method",
                        "detail": str(exc),
                    }
                )
    elif len(recomp_p_entries) == 1:
        idx, comp, raw_p = recomp_p_entries[0]
        _check_significance_honesty(str(comp.get("claim", "")), f"comparisons[{idx}].claim", raw_p, None, errors)

    # 4. Check top-level claims & interpretation text + anti-fabrication significance gate
    has_verified_comparison = any(rc["recomputed"].get("valid") for rc in recomputed_comparisons)
    for idx, claim in enumerate(report.get("claims", [])):
        if isinstance(claim, str):
            _check_text_restraint(claim, is_observational, f"claims[{idx}]", errors)
            if re.search(r"(?i)\bp\s*[<=>]\s*0?\.\d+", claim) and not re.search(
                r"(?i)(cohen|hedges|eta|omega|effect|slope|r2|r\^2|d\s*=|g\s*=|r\s*=|diff|ci|interval|n\s*=)",
                claim,
            ):
                errors.append(
                    {
                        "type": "p_value_only_claim",
                        "location": f"claims[{idx}]",
                        "detail": f"Text claim cites p-value without effect size or n: {claim[:160]}",
                    }
                )
            if (
                not has_verified_comparison
                and SIGNIFICANCE_POSITIVE_RE.search(claim)
                and not SIGNIFICANCE_NEGATION_RE.search(claim)
            ):
                errors.append(
                    {
                        "type": "unverified_significance_claim",
                        "location": f"claims[{idx}]",
                        "detail": "Claim asserts statistical significance without any verified recomputed inferential test.",
                    }
                )
        elif isinstance(claim, dict):
            text = str(claim.get("text", claim.get("statement", "")))
            _check_text_restraint(
                text,
                is_observational,
                f"claims[{idx}]",
                errors,
                p_value=claim.get("p_value") if _is_native_number(claim.get("p_value")) else None,
                equivalence_tested=bool(claim.get("equivalence_test", False)),
            )
            if claim.get("p_value") is not None and (
                (
                    claim.get("effect_size") is None
                    and claim.get("cohens_d") is None
                    and claim.get("hedges_g") is None
                    and claim.get("eta_squared") is None
                    and claim.get("r") is None
                    and claim.get("r_squared") is None
                    and claim.get("slope") is None
                )
                or claim.get("n") is None
            ):
                errors.append(
                    {
                        "type": "p_value_only_claim",
                        "location": f"claims[{idx}]",
                        "detail": "Structured claim reports p_value without both effect_size and n.",
                    }
                )

    for text_key in ("interpretation", "summary", "conclusion"):
        val = report.get(text_key)
        if isinstance(val, str):
            _check_text_restraint(val, is_observational, text_key, errors)
            if (
                not has_verified_comparison
                and SIGNIFICANCE_POSITIVE_RE.search(val)
                and not SIGNIFICANCE_NEGATION_RE.search(val)
            ):
                errors.append(
                    {
                        "type": "unverified_significance_claim",
                        "location": text_key,
                        "detail": f"'{text_key}' asserts statistical significance without any verified recomputed inferential test.",
                    }
                )

    status = "verified" if not errors else "audit_flagged"
    payload = {
        "command": "verify-stats",
        "status": status,
        "strict": strict,
        "study_design": design or "unspecified",
        "source": {
            "kind": parsed["source_kind"],
            "path": str(src_path),
            "sha256": parsed["sha256"],
        },
        "recomputed_summaries": recomputed_summaries,
        "recomputed_comparisons": recomputed_comparisons,
        "multiple_testing": mt_summary,
        "error_count": len(errors),
        "errors": errors,
        "warning_count": len(warnings),
        "warnings": warnings,
        "violation_count": len(errors),
        "violations": errors,
    }
    _write_output(payload, args.out)
    return 2 if (strict and errors) else 0


# ---------------------------------------------------------------------------
# Subcommand 3: verify-result (contract-friendly & non-blocking by default)
# ---------------------------------------------------------------------------


def _resolve_source_file(path_str: str, base_dir: Optional[Path]) -> Tuple[Optional[Path], bool]:
    """Resolve a source path on disk if verifiable.

    Returns (resolved_path_or_none, should_require_exists).
    Accepts /input/..., /app/..., /tmp/..., and relative POSIX paths.
    """
    p = path_str.strip()
    if p.startswith("/"):
        cand = Path(p)
        if cand.is_file():
            return cand, True
        if base_dir is not None:
            alt = base_dir / p.lstrip("/")
            if alt.is_file():
                return alt, True
        # Only require existence on absolute container paths if their root mount exists
        top_root = Path("/" + p.lstrip("/").split("/", 1)[0])
        if p.startswith(("/input/", "/app/")) and not top_root.exists():
            return None, False
        return cand, True
    if base_dir is not None:
        cand = base_dir / p
        return cand, True
    cand = Path(p)
    if cand.is_file():
        return cand, True
    return None, False


NUMERIC_RESULT_KEYS = {
    "n_total", "n_valid", "n_missing", "n_invalid", "n_rows", "n_cols",
    "n_a", "n_b", "n_pairs", "k_groups", "mean", "median", "sample_sd",
    "q1", "q3", "iqr", "min", "max", "mean_diff", "se", "t_stat", "f_stat",
    "u_stat", "z_stat", "df", "df_between", "df_within", "p_value",
    "adjusted_p_value", "multiple_testing_adjusted_p", "cohens_d", "hedges_g",
    "eta_squared", "omega_squared", "rank_biserial_r", "r", "r_squared",
    "adj_r_squared", "slope", "intercept", "se_slope", "se_intercept", "residual_se",
}


def _scan_native_numeric_fields(obj: Any, loc: str, errors: List[Dict[str, Any]]) -> None:
    if isinstance(obj, dict):
        for k, v in obj.items():
            sub_loc = f"{loc}.{k}" if loc else k
            if k in NUMERIC_RESULT_KEYS and v is not None and not _is_native_number(v):
                errors.append(
                    {
                        "type": "non_numeric_field_type",
                        "location": sub_loc,
                        "detail": f"Numeric field '{k}' must be a native JSON number (not {type(v).__name__}): {v!r}",
                    }
                )
            elif k == "ci95" and v is not None:
                if not isinstance(v, list) or len(v) != 2 or not all(_is_native_number(x) for x in v):
                    errors.append(
                        {
                            "type": "non_numeric_field_type",
                            "location": sub_loc,
                            "detail": f"ci95 must be a 2-element list of native JSON numbers; got {v!r}",
                        }
                    )
            else:
                _scan_native_numeric_fields(v, sub_loc, errors)
    elif isinstance(obj, list):
        for i, item in enumerate(obj):
            _scan_native_numeric_fields(item, f"{loc}[{i}]", errors)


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

    errors: List[Dict[str, Any]] = []
    warnings: List[Dict[str, Any]] = []
    base_dir = Path(args.base_dir) if args.base_dir else None
    strict = bool(getattr(args, "strict", False))

    # 1. case_id
    case_id = data.get("case_id")
    if not isinstance(case_id, str) or not case_id.strip():
        errors.append(
            {
                "type": "invalid_case_id",
                "location": "case_id",
                "detail": "case_id must be a non-empty string.",
            }
        )

    # 2. status (accepts standard + native contract statuses)
    status_val = data.get("status")
    status_norm = status_val.strip().lower() if isinstance(status_val, str) else ""
    if not status_norm:
        warnings.append(
            {
                "type": "missing_status",
                "location": "status",
                "detail": "Result JSON omits top-level 'status'.",
            }
        )
    elif status_norm not in ALLOWED_RESULT_STATUSES:
        warnings.append(
            {
                "type": "nonstandard_status",
                "location": "status",
                "detail": f"Non-standard status {status_val!r} (recommended: completed, partial, insufficient_evidence, failed).",
            }
        )

    # 3. sources[] (accepts plain strings OR objects, /input/... or /app/... or relative POSIX; optional sha256 verified when declared)
    sources = data.get("sources")
    has_blocking_issue = False
    if sources is None:
        warnings.append(
            {
                "type": "missing_sources",
                "location": "sources",
                "detail": "Result JSON omits 'sources'; record input file paths for audit traceability.",
            }
        )
    elif not isinstance(sources, list):
        errors.append(
            {
                "type": "invalid_sources",
                "location": "sources",
                "detail": "sources must be a list of file path strings or source objects.",
            }
        )
        has_blocking_issue = True
    else:
        if len(sources) == 0:
            warnings.append(
                {
                    "type": "empty_sources",
                    "location": "sources",
                    "detail": "sources list is empty.",
                }
            )
        for idx, src in enumerate(sources):
            loc = f"sources[{idx}]"
            spath: Optional[str] = None
            sha: Optional[str] = None
            if isinstance(src, str):
                if not src.strip():
                    errors.append(
                        {"type": "invalid_source_entry", "location": loc, "detail": "Source string cannot be empty."}
                    )
                    continue
                spath = src.strip()
            elif isinstance(src, dict):
                raw_p = src.get("path") or src.get("file") or src.get("uri")
                if isinstance(raw_p, str) and raw_p.strip():
                    spath = raw_p.strip()
                elif src.get("id") or src.get("source_id") or src.get("name"):
                    # Native contract citation/source metadata without a file path
                    spath = None
                else:
                    warnings.append(
                        {
                            "type": "source_without_path",
                            "location": loc,
                            "detail": "Source object has no 'path' field.",
                        }
                    )
                if "sha256" in src and src["sha256"] is not None:
                    sha = src["sha256"]
            else:
                errors.append(
                    {"type": "invalid_source_entry", "location": loc, "detail": "Source entry must be a string or object."}
                )
                continue

            sha_ok = False
            if sha is not None:
                if isinstance(sha, str) and bool(HEX64_RE.match(sha)):
                    sha_ok = True
                else:
                    errors.append(
                        {
                            "type": "invalid_source_sha256",
                            "location": f"{loc}.sha256",
                            "detail": f"Declared sha256 must be a 64-character hex digest; got {sha!r}.",
                        }
                    )

            if spath is not None:
                if "\\" in spath or WIN_DRIVE_RE.match(spath) or ".." in spath.split("/"):
                    warnings.append(
                        {
                            "type": "non_portable_source_path",
                            "location": f"{loc}.path" if isinstance(src, dict) else loc,
                            "detail": f"Source path uses Windows separators or parent traversal: {spath!r}",
                        }
                    )
                # Only attempt disk resolution if it looks like a file path (not a URL or prose label)
                looks_like_path = (
                    not spath.startswith(("http://", "https://"))
                    and ("/" in spath or "." in spath)
                    and " " not in spath
                )
                if looks_like_path:
                    disk_file, require_exists = _resolve_source_file(spath, base_dir)
                    if disk_file is not None and disk_file.is_file():
                        if sha_ok and sha is not None:
                            actual_sha = _sha256_bytes(disk_file.read_bytes())
                            if actual_sha.lower() != sha.lower():
                                errors.append(
                                    {
                                        "type": "source_sha256_mismatch",
                                        "location": f"{loc}.sha256",
                                        "detail": f"SHA-256 mismatch for {spath}: reported {sha}, actual {actual_sha}.",
                                    }
                                )
                                has_blocking_issue = True
                    elif require_exists and disk_file is not None:
                        errors.append(
                            {
                                "type": "missing_source_file",
                                "location": f"{loc}.path" if isinstance(src, dict) else loc,
                                "detail": f"Source file does not exist on disk: {spath}",
                            }
                        )
                        has_blocking_issue = True

    # 4. uncertainties[] (accepts plain strings OR structured objects)
    uncertainties = data.get("uncertainties")
    if uncertainties is None:
        warnings.append(
            {
                "type": "missing_uncertainties",
                "location": "uncertainties",
                "detail": "Result JSON omits 'uncertainties' list.",
            }
        )
    elif not isinstance(uncertainties, list):
        errors.append(
            {
                "type": "invalid_uncertainties",
                "location": "uncertainties",
                "detail": "uncertainties must be a list of strings or structured objects.",
            }
        )
    else:
        seen_uids: Set[str] = set()
        for idx, u in enumerate(uncertainties):
            loc = f"uncertainties[{idx}]"
            if isinstance(u, str):
                if not u.strip():
                    warnings.append(
                        {"type": "empty_uncertainty", "location": loc, "detail": "Empty uncertainty string."}
                    )
                continue
            if not isinstance(u, dict):
                errors.append(
                    {
                        "type": "invalid_uncertainty_entry",
                        "location": loc,
                        "detail": "Each uncertainty entry must be a string or object.",
                    }
                )
                continue

            uid = u.get("id")
            if isinstance(uid, str) and uid.strip():
                if uid in seen_uids:
                    warnings.append(
                        {"type": "duplicate_uncertainty_id", "location": f"{loc}.id", "detail": f"Duplicate uncertainty id '{uid}'."}
                    )
                else:
                    seen_uids.add(uid)

            cat = u.get("category")
            sev = u.get("severity")
            desc = u.get("description") or u.get("message") or u.get("detail") or u.get("text")
            if not isinstance(desc, str) or not desc.strip():
                warnings.append(
                    {"type": "missing_uncertainty_description", "location": loc, "detail": "Uncertainty object has no description text."}
                )

            sev_norm = sev.strip().lower() if isinstance(sev, str) else ""
            if sev is not None and sev_norm not in ALLOWED_SEVERITIES:
                warnings.append(
                    {
                        "type": "nonstandard_uncertainty_severity",
                        "location": f"{loc}.severity",
                        "detail": f"Non-standard severity {sev!r} (expected one of {sorted(ALLOWED_SEVERITIES)}).",
                    }
                )

            cat_norm = cat.strip().lower() if isinstance(cat, str) else ""
            if cat_norm in BLOCKING_UNCERTAINTY_CATEGORIES or sev_norm in BLOCKING_SEVERITIES:
                has_blocking_issue = True

    # 5. Native numeric JSON fields check on statistical blocks
    for block_key in ("descriptive_stats", "inferential_tests", "summary_stats", "comparisons", "regression", "anova"):
        if block_key in data:
            _scan_native_numeric_fields(data[block_key], block_key, errors)

    # 6. Text restraint checks on top-level narrative fields
    design = str(data.get("study_design", "")).strip().lower()
    is_observational = design in OBSERVATIONAL_DESIGNS
    for text_key in ("interpretation", "summary", "conclusion"):
        val = data.get(text_key)
        if isinstance(val, str):
            _check_text_restraint(val, is_observational, text_key, errors)

    # 7. Blocking-uncertainty honesty enforcement
    if data.get("missing_raw_data") is True or data.get("assumptions_failed") is True:
        has_blocking_issue = True

    if has_blocking_issue and status_norm in COMPLETED_LIKE_STATUSES:
        errors.append(
            {
                "type": "dishonest_completed_status",
                "location": "status",
                "detail": (
                    "status cannot be 'completed' when sources are missing/mismatched or blocking "
                    "uncertainties/assumption failures are present; use 'partial' or 'insufficient_evidence'."
                ),
            }
        )

    audit_status = "valid" if not errors else "flagged"
    payload = {
        "command": "verify-result",
        "status": audit_status,
        "strict": strict,
        "result_path": str(result_path),
        "case_id": case_id,
        "reported_status": status_val,
        "has_blocking_issue": has_blocking_issue,
        "error_count": len(errors),
        "errors": errors,
        "warning_count": len(warnings),
        "warnings": warnings,
        "violation_count": len(errors),
        "violations": errors,
    }
    _write_output(payload, args.out)
    return 2 if (strict and errors) else 0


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
        description="Deterministic statistical analysis & result-interpretation 3-gate audit CLI (stdlib only).",
    )
    sub = parser.add_subparsers(dest="subcommand", required=True)

    p_prof = sub.add_parser("profile-data", help="Safely profile a raw CSV file or SQLite table.")
    p_prof.add_argument("--csv", default=None, help="Path to input CSV file.")
    p_prof.add_argument("--sqlite", default=None, help="Path to input SQLite database.")
    p_prof.add_argument("--table", default=None, help="SQLite table name (defaults to first table).")
    p_prof.add_argument("--group", default=None, help="Optional grouping column name.")
    p_prof.add_argument("--delimiter", default=",", help="CSV delimiter (default ',').")
    p_prof.add_argument("--missing", nargs="*", default=None, help="Additional missing-value tokens.")
    p_prof.add_argument("--strict", action="store_true", help="Strict mode flag (accepted for CLI consistency).")
    p_prof.add_argument("-o", "--out", default=None, help="Optional JSON output path.")
    p_prof.set_defaults(func=cmd_profile_data)

    p_ver = sub.add_parser(
        "verify-stats",
        help="Recompute and audit statistical report against raw CSV or SQLite (exits 0 by default; --strict exits 2 on errors).",
    )
    p_ver.add_argument("--report", required=True, help="Path to JSON statistical report.")
    p_ver.add_argument("--csv", default=None, help="Path to raw CSV file.")
    p_ver.add_argument("--sqlite", default=None, help="Path to raw SQLite database.")
    p_ver.add_argument("--table", default=None, help="SQLite table name (defaults to first table).")
    p_ver.add_argument("--delimiter", default=",", help="CSV delimiter (default ',').")
    p_ver.add_argument("--missing", nargs="*", default=None, help="Additional missing-value tokens.")
    p_ver.add_argument("--rel-tol", type=float, default=1e-3, help="Relative tolerance (default 1e-3).")
    p_ver.add_argument("--abs-tol", type=float, default=1e-4, help="Absolute tolerance (default 1e-4).")
    p_ver.add_argument("--strict", action="store_true", help="Exit 2 if any audit errors are found.")
    p_ver.add_argument("-o", "--out", default=None, help="Optional JSON output path.")
    p_ver.set_defaults(func=cmd_verify_stats)

    p_res = sub.add_parser(
        "verify-result",
        help="Validate result.json contract and honesty (exits 0 by default; --strict exits 2 on errors).",
    )
    p_res.add_argument("--result", required=True, help="Path to result.json.")
    p_res.add_argument("--base-dir", default=None, help="Optional base directory to verify relative source existence and SHA-256.")
    p_res.add_argument("--strict", action="store_true", help="Exit 2 if any audit errors are found.")
    p_res.add_argument("-o", "--out", default=None, help="Optional JSON output path.")
    p_res.set_defaults(func=cmd_verify_result)

    return parser


def main(argv: Optional[Sequence[str]] = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)
    return int(args.func(args))


if __name__ == "__main__":
    sys.exit(main())
