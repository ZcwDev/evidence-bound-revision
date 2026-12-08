"""Build a verified, source-preserving, content-deduplicated research archive in a new location."""
import argparse
from collections import defaultdict
import io
import json
import os
from pathlib import Path
import stat

from bibmeta import audit_bibliographic_fields
from paths import absolute, directory, reader, digest, publish


VALID_VERSION_RELATIONS = ("supersedes", "observed_version_order")
VALID_LIFECYCLE_RELATIONS = (
    "preprint_to_published",
    "erratum_of",
    "corrigendum_of",
    "retraction_of",
)
VALID_ATTACHMENT_RELATIONS = ("attachment_of", "annotation_of", "supplement_of")
_LIFECYCLE_STAGE_ORDER = {
    "draft": 1,
    "preprint": 2,
    "published": 3,
    "erratum": 4,
    "corrigendum": 4,
    "retraction": 5,
}
_ALIAS_NAME_TOKENS = ("_alias", "-alias", "alias_", "_copy", "-copy", "_dup", "-dup")
_VERSION_NOTE_ORIGIN_TOKENS = ("version_note", "admin", "manifest", "declared")


def norm_segment(value):
    if not isinstance(value, str) or value in ("", ".", "..") or any(c in value for c in "/\\\0"):
        raise ValueError("Invalid archive directory segment")
    return value


def _str_targets(declared, key):
    raw = declared.get(key)
    if isinstance(raw, str) and raw:
        return {raw}
    if isinstance(raw, list):
        return {item for item in raw if isinstance(item, str) and item}
    return set()


def _supersedes_targets(declared):
    return _str_targets(declared, "supersedes")


def _canonical_priority(candidate, metadata, alias_targets):
    """Deterministic priority key: metadata/version-note-declared canonical paths win over aliases."""
    relative = candidate["relative"]
    declared = candidate["metadata"]
    in_meta = relative in metadata
    is_explicit_canonical = declared.get("canonical") is True
    is_alias_target = relative in alias_targets
    is_marked_alias = (
        bool(declared.get("alias_of"))
        or declared.get("is_alias") is True
        or str(declared.get("role", "")).lower() == "alias"
    )
    has_supersedes = bool(_supersedes_targets(declared))
    group = declared.get("group")
    version = declared.get("version")
    has_valid_version = (
        isinstance(group, str)
        and bool(group)
        and type(version) is int
        and version > 0
    )
    stem = Path(relative).stem
    matches_group_name = isinstance(group, str) and bool(group) and stem == group
    origin_text = " ".join(
        str(declared.get(k, "")) for k in ("metadata_origin", "declared_in", "provenance")
    ).lower()
    has_version_note_origin = any(tok in origin_text for tok in _VERSION_NOTE_ORIGIN_TOKENS)
    stem_lower = stem.lower()
    looks_like_alias_name = any(tok in stem_lower for tok in _ALIAS_NAME_TOKENS)
    return (
        0 if is_explicit_canonical else 1,
        0 if is_alias_target else 1,
        1 if is_marked_alias else 0,
        0 if in_meta else 1,
        0 if has_version_note_origin else 1,
        0 if has_supersedes else 1,
        0 if has_valid_version else 1,
        0 if matches_group_name else 1,
        1 if looks_like_alias_name else 0,
        relative,
    )


def archive(source, output, metadata):
    source, output = absolute(source), absolute(output)
    with directory(source):
        pass
    if output.is_relative_to(source):
        raise ValueError("source and archive must be separate")
    with directory(output.parent) as parent_fd:
        os.mkdir(output.name, dir_fd=parent_fd)

    # Avoid creating nested archive/archive/... when output already ends with "archive".
    archive_prefix = Path() if output.name == "archive" else Path("archive")

    files, deduplicated, issues, logs = [], [], [], []
    blobs, groups = defaultdict(list), defaultdict(list)
    lifecycle_groups = defaultdict(list)
    candidates_by_hash = defaultdict(list)
    seen = set()
    canonical_by_hash = {}

    alias_targets = {
        fields["alias_of"]
        for fields in metadata.values()
        if isinstance(fields, dict) and isinstance(fields.get("alias_of"), str) and fields["alias_of"]
    }

    def walk_error(error):
        issues.append({
            "source": str(error.filename),
            "reason": "directory_unreadable",
            "recovery": "Verify read/execute permissions on the directory and obtain a readable handoff copy.",
        })

    # Phase 1: Walk source safely, hash all regular files, and collect metadata candidates.
    with directory(source) as source_fd:
        for folder, dirs, names, folder_fd in os.fwalk(".", onerror=walk_error, dir_fd=source_fd):
            parent = source / folder
            for name in sorted(dirs + names):
                path = parent / name
                relative = path.relative_to(source).as_posix()
                mode = os.stat(name, dir_fd=folder_fd, follow_symlinks=False).st_mode
                if not (stat.S_ISREG(mode) or stat.S_ISDIR(mode)):
                    if name in dirs:
                        dirs.remove(name)
                    issues.append({
                        "source": relative,
                        "reason": "symlink_or_nonregular",
                        "recovery": "Inspect the symlink target manually and supply the regular file directly if in scope.",
                    })
                    continue
                if name in dirs:
                    continue
                seen.add(relative)
                declared = metadata.get(relative, {})
                if relative in metadata:
                    raw_origin = declared.get("metadata_origin")
                    meta_origin = raw_origin if isinstance(raw_origin, str) and raw_origin.strip() else "user_mapping"
                else:
                    meta_origin = "not_provided"
                try:
                    project = norm_segment(declared.get("project", "unclassified"))
                    kind = norm_segment(declared.get("type", "unclassified"))
                    content = digest(path)
                except (OSError, ValueError) as error:
                    issues.append({
                        "source": relative,
                        "reason": type(error).__name__,
                        "detail": str(error),
                        "recovery": "Check file readability and metadata segment names, then supply an intact copy.",
                    })
                    continue

                # Audit bibliographic identifiers if present without fabricating missing fields.
                for finding in audit_bibliographic_fields(declared, path_prefix=relative):
                    issues.append({
                        "source": relative,
                        "reason": finding["code"],
                        "detail": finding["detail"],
                        "recovery": "Verify the bibliographic identifier or year against the original source document and correct or leave blank.",
                    })

                candidates_by_hash[content].append({
                    "path": path,
                    "relative": relative,
                    "project": project,
                    "kind": kind,
                    "sha256": content,
                    "metadata": declared,
                    "metadata_origin": meta_origin,
                })
                blobs[content].append(relative)
                if "group" in declared or "version" in declared:
                    group, version = declared.get("group"), declared.get("version")
                    if isinstance(group, str) and group and type(version) is int and version > 0:
                        groups[(project, group)].append((version, relative, content))
                    elif isinstance(group, str) and group and isinstance(declared.get("stage"), str):
                        stage = declared["stage"].strip().lower()
                        if stage in _LIFECYCLE_STAGE_ORDER:
                            lifecycle_groups[(project, group)].append((_LIFECYCLE_STAGE_ORDER[stage], stage, relative, content))
                        else:
                            issues.append({
                                "source": relative,
                                "reason": "ambiguous_version_metadata",
                                "recovery": "Confirm non-empty string 'group' and positive integer 'version' or valid lifecycle 'stage' with the data owner.",
                            })
                    else:
                        issues.append({
                            "source": relative,
                            "reason": "ambiguous_version_metadata",
                            "recovery": "Confirm non-empty string 'group' and positive integer 'version' with the data owner.",
                        })
            dirs.sort()

    # Phase 2: Select metadata/version-note-declared canonical file per SHA-256 and publish once.
    ordered_groups = []
    for content, group_candidates in candidates_by_hash.items():
        ranked = sorted(
            group_candidates,
            key=lambda cand: _canonical_priority(cand, metadata, alias_targets),
        )
        ordered_groups.append((ranked[0]["relative"], content, ranked))
    ordered_groups.sort(key=lambda item: item[0])

    for _, content, ranked in ordered_groups:
        winner = ranked[0]
        destination = archive_prefix / winner["project"] / winner["kind"] / content / winner["path"].name
        copied = output / destination
        try:
            with reader(winner["path"]) as original:
                publish(copied, original, content)
            if digest(copied) != content:
                raise OSError("archive verification failed")
        except (OSError, ValueError) as error:
            issues.append({
                "source": winner["relative"],
                "reason": type(error).__name__,
                "detail": str(error),
                "recovery": "Verify output storage availability and permissions, then retry archiving from source.",
            })
            continue

        row = {
            "source": winner["relative"],
            "destination": destination.as_posix(),
            "sha256": content,
            "metadata": winner["metadata"],
            "metadata_origin": winner["metadata_origin"],
        }
        files.append(row)
        canonical_by_hash[content] = row
        logs.append({
            "source": winner["relative"],
            "destination": row["destination"],
            "operation": "verified_sha256",
        })

        for alias_cand in ranked[1:]:
            dedup_row = {
                "source": alias_cand["relative"],
                "canonical": row["source"],
                "canonical_destination": row["destination"],
                "sha256": content,
                "metadata": alias_cand["metadata"],
                "metadata_origin": alias_cand["metadata_origin"],
            }
            deduplicated.append(dedup_row)
            logs.append({
                "source": alias_cand["relative"],
                "canonical": row["source"],
                "destination": row["destination"],
                "operation": "deduplicated_sha256",
            })

    # Phase 3: Build numeric version chains using canonical representatives and unified relation vocabulary.
    versions = []
    for (project, group), entries in sorted(groups.items()):
        by_version = defaultdict(list)
        for entry in entries:
            by_version[entry[0]].append(entry)
        if any(len({entry[2] for entry in same_version}) > 1 for same_version in by_version.values()):
            issues.append({
                "project": project,
                "group": group,
                "reason": "repeated_version_number",
                "entries": sorted(entries),
                "recovery": "Confirm distinct version numbers with the data owner for files sharing the same version label but different SHA-256 hashes.",
            })
            continue

        ordered_versions = sorted(by_version.keys())
        representatives = []
        aliases = []
        version_path_sets = {}
        for ver_num in ordered_versions:
            same_version = by_version[ver_num]
            sha = same_version[0][2]
            canon_src = canonical_by_hash[sha]["source"] if sha in canonical_by_hash else None
            same_version.sort(key=lambda e: (0 if e[1] == canon_src else 1, e[1]))
            representatives.append(same_version[0])
            version_path_sets[ver_num] = {e[1] for e in same_version}
            if len(same_version) > 1:
                aliases.append({"member": same_version[0][1], "paths": [e[1] for e in same_version[1:]]})

        version = {
            "project": project,
            "group": group,
            "members": [e[1] for e in representatives],
            "edges": [
                {"previous": old[1], "next": new[1], "content_changed": old[2] != new[2]}
                for old, new in zip(representatives, representatives[1:])
            ],
            "nodes": [
                {"source": name, "version": number, "sha256": sha}
                for number, name, sha in representatives
            ],
        }
        for edge, old, new in zip(version["edges"], representatives, representatives[1:]):
            start, end = old[0], new[0]
            old_paths = version_path_sets[start]
            new_paths = version_path_sets[end]
            explicit_supersedes = any(
                bool(_supersedes_targets(metadata.get(p, {})) & old_paths)
                for p in new_paths
            )
            relation = "supersedes" if explicit_supersedes else "observed_version_order"
            edge.update(
                previous_version=start,
                next_version=end,
                relation=relation,
                intervening_range=[start + 1, end - 1] if end > start + 1 else None,
                unavailable_declarations=[
                    {"source": path, "metadata": fields}
                    for path, fields in sorted(metadata.items())
                    if path not in seen
                    and fields.get("group") == group
                    and fields.get("project") == project
                    and type(fields.get("version")) is int
                    and start < fields["version"] < end
                ],
            )
        if aliases:
            version["aliases"] = aliases
        versions.append(version)

    # Phase 4: Build scholarly cross-version lifecycle links (preprint -> published -> erratum/retraction)
    # and preserve unique attachments/annotations without losing any unique file.
    lifecycle_links = []
    seen_lifecycle_keys = set()
    attachments = []
    known_archived = {row["source"] for row in files} | {row["source"] for row in deduplicated}

    for (project, group), stage_entries in sorted(lifecycle_groups.items()):
        stage_entries.sort(key=lambda item: (item[0], item[2]))
        for old_item, new_item in zip(stage_entries, stage_entries[1:]):
            _, old_stage, old_src, old_sha = old_item
            _, new_stage, new_src, new_sha = new_item
            if old_stage == "preprint" and new_stage == "published":
                rel_name = "preprint_to_published"
            elif new_stage == "erratum":
                rel_name = "erratum_of"
            elif new_stage == "corrigendum":
                rel_name = "corrigendum_of"
            elif new_stage == "retraction":
                rel_name = "retraction_of"
            else:
                rel_name = "observed_version_order"
            lkey = (old_src, new_src, rel_name)
            if lkey not in seen_lifecycle_keys:
                seen_lifecycle_keys.add(lkey)
                lifecycle_links.append({
                    "project": project,
                    "group": group,
                    "previous": old_src,
                    "previous_stage": old_stage,
                    "next": new_src,
                    "next_stage": new_stage,
                    "relation": rel_name,
                    "content_changed": old_sha != new_sha,
                })

    explicit_lifecycle_fields = (
        ("published_version_of", "preprint_to_published"),
        ("erratum_of", "erratum_of"),
        ("corrigendum_of", "corrigendum_of"),
        ("retraction_of", "retraction_of"),
    )
    for row in files:
        src = row["source"]
        declared = row["metadata"]
        if not isinstance(declared, dict):
            continue
        for field_name, rel_name in explicit_lifecycle_fields:
            for target in sorted(_str_targets(declared, field_name)):
                if target not in known_archived:
                    issues.append({
                        "source": src,
                        "reason": "dangling_lifecycle_target",
                        "target": target,
                        "relation": rel_name,
                        "recovery": f"Verify whether '{target}' exists in the source library and include it before linking '{src}'.",
                    })
                else:
                    lkey = (target, src, rel_name)
                    if lkey not in seen_lifecycle_keys:
                        seen_lifecycle_keys.add(lkey)
                        lifecycle_links.append({
                            "previous": target,
                            "next": src,
                            "relation": rel_name,
                        })
        for attach_field in VALID_ATTACHMENT_RELATIONS:
            for parent_target in sorted(_str_targets(declared, attach_field)):
                if parent_target not in known_archived:
                    issues.append({
                        "source": src,
                        "reason": "dangling_attachment_parent",
                        "target": parent_target,
                        "relation": attach_field,
                        "recovery": f"Confirm parent document '{parent_target}' for '{src}' and supply it in the handoff if required.",
                    })
                else:
                    attachments.append({
                        "source": src,
                        "destination": row["destination"],
                        "sha256": row["sha256"],
                        "parent": parent_target,
                        "relation": attach_field,
                    })

    for relative in sorted(set(metadata) - seen):
        issues.append({
            "source": relative,
            "reason": "metadata_target_unavailable",
            "metadata": metadata[relative],
            "recovery": (
                f"Obtain the authentic '{relative}' file from the originating workstation or data owner, "
                "verify its SHA-256 checksum, and include it in a follow-up handoff."
            ),
        })

    # Emit standard SHA256SUMS.txt at the archive root for tool-independent verification.
    checksum_lines = [
        f"{row['sha256']}  {row['destination']}"
        for row in sorted(files, key=lambda r: r["destination"])
    ]
    checksum_payload = ("\n".join(checksum_lines) + ("\n" if checksum_lines else "")).encode("utf-8")
    publish(output / "SHA256SUMS.txt", io.BytesIO(checksum_payload))

    duplicates_list = []
    for key, values in sorted(blobs.items()):
        if len(values) > 1:
            canon_src = canonical_by_hash[key]["source"] if key in canonical_by_hash else sorted(values)[0]
            ordered_sources = [canon_src] + sorted(p for p in values if p != canon_src)
            duplicates_list.append({"sha256": key, "canonical": canon_src, "sources": ordered_sources})

    result = {
        "source_root": str(source),
        "checksums_file": "SHA256SUMS.txt",
        "counts": {
            "archived": len(files),
            "deduplicated": len(deduplicated),
            "issues": len(issues),
        },
        "files": files,
        "deduplicated": deduplicated,
        "duplicates": duplicates_list,
        "versions": versions,
        "lifecycle_links": lifecycle_links,
        "attachments": attachments,
        "issues": issues,
        "operations": logs,
        "status": "partial" if issues else "complete",
    }
    summary = output / "result.json"
    payload = (json.dumps(result, ensure_ascii=False, indent=2) + "\n").encode("utf-8")
    publish(summary, io.BytesIO(payload))
    return result


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("source", type=Path)
    parser.add_argument("output", type=Path)
    parser.add_argument("--metadata", type=Path)
    args = parser.parse_args()
    metadata = {}
    if args.metadata:
        with reader(args.metadata) as mapping:
            metadata = json.load(mapping)
    if not isinstance(metadata, dict) or any(not isinstance(v, dict) for v in metadata.values()):
        parser.error("metadata must map each source path to an object")
    archive(args.source, args.output, metadata)
