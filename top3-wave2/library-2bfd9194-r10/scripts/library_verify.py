#!/usr/bin/env python3
"""Pure Python 3 stdlib verification CLI for scientific file libraries and archives.

Subcommands:
  inventory       Scan a directory tree, hash regular files (SHA-256), group exact
                  duplicates by content hash, flag same-name/different-hash conflicts,
                  and honestly record unreadable paths or symlinks.
  verify-archive  Verify archived file existence and SHA-256 integrity, detect silent
                  source drops, check skipped/failed recovery records, and validate
                  version-chain lineage (supersedes / alias_of / versions) for cycles
                  and dangling targets.
  verify-result   Validate final result.json schema (case_id, status, sources,
                  uncertainties) and enforce honest partial status whenever failures,
                  issues, or unresolved conflicts are present.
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


CHUNK_SIZE = 1024 * 1024
VALID_RESULT_STATUSES = {"completed", "complete", "partial", "failed", "blocked"}
VALID_VERSION_RELATIONS = {"supersedes", "observed_version_order"}
_UNBUNDLED_SCRIPT_RE = re.compile(
    r"(?<![A-Za-z0-9_./-])((?:scripts/)?(?:library_verify|archive|handoff)\.py)(?![A-Za-z0-9_-])"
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
            "recovery": "Verify directory read/execute permissions and re-run inventory.",
        }
        unreadable.append(record)
        issues.append(record)

    for dirpath, dirnames, filenames in os.walk(
        str(root), topdown=True, onerror=on_walk_error, followlinks=False
    ):
        dirnames.sort()
        filenames.sort()
        current_dir = Path(dirpath)

        # Detect symlinked directories without traversing them.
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
                    "recovery": "Inspect directory metadata/permissions and re-run inventory.",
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
                        "recovery": "Verify real target location and archive target directly if in scope.",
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
                    "recovery": "Check file permissions or filesystem health and re-run inventory.",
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
                        "recovery": "Resolve symlink target manually if it belongs in the archive.",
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
                    "recovery": "Grant read permission or obtain an intact copy from the file owner, then re-run.",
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
                # Canonicalize rotation for deduplication.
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

    with manifest_path.open("r", encoding="utf-8") as fh:
        manifest = json.load(fh)

    if not isinstance(manifest, dict):
        return {
            "valid": False,
            "status": "failed",
            "errors": [{"code": "invalid_manifest", "detail": "Manifest root must be a JSON object"}],
            "warnings": [],
            "summary": {},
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

    # 1. Verify every archived file exists and matches recorded SHA-256.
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

    # 4. Silent-drop detection.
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

    # 5. Version-chain lineage validation (supersedes / alias_of / versions).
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

    cycles = _detect_cycles(lineage_adj)
    for cycle in cycles:
        errors.append(
            {
                "code": "version_chain_cycle",
                "cycle": cycle,
                "detail": "Cycle detected in version/alias lineage: " + " -> ".join(cycle),
            }
        )

    # 6. Verify no deduplicated file was accidentally copied onto disk as a duplicate file.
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

    # 7. If SHA256SUMS.txt exists at archive_root, verify every entry against disk.
    sha256sums_path = archive_root / "SHA256SUMS.txt"
    sha256sums_checked = False
    sha256sums_entries = 0
    if sha256sums_path.exists():
        sha256sums_checked = True
        listed_destinations: Set[str] = set()
        try:
            raw_lines = sha256sums_path.read_text(encoding="utf-8").splitlines()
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

        # Ensure every physically archived file in manifest is listed in SHA256SUMS.txt.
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
        if not (base_dir / rel_script).is_file():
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


def run_verify_result(result_path: Path, archive_manifest: Optional[Path] = None) -> Dict[str, Any]:
    result_path = Path(result_path).resolve()
    with result_path.open("r", encoding="utf-8") as fh:
        data = json.load(fh)

    if not isinstance(data, dict):
        return {
            "valid": False,
            "status": "failed",
            "errors": [{"code": "invalid_result_root", "detail": "result.json must be a JSON object"}],
            "warnings": [],
            "summary": {},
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

    sources = data.get("sources")
    if not isinstance(sources, list):
        errors.append({"code": "missing_sources", "detail": "'sources' must be a list"})

    uncertainties = data.get("uncertainties")
    if not isinstance(uncertainties, list):
        errors.append({"code": "missing_uncertainties", "detail": "'uncertainties' must be a list"})

    failed_items = data.get("failed", [])
    error_items = data.get("errors", [])
    issue_items = data.get("issues", [])
    conflict_items = data.get("conflicts", [])
    unresolved_conflict_items = data.get("unresolved_conflicts", [])

    if not isinstance(failed_items, list):
        errors.append({"code": "invalid_failed_field", "detail": "'failed' must be a list if present"})
        failed_items = []
    if not isinstance(error_items, list):
        errors.append({"code": "invalid_errors_field", "detail": "'errors' must be a list if present"})
        error_items = []
    if not isinstance(issue_items, list):
        errors.append({"code": "invalid_issues_field", "detail": "'issues' must be a list if present"})
        issue_items = []
    if not isinstance(conflict_items, list):
        errors.append({"code": "invalid_conflicts_field", "detail": "'conflicts' must be a list if present"})
        conflict_items = []
    if not isinstance(unresolved_conflict_items, list):
        errors.append(
            {"code": "invalid_unresolved_conflicts_field", "detail": "'unresolved_conflicts' must be a list if present"}
        )
        unresolved_conflict_items = []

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

    if norm_status == "partial" and isinstance(uncertainties, list) and not uncertainties and not has_blocking_problems:
        warnings.append(
            {
                "code": "partial_without_explanation",
                "detail": "Status is 'partial' but uncertainties, failed, issues, and conflicts are all empty.",
            }
        )

    # Check recovery_steps and per-item recovery fields for unbundled relative Skill scripts.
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

    # Validate explicit change_records / rollback_records when provided.
    raw_change_records = data.get("change_records")
    change_records_count = 0
    if raw_change_records is not None:
        if not isinstance(raw_change_records, list):
            errors.append(
                {
                    "code": "invalid_change_records",
                    "detail": "'change_records' must be a list of structured objects when present",
                }
            )
        else:
            change_records_count = len(raw_change_records)
            for idx, rec in enumerate(raw_change_records):
                if not isinstance(rec, dict) or not rec:
                    errors.append(
                        {
                            "code": "invalid_change_record_entry",
                            "index": idx,
                            "detail": f"change_records[{idx}] must be a non-empty object",
                        }
                    )
                    continue
                if not any(
                    k in rec for k in ("action", "operation", "type", "source", "destination", "path", "target", "rollback", "revert")
                ):
                    errors.append(
                        {
                            "code": "invalid_change_record_entry",
                            "index": idx,
                            "detail": f"change_records[{idx}] must include action/path/rollback metadata",
                        }
                    )
                for pkey in ("source", "destination", "path", "target"):
                    pval = rec.get(pkey)
                    if isinstance(pval, str) and pval.strip() and not _is_safe_rel_path(pval):
                        errors.append(
                            {
                                "code": "non_portable_change_record_path",
                                "field": f"change_records[{idx}].{pkey}",
                                "path": pval,
                                "detail": f"Path '{pval}' in change_records[{idx}].{pkey} must be a portable relative path",
                            }
                        )
                for rkey in ("rollback", "revert", "recovery", "recovery_step"):
                    rval = rec.get(rkey)
                    if isinstance(rval, str):
                        for script_ref in _find_unbundled_script_refs(rval, base_dir):
                            errors.append(
                                {
                                    "code": "unbundled_script_in_recovery_steps",
                                    "field": f"change_records[{idx}].{rkey}",
                                    "script": script_ref,
                                    "detail": (
                                        f"Rollback instruction in 'change_records[{idx}].{rkey}' references "
                                        f"unbundled script '{script_ref}'."
                                    ),
                                }
                            )

    raw_rollback_records = data.get("rollback_records")
    if raw_rollback_records is not None:
        if not isinstance(raw_rollback_records, list):
            errors.append(
                {
                    "code": "invalid_rollback_records",
                    "detail": "'rollback_records' must be a list when present",
                }
            )
        else:
            for idx, rec in enumerate(raw_rollback_records):
                if isinstance(rec, str):
                    for script_ref in _find_unbundled_script_refs(rec, base_dir):
                        errors.append(
                            {
                                "code": "unbundled_script_in_recovery_steps",
                                "field": f"rollback_records[{idx}]",
                                "script": script_ref,
                                "detail": f"Rollback instruction in 'rollback_records[{idx}]' references unbundled script '{script_ref}'.",
                            }
                        )
                elif isinstance(rec, dict):
                    for pkey in ("source", "destination", "path", "target"):
                        pval = rec.get(pkey)
                        if isinstance(pval, str) and pval.strip() and not _is_safe_rel_path(pval):
                            errors.append(
                                {
                                    "code": "non_portable_change_record_path",
                                    "field": f"rollback_records[{idx}].{pkey}",
                                    "path": pval,
                                    "detail": f"Path '{pval}' in rollback_records[{idx}].{pkey} must be a portable relative path",
                                }
                            )
                    for rkey in ("step", "instruction", "command", "rollback", "revert", "recovery", "recovery_step", "detail"):
                        rval = rec.get(rkey)
                        if isinstance(rval, str):
                            for script_ref in _find_unbundled_script_refs(rval, base_dir):
                                errors.append(
                                    {
                                        "code": "unbundled_script_in_recovery_steps",
                                        "field": f"rollback_records[{idx}].{rkey}",
                                        "script": script_ref,
                                        "detail": f"Rollback instruction in 'rollback_records[{idx}].{rkey}' references unbundled script '{script_ref}'.",
                                    }
                                )
                else:
                    errors.append(
                        {
                            "code": "invalid_rollback_records",
                            "index": idx,
                            "detail": f"rollback_records[{idx}] must be a string or object",
                        }
                    )

    rollback_records_present = bool(
        (isinstance(raw_recovery_steps, list) and len(raw_recovery_steps) > 0)
        or (isinstance(raw_change_records, list) and len(raw_change_records) > 0)
        or (isinstance(raw_rollback_records, list) and len(raw_rollback_records) > 0)
        or bool(data.get("rollback_plan"))
    )
    if not rollback_records_present:
        warnings.append(
            {
                "code": "missing_rollback_or_recovery_records",
                "detail": "No recovery_steps, change_records, or rollback_records provided for handoff auditability.",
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
    elif isinstance(data.get("archive_manifest"), str) and data["archive_manifest"].strip():
        cand = Path(data["archive_manifest"])
        if not cand.is_absolute():
            cand = (base_dir / cand).resolve()
        if cand.is_file():
            manifest_to_check = cand

    archive_cross_checked = False
    if manifest_to_check is not None:
        try:
            with manifest_to_check.open("r", encoding="utf-8") as afh:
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
            "sources_count": len(sources) if isinstance(sources, list) else 0,
            "uncertainties_count": len(uncertainties) if isinstance(uncertainties, list) else 0,
            "failed_count": len(failed_items),
            "unresolved_conflict_count": len(unresolved_conflicts),
            "archive_cross_checked": archive_cross_checked,
            "change_records_count": change_records_count,
            "rollback_records_present": rollback_records_present,
            "error_count": len(errors),
            "warning_count": len(warnings),
        },
        "errors": errors,
        "warnings": warnings,
    }


def run_audit(
    result_path: Optional[Path] = None,
    manifest_path: Optional[Path] = None,
    archive_root: Optional[Path] = None,
    source_root: Optional[Path] = None,
    no_source_scan: bool = False,
) -> Dict[str, Any]:
    """Single-pass combined audit of archive integrity and result.json contract."""
    resolved_manifest: Optional[Path] = Path(manifest_path).resolve() if manifest_path is not None else None
    resolved_archive_root: Optional[Path] = Path(archive_root).resolve() if archive_root is not None else None

    if resolved_manifest is None and result_path is not None:
        rpath = Path(result_path).resolve()
        try:
            with rpath.open("r", encoding="utf-8") as fh:
                rdata = json.load(fh)
            if isinstance(rdata, dict) and isinstance(rdata.get("archive_manifest"), str) and rdata["archive_manifest"].strip():
                cand = Path(rdata["archive_manifest"])
                if not cand.is_absolute():
                    cand = (rpath.parent / cand).resolve()
                if cand.is_file():
                    resolved_manifest = cand
        except (OSError, json.JSONDecodeError):
            pass

    if resolved_manifest is not None and resolved_archive_root is None:
        resolved_archive_root = resolved_manifest.parent

    if result_path is None and (resolved_manifest is None or resolved_archive_root is None):
        return {
            "valid": False,
            "status": "failed",
            "errors": [
                {
                    "code": "missing_audit_targets",
                    "scope": "audit",
                    "detail": "Provide --result and/or --manifest with --archive-root.",
                }
            ],
            "warnings": [],
            "summary": {
                "archive_checked": False,
                "result_checked": False,
                "error_count": 1,
                "warning_count": 0,
            },
            "archive": None,
            "result": None,
        }

    archive_report: Optional[Dict[str, Any]] = None
    result_report: Optional[Dict[str, Any]] = None
    combined_errors: List[Dict[str, Any]] = []
    combined_warnings: List[Dict[str, Any]] = []

    if resolved_manifest is not None and resolved_archive_root is not None:
        archive_report = run_verify_archive(
            manifest_path=resolved_manifest,
            archive_root=resolved_archive_root,
            source_root=source_root,
            no_source_scan=no_source_scan,
        )
        for err in archive_report.get("errors", []):
            item = dict(err)
            item.setdefault("scope", "archive")
            combined_errors.append(item)
        for warn in archive_report.get("warnings", []):
            item = dict(warn)
            item.setdefault("scope", "archive")
            combined_warnings.append(item)

    if result_path is not None:
        result_report = run_verify_result(result_path, archive_manifest=resolved_manifest)
        for err in result_report.get("errors", []):
            item = dict(err)
            item.setdefault("scope", "result")
            combined_errors.append(item)
        for warn in result_report.get("warnings", []):
            item = dict(warn)
            item.setdefault("scope", "result")
            combined_warnings.append(item)

    valid = len(combined_errors) == 0
    return {
        "valid": valid,
        "status": "passed" if valid else "failed",
        "summary": {
            "archive_checked": archive_report is not None,
            "result_checked": result_report is not None,
            "error_count": len(combined_errors),
            "warning_count": len(combined_warnings),
            "archive_summary": archive_report.get("summary") if archive_report else None,
            "result_summary": result_report.get("summary") if result_report else None,
        },
        "errors": combined_errors,
        "warnings": combined_warnings,
        "archive": archive_report,
        "result": result_report,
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

    p_arch = sub.add_parser("verify-archive", help="Verify archived files, silent drops, and version lineage")
    p_arch.add_argument("--manifest", type=Path, required=True, help="Path to archive manifest JSON")
    p_arch.add_argument("--archive-root", type=Path, required=True, help="Root directory containing archived files")
    p_arch.add_argument("--source-root", type=Path, default=None, help="Optional source directory for silent-drop check")
    p_arch.add_argument(
        "--no-source-scan",
        action="store_true",
        help="Do not automatically scan manifest.source_root when --source-root is omitted",
    )
    p_arch.add_argument("--output", type=Path, default=None, help="Optional JSON output file path")
    p_arch.add_argument(
        "--strict",
        action="store_true",
        help="Exit with code 1 when validation fails (default: non-blocking exit 0)",
    )

    p_res = sub.add_parser("verify-result", help="Validate final result.json contract and honest status")
    p_res.add_argument("--result", type=Path, required=True, help="Path to final result.json")
    p_res.add_argument(
        "--archive-manifest",
        type=Path,
        default=None,
        help="Optional archive/result.json path to cross-check counts and version edge relation vocabulary",
    )
    p_res.add_argument("--output", type=Path, default=None, help="Optional JSON output file path")
    p_res.add_argument(
        "--strict",
        action="store_true",
        help="Exit with code 1 when validation fails (default: non-blocking exit 0)",
    )

    p_aud = sub.add_parser(
        "audit",
        help="Single-pass non-blocking audit of archive integrity, conservation, SHA-256, version lineage, rollback records, and result.json",
    )
    p_aud.add_argument("--result", type=Path, default=None, help="Path to final result.json")
    p_aud.add_argument("--manifest", type=Path, default=None, help="Path to archive manifest JSON (archive/result.json)")
    p_aud.add_argument("--archive-root", type=Path, default=None, help="Root directory containing archived files")
    p_aud.add_argument("--source-root", type=Path, default=None, help="Optional source directory for 100% file conservation check")
    p_aud.add_argument(
        "--no-source-scan",
        action="store_true",
        help="Do not automatically scan manifest.source_root when --source-root is omitted",
    )
    p_aud.add_argument("--output", type=Path, default=None, help="Optional JSON output file path")
    p_aud.add_argument(
        "--strict",
        action="store_true",
        help="Exit with code 1 when validation fails (default: non-blocking exit 0)",
    )

    return parser


def main(argv: Optional[List[str]] = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)

    if args.command == "inventory":
        report = run_inventory(args.root)
        _emit(report, args.output)
        return 0

    if args.command == "verify-archive":
        report = run_verify_archive(
            manifest_path=args.manifest,
            archive_root=args.archive_root,
            source_root=args.source_root,
            no_source_scan=args.no_source_scan,
        )
        _emit(report, args.output)
        return (0 if report["valid"] else 1) if args.strict else 0

    if args.command == "verify-result":
        report = run_verify_result(args.result, archive_manifest=args.archive_manifest)
        _emit(report, args.output)
        return (0 if report["valid"] else 1) if args.strict else 0

    if args.command == "audit":
        report = run_audit(
            result_path=args.result,
            manifest_path=args.manifest,
            archive_root=args.archive_root,
            source_root=args.source_root,
            no_source_scan=args.no_source_scan,
        )
        _emit(report, args.output)
        return (0 if report["valid"] else 1) if args.strict else 0

    parser.error(f"Unknown command: {args.command}")
    return 2


if __name__ == "__main__":
    raise SystemExit(main())
