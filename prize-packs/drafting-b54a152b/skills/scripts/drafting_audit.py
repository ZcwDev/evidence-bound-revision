#!/usr/bin/env python3
"""Deterministic academic discussion drafting audit tool (pure Python 3.9+ stdlib).

Contract-friendly and non-blocking by default: every subcommand exits 0 with
structured `errors`/`warnings` JSON; pass `--strict` to exit 2 when errors exist.
Citation verification accepts both `studies[]` records and `findings[].citation`
strings such as "Chen et al. (2023)"; no pre-normalization is required.

Subcommands:
  check-hedging       Detect unsupported defensive hedging/boilerplate and
                      unverified-outline-to-defect drift while preserving
                      necessary scientific scope & design-boundary qualifiers.
  verify-attribution  Verify source coverage, citation (author/year/method)
                      fidelity, numeric/unit equivalence, temporal-role binding,
                      and 'not reported' vs 'not performed' evidence strength.
  check-contract      Verify plain-prose output contract (no JSON/meta leaks,
                      length bounds) and honest partial/missing-data disclosure.
"""

from __future__ import annotations

import argparse
import hashlib
import json
from pathlib import Path
import re
import sys
from typing import Any


def norm_ws(text: str) -> str:
    return " ".join(str(text).split())


def compact_text(text: str) -> str:
    return re.sub(r"\s+", "", str(text))


def sha256_text(text: str) -> str:
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def split_sentences(text: str) -> list[str]:
    """Split bilingual (Chinese/English) prose into non-empty sentences."""
    raw = re.split(r"(?<=[。！？；!?;\n])|(?<=\.)\s+(?=[A-Z\u4e00-\u9fff0-9])", text)
    return [s.strip() for s in raw if s and s.strip()]


# ---------------------------------------------------------------------------
# 1. Hedging, Boilerplate & Necessary Scientific Qualifiers
# ---------------------------------------------------------------------------

# Generic defensive boilerplate phrases that weaken findings when unsupported
# by the research record or outline.
BOILERPLATE_PATTERNS: list[tuple[str, re.Pattern[str], str]] = [
    (
        "generic_many_limitations",
        re.compile(
            r"(?:尽管|虽然)?(?:本研究)?(?:仍|依然)?存在(?:诸多|众多|不少|一系列|明显)?局限(?:性)?|"
            r"不可否认(?:的是)?[^。；\n]{0,16}局限|"
            r"\b(?:despite|notwithstanding)\s+(?:several|numerous|various|many)\s+limitations\b|"
            r"\bthis\s+study\s+(?:has|suffers\s+from)\s+(?:several|numerous|various|many)\s+limitations\b",
            re.IGNORECASE,
        ),
        "generic_limitations",
    ),
    (
        "unprompted_large_rct",
        re.compile(
            r"未来(?:仍)?需(?:要)?(?:更)?大(?:规模|样本)(?:、多中心)?(?:的)?随机对照试验(?:进一步)?验证|"
            r"亟需大样本随机对照研究|"
            r"\b(?:future|further)\s+large-?scale\s+(?:multi-?center\s+)?randomized\s+controlled\s+trials?\s+(?:are|is)\s+(?:needed|required|warranted)\b",
            re.IGNORECASE,
        ),
        "rct_recommendation",
    ),
    (
        "vague_unmeasured_confounders",
        re.compile(
            r"可能存在(?:多种|诸多|大量|其他)?未测量的?(?:潜在)?混杂因素|"
            r"无法排除所有(?:潜在)?混杂因素的影响|"
            r"\b(?:numerous|various|multiple|many)\s+unmeasured\s+confounders?\s+(?:may|might|could)\s+(?:exist|have\s+influenced|explain)\b",
            re.IGNORECASE,
        ),
        "unmeasured_confounders",
    ),
    (
        "boilerplate_caution_disclaimer",
        re.compile(
            r"(?:因此|故)?(?:本)?结果(?:仍)?(?:应|须|需)(?:极其|高度|非常|十分)?谨慎(?:解读|看待|对待)|"
            r"本(?:研究)?结果仅供参考|"
            r"尚难(?:以)?得出(?:任何)?确切结论|"
            r"\bresults?\s+(?:must|should)\s+be\s+interpreted\s+with\s+(?:extreme|great|considerable)\s+caution\b|"
            r"\bfor\s+reference\s+only\b",
            re.IGNORECASE,
        ),
        "caution_disclaimer",
    ),
    (
        "generic_small_sample_or_short_followup",
        re.compile(
            r"受限于(?:样本量较小|样本量有限|随访时间较短|观察期较短)|"
            r"\blimited\s+by\s+(?:the\s+)?(?:small\s+sample\s+size|short\s+follow-?up)\b",
            re.IGNORECASE,
        ),
        "sample_or_followup",
    ),
]

# Weak stacked-hedging markers inside a single sentence.
STACKED_HEDGE_RE = re.compile(
    r"(?:可能|或许|也许|似乎|大概|尚不明确|尚难确定|在一定程度上|有待进一步|"
    r"\bmight\b|\bperhaps\b|\bpossibly\b|\bseemingly\b|\btentatively\b|\bto\s+some\s+extent\b|\bremains?\s+unclear\b)",
    re.IGNORECASE,
)

# Legitimate scientific scope / design-boundary qualifiers (preserved, never flagged).
NECESSARY_QUALIFIER_PATTERNS: list[tuple[str, re.Pattern[str]]] = [
    (
        "observational_non_causal",
        re.compile(
            r"(?:观察性|非随机|横断面|回顾性)(?:研究)?(?:设计)?[^。；\n]{0,24}(?:不能|无法|尚不能|不足以)[^。；\n]{0,12}(?:证明|确立|确定|推断)因果|"
            r"(?:相关|关联)(?:关系)?[^。；\n]{0,16}(?:不等同于|不能直接证明|并不证明)因果|"
            r"\b(?:observational|non-?randomized|cross-?sectional)\s+(?:design|study)\b[^.;\n]{0,40}\bcannot\s+(?:establish|prove|confirm)\s+causal",
            re.IGNORECASE,
        ),
    ),
    (
        "negative_or_null_result",
        re.compile(
            r"未(?:观察|检测|发现)到(?:统计学)?显著(?:差异|变化|关联)|"
            r"差异(?:无|未达)(?:统计学)?显著(?:性)?|"
            r"非显著(?:并不|不)等同于(?:等效|无效)|"
            r"\bno\s+(?:statistically\s+)?significant\s+(?:difference|association|effect)\b|"
            r"\bnon-?significant\b[^.;\n]{0,30}\bnot\s+(?:equivalent|proof\s+of\s+no\s+effect)\b",
            re.IGNORECASE,
        ),
    ),
    (
        "calibrated_epistemic_marker",
        re.compile(
            r"(?:提示|表明在(?:本|该|当前)研究条件下|在本研究(?:的)?(?:样本|人群|工况|范围)内|"
            r"\bsuggests?\b|\bassociated\s+with\b|\bwithin\s+the\s+(?:observed|studied)\s+(?:conditions|cohort|range)\b)",
            re.IGNORECASE,
        ),
    ),
]

DEFECT_ASSERTION_RE = re.compile(
    r"(?:存在|受到|受|导致|引发|造成|构成|属于|是一个|成为)[^。；\n]{0,18}(?:缺陷|偏倚|混杂|偏差|局限|干扰|影响)|"
    r"(?:偏倚|混杂|缺陷|局限)(?:来自|源于|由)[^。；\n]{0,18}|"
    r"\b(?:confounded\s+by|biased\s+by|a\s+(?:known|major|key)\s+(?:limitation|defect|flaw|confounder)|caused\s+by)\b",
    re.IGNORECASE,
)

UNVERIFIED_FRAMING_RE = re.compile(
    r"(?:待核实|尚待验证|有待验证|未证实|尚未证实|假设|假说|推测|后续可检验|有待后续|"
    r"\bunverified\b|\bhypothes(?:is|ized)\b|\bto\s+be\s+tested\b|\bremains\s+to\s+be\s+verified\b)",
    re.IGNORECASE,
)


def _is_grounded_in_sources(category: str, matched_text: str, sources: dict[str, Any]) -> bool:
    """Return True if a limitation or recommendation is explicitly backed by sources."""
    if not sources:
        return False
    backed_pool: list[str] = []
    for key in ("reported_limitations", "future_recommendations", "allowed_caveats"):
        val = sources.get(key)
        if isinstance(val, list):
            backed_pool.extend(str(x) for x in val)
        elif isinstance(val, str):
            backed_pool.append(val)
    if not backed_pool:
        return False
    joined = "\n".join(backed_pool).lower()
    if category == "rct_recommendation":
        return bool(re.search(r"随机对照|rct|randomized\s+controlled", joined))
    if category == "sample_or_followup":
        return bool(re.search(r"样本量|sample\s+size|随访|follow-?up|观察期", joined))
    if category == "unmeasured_confounders":
        return bool(re.search(r"未测量.*混杂|unmeasured\s+confound", joined))
    return matched_text.lower() in joined


def cmd_check_hedging(args: argparse.Namespace) -> int:
    draft_path = Path(args.draft)
    draft_text = _read_text_any(draft_path)
    sources: dict[str, Any] = {}
    if args.sources:
        sources = json.loads(_read_text_any(Path(args.sources)))

    sentences = split_sentences(draft_text)
    violations: list[dict[str, Any]] = []
    preserved_qualifiers: list[dict[str, Any]] = []

    for idx, sent in enumerate(sentences, start=1):
        # Record legitimate scientific qualifiers so we prove we don't over-flag them.
        for q_name, q_re in NECESSARY_QUALIFIER_PATTERNS:
            m = q_re.search(sent)
            if m:
                preserved_qualifiers.append(
                    {"sentence_index": idx, "kind": q_name, "match": m.group(0)}
                )

        # 1. Check boilerplate / unsupported defensive hedging.
        for b_name, b_re, category in BOILERPLATE_PATTERNS:
            m = b_re.search(sent)
            if m:
                if _is_grounded_in_sources(category, m.group(0), sources):
                    continue
                violations.append(
                    {
                        "code": "unsupported_defensive_boilerplate",
                        "rule": b_name,
                        "sentence_index": idx,
                        "match": m.group(0),
                        "sentence": sent,
                    }
                )

        # 2. Check stacked weak hedging (>= 3 weak hedges in one sentence without concrete scope).
        hedge_matches = STACKED_HEDGE_RE.findall(sent)
        if len(hedge_matches) >= 3:
            violations.append(
                {
                    "code": "redundant_stacked_hedging",
                    "rule": "stacked_hedges_ge_3",
                    "sentence_index": idx,
                    "matches": hedge_matches,
                    "sentence": sent,
                }
            )

        # 3. Check outline unverified questions turned into stated study defects.
        unverified_items = sources.get("outline_unverified", [])
        if isinstance(unverified_items, list):
            for item in unverified_items:
                if isinstance(item, str):
                    keywords = [item]
                    label = item
                elif isinstance(item, dict):
                    keywords = [str(k) for k in item.get("keywords", []) if str(k).strip()]
                    label = str(item.get("label", keywords[0] if keywords else "unverified_item"))
                else:
                    continue
                matched_kw = [kw for kw in keywords if kw.lower() in sent.lower()]
                if matched_kw and DEFECT_ASSERTION_RE.search(sent) and not UNVERIFIED_FRAMING_RE.search(sent):
                    violations.append(
                        {
                            "code": "outline_question_turned_into_defect",
                            "label": label,
                            "matched_keywords": matched_kw,
                            "sentence_index": idx,
                            "sentence": sent,
                        }
                    )

    passed = len(violations) == 0
    report = {
        "command": "check-hedging",
        "passed": passed,
        "strict": bool(args.strict),
        "draft": draft_path.name,
        "draft_sha256": sha256_text(draft_text),
        "sentence_count": len(sentences),
        "preserved_qualifier_count": len(preserved_qualifiers),
        "preserved_qualifiers": preserved_qualifiers,
        "error_count": len(violations),
        "warning_count": 0,
        "errors": violations,
        "warnings": [],
        "violation_count": len(violations),
        "violations": violations,
    }
    _emit_report(report, args.output)
    return 2 if (args.strict and not passed) else 0


# ---------------------------------------------------------------------------
# 2. Source-Coverage & Temporal-Attribution Verifier
# ---------------------------------------------------------------------------

# Author-year citation patterns (English & Chinese).
EN_CITATION_RE = re.compile(
    r"\b([A-Z][A-Za-z\-]+)(?:\s+et\s+al\.?|\s+(?:and|&)\s+[A-Z][A-Za-z\-]+)?\s*"
    r"(?:\(\s*((?:19|20)\d{2}[a-z]?)\s*\)|,\s*((?:19|20)\d{2}[a-z]?))"
)
ZH_CITATION_RE = re.compile(
    r"([\u4e00-\u9fff]{1,4})(?:等|等人)?\s*[（(]\s*((?:19|20)\d{2}[a-z]?)\s*[）)]"
)

# Chinese tokens that look like an author before a parenthesized year but are
# ordinary prose connectives, not citation authors.
ZH_NON_AUTHOR_TOKENS = {
    "截至",
    "相比",
    "基于",
    "根据",
    "参考",
    "参见",
    "例如",
    "包括",
    "本研究",
    "该研究",
}

# Single-character Chinese connectives that may be captured immediately before
# a surname by the greedy CJK author pattern (e.g. "与陈等（2023）").
ZH_LEADING_CONNECTIVES = set("与和及同较比见据如在对从由经将被为是以")


def _clean_zh_author(raw: str) -> str:
    """Recover the author token from a greedy CJK citation match."""
    text = str(raw).strip()
    if not text or text in ZH_NON_AUTHOR_TOKENS:
        return ""
    if text.endswith("等人"):
        text = text[:-2]
    elif text.endswith("等"):
        text = text[:-1]
    while len(text) > 1 and text[0] in ZH_LEADING_CONNECTIVES:
        text = text[1:]
    if not text or text in ZH_NON_AUTHOR_TOKENS:
        return ""
    return text


def _author_key(author: str) -> str:
    """Normalize an author token for matching (case/punctuation insensitive)."""
    return re.sub(r"[^0-9A-Za-z\u4e00-\u9fff]", "", str(author)).lower()


def _parse_citation_pairs(value: str) -> list[tuple[str, str]]:
    """Extract (first author, year) pairs from free-form citation strings.

    Accepts English forms such as "Chen et al. (2023)", "Chen et al., 2023"
    and "Chen and Wang (2023)", plus Chinese forms such as "陈等（2023）".
    """
    pairs: list[tuple[str, str]] = []
    seen: set[tuple[str, str]] = set()

    def _add(author: str, year: str | None) -> None:
        if not author or not year:
            return
        key = (_author_key(author), year)
        if key in seen:
            return
        seen.add(key)
        pairs.append((author, year))

    for m in EN_CITATION_RE.finditer(str(value)):
        _add(m.group(1), m.group(2) or m.group(3))
    for m in ZH_CITATION_RE.finditer(str(value)):
        author = _clean_zh_author(m.group(1))
        if not author:
            continue
        _add(author, m.group(2))
    return pairs


def _finding_citation_records(sources: dict[str, Any]) -> list[dict[str, Any]]:
    """Build citation records from findings[].citation without changing facts.

    Supports a plain string, a list of strings, or an object with author/year.
    The record keeps only citation identity and optional method constraints;
    it does not infer findings, numbers, or methods from free text.
    """
    records: list[dict[str, Any]] = []
    findings = sources.get("findings", [])
    if not isinstance(findings, list):
        return records
    for finding in findings:
        if not isinstance(finding, dict):
            continue
        raw = finding.get("citation")
        values = raw if isinstance(raw, list) else [raw]
        for value in values:
            if isinstance(value, dict):
                author = value.get("author") or value.get("first_author")
                year = value.get("year")
                if author and year:
                    records.append(
                        {
                            "author": str(author).strip(),
                            "year": str(year).strip(),
                            "method": finding.get("method"),
                            "forbidden_methods": finding.get("forbidden_methods", []),
                        }
                    )
                continue
            text = str(value).strip() if value is not None else ""
            if not text:
                continue
            for author, year in _parse_citation_pairs(text):
                records.append(
                    {
                        "author": author,
                        "year": year,
                        "method": finding.get("method"),
                        "forbidden_methods": finding.get("forbidden_methods", []),
                    }
                )
    return records

# Quantitative tokens (decimals, percentages, integers with scientific units).
QUANT_TOKEN_RE = re.compile(
    r"(?<![A-Za-z0-9.])(\d+(?:\.\d+)?)\s*(%|‰|mg/L|mg/kg|g/L|kg|g|mg|μg|ug|mL|L|mm|cm|m|km|kWh|Wh|W|℃|°C|K|小时|分钟|min|h|天|周|月|年|例|人|名|次)?"
)


def _normalize_number_str(num_str: str) -> str:
    """Normalize decimal representation: '0.40' -> '0.4', '5.0' -> '5'."""
    try:
        val = float(num_str)
        if val.is_integer():
            return str(int(val))
        return f"{val:g}"
    except ValueError:
        return num_str


def _extract_canonical_numbers(text: str) -> set[str]:
    nums: set[str] = set()
    for m in re.finditer(r"(?<![A-Za-z0-9.])\d+(?:\.\d+)?(?![A-Za-z0-9.])", text):
        raw = m.group(0)
        nums.add(raw)
        nums.add(_normalize_number_str(raw))
    return nums


def _build_equivalence_numbers(sources: dict[str, Any]) -> set[str]:
    extra: set[str] = set()
    for group in sources.get("unit_equivalences", []):
        if isinstance(group, list):
            for phrase in group:
                extra.update(_extract_canonical_numbers(str(phrase)))
    return extra


def _contains_any(text: str, candidates: list[str]) -> str | None:
    low = text.lower()
    comp = compact_text(low)
    for c in candidates:
        c_low = str(c).lower().strip()
        if not c_low:
            continue
        if c_low in low or compact_text(c_low) in comp:
            return str(c)
    return None


def cmd_verify_attribution(args: argparse.Namespace) -> int:
    draft_path = Path(args.draft)
    sources_path = Path(args.sources)
    draft_text = _read_text_any(draft_path)
    sources = json.loads(_read_text_any(sources_path))

    sentences = split_sentences(draft_text)
    record_text = str(sources.get("record_text", ""))
    studies = sources.get("studies", [])
    violations: list[dict[str, Any]] = []

    # Build citation lookup from studies[] (legacy schema) and findings[].citation
    # (native schema). Both are indexed by normalized first-author token.
    study_by_author: dict[str, list[dict[str, Any]]] = {}

    def _index_study(study: dict[str, Any]) -> None:
        author = str(study.get("author", "")).strip()
        if author:
            key = _author_key(author)
            if key:
                study_by_author.setdefault(key, []).append(study)
        for alias in study.get("aliases", []) or []:
            alias_text = str(alias).strip()
            if not alias_text:
                continue
            for alias_author in {alias_text, *[a for a, _ in _parse_citation_pairs(alias_text)]}:
                key = _author_key(alias_author)
                if key:
                    study_by_author.setdefault(key, []).append(study)

    for st in studies:
        if isinstance(st, dict):
            _index_study(st)
    for record in _finding_citation_records(sources):
        _index_study(record)

    # 1. Verify author-year citations and study method attributions.
    found_citations: list[dict[str, Any]] = []
    for idx, sent in enumerate(sentences, start=1):
        cites: list[tuple[str, str]] = []
        for m in EN_CITATION_RE.finditer(sent):
            author = m.group(1)
            year = m.group(2) or m.group(3)
            cites.append((author, year))
        for m in ZH_CITATION_RE.finditer(sent):
            author = _clean_zh_author(m.group(1))
            if not author:
                continue
            cites.append((author, m.group(2)))

        for author, year in cites:
            year_digits = re.sub(r"[a-z]$", "", year)
            entry = {"author": author, "year": year, "sentence_index": idx}
            found_citations.append(entry)
            matched_studies = study_by_author.get(_author_key(author), [])
            if not matched_studies:
                # Fallback: check if author and year both appear in raw record_text.
                if record_text and (author.lower() in record_text.lower() and year_digits in record_text):
                    continue
                violations.append(
                    {
                        "code": "unverified_or_fabricated_citation",
                        "author": author,
                        "year": year,
                        "sentence_index": idx,
                        "sentence": sent,
                    }
                )
                continue

            valid_years = {str(st.get("year", "")).strip() for st in matched_studies}
            if year not in valid_years and year_digits not in valid_years:
                violations.append(
                    {
                        "code": "misattributed_citation_year",
                        "author": author,
                        "cited_year": year,
                        "expected_years": sorted(valid_years),
                        "sentence_index": idx,
                        "sentence": sent,
                    }
                )
            else:
                # Check if a forbidden/wrong method is attributed to this cited study in the same sentence.
                for st in matched_studies:
                    if str(st.get("year", "")).strip() not in {year, year_digits}:
                        continue
                    forbidden_methods = st.get("forbidden_methods", [])
                    hit_wrong_method = _contains_any(sent, forbidden_methods) if forbidden_methods else None
                    if hit_wrong_method:
                        violations.append(
                            {
                                "code": "misattributed_study_method",
                                "author": author,
                                "year": year,
                                "wrong_method": hit_wrong_method,
                                "expected_method": st.get("method"),
                                "sentence_index": idx,
                                "sentence": sent,
                            }
                        )

    # 2. Verify numeric fidelity (catching fabricated numbers/figures not in sources).
    source_numbers: set[str] = set()
    source_numbers.update(_extract_canonical_numbers(record_text))
    for st in studies:
        if isinstance(st, dict):
            source_numbers.update(_extract_canonical_numbers(json.dumps(st, ensure_ascii=False)))
    for n in sources.get("allowed_numbers", []):
        source_numbers.add(str(n))
        source_numbers.add(_normalize_number_str(str(n)))
    for rf in sources.get("required_findings", []):
        if isinstance(rf, dict):
            for n in rf.get("numbers", []):
                source_numbers.add(str(n))
                source_numbers.add(_normalize_number_str(str(n)))
    source_numbers.update(_build_equivalence_numbers(sources))

    # Only run strict ungrounded-number check when source_numbers is non-empty.
    if source_numbers:
        for idx, sent in enumerate(sentences, start=1):
            for m in QUANT_TOKEN_RE.finditer(sent):
                num_raw = m.group(1)
                unit = m.group(2)
                # Only check numbers that carry a unit/percent OR decimals OR integers >= 2 digits
                # (avoiding false positives on prose enumerations like "1." or "2").
                is_significant = bool(unit) or ("." in num_raw) or (len(num_raw) >= 2)
                if not is_significant:
                    continue
                norm_num = _normalize_number_str(num_raw)
                if num_raw not in source_numbers and norm_num not in source_numbers:
                    violations.append(
                        {
                            "code": "ungrounded_numeric_value",
                            "value": f"{num_raw}{unit or ''}",
                            "sentence_index": idx,
                            "sentence": sent,
                        }
                    )

    # 3. Verify required key findings & negative results coverage.
    covered_findings: list[str] = []
    for rf in sources.get("required_findings", []):
        if not isinstance(rf, dict):
            continue
        fid = str(rf.get("id", rf.get("label", "finding")))
        must_any = rf.get("must_include_any", [])
        hit_entity = _contains_any(draft_text, must_any) if must_any else "ok"
        missing_nums: list[str] = []
        draft_nums = _extract_canonical_numbers(draft_text)
        for req_n in rf.get("numbers", []):
            req_s = str(req_n)
            if req_s not in draft_nums and _normalize_number_str(req_s) not in draft_nums:
                missing_nums.append(req_s)

        if not hit_entity or missing_nums:
            violations.append(
                {
                    "code": "omitted_key_finding",
                    "finding_id": fid,
                    "label": rf.get("label", fid),
                    "entity_matched": bool(hit_entity),
                    "missing_numbers": missing_nums,
                }
            )
        else:
            covered_findings.append(fid)

    # 4. Verify temporal-role & entity-timepoint bindings (supporting same-sentence
    #    or immediately adjacent linked sentence).
    bindings_to_check: list[dict[str, Any]] = []
    for tb in sources.get("temporal_bindings", []):
        if isinstance(tb, dict):
            bindings_to_check.append(tb)
    for rf in sources.get("required_findings", []):
        if isinstance(rf, dict) and isinstance(rf.get("timepoint"), dict):
            tp = dict(rf["timepoint"])
            tp.setdefault("id", f"{rf.get('id', 'finding')}:timepoint")
            tp.setdefault("entity_any", rf.get("must_include_any", []))
            tp.setdefault("required_time_any", tp.get("anchor_any", []))
            bindings_to_check.append(tp)

    verified_bindings: list[str] = []
    for tb in bindings_to_check:
        bid = str(tb.get("id", "temporal_binding"))
        entity_any = tb.get("entity_any", [])
        req_time_any = tb.get("required_time_any", [])
        forb_time_any = tb.get("forbidden_time_any", [])

        entity_sent_indices = [
            i for i, s in enumerate(sentences) if _contains_any(s, entity_any) is not None
        ]
        if not entity_sent_indices:
            violations.append(
                {
                    "code": "temporal_binding_entity_missing",
                    "binding_id": bid,
                    "entity_any": entity_any,
                }
            )
            continue

        bound_ok = False
        forbidden_hit: str | None = None
        forbidden_sent_idx: int | None = None

        for i in entity_sent_indices:
            # Check same sentence first, then adjacent window (i-1, i+1) for cross-sentence linkage.
            same_sent = sentences[i]
            if forb_time_any:
                fhit = _contains_any(same_sent, forb_time_any)
                if fhit:
                    forbidden_hit = fhit
                    forbidden_sent_idx = i + 1

            window_parts = [same_sent]
            if i > 0:
                window_parts.append(sentences[i - 1])
            if i + 1 < len(sentences):
                window_parts.append(sentences[i + 1])
            window_text = " ".join(window_parts)
            if req_time_any and _contains_any(window_text, req_time_any) is not None:
                # Ensure the required time is not merely a global follow-up duration
                # when a forbidden/wrong role is explicitly flagged.
                bound_ok = True

        if forbidden_hit is not None:
            violations.append(
                {
                    "code": "misattributed_temporal_anchor",
                    "binding_id": bid,
                    "forbidden_time": forbidden_hit,
                    "sentence_index": forbidden_sent_idx,
                    "sentence": sentences[forbidden_sent_idx - 1],
                }
            )
        elif req_time_any and not bound_ok:
            violations.append(
                {
                    "code": "missing_endpoint_timepoint_binding",
                    "binding_id": bid,
                    "entity_any": entity_any,
                    "required_time_any": req_time_any,
                }
            )
        else:
            verified_bindings.append(bid)

    # 5. Verify 'not reported' vs 'explicitly not performed' evidence strength.
    for nr in sources.get("not_reported_items", []):
        if not isinstance(nr, dict):
            continue
        nid = str(nr.get("id", "not_reported"))
        over_patterns = nr.get("overassertion_patterns", [])
        for idx, sent in enumerate(sentences, start=1):
            hit = _contains_any(sent, over_patterns)
            if hit:
                violations.append(
                    {
                        "code": "not_reported_overasserted_as_absent",
                        "item_id": nid,
                        "match": hit,
                        "sentence_index": idx,
                        "sentence": sent,
                    }
                )

    passed = len(violations) == 0
    report = {
        "command": "verify-attribution",
        "passed": passed,
        "strict": bool(args.strict),
        "draft": draft_path.name,
        "draft_sha256": sha256_text(draft_text),
        "citations_checked": len(found_citations),
        "findings_covered": covered_findings,
        "temporal_bindings_verified": verified_bindings,
        "error_count": len(violations),
        "warning_count": 0,
        "errors": violations,
        "warnings": [],
        "violation_count": len(violations),
        "violations": violations,
    }
    _emit_report(report, args.output)
    return 2 if (args.strict and not passed) else 0


# ---------------------------------------------------------------------------
# 3. Output Contract & Honest Partial / Missing-Data Verifier
# ---------------------------------------------------------------------------

META_LEAK_PATTERNS: list[tuple[str, re.Pattern[str]]] = [
    ("fenced_code_block", re.compile(r"```(?:json|markdown|md|text)?", re.IGNORECASE)),
    (
        "leaked_internal_table_or_eval",
        re.compile(
            r"(?:^|\n)\s*#{1,4}\s*(?:来源清单|自评表|改动表|计分表|核查记录|审稿自查|Source\s+Table|Self-?Evaluation|Audit\s+Summary)",
            re.IGNORECASE,
        ),
    ),
    (
        "leaked_runtime_metadata",
        re.compile(
            r"(?:\bcase_id\s*[:=]|Skill\s*加载成功|drafting_audit\.py|verify-attribution|check-hedging|check-contract|已通过所有确定性检查)",
            re.IGNORECASE,
        ),
    ),
    (
        "placeholder_token",
        re.compile(r"(?:\[待补\]|\[TODO\]|\bTBD\b|\bTODO\b|待补充数据)", re.IGNORECASE),
    ),
]

HONEST_GAP_DISCLOSURE_RE = re.compile(
    r"(?:未报告|未提供|缺失|缺少|冲突|不一致|存在矛盾|待核实|无法确认|尚无法确定|"
    r"\bnot\s+reported\b|\bnot\s+provided\b|\bmissing\b|\bunavailable\b|\bconflict(?:ing|s)?\b|\bdiscrepanc(?:y|ies)\b|\bcannot\s+be\s+confirmed\b)",
    re.IGNORECASE,
)

VALID_RESULT_STATUSES = {"completed", "partial", "failed", "blocked", "needs_review"}


def cmd_check_contract(args: argparse.Namespace) -> int:
    draft_path = Path(args.draft)
    draft_text = _read_text_any(draft_path)
    stripped = draft_text.strip()
    contract: dict[str, Any] = {}
    if args.contract:
        contract = json.loads(_read_text_any(Path(args.contract)))

    violations: list[dict[str, Any]] = []

    if not stripped:
        violations.append({"code": "empty_draft", "message": "Draft body is empty."})

    # 1. Plain-prose check (no JSON wrapper or leaked internal artifacts).
    require_plain_prose = contract.get("require_plain_prose", True)
    if require_plain_prose and stripped:
        if (stripped.startswith("{") and stripped.endswith("}")) or (
            stripped.startswith("[") and stripped.endswith("]")
        ):
            try:
                json.loads(stripped)
                violations.append(
                    {
                        "code": "json_wrapper_not_allowed",
                        "message": "Final discussion body must be plain editable prose, not wrapped in JSON.",
                    }
                )
            except json.JSONDecodeError:
                pass

        for leak_name, leak_re in META_LEAK_PATTERNS:
            m = leak_re.search(draft_text)
            if m:
                violations.append(
                    {
                        "code": "leaked_meta_or_placeholder",
                        "rule": leak_name,
                        "match": m.group(0).strip(),
                    }
                )

    # 2. Length bounds (non-whitespace char count & whitespace word count).
    non_ws_chars = len(compact_text(stripped))
    word_count = len(stripped.split())
    min_chars = contract.get("min_chars")
    max_chars = contract.get("max_chars")
    min_words = contract.get("min_words")
    max_words = contract.get("max_words")

    if isinstance(min_chars, int) and non_ws_chars < min_chars:
        violations.append(
            {
                "code": "below_min_chars",
                "actual_non_ws_chars": non_ws_chars,
                "min_chars": min_chars,
            }
        )
    if isinstance(max_chars, int) and non_ws_chars > max_chars:
        violations.append(
            {
                "code": "above_max_chars",
                "actual_non_ws_chars": non_ws_chars,
                "max_chars": max_chars,
            }
        )
    if isinstance(min_words, int) and word_count < min_words:
        violations.append(
            {
                "code": "below_min_words",
                "actual_words": word_count,
                "min_words": min_words,
            }
        )
    if isinstance(max_words, int) and word_count > max_words:
        violations.append(
            {
                "code": "above_max_words",
                "actual_words": word_count,
                "max_words": max_words,
            }
        )

    # 3. Honest partial / missing-data & conflict disclosure check.
    gaps = contract.get("missing_or_conflicting_inputs", [])
    has_material_gaps = isinstance(gaps, list) and len(gaps) > 0
    if has_material_gaps:
        if not HONEST_GAP_DISCLOSURE_RE.search(draft_text):
            violations.append(
                {
                    "code": "missing_honest_gap_disclosure",
                    "expected_gaps": gaps,
                    "message": "Material missing/conflicting inputs declared in contract but not disclosed in draft.",
                }
            )
        for gap in gaps:
            if isinstance(gap, dict):
                forb = gap.get("forbidden_resolutions", [])
                hit = _contains_any(draft_text, forb) if forb else None
                if hit:
                    violations.append(
                        {
                            "code": "silently_resolved_missing_or_conflicting_input",
                            "gap_id": gap.get("id", "gap"),
                            "match": hit,
                        }
                    )

    # 4. Optional structured result.json check (if a run also produces result.json).
    result_summary: dict[str, Any] | None = None
    if args.result:
        res_data = json.loads(_read_text_any(Path(args.result)))
        case_id = str(res_data.get("case_id", "")).strip()
        status = str(res_data.get("status", "")).strip()
        sources_list = res_data.get("sources")
        uncertainties = res_data.get("uncertainties")
        if not case_id:
            violations.append({"code": "result_missing_case_id"})
        if status not in VALID_RESULT_STATUSES:
            violations.append({"code": "result_invalid_status", "status": status})
        if not isinstance(sources_list, list) or len(sources_list) == 0:
            violations.append({"code": "result_missing_sources"})
        if not isinstance(uncertainties, list):
            violations.append({"code": "result_missing_uncertainties_list"})
        if has_material_gaps and status == "completed":
            violations.append(
                {
                    "code": "result_status_must_be_partial_on_missing_data",
                    "status": status,
                    "message": "Status cannot be 'completed' when material inputs are missing or conflicting.",
                }
            )
        if has_material_gaps and (not isinstance(uncertainties, list) or len(uncertainties) == 0):
            violations.append(
                {
                    "code": "result_uncertainties_empty_on_missing_data",
                    "message": "uncertainties must list missing/conflicting inputs.",
                }
            )
        result_summary = {"case_id": case_id, "status": status}

    passed = len(violations) == 0
    report = {
        "command": "check-contract",
        "passed": passed,
        "strict": bool(args.strict),
        "draft": draft_path.name,
        "draft_sha256": sha256_text(draft_text),
        "non_ws_chars": non_ws_chars,
        "word_count": word_count,
        "has_material_gaps": has_material_gaps,
        "result_checked": result_summary,
        "error_count": len(violations),
        "warning_count": 0,
        "errors": violations,
        "warnings": [],
        "violation_count": len(violations),
        "violations": violations,
    }
    _emit_report(report, args.output)
    return 2 if (args.strict and not passed) else 0


def _emit_report(report: dict[str, Any], output_path: str | None) -> None:
    payload = json.dumps(report, ensure_ascii=False, indent=2) + "\n"
    if output_path:
        out = Path(output_path)
        out.parent.mkdir(parents=True, exist_ok=True)
        out.write_text(payload, encoding="utf-8")
    sys.stdout.write(payload)


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        description="Deterministic academic discussion drafting audit tool."
    )
    sub = parser.add_subparsers(dest="command", required=True)

    p1 = sub.add_parser("check-hedging", help="Audit defensive hedging and outline-to-defect drift.")
    p1.add_argument("--draft", required=True, help="Path to drafted discussion text/markdown.")
    p1.add_argument("--sources", help="Optional JSON file with reported limitations and unverified outline items.")
    p1.add_argument("--output", help="Optional path to write JSON audit report.")
    p1.add_argument("--strict", action="store_true", help="Exit 2 when errors are found (default: exit 0).")
    p1.set_defaults(func=cmd_check_hedging)

    p2 = sub.add_parser("verify-attribution", help="Audit source coverage, citations, numbers, and temporal bindings.")
    p2.add_argument("--draft", required=True, help="Path to drafted discussion text/markdown.")
    p2.add_argument("--sources", required=True, help="JSON manifest of source records, studies, findings, and timepoints.")
    p2.add_argument("--output", help="Optional path to write JSON audit report.")
    p2.add_argument("--strict", action="store_true", help="Exit 2 when errors are found (default: exit 0).")
    p2.set_defaults(func=cmd_verify_attribution)

    p3 = sub.add_parser("check-contract", help="Audit output contract, plain prose, length, and honest partial handling.")
    p3.add_argument("--draft", required=True, help="Path to drafted discussion text/markdown.")
    p3.add_argument("--contract", help="Optional JSON file with length bounds and missing/conflicting inputs.")
    p3.add_argument("--result", help="Optional result.json to validate status/uncertainties.")
    p3.add_argument("--output", help="Optional path to write JSON audit report.")
    p3.add_argument("--strict", action="store_true", help="Exit 2 when errors are found (default: exit 0).")
    p3.set_defaults(func=cmd_check_contract)

    return parser


def main(argv: list[str] | None = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)
    return int(args.func(args))




# --- real-scenario robustness (added 2026-12-09): encoding fallback for input text -------------
# UTF-8 is tried first, so every input that decoded before decodes to the identical string.
# Only when UTF-8 fails do we fall back to the encodings common in Chinese research files.
def _read_text_any(path, encoding="utf-8"):
    import io as _io
    raw = _io.open(path, "rb").read()
    try:
        return raw.decode("utf-8")
    except UnicodeDecodeError:
        pass
    for enc in ("gb18030", "cp1252", "latin-1"):
        try:
            return raw.decode(enc)
        except UnicodeDecodeError:
            continue
    return raw.decode("utf-8", errors="replace")


def _open_any(path, encoding="utf-8"):
    import io as _io
    return _io.StringIO(_read_text_any(path))
# --- end encoding fallback -------------------------------------------------------------------

if __name__ == "__main__":
    raise SystemExit(main())
