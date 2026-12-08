"""Fill existing editable slide placeholders and speaker notes by slide number."""
import argparse
import json
from pathlib import Path

from pptx import Presentation


def fill(template, mapping, output):
    deck = Presentation(template)
    if not isinstance(mapping, list) or not mapping:
        raise ValueError("Mapping must be a nonempty list")
    seen = set()
    for entry in mapping:
        page = entry["page"]
        if type(page) is not int or not 1 <= page <= len(deck.slides) or page in seen:
            raise ValueError(f"Invalid or repeated slide number: {page}")
        seen.add(page)
        slide = deck.slides[page - 1]
        for index, content in entry.get("placeholders", {}).items():
            placeholder = slide.placeholders[int(index)]
            if placeholder.placeholder_format.type.name not in {"TITLE", "CENTER_TITLE", "SUBTITLE", "BODY", "OBJECT"} or not placeholder.has_text_frame:
                raise ValueError(f"Slide {page} placeholder {index} is not a supported text target")
            if not isinstance(content, list) or not content or any(not isinstance(p, str) or not p.strip() or "\n" in p or "\r" in p for p in content):
                raise ValueError(f"Slide {page} placeholder {index} requires a list of nonempty single-line paragraphs")
            frame = placeholder.text_frame
            if frame.text != entry.get("existing_placeholders", {}).get(index, ""):
                raise ValueError(f"Slide {page} placeholder {index} does not match expected prior text")
            frame.clear()
            for i, paragraph in enumerate(content):
                target = frame.add_paragraph() if i else frame.paragraphs[0]
                target.text = paragraph
        if "notes" in entry:
            notes = slide.notes_slide.notes_text_frame
            if notes is None or notes.text != entry.get("existing_notes", "") or not isinstance(entry["notes"], str) or not entry["notes"].strip():
                raise ValueError(f"Slide {page} needs a native notes frame, matching prior text and nonempty notes")
            notes.text = entry["notes"]
    with output.open("xb") as handle:
        deck.save(handle)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("template", type=Path)
    parser.add_argument("mapping", type=Path)
    parser.add_argument("output", type=Path)
    args = parser.parse_args()
    try:
        fill(args.template, json.loads(args.mapping.read_text(encoding="utf-8")), args.output)
    except (OSError, KeyError, TypeError, ValueError) as exc:
        parser.error(str(exc))


if __name__ == "__main__":
    main()
