#!/usr/bin/env python3
"""Bootstrap a case run: read the case contract, create honest partial output.

Reads  <input>/case.json and <input>/task.md (or case.md), then writes
<output>/result.json with case_id, every output_contract field, status=partial,
and empty evidence slots that later steps fill from real operations.

Usage:
  python3 run_case.py init [--input /input] [--work /app/work] [--output /app/output]
  python3 run_case.py brief
"""
import argparse
import json
import os
import sys

META = ("case_id", "status", "sources", "uncertainty", "change_records",
        "limits", "oplog", "notes")


def read_json(path):
    with open(path, encoding="utf-8") as fh:
        return json.load(fh)


def find_case(input_dir):
    for name in ("case.json", "input.json"):
        path = os.path.join(input_dir, name)
        if os.path.exists(path):
            return path
    return None


def find_task(input_dir):
    for name in ("task.md", "case.md", "README.md"):
        path = os.path.join(input_dir, name)
        if os.path.exists(path):
            return path
    return None


def contract_fields(case):
    contract = case.get("output_contract") or case.get("outputContract") or {}
    names = []
    if isinstance(contract, dict):
        names = list(contract.keys())
    elif isinstance(contract, list):
        for item in contract:
            if isinstance(item, str):
                names.append(item)
            elif isinstance(item, dict):
                name = item.get("name") or item.get("field") or item.get("key") or item.get("id")
                if name:
                    names.append(name)
    return names, contract


def seed_evidence(case):
    """Carry through plain-string OR list evidence the case itself supplies.

    Platform contracts sometimes ship ``sources`` / ``uncertainties`` as plain
    strings. Keep whatever shape the case used instead of dropping it.
    """
    seeded = {}
    if isinstance(case.get("sources"), (str, list, dict)):
        seeded["sources"] = case["sources"]
    for key in ("uncertainty", "uncertainties"):
        if isinstance(case.get(key), (str, list, dict)):
            seeded["uncertainty"] = case[key]
            break
    return seeded


def case_id_of(case):
    for key in ("case_id", "caseId", "id"):
        if case.get(key):
            return str(case[key])
    meta = case.get("meta") or {}
    return str(meta.get("case_id") or meta.get("id") or "unknown")


def detect_readonly(case):
    """Case-level read-only policy: explicit keys or a policy string."""
    candidates = []
    for key in ("readonly", "read_only", "readOnly", "policy", "policies"):
        if key in case:
            candidates.append(case[key])
    meta = case.get("meta") or {}
    for key in ("readonly", "policy"):
        if key in meta:
            candidates.append(meta[key])
    for value in candidates:
        if isinstance(value, bool):
            if value:
                return True
            continue
        if isinstance(value, dict):
            if any(value.get(k) is True for k in ("readonly", "read_only", "readOnly")):
                return True
        text = json.dumps(value, ensure_ascii=False).lower() if not isinstance(value, str) else value.lower()
        if "read-only" in text or "readonly" in text:
            return True
    return False


def guess_materials(input_dir):
    out = []
    for root, _dirs, files in os.walk(input_dir):
        for name in files:
            path = os.path.join(root, name)
            out.append({"path": path, "bytes": os.path.getsize(path)})
    return sorted(out, key=lambda x: x["path"])


def init(args):
    os.makedirs(args.work, exist_ok=True)
    os.makedirs(args.output, exist_ok=True)
    case_path = args.case or find_case(args.input)
    task_path = find_task(args.input)
    if not case_path:
        sys.stderr.write("case.json not found under %s\n" % args.input)
        return 2
    try:
        case = read_json(case_path)
    except (ValueError, OSError) as exc:
        sys.stderr.write("case.json unreadable: %s\n" % exc)
        return 2
    names, contract = contract_fields(case)
    result = {"case_id": case_id_of(case)}
    for name in names:
        result[name] = None
    readonly = detect_readonly(case)
    flag = os.path.join(args.work, "readonly.flag")
    if readonly:
        with open(flag, "w", encoding="utf-8") as fh:
            json.dump({"policy": "readonly", "source": case_path}, fh, ensure_ascii=False)
    elif os.path.exists(flag):
        os.remove(flag)
    result.update({
        "status": "partial",
        "sources": [],
        "uncertainty": ["No operation executed yet; output fields are unfilled."],
        "change_records": [],
        "limits": "Bootstrap only. Fill fields after verified library operations.",
        "oplog": os.path.join(args.work, "oplog.jsonl"),
    })
    result.update(seed_evidence(case))
    out_path = os.path.join(args.output, "result.json")
    with open(out_path, "w", encoding="utf-8") as fh:
        json.dump(result, fh, ensure_ascii=False, indent=2, sort_keys=True)
    brief = {
        "case_id": result["case_id"],
        "contract_fields": names,
        "contract_raw": contract,
        "case_path": os.path.abspath(case_path),
        "input_dir": os.path.abspath(args.input),
        "task_path": task_path,
        "materials": guess_materials(args.input),
        "work": args.work,
        "output": out_path,
        "keys_present": sorted(case.keys()),
        "readonly_policy": readonly,
    }
    with open(os.path.join(args.work, "case_brief.json"), "w", encoding="utf-8") as fh:
        json.dump(brief, fh, ensure_ascii=False, indent=2)
    print(json.dumps(brief, ensure_ascii=False, indent=2))
    return 0


def brief(args):
    path = os.path.join(args.work, "case_brief.json")
    if not os.path.exists(path):
        sys.stderr.write("no case_brief.json; run init first\n")
        return 2
    print(open(path, encoding="utf-8").read())
    return 0


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("cmd", choices=["init", "brief"])
    ap.add_argument("--input", default="/input")
    ap.add_argument("--work", default="/app/work")
    ap.add_argument("--output", default="/app/output")
    ap.add_argument("--case")
    args = ap.parse_args()
    return init(args) if args.cmd == "init" else brief(args)


if __name__ == "__main__":
    sys.exit(main())
