"""Compare explicitly mapped visible slide text with a rendered PDF."""
import argparse
from collections import Counter
import json
from pathlib import Path
import subprocess
import unicodedata


def compact(value):
    return "".join(unicodedata.normalize("NFC", value).split())


def compare(pptx_pdf, manifest):
    rendered = subprocess.run(["pdftotext", "-layout", str(pptx_pdf), "-"],
                              capture_output=True, text=True, check=True).stdout.rstrip("\n").split("\f")
    if rendered and not rendered[-1].strip():
        rendered.pop()
    if len(manifest) != len(rendered):
        raise ValueError(f"Expected {len(manifest)} pages; extracted {len(rendered)}")
    records = []
    for page, (claims, text) in enumerate(zip(manifest, rendered), 1):
        if not isinstance(claims, list) or any(not isinstance(v, str) or not compact(v) for v in claims):
            raise ValueError(f"Page {page} must list its exact new visible text")
        expected = Counter(compact(v) for v in claims)
        normalized = compact(text)
        missing = [{"text": phrase, "expected": count, "observed": normalized.count(phrase)}
                   for phrase, count in expected.items() if normalized.count(phrase) < count]
        records.append({"page": page, "expected_chunks": len(claims), "missing": missing,
                        "visible_text_status": "unverified" if not claims else ("mismatch" if missing else "matched")})
    return records


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("pdf", type=Path)
    parser.add_argument("manifest", type=Path)
    parser.add_argument("report", type=Path)
    args = parser.parse_args()
    try:
        pages = compare(args.pdf, json.loads(args.manifest.read_text(encoding="utf-8")))
        statuses = {page["visible_text_status"] for page in pages}
        status = "mismatch" if "mismatch" in statuses else ("unverified" if "unverified" in statuses else "matched")
        with args.report.open("x", encoding="utf-8") as handle:
            json.dump({"visible_text_status": status, "visual_review": "unverified", "pages": pages}, handle, ensure_ascii=False, indent=2)
        return {"matched": 0, "mismatch": 1, "unverified": 2}[status]
    except (OSError, ValueError, subprocess.CalledProcessError) as exc:
        parser.error(str(exc))


if __name__ == "__main__":
    raise SystemExit(main())
