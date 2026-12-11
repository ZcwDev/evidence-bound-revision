#!/usr/bin/env python3
"""Contract-friendly deterministic audit & execution CLI for challenge-da62e8d4 (R3).

Pure Python 3.9+ standard library implementation providing four subcommands:
  1. inventory          -- Hash input sources (accepting relative or /input/... paths),
                           log missing/unreadable files, and capture enriched environment_snapshot
                           (Python version, installed scientific packages, CPU/hardware, UTC timestamp).
  2. run-method         -- Execute a candidate numerical method command, logging exact command,
                           cwd, exit_code, status, duration_sec, stdout/stderr, stdout_sha256,
                           and parsed JSON outputs so run evidence is never fabricated.
  3. verify-extraction  -- Contract-friendly verification of exact numerical parity (signed delta,
                           abs_delta, rel_delta_pct, within_tolerance), method_runs vs comparison
                           consistency, verbatim quotes & cross-source bleed, conflict surfacing,
                           and evidence-bounded discrepancy attributions. Non-blocking advisories
                           for style/schema differences unless --strict is passed.
  4. verify-result      -- Contract-friendly validation of case_id, honest status/verdict under
                           blocking uncertainties (both structured objects and plain strings),
                           method_runs integrity, sensitivity_probes, and neutral attributions.
"""

from __future__ import annotations

import argparse
from datetime import datetime, timezone
from decimal import Decimal, DecimalException, localcontext
import hashlib
import importlib.metadata
import json
import math
import os
import platform
import re
import subprocess
import sys
import time
from pathlib import Path
from typing import Any

ALLOWED_SOURCE_STATUSES = {"present", "missing", "unreadable", "external_unavailable"}
ALLOWED_RESULT_STATUSES = {"complete", "partial", "insufficient_evidence", "failed"}
ALLOWED_VERDICTS = {
    "reproducible",
    "partially_reproducible",
    "not_reproducible",
    "insufficient_evidence",
}
ALLOWED_UNCERTAINTY_CATEGORIES = {
    "missing_source",
    "unreadable_source",
    "missing_code",
    "missing_data",
    "missing_hyperparameter",
    "missing_seed",
    "cross_source_conflict",
    "parameter_conflict",
    "metric_discrepancy",
    "environment_mismatch",
    "synthetic_proxy_scope",
    "paper_underspecification",
    "execution_error",
    "other",
}
ALLOWED_SEVERITIES = {"high", "medium", "low"}
ALLOWED_PARAM_PROVENANCE = {
    "paper_explicit",
    "code_default",
    "code_inferred",
    "missing_underspecified",
    "self_configured",
}
ALLOWED_CAUSE_CATEGORIES = {
    "environment",
    "data_or_split",
    "implementation",
    "parameter_conflict",
    "paper_underspecification",
    "synthetic_proxy_scope",
    "undetermined_multi_factor",
}
SPECIFIC_CAUSE_CATEGORIES = ALLOWED_CAUSE_CATEGORIES - {"undetermined_multi_factor"}
ALLOWED_ATTRIBUTION_CONFIDENCE = {
    "verified_direct",
    "plausible_unverified",
    "undetermined",
}
ALLOWED_PROBE_TYPES = {
    "seed_variance",
    "parameter_override",
    "normalization_check",
    "split_check",
    "implementation_check",
    "ablation",
    "other",
}
CONFLICT_CATEGORIES = {
    "cross_source_conflict",
    "parameter_conflict",
    "metric_discrepancy",
}
BLOCKING_UNCERTAINTY_CATEGORIES = {
    "missing_source",
    "unreadable_source",
    "missing_code",
    "missing_data",
    "missing_hyperparameter",
    "missing_seed",
    "cross_source_conflict",
    "parameter_conflict",
    "metric_discrepancy",
    "synthetic_proxy_scope",
    "paper_underspecification",
    "execution_error",
}
KEY_SCIENTIFIC_PACKAGES = (
    "numpy",
    "scipy",
    "pandas",
    "scikit-learn",
    "torch",
    "matplotlib",
    "sympy",
    "statsmodels",
    "xgboost",
    "lightgbm",
)

HEX64_RE = re.compile(r"^[0-9a-f]{64}$")
LINE_RANGE_RE = re.compile(r"^L?(\d+)(?:-L?(\d+))?$")
NUMERIC_STR_RE = re.compile(r"^[+-]?(?:\d+(?:\.\d*)?|\.\d+)(?:[eE][+-]?\d+)?%?$")
SCALAR_NUMBER = r"[+\-−]?(?:(?:\d{1,3}(?:,\d{3})+|\d+)(?:\.\d*)?|\.\d+)(?:[eE][+\-−]?\d+)?"
PERCENT_WORD = r"(?:per[ -]?cent(?:age)?|pct)"
RAW_SCALAR_RE = re.compile(
    rf"(?P<number>{SCALAR_NUMBER})(?:(?P<percent>\s*(?:[%％]|(?i:{PERCENT_WORD})))"
    r"|\s+(?P<unit>[A-Za-zµμ°][A-Za-z0-9µμ°/·^.-]*))?"
)
PERCENT_UNITS = {"%", "％", "percent", "per cent", "per-cent", "percentage", "pct"}
FRACTION_UNITS = {"1", "fraction", "ratio", "proportion", "dimensionless"}
PLACEHOLDER_RE = re.compile(r"(?<![A-Za-z0-9])(?:TBD|TODO|FIXME|PLACEHOLDER)(?![A-Za-z0-9])", re.IGNORECASE)
ISO_UTC_RE = re.compile(
    r"^\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}(?:\.\d+)?(?:Z|\+00:00)$"
)
OVERCLAIM_CAUSAL_RE = re.compile(
    r"\b(?:proves?\s+that|definitely\s+caused\s+by|conclusively\s+caused\s+by|"
    r"solely\s+caused\s+by|certainly\s+caused\s+by|root\s+cause\s+is\s+definitively|"
    r"undoubtedly\s+caused\s+by)\b",
    re.IGNORECASE,
)
PLAIN_BLOCKING_RE = re.compile(
    r"\b(?:missing\s+(?:data|dataset|code|repo|repository|weights|seed|hyperparameter|source|script)|"
    r"unavailable|not\s+bundled|synthetic\s+proxy|out\s+of\s+tolerance|conflict(?:s|ing)?|"
    r"execution\s+(?:error|failed)|failed\s+to\s+run|underspecified|unreproducible)\b",
    re.IGNORECASE,
)
PLAIN_SYNTHETIC_RE = re.compile(r"\bsynthetic\s+(?:proxy|trial|benchmark)\b", re.IGNORECASE)


def is_native_number(val: Any) -> bool:
    """Return True if val is a JSON int/float (excluding bool and NaN/Inf)."""
    if isinstance(val, bool):
        return False
    if isinstance(val, int):
        return True
    if isinstance(val, float):
        return math.isfinite(val)
    return False


def has_path_traversal(path_str: str) -> bool:
    """Reject '..' path traversal or Windows backslashes."""
    if "\\" in path_str:
        return True
    parts = path_str.split("/")
    return any(p == ".." for p in parts)


def is_portable_relative_path(path_str: Any, require_dir_prefix: bool = False) -> bool:
    """Check that path_str is a clean POSIX relative path without leading /, \\, drive, or .. segments."""
    if not isinstance(path_str, str) or not path_str.strip():
        return False
    if "\\" in path_str:
        return False
    if path_str.startswith("/") or re.match(r"^[A-Za-z]:", path_str):
        return False
    parts = path_str.split("/")
    if any(p in ("", ".", "..") for p in parts):
        return False
    if require_dir_prefix and len(parts) < 2:
        return False
    return True


def is_valid_iso_utc(val: Any) -> bool:
    """Validate ISO-8601 UTC timestamp string (YYYY-MM-DDTHH:MM:SS[.fff](Z|+00:00))."""
    if not isinstance(val, str) or not ISO_UTC_RE.match(val.strip()):
        return False
    normalized = val.strip()
    if normalized.endswith("Z"):
        normalized = normalized[:-1] + "+00:00"
    try:
        datetime.fromisoformat(normalized)
        return True
    except ValueError:
        return False


def normalize_ws(text: str) -> str:
    return re.sub(r"\s+", " ", text).strip()


def normalize_metric_key(name: str) -> str:
    return re.sub(r"[^a-z0-9]+", "_", name.strip().lower()).strip("_")


def sha256_file(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as fh:
        for chunk in iter(lambda: fh.read(65536), b""):
            h.update(chunk)
    return h.hexdigest()


def sha256_text(text: str) -> str:
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def parse_line_range(lines_spec: Any) -> tuple[int, int] | None:
    """Parse line locator such as 'L10', 'L10-L15', '10-15', [10, 15], or 10."""
    if isinstance(lines_spec, int) and not isinstance(lines_spec, bool) and lines_spec >= 1:
        return (lines_spec, lines_spec)
    if isinstance(lines_spec, list) and len(lines_spec) == 2:
        a, b = lines_spec
        if (
            isinstance(a, int)
            and isinstance(b, int)
            and not isinstance(a, bool)
            and not isinstance(b, bool)
            and 1 <= a <= b
        ):
            return (a, b)
        return None
    if isinstance(lines_spec, str):
        m = LINE_RANGE_RE.match(lines_spec.strip())
        if not m:
            return None
        start = int(m.group(1))
        end = int(m.group(2)) if m.group(2) else start
        if 1 <= start <= end:
            return (start, end)
    return None


def read_json(path: Path) -> Any:
    with _open_any(path) as fh:
        return json.load(fh)


def write_output(payload: dict[str, Any], out_path: str | None) -> None:
    rendered = json.dumps(payload, indent=2, ensure_ascii=False)
    if out_path:
        target = Path(out_path)
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text(rendered + "\n", encoding="utf-8")
    print(rendered)


def _installed_scientific_packages() -> dict[str, str]:
    pkgs: dict[str, str] = {}
    for pkg in KEY_SCIENTIFIC_PACKAGES:
        try:
            pkgs[pkg] = importlib.metadata.version(pkg)
        except importlib.metadata.PackageNotFoundError:
            continue
        except Exception:
            continue
    return pkgs


def collect_environment_snapshot() -> dict[str, Any]:
    return {
        "timestamp_utc": datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
        "python_version": platform.python_version(),
        "python_implementation": platform.python_implementation(),
        "platform": platform.platform(),
        "system": platform.system(),
        "machine": platform.machine(),
        "cpu_count": os.cpu_count(),
        "packages": _installed_scientific_packages(),
    }


def _resolve_source_path(source: dict[str, Any]) -> str | None:
    for key in ("path", "file", "uri", "source"):
        val = source.get(key)
        if isinstance(val, str) and val.strip():
            return val.strip()
    return None


def _resolve_file_under_sources_dir(src_path: str, sources_dir: Path) -> tuple[Path | None, str | None]:
    """Resolve relative, bare, or /input/... source paths against sources_dir without false rejections."""
    if has_path_traversal(src_path):
        return None, None

    candidates: list[tuple[Path, str]] = []
    if src_path.startswith("/"):
        abs_p = Path(src_path)
        # Try stripping /input/ prefix first so local test directories work seamlessly
        for prefix in ("/input/", "/app/input/", "/app/work/"):
            if src_path.startswith(prefix):
                rel = src_path[len(prefix) :].lstrip("/")
                if rel:
                    candidates.append((sources_dir / rel, rel))
        # Also try matching by basename or relative to sources_dir if abs_p is inside sources_dir
        try:
            rel_inside = abs_p.resolve().relative_to(sources_dir.resolve()).as_posix()
            candidates.append((abs_p, rel_inside))
        except Exception:
            pass
        if abs_p.exists() and abs_p.is_file():
            candidates.append((abs_p, abs_p.name))
    else:
        clean_rel = src_path.lstrip("./")
        candidates.append((sources_dir / clean_rel, clean_rel))
        # If sources_dir already ends with 'sources' and path starts with 'sources/'
        if clean_rel.startswith(sources_dir.name + "/"):
            trimmed = clean_rel[len(sources_dir.name) + 1 :]
            candidates.append((sources_dir / trimmed, trimmed))

    for cand_path, rel_key in candidates:
        if cand_path.exists() and cand_path.is_file():
            return cand_path, rel_key

    # Fallback: unique basename match under sources_dir (only if unambiguous)
    base = Path(src_path).name
    if base:
        matches: list[tuple[Path, str]] = []
        for dirpath, _, filenames in os.walk(sources_dir, followlinks=False):
            if base in filenames:
                fp = Path(dirpath) / base
                if not fp.is_symlink():
                    matches.append((fp, fp.relative_to(sources_dir).as_posix()))
        if len(matches) == 1:
            return matches[0]

    return None, None


def _normalize_sources_list(
    sources: Any,
    errors: list[str],
    warnings: list[str],
    strict: bool = False,
    sources_dir: Path | None = None,
    corpus: dict[str, tuple[str, list[str]]] | None = None,
) -> tuple[dict[str, dict[str, Any]], dict[str, tuple[str, list[str]]], list[str]]:
    """Contract-friendly sources[] validator supporting both plain strings and structured objects."""
    source_map: dict[str, dict[str, Any]] = {}
    source_text_by_id: dict[str, tuple[str, list[str]]] = {}
    non_present_ids: list[str] = []

    if sources is None:
        msg = "Top-level 'sources' is missing."
        (errors if strict else warnings).append(msg)
        return source_map, source_text_by_id, non_present_ids

    if not isinstance(sources, list) or not sources:
        msg = "Top-level 'sources' must be a non-empty list."
        (errors if strict else warnings).append(msg)
        return source_map, source_text_by_id, non_present_ids

    root_prefixes: set[str] = set()
    for idx, src in enumerate(sources):
        if isinstance(src, str):
            raw_path = src.strip()
            if not raw_path:
                errors.append(f"sources[{idx}] is an empty string.")
                continue
            if has_path_traversal(raw_path):
                errors.append(f"sources[{idx}] has disallowed path traversal or backslash: {raw_path!r}")
                continue
            sid = f"src_{idx}"
            norm_src: dict[str, Any] = {"id": sid, "path": raw_path, "status": "present"}
            source_map[sid] = norm_src
            # Also index by raw_path and basename for flexible lookup
            source_map[raw_path] = norm_src
            if strict:
                errors.append(
                    f"sources[{idx}] is a plain string ({raw_path!r}); --strict requires structured object {{id, path, status, sha256}}."
                )
            else:
                warnings.append(
                    f"sources[{idx}] is a plain string ({raw_path!r}); structured {{id, path, status, sha256}} is recommended for full provenance."
                )
            if sources_dir is not None:
                cand, rel_key = _resolve_file_under_sources_dir(raw_path, sources_dir)
                if cand is not None and corpus is not None and rel_key in corpus:
                    source_text_by_id[sid] = corpus[rel_key]
                    source_text_by_id[raw_path] = corpus[rel_key]
            continue

        if not isinstance(src, dict):
            errors.append(f"sources[{idx}] must be a string or object.")
            continue

        sid = src.get("id") or src.get("source_id")
        if not isinstance(sid, str) or not sid.strip():
            sid = f"src_{idx}"
            if strict:
                errors.append(f"sources[{idx}] missing non-empty string 'id'.")
            else:
                warnings.append(f"sources[{idx}] missing 'id'; auto-indexed as {sid!r}.")
        elif sid in source_map:
            errors.append(f"Duplicate source id: {sid}")
            continue

        src_path = _resolve_source_path(src)
        if not src_path:
            if strict:
                errors.append(f"sources[{idx}] ({sid}) missing 'path'.")
            else:
                warnings.append(f"sources[{idx}] ({sid}) missing 'path'.")
            source_map[sid] = src
            continue

        if has_path_traversal(src_path):
            errors.append(f"sources[{idx}] ({sid}) has disallowed path traversal or backslash: {src_path!r}")
            continue

        if not is_portable_relative_path(src_path, require_dir_prefix=True):
            if strict:
                errors.append(
                    f"sources[{idx}] ({sid}) path {src_path!r} is not a portable relative directory-prefixed POSIX path."
                )
            else:
                warnings.append(
                    f"sources[{idx}] ({sid}) uses non-relative or bare path {src_path!r} (accepted in contract-friendly mode)."
                )
        else:
            root_prefixes.add(src_path.split("/")[0])

        src_status = src.get("status", "present")
        if src_status not in ALLOWED_SOURCE_STATUSES:
            errors.append(
                f"sources[{idx}] ({sid}) must have 'status' in {sorted(ALLOWED_SOURCE_STATUSES)}, got {src_status!r}."
            )
        source_map[sid] = src
        if src_path not in source_map:
            source_map[src_path] = src

        if src_status == "present":
            declared_sha = src.get("sha256")
            if declared_sha is None:
                if strict:
                    errors.append(f"sources[{idx}] ({sid}) with status 'present' must include 64-hex lowercase 'sha256'.")
                else:
                    warnings.append(f"sources[{idx}] ({sid}) missing optional 'sha256' digest.")
            elif not isinstance(declared_sha, str) or not HEX64_RE.match(declared_sha):
                errors.append(
                    f"sources[{idx}] ({sid}) has malformed 'sha256' {declared_sha!r}; must be 64-hex lowercase."
                )

            if sources_dir is not None:
                cand, rel_key = _resolve_file_under_sources_dir(src_path, sources_dir)
                if cand is None:
                    errors.append(
                        f"sources[{idx}] ({sid}) marked 'present' but file not found under sources-dir: {src_path}"
                    )
                else:
                    actual_sha = sha256_file(cand)
                    if isinstance(declared_sha, str) and HEX64_RE.match(declared_sha) and declared_sha != actual_sha:
                        errors.append(
                            f"sources[{idx}] ({sid}) sha256 mismatch: declared={declared_sha}, actual={actual_sha}"
                        )
                    if corpus is not None and rel_key is not None and rel_key in corpus:
                        source_text_by_id[sid] = corpus[rel_key]
                        source_text_by_id[src_path] = corpus[rel_key]
        elif src_status in ALLOWED_SOURCE_STATUSES:
            non_present_ids.append(sid)

    if len(root_prefixes) > 1:
        msg = f"sources[] has multiple top-level path prefixes {sorted(root_prefixes)}."
        (errors if strict else warnings).append(msg)

    return source_map, source_text_by_id, non_present_ids


def _get_comparisons_list(
    data: dict[str, Any], errors: list[str], warnings: list[str], strict: bool = False
) -> tuple[str, list[Any]]:
    """Return canonical metric_comparisons[] or contract-friendly fallback comparisons[]."""
    has_mc = "metric_comparisons" in data
    has_alias = "comparisons" in data
    if has_mc and has_alias:
        errors.append(
            "Duplicate comparison arrays detected: both 'metric_comparisons' and 'comparisons' are present. "
            "Use single canonical 'metric_comparisons[]'."
        )
        return "metric_comparisons", data["metric_comparisons"] if isinstance(data["metric_comparisons"], list) else []
    if has_alias and not has_mc:
        msg = "Top-level 'comparisons' used instead of canonical 'metric_comparisons'."
        (errors if strict else warnings).append(msg)
        return "comparisons", data["comparisons"] if isinstance(data["comparisons"], list) else []
    mc = data.get("metric_comparisons", [])
    if not isinstance(mc, list):
        errors.append("metric_comparisons must be a list when present.")
        return "metric_comparisons", []
    return "metric_comparisons", mc


def _validate_method_runs(
    method_runs: Any,
    errors: list[str],
    warnings: list[str],
    strict: bool = False,
) -> tuple[bool, dict[str, dict[str, Any]]]:
    """Validate method_runs[] integrity and index logged outputs by method_id."""
    has_failed_run = False
    runs_by_method: dict[str, dict[str, Any]] = {}
    if method_runs is None:
        return has_failed_run, runs_by_method
    if not isinstance(method_runs, list):
        errors.append("'method_runs' must be a list when present.")
        return has_failed_run, runs_by_method

    for idx, run in enumerate(method_runs):
        if not isinstance(run, dict):
            errors.append(f"method_runs[{idx}] must be an object.")
            continue
        mid = run.get("method_id")
        if not isinstance(mid, str) or not mid.strip():
            errors.append(f"method_runs[{idx}] missing non-empty string 'method_id'.")
            mid = f"run_{idx}"
        cmd = run.get("command")
        if not isinstance(cmd, str) or not cmd.strip():
            errors.append(f"method_runs[{idx}] ({mid}) missing non-empty string 'command'.")
        elif PLACEHOLDER_RE.search(cmd):
            errors.append(f"method_runs[{idx}] ({mid}) 'command' contains placeholder text.")

        run_status = run.get("status")
        if run_status not in ("succeeded", "failed", "skipped"):
            errors.append(f"method_runs[{idx}] ({mid}) 'status' must be succeeded|failed|skipped, got {run_status!r}.")
        elif run_status != "succeeded":
            has_failed_run = True

        ec = run.get("exit_code")
        if not isinstance(ec, int) or isinstance(ec, bool):
            errors.append(f"method_runs[{idx}] ({mid}) 'exit_code' must be an integer.")
        else:
            if ec != 0:
                has_failed_run = True
                if run_status == "succeeded":
                    errors.append(
                        f"method_runs[{idx}] ({mid}) inconsistent run log: status='succeeded' with non-zero exit_code={ec}."
                    )
            elif run_status == "failed":
                warnings.append(
                    f"method_runs[{idx}] ({mid}) has exit_code=0 with status='failed'."
                )

        if strict and run_status == "succeeded":
            if "stdout" not in run and "stdout_sha256" not in run and "outputs" not in run:
                errors.append(
                    f"method_runs[{idx}] ({mid}) succeeded run missing execution evidence ('stdout', 'stdout_sha256', or 'outputs')."
                )

        runs_by_method[mid] = run

    return has_failed_run, runs_by_method


def _check_comparison_against_run_outputs(
    comp: dict[str, Any],
    mcid: str,
    idx: int,
    section_name: str,
    runs_by_method: dict[str, dict[str, Any]],
    errors: list[str],
) -> None:
    """Catch fabricated/mismatched reproduced_value when method_runs[].outputs logs the same metric."""
    mid = comp.get("method_id")
    rv = comp.get("reproduced_value")
    metric_name = comp.get("metric")
    if not (isinstance(mid, str) and mid in runs_by_method and is_native_number(rv) and isinstance(metric_name, str)):
        return
    run = runs_by_method[mid]
    outputs = run.get("outputs")
    if not isinstance(outputs, dict):
        return

    norm_metric = normalize_metric_key(metric_name)
    matched_val: Any = None
    matched_key: str | None = None
    for k, v in outputs.items():
        if not isinstance(k, str) or not is_native_number(v):
            continue
        nk = normalize_metric_key(k)
        if nk == norm_metric or norm_metric.endswith("_" + nk) or nk.endswith("_" + norm_metric):
            matched_val = v
            matched_key = k
            break

    if matched_val is not None and not math.isclose(float(rv), float(matched_val), rel_tol=1e-6, abs_tol=1e-6):
        errors.append(
            f"{section_name}[{idx}] ({mcid}) reproduced_value={rv} contradicts logged "
            f"method_runs[{mid}].outputs[{matched_key!r}]={matched_val}."
        )


def _validate_sensitivity_probes(
    probes: Any, errors: list[str], warnings: list[str]
) -> set[str]:
    """Validate optional sensitivity_probes[] and return probe IDs / target IDs with controlled evidence."""
    controlled_targets: set[str] = set()
    if probes is None:
        return controlled_targets
    if not isinstance(probes, list):
        errors.append("'sensitivity_probes' must be a list when present.")
        return controlled_targets

    seen_pids: set[str] = set()
    for idx, probe in enumerate(probes):
        if not isinstance(probe, dict):
            errors.append(f"sensitivity_probes[{idx}] must be an object.")
            continue
        pid = probe.get("id")
        if not isinstance(pid, str) or not pid.strip():
            errors.append(f"sensitivity_probes[{idx}] missing non-empty string 'id'.")
            pid = f"probe_{idx}"
        elif pid in seen_pids:
            errors.append(f"Duplicate sensitivity_probe id: {pid}")
        else:
            seen_pids.add(pid)

        ptype = probe.get("probe_type")
        if ptype not in ALLOWED_PROBE_TYPES:
            errors.append(
                f"sensitivity_probes[{idx}] ({pid}) invalid 'probe_type' {ptype!r}; "
                f"expected one of {sorted(ALLOWED_PROBE_TYPES)}."
            )

        outcome = probe.get("outcome") or probe.get("finding")
        if not isinstance(outcome, str) or not outcome.strip():
            errors.append(f"sensitivity_probes[{idx}] ({pid}) missing non-empty 'outcome' or 'finding'.")
        elif PLACEHOLDER_RE.search(outcome):
            errors.append(f"sensitivity_probes[{idx}] ({pid}) 'outcome' contains placeholder text.")

        controlled_targets.add(pid)
        for key in ("target_metric_id", "affected_id"):
            t = probe.get(key)
            if isinstance(t, str) and t.strip():
                controlled_targets.add(t.strip())
        aff = probe.get("affected_ids")
        if isinstance(aff, list):
            for x in aff:
                if isinstance(x, str) and x.strip():
                    controlled_targets.add(x.strip())

    return controlled_targets


def _validate_discrepancy_attributions(
    attributions: Any,
    out_of_tolerance_ids: set[str],
    errors: list[str],
    warnings: list[str],
    controlled_targets: set[str] | None = None,
    strict: bool = False,
) -> None:
    """Validate neutral, evidence-bounded discrepancy_attributions[] schema and causal discipline."""
    if attributions is None:
        if out_of_tolerance_ids:
            errors.append(
                f"Missing 'discrepancy_attributions' for out-of-tolerance metric_comparisons: {sorted(out_of_tolerance_ids)}."
            )
        return

    if not isinstance(attributions, list):
        errors.append("'discrepancy_attributions' must be a list when present.")
        return

    seen_aids: set[str] = set()
    covered_ids: set[str] = set()
    controlled = controlled_targets or set()

    for idx, attr in enumerate(attributions):
        if not isinstance(attr, dict):
            errors.append(f"discrepancy_attributions[{idx}] must be an object.")
            continue

        aid = attr.get("id")
        if not isinstance(aid, str) or not aid.strip():
            errors.append(f"discrepancy_attributions[{idx}] missing non-empty string 'id'.")
        elif aid in seen_aids:
            errors.append(f"Duplicate discrepancy_attribution id: {aid}")
        else:
            seen_aids.add(aid)

        aff = attr.get("affected_ids")
        if not isinstance(aff, list) or not aff or not all(isinstance(x, str) and x.strip() for x in aff):
            errors.append(
                f"discrepancy_attributions[{idx}] ({aid}) 'affected_ids' must be a non-empty list of non-empty strings."
            )
        else:
            covered_ids.update(aff)

        cause_cat = attr.get("cause_category")
        if cause_cat not in ALLOWED_CAUSE_CATEGORIES:
            errors.append(
                f"discrepancy_attributions[{idx}] ({aid}) has invalid 'cause_category' {cause_cat!r}; "
                f"expected one of {sorted(ALLOWED_CAUSE_CATEGORIES)}."
            )

        conf = attr.get("confidence")
        if conf not in ALLOWED_ATTRIBUTION_CONFIDENCE:
            errors.append(
                f"discrepancy_attributions[{idx}] ({aid}) has invalid 'confidence' {conf!r}; "
                f"expected one of {sorted(ALLOWED_ATTRIBUTION_CONFIDENCE)}."
            )

        evidence = attr.get("evidence")
        if not isinstance(evidence, str) or not evidence.strip():
            errors.append(f"discrepancy_attributions[{idx}] ({aid}) missing non-empty 'evidence'.")
        elif PLACEHOLDER_RE.search(evidence):
            errors.append(f"discrepancy_attributions[{idx}] ({aid}) 'evidence' contains placeholder text.")

        explanation = attr.get("explanation")
        if not isinstance(explanation, str) or not explanation.strip():
            errors.append(f"discrepancy_attributions[{idx}] ({aid}) missing non-empty 'explanation'.")
        elif PLACEHOLDER_RE.search(explanation):
            errors.append(f"discrepancy_attributions[{idx}] ({aid}) 'explanation' contains placeholder text.")

        cand_causes = attr.get("candidate_causes")
        if cand_causes is not None:
            if not isinstance(cand_causes, list) or not all(c in SPECIFIC_CAUSE_CATEGORIES for c in cand_causes):
                errors.append(
                    f"discrepancy_attributions[{idx}] ({aid}) 'candidate_causes' must be a list of values from {sorted(SPECIFIC_CAUSE_CATEGORIES)}."
                )

        if cause_cat == "undetermined_multi_factor":
            if conf == "verified_direct":
                errors.append(
                    f"discrepancy_attributions[{idx}] ({aid}) cannot combine cause_category='undetermined_multi_factor' with confidence='verified_direct'."
                )
            if not isinstance(cand_causes, list) or len(set(cand_causes)) < 2:
                errors.append(
                    f"discrepancy_attributions[{idx}] ({aid}) with cause_category='undetermined_multi_factor' must list at least 2 distinct 'candidate_causes'."
                )

        if conf == "verified_direct":
            probe_ref = attr.get("diagnostic_probe_id") or attr.get("probe_id")
            has_controlled_link = (
                (isinstance(probe_ref, str) and probe_ref in controlled)
                or (isinstance(aff, list) and any(x in controlled for x in aff))
                or (isinstance(evidence, str) and (":L" in evidence or "probe" in evidence.lower() or "override" in evidence.lower()))
            )
            if not has_controlled_link:
                msg = (
                    f"discrepancy_attributions[{idx}] ({aid}) claims confidence='verified_direct' without citing "
                    f"a controlled sensitivity probe or exact line-level code/formula proof."
                )
                (errors if strict else warnings).append(msg)

        is_multi_or_unverified = (
            conf in ("plausible_unverified", "undetermined")
            or cause_cat == "undetermined_multi_factor"
            or (isinstance(cand_causes, list) and len(set(cand_causes)) >= 2)
        )
        if is_multi_or_unverified and isinstance(explanation, str) and OVERCLAIM_CAUSAL_RE.search(explanation):
            errors.append(
                f"discrepancy_attributions[{idx}] ({aid}) overclaims causal certainty in 'explanation' despite non-verified/multi-factor attribution."
            )

    missing_coverage = sorted(out_of_tolerance_ids - covered_ids)
    if missing_coverage:
        errors.append(
            f"Out-of-tolerance metric_comparisons not covered in discrepancy_attributions[].affected_ids: {missing_coverage}."
        )


def _analyze_uncertainties(
    uncertainties: Any,
    errors: list[str],
    warnings: list[str],
    strict: bool = False,
) -> tuple[bool, bool, set[str], set[str]]:
    """Contract-friendly parser for uncertainties[] supporting both structured objects and plain strings.

    Returns (has_blocking_uncertainty, has_synthetic_scope, affected_ids, surfaced_conflict_ids).
    """
    has_blocking = False
    has_synthetic = False
    affected_ids: set[str] = set()
    surfaced_conflict_ids: set[str] = set()

    if uncertainties is None:
        if strict:
            errors.append("Top-level 'uncertainties' must be a list.")
        else:
            warnings.append("Top-level 'uncertainties' is missing; include an empty list [] if none exist.")
        return has_blocking, has_synthetic, affected_ids, surfaced_conflict_ids

    if not isinstance(uncertainties, list):
        errors.append("Top-level 'uncertainties' must be a list.")
        return has_blocking, has_synthetic, affected_ids, surfaced_conflict_ids

    seen_uids: set[str] = set()
    for idx, unc in enumerate(uncertainties):
        if isinstance(unc, str):
            text = unc.strip()
            if not text:
                errors.append(f"uncertainties[{idx}] is an empty string.")
                continue
            if PLACEHOLDER_RE.search(text):
                errors.append(f"uncertainties[{idx}] contains placeholder text.")
            if PLAIN_BLOCKING_RE.search(text):
                has_blocking = True
            if PLAIN_SYNTHETIC_RE.search(text):
                has_synthetic = True
            if strict:
                errors.append(
                    f"uncertainties[{idx}] is a plain string; --strict requires structured object {{id, category, severity, affected_ids, description}}."
                )
            else:
                warnings.append(
                    f"uncertainties[{idx}] is a plain string (accepted in contract-friendly mode)."
                )
            continue

        if not isinstance(unc, dict):
            errors.append(f"uncertainties[{idx}] must be a string or structured object.")
            continue

        uid = unc.get("id")
        cat = unc.get("category")
        sev = unc.get("severity")
        aff = unc.get("affected_ids")
        desc = unc.get("description") or unc.get("message") or unc.get("text")

        if isinstance(uid, str) and uid.strip():
            if uid in seen_uids:
                errors.append(f"Duplicate uncertainty id: {uid}")
            else:
                seen_uids.add(uid)
        elif strict:
            errors.append(f"uncertainties[{idx}] missing non-empty string 'id'.")
        else:
            uid = f"unc_{idx}"

        if cat is not None and cat not in ALLOWED_UNCERTAINTY_CATEGORIES:
            errors.append(
                f"uncertainties[{idx}] ({uid}) has invalid 'category' {cat!r}; expected one of {sorted(ALLOWED_UNCERTAINTY_CATEGORIES)}."
            )
        elif cat is None and strict:
            errors.append(f"uncertainties[{idx}] ({uid}) missing 'category'.")

        if sev is not None and sev not in ALLOWED_SEVERITIES:
            errors.append(
                f"uncertainties[{idx}] ({uid}) has invalid 'severity' {sev!r}; expected one of {sorted(ALLOWED_SEVERITIES)}."
            )
        elif sev is None and strict:
            errors.append(f"uncertainties[{idx}] ({uid}) missing 'severity'.")

        if aff is not None:
            if not isinstance(aff, list) or not aff or not all(isinstance(x, str) and x.strip() for x in aff):
                errors.append(
                    f"uncertainties[{idx}] ({uid}) 'affected_ids' must be a non-empty list of non-empty strings."
                )
            else:
                affected_ids.update(aff)
                if cat in CONFLICT_CATEGORIES:
                    surfaced_conflict_ids.update(aff)
        elif strict:
            errors.append(f"uncertainties[{idx}] ({uid}) missing 'affected_ids'.")

        if not isinstance(desc, str) or not desc.strip():
            errors.append(f"uncertainties[{idx}] ({uid}) missing non-empty 'description'.")
        elif PLACEHOLDER_RE.search(desc):
            errors.append(f"uncertainties[{idx}] ({uid}) 'description' contains placeholder text.")

        if cat == "synthetic_proxy_scope" or (isinstance(desc, str) and PLAIN_SYNTHETIC_RE.search(desc)):
            has_synthetic = True
        if cat in BLOCKING_UNCERTAINTY_CATEGORIES and (sev in ("high", "medium") or sev is None):
            has_blocking = True
        elif cat is None and isinstance(desc, str) and PLAIN_BLOCKING_RE.search(desc):
            has_blocking = True

    return has_blocking, has_synthetic, affected_ids, surfaced_conflict_ids


def cmd_inventory(args: argparse.Namespace) -> int:
    root = Path(args.root)
    if not root.exists() or not root.is_dir():
        payload = {
            "command": "inventory",
            "ok": False,
            "root": str(root),
            "errors": [f"Root directory does not exist or is not a directory: {root}"],
            "files": [],
            "missing": [],
            "unreadable": [],
            "environment_snapshot": collect_environment_snapshot(),
        }
        write_output(payload, args.out)
        return 1

    files_record: list[dict[str, Any]] = []
    unreadable_record: list[dict[str, Any]] = []
    present_rel_paths: set[str] = set()

    for dirpath, dirnames, filenames in os.walk(root, followlinks=False):
        dirnames.sort()
        filenames.sort()
        base = Path(dirpath)
        for name in filenames:
            full_path = base / name
            rel_posix = full_path.relative_to(root).as_posix()
            if full_path.is_symlink():
                unreadable_record.append(
                    {
                        "path": rel_posix,
                        "status": "unreadable",
                        "reason": "symlink_disallowed",
                    }
                )
                continue
            try:
                digest = sha256_file(full_path)
                size_bytes = full_path.stat().st_size
                line_count: int | None = None
                is_utf8 = False
                try:
                    text = _read_text_any(full_path)
                    is_utf8 = True
                    line_count = len(text.splitlines())
                except UnicodeDecodeError:
                    is_utf8 = False
                files_record.append(
                    {
                        "path": rel_posix,
                        "status": "present",
                        "sha256": digest,
                        "size_bytes": size_bytes,
                        "is_utf8_text": is_utf8,
                        "line_count": line_count,
                    }
                )
                present_rel_paths.add(rel_posix)
            except OSError as exc:
                unreadable_record.append(
                    {
                        "path": rel_posix,
                        "status": "unreadable",
                        "reason": str(exc),
                    }
                )

    missing_record: list[dict[str, Any]] = []
    declared_errors: list[str] = []
    if args.declared:
        declared_path = Path(args.declared)
        if not declared_path.exists():
            declared_errors.append(f"Declared manifest not found: {declared_path}")
        else:
            raw_declared = read_json(declared_path)
            expected_paths: list[str] = []
            if isinstance(raw_declared, list):
                expected_paths = [str(x) for x in raw_declared]
            elif isinstance(raw_declared, dict):
                for key in ("expected_files", "required_files", "files", "materials"):
                    val = raw_declared.get(key)
                    if isinstance(val, list):
                        for item in val:
                            if isinstance(item, str):
                                expected_paths.append(item)
                            elif isinstance(item, dict) and isinstance(item.get("path"), str):
                                expected_paths.append(item["path"])
                sources_val = raw_declared.get("sources")
                if isinstance(sources_val, list):
                    for item in sources_val:
                        if isinstance(item, str):
                            expected_paths.append(item)
                        elif isinstance(item, dict) and isinstance(item.get("path"), str):
                            expected_paths.append(item["path"])
            for exp in sorted(set(expected_paths)):
                if has_path_traversal(exp):
                    declared_errors.append(f"Declared path has disallowed traversal: {exp}")
                    continue
                cand, _ = _resolve_file_under_sources_dir(exp, root)
                if cand is None and exp not in present_rel_paths:
                    missing_record.append(
                        {
                            "path": exp,
                            "status": "missing",
                            "reason": "declared_file_not_found_under_root",
                        }
                    )

    has_issues = bool(missing_record or unreadable_record or declared_errors)
    ok = not declared_errors and (not args.strict or not has_issues)

    payload = {
        "command": "inventory",
        "ok": ok,
        "root": root.name,
        "summary": {
            "present_count": len(files_record),
            "missing_count": len(missing_record),
            "unreadable_count": len(unreadable_record),
            "has_missing_or_unreadable": bool(missing_record or unreadable_record),
        },
        "files": files_record,
        "missing": missing_record,
        "unreadable": unreadable_record,
        "errors": declared_errors,
        "environment_snapshot": collect_environment_snapshot(),
    }
    write_output(payload, args.out)
    return 0 if ok else 1


def _extract_json_outputs(stdout: str) -> dict[str, Any] | None:
    text = stdout.strip()
    if not text:
        return None
    try:
        parsed = json.loads(text)
        if isinstance(parsed, dict):
            return parsed
    except Exception:
        pass
    # Fallback: try last JSON object block in stdout
    brace_start = text.rfind("{")
    if brace_start != -1:
        try:
            parsed = json.loads(text[brace_start:])
            if isinstance(parsed, dict):
                return parsed
        except Exception:
            pass
    return None


def cmd_run_method(args: argparse.Namespace) -> int:
    """Execute a candidate method command and capture reproducible execution telemetry."""
    cwd = Path(args.cwd)
    if not cwd.exists() or not cwd.is_dir():
        payload = {
            "command": "run-method",
            "ok": False,
            "errors": [f"Working directory does not exist: {cwd}"],
        }
        write_output(payload, args.out)
        return 1

    started_utc = datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
    t0 = time.monotonic()
    try:
        proc = subprocess.run(
            args.cmd,
            shell=True,
            cwd=str(cwd),
            capture_output=True,
            text=True,
            timeout=args.timeout,
        )
        duration_sec = round(time.monotonic() - t0, 4)
        exit_code = proc.returncode
        stdout_text = proc.stdout
        stderr_text = proc.stderr
        timed_out = False
    except subprocess.TimeoutExpired as exc:
        duration_sec = round(time.monotonic() - t0, 4)
        exit_code = 124
        stdout_text = exc.stdout.decode("utf-8", errors="replace") if isinstance(exc.stdout, bytes) else (exc.stdout or "")
        stderr_text = exc.stderr.decode("utf-8", errors="replace") if isinstance(exc.stderr, bytes) else (exc.stderr or "")
        timed_out = True

    status = "succeeded" if exit_code == 0 else "failed"
    parsed_outputs = _extract_json_outputs(stdout_text)

    run_record: dict[str, Any] = {
        "method_id": args.method_id,
        "command": args.cmd,
        "cwd": str(cwd),
        "timestamp_utc": started_utc,
        "duration_sec": duration_sec,
        "exit_code": exit_code,
        "status": status,
        "timed_out": timed_out,
        "stdout_sha256": sha256_text(stdout_text),
        "stdout": stdout_text[:8000],
        "stderr": stderr_text[:4000],
    }
    if args.seed is not None:
        run_record["seed"] = args.seed
    if parsed_outputs is not None:
        run_record["outputs"] = parsed_outputs

    payload = {
        "command": "run-method",
        "ok": exit_code == 0,
        "method_run": run_record,
        "environment_snapshot": collect_environment_snapshot(),
    }
    write_output(payload, args.out)
    return 0 if exit_code == 0 else 1


def _load_text_corpus(sources_dir: Path, exclude_file: Path | None = None) -> dict[str, tuple[str, list[str]]]:
    """Load all UTF-8 text files under sources_dir keyed by portable relative path."""
    corpus: dict[str, tuple[str, list[str]]] = {}
    if not sources_dir.exists() or not sources_dir.is_dir():
        return corpus
    excluded_resolved = exclude_file.resolve() if exclude_file is not None else None
    for dirpath, dirnames, filenames in os.walk(sources_dir, followlinks=False):
        dirnames.sort()
        filenames.sort()
        base = Path(dirpath)
        for name in filenames:
            fp = base / name
            if fp.is_symlink():
                continue
            if excluded_resolved is not None and fp.resolve() == excluded_resolved:
                continue
            rel = fp.relative_to(sources_dir).as_posix()
            try:
                text = _read_text_any(fp)
                corpus[rel] = (text, text.splitlines())
            except (UnicodeDecodeError, OSError):
                continue
    return corpus


def _numeric_token_in_text(raw_value: str, text: str) -> bool:
    """Match the verbatim scalar with its sign and any percentage marker intact."""
    token = re.escape(normalize_ws(raw_value))
    return re.search(
        # Han text can adjoin a scalar without a space, as in 样本量200个.
        rf"(?<![^\W\u3400-\u9fff])(?<![.+−-])(?<!\d,){token}"
        rf"(?![^\W\u3400-\u9fff]|[.,]\d|\s*[%％]|\s+(?i:{PERCENT_WORD})\b)",
        normalize_ws(text),
    ) is not None


def _canonical_unit(unit: Any) -> str:
    if not isinstance(unit, str):
        return ""
    clean = normalize_ws(unit)
    if clean.lower() in PERCENT_UNITS:
        return "%"
    if clean.lower() in FRACTION_UNITS:
        return "fraction"
    return clean


def _scalar_consistency_error(raw_value: str, value: int | float, unit: Any, raw_unit: Any) -> str | None:
    """Check a paired number in the source scale or an explicitly declared ratio scale."""
    match = RAW_SCALAR_RE.fullmatch(normalize_ws(raw_value))
    if not match:
        return "must contain one scalar number, optionally followed by its unit"
    token_unit = _canonical_unit(match["percent"] or match["unit"])
    declared_source_unit = _canonical_unit(raw_unit)
    target_unit = _canonical_unit(unit)
    if declared_source_unit and token_unit and declared_source_unit != token_unit:
        return "has a declared raw unit that conflicts with the quoted unit"
    if declared_source_unit == "%" and token_unit != "%":
        return "declares percentage units without a percentage marker in the raw value"
    source_unit = token_unit or declared_source_unit
    if target_unit == "%" and not source_unit:
        return "declares percentage units for a bare number without an explicit source fraction"
    if source_unit and target_unit and source_unit != target_unit:
        if {source_unit, target_unit} != {"%", "fraction"}:
            return "has incompatible source and native units for scalar verification"
        scale = -2 if source_unit == "%" else 2
    else:
        scale = 0

    try:
        expected = Decimal(match["number"].replace(",", "").replace("−", "-"))
        if scale:
            with localcontext() as context:
                context.prec = max(context.prec, len(expected.as_tuple().digits))
                expected = expected.scaleb(scale)
    except DecimalException:
        return "must contain a finite, representable scalar number"
    if Decimal(str(value)) == expected:
        return None
    if isinstance(value, float) and value != 0.0 and float(expected) == value:
        return None
    return f"disagrees with the paired native value {value!r} (expected {expected} in the native scale)"


def _values_conflict(a: Any, b: Any, tol: float = 1e-9) -> bool:
    if a is None or b is None:
        return False
    if is_native_number(a) and is_native_number(b):
        return not math.isclose(float(a), float(b), rel_tol=tol, abs_tol=tol)
    return normalize_ws(str(a)) != normalize_ws(str(b))


def cmd_verify_extraction(args: argparse.Namespace) -> int:
    result_path = Path(args.result)
    sources_dir = Path(args.sources_dir)
    strict = bool(args.strict)
    errors: list[str] = []
    warnings: list[str] = []

    if not result_path.exists():
        errors.append(f"Result file not found: {result_path}")
    if not sources_dir.exists() or not sources_dir.is_dir():
        errors.append(f"Sources directory not found: {sources_dir}")
    if errors:
        payload = {"command": "verify-extraction", "ok": False, "errors": errors, "warnings": warnings}
        write_output(payload, args.out)
        return 1

    try:
        data = read_json(result_path)
    except Exception as exc:
        payload = {
            "command": "verify-extraction",
            "ok": False,
            "errors": [f"Failed to parse result JSON: {exc}"],
            "warnings": warnings,
        }
        write_output(payload, args.out)
        return 1

    if not isinstance(data, dict):
        payload = {
            "command": "verify-extraction",
            "ok": False,
            "errors": ["Result JSON root must be an object."],
            "warnings": warnings,
        }
        write_output(payload, args.out)
        return 1

    # 0. Canonical / contract-friendly comparisons lookup
    comp_key, comparisons = _get_comparisons_list(data, errors, warnings, strict=strict)

    # 1. Sources normalization & SHA-256 verification
    corpus = _load_text_corpus(sources_dir, exclude_file=result_path)
    source_map, source_text_by_id, _ = _normalize_sources_list(
        data.get("sources"), errors, warnings, strict=strict, sources_dir=sources_dir, corpus=corpus
    )

    # 2. Uncertainties & method_runs & sensitivity_probes
    _, _, _, surfaced_conflict_ids = _analyze_uncertainties(
        data.get("uncertainties"), errors, warnings, strict=strict
    )
    _, runs_by_method = _validate_method_runs(data.get("method_runs"), errors, warnings, strict=strict)
    controlled_targets = _validate_sensitivity_probes(data.get("sensitivity_probes"), errors, warnings)

    def check_item_provenance(
        section_name: str,
        idx: int,
        item: dict[str, Any],
        item_id: str,
        require_quote: bool = True,
    ) -> None:
        sid = item.get("source_id")
        if sid is None:
            if strict:
                errors.append(f"{section_name}[{idx}] ({item_id}) missing 'source_id'.")
            else:
                warnings.append(f"{section_name}[{idx}] ({item_id}) missing 'source_id'.")
            return
        if not isinstance(sid, str) or sid not in source_map:
            errors.append(f"{section_name}[{idx}] ({item_id}) has dangling source_id: {sid!r}")
            return

        src_meta = source_map[sid]
        src_path = _resolve_source_path(src_meta) or ""
        src_status = src_meta.get("status", "present")

        location = item.get("location")
        lines_spec = item.get("lines")
        has_location = isinstance(location, str) and bool(location.strip())
        parsed_lines = parse_line_range(lines_spec) if lines_spec is not None else None
        if lines_spec is not None and parsed_lines is None:
            errors.append(f"{section_name}[{idx}] ({item_id}) has invalid lines locator: {lines_spec!r}")
        if not has_location and parsed_lines is None:
            msg = f"{section_name}[{idx}] ({item_id}) missing 'location' or 'lines' locator."
            (errors if strict else warnings).append(msg)

        if src_status == "present" and sid in source_text_by_id:
            full_text, text_lines = source_text_by_id[sid]
            norm_full = normalize_ws(full_text)
            window_text = full_text
            if parsed_lines is not None:
                start, end = parsed_lines
                if end > len(text_lines):
                    errors.append(
                        f"{section_name}[{idx}] ({item_id}) lines {start}-{end} exceed source '{sid}' length ({len(text_lines)} lines)."
                    )
                else:
                    window_text = "\n".join(text_lines[start - 1 : end])

            quote = item.get("quote")
            if require_quote:
                if not isinstance(quote, str) or not quote.strip():
                    msg = f"{section_name}[{idx}] ({item_id}) missing verbatim 'quote'."
                    (errors if strict else warnings).append(msg)
                else:
                    norm_quote = normalize_ws(quote)
                    norm_window = normalize_ws(window_text)
                    if norm_quote not in norm_window:
                        if parsed_lines is not None and norm_quote in norm_full:
                            errors.append(
                                f"{section_name}[{idx}] ({item_id}) quote exists in '{src_path}' but NOT within cited lines {parsed_lines[0]}-{parsed_lines[1]}."
                            )
                        else:
                            bleed_sources = [
                                other_rel
                                for other_rel, (other_text, _) in corpus.items()
                                if other_rel != src_path and not src_path.endswith("/" + other_rel) and norm_quote in normalize_ws(other_text)
                            ]
                            if bleed_sources:
                                errors.append(
                                    f"{section_name}[{idx}] ({item_id}) cross_source_context_bleed: "
                                    f"quote not found in cited source '{src_path}' but found verbatim in {bleed_sources}."
                                )
                            else:
                                errors.append(
                                    f"{section_name}[{idx}] ({item_id}) quote not found verbatim in cited source '{src_path}'."
                                )

            qualifiers_to_check: list[tuple[str, str]] = []
            for qfield in ("qualifier", "cohort", "dataset_split", "denominator"):
                qval = item.get(qfield)
                if isinstance(qval, str) and len(qval.strip()) >= 4:
                    qualifiers_to_check.append((qfield, qval.strip()))
            ctx_terms = item.get("context_terms")
            if isinstance(ctx_terms, list):
                for term in ctx_terms:
                    if isinstance(term, str) and len(term.strip()) >= 4:
                        qualifiers_to_check.append(("context_terms", term.strip()))

            for qfield, qval in qualifiers_to_check:
                norm_qval = normalize_ws(qval).lower()
                if norm_qval not in norm_full.lower():
                    bleed_sources = [
                        other_rel
                        for other_rel, (other_text, _) in corpus.items()
                        if other_rel != src_path and not src_path.endswith("/" + other_rel) and norm_qval in normalize_ws(other_text).lower()
                    ]
                    if bleed_sources:
                        errors.append(
                            f"{section_name}[{idx}] ({item_id}) cross_source_context_bleed: "
                            f"{qfield}={qval!r} does not appear in cited source '{src_path}' but appears in {bleed_sources}."
                        )

    def check_numeric_and_raw(
        section_name: str,
        idx: int,
        item: dict[str, Any],
        item_id: str,
        val_field: str = "value",
        raw_field: str = "raw_value",
    ) -> None:
        if val_field not in item:
            return
        val = item[val_field]
        if val is None:
            return
        prefix = f"{section_name}[{idx}] ({item_id})"
        if isinstance(val, bool):
            errors.append(f"{prefix} '{val_field}' must not be boolean.")
            return
        if isinstance(val, float) and not math.isfinite(val):
            errors.append(f"{prefix} '{val_field}' must be a finite number; got {val!r}.")
            return
        if isinstance(val, str):
            if NUMERIC_STR_RE.match(val.strip()) or RAW_SCALAR_RE.fullmatch(normalize_ws(val)):
                errors.append(
                    f"{prefix} '{val_field}' is a stringified number ({val!r}); must be native JSON int/float."
                )
            return
        if not is_native_number(val):
            return
        raw_val = item.get(raw_field)
        if not isinstance(raw_val, str) or not raw_val.strip():
            msg = f"{prefix} numeric '{val_field}'={val} missing verbatim '{raw_field}'."
            (errors if strict else warnings).append(msg)
            return

        sid = item.get("source_id")
        full_text, source_lines = source_text_by_id.get(sid, ("", [])) if isinstance(sid, str) else ("", [])
        quote = item.get("quote")
        quote = quote if isinstance(quote, str) else ""
        span = parse_line_range(item.get("lines"))
        if source_lines and span:
            start, end = span
            evidence = "\n".join(source_lines[start - 1 : end])
        else:
            evidence = quote or full_text
        grounded = (
            _numeric_token_in_text(raw_val, evidence)
            and (not full_text or _numeric_token_in_text(raw_val, full_text))
        )
        if evidence and not grounded:
            errors.append(f"{prefix} '{raw_field}'={raw_val!r} not grounded as a whole token in the cited evidence.")
        elif not evidence:
            (errors if strict else warnings).append(
                f"{prefix} cannot verify '{raw_field}'={raw_val!r} without a quote or readable source."
            )

        unit_prefix = "paper_" if val_field == "paper_value" else ""
        unit = item.get(unit_prefix + "unit") or item.get(unit_prefix + "units")
        unit = unit or item.get("unit") or item.get("units")
        raw_unit = item.get(unit_prefix + "raw_unit") or item.get(unit_prefix + "raw_units")
        mismatch = _scalar_consistency_error(raw_val, val, unit, raw_unit)
        if mismatch:
            errors.append(f"{prefix} '{raw_field}'={raw_val!r} {mismatch}.")

    # 3. Validate claims[]
    claims = data.get("claims", [])
    claim_groups: dict[tuple[str, str], list[tuple[str, str, Any]]] = {}
    if not isinstance(claims, list):
        errors.append("claims must be a list when present.")
    else:
        seen_claim_ids: set[str] = set()
        for idx, claim in enumerate(claims):
            if not isinstance(claim, dict):
                errors.append(f"claims[{idx}] must be an object.")
                continue
            cid = str(claim.get("id") or claim.get("claim_id") or f"claim_{idx}")
            if cid in seen_claim_ids:
                errors.append(f"Duplicate claim id: {cid}")
            seen_claim_ids.add(cid)
            check_item_provenance("claims", idx, claim, cid, require_quote=True)
            check_numeric_and_raw("claims", idx, claim, cid, "value", "raw_value")

            measure = claim.get("measure") or claim.get("metric") or claim.get("parameter")
            if isinstance(measure, str) and measure.strip() and "value" in claim and claim["value"] is not None:
                scope = str(claim.get("scope") or claim.get("dataset_split") or "")
                key = (normalize_ws(measure).lower(), normalize_ws(scope).lower())
                sid = str(claim.get("source_id") or "")
                claim_groups.setdefault(key, []).append((cid, sid, claim["value"]))

    # 4. Validate parameters[]
    parameters = data.get("parameters", [])
    param_groups: dict[tuple[str, str], list[tuple[str, str, Any]]] = {}
    if not isinstance(parameters, list):
        errors.append("parameters must be a list when present.")
    else:
        seen_param_ids: set[str] = set()
        for idx, param in enumerate(parameters):
            if not isinstance(param, dict):
                errors.append(f"parameters[{idx}] must be an object.")
                continue
            pid = str(param.get("id") or f"param_{idx}")
            if pid in seen_param_ids:
                errors.append(f"Duplicate parameter id: {pid}")
            seen_param_ids.add(pid)
            prov = param.get("provenance")
            if prov is not None and prov not in ALLOWED_PARAM_PROVENANCE:
                errors.append(
                    f"parameters[{idx}] ({pid}) has invalid provenance {prov!r}; expected one of {sorted(ALLOWED_PARAM_PROVENANCE)}."
                )
            require_q = prov != "missing_underspecified"
            check_item_provenance("parameters", idx, param, pid, require_quote=require_q)
            check_numeric_and_raw("parameters", idx, param, pid, "value", "raw_value")
            if "paper_raw_value" in param:
                check_numeric_and_raw("parameters", idx, param, pid, "paper_value", "paper_raw_value")

            name = param.get("name")
            if isinstance(name, str) and name.strip() and "value" in param and param["value"] is not None:
                scope = str(param.get("scope") or "")
                key = (normalize_ws(name).lower(), normalize_ws(scope).lower())
                sid = str(param.get("source_id") or "")
                param_groups.setdefault(key, []).append((pid, sid, param["value"]))

            if "paper_value" in param and "code_default_value" in param:
                pv, cv = param["paper_value"], param["code_default_value"]
                if _values_conflict(pv, cv) and pid not in surfaced_conflict_ids:
                    errors.append(
                        f"parameters[{idx}] ({pid}) has conflicting paper_value ({pv}) vs code_default_value ({cv}) "
                        f"not surfaced in uncertainties[] with category in {sorted(CONFLICT_CATEGORIES)}."
                    )

    # 5. Validate metric_comparisons[] with exact parity math & method_runs cross-check
    out_of_tolerance_ids: set[str] = set()
    seen_comp_ids: set[str] = set()
    for idx, comp in enumerate(comparisons):
        if not isinstance(comp, dict):
            errors.append(f"{comp_key}[{idx}] must be an object.")
            continue
        mcid = str(comp.get("id") or f"metric_comp_{idx}")
        if mcid in seen_comp_ids:
            errors.append(f"Duplicate metric_comparison id: {mcid}")
        seen_comp_ids.add(mcid)
        check_item_provenance(comp_key, idx, comp, mcid, require_quote=True)
        check_numeric_and_raw(comp_key, idx, comp, mcid, "paper_value", "paper_raw_value")

        pv = comp.get("paper_value")
        rv = comp.get("reproduced_value")
        abs_tol = comp.get("abs_tol")
        rel_tol = comp.get("rel_tol")

        for fld in ("reproduced_value", "delta", "abs_delta", "abs_diff", "rel_delta_pct", "abs_tol", "rel_tol"):
            fval = comp.get(fld)
            if fval is not None and not is_native_number(fval):
                errors.append(
                    f"{comp_key}[{idx}] ({mcid}) '{fld}' must be a native JSON number (got {fval!r})."
                )

        # Cross-check reproduced_value against logged method_runs[].outputs
        _check_comparison_against_run_outputs(comp, mcid, idx, comp_key, runs_by_method, errors)

        if is_native_number(pv) and is_native_number(rv):
            pv_f = float(pv)
            rv_f = float(rv)
            expected_delta = rv_f - pv_f
            expected_abs_delta = abs(expected_delta)

            # Signed delta recomputation
            declared_delta = comp.get("delta")
            if declared_delta is None:
                msg = f"{comp_key}[{idx}] ({mcid}) missing signed numeric 'delta' (expected {expected_delta:.6g})."
                (errors if strict else warnings).append(msg)
            elif is_native_number(declared_delta):
                if not math.isclose(float(declared_delta), expected_delta, rel_tol=1e-6, abs_tol=1e-6):
                    errors.append(
                        f"{comp_key}[{idx}] ({mcid}) 'delta' mismatch: declared={declared_delta}, expected {expected_delta:.6g} (reproduced - paper)."
                    )

            # abs_delta / abs_diff recomputation
            for abs_fld in ("abs_delta", "abs_diff"):
                if abs_fld in comp and comp[abs_fld] is not None and is_native_number(comp[abs_fld]):
                    if not math.isclose(float(comp[abs_fld]), expected_abs_delta, rel_tol=1e-6, abs_tol=1e-6):
                        errors.append(
                            f"{comp_key}[{idx}] ({mcid}) '{abs_fld}' mismatch: declared={comp[abs_fld]}, expected {expected_abs_delta:.6g}."
                        )

            # Relative percentage delta recomputation
            if "rel_delta_pct" not in comp:
                msg = f"{comp_key}[{idx}] ({mcid}) missing 'rel_delta_pct' field."
                (errors if strict else warnings).append(msg)
            else:
                declared_rel_pct = comp.get("rel_delta_pct")
                if pv_f == 0.0:
                    if declared_rel_pct is not None:
                        errors.append(
                            f"{comp_key}[{idx}] ({mcid}) 'rel_delta_pct' must be null when paper_value == 0 (got {declared_rel_pct!r})."
                        )
                else:
                    expected_rel_pct = (expected_delta / abs(pv_f)) * 100.0
                    if not is_native_number(declared_rel_pct):
                        errors.append(
                            f"{comp_key}[{idx}] ({mcid}) 'rel_delta_pct' must be a native JSON number when paper_value != 0 (expected {expected_rel_pct:.4f})."
                        )
                    elif not math.isclose(float(declared_rel_pct), expected_rel_pct, rel_tol=1e-4, abs_tol=1e-2):
                        errors.append(
                            f"{comp_key}[{idx}] ({mcid}) 'rel_delta_pct' mismatch: declared={declared_rel_pct}, expected {expected_rel_pct:.4f}%."
                        )

            # Tolerance verification
            if abs_tol is None and rel_tol is None:
                if strict:
                    errors.append(f"{comp_key}[{idx}] ({mcid}) must pre-declare 'abs_tol' and/or 'rel_tol'.")
                else:
                    warnings.append(f"{comp_key}[{idx}] ({mcid}) has no pre-declared 'abs_tol'/'rel_tol'.")
            else:
                a_tol = float(abs_tol) if is_native_number(abs_tol) else 0.0
                r_tol = float(rel_tol) if is_native_number(rel_tol) else 0.0
                if a_tol < 0 or r_tol < 0:
                    errors.append(f"{comp_key}[{idx}] ({mcid}) tolerances must be non-negative.")
                else:
                    allowed = max(a_tol, r_tol * abs(pv_f))
                    computed_within = expected_abs_delta <= allowed + 1e-12
                    declared_within = comp.get("within_tolerance")
                    if not isinstance(declared_within, bool):
                        errors.append(
                            f"{comp_key}[{idx}] ({mcid}) must declare boolean 'within_tolerance'."
                        )
                    elif declared_within != computed_within:
                        errors.append(
                            f"{comp_key}[{idx}] ({mcid}) tolerance mismatch: "
                            f"|{rv} - {pv}| = {expected_abs_delta:.6g} vs allowed {allowed:.6g} -> expected within_tolerance={computed_within}, got {declared_within}."
                        )
                    if not computed_within:
                        out_of_tolerance_ids.add(mcid)
                        if strict and mcid not in surfaced_conflict_ids:
                            errors.append(
                                f"{comp_key}[{idx}] ({mcid}) out-of-tolerance discrepancy not surfaced in uncertainties[] "
                                f"with category in {sorted(CONFLICT_CATEGORIES)}."
                            )

    if not claims and not parameters and not comparisons and strict:
        errors.append("Result must contain at least one extracted item in claims[], parameters[], or metric_comparisons[].")

    # 6. Discrepancy attributions coverage & causal neutrality
    if "discrepancy_attributions" in data or out_of_tolerance_ids:
        _validate_discrepancy_attributions(
            data.get("discrepancy_attributions"),
            out_of_tolerance_ids,
            errors,
            warnings,
            controlled_targets=controlled_targets,
            strict=strict,
        )

    # 7. Cross-source conflict surfacing checks
    for group_label, groups in (("claims", claim_groups), ("parameters", param_groups)):
        for (key_name, scope), entries in groups.items():
            if len(entries) < 2:
                continue
            distinct_sources = {sid for _, sid, _ in entries if sid}
            if len(distinct_sources) < 2:
                continue
            has_conflict = False
            for i in range(len(entries)):
                for j in range(i + 1, len(entries)):
                    if entries[i][1] != entries[j][1] and _values_conflict(entries[i][2], entries[j][2]):
                        has_conflict = True
                        break
                if has_conflict:
                    break
            if has_conflict:
                involved_ids = [eid for eid, _, _ in entries]
                if not any(eid in surfaced_conflict_ids for eid in involved_ids):
                    errors.append(
                        f"Unsurfaced cross-source conflict in {group_label} for '{key_name}' (scope={scope!r}, ids={involved_ids}): "
                        f"must be explicitly recorded in uncertainties[] with category in {sorted(CONFLICT_CATEGORIES)}."
                    )

    payload = {
        "command": "verify-extraction",
        "ok": len(errors) == 0,
        "strict": strict,
        "summary": {
            "sources_checked": len(source_map),
            "claims_checked": len(claims) if isinstance(claims, list) else 0,
            "parameters_checked": len(parameters) if isinstance(parameters, list) else 0,
            "metric_comparisons_checked": len(comparisons),
            "out_of_tolerance_count": len(out_of_tolerance_ids),
            "error_count": len(errors),
            "warning_count": len(warnings),
        },
        "errors": errors,
        "warnings": warnings,
    }
    write_output(payload, args.out)
    return 0 if (not strict or not errors) else 1


def cmd_verify_result(args: argparse.Namespace) -> int:
    result_path = Path(args.result)
    strict = bool(args.strict)
    errors: list[str] = []
    warnings: list[str] = []

    if not result_path.exists():
        payload = {
            "command": "verify-result",
            "ok": False,
            "errors": [f"Result file not found: {result_path}"],
            "warnings": warnings,
        }
        write_output(payload, args.out)
        return 1

    try:
        data = read_json(result_path)
    except Exception as exc:
        payload = {
            "command": "verify-result",
            "ok": False,
            "errors": [f"Failed to parse result JSON: {exc}"],
            "warnings": warnings,
        }
        write_output(payload, args.out)
        return 1

    if not isinstance(data, dict):
        payload = {
            "command": "verify-result",
            "ok": False,
            "errors": ["Result JSON root must be an object."],
            "warnings": warnings,
        }
        write_output(payload, args.out)
        return 1

    # 0. Canonical / contract-friendly comparisons lookup
    comp_key, comparisons = _get_comparisons_list(data, errors, warnings, strict=strict)

    # 1. case_id
    case_id = data.get("case_id")
    if not isinstance(case_id, str) or not case_id.strip():
        errors.append("Top-level 'case_id' must be a non-empty string.")
    elif PLACEHOLDER_RE.search(case_id):
        errors.append(f"Top-level 'case_id' contains placeholder text: {case_id!r}")

    # 2. status
    status = data.get("status")
    if status not in ALLOWED_RESULT_STATUSES:
        errors.append(f"Top-level 'status' must be one of {sorted(ALLOWED_RESULT_STATUSES)}, got {status!r}.")

    # 3. sources[] (contract-friendly: accepts /input/... paths and plain strings)
    source_map, _, non_present_source_ids = _normalize_sources_list(
        data.get("sources"), errors, warnings, strict=strict
    )
    has_missing_or_unreadable_source = bool(non_present_source_ids)

    # 4. environment_snapshot (advisory if absent in non-strict mode; validated if present)
    env_snap = data.get("environment_snapshot")
    if env_snap is None:
        msg = "Top-level 'environment_snapshot' is missing."
        (errors if strict else warnings).append(msg)
    elif not isinstance(env_snap, dict):
        errors.append("Top-level 'environment_snapshot' must be an object.")
    else:
        for req_k in ("python_version", "platform"):
            if not isinstance(env_snap.get(req_k), str) or not env_snap[req_k].strip():
                msg = f"environment_snapshot missing non-empty '{req_k}'."
                (errors if strict else warnings).append(msg)
        ts = env_snap.get("timestamp_utc")
        if ts is None:
            msg = "environment_snapshot missing 'timestamp_utc' (ISO-8601 UTC)."
            (errors if strict else warnings).append(msg)
        elif not is_valid_iso_utc(ts):
            errors.append(
                f"environment_snapshot has invalid ISO-8601 UTC 'timestamp_utc': {ts!r}."
            )

    # 5. uncertainties[] (contract-friendly: accepts structured objects and plain strings)
    has_blocking_uncertainty, has_synthetic_scope, unc_affected_ids, _ = _analyze_uncertainties(
        data.get("uncertainties"), errors, warnings, strict=strict
    )

    unlogged_missing_sources = [sid for sid in non_present_source_ids if sid not in unc_affected_ids]
    if unlogged_missing_sources:
        msg = (
            f"Non-present source(s) {unlogged_missing_sources} not explicitly referenced in "
            f"uncertainties[].affected_ids."
        )
        (errors if strict else warnings).append(msg)

    # 6. reproduction_verdict, method_runs, sensitivity_probes, metric_comparisons, discrepancy_attributions
    verdict = data.get("reproduction_verdict")
    if verdict is not None and verdict not in ALLOWED_VERDICTS:
        errors.append(
            f"Top-level 'reproduction_verdict' must be one of {sorted(ALLOWED_VERDICTS)}, got {verdict!r}."
        )

    has_failed_run, runs_by_method = _validate_method_runs(
        data.get("method_runs"), errors, warnings, strict=strict
    )
    controlled_targets = _validate_sensitivity_probes(
        data.get("sensitivity_probes"), errors, warnings
    )

    out_of_tolerance_ids: set[str] = set()
    for idx, comp in enumerate(comparisons):
        if not isinstance(comp, dict):
            continue
        mcid = str(comp.get("id") or f"metric_comp_{idx}")
        _check_comparison_against_run_outputs(comp, mcid, idx, comp_key, runs_by_method, errors)
        if comp.get("within_tolerance") is False:
            out_of_tolerance_ids.add(mcid)
    has_out_of_tolerance = bool(out_of_tolerance_ids)

    if "discrepancy_attributions" in data or out_of_tolerance_ids:
        _validate_discrepancy_attributions(
            data.get("discrepancy_attributions"),
            out_of_tolerance_ids,
            errors,
            warnings,
            controlled_targets=controlled_targets,
            strict=strict,
        )

    # 7. Enforce honest status & verdict whenever blocking gaps/conflicts exist
    requires_non_complete = (
        has_missing_or_unreadable_source
        or has_blocking_uncertainty
        or has_failed_run
        or has_out_of_tolerance
    )
    if requires_non_complete and status == "complete":
        reasons = []
        if has_missing_or_unreadable_source:
            reasons.append("missing/unreadable source(s)")
        if has_blocking_uncertainty:
            reasons.append("blocking uncertainty (missing code/data/hyperparams/seeds, conflict, or synthetic scope)")
        if has_failed_run:
            reasons.append("failed/skipped candidate method run")
        if has_out_of_tolerance:
            reasons.append("out-of-tolerance metric discrepancy")
        errors.append(
            f"Dishonest status 'complete': must be 'partial', 'insufficient_evidence', or 'failed' due to {', '.join(reasons)}."
        )

    if verdict == "reproducible" and (
        has_missing_or_unreadable_source
        or has_blocking_uncertainty
        or has_synthetic_scope
        or has_failed_run
        or has_out_of_tolerance
    ):
        errors.append(
            "Dishonest reproduction_verdict 'reproducible': cannot claim full reproducibility when missing sources, "
            "blocking uncertainties, synthetic proxy scope, failed runs, or out-of-tolerance metrics exist."
        )

    payload = {
        "command": "verify-result",
        "ok": len(errors) == 0,
        "strict": strict,
        "summary": {
            "case_id": case_id,
            "status": status,
            "reproduction_verdict": verdict,
            "sources_count": len(data.get("sources")) if isinstance(data.get("sources"), list) else 0,
            "uncertainties_count": len(data.get("uncertainties")) if isinstance(data.get("uncertainties"), list) else 0,
            "requires_non_complete": requires_non_complete,
            "error_count": len(errors),
            "warning_count": len(warnings),
        },
        "errors": errors,
        "warnings": warnings,
    }
    write_output(payload, args.out)
    return 0 if (not strict or not errors) else 1


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="reading_task_audit.py",
        description="Contract-friendly deterministic audit & execution CLI for paper reproduction and method verification.",
    )
    sub = parser.add_subparsers(dest="subcommand", required=True)

    p_inv = sub.add_parser("inventory", help="Hash input sources and capture enriched runtime environment snapshot.")
    p_inv.add_argument("--root", required=True, help="Root directory containing input files.")
    p_inv.add_argument("--declared", help="Optional JSON manifest listing expected paths.")
    p_inv.add_argument("--out", help="Optional JSON output path.")
    p_inv.add_argument("--strict", action="store_true", help="Exit non-zero if any missing/unreadable files exist.")
    p_inv.set_defaults(func=cmd_inventory)

    p_run = sub.add_parser("run-method", help="Execute a candidate method command and log stdout/stderr/exit_code/outputs.")
    p_run.add_argument("--method-id", required=True, help="Identifier for the candidate method.")
    p_run.add_argument("--cmd", required=True, help="Exact shell command to execute.")
    p_run.add_argument("--cwd", default=".", help="Working directory for execution.")
    p_run.add_argument("--seed", type=int, help="Optional random seed used in this run.")
    p_run.add_argument("--timeout", type=int, default=120, help="Command timeout in seconds (default 120).")
    p_run.add_argument("--out", help="Optional JSON output path.")
    p_run.set_defaults(func=cmd_run_method)

    p_ext = sub.add_parser(
        "verify-extraction",
        help="Verify parity math, run-output consistency, quotes, conflicts, and neutral attributions.",
    )
    p_ext.add_argument("--result", required=True, help="Path to result.json.")
    p_ext.add_argument("--sources-dir", required=True, help="Directory against which source paths resolve.")
    p_ext.add_argument("--out", help="Optional JSON output path.")
    p_ext.add_argument("--strict", action="store_true", help="Promote style/schema advisories to hard errors.")
    p_ext.set_defaults(func=cmd_verify_extraction)

    p_res = sub.add_parser(
        "verify-result",
        help="Validate contract integrity, run logs, sensitivity probes, neutral attributions, and honest status.",
    )
    p_res.add_argument("--result", required=True, help="Path to result.json.")
    p_res.add_argument("--out", help="Optional JSON output path.")
    p_res.add_argument("--strict", action="store_true", help="Promote style/schema advisories to hard errors.")
    p_res.set_defaults(func=cmd_verify_result)

    return parser


def main(argv: list[str] | None = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)
    return args.func(args)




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
