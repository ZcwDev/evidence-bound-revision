#!/usr/bin/env python3
"""Check a LaTeX delivery result.json against its output contract and source_map.

Usage:
    python3 check_result.py result.json [review-signoff.md]

Exit 0 when the result is parseable and source_map entries are structurally
complete (and, when a sign-off is provided, line/quote pairs match). This is a
mechanical check; it does not judge scientific correctness.
"""
import json
import sys
from pathlib import Path

REQUIRED_CONTRACT = ("case_id", "status", "files", "changes", "scope")
REQUIRED_MAP = ("value", "source_file", "line", "quote", "derivation")


def main():
    if len(sys.argv) not in (2, 3):
        print(__doc__.strip())
        return 2
    result_path = Path(sys.argv[1])
    signoff_path = Path(sys.argv[2]) if len(sys.argv) == 3 else None
    issues = []
    try:
        data = json.loads(result_path.read_text(encoding="utf-8"))
    except Exception as exc:
        print(json.dumps({"status": "fail", "issues": [f"invalid JSON: {exc}"]}, ensure_ascii=False))
        return 1
    if not isinstance(data, dict):
        issues.append("result.json root must be an object")
        data = {}
    for key in REQUIRED_CONTRACT:
        if key not in data:
            issues.append(f"missing contract field: {key}")
    maps = data.get("source_map")
    if not isinstance(maps, list) or not maps:
        issues.append("source_map must be a non-empty array for changed numeric values")
        maps = []
    lines = []
    if signoff_path:
        try:
            lines = signoff_path.read_text(encoding="utf-8").splitlines()
        except Exception as exc:
            issues.append(f"cannot read sign-off: {exc}")
    for i, entry in enumerate(maps):
        if not isinstance(entry, dict):
            issues.append(f"source_map[{i}] must be an object")
            continue
        missing = [k for k in REQUIRED_MAP if not entry.get(k)]
        if missing:
            issues.append(f"source_map[{i}] missing/empty: {', '.join(missing)}")
        try:
            line = int(entry.get("line"))
        except Exception:
            issues.append(f"source_map[{i}].line is not an integer")
            continue
        if lines:
            if not 1 <= line <= len(lines):
                issues.append(f"source_map[{i}].line {line} out of range 1..{len(lines)}")
            else:
                quote = str(entry.get("quote", "")).strip()
                if quote not in lines[line - 1]:
                    issues.append(f"source_map[{i}].quote not a verbatim substring of line {line}")
    out = {
        "status": "pass" if not issues else "fail",
        "result": str(result_path),
        "signoff": str(signoff_path) if signoff_path else None,
        "source_map_entries": len(maps),
        "issues": issues,
    }
    print(json.dumps(out, ensure_ascii=False, indent=2))
    return 0 if not issues else 1


if __name__ == "__main__":
    raise SystemExit(main())
