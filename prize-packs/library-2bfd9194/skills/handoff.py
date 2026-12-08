"""Query a verified archive manifest or restore one file to a new destination."""
import argparse
from collections import defaultdict
import json
import io
from pathlib import Path


from paths import absolute, directory, reader, digest, publish


def within(root, name):
    path = Path(name)
    if not name or path.is_absolute() or ".." in path.parts:
        raise ValueError("expected a relative path within the requested root")
    target = root / path
    return target


def verified(archive, row):
    path = within(archive, row["destination"])
    if digest(path) != row["sha256"]:
        raise ValueError("archive content failed verification")
    return path


def query(archive, rows, project, term, deduplicated=None):
    aliases_by_canonical = defaultdict(list)
    for d in deduplicated or []:
        if isinstance(d, dict) and isinstance(d.get("canonical"), str) and isinstance(d.get("source"), str):
            aliases_by_canonical[d["canonical"]].append(d["source"])

    results, skipped = [], []
    for row in rows:
        if project is not None and row["metadata"].get("project") != project:
            continue
        path = verified(archive, row)
        item = {key: row[key] for key in ("source", "metadata", "sha256")}
        if row["source"] in aliases_by_canonical:
            item["aliases"] = sorted(aliases_by_canonical[row["source"]])
        if term is None:
            results.append(item)
            continue
        try:
            with reader(path) as binary, io.TextIOWrapper(binary, encoding="utf-8") as stream:
                matches = [{"line": n, "text": line.rstrip("\r\n")} for n, line in enumerate(stream, 1)
                           if term.casefold() in line.casefold()]
        except UnicodeDecodeError:
            skipped.append({"source": row["source"], "reason": "requires_document_reader"})
            continue
        if matches:
            results.append(dict(item, evidence=matches))
    return {"matches": results, "unsearched": skipped}


def restore(archive, manifest, name, root, requested, *, preserve_dir_mtime=False):
    root = absolute(root)
    with directory(root):
        pass
    target = within(root, requested)
    source_root = absolute(manifest["source_root"])
    if target.is_relative_to(source_root) or target.is_relative_to(archive):
        raise ValueError("restore would write inside source or archive")
    row = next((r for r in manifest["files"] if r["source"] == name), None)
    if not row:
        dedup = next((r for r in manifest.get("deduplicated", []) if r["source"] == name), None)
        if dedup:
            dest = dedup.get("canonical_destination")
            if not dest:
                canon = next((r for r in manifest["files"] if r["source"] == dedup.get("canonical")), None)
                dest = canon["destination"] if canon else None
            if dest:
                row = {"source": name, "destination": dest, "sha256": dedup["sha256"]}
    if not row:
        raise ValueError("unknown source")
    content = verified(archive, row)
    with reader(content) as original:
        checksum = publish(target, original, row["sha256"],
                           preserve_dir_mtime_from=root if preserve_dir_mtime else None)
    return {"source": name, "target": str(target), "sha256": checksum}


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("archive", type=Path)
    commands = parser.add_subparsers(dest="action", required=True)
    lookup = commands.add_parser("query")
    lookup.add_argument("--project")
    lookup.add_argument("--text")
    recover = commands.add_parser("restore")
    recover.add_argument("source")
    recover.add_argument("root", type=Path)
    recover.add_argument("target")
    recover.add_argument("--preserve-dir-mtime", action="store_true",
                         help="preserve the touched existing directory mtime in an exclusive recovery root")
    args = parser.parse_args()
    archive = absolute(args.archive)
    with reader(within(archive, "result.json")) as index:
        manifest = json.load(index)
    if args.action == "query":
        result = query(archive, manifest["files"], args.project, args.text,
                       deduplicated=manifest.get("deduplicated"))
    else:
        result = restore(archive, manifest, args.source, args.root, args.target,
                         preserve_dir_mtime=args.preserve_dir_mtime)
    print(json.dumps(result, ensure_ascii=False, indent=2))
