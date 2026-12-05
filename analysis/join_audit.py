"""Check declared CSV key cardinality before merging scientific tables."""

import argparse
import csv
from hashlib import sha256
from io import StringIO
import json
from pathlib import Path


def key_index(path, columns, missing_tokens):
    original = path.read_bytes()
    reader = csv.reader(StringIO(original.decode("utf-8-sig"), newline=""), strict=True)
    header = next(reader, [])
    if len(set(header)) != len(header) or not set(columns).issubset(header):
        raise ValueError(f"{path.name}: duplicate header or requested key column absent")
    offsets = [header.index(column) for column in columns]
    keys, missing = {}, []
    records = 0
    while True:
        source_line = reader.line_num + 1
        row = next(reader, None)
        if row is None:
            break
        if len(row) != len(header):
            raise ValueError(f"{path.name}:{source_line}: {len(row)} fields, expected {len(header)}")
        records += 1
        key = tuple(row[offset] for offset in offsets)
        if any(value in missing_tokens for value in key):
            missing.append({"key": key, "start_line": source_line})
        else:
            keys.setdefault(key, []).append(source_line)
    return keys, {"source": path.name, "sha256": sha256(original).hexdigest(),
                  "columns": columns, "rows": records, "missing": missing}


def evidence(keys, include):
    return [{"key": key, "start_lines": lines}
            for key, lines in keys.items() if include(key, lines)]


def audit_join(args):
    left_columns, right_columns = map(list, zip(*args.key))
    if len(left_columns) != len(set(left_columns)) or len(right_columns) != len(set(right_columns)):
        raise ValueError("Each side of the ordered key mapping must use distinct columns")
    missing_tokens = {""}.union(args.missing)
    left, left_info = key_index(args.left, left_columns, missing_tokens)
    right, right_info = key_index(args.right, right_columns, missing_tokens)
    left_duplicates = evidence(left, lambda _, lines: len(lines) > 1)
    right_duplicates = evidence(right, lambda _, lines: len(lines) > 1)
    left_unmatched = evidence(left, lambda key, _: key not in right)
    right_unmatched = evidence(right, lambda key, _: key not in left)
    inner_rows = sum(len(lines) * len(right.get(key, ())) for key, lines in left.items())
    unmatched_left_rows = sum(len(item["start_lines"]) for item in left_unmatched)
    unmatched_right_rows = sum(len(item["start_lines"]) for item in right_unmatched)
    left_rows_if_joined = inner_rows + unmatched_left_rows + len(left_info["missing"])
    violations = []
    if args.relationship in ("one-to-one", "one-to-many") and left_duplicates:
        violations.append("left_nonmissing_keys_not_unique")
    if args.relationship in ("one-to-one", "many-to-one") and right_duplicates:
        violations.append("right_nonmissing_keys_not_unique")
    if args.require_full_left_match and (left_unmatched or left_info["missing"]):
        violations.append("left_rows_without_matching_key")
    return {
        "status": "violations" if violations else "checked",
        "scope": "Declared join rules and projected row counts. No merge, deduplication, or normalization performed.",
        "relationship": args.relationship,
        "require_full_left_match": args.require_full_left_match,
        "missing_tokens": sorted(missing_tokens),
        "left": left_info,
        "right": right_info,
        "duplicate_nonmissing_keys": {"left": left_duplicates, "right": right_duplicates},
        "unmatched_nonmissing_keys": {"left": left_unmatched, "right": right_unmatched},
        "counts": {
            "left_missing_rows": len(left_info["missing"]), "right_missing_rows": len(right_info["missing"]),
            "left_unmatched_nonmissing_rows": unmatched_left_rows, "right_unmatched_nonmissing_rows": unmatched_right_rows,
            "inner_rows_if_joined": inner_rows, "left_rows_if_joined": left_rows_if_joined,
            "left_expansion_rows": left_rows_if_joined - left_info["rows"],
        },
        "violations": violations,
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("left", type=Path)
    parser.add_argument("right", type=Path)
    parser.add_argument("report", type=Path)
    parser.add_argument("--key", nargs=2, action="append", metavar=("LEFT_COLUMN", "RIGHT_COLUMN"), required=True)
    parser.add_argument("--relationship", choices=("one-to-one", "many-to-one", "one-to-many", "many-to-many"), required=True)
    parser.add_argument("--missing", action="append", default=[])
    parser.add_argument("--require-full-left-match", action="store_true")
    args = parser.parse_args()
    try:
        report = audit_join(args)
        payload = json.dumps(report, ensure_ascii=False, indent=2, allow_nan=False) + "\n"
        with args.report.open("x", encoding="utf-8") as handle:
            handle.write(payload)
    except (OSError, ValueError, csv.Error) as exc:
        parser.exit(2, f"join audit failed: {exc}\n")
    print(f"{report['status']}: projected left join has {report['counts']['left_rows_if_joined']} rows")
    return 1 if report["violations"] else 0


if __name__ == "__main__":
    raise SystemExit(main())
