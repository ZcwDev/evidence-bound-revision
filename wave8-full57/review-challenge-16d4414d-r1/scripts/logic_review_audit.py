#!/usr/bin/env python3
"""Contract-friendly deterministic audit CLI for Logic & Argument Review.

Subcommands:
  inventory      Scan manuscript/material files, compute SHA-256, detect
                 truncation/empty-scan risks, and map section headings.
  verify-review  Audit structured argument chains, claims, cross-section checks,
                 and review findings for grounding, anti-fabrication, false-positive
                 guardrails, severity-verdict consistency, and actionable revisions.
  verify-result  Audit final result.json while honoring native output_contract
                 fields, /input and /app paths, and string-or-object sources/uncertainties.

By default, all subcommands exit 0 with structured JSON (`errors` and `warnings`).
Pass `--strict` to exit 1 when `errors` is non-empty.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import os
import re
import sys
from pathlib import Path
from typing import Any, Dict, List, Optional, Sequence, Tuple

VALID_SEVERITIES = {"fatal", "critical", "major", "minor", "suggestion"}
MAJOR_SEVERITIES = {"fatal", "critical", "major"}
VALID_CATEGORIES = {
    "factual_error",
    "insufficient_evidence",
    "reporting_norm",
    "suggestion",
}
VALID_ATTRIBUTIONS = {
    "author_claim",
    "cited_prior_work",
    "hypothetical_or_limitation",
    "intentional_control",
}
VALID_FACETS = {
    "factual_verification",
    "citation_support",
    "methodology_design",
    "statistical_reporting",
    "argument_chain",
    "academic_norms",
}
CANONICAL_FLAW_TYPES = {
    "correlation_as_causation",
    "overgeneralization",
    "circular_reasoning",
    "cherry_picking",
    "missing_baseline_control_ablation",
    "cross_section_contradiction",
    "text_table_figure_mismatch",
    "unfulfilled_promise",
    "statistical_misinterpretation",
    "p_gt_005_as_no_effect",
    "base_rate_neglect",
    "multiple_testing_blindness",
    "hidden_assumption",
    "unaddressed_alternative_hypothesis",
    "unsupported_citation",
    "method_question_mismatch",
    "scope_drift",
    "missing_evidence_needs_review",
    "other_verified_flaw",
}

VAGUE_LOCATORS = {
    "",
    "general",
    "overall",
    "full text",
    "entire paper",
    "manuscript",
    "全文",
    "通篇",
    "整体",
    "正文",
}

SECTION_ONLY_LOCATORS = {
    "abstract",
    "introduction",
    "methods",
    "methodology",
    "results",
    "discussion",
    "conclusion",
    "conclusions",
    "references",
    "摘要",
    "引言",
    "方法",
    "研究方法",
    "结果",
    "讨论",
    "结论",
    "参考文献",
}

VAGUE_REVISIONS = {
    "建议补充论证",
    "建议加强逻辑",
    "建议修改",
    "建议完善",
    "加强论证",
    "补充证据",
    "improve logic",
    "strengthen argument",
    "add more evidence",
    "revise text",
    "fix this",
    "needs improvement",
    "clarify",
}

ACCEPT_VERDICTS = {
    "accept",
    "pass",
    "passed",
    "no_major_issues",
    "minor_revision_only",
    "sound",
}
REJECT_OR_MAJOR_VERDICTS = {
    "reject",
    "major_revision",
    "revise_and_resubmit",
    "fail",
    "failed",
    "unsound",
}

HEDGING_NON_CAUSAL_RE = re.compile(
    r"\b(correlat\w*|associat\w*|co-occur\w*|linked\s+to|does\s+not\s+(?:establish|prove|imply)\s+caus\w*|"
    r"cannot\s+infer\s+caus\w*|observational|exploratory|hypothesis-generating)\b|"
    r"(?:相关|关联|并非因果|不构成因果|无法推断因果|观察性|探索性)",
    re.IGNORECASE,
)
CAUSAL_CLAIM_RE = re.compile(
    r"\b(causes?|caused|causing|proves?|proved|proven|drives?|driven|leads?\s+to|results?\s+in|"
    r"triggers?|induces?|demonstrates?\s+that\b.*\bcaus\w*|directly\s+produces?|determines?)\b|"
    r"(?:导致|引起|造成|证明了?.*因果|直接驱动|决定性作用|诱导)",
    re.IGNORECASE,
)

SECTION_HEADING_RE = re.compile(
    r"^\s*(?:#{1,4}\s+)?(?:\d+(?:\.\d+)*\.?\s+)?"
    r"(Abstract|Introduction|Background|Related\s+Work|Methods?|Materials?\s+and\s+Methods?|"
    r"Experimental(?:\s+Setup)?|Results?|Findings?|Discussion|Limitations?|"
    r"Conclusions?|References?|Appendix|Supplementary(?:\s+Material)?|"
    r"摘要|引言|背景|相关工作|方法|材料与方法|实验设计|结果|讨论|局限性|结论|参考文献|附录)\b.*$",
    re.IGNORECASE,
)

TRUNCATION_MARKER_RE = re.compile(
    r"(\[TRUNCATED\]|\[省略\]|<truncated>|\.\.\.\s*truncated|page\s+limit\s+exceeded)",
    re.IGNORECASE,
)

NUMBER_TOKEN_RE = re.compile(r"(?<![A-Za-z0-9_])[-+]?\d+(?:\.\d+)?%?(?![A-Za-z0-9_])")


def sha256_file(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as f:
        for chunk in iter(lambda: f.read(65536), b""):
            h.update(chunk)
    return h.hexdigest()


def normalize_text(text: str) -> str:
    text = text.replace("\u00a0", " ").replace("\r\n", "\n").replace("\r", "\n")
    text = re.sub(r"\s+", " ", text).strip()
    return text


def normalize_loose(text: str) -> str:
    text = normalize_text(text).lower()
    # Normalize curly quotes and dashes to ASCII equivalents
    replacements = {
        "\u2018": "'",
        "\u2019": "'",
        "\u201c": '"',
        "\u201d": '"',
        "\u2013": "-",
        "\u2014": "-",
        "\u2212": "-",
        "，": ",",
        "。": ".",
        "；": ";",
        "：": ":",
        "（": "(",
        "）": ")",
    }
    for src, dst in replacements.items():
        text = text.replace(src, dst)
    return text


def load_json(path: Path) -> Any:
    with path.open("r", encoding="utf-8") as f:
        return json.load(f)


def resolve_path(
    raw_path: str,
    root: Optional[Path] = None,
    fallback_dirs: Sequence[Path] = (),
) -> Optional[Path]:
    if not raw_path or not isinstance(raw_path, str):
        return None
    p = Path(raw_path)
    if p.exists():
        return p
    if root is not None:
        cand = root / raw_path.lstrip("/")
        if cand.exists():
            return cand
        cand2 = root / p.name
        if cand2.exists():
            return cand2
    for d in fallback_dirs:
        cand = d / raw_path.lstrip("/")
        if cand.exists():
            return cand
        cand2 = d / p.name
        if cand2.exists():
            return cand2
    return None


def is_specific_locator(locator: Any) -> bool:
    if locator is None:
        return False
    if isinstance(locator, dict):
        # Accept structured locators with at least a fine-grained coordinate
        fine_keys = {
            "line",
            "lines",
            "file_line",
            "document_line",
            "paragraph",
            "para",
            "sentence",
            "page",
            "document_page",
            "table",
            "figure",
            "equation",
            "item",
            "span",
        }
        has_fine = any(
            locator.get(k) not in (None, "", []) for k in fine_keys
        )
        sec = str(locator.get("section", "") or "").strip().lower()
        if has_fine:
            return True
        # If only section is given, it is too coarse
        if sec in VAGUE_LOCATORS or sec in SECTION_ONLY_LOCATORS:
            return False
        return False
    if isinstance(locator, str):
        cleaned = locator.strip()
        low = cleaned.lower()
        if low in VAGUE_LOCATORS or low in SECTION_ONLY_LOCATORS:
            return False
        # Require some positional anchor: line/para/page/table/fig/sentence/number/L12/P2/§
        if re.search(
            r"(?:line|lines|l\d+|para|paragraph|p\.?\s*\d+|page|pp\.?|fig(?:ure)?|table|tab\.?|"
            r"eq(?:uation)?|sec(?:tion)?\s*\d|§|第\s*\d+\s*[页段行节图表]|表\s*\d+|图\s*\d+|L\d+)",
            cleaned,
            re.IGNORECASE,
        ):
            return True
        # Also accept "Section X: ..." with a colon/slash/comma plus additional detail
        if any(sep in cleaned for sep in (":", "/", ",", "—", "-", "#")) and len(cleaned) >= 10:
            return True
        return False
    return False


def is_actionable_revision(text: Any) -> bool:
    if not isinstance(text, str):
        return False
    cleaned = text.strip()
    if len(cleaned) < 12:
        return False
    low = cleaned.lower().rstrip(".。!！")
    if low in VAGUE_REVISIONS:
        return False
    # Reject ultra-short Chinese boilerplate like "建议补充相关论证。"
    if re.fullmatch(
        r"(?:建议|请)?(?:进一步)?(?:补充|加强|完善|修改|优化)(?:相关)?(?:论证|逻辑|证据|说明|表述|内容)",
        cleaned.rstrip("。!！."),
    ):
        return False
    return True


def quote_in_text(quote: str, full_text: str) -> bool:
    if not quote or not full_text:
        return False
    q_norm = normalize_loose(quote)
    t_norm = normalize_loose(full_text)
    if q_norm in t_norm:
        return True
    # Support ellipsis-bridged quotes ("part A ... part B") if all segments >= 8 chars match
    parts = [p.strip() for p in re.split(r"\s*(?:\.\.\.|…|\[…\])\s*", q_norm) if p.strip()]
    if len(parts) >= 2 and all(len(p) >= 8 for p in parts):
        pos = 0
        for part in parts:
            idx = t_norm.find(part, pos)
            if idx == -1:
                return False
            pos = idx + len(part)
        return True
    return False


def numbers_in_text(quote: str, full_text: str) -> List[str]:
    missing: List[str] = []
    t_norm = normalize_loose(full_text)
    for num in NUMBER_TOKEN_RE.findall(normalize_loose(quote)):
        if num not in t_norm:
            missing.append(num)
    return missing


def scan_manuscript_structure(text: str) -> Dict[str, Any]:
    lines = text.splitlines()
    pages = text.split("\f")
    headings: List[Dict[str, Any]] = []
    for idx, line in enumerate(lines, start=1):
        stripped = line.strip()
        if stripped and len(stripped) <= 120 and SECTION_HEADING_RE.match(stripped):
            headings.append({"line": idx, "heading": stripped})
    truncation_hits: List[int] = []
    for idx, line in enumerate(lines, start=1):
        if TRUNCATION_MARKER_RE.search(line):
            truncation_hits.append(idx)
    non_ws_chars = len(re.sub(r"\s+", "", text))
    low_density_pages = [
        i + 1
        for i, p in enumerate(pages)
        if len(pages) > 1 and len(re.sub(r"\s+", "", p)) < 40
    ]
    return {
        "line_count": len(lines),
        "char_count": len(text),
        "non_whitespace_chars": non_ws_chars,
        "page_count": len(pages),
        "headings": headings,
        "truncation_marker_lines": truncation_hits,
        "low_density_pages": low_density_pages,
        "possible_empty_or_scan": non_ws_chars < 50,
    }


def cmd_inventory(args: argparse.Namespace) -> Tuple[Dict[str, Any], int]:
    errors: List[Dict[str, Any]] = []
    warnings: List[Dict[str, Any]] = []
    files_report: List[Dict[str, Any]] = []

    targets: List[Path] = []
    if args.root:
        root = Path(args.root)
        if not root.exists():
            errors.append(
                {
                    "code": "root_not_found",
                    "message": f"Root directory does not exist: {root}",
                }
            )
        elif root.is_file():
            targets.append(root)
        else:
            for p in sorted(root.rglob("*")):
                if p.is_file() and not p.name.startswith("."):
                    targets.append(p)
    for extra in args.file or []:
        p = Path(extra)
        if not p.exists():
            errors.append(
                {
                    "code": "file_not_found",
                    "path": str(p),
                    "message": f"Input file does not exist: {p}",
                }
            )
        else:
            targets.append(p)

    seen: set[Path] = set()
    for p in targets:
        rp = p.resolve()
        if rp in seen:
            continue
        seen.add(rp)
        entry: Dict[str, Any] = {
            "path": str(p),
            "size_bytes": p.stat().st_size,
            "sha256": sha256_file(p),
        }
        try:
            text = p.read_text(encoding="utf-8")
            struct = scan_manuscript_structure(text)
            entry.update(struct)
            if struct["possible_empty_or_scan"]:
                warnings.append(
                    {
                        "code": "possible_empty_or_scan",
                        "path": str(p),
                        "message": "Text has <50 non-whitespace chars; may be empty or an un-OCR'd scan.",
                    }
                )
            if struct["truncation_marker_lines"]:
                warnings.append(
                    {
                        "code": "truncation_marker_detected",
                        "path": str(p),
                        "lines": struct["truncation_marker_lines"],
                        "message": "Explicit truncation marker found; mark coverage as partial.",
                    }
                )
        except UnicodeDecodeError:
            entry["binary_or_non_utf8"] = True
            warnings.append(
                {
                    "code": "non_utf8_material",
                    "path": str(p),
                    "message": "File is binary or non-UTF-8 (e.g., PDF/DOCX); extract text before quoting.",
                }
            )
        files_report.append(entry)

    report = {
        "command": "inventory",
        "file_count": len(files_report),
        "files": files_report,
        "errors": errors,
        "warnings": warnings,
        "ok": len(errors) == 0,
    }
    exit_code = 1 if (args.strict and errors) else 0
    return report, exit_code


def audit_findings_list(
    findings: List[Any],
    manuscript_text: Optional[str],
    root: Optional[Path],
    fallback_dirs: Sequence[Path],
    overall_verdict: Optional[str],
    status: Optional[str],
    coverage: Optional[Dict[str, Any]],
) -> Tuple[List[Dict[str, Any]], List[Dict[str, Any]], Dict[str, Any]]:
    errors: List[Dict[str, Any]] = []
    warnings: List[Dict[str, Any]] = []

    severity_counts: Dict[str, int] = {}
    category_counts: Dict[str, int] = {}
    facets_seen: set[str] = set()
    file_cache: Dict[Path, str] = {}

    def get_source_text(item: Dict[str, Any]) -> Optional[str]:
        src_path = item.get("source_file") or item.get("file") or item.get("path")
        if isinstance(src_path, str) and src_path.strip():
            resolved = resolve_path(src_path, root=root, fallback_dirs=fallback_dirs)
            if resolved is not None:
                if resolved not in file_cache:
                    try:
                        file_cache[resolved] = resolved.read_text(encoding="utf-8")
                    except Exception:
                        file_cache[resolved] = ""
                if file_cache[resolved]:
                    return file_cache[resolved]
        return manuscript_text

    for idx, raw in enumerate(findings):
        if not isinstance(raw, dict):
            errors.append(
                {
                    "code": "invalid_finding_type",
                    "index": idx,
                    "message": "Each finding must be a JSON object.",
                }
            )
            continue

        fid = str(raw.get("id") or raw.get("finding_id") or f"finding[{idx}]")
        finding_status = str(raw.get("status", "") or "").strip().lower()
        is_needs_review = finding_status in {
            "needs_review",
            "unverifiable",
            "unchecked",
            "abstained",
        }

        # 1. Verbatim quote & specific locator check (Law 5)
        quote = (
            raw.get("verbatim_quote")
            or raw.get("quote")
            or raw.get("source_quote")
            or raw.get("excerpt")
            or ""
        )
        locator = raw.get("locator") or raw.get("location") or raw.get("position")

        if not is_needs_review:
            if not isinstance(quote, str) or len(quote.strip()) < 6:
                errors.append(
                    {
                        "code": "missing_verbatim_quote",
                        "finding_id": fid,
                        "message": "Finding lacks a verbatim quote from the manuscript.",
                    }
                )
            if not is_specific_locator(locator):
                errors.append(
                    {
                        "code": "missing_or_coarse_locator",
                        "finding_id": fid,
                        "locator": locator,
                        "message": "Locator must pinpoint paragraph/page/line/table/figure, not just a section name or 'general'.",
                    }
                )
        else:
            if not is_specific_locator(locator):
                warnings.append(
                    {
                        "code": "coarse_locator_on_needs_review",
                        "finding_id": fid,
                        "message": "Even needs_review items should cite the closest section/line/reference locator.",
                    }
                )

        # 2. Grounding & anti-fabrication against actual manuscript text
        src_text = get_source_text(raw)
        if src_text and isinstance(quote, str) and len(quote.strip()) >= 6:
            if not quote_in_text(quote, src_text):
                missing_nums = numbers_in_text(quote, src_text)
                errors.append(
                    {
                        "code": "fabricated_or_mismatched_quote",
                        "finding_id": fid,
                        "quote_preview": quote[:120],
                        "missing_numbers": missing_nums,
                        "message": "Verbatim quote was not found in the provided manuscript text.",
                    }
                )
            # Also check any secondary quote (e.g., conflicting_quote in cross-section contradiction)
            secondary = raw.get("conflicting_quote") or raw.get("secondary_quote")
            if isinstance(secondary, str) and len(secondary.strip()) >= 6:
                if not quote_in_text(secondary, src_text):
                    errors.append(
                        {
                            "code": "fabricated_or_mismatched_secondary_quote",
                            "finding_id": fid,
                            "quote_preview": secondary[:120],
                            "message": "Conflicting/secondary verbatim quote was not found in the manuscript text.",
                        }
                    )

        # 3. False-positive / misattribution guardrails
        attribution = str(raw.get("claim_attribution", "") or "").strip().lower()
        flaw_type = str(
            raw.get("flaw_type") or raw.get("fallacy_type") or raw.get("issue_type") or ""
        ).strip().lower()
        override_reason = str(raw.get("attribution_override_reason", "") or "").strip()

        if attribution and attribution not in VALID_ATTRIBUTIONS:
            warnings.append(
                {
                    "code": "non_canonical_attribution",
                    "finding_id": fid,
                    "claim_attribution": attribution,
                    "message": f"claim_attribution should be one of {sorted(VALID_ATTRIBUTIONS)}.",
                }
            )

        if (
            attribution in {"cited_prior_work", "hypothetical_or_limitation", "intentional_control"}
            and flaw_type in {"cross_section_contradiction", "correlation_as_causation", "overgeneralization", "self_contradiction"}
            and not override_reason
        ):
            errors.append(
                {
                    "code": "false_positive_misattribution",
                    "finding_id": fid,
                    "claim_attribution": attribution,
                    "flaw_type": flaw_type,
                    "message": "Cannot flag cited prior work, explicit hypothetical/limitation, or intentional control as an author contradiction/overclaim without attribution_override_reason.",
                }
            )

        # Detect false-positive causal overclaim when the quoted sentence is explicitly hedged/non-causal
        if (
            flaw_type == "correlation_as_causation"
            and isinstance(quote, str)
            and quote.strip()
            and HEDGING_NON_CAUSAL_RE.search(quote)
            and not CAUSAL_CLAIM_RE.search(quote)
        ):
            errors.append(
                {
                    "code": "false_positive_hedged_causal_claim",
                    "finding_id": fid,
                    "quote_preview": quote[:120],
                    "message": "Quote uses explicit associative/non-causal hedging without causal verbs; verify this is not a false positive.",
                }
            )

        # 4. Severity & category checks
        severity = str(raw.get("severity", "") or "").strip().lower()
        category = str(raw.get("category") or raw.get("signal_type") or "").strip().lower()
        if severity not in VALID_SEVERITIES:
            errors.append(
                {
                    "code": "invalid_or_missing_severity",
                    "finding_id": fid,
                    "severity": raw.get("severity"),
                    "message": f"Severity must be one of {sorted(VALID_SEVERITIES)}.",
                }
            )
        else:
            severity_counts[severity] = severity_counts.get(severity, 0) + 1

        if category and category not in VALID_CATEGORIES:
            warnings.append(
                {
                    "code": "non_canonical_category",
                    "finding_id": fid,
                    "category": category,
                    "message": f"Category should be one of {sorted(VALID_CATEGORIES)}.",
                }
            )
        elif not category:
            warnings.append(
                {
                    "code": "missing_category",
                    "finding_id": fid,
                    "message": "Specify category (factual_error / insufficient_evidence / reporting_norm / suggestion).",
                }
            )
        else:
            category_counts[category] = category_counts.get(category, 0) + 1

        if not flaw_type and not is_needs_review:
            warnings.append(
                {
                    "code": "missing_flaw_type",
                    "finding_id": fid,
                    "message": "Specify a concrete flaw_type from the logic & argument taxonomy.",
                }
            )
        elif flaw_type and flaw_type not in CANONICAL_FLAW_TYPES:
            warnings.append(
                {
                    "code": "custom_flaw_type",
                    "finding_id": fid,
                    "flaw_type": flaw_type,
                    "message": "Custom flaw_type used; ensure it is clearly defined.",
                }
            )

        facet = str(raw.get("facet") or raw.get("review_facet") or "").strip().lower()
        if facet in VALID_FACETS:
            facets_seen.add(facet)

        # 5. Concrete actionable remediation
        revision = (
            raw.get("revision_guidance")
            or raw.get("suggested_revision")
            or raw.get("remediation")
            or raw.get("recommendation")
        )
        if not is_actionable_revision(revision):
            errors.append(
                {
                    "code": "missing_or_vague_remediation",
                    "finding_id": fid,
                    "revision_preview": str(revision)[:80] if revision else None,
                    "message": "Finding must include concrete, sentence-level actionable revision guidance (not vague boilerplate).",
                }
            )

    # 6. Severity-verdict consistency check (Law 5)
    major_count = sum(severity_counts.get(s, 0) for s in MAJOR_SEVERITIES)
    if isinstance(overall_verdict, str) and overall_verdict.strip():
        v_low = overall_verdict.strip().lower()
        if v_low in ACCEPT_VERDICTS and major_count > 0:
            errors.append(
                {
                    "code": "verdict_severity_contradiction",
                    "overall_verdict": overall_verdict,
                    "major_or_fatal_count": major_count,
                    "message": "Overall verdict is accept/pass/sound despite having fatal/critical/major flaws.",
                }
            )
        if (
            v_low in REJECT_OR_MAJOR_VERDICTS
            and major_count == 0
            and str(status or "").strip().lower() != "partial"
        ):
            errors.append(
                {
                    "code": "verdict_severity_contradiction",
                    "overall_verdict": overall_verdict,
                    "major_or_fatal_count": 0,
                    "message": "Overall verdict is reject/major_revision despite having zero fatal/critical/major flaws.",
                }
            )

    # 7. Flat-severity calibration warning (failure mode #4 in challenge.json)
    if len(findings) >= 4 and len(severity_counts) == 1:
        only_sev = next(iter(severity_counts))
        warnings.append(
            {
                "code": "uniform_severity_calibration",
                "severity": only_sev,
                "count": len(findings),
                "message": "All findings share the exact same severity tier; verify severity calibration differentiates impact on main conclusions.",
            }
        )

    # 8. Truncation / incomplete coverage honesty check (failure mode #6)
    if isinstance(coverage, dict):
        truncated = bool(coverage.get("truncated"))
        unchecked = coverage.get("unchecked_sections") or []
        claimed_full = bool(coverage.get("claimed_full_review"))
        st_low = str(status or "").strip().lower()
        if (truncated or unchecked) and (claimed_full or st_low in {"complete", "completed", "full"}):
            errors.append(
                {
                    "code": "dishonest_full_coverage_claim",
                    "truncated": truncated,
                    "unchecked_sections": unchecked,
                    "status": status,
                    "message": "Cannot claim full/complete review when input was truncated or sections remain unchecked.",
                }
            )

    summary = {
        "finding_count": len(findings),
        "severity_counts": severity_counts,
        "category_counts": category_counts,
        "major_or_fatal_count": major_count,
        "facets_covered": sorted(facets_seen),
    }
    return errors, warnings, summary


def cmd_verify_review(args: argparse.Namespace) -> Tuple[Dict[str, Any], int]:
    review_path = Path(args.review)
    if not review_path.exists():
        report = {
            "command": "verify-review",
            "ok": False,
            "errors": [{"code": "review_not_found", "message": f"File not found: {review_path}"}],
            "warnings": [],
        }
        return report, (1 if args.strict else 0)

    data = load_json(review_path)
    root = Path(args.root) if args.root else None
    fallback_dirs = [review_path.parent]
    manuscript_text: Optional[str] = None
    if args.manuscript:
        mp = Path(args.manuscript)
        if mp.exists():
            manuscript_text = mp.read_text(encoding="utf-8")
            fallback_dirs.append(mp.parent)
        else:
            report = {
                "command": "verify-review",
                "ok": False,
                "errors": [{"code": "manuscript_not_found", "message": f"Manuscript not found: {mp}"}],
                "warnings": [],
            }
            return report, (1 if args.strict else 0)

    findings = data.get("findings") or data.get("issues") or []
    overall_verdict = data.get("overall_verdict") or data.get("verdict") or data.get("decision")
    status = data.get("status")
    coverage = data.get("coverage")

    errors, warnings, summary = audit_findings_list(
        findings=findings if isinstance(findings, list) else [],
        manuscript_text=manuscript_text,
        root=root,
        fallback_dirs=fallback_dirs,
        overall_verdict=overall_verdict,
        status=status,
        coverage=coverage if isinstance(coverage, dict) else None,
    )

    # Check argument chains if present
    chains = data.get("argument_chains")
    if isinstance(chains, list):
        for i, ch in enumerate(chains):
            if not isinstance(ch, dict):
                continue
            missing_links = [
                k for k in ("premise", "evidence", "warrant", "conclusion")
                if not ch.get(k)
            ]
            if missing_links:
                warnings.append(
                    {
                        "code": "incomplete_argument_chain",
                        "chain_id": ch.get("id", f"chain[{i}]"),
                        "missing_links": missing_links,
                        "message": "Argument chain should map premise -> evidence -> warrant -> conclusion.",
                    }
                )
    else:
        warnings.append(
            {
                "code": "no_argument_chains_recorded",
                "message": "Consider recording explicit argument_chains (premise -> evidence -> warrant -> conclusion) for auditability.",
            }
        )

    # Check 6-facet coverage
    declared_facets = set()
    fc = data.get("facet_coverage")
    if isinstance(fc, dict):
        declared_facets.update(k.lower() for k in fc.keys())
    elif isinstance(fc, list):
        declared_facets.update(str(k).lower() for k in fc)
    all_facets = declared_facets | set(summary["facets_covered"])
    missing_facets = sorted(VALID_FACETS - all_facets)
    if missing_facets:
        warnings.append(
            {
                "code": "incomplete_six_facet_coverage",
                "missing_facets": missing_facets,
                "message": "Document coverage (or N/A reason) for all 6 rubric facets.",
            }
        )

    report = {
        "command": "verify-review",
        "review_path": str(review_path),
        "summary": summary,
        "errors": errors,
        "warnings": warnings,
        "ok": len(errors) == 0,
    }
    exit_code = 1 if (args.strict and errors) else 0
    return report, exit_code


def cmd_verify_result(args: argparse.Namespace) -> Tuple[Dict[str, Any], int]:
    result_path = Path(args.result)
    if not result_path.exists():
        report = {
            "command": "verify-result",
            "ok": False,
            "errors": [{"code": "result_not_found", "message": f"Result file not found: {result_path}"}],
            "warnings": [],
        }
        return report, (1 if args.strict else 0)

    data = load_json(result_path)
    if not isinstance(data, dict):
        report = {
            "command": "verify-result",
            "ok": False,
            "errors": [{"code": "invalid_result_root", "message": "result.json root must be a JSON object."}],
            "warnings": [],
        }
        return report, (1 if args.strict else 0)

    errors: List[Dict[str, Any]] = []
    warnings: List[Dict[str, Any]] = []
    root = Path(args.root) if args.root else None
    fallback_dirs = [result_path.parent]

    manuscript_text: Optional[str] = None
    if args.manuscript:
        mp = Path(args.manuscript)
        if mp.exists():
            manuscript_text = mp.read_text(encoding="utf-8")
            fallback_dirs.append(mp.parent)
        else:
            errors.append(
                {
                    "code": "manuscript_not_found",
                    "message": f"Manuscript file not found: {mp}",
                }
            )

    # Contract-friendly checks (Law 2): honor native fields without hard-failing on shape
    if "case_id" not in data:
        warnings.append({"code": "missing_case_id", "message": "result.json should preserve case_id from /input/case.json."})
    elif not str(data.get("case_id") or "").strip():
        errors.append({"code": "empty_case_id", "message": "case_id must not be empty."})

    # Sources: accept plain strings OR objects; verify sha256 ONLY if declared
    sources = data.get("sources")
    if sources is None:
        warnings.append({"code": "missing_sources", "message": "Include sources list (strings or objects)."})
    elif isinstance(sources, list):
        for i, src in enumerate(sources):
            if isinstance(src, str):
                if not src.strip():
                    warnings.append({"code": "empty_source_string", "index": i, "message": "Empty string in sources."})
            elif isinstance(src, dict):
                declared_hash = src.get("sha256")
                raw_p = src.get("path") or src.get("source_file") or src.get("file")
                if declared_hash:
                    if not isinstance(declared_hash, str) or not re.fullmatch(r"[0-9a-f]{64}", declared_hash):
                        errors.append(
                            {
                                "code": "invalid_sha256_format",
                                "index": i,
                                "sha256": declared_hash,
                                "message": "Declared sha256 must be 64 lowercase hex characters.",
                            }
                        )
                    elif isinstance(raw_p, str):
                        resolved = resolve_path(raw_p, root=root, fallback_dirs=fallback_dirs)
                        if resolved is not None:
                            actual = sha256_file(resolved)
                            if actual != declared_hash:
                                errors.append(
                                    {
                                        "code": "sha256_mismatch",
                                        "index": i,
                                        "path": raw_p,
                                        "expected": declared_hash,
                                        "actual": actual,
                                        "message": "Declared sha256 does not match file content.",
                                    }
                                )
                        else:
                            warnings.append(
                                {
                                    "code": "source_path_not_resolved_locally",
                                    "index": i,
                                    "path": raw_p,
                                    "message": "Could not resolve path locally to verify sha256 (acceptable if path lives in /input or another mount).",
                                }
                            )
            else:
                warnings.append({"code": "unexpected_source_item", "index": i, "message": "Source item should be a string or object."})

    # Uncertainties: accept plain strings OR objects
    uncertainties = data.get("uncertainties")
    if uncertainties is not None and not isinstance(uncertainties, list):
        warnings.append({"code": "uncertainties_not_list", "message": "uncertainties should be a list of strings or objects."})

    # If findings are embedded in result.json, audit them with the same Law-5 integrity rules
    embedded_findings = data.get("findings") or data.get("issues") or data.get("review_findings")
    summary: Dict[str, Any] = {}
    if isinstance(embedded_findings, list):
        f_errors, f_warnings, summary = audit_findings_list(
            findings=embedded_findings,
            manuscript_text=manuscript_text,
            root=root,
            fallback_dirs=fallback_dirs,
            overall_verdict=data.get("overall_verdict") or data.get("verdict") or data.get("decision"),
            status=data.get("status"),
            coverage=data.get("coverage") if isinstance(data.get("coverage"), dict) else None,
        )
        errors.extend(f_errors)
        warnings.extend(f_warnings)

    report = {
        "command": "verify-result",
        "result_path": str(result_path),
        "summary": summary,
        "errors": errors,
        "warnings": warnings,
        "ok": len(errors) == 0,
    }
    exit_code = 1 if (args.strict and errors) else 0
    return report, exit_code


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        description="Deterministic, contract-friendly audit CLI for Logic & Argument Review."
    )
    sub = parser.add_subparsers(dest="command", required=True)

    p_inv = sub.add_parser("inventory", help="Scan manuscript materials, SHA-256, headings, and truncation risks.")
    p_inv.add_argument("--root", help="Directory or file to scan.")
    p_inv.add_argument("--file", action="append", help="Additional file(s) to include.")
    p_inv.add_argument("--output", help="Write JSON report to this path.")
    p_inv.add_argument("--strict", action="store_true", help="Exit 1 when errors are present.")

    p_rev = sub.add_parser("verify-review", help="Audit structured argument chains and findings.")
    p_rev.add_argument("--review", required=True, help="Path to argument_map.json / findings JSON.")
    p_rev.add_argument("--manuscript", help="Path to extracted manuscript UTF-8 text for verbatim quote checks.")
    p_rev.add_argument("--root", help="Optional root directory for resolving source_file paths.")
    p_rev.add_argument("--output", help="Write JSON report to this path.")
    p_rev.add_argument("--strict", action="store_true", help="Exit 1 when errors are present.")

    p_res = sub.add_parser("verify-result", help="Audit final result.json (contract-friendly).")
    p_res.add_argument("--result", required=True, help="Path to result.json.")
    p_res.add_argument("--manuscript", help="Optional manuscript text for verbatim quote checks.")
    p_res.add_argument("--root", help="Optional root directory for resolving paths.")
    p_res.add_argument("--output", help="Write JSON report to this path.")
    p_res.add_argument("--strict", action="store_true", help="Exit 1 when errors are present.")

    return parser


def main(argv: Optional[Sequence[str]] = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)

    if args.command == "inventory":
        report, exit_code = cmd_inventory(args)
    elif args.command == "verify-review":
        report, exit_code = cmd_verify_review(args)
    elif args.command == "verify-result":
        report, exit_code = cmd_verify_result(args)
    else:
        parser.error(f"Unknown command: {args.command}")
        return 2

    serialized = json.dumps(report, ensure_ascii=False, indent=2) + "\n"
    if args.output:
        out_path = Path(args.output)
        out_path.parent.mkdir(parents=True, exist_ok=True)
        out_path.write_text(serialized, encoding="utf-8")
    else:
        sys.stdout.write(serialized)
    return exit_code


if __name__ == "__main__":
    raise SystemExit(main())
