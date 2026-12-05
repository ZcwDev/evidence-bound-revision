#!/usr/bin/env python3
"""Deterministic peer-review audit tooling (pure Python 3 stdlib).

Subcommands:
  verify-issues      Verify locators, verbatim quotes, evidence, and actionable revisions.
  check-consistency  Verify recommendation-vs-severity alignment and required review sections.
  verify-result      Validate result.json contract and enforce 'partial' when supplements are unavailable.
"""

import argparse
import hashlib
import json
from pathlib import Path
import re
import sys
import xml.etree.ElementTree as ET


def norm(text: str) -> str:
    return " ".join(str(text).split())


# Token-boundary-safe matcher (aligned with anchors.py) to prevent partial
# clipping of numbers, units, percentages, or words.
SOURCE_TOKEN = re.compile(
    r"(?:[+\-−±] ?)?(?:\d+(?:[.,'’ ]\d+)*|[.,]\d+)"
    r"(?:[eE][+\-−]?\d+)?\w*(?: ?[%‰])?|\w+"
)

# Concrete locator patterns (English & Chinese + anchor pointer syntax).
CONCRETE_LOCATOR_RE = re.compile(
    r"(?:"
    r"page:\s*[1-9]\d*(?:/line:\s*[1-9]\d*(?:-[1-9]\d*)?)?|"
    r"\bp\.?\s*[1-9]\d*\b|"
    r"\bpage\s+[1-9]\d*\b|"
    r"\bline[s]?\s*[:#]?\s*[1-9]\d*(?:\s*[-–]\s*[1-9]\d*)?\b|"
    r"\bL[1-9]\d*(?:\s*[-–]\s*L?[1-9]\d*)?\b|"
    r"\bsec(?:tion)?[\s:._#-]*[A-Za-z0-9]+(?:\.[A-Za-z0-9]+)*\b|"
    r"\babstract(?::\d+(?:/[A-Za-z0-9:_-]+)*)?\b|"
    r"\bbody/[A-Za-z0-9:._/-]+\b|"
    r"\btable[\s:._#-]*[A-Za-z0-9]+(?:/[A-Za-z0-9:_-]+)*\b|"
    r"\bfig(?:ure)?[\s:._#-]*[A-Za-z0-9]+\b|"
    r"\beq(?:uation)?[\s:._#-]*[A-Za-z0-9]+\b|"
    r"\bappendix[\s:._#-]*[A-Za-z0-9]+\b|"
    r"\bsupplement(?:ary)?[\s:._#-]*[A-Za-z0-9]+\b|"
    r"第\s*[1-9]\d*\s*[页節节行段]|"
    r"[表图附]\s*[A-Za-z0-9一二三四五六七八九十]+"
    r")",
    re.IGNORECASE,
)

VAGUE_LOCATORS = {
    "",
    "general",
    "global",
    "manuscript",
    "paper",
    "whole paper",
    "entire manuscript",
    "throughout",
    "n/a",
    "na",
    "none",
    "unknown",
    "tbd",
    "全文",
    "整体",
    "无",
    "未知",
}

# Detect reviewer inventing unreported experimental results in revision guidance.
FABRICATED_RESULT_RE = re.compile(
    r"(?:"
    r"\b(?:we|i)\s+(?:re-?ran|ran|conducted|performed|collected|simulated)\b[^.;\n]*\b(?:p\s*[=<>]\s*0?\.\d+|effect\s+size|odds\s+ratio|hazard\s+ratio|r\s*=|ci\b|obtained|yielded|showed)\b|"
    r"\b(?:our\s+(?:new\s+)?(?:experiment|simulation|re-?analysis)|unreported\s+result)\s+(?:showed|yielded|obtained|found|was)\b|"
    r"\bthe\s+(?:true|actual)\s+(?:p-?value|effect\s+size|correlation|hazard\s+ratio|odds\s+ratio)\s+(?:is|was)\s*[=:]?\s*[-+]?\d*\.?\d+\b|"
    r"(?:我们|本人)(?:重新运行|补做|模拟|测得)[^。；\n]*(?:得到|结果显示|p\s*[=<>])|"
    r"(?:真实|实际)(?:的)?(?:p\s*值|效应量|结果)(?:应为|是|为)\s*[-+]?\d*\.?\d+"
    r")",
    re.IGNORECASE,
)

UNAVAILABLE_RESOURCE_RE = re.compile(
    r"(?:supplement|supplementary|appendix|raw\s+data|source\s+data|dataset|data\s+file|code|script|repository|protocol|附录|补充材料|原始数据|源码|代码|脚本)",
    re.IGNORECASE,
)
UNAVAILABLE_STATE_RE = re.compile(
    r"(?:unavailable|missing|not\s+provided|not\s+available|inaccessible|omitted|absent|could\s+not\s+(?:be\s+)?(?:access|obtain|verify)|未提供|缺失|无法获取|不可访问|未附|无法核验|无法验证)",
    re.IGNORECASE,
)

VALID_RECOMMENDATIONS = {"accept", "minor_revision", "major_revision", "reject"}
VALID_RESULT_STATUSES = {"completed", "partial", "failed", "blocked", "needs_review"}
METHOD_STAT_DOMAINS = {
    "method",
    "methods",
    "methodology",
    "methodological",
    "research_design",
    "design",
    "statistics",
    "statistical",
    "statistical_method",
    "statistical_reporting",
    "sample_size",
    "power",
    "variable",
    "variables",
    "variable_definition",
    "causal",
    "bias",
    "confounding",
    "研究设计",
    "变量定义",
    "统计方法",
    "样本量",
    "结果报告",
}


def quote_matches(source: str, quote: str) -> bool:
    if not source or not quote:
        return False
    interior = {
        offset
        for token in SOURCE_TOKEN.finditer(source)
        for offset in range(token.start() + 1, token.end())
    }
    start = source.find(quote)
    while start != -1:
        if start not in interior and start + len(quote) not in interior:
            return True
        start = source.find(quote, start + 1)
    return False


def xml_text(element: ET.Element) -> str:
    return norm("".join(element.itertext()))


def xml_index(raw: bytes) -> dict:
    root = ET.fromstring(raw)
    for node in root.iter():
        node.tag = node.tag.rsplit("}", 1)[-1]
    body = root.find(".//body")
    if body is None:
        raise ValueError("Expected a JATS body element in XML manuscript")
    result = {}

    def scan(parent, anchor, *, keep_hierarchy=False):
        title = parent.find("title")
        if title is not None:
            result[f"{anchor}/title"] = xml_text(title)
        for idx, para in enumerate(parent.findall("p"), 1):
            result[f"{anchor}/p:{idx}"] = xml_text(para)
        for idx, section in enumerate(parent.findall("sec"), 1):
            section_id = section.get("id") or f"sec:{idx}"
            child_anchor = (
                f"{anchor}/{section_id}"
                if keep_hierarchy or not section.get("id")
                else section_id
            )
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
                result[f"{anchor}/{block}/row:{row_idx}"] = " | ".join(
                    xml_text(col) for col in row
                )
    return result


def load_manuscript(path: Path) -> dict:
    raw = path.read_bytes()
    sha256 = hashlib.sha256(raw).hexdigest()
    if path.suffix.lower() == ".xml":
        anchors = xml_index(raw)
        full_text = norm(" ".join(anchors.values()))
        pages = {}
    else:
        text = raw.decode("utf-8-sig")
        raw_pages = text.split("\f")
        anchors = {}
        pages = {}
        for page_no, page in enumerate(raw_pages, 1):
            pages[page_no] = norm(page)
            for line_no, line in enumerate(page.splitlines(), 1):
                cleaned = norm(line)
                if cleaned:
                    anchors[f"page:{page_no}/line:{line_no}"] = cleaned
        full_text = norm(text)
    if not full_text:
        raise ValueError(f"Manuscript contains no readable text: {path}")
    return {
        "source": path.name,
        "sha256": sha256,
        "anchors": anchors,
        "pages": pages,
        "full_text": full_text,
    }


def resolve_anchor_text(anchors: dict, pointer: str):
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


def normalize_locator(value) -> str:
    if isinstance(value, str):
        return norm(value)
    if isinstance(value, dict):
        parts = []
        for key in ("anchor", "section", "page", "line", "table", "figure"):
            val = value.get(key)
            if val is not None and str(val).strip():
                parts.append(f"{key}:{val}")
        return " ".join(parts)
    return ""


def is_concrete_locator(locator: str) -> bool:
    cleaned = locator.strip()
    if cleaned.lower() in VAGUE_LOCATORS:
        return False
    return bool(CONCRETE_LOCATOR_RE.search(cleaned))


def extract_page_number(locator: str):
    m = re.search(r"(?:page[:\s]+|p\.?\s*|第\s*)([1-9]\d*)(?:\s*页)?", locator, re.IGNORECASE)
    return int(m.group(1)) if m else None


def cmd_verify_issues(args) -> tuple:
    review_data = json.loads(args.review.read_text(encoding="utf-8"))
    manuscript = load_manuscript(args.manuscript)

    if isinstance(review_data, list):
        issues = review_data
    elif isinstance(review_data, dict):
        issues = review_data.get("issues")
        if issues is None:
            issues = review_data.get("findings")
    else:
        raise ValueError("Review JSON must be an object with 'issues'/'findings' or a list")

    if not isinstance(issues, list) or not issues:
        raise ValueError("Review JSON must contain a non-empty 'issues' list")

    results = []
    for idx, item in enumerate(issues, 1):
        if not isinstance(item, dict):
            raise ValueError(f"Issue at index {idx - 1} must be a JSON object")
        issue_id = str(item.get("id") or f"issue-{idx}")
        severity = str(item.get("severity") or "minor").strip().lower()
        signal_type = str(item.get("signal_type") or item.get("type") or "").strip().lower()
        locator_raw = item.get("locator") or item.get("location") or item.get("anchor") or ""
        locator = normalize_locator(locator_raw)

        flags = []
        requires_strict = severity in {"critical", "major", "minor"}

        # 1. Locator check
        locator_valid = is_concrete_locator(locator)
        if requires_strict and not locator_valid:
            flags.append("missing_or_vague_locator")

        # 2. Verbatim quote check
        raw_quotes = item.get("quotes")
        if raw_quotes is None:
            single_q = (
                item.get("quote")
                or item.get("verbatim_quote")
                or item.get("evidence_quote")
                or item.get("context_quote")
            )
            quotes = [single_q] if isinstance(single_q, str) and single_q.strip() else []
        elif isinstance(raw_quotes, list):
            quotes = [q for q in raw_quotes if isinstance(q, str) and q.strip()]
        else:
            quotes = []

        quote_checked = False
        quote_matched = True
        if not quotes:
            quote_matched = False
            if requires_strict:
                flags.append("missing_verbatim_quote")
        else:
            quote_checked = True
            anchored_source = resolve_anchor_text(manuscript["anchors"], locator)
            page_no = extract_page_number(locator)
            page_source = manuscript["pages"].get(page_no) if page_no is not None else None

            for raw_q in quotes:
                q_norm = norm(raw_q)
                in_full = quote_matches(manuscript["full_text"], q_norm)
                if not in_full:
                    quote_matched = False
                    flags.append("fabricated_or_unmatched_quote")
                    continue
                if anchored_source is not None:
                    if not quote_matches(anchored_source, q_norm):
                        quote_matched = False
                        flags.append("quote_locator_mismatch")
                elif page_source is not None:
                    if not quote_matches(page_source, q_norm):
                        quote_matched = False
                        flags.append("quote_page_mismatch")

        # 3. Substantiation / unsupported criticism check
        evidence_text = norm(
            item.get("evidence")
            or item.get("rationale")
            or item.get("basis")
            or item.get("judgment_basis")
            or ""
        )
        if requires_strict and len(evidence_text) < 8:
            flags.append("unsupported_criticism")

        # 4. Actionable revision guidance check (and no fabricated results)
        guidance = norm(
            item.get("revision_guidance")
            or item.get("actionable_revision")
            or item.get("suggested_revision")
            or item.get("revision")
            or ""
        )
        revision_valid = True
        if requires_strict and len(guidance) < 12:
            revision_valid = False
            flags.append("missing_actionable_revision_guidance")
        elif guidance and FABRICATED_RESULT_RE.search(guidance):
            if not item.get("recalculation"):
                revision_valid = False
                flags.append("invented_unreported_result_in_guidance")

        passed_item = len(flags) == 0
        results.append(
            {
                "id": issue_id,
                "severity": severity,
                "signal_type": signal_type or None,
                "locator": locator,
                "locator_valid": locator_valid,
                "quote_checked": quote_checked,
                "quote_matched": quote_matched,
                "revision_guidance_valid": revision_valid,
                "flags": sorted(set(flags)),
                "passed": passed_item,
            }
        )

    failed_count = sum(1 for r in results if not r["passed"])
    payload = {
        "command": "verify-issues",
        "passed": failed_count == 0,
        "manuscript": manuscript["source"],
        "manuscript_sha256": manuscript["sha256"],
        "total_issues": len(results),
        "verified_issues": len(results) - failed_count,
        "failed_issues": failed_count,
        "issues": results,
    }
    return payload, (0 if payload["passed"] else 2)


def has_nonempty_content(value) -> bool:
    if isinstance(value, str):
        return len(norm(value)) >= 5
    if isinstance(value, list):
        return any(has_nonempty_content(v) for v in value)
    if isinstance(value, dict):
        return bool(value) and any(has_nonempty_content(v) for v in value.values())
    return False


def check_ethics_reproducibility(review_data: dict) -> tuple:
    combined = (
        review_data.get("ethics_reproducibility")
        or review_data.get("ethics_and_reproducibility")
    )
    ethics = review_data.get("ethics")
    repro = review_data.get("reproducibility")

    if isinstance(combined, dict):
        has_ethics = has_nonempty_content(combined.get("ethics") or combined.get("ethical_checks"))
        has_repro = has_nonempty_content(
            combined.get("reproducibility") or combined.get("reproducibility_checks")
        )
        if has_ethics and has_repro:
            return True, []
        missing = []
        if not has_ethics:
            missing.append("ethics_reproducibility.ethics")
        if not has_repro:
            missing.append("ethics_reproducibility.reproducibility")
        return False, missing

    if has_nonempty_content(combined):
        return True, []

    if has_nonempty_content(ethics) and has_nonempty_content(repro):
        return True, []

    missing = []
    if not has_nonempty_content(ethics):
        missing.append("ethics")
    if not has_nonempty_content(repro):
        missing.append("reproducibility")
    return False, missing


def cmd_check_consistency(args) -> tuple:
    review_data = json.loads(args.review.read_text(encoding="utf-8"))
    if not isinstance(review_data, dict):
        raise ValueError("Review JSON must be a JSON object")

    raw_rec = str(review_data.get("recommendation") or "").strip().lower()
    rec = re.sub(r"[\s-]+", "_", raw_rec)
    violations = []

    if rec not in VALID_RECOMMENDATIONS:
        violations.append(
            f"invalid_recommendation: expected one of {sorted(VALID_RECOMMENDATIONS)}, got '{raw_rec}'"
        )

    issues = review_data.get("issues")
    if issues is None:
        issues = review_data.get("findings") or []
    if not isinstance(issues, list):
        raise ValueError("'issues'/'findings' must be a list")

    counts = {
        "critical": 0,
        "major": 0,
        "major_method_stat": 0,
        "minor": 0,
        "suggestion": 0,
    }
    for item in issues:
        if not isinstance(item, dict):
            continue
        if item.get("verified") is False:
            continue
        status = str(item.get("status") or "").strip().lower()
        if status in {"pass", "passed", "通过", "unchecked", "未检查"}:
            continue
        sev = str(item.get("severity") or "minor").strip().lower()
        if sev in counts:
            counts[sev] += 1
        domain = str(
            item.get("domain") or item.get("facet") or item.get("category") or ""
        ).strip().lower()
        if sev in {"critical", "major"} and (not domain or domain in METHOD_STAT_DOMAINS):
            counts["major_method_stat"] += 1

    # Severity vs recommendation consistency rules
    if rec == "accept":
        if counts["critical"] > 0 or counts["major"] > 0:
            violations.append(
                f"recommendation_inconsistent_with_flaws: 'accept' conflicts with "
                f"{counts['critical']} critical and {counts['major']} major verified flaws"
            )
    elif rec == "minor_revision":
        if counts["critical"] > 0 or counts["major"] > 0:
            violations.append(
                f"recommendation_inconsistent_with_flaws: 'minor_revision' conflicts with "
                f"{counts['critical']} critical and {counts['major']} major verified flaws"
            )
    elif rec == "major_revision":
        if counts["critical"] == 0 and counts["major"] == 0:
            violations.append(
                "recommendation_inconsistent_with_flaws: 'major_revision' requires at least "
                "1 verified critical or major flaw"
            )
    elif rec == "reject":
        if counts["critical"] == 0 and counts["major"] < 2:
            violations.append(
                "recommendation_inconsistent_with_flaws: 'reject' requires at least 1 critical "
                "flaw or 2+ verified major flaws"
            )

    # Required review sections
    has_strengths = has_nonempty_content(review_data.get("strengths"))
    has_limitations = has_nonempty_content(review_data.get("limitations"))
    has_ethics_repro, missing_er = check_ethics_reproducibility(review_data)

    if not has_strengths:
        violations.append("missing_required_section: strengths")
    if not has_limitations:
        violations.append("missing_required_section: limitations")
    if not has_ethics_repro:
        violations.append(
            f"missing_required_section: ethics_reproducibility ({', '.join(missing_er)})"
        )

    payload = {
        "command": "check-consistency",
        "passed": len(violations) == 0,
        "recommendation": rec,
        "counts": counts,
        "sections": {
            "strengths": has_strengths,
            "limitations": has_limitations,
            "ethics_reproducibility": has_ethics_repro,
        },
        "violations": violations,
    }
    return payload, (0 if payload["passed"] else 2)


def detect_unavailable_supplements(result_data: dict) -> list:
    reasons = []

    for key in (
        "missing_supplements",
        "unavailable_materials",
        "missing_materials",
        "unavailable_artifacts",
    ):
        val = result_data.get(key)
        if isinstance(val, list) and len(val) > 0:
            reasons.append(f"{key} lists {len(val)} unavailable item(s)")
        elif isinstance(val, dict) and len(val) > 0:
            reasons.append(f"{key} lists {len(val)} unavailable item(s)")
        elif isinstance(val, str) and val.strip():
            reasons.append(f"{key}: {norm(val)}")

    sources = result_data.get("sources")
    if isinstance(sources, list):
        for idx, src in enumerate(sources):
            if isinstance(src, dict):
                avail = src.get("available")
                st = str(src.get("status") or "").strip().lower()
                if avail is False or st in {
                    "missing",
                    "unavailable",
                    "not_provided",
                    "inaccessible",
                    "not_available",
                }:
                    name = src.get("name") or src.get("path") or f"sources[{idx}]"
                    reasons.append(f"source '{name}' marked unavailable")

    uncertainties = result_data.get("uncertainties")
    if isinstance(uncertainties, list):
        for item in uncertainties:
            text = norm(item if isinstance(item, str) else json.dumps(item, ensure_ascii=False))
            if UNAVAILABLE_RESOURCE_RE.search(text) and UNAVAILABLE_STATE_RE.search(text):
                reasons.append(f"uncertainty notes unavailable material: {text[:120]}")

    return reasons


def cmd_verify_result(args) -> tuple:
    result_data = json.loads(args.result.read_text(encoding="utf-8"))
    if not isinstance(result_data, dict):
        raise ValueError("Result JSON must be a JSON object")

    violations = []

    case_id = result_data.get("case_id")
    if not isinstance(case_id, str) or not case_id.strip():
        violations.append("missing_or_invalid_case_id")

    raw_status = result_data.get("status")
    status = str(raw_status).strip().lower() if isinstance(raw_status, str) else ""
    if status not in VALID_RESULT_STATUSES:
        violations.append(
            f"invalid_status: expected one of {sorted(VALID_RESULT_STATUSES)}, got '{raw_status}'"
        )

    sources = result_data.get("sources")
    if not isinstance(sources, list) or len(sources) == 0:
        violations.append("missing_or_empty_sources")

    uncertainties = result_data.get("uncertainties")
    if not isinstance(uncertainties, list):
        violations.append("missing_or_invalid_uncertainties_list")

    unavailable_reasons = detect_unavailable_supplements(result_data)
    supplements_unavailable = len(unavailable_reasons) > 0

    if supplements_unavailable and status != "partial":
        violations.append(
            f"status_must_be_partial_when_supplements_unavailable: got '{status}' "
            f"despite unavailable materials ({'; '.join(unavailable_reasons[:3])})"
        )

    if status == "partial" and (not isinstance(uncertainties, list) or len(uncertainties) == 0):
        violations.append("partial_status_requires_nonempty_uncertainties")

    payload = {
        "command": "verify-result",
        "passed": len(violations) == 0,
        "case_id": case_id if isinstance(case_id, str) else None,
        "status": status or None,
        "supplements_unavailable_detected": supplements_unavailable,
        "unavailable_reasons": unavailable_reasons,
        "violations": violations,
    }
    return payload, (0 if payload["passed"] else 2)


def emit(payload: dict, output_path):
    serialized = json.dumps(payload, ensure_ascii=False, indent=2) + "\n"
    if output_path is not None:
        output_path.parent.mkdir(parents=True, exist_ok=True)
        output_path.write_text(serialized, encoding="utf-8")
    sys.stdout.write(serialized)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    subs = parser.add_subparsers(dest="command", required=True)

    p_issues = subs.add_parser(
        "verify-issues",
        help="Verify locators, verbatim quotes, evidence, and actionable revision guidance.",
    )
    p_issues.add_argument("--review", required=True, type=Path)
    p_issues.add_argument("--manuscript", required=True, type=Path)
    p_issues.add_argument("--output", type=Path, default=None)

    p_cons = subs.add_parser(
        "check-consistency",
        help="Verify recommendation severity consistency and required review sections.",
    )
    p_cons.add_argument("--review", required=True, type=Path)
    p_cons.add_argument("--output", type=Path, default=None)

    p_res = subs.add_parser(
        "verify-result",
        help="Validate result.json contract and enforce partial status for missing supplements.",
    )
    p_res.add_argument("--result", required=True, type=Path)
    p_res.add_argument("--output", type=Path, default=None)

    args = parser.parse_args()
    try:
        if args.command == "verify-issues":
            payload, code = cmd_verify_issues(args)
        elif args.command == "check-consistency":
            payload, code = cmd_check_consistency(args)
        elif args.command == "verify-result":
            payload, code = cmd_verify_result(args)
        else:
            raise ValueError(f"Unknown command: {args.command}")
        emit(payload, args.output)
        raise SystemExit(code)
    except (ValueError, TypeError, KeyError, OSError, json.JSONDecodeError, ET.ParseError) as err:
        sys.stderr.write(f"Review audit error: {err}\n")
        raise SystemExit(2)


if __name__ == "__main__":
    main()
