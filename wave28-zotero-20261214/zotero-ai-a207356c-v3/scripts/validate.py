#!/usr/bin/env python3
"""Static checks for the skill package: frontmatter, size limits, imports.

Usage: python3 scripts/validate.py [--skill-dir .]
Exit 0 when all checks pass.
"""
import argparse
import os
import re
import sys

LIMITS = {"files": 50, "file_bytes": 500 * 1024, "total_bytes": 2 * 1024 * 1024}
TEXT_EXT = {".md", ".py", ".json", ".yaml", ".yml", ".txt", ".sh", ".csv", ".tsv"}


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--skill-dir", default=os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
    args = ap.parse_args()
    root = os.path.abspath(args.skill_dir)
    errors, warnings, files = [], [], []
    for base, dirs, names in os.walk(root):
        for name in list(dirs):
            if name in {".git", "__pycache__", "node_modules"}:
                errors.append("forbidden directory in package: %s" %
                              os.path.relpath(os.path.join(base, name), root))
        dirs[:] = [d for d in dirs if d not in {".git", "__pycache__", "node_modules"}]
        for name in names:
            path = os.path.join(base, name)
            rel = os.path.relpath(path, root)
            if os.path.islink(path):
                errors.append("symlink not allowed: %s" % rel)
                continue
            ext = os.path.splitext(name)[1].lower()
            if ext not in TEXT_EXT:
                errors.append("non-text file: %s" % rel)
                continue
            files.append((rel, path, os.path.getsize(path)))

    total = sum(size for _rel, _path, size in files)
    if len(files) > LIMITS["files"]:
        errors.append("too many files: %d > %d" % (len(files), LIMITS["files"]))
    for rel, _path, size in files:
        if size > LIMITS["file_bytes"]:
            errors.append("file too large: %s (%d)" % (rel, size))
    if total > LIMITS["total_bytes"]:
        errors.append("total size too large: %d" % total)

    skill = os.path.join(root, "SKILL.md")
    if not os.path.exists(skill):
        errors.append("SKILL.md missing")
    else:
        text = open(skill, encoding="utf-8").read()
        match = re.match(r"^---\n(.*?)\n---\n", text, re.S)
        if not match:
            errors.append("SKILL.md frontmatter missing or malformed")
        else:
            front = match.group(1)
            for key in ("name", "description"):
                if not re.search(r"^%s:\s*\S" % key, front, re.M):
                    errors.append("frontmatter missing %s" % key)
            if len(text.encode("utf-8")) > LIMITS["file_bytes"]:
                errors.append("SKILL.md too large")

    for rel, path, _size in files:
        if rel.endswith(".py"):
            try:
                compile(open(path, encoding="utf-8").read(), path, "exec")
            except SyntaxError as exc:
                errors.append("python syntax error: %s: %s" % (rel, exc))

    print("files=%d total_bytes=%d" % (len(files), total))
    for warning in warnings:
        print("WARN", warning)
    for error in errors:
        print("ERROR", error)
    if errors:
        return 1
    print("OK")
    return 0


if __name__ == "__main__":
    sys.exit(main())
