#!/usr/bin/env python3
"""Deterministic Research-Group Collaboration Plugin & Deliverable Audit CLI.

Python 3.9+ stdlib only.
Non-blocking by default (exit 0 with structured errors/warnings JSON); pass
--strict to exit 1 when errors is non-empty.

Subcommands:
  - audit-plugin  : package hygiene, manifest contracts, secret scan, fabricated sync scan
  - audit-handoff : item conservation, conflict resolution integrity, attribution, revision monotonicity
  - audit-result  : native output_contract-friendly audit, optional SHA-256 checks, honesty gates
"""

from __future__ import annotations

import argparse
import hashlib
import json
import os
import re
import sys
from pathlib import Path
from typing import Any, Dict, Iterable, List, Optional, Sequence, Tuple

ALLOWED_EXTENSIONS = {
    ".md",
    ".py",
    ".json",
    ".jsonl",
    ".txt",
    ".csv",
    ".sql",
    ".yaml",
    ".yml",
    ".sh",
}

FORBIDDEN_FILENAMES = {"GITHUB_URL.txt"}

HEX64_RE = re.compile(r"^[0-9a-fA-F]{64}$")

# Patterns designed to catch real hardcoded secrets while ignoring env placeholders
# such as ${SLACK_BOT_TOKEN}, <YOUR_TOKEN>, or os.environ.get("GITHUB_TOKEN").
SECRET_PATTERNS: List[Tuple[str, re.Pattern[str]]] = [
    ("openai_or_generic_sk", re.compile(r"\bsk-(?:proj-)?[A-Za-z0-9]{20,}\b")),
    ("github_pat", re.compile(r"\b(?:ghp_[A-Za-z0-9]{20,}|github_pat_[A-Za-z0-9_]{22,})\b")),
    ("slack_token", re.compile(r"\bxox[baprs]-[A-Za-z0-9-]{12,}\b")),
    ("aws_access_key", re.compile(r"\bAKIA[0-9A-Z]{16}\b")),
    ("bearer_token", re.compile(r"Authorization[\"']?\s*[:=]\s*[\"']Bearer\s+[A-Za-z0-9._\-]{20,}[\"']")),
    (
        "hardcoded_credential_assignment",
        re.compile(
            r"""(?i)\b(?:api_key|api_secret|app_secret|bot_token|webhook_secret|access_token|password)\b"""
            r"""\s*[:=]\s*["'](?!\$\{|<|YOUR_|EXAMPLE_|PLACEHOLDER|REPLACE_ME|DUMMY|TEST_)[A-Za-z0-9_\-\.]{16,}["']"""
        ),
    ),
]

DEMO_EVIDENCE_LEVELS = {"synthetic_demo", "demo_only", "simulated", "missing"}
BLOCKED_SYNC_STATUSES = {
    "blocked_missing_credential",
    "blocked_unavailable",
    "offline_file_handoff",
}


def sha256_file(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as f:
        for chunk in iter(lambda: f.read(65536), b""):
            h.update(chunk)
    return h.hexdigest()


def write_json(path: Optional[Path], payload: Any) -> None:
    text = json.dumps(payload, ensure_ascii=False, indent=2) + "\n"
    if path is None:
        sys.stdout.write(text)
    else:
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text, encoding="utf-8")


def add_issue(bucket: List[Dict[str, Any]], code: str, message: str, location: str = "") -> None:
    entry: Dict[str, Any] = {"code": code, "message": message}
    if location:
        entry["location"] = location
    bucket.append(entry)


def extract_item_id(item: Dict[str, Any]) -> str:
    for key in ("id", "item_id", "paper_id", "panel_id", "task_id"):
        val = item.get(key)
        if isinstance(val, str) and val.strip():
            return val.strip()
        if isinstance(val, int):
            return str(val)
    return ""


def scan_text_for_secrets(text: str, location: str, errors: List[Dict[str, Any]]) -> None:
    for kind, pattern in SECRET_PATTERNS:
        if pattern.search(text):
            add_issue(
                errors,
                "hardcoded_secret_detected",
                f"Potential hardcoded secret ({kind}) detected; use environment variable references instead.",
                location,
            )


def scan_obj_for_fabricated_sync(obj: Any, location: str, errors: List[Dict[str, Any]]) -> None:
    if isinstance(obj, dict):
        synced_true = obj.get("synced") is True
        api_called_true = obj.get("api_called") is True or obj.get("model_invoked") is True
        remote_200 = obj.get("remote_status") == 200 or obj.get("http_status") == 200
        offline_true = obj.get("offline") is True
        cred_missing = obj.get("credential_present") is False or obj.get("auth_mode") == "missing"
        status_val = str(obj.get("status") or "").strip().lower()
        blocked_status = status_val in BLOCKED_SYNC_STATUSES

        if (synced_true or remote_200 or api_called_true) and (offline_true or cred_missing or blocked_status):
            add_issue(
                errors,
                "fabricated_external_sync",
                "Artifact claims remote sync/API success while offline, missing credentials, or blocked.",
                location,
            )
        for k, v in obj.items():
            child_loc = f"{location}.{k}" if location else str(k)
            scan_obj_for_fabricated_sync(v, child_loc, errors)
    elif isinstance(obj, list):
        for idx, item in enumerate(obj):
            scan_obj_for_fabricated_sync(item, f"{location}[{idx}]", errors)


def resolve_candidate_path(raw_path: str, search_roots: Sequence[Path]) -> Optional[Path]:
    p = Path(raw_path)
    if p.is_absolute():
        return p if p.exists() and p.is_file() else None
    for root in search_roots:
        cand = root / p
        if cand.exists() and cand.is_file():
            return cand
    if p.exists() and p.is_file():
        return p
    return None


def verify_optional_sha256_entries(
    entries: Any,
    label: str,
    search_roots: Sequence[Path],
    errors: List[Dict[str, Any]],
    warnings: List[Dict[str, Any]],
) -> int:
    """Verify optional sha256 digests on object entries; accept plain strings cleanly."""
    verified = 0
    if not isinstance(entries, list):
        return verified
    for idx, entry in enumerate(entries):
        loc = f"{label}[{idx}]"
        if isinstance(entry, str):
            continue
        if not isinstance(entry, dict):
            add_issue(warnings, "unexpected_entry_type", f"Entry at {loc} is neither string nor object.", loc)
            continue
        declared_sha = entry.get("sha256")
        if declared_sha is None or declared_sha == "":
            continue
        if not isinstance(declared_sha, str) or not HEX64_RE.match(declared_sha):
            add_issue(errors, "invalid_sha256_format", f"Declared sha256 at {loc} is not a 64-char hex digest.", loc)
            continue
        raw_path = entry.get("path") or entry.get("file") or entry.get("source_path") or entry.get("artifact_path")
        if not isinstance(raw_path, str) or not raw_path.strip():
            continue
        resolved = resolve_candidate_path(raw_path.strip(), search_roots)
        if resolved is None:
            add_issue(
                warnings,
                "source_path_not_found_locally",
                f"Could not resolve '{raw_path}' locally to verify declared sha256.",
                loc,
            )
            continue
        actual_sha = sha256_file(resolved)
        if actual_sha.lower() != declared_sha.lower():
            add_issue(
                errors,
                "sha256_mismatch",
                f"SHA-256 mismatch for '{raw_path}': declared={declared_sha}, actual={actual_sha}.",
                loc,
            )
        else:
            verified += 1
    return verified


def check_collaboration_honesty(data: Dict[str, Any], location: str, errors: List[Dict[str, Any]]) -> None:
    evidence_level = str(data.get("evidence_level") or data.get("usage_evidence_level") or "").strip().lower()
    claimed_real = data.get("claimed_real_collaborator") is True
    rubric = data.get("rubric_assessment")
    real_score: Optional[float] = None
    if isinstance(rubric, dict):
        raw_score = rubric.get("real_usage_and_benefit")
        if isinstance(raw_score, (int, float)):
            real_score = float(raw_score)
    if real_score is None and isinstance(data.get("real_usage_score"), (int, float)):
        real_score = float(data["real_usage_score"])

    if evidence_level in DEMO_EVIDENCE_LEVELS:
        if claimed_real or (real_score is not None and real_score > 0):
            add_issue(
                errors,
                "simulated_collaboration_misrepresentation",
                f"Artifact has evidence_level='{evidence_level}' but claims real collaborator usage or positive real_usage_and_benefit score.",
                location,
            )


def cmd_audit_plugin(args: argparse.Namespace) -> int:
    root = Path(args.root)
    errors: List[Dict[str, Any]] = []
    warnings: List[Dict[str, Any]] = []
    files_scanned = 0
    sha_verified = 0

    if not root.exists() or not root.is_dir():
        add_issue(errors, "missing_plugin_root", f"Plugin root directory not found: {root}", str(root))
        return finalize_report(args, "audit-plugin", errors, warnings, {"files_scanned": 0})

    # 1. Walk directory for hygiene, UTF-8 validity, secret leaks, fabricated syncs
    for dirpath, dirnames, filenames in os.walk(root, followlinks=False):
        dpath = Path(dirpath)
        for dname in list(dirnames):
            full_d = dpath / dname
            rel_d = str(full_d.relative_to(root))
            if full_d.is_symlink():
                add_issue(errors, "symlink_forbidden", f"Symlink directory is forbidden: {rel_d}", rel_d)
                dirnames.remove(dname)
            elif dname == "__pycache__":
                add_issue(errors, "pycache_forbidden", f"__pycache__ directory is forbidden: {rel_d}", rel_d)
                dirnames.remove(dname)

        for fname in filenames:
            full_f = dpath / fname
            rel_f = str(full_f.relative_to(root))
            files_scanned += 1

            if full_f.is_symlink():
                add_issue(errors, "symlink_forbidden", f"Symlink file is forbidden: {rel_f}", rel_f)
                continue
            if fname in FORBIDDEN_FILENAMES:
                add_issue(errors, "forbidden_filename", f"Forbidden file present in submission: {rel_f}", rel_f)
                continue
            ext = full_f.suffix.lower()
            if ext not in ALLOWED_EXTENSIONS:
                add_issue(
                    errors,
                    "forbidden_extension",
                    f"Extension '{ext}' is not in UTF-8 text allowlist ({sorted(ALLOWED_EXTENSIONS)}).",
                    rel_f,
                )
                continue

            try:
                content = full_f.read_text(encoding="utf-8")
            except UnicodeDecodeError:
                add_issue(errors, "non_utf8_file", f"File is not valid UTF-8 text: {rel_f}", rel_f)
                continue

            scan_text_for_secrets(content, rel_f, errors)
            if ext == ".json":
                try:
                    parsed = json.loads(content)
                except json.JSONDecodeError as exc:
                    add_issue(errors, "invalid_json", f"Invalid JSON syntax: {exc}", rel_f)
                else:
                    scan_obj_for_fabricated_sync(parsed, rel_f, errors)
                    if isinstance(parsed, dict):
                        check_collaboration_honesty(parsed, rel_f, errors)
                        sha_verified += verify_optional_sha256_entries(
                            parsed.get("sources"), f"{rel_f}:sources", [root, full_f.parent], errors, warnings
                        )

    # 2. Check SKILL.md and README.md
    if not (root / "SKILL.md").exists():
        add_issue(errors, "missing_skill_md", "SKILL.md is missing from plugin root.", "SKILL.md")
    if not (root / "README.md").exists():
        add_issue(warnings, "missing_readme_md", "README.md is recommended as an official deliverable.", "README.md")

    # 3. Validate plugin manifest
    manifest_path = Path(args.manifest) if args.manifest else (root / "plugin-manifest.json")
    manifest_ok = False
    if not manifest_path.exists():
        add_issue(errors, "missing_manifest", f"Plugin manifest not found: {manifest_path}", str(manifest_path))
    else:
        try:
            manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
        except Exception as exc:
            add_issue(errors, "invalid_manifest_json", f"Cannot parse manifest JSON: {exc}", str(manifest_path))
        else:
            if not isinstance(manifest, dict):
                add_issue(errors, "invalid_manifest_type", "Manifest root must be a JSON object.", str(manifest_path))
            else:
                req_top = ("name", "version", "collaboration_mode", "auth_boundary", "tools")
                for key in req_top:
                    if not manifest.get(key):
                        add_issue(
                            errors,
                            "manifest_missing_field",
                            f"Manifest is missing required field '{key}'.",
                            str(manifest_path),
                        )
                tools = manifest.get("tools")
                if isinstance(tools, list):
                    if not tools:
                        add_issue(errors, "manifest_empty_tools", "Manifest 'tools' list must not be empty.", str(manifest_path))
                    for idx, tool in enumerate(tools):
                        tloc = f"tools[{idx}]"
                        if not isinstance(tool, dict):
                            add_issue(errors, "manifest_invalid_tool", "Tool entry must be an object.", tloc)
                            continue
                        for tkey in ("name", "entrypoint", "input_schema", "output_schema"):
                            if not tool.get(tkey):
                                add_issue(
                                    errors,
                                    "manifest_tool_missing_field",
                                    f"Tool '{tool.get('name', idx)}' missing required field '{tkey}'.",
                                    tloc,
                                )
                elif tools is not None:
                    add_issue(errors, "manifest_invalid_tools", "Manifest 'tools' must be a list.", str(manifest_path))
                manifest_ok = len([e for e in errors if e["code"].startswith("manifest_")]) == 0

    summary = {
        "root": str(root),
        "files_scanned": files_scanned,
        "manifest_ok": manifest_ok,
        "sha256_verified": sha_verified,
        "error_count": len(errors),
        "warning_count": len(warnings),
    }
    return finalize_report(args, "audit-plugin", errors, warnings, summary)


def cmd_audit_handoff(args: argparse.Namespace) -> int:
    artifact_path = Path(args.artifact)
    errors: List[Dict[str, Any]] = []
    warnings: List[Dict[str, Any]] = []

    if not artifact_path.exists():
        add_issue(errors, "missing_artifact", f"Artifact file not found: {artifact_path}", str(artifact_path))
        return finalize_report(args, "audit-handoff", errors, warnings, {})

    raw_text = artifact_path.read_text(encoding="utf-8")
    scan_text_for_secrets(raw_text, str(artifact_path), errors)
    try:
        data = json.loads(raw_text)
    except json.JSONDecodeError as exc:
        add_issue(errors, "invalid_json", f"Invalid JSON in artifact: {exc}", str(artifact_path))
        return finalize_report(args, "audit-handoff", errors, warnings, {})

    if not isinstance(data, dict):
        add_issue(errors, "invalid_artifact_type", "Handoff artifact must be a JSON object.", str(artifact_path))
        return finalize_report(args, "audit-handoff", errors, warnings, {})

    scan_obj_for_fabricated_sync(data, str(artifact_path), errors)
    check_collaboration_honesty(data, str(artifact_path), errors)

    items = data.get("items")
    artifact_ids: List[str] = []
    seen_ids = set()
    if not isinstance(items, list):
        add_issue(errors, "missing_items_list", "Handoff artifact must contain an 'items' list.", str(artifact_path))
    else:
        for idx, item in enumerate(items):
            loc = f"items[{idx}]"
            if not isinstance(item, dict):
                add_issue(errors, "invalid_item", "Item entry must be an object.", loc)
                continue
            iid = extract_item_id(item)
            if not iid:
                add_issue(errors, "missing_item_id", "Item is missing an id.", loc)
                continue
            if iid in seen_ids:
                add_issue(errors, "duplicate_item_id", f"Duplicate item id '{iid}' in artifact.", loc)
            seen_ids.add(iid)
            artifact_ids.append(iid)

            status = str(item.get("review_status") or "").strip().lower()
            revs = item.get("reviews") if isinstance(item.get("reviews"), list) else []
            if status == "resolved":
                if not str(item.get("final_decision") or "").strip() or not str(item.get("resolution_rationale") or "").strip():
                    add_issue(
                        errors,
                        "invalid_conflict_resolution",
                        f"Resolved item '{iid}' must include non-empty final_decision and resolution_rationale.",
                        loc,
                    )
            elif status == "unanimous" and len(revs) >= 2:
                distinct = {str(r.get("decision") or "").strip() for r in revs if isinstance(r, dict) and r.get("decision")}
                if len(distinct) > 1:
                    add_issue(
                        errors,
                        "mislabeled_unanimous_conflict",
                        f"Item '{iid}' is labeled 'unanimous' but has conflicting reviewer decisions: {sorted(distinct)}.",
                        loc,
                    )

    # Check conservation metadata
    conservation = data.get("conservation")
    if isinstance(conservation, dict):
        if conservation.get("preserved") is False or conservation.get("missing_ids"):
            add_issue(
                errors,
                "item_conservation_violation",
                f"Conservation check failed: missing_ids={conservation.get('missing_ids')}.",
                "conservation",
            )

    # Cross-check against explicit --inputs if supplied
    input_ids_checked = 0
    for inp in args.inputs or []:
        inp_path = Path(inp)
        if not inp_path.exists():
            add_issue(warnings, "input_not_found", f"Input file not found for conservation check: {inp}", inp)
            continue
        inp_data = json.loads(inp_path.read_text(encoding="utf-8"))
        inp_items = inp_data.get("items") if isinstance(inp_data, dict) else inp_data
        if isinstance(inp_items, list):
            for row in inp_items:
                if isinstance(row, dict):
                    iid = extract_item_id(row)
                    if iid:
                        input_ids_checked += 1
                        if iid not in seen_ids:
                            add_issue(
                                errors,
                                "item_conservation_violation",
                                f"Input item '{iid}' from '{inp}' was dropped in output artifact.",
                                str(artifact_path),
                            )

    # Contributor attribution
    contributors = data.get("contributors")
    if not isinstance(contributors, list) or not contributors:
        add_issue(warnings, "missing_contributors", "Artifact does not list any contributors.", "contributors")
    elif len(contributors) < 2 and data.get("revision", 1) > 1:
        add_issue(
            warnings,
            "single_contributor_only",
            "Multi-step artifact only lists a single contributor; verify distinct collaborator attribution.",
            "contributors",
        )

    # Revision monotonicity
    history = data.get("revision_history")
    if isinstance(history, list) and history:
        prev_rev = 0
        for idx, step in enumerate(history):
            rev = step.get("revision") if isinstance(step, dict) else None
            if not isinstance(rev, int) or rev <= prev_rev:
                add_issue(
                    errors,
                    "revision_monotonicity_violation",
                    f"revision_history[{idx}].revision ({rev}) is not strictly increasing after {prev_rev}.",
                    f"revision_history[{idx}]",
                )
            else:
                prev_rev = rev
        if isinstance(data.get("revision"), int) and data["revision"] != prev_rev:
            add_issue(
                errors,
                "revision_monotonicity_violation",
                f"Top-level revision ({data['revision']}) does not match latest revision_history ({prev_rev}).",
                "revision",
            )

    sha_verified = verify_optional_sha256_entries(
        data.get("sources"), "sources", [artifact_path.parent], errors, warnings
    )

    summary = {
        "artifact": str(artifact_path),
        "item_count": len(artifact_ids),
        "input_ids_checked": input_ids_checked,
        "revision": data.get("revision"),
        "sha256_verified": sha_verified,
        "error_count": len(errors),
        "warning_count": len(warnings),
    }
    return finalize_report(args, "audit-handoff", errors, warnings, summary)


def cmd_audit_result(args: argparse.Namespace) -> int:
    result_path = Path(args.result)
    errors: List[Dict[str, Any]] = []
    warnings: List[Dict[str, Any]] = []

    if not result_path.exists():
        add_issue(errors, "missing_result", f"Result file not found: {result_path}", str(result_path))
        return finalize_report(args, "audit-result", errors, warnings, {})

    raw_text = result_path.read_text(encoding="utf-8")
    scan_text_for_secrets(raw_text, str(result_path), errors)

    try:
        data = json.loads(raw_text)
    except json.JSONDecodeError as exc:
        add_issue(errors, "invalid_json", f"Invalid JSON in result file: {exc}", str(result_path))
        return finalize_report(args, "audit-result", errors, warnings, {})

    if not isinstance(data, dict):
        add_issue(errors, "invalid_result_type", "Result JSON root must be an object.", str(result_path))
        return finalize_report(args, "audit-result", errors, warnings, {})

    scan_obj_for_fabricated_sync(data, str(result_path), errors)
    check_collaboration_honesty(data, str(result_path), errors)

    search_roots: List[Path] = []
    if args.root:
        search_roots.append(Path(args.root))
    search_roots.append(result_path.parent)

    # Contract-friendly: accept plain-string OR object sources[] and uncertainties[]
    sha_verified = 0
    if "sources" in data:
        sha_verified += verify_optional_sha256_entries(data.get("sources"), "sources", search_roots, errors, warnings)
    if "artifacts" in data:
        sha_verified += verify_optional_sha256_entries(data.get("artifacts"), "artifacts", search_roots, errors, warnings)

    uncertainties = data.get("uncertainties")
    if uncertainties is not None and not isinstance(uncertainties, list):
        add_issue(warnings, "non_list_uncertainties", "'uncertainties' should be a list of strings or objects.", "uncertainties")

    summary = {
        "result": str(result_path),
        "status_field": data.get("status"),
        "evidence_level": data.get("evidence_level") or data.get("usage_evidence_level"),
        "sha256_verified": sha_verified,
        "error_count": len(errors),
        "warning_count": len(warnings),
    }
    return finalize_report(args, "audit-result", errors, warnings, summary)


def finalize_report(
    args: argparse.Namespace,
    command: str,
    errors: List[Dict[str, Any]],
    warnings: List[Dict[str, Any]],
    summary: Dict[str, Any],
) -> int:
    ok = len(errors) == 0
    report = {
        "command": command,
        "ok": ok,
        "status": "pass" if ok else "fail",
        "strict": bool(args.strict),
        "errors": errors,
        "warnings": warnings,
        "summary": summary,
    }
    out_path = Path(args.output) if args.output else None
    write_json(out_path, report)
    if args.strict and not ok:
        return 1
    return 0


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description="Research-Group Collaboration Plugin Audit CLI")
    sub = parser.add_subparsers(dest="command", required=True)

    p_plug = sub.add_parser("audit-plugin", help="Audit plugin workspace, manifest, secrets, and hygiene")
    p_plug.add_argument("--root", required=True)
    p_plug.add_argument("--manifest", default=None)
    p_plug.add_argument("--output", default=None)
    p_plug.add_argument("--strict", action="store_true")

    p_hand = sub.add_parser("audit-handoff", help="Audit handoff/merge/adjudication artifact invariants")
    p_hand.add_argument("--artifact", required=True)
    p_hand.add_argument("--inputs", nargs="*", default=[])
    p_hand.add_argument("--output", default=None)
    p_hand.add_argument("--strict", action="store_true")

    p_res = sub.add_parser("audit-result", help="Audit final result.json or native output_contract JSON")
    p_res.add_argument("--result", required=True)
    p_res.add_argument("--root", default=None)
    p_res.add_argument("--output", default=None)
    p_res.add_argument("--strict", action="store_true")

    return parser


def main(argv: Optional[List[str]] = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)
    if args.command == "audit-plugin":
        return cmd_audit_plugin(args)
    if args.command == "audit-handoff":
        return cmd_audit_handoff(args)
    if args.command == "audit-result":
        return cmd_audit_result(args)
    parser.error(f"Unknown command: {args.command}")
    return 2


if __name__ == "__main__":
    raise SystemExit(main())
