"""Zero-dependency multivariate CSV profiling, safe SQLite inspection, and CSV-vs-SQLite parity auditing."""

from __future__ import annotations

import argparse
from collections import Counter
import csv
import hashlib
import json
import math
from pathlib import Path
import sqlite3
import statistics
import sys
from typing import Any


DEFAULT_MISSING_TOKENS = ("", "NA", "N/A", "null", "NULL", "NaN", "nan", "None")


def sha256_file(path: Path) -> str:
    hasher = hashlib.sha256()
    with path.open("rb") as handle:
        for chunk in iter(lambda: handle.read(65536), b""):
            hasher.update(chunk)
    return hasher.hexdigest()


def quote_ident(name: str) -> str:
    return '"' + name.replace('"', '""') + '"'


def write_json_output(output_path: Path | None, payload: dict[str, Any], protected_paths: tuple[Path, ...] = ()) -> None:
    text = json.dumps(payload, ensure_ascii=False, indent=2, allow_nan=False) + "\n"
    if output_path is None:
        sys.stdout.write(text)
        return
    resolved_out = output_path.resolve()
    for p in protected_paths:
        if resolved_out == p.resolve():
            raise ValueError(f"Output path must not overwrite input file: {output_path}")
    output_path.parent.mkdir(parents=True, exist_ok=True)
    output_path.write_text(text, encoding="utf-8")


def parse_finite_float(raw: str) -> float | None:
    try:
        val = float(raw)
    except ValueError:
        return None
    if not math.isfinite(val):
        return None
    return val


def summarize_numeric(values: list[float]) -> dict[str, Any]:
    n = len(values)
    if n == 0:
        return {
            "n_valid": 0,
            "mean": None,
            "median": None,
            "sample_sd": None,
            "min": None,
            "max": None,
            "sum": None,
        }
    return {
        "n_valid": n,
        "mean": statistics.mean(values),
        "median": statistics.median(values),
        "sample_sd": statistics.stdev(values) if n >= 2 else None,
        "min": min(values),
        "max": max(values),
        "sum": math.fsum(values),
    }


def _resolve_missing_tokens(extra_missing: list[str] | None, strict_missing: bool) -> set[str]:
    if strict_missing:
        tokens = {""}
    else:
        tokens = set(DEFAULT_MISSING_TOKENS)
    if extra_missing:
        tokens.update(extra_missing)
    return tokens


def load_and_profile_csv(
    csv_path: Path,
    *,
    group_col: str | None = None,
    missing_tokens: set[str] | None = None,
    encoding: str = "utf-8-sig",
    delimiter: str = ",",
    top_k: int = 10,
) -> tuple[dict[str, Any], dict[str, dict[str, Any]]]:
    source = csv_path.resolve(strict=True)
    tokens = missing_tokens if missing_tokens is not None else set(DEFAULT_MISSING_TOKENS)
    file_hash = sha256_file(source)

    with source.open("r", encoding=encoding, newline="") as handle:
        reader = csv.reader(handle, delimiter=delimiter, strict=True)
        headers = next(reader, None)
        if headers is None:
            raise ValueError(f"Empty CSV file (no header row): {csv_path}")
        if len(set(headers)) != len(headers):
            raise ValueError(f"Duplicate column headers detected: {headers}")
        if group_col is not None and group_col not in headers:
            raise ValueError(f"Group column {group_col!r} not found in headers: {headers}")

        col_data: dict[str, dict[str, Any]] = {
            col: {
                "n_total": 0,
                "n_missing": 0,
                "numeric_values": [],
                "non_numeric_values": [],
                "raw_non_missing": [],
            }
            for col in headers
        }
        rows: list[list[str]] = []
        for line_num, row in enumerate(reader, 2):
            if len(row) != len(headers):
                raise ValueError(f"{csv_path.name}:{line_num}: expected {len(headers)} fields, got {len(row)}")
            rows.append(row)
            for col, cell in zip(headers, row):
                info = col_data[col]
                info["n_total"] += 1
                stripped = cell.strip()
                if stripped in tokens:
                    info["n_missing"] += 1
                else:
                    info["raw_non_missing"].append(cell)
                    parsed = parse_finite_float(stripped)
                    if parsed is not None:
                        info["numeric_values"].append(parsed)
                    else:
                        info["non_numeric_values"].append(cell)

    columns_report: dict[str, dict[str, Any]] = {}
    numeric_cols: list[str] = []
    for col in headers:
        info = col_data[col]
        n_total = info["n_total"]
        n_missing = info["n_missing"]
        n_non_missing = n_total - n_missing
        num_vals = info["numeric_values"]
        non_num_vals = info["non_numeric_values"]

        if n_non_missing == 0:
            inferred = "empty"
        elif len(non_num_vals) == 0:
            inferred = "numeric"
            numeric_cols.append(col)
        elif len(num_vals) == 0:
            inferred = "categorical"
        else:
            inferred = "mixed"
            numeric_cols.append(col)

        entry: dict[str, Any] = {
            "inferred_type": inferred,
            "n_total": n_total,
            "n_missing": n_missing,
            "n_non_missing": n_non_missing,
        }
        if inferred in ("numeric", "mixed"):
            entry["numeric"] = summarize_numeric(num_vals)
            entry["n_invalid_numeric"] = len(non_num_vals)
            if n_total != entry["numeric"]["n_valid"] + n_missing + entry["n_invalid_numeric"]:
                raise RuntimeError(f"Denominator reconciliation failed for column {col!r}")
        if inferred in ("categorical", "mixed"):
            counts = Counter(info["raw_non_missing"])
            top_items = sorted(counts.items(), key=lambda kv: (-kv[1], kv[0]))[:top_k]
            entry["categorical"] = {
                "n_unique": len(counts),
                "top_values": [{"value": k, "count": v} for k, v in top_items],
            }
            if inferred == "mixed":
                sample_bad = sorted(set(non_num_vals))[:5]
                entry["non_numeric_samples"] = sample_bad
        columns_report[col] = entry

    grouped_report: list[dict[str, Any]] | None = None
    if group_col is not None:
        g_idx = headers.index(group_col)
        group_buckets: dict[str | None, list[list[str]]] = {}
        for row in rows:
            raw_g = row[g_idx]
            g_key = None if raw_g.strip() in tokens else raw_g
            group_buckets.setdefault(g_key, []).append(row)

        grouped_report = []
        for g_key, g_rows in group_buckets.items():
            g_metrics: dict[str, Any] = {}
            for col in numeric_cols:
                if col == group_col:
                    continue
                c_idx = headers.index(col)
                vals: list[float] = []
                n_miss = 0
                n_inv = 0
                for r in g_rows:
                    stripped = r[c_idx].strip()
                    if stripped in tokens:
                        n_miss += 1
                    else:
                        parsed = parse_finite_float(stripped)
                        if parsed is not None:
                            vals.append(parsed)
                        else:
                            n_inv += 1
                if len(g_rows) != len(vals) + n_miss + n_inv:
                    raise RuntimeError(f"Group denominator reconciliation failed for group={g_key!r}, col={col!r}")
                stats = summarize_numeric(vals)
                stats["n_total"] = len(g_rows)
                stats["n_missing"] = n_miss
                stats["n_invalid"] = n_inv
                g_metrics[col] = stats
            grouped_report.append({
                "group": g_key,
                "n_rows": len(g_rows),
                "numeric_columns": g_metrics,
            })

    report: dict[str, Any] = {
        "status": "completed" if len(rows) > 0 else "empty_table",
        "tool": "parity_audit.profile-csv",
        "input": {
            "source": source.name,
            "sha256": file_hash,
            "encoding": encoding,
            "delimiter": "tab" if delimiter == "\t" else delimiter,
            "n_rows": len(rows),
            "n_columns": len(headers),
            "columns": headers,
        },
        "rules": {
            "missing_tokens": sorted(tokens),
            "sample_sd_rule": "n-1 (null when n_valid < 2)",
            "group_column": group_col,
        },
        "columns": columns_report,
    }
    if grouped_report is not None:
        report["groups"] = grouped_report
    return report, col_data


def _safe_inspect_table(
    conn: sqlite3.Connection,
    table: str,
    *,
    max_anomalies: int = 50,
    missing_tokens: set[str] | None = None,
) -> dict[str, Any]:
    tokens = missing_tokens if missing_tokens is not None else set(DEFAULT_MISSING_TOKENS)
    q_table = quote_ident(table)
    pragma_rows = conn.execute(f"PRAGMA table_info({q_table})").fetchall()
    if not pragma_rows:
        raise ValueError(f"SQLite table not found or has no columns: {table!r}")

    col_names = [row[1] for row in pragma_rows]
    declared_types = {row[1]: row[2] for row in pragma_rows}

    has_rowid = True
    try:
        conn.execute(f"SELECT rowid FROM {q_table} LIMIT 0")
    except sqlite3.OperationalError:
        has_rowid = False

    select_parts: list[str] = []
    if has_rowid:
        select_parts.append("rowid")
    for col in col_names:
        qc = quote_ident(col)
        select_parts.append(f"typeof({qc})")
        select_parts.append(f"CASE WHEN typeof({qc}) IN ('text', 'blob') THEN CAST({qc} AS BLOB) ELSE {qc} END")

    sql = f"SELECT {', '.join(select_parts)} FROM {q_table}"
    cursor = conn.execute(sql)

    storage_counts: dict[str, dict[str, int]] = {
        col: {"null": 0, "integer": 0, "real": 0, "text": 0, "blob": 0}
        for col in col_names
    }
    numeric_native: dict[str, list[float]] = {col: [] for col in col_names}
    numeric_parsed_all: dict[str, list[float]] = {col: [] for col in col_names}
    text_missing_counts: dict[str, int] = {col: 0 for col in col_names}
    text_invalid_numeric_counts: dict[str, int] = {col: 0 for col in col_names}
    invalid_utf8_counts: dict[str, int] = {col: 0 for col in col_names}
    blob_counts: dict[str, int] = {col: 0 for col in col_names}

    anomalies: list[dict[str, Any]] = []
    total_anomalies = 0
    n_rows = 0

    for row_idx, row in enumerate(cursor, 1):
        n_rows += 1
        offset = 1 if has_rowid else 0
        row_id = row[0] if has_rowid else row_idx
        for i, col in enumerate(col_names):
            stype = row[offset + 2 * i]
            raw_val = row[offset + 2 * i + 1]
            if stype in storage_counts[col]:
                storage_counts[col][stype] += 1
            else:
                storage_counts[col][str(stype)] = storage_counts[col].get(str(stype), 0) + 1

            if stype == "null":
                text_missing_counts[col] += 1
            elif stype in ("integer", "real"):
                fval = float(raw_val)
                if math.isfinite(fval):
                    numeric_native[col].append(fval)
                    numeric_parsed_all[col].append(fval)
                else:
                    text_invalid_numeric_counts[col] += 1
            elif stype == "text":
                raw_bytes = raw_val if isinstance(raw_val, (bytes, bytearray)) else str(raw_val).encode("utf-8")
                try:
                    decoded = bytes(raw_bytes).decode("utf-8")
                except UnicodeDecodeError:
                    invalid_utf8_counts[col] += 1
                    text_invalid_numeric_counts[col] += 1
                    total_anomalies += 1
                    if len(anomalies) < max_anomalies:
                        anomalies.append({
                            "table": table,
                            "row_id": row_id,
                            "row_index": row_idx,
                            "column": col,
                            "storage_type": "text",
                            "anomaly": "invalid_utf8_text_bytes",
                            "byte_length": len(raw_bytes),
                            "raw_hex": bytes(raw_bytes).hex()[:128],
                            "lossy_preview": bytes(raw_bytes).decode("utf-8", errors="replace"),
                        })
                else:
                    stripped = decoded.strip()
                    if stripped in tokens:
                        text_missing_counts[col] += 1
                    else:
                        parsed = parse_finite_float(stripped)
                        if parsed is not None:
                            numeric_parsed_all[col].append(parsed)
                        else:
                            text_invalid_numeric_counts[col] += 1
            elif stype == "blob":
                raw_bytes = bytes(raw_val) if isinstance(raw_val, (bytes, bytearray)) else b""
                blob_counts[col] += 1
                text_invalid_numeric_counts[col] += 1
                total_anomalies += 1
                if len(anomalies) < max_anomalies:
                    anomalies.append({
                        "table": table,
                        "row_id": row_id,
                        "row_index": row_idx,
                        "column": col,
                        "storage_type": "blob",
                        "anomaly": "raw_blob_cell",
                        "byte_length": len(raw_bytes),
                        "raw_hex": raw_bytes.hex()[:128],
                    })

    col_summaries: dict[str, Any] = {}
    for col in col_names:
        col_summaries[col] = {
            "declared_type": declared_types[col],
            "storage_type_counts": storage_counts[col],
            "invalid_utf8_text_count": invalid_utf8_counts[col],
            "blob_count": blob_counts[col],
            "numeric_native": summarize_numeric(numeric_native[col]),
            "numeric_coerced": {
                **summarize_numeric(numeric_parsed_all[col]),
                "n_missing": text_missing_counts[col],
                "n_invalid": text_invalid_numeric_counts[col],
            },
        }

    return {
        "table": table,
        "has_rowid": has_rowid,
        "n_rows": n_rows,
        "n_columns": len(col_names),
        "columns": col_names,
        "column_details": col_summaries,
        "total_encoding_anomalies": total_anomalies,
        "encoding_anomalies": anomalies,
        "anomalies_truncated": total_anomalies > len(anomalies),
    }


def inspect_sqlite_db(
    db_path: Path,
    *,
    tables: list[str] | None = None,
    max_anomalies: int = 50,
    missing_tokens: set[str] | None = None,
) -> dict[str, Any]:
    source = db_path.resolve(strict=True)
    wal = Path(str(source) + "-wal")
    tracked = [source] + ([wal] if wal.is_file() else [])
    before = {p.name: sha256_file(p) for p in tracked}

    conn = sqlite3.connect(source.as_uri() + "?mode=ro", uri=True)
    try:
        conn.execute("PRAGMA query_only=ON")
        if tables:
            target_tables = list(tables)
        else:
            rows = conn.execute(
                "SELECT name FROM sqlite_master WHERE type='table' AND name NOT LIKE 'sqlite_%' ORDER BY name"
            ).fetchall()
            target_tables = [r[0] for r in rows]

        table_reports: dict[str, Any] = {}
        all_anomalies: list[dict[str, Any]] = []
        total_anomalies = 0
        for tbl in target_tables:
            t_rep = _safe_inspect_table(
                conn,
                tbl,
                max_anomalies=max_anomalies,
                missing_tokens=missing_tokens,
            )
            table_reports[tbl] = t_rep
            total_anomalies += t_rep["total_encoding_anomalies"]
            for item in t_rep["encoding_anomalies"]:
                if len(all_anomalies) < max_anomalies:
                    all_anomalies.append(item)
    finally:
        conn.close()

    after = {p.name: sha256_file(p) for p in tracked if p.is_file()}
    if before != after or wal.is_file() != (wal in tracked):
        raise RuntimeError("SQLite source or WAL file changed during inspection")

    return {
        "status": "completed_with_anomalies" if total_anomalies > 0 else "completed",
        "tool": "parity_audit.sqlite-safe-inspect",
        "input": {
            "source": source.name,
            "source_sha256": before,
            "sqlite_version": sqlite3.sqlite_version,
            "tables_inspected": target_tables,
        },
        "total_encoding_anomalies": total_anomalies,
        "encoding_anomalies": all_anomalies,
        "anomalies_truncated": total_anomalies > len(all_anomalies),
        "tables": table_reports,
    }


def reconcile_csv_sqlite(
    csv_path: Path,
    db_path: Path,
    *,
    table: str,
    rel_tol: float = 1e-6,
    abs_tol: float = 1e-9,
    missing_tokens: set[str] | None = None,
    encoding: str = "utf-8-sig",
    delimiter: str = ",",
    ignore_column_order: bool = False,
) -> dict[str, Any]:
    tokens = missing_tokens if missing_tokens is not None else set(DEFAULT_MISSING_TOKENS)
    csv_report, _ = load_and_profile_csv(
        csv_path,
        missing_tokens=tokens,
        encoding=encoding,
        delimiter=delimiter,
    )
    db_report = inspect_sqlite_db(
        db_path,
        tables=[table],
        missing_tokens=tokens,
    )
    tbl_report = db_report["tables"][table]

    mismatches: list[dict[str, Any]] = []

    # 1. Row count parity
    csv_rows = csv_report["input"]["n_rows"]
    db_rows = tbl_report["n_rows"]
    row_count_match = csv_rows == db_rows
    if not row_count_match:
        mismatches.append({
            "check": "row_count",
            "csv_rows": csv_rows,
            "sqlite_rows": db_rows,
            "delta": db_rows - csv_rows,
        })

    # 2. Schema parity
    csv_cols = csv_report["input"]["columns"]
    db_cols = tbl_report["columns"]
    missing_in_sqlite = [c for c in csv_cols if c not in db_cols]
    extra_in_sqlite = [c for c in db_cols if c not in csv_cols]
    order_match = csv_cols == db_cols
    schema_match = (not missing_in_sqlite) and (not extra_in_sqlite) and (ignore_column_order or order_match)
    if not schema_match:
        mismatches.append({
            "check": "schema",
            "missing_in_sqlite": missing_in_sqlite,
            "extra_in_sqlite": extra_in_sqlite,
            "column_order_match": order_match,
        })

    # 3. Encoding anomalies in SQLite
    encoding_clean = tbl_report["total_encoding_anomalies"] == 0
    if not encoding_clean:
        mismatches.append({
            "check": "sqlite_encoding",
            "total_encoding_anomalies": tbl_report["total_encoding_anomalies"],
            "sample_anomalies": tbl_report["encoding_anomalies"][:10],
        })

    # 4. Numeric column parity (mean & sum within tolerance)
    numeric_comparisons: dict[str, Any] = {}
    numeric_parity_match = True
    for col, c_info in csv_report["columns"].items():
        if c_info["inferred_type"] not in ("numeric", "mixed"):
            continue
        if col not in tbl_report["column_details"]:
            continue
        csv_num = c_info["numeric"]
        db_num = tbl_report["column_details"][col]["numeric_coerced"]

        n_match = csv_num["n_valid"] == db_num["n_valid"]
        mean_match = _opt_isclose(csv_num["mean"], db_num["mean"], rel_tol=rel_tol, abs_tol=abs_tol)
        sum_match = _opt_isclose(csv_num["sum"], db_num["sum"], rel_tol=rel_tol, abs_tol=abs_tol)
        col_passed = n_match and mean_match and sum_match

        diff_mean = (
            abs(csv_num["mean"] - db_num["mean"])
            if csv_num["mean"] is not None and db_num["mean"] is not None
            else None
        )
        diff_sum = (
            abs(csv_num["sum"] - db_num["sum"])
            if csv_num["sum"] is not None and db_num["sum"] is not None
            else None
        )

        numeric_comparisons[col] = {
            "passed": col_passed,
            "csv_n_valid": csv_num["n_valid"],
            "sqlite_n_valid": db_num["n_valid"],
            "csv_mean": csv_num["mean"],
            "sqlite_mean": db_num["mean"],
            "abs_diff_mean": diff_mean,
            "csv_sum": csv_num["sum"],
            "sqlite_sum": db_num["sum"],
            "abs_diff_sum": diff_sum,
        }
        if not col_passed:
            numeric_parity_match = False
            mismatches.append({
                "check": "numeric_column_parity",
                "column": col,
                "n_valid_match": n_match,
                "mean_match": mean_match,
                "sum_match": sum_match,
                "csv_mean": csv_num["mean"],
                "sqlite_mean": db_num["mean"],
                "csv_sum": csv_num["sum"],
                "sqlite_sum": db_num["sum"],
            })

    passed = len(mismatches) == 0
    return {
        "status": "parity_passed" if passed else "parity_mismatch",
        "tool": "parity_audit.reconcile",
        "inputs": {
            "csv": csv_report["input"],
            "sqlite": {
                "source": db_report["input"]["source"],
                "source_sha256": db_report["input"]["source_sha256"],
                "table": table,
                "n_rows": db_rows,
                "n_columns": tbl_report["n_columns"],
                "columns": db_cols,
            },
        },
        "tolerances": {"rel_tol": rel_tol, "abs_tol": abs_tol},
        "checks": {
            "row_count_match": row_count_match,
            "schema_match": schema_match,
            "encoding_clean": encoding_clean,
            "numeric_parity_match": numeric_parity_match,
        },
        "numeric_comparisons": numeric_comparisons,
        "mismatches": mismatches,
    }


def _opt_isclose(a: float | None, b: float | None, *, rel_tol: float, abs_tol: float) -> bool:
    if a is None and b is None:
        return True
    if a is None or b is None:
        return False
    return math.isclose(a, b, rel_tol=rel_tol, abs_tol=abs_tol)


def cmd_profile_csv(args: argparse.Namespace) -> int:
    tokens = _resolve_missing_tokens(args.missing, args.strict_missing)
    delimiter = "\t" if args.tsv else args.delimiter
    report, _ = load_and_profile_csv(
        args.csv,
        group_col=args.group,
        missing_tokens=tokens,
        encoding=args.encoding,
        delimiter=delimiter,
        top_k=args.top_k,
    )
    write_json_output(args.output, report, protected_paths=(args.csv,))
    if args.output is not None:
        print(
            f"{report['status']}: {report['input']['n_rows']} rows, "
            f"{report['input']['n_columns']} columns -> {args.output}"
        )
    return 0


def cmd_sqlite_safe_inspect(args: argparse.Namespace) -> int:
    tokens = _resolve_missing_tokens(args.missing, args.strict_missing)
    report = inspect_sqlite_db(
        args.database,
        tables=args.table,
        max_anomalies=args.max_anomalies,
        missing_tokens=tokens,
    )
    write_json_output(args.output, report, protected_paths=(args.database,))
    if args.output is not None:
        print(
            f"{report['status']}: {len(report['input']['tables_inspected'])} table(s), "
            f"{report['total_encoding_anomalies']} encoding anomalies -> {args.output}"
        )
    return 0


def cmd_reconcile(args: argparse.Namespace) -> int:
    tokens = _resolve_missing_tokens(args.missing, args.strict_missing)
    delimiter = "\t" if args.tsv else args.delimiter
    report = reconcile_csv_sqlite(
        args.csv,
        args.database,
        table=args.table,
        rel_tol=args.rel_tol,
        abs_tol=args.abs_tol,
        missing_tokens=tokens,
        encoding=args.encoding,
        delimiter=delimiter,
        ignore_column_order=args.ignore_column_order,
    )
    write_json_output(args.output, report, protected_paths=(args.csv, args.database))
    if args.output is not None:
        print(
            f"{report['status']}: {len(report['mismatches'])} mismatch(es) -> {args.output}"
        )
    return 0 if report["status"] == "parity_passed" else 1


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description=__doc__)
    sub = parser.add_subparsers(dest="command", required=True)

    p_csv = sub.add_parser("profile-csv", help="Multivariate CSV/TSV profiler with singleton-safe sample SD.")
    p_csv.add_argument("csv", type=Path)
    p_csv.add_argument("--group", default=None, help="Optional grouping column for grouped numeric summaries.")
    p_csv.add_argument("--missing", action="append", default=[], help="Additional missing-value token.")
    p_csv.add_argument("--strict-missing", action="store_true", help="Only treat empty string and --missing as missing.")
    p_csv.add_argument("--encoding", default="utf-8-sig")
    p_csv.add_argument("--delimiter", default=",")
    p_csv.add_argument("--tsv", action="store_true")
    p_csv.add_argument("--top-k", type=int, default=10)
    p_csv.add_argument("--output", "-o", type=Path, default=None)
    p_csv.set_defaults(func=cmd_profile_csv)

    p_sql = sub.add_parser(
        "sqlite-safe-inspect",
        help="Read-only SQLite inspector using typeof(col) + CAST(col AS BLOB) to flag non-UTF-8 TEXT/BLOB safely.",
    )
    p_sql.add_argument("database", type=Path)
    p_sql.add_argument("--table", action="append", default=None, help="Target table name (repeatable; defaults to all).")
    p_sql.add_argument("--max-anomalies", type=int, default=50)
    p_sql.add_argument("--missing", action="append", default=[])
    p_sql.add_argument("--strict-missing", action="store_true")
    p_sql.add_argument("--output", "-o", type=Path, default=None)
    p_sql.set_defaults(func=cmd_sqlite_safe_inspect)

    p_rec = sub.add_parser("reconcile", help="Check CSV-vs-SQLite row count, schema, encoding, and numeric parity.")
    p_rec.add_argument("csv", type=Path)
    p_rec.add_argument("database", type=Path)
    p_rec.add_argument("--table", required=True, help="SQLite table name to reconcile against CSV.")
    p_rec.add_argument("--rel-tol", type=float, default=1e-6)
    p_rec.add_argument("--abs-tol", type=float, default=1e-9)
    p_rec.add_argument("--missing", action="append", default=[])
    p_rec.add_argument("--strict-missing", action="store_true")
    p_rec.add_argument("--encoding", default="utf-8-sig")
    p_rec.add_argument("--delimiter", default=",")
    p_rec.add_argument("--tsv", action="store_true")
    p_rec.add_argument("--ignore-column-order", action="store_true")
    p_rec.add_argument("--output", "-o", type=Path, default=None)
    p_rec.set_defaults(func=cmd_reconcile)

    return parser


def main(argv: list[str] | None = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)
    try:
        return args.func(args)
    except (OSError, ValueError, sqlite3.Error, RuntimeError, csv.Error) as exc:
        parser.exit(2, f"{args.command} failed: {exc}\n")


if __name__ == "__main__":
    raise SystemExit(main())
