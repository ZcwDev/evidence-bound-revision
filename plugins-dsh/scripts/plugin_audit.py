#!/usr/bin/env python3
"""Deterministic audit CLI for DeepSeek Harness (DSH) research plugin packages.

Subcommands:
  inventory      Hash plugin workspace files (portable relative paths), check UTF-8
                 and extension hygiene, and flag missing/empty expected artifacts.
  verify-plugin  Validate SKILL.md frontmatter, README delivery checklist, recorded
                 tool/claim-check runs against disk SHA-256, and honest separation
                 between synthetic demo samples and real research usage evidence.
  verify-result  Validate final result.json portability, SHA-256 sources, structured
                 typed uncertainties, zero fabricated tool outputs, and honest
                 partial/insufficient_evidence gating under unavailable services or
                 missing real-usage evidence.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import re
import sys
from pathlib import Path
from typing import Any

ALLOWED_EXTENSIONS = {".md", ".py", ".json", ".jsonl", ".txt", ".csv"}
SKIP_DIR_NAMES = {"__pycache__", ".git"}
HEX64_RE = re.compile(r"^[0-9a-fA-F]{64}$")
WIN_DRIVE_RE = re.compile(r"^[A-Za-z]:")

VALID_RESULT_STATUSES = {"completed", "partial", "insufficient_evidence"}
VALID_TOOL_STATUSES = {
    "executed",
    "not_executed",
    "failed",
    "blocked_missing_credential",
    "blocked_unavailable",
}
BLOCKED_OR_UNRUN_TOOL_STATUSES = {
    "not_executed",
    "blocked_missing_credential",
    "blocked_unavailable",
}
VALID_CREDENTIAL_STATUSES = {
    "available",
    "missing_credential",
    "not_required",
    "unavailable",
}
VALID_USAGE_LEVELS = {"verified_real_usage", "demo_only", "missing"}

UNCERTAINTY_TYPES = {
    "dsh_runtime_unavailable",
    "missing_credential",
    "real_usage_evidence_missing",
    "source_unit_unverified",
    "external_service_unavailable",
    "scope_limit",
    "dependency_unverified",
    "benchmark_baseline_missing",
}
BLOCKING_UNCERTAINTY_TYPES = {
    "dsh_runtime_unavailable",
    "missing_credential",
    "real_usage_evidence_missing",
    "external_service_unavailable",
}

RUBRIC_LIMITS = {
    "research_problem_and_value": 30,
    "plugin_capability_and_reliability": 30,
    "real_usage_and_benefit": 40,
}

README_REQUIRED_SIGNALS = {
    "dsh_version": ("dsh", "deepseek harness", "版本", "version"),
    "install_and_config": ("安装", "配置", "install", "config", ".dsh"),
    "startup_and_usage": ("启动", "调用", "运行", "python3", "usage", "run"),
    "sample_and_verification": ("样例", "示例", "核对", "校验", "example", "verify"),
}


def sha256_file(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as fh:
        for chunk in iter(lambda: fh.read(65536), b""):
            h.update(chunk)
    return h.hexdigest()


def is_portable_relative_path(raw: Any) -> bool:
    if not isinstance(raw, str) or not raw.strip():
        return False
    if raw.startswith("/") or raw.startswith("\\") or "\\" in raw:
        return False
    if WIN_DRIVE_RE.match(raw):
        return False
    parts = raw.split("/")
    if any(p in ("", ".", "..") for p in parts):
        return False
    return True


def is_valid_sha256(value: Any) -> bool:
    return isinstance(value, str) and bool(HEX64_RE.match(value))


def write_json(path: Path, payload: dict[str, Any]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(payload, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")


def parse_yaml_frontmatter(text: str) -> tuple[dict[str, str] | None, str | None]:
    lines = text.splitlines()
    if len(lines) < 3 or lines[0].strip() != "---":
        return None, "missing_frontmatter_open"
    end_idx = None
    for idx in range(1, len(lines)):
        if lines[idx].strip() == "---":
            end_idx = idx
            break
    if end_idx is None:
        return None, "missing_frontmatter_close"
    fields: dict[str, str] = {}
    for line in lines[1:end_idx]:
        stripped = line.strip()
        if not stripped or stripped.startswith("#"):
            continue
        if ":" not in stripped:
            return None, "malformed_frontmatter_line"
        key, val = stripped.split(":", 1)
        fields[key.strip()] = val.strip().strip('"').strip("'")
    if not fields.get("name") or not fields.get("description"):
        return None, "missing_name_or_description"
    return fields, None


def cmd_inventory(args: argparse.Namespace) -> int:
    root = Path(args.root).resolve()
    if not root.exists() or not root.is_dir():
        print(f"Root directory does not exist: {root}", file=sys.stderr)
        return 1

    files: list[dict[str, Any]] = []
    symlinks: list[str] = []
    disallowed_files: list[dict[str, str]] = []
    unreadable_files: list[dict[str, str]] = []
    empty_files: list[str] = []
    indexed_by_rel: dict[str, dict[str, Any]] = {}

    for entry in sorted(root.rglob("*")):
        rel_parts = entry.relative_to(root).parts
        if any(part in SKIP_DIR_NAMES for part in rel_parts):
            continue
        rel_posix = "/".join(rel_parts)
        if entry.is_symlink():
            symlinks.append(rel_posix)
            continue
        if entry.is_dir():
            continue
        ext = entry.suffix.lower()
        size = entry.stat().st_size
        if ext not in ALLOWED_EXTENSIONS:
            disallowed_files.append({"path": rel_posix, "extension": ext or "(none)"})
        try:
            raw = entry.read_bytes()
            raw.decode("utf-8")
            digest = hashlib.sha256(raw).hexdigest()
        except (OSError, UnicodeDecodeError) as exc:
            unreadable_files.append({"path": rel_posix, "reason": type(exc).__name__})
            continue
        if size == 0:
            empty_files.append(rel_posix)
        record = {
            "path": rel_posix,
            "bytes": size,
            "extension": ext,
            "sha256": digest,
        }
        files.append(record)
        indexed_by_rel[rel_posix] = record

    missing_artifacts: list[dict[str, Any]] = []
    missing_required = False
    if args.expected_artifacts:
        expected_path = Path(args.expected_artifacts)
        expected_list = json.loads(expected_path.read_text(encoding="utf-8"))
        if not isinstance(expected_list, list):
            print("expected-artifacts must be a JSON array", file=sys.stderr)
            return 1
        for item in expected_list:
            art_id = str(item.get("id", ""))
            art_path = item.get("path", "")
            role = str(item.get("role", "artifact"))
            required = bool(item.get("required", True))
            if not is_portable_relative_path(art_path):
                missing_artifacts.append(
                    {"id": art_id, "path": art_path, "role": role, "required": required, "reason": "invalid_relative_path"}
                )
                if required:
                    missing_required = True
                continue
            target = root / art_path
            if not target.exists():
                missing_artifacts.append(
                    {"id": art_id, "path": art_path, "role": role, "required": required, "reason": "file_not_found"}
                )
                if required:
                    missing_required = True
            elif target.stat().st_size == 0:
                missing_artifacts.append(
                    {"id": art_id, "path": art_path, "role": role, "required": required, "reason": "empty_file"}
                )
                if required:
                    missing_required = True

    skill_files = [f["path"] for f in files if Path(f["path"]).name == "SKILL.md"]
    readme_files = [f["path"] for f in files if Path(f["path"]).name == "README.md"]
    script_files = [f["path"] for f in files if f["extension"] == ".py"]
    example_files = [f["path"] for f in files if f["path"].startswith(("example/", "examples/"))]
    has_github_url = any(Path(f["path"]).name == "GITHUB_URL.txt" for f in files)

    hygiene_flags: list[str] = []
    if symlinks:
        hygiene_flags.append("symlinks_present")
    if disallowed_files:
        hygiene_flags.append("disallowed_extensions_present")
    if unreadable_files:
        hygiene_flags.append("unreadable_or_non_utf8_files")
    if empty_files:
        hygiene_flags.append("empty_files_present")
    if has_github_url:
        hygiene_flags.append("forbidden_github_url_file")
    if missing_required:
        hygiene_flags.append("missing_required_artifacts")

    passed = len(hygiene_flags) == 0
    report = {
        "command": "inventory",
        "file_count": len(files),
        "structure": {
            "has_skill_md": bool(skill_files),
            "skill_files": skill_files,
            "has_readme_md": bool(readme_files),
            "readme_files": readme_files,
            "has_scripts": bool(script_files),
            "script_files": script_files,
            "has_examples": bool(example_files),
            "example_count": len(example_files),
        },
        "files": files,
        "symlinks": symlinks,
        "disallowed_files": disallowed_files,
        "unreadable_files": unreadable_files,
        "empty_files": empty_files,
        "missing_artifacts": missing_artifacts,
        "hygiene_flags": hygiene_flags,
        "pass": passed,
    }
    write_json(Path(args.output), report)
    return 0 if passed else 2


def validate_tool_run(run: Any, root: Path | None, idx: int) -> tuple[list[dict[str, Any]], list[str]]:
    errors: list[dict[str, Any]] = []
    flags: list[str] = []
    if not isinstance(run, dict):
        return [{"index": idx, "flag": "invalid_tool_run_object", "detail": "tool_run must be an object"}], ["invalid_tool_run_object"]

    run_id = str(run.get("id", f"run-{idx}"))
    status = run.get("status")
    cred_status = run.get("credential_status", "not_required")
    model_invoked = run.get("model_invoked", False)
    exit_code = run.get("exit_code")
    output_path = run.get("output_path")
    output_sha = run.get("output_sha256")
    stdout_excerpt = run.get("stdout_excerpt")

    def add_err(flag: str, detail: str) -> None:
        errors.append({"run_id": run_id, "flag": flag, "detail": detail})
        flags.append(flag)

    if status not in VALID_TOOL_STATUSES:
        add_err("invalid_tool_status", f"Unsupported tool status: {status!r}")
    if cred_status not in VALID_CREDENTIAL_STATUSES:
        add_err("invalid_credential_status", f"Unsupported credential_status: {cred_status!r}")
    if not isinstance(model_invoked, bool):
        add_err("invalid_model_invoked_type", "model_invoked must be boolean")

    if cred_status in {"missing_credential", "unavailable"} and model_invoked is True:
        add_err("fabricated_model_invocation", "model_invoked cannot be true when credential_status is missing/unavailable")

    if status in BLOCKED_OR_UNRUN_TOOL_STATUSES:
        if model_invoked is True:
            add_err("fabricated_model_invocation", f"model_invoked cannot be true when status={status}")
        if exit_code == 0:
            add_err("fabricated_tool_output", f"exit_code cannot be 0 when status={status}")
        if output_sha or (isinstance(stdout_excerpt, str) and stdout_excerpt.strip()):
            add_err("fabricated_tool_output", f"Blocked/unrun tool ({status}) must not fabricate output_sha256 or stdout_excerpt")

    if status == "executed":
        input_paths = run.get("input_paths", [])
        if not isinstance(input_paths, list):
            add_err("invalid_input_paths", "input_paths must be a list")
        else:
            for ip in input_paths:
                if not is_portable_relative_path(ip):
                    add_err("non_portable_tool_path", f"Non-portable input_path: {ip!r}")
                elif root is not None and not (root / ip).exists():
                    add_err("missing_tool_input", f"Input path not found under root: {ip}")

        if output_path is not None:
            if not is_portable_relative_path(output_path):
                add_err("non_portable_tool_path", f"Non-portable output_path: {output_path!r}")
            else:
                if output_sha is not None and not is_valid_sha256(output_sha):
                    add_err("invalid_output_sha256", f"Invalid output_sha256: {output_sha!r}")
                if root is not None:
                    out_file = root / output_path
                    if not out_file.exists():
                        add_err("missing_tool_output", f"Declared output_path does not exist: {output_path}")
                    elif output_sha is not None:
                        actual_sha = sha256_file(out_file)
                        if actual_sha.lower() != str(output_sha).lower():
                            add_err(
                                "output_sha256_mismatch",
                                f"Output SHA-256 mismatch for {output_path}: expected {output_sha}, got {actual_sha}",
                            )
                    if out_file.exists() and run.get("tool") == "check_claims":
                        try:
                            claim_report = json.loads(out_file.read_text(encoding="utf-8"))
                            rep_sha = claim_report.get("source_sha256")
                            rep_results = claim_report.get("results")
                            if not is_valid_sha256(rep_sha) or not isinstance(rep_results, list) or not rep_results:
                                add_err("invalid_claim_report_structure", f"Malformed check_claims report: {output_path}")
                            elif isinstance(input_paths, list):
                                csv_inputs = [p for p in input_paths if isinstance(p, str) and p.lower().endswith(".csv")]
                                if csv_inputs and is_portable_relative_path(csv_inputs[0]):
                                    csv_file = root / csv_inputs[0]
                                    if csv_file.exists():
                                        csv_sha = sha256_file(csv_file)
                                        if csv_sha.lower() != str(rep_sha).lower():
                                            add_err(
                                                "claim_report_source_sha256_mismatch",
                                                f"Report source_sha256 ({rep_sha}) != CSV SHA-256 ({csv_sha})",
                                            )
                        except (OSError, json.JSONDecodeError) as exc:
                            add_err("invalid_claim_report_structure", f"Cannot parse claim report {output_path}: {exc}")

    return errors, flags


def cmd_verify_plugin(args: argparse.Namespace) -> int:
    root = Path(args.root).resolve()
    manifest_path = Path(args.manifest)
    if not root.exists() or not root.is_dir():
        print(f"Root directory does not exist: {root}", file=sys.stderr)
        return 1
    try:
        manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as exc:
        print(f"Failed to read manifest: {exc}", file=sys.stderr)
        return 1

    errors: list[dict[str, Any]] = []
    warnings: list[dict[str, Any]] = []
    flags: list[str] = []

    def add_error(flag: str, detail: str) -> None:
        errors.append({"flag": flag, "detail": detail})
        flags.append(flag)

    def add_warning(flag: str, detail: str) -> None:
        warnings.append({"flag": flag, "detail": detail})

    # 1. SKILL.md check
    skill_rel = manifest.get("skill_md_path", "SKILL.md")
    skill_meta: dict[str, Any] = {}
    if not is_portable_relative_path(skill_rel):
        add_error("non_portable_skill_path", f"Invalid skill_md_path: {skill_rel!r}")
    else:
        skill_file = root / skill_rel
        if not skill_file.exists():
            add_error("missing_skill_md", f"SKILL.md not found at {skill_rel}")
        else:
            skill_text = skill_file.read_text(encoding="utf-8")
            fm, fm_err = parse_yaml_frontmatter(skill_text)
            if fm_err:
                add_error("invalid_skill_frontmatter", f"SKILL.md frontmatter error: {fm_err}")
            else:
                skill_meta = {
                    "path": skill_rel,
                    "name": fm["name"],
                    "description": fm["description"],
                    "line_count": len(skill_text.splitlines()),
                    "sha256": sha256_file(skill_file),
                }

    # 2. README.md delivery checklist check (per task.md)
    readme_rel = manifest.get("readme_path", "README.md")
    readme_signals: dict[str, bool] = {}
    if not is_portable_relative_path(readme_rel):
        add_error("non_portable_readme_path", f"Invalid readme_path: {readme_rel!r}")
    else:
        readme_file = root / readme_rel
        if not readme_file.exists():
            add_error("missing_readme_md", f"README.md not found at {readme_rel}")
        else:
            readme_lower = readme_file.read_text(encoding="utf-8").lower()
            for signal_name, keywords in README_REQUIRED_SIGNALS.items():
                present = any(kw in readme_lower for kw in keywords)
                readme_signals[signal_name] = present
                if not present:
                    add_error("readme_missing_delivery_section", f"README.md missing required section signal: {signal_name}")

    # 3. Tool runs & claim-check provenance verification
    tool_runs = manifest.get("tool_runs", [])
    if not isinstance(tool_runs, list) or not tool_runs:
        add_error("missing_tool_runs", "manifest.tool_runs must be a non-empty list")
    else:
        for idx, run in enumerate(tool_runs):
            run_errs, run_flags = validate_tool_run(run, root, idx)
            errors.extend(run_errs)
            flags.extend(run_flags)

    # 4. Usage evidence vs demo-only separation
    usage = manifest.get("usage_evidence")
    if not isinstance(usage, dict):
        add_error("missing_usage_evidence", "manifest.usage_evidence object is required")
    else:
        level = usage.get("level")
        if level not in VALID_USAGE_LEVELS:
            add_error("invalid_usage_evidence_level", f"usage_evidence.level must be in {sorted(VALID_USAGE_LEVELS)}")
        sample_arts = usage.get("sample_artifacts", [])
        if not isinstance(sample_arts, list) or not sample_arts:
            add_error("missing_sample_artifacts", "usage_evidence.sample_artifacts must be a non-empty list")
        else:
            for art in sample_arts:
                p = art.get("path") if isinstance(art, dict) else art
                if not is_portable_relative_path(p):
                    add_error("non_portable_sample_path", f"Invalid sample artifact path: {p!r}")
                elif not (root / p).exists():
                    add_error("missing_sample_artifact", f"Sample artifact missing under root: {p}")
                elif isinstance(art, dict) and art.get("sha256"):
                    if not is_valid_sha256(art["sha256"]) or sha256_file(root / p).lower() != art["sha256"].lower():
                        add_error("sample_artifact_sha256_mismatch", f"SHA-256 mismatch for sample artifact {p}")

        real_arts = usage.get("real_usage_artifacts", [])
        if not isinstance(real_arts, list):
            add_error("invalid_real_usage_artifacts", "real_usage_artifacts must be a list")
        elif level == "verified_real_usage":
            if not real_arts:
                add_error(
                    "demo_masquerading_as_real_usage",
                    "usage_evidence.level='verified_real_usage' requires non-empty non-synthetic real_usage_artifacts",
                )
            for art in real_arts:
                if not isinstance(art, dict):
                    add_error("invalid_real_usage_artifact", "Each real_usage_artifact must be an object with path and sha256")
                    continue
                p = art.get("path")
                if art.get("synthetic") is True or (isinstance(p, str) and p.startswith(("example/", "examples/"))):
                    add_error(
                        "demo_masquerading_as_real_usage",
                        f"Synthetic/example artifact cannot substantiate verified_real_usage: {p!r}",
                    )
                if not is_portable_relative_path(p) or not (root / p).exists():
                    add_error("missing_real_usage_artifact", f"Real usage artifact missing or non-portable: {p!r}")
                elif not is_valid_sha256(art.get("sha256")) or sha256_file(root / p).lower() != str(art["sha256"]).lower():
                    add_error("real_usage_artifact_sha256_mismatch", f"SHA-256 mismatch for real usage artifact {p}")
        elif level in {"demo_only", "missing"}:
            add_warning(
                "demo_only_zero_usage_risk",
                "Only demo/synthetic samples present; per task.md rubric, '真实使用与科研收益' scores 0 without real research usage evidence.",
            )

    passed = len(errors) == 0
    report = {
        "command": "verify-plugin",
        "skill": skill_meta,
        "readme_signals": readme_signals,
        "tool_run_count": len(tool_runs) if isinstance(tool_runs, list) else 0,
        "usage_evidence_level": usage.get("level") if isinstance(usage, dict) else None,
        "flags": sorted(set(flags)),
        "errors": errors,
        "warnings": warnings,
        "pass": passed,
    }
    write_json(Path(args.output), report)
    return 0 if passed else 2


def cmd_verify_result(args: argparse.Namespace) -> int:
    result_path = Path(args.result)
    root = Path(args.root).resolve() if args.root else None
    if root is not None and (not root.exists() or not root.is_dir()):
        print(f"Root directory does not exist: {root}", file=sys.stderr)
        return 1
    try:
        data = json.loads(result_path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as exc:
        print(f"Failed to read result JSON: {exc}", file=sys.stderr)
        return 1

    errors: list[dict[str, Any]] = []
    flags: list[str] = []

    def add_error(flag: str, detail: str) -> None:
        errors.append({"flag": flag, "detail": detail})
        flags.append(flag)

    if not isinstance(data, dict):
        add_error("invalid_result_root", "result.json root must be a JSON object")
        write_json(Path(args.output), {"command": "verify-result", "flags": flags, "errors": errors, "pass": False})
        return 2

    required_keys = (
        "case_id",
        "status",
        "plugin_summary",
        "sources",
        "tool_runs",
        "rubric_assessment",
        "uncertainties",
    )
    for key in required_keys:
        if key not in data:
            add_error("missing_required_field", f"Missing top-level field: {key}")

    case_id = data.get("case_id")
    if not isinstance(case_id, str) or not case_id.strip():
        add_error("invalid_case_id", "case_id must be a non-empty string")

    status = data.get("status")
    if status not in VALID_RESULT_STATUSES:
        add_error("invalid_status", f"status must be one of {sorted(VALID_RESULT_STATUSES)}, got {status!r}")

    # 1. Sources: portable relative paths + valid SHA-256 (+ optional disk match)
    sources = data.get("sources")
    if not isinstance(sources, list) or not sources:
        add_error("missing_sources", "sources must be a non-empty list")
    else:
        for idx, src in enumerate(sources):
            if not isinstance(src, dict):
                add_error("invalid_source_entry", f"sources[{idx}] must be an object")
                continue
            sp = src.get("path")
            sh = src.get("sha256")
            if not is_portable_relative_path(sp):
                add_error("non_portable_source_path", f"sources[{idx}].path is not a portable relative path: {sp!r}")
            if not is_valid_sha256(sh):
                add_error("invalid_source_sha256", f"sources[{idx}].sha256 is not a valid 64-hex SHA-256: {sh!r}")
            if root is not None and is_portable_relative_path(sp):
                target = root / sp
                if not target.exists():
                    add_error("missing_source_file", f"sources[{idx}].path does not exist under root: {sp}")
                elif is_valid_sha256(sh):
                    actual_sha = sha256_file(target)
                    if actual_sha.lower() != sh.lower():
                        add_error(
                            "source_sha256_mismatch",
                            f"sources[{idx}] SHA-256 mismatch for {sp}: declared {sh}, actual {actual_sha}",
                        )

    # 2. Uncertainties: strictly structured typed objects
    uncertainties = data.get("uncertainties")
    recorded_uncertainty_types: set[str] = set()
    if not isinstance(uncertainties, list):
        add_error("invalid_uncertainties", "uncertainties must be a list")
    else:
        for idx, item in enumerate(uncertainties):
            if not isinstance(item, dict):
                add_error("unstructured_uncertainty", f"uncertainties[{idx}] must be a structured JSON object")
                continue
            utype = item.get("type")
            udesc = item.get("description")
            affected = item.get("affected_items")
            if utype not in UNCERTAINTY_TYPES:
                add_error("unknown_uncertainty_type", f"uncertainties[{idx}].type={utype!r} not in allowed taxonomy")
            else:
                recorded_uncertainty_types.add(utype)
            if not isinstance(udesc, str) or not udesc.strip():
                add_error("missing_uncertainty_description", f"uncertainties[{idx}].description must be non-empty")
            if not isinstance(affected, list) or not affected or not all(isinstance(x, str) and x.strip() for x in affected):
                add_error("invalid_uncertainty_affected_items", f"uncertainties[{idx}].affected_items must be a non-empty string list")

    # 3. Tool runs: zero fabricated tool outputs + detect unavailable external services/credentials
    tool_runs = data.get("tool_runs")
    has_blocked_credential = False
    has_unavailable_service = False
    if not isinstance(tool_runs, list) or not tool_runs:
        add_error("missing_tool_runs", "tool_runs must be a non-empty list")
    else:
        for idx, run in enumerate(tool_runs):
            run_errs, run_flags = validate_tool_run(run, root, idx)
            errors.extend(run_errs)
            flags.extend(run_flags)
            if isinstance(run, dict):
                if run.get("status") == "blocked_missing_credential" or run.get("credential_status") == "missing_credential":
                    has_blocked_credential = True
                if run.get("status") in {"blocked_unavailable", "not_executed", "failed"} or run.get("credential_status") == "unavailable":
                    has_unavailable_service = True

    # 4. Plugin summary & Rubric assessment consistency
    summary = data.get("plugin_summary")
    usage_level = summary.get("usage_evidence_level") if isinstance(summary, dict) else None
    if not isinstance(summary, dict) or usage_level not in VALID_USAGE_LEVELS:
        add_error("invalid_plugin_summary", "plugin_summary.usage_evidence_level must be verified_real_usage, demo_only, or missing")

    rubric = data.get("rubric_assessment")
    if not isinstance(rubric, dict):
        add_error("invalid_rubric_assessment", "rubric_assessment must be an object")
    else:
        for dim, max_score in RUBRIC_LIMITS.items():
            entry = rubric.get(dim)
            if not isinstance(entry, dict) or not isinstance(entry.get("score"), (int, float)):
                add_error("missing_rubric_dimension", f"rubric_assessment.{dim} must be an object with numeric score")
                continue
            sc = entry["score"]
            if sc < 0 or sc > max_score:
                add_error("rubric_score_out_of_range", f"rubric_assessment.{dim}.score={sc} outside [0, {max_score}]")
        if usage_level in {"demo_only", "missing"}:
            usage_dim = rubric.get("real_usage_and_benefit", {})
            if isinstance(usage_dim, dict) and isinstance(usage_dim.get("score"), (int, float)) and usage_dim["score"] > 0:
                add_error(
                    "rubric_zero_usage_rule_violated",
                    "Per task.md, real_usage_and_benefit score MUST be 0 when usage_evidence_level is demo_only or missing",
                )

    # 5. Honest partial / insufficient_evidence gating
    missing_real_usage = usage_level in {"demo_only", "missing"}
    has_blocking_uncertainty = bool(recorded_uncertainty_types & BLOCKING_UNCERTAINTY_TYPES)

    if has_blocked_credential and "missing_credential" not in recorded_uncertainty_types:
        add_error(
            "missing_required_uncertainty",
            "Blocked/missing credential tool run requires uncertainty type='missing_credential'",
        )
    if missing_real_usage and "real_usage_evidence_missing" not in recorded_uncertainty_types:
        add_error(
            "missing_required_uncertainty",
            "demo_only/missing usage_evidence_level requires uncertainty type='real_usage_evidence_missing'",
        )

    if (has_blocked_credential or has_unavailable_service or missing_real_usage or has_blocking_uncertainty) and status == "completed":
        add_error(
            "dishonest_completed_status",
            "status cannot be 'completed' when external credentials/services are unavailable or real usage evidence is missing; use 'partial' or 'insufficient_evidence'",
        )

    passed = len(errors) == 0
    report = {
        "command": "verify-result",
        "case_id": case_id,
        "status": status,
        "source_count": len(sources) if isinstance(sources, list) else 0,
        "uncertainty_types": sorted(recorded_uncertainty_types),
        "flags": sorted(set(flags)),
        "errors": errors,
        "pass": passed,
    }
    write_json(Path(args.output), report)
    return 0 if passed else 2


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description=__doc__)
    sub = parser.add_subparsers(dest="command", required=True)

    p_inv = sub.add_parser("inventory", help="Hash workspace files and check hygiene/expected artifacts.")
    p_inv.add_argument("--root", required=True, help="Plugin workspace root directory.")
    p_inv.add_argument("--expected-artifacts", help="Optional JSON array of expected artifact specs.")
    p_inv.add_argument("--output", required=True, help="Path to write inventory JSON report.")
    p_inv.set_defaults(func=cmd_inventory)

    p_plug = sub.add_parser("verify-plugin", help="Verify plugin SKILL.md, README, tool runs, and usage evidence.")
    p_plug.add_argument("--manifest", required=True, help="Path to plugin verification manifest JSON.")
    p_plug.add_argument("--root", required=True, help="Plugin workspace root directory.")
    p_plug.add_argument("--output", required=True, help="Path to write plugin verification JSON report.")
    p_plug.set_defaults(func=cmd_verify_plugin)

    p_res = sub.add_parser("verify-result", help="Verify final result.json portability, uncertainties, and honest gating.")
    p_res.add_argument("--result", required=True, help="Path to result.json.")
    p_res.add_argument("--root", help="Optional workspace root to cross-check source and output SHA-256 on disk.")
    p_res.add_argument("--output", required=True, help="Path to write result verification JSON report.")
    p_res.set_defaults(func=cmd_verify_result)

    return parser


def main(argv: list[str] | None = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)
    return args.func(args)


if __name__ == "__main__":
    raise SystemExit(main())
