"""Small reproducible descriptive pipeline for explicitly mapped data."""
import argparse
import csv
import hashlib
import json
import math
from pathlib import Path
import shutil
import sqlite3
import statistics
import sys
from tempfile import TemporaryDirectory


def digest(path):
    with path.open("rb") as handle:
        hasher = hashlib.sha256()
        for chunk in iter(lambda: handle.read(65536), b""):
            hasher.update(chunk)
    return hasher.hexdigest()


def write_json(path, result):
    path.write_text(json.dumps(result, ensure_ascii=False, indent=2, allow_nan=False) + "\n",
                    encoding="utf-8")


def profile(args):
    destination = args.output
    if destination.exists() or destination.is_symlink():
        raise ValueError(f"Use a new output directory: {destination}")
    destination.parent.mkdir(parents=True, exist_ok=True)
    with TemporaryDirectory(prefix=".table-audit-", dir=destination.parent) as scratch:
        args.output = Path(scratch) / "result"
        args.output.mkdir()
        message = build_profile(args)
        if destination.exists() or destination.is_symlink():
            raise ValueError(f"Output directory appeared during analysis: {destination}")
        args.output.rename(destination)
    print(message)


def build_profile(args):
    data_path = args.input
    raw = args.output / ("input" + data_path.suffix)
    if raw.is_symlink() or raw.resolve() == data_path.resolve():
        raise ValueError("Unsafe snapshot target")
    shutil.copyfile(data_path, raw)
    groups = {}
    events = []
    clean = []
    with raw.open(encoding=args.encoding, newline="") as handle:
        reader = csv.reader(handle, delimiter="\t" if args.tsv else ",", strict=True)
        headers = next(reader, [])
        required = {args.value}
        if args.group:
            required.add(args.group)
        if len(set(headers)) != len(headers) or not required.issubset(headers):
            raise ValueError(f"Missing required columns or duplicate headers: {headers}")
        for index, row in enumerate(reader, 2):
            if len(row) != len(headers):
                raise ValueError(f"Record {index} has {len(row)} fields, expected {len(headers)}")
            fields = dict(zip(headers, row))
            group = fields[args.group] if args.group else "All"
            observed = fields[args.value]
            group_key = None if group.strip() in args.missing else group
            info = groups.setdefault(group_key, {"total": 0, "valid": [], "missing": 0, "invalid": 0})
            info["total"] += 1
            if group_key is None:
                events.append({"record": index, "field": args.group, "raw": group, "status": "missing_group"})
            value = None
            if observed.strip() in args.missing:
                state = "missing"
            else:
                try:
                    value = float(observed)
                except ValueError:
                    value = None
                state = "valid" if value is not None and math.isfinite(value) else "invalid"
            if state == "valid":
                info["valid"].append(value)
            else:
                info[state] += 1
                events.append({"record": index, "field": args.value, "raw": observed, "status": state})
            clean.append((index, group, observed, value if state == "valid" else "", state))
    with (args.output / "clean.csv").open("w", encoding="utf-8", newline="") as handle:
        writer = csv.writer(handle)
        writer.writerow(["source_record", "group", "raw_value", "numeric_value", "status"])
        writer.writerows(clean)
    (args.output / "events.jsonl").write_text(
        "".join(json.dumps(event, ensure_ascii=False) + "\n" for event in events), encoding="utf-8")
    summary = []
    for group, info in groups.items():
        values = info["valid"]
        summary.append({"group": group, "n_total": info["total"], "n_valid": len(values),
                        "n_missing": info["missing"], "n_invalid": info["invalid"],
                        "mean": statistics.mean(values) if values else None,
                        "sample_sd": statistics.stdev(values) if len(values) > 1 else None,
                        "median": statistics.median(values) if values else None})
    if not all(r["n_total"] == r["n_valid"] + r["n_missing"] + r["n_invalid"] for r in summary):
        raise RuntimeError("Denominator reconciliation failed")
    output = {"status": "completed" if any(row["n_valid"] for row in summary) else "no_valid_observations",
              "input": {"snapshot": raw.name, "sha256": digest(raw), "records": len(clean)},
              "versions": {"python": sys.version.split()[0]}, "field": args.value, "unit": args.unit,
              "rules": {"group_field": args.group, "strip_missing_token_whitespace": True,
                        "missing_tokens": sorted(set(args.missing)), "invalid": "non-finite or unparseable",
                        "deduplication": "none", "imputation": "none", "encoding": args.encoding,
                        "delimiter": "tab" if args.tsv else "comma"},
              "summary": summary}
    write_json(args.output / "summary.json", output)
    lines = [f"# {args.value} ({args.unit})", "", f"Records: {len(clean)}",
             "", "No imputation or deduplication. SD uses n−1.",
             "", "Group / total / valid / missing / invalid / mean / sample SD"]
    for row in summary:
        lines.append("- " + " / ".join(str(row[k]) if row[k] is not None else "NA"
                                    for k in ("group", "n_total", "n_valid", "n_missing", "n_invalid", "mean", "sample_sd")))
    (args.output / "report.md").write_text("\n".join(lines) + "\n", encoding="utf-8")
    if args.plot and output["status"] == "completed":
        import matplotlib
        matplotlib.use("Agg")
        import matplotlib.pyplot as plt

        fig, ax = plt.subplots(figsize=(max(5, len(groups) * 1.3), 4), layout="constrained")
        labels = []
        for idx, (group, info) in enumerate(groups.items()):
            values = info["valid"]
            # A deterministic display-only jitter exposes overplotting without changing y.
            ax.scatter([idx + ((i % 17) - 8) * .014 for i in range(len(values))],
                       values, alpha=.45, s=16, color="#164c72", linewidths=0)
            labels.append(f"{group if group is not None else '<missing group>'}\n(n={len(values)})")
        ax.set_xticks(range(len(groups)), labels)
        ax.set_ylabel(f"{args.value} ({args.unit})")
        ax.set_xlabel(f"{args.group or 'Group'} · valid observed values")
        ax.spines[["top", "right"]].set_visible(False)
        fig.savefig(args.output / "distribution.svg")
        fig.savefig(args.output / "distribution.png", dpi=300)
        plt.close(fig)
        output["versions"]["matplotlib"] = matplotlib.__version__
        write_json(args.output / "summary.json", output)
    return f"{output['status']}: {len(clean)} records, {len(summary)} groups, {len(events)} events"


def query(args):
    source = args.database.resolve(strict=True)
    if args.output.resolve() in (source, args.query.resolve()):
        raise ValueError("Output must differ from the database and SQL input")
    wal = Path(str(source) + "-wal")
    tracked = [source] + ([wal] if wal.is_file() else [])
    before = {p.name: digest(p) for p in tracked}
    sql = args.query.read_text(encoding="utf-8")
    connection = sqlite3.connect(source.as_uri() + "?mode=ro", uri=True)
    try:
        connection.execute("PRAGMA query_only=ON")
        cursor = connection.execute(sql)
        if cursor.description is None:
            raise ValueError("Provide a single read-only SQL statement returning records")
        columns = [item[0] for item in cursor.description]
        rows = cursor.fetchall()
    finally:
        connection.close()
    if before != {p.name: digest(p) for p in tracked} or wal.is_file() != (wal in tracked):
        raise RuntimeError("Source changed or journal changed during query")
    for row_number, row in enumerate(rows, 1):
        for column_number, value in enumerate(row, 1):
            if isinstance(value, bytes):
                name = columns[column_number - 1]
                raise ValueError(
                    f"SQLite BLOB at result row {row_number}, column {column_number} ({name!r}); "
                    "use CASE WHEN column IS NULL THEN NULL ELSE hex(column) END "
                    "with an explicit alias for a lossless text representation"
                )
    write_json(args.output, {"status": "completed", "source_sha256": before, "sqlite_version": sqlite3.sqlite_version,
                            "sql": sql, "columns": columns, "n_rows": len(rows), "rows": rows})
    print(f"completed: {len(rows)} query rows")


def main():
    cli = argparse.ArgumentParser(description=__doc__)
    commands = cli.add_subparsers(dest="command", required=True)
    tab = commands.add_parser("profile")
    tab.add_argument("input", type=Path)
    tab.add_argument("output", type=Path)
    tab.add_argument("--value", required=True)
    tab.add_argument("--group")
    tab.add_argument("--unit", default="unspecified")
    tab.add_argument("--missing", action="append", default=[""])
    tab.add_argument("--encoding", default="utf-8-sig")
    tab.add_argument("--tsv", action="store_true")
    tab.add_argument("--plot", action="store_true")
    tab.set_defaults(run=profile)
    sql = commands.add_parser("sql")
    sql.add_argument("database", type=Path)
    sql.add_argument("query", type=Path)
    sql.add_argument("output", type=Path)
    sql.set_defaults(run=query)
    args = cli.parse_args()
    try:
        args.run(args)
    except (OSError, ValueError, sqlite3.Error, RuntimeError, ImportError, csv.Error) as error:
        cli.exit(2, f"{args.command} failed: {error}\n")


if __name__ == "__main__":
    main()
