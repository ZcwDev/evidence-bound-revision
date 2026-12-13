"""Save visible coverage evidence before the final report is ready."""

import argparse
from collections import defaultdict
import hashlib
import json
import os
from pathlib import Path
import tempfile

from coverage import audit
from scripts.search_audit import _is_degraded_item


def read_json(path):
    return json.loads(path.read_text(encoding="utf-8"))


def source_receipt(root, locator):
    if not isinstance(locator, str) or not locator.strip():
        raise ValueError("Each reference and request needs an original source_file")
    relative = Path(locator)
    if relative.is_absolute() or ".." in relative.parts:
        raise ValueError("source_file must be relative to the input root")
    source = root / relative
    if not source.resolve().is_relative_to(root) or source.is_symlink() or not source.is_file():
        raise ValueError(f"Missing or invalid original source: {locator}")
    digest = hashlib.sha256()
    with source.open("rb") as stream:
        for block in iter(lambda: stream.read(65536), b""):
            digest.update(block)
    return {"path": relative.as_posix(), "sha256": digest.hexdigest()}


def checkpoint(case, data, root):
    case_id = case.get("case_id")
    if not isinstance(case_id, str) or not case_id or case_id != data.get("case_id"):
        raise ValueError("Audit and original case IDs must agree")
    contract = case.get("output_contract", {})
    statuses = contract.get("status")
    if isinstance(statuses, list) and "partial" not in statuses:
        raise ValueError("The original contract does not allow partial status")

    for query in data["queries"]:
        status = query["status"]
        code = query.get("http_status", query.get("status_code"))
        rows = query.get("records")
        if rows is not None and not isinstance(rows, list):
            raise ValueError(f"Query {query['id']} records must be a list or null")
        if type(code) is int and code >= 400 and (rows or status == "complete"):
            raise ValueError(f"Query {query['id']} has inconsistent HTTP status and records")
        if status == "complete" and _is_degraded_item(query)[0]:
            raise ValueError(f"Query {query['id']} reports an error while marked complete")
        if rows and status not in {"complete", "partial"}:
            raise ValueError(f"Query {query['id']} has rows without a verified observation status")

    result = audit(data)
    observed = {row["query"]: row["seen_records"] for row in result["timeline"]}
    if not any(count is not None for count in observed.values()):
        raise ValueError("No saved query observations to preserve")
    receipts = {}

    def bind(item):
        locator = item.get("source_file")
        supporting = item.get("evidence_files", [])
        if not isinstance(supporting, list):
            raise ValueError("evidence_files must be a list of original source paths")
        for path in [locator, *supporting]:
            if not isinstance(path, str) or path not in receipts:
                proof = source_receipt(root, path)
                receipts[path] = proof

    for item in data["reference"] + data["queries"]:
        bind(item)

    matches = defaultdict(list)
    for row in result["records"]:
        if row["identity_status"] == "matched":
            match = row["matches"][0]
            located = {"reference_id": match["id"], "rank": row["rank"], "method": match["method"]}
            if "source_file" in row["record"]:
                bind(row["record"])
                located["source_file"] = row["record"]["source_file"]
            matches[row["query"]].append(located)
    query_log = []
    covered = set()
    for query in data["queries"]:
        query_id = query["id"]
        row = {key: value for key, value in query.items() if key != "records"}
        row["seen_records"] = observed[query_id]
        hits = {match["reference_id"] for match in matches[query_id]}
        row["match_evidence"] = matches[query_id] if row["seen_records"] is not None else None
        row["new_reference_hits"] = sorted(hits - covered) if row["seen_records"] is not None else None
        covered.update(hits)
        query_log.append(row)

    refs = {item["id"]: item for item in result["reference"]}
    misses = [
        {"id": row["id"], "source_file": refs[row["id"]]["source_file"],
         "explanation": "No verified match in observed baseline receipts; omission cause pending."}
        for row in result["per_reference"] if row["baseline_hit"] is False
    ]
    limitations = [
        "Checkpoint of saved observations; coverage is conditional on the frozen reference set and observed rows.",
        "Unobserved requests have null counts. Misses and potential identity conflicts still need source-level review.",
        "The case report, supporting artifacts and final verification are pending.",
    ]
    saved = {
        "case_id": case_id,
        "status": "partial",
        "sources": list(receipts.values()),
        "uncertainties": limitations,
        "limitations": limitations,
        "files": [],
        "reference_sha256": result["reference_sha256"],
        "reference": result["reference"],
        "denominator": result["baseline"]["denominator"],
        "query_log": query_log,
        "baseline": result["baseline"],
        "supplement": result["supplement"],
        "combined": result["combined"],
        "increment_vs_baseline": result["increment_vs_baseline"],
        "misses": misses,
        "per_reference": result["per_reference"],
        "incomplete_queries": result["incomplete_queries"],
        "potential_reference_duplicates": result["potential_reference_duplicates"],
    }
    if "identity_reviews" in result:
        saved["identity_reviews"] = result["identity_reviews"]
    required_fields = contract.get("required_fields", contract.get("fields", {}))
    required_files = contract.get("required_files", [contract.get("filename", "result.json")])
    saved["pending_required_fields"] = [key for key in required_fields if saved.get(key) is None]
    saved["pending_required_files"] = [name for name in required_files if name != "result.json"]
    return saved


def save_once(result, work, output):
    if not output.is_dir() or output.is_symlink():
        raise ValueError("Use the actual output directory")
    target = output / "result.json"
    bytes_to_save = (json.dumps(result, ensure_ascii=False, allow_nan=False, indent=2) + "\n").encode("utf-8")
    with tempfile.NamedTemporaryFile(dir=work) as temporary:
        temporary.write(bytes_to_save)
        temporary.flush()
        os.fchmod(temporary.fileno(), 0o644)
        os.fsync(temporary.fileno())
        os.link(temporary.name, target)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("case", type=Path, help="original input case.json")
    parser.add_argument("observations", type=Path, help="normalized audit input in the work directory")
    parser.add_argument("output", type=Path, help="output directory on the same filesystem as work")
    args = parser.parse_args()
    root = args.case.parent.resolve()
    work = args.observations.parent.resolve()
    output = args.output.resolve()
    if work.is_relative_to(root) or output.is_relative_to(root) or output == work:
        parser.error("Use separate work and delivery directories outside the original inputs")
    try:
        result = checkpoint(read_json(args.case), read_json(args.observations), root)
        save_once(result, work, args.output)
    except (OSError, ValueError, KeyError, TypeError) as exc:
        parser.exit(1, f"Checkpoint not written: {exc}\n")


if __name__ == "__main__":
    main()
