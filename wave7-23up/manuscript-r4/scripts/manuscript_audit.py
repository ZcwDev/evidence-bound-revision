#!/usr/bin/env python3
"""Zero-dependency deterministic Manuscript Consistency & Grounding Audit CLI.

Pure Python 3.9+ standard library. Provides three subcommands:
  - inventory-evidence : Hash input evidence files (portable relative POSIX paths + SHA-256)
                         and extract verifiable numbers, tables, figures, citations, DOIs, PMIDs.
  - audit-manuscript   : Audit IMRaD completeness, cross-section numerical consistency
                         (Abstract vs Results vs Discussion vs Tables), citation/Figure/Table
                         reference integrity, claim-strength calibration, and prose hygiene.
  - verify-package     : Validate final manuscript + compact companion audit_summary.json
                         (verified SHA-256 sources[] + structured uncertainties[]) + optional result.json.
"""
from __future__ import annotations

import argparse
import csv
import hashlib
import json
import math
import re
import sys
from pathlib import Path
from typing import Any

TEXT_EXTENSIONS = {
    ".md", ".txt", ".csv", ".tsv", ".json", ".jsonl",
    ".yaml", ".yml", ".tex", ".bib", ".r", ".py",
}

SKIP_DIRS = {".git", "__pycache__", ".ipynb_checkpoints", "node_modules"}
SKIP_FILES = {".DS_Store"}

UNIT_PATTERN = (
    r"(?:%|mmol/h|mmol/L|mol/L|mg/dL|mg/L|mg/mL|mg/kg|ug/mL|μg/mL|ug/L|μg/L|"
    r"ng/mL|pg/mL|g/L|g/dL|mL/min|mL|uL|μL|kg|mg|g|cm|mm|nm|μm|um|"
    r"hours?|hrs?|h|days?|weeks?|months?|years?|min|ms|s|"
    r"°C|K|kPa|MPa|Pa|Hz|kHz|MHz|mV|V|mA|A|W|mW|kcal|kJ|J)"
)

# Signed/unsigned number with a required unit (e.g., 12.4%, -8.5%, 2.50 mmol/h)
MEASURED_VALUE_RE = re.compile(
    rf"(?<![A-Za-z0-9_.\-])([+\-−]?\d+(?:\.\d+)?)\s*({UNIT_PATTERN})(?![A-Za-z0-9_/])"
)

# Sample size expressions: n = 120, N = 48, n=12
SAMPLE_SIZE_RE = re.compile(r"(?<![A-Za-z0-9_])([nN])\s*=\s*(\d+(?:,\d{3})*)(?![A-Za-z0-9_.])")

# Effect size & statistical metrics: OR = 1.45, HR = 0.78, RR = 1.12, r = 0.64, R² = 0.81
STAT_METRIC_RE = re.compile(
    r"(?<![A-Za-z0-9_])(OR|aOR|HR|aHR|RR|IRR|SMD|MD|R2|R²|AUC|F1|ICC)\s*=\s*([+\-−]?\d+(?:\.\d+)?)"
)

# p-value expressions: p = 0.032, P < 0.001, p = 1.45, p = 0.000
P_VALUE_RE = re.compile(
    r"(?<![A-Za-z0-9_])[pP]\s*([=<>≤≥])\s*([+\-−]?\d*\.?\d+(?:[eE][+\-]?\d+)?)"
)

# DOI and PMID patterns
DOI_RE = re.compile(r"\b(10\.\d{4,9}/[-._;()/:A-Za-z0-9]+)\b")
PLACEHOLDER_DOI_RE = re.compile(
    r"(?:doi\s*[:=]\s*(?:tbd|todo|xxx|none|n/a|10\.xxxx|10\.0000|10\.1234)|"
    r"\b10\.(?:0000|1234|xxxx)/[-._;()/:A-Za-z0-9]*)",
    re.IGNORECASE,
)
PMID_RE = re.compile(r"\bPMID\s*[:#]?\s*(\d{5,10})\b", re.IGNORECASE)

# Figure and Table references
FIG_REF_RE = re.compile(r"\b(?:Figures?|Figs?\.?)\s*(\d+[A-Za-z]?)\b|图\s*(\d+[A-Za-z]?)")
TABLE_REF_RE = re.compile(r"\bTables?\s*(\d+[A-Za-z]?)\b|表\s*(\d+[A-Za-z]?)")

# Figure and Table caption / heading definitions
FIG_DEF_RE = re.compile(
    r"(?m)^\s*(?:#{1,6}\s*|\*\*|__)?(?:(?:Figure|Fig\.?)\s*(\d+[A-Za-z]?)|图\s*(\d+[A-Za-z]?))\s*(?:\*\*|__)?\s*[:：.\-—]"
)
TABLE_DEF_RE = re.compile(
    r"(?m)^\s*(?:#{1,6}\s*|\*\*|__)?(?:Table\s*(\d+[A-Za-z]?)|表\s*(\d+[A-Za-z]?))\s*(?:\*\*|__)?\s*[:：.\-—]"
)

NO_HYPOTHESIS_TEST_PATTERNS = [
    re.compile(r"no\s+hypothesis\s+test", re.IGNORECASE),
    re.compile(r"hypothesis\s+testing\s+was\s+not\s+(?:performed|conducted)", re.IGNORECASE),
    re.compile(r"no\s+p[\-\s]?values?\s+(?:were|are)\s+(?:calculated|computed|reported)", re.IGNORECASE),
    re.compile(r"未进行假设检验|不报告\s*[pP]\s*值|未做显著性检验"),
]

PLACEHOLDER_PATTERNS = [
    (re.compile(r"\b(?:TBD|TODO|FIXME|XXX)\b"), "placeholder token"),
    (re.compile(r"\[(?:INSERT|PLACEHOLDER|CITATION NEEDED|FILL IN|ADD [A-Z]+)[^\]]*\]", re.IGNORECASE), "bracketed placeholder"),
    (re.compile(r"<(?:INSERT|PLACEHOLDER|TBD)[^>]*>", re.IGNORECASE), "angle-bracket placeholder"),
    (re.compile(r"待补充"), "Chinese placeholder '待补充'"),
]

META_CHATTER_PATTERNS = [
    re.compile(r"\bas an ai\b", re.IGNORECASE),
    re.compile(r"\bhere is (?:your|the) (?:updated |revised |complete )?manuscript\b", re.IGNORECASE),
    re.compile(r"\bsure,\s*here is\b", re.IGNORECASE),
    re.compile(r"\bi have (?:written|drafted|revised) the\b", re.IGNORECASE),
    re.compile(r"\bhope this helps\b", re.IGNORECASE),
    re.compile(r"作为人工智能|以下是我为您撰写|希望这对您有帮助"),
]

OBSERVATIONAL_MARKERS = re.compile(
    r"\b(?:observational|retrospective|cross-sectional|cohort|case-control|correlational)\b|"
    r"观察性|回顾性|横断面|队列研究|病例对照",
    re.IGNORECASE,
)
RCT_MARKERS = re.compile(
    r"\b(?:randomized|randomised|RCT|random allocation|randomly assigned|double-blind)\b|"
    r"随机对照|随机分组|双盲随机",
    re.IGNORECASE,
)

CAUSAL_OVERCLAIM_PATTERNS = [
    re.compile(r"\b(?:proves?|proved|proven)\s+(?:that|a\s+causal|causation|causality)\b", re.IGNORECASE),
    re.compile(r"\b(?:demonstrates?|established|establishes)\s+(?:a\s+)?(?:causal|causation|causality)\b", re.IGNORECASE),
    re.compile(r"\bdefinitively\s+proves?\b", re.IGNORECASE),
    re.compile(r"\bdirectly\s+causes?\b|\bcaused\s+a\s+(?:significant\s+)?(?:reduction|increase|decrease|improvement)\b", re.IGNORECASE),
    re.compile(r"证明了因果|证实了因果|确立了因果|直接导致了"),
]

CAUSAL_NEGATION_RE = re.compile(
    r"\b(?:cannot|can not|could not|does not|do not|did not|not|never|unable to|insufficient to|no evidence to)\s+"
    r"(?:prove|establish|demonstrate|confirm|infer)\b|"
    r"不能证明|无法证明|并非因果|不构成因果|无法确立因果|不足以证明",
    re.IGNORECASE,
)

NULL_EQUIVALENCE_PATTERNS = [
    re.compile(r"\b(?:proves?|proved)\s+(?:no\s+difference|equivalence|that\s+there\s+is\s+no\s+effect)\b", re.IGNORECASE),
    re.compile(r"证明无差异|证实无差异|证明两者完全一致"),
]

HYPE_PATTERNS = [
    re.compile(r"\b(?:unprecedented\s+breakthrough|revolutionary\s+cure|100%\s+effective|definitively\s+proves?)\b", re.IGNORECASE),
    re.compile(r"前所未有的突破|毫无疑问地证明|彻底解决了"),
]

LIMITATION_KEYWORDS = re.compile(
    r"\b(?:limitation|limitations|caveat|generalizab|confound|bias|small\s+sample|"
    r"short-term|observation\s+window|not\s+randomized|residual\s+confounding|unmeasured)\b|"
    r"局限|限制|偏倚|混杂|样本量|观测窗口|长期稳定性|外推",
    re.IGNORECASE,
)

SECTION_ALIASES: dict[str, re.Pattern[str]] = {
    "abstract": re.compile(r"^(?:abstract|摘要)$", re.IGNORECASE),
    "introduction": re.compile(r"^(?:introduction|background|引言|背景|前言)$", re.IGNORECASE),
    "methods": re.compile(r"^(?:methods?|materials?\s+and\s+methods?|methodology|study\s+design|方法|材料与方法|研究方法)$", re.IGNORECASE),
    "results": re.compile(r"^(?:results?|findings?|结果|实验结果|主要结果)$", re.IGNORECASE),
    "discussion": re.compile(r"^(?:discussion|results?\s+and\s+discussion|讨论|结果与讨论)$", re.IGNORECASE),
    "limitations": re.compile(r"^(?:limitations?|strengths?\s+and\s+limitations?|study\s+limitations?|局限性?|研究局限)$", re.IGNORECASE),
    "conclusions": re.compile(r"^(?:conclusions?|summary|结论|总结)$", re.IGNORECASE),
    "references": re.compile(r"^(?:references?|bibliography|works\s+cited|参考文献)$", re.IGNORECASE),
    "declarations": re.compile(r"^(?:declarations?|ethics|funding|acknowledg|data\s+availability|声明|伦理|资助|数据可得性)", re.IGNORECASE),
}

# Non-citation bracketed tokens to ignore
NON_CITATION_BRACKETS = {
    "author confirmation required",
    "待作者确认",
    "doi 待核",
    "doi pending",
    "tbd",
    "todo",
    "fixme",
    "xxx",
    "insert",
    "placeholder",
    "citation needed",
    "fill in",
    "n/a",
    "na",
}


def sha256_file(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as fh:
        for chunk in iter(lambda: fh.read(65536), b""):
            h.update(chunk)
    return h.hexdigest()


def reject_nonfinite(value: str) -> None:
    raise ValueError(f"Non-standard JSON constant not allowed: {value}")


def check_no_nan(obj: Any, path: str = "root", issues: list[str] | None = None) -> list[str]:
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


def is_portable_relative_posix(p: str) -> bool:
    if not p or p.startswith("/") or "\\" in p:
        return False
    parts = p.split("/")
    if any(part in ("", ".", "..") for part in parts):
        return False
    return True


def normalize_unit(unit: str) -> str:
    u = unit.strip()
    aliases = {
        "μg/mL": "ug/mL",
        "μg/L": "ug/L",
        "μL": "uL",
        "μm": "um",
        "hr": "h",
        "hrs": "h",
        "hour": "h",
        "hours": "h",
        "day": "days",
        "week": "weeks",
        "month": "months",
        "year": "years",
    }
    return aliases.get(u, u)


def normalize_sign_and_num(raw_num: str) -> tuple[str, float]:
    s = raw_num.replace("−", "-").strip()
    sign = ""
    if s.startswith("+"):
        sign = "+"
        s = s[1:]
    elif s.startswith("-"):
        sign = "-"
        s = s[1:]
    return sign, float(s)


def strip_trailing_punct(token: str) -> str:
    return token.rstrip(".,;:)]}>\"'")


def extract_markdown_tables(text: str) -> list[dict[str, Any]]:
    tables: list[dict[str, Any]] = []
    lines = text.splitlines()
    i = 0
    while i < len(lines) - 1:
        line = lines[i].strip()
        next_line = lines[i + 1].strip()
        if "|" in line and re.match(r"^\|?[\s:\-]+\|[\s:\-|]+$", next_line):
            headers = [c.strip() for c in line.strip("|").split("|")]
            rows: list[list[str]] = []
            j = i + 2
            while j < len(lines) and "|" in lines[j] and lines[j].strip():
                rows.append([c.strip() for c in lines[j].strip().strip("|").split("|")])
                j += 1
            tables.append({"headers": headers, "row_count": len(rows), "rows": rows})
            i = j
        else:
            i += 1
    return tables


def inventory_evidence(input_dir: Path) -> dict[str, Any]:
    if not input_dir.is_dir():
        raise FileNotFoundError(f"Input directory not found: {input_dir}")

    sources: list[dict[str, Any]] = []
    numbers: list[dict[str, Any]] = []
    tables: list[dict[str, Any]] = []
    figures: set[str] = set()
    citation_keys: set[str] = set()
    dois: set[str] = set()
    pmids: set[str] = set()
    no_hypothesis_test_declared = False

    all_files = sorted(
        p for p in input_dir.rglob("*")
        if p.is_file()
        and p.name not in SKIP_FILES
        and not any(part in SKIP_DIRS or part.startswith(".") for part in p.relative_to(input_dir).parts)
    )

    for path in all_files:
        rel = path.relative_to(input_dir).as_posix()
        digest = sha256_file(path)
        size_bytes = path.stat().st_size
        ext = path.suffix.lower()
        is_text = ext in TEXT_EXTENSIONS
        entry: dict[str, Any] = {
            "path": rel,
            "sha256": digest,
            "size_bytes": size_bytes,
            "modality": "text" if is_text else "binary",
            "text_extracted": is_text,
        }
        sources.append(entry)

        if not is_text:
            continue

        text = path.read_text(encoding="utf-8", errors="replace")

        for pat in NO_HYPOTHESIS_TEST_PATTERNS:
            if pat.search(text):
                no_hypothesis_test_declared = True

        # Extract numbers with units
        for m in MEASURED_VALUE_RE.finditer(text):
            sign, val = normalize_sign_and_num(m.group(1))
            numbers.append({
                "source_file": rel,
                "raw": m.group(0),
                "sign": sign,
                "value": val,
                "unit": normalize_unit(m.group(2)),
            })

        # Sample sizes
        for m in SAMPLE_SIZE_RE.finditer(text):
            numbers.append({
                "source_file": rel,
                "raw": m.group(0),
                "sign": "",
                "value": float(m.group(2).replace(",", "")),
                "unit": "n",
            })

        # CSV / TSV tables
        if ext in (".csv", ".tsv"):
            delim = "\t" if ext == ".tsv" else ","
            try:
                rows = list(csv.reader(text.splitlines(), delimiter=delim))
                if rows:
                    tables.append({
                        "source_file": rel,
                        "headers": rows[0],
                        "row_count": max(0, len(rows) - 1),
                    })
            except Exception:
                pass
        elif ext == ".md":
            for idx, tbl in enumerate(extract_markdown_tables(text), start=1):
                tables.append({
                    "source_file": rel,
                    "table_index": idx,
                    "headers": tbl["headers"],
                    "row_count": tbl["row_count"],
                })

        # JSON citation keys
        if ext == ".json":
            try:
                parsed = json.loads(text)
                items = parsed if isinstance(parsed, list) else (
                    parsed.get("references", []) if isinstance(parsed, dict) else []
                )
                if isinstance(items, list):
                    for item in items:
                        if isinstance(item, dict):
                            for k in ("id", "key", "citation_key", "ref_id"):
                                if item.get(k):
                                    citation_keys.add(str(item[k]))
            except Exception:
                pass

        # Figures / Tables mentioned
        for m in FIG_REF_RE.finditer(text):
            lbl = m.group(1) or m.group(2)
            if lbl:
                figures.add(f"Figure {lbl}")
        for m in TABLE_REF_RE.finditer(text):
            lbl = m.group(1) or m.group(2)
            if lbl:
                figures.add(f"Table {lbl}")

        # Citation keys in text like [Ref-1]
        for key in re.findall(r"\[(Ref-[A-Za-z0-9_-]+)\]", text):
            citation_keys.add(key)

        # DOIs and PMIDs
        for m in DOI_RE.finditer(text):
            dois.add(strip_trailing_punct(m.group(1)))
        for m in PMID_RE.finditer(text):
            pmids.add(m.group(1))

    return {
        "input_dir": input_dir.name,
        "source_count": len(sources),
        "sources": sources,
        "numbers_count": len(numbers),
        "numbers": numbers[:500],
        "tables": tables,
        "figures": sorted(figures),
        "citation_keys": sorted(citation_keys),
        "dois": sorted(dois),
        "pmids": sorted(pmids),
        "no_hypothesis_test_declared": no_hypothesis_test_declared,
    }


def canonicalize_heading(raw_heading: str) -> str:
    cleaned = re.sub(r"^\s*\d+(?:\.\d+)*[\.\、\)\s]+", "", raw_heading).strip()
    cleaned = re.sub(r"\s*\([^)]*\)\s*$", "", cleaned).strip()
    for canon, pat in SECTION_ALIASES.items():
        if pat.match(cleaned):
            return canon
    return cleaned.lower()


def parse_manuscript_sections(md_text: str) -> tuple[str | None, dict[str, str], list[str]]:
    title: str | None = None
    sections: dict[str, list[str]] = {}
    heading_order: list[str] = []
    current_key = "_preamble"
    sections[current_key] = []

    for line in md_text.splitlines():
        m = re.match(r"^(#{1,6})\s+(.+?)\s*$", line)
        if m:
            level = len(m.group(1))
            heading_text = m.group(2).strip()
            if level == 1 and title is None:
                title = heading_text
                continue
            canon = canonicalize_heading(heading_text)
            current_key = canon
            if canon not in sections:
                sections[canon] = []
                heading_order.append(canon)
            else:
                sections[canon].append("")
        else:
            sections.setdefault(current_key, []).append(line)

    joined = {k: "\n".join(v).strip() for k, v in sections.items()}
    return title, joined, heading_order


def strip_markdown_links(text: str) -> str:
    return re.sub(r"\[([^\]]+)\]\([^)]+\)", r"\1", text)


def extract_section_quantities(text: str) -> dict[str, Any]:
    clean = strip_markdown_links(text)
    sample_sizes: set[int] = set()
    for m in SAMPLE_SIZE_RE.finditer(clean):
        sample_sizes.add(int(m.group(2).replace(",", "")))

    measured: list[dict[str, Any]] = []
    for m in MEASURED_VALUE_RE.finditer(clean):
        sign, val = normalize_sign_and_num(m.group(1))
        measured.append({
            "raw": m.group(0),
            "sign": sign,
            "value": val,
            "unit": normalize_unit(m.group(2)),
        })

    stats: list[dict[str, Any]] = []
    for m in STAT_METRIC_RE.finditer(clean):
        sign, val = normalize_sign_and_num(m.group(2))
        stats.append({
            "raw": m.group(0),
            "metric": m.group(1).upper().replace("²", "2"),
            "sign": sign,
            "value": val,
        })

    pvals: list[dict[str, Any]] = []
    for m in P_VALUE_RE.finditer(clean):
        op = m.group(1)
        raw_val = m.group(2).replace("−", "-")
        try:
            fval = float(raw_val)
        except ValueError:
            continue
        pvals.append({"raw": m.group(0), "op": op, "value": fval, "raw_val": raw_val})

    return {
        "sample_sizes": sample_sizes,
        "measured": measured,
        "stats": stats,
        "pvals": pvals,
    }


def extract_citations_from_body(body_text: str) -> tuple[set[str], set[int]]:
    clean = strip_markdown_links(body_text)
    key_cites: set[str] = set()
    num_cites: set[int] = set()

    for m in re.finditer(r"\[([^\[\]\n]{1,60})\]", clean):
        inner = m.group(1).strip()
        if inner.lower() in NON_CITATION_BRACKETS:
            continue
        if any(inner.lower().startswith(prefix) for prefix in ("insert", "placeholder", "fill in", "citation", "author confirmation")):
            continue
        # Numeric citations: [1], [1, 2], [1-3], [1, 3-5]
        if re.fullmatch(r"\d+(?:\s*[\-–]\s*\d+)?(?:\s*,\s*\d+(?:\s*[\-–]\s*\d+)?)*", inner):
            for part in re.split(r"\s*,\s*", inner):
                if re.search(r"[\-–]", part):
                    a_str, b_str = re.split(r"\s*[\-–]\s*", part, maxsplit=1)
                    a, b = int(a_str), int(b_str)
                    if 1 <= a <= b <= 500 and (b - a) <= 50:
                        for n in range(a, b + 1):
                            num_cites.add(n)
                else:
                    n = int(part)
                    if 1 <= n <= 500:
                        num_cites.add(n)
        # Named citation keys: [Ref-1], [Ref-A], [Smith2024], [Chen_2023]
        elif re.fullmatch(r"(?:Ref-[A-Za-z0-9_-]+|[A-Z][A-Za-z]+(?:et_al)?[-_]?\d{4}[a-z]?)", inner):
            key_cites.add(inner)

    return key_cites, num_cites


def extract_defined_references(refs_text: str) -> tuple[set[str], set[int]]:
    key_defs: set[str] = set()
    num_defs: set[int] = set()

    for line in refs_text.splitlines():
        s = line.strip()
        if not s:
            continue
        # Match leading [Ref-1], - [Ref-1], [1], 1., 1)
        m_key = re.match(r"^(?:[-*]\s*)?\[(Ref-[A-Za-z0-9_-]+|[A-Z][A-Za-z]+(?:et_al)?[-_]?\d{4}[a-z]?)\]", s)
        if m_key:
            key_defs.add(m_key.group(1))
            continue
        m_num = re.match(r"^(?:[-*]\s*)?(?:\[(\d+)\]|(\d+)[\.\)])\s+\S", s)
        if m_num:
            num = int(m_num.group(1) or m_num.group(2))
            num_defs.add(num)

    # Also catch inline [Ref-X] definitions if formatted in a single block
    for k in re.findall(r"\[(Ref-[A-Za-z0-9_-]+)\]", refs_text):
        key_defs.add(k)

    return key_defs, num_defs


def split_sentences(text: str) -> list[str]:
    return [s.strip() for s in re.split(r"(?<=[.!?。！？])\s+|\n+", text) if s.strip()]


def audit_manuscript(
    manuscript_path: Path,
    evidence: dict[str, Any] | None = None,
    mode: str = "auto",
    study_design: str = "auto",
    strict: bool = False,
) -> dict[str, Any]:
    errors: list[dict[str, str]] = []
    warnings: list[dict[str, str]] = []

    def add_error(category: str, code: str, message: str) -> None:
        errors.append({"category": category, "code": code, "message": message})

    def add_warning(category: str, code: str, message: str) -> None:
        if strict:
            errors.append({"category": category, "code": code, "message": message})
        else:
            warnings.append({"category": category, "code": code, "message": message})

    if not manuscript_path.is_file():
        add_error("io", "manuscript_not_found", f"Manuscript file not found: {manuscript_path}")
        return {
            "passed": False,
            "error_count": len(errors),
            "warning_count": 0,
            "errors": errors,
            "warnings": warnings,
        }

    md_text = manuscript_path.read_text(encoding="utf-8", errors="replace")
    if len(md_text.strip()) < 120:
        add_error("prose_hygiene", "manuscript_too_short", f"Manuscript appears too short ({len(md_text.strip())} chars).")

    title, sections, heading_order = parse_manuscript_sections(md_text)
    imrad_core = {"abstract", "introduction", "methods", "results", "discussion", "references"}
    present_core = imrad_core.intersection(sections.keys())

    effective_mode = mode
    if mode == "auto":
        effective_mode = "full" if len(present_core) >= 3 else "section"

    # 1. IMRaD Section Completeness
    if effective_mode == "full":
        if not title:
            add_error("imrad", "missing_title", "Full manuscript is missing a top-level '# Title' heading.")
        for req in ("abstract", "introduction", "methods", "results", "discussion", "references"):
            if req not in sections or not sections[req].strip():
                add_error("imrad", f"missing_{req}", f"Full IMRaD manuscript is missing required section: {req}.")
        has_limitations_section = "limitations" in sections and bool(sections["limitations"].strip())
        has_limitations_in_discussion = bool(
            sections.get("discussion") and LIMITATION_KEYWORDS.search(sections["discussion"])
        )
        if not has_limitations_section and not has_limitations_in_discussion:
            add_error(
                "imrad",
                "missing_limitations",
                "Full manuscript lacks a Limitations section or explicit limitations discussion.",
            )

    # 2. Cross-Section Numerical Consistency
    abstract_text = sections.get("abstract", "")
    results_text = sections.get("results", "")
    methods_text = sections.get("methods", "")
    discussion_text = sections.get("discussion", "") + "\n" + sections.get("conclusions", "")
    body_without_refs = "\n\n".join(
        txt for k, txt in sections.items() if k != "references" and txt.strip()
    )

    abs_q = extract_section_quantities(abstract_text)
    res_q = extract_section_quantities(results_text)
    meth_q = extract_section_quantities(methods_text)
    disc_q = extract_section_quantities(discussion_text)

    # Combine reference pool from Results + Methods (including Markdown tables inside them)
    ref_sample_sizes = res_q["sample_sizes"] | meth_q["sample_sizes"]
    ref_measured = res_q["measured"] + meth_q["measured"]
    ref_stats = res_q["stats"] + meth_q["stats"]
    ref_pvals = res_q["pvals"] + meth_q["pvals"]

    if abstract_text and (results_text or methods_text):
        # 2a. Sample-size drift between Abstract and Results/Methods
        if abs_q["sample_sizes"] and ref_sample_sizes:
            for n_val in sorted(abs_q["sample_sizes"]):
                if n_val not in ref_sample_sizes:
                    add_error(
                        "numerical_consistency",
                        "abstract_sample_size_drift",
                        f"Sample size n={n_val} in Abstract does not match Results/Methods sample sizes {sorted(ref_sample_sizes)}.",
                    )

        # 2b. Measured values (percentages & values with units): exact match, sign flip, unit drift, rounding drift
        for item in abs_q["measured"]:
            exact_match = any(
                math.isclose(item["value"], r["value"], rel_tol=1e-9, abs_tol=1e-9)
                and item["unit"] == r["unit"]
                and item["sign"] == r["sign"]
                for r in ref_measured
            )
            if exact_match:
                continue
            sign_flip = any(
                math.isclose(item["value"], r["value"], rel_tol=1e-9, abs_tol=1e-9)
                and item["unit"] == r["unit"]
                and item["sign"] != r["sign"]
                and (item["sign"] == "-" or r["sign"] == "-")
                for r in ref_measured
            )
            if sign_flip:
                add_error(
                    "numerical_consistency",
                    "cross_section_sign_flip",
                    f"Sign mismatch for '{item['raw']}' in Abstract vs Results/Methods.",
                )
                continue
            unit_drift = any(
                math.isclose(item["value"], r["value"], rel_tol=1e-9, abs_tol=1e-9)
                and item["unit"] != r["unit"]
                for r in ref_measured
            )
            if unit_drift:
                add_error(
                    "numerical_consistency",
                    "cross_section_unit_drift",
                    f"Unit mismatch for '{item['raw']}' in Abstract vs Results/Methods.",
                )
                continue
            if ref_measured:
                add_error(
                    "numerical_consistency",
                    "abstract_results_numerical_drift",
                    f"Quantitative value '{item['raw']}' in Abstract is not matched in Results/Methods/Tables (possible rounding or transcription drift).",
                )

        # 2c. Effect-size / statistical metric drift (OR, HR, RR, AUC, etc.)
        for item in abs_q["stats"]:
            exact_match = any(
                item["metric"] == r["metric"]
                and math.isclose(item["value"], r["value"], rel_tol=1e-9, abs_tol=1e-9)
                and item["sign"] == r["sign"]
                for r in ref_stats
            )
            if not exact_match and ref_stats:
                add_error(
                    "numerical_consistency",
                    "abstract_stat_metric_drift",
                    f"Statistical metric '{item['raw']}' in Abstract does not match Results/Methods.",
                )

        # 2d. p-value drift between Abstract and Results
        for pv in abs_q["pvals"]:
            exact_match = any(
                pv["op"] == r["op"] and math.isclose(pv["value"], r["value"], rel_tol=1e-9, abs_tol=1e-9)
                for r in ref_pvals
            )
            if not exact_match and ref_pvals:
                add_error(
                    "numerical_consistency",
                    "abstract_pvalue_drift",
                    f"p-value '{pv['raw']}' in Abstract does not match Results.",
                )

    # 2e. Discussion vs Results sign flips & unit drift
    if discussion_text and ref_measured:
        for item in disc_q["measured"]:
            exact_match = any(
                math.isclose(item["value"], r["value"], rel_tol=1e-9, abs_tol=1e-9)
                and item["unit"] == r["unit"]
                and item["sign"] == r["sign"]
                for r in ref_measured
            )
            if exact_match:
                continue
            sign_flip = any(
                math.isclose(item["value"], r["value"], rel_tol=1e-9, abs_tol=1e-9)
                and item["unit"] == r["unit"]
                and item["sign"] != r["sign"]
                and (item["sign"] == "-" or r["sign"] == "-")
                for r in ref_measured
            )
            if sign_flip:
                add_error(
                    "numerical_consistency",
                    "discussion_sign_flip",
                    f"Sign mismatch for '{item['raw']}' in Discussion vs Results/Methods.",
                )

    # 2f. Impossible or fabricated p-values across entire body
    body_q = extract_section_quantities(body_without_refs)
    for pv in body_q["pvals"]:
        if pv["value"] < 0 or pv["value"] > 1:
            add_error(
                "claim_calibration",
                "invalid_p_value",
                f"Impossible p-value '{pv['raw']}' (must be within [0, 1]).",
            )
        elif pv["op"] == "=" and pv["value"] == 0.0:
            add_error(
                "claim_calibration",
                "zero_exact_p_value",
                f"Invalid exact zero p-value '{pv['raw']}' (use 'p < 0.001' if appropriate).",
            )

    if evidence and evidence.get("no_hypothesis_test_declared") and body_q["pvals"]:
        add_error(
            "claim_calibration",
            "fabricated_p_value_against_evidence",
            f"Manuscript reports p-values {[p['raw'] for p in body_q['pvals']]} although input evidence states no hypothesis testing was performed.",
        )

    # 3. Citation-Key, DOI/PMID, and Figure/Table Reference Integrity
    refs_text = sections.get("references", "")
    key_cites, num_cites = extract_citations_from_body(body_without_refs)
    key_defs, num_defs = extract_defined_references(refs_text)

    if key_cites or num_cites:
        if not refs_text.strip():
            add_error(
                "reference_integrity",
                "missing_references_section",
                f"In-text citations found ({sorted(key_cites) + sorted(num_cites)}) but no References section exists.",
            )
        else:
            missing_keys = sorted(key_cites - key_defs)
            missing_nums = sorted(num_cites - num_defs)
            if missing_keys:
                add_error(
                    "reference_integrity",
                    "orphan_in_text_citation",
                    f"In-text citation keys missing from References: {missing_keys}",
                )
            if missing_nums:
                add_error(
                    "reference_integrity",
                    "orphan_in_text_citation",
                    f"In-text numeric citations missing from References: {missing_nums}",
                )

    if refs_text.strip():
        uncited_keys = sorted(key_defs - key_cites)
        uncited_nums = sorted(num_defs - num_cites)
        if uncited_keys:
            add_warning(
                "reference_integrity",
                "uncited_reference",
                f"References listed but never cited in body: {uncited_keys}",
            )
        if uncited_nums:
            add_warning(
                "reference_integrity",
                "uncited_reference",
                f"Numeric references listed but never cited in body: {uncited_nums}",
            )

    # DOI & PMID verification
    for m in PLACEHOLDER_DOI_RE.finditer(md_text):
        add_error(
            "reference_integrity",
            "fabricated_or_placeholder_doi",
            f"Placeholder or dummy DOI detected: '{m.group(0)}'.",
        )

    ms_dois = {strip_trailing_punct(m.group(1)) for m in DOI_RE.finditer(md_text)}
    ms_pmids = {m.group(1) for m in PMID_RE.finditer(md_text)}
    if evidence is not None:
        ev_dois = set(evidence.get("dois", []))
        ev_pmids = set(evidence.get("pmids", []))
        # Only flag ungrounded DOIs/PMIDs if evidence actually had text sources inventoried
        has_text_sources = any(s.get("text_extracted") for s in evidence.get("sources", []))
        if has_text_sources:
            ungrounded_dois = sorted(ms_dois - ev_dois)
            ungrounded_pmids = sorted(ms_pmids - ev_pmids)
            if ungrounded_dois:
                add_error(
                    "reference_integrity",
                    "ungrounded_doi",
                    f"DOI(s) in manuscript not found in input evidence: {ungrounded_dois}",
                )
            if ungrounded_pmids:
                add_error(
                    "reference_integrity",
                    "ungrounded_pmid",
                    f"PMID(s) in manuscript not found in input evidence: {ungrounded_pmids}",
                )

    # Figure & Table cross-references
    fig_defs = {f"Figure {m.group(1) or m.group(2)}" for m in FIG_DEF_RE.finditer(body_without_refs)}
    tbl_defs = {f"Table {m.group(1) or m.group(2)}" for m in TABLE_DEF_RE.finditer(body_without_refs)}

    # Remove definition lines before scanning prose references so captions don't self-cite
    prose_without_captions = "\n".join(
        line for line in body_without_refs.splitlines()
        if not FIG_DEF_RE.match(line) and not TABLE_DEF_RE.match(line)
    )
    fig_refs = {f"Figure {m.group(1) or m.group(2)}" for m in FIG_REF_RE.finditer(prose_without_captions)}
    tbl_refs = {f"Table {m.group(1) or m.group(2)}" for m in TABLE_REF_RE.finditer(prose_without_captions)}

    for orphan_fig in sorted(fig_refs - fig_defs):
        add_error(
            "reference_integrity",
            "orphan_figure_ref",
            f"In-text reference '{orphan_fig}' has no matching Figure caption/definition in manuscript.",
        )
    for orphan_tbl in sorted(tbl_refs - tbl_defs):
        add_error(
            "reference_integrity",
            "orphan_table_ref",
            f"In-text reference '{orphan_tbl}' has no matching Table caption/definition in manuscript.",
        )
    for unref_fig in sorted(fig_defs - fig_refs):
        add_warning(
            "reference_integrity",
            "unreferenced_figure",
            f"Defined '{unref_fig}' is never referenced in manuscript prose.",
        )
    for unref_tbl in sorted(tbl_defs - tbl_refs):
        add_warning(
            "reference_integrity",
            "unreferenced_table",
            f"Defined '{unref_tbl}' is never referenced in manuscript prose.",
        )

    # 4. Claim-Strength Calibration
    detected_design = study_design
    if study_design == "auto":
        if OBSERVATIONAL_MARKERS.search(body_without_refs) and not RCT_MARKERS.search(body_without_refs):
            detected_design = "observational"
        elif RCT_MARKERS.search(body_without_refs):
            detected_design = "experimental"
        else:
            detected_design = "unspecified"

    for sent in split_sentences(body_without_refs):
        if detected_design == "observational":
            for pat in CAUSAL_OVERCLAIM_PATTERNS:
                m = pat.search(sent)
                if m:
                    prefix_window = sent[max(0, m.start() - 48):m.end()]
                    if not CAUSAL_NEGATION_RE.search(prefix_window):
                        add_error(
                            "claim_calibration",
                            "causal_overclaim_observational",
                            f"Causal overclaim '{m.group(0)}' in observational study sentence: {sent[:120]}",
                        )
                        break
        for pat in NULL_EQUIVALENCE_PATTERNS:
            m = pat.search(sent)
            if m:
                add_error(
                    "claim_calibration",
                    "null_as_equivalence_fallacy",
                    f"Null-as-equivalence fallacy '{m.group(0)}' in sentence: {sent[:120]}",
                )
                break
        for pat in HYPE_PATTERNS:
            m = pat.search(sent)
            if m:
                add_warning(
                    "claim_calibration",
                    "uncalibrated_hype",
                    f"Overstated/hype phrasing '{m.group(0)}' in sentence: {sent[:120]}",
                )
                break

    # 5. Academic Prose Hygiene
    for pat, label in PLACEHOLDER_PATTERNS:
        for m in pat.finditer(md_text):
            add_error(
                "prose_hygiene",
                "placeholder_token",
                f"Unresolved {label} '{m.group(0)}' found in manuscript.",
            )

    for pat in META_CHATTER_PATTERNS:
        m = pat.search(md_text)
        if m:
            add_error(
                "prose_hygiene",
                "ai_meta_chatter",
                f"Ungrounded AI meta-chatter '{m.group(0)}' found in manuscript.",
            )

    return {
        "passed": len(errors) == 0,
        "mode": effective_mode,
        "study_design": detected_design,
        "title": title,
        "sections_found": heading_order,
        "error_count": len(errors),
        "warning_count": len(warnings),
        "metrics": {
            "in_text_citations": len(key_cites) + len(num_cites),
            "defined_references": len(key_defs) + len(num_defs),
            "figures_referenced": sorted(fig_refs),
            "tables_referenced": sorted(tbl_refs),
            "dois_found": sorted(ms_dois),
            "pmids_found": sorted(ms_pmids),
            "markdown_tables": len(extract_markdown_tables(body_without_refs)),
        },
        "errors": errors,
        "warnings": warnings,
    }


def verify_package(
    manuscript_path: Path,
    audit_summary_path: Path,
    result_path: Path | None = None,
    input_dir: Path | None = None,
    expected_case_id: str | None = None,
    mode: str = "auto",
    study_design: str = "auto",
    strict: bool = False,
) -> dict[str, Any]:
    issues: list[str] = []
    warnings: list[str] = []

    evidence = inventory_evidence(input_dir) if (input_dir and input_dir.is_dir()) else None
    ms_report = audit_manuscript(
        manuscript_path,
        evidence=evidence,
        mode=mode,
        study_design=study_design,
        strict=strict,
    )
    if not ms_report["passed"]:
        for err in ms_report["errors"]:
            issues.append(f"[manuscript:{err['code']}] {err['message']}")
    for warn in ms_report["warnings"]:
        warnings.append(f"[manuscript:{warn['code']}] {warn['message']}")

    # Validate audit_summary.json
    verified_sources = 0
    uncertainties_count = 0
    if not audit_summary_path.is_file():
        issues.append(f"audit_summary.json not found: {audit_summary_path}")
    else:
        try:
            summary = json.loads(
                audit_summary_path.read_text(encoding="utf-8"),
                parse_constant=reject_nonfinite,
            )
        except Exception as exc:
            issues.append(f"Invalid strict JSON in audit_summary.json: {exc}")
            summary = None

        if isinstance(summary, dict):
            check_no_nan(summary, path="audit_summary", issues=issues)

            sources = summary.get("sources")
            if not isinstance(sources, list) or len(sources) == 0:
                issues.append("audit_summary.sources must be a non-empty list.")
            else:
                for idx, src in enumerate(sources):
                    if not isinstance(src, dict):
                        issues.append(f"audit_summary.sources[{idx}] must be an object.")
                        continue
                    rel_path = src.get("path")
                    digest = src.get("sha256")
                    if not isinstance(rel_path, str) or not is_portable_relative_posix(rel_path):
                        issues.append(
                            f"audit_summary.sources[{idx}].path must be a portable relative POSIX path: {rel_path!r}"
                        )
                        continue
                    if not isinstance(digest, str) or not re.fullmatch(r"[0-9a-f]{64}", digest):
                        issues.append(
                            f"audit_summary.sources[{idx}].sha256 must be a 64-char lowercase hex SHA-256: {digest!r}"
                        )
                        continue
                    if input_dir is not None:
                        target = input_dir / rel_path
                        if not target.is_file():
                            issues.append(
                                f"audit_summary.sources[{idx}] file not found under input_dir: {rel_path}"
                            )
                            continue
                        actual_digest = sha256_file(target)
                        if actual_digest != digest:
                            issues.append(
                                f"audit_summary.sources[{idx}] SHA-256 mismatch for {rel_path}: "
                                f"expected {digest}, actual {actual_digest}"
                            )
                            continue
                    verified_sources += 1

            uncertainties = summary.get("uncertainties")
            if not isinstance(uncertainties, list):
                issues.append("audit_summary.uncertainties must be a list.")
            else:
                uncertainties_count = len(uncertainties)
                req_u_fields = ("id", "category", "description", "impact", "action_required")
                for idx, u in enumerate(uncertainties):
                    if not isinstance(u, dict):
                        issues.append(f"audit_summary.uncertainties[{idx}] must be an object.")
                        continue
                    missing = [f for f in req_u_fields if not isinstance(u.get(f), str) or not u[f].strip()]
                    if missing:
                        issues.append(f"audit_summary.uncertainties[{idx}] missing structured fields: {missing}")

            if summary.get("audit_status") not in ("passed", "passed_with_warnings"):
                issues.append(
                    f"audit_summary.audit_status must be 'passed' or 'passed_with_warnings', got {summary.get('audit_status')!r}"
                )
        elif summary is not None:
            issues.append("audit_summary.json top-level must be a JSON object.")

    # Optional result.json check (contract-agnostic: never forces foreign schema fields)
    if result_path is not None:
        if not result_path.is_file():
            issues.append(f"result.json not found: {result_path}")
        else:
            try:
                res_data = json.loads(
                    result_path.read_text(encoding="utf-8"),
                    parse_constant=reject_nonfinite,
                )
            except Exception as exc:
                issues.append(f"Invalid strict JSON in result.json: {exc}")
                res_data = None
            if isinstance(res_data, dict):
                check_no_nan(res_data, path="result", issues=issues)
                if expected_case_id and res_data.get("case_id") != expected_case_id:
                    issues.append(
                        f"result.json case_id mismatch: expected {expected_case_id!r}, got {res_data.get('case_id')!r}"
                    )
            elif res_data is not None:
                issues.append("result.json top-level must be a JSON object.")

    return {
        "passed": len(issues) == 0,
        "verified_sources": verified_sources,
        "uncertainties_count": uncertainties_count,
        "manuscript_passed": ms_report["passed"],
        "issue_count": len(issues),
        "warning_count": len(warnings),
        "issues": issues,
        "warnings": warnings,
    }


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description="Deterministic Manuscript Consistency & Grounding Audit CLI")
    sub = parser.add_subparsers(dest="command", required=True)

    p_inv = sub.add_parser("inventory-evidence", help="Hash input evidence files and extract verifiable facts.")
    p_inv.add_argument("--input-dir", type=Path, required=True, help="Directory containing input evidence files.")
    p_inv.add_argument("--output", type=Path, default=None, help="Optional JSON path to write inventory.")

    p_aud = sub.add_parser("audit-manuscript", help="Audit manuscript IMRaD, numbers, references, claims, hygiene.")
    p_aud.add_argument("--manuscript", type=Path, required=True, help="Path to manuscript Markdown file.")
    p_aud.add_argument("--evidence", type=Path, default=None, help="Optional evidence inventory JSON path.")
    p_aud.add_argument("--input-dir", type=Path, default=None, help="Optional input directory to inventory on the fly.")
    p_aud.add_argument("--mode", choices=("auto", "full", "section"), default="auto", help="IMRaD completeness mode.")
    p_aud.add_argument(
        "--study-design",
        choices=("auto", "observational", "experimental"),
        default="auto",
        help="Study design for claim-strength calibration.",
    )
    p_aud.add_argument("--strict", action="store_true", help="Treat warnings as errors.")
    p_aud.add_argument("--output", type=Path, default=None, help="Optional JSON path to write audit report.")

    p_ver = sub.add_parser("verify-package", help="Validate manuscript + audit_summary.json + optional result.json.")
    p_ver.add_argument("--manuscript", type=Path, required=True, help="Path to final manuscript Markdown file.")
    p_ver.add_argument("--audit-summary", type=Path, required=True, help="Path to companion audit_summary.json.")
    p_ver.add_argument("--result", type=Path, default=None, help="Optional path to result.json.")
    p_ver.add_argument("--input-dir", type=Path, default=None, help="Optional input directory to verify SHA-256 hashes.")
    p_ver.add_argument("--case-id", type=str, default=None, help="Optional expected case_id in result.json.")
    p_ver.add_argument("--mode", choices=("auto", "full", "section"), default="auto")
    p_ver.add_argument("--study-design", choices=("auto", "observational", "experimental"), default="auto")
    p_ver.add_argument("--strict", action="store_true")

    return parser


def main(argv: list[str] | None = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)

    if args.command == "inventory-evidence":
        report = inventory_evidence(args.input_dir)
        out_text = json.dumps(report, ensure_ascii=False, indent=2)
        if args.output:
            args.output.parent.mkdir(parents=True, exist_ok=True)
            args.output.write_text(out_text + "\n", encoding="utf-8")
        print(out_text)
        return 0

    if args.command == "audit-manuscript":
        evidence = None
        if args.evidence is not None:
            evidence = json.loads(args.evidence.read_text(encoding="utf-8"), parse_constant=reject_nonfinite)
        elif args.input_dir is not None:
            evidence = inventory_evidence(args.input_dir)
        report = audit_manuscript(
            args.manuscript,
            evidence=evidence,
            mode=args.mode,
            study_design=args.study_design,
            strict=args.strict,
        )
        out_text = json.dumps(report, ensure_ascii=False, indent=2)
        if args.output:
            args.output.parent.mkdir(parents=True, exist_ok=True)
            args.output.write_text(out_text + "\n", encoding="utf-8")
        print(out_text)
        return 0 if report["passed"] else 1

    if args.command == "verify-package":
        report = verify_package(
            manuscript_path=args.manuscript,
            audit_summary_path=args.audit_summary,
            result_path=args.result,
            input_dir=args.input_dir,
            expected_case_id=args.case_id,
            mode=args.mode,
            study_design=args.study_design,
            strict=args.strict,
        )
        print(json.dumps(report, ensure_ascii=False, indent=2))
        return 0 if report["passed"] else 1

    return 2


if __name__ == "__main__":
    sys.exit(main())
