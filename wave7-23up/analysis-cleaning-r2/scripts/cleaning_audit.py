#!/usr/bin/env python3
"""Zero-dependency scientific data cleaning & processing audit CLI (R2).

Python 3.9+ standard library only.

Subcommands:
  profile-raw      Non-destructively profile a raw CSV/TSV file with
                   measurement-column-scoped missing-value taxonomy,
                   encoding/BOM/line-ending checks, ragged-row detection,
                   and exact/near-duplicate key checks.
  verify-cleaning  Verify row conservation (raw == kept + dropped + quarantined),
                   reversible before/after change log, no silent zero-fill or
                   imputation, deterministic unit_summary & unit/encoding
                   consistency, SHA-256 hashes, and report reconciliation.
  verify-result    Validate /app/output/result.json contract: portable relative
                   POSIX sources (requiring both raw_input and generated output
                   artifacts with verified 64-hex SHA-256), structured typed
                   uncertainties ({id, category, severity, affected_ids,
                   description}), row accounting, and honest status enforcement.

Exit codes:
  0  Passed / completed cleanly
  1  Audit violation(s) detected (structured evidence written to JSON)
  2  I/O, argument, or malformed-input error
"""

from __future__ import annotations

import argparse
import csv
import hashlib
import io
import json
import math
import os
import re
import sys
from collections import Counter, defaultdict
from pathlib import Path
from typing import Any, Dict, List, Optional, Sequence, Tuple


DEFAULT_NA_TOKENS = {
    "na",
    "n/a",
    "nan",
    "null",
    "none",
    "nil",
    "-",
    "--",
    ".",
    "missing",
    "unk",
    "unknown",
}

DEFAULT_NOT_DETECTED_TOKENS = {
    "nd",
    "n.d.",
    "not detected",
    "not_detected",
    "not measured",
    "not_measured",
    "unmeasured",
    "未检测",
    "未检出",
    "未测",
}

DEFAULT_SENTINEL_TOKENS = {
    "-999",
    "-999.0",
    "-9999",
    "-9999.0",
    "9999",
    "9999.0",
    "99999",
    "99999.0",
    "-99",
    "-99.0",
    "-888",
    "-777",
}

BELOW_LOD_RE = re.compile(
    r"^(?:<\s*(?:lod|loq|dl|blq|\d+(?:\.\d+)?(?:e[+-]?\d+)?)|blq|bdl|below\s*lod|below_lod|低于检出限)$",
    re.IGNORECASE,
)

NUMBER_RE = re.compile(r"^[+-]?(?:\d+(?:\.\d*)?|\.\d+)(?:[eE][+-]?\d+)?$")

UNIT_EMBEDDED_RE = re.compile(
    r"^([+-]?(?:\d+(?:\.\d*)?|\.\d+)(?:[eE][+-]?\d+)?)\s*([a-zA-Zµμ%°/][a-zA-Z0-9µμ%°/_^.-]*)$"
)

DATE_LIKE_RE = re.compile(
    r"^(?:\d{4}[-/]\d{1,2}[-/]\d{1,2}(?:[T\s]\d{1,2}:\d{2}(?::\d{2})?(?:Z|[+-]\d{2}:?\d{2})?)?"
    r"|\d{1,2}[-/]\d{1,2}[-/]\d{2,4})$"
)

FREE_TEXT_COLUMN_RE = re.compile(
    r"(?:^|[_\-\s])(notes?|comments?|desc(?:ription)?|remarks?|memo|narrative|"
    r"rationale|reason|explanation|free[_\s]?text|qc[_\s]?notes?|qc[_\s]?comments?|"
    r"audit[_\s]?notes?|message|details?|summary)(?:$|[_\-\s])",
    re.IGNORECASE,
)

VALID_STATUSES = {"completed", "partial", "insufficient_evidence", "failed"}

VALID_UNCERTAINTY_SEVERITIES = {
    "blocking",
    "critical",
    "high",
    "medium",
    "low",
    "info",
}

BLOCKING_UNCERTAINTY_SEVERITIES = {"blocking", "critical"}

BLOCKING_UNCERTAINTY_CATEGORIES = {
    "missing_raw_data",
    "missing_dictionary",
    "missing_units",
    "missing_workorder",
    "corrupted_input",
    "unresolvable_key_conflict",
    "encoding_unrecoverable",
    "row_conservation_failure",
    "schema_mismatch",
    "permission_denied",
}

HEX64_RE = re.compile(r"^[0-9a-fA-F]{64}$")
WIN_DRIVE_RE = re.compile(r"^[a-zA-Z]:[\\/]")

UNIT_CANONICAL_GROUPS = {
    "mg/l": "mass_conc_mg_per_l",
    "ug/ml": "mass_conc_mg_per_l",
    "μg/ml": "mass_conc_mg_per_l",
    "µg/ml": "mass_conc_mg_per_l",
    "mg/ml": "mass_conc_mg_per_ml",
    "g/l": "mass_conc_mg_per_ml",
    "ug/l": "mass_conc_ug_per_l",
    "μg/l": "mass_conc_ug_per_l",
    "µg/l": "mass_conc_ug_per_l",
    "ng/ml": "mass_conc_ug_per_l",
    "umol/l": "molar_conc_umol_per_l",
    "μmol/l": "molar_conc_umol_per_l",
    "µmol/l": "molar_conc_umol_per_l",
    "um": "molar_conc_umol_per_l",
    "μm": "molar_conc_umol_per_l",
    "µm": "molar_conc_umol_per_l",
    "mmol/l": "molar_conc_mmol_per_l",
    "mm": "molar_conc_mmol_per_l",
    "c": "temp_celsius",
    "°c": "temp_celsius",
    "degc": "temp_celsius",
    "celsius": "temp_celsius",
    "k": "temp_kelvin",
    "kelvin": "temp_kelvin",
    "%": "fraction_percent",
    "pct": "fraction_percent",
    "percent": "fraction_percent",
    "ppm": "mass_fraction_ppm",
    "ppb": "mass_fraction_ppb",
}

HEADER_PAREN_UNIT_RE = re.compile(
    r"[\(\[]\s*([a-zA-Zµμ%°][a-zA-Z0-9µμ%°/_^.-]*)\s*[\)\]]\s*$"
)

HEADER_SUFFIX_UNITS: List[Tuple[str, str]] = [
    ("_mg_per_l", "mg/L"),
    ("_mg_l", "mg/L"),
    ("_ug_per_ml", "ug/mL"),
    ("_ug_ml", "ug/mL"),
    ("_mg_per_ml", "mg/mL"),
    ("_mg_ml", "mg/mL"),
    ("_g_per_l", "g/L"),
    ("_g_l", "g/L"),
    ("_ug_per_l", "ug/L"),
    ("_ug_l", "ug/L"),
    ("_ng_per_ml", "ng/mL"),
    ("_ng_ml", "ng/mL"),
    ("_mmol_per_l", "mmol/L"),
    ("_mmol_l", "mmol/L"),
    ("_umol_per_l", "umol/L"),
    ("_umol_l", "umol/L"),
    ("_celsius", "°C"),
    ("_degc", "°C"),
    ("_kelvin", "K"),
    ("_percent", "%"),
    ("_pct", "%"),
    ("_ppm", "ppm"),
    ("_ppb", "ppb"),
    ("_kpa", "kPa"),
    ("_mpa", "MPa"),
    ("_khz", "kHz"),
    ("_hz", "Hz"),
    ("_mv", "mV"),
    ("_ml", "mL"),
    ("_kg", "kg"),
    ("_mg", "mg"),
    ("_ug", "ug"),
    ("_ng", "ng"),
    ("_ms", "ms"),
    ("_min", "min"),
    ("_hr", "h"),
    ("_nm", "nm"),
    ("_um", "um"),
    ("_mm", "mm"),
    ("_cm", "cm"),
    ("_pa", "Pa"),
    ("_c", "°C"),
    ("_k", "K"),
    ("_g", "g"),
    ("_l", "L"),
    ("_s", "s"),
    ("_h", "h"),
    ("_v", "V"),
    ("_m", "m"),
]

CLEANED_OUTPUT_ROLES = {"cleaned_output", "cleaned_table", "output_table"}
CHANGE_LOG_ROLES = {"reversible_change_log", "change_log"}
REPORT_ROLES = {"quality_report", "audit_report", "cleaning_audit", "raw_profile"}


def sha256_file(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as f:
        for chunk in iter(lambda: f.read(65536), b""):
            h.update(chunk)
    return h.hexdigest()


def write_output(payload: Dict[str, Any], out_path: Optional[str]) -> None:
    text = json.dumps(payload, indent=2, ensure_ascii=False) + "\n"
    if out_path:
        p = Path(out_path)
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text(text, encoding="utf-8")
    else:
        sys.stdout.write(text)


def detect_delimiter(sample_lines: Sequence[str]) -> str:
    candidates = [",", "\t", ";", "|"]
    best = ","
    best_score = -1
    non_empty = [ln for ln in sample_lines if ln.strip()][:10]
    if not non_empty:
        return ","
    for delim in candidates:
        counts = [ln.count(delim) for ln in non_empty]
        if counts[0] == 0:
            continue
        consistency = sum(1 for c in counts if c == counts[0])
        score = consistency * 1000 + counts[0]
        if score > best_score:
            best_score = score
            best = delim
    return best


def read_delimited_bytes(
    path: Path, delimiter: Optional[str] = None
) -> Dict[str, Any]:
    raw_bytes = path.read_bytes()
    file_sha = hashlib.sha256(raw_bytes).hexdigest()
    has_bom = raw_bytes.startswith(b"\xef\xbb\xbf")
    body = raw_bytes[3:] if has_bom else raw_bytes

    crlf_count = body.count(b"\r\n")
    lf_only_count = body.count(b"\n") - crlf_count
    if crlf_count > 0 and lf_only_count > 0:
        line_endings = "mixed"
    elif crlf_count > 0:
        line_endings = "CRLF"
    elif lf_only_count > 0:
        line_endings = "LF"
    else:
        line_endings = "none"

    raw_lines = body.splitlines(keepends=True)
    decoded_lines: List[str] = []
    encoding_anomalies: List[Dict[str, Any]] = []

    for idx, line_bytes in enumerate(raw_lines, start=1):
        try:
            decoded = line_bytes.decode("utf-8")
            if "\ufffd" in decoded:
                encoding_anomalies.append(
                    {
                        "line": idx,
                        "issue": "replacement_char_present",
                        "raw_hex": line_bytes.hex()[:200],
                    }
                )
            decoded_lines.append(decoded)
        except UnicodeDecodeError as exc:
            encoding_anomalies.append(
                {
                    "line": idx,
                    "issue": f"utf8_decode_error: {exc.reason}",
                    "raw_hex": line_bytes.hex()[:200],
                }
            )
            decoded_lines.append(line_bytes.decode("utf-8", errors="replace"))

    used_delim = delimiter if delimiter else detect_delimiter(decoded_lines)
    text = "".join(decoded_lines)
    rows: List[List[str]] = []
    if text.strip():
        reader = csv.reader(io.StringIO(text), delimiter=used_delim)
        for row in reader:
            rows.append(row)

    headers: List[str] = rows[0] if rows else []
    data_rows: List[List[str]] = rows[1:] if len(rows) > 1 else []

    header_counts = Counter(headers)
    duplicate_headers = sorted([h for h, c in header_counts.items() if c > 1])

    ragged_rows: List[Dict[str, Any]] = []
    expected_cols = len(headers)
    for r_idx, row in enumerate(data_rows, start=2):
        if len(row) != expected_cols:
            ragged_rows.append(
                {
                    "line": r_idx,
                    "expected_columns": expected_cols,
                    "actual_columns": len(row),
                }
            )

    return {
        "path": str(path),
        "sha256": file_sha,
        "size_bytes": len(raw_bytes),
        "has_utf8_bom": has_bom,
        "line_endings": line_endings,
        "delimiter": used_delim,
        "headers": headers,
        "duplicate_headers": duplicate_headers,
        "data_rows": data_rows,
        "raw_rows": len(data_rows),
        "encoding_anomalies": encoding_anomalies,
        "ragged_rows": ragged_rows,
    }


def classify_cell(raw_value: str, sentinels: set[str]) -> str:
    stripped = raw_value.strip()
    if stripped == "":
        return "blank"
    low = stripped.lower()
    if low in DEFAULT_NOT_DETECTED_TOKENS:
        return "not_detected"
    if BELOW_LOD_RE.match(stripped):
        return "below_lod"
    if low in DEFAULT_NA_TOKENS:
        return "na_token"
    if stripped in sentinels or low in sentinels:
        return "sentinel_code"
    if NUMBER_RE.match(stripped):
        try:
            val = float(stripped)
            if math.isnan(val) or math.isinf(val):
                return "na_token"
            if val == 0.0:
                return "true_zero"
            return "numeric_valid"
        except ValueError:
            return "non_numeric_text"
    if DATE_LIKE_RE.match(stripped):
        return "date_like"
    if UNIT_EMBEDDED_RE.match(stripped):
        return "unit_embedded"
    return "non_numeric_text"


def is_free_text_column_name(col_name: str) -> bool:
    return bool(FREE_TEXT_COLUMN_RE.search(col_name.strip()))


def extract_header_unit(header: str) -> Optional[str]:
    h = header.strip()
    if not h:
        return None
    m = HEADER_PAREN_UNIT_RE.search(h)
    if m:
        return m.group(1).strip()
    low = h.lower()
    for suffix, canonical in HEADER_SUFFIX_UNITS:
        if low.endswith(suffix) and len(low) > len(suffix):
            return canonical
    return None


def is_missing_or_sentinel_token(raw_value: Any, sentinels: set[str]) -> bool:
    if raw_value is None:
        return True
    s = str(raw_value).strip()
    cat = classify_cell(s, sentinels)
    return cat in {"blank", "na_token", "sentinel_code", "below_lod", "not_detected"}


def is_zero_value(val: Any) -> bool:
    if val is None or isinstance(val, bool):
        return False
    if isinstance(val, (int, float)):
        return float(val) == 0.0
    s = str(val).strip()
    if NUMBER_RE.match(s):
        try:
            return float(s) == 0.0
        except ValueError:
            return False
    return False


def cmd_profile_raw(args: argparse.Namespace) -> int:
    csv_path = Path(args.csv)
    if not csv_path.is_file():
        write_output(
            {"status": "error", "error": f"CSV file not found: {csv_path}"},
            args.output,
        )
        return 2

    delim = "\t" if args.delimiter == "\\t" else args.delimiter
    parsed = read_delimited_bytes(csv_path, delimiter=delim)

    if parsed["duplicate_headers"]:
        write_output(
            {
                "status": "error",
                "error": "Duplicate column headers detected",
                "duplicate_headers": parsed["duplicate_headers"],
                "sha256": parsed["sha256"],
            },
            args.output,
        )
        return 2

    sentinels = set(DEFAULT_SENTINEL_TOKENS)
    if args.sentinels:
        for tok in args.sentinels.split(","):
            t = tok.strip()
            if t:
                sentinels.add(t)
                sentinels.add(t.lower())

    headers = parsed["headers"]
    data_rows = parsed["data_rows"]

    key_cols: List[str] = []
    if args.key:
        key_cols = [c.strip() for c in args.key.split(",") if c.strip()]
        missing_keys = [c for c in key_cols if c not in headers]
        if missing_keys:
            write_output(
                {
                    "status": "error",
                    "error": f"Key column(s) not found in headers: {missing_keys}",
                    "headers": headers,
                },
                args.output,
            )
            return 2

    explicit_measurement_cols: set[str] = set()
    if args.measurement_columns:
        explicit_measurement_cols = {
            c.strip() for c in args.measurement_columns.split(",") if c.strip()
        }

    col_profiles: Dict[str, Any] = {}
    for col_idx, col_name in enumerate(headers):
        raw_counts: Counter[str] = Counter()
        padded_count = 0
        distinct_samples: List[str] = []
        seen_samples: set[str] = set()
        numeric_vals: List[float] = []
        cells: List[str] = []

        for row in data_rows:
            cell = row[col_idx] if col_idx < len(row) else ""
            cells.append(cell)
            if cell != cell.strip() and cell.strip() != "":
                padded_count += 1
            cat = classify_cell(cell, sentinels)
            raw_counts[cat] += 1
            s_val = cell.strip()
            if s_val and s_val not in seen_samples and len(distinct_samples) < 10:
                seen_samples.add(s_val)
                distinct_samples.append(s_val)

        n_total = len(data_rows)
        n_non_blank = n_total - raw_counts["blank"]
        n_numeric_like = (
            raw_counts["numeric_valid"]
            + raw_counts["true_zero"]
            + raw_counts["unit_embedded"]
        )
        n_missing_tokens = (
            raw_counts["na_token"]
            + raw_counts["sentinel_code"]
            + raw_counts["below_lod"]
            + raw_counts["not_detected"]
        )

        # Scope missing-value taxonomy scanning to measurement/numeric-like columns
        # to avoid false positives on free-text notes/comments/descriptions or flags.
        if col_name in explicit_measurement_cols:
            column_role = "measurement"
            taxonomy_scanned = True
        elif is_free_text_column_name(col_name):
            column_role = "free_text"
            taxonomy_scanned = False
        elif col_name in key_cols:
            column_role = "identifier"
            taxonomy_scanned = False
        elif n_numeric_like > 0:
            column_role = "measurement"
            taxonomy_scanned = True
        elif raw_counts["date_like"] > 0 and raw_counts["non_numeric_text"] == 0:
            column_role = "date"
            taxonomy_scanned = False
        elif (
            n_non_blank > 0
            and n_missing_tokens == n_non_blank
            and raw_counts["non_numeric_text"] == 0
        ):
            column_role = "measurement"
            taxonomy_scanned = True
        else:
            column_role = "categorical_or_text"
            taxonomy_scanned = False

        counts: Counter[str] = Counter()
        if taxonomy_scanned:
            counts = raw_counts
            for cell in cells:
                c = classify_cell(cell, sentinels)
                if c in {"numeric_valid", "true_zero"}:
                    numeric_vals.append(float(cell.strip()))
        else:
            for cell in cells:
                stripped = cell.strip()
                if stripped == "":
                    counts["blank"] += 1
                elif column_role == "date":
                    if DATE_LIKE_RE.match(stripped):
                        counts["date_like"] += 1
                    elif stripped.lower() in DEFAULT_NA_TOKENS:
                        counts["na_token"] += 1
                    else:
                        counts["non_numeric_text"] += 1
                else:
                    counts["non_numeric_text"] += 1

        n_missing_taxonomy = (
            counts["blank"]
            + counts["na_token"]
            + counts["sentinel_code"]
            + counts["below_lod"]
            + counts["not_detected"]
        )
        col_profiles[col_name] = {
            "column_role": column_role,
            "taxonomy_scanned": taxonomy_scanned,
            "n_total": n_total,
            "missing_taxonomy": {
                "blank": counts["blank"],
                "na_token": counts["na_token"],
                "sentinel_code": counts["sentinel_code"],
                "below_lod": counts["below_lod"],
                "not_detected": counts["not_detected"],
                "total_non_value": n_missing_taxonomy,
            },
            "value_taxonomy": {
                "numeric_valid": counts["numeric_valid"],
                "true_zero": counts["true_zero"],
                "date_like": counts["date_like"],
                "unit_embedded": counts["unit_embedded"],
                "non_numeric_text": counts["non_numeric_text"],
            },
            "whitespace_padded": padded_count,
            "numeric_min": min(numeric_vals) if numeric_vals else None,
            "numeric_max": max(numeric_vals) if numeric_vals else None,
            "sample_values": distinct_samples,
        }

    exact_row_counts = Counter(tuple(r) for r in data_rows)
    exact_duplicate_rows = sum(c - 1 for c in exact_row_counts.values() if c > 1)

    key_analysis: Optional[Dict[str, Any]] = None
    if key_cols:
        key_indices = [headers.index(c) for c in key_cols]
        exact_key_groups: Dict[Tuple[str, ...], List[int]] = defaultdict(list)
        norm_key_groups: Dict[Tuple[str, ...], List[int]] = defaultdict(list)
        for r_idx, row in enumerate(data_rows, start=1):
            exact_k = tuple(row[i] if i < len(row) else "" for i in key_indices)
            norm_k = tuple(
                re.sub(r"\s+", " ", (row[i] if i < len(row) else "").strip().lower())
                for i in key_indices
            )
            exact_key_groups[exact_k].append(r_idx)
            norm_key_groups[norm_k].append(r_idx)

        exact_dups = {
            "|".join(k): v for k, v in exact_key_groups.items() if len(v) > 1
        }
        near_dups = {}
        for nk, rows_list in norm_key_groups.items():
            if len(rows_list) > 1:
                raw_variants = {
                    "|".join(
                        data_rows[r - 1][i] if i < len(data_rows[r - 1]) else ""
                        for i in key_indices
                    )
                    for r in rows_list
                }
                if len(raw_variants) > 1:
                    near_dups["|".join(nk)] = {
                        "row_indices": rows_list,
                        "raw_variants": sorted(raw_variants),
                    }

        key_analysis = {
            "key_columns": key_cols,
            "exact_duplicate_key_groups": exact_dups,
            "exact_duplicate_key_group_count": len(exact_dups),
            "near_duplicate_key_groups": near_dups,
            "near_duplicate_key_group_count": len(near_dups),
        }

    has_anomalies = bool(
        parsed["encoding_anomalies"]
        or parsed["ragged_rows"]
        or parsed["has_utf8_bom"]
        or exact_duplicate_rows > 0
        or any(
            p["taxonomy_scanned"]
            and (
                p["missing_taxonomy"]["sentinel_code"] > 0
                or p["missing_taxonomy"]["below_lod"] > 0
                or p["value_taxonomy"]["unit_embedded"] > 0
            )
            for p in col_profiles.values()
        )
    )
    if len(headers) == 0 or len(data_rows) == 0:
        status = "empty_table"
    elif has_anomalies:
        status = "completed_with_anomalies"
    else:
        status = "completed"

    payload: Dict[str, Any] = {
        "status": status,
        "file": {
            "path": parsed["path"],
            "sha256": parsed["sha256"],
            "size_bytes": parsed["size_bytes"],
            "has_utf8_bom": parsed["has_utf8_bom"],
            "line_endings": parsed["line_endings"],
            "delimiter": parsed["delimiter"],
        },
        "shape": {
            "raw_rows": parsed["raw_rows"],
            "column_count": len(headers),
            "headers": headers,
        },
        "exact_duplicate_rows": exact_duplicate_rows,
        "encoding_anomalies": parsed["encoding_anomalies"],
        "ragged_rows": parsed["ragged_rows"],
        "columns": col_profiles,
    }
    if key_analysis is not None:
        payload["key_analysis"] = key_analysis

    write_output(payload, args.output)
    return 0


def load_change_log(path: Path) -> Tuple[List[Dict[str, Any]], Optional[str]]:
    text = path.read_text(encoding="utf-8").strip()
    if not text:
        return [], None
    if path.suffix.lower() == ".jsonl":
        entries: List[Dict[str, Any]] = []
        for idx, line in enumerate(text.splitlines(), start=1):
            ln = line.strip()
            if not ln:
                continue
            try:
                obj = json.loads(ln)
            except json.JSONDecodeError as exc:
                return [], f"Malformed JSONL at line {idx}: {exc}"
            if not isinstance(obj, dict):
                return [], f"JSONL line {idx} must be a JSON object"
            entries.append(obj)
        return entries, None
    try:
        data = json.loads(text)
    except json.JSONDecodeError as exc:
        return [], f"Malformed JSON in change log: {exc}"
    if isinstance(data, list):
        if not all(isinstance(x, dict) for x in data):
            return [], "Change log array entries must all be JSON objects"
        return data, None
    if isinstance(data, dict) and isinstance(data.get("changes"), list):
        changes = data["changes"]
        if not all(isinstance(x, dict) for x in changes):
            return [], "Change log 'changes' entries must all be JSON objects"
        return changes, None
    return [], "Change log JSON must be a list of objects or {'changes': [...]}"


def cmd_verify_cleaning(args: argparse.Namespace) -> int:
    raw_path = Path(args.raw)
    cleaned_path = Path(args.cleaned)
    log_path = Path(args.log)

    for label, p in [("raw", raw_path), ("cleaned", cleaned_path), ("log", log_path)]:
        if not p.is_file():
            write_output(
                {"status": "error", "error": f"{label} file not found: {p}"},
                args.output,
            )
            return 2

    quarantined_path: Optional[Path] = None
    if args.quarantined:
        quarantined_path = Path(args.quarantined)
        if not quarantined_path.is_file():
            write_output(
                {
                    "status": "error",
                    "error": f"quarantined file not found: {quarantined_path}",
                },
                args.output,
            )
            return 2

    report_data: Optional[Dict[str, Any]] = None
    report_path: Optional[Path] = None
    if args.report:
        report_path = Path(args.report)
        if not report_path.is_file():
            write_output(
                {"status": "error", "error": f"report file not found: {report_path}"},
                args.output,
            )
            return 2
        try:
            loaded = json.loads(report_path.read_text(encoding="utf-8"))
            if not isinstance(loaded, dict):
                raise ValueError("Report JSON must be an object")
            report_data = loaded
        except Exception as exc:
            write_output(
                {"status": "error", "error": f"Malformed report JSON: {exc}"},
                args.output,
            )
            return 2

    change_log, log_err = load_change_log(log_path)
    if log_err:
        write_output({"status": "error", "error": log_err}, args.output)
        return 2

    delim = "\t" if args.delimiter == "\\t" else args.delimiter
    raw_parsed = read_delimited_bytes(raw_path, delimiter=delim)
    cleaned_parsed = read_delimited_bytes(cleaned_path, delimiter=delim)
    quarantined_parsed = (
        read_delimited_bytes(quarantined_path, delimiter=delim)
        if quarantined_path
        else None
    )

    sentinels = set(DEFAULT_SENTINEL_TOKENS)
    if args.sentinels:
        for tok in args.sentinels.split(","):
            t = tok.strip()
            if t:
                sentinels.add(t)
                sentinels.add(t.lower())

    violations: List[Dict[str, Any]] = []

    # 1. Non-destructive raw check
    if os.path.realpath(str(raw_path)) == os.path.realpath(str(cleaned_path)):
        violations.append(
            {
                "type": "raw_overwritten_in_place",
                "detail": "Cleaned output points to the same file as raw input; raw files must never be mutated in place.",
            }
        )

    # 2. Cleaned encoding & structure hygiene
    if cleaned_parsed["encoding_anomalies"]:
        violations.append(
            {
                "type": "cleaned_encoding_anomaly",
                "detail": f"Cleaned file contains {len(cleaned_parsed['encoding_anomalies'])} UTF-8/replacement-char encoding anomalies.",
                "count": len(cleaned_parsed["encoding_anomalies"]),
            }
        )
    if cleaned_parsed["has_utf8_bom"]:
        violations.append(
            {
                "type": "cleaned_utf8_bom_present",
                "detail": "Cleaned CSV retains a UTF-8 BOM; normalize to clean UTF-8 without BOM.",
            }
        )
    if cleaned_parsed["duplicate_headers"]:
        violations.append(
            {
                "type": "cleaned_duplicate_headers",
                "detail": f"Duplicate headers in cleaned file: {cleaned_parsed['duplicate_headers']}",
            }
        )
    if cleaned_parsed["ragged_rows"]:
        violations.append(
            {
                "type": "cleaned_ragged_rows",
                "detail": f"Cleaned file contains {len(cleaned_parsed['ragged_rows'])} ragged rows.",
                "count": len(cleaned_parsed["ragged_rows"]),
            }
        )

    padded_headers = [h for h in cleaned_parsed["headers"] if h != h.strip()]
    if padded_headers:
        violations.append(
            {
                "type": "cleaned_header_whitespace",
                "detail": f"Cleaned headers have leading/trailing whitespace: {padded_headers}",
            }
        )

    # 3. Reversible before/after change log validation
    drop_actions = {"drop_row", "deduplicate_drop", "drop_duplicate", "remove_row"}
    quarantine_actions = {"quarantine_row", "quarantine"}
    impute_actions = {"impute", "mean_impute", "median_impute", "zero_fill", "fill_zero"}

    logged_drop_rows: set[str] = set()
    logged_quarantine_rows: set[str] = set()

    for idx, entry in enumerate(change_log):
        row_ref = entry.get("row_id", entry.get("raw_row_index"))
        action = str(entry.get("action", "")).strip()
        reason = entry.get("reason", entry.get("rule_id"))
        has_before = "before" in entry
        has_after = "after" in entry

        missing_fields = []
        if row_ref is None or str(row_ref).strip() == "":
            missing_fields.append("row_id/raw_row_index")
        if not action:
            missing_fields.append("action")
        if not has_before:
            missing_fields.append("before")
        if not has_after:
            missing_fields.append("after")
        if reason is None or str(reason).strip() == "":
            missing_fields.append("reason/rule_id")

        if missing_fields:
            violations.append(
                {
                    "type": "irreversible_change_log_entry",
                    "entry_index": idx,
                    "detail": f"Change log entry {idx} missing required reversibility fields: {missing_fields}",
                }
            )
            continue

        act_low = action.lower()
        if act_low in drop_actions:
            logged_drop_rows.add(str(row_ref))
        if act_low in quarantine_actions:
            logged_quarantine_rows.add(str(row_ref))

        before_val = entry.get("before")
        after_val = entry.get("after")
        if act_low in impute_actions:
            violations.append(
                {
                    "type": "prohibited_imputation_or_zero_fill",
                    "entry_index": idx,
                    "detail": f"Change log entry {idx} uses prohibited imputation/zero-fill action '{action}'.",
                }
            )
        elif (
            act_low not in drop_actions
            and act_low not in quarantine_actions
            and is_missing_or_sentinel_token(before_val, sentinels)
            and is_zero_value(after_val)
        ):
            violations.append(
                {
                    "type": "silent_zero_fill_detected",
                    "entry_index": idx,
                    "column": entry.get("column"),
                    "detail": f"Missing/sentinel value '{before_val}' was converted to zero ('{after_val}') at entry {idx}.",
                }
            )

    # 4. Row-conservation accounting: raw_rows == kept_rows + dropped_rows + quarantined_rows
    raw_rows = raw_parsed["raw_rows"]
    kept_rows = cleaned_parsed["raw_rows"]
    quarantined_rows = (
        quarantined_parsed["raw_rows"]
        if quarantined_parsed is not None
        else (
            int(report_data["quarantined_rows"])
            if report_data and isinstance(report_data.get("quarantined_rows"), int)
            else len(logged_quarantine_rows)
        )
    )
    dropped_rows = (
        int(args.dropped_rows)
        if args.dropped_rows is not None
        else (
            int(report_data["dropped_rows"])
            if report_data and isinstance(report_data.get("dropped_rows"), int)
            else len(logged_drop_rows)
        )
    )

    accounted_rows = kept_rows + dropped_rows + quarantined_rows
    if raw_rows != accounted_rows:
        violations.append(
            {
                "type": "row_conservation_violation",
                "detail": (
                    f"Row conservation failed: raw_rows ({raw_rows}) != "
                    f"kept_rows ({kept_rows}) + dropped_rows ({dropped_rows}) + "
                    f"quarantined_rows ({quarantined_rows}) = {accounted_rows}."
                ),
                "raw_rows": raw_rows,
                "kept_rows": kept_rows,
                "dropped_rows": dropped_rows,
                "quarantined_rows": quarantined_rows,
            }
        )

    if dropped_rows > 0 and len(logged_drop_rows) < dropped_rows:
        violations.append(
            {
                "type": "undocumented_row_drop",
                "detail": (
                    f"dropped_rows ({dropped_rows}) exceeds documented drop entries "
                    f"in change log ({len(logged_drop_rows)})."
                ),
            }
        )

    if quarantined_rows > 0 and len(logged_quarantine_rows) < quarantined_rows:
        violations.append(
            {
                "type": "undocumented_row_quarantine",
                "detail": (
                    f"quarantined_rows ({quarantined_rows}) exceeds documented quarantine entries "
                    f"in change log ({len(logged_quarantine_rows)})."
                ),
            }
        )

    # 5. Cross-table zero-fill & residual sentinel check on numeric columns
    cleaned_headers = cleaned_parsed["headers"]
    raw_headers = raw_parsed["headers"]

    numeric_cols: List[str] = []
    if args.numeric_columns:
        numeric_cols = [c.strip() for c in args.numeric_columns.split(",") if c.strip()]
    else:
        for col_idx, col_name in enumerate(cleaned_headers):
            if is_free_text_column_name(col_name):
                continue
            non_empty = 0
            num_like = 0
            for row in cleaned_parsed["data_rows"]:
                val = row[col_idx].strip() if col_idx < len(row) else ""
                if not val:
                    continue
                non_empty += 1
                if NUMBER_RE.match(val):
                    num_like += 1
            if non_empty > 0 and num_like / non_empty >= 0.5:
                numeric_cols.append(col_name)

    for col_name in numeric_cols:
        if col_name not in cleaned_headers:
            violations.append(
                {
                    "type": "missing_numeric_column_in_cleaned",
                    "column": col_name,
                    "detail": f"Expected numeric column '{col_name}' not found in cleaned CSV.",
                }
            )
            continue
        c_idx = cleaned_headers.index(col_name)
        cleaned_zeros = 0
        residual_sentinels = 0
        for row in cleaned_parsed["data_rows"]:
            cell = row[c_idx] if c_idx < len(row) else ""
            cat = classify_cell(cell, sentinels)
            if cat == "true_zero":
                cleaned_zeros += 1
            elif cat == "sentinel_code":
                residual_sentinels += 1
        if residual_sentinels > 0:
            violations.append(
                {
                    "type": "residual_sentinel_in_cleaned",
                    "column": col_name,
                    "count": residual_sentinels,
                    "detail": f"Column '{col_name}' in cleaned CSV still contains {residual_sentinels} sentinel code(s).",
                }
            )
        if col_name in raw_headers:
            r_idx = raw_headers.index(col_name)
            raw_zeros = sum(
                1
                for row in raw_parsed["data_rows"]
                if classify_cell(row[r_idx] if r_idx < len(row) else "", sentinels)
                == "true_zero"
            )
            raw_missing_like = sum(
                1
                for row in raw_parsed["data_rows"]
                if classify_cell(row[r_idx] if r_idx < len(row) else "", sentinels)
                in {"blank", "na_token", "sentinel_code", "below_lod", "not_detected"}
            )
            if cleaned_zeros > raw_zeros and raw_missing_like > 0:
                violations.append(
                    {
                        "type": "silent_zero_fill_detected",
                        "column": col_name,
                        "detail": (
                            f"Column '{col_name}' gained {cleaned_zeros - raw_zeros} zero(s) "
                            f"(raw zeros={raw_zeros}, cleaned zeros={cleaned_zeros}) while raw had "
                            f"{raw_missing_like} missing/sentinel/below_lod/ND cell(s)."
                        ),
                    }
                )

    # 6. Deterministic unit_summary & unit consistency check
    unit_cols: List[str] = []
    if args.unit_column:
        unit_cols = [c.strip() for c in args.unit_column.split(",") if c.strip()]
    else:
        for h in cleaned_headers:
            low_h = h.strip().lower()
            if low_h in {"unit", "units", "measurement_unit"} or low_h.endswith(
                ("_unit", "_units")
            ):
                unit_cols.append(h)

    unit_columns_info: Dict[str, Any] = {}
    canonical_column_units: Dict[str, str] = {}
    single_table_unit: Optional[str] = None

    for ucol in unit_cols:
        if ucol not in cleaned_headers:
            violations.append(
                {
                    "type": "missing_unit_column",
                    "column": ucol,
                    "detail": f"Specified unit column '{ucol}' not found in cleaned CSV.",
                }
            )
            continue
        u_idx = cleaned_headers.index(ucol)
        cleaned_units_list = [
            (row[u_idx].strip() if u_idx < len(row) else "")
            for row in cleaned_parsed["data_rows"]
        ]
        non_empty_units = [u for u in cleaned_units_list if u]
        distinct_cleaned_units = sorted(set(non_empty_units))

        distinct_raw_units: List[str] = []
        if ucol in raw_headers:
            ru_idx = raw_headers.index(ucol)
            distinct_raw_units = sorted(
                {
                    row[ru_idx].strip()
                    for row in raw_parsed["data_rows"]
                    if ru_idx < len(row) and row[ru_idx].strip()
                }
            )

        by_canonical: Dict[str, set[str]] = defaultdict(set)
        by_lower: Dict[str, set[str]] = defaultdict(set)
        for u in non_empty_units:
            low = u.lower()
            by_lower[low].add(u)
            canon = UNIT_CANONICAL_GROUPS.get(low)
            if canon:
                by_canonical[canon].add(u)

        unit_columns_info[ucol] = {
            "raw_units": distinct_raw_units,
            "cleaned_units": distinct_cleaned_units,
            "canonical_groups": sorted(by_canonical.keys()),
        }
        if len(distinct_cleaned_units) == 1:
            canonical_column_units[ucol] = distinct_cleaned_units[0]
            if len(unit_cols) == 1:
                single_table_unit = distinct_cleaned_units[0]

        for low_u, variants in by_lower.items():
            if len(variants) > 1:
                violations.append(
                    {
                        "type": "inconsistent_unit_variants",
                        "column": ucol,
                        "detail": f"Case-inconsistent unit variants remain in '{ucol}': {sorted(variants)}",
                    }
                )
        for canon_group, variants in by_canonical.items():
            if len(variants) > 1:
                violations.append(
                    {
                        "type": "inconsistent_unit_variants",
                        "column": ucol,
                        "detail": f"Equivalent unnormalized unit variants remain in '{ucol}' ({canon_group}): {sorted(variants)}",
                    }
                )

    # Extract canonical column units from cleaned headers (parentheticals or suffixes)
    for h in cleaned_headers:
        hdr_unit = extract_header_unit(h)
        if hdr_unit:
            canonical_column_units[h] = hdr_unit
        elif single_table_unit and h in numeric_cols and h not in canonical_column_units:
            canonical_column_units[h] = single_table_unit

    # Detect embedded units in raw columns (e.g. "12.5 mg/L" -> numeric in cleaned)
    embedded_units_in_raw: Dict[str, List[str]] = {}
    for r_idx, h in enumerate(raw_headers):
        if is_free_text_column_name(h):
            continue
        found_units: set[str] = set()
        for row in raw_parsed["data_rows"]:
            cell = row[r_idx].strip() if r_idx < len(row) else ""
            if classify_cell(cell, sentinels) == "unit_embedded":
                m = UNIT_EMBEDDED_RE.match(cell)
                if m:
                    found_units.add(m.group(2))
        if found_units:
            embedded_units_in_raw[h] = sorted(found_units)

    # Detect unit normalizations logged in change_log
    norm_counter: Counter[Tuple[str, str, str, str]] = Counter()
    unit_col_set = set(unit_cols)
    for entry in change_log:
        action = str(entry.get("action", "")).strip()
        col = str(entry.get("column", "")).strip()
        if "unit" in action.lower() or (col and col in unit_col_set):
            before_s = "" if entry.get("before") is None else str(entry.get("before"))
            after_s = "" if entry.get("after") is None else str(entry.get("after"))
            norm_counter[(col or "*", before_s, after_s, action)] += 1

    detected_normalizations: List[Dict[str, Any]] = [
        {
            "column": col,
            "before": before_s,
            "after": after_s,
            "action": action,
            "count": count,
        }
        for (col, before_s, after_s, action), count in sorted(norm_counter.items())
    ]

    unit_summary: Dict[str, Any] = {
        "unit_columns": unit_columns_info,
        "canonical_column_units": dict(sorted(canonical_column_units.items())),
        "detected_normalizations": detected_normalizations,
        "embedded_units_in_raw": dict(sorted(embedded_units_in_raw.items())),
        "normalization_count": sum(d["count"] for d in detected_normalizations),
    }

    # 7. Primary key uniqueness check on cleaned table (if --key provided)
    if args.key:
        key_cols = [c.strip() for c in args.key.split(",") if c.strip()]
        missing_k = [c for c in key_cols if c not in cleaned_headers]
        if missing_k:
            violations.append(
                {
                    "type": "missing_key_column_in_cleaned",
                    "detail": f"Key column(s) missing in cleaned CSV: {missing_k}",
                }
            )
        else:
            k_indices = [cleaned_headers.index(c) for c in key_cols]
            seen_keys: Counter[Tuple[str, ...]] = Counter()
            for row in cleaned_parsed["data_rows"]:
                k = tuple(
                    re.sub(r"\s+", " ", (row[i] if i < len(row) else "").strip().lower())
                    for i in k_indices
                )
                seen_keys[k] += 1
            dup_keys = {"|".join(k): c for k, c in seen_keys.items() if c > 1}
            if dup_keys:
                violations.append(
                    {
                        "type": "residual_duplicate_keys_in_cleaned",
                        "detail": f"Cleaned CSV still contains {len(dup_keys)} duplicate key group(s): {dup_keys}",
                    }
                )

    # 8. Quality report reconciliation (if --report provided)
    if report_data is not None:
        expected_map = {
            "raw_rows": raw_rows,
            "kept_rows": kept_rows,
            "cleaned_rows": kept_rows,
            "dropped_rows": dropped_rows,
            "quarantined_rows": quarantined_rows,
            "change_count": len(change_log),
        }
        for field, actual_val in expected_map.items():
            if field in report_data and report_data[field] != actual_val:
                violations.append(
                    {
                        "type": "report_table_mismatch",
                        "field": field,
                        "reported": report_data[field],
                        "actual": actual_val,
                        "detail": f"Quality report '{field}' ({report_data[field]}) != actual ({actual_val}).",
                    }
                )
        if "raw_sha256" in report_data and report_data["raw_sha256"] != raw_parsed["sha256"]:
            violations.append(
                {
                    "type": "report_sha256_mismatch",
                    "field": "raw_sha256",
                    "detail": "Quality report raw_sha256 does not match raw CSV SHA-256.",
                }
            )
        if (
            "cleaned_sha256" in report_data
            and report_data["cleaned_sha256"] != cleaned_parsed["sha256"]
        ):
            violations.append(
                {
                    "type": "report_sha256_mismatch",
                    "field": "cleaned_sha256",
                    "detail": "Quality report cleaned_sha256 does not match cleaned CSV SHA-256.",
                }
            )

    status = "verified" if not violations else "audit_failed"
    payload: Dict[str, Any] = {
        "status": status,
        "hashes": {
            "raw_sha256": raw_parsed["sha256"],
            "cleaned_sha256": cleaned_parsed["sha256"],
            "quarantined_sha256": (
                quarantined_parsed["sha256"] if quarantined_parsed else None
            ),
            "change_log_sha256": sha256_file(log_path),
            "report_sha256": sha256_file(report_path) if report_path else None,
        },
        "row_accounting": {
            "raw_rows": raw_rows,
            "kept_rows": kept_rows,
            "dropped_rows": dropped_rows,
            "quarantined_rows": quarantined_rows,
            "conserved": raw_rows == accounted_rows,
        },
        "change_log_summary": {
            "total_entries": len(change_log),
            "documented_drop_rows": len(logged_drop_rows),
            "documented_quarantine_rows": len(logged_quarantine_rows),
        },
        "unit_summary": unit_summary,
        "violation_count": len(violations),
        "violations": violations,
    }
    write_output(payload, args.output)
    return 0 if not violations else 1


def is_portable_relative_posix_path(path_str: Any) -> bool:
    if not path_str or not isinstance(path_str, str):
        return False
    s = path_str.strip()
    if not s or s == ".":
        return False
    if s.startswith("/") or "\\" in s:
        return False
    if "://" in s or WIN_DRIVE_RE.match(s):
        return False
    parts = s.split("/")
    if ".." in parts:
        return False
    return True


def cmd_verify_result(args: argparse.Namespace) -> int:
    result_path = Path(args.result)
    if not result_path.is_file():
        write_output(
            {"status": "error", "error": f"Result JSON not found: {result_path}"},
            args.output,
        )
        return 2

    try:
        data = json.loads(result_path.read_text(encoding="utf-8"))
        if not isinstance(data, dict):
            raise ValueError("result.json root must be a JSON object")
    except Exception as exc:
        write_output(
            {"status": "error", "error": f"Malformed result JSON: {exc}"},
            args.output,
        )
        return 2

    base_dir = Path(args.base_dir) if args.base_dir else None
    input_dir = Path(args.input_dir) if args.input_dir else None
    violations: List[Dict[str, Any]] = []

    case_id = data.get("case_id")
    if not isinstance(case_id, str) or not case_id.strip():
        violations.append(
            {
                "type": "missing_or_invalid_case_id",
                "detail": "'case_id' must be a non-empty string.",
            }
        )

    status = data.get("status")
    if status not in VALID_STATUSES:
        violations.append(
            {
                "type": "invalid_status",
                "detail": f"'status' must be one of {sorted(VALID_STATUSES)}, got {status!r}.",
            }
        )

    # Validate structured typed uncertainties first so missing_raw_data context is known
    uncertainties = data.get("uncertainties")
    if uncertainties is None:
        violations.append(
            {
                "type": "missing_uncertainties_field",
                "detail": "'uncertainties' field is required (use [] if none).",
            }
        )
        uncertainties = []
    elif not isinstance(uncertainties, list):
        violations.append(
            {
                "type": "invalid_uncertainties_field",
                "detail": "'uncertainties' must be a list of structured objects.",
            }
        )
        uncertainties = []

    has_blocking_uncertainty = False
    has_missing_raw_data_uncertainty = False
    seen_unc_ids: set[str] = set()

    for idx, unc in enumerate(uncertainties):
        if not isinstance(unc, dict):
            violations.append(
                {
                    "type": "untyped_uncertainty_entry",
                    "index": idx,
                    "detail": (
                        f"uncertainties[{idx}] must be a structured object with "
                        "{id, category, severity, affected_ids, description}."
                    ),
                }
            )
            continue

        uid = unc.get("id")
        ucategory = unc.get("category")
        useverity = unc.get("severity")
        uaffected = unc.get("affected_ids")
        udesc = unc.get("description")

        if not isinstance(uid, str) or not uid.strip():
            violations.append(
                {
                    "type": "missing_uncertainty_id",
                    "index": idx,
                    "detail": f"uncertainties[{idx}] missing non-empty string 'id'.",
                }
            )
        else:
            uid_clean = uid.strip()
            if uid_clean in seen_unc_ids:
                violations.append(
                    {
                        "type": "duplicate_uncertainty_id",
                        "index": idx,
                        "id": uid_clean,
                        "detail": f"Duplicate uncertainty id '{uid_clean}' at uncertainties[{idx}].",
                    }
                )
            seen_unc_ids.add(uid_clean)

        if not isinstance(ucategory, str) or not ucategory.strip():
            violations.append(
                {
                    "type": "missing_uncertainty_category",
                    "index": idx,
                    "detail": f"uncertainties[{idx}] missing non-empty string 'category'.",
                }
            )
        else:
            cat_low = ucategory.strip().lower()
            if cat_low in BLOCKING_UNCERTAINTY_CATEGORIES:
                has_blocking_uncertainty = True
            if cat_low == "missing_raw_data":
                has_missing_raw_data_uncertainty = True

        if (
            not isinstance(useverity, str)
            or useverity.strip().lower() not in VALID_UNCERTAINTY_SEVERITIES
        ):
            violations.append(
                {
                    "type": "invalid_uncertainty_severity",
                    "index": idx,
                    "detail": (
                        f"uncertainties[{idx}].severity must be one of "
                        f"{sorted(VALID_UNCERTAINTY_SEVERITIES)}, got {useverity!r}."
                    ),
                }
            )
        elif useverity.strip().lower() in BLOCKING_UNCERTAINTY_SEVERITIES:
            has_blocking_uncertainty = True

        if not isinstance(uaffected, list) or not all(
            isinstance(item, str) and item.strip() for item in uaffected
        ):
            violations.append(
                {
                    "type": "invalid_uncertainty_affected_ids",
                    "index": idx,
                    "detail": (
                        f"uncertainties[{idx}].affected_ids must be a list of non-empty strings "
                        "(use [] if global)."
                    ),
                }
            )

        if not isinstance(udesc, str) or not udesc.strip():
            violations.append(
                {
                    "type": "missing_uncertainty_description",
                    "index": idx,
                    "detail": f"uncertainties[{idx}] missing non-empty string 'description'.",
                }
            )

    if has_blocking_uncertainty and status == "completed":
        violations.append(
            {
                "type": "dishonest_completed_with_blocking_uncertainty",
                "detail": (
                    "status='completed' is invalid when blocking uncertainties are present; "
                    "use 'partial' or 'insufficient_evidence'."
                ),
            }
        )

    # Validate sources[] (must include raw_input AND generated output artifacts)
    sources = data.get("sources")
    if not isinstance(sources, list):
        violations.append(
            {
                "type": "invalid_sources_field",
                "detail": "'sources' must be a list of source objects.",
            }
        )
        sources = []

    if len(sources) == 0 and status == "completed":
        violations.append(
            {
                "type": "dishonest_completed_without_sources",
                "detail": "status='completed' is invalid when 'sources' is empty; use 'partial' or 'insufficient_evidence'.",
            }
        )

    raw_input_count = 0
    output_artifact_count = 0
    has_cleaned_output = False
    has_change_log = False

    for idx, src in enumerate(sources):
        if not isinstance(src, dict):
            violations.append(
                {
                    "type": "invalid_source_entry",
                    "index": idx,
                    "detail": f"sources[{idx}] must be an object with 'path', 'role', and 'sha256'.",
                }
            )
            continue

        spath = src.get("path", "")
        ssha = src.get("sha256", "")
        srole = src.get("role", "")

        if not isinstance(srole, str) or not srole.strip():
            violations.append(
                {
                    "type": "missing_source_role",
                    "index": idx,
                    "detail": f"sources[{idx}] missing non-empty 'role' (e.g., 'raw_input', 'cleaned_output', 'reversible_change_log', 'quality_report').",
                }
            )
            role_low = ""
        else:
            role_low = srole.strip().lower()

        if role_low == "raw_input":
            raw_input_count += 1
        elif role_low:
            output_artifact_count += 1
            spath_low = spath.strip().lower() if isinstance(spath, str) else ""
            if role_low in CLEANED_OUTPUT_ROLES or (
                role_low != "quarantined_output"
                and spath_low.endswith((".csv", ".tsv"))
                and "quarantined" not in spath_low
            ):
                has_cleaned_output = True
            if role_low in CHANGE_LOG_ROLES or (
                spath_low.endswith(".jsonl") or "change_log" in spath_low
            ):
                has_change_log = True

        path_valid = is_portable_relative_posix_path(spath)
        if not path_valid:
            violations.append(
                {
                    "type": "non_portable_source_path",
                    "index": idx,
                    "path": spath,
                    "detail": (
                        f"sources[{idx}].path ({spath!r}) must be a portable relative POSIX path "
                        "(no leading '/', backslashes, '..', 'file://', or drive letter)."
                    ),
                }
            )
        if not isinstance(ssha, str) or not HEX64_RE.match(ssha):
            violations.append(
                {
                    "type": "invalid_source_sha256",
                    "index": idx,
                    "detail": f"sources[{idx}].sha256 must be a 64-character hex SHA-256 digest.",
                }
            )
        elif (base_dir is not None or input_dir is not None) and path_valid:
            candidate_paths: List[Path] = []
            if role_low == "raw_input":
                if base_dir is not None:
                    candidate_paths.append(base_dir / spath)
                if input_dir is not None:
                    candidate_paths.append(input_dir / spath)
            else:
                if base_dir is not None:
                    candidate_paths.append(base_dir / spath)
                if input_dir is not None:
                    candidate_paths.append(input_dir / spath)

            resolved_file = next((p for p in candidate_paths if p.is_file()), None)
            if resolved_file is None:
                violations.append(
                    {
                        "type": "missing_source_file",
                        "index": idx,
                        "path": spath,
                        "detail": f"Source file '{spath}' not found in {[str(p) for p in candidate_paths]}.",
                    }
                )
            else:
                actual_sha = sha256_file(resolved_file)
                if actual_sha.lower() != ssha.lower():
                    violations.append(
                        {
                            "type": "source_sha256_mismatch",
                            "index": idx,
                            "path": spath,
                            "detail": f"SHA-256 mismatch for {spath}: reported {ssha}, actual {actual_sha}.",
                        }
                    )

    # Enforce raw_input + output artifact provenance in sources[]
    if status == "completed":
        if raw_input_count == 0:
            violations.append(
                {
                    "type": "missing_raw_input_source",
                    "detail": (
                        "sources[] must include at least one raw input file with role='raw_input' "
                        "and verified 64-hex SHA-256."
                    ),
                }
            )
        if not has_cleaned_output:
            violations.append(
                {
                    "type": "missing_cleaned_output_source",
                    "detail": (
                        "sources[] must include the generated cleaned output artifact "
                        "(e.g., role='cleaned_output')."
                    ),
                }
            )
        if not has_change_log:
            violations.append(
                {
                    "type": "missing_change_log_source",
                    "detail": (
                        "sources[] must include the reversible change log artifact "
                        "(e.g., role='reversible_change_log')."
                    ),
                }
            )
    elif len(sources) > 0 and raw_input_count == 0 and not has_missing_raw_data_uncertainty:
        violations.append(
            {
                "type": "missing_raw_input_source",
                "detail": (
                    "sources[] includes output artifacts without any role='raw_input' source "
                    "(and no 'missing_raw_data' uncertainty is declared)."
                ),
            }
        )

    # Optional row_accounting verification if present
    row_acct = data.get("row_accounting")
    if row_acct is not None:
        if not isinstance(row_acct, dict):
            violations.append(
                {
                    "type": "invalid_row_accounting",
                    "detail": "'row_accounting' must be an object.",
                }
            )
        else:
            req = ("raw_rows", "kept_rows", "dropped_rows", "quarantined_rows")
            if all(isinstance(row_acct.get(k), int) for k in req):
                total = (
                    row_acct["kept_rows"]
                    + row_acct["dropped_rows"]
                    + row_acct["quarantined_rows"]
                )
                if row_acct["raw_rows"] != total:
                    violations.append(
                        {
                            "type": "row_conservation_violation",
                            "detail": (
                                f"result.json row_accounting does not conserve rows: "
                                f"raw_rows ({row_acct['raw_rows']}) != kept+dropped+quarantined ({total})."
                            ),
                        }
                    )
            else:
                violations.append(
                    {
                        "type": "incomplete_row_accounting",
                        "detail": f"'row_accounting' must contain integer fields {list(req)}.",
                    }
                )

    out_status = "valid" if not violations else "invalid"
    payload = {
        "status": out_status,
        "case_id": case_id,
        "reported_status": status,
        "source_count": len(sources),
        "raw_input_sources_count": raw_input_count,
        "output_artifact_sources_count": output_artifact_count,
        "uncertainty_count": len(uncertainties),
        "violation_count": len(violations),
        "violations": violations,
    }
    write_output(payload, args.output)
    return 0 if not violations else 1


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="cleaning_audit.py",
        description="Zero-dependency scientific data cleaning & processing audit CLI (R2).",
    )
    sub = parser.add_subparsers(dest="command", required=True)

    p_prof = sub.add_parser(
        "profile-raw",
        help="Non-destructively profile a raw CSV/TSV file with measurement-scoped missing-value taxonomy and encoding checks.",
    )
    p_prof.add_argument("--csv", required=True, help="Path to raw CSV/TSV file.")
    p_prof.add_argument(
        "--key",
        help="Comma-separated primary key column(s) for exact/near-duplicate detection.",
    )
    p_prof.add_argument(
        "--measurement-columns",
        help="Optional comma-separated column(s) to force measurement missing-value taxonomy scanning.",
    )
    p_prof.add_argument(
        "--delimiter", help="Optional delimiter override (e.g. ',' or '\\t')."
    )
    p_prof.add_argument(
        "--sentinels",
        help="Comma-separated extra sentinel codes (e.g. '-999,N/A').",
    )
    p_prof.add_argument("-o", "--output", help="Output JSON path (default: stdout).")
    p_prof.set_defaults(func=cmd_profile_raw)

    p_ver = sub.add_parser(
        "verify-cleaning",
        help="Audit row conservation, reversible change log, no silent zero-fill, deterministic unit_summary, encoding consistency, and report parity.",
    )
    p_ver.add_argument("--raw", required=True, help="Path to original raw CSV/TSV file.")
    p_ver.add_argument(
        "--cleaned", required=True, help="Path to cleaned output CSV/TSV file."
    )
    p_ver.add_argument(
        "--log", required=True, help="Path to reversible change log (.jsonl or .json)."
    )
    p_ver.add_argument(
        "--quarantined", help="Optional path to quarantined rows CSV/TSV."
    )
    p_ver.add_argument(
        "--report",
        help="Optional path to quality report JSON for parity reconciliation.",
    )
    p_ver.add_argument(
        "--key",
        help="Optional comma-separated primary key column(s) to verify uniqueness in cleaned.",
    )
    p_ver.add_argument(
        "--unit-column",
        help="Optional comma-separated unit column(s) to check normalization consistency.",
    )
    p_ver.add_argument(
        "--numeric-columns",
        help="Optional comma-separated numeric column(s) to audit for zero-fill/sentinels.",
    )
    p_ver.add_argument(
        "--dropped-rows", type=int, help="Explicit dropped row count override."
    )
    p_ver.add_argument("--delimiter", help="Optional delimiter override.")
    p_ver.add_argument("--sentinels", help="Comma-separated extra sentinel codes.")
    p_ver.add_argument("-o", "--output", help="Output JSON path (default: stdout).")
    p_ver.set_defaults(func=cmd_verify_cleaning)

    p_res = sub.add_parser(
        "verify-result",
        help="Validate /app/output/result.json contract, raw+output portable POSIX sources, structured typed uncertainties, and honest status.",
    )
    p_res.add_argument("--result", required=True, help="Path to result.json.")
    p_res.add_argument(
        "--base-dir",
        help="Optional base directory to verify output/source file existence & SHA-256.",
    )
    p_res.add_argument(
        "--input-dir",
        help="Optional raw input directory to verify role='raw_input' source files & SHA-256.",
    )
    p_res.add_argument("-o", "--output", help="Output JSON path (default: stdout).")
    p_res.set_defaults(func=cmd_verify_result)

    return parser


def main(argv: Optional[Sequence[str]] = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)
    return int(args.func(args))


if __name__ == "__main__":
    sys.exit(main())
