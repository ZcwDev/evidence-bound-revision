"""Screen normalized measurements against contemporaneous matched controls."""
import argparse
import csv
import json
import math
from collections import defaultdict
from pathlib import Path
from statistics import median


def load_rows(path):
    records = []
    with path.open(newline="", encoding="utf-8") as source:
        reader = csv.DictReader(source)
        required = {"cohort", "metric", "unit", "id", "role", "value"}
        if not required.issubset(reader.fieldnames or []):
            raise ValueError(f"Required CSV columns: {', '.join(sorted(required))}")
        identities = set()
        for row in reader:
            row["source_line"] = reader.line_num
            if row["role"] not in {"control", "candidate"}:
                raise ValueError(f"Invalid role at record end line {reader.line_num}")
            if any(not row[key] for key in required - {"value"}):
                raise ValueError(f"Empty identifier at record end line {reader.line_num}")
            try:
                value = float(row["value"])
            except (TypeError, ValueError):
                value = math.nan
            row["numeric"] = value if math.isfinite(value) else None
            identity = tuple(row[key] for key in ("cohort", "metric", "unit", "id"))
            if identity in identities:
                raise ValueError(f"Duplicate independent unit {identity} at record end line {reader.line_num}")
            identities.add(identity)
            records.append(row)
    if not records:
        raise ValueError("No measurements")
    return records


def screen(rows, threshold, minimum_controls):
    grouped = defaultdict(list)
    for row in rows:
        grouped[tuple(row[key] for key in ("cohort", "metric", "unit"))].append(row)
    outcomes = []
    invalid = []
    for key, observations in sorted(grouped.items()):
        valid_controls = [r for r in observations if r["role"] == "control" and r["numeric"] is not None]
        control_values = [r["numeric"] for r in valid_controls]
        baseline = median(control_values) if control_values else None
        mad = median(abs(x - baseline) for x in control_values) if control_values else None
        scale = 1.4826 * mad if mad is not None else None
        for row in observations:
            value = row["numeric"]
            if value is None:
                invalid.append({"id": row["id"], "source_line": row["source_line"], "original": row["value"]})
            if row["role"] != "candidate":
                continue
            departure = value - baseline if value is not None and baseline is not None else None
            if value is None:
                status, score = "invalid_measurement", None
            elif len(control_values) < minimum_controls:
                status, score = "insufficient_controls", None
            elif not scale:
                status, score = "zero_control_mad", None
            else:
                score = departure / scale
                status = "flagged" if abs(score) >= threshold else "within_screen"
            outcomes.append({
                "cohort": key[0], "metric": key[1], "unit": key[2], "id": row["id"],
                "record_end_line": row["source_line"], "value": value,
                "control_lines": [r["source_line"] for r in valid_controls],
                "control_n": len(control_values), "control_median": baseline, "control_mad": mad,
                "signed_departure": departure, "robust_score": score, "status": status,
            })
    return {"threshold_absolute_robust_score": threshold, "minimum_controls": minimum_controls,
            "invalid_records": invalid, "results": outcomes}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("source", type=Path)
    parser.add_argument("output", type=Path)
    parser.add_argument("--threshold", type=float, required=True)
    parser.add_argument("--minimum-controls", type=int, default=5)
    args = parser.parse_args()
    if not math.isfinite(args.threshold) or args.threshold <= 0 or args.minimum_controls < 3:
        parser.error("threshold must be positive and finite; at least three controls are required")
    try:
        report = screen(load_rows(args.source), args.threshold, args.minimum_controls)
    except ValueError as exc:
        parser.error(str(exc))
    report["normalized_source"] = str(args.source)
    args.output.write_text(json.dumps(report, indent=2, allow_nan=False) + "\n", encoding="utf-8")


if __name__ == "__main__":
    main()
