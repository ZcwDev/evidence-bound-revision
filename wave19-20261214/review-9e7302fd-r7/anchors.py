"""Create and verify normalized source-text anchors without interpreting claims."""
import argparse
import hashlib
import json
from pathlib import Path
import re
import xml.etree.ElementTree as ET


def norm(text):
    return " ".join(text.split())


# Use the same normalization for quotes and anchors. Forbid clipping a whole
# source token. Whitespace folding maps ordinary and Unicode grouping spaces to
# ASCII space. Adjacent digits separated only by whitespace may represent either
# a grouped quantity or independent values. Require the full span in both cases.
SOURCE_TOKEN = re.compile(
    r"(?:[+\-−±] ?)?(?:\d+(?:[.,'’ ]\d+)*|[.,]\d+)"
    r"(?:[eE][+\-−]?\d+)?\w*(?: ?[%‰])?|\w+"
)


def quote_matches(source, quote):
    if not source or not quote:
        return False
    interior = {offset for token in SOURCE_TOKEN.finditer(source)
                for offset in range(token.start() + 1, token.end())}
    start = source.find(quote)
    while start != -1:
        if start not in interior and start + len(quote) not in interior:
            return True
        start = source.find(quote, start + 1)
    return False


def xml_text(element):
    return norm("".join(element.itertext()))


def xml_index(raw):
    root = ET.fromstring(raw)
    for node in root.iter():
        node.tag = node.tag.rsplit("}", 1)[-1]
    body = root.find(".//body")
    if body is None:
        raise ValueError("Expected a JATS body")
    result = {}

    def scan(parent, anchor, *, keep_hierarchy=False):
        title = parent.find("title")
        if title is not None:
            result[f"{anchor}/title"] = xml_text(title)
        for idx, para in enumerate(parent.findall("p"), 1):
            result[f"{anchor}/p:{idx}"] = xml_text(para)
        for idx, section in enumerate(parent.findall("sec"), 1):
            section_id = section.get("id") or f"sec:{idx}"
            child_anchor = (f"{anchor}/{section_id}" if keep_hierarchy or not section.get("id")
                            else section_id)
            scan(section, child_anchor, keep_hierarchy=keep_hierarchy)

    for idx, abstract in enumerate(root.findall("./front/article-meta/abstract"), 1):
        scan(abstract, f"abstract:{idx}", keep_hierarchy=True)
    scan(body, "body")
    for idx, table in enumerate(body.findall(".//table-wrap"), 1):
        anchor = table.get("id") or f"table:{idx}"
        caption = table.find("caption")
        if caption is not None:
            result[f"{anchor}/caption"] = xml_text(caption)
        for block in ("thead", "tbody"):
            for row_idx, row in enumerate(table.findall(f".//{block}/tr"), 1):
                result[f"{anchor}/{block}/row:{row_idx}"] = " | ".join(xml_text(col) for col in row)
    return result


def anchor_text(anchors, pointer):
    if pointer in anchors:
        return anchors[pointer]
    match = re.fullmatch(r"page:([1-9][0-9]*)/line:([1-9][0-9]*)-([1-9][0-9]*)", pointer)
    if not match:
        return None
    page, first, last = map(int, match.groups())
    if not 0 <= last - first < 30:
        return None
    lines = [anchors.get(f"page:{page}/line:{line}") for line in range(first, last + 1)]
    return " ".join(lines) if all(line is not None for line in lines) else None


def write(path, payload):
    path.write_text(json.dumps(payload, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    subs = parser.add_subparsers(dest="action", required=True)
    index = subs.add_parser("index")
    index.add_argument("source", type=Path)
    index.add_argument("output", type=Path)
    verify = subs.add_parser("verify")
    verify.add_argument("index", type=Path)
    verify.add_argument("claims", type=Path)
    verify.add_argument("output", type=Path)
    args = parser.parse_args()
    try:
        if args.action == "index":
            if args.source.resolve() == args.output.resolve():
                raise ValueError("Use a separate output path")
            raw = args.source.read_bytes()
            if args.source.suffix.lower() == ".xml":
                anchors = xml_index(raw)
            else:
                pages = raw.decode("utf-8-sig").split("\f")
                anchors = {f"page:{page_no}/line:{line_no}": norm(line)
                           for page_no, page in enumerate(pages, 1)
                           for line_no, line in enumerate(page.splitlines(), 1) if norm(line)}
            if not anchors:
                raise ValueError("No readable source anchors")
            write(args.output, {"source": args.source.name,
                                "sha256": hashlib.sha256(raw).hexdigest(), "anchors": anchors})
            print(f"Indexed {len(anchors)} anchors")
            return
        if args.output.resolve() in (args.index.resolve(), args.claims.resolve()):
            raise ValueError("Use a separate output path")
        index_data = json.loads(args.index.read_text(encoding="utf-8"))
        claims = json.loads(args.claims.read_text(encoding="utf-8"))
        if not isinstance(claims, list) or not claims:
            raise ValueError("Expected a nonempty array of claims")
        results = []
        for item in claims:
            anchor, quote = item["anchor"], norm(item["quote"])
            source = anchor_text(index_data["anchors"], anchor)
            results.append({"anchor": anchor, "quote": item["quote"],
                            "matched": quote_matches(source, quote)})
        failures = sum(not item["matched"] for item in results)
        write(args.output, {"sha256": index_data["sha256"], "matched": len(results) - failures,
                            "unmatched": failures, "items": results})
        print(f"{len(results) - failures}/{len(results)} evidence anchors verified")
        if failures:
            raise SystemExit(2)
    except (ValueError, TypeError, AttributeError, KeyError, OSError, ET.ParseError) as error:
        parser.exit(2, f"Audit input error: {error}\n")


if __name__ == "__main__":
    main()
