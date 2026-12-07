"""Fill explicitly marked native PPTX text runs while preserving other package contents."""
import argparse
import json
import re
from pathlib import Path
from xml.etree import ElementTree
from xml.sax.saxutils import escape
from zipfile import ZipFile

PART = re.compile(r"ppt/(?:slides/slide|notesSlides/notesSlide)\d+\.xml\Z")
TOKEN = re.compile(r"\{\{[A-Z][A-Z0-9_]*\}\}\Z")
TEXT_TAG = "{http://schemas.openxmlformats.org/drawingml/2006/main}t"


def update_text(part_name, data, mapping):
    text = data.decode("utf-8")
    root = ElementTree.fromstring(data)
    for marker, value in mapping.items():
        if not TOKEN.fullmatch(marker) or not isinstance(value, str) or not value.strip():
            raise ValueError(f"Invalid marker or empty replacement: {marker}")
        if any(ord(c) < 32 for c in value):
            raise ValueError(f"Use separate text runs for multiline/control characters: {marker}")
        matches = sum(node.text == marker for node in root.iter(TEXT_TAG))
        if matches != 1 or text.count(marker) != 1:
            raise ValueError(f"Expected one whole text marker in {part_name}: {marker}")
    pattern = re.compile("|".join(re.escape(token) for token in mapping))
    updated = pattern.sub(lambda match: escape(mapping[match.group()]), text).encode("utf-8")
    ElementTree.fromstring(updated)
    return updated


def fill(starter, output, mapping):
    if starter.resolve() == output.resolve() or output.exists():
        raise ValueError("Output must be a new file distinct from the source")
    with ZipFile(starter) as archive:
        names = archive.namelist()
        if len(names) != len(set(names)):
            raise ValueError("Repeated package member")
        updates = {}
        for part, replacements in mapping.items():
            if part not in names or not PART.fullmatch(part) or not replacements:
                raise ValueError(f"Unsupported part or empty mapping: {part}")
            updates[part] = update_text(part, archive.read(part), replacements)
        if not updates:
            raise ValueError("Empty mapping")
        with ZipFile(output, "x") as result:
            for info in archive.infolist():
                data = updates[info.filename] if info.filename in updates else archive.read(info)
                result.writestr(info, data)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("starter", type=Path)
    parser.add_argument("mapping", type=Path)
    parser.add_argument("output", type=Path)
    args = parser.parse_args()
    try:
        fill(args.starter, args.output, json.loads(args.mapping.read_text(encoding="utf-8")))
    except (ValueError, ElementTree.ParseError) as exc:
        parser.error(str(exc))


if __name__ == "__main__":
    main()
