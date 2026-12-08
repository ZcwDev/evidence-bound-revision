#!/usr/bin/env python3
"""Pure Python 3 stdlib verification & metadata-governance CLI for scientific file libraries.

Subcommands:
  inventory       Scan a directory tree, hash regular files (SHA-256), group exact
                  duplicates by content hash, flag same-name/different-hash conflicts,
                  and honestly record unreadable paths or symlinks.
  normalize-meta  Canonicalize bibliographic metadata to clean BibTeX and CSL-JSON
                  (author names, DOI/arXiv/PMID, protected acronyms {DNA}/{LLM}) with
                  zero fabricated fields and fabricated DOI/year detection.
  verify-archive  Verify archived file existence and SHA-256 integrity, detect silent
                  source drops, byte-duplicate waste on disk, nested archive/archive/
                  loops, broken manifest/SHA256SUMS paths, lifecycle/attachment links,
                  and fabricated bibliographic identifiers.
  verify-result   Contract-friendly validation of final result.json (honoring native
                  output_contract, /input/... paths, and flexible sources/uncertainties
                  shapes) while catching dishonest status, unbundled recovery scripts,
                  fabricated DOIs/years, broken manifest paths, and relation drift.

All verification subcommands are non-blocking by default (exit 0 with structured JSON
report) so callers never stall on schema friction; pass --strict to exit 1 on errors.
"""
from __future__ import annotations

import argparse
from collections import defaultdict
from datetime import datetime, timezone
import hashlib
import json
import os
from pathlib import Path
import re
import stat
import sys
from typing import Any, Dict, List, Optional, Set, Tuple

# Ensure sibling Skill root (containing bibmeta.py) is importable from any working directory.
_SKILL_ROOT = Path(__file__).resolve().parent.parent
if str(_SKILL_ROOT) not in sys.path:
    sys.path.insert(0, str(_SKILL_ROOT))

import bibmeta  # noqa: E402


CHUNK_SIZE = 1024 * 1024
VALID_RESULT_STATUSES = {"completed", "complete", "partial", "failed", "blocked"}
VALID_VERSION_RELATIONS = {"supersedes", "observed_version_order"}
VALID_LIFECYCLE_RELATIONS = {
    "supersedes",
    "observed_version_order",
    "preprint_to_published",
    "erratum_of",
    "corrigendum_of",
    "retraction_of",
}
_UNBUNDLED_SCRIPT_RE = re.compile(
    r"(?<![A-Za-z0-9_./-])((?:/skills/weekly-skill/)?(?:scripts/)?(?:library_verify|archive|handoff|bibmeta)\.py)(?![A-Za-z0-9_-])"
)


def sha256_file(path: Path) -> str:
    """Compute SHA-256 hex digest of a regular file without following symlinks."""
    flags = os.O_RDONLY
    if hasattr(os, "O_NOFOLLOW"):
        flags |= os.O_NOFOLLOW
    fd = os.open(str(path), flags)
    try:
        st = os.fstat(fd)
        if not stat.S_ISREG(st.st_mode):
            raise ValueError(f"Not a regular file: {path}")
        digest = hashlib.sha256()
        with os.fdopen(fd, "rb", closefd=False) as stream:
            for chunk in iter(lambda: stream.read(CHUNK_SIZE), b""):
                digest.update(chunk)
        return digest.hexdigest()
    finally:
        os.close(fd)


def format_mtime_iso(mtime_sec: float) -> str:
    return datetime.fromtimestamp(mtime_sec, tz=timezone.utc).isoformat()


def _safe_rel_posix(path: Path, root: Path) -> str:
    try:
        return path.relative_to(root).as_posix()
    except ValueError:
        return path.as_posix()


def run_inventory(root: Path) -> Dict[str, Any]:
    root = Path(root).resolve()
    if not root.exists():
        raise FileNotFoundError(f"Inventory root does not exist: {root}")
    if not root.is_dir():
        raise NotADirectoryError(f"Inventory root is not a directory: {root}")

    files: List[Dict[str, Any]] = []
    unreadable: List[Dict[str, Any]] = []
    issues: List[Dict[str, Any]] = []

    def on_walk_error(err: OSError) -> None:
        raw = getattr(err, "filename", None) or str(root)
        rel = _safe_rel_posix(Path(raw), root)
        record = {
            "path": rel,
            "reason": "directory_unreadable",
            "error": str(err),
            "recovery": "Verify directory read/execute permissions and obtain a readable copy.",
        }
        unreadable.append(record)
        issues.append(record)

    for dirpath, dirnames, filenames in os.walk(
        str(root), topdown=True, onerror=on_walk_error, followlinks=False
    ):
        dirnames.sort()
        filenames.sort()
        current_dir = Path(dirpath)

        kept_dirs: List[str] = []
        for dname in dirnames:
            dpath = current_dir / dname
            rel = _safe_rel_posix(dpath, root)
            try:
                dst = os.lstat(dpath)
            except OSError as exc:
                record = {
                    "path": rel,
                    "reason": "directory_stat_failed",
                    "error": str(exc),
                    "recovery": "Inspect directory metadata/permissions and obtain a readable copy.",
                }
                unreadable.append(record)
                issues.append(record)
                continue
            if stat.S_ISLNK(dst.st_mode) or not stat.S_ISDIR(dst.st_mode):
                issues.append(
                    {
                        "path": rel,
                        "reason": "symlink_or_nonregular_dir",
                        "error": "Symlinked or non-directory entry not traversed",
                        "recovery": "Verify real target location and supply the target directory directly if in scope.",
                    }
                )
                continue
            kept_dirs.append(dname)
        dirnames[:] = kept_dirs

        for fname in filenames:
            fpath = current_dir / fname
            rel = _safe_rel_posix(fpath, root)
            try:
                st = os.lstat(fpath)
            except OSError as exc:
                record = {
                    "path": rel,
                    "reason": "file_stat_failed",
                    "error": str(exc),
                    "recovery": "Check file permissions or filesystem health and obtain an intact copy.",
                }
                unreadable.append(record)
                issues.append(record)
                continue

            if not stat.S_ISREG(st.st_mode):
                issues.append(
                    {
                        "path": rel,
                        "reason": "symlink_or_nonregular",
                        "error": "Symlink or non-regular file skipped safely",
                        "recovery": "Resolve symlink target manually and supply the regular file if in scope.",
                    }
                )
                continue

            try:
                digest = sha256_file(fpath)
            except (OSError, ValueError) as exc:
                record = {
                    "path": rel,
                    "reason": type(exc).__name__,
                    "error": str(exc),
                    "size_bytes": st.st_size,
                    "mtime_ns": st.st_mtime_ns,
                    "mtime_iso": format_mtime_iso(st.st_mtime),
                    "recovery": "Grant read permission or obtain an intact copy from the file owner.",
                }
                unreadable.append(record)
                issues.append(record)
                continue

            parent_rel = Path(rel).parent.as_posix()
            if parent_rel == ".":
                parent_rel = ""

            files.append(
                {
                    "relative_path": rel,
                    "filename": fname,
                    "parent_dir": parent_rel,
                    "extension": Path(fname).suffix.lower(),
                    "size_bytes": st.st_size,
                    "mtime_ns": st.st_mtime_ns,
                    "mtime_iso": format_mtime_iso(st.st_mtime),
                    "sha256": digest,
                }
            )

    by_hash: Dict[str, List[Dict[str, Any]]] = defaultdict(list)
    by_name: Dict[str, List[Dict[str, Any]]] = defaultdict(list)
    for item in files:
        by_hash[item["sha256"]].append(item)
        by_name[item["filename"]].append(item)

    exact_duplicates: List[Dict[str, Any]] = []
    for digest, group in sorted(by_hash.items()):
        if len(group) > 1:
            paths = sorted(entry["relative_path"] for entry in group)
            exact_duplicates.append(
                {
                    "sha256": digest,
                    "count": len(paths),
                    "canonical": paths[0],
                    "paths": paths,
                }
            )

    filename_conflicts: List[Dict[str, Any]] = []
    for fname, group in sorted(by_name.items()):
        distinct_hashes = sorted({entry["sha256"] for entry in group})
        if len(distinct_hashes) > 1:
            sorted_entries = sorted(group, key=lambda e: (e["mtime_ns"], e["relative_path"]))
            filename_conflicts.append(
                {
                    "filename": fname,
                    "distinct_hashes": len(distinct_hashes),
                    "note": "Same filename with different SHA-256 content; inspect as potential version-chain conflict.",
                    "entries": [
                        {
                            "relative_path": e["relative_path"],
                            "sha256": e["sha256"],
                            "size_bytes": e["size_bytes"],
                            "mtime_ns": e["mtime_ns"],
                            "mtime_iso": e["mtime_iso"],
                        }
                        for e in sorted_entries
                    ],
                }
            )

    status = "complete" if not issues else "partial"
    return {
        "root": str(root),
        "status": status,
        "summary": {
            "hashed_files": len(files),
            "unreadable_count": len(unreadable),
            "issue_count": len(issues),
            "exact_duplicate_groups": len(exact_duplicates),
            "filename_conflict_groups": len(filename_conflicts),
        },
        "files": files,
        "exact_duplicates": exact_duplicates,
        "filename_conflicts": filename_conflicts,
        "unreadable": unreadable,
        "issues": issues,
    }


def run_normalize_meta(
    input_path: Path,
    bibtex_out: Optional[Path] = None,
    csl_out: Optional[Path] = None,
) -> Dict[str, Any]:
    """Normalize metadata JSON (dict mapping path->obj or list of records) to BibTeX & CSL-JSON."""
    input_path = Path(input_path).resolve()
    with _open_any(input_path) as fh:
        raw = json.load(fh)

    records_in: List[Tuple[str, Dict[str, Any]]] = []
    if isinstance(raw, dict):
        for k, v in sorted(raw.items()):
            if isinstance(v, dict):
                records_in.append((str(k), v))
    elif isinstance(raw, list):
        for idx, item in enumerate(raw):
            if isinstance(item, dict):
                hint = str(item.get("source") or item.get("id") or f"record_{idx + 1}")
                records_in.append((hint, item))
    else:
        return {
            "valid": False,
            "status": "failed",
            "errors": [{"code": "invalid_metadata_root", "detail": "Input must be a JSON object or array of records"}],
            "warnings": [],
            "records": [],
            "csl_json": [],
            "bibtex": "",
        }

    normalized_records: List[Dict[str, Any]] = []
    csl_items: List[Dict[str, Any]] = []
    bib_entries: List[str] = []
    errors: List[Dict[str, Any]] = []
    warnings: List[Dict[str, Any]] = []

    for key_hint, rec in records_in:
        res = bibmeta.normalize_record(rec, key_hint=key_hint)
        res["source"] = key_hint
        normalized_records.append(res)
        csl_items.append(res["csl"])
        bib_entries.append(res["bibtex"])
        for iss in res["issues"]:
            errors.append({**iss, "source": key_hint})
        if res["missing_fields"]:
            warnings.append(
                {
                    "code": "missing_source_metadata_fields",
                    "source": key_hint,
                    "missing_fields": res["missing_fields"],
                    "detail": (
                        f"Omitted unverified missing fields {res['missing_fields']} for '{key_hint}' "
                        "(zero fabrication policy)."
                    ),
                }
            )

    bibtex_text = "\n\n".join(bib_entries) + ("\n" if bib_entries else "")
    if bibtex_out is not None:
        bp = Path(bibtex_out)
        bp.parent.mkdir(parents=True, exist_ok=True)
        bp.write_text(bibtex_text, encoding="utf-8")
    if csl_out is not None:
        cp = Path(csl_out)
        cp.parent.mkdir(parents=True, exist_ok=True)
        cp.write_text(json.dumps(csl_items, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")

    valid = len(errors) == 0
    return {
        "valid": valid,
        "status": "passed" if valid else "failed",
        "input": str(input_path),
        "summary": {
            "records_processed": len(normalized_records),
            "error_count": len(errors),
            "warning_count": len(warnings),
        },
        "errors": errors,
        "warnings": warnings,
        "records": normalized_records,
        "csl_json": csl_items,
        "bibtex": bibtex_text,
    }


def _is_safe_rel_path(rel_path: str) -> bool:
    if not isinstance(rel_path, str) or not rel_path:
        return False
    p = Path(rel_path)
    if p.is_absolute() or ".." in p.parts:
        return False
    return True


def _check_no_symlink_components(root: Path, rel_path: str) -> Optional[str]:
    current = root
    for part in Path(rel_path).parts:
        current = current / part
        try:
            st = os.lstat(current)
        except FileNotFoundError:
            return "missing"
        except OSError as exc:
            return f"stat_error:{exc}"
        if stat.S_ISLNK(st.st_mode):
            return "symlink"
    return None


def _detect_cycles(adj: Dict[str, List[str]]) -> List[List[str]]:
    """Deterministic DFS cycle detection returning all discovered elementary cycles."""
    WHITE, GRAY, BLACK = 0, 1, 2
    color: Dict[str, int] = {}
    stack: List[str] = []
    cycles: List[List[str]] = []
    seen_cycle_keys: Set[Tuple[str, ...]] = set()

    all_nodes = sorted(set(adj.keys()) | {dst for dsts in adj.values() for dst in dsts})

    def dfs(node: str) -> None:
        color[node] = GRAY
        stack.append(node)
        for nxt in sorted(adj.get(node, [])):
            nxt_color = color.get(nxt, WHITE)
            if nxt_color == GRAY:
                idx = stack.index(nxt)
                cycle = stack[idx:] + [nxt]
                body = cycle[:-1]
                min_i = body.index(min(body))
                key = tuple(body[min_i:] + body[:min_i])
                if key not in seen_cycle_keys:
                    seen_cycle_keys.add(key)
                    cycles.append(cycle)
            elif nxt_color == WHITE:
                dfs(nxt)
        stack.pop()
        color[node] = BLACK

    for node in all_nodes:
        if color.get(node, WHITE) == WHITE:
            dfs(node)

    return cycles


def _collect_source_paths_from_dir(source_root: Path) -> Tuple[Set[str], List[Dict[str, Any]]]:
    found: Set[str] = set()
    walk_warnings: List[Dict[str, Any]] = []

    def on_err(err: OSError) -> None:
        raw = getattr(err, "filename", None) or str(source_root)
        walk_warnings.append(
            {"path": _safe_rel_posix(Path(raw), source_root), "error": str(err)}
        )

    for dirpath, dirnames, filenames in os.walk(
        str(source_root), topdown=True, onerror=on_err, followlinks=False
    ):
        dirnames.sort()
        filenames.sort()
        cdir = Path(dirpath)
        kept_dirs: List[str] = []
        for dname in dirnames:
            dp = cdir / dname
            try:
                if stat.S_ISDIR(os.lstat(dp).st_mode):
                    kept_dirs.append(dname)
            except OSError:
                continue
        dirnames[:] = kept_dirs

        for fname in filenames:
            fp = cdir / fname
            rel = _safe_rel_posix(fp, source_root)
            try:
                st = os.lstat(fp)
            except OSError:
                found.add(rel)
                continue
            if stat.S_ISREG(st.st_mode):
                found.add(rel)
    return found, walk_warnings


def run_verify_archive(
    manifest_path: Path,
    archive_root: Path,
    source_root: Optional[Path] = None,
    no_source_scan: bool = False,
) -> Dict[str, Any]:
    manifest_path = Path(manifest_path).resolve()
    archive_root = Path(archive_root).resolve()

    if not manifest_path.is_file():
        return {
            "valid": False,
            "status": "failed",
            "errors": [{"code": "broken_manifest_path", "path": str(manifest_path), "detail": f"Manifest file not found: {manifest_path}"}],
            "warnings": [],
            "summary": {"error_count": 1, "warning_count": 0},
        }

    with _open_any(manifest_path) as fh:
        manifest = json.load(fh)

    if not isinstance(manifest, dict):
        return {
            "valid": False,
            "status": "failed",
            "errors": [{"code": "invalid_manifest", "detail": "Manifest root must be a JSON object"}],
            "warnings": [],
            "summary": {"error_count": 1, "warning_count": 0},
        }

    errors: List[Dict[str, Any]] = []
    warnings: List[Dict[str, Any]] = []

    archived_entries = manifest.get("files")
    if archived_entries is None:
        archived_entries = manifest.get("archived_files", [])
    if not isinstance(archived_entries, list):
        errors.append({"code": "invalid_files_field", "detail": "'files'/'archived_files' must be a list"})
        archived_entries = []

    archived_by_source: Dict[str, Dict[str, Any]] = {}
    sha_by_source: Dict[str, str] = {}

    # 1. Verify every archived file exists, avoids nested archive/archive/ loops, and matches SHA-256.
    for idx, entry in enumerate(archived_entries):
        if not isinstance(entry, dict):
            errors.append({"code": "invalid_file_entry", "index": idx, "detail": "File entry must be an object"})
            continue
        src = entry.get("source") or entry.get("relative_path")
        dest = entry.get("destination") or entry.get("archived_path")
        expected_sha = entry.get("sha256")

        if not isinstance(src, str) or not src:
            errors.append({"code": "missing_source_path", "index": idx, "detail": "Archived entry missing 'source'"})
            continue
        if not isinstance(dest, str) or not _is_safe_rel_path(dest):
            errors.append(
                {
                    "code": "invalid_destination_path",
                    "path": src,
                    "detail": f"Invalid or unsafe destination path: {dest!r}",
                }
            )
            continue

        dest_parts = Path(dest).parts
        if (len(dest_parts) >= 2 and dest_parts[0] == "archive" and dest_parts[1] == "archive") or (
            archive_root.name == "archive" and len(dest_parts) >= 1 and dest_parts[0] == "archive"
        ):
            errors.append(
                {
                    "code": "nested_archive_loop",
                    "path": src,
                    "destination": dest,
                    "detail": f"Nested archive/archive/ path detected under '{archive_root.name}': {dest}",
                }
            )

        if not isinstance(expected_sha, str) or len(expected_sha) != 64:
            errors.append(
                {
                    "code": "invalid_sha256",
                    "path": src,
                    "detail": f"Missing or malformed SHA-256 for {src}: {expected_sha!r}",
                }
            )
            continue

        archived_by_source[src] = entry
        sha_by_source[src] = expected_sha

        # Audit bibliographic identifiers in file metadata if present.
        meta = entry.get("metadata")
        if isinstance(meta, dict):
            for finding in bibmeta.audit_bibliographic_fields(meta, path_prefix=f"files[{src}].metadata"):
                errors.append(finding)

        comp_issue = _check_no_symlink_components(archive_root, dest)
        if comp_issue == "missing":
            errors.append(
                {
                    "code": "missing_archived_file",
                    "path": src,
                    "destination": dest,
                    "detail": f"Archived file does not exist: {archive_root / dest}",
                }
            )
            continue
        if comp_issue == "symlink":
            errors.append(
                {
                    "code": "symlink_in_archive",
                    "path": src,
                    "destination": dest,
                    "detail": f"Symlink component encountered in archive path: {dest}",
                }
            )
            continue
        if comp_issue is not None:
            errors.append(
                {
                    "code": "unreadable_archived_file",
                    "path": src,
                    "destination": dest,
                    "detail": comp_issue,
                }
            )
            continue

        target_path = archive_root / dest
        try:
            actual_sha = sha256_file(target_path)
        except (OSError, ValueError) as exc:
            errors.append(
                {
                    "code": "unreadable_archived_file",
                    "path": src,
                    "destination": dest,
                    "detail": str(exc),
                }
            )
            continue

        if actual_sha != expected_sha:
            errors.append(
                {
                    "code": "sha256_mismatch",
                    "path": src,
                    "destination": dest,
                    "expected_sha256": expected_sha,
                    "actual_sha256": actual_sha,
                    "detail": f"SHA-256 mismatch for {dest}: expected {expected_sha}, got {actual_sha}",
                }
            )

    # 2. Check deduplicated entries with canonical target pointers.
    dedup_sources: Set[str] = set()
    dedup_entries = manifest.get("deduplicated", [])
    if not isinstance(dedup_entries, list):
        errors.append({"code": "invalid_deduplicated_field", "detail": "'deduplicated' must be a list"})
        dedup_entries = []

    for idx, entry in enumerate(dedup_entries):
        if not isinstance(entry, dict):
            errors.append({"code": "invalid_dedup_entry", "index": idx, "detail": "Deduplicated entry must be an object"})
            continue
        src = entry.get("source") or entry.get("relative_path")
        canonical = entry.get("canonical") or entry.get("canonical_target")
        entry_sha = entry.get("sha256")
        if not isinstance(src, str) or not src:
            errors.append({"code": "missing_dedup_source", "index": idx, "detail": "Deduplicated entry missing 'source'"})
            continue
        if not isinstance(canonical, str) or not canonical:
            errors.append(
                {
                    "code": "missing_canonical_target",
                    "path": src,
                    "detail": "Deduplicated entry missing 'canonical' / 'canonical_target' pointer",
                }
            )
            continue
        if canonical not in archived_by_source:
            errors.append(
                {
                    "code": "dangling_dedup_target",
                    "path": src,
                    "canonical": canonical,
                    "detail": f"Deduplicated source '{src}' points to non-archived canonical target '{canonical}'",
                }
            )
        else:
            canonical_sha = sha_by_source.get(canonical)
            if entry_sha is not None and canonical_sha is not None and entry_sha != canonical_sha:
                errors.append(
                    {
                        "code": "dedup_hash_mismatch",
                        "path": src,
                        "canonical": canonical,
                        "detail": f"Deduplicated SHA-256 ({entry_sha}) != canonical SHA-256 ({canonical_sha})",
                    }
                )
            elif canonical_sha is not None:
                sha_by_source[src] = canonical_sha
        dedup_sources.add(src)

    # 3. Check skipped / failed / issues entries.
    logged_exception_sources: Set[str] = set()
    for field_name in ("skipped", "failed"):
        items = manifest.get(field_name, [])
        if not isinstance(items, list):
            errors.append({"code": f"invalid_{field_name}_field", "detail": f"'{field_name}' must be a list"})
            continue
        for idx, item in enumerate(items):
            if not isinstance(item, dict):
                errors.append(
                    {"code": f"invalid_{field_name}_entry", "index": idx, "detail": f"{field_name} entry must be an object"}
                )
                continue
            src = item.get("source") or item.get("path") or item.get("relative_path")
            reason = item.get("reason")
            recovery = item.get("recovery") or item.get("recovery_step")
            if not isinstance(src, str) or not src:
                errors.append(
                    {"code": f"missing_{field_name}_source", "index": idx, "detail": f"{field_name} entry missing source path"}
                )
                continue
            if not isinstance(reason, str) or not reason.strip():
                errors.append(
                    {"code": "missing_skip_fail_reason", "path": src, "detail": f"{field_name} entry missing non-empty reason"}
                )
            if not isinstance(recovery, str) or not recovery.strip():
                errors.append(
                    {
                        "code": "missing_recovery_step",
                        "path": src,
                        "detail": f"{field_name} entry missing non-empty recovery / recovery_step",
                    }
                )
            logged_exception_sources.add(src)

    issues_list = manifest.get("issues", [])
    if isinstance(issues_list, list):
        for item in issues_list:
            if isinstance(item, dict):
                src = item.get("source") or item.get("path")
                reason = item.get("reason")
                if isinstance(src, str) and src and isinstance(reason, str) and reason.strip():
                    logged_exception_sources.add(src)

    # 4. Silent-drop detection (ensures zero lost unique files).
    expected_sources: Set[str] = set()
    source_check_mode = "none"
    if source_root is not None:
        source_check_mode = "explicit_source_root"
        expected_sources, walk_warns = _collect_source_paths_from_dir(Path(source_root).resolve())
        for w in walk_warns:
            warnings.append({"code": "source_scan_warning", **w})
    elif isinstance(manifest.get("source_files"), list):
        source_check_mode = "manifest_source_files"
        for item in manifest["source_files"]:
            if isinstance(item, str) and item:
                expected_sources.add(item)
            elif isinstance(item, dict):
                s = item.get("source") or item.get("relative_path") or item.get("path")
                if isinstance(s, str) and s:
                    expected_sources.add(s)
    elif not no_source_scan and isinstance(manifest.get("source_root"), str):
        candidate_root = Path(manifest["source_root"])
        if candidate_root.exists() and candidate_root.is_dir():
            source_check_mode = "manifest_source_root"
            expected_sources, walk_warns = _collect_source_paths_from_dir(candidate_root.resolve())
            for w in walk_warns:
                warnings.append({"code": "source_scan_warning", **w})

    accounted_sources = set(archived_by_source.keys()) | dedup_sources | logged_exception_sources
    for missing_src in sorted(expected_sources - accounted_sources):
        errors.append(
            {
                "code": "silent_drop",
                "path": missing_src,
                "detail": (
                    f"Source file '{missing_src}' was silently dropped: not in archived files, "
                    "deduplicated with canonical pointer, or skipped/failed/issues."
                ),
            }
        )

    # 5. Version-chain, scholarly lifecycle, and attachment lineage validation.
    known_targets = set(archived_by_source.keys()) | dedup_sources
    lineage_adj: Dict[str, List[str]] = defaultdict(list)

    def add_lineage_edge(src: str, target: str, relation: str) -> None:
        if not isinstance(target, str) or not target:
            errors.append(
                {
                    "code": "invalid_version_target",
                    "path": src,
                    "relation": relation,
                    "detail": f"Malformed {relation} target for '{src}': {target!r}",
                }
            )
            return
        if target not in known_targets:
            errors.append(
                {
                    "code": "dangling_version_target",
                    "path": src,
                    "target": target,
                    "relation": relation,
                    "detail": f"'{src}' references missing {relation} target '{target}'",
                }
            )
            return
        lineage_adj[src].append(target)
        if relation in ("alias_of", "version_alias"):
            s_sha = sha_by_source.get(src)
            t_sha = sha_by_source.get(target)
            if s_sha and t_sha and s_sha != t_sha:
                errors.append(
                    {
                        "code": "alias_hash_mismatch",
                        "path": src,
                        "target": target,
                        "detail": f"Alias '{src}' ({s_sha}) does not match target '{target}' ({t_sha})",
                    }
                )

    for src, entry in sorted(archived_by_source.items()):
        meta = entry.get("metadata") if isinstance(entry.get("metadata"), dict) else {}
        for container in (entry, meta):
            if "supersedes" in container and container["supersedes"] is not None:
                sup = container["supersedes"]
                targets = sup if isinstance(sup, list) else [sup]
                for t in targets:
                    add_lineage_edge(src, t, "supersedes")
            if "alias_of" in container and container["alias_of"] is not None:
                add_lineage_edge(src, container["alias_of"], "alias_of")

    for vgroup in manifest.get("versions", []):
        if not isinstance(vgroup, dict):
            continue
        for edge in vgroup.get("edges", []):
            if not isinstance(edge, dict):
                continue
            prev_node = edge.get("previous")
            next_node = edge.get("next")
            rel_val = edge.get("relation")
            if rel_val is not None and (not isinstance(rel_val, str) or rel_val not in VALID_VERSION_RELATIONS):
                errors.append(
                    {
                        "code": "invalid_version_relation",
                        "path": next_node if isinstance(next_node, str) else "",
                        "relation": rel_val,
                        "detail": (
                            f"Version edge relation must be one of {sorted(VALID_VERSION_RELATIONS)}, "
                            f"got {rel_val!r}"
                        ),
                    }
                )
            if isinstance(next_node, str) and isinstance(prev_node, str):
                if next_node not in known_targets:
                    errors.append(
                        {
                            "code": "dangling_version_target",
                            "path": next_node,
                            "target": prev_node,
                            "relation": "version_edge",
                            "detail": f"Version edge source '{next_node}' is not in archived/deduplicated files",
                        }
                    )
                add_lineage_edge(next_node, prev_node, "version_edge")
        for alias in vgroup.get("aliases", []):
            if not isinstance(alias, dict):
                continue
            member = alias.get("member")
            if isinstance(member, str) and member not in known_targets:
                errors.append(
                    {
                        "code": "dangling_version_target",
                        "path": member,
                        "target": member,
                        "relation": "version_alias",
                        "detail": f"Alias canonical member '{member}' is not in archived/deduplicated files",
                    }
                )
            for p in alias.get("paths", []):
                if isinstance(p, str) and isinstance(member, str):
                    add_lineage_edge(p, member, "version_alias")

    for llink in manifest.get("lifecycle_links", []):
        if not isinstance(llink, dict):
            continue
        prev_node = llink.get("previous")
        next_node = llink.get("next")
        rel_val = llink.get("relation")
        if rel_val is not None and (not isinstance(rel_val, str) or rel_val not in VALID_LIFECYCLE_RELATIONS):
            errors.append(
                {
                    "code": "invalid_lifecycle_relation",
                    "relation": rel_val,
                    "detail": f"Lifecycle link relation must be one of {sorted(VALID_LIFECYCLE_RELATIONS)}, got {rel_val!r}",
                }
            )
        if isinstance(next_node, str) and isinstance(prev_node, str):
            if next_node not in known_targets:
                errors.append(
                    {
                        "code": "dangling_version_target",
                        "path": next_node,
                        "target": prev_node,
                        "relation": str(rel_val or "lifecycle"),
                        "detail": f"Lifecycle link node '{next_node}' is not in archived/deduplicated files",
                    }
                )
            add_lineage_edge(next_node, prev_node, str(rel_val or "lifecycle"))

    for att in manifest.get("attachments", []):
        if not isinstance(att, dict):
            continue
        att_src = att.get("source")
        att_parent = att.get("parent")
        if not isinstance(att_src, str) or att_src not in known_targets:
            errors.append(
                {
                    "code": "lost_attachment_file",
                    "path": att_src,
                    "detail": f"Attachment/annotation '{att_src}' is missing from archived files",
                }
            )
        if not isinstance(att_parent, str) or att_parent not in known_targets:
            errors.append(
                {
                    "code": "dangling_attachment_parent",
                    "path": att_src,
                    "parent": att_parent,
                    "detail": f"Attachment/annotation '{att_src}' references missing parent '{att_parent}'",
                }
            )

    cycles = _detect_cycles(lineage_adj)
    for cycle in cycles:
        errors.append(
            {
                "code": "version_chain_cycle",
                "cycle": cycle,
                "detail": "Cycle detected in version/alias lineage: " + " -> ".join(cycle),
            }
        )

    # 6. Verify no deduplicated file was accidentally copied onto disk as byte-duplicate waste.
    dedup_shas: Set[str] = set()
    for entry in dedup_entries:
        if not isinstance(entry, dict):
            continue
        src = entry.get("source") or entry.get("relative_path")
        canonical = entry.get("canonical") or entry.get("canonical_target")
        if isinstance(src, str) and src in archived_by_source:
            errors.append(
                {
                    "code": "deduplicated_copied_on_disk",
                    "path": src,
                    "detail": f"Deduplicated source '{src}' is also listed as a physically archived file.",
                }
            )
        entry_dest = entry.get("destination") or entry.get("archived_path")
        canon_dest = None
        if isinstance(canonical, str) and canonical in archived_by_source:
            canon_dest = archived_by_source[canonical].get("destination") or archived_by_source[canonical].get("archived_path")
        if isinstance(entry_dest, str) and entry_dest and entry_dest != canon_dest:
            if _is_safe_rel_path(entry_dest) and (archive_root / entry_dest).exists():
                errors.append(
                    {
                        "code": "deduplicated_copied_on_disk",
                        "path": src,
                        "destination": entry_dest,
                        "detail": f"Deduplicated source '{src}' was copied onto disk at '{entry_dest}'.",
                    }
                )
        d_sha = entry.get("sha256") or (sha_by_source.get(src) if isinstance(src, str) else None)
        if isinstance(d_sha, str) and len(d_sha) == 64:
            dedup_shas.add(d_sha)

    if dedup_shas and archive_root.exists() and archive_root.is_dir():
        meta_skip_names = {"result.json", "SHA256SUMS.txt"}
        manifest_rel = None
        try:
            manifest_rel = manifest_path.relative_to(archive_root).as_posix()
        except ValueError:
            pass
        disk_paths_by_sha: Dict[str, List[str]] = defaultdict(list)
        for dirpath, dirnames, filenames in os.walk(str(archive_root), followlinks=False):
            dirnames.sort()
            filenames.sort()
            cdir = Path(dirpath)
            for fname in filenames:
                fp = cdir / fname
                rel = _safe_rel_posix(fp, archive_root)
                if rel in meta_skip_names or (manifest_rel is not None and rel == manifest_rel):
                    continue
                try:
                    st = os.lstat(fp)
                except OSError:
                    continue
                if not stat.S_ISREG(st.st_mode):
                    continue
                try:
                    fsha = sha256_file(fp)
                except (OSError, ValueError):
                    continue
                if fsha in dedup_shas:
                    disk_paths_by_sha[fsha].append(rel)
        for d_sha, paths_on_disk in sorted(disk_paths_by_sha.items()):
            if len(paths_on_disk) > 1:
                errors.append(
                    {
                        "code": "deduplicated_copied_on_disk",
                        "sha256": d_sha,
                        "paths": paths_on_disk,
                        "detail": (
                            f"Deduplicated SHA-256 {d_sha} appears as {len(paths_on_disk)} physical files "
                            f"on disk under archive_root: {paths_on_disk}"
                        ),
                    }
                )

    # 7. Verify SHA256SUMS.txt at archive_root against disk.
    sha256sums_path = archive_root / "SHA256SUMS.txt"
    sha256sums_checked = False
    sha256sums_entries = 0
    if sha256sums_path.exists():
        sha256sums_checked = True
        listed_destinations: Set[str] = set()
        try:
            raw_lines = _read_text_any(sha256sums_path).splitlines()
        except OSError as exc:
            errors.append(
                {
                    "code": "sha256sums_unreadable",
                    "path": "SHA256SUMS.txt",
                    "detail": str(exc),
                }
            )
            raw_lines = []

        for lineno, line in enumerate(raw_lines, 1):
            if not line.strip():
                continue
            if "  " in line:
                expected_hex, rel_target = line.split("  ", 1)
            elif " *" in line:
                expected_hex, rel_target = line.split(" *", 1)
            else:
                errors.append(
                    {
                        "code": "invalid_sha256sums_line",
                        "line": lineno,
                        "detail": f"Malformed SHA256SUMS.txt line {lineno}: {line!r}",
                    }
                )
                continue

            expected_hex = expected_hex.strip().lower()
            if len(expected_hex) != 64 or any(c not in "0123456789abcdef" for c in expected_hex):
                errors.append(
                    {
                        "code": "invalid_sha256sums_line",
                        "line": lineno,
                        "detail": f"Invalid SHA-256 hex digest on line {lineno}: {expected_hex!r}",
                    }
                )
                continue
            if not _is_safe_rel_path(rel_target):
                errors.append(
                    {
                        "code": "invalid_sha256sums_path",
                        "line": lineno,
                        "path": rel_target,
                        "detail": f"Unsafe path in SHA256SUMS.txt line {lineno}: {rel_target!r}",
                    }
                )
                continue

            sha256sums_entries += 1
            listed_destinations.add(Path(rel_target).as_posix())
            comp_issue = _check_no_symlink_components(archive_root, rel_target)
            if comp_issue == "missing":
                errors.append(
                    {
                        "code": "sha256sums_missing_file",
                        "line": lineno,
                        "path": rel_target,
                        "detail": f"SHA256SUMS.txt references missing file: {rel_target}",
                    }
                )
                continue
            if comp_issue is not None:
                errors.append(
                    {
                        "code": "sha256sums_unreadable_file",
                        "line": lineno,
                        "path": rel_target,
                        "detail": comp_issue,
                    }
                )
                continue
            try:
                actual_hex = sha256_file(archive_root / rel_target)
            except (OSError, ValueError) as exc:
                errors.append(
                    {
                        "code": "sha256sums_unreadable_file",
                        "line": lineno,
                        "path": rel_target,
                        "detail": str(exc),
                    }
                )
                continue
            if actual_hex != expected_hex:
                errors.append(
                    {
                        "code": "sha256sums_mismatch",
                        "line": lineno,
                        "path": rel_target,
                        "expected_sha256": expected_hex,
                        "actual_sha256": actual_hex,
                        "detail": f"SHA256SUMS.txt mismatch for {rel_target}: expected {expected_hex}, got {actual_hex}",
                    }
                )

        for src, entry in sorted(archived_by_source.items()):
            dest = entry.get("destination") or entry.get("archived_path")
            if isinstance(dest, str) and Path(dest).as_posix() not in listed_destinations:
                errors.append(
                    {
                        "code": "sha256sums_incomplete",
                        "path": src,
                        "destination": dest,
                        "detail": f"Archived file '{dest}' is missing from SHA256SUMS.txt",
                    }
                )

    valid = len(errors) == 0
    return {
        "valid": valid,
        "status": "passed" if valid else "failed",
        "manifest": str(manifest_path),
        "archive_root": str(archive_root),
        "source_check_mode": source_check_mode,
        "summary": {
            "checked_archived_files": len(archived_by_source),
            "checked_deduplicated_files": len(dedup_sources),
            "checked_expected_sources": len(expected_sources),
            "logged_exception_sources": len(logged_exception_sources),
            "lineage_nodes": len(lineage_adj),
            "sha256sums_checked": sha256sums_checked,
            "sha256sums_entries": sha256sums_entries,
            "error_count": len(errors),
            "warning_count": len(warnings),
        },
        "errors": errors,
        "warnings": warnings,
    }


def _is_unresolved_conflict(item: Any) -> bool:
    if isinstance(item, dict):
        if item.get("resolved") is True:
            return False
        if isinstance(item.get("status"), str) and item["status"].lower() == "resolved":
            return False
    return True


def _find_unbundled_script_refs(text: str, base_dir: Path) -> List[str]:
    refs: List[str] = []
    for match in _UNBUNDLED_SCRIPT_RE.finditer(text):
        rel_script = match.group(1)
        if rel_script.startswith("/skills/") or not (base_dir / rel_script).is_file():
            if rel_script not in refs:
                refs.append(rel_script)
    return refs


def _extract_version_edge_relations(container: Dict[str, Any]) -> List[Dict[str, Any]]:
    edges_out: List[Dict[str, Any]] = []
    for key in ("versions", "version_chain"):
        groups = container.get(key)
        if not isinstance(groups, list):
            continue
        for vgroup in groups:
            if not isinstance(vgroup, dict):
                continue
            project = vgroup.get("project")
            group = vgroup.get("group")
            for edge in vgroup.get("edges", []):
                if not isinstance(edge, dict):
                    continue
                edges_out.append(
                    {
                        "field": key,
                        "project": project,
                        "group": group,
                        "previous": edge.get("previous"),
                        "next": edge.get("next"),
                        "previous_version": edge.get("previous_version"),
                        "next_version": edge.get("next_version"),
                        "relation": edge.get("relation"),
                    }
                )
    return edges_out


def _count_flexible_field(value: Any) -> Tuple[bool, int]:
    """Accept flexible list, non-empty string, or dict shapes for sources/uncertainties."""
    if isinstance(value, list):
        return True, len(value)
    if isinstance(value, str):
        return True, (1 if value.strip() else 0)
    if isinstance(value, dict):
        return True, len(value)
    return False, 0


def _extract_contract_keys(case_data: Dict[str, Any]) -> List[str]:
    oc = case_data.get("output_contract")
    if isinstance(oc, list):
        return [str(k) for k in oc if isinstance(k, str) and k.strip()]
    if isinstance(oc, dict):
        req = oc.get("required") or oc.get("required_fields") or oc.get("fields")
        if isinstance(req, list):
            return [str(k) for k in req if isinstance(k, str) and k.strip()]
        if isinstance(req, dict):
            return [str(k) for k in req.keys() if isinstance(k, str) and k.strip()]
        # If output_contract directly maps field names to descriptions/types
        meta_keys = {"format", "path", "filename", "description", "notes", "type"}
        candidate_keys = [str(k) for k in oc.keys() if isinstance(k, str) and k not in meta_keys]
        return candidate_keys
    return []


def run_verify_result(
    result_path: Path,
    archive_manifest: Optional[Path] = None,
    case_path: Optional[Path] = None,
) -> Dict[str, Any]:
    result_path = Path(result_path).resolve()
    if not result_path.is_file():
        return {
            "valid": False,
            "status": "failed",
            "errors": [{"code": "broken_manifest_path", "path": str(result_path), "detail": f"Result file not found: {result_path}"}],
            "warnings": [],
            "summary": {"error_count": 1, "warning_count": 0},
        }

    with _open_any(result_path) as fh:
        data = json.load(fh)

    if not isinstance(data, dict):
        return {
            "valid": False,
            "status": "failed",
            "errors": [{"code": "invalid_result_root", "detail": "result.json must be a JSON object"}],
            "warnings": [],
            "summary": {"error_count": 1, "warning_count": 0},
        }

    errors: List[Dict[str, Any]] = []
    warnings: List[Dict[str, Any]] = []

    case_id = data.get("case_id")
    if not isinstance(case_id, str) or not case_id.strip():
        errors.append({"code": "missing_case_id", "detail": "'case_id' must be a non-empty string"})

    status = data.get("status")
    if not isinstance(status, str) or status.lower() not in VALID_RESULT_STATUSES:
        errors.append(
            {
                "code": "invalid_status",
                "detail": f"'status' must be one of {sorted(VALID_RESULT_STATUSES)}, got {status!r}",
            }
        )
        norm_status = ""
    else:
        norm_status = status.lower()

    # Accept flexible list, string, or dict shapes for sources and uncertainties (never hard-block on shape).
    sources_ok, sources_count = _count_flexible_field(data.get("sources"))
    if not sources_ok:
        warnings.append(
            {
                "code": "missing_or_unusual_sources",
                "detail": "'sources' should be a list, string, or object documenting input provenance (e.g. /input/...).",
            }
        )

    unc_ok, unc_count = _count_flexible_field(data.get("uncertainties"))
    if not unc_ok:
        warnings.append(
            {
                "code": "missing_or_unusual_uncertainties",
                "detail": "'uncertainties' should be a list, string, or object recording limits or missing provenance.",
            }
        )

    # Honor native output_contract fields if --case /input/case.json is provided.
    contract_checked = False
    if case_path is not None:
        cp = Path(case_path).resolve()
        if cp.is_file():
            try:
                case_data = json.loads(_read_text_any(cp))
                if isinstance(case_data, dict):
                    contract_checked = True
                    for req_key in _extract_contract_keys(case_data):
                        if req_key not in data:
                            errors.append(
                                {
                                    "code": "missing_output_contract_field",
                                    "field": req_key,
                                    "detail": f"Required native output_contract field '{req_key}' is missing from result.json",
                                }
                            )
            except (OSError, json.JSONDecodeError) as exc:
                warnings.append({"code": "unreadable_case_json", "path": str(cp), "detail": str(exc)})
        else:
            warnings.append({"code": "case_json_not_found", "path": str(cp), "detail": f"Case file not found: {cp}"})

    failed_items = data.get("failed", [])
    error_items = data.get("errors", [])
    issue_items = data.get("issues", [])
    conflict_items = data.get("conflicts", [])
    unresolved_conflict_items = data.get("unresolved_conflicts", [])

    if not isinstance(failed_items, list):
        warnings.append({"code": "non_list_failed_field", "detail": "'failed' is not a list; treating as non-empty if truthy."})
        failed_items = [failed_items] if failed_items else []
    if not isinstance(error_items, list):
        warnings.append({"code": "non_list_errors_field", "detail": "'errors' is not a list; treating as non-empty if truthy."})
        error_items = [error_items] if error_items else []
    if not isinstance(issue_items, list):
        warnings.append({"code": "non_list_issues_field", "detail": "'issues' is not a list; treating as non-empty if truthy."})
        issue_items = [issue_items] if issue_items else []
    if not isinstance(conflict_items, list):
        warnings.append({"code": "non_list_conflicts_field", "detail": "'conflicts' is not a list; treating as non-empty if truthy."})
        conflict_items = [conflict_items] if conflict_items else []
    if not isinstance(unresolved_conflict_items, list):
        warnings.append({"code": "non_list_unresolved_conflicts_field", "detail": "'unresolved_conflicts' is not a list."})
        unresolved_conflict_items = [unresolved_conflict_items] if unresolved_conflict_items else []

    unresolved_conflicts = [c for c in conflict_items if _is_unresolved_conflict(c)] + list(
        unresolved_conflict_items
    )

    has_blocking_problems = bool(failed_items or error_items or issue_items or unresolved_conflicts)
    if has_blocking_problems and norm_status in ("completed", "complete"):
        errors.append(
            {
                "code": "dishonest_completed_status",
                "detail": (
                    "Result cannot claim 'completed'/'complete' when 'failed', 'errors', 'issues', "
                    "or unresolved 'conflicts' are non-empty; status must be 'partial' (or 'failed'/'blocked')."
                ),
                "counts": {
                    "failed": len(failed_items),
                    "errors": len(error_items),
                    "issues": len(issue_items),
                    "unresolved_conflicts": len(unresolved_conflicts),
                },
            }
        )

    if norm_status == "partial" and unc_count == 0 and not has_blocking_problems:
        warnings.append(
            {
                "code": "partial_without_explanation",
                "detail": "Status is 'partial' but uncertainties, failed, issues, and conflicts are all empty.",
            }
        )

    # Audit bibliographic identifiers (DOIs, years, arXiv, PMID) in result.json for fabrication.
    for finding in bibmeta.audit_bibliographic_fields(data):
        errors.append(finding)

    # Check recovery_steps and per-item recovery fields for unbundled Skill scripts.
    base_dir = result_path.parent
    recovery_texts: List[Tuple[str, str]] = []
    raw_recovery_steps = data.get("recovery_steps", [])
    if isinstance(raw_recovery_steps, list):
        for idx, step in enumerate(raw_recovery_steps):
            if isinstance(step, str):
                recovery_texts.append((f"recovery_steps[{idx}]", step))
            elif isinstance(step, dict):
                for subk in ("step", "instruction", "command", "recovery", "recovery_step", "detail"):
                    val = step.get(subk)
                    if isinstance(val, str):
                        recovery_texts.append((f"recovery_steps[{idx}].{subk}", val))
    elif isinstance(raw_recovery_steps, str) and raw_recovery_steps.strip():
        recovery_texts.append(("recovery_steps", raw_recovery_steps))

    for list_field in ("failed", "skipped", "issues", "missing_or_failed"):
        items = data.get(list_field, [])
        if isinstance(items, list):
            for idx, item in enumerate(items):
                if isinstance(item, dict):
                    for subk in ("recovery", "recovery_step"):
                        val = item.get(subk)
                        if isinstance(val, str):
                            recovery_texts.append((f"{list_field}[{idx}].{subk}", val))

    for field_label, text in recovery_texts:
        for script_ref in _find_unbundled_script_refs(text, base_dir):
            errors.append(
                {
                    "code": "unbundled_script_in_recovery_steps",
                    "field": field_label,
                    "script": script_ref,
                    "detail": (
                        f"Recovery instruction in '{field_label}' references unbundled script '{script_ref}' "
                        f"(not present under {base_dir}); use self-contained standard commands "
                        "(e.g. 'shasum -a 256 -c SHA256SUMS.txt') and concrete file-level handoff instructions."
                    ),
                }
            )

    # Validate unified version edge relation vocabulary in top-level result.json.
    top_edges = _extract_version_edge_relations(data)
    for edge in top_edges:
        rel_val = edge.get("relation")
        if rel_val is not None and (not isinstance(rel_val, str) or rel_val not in VALID_VERSION_RELATIONS):
            errors.append(
                {
                    "code": "invalid_version_relation",
                    "field": edge["field"],
                    "relation": rel_val,
                    "detail": (
                        f"Version edge relation in '{edge['field']}' must be one of "
                        f"{sorted(VALID_VERSION_RELATIONS)}, got {rel_val!r}"
                    ),
                }
            )

    # Cross-check against archive/result.json if provided or referenced via archive_manifest.
    manifest_to_check: Optional[Path] = None
    if archive_manifest is not None:
        manifest_to_check = Path(archive_manifest).resolve()
        if not manifest_to_check.is_file():
            errors.append(
                {
                    "code": "broken_manifest_path",
                    "field": "--archive-manifest",
                    "path": str(manifest_to_check),
                    "detail": f"Specified archive manifest does not exist: {manifest_to_check}",
                }
            )
            manifest_to_check = None
    elif isinstance(data.get("archive_manifest"), str) and data["archive_manifest"].strip():
        cand = Path(data["archive_manifest"])
        if not cand.is_absolute():
            cand = (base_dir / cand).resolve()
        if cand.is_file():
            manifest_to_check = cand
        else:
            errors.append(
                {
                    "code": "broken_manifest_path",
                    "field": "archive_manifest",
                    "path": data["archive_manifest"],
                    "detail": f"Declared archive_manifest path does not exist: {cand}",
                }
            )

    # Verify declared checksums_file path if present (relative to result dir or archive manifest dir).
    if isinstance(data.get("checksums_file"), str) and data["checksums_file"].strip():
        cs_raw = Path(data["checksums_file"])
        cs_candidates = (
            [cs_raw]
            if cs_raw.is_absolute()
            else [
                (base_dir / cs_raw).resolve(),
                *(
                    [(manifest_to_check.parent / cs_raw).resolve()]
                    if manifest_to_check is not None
                    else []
                ),
            ]
        )
        if not any(c.is_file() for c in cs_candidates):
            errors.append(
                {
                    "code": "broken_manifest_path",
                    "field": "checksums_file",
                    "path": data["checksums_file"],
                    "detail": f"Declared checksums_file does not exist: {cs_candidates[0]}",
                }
            )

    # Verify optional sha256 digests on source objects when declared (never hard-fail when omitted).
    raw_sources = data.get("sources")
    if isinstance(raw_sources, list):
        for s_idx, s_item in enumerate(raw_sources):
            if not isinstance(s_item, dict):
                continue
            decl_sha = s_item.get("sha256")
            if not isinstance(decl_sha, str) or not decl_sha.strip():
                continue
            decl_sha_clean = decl_sha.strip().lower()
            if len(decl_sha_clean) != 64 or any(c not in "0123456789abcdef" for c in decl_sha_clean):
                errors.append(
                    {
                        "code": "invalid_source_sha256",
                        "field": f"sources[{s_idx}].sha256",
                        "value": decl_sha,
                        "detail": f"Malformed declared sha256 in sources[{s_idx}]: {decl_sha!r}",
                    }
                )
                continue
            src_path_val = s_item.get("path") or s_item.get("file")
            if not isinstance(src_path_val, str) or not src_path_val.strip():
                continue
            sp_raw = Path(src_path_val)
            sp_candidates = (
                [sp_raw]
                if sp_raw.is_absolute()
                else [
                    (base_dir / sp_raw).resolve(),
                    *(
                        [(manifest_to_check.parent / sp_raw).resolve()]
                        if manifest_to_check is not None
                        else []
                    ),
                ]
            )
            found_file = next((c for c in sp_candidates if c.is_file()), None)
            if found_file is not None:
                try:
                    actual_s_sha = sha256_file(found_file)
                except (OSError, ValueError):
                    actual_s_sha = None
                if actual_s_sha is not None and actual_s_sha != decl_sha_clean:
                    errors.append(
                        {
                            "code": "source_sha256_mismatch",
                            "field": f"sources[{s_idx}]",
                            "path": src_path_val,
                            "expected_sha256": decl_sha_clean,
                            "actual_sha256": actual_s_sha,
                            "detail": (
                                f"Declared SHA-256 for '{src_path_val}' ({decl_sha_clean}) "
                                f"does not match file on disk ({actual_s_sha})."
                            ),
                        }
                    )

    archive_cross_checked = False
    if manifest_to_check is not None:
        try:
            with _open_any(manifest_to_check) as afh:
                arch_data = json.load(afh)
        except (OSError, json.JSONDecodeError) as exc:
            errors.append(
                {
                    "code": "unreadable_archive_manifest",
                    "path": str(manifest_to_check),
                    "detail": str(exc),
                }
            )
            arch_data = None

        if isinstance(arch_data, dict):
            archive_cross_checked = True
            top_counts = data.get("counts")
            arch_counts = arch_data.get("counts")

            top_is_incomplete = bool(norm_status and norm_status not in ("complete", "completed"))
            raw_missing_or_failed = data.get("missing_or_failed")
            has_missing_or_failed = bool(
                raw_missing_or_failed.strip()
                if isinstance(raw_missing_or_failed, str)
                else raw_missing_or_failed
            )
            arch_status_raw = arch_data.get("status")
            arch_norm_status = arch_status_raw.strip().lower() if isinstance(arch_status_raw, str) else ""
            arch_issues_raw = arch_data.get("issues")
            if isinstance(arch_issues_raw, list):
                arch_issues_count = len(arch_issues_raw)
            elif isinstance(arch_counts, dict) and isinstance(arch_counts.get("issues"), int):
                arch_issues_count = arch_counts["issues"]
            else:
                arch_issues_count = 1 if arch_issues_raw else 0

            if (
                (top_is_incomplete or has_missing_or_failed)
                and arch_norm_status in ("complete", "completed")
                and arch_issues_count == 0
            ):
                errors.append(
                    {
                        "code": "archive_manifest_status_contradiction",
                        "top_level_status": status,
                        "top_level_missing_or_failed_count": (
                            len(raw_missing_or_failed)
                            if isinstance(raw_missing_or_failed, (list, dict))
                            else (1 if has_missing_or_failed else 0)
                        ),
                        "archive_manifest_status": arch_status_raw,
                        "archive_manifest_issues_count": arch_issues_count,
                        "detail": (
                            f"Cross-manifest status contradiction: top-level result.json reports status={status!r} "
                            f"(missing_or_failed non-empty={has_missing_or_failed}) while archive/result.json claims "
                            f"status={arch_status_raw!r} with issues=0. Propagate unavailable_declarations / "
                            "missing_or_failed entries into archive.py --metadata so archive/result.json also "
                            "reports status='partial' and issues >= 1."
                        ),
                    }
                )

            if isinstance(top_counts, dict) and isinstance(arch_counts, dict):
                for ck in ("archived", "deduplicated", "issues"):
                    if ck in top_counts and ck in arch_counts and top_counts[ck] != arch_counts[ck]:
                        errors.append(
                            {
                                "code": "archive_counts_mismatch",
                                "field": f"counts.{ck}",
                                "top_level": top_counts[ck],
                                "archive_manifest": arch_counts[ck],
                                "detail": (
                                    f"Top-level counts.{ck} ({top_counts[ck]}) does not match "
                                    f"archive manifest counts.{ck} ({arch_counts[ck]})."
                                ),
                            }
                        )

            arch_edges = _extract_version_edge_relations(arch_data)
            arch_by_pair: Dict[Tuple[Any, Any], str] = {}
            arch_by_ver: Dict[Tuple[Any, Any, Any, Any], str] = {}
            for ae in arch_edges:
                arel = ae.get("relation")
                if not isinstance(arel, str):
                    continue
                if ae.get("previous") is not None and ae.get("next") is not None:
                    arch_by_pair[(ae["previous"], ae["next"])] = arel
                if ae.get("previous_version") is not None and ae.get("next_version") is not None:
                    arch_by_ver[(ae.get("project"), ae.get("group"), ae["previous_version"], ae["next_version"])] = arel

            for te in top_edges:
                trel = te.get("relation")
                if not isinstance(trel, str):
                    continue
                matched_arel = arch_by_pair.get((te.get("previous"), te.get("next")))
                if matched_arel is None:
                    matched_arel = arch_by_ver.get(
                        (te.get("project"), te.get("group"), te.get("previous_version"), te.get("next_version"))
                    )
                if matched_arel is not None and trel != matched_arel:
                    errors.append(
                        {
                            "code": "version_relation_drift",
                            "previous": te.get("previous"),
                            "next": te.get("next"),
                            "top_level_relation": trel,
                            "archive_manifest_relation": matched_arel,
                            "detail": (
                                f"Schema wording drift on edge ({te.get('previous')} -> {te.get('next')}): "
                                f"top-level result.json uses '{trel}' while archive/result.json uses '{matched_arel}'."
                            ),
                        }
                    )

    valid = len(errors) == 0
    return {
        "valid": valid,
        "status": "passed" if valid else "failed",
        "result_path": str(result_path),
        "summary": {
            "case_id": case_id,
            "reported_status": status,
            "sources_count": sources_count,
            "uncertainties_count": unc_count,
            "failed_count": len(failed_items),
            "unresolved_conflict_count": len(unresolved_conflicts),
            "archive_cross_checked": archive_cross_checked,
            "contract_checked": contract_checked,
            "error_count": len(errors),
            "warning_count": len(warnings),
        },
        "errors": errors,
        "warnings": warnings,
    }


def _emit(payload: Dict[str, Any], output_path: Optional[Path]) -> None:
    text = json.dumps(payload, ensure_ascii=False, indent=2) + "\n"
    if output_path is not None:
        output_path = Path(output_path)
        output_path.parent.mkdir(parents=True, exist_ok=True)
        output_path.write_text(text, encoding="utf-8")
    sys.stdout.write(text)


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description=__doc__)
    sub = parser.add_subparsers(dest="command", required=True)

    p_inv = sub.add_parser("inventory", help="Scan a directory and report hashes, duplicates, conflicts, and errors")
    p_inv.add_argument("--root", type=Path, required=True, help="Root directory to scan")
    p_inv.add_argument("--output", type=Path, default=None, help="Optional JSON output file path")

    p_meta = sub.add_parser("normalize-meta", help="Canonicalize metadata to BibTeX & CSL-JSON with zero fabrication")
    p_meta.add_argument("--input", type=Path, required=True, help="Path to metadata JSON file")
    p_meta.add_argument("--bibtex", type=Path, default=None, help="Optional output .bib file path")
    p_meta.add_argument("--csl", type=Path, default=None, help="Optional output CSL-JSON file path")
    p_meta.add_argument("--output", type=Path, default=None, help="Optional JSON report output file path")
    p_meta.add_argument("--strict", action="store_true", help="Exit 1 when validation errors are detected")

    p_arch = sub.add_parser("verify-archive", help="Verify archived files, silent drops, dedup waste, and lineage")
    p_arch.add_argument("--manifest", type=Path, required=True, help="Path to archive manifest JSON")
    p_arch.add_argument("--archive-root", type=Path, required=True, help="Root directory containing archived files")
    p_arch.add_argument("--source-root", type=Path, default=None, help="Optional source directory for silent-drop check")
    p_arch.add_argument(
        "--no-source-scan",
        action="store_true",
        help="Do not automatically scan manifest.source_root when --source-root is omitted",
    )
    p_arch.add_argument("--output", type=Path, default=None, help="Optional JSON output file path")
    p_arch.add_argument("--strict", action="store_true", help="Exit 1 when verification errors are detected")

    p_res = sub.add_parser("verify-result", help="Contract-friendly validation of final result.json")
    p_res.add_argument("--result", type=Path, required=True, help="Path to final result.json")
    p_res.add_argument(
        "--archive-manifest",
        type=Path,
        default=None,
        help="Optional archive/result.json path to cross-check counts and version edge relation vocabulary",
    )
    p_res.add_argument(
        "--case",
        type=Path,
        default=None,
        help="Optional /input/case.json path to verify native output_contract fields",
    )
    p_res.add_argument("--output", type=Path, default=None, help="Optional JSON output file path")
    p_res.add_argument("--strict", action="store_true", help="Exit 1 when verification errors are detected")

    return parser


def main(argv: Optional[List[str]] = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)

    if args.command == "inventory":
        report = run_inventory(args.root)
        _emit(report, args.output)
        return 0

    if args.command == "normalize-meta":
        report = run_normalize_meta(args.input, bibtex_out=args.bibtex, csl_out=args.csl)
        _emit(report, args.output)
        if args.strict and not report["valid"]:
            return 1
        return 0

    if args.command == "verify-archive":
        report = run_verify_archive(
            manifest_path=args.manifest,
            archive_root=args.archive_root,
            source_root=args.source_root,
            no_source_scan=args.no_source_scan,
        )
        _emit(report, args.output)
        if args.strict and not report["valid"]:
            return 1
        return 0

    if args.command == "verify-result":
        report = run_verify_result(
            args.result,
            archive_manifest=args.archive_manifest,
            case_path=args.case,
        )
        _emit(report, args.output)
        if args.strict and not report["valid"]:
            return 1
        return 0

    parser.error(f"Unknown command: {args.command}")
    return 2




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
    raise SystemExit(main())
