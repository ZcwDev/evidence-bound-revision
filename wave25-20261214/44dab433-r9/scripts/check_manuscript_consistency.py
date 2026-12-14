#!/usr/bin/env python3
"""Zero-dependency three-way consistency and provenance checker for academic manuscript deliverables.

Checks:
1. Strict JSON validity (rejects NaN / Infinity) and required output_contract fields + exact case_id.
2. Deliverable file existence and non-empty readability.
3. Structured evidence_map completeness: every entry binds statement_or_value to an existing
   source_file, location, and verbatim_quote verified against the actual source file text.
4. Citation-reference alignment in delivered Markdown manuscript (every in-text [Ref-X] / [key]
   matches the References section; flags dangling citations or uncited bibliography entries).
"""
from __future__ import annotations

import argparse
import json
import math
import re
import sys
from pathlib import Path


REQUIRED_CONTRACT_FIELDS = (
    "case_id",
    "deliverable",
    "preserved_facts",
    "evidence_map",
    "change_log",
    "status",
    "uncertainties",
)

REQUIRED_EVIDENCE_FIELDS = (
    "claim_id",
    "statement_or_value",
    "source_file",
    "location",
    "verbatim_quote",
)


def normalize_ws(text: str) -> str:
    return re.sub(r"\s+", " ", text).strip()


def reject_nonfinite(value: str) -> None:
    raise ValueError(f"Non-standard JSON constant not allowed: {value}")


def check_no_nan(obj, path="root", issues=None):
    if issues is None:
        issues = []
    if isinstance(obj, float) and not math.isfinite(obj):
        issues.append(f"Non-finite float at {path}: {obj}")
    elif isinstance(obj, dict):
        for k, v in obj.items():
            check_no_nan(v, f"{path}.{k}", issues)
    elif isinstance(obj, list):
        for idx, v in enumerate(obj):
            check_no_nan(v, f"{path}[{idx}]", issues)
    return issues


def resolve_source_path(source_file: str, input_dir: Path) -> Path | None:
    raw = Path(source_file)
    candidates = [
        input_dir / source_file,
        input_dir / "materials" / source_file,
        input_dir / raw.name,
        input_dir / "materials" / raw.name,
    ]
    if raw.is_absolute():
        candidates.append(raw)
    for c in candidates:
        if c.is_file():
            return c
    return None


def check_citations_markdown(md_text: str) -> tuple[list[str], list[str]]:
    """Check [Ref-X] style citation alignment between body and References section."""
    issues: list[str] = []
    warnings: list[str] = []
    ref_split = re.split(r"(?m)^#{1,3}\s*(?:\d+[\.\、]?\s*)?(?:References|参考文献)\b.*$", md_text, maxsplit=1)
    if len(ref_split) < 2:
        warnings.append("No 'References' / '参考文献' heading found in manuscript markdown.")
        return issues, warnings
    body, refs = ref_split[0], ref_split[1]
    cited = set(re.findall(r"\[(Ref-[A-Za-z0-9_-]+)\]", body))
    defined = set(re.findall(r"\[(Ref-[A-Za-z0-9_-]+)\]", refs))
    missing_defs = sorted(cited - defined)
    uncited_defs = sorted(defined - cited)
    if missing_defs:
        issues.append(f"In-text citations missing from References section: {missing_defs}")
    if uncited_defs:
        warnings.append(f"References listed but not cited in body: {uncited_defs}")
    return issues, warnings


def audit(result_path: Path, input_dir: Path, manuscript_path: Path | None, expected_case_id: str | None) -> dict:
    issues: list[str] = []
    warnings: list[str] = []

    if not result_path.is_file():
        return {"passed": False, "issues": [f"Result file not found: {result_path}"], "warnings": []}

    try:
        data = json.loads(result_path.read_text(encoding="utf-8"), parse_constant=reject_nonfinite)
    except Exception as exc:
        return {"passed": False, "issues": [f"Invalid strict JSON: {exc}"], "warnings": []}

    if not isinstance(data, dict):
        return {"passed": False, "issues": ["Top-level result.json must be a JSON object."], "warnings": []}

    check_no_nan(data, issues=issues)

    for field in REQUIRED_CONTRACT_FIELDS:
        if field not in data:
            issues.append(f"Missing required contract field: {field}")

    if expected_case_id and data.get("case_id") != expected_case_id:
        issues.append(f"case_id mismatch: expected {expected_case_id!r}, got {data.get('case_id')!r}")

    ev_map = data.get("evidence_map")
    verified_quotes = 0
    total_entries = 0
    if not isinstance(ev_map, list) or len(ev_map) == 0:
        issues.append("evidence_map must be a non-empty list of structured provenance entries.")
    else:
        total_entries = len(ev_map)
        source_cache: dict[Path, str] = {}
        for i, entry in enumerate(ev_map):
            if not isinstance(entry, dict):
                issues.append(f"evidence_map[{i}] must be an object.")
                continue
            missing = [f for f in REQUIRED_EVIDENCE_FIELDS if not entry.get(f)]
            if missing:
                issues.append(f"evidence_map[{i}] missing required fields: {missing}")
                continue
            src = resolve_source_path(str(entry["source_file"]), input_dir)
            if src is None:
                issues.append(f"evidence_map[{i}] source_file not found under {input_dir}: {entry['source_file']}")
                continue
            if src not in source_cache:
                source_cache[src] = normalize_ws(src.read_text(encoding="utf-8", errors="replace"))
            quote = normalize_ws(str(entry["verbatim_quote"]))
            if len(quote) < 4:
                issues.append(f"evidence_map[{i}] verbatim_quote too short (<4 chars): {quote!r}")
            elif quote not in source_cache[src]:
                issues.append(
                    f"evidence_map[{i}] verbatim_quote not found in {src.name}: {quote[:80]!r}"
                )
            else:
                verified_quotes += 1

    if manuscript_path is not None:
        if not manuscript_path.is_file():
            issues.append(f"Manuscript deliverable file not found: {manuscript_path}")
        else:
            md_text = manuscript_path.read_text(encoding="utf-8", errors="replace")
            if len(md_text.strip()) < 100:
                issues.append(f"Manuscript deliverable appears too short ({len(md_text.strip())} chars).")
            c_issues, c_warnings = check_citations_markdown(md_text)
            issues.extend(c_issues)
            warnings.extend(c_warnings)

    return {
        "passed": len(issues) == 0,
        "case_id": data.get("case_id"),
        "evidence_entries": total_entries,
        "verified_verbatim_quotes": verified_quotes,
        "issues": issues,
        "warnings": warnings,
    }


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--result", type=Path, required=True, help="Path to result.json")
    parser.add_argument("--input-dir", type=Path, required=True, help="Directory containing input materials")
    parser.add_argument("--manuscript", type=Path, default=None, help="Optional path to delivered manuscript .md")
    parser.add_argument("--case-id", type=str, default=None, help="Optional expected case_id")
    args = parser.parse_args()

    report = audit(args.result, args.input_dir, args.manuscript, args.case_id)
    print(json.dumps(report, ensure_ascii=False, indent=2))
    return 0 if report["passed"] else 1


if __name__ == "__main__":
    sys.exit(main())
