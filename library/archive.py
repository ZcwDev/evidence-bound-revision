"""Build a verified, source-preserving, content-deduplicated research archive in a new location."""
import argparse
from collections import defaultdict
import io
import json
import os
from pathlib import Path
import stat

from paths import absolute, directory, reader, digest, publish


def norm_segment(value):
    if not isinstance(value, str) or value in ("", ".", "..") or any(c in value for c in "/\\\0"):
        raise ValueError("Invalid archive directory segment")
    return value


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
    seen = set()
    canonical_by_hash = {}

    def walk_error(error):
        issues.append({"source": str(error.filename), "reason": "directory_unreadable"})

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
                    issues.append({"source": relative, "reason": "symlink_or_nonregular"})
                    continue
                if name in dirs:
                    continue
                seen.add(relative)
                declared = metadata.get(relative, {})
                meta_origin = "user_mapping" if relative in metadata else "not_provided"
                try:
                    project = norm_segment(declared.get("project", "unclassified"))
                    kind = norm_segment(declared.get("type", "unclassified"))
                    content = digest(path)
                    if content in canonical_by_hash:
                        canonical = canonical_by_hash[content]
                        dedup_row = {
                            "source": relative,
                            "canonical": canonical["source"],
                            "canonical_destination": canonical["destination"],
                            "sha256": content,
                            "metadata": declared,
                            "metadata_origin": meta_origin,
                        }
                        deduplicated.append(dedup_row)
                        logs.append({
                            "source": relative,
                            "canonical": canonical["source"],
                            "destination": canonical["destination"],
                            "operation": "deduplicated_sha256",
                        })
                    else:
                        destination = archive_prefix / project / kind / content / path.name
                        copied = output / destination
                        with reader(path) as original:
                            publish(copied, original, content)
                        if digest(copied) != content:
                            raise OSError("archive verification failed")
                        row = {
                            "source": relative,
                            "destination": destination.as_posix(),
                            "sha256": content,
                            "metadata": declared,
                            "metadata_origin": meta_origin,
                        }
                        files.append(row)
                        canonical_by_hash[content] = row
                        logs.append({
                            "source": relative,
                            "destination": row["destination"],
                            "operation": "verified_sha256",
                        })
                except (OSError, ValueError) as error:
                    issues.append({"source": relative, "reason": type(error).__name__, "detail": str(error)})
                    continue

                blobs[content].append(relative)
                if "group" in declared or "version" in declared:
                    group, version = declared.get("group"), declared.get("version")
                    if isinstance(group, str) and group and type(version) is int and version > 0:
                        groups[(project, group)].append((version, relative, content))
                    else:
                        issues.append({"source": relative, "reason": "ambiguous_version_metadata"})
            dirs.sort()

    versions = []
    for (project, group), entries in sorted(groups.items()):
        entries.sort()
        by_version = defaultdict(list)
        for entry in entries:
            by_version[entry[0]].append(entry)
        if any(len({entry[2] for entry in same_version}) > 1 for same_version in by_version.values()):
            issues.append({"project": project, "group": group, "reason": "repeated_version_number",
                           "entries": entries})
            continue
        representatives = [same_version[0] for same_version in by_version.values()]
        aliases = [{"member": same_version[0][1], "paths": [e[1] for e in same_version[1:]]}
                   for same_version in by_version.values() if len(same_version) > 1]
        version = {"project": project, "group": group, "members": [e[1] for e in representatives],
                   "edges": [{"previous": old[1], "next": new[1], "content_changed": old[2] != new[2]}
                             for old, new in zip(representatives, representatives[1:])]}
        version["nodes"] = [{"source": name, "version": number, "sha256": sha} for number, name, sha in representatives]
        for edge, old, new in zip(version["edges"], representatives, representatives[1:]):
            start, end = old[0], new[0]
            edge.update(previous_version=start, next_version=end, relation="observed_version_order",
                        intervening_range=[start + 1, end - 1] if end > start + 1 else None,
                        unavailable_declarations=[{"source": path, "metadata": fields} for path, fields in sorted(metadata.items())
                            if path not in seen and fields.get("group") == group and fields.get("project") == project
                            and type(fields.get("version")) is int and start < fields["version"] < end])
        if aliases:
            version["aliases"] = aliases
        versions.append(version)
    for relative in sorted(set(metadata) - seen):
        issues.append({"source": relative, "reason": "metadata_target_unavailable", "metadata": metadata[relative]})

    # Emit standard SHA256SUMS.txt at the archive root for tool-independent verification.
    checksum_lines = [
        f"{row['sha256']}  {row['destination']}"
        for row in sorted(files, key=lambda r: r["destination"])
    ]
    checksum_payload = ("\n".join(checksum_lines) + ("\n" if checksum_lines else "")).encode("utf-8")
    publish(output / "SHA256SUMS.txt", io.BytesIO(checksum_payload))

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
        "duplicates": [
            {"sha256": key, "canonical": values[0], "sources": values}
            for key, values in sorted(blobs.items())
            if len(values) > 1
        ],
        "versions": versions,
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
