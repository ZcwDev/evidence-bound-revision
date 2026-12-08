#!/usr/bin/env python3
"""Zero-dependency scientific data cleaning & processing audit CLI (R3).

Python 3.9+ standard library only.

Design rules:
  * Non-blocking by default: every subcommand exits 0 after writing structured
    JSON, even when errors are found. Pass --strict for CI/unit tests to get
    exit 1 on errors and exit 2 on unreadable/malformed input.
  * Native-contract friendly: absolute /input/... and /app/output/... POSIX
    paths, plain-string sources/uncertainties, and missing optional sha256
    fields are accepted (warnings at most), so the Harbor harness is never
    forced to fight its own output_contract.
  * Hard errors are reserved for scientific/factual contradictions: row
    conservation on non-blank data records, silent zero-fill/imputation,
    below-LOD substitution, duplicate keys, wrong unit arithmetic, stale
    sentinels, and report/table drift.

Subcommands:
  profile-raw      Non-destructive profile: BOM/CRLF/blank-line handling,
                   encoding fallback, ragged rows, dictionary-aware missing
                   taxonomy, duplicate-key value conflicts.
  verify-cleaning  Row conservation, reversible change log, zero-fill /
                   taxonomy substitution, unit normalization and arithmetic,
                   report parity, self-containment.
  verify-result    result.json contract, native/relative sources, typed or
                   plain uncertainties, provenance digests, row accounting.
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
import unicodedata
from collections import Counter, defaultdict
from pathlib import Path
from typing import Any, Dict, Iterable, List, Optional, Sequence, Tuple

BOM = b"\xef\xbb\xbf"

DEFAULT_NA_TOKENS = {
    "",
    "na",
    "n/a",
    "n.a.",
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
    "#n/a",
    "not available",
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
    "-9999",
    "-99999",
    "-888",
    "-777",
    "9999",
    "99999",
}

SENTINEL_RE = re.compile(r"^-9{3,}(?:\.0+)?$")
NUMBER_RE = re.compile(r"^[+-]?(?:\d+(?:\.\d*)?|\.\d+)(?:[eE][+-]?\d+)?$")
UNIT_RE = r"[a-zA-Z\u00b5\u03bc%\u00b0/\u005e.\-]+"
UNIT_EMBEDDED_RE = re.compile(
    r"^([+-]?(?:\d+(?:\.\d*)?|\.\d+)(?:[eE][+-]?\d+)?)\s*(" + UNIT_RE + r")$"
)
THRESHOLD_UNIT_RE = re.compile(
    r"^[<\u2264]=?\s*(\d+(?:\.\d+)?(?:[eE][+-]?\d+)?)\s*(" + UNIT_RE + r")$"
)
THRESHOLD_RE = re.compile(r"^[<\u2264]=?\s*(\d+(?:\.\d+)?(?:[eE][+-]?\d+)?)$")

DATE_LIKE_RE = re.compile(
    r"^(?:\d{4}[-/]\d{1,2}[-/]\d{1,2}(?:[T\s]\d{1,2}:\d{2}(?::\d{2})?(?:Z|[+-]\d{2}:?\d{2})?)?"
    r"|\d{1,2}[-/]\d{1,2}[-/]\d{2,4})$"
)

FREE_TEXT_COLUMN_RE = re.compile(
    r"(?:^|[_\-\s])(notes?|comments?|desc(?:ription)?|remarks?|memo|narrative|"
    r"rationale|reason|explanation|free[_\s]?text|qc[_\s]?notes?|qc[_\s]?comments?|"
    r"audit[_\s]?notes?|message|details?|summary|备注|说明|注|评论|描述)(?:$|[_\-\s])",
    re.IGNORECASE,
)

VALID_STATUSES = {"completed", "partial", "insufficient_evidence", "failed"}
VALID_SEVERITIES = {"blocking", "critical", "high", "medium", "low", "info"}
BLOCKING_SEVERITIES = {"blocking", "critical"}
BLOCKING_CATEGORIES = {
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

UNIT_GROUPS = {
    "mg/l": "mass_conc_mg_per_l",
    "ug/ml": "mass_conc_mg_per_l",
    "µg/ml": "mass_conc_mg_per_l",
    "μg/ml": "mass_conc_mg_per_l",
    "mg/ml": "mass_conc_mg_per_ml",
    "g/l": "mass_conc_g_per_l",
    "ug/l": "mass_conc_ug_per_l",
    "µg/l": "mass_conc_ug_per_l",
    "μg/l": "mass_conc_ug_per_l",
    "ng/ml": "mass_conc_ug_per_l",
    "umol/l": "molar_conc_umol_per_l",
    "µmol/l": "molar_conc_umol_per_l",
    "μmol/l": "molar_conc_umol_per_l",
    "mmol/l": "molar_conc_mmol_per_l",
    "c": "temp_celsius",
    "°c": "temp_celsius",
    "degc": "temp_celsius",
    "celsius": "temp_celsius",
    "k": "temp_kelvin",
    "kelvin": "temp_kelvin",
    "%": "fraction_percent",
    "pct": "fraction_percent",
    "ppm": "mass_fraction_ppm",
    "ppb": "mass_fraction_ppb",
    "us/cm": "conductivity_us_per_cm",
    "µs/cm": "conductivity_us_per_cm",
    "μs/cm": "conductivity_us_per_cm",
    "ms/cm": "conductivity_ms_per_cm",
}

# (source_unit, target_unit) -> (factor, offset); value_out = value_in * factor + offset
UNIT_CONVERSIONS: Dict[Tuple[str, str], Tuple[float, float]] = {
    ("k", "°c"): (1.0, -273.15),
    ("kelvin", "°c"): (1.0, -273.15),
    ("°c", "k"): (1.0, 273.15),
    ("c", "°c"): (1.0, 0.0),
    ("mg/l", "mg/l"): (1.0, 0.0),
    ("ug/ml", "mg/l"): (1.0, 0.0),
    ("µg/ml", "mg/l"): (1.0, 0.0),
    ("μg/ml", "mg/l"): (1.0, 0.0),
    ("mg/l", "ug/ml"): (1.0, 0.0),
    ("g/l", "mg/l"): (1000.0, 0.0),
    ("ug/l", "mg/l"): (0.001, 0.0),
    ("µg/l", "mg/l"): (0.001, 0.0),
    ("μg/l", "mg/l"): (0.001, 0.0),
    ("ng/ml", "ug/ml"): (1.0, 0.0),
    ("ng/ml", "µg/ml"): (1.0, 0.0),
    ("ng/ml", "mg/l"): (0.001, 0.0),
    ("mg/ml", "mg/l"): (1000.0, 0.0),
    ("us/cm", "us/cm"): (1.0, 0.0),
    ("µs/cm", "us/cm"): (1.0, 0.0),
    ("μs/cm", "us/cm"): (1.0, 0.0),
    ("ms/cm", "us/cm"): (1000.0, 0.0),
}

HEADER_PAREN_UNIT_RE = re.compile(
    r"[\(\[]\s*(" + UNIT_RE + r")\s*[\)\]]\s*$"
)
HEADER_SUFFIX_UNITS: List[Tuple[str, str]] = [
    ("_mg_per_l", "mg/L"),
    ("_mg_l", "mg/L"),
    ("_ug_per_ml", "ug/mL"),
    ("_ug_ml", "ug/mL"),
    ("_mg_per_ml", "mg/mL"),
    ("_mg_ml", "mg/mL"),
    ("_g_per_l", "g/L"),
    ("_ug_per_l", "ug/L"),
    ("_ng_ml", "ng/mL"),
    ("_mmol_l", "mmol/L"),
    ("_umol_l", "umol/L"),
    ("_us_cm", "uS/cm"),
    ("_celsius", "°C"),
    ("_degc", "°C"),
    ("_kelvin", "K"),
    ("_percent", "%"),
    ("_pct", "%"),
    ("_ppm", "ppm"),
    ("_ppb", "ppb"),
]
AMBIGUOUS_SHORT_UNITS = {"cm", "m", "c", "k", "g", "l", "s", "h", "v", "pa", "mg", "ug", "ng", "ml"}

CLEANED_OUTPUT_ROLES = {"cleaned_output", "cleaned_table", "output_table"}
CHANGE_LOG_ROLES = {"reversible_change_log", "change_log"}
REPORT_ROLES = {"quality_report", "audit_report", "cleaning_audit", "raw_profile"}

INTERNAL_PATH_RE = re.compile(
    r"(?:/app/work/|(?:^|[\s\"'(])(?:\./)?work/|(?:^|[\s\"'(])(?:\./)?audit/|_audit\.json|raw_profile\.json)"
)


# --------------------------------------------------------------------------
# small utilities
# --------------------------------------------------------------------------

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

def sha256_file(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as fh:
        for chunk in iter(lambda: fh.read(65536), b""):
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


def norm_text(value: str) -> str:
    return unicodedata.normalize("NFKC", value)


def norm_key(value: str) -> str:
    return norm_text(value).strip().lower()


def norm_unit(unit: str) -> str:
    u = norm_text(unit).strip().lower()
    u = u.replace("\u03bc", "\u00b5")
    if u in {"μs/cm", "µs/cm"}:
        return "us/cm"
    return u


# --------------------------------------------------------------------------
# raw parsing (BOM, CRLF, blank lines, encoding fallback, ragged rows)
# --------------------------------------------------------------------------
def decode_line(line_bytes: bytes, encoding: str) -> Tuple[str, Optional[str]]:
    if encoding != "auto":
        try:
            return line_bytes.decode(encoding), None
        except (UnicodeDecodeError, LookupError):
            return line_bytes.decode("latin-1"), "latin-1"
    try:
        return line_bytes.decode("utf-8"), None
    except UnicodeDecodeError:
        pass
    try:
        return line_bytes.decode("cp1252"), "windows-1252"
    except UnicodeDecodeError:
        return line_bytes.decode("latin-1"), "latin-1"


def read_delimited_bytes(
    path: Path, delimiter: Optional[str] = None, encoding: str = "auto"
) -> Dict[str, Any]:
    raw_bytes = path.read_bytes()
    file_sha = hashlib.sha256(raw_bytes).hexdigest()
    has_bom = raw_bytes.startswith(BOM)
    body = raw_bytes[3:] if has_bom else raw_bytes

    crlf_count = body.count(b"\r\n")
    lf_total = body.count(b"\n")
    lf_only = lf_total - crlf_count
    if crlf_count > 0 and lf_only > 0:
        line_endings = "mixed"
    elif crlf_count > 0:
        line_endings = "CRLF"
    elif lf_only > 0:
        line_endings = "LF"
    else:
        line_endings = "none"

    if str(path).lower().endswith(".xlsx"):
        body = _xlsx_to_csv_text(path).encode("utf-8")
    physical = body.splitlines()
    blank_lines: List[int] = []
    data_lines: List[Tuple[int, str]] = []
    repairs: List[Dict[str, Any]] = []
    used_encodings: Counter[str] = Counter()

    for idx, line_bytes in enumerate(physical, start=1):
        if line_bytes.strip() == b"":
            blank_lines.append(idx)
            continue
        text, recovered = decode_line(line_bytes, encoding)
        used_encodings["utf-8" if (encoding == "auto" and recovered is None) else (recovered or encoding)] += 1
        if recovered:
            bad = [format(b, "02x") for b in line_bytes if b > 0x7F]
            repairs.append(
                {
                    "physical_line": idx,
                    "raw_hex": line_bytes.hex()[:400],
                    "non_utf8_bytes_hex": bad,
                    "recovered_encoding": recovered,
                    "recovered_text": text,
                }
            )
        data_lines.append((idx, text))

    if len(used_encodings) == 1:
        detected_encoding = next(iter(used_encodings))
    elif used_encodings:
        detected_encoding = "utf-8+fallback"
    else:
        detected_encoding = "empty"

    used_delim = delimiter if delimiter else detect_delimiter([t for _, t in data_lines])
    rows: List[List[str]] = []
    if data_lines:
        reader = csv.reader(
            io.StringIO("\n".join(t for _, t in data_lines)), delimiter=used_delim
        )
        rows = list(reader)

    raw_headers = rows[0] if rows else []
    headers = [h.strip() for h in raw_headers]
    header_renames = [
        {"before": a, "after": b}
        for a, b in zip(raw_headers, headers)
        if a != b
    ]
    header_counts = Counter(headers)
    duplicate_headers = sorted(h for h, c in header_counts.items() if c > 1 and h != "")
    empty_header_positions = [i for i, h in enumerate(headers) if h == ""]

    data_rows: List[List[str]] = []
    row_lines: List[int] = []
    for (line_no, _), row in zip(data_lines[1:], rows[1:]):
        data_rows.append(row)
        row_lines.append(line_no)

    ragged_rows: List[Dict[str, Any]] = []
    for record_index, row in enumerate(data_rows, start=1):
        if len(row) != len(headers):
            ragged_rows.append(
                {
                    "record_index": record_index,
                    "physical_line": row_lines[record_index - 1],
                    "expected_columns": len(headers),
                    "actual_columns": len(row),
                }
            )

    return {
        "path": str(path),
        "sha256": file_sha,
        "size_bytes": len(raw_bytes),
        "has_utf8_bom": has_bom,
        "line_endings": line_endings,
        "detected_encoding": detected_encoding,
        "encoding_repairs": repairs,
        "delimiter": used_delim,
        "headers": headers,
        "raw_headers": raw_headers,
        "header_renames": header_renames,
        "duplicate_headers": duplicate_headers,
        "empty_header_positions": empty_header_positions,
        "data_rows": data_rows,
        "row_lines": row_lines,
        "raw_rows": len(data_rows),
        "physical_line_count": len(physical),
        "blank_lines": blank_lines,
        "blank_lines_skipped": len(blank_lines),
        "ragged_rows": ragged_rows,
    }


# --------------------------------------------------------------------------
# dictionary / workorder / taxonomy
# --------------------------------------------------------------------------
def load_json_object(path: Optional[str]) -> Optional[Dict[str, Any]]:
    if not path:
        return None
    p = Path(path)
    if not p.is_file():
        return None
    try:
        data = json.loads(_read_text_any(p))
    except Exception:
        return None
    return data if isinstance(data, dict) else None


def dictionary_columns(dictionary: Optional[Dict[str, Any]]) -> Dict[str, Any]:
    if not dictionary:
        return {}
    cols = dictionary.get("columns")
    if isinstance(cols, dict):
        return cols
    return {}


def column_spec(dictionary: Optional[Dict[str, Any]], column: str) -> Dict[str, Any]:
    cols = dictionary_columns(dictionary)
    spec = cols.get(column)
    if isinstance(spec, dict):
        return spec
    for name, candidate in cols.items():
        if norm_text(name).strip().lower() == norm_text(column).strip().lower():
            return candidate if isinstance(candidate, dict) else {}
    return {}


def dictionary_range(spec: Dict[str, Any]) -> Optional[Tuple[float, float]]:
    for key, value in spec.items():
        if not str(key).startswith("valid_range"):
            continue
        if isinstance(value, (list, tuple)) and len(value) == 2:
            try:
                return float(value[0]), float(value[1])
            except (TypeError, ValueError):
                continue
    return None


def token_context(
    dictionary: Optional[Dict[str, Any]], column: str
) -> Dict[str, set]:
    na = set(DEFAULT_NA_TOKENS)
    nd = set(DEFAULT_NOT_DETECTED_TOKENS)
    sentinels = set(DEFAULT_SENTINEL_TOKENS)
    lod = {"<lod", "blq", "bdl", "below_lod", "below lod", "低于检出限"}
    spec = column_spec(dictionary, column)
    for tok in spec.get("missing_tokens", []) or []:
        if isinstance(tok, str):
            na.add(tok.strip().lower())
    for tok in spec.get("sentinel_codes", []) or []:
        if isinstance(tok, str):
            sentinels.add(tok.strip())
    for tok in spec.get("not_detected_tokens", []) or []:
        if isinstance(tok, str):
            nd.add(tok.strip().lower())
    for tok in spec.get("below_lod_tokens", []) or []:
        if isinstance(tok, str):
            lod.add(tok.strip().lower())
    return {"na": na, "nd": nd, "sentinels": sentinels, "lod": lod}


def classify_cell(value: str, ctx: Dict[str, set]) -> Tuple[str, str]:
    stripped = value.strip()
    low = stripped.lower()
    if stripped == "":
        return "blank", ""
    if low in ctx["nd"]:
        return "not_detected", "ND"
    m = THRESHOLD_UNIT_RE.match(stripped)
    if m:
        return "below_lod", "<" + m.group(1)
    m = THRESHOLD_RE.match(stripped)
    if m:
        return "below_lod", "<" + m.group(1)
    if low in ctx["lod"]:
        return "below_lod", "<LOD"
    if low in ctx["na"]:
        return "na_token", ""
    if stripped in ctx["sentinels"] or low in ctx["sentinels"] or SENTINEL_RE.match(stripped):
        return "sentinel_code", ""
    if NUMBER_RE.match(stripped):
        try:
            val = float(stripped)
        except ValueError:
            return "non_numeric_text", stripped
        if math.isnan(val) or math.isinf(val):
            return "na_token", ""
        return ("true_zero", "0") if val == 0.0 else ("numeric_valid", stripped)
    if DATE_LIKE_RE.match(stripped):
        return "date_like", stripped
    if UNIT_EMBEDDED_RE.match(stripped):
        return "unit_embedded", stripped
    return "non_numeric_text", stripped


def status_for_category(cat: str) -> str:
    if cat in {"blank", "na_token", "sentinel_code"}:
        return "entry_missing"
    if cat in {"numeric_valid", "unit_embedded"}:
        return "numeric_valid"
    if cat == "below_lod":
        return "below_lod"
    if cat == "not_detected":
        return "not_detected"
    if cat == "true_zero":
        return "true_zero"
    return "invalid_token"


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


def is_missing_or_sentinel_token(raw_value: Any, ctx: Dict[str, set]) -> bool:
    if raw_value is None:
        return True
    cat, _ = classify_cell(str(raw_value), ctx)
    return cat in {"blank", "na_token", "sentinel_code", "below_lod", "not_detected"}


def is_zero_value(val: Any) -> bool:
    if val is None or isinstance(val, bool):
        return False
    if isinstance(val, (int, float)):
        return float(val) == 0.0
    s = str(val).strip()
    return bool(NUMBER_RE.match(s)) and float(s) == 0.0


# --------------------------------------------------------------------------
# profile-raw
# --------------------------------------------------------------------------
def cmd_profile_raw(args: argparse.Namespace) -> int:
    csv_path = Path(args.csv)
    errors: List[Dict[str, Any]] = []
    warnings: List[Dict[str, Any]] = []

    def err(kind: str, detail: str, **extra: Any) -> None:
        errors.append({"type": kind, "detail": detail, **extra})

    def warn(kind: str, detail: str, **extra: Any) -> None:
        warnings.append({"type": kind, "detail": detail, **extra})

    if not csv_path.is_file():
        err("input_file_missing", f"CSV file not found: {csv_path}", path=str(csv_path))
        payload = {
            "status": "input_error",
            "strict": bool(args.strict),
            "errors": errors,
            "warnings": warnings,
            "error_count": len(errors),
            "warning_count": len(warnings),
        }
        write_output(payload, args.output)
        return 2 if args.strict else 0

    delim = "\t" if args.delimiter == "\\t" else args.delimiter
    parsed = read_delimited_bytes(csv_path, delimiter=delim, encoding=args.encoding)
    dictionary = load_json_object(args.dictionary)

    if parsed["encoding_repairs"]:
        warn(
            "encoding_repairs_applied",
            f"{len(parsed['encoding_repairs'])} physical line(s) required a Windows-1252/Latin-1 fallback; raw hex preserved.",
            count=len(parsed["encoding_repairs"]),
        )
    if parsed["has_utf8_bom"]:
        warn("utf8_bom_present", "Raw file starts with a UTF-8 BOM; strip it in the cleaned output.")
    if parsed["line_endings"] == "mixed":
        warn("mixed_line_endings", "Raw file mixes CRLF and LF line endings.")
    if parsed["blank_lines_skipped"]:
        warn(
            "blank_lines_skipped",
            f"{parsed['blank_lines_skipped']} blank/whitespace-only physical line(s) were excluded from raw_rows.",
            blank_lines=parsed["blank_lines"],
        )
    if parsed["header_renames"]:
        warn(
            "header_whitespace_normalized",
            f"{len(parsed['header_renames'])} header name(s) had leading/trailing whitespace and were normalized for analysis.",
            renames=parsed["header_renames"],
        )
    if parsed["duplicate_headers"]:
        err(
            "duplicate_headers",
            f"Duplicate column headers after whitespace normalization: {parsed['duplicate_headers']}",
            duplicate_headers=parsed["duplicate_headers"],
        )
    for ragged in parsed["ragged_rows"]:
        warn(
            "ragged_row",
            f"Record {ragged['record_index']} (physical line {ragged['physical_line']}) has {ragged['actual_columns']} fields, expected {ragged['expected_columns']}.",
            **ragged,
        )

    headers = parsed["headers"]
    data_rows = parsed["data_rows"]

    key_cols: List[str] = []
    if args.key:
        key_cols = [c.strip() for c in args.key.split(",") if c.strip()]
        missing_keys = [c for c in key_cols if c not in headers]
        if missing_keys:
            err(
                "key_column_missing",
                f"Key column(s) not found in headers: {missing_keys}",
                headers=headers,
            )
            key_cols = []

    explicit_measurement_cols = set()
    if args.measurement_columns:
        explicit_measurement_cols = {
            c.strip() for c in args.measurement_columns.split(",") if c.strip()
        }

    sentinels_extra = set()
    if args.sentinels:
        for tok in args.sentinels.split(","):
            t = tok.strip()
            if t:
                sentinels_extra.add(t)
                sentinels_extra.add(t.lower())

    col_profiles: Dict[str, Any] = {}
    for col_idx, col_name in enumerate(headers):
        ctx = token_context(dictionary, col_name)
        ctx["sentinels"].update(sentinels_extra)
        spec = column_spec(dictionary, col_name)
        counts: Counter[str] = Counter()
        numeric_vals: List[float] = []
        sample_values: List[str] = []
        seen: set = set()
        padded = 0

        for row in data_rows:
            cell = row[col_idx] if col_idx < len(row) else ""
            if cell != cell.strip() and cell.strip() != "":
                padded += 1
            cat, _ = classify_cell(cell, ctx)
            counts[cat] += 1
            if cat in {"numeric_valid", "true_zero"}:
                numeric_vals.append(float(cell.strip()))
            s = cell.strip()
            if s and s not in seen and len(sample_values) < 10:
                seen.add(s)
                sample_values.append(s)

        n_total = len(data_rows)
        n_non_blank = n_total - counts["blank"]
        n_numeric_like = counts["numeric_valid"] + counts["true_zero"] + counts["unit_embedded"]
        n_missing_tokens = (
            counts["na_token"]
            + counts["sentinel_code"]
            + counts["below_lod"]
            + counts["not_detected"]
        )

        dict_semantic = str(spec.get("semantic_type", "")).strip().lower()
        if col_name in explicit_measurement_cols or dict_semantic == "measurement":
            role = "measurement"
        elif is_free_text_column_name(col_name) or dict_semantic == "free_text":
            role = "free_text"
        elif col_name in key_cols or dict_semantic == "identifier":
            role = "identifier"
        elif n_numeric_like > 0:
            role = "measurement"
        elif counts["date_like"] > 0 and counts["non_numeric_text"] == 0:
            role = "date"
        elif n_non_blank > 0 and n_missing_tokens == n_non_blank and counts["non_numeric_text"] == 0:
            role = "measurement"
        else:
            role = "categorical_or_text"

        scanned = role == "measurement"
        if not scanned:
            counts = Counter()
            for row in data_rows:
                cell = row[col_idx] if col_idx < len(row) else ""
                stripped = cell.strip()
                if stripped == "":
                    counts["blank"] += 1
                elif role == "date" and DATE_LIKE_RE.match(stripped):
                    counts["date_like"] += 1
                elif stripped.lower() in ctx["na"]:
                    counts["na_token"] += 1
                else:
                    counts["non_numeric_text"] += 1

        entry_missing = counts["blank"] + counts["na_token"] + counts["sentinel_code"]
        col_profiles[col_name] = {
            "column_role": role,
            "taxonomy_scanned": scanned,
            "dictionary_semantic_type": dict_semantic or None,
            "n_total": n_total,
            "missing_taxonomy": {
                "blank": counts["blank"],
                "na_token": counts["na_token"],
                "sentinel_code": counts["sentinel_code"],
                "below_lod": counts["below_lod"],
                "not_detected": counts["not_detected"],
                "entry_missing": entry_missing,
                "total_non_value": entry_missing + counts["below_lod"] + counts["not_detected"],
            },
            "value_taxonomy": {
                "numeric_valid": counts["numeric_valid"],
                "true_zero": counts["true_zero"],
                "date_like": counts["date_like"],
                "unit_embedded": counts["unit_embedded"],
                "non_numeric_text": counts["non_numeric_text"],
            },
            "whitespace_padded": padded,
            "numeric_min": min(numeric_vals) if numeric_vals else None,
            "numeric_max": max(numeric_vals) if numeric_vals else None,
            "sample_values": sample_values,
        }

    exact_row_counts = Counter(tuple(r) for r in data_rows)
    exact_duplicate_rows = sum(c - 1 for c in exact_row_counts.values() if c > 1)

    key_analysis: Optional[Dict[str, Any]] = None
    if key_cols:
        key_indices = [headers.index(c) for c in key_cols]
        exact_groups: Dict[Tuple[str, ...], List[int]] = defaultdict(list)
        norm_groups: Dict[Tuple[str, ...], List[int]] = defaultdict(list)
        for r_idx, row in enumerate(data_rows, start=1):
            exact_k = tuple(row[i] if i < len(row) else "" for i in key_indices)
            norm_k = tuple(norm_key(row[i] if i < len(row) else "") for i in key_indices)
            exact_groups[exact_k].append(r_idx)
            norm_groups[norm_k].append(r_idx)

        exact_details = []
        for k, rows_list in exact_groups.items():
            if len(rows_list) > 1:
                exact_details.append(
                    {"key": list(k), "records": rows_list, "record_count": len(rows_list)}
                )

        near_details = []
        measurement_indices = [
            i for i, h in enumerate(headers) if col_profiles[h]["column_role"] == "measurement"
        ]
        non_key_indices = [i for i in measurement_indices if i not in key_indices]
        for nk, rows_list in norm_groups.items():
            if len(rows_list) <= 1:
                continue
            raw_variants = sorted(
                {
                    "|".join(
                        data_rows[r - 1][i] if i < len(data_rows[r - 1]) else ""
                        for i in key_indices
                    )
                    for r in rows_list
                }
            )
            value_tuples = set()
            differing_columns = set()
            for r in rows_list:
                row = data_rows[r - 1]
                value_tuples.add(tuple((row[i] if i < len(row) else "").strip() for i in non_key_indices))
            for pos, i in enumerate(non_key_indices):
                vals = {(data_rows[r - 1][i] if i < len(data_rows[r - 1]) else "").strip() for r in rows_list}
                if len(vals) > 1:
                    differing_columns.add(headers[i])
            near_details.append(
                {
                    "normalized_key": list(nk),
                    "records": rows_list,
                    "raw_variants": raw_variants,
                    "value_conflict": len(value_tuples) > 1,
                    "differing_measurement_columns": sorted(differing_columns),
                }
            )

        key_analysis = {
            "key_columns": key_cols,
            "exact_duplicate_key_groups": exact_details,
            "exact_duplicate_key_group_count": len(exact_details),
            "near_duplicate_key_groups": near_details,
            "near_duplicate_key_group_count": len(near_details),
            "value_conflict_group_count": sum(1 for d in near_details if d["value_conflict"]),
        }

    has_anomalies = bool(
        errors
        or parsed["encoding_repairs"]
        or parsed["ragged_rows"]
        or parsed["has_utf8_bom"]
        or parsed["blank_lines_skipped"]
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
        "strict": bool(args.strict),
        "file": {
            "path": parsed["path"],
            "sha256": parsed["sha256"],
            "size_bytes": parsed["size_bytes"],
            "has_utf8_bom": parsed["has_utf8_bom"],
            "line_endings": parsed["line_endings"],
            "detected_encoding": parsed["detected_encoding"],
            "delimiter": parsed["delimiter"],
        },
        "shape": {
            "raw_rows": parsed["raw_rows"],
            "physical_line_count": parsed["physical_line_count"],
            "blank_lines_skipped": parsed["blank_lines_skipped"],
            "column_count": len(headers),
            "headers": headers,
            "raw_headers": parsed["raw_headers"],
        },
        "exact_duplicate_rows": exact_duplicate_rows,
        "encoding_repairs": parsed["encoding_repairs"],
        "ragged_rows": parsed["ragged_rows"],
        "columns": col_profiles,
        "errors": errors,
        "warnings": warnings,
        "error_count": len(errors),
        "warning_count": len(warnings),
    }
    if key_analysis is not None:
        payload["key_analysis"] = key_analysis

    write_output(payload, args.output)
    return 1 if args.strict and errors else 0


# --------------------------------------------------------------------------
# change log
# --------------------------------------------------------------------------
def load_change_log(path: Path) -> Tuple[List[Dict[str, Any]], Optional[str]]:
    text = _read_text_any(path).strip()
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


# --------------------------------------------------------------------------
# verify-cleaning
# --------------------------------------------------------------------------
def report_int(report: Optional[Dict[str, Any]], *names: str) -> Optional[int]:
    if not isinstance(report, dict):
        return None
    for container in (report, report.get("row_accounting"), report.get("row_conservation")):
        if isinstance(container, dict):
            for name in names:
                if isinstance(container.get(name), int):
                    return container[name]
    return None


def report_str(report: Optional[Dict[str, Any]], *names: str) -> Optional[str]:
    if not isinstance(report, dict):
        return None
    for name in names:
        value = report.get(name)
        if isinstance(value, str) and value:
            return value
    return None


def parse_unit_value(value: Any) -> Optional[Tuple[float, str]]:
    if not isinstance(value, str):
        return None
    s = value.strip()
    m = UNIT_EMBEDDED_RE.match(s)
    if m:
        return float(m.group(1)), m.group(2)
    if NUMBER_RE.match(s):
        return float(s), ""
    return None


def conversion_pair(source: str, target: str) -> Optional[Tuple[float, float]]:
    src = norm_unit(source)
    tgt = norm_unit(target)
    if (src, tgt) in UNIT_CONVERSIONS:
        return UNIT_CONVERSIONS[(src, tgt)]
    return None


def cmd_verify_cleaning(args: argparse.Namespace) -> int:
    raw_path = Path(args.raw)
    cleaned_path = Path(args.cleaned)
    log_path = Path(args.log)
    errors: List[Dict[str, Any]] = []
    warnings: List[Dict[str, Any]] = []

    def err(kind: str, detail: str, **extra: Any) -> None:
        errors.append({"type": kind, "detail": detail, **extra})

    def warn(kind: str, detail: str, **extra: Any) -> None:
        warnings.append({"type": kind, "detail": detail, **extra})

    for label, p in (("raw", raw_path), ("cleaned", cleaned_path), ("log", log_path)):
        if not p.is_file():
            err("input_file_missing", f"{label} file not found: {p}", path=str(p))
    if errors:
        payload = {
            "status": "input_error",
            "strict": bool(args.strict),
            "errors": errors,
            "warnings": warnings,
            "error_count": len(errors),
            "warning_count": len(warnings),
        }
        write_output(payload, args.output)
        return 2 if args.strict else 0

    quarantined_path: Optional[Path] = None
    if args.quarantined:
        quarantined_path = Path(args.quarantined)
        if not quarantined_path.is_file():
            warn(
                "quarantined_file_missing",
                f"Quarantined file not found: {quarantined_path}",
                path=str(quarantined_path),
            )
            quarantined_path = None

    report_data: Optional[Dict[str, Any]] = None
    report_path: Optional[Path] = None
    if args.report:
        report_path = Path(args.report)
        if not report_path.is_file():
            warn(
                "report_file_missing",
                f"Report file not found: {report_path}",
                path=str(report_path),
            )
            report_path = None
        else:
            try:
                loaded = json.loads(_read_text_any(report_path))
                if not isinstance(loaded, dict):
                    raise ValueError("Report JSON must be an object")
                report_data = loaded
            except Exception as exc:
                warn("malformed_report_json", f"Malformed report JSON: {exc}")
                report_path = None

    change_log, log_err = load_change_log(log_path)
    if log_err:
        err("malformed_change_log", log_err)

    dictionary = load_json_object(args.dictionary)
    delim = "\t" if args.delimiter == "\\t" else args.delimiter
    raw_parsed = read_delimited_bytes(raw_path, delimiter=delim, encoding=args.encoding)
    cleaned_parsed = read_delimited_bytes(cleaned_path, delimiter=delim, encoding=args.encoding)
    quarantined_parsed = (
        read_delimited_bytes(quarantined_path, delimiter=delim, encoding=args.encoding)
        if quarantined_path
        else None
    )

    # 1. non-destructive raw
    if os.path.realpath(str(raw_path)) == os.path.realpath(str(cleaned_path)):
        err(
            "raw_overwritten_in_place",
            "Cleaned output points to the same file as raw input; raw files must never be mutated in place.",
        )

    # 2. cleaned structure hygiene
    if cleaned_parsed["encoding_repairs"]:
        err(
            "cleaned_encoding_anomaly",
            f"Cleaned file has {len(cleaned_parsed['encoding_repairs'])} non-UTF-8 line(s).",
            count=len(cleaned_parsed["encoding_repairs"]),
        )
    if cleaned_parsed["has_utf8_bom"]:
        err("cleaned_utf8_bom_present", "Cleaned CSV retains a UTF-8 BOM.")
    if cleaned_parsed["duplicate_headers"]:
        err(
            "cleaned_duplicate_headers",
            f"Duplicate headers in cleaned file: {cleaned_parsed['duplicate_headers']}",
        )
    if cleaned_parsed["ragged_rows"]:
        err(
            "cleaned_ragged_rows",
            f"Cleaned file contains {len(cleaned_parsed['ragged_rows'])} ragged row(s).",
            count=len(cleaned_parsed["ragged_rows"]),
        )
    padded_headers = [h for h in cleaned_parsed["raw_headers"] if h != h.strip()]
    if padded_headers:
        err(
            "cleaned_header_whitespace",
            f"Cleaned headers have leading/trailing whitespace: {padded_headers}",
        )
    if cleaned_parsed["blank_lines_skipped"]:
        warn(
            "cleaned_blank_lines",
            f"Cleaned file contains {cleaned_parsed['blank_lines_skipped']} blank line(s); they are not data rows.",
        )

    # 3. reversible change log
    drop_actions = {"drop_row", "deduplicate_drop", "drop_duplicate", "remove_row"}
    quarantine_actions = {"quarantine_row", "quarantine"}
    impute_actions = {"impute", "mean_impute", "median_impute", "zero_fill", "fill_zero"}
    logged_drop_rows: set = set()
    logged_quarantine_rows: set = set()

    for idx, entry in enumerate(change_log):
        row_ref = entry.get("row_id", entry.get("raw_row_index"))
        action = str(entry.get("action", "")).strip()
        reason = entry.get("reason", entry.get("rule_id"))
        missing = []
        if row_ref is None or str(row_ref).strip() == "":
            missing.append("row_id/raw_row_index")
        if not action:
            missing.append("action")
        if "before" not in entry:
            missing.append("before")
        if "after" not in entry:
            missing.append("after")
        if reason is None or str(reason).strip() == "":
            missing.append("reason/rule_id")
        if missing:
            err(
                "irreversible_change_log_entry",
                f"Change log entry {idx} missing required reversibility fields: {missing}",
                entry_index=idx,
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
            err(
                "prohibited_imputation_or_zero_fill",
                f"Change log entry {idx} uses prohibited imputation/zero-fill action '{action}'.",
                entry_index=idx,
            )
        elif (
            act_low not in drop_actions
            and act_low not in quarantine_actions
            and is_missing_or_sentinel_token(before_val, token_context(dictionary, str(entry.get("column", ""))))
            and is_zero_value(after_val)
        ):
            err(
                "silent_zero_fill_detected",
                f"Missing/sentinel value '{before_val}' was converted to zero ('{after_val}') at entry {idx}.",
                entry_index=idx,
                column=entry.get("column"),
            )

    # 4. row conservation on non-blank data records
    raw_rows = raw_parsed["raw_rows"]
    kept_rows = cleaned_parsed["raw_rows"]
    quarantined_rows = (
        quarantined_parsed["raw_rows"]
        if quarantined_parsed is not None
        else (
            report_int(report_data, "quarantined_rows")
            if report_int(report_data, "quarantined_rows") is not None
            else len(logged_quarantine_rows)
        )
    )
    dropped_rows = (
        int(args.dropped_rows)
        if args.dropped_rows is not None
        else (
            report_int(report_data, "dropped_rows")
            if report_int(report_data, "dropped_rows") is not None
            else len(logged_drop_rows)
        )
    )
    accounted = kept_rows + dropped_rows + quarantined_rows
    if raw_rows != accounted:
        err(
            "row_conservation_violation",
            (
                f"Row conservation failed on non-blank data records: raw_rows ({raw_rows}) != "
                f"kept_rows ({kept_rows}) + dropped_rows ({dropped_rows}) + "
                f"quarantined_rows ({quarantined_rows}) = {accounted}."
            ),
            raw_rows=raw_rows,
            kept_rows=kept_rows,
            dropped_rows=dropped_rows,
            quarantined_rows=quarantined_rows,
            blank_lines_skipped=raw_parsed["blank_lines_skipped"],
        )
    if dropped_rows > 0 and len(logged_drop_rows) < dropped_rows:
        err(
            "undocumented_row_drop",
            f"dropped_rows ({dropped_rows}) exceeds documented drop entries ({len(logged_drop_rows)}).",
        )
    if quarantined_rows > 0 and len(logged_quarantine_rows) < quarantined_rows:
        err(
            "undocumented_row_quarantine",
            f"quarantined_rows ({quarantined_rows}) exceeds documented quarantine entries ({len(logged_quarantine_rows)}).",
        )

    # 5. numeric columns: residual sentinels and silent zero-fill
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
            err(
                "missing_numeric_column_in_cleaned",
                f"Expected numeric column '{col_name}' not found in cleaned CSV.",
                column=col_name,
            )
            continue
        c_idx = cleaned_headers.index(col_name)
        ctx = token_context(dictionary, col_name)
        cleaned_zeros = 0
        residual_sentinels = 0
        for row in cleaned_parsed["data_rows"]:
            cell = row[c_idx] if c_idx < len(row) else ""
            cat, _ = classify_cell(cell, ctx)
            if cat == "true_zero":
                cleaned_zeros += 1
            elif cat == "sentinel_code":
                residual_sentinels += 1
        if residual_sentinels:
            err(
                "residual_sentinel_in_cleaned",
                f"Column '{col_name}' still contains {residual_sentinels} sentinel code(s).",
                column=col_name,
                count=residual_sentinels,
            )
        if col_name in raw_headers:
            r_idx = raw_headers.index(col_name)
            raw_ctx = token_context(dictionary, col_name)
            raw_zeros = sum(
                1
                for row in raw_parsed["data_rows"]
                if classify_cell(row[r_idx] if r_idx < len(row) else "", raw_ctx)[0] == "true_zero"
            )
            raw_missing_like = sum(
                1
                for row in raw_parsed["data_rows"]
                if classify_cell(row[r_idx] if r_idx < len(row) else "", raw_ctx)[0]
                in {"blank", "na_token", "sentinel_code", "below_lod", "not_detected"}
            )
            if cleaned_zeros > raw_zeros and raw_missing_like > 0:
                err(
                    "silent_zero_fill_detected",
                    (
                        f"Column '{col_name}' gained {cleaned_zeros - raw_zeros} zero(s) "
                        f"(raw zeros={raw_zeros}, cleaned zeros={cleaned_zeros}) while raw had "
                        f"{raw_missing_like} missing/sentinel/below_lod/ND cell(s)."
                    ),
                    column=col_name,
                )

    # 6. unit columns and consistency
    unit_cols: List[str] = []
    if args.unit_column:
        unit_cols = [c.strip() for c in args.unit_column.split(",") if c.strip()]
    else:
        for h in cleaned_headers:
            low = h.strip().lower()
            if low in {"unit", "units", "measurement_unit"} or low.endswith(("_unit", "_units")):
                unit_cols.append(h)

    unit_columns_info: Dict[str, Any] = {}
    canonical_column_units: Dict[str, str] = {}
    canonical_unit_sources: Dict[str, str] = {}
    single_table_unit: Optional[str] = None

    for ucol in unit_cols:
        if ucol not in cleaned_headers:
            err(
                "missing_unit_column",
                f"Specified unit column '{ucol}' not found in cleaned CSV.",
                column=ucol,
            )
            continue
        u_idx = cleaned_headers.index(ucol)
        cleaned_units = [
            (row[u_idx].strip() if u_idx < len(row) else "")
            for row in cleaned_parsed["data_rows"]
        ]
        non_empty_units = [u for u in cleaned_units if u]
        distinct_cleaned = sorted(set(non_empty_units))
        distinct_raw: List[str] = []
        if ucol in raw_headers:
            ru_idx = raw_headers.index(ucol)
            distinct_raw = sorted(
                {
                    row[ru_idx].strip()
                    for row in raw_parsed["data_rows"]
                    if ru_idx < len(row) and row[ru_idx].strip()
                }
            )
        by_canonical: Dict[str, set] = defaultdict(set)
        by_lower: Dict[str, set] = defaultdict(set)
        for u in non_empty_units:
            by_lower[norm_unit(u)].add(u)
            group = UNIT_GROUPS.get(norm_unit(u))
            if group:
                by_canonical[group].add(u)
        unit_columns_info[ucol] = {
            "raw_units": distinct_raw,
            "cleaned_units": distinct_cleaned,
            "canonical_groups": sorted(by_canonical.keys()),
        }
        if len(distinct_cleaned) == 1:
            canonical_column_units[ucol] = distinct_cleaned[0]
            canonical_unit_sources[ucol] = "unit_column"
            if len(unit_cols) == 1:
                single_table_unit = distinct_cleaned[0]
        for low_u, variants in by_lower.items():
            if len(variants) > 1:
                err(
                    "inconsistent_unit_variants",
                    f"Case-insensitive unit variants remain in '{ucol}': {sorted(variants)}",
                    column=ucol,
                )
        for group, variants in by_canonical.items():
            if len(variants) > 1:
                err(
                    "inconsistent_unit_variants",
                    f"Equivalent unnormalized unit variants remain in '{ucol}' ({group}): {sorted(variants)}",
                    column=ucol,
                )

    # 7. canonical column units: dictionary first, header heuristics second
    for h in cleaned_headers:
        spec = column_spec(dictionary, h)
        dict_unit = spec.get("canonical_unit")
        if isinstance(dict_unit, str) and dict_unit.strip():
            canonical_column_units[h] = dict_unit.strip()
            canonical_unit_sources[h] = "dictionary"
            continue
        hdr_unit = extract_header_unit(h)
        if hdr_unit:
            canonical_column_units[h] = hdr_unit
            canonical_unit_sources[h] = "header_heuristic"
            if norm_unit(hdr_unit) in AMBIGUOUS_SHORT_UNITS:
                warn(
                    "ambiguous_header_unit_suffix",
                    f"Header '{h}' yielded ambiguous short unit '{hdr_unit}' from suffix heuristics; declare canonical_unit in the dictionary to disambiguate.",
                    column=h,
                )
        elif single_table_unit and h in numeric_cols and h not in canonical_column_units:
            canonical_column_units[h] = single_table_unit
            canonical_unit_sources[h] = "single_unit_column"

    # 8. embedded units in raw and detected normalizations
    embedded_units_in_raw: Dict[str, List[str]] = {}
    for r_idx, h in enumerate(raw_headers):
        if is_free_text_column_name(h):
            continue
        ctx = token_context(dictionary, h)
        found: set = set()
        for row in raw_parsed["data_rows"]:
            cell = row[r_idx].strip() if r_idx < len(row) else ""
            if classify_cell(cell, ctx)[0] in {"unit_embedded", "below_lod"}:
                m = UNIT_EMBEDDED_RE.match(cell)
                if m:
                    found.add(m.group(2))
        if found:
            embedded_units_in_raw[h] = sorted(found)

    norm_counter: Counter[Tuple[str, str, str, str]] = Counter()
    unit_col_set = set(unit_cols)
    for entry in change_log:
        action = str(entry.get("action", "")).strip()
        col = str(entry.get("column", "")).strip()
        if "unit" in action.lower() or (col and col in unit_col_set):
            before_s = "" if entry.get("before") is None else str(entry.get("before"))
            after_s = "" if entry.get("after") is None else str(entry.get("after"))
            norm_counter[(col or "*", before_s, after_s, action)] += 1

    detected_normalizations = [
        {"column": col, "before": b, "after": a, "action": action, "count": count}
        for (col, b, a, action), count in sorted(norm_counter.items())
    ]

    # 9. unit conversion arithmetic verification
    conversion_checks: List[Dict[str, Any]] = []
    for idx, entry in enumerate(change_log):
        action = str(entry.get("action", "")).strip()
        act_low = action.lower()
        if not ("unit" in act_low or "convert" in act_low or entry.get("source_unit")):
            continue
        column = str(entry.get("column", "")).strip()
        before = entry.get("before")
        after = entry.get("after")
        parsed_before = parse_unit_value(before)
        if parsed_before is None:
            continue
        value_in, parsed_unit = parsed_before
        source_unit = str(entry.get("source_unit") or parsed_unit or "").strip()
        target_unit = str(
            entry.get("target_unit")
            or (canonical_column_units.get(column) if column in canonical_column_units else "")
            or ""
        ).strip()
        check: Dict[str, Any] = {
            "entry_index": idx,
            "column": column,
            "before": before,
            "after": after,
            "source_unit": source_unit,
            "target_unit": target_unit,
        }
        if not source_unit or not target_unit:
            check["status"] = "unverified_missing_unit"
            warn(
                "unit_conversion_missing_units",
                f"Change log entry {idx} logs a unit operation but source/target unit is missing.",
                entry_index=idx,
                column=column,
            )
            conversion_checks.append(check)
            continue
        pair = conversion_pair(source_unit, target_unit)
        if pair is None:
            check["status"] = "unverified_unknown_pair"
            warn(
                "unverified_unit_conversion",
                f"No deterministic conversion rule for {source_unit} -> {target_unit} (entry {idx}); verify manually.",
                entry_index=idx,
                column=column,
            )
            conversion_checks.append(check)
            continue
        factor, offset = pair
        expected = value_in * factor + offset
        if not isinstance(after, str) or not NUMBER_RE.match(after.strip()):
            check["status"] = "non_numeric_after"
            warn(
                "unit_conversion_non_numeric_after",
                f"Change log entry {idx} after-value '{after}' is not numeric; arithmetic could not be checked.",
                entry_index=idx,
            )
            conversion_checks.append(check)
            continue
        actual = float(after.strip())
        tolerance = max(1e-9, abs(expected) * 1e-6)
        check.update(
            {
                "expected_after": round(expected, 12),
                "actual_after": actual,
                "factor": factor,
                "offset": offset,
                "status": "verified",
            }
        )
        if abs(expected - actual) > tolerance:
            check["status"] = "mismatch"
            err(
                "unit_conversion_arithmetic_mismatch",
                (
                    f"Entry {idx} ({column}) claims {before} -> {after}, but {source_unit} -> {target_unit} "
                    f"computes {expected} (factor={factor}, offset={offset})."
                ),
                entry_index=idx,
                column=column,
                expected_after=round(expected, 12),
                actual_after=actual,
            )
        conversion_checks.append(check)

    unit_summary = {
        "unit_columns": unit_columns_info,
        "canonical_column_units": dict(sorted(canonical_column_units.items())),
        "canonical_unit_sources": dict(sorted(canonical_unit_sources.items())),
        "detected_normalizations": detected_normalizations,
        "conversion_checks": conversion_checks,
        "embedded_units_in_raw": dict(sorted(embedded_units_in_raw.items())),
        "normalization_count": sum(d["count"] for d in detected_normalizations),
        "conversion_verified_count": sum(1 for c in conversion_checks if c.get("status") == "verified"),
        "conversion_error_count": sum(1 for c in conversion_checks if c.get("status") == "mismatch"),
    }

    # 10. dictionary QC range enforcement (only when a dictionary declares it)
    qc_range_checked = 0
    if dictionary:
        if args.key:
            key_cols_qc = [c.strip() for c in args.key.split(",") if c.strip()]
        else:
            key_cols_qc = []
        for col in cleaned_headers:
            spec = column_spec(dictionary, col)
            rng = dictionary_range(spec)
            if rng is None:
                continue
            lo, hi = rng
            policy = str(spec.get("qc_policy", "")).strip().lower()
            col_idx = cleaned_headers.index(col)
            for row_idx, row in enumerate(cleaned_parsed["data_rows"], start=1):
                value = (row[col_idx] if col_idx < len(row) else "").strip()
                if not NUMBER_RE.match(value):
                    continue
                qc_range_checked += 1
                numeric = float(value)
                if lo <= numeric <= hi:
                    continue
                if key_cols_qc and all(k in cleaned_headers for k in key_cols_qc):
                    key_vals = [
                        row[cleaned_headers.index(k)] if cleaned_headers.index(k) < len(row) else ""
                        for k in key_cols_qc
                    ]
                    sample_key = "|".join(key_vals)
                else:
                    sample_key = f"row_{row_idx}"
                if policy == "quarantine":
                    err(
                        "qc_range_violation_not_quarantined",
                        f"{col}={value} for {sample_key} is outside dictionary range [{lo},{hi}] and qc_policy=quarantine, but the row remains in the cleaned table.",
                        column=col,
                        sample_key=sample_key,
                        value=numeric,
                        valid_range=[lo, hi],
                    )
                else:
                    warn(
                        "qc_range_violation",
                        f"{col}={value} for {sample_key} is outside dictionary range [{lo},{hi}]; flagged only because qc_policy is not 'quarantine'.",
                        column=col,
                        sample_key=sample_key,
                        value=numeric,
                        valid_range=[lo, hi],
                    )

    # 10. taxonomy status consistency against raw evidence
    status_map: Dict[str, str] = {}
    if args.status_columns:
        for pair in args.status_columns.split(","):
            if ":" in pair:
                col, scol = pair.split(":", 1)
                if col.strip() in cleaned_headers and scol.strip() in cleaned_headers:
                    status_map[col.strip()] = scol.strip()
    else:
        status_headers = {h for h in cleaned_headers if h.endswith("_status")}
        for h in sorted(status_headers):
            stem = h[: -len("_status")]
            if stem in cleaned_headers and stem not in status_headers:
                status_map[stem] = h
                continue
            candidates = [
                c
                for c in numeric_cols
                if c not in status_headers and c.lower().startswith(stem.lower() + "_")
            ]
            if len(candidates) == 1:
                status_map[candidates[0]] = h

    taxonomy_checks = 0
    taxonomy_mismatches = 0
    if status_map and args.key:
        key_cols = [c.strip() for c in args.key.split(",") if c.strip()]
        if all(k in raw_headers and k in cleaned_headers for k in key_cols):
            raw_key_idx = [raw_headers.index(k) for k in key_cols]
            cleaned_key_idx = [cleaned_headers.index(k) for k in key_cols]
            raw_by_key: Dict[Tuple[str, ...], List[List[str]]] = defaultdict(list)
            for row in raw_parsed["data_rows"]:
                k = tuple(norm_key(row[i] if i < len(row) else "") for i in raw_key_idx)
                raw_by_key[k].append(row)
            for row in cleaned_parsed["data_rows"]:
                key = tuple(norm_key(row[i] if i < len(row) else "") for i in cleaned_key_idx)
                candidates = raw_by_key.get(key, [])
                if not candidates:
                    continue
                for col, scol in status_map.items():
                    status = (row[cleaned_headers.index(scol)] if cleaned_headers.index(scol) < len(row) else "").strip().lower()
                    if not status:
                        continue
                    taxonomy_checks += 1
                    value = (row[cleaned_headers.index(col)] if cleaned_headers.index(col) < len(row) else "").strip()
                    # internal value/status consistency
                    if status == "entry_missing" and value != "":
                        taxonomy_mismatches += 1
                        err(
                            "entry_missing_substitution",
                            f"Row key {key} marks {col} as entry_missing but stores '{value}'.",
                            column=col,
                            sample_key="|".join(key),
                        )
                    if status == "below_lod" and NUMBER_RE.match(value):
                        taxonomy_mismatches += 1
                        err(
                            "below_lod_substitution",
                            f"Row key {key} marks {col} as below_lod but stores numeric '{value}'; censored values must not be substituted.",
                            column=col,
                            sample_key="|".join(key),
                        )
                    if status == "not_detected" and NUMBER_RE.match(value):
                        taxonomy_mismatches += 1
                        err(
                            "not_detected_substitution",
                            f"Row key {key} marks {col} as not_detected but stores numeric '{value}'.",
                            column=col,
                            sample_key="|".join(key),
                        )
                    if status == "true_zero" and not (NUMBER_RE.match(value) and float(value) == 0.0):
                        taxonomy_mismatches += 1
                        err(
                            "true_zero_mismatch",
                            f"Row key {key} marks {col} as true_zero but stores '{value}'.",
                            column=col,
                            sample_key="|".join(key),
                        )
                    # raw-evidence alignment (any duplicate candidate may justify the kept status)
                    ctx = token_context(dictionary, col)
                    raw_col_idx = raw_headers.index(col) if col in raw_headers else cleaned_headers.index(col)
                    raw_statuses = {
                        status_for_category(
                            classify_cell(c[raw_col_idx] if raw_col_idx < len(c) else "", ctx)[0]
                        )
                        for c in candidates
                    }
                    if status not in raw_statuses:
                        taxonomy_mismatches += 1
                        err(
                            "taxonomy_status_mismatch",
                            f"Row key {key} column {col}: cleaned status '{status}' does not match raw evidence {sorted(raw_statuses)}.",
                            column=col,
                            sample_key="|".join(key),
                            cleaned_status=status,
                            raw_statuses=sorted(raw_statuses),
                        )

    # 11. primary key uniqueness in cleaned
    if args.key:
        key_cols = [c.strip() for c in args.key.split(",") if c.strip()]
        missing_k = [c for c in key_cols if c not in cleaned_headers]
        if missing_k:
            err(
                "missing_key_column_in_cleaned",
                f"Key column(s) missing in cleaned CSV: {missing_k}",
            )
        else:
            k_indices = [cleaned_headers.index(c) for c in key_cols]
            seen: Counter[Tuple[str, ...]] = Counter()
            for row in cleaned_parsed["data_rows"]:
                k = tuple(norm_key(row[i] if i < len(row) else "") for i in k_indices)
                seen[k] += 1
            dups = {"|".join(k): c for k, c in seen.items() if c > 1}
            if dups:
                err(
                    "residual_duplicate_keys_in_cleaned",
                    f"Cleaned CSV still contains {len(dups)} duplicate key group(s): {dups}",
                )

    # 12. quality report parity
    if report_data is not None:
        expected = {
            "raw_rows": raw_rows,
            "kept_rows": kept_rows,
            "cleaned_rows": kept_rows,
            "dropped_rows": dropped_rows,
            "quarantined_rows": quarantined_rows,
            "change_count": len(change_log),
            "blank_lines_skipped": raw_parsed["blank_lines_skipped"],
        }
        for field, actual in expected.items():
            reported = report_int(report_data, field)
            if reported is not None and reported != actual:
                err(
                    "report_table_mismatch",
                    f"Quality report '{field}' ({reported}) != actual ({actual}).",
                    field=field,
                    reported=reported,
                    actual=actual,
                )
        sha_fields = {
            "raw_sha256": raw_parsed["sha256"],
            "cleaned_sha256": cleaned_parsed["sha256"],
            "quarantined_sha256": quarantined_parsed["sha256"] if quarantined_parsed else None,
            "change_log_sha256": sha256_file(log_path),
        }
        for field, actual in sha_fields.items():
            reported = report_str(report_data, field)
            if reported is not None and actual is not None and reported != actual:
                err(
                    "report_sha256_mismatch",
                    f"Quality report '{field}' does not match the actual artifact digest.",
                    field=field,
                )
        warnings.extend(scan_internal_paths(report_data, "quality_report"))

    status = "audit_failed" if errors else ("verified_with_warnings" if warnings else "verified")
    payload: Dict[str, Any] = {
        "status": status,
        "strict": bool(args.strict),
        "hashes": {
            "raw_sha256": raw_parsed["sha256"],
            "cleaned_sha256": cleaned_parsed["sha256"],
            "quarantined_sha256": quarantined_parsed["sha256"] if quarantined_parsed else None,
            "change_log_sha256": sha256_file(log_path),
            "report_sha256": sha256_file(report_path) if report_path else None,
        },
        "row_accounting": {
            "basis": "non_blank_data_records",
            "raw_rows": raw_rows,
            "kept_rows": kept_rows,
            "dropped_rows": dropped_rows,
            "quarantined_rows": quarantined_rows,
            "blank_lines_skipped": raw_parsed["blank_lines_skipped"],
            "conserved": raw_rows == accounted,
        },
        "change_log_summary": {
            "total_entries": len(change_log),
            "documented_drop_rows": len(logged_drop_rows),
            "documented_quarantine_rows": len(logged_quarantine_rows),
        },
        "taxonomy_consistency": {
            "checked_status_cells": taxonomy_checks,
            "mismatch_count": taxonomy_mismatches,
        },
        "qc_range_consistency": {"checked_numeric_cells": qc_range_checked},
        "unit_summary": unit_summary,
        "errors": errors,
        "warnings": warnings,
        "error_count": len(errors),
        "warning_count": len(warnings),
    }
    write_output(payload, args.output)
    return 1 if args.strict and errors else 0


def scan_internal_paths(obj: Any, label: str) -> List[Dict[str, Any]]:
    found: List[Dict[str, Any]] = []

    def walk(value: Any, path: str) -> None:
        if isinstance(value, str):
            if INTERNAL_PATH_RE.search(value):
                found.append(
                    {
                        "type": "internal_path_reference",
                        "detail": f"{label} references an internal work/audit path at {path}: {value[:160]}",
                        "field": path,
                    }
                )
        elif isinstance(value, dict):
            for k, v in value.items():
                walk(v, f"{path}.{k}" if path else str(k))
        elif isinstance(value, list):
            for i, v in enumerate(value):
                walk(v, f"{path}[{i}]")

    walk(obj, "")
    return found


# --------------------------------------------------------------------------
# verify-result
# --------------------------------------------------------------------------
def is_portable_relative(path_str: str) -> bool:
    if not path_str or "\\" in path_str or "://" in path_str or WIN_DRIVE_RE.match(path_str):
        return False
    if path_str.startswith("/"):
        return False
    parts = path_str.split("/")
    return ".." not in parts and path_str.strip() not in {"", "."}


def is_allowed_posix_path(path_str: str) -> bool:
    if not path_str.startswith("/") or "\\" in path_str or "://" in path_str:
        return False
    return ".." not in path_str.split("/")


def infer_role(path_str: str) -> str:
    low = path_str.strip().lower()
    base = low.rsplit("/", 1)[-1]
    if base.endswith((".csv", ".tsv")) and (
        "/input/" in low or "/raw/" in low or base.startswith("raw") or "raw_" in base
    ):
        return "raw_input"
    if "quarantin" in low:
        return "quarantined_output"
    if base.endswith(".jsonl") or "change_log" in low:
        return "reversible_change_log"
    if base.endswith((".csv", ".tsv")):
        return "cleaned_output"
    if base.endswith(".json"):
        return "quality_report"
    return "output_artifact"


def resolve_source(path_str: str, base_dir: Optional[Path], input_dir: Optional[Path]) -> Optional[Path]:
    p = Path(path_str)
    if p.is_absolute():
        return p if p.is_file() else None
    for root in (base_dir, input_dir):
        if root is not None and (root / p).is_file():
            return root / p
    return None


def normalize_uncertainties(
    items: Any, errors: List[Dict[str, Any]], warnings: List[Dict[str, Any]]
) -> Tuple[List[Dict[str, Any]], bool]:
    normalized: List[Dict[str, Any]] = []
    blocking = False
    if items is None:
        return normalized, blocking
    if not isinstance(items, list):
        errors.append(
            {"type": "invalid_uncertainties_field", "detail": "'uncertainties' must be a list."}
        )
        return normalized, blocking
    seen_ids: set = set()
    for idx, item in enumerate(items):
        if isinstance(item, str):
            desc = item.strip()
            if not desc:
                warnings.append(
                    {
                        "type": "empty_uncertainty_string",
                        "detail": f"uncertainties[{idx}] is an empty string.",
                    }
                )
                continue
            normalized.append(
                {
                    "id": f"UNC-{idx + 1:03d}",
                    "category": "unstructured",
                    "severity": "info",
                    "affected_ids": [],
                    "description": desc,
                }
            )
            continue
        if not isinstance(item, dict):
            errors.append(
                {
                    "type": "untyped_uncertainty_entry",
                    "index": idx,
                    "detail": f"uncertainties[{idx}] must be a string or an object.",
                }
            )
            continue
        uid = item.get("id") or item.get("source_id") or item.get("name") or f"UNC-{idx + 1:03d}"
        uid = str(uid).strip()
        if uid in seen_ids:
            warnings.append(
                {
                    "type": "duplicate_uncertainty_id",
                    "index": idx,
                    "id": uid,
                    "detail": f"Duplicate uncertainty id '{uid}' at uncertainties[{idx}].",
                }
            )
        seen_ids.add(uid)
        category = item.get("category") or item.get("type") or "unstructured"
        category = str(category).strip()
        severity = item.get("severity", "info")
        severity = str(severity).strip().lower()
        if severity not in VALID_SEVERITIES:
            warnings.append(
                {
                    "type": "invalid_uncertainty_severity",
                    "index": idx,
                    "detail": f"Unknown severity {severity!r}; treated as 'info'.",
                }
            )
            severity = "info"
        affected = item.get("affected_ids", item.get("affected", []))
        if affected is None:
            affected = []
        if isinstance(affected, str):
            warnings.append(
                {
                    "type": "stringified_affected_ids",
                    "index": idx,
                    "detail": f"uncertainties[{idx}].affected_ids was a string; wrapped in a list.",
                }
            )
            affected = [affected]
        if not isinstance(affected, list) or not all(
            isinstance(x, str) and x.strip() for x in affected
        ):
            warnings.append(
                {
                    "type": "invalid_uncertainty_affected_ids",
                    "index": idx,
                    "detail": f"uncertainties[{idx}].affected_ids should be a list of non-empty strings; used [].",
                }
            )
            affected = []
        desc = (
            item.get("description")
            or item.get("detail")
            or item.get("impact")
            or item.get("message")
            or ""
        )
        desc = str(desc).strip()
        if not desc:
            warnings.append(
                {
                    "type": "missing_uncertainty_description",
                    "index": idx,
                    "detail": f"uncertainties[{idx}] has no description/detail.",
                }
            )
        if severity in BLOCKING_SEVERITIES or category.lower() in BLOCKING_CATEGORIES:
            blocking = True
        normalized.append(
            {
                "id": uid,
                "category": category,
                "severity": severity,
                "affected_ids": [str(x) for x in affected],
                "description": desc,
            }
        )
    return normalized, blocking


def cmd_verify_result(args: argparse.Namespace) -> int:
    result_path = Path(args.result)
    errors: List[Dict[str, Any]] = []
    warnings: List[Dict[str, Any]] = []

    def err(kind: str, detail: str, **extra: Any) -> None:
        errors.append({"type": kind, "detail": detail, **extra})

    def warn(kind: str, detail: str, **extra: Any) -> None:
        warnings.append({"type": kind, "detail": detail, **extra})

    if not result_path.is_file():
        err("input_file_missing", f"Result JSON not found: {result_path}", path=str(result_path))
        write_output(
            {
                "status": "input_error",
                "strict": bool(args.strict),
                "errors": errors,
                "warnings": warnings,
                "error_count": len(errors),
                "warning_count": len(warnings),
            },
            args.output,
        )
        return 2 if args.strict else 0

    try:
        data = json.loads(_read_text_any(result_path))
        if not isinstance(data, dict):
            raise ValueError("result.json root must be a JSON object")
    except Exception as exc:
        err("malformed_result_json", f"Malformed result JSON: {exc}")
        write_output(
            {
                "status": "input_error",
                "strict": bool(args.strict),
                "errors": errors,
                "warnings": warnings,
                "error_count": len(errors),
                "warning_count": len(warnings),
            },
            args.output,
        )
        return 2 if args.strict else 0

    base_dir = Path(args.base_dir) if args.base_dir else None
    input_dir = Path(args.input_dir) if args.input_dir else None
    case_data = load_json_object(args.case)

    case_id = data.get("case_id")
    if not isinstance(case_id, str) or not case_id.strip():
        err("missing_or_invalid_case_id", "'case_id' must be a non-empty string.")

    status = data.get("status")
    if status not in VALID_STATUSES:
        err(
            "invalid_status",
            f"'status' must be one of {sorted(VALID_STATUSES)}, got {status!r}.",
        )

    # output_contract field presence
    contract_fields: List[str] = []
    if case_data:
        contract = case_data.get("output_contract")
        if isinstance(contract, dict) and isinstance(contract.get("required_fields"), list):
            contract_fields = [str(x) for x in contract["required_fields"]]
    for field in contract_fields:
        if field not in data:
            err(
                "missing_contract_field",
                f"result.json is missing output_contract required field '{field}'.",
                field=field,
            )

    normalized_unc, blocking = normalize_uncertainties(
        data.get("uncertainties"), errors, warnings
    )
    if data.get("uncertainties") is None:
        warn(
            "missing_uncertainties_field",
            "'uncertainties' is absent; the native contract may allow this, but an honest result should declare gaps.",
        )
    if blocking and status == "completed":
        err(
            "dishonest_completed_with_blocking_uncertainty",
            "status='completed' is invalid when blocking uncertainties are present; use 'partial' or 'insufficient_evidence'.",
        )

    # sources: plain strings or objects, absolute POSIX or relative
    raw_sources = data.get("sources")
    sources: List[Dict[str, Any]] = []
    if isinstance(raw_sources, list):
        for idx, src in enumerate(raw_sources):
            if isinstance(src, str):
                path_str = src.strip()
                role = infer_role(path_str)
                warn(
                    "inferred_source_role",
                    f"sources[{idx}] is a plain string; inferred role '{role}' from path '{path_str}'.",
                    index=idx,
                    path=path_str,
                    inferred_role=role,
                )
                sources.append({"path": path_str, "role": role, "sha256": None, "index": idx})
            elif isinstance(src, dict):
                path_str = str(src.get("path") or src.get("file") or "").strip()
                role = str(src.get("role") or "").strip()
                if not role:
                    role = infer_role(path_str) if path_str else "output_artifact"
                    warn(
                        "inferred_source_role",
                        f"sources[{idx}] has no role; inferred '{role}' from path '{path_str}'.",
                        index=idx,
                        path=path_str,
                        inferred_role=role,
                    )
                sources.append(
                    {
                        "path": path_str,
                        "role": role,
                        "sha256": src.get("sha256") or src.get("digest"),
                        "index": idx,
                    }
                )
            else:
                err(
                    "invalid_source_entry",
                    f"sources[{idx}] must be a string path or an object with path/role.",
                    index=idx,
                )
    elif raw_sources is not None:
        err("invalid_sources_field", "'sources' must be a list of strings or objects.")

    raw_input_count = 0
    has_cleaned_output = False
    has_change_log = False
    verified_sources = 0

    for src in sources:
        path_str = src["path"]
        role_low = str(src["role"]).strip().lower()
        if not path_str:
            err(
                "missing_source_path",
                f"sources[{src['index']}] has an empty path.",
                index=src["index"],
            )
            continue

        if is_allowed_posix_path(path_str):
            warn(
                "absolute_source_path",
                f"sources[{src['index']}].path is absolute POSIX ('{path_str}'); accepted for native contracts.",
                index=src["index"],
                path=path_str,
            )
        elif not is_portable_relative(path_str):
            err(
                "non_portable_source_path",
                f"sources[{src['index']}].path ({path_str!r}) contains '..', a backslash, 'file://', or a drive letter.",
                index=src["index"],
                path=path_str,
            )
            continue

        if role_low == "raw_input":
            raw_input_count += 1
        else:
            low = path_str.lower()
            if role_low in CLEANED_OUTPUT_ROLES or (
                role_low != "quarantined_output"
                and low.endswith((".csv", ".tsv"))
                and "quarantin" not in low
            ):
                has_cleaned_output = True
            if role_low in CHANGE_LOG_ROLES or low.endswith(".jsonl") or "change_log" in low:
                has_change_log = True

        declared_sha = src["sha256"]
        if declared_sha is None or str(declared_sha).strip() == "":
            warn(
                "missing_source_sha256",
                f"sources[{src['index']}] ('{path_str}') declares no sha256; native contracts may omit it.",
                index=src["index"],
                path=path_str,
            )
            continue
        declared_sha = str(declared_sha).strip()
        if not HEX64_RE.match(declared_sha):
            err(
                "invalid_source_sha256",
                f"sources[{src['index']}].sha256 must be a 64-character hex digest.",
                index=src["index"],
            )
            continue
        resolved = resolve_source(path_str, base_dir, input_dir)
        if resolved is None:
            warn(
                "unresolved_source_path",
                f"sources[{src['index']}] ('{path_str}') is not present locally; digest could not be re-verified.",
                index=src["index"],
                path=path_str,
            )
            continue
        actual = sha256_file(resolved)
        if actual.lower() != declared_sha.lower():
            err(
                "source_sha256_mismatch",
                f"SHA-256 mismatch for {path_str}: reported {declared_sha}, actual {actual}.",
                index=src["index"],
                path=path_str,
            )
        else:
            verified_sources += 1

    if status == "completed":
        if not sources:
            err(
                "dishonest_completed_without_sources",
                "status='completed' requires non-empty sources[].",
            )
        if raw_input_count == 0:
            err(
                "missing_raw_input_source",
                "sources[] must include the raw input file (role='raw_input').",
            )
        if not has_cleaned_output:
            err(
                "missing_cleaned_output_source",
                "sources[] must include the generated cleaned output table.",
            )
        if not has_change_log:
            err(
                "missing_change_log_source",
                "sources[] must include the reversible change log.",
            )

    # optional provenance[] with strict relative paths + required digests
    provenance = data.get("provenance")
    provenance_verified = 0
    if provenance is not None:
        if not isinstance(provenance, list):
            err("invalid_provenance_field", "'provenance' must be a list of objects.")
        else:
            for idx, item in enumerate(provenance):
                if not isinstance(item, dict):
                    err(
                        "invalid_provenance_entry",
                        f"provenance[{idx}] must be an object with path/role/sha256.",
                        index=idx,
                    )
                    continue
                path_str = str(item.get("path", "")).strip()
                role = str(item.get("role", "")).strip()
                digest = str(item.get("sha256", "")).strip()
                if not is_portable_relative(path_str):
                    err(
                        "non_portable_provenance_path",
                        f"provenance[{idx}].path ({path_str!r}) must be a portable relative POSIX path.",
                        index=idx,
                    )
                    continue
                if not role:
                    err(
                        "missing_provenance_role",
                        f"provenance[{idx}] is missing role.",
                        index=idx,
                    )
                if not HEX64_RE.match(digest):
                    err(
                        "invalid_provenance_sha256",
                        f"provenance[{idx}].sha256 must be a 64-character hex digest.",
                        index=idx,
                    )
                    continue
                resolved = resolve_source(path_str, base_dir, input_dir)
                if resolved is None:
                    err(
                        "missing_provenance_file",
                        f"provenance[{idx}] file '{path_str}' not found under base-dir/input-dir.",
                        index=idx,
                    )
                    continue
                actual = sha256_file(resolved)
                if actual.lower() != digest.lower():
                    err(
                        "provenance_sha256_mismatch",
                        f"provenance[{idx}] digest mismatch for {path_str}.",
                        index=idx,
                    )
                else:
                    provenance_verified += 1

    # row accounting (row_accounting or row_conservation, optional nested counts)
    row_acct = data.get("row_accounting") or data.get("row_conservation")
    if isinstance(row_acct, dict) and isinstance(row_acct.get("counts"), dict):
        merged = dict(row_acct)
        merged.update(row_acct["counts"])
        row_acct = merged
    if row_acct is not None:
        if not isinstance(row_acct, dict):
            err("invalid_row_accounting", "'row_accounting' must be an object.")
        else:
            required = ("raw_rows", "kept_rows", "dropped_rows", "quarantined_rows")
            if all(isinstance(row_acct.get(k), int) for k in required):
                total = (
                    row_acct["kept_rows"]
                    + row_acct["dropped_rows"]
                    + row_acct["quarantined_rows"]
                )
                if row_acct["raw_rows"] != total:
                    err(
                        "row_conservation_violation",
                        f"row_accounting does not conserve: raw_rows ({row_acct['raw_rows']}) != kept+dropped+quarantined ({total}).",
                    )
            else:
                warn(
                    "incomplete_row_accounting",
                    f"'row_accounting' should contain integer fields {list(required)}.",
                )

    warnings.extend(scan_internal_paths(data, "result"))

    out_status = "valid" if not errors else "invalid"
    payload = {
        "status": out_status,
        "strict": bool(args.strict),
        "case_id": case_id,
        "reported_status": status,
        "contract_fields_required": contract_fields,
        "contract_fields_missing": [f for f in contract_fields if f not in data],
        "source_count": len(sources),
        "raw_input_sources_count": raw_input_count,
        "output_artifact_sources_count": sum(
            1 for s in sources if str(s["role"]).strip().lower() != "raw_input"
        ),
        "verified_source_digests": verified_sources,
        "provenance_verified": provenance_verified,
        "uncertainty_count": len(normalized_unc),
        "uncertainties": normalized_unc,
        "errors": errors,
        "warnings": warnings,
        "error_count": len(errors),
        "warning_count": len(warnings),
    }
    write_output(payload, args.output)
    return 1 if args.strict and errors else 0


# --------------------------------------------------------------------------
# CLI
# --------------------------------------------------------------------------
def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="cleaning_audit.py",
        description="Zero-dependency scientific data cleaning audit CLI (R3, non-blocking by default).",
    )
    sub = parser.add_subparsers(dest="command", required=True)

    p_prof = sub.add_parser("profile-raw", help="Profile a raw CSV/TSV without mutating it.")
    p_prof.add_argument("--csv", required=True)
    p_prof.add_argument("--key")
    p_prof.add_argument("--measurement-columns")
    p_prof.add_argument("--delimiter")
    p_prof.add_argument("--sentinels")
    p_prof.add_argument("--dictionary")
    p_prof.add_argument("--encoding", default="auto", help="auto, utf-8, cp1252, or latin-1")
    p_prof.add_argument("-o", "--output")
    p_prof.add_argument("--strict", action="store_true")
    p_prof.set_defaults(func=cmd_profile_raw)

    p_ver = sub.add_parser("verify-cleaning", help="Audit cleaning integrity and report parity.")
    p_ver.add_argument("--raw", required=True)
    p_ver.add_argument("--cleaned", required=True)
    p_ver.add_argument("--log", required=True)
    p_ver.add_argument("--quarantined")
    p_ver.add_argument("--report")
    p_ver.add_argument("--key")
    p_ver.add_argument("--unit-column")
    p_ver.add_argument("--numeric-columns")
    p_ver.add_argument("--status-columns")
    p_ver.add_argument("--dropped-rows", type=int)
    p_ver.add_argument("--delimiter")
    p_ver.add_argument("--sentinels")
    p_ver.add_argument("--dictionary")
    p_ver.add_argument("--workorder")
    p_ver.add_argument("--encoding", default="auto")
    p_ver.add_argument("-o", "--output")
    p_ver.add_argument("--strict", action="store_true")
    p_ver.set_defaults(func=cmd_verify_cleaning)

    p_res = sub.add_parser("verify-result", help="Validate result.json contract and provenance.")
    p_res.add_argument("--result", required=True)
    p_res.add_argument("--base-dir")
    p_res.add_argument("--input-dir")
    p_res.add_argument("--case")
    p_res.add_argument("--encoding", default="auto")
    p_res.add_argument("-o", "--output")
    p_res.add_argument("--strict", action="store_true")
    p_res.set_defaults(func=cmd_verify_result)

    return parser


def main(argv: Optional[Sequence[str]] = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)
    return int(args.func(args))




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
