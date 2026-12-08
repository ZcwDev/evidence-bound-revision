#!/usr/bin/env python3
"""Deterministic De-AI & Fidelity Audit CLI for scholarly passage rewriting (R4).

Pure Python 3.9+ stdlib. Contract-friendly and non-blocking by default (exit 0
with structured errors/warnings JSON; pass --strict to exit non-zero on errors).

Three verification gates:
  1. profile-source  Extract locked factual invariants (numbers, compound units
                     & exponents such as 150 mA cm^-2, stats, citations,
                     acronyms, negation/modal/status cues) and diagnose AI-style
                     markers (EN/ZH clichés, transitions, participle tail-clauses,
                     flat burstiness CV, repetitive openers, triads,
                     nominalizations). Supports .txt, .md, .json, .docx.
  2. verify-rewrite  Compare source vs rewritten text for zero invariant drift,
                     measurable de-AI-fication, and length/register bounds.
  3. verify-package  Validate native output_contract result.json and/or optional
                     companion rewrite_audit.json (supports /input/..., /app/...,
                     relative POSIX paths, plain-string or object sources[] and
                     uncertainties[], optional sha256 verification, and
                     fidelity_checklist language-drift checks).
"""
from __future__ import annotations

import argparse
import hashlib
import json
import math
import re
import sys
import xml.etree.ElementTree as ET
import zipfile
from collections import Counter
from pathlib import Path
from typing import Any

W_NS = "{http://schemas.openxmlformats.org/wordprocessingml/2006/main}"
TARGET_RE = re.compile(r"^\s*[\[\(【]?(E\d{2})[\]\)】]?\s*[:：.\-—]\s*")

# --- Curated high-precision AI cliché lexicons (EN / ZH) ---
EN_CLICHES = (
    r"\bdelve(?:s|d|ing)?\b",
    r"\btapestry\b",
    r"\bever-evolving\b",
    r"\brapidly evolving landscape\b",
    r"\bunderscore(?:s|d|ing)?\b",
    r"\bpivotal\b",
    r"\bparamount\b",
    r"\btestament to\b",
    r"\brealm of\b",
    r"\bmultifaceted\b",
    r"\btransformative insights?\b",
    r"\bholistic(?:ally)?\b",
    r"\bsynerg(?:y|ies|istic)\b",
    r"\bleverag(?:e|es|ed|ing)\b",
    r"\bfoster(?:s|ed|ing)?\b",
    r"\bembark(?:s|ed|ing)? on\b",
    r"\bgame-changer\b",
    r"\bit is worth noting(?: that)?\b",
    r"\bit is imperative to\b",
    r"\bit is crucial to\b",
    r"\bit is important to note(?: that)?\b",
    r"\bpaves? the way\b",
    r"\bsheds? light on\b",
    r"\bplays? a (?:crucial|pivotal|vital|key) role\b",
    r"\bserves? as a\b",
    r"\btwo-pronged\b",
    r"\bdual functional richness\b",
    r"\bmethodological rigor standpoint\b",
    r"\bpromises to deliver\b",
    r"\bin the grand scheme\b",
)

ZH_CLICHES = (
    r"值得注意的是",
    r"需要指出的是",
    r"需要强调的是",
    r"需要客观且审慎地指出",
    r"综上所述",
    r"简言之",
    r"总而言之",
    r"不言而喻",
    r"显而易见",
    r"毋庸置疑",
    r"充分彰显",
    r"强有力的(?:科学)?支撑",
    r"理论宝库",
    r"前瞻性与完备性",
    r"指明了(?:清晰)?方向",
    r"奠定了坚实基础",
    r"不可或缺",
    r"系统而严谨",
    r"深度融合",
    r"赋能",
    r"抓手",
    r"里程碑式",
    r"三大核心维度",
)

EN_TRANSITIONS = (
    r"(?:^|[.!?]\s+)(?:Furthermore|Moreover|Additionally|In addition|Consequently|In summary|In conclusion|Overall|Notably),",
)
ZH_TRANSITIONS = (
    r"(?:^|[。！？；\n])(?:此外|另外|综上所述|总而言之|由此可见|与此同时|换言之|不仅如此)[，,]",
)

EN_TRIADS = (
    r"\bfirstly\b.*?\bsecondly\b.*?\bthirdly\b",
    r"\bnot only\b.*?\bbut also\b",
    r"\b(?:first|firstly),.*?(?:second|secondly),.*?(?:third|thirdly),",
)
ZH_TRIADS = (
    r"其一.*?其二.*?其三",
    r"首先.*?其次.*?最后",
    r"不仅.*?而且",
    r"一方面.*?另一方面",
)

EN_PARTICIPLE_CLICHE_TAILS = (
    r",\s+(?:highlighting|underscoring|showcasing|illuminating|epitomizing|exemplifying|paving the way|thereby\s+[a-z]+ing)\b",
)
EN_PARTICIPLE_SOFT_TAILS = (
    r",\s+(?:demonstrating|revealing|reflecting|confirming|suggesting|indicating)\s+(?:that|the|a|an|its|their|how)\b",
)
ZH_PARTICIPLE_TAILS = (
    r"[，,]\s*(?:从而实现了|从而为.{0,14}提供了|进而为.{0,14}提供了|充分体现了|进一步彰显了|由此凸显了|为.{0,14}奠定了)",
)

EN_NOMINALIZATIONS = (
    r"\butilization of\b",
    r"\bimplementation of\b",
    r"\bconduct(?:s|ed|ing)? an? (?:analysis|investigation|evaluation|assessment|examination)\b",
    r"\bmake a determination\b",
    r"\bexhibit(?:s|ed|ing)? a tendency\b",
    r"\bin order to\b",
    r"\bdue to the fact that\b",
    r"\bwith respect to\b",
    r"\bin the context of\b",
    r"\banalytical architecture\b",
)
ZH_NOMINALIZATIONS = (
    r"进行了.{1,8}(?:分析|研究|评估|探讨|比对)",
    r"开展了.{1,8}(?:研究|调查|实验|探索)",
    r"实现了.{1,8}的(?:提升|优化|突破|改善)",
    r"具有.{1,8}的重要意义",
    r"呈现出.{1,8}的态势",
    r"在.{1,12}背景下",
    r"从.{1,10}视角(?:加以)?审视",
)

META_LEAK_PATTERNS = (
    r"建议改为",
    r"可改写为",
    r"修改如下",
    r"改写说明",
    r"以下为(?:修改|改写)",
    r"(?i)\bsuggested rewrite\b",
    r"(?i)\bhere is the revised\b",
    r"(?i)\brevised version\s*:",
    r"\[TBD\]",
    r"\bTODO\b",
    r"(?i)\[placeholder\]",
    r"【待补充】",
)

# --- Invariant cue patterns ---
EN_NEGATION_RE = re.compile(
    r"\b(?:no significant|did not|does not|do not|cannot|can't|could not|would not|"
    r"should not|will not|never|neither|nor|without|failed to|lacks?|absence of|"
    r"not\s+(?:only|yet|significantly|statistically|observed|evaluated|generalized|reported|supported|causal)|"
    r"no\s+(?:evidence|difference|effect|significant|causal|data|interannual))\b",
    re.IGNORECASE,
)
ZH_NEGATION_RE = re.compile(
    r"(?:未见|未能|尚未|未报告|未验证|不构成|不能|不宜|并非|并不|没有|缺乏|无显著|排除|未启动|未开展|不可推广|非因果)"
)

EN_NORMATIVE_RE = re.compile(
    r"\b(?:must|shall|required to|is required|are required|mandatory|obligated to)\b",
    re.IGNORECASE,
)
ZH_NORMATIVE_RE = re.compile(r"(?:必须|应当|方可|须先|严禁|须经|不得)")

EN_STATUS_UNCOMPLETED_RE = re.compile(
    r"\b(?:planned|will be\s+\w+ed|proposed|hypothetical|constructed example|self-report(?:ed|s)?|preliminary|not yet|to be frozen|pending)\b",
    re.IGNORECASE,
)
ZH_STATUS_UNCOMPLETED_RE = re.compile(
    r"(?:拟开展|拟设|拟招募|计划|待冻结|待验证|尚未启动|尚未招募|构造示例|自述|初步|概念方案)"
)

EN_HEDGE_RE = re.compile(
    r"\b(?:may|might|could|suggests?|consistent with|correlat\w*|associat\w*|cannot be generalized|does not imply|confound\w*|limited to)\b",
    re.IGNORECASE,
)
ZH_HEDGE_RE = re.compile(
    r"(?:可能|提示|与.{0,4}一致|相关|不构成因果|不能排除|不宜推广|局限|单中心|单坡向|仅覆盖)"
)

EN_OVERCLAIM_RE = re.compile(
    r"\b(?:proves?|proved|proven|conclusively demonstrates?|definitively shows?|establishes causation|universally)\b",
    re.IGNORECASE,
)
ZH_OVERCLAIM_RE = re.compile(r"(?:证明了|证实了|确凿表明|普遍适用|必然导致)")

EN_ABBREV_RE = re.compile(
    r"\b(?:et al|e\.g|i\.e|Fig|Eq|vs|Dr|Prof|No|St|Jan|Feb|Mar|Apr|Aug|Sep|Oct|Nov|Dec)\.",
    re.IGNORECASE,
)
ACRONYM_STOP = {
    "I", "A", "IN", "OF", "TO", "AS", "IS", "IT", "AT", "BY", "OR", "AN",
    "ON", "NO", "WE", "IF", "THE", "AND", "FOR", "NOT", "BUT",
}

# --- Scientific compound-unit & exponent tokenization ---
SUPERSCRIPT_TRANS = str.maketrans({
    "⁰": "0", "¹": "1", "²": "2", "³": "3", "⁴": "4",
    "⁵": "5", "⁶": "6", "⁷": "7", "⁸": "8", "⁹": "9",
    "⁻": "-", "⁺": "+",
})
SUPERSCRIPT_CHARS = "⁰¹²³⁴⁵⁶⁷⁸⁹⁻⁺"

SINGLE_UNIT = (
    r"(?:%|mA|μA|uA|A|mV|kV|V|mW|kW|MW|GW|W|kJ|MJ|J|"
    r"mmol|μmol|umol|mol|mM|μM|uM|M|nm|μm|um|mm|cm|km|m|"
    r"mg|kg|g|mL|ml|μL|uL|L|kHz|MHz|GHz|Hz|ms|min|hr|h|s|"
    r"°C|K|kPa|MPa|GPa|Pa|bar|atm|dB|rpm|ppm|ppb|ha|Ω|ohm|eV|keV|MeV)"
)
EXP_PART = rf"(?:\^[-+]?\d+|[⁻⁺]?[⁰¹²³⁴⁵⁶⁷⁸⁹]+)"
COMPOUND_UNIT = (
    rf"{SINGLE_UNIT}(?:{EXP_PART})?"
    rf"(?:(?:\s+{SINGLE_UNIT}{EXP_PART})|(?:\s*[·⋅*/]\s*{SINGLE_UNIT}(?:{EXP_PART})?))*"
)
SCI_NUM = (
    r"[-+]?\d+(?:,\d{3})*(?:\.\d+)?"
    r"(?:(?:[eE][-+]?\d+)|(?:\s*[×x*]\s*10(?:\^[-+]?\d+|[⁻⁺]?[⁰¹²³⁴⁵⁶⁷⁸⁹]+)))?"
)
NUM_WITH_UNIT_RE = re.compile(
    rf"(?<![A-Za-z0-9_^{SUPERSCRIPT_CHARS}])({SCI_NUM}(?:\s*{COMPOUND_UNIT})?)(?![A-Za-z0-9_])"
)


def reject_nonfinite(val: str) -> None:
    raise ValueError(f"Non-standard JSON constant: {val}")


def check_finite(obj: Any, path: str = "root", issues: list[str] | None = None) -> list[str]:
    if issues is None:
        issues = []
    if isinstance(obj, float) and not math.isfinite(obj):
        issues.append(f"Non-finite float at {path}: {obj}")
    elif isinstance(obj, dict):
        for k, v in obj.items():
            check_finite(v, f"{path}.{k}", issues)
    elif isinstance(obj, list):
        for i, v in enumerate(obj):
            check_finite(v, f"{path}[{i}]", issues)
    return issues


def sha256_file(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def detect_language(text: str) -> str:
    cjk = len(re.findall(r"[\u4e00-\u9fff]", text))
    latin = len(re.findall(r"[A-Za-z]+", text))
    non_ws = max(1, len(re.sub(r"\s+", "", text)))
    if cjk / non_ws >= 0.20 or cjk > latin:
        return "zh"
    return "en"


def _iter_runs_and_comments(parent: ET.Element):
    """Yield (kind, elem) for runs and commentRangeStart in document order inside a paragraph."""
    for child in parent:
        tag = child.tag
        if tag == f"{W_NS}commentRangeStart":
            yield ("comment_start", child)
        elif tag == f"{W_NS}r":
            yield ("run", child)
        elif tag in (f"{W_NS}hyperlink", f"{W_NS}ins", f"{W_NS}smartTag", f"{W_NS}sdt", f"{W_NS}sdtContent"):
            yield from _iter_runs_and_comments(child)


def extract_docx_targets(docx_path: Path) -> dict[str, Any]:
    """Extract ordered paragraphs (body + w:tbl tables), yellow highlights, and word/comments.xml."""
    if not docx_path.is_file():
        return {"ok": False, "error": f"FileNotFoundError: {docx_path}"}
    sha = sha256_file(docx_path)
    try:
        with zipfile.ZipFile(docx_path, "r") as zf:
            names = set(zf.namelist())
            if "word/document.xml" not in names:
                return {"ok": False, "error": "Missing word/document.xml in DOCX archive"}
            doc_root = ET.fromstring(zf.read("word/document.xml"))
            comments_map: dict[str, dict[str, str]] = {}
            if "word/comments.xml" in names:
                c_root = ET.fromstring(zf.read("word/comments.xml"))
                for c in c_root.findall(f".//{W_NS}comment"):
                    cid = c.attrib.get(f"{W_NS}id", "")
                    author = c.attrib.get(f"{W_NS}author", "")
                    ctext = "".join(t.text or "" for t in c.findall(f".//{W_NS}t"))
                    comments_map[cid] = {"id": cid, "author": author, "text": ctext}
    except Exception as exc:
        return {"ok": False, "error": f"{type(exc).__name__}: {exc}"}

    body = doc_root.find(f"{W_NS}body")
    if body is None:
        return {"ok": False, "error": "Missing w:body in word/document.xml"}

    def iter_paragraphs(parent: ET.Element):
        for child in parent:
            if child.tag == f"{W_NS}p":
                yield child, "body"
            elif child.tag == f"{W_NS}tbl":
                for p in child.findall(f".//{W_NS}p"):
                    yield p, "table"

    paragraphs, targets, readonly_context = [], [], []
    for idx, (p, container) in enumerate(iter_paragraphs(body), 1):
        full_parts: list[str] = []
        highlights: list[str] = []
        cur_hl: list[str] = []
        comment_ids: list[str] = []
        for kind, elem in _iter_runs_and_comments(p):
            if kind == "comment_start":
                cid = elem.attrib.get(f"{W_NS}id")
                if cid and cid not in comment_ids:
                    comment_ids.append(cid)
            elif kind == "run":
                cref = elem.find(f"{W_NS}commentReference")
                if cref is not None:
                    cid = cref.attrib.get(f"{W_NS}id")
                    if cid and cid not in comment_ids:
                        comment_ids.append(cid)
                rpr = elem.find(f"{W_NS}rPr")
                is_hl = False
                if rpr is not None:
                    hl_el = rpr.find(f"{W_NS}highlight")
                    if hl_el is not None and hl_el.attrib.get(f"{W_NS}val", "").lower() not in ("", "none"):
                        is_hl = True
                    else:
                        shd_el = rpr.find(f"{W_NS}shd")
                        if shd_el is not None:
                            fill = shd_el.attrib.get(f"{W_NS}fill", "").upper()
                            if fill in ("FFFF00", "FFF2CC", "FFEB9C", "FFFF99", "FDE9D9"):
                                is_hl = True
                rtext = "".join(t.text or "" for t in elem.findall(f".//{W_NS}t"))
                if rtext:
                    full_parts.append(rtext)
                    if is_hl:
                        cur_hl.append(rtext)
                    elif cur_hl:
                        highlights.append("".join(cur_hl))
                        cur_hl = []
        if cur_hl:
            highlights.append("".join(cur_hl))
        text = "".join(full_parts)
        if not text.strip():
            continue
        m = TARGET_RE.match(text)
        rec = {
            "paragraph_id": f"P{idx:03d}",
            "container": container,
            "target_id": m.group(1) if m else None,
            "text": text,
            "highlights": highlights,
            "comments": [comments_map[cid] for cid in comment_ids if cid in comments_map],
        }
        paragraphs.append(rec)
        (targets if m else readonly_context).append(rec)

    return {
        "ok": True,
        "source_file": str(docx_path),
        "sha256": sha,
        "paragraph_count": len(paragraphs),
        "target_ids": [t["target_id"] for t in targets],
        "readonly_context": readonly_context,
        "targets": targets,
    }


def load_text(path: Path, target_id: str | None = None) -> tuple[str, str]:
    """Load passage text from .txt, .md, .json, or .docx. Returns (text, sha256)."""
    if not path.is_file():
        raise FileNotFoundError(f"File not found: {path}")
    sha = sha256_file(path)
    suffix = path.suffix.lower()
    if suffix == ".docx":
        extracted = extract_docx_targets(path)
        if not extracted.get("ok"):
            raise ValueError(extracted.get("error", "DOCX extraction failed"))
        if target_id:
            for t in extracted["targets"]:
                if t["target_id"] == target_id:
                    return t["text"], sha
            raise ValueError(f"Target ID {target_id!r} not found in {path}")
        joined = "\n".join(t["text"] for t in extracted["targets"])
        if not joined.strip():
            joined = "\n".join(p["text"] for p in extracted["readonly_context"])
        return joined, sha
    raw = _read_text_any(path)
    if suffix == ".json":
        data = json.loads(raw, parse_constant=reject_nonfinite)
        if isinstance(data, dict) and "result" in data and isinstance(data["result"], list):
            if target_id:
                for item in data["result"]:
                    if isinstance(item, dict) and item.get("target_id") == target_id:
                        return str(item.get("replacement_text", "")), sha
                raise ValueError(f"Target ID {target_id!r} not found in {path}")
            return "\n".join(
                str(it.get("replacement_text", "")) for it in data["result"] if isinstance(it, dict)
            ), sha
        if isinstance(data, dict) and "text" in data:
            return str(data["text"]), sha
    return raw, sha


def split_sentences(text: str, lang: str) -> list[str]:
    clean = text.strip()
    if not clean:
        return []
    if lang == "zh":
        parts = re.split(r"[。！？；\n]+", clean)
        return [p.strip() for p in parts if p.strip()]
    protected = re.sub(r"(\d)\.(\d)", r"\1<DOT>\2", clean)
    protected = EN_ABBREV_RE.sub(lambda m: m.group(0)[:-1] + "<DOT>", protected)
    parts = re.split(r"(?:[.!?]+(?:\s+|$)|\n+)", protected)
    return [p.replace("<DOT>", ".").strip() for p in parts if p.strip()]


def sentence_length(sentence: str, lang: str) -> int:
    if lang == "zh":
        return len(re.findall(r"[\u4e00-\u9fff]|[A-Za-z0-9]+(?:\.[A-Za-z0-9]+)?", sentence))
    return len(re.findall(r"[A-Za-z0-9]+(?:[-'][A-Za-z0-9]+)*", sentence))


def _normalize_superscripts(s: str) -> str:
    """Convert Unicode superscript runs (e.g. cm⁻²) to canonical caret form (cm^-2)."""
    return re.sub(
        rf"([{SUPERSCRIPT_CHARS}]+)",
        lambda m: "^" + m.group(1).translate(SUPERSCRIPT_TRANS),
        s,
    )


def _normalize_num_token(tok: str) -> str:
    t = _normalize_superscripts(tok.strip().replace(",", ""))
    t = re.sub(r"\s*[·⋅]\s*", " ", t)
    t = re.sub(r"\s*×\s*", " × ", t)
    t = re.sub(r"\s+", " ", t)
    t = re.sub(r"\s*%", "%", t)
    return t


def _canonical_unit_for_compare(unit: str) -> str:
    u = _normalize_superscripts(unit.strip())
    u = re.sub(r"\s*[·⋅*]\s*", " ", u)
    # Normalize simple slash denominator like "/cm^2" -> " cm^-2" or "/s" -> " s^-1"
    u = re.sub(
        r"\s*/\s*([A-Za-zμ°Ω]+)(?:\^(\d+))?",
        lambda m: f" {m.group(1)}^-{m.group(2) or '1'}",
        u,
    )
    u = re.sub(r"\s+", " ", u).strip().lower()
    return u


def _split_num_and_unit(tok: str) -> tuple[str, str]:
    m = re.match(rf"^({SCI_NUM})\s*(.*)$", _normalize_num_token(tok))
    if not m:
        return tok, ""
    core = re.sub(r"\s+", "", m.group(1)).lower()
    unit = m.group(2).strip()
    return core, unit


def extract_citations(text: str) -> list[str]:
    found: list[str] = []
    for m in re.finditer(r"\[\s*(\d+(?:\s*[-–—,]\s*\d+)*)\s*\]", text):
        inner = m.group(1)
        for part in re.split(r"\s*,\s*", inner):
            rng = re.split(r"\s*[-–—]\s*", part)
            if len(rng) == 2 and rng[0].isdigit() and rng[1].isdigit():
                a, b = int(rng[0]), int(rng[1])
                if 0 < b - a <= 20:
                    for k in range(a, b + 1):
                        found.append(f"[{k}]")
                else:
                    found.append(f"[{a}-{b}]")
            elif part.strip().isdigit():
                found.append(f"[{int(part.strip())}]")
    for m in re.finditer(
        r"\(([A-Z][A-Za-z\-]+)(?:\s+et\s+al\.|\s*(?:&|and)\s*[A-Z][A-Za-z\-]+)?,\s*((?:19|20)\d{2}[a-z]?)\)",
        text,
    ):
        found.append(f"({m.group(1)}, {m.group(2)})")
    for m in re.finditer(
        r"\b([A-Z][A-Za-z\-]+)(?:\s+et\s+al\.|\s*(?:&|and)\s*[A-Z][A-Za-z\-]+)?\s*\(((?:19|20)\d{2}[a-z]?)\)",
        text,
    ):
        key = f"({m.group(1)}, {m.group(2)})"
        if key not in found:
            found.append(key)
    return sorted(set(found))


def extract_invariants(text: str, lang: str) -> dict[str, Any]:
    stat_patterns = (
        r"(?:p|P)\s*[<>=≤≥]\s*0?\.\d+(?:e[-+]?\d+)?",
        r"95%\s*CI\s*[\[\(][^\]\)]+[\]\)]",
        r"(?:r|R[²2]|κ|kappa|SES)\s*=\s*[-+]?0?\.\d+",
        r"\bn\s*=\s*\d+",
    )
    stats: list[str] = []
    for pat in stat_patterns:
        for m in re.finditer(pat, text):
            stats.append(re.sub(r"\s+", " ", m.group(0).strip()))

    # Remove bracketed citations and leading target labels before scanning general numbers
    text_clean = re.sub(r"\[\s*\d+(?:\s*[-–—,]\s*\d+)*\s*\]", " ", text)
    text_clean = TARGET_RE.sub("", text_clean)

    numbers: list[str] = []
    for m in NUM_WITH_UNIT_RE.finditer(text_clean):
        tok = _normalize_num_token(m.group(1))
        numbers.append(tok)

    citations = extract_citations(text)
    acronyms = sorted(
        {m.group(0) for m in re.finditer(r"\b[A-Z]{2,8}\b", text) if m.group(0) not in ACRONYM_STOP}
    )
    greek = sorted(set(re.findall(r"[αβγδκλμστχΔΣΩ]", text)))

    neg_re = ZH_NEGATION_RE if lang == "zh" else EN_NEGATION_RE
    norm_re = ZH_NORMATIVE_RE if lang == "zh" else EN_NORMATIVE_RE
    status_re = ZH_STATUS_UNCOMPLETED_RE if lang == "zh" else EN_STATUS_UNCOMPLETED_RE
    hedge_re = ZH_HEDGE_RE if lang == "zh" else EN_HEDGE_RE
    overclaim_re = ZH_OVERCLAIM_RE if lang == "zh" else EN_OVERCLAIM_RE

    return {
        "language": lang,
        "numbers_and_units": sorted(set(numbers)),
        "statistics": sorted(set(stats)),
        "citations": citations,
        "acronyms": acronyms,
        "greek_symbols": greek,
        "negation_cues": [m.group(0) for m in neg_re.finditer(text)],
        "normative_modals": [m.group(0) for m in norm_re.finditer(text)],
        "uncompleted_status_cues": [m.group(0) for m in status_re.finditer(text)],
        "hedging_cues": [m.group(0) for m in hedge_re.finditer(text)],
        "overclaim_cues": [m.group(0) for m in overclaim_re.finditer(text)],
    }


def diagnose_ai_style(text: str, lang: str) -> dict[str, Any]:
    cliche_pats = ZH_CLICHES if lang == "zh" else EN_CLICHES
    trans_pats = ZH_TRANSITIONS if lang == "zh" else EN_TRANSITIONS
    triad_pats = ZH_TRIADS if lang == "zh" else EN_TRIADS
    nom_pats = ZH_NOMINALIZATIONS if lang == "zh" else EN_NOMINALIZATIONS

    flags = 0 if lang == "zh" else re.IGNORECASE

    cliches = [m.group(0) for p in cliche_pats for m in re.finditer(p, text, flags)]
    transitions = [m.group(0).strip() for p in trans_pats for m in re.finditer(p, text, flags)]
    triads = [m.group(0) for p in triad_pats for m in re.finditer(p, text, flags | re.DOTALL)]
    nominalizations = [m.group(0) for p in nom_pats for m in re.finditer(p, text, flags)]
    meta_leaks = [m.group(0) for p in META_LEAK_PATTERNS for m in re.finditer(p, text)]

    if lang == "zh":
        participle_cliche_tails = [m.group(0).strip() for p in ZH_PARTICIPLE_TAILS for m in re.finditer(p, text)]
        participle_soft_tails: list[str] = []
    else:
        participle_cliche_tails = [
            m.group(0).strip() for p in EN_PARTICIPLE_CLICHE_TAILS for m in re.finditer(p, text, flags)
        ]
        participle_soft_tails = [
            m.group(0).strip() for p in EN_PARTICIPLE_SOFT_TAILS for m in re.finditer(p, text, flags)
        ]

    sentences = split_sentences(text, lang)
    lengths = [sentence_length(s, lang) for s in sentences]
    n_sent = len(lengths)
    mean_len = sum(lengths) / n_sent if n_sent else 0.0
    std_len = math.sqrt(sum((x - mean_len) ** 2 for x in lengths) / n_sent) if n_sent >= 2 else 0.0
    cv = round(std_len / mean_len, 4) if mean_len > 0 else 0.0

    openers: list[str] = []
    for s in sentences:
        s_clean = TARGET_RE.sub("", s).strip()
        if lang == "zh":
            toks = re.findall(r"[\u4e00-\u9fff]", s_clean)
            if len(toks) >= 2:
                openers.append("".join(toks[:2]))
        else:
            toks = re.findall(r"[A-Za-z]+", s_clean.lower())
            if len(toks) >= 2:
                openers.append(f"{toks[0]} {toks[1]}")
            elif toks:
                openers.append(toks[0])
    opener_counts = Counter(openers)
    repeated_openers = {k: v for k, v in opener_counts.items() if v >= 2}

    return {
        "char_count": len(text.strip()),
        "sentence_count": n_sent,
        "sentence_lengths": lengths,
        "mean_sentence_length": round(mean_len, 2),
        "burstiness_cv": cv,
        "flat_cadence": bool(n_sent >= 3 and cv < 0.25),
        "cliche_count": len(cliches),
        "cliches": cliches,
        "transition_count": len(transitions),
        "transitions": transitions,
        "triad_count": len(triads),
        "triads": triads,
        "participle_tail_count": len(participle_cliche_tails) + len(participle_soft_tails),
        "participle_cliche_tails": participle_cliche_tails,
        "participle_soft_tails": participle_soft_tails,
        "nominalization_count": len(nominalizations),
        "nominalizations": nominalizations,
        "repeated_opener_count": sum(v - 1 for v in repeated_openers.values()),
        "repeated_openers": repeated_openers,
        "meta_leak_count": len(meta_leaks),
        "meta_leaks": meta_leaks,
    }


def profile_text(text: str, source_label: str = "<inline>", sha256: str = "") -> dict[str, Any]:
    lang = detect_language(text)
    invariants = extract_invariants(text, lang)
    ai_style = diagnose_ai_style(text, lang)
    return {
        "ok": True,
        "source": source_label,
        "sha256": sha256,
        "language": lang,
        "invariants": invariants,
        "ai_style": ai_style,
    }


def verify_rewrite_texts(
    source_text: str,
    rewrite_text: str,
    *,
    min_length_ratio: float = 0.40,
    max_length_ratio: float = 1.25,
    max_cliches: int = 0,
    min_burstiness_cv: float = 0.25,
    allow_translation: bool = False,
) -> dict[str, Any]:
    src_prof = profile_text(source_text, source_label="source")
    rew_prof = profile_text(rewrite_text, source_label="rewrite")

    errors: list[str] = []
    warnings: list[str] = []

    src_inv = src_prof["invariants"]
    rew_inv = rew_prof["invariants"]
    src_ai = src_prof["ai_style"]
    rew_ai = rew_prof["ai_style"]

    # 1. Language consistency
    if not allow_translation and src_prof["language"] != rew_prof["language"]:
        errors.append(
            f"Language drift: source is '{src_prof['language']}' but rewrite is '{rew_prof['language']}'."
        )

    # 2. Meta-commentary / placeholder leak check
    if rew_ai["meta_leak_count"] > 0:
        errors.append(f"Meta-commentary or placeholder leak in rewrite: {rew_ai['meta_leaks']}")

    # 3. Numbers, compound units & exponents fidelity (catches dropped numbers, silent rounding, unit/exponent drift)
    rew_parsed = [_split_num_and_unit(rn) for rn in rew_inv["numbers_and_units"]]
    rew_cores = {c for c, _ in rew_parsed}
    rew_pairs = {(c, _canonical_unit_for_compare(u)) for c, u in rew_parsed}

    missing_nums = []
    for n in src_inv["numbers_and_units"]:
        core, unit = _split_num_and_unit(n)
        canon_u = _canonical_unit_for_compare(unit)
        if canon_u:
            if (core, canon_u) not in rew_pairs:
                missing_nums.append(n)
        elif core not in rew_cores:
            missing_nums.append(n)
    if missing_nums:
        errors.append(f"Dropped or altered numbers/units: {missing_nums}")

    # 4. Statistical expressions fidelity
    rew_stat_norm = {s.lower().replace(" ", "") for s in rew_inv["statistics"]}
    missing_stats = [
        s for s in src_inv["statistics"] if s.lower().replace(" ", "") not in rew_stat_norm
    ]
    if missing_stats:
        errors.append(f"Dropped or altered statistical values: {missing_stats}")

    # 5. Citation fidelity
    missing_cites = [c for c in src_inv["citations"] if c not in set(rew_inv["citations"])]
    extra_cites = [c for c in rew_inv["citations"] if c not in set(src_inv["citations"])]
    if missing_cites:
        errors.append(f"Dropped citations: {missing_cites}")
    if extra_cites:
        errors.append(f"Fabricated or unauthorized citations: {extra_cites}")

    # 6. Negation polarity preservation
    src_neg = len(src_inv["negation_cues"])
    rew_neg = len(rew_inv["negation_cues"])
    if src_neg > 0 and rew_neg == 0:
        errors.append(
            f"Negation polarity lost: source had {src_inv['negation_cues']}, rewrite has none."
        )
    elif src_neg >= 2 and rew_neg < math.ceil(src_neg * 0.5):
        errors.append(
            f"Partial negation loss: source had {src_neg} cues ({src_inv['negation_cues']}), rewrite has {rew_neg} ({rew_inv['negation_cues']})."
        )
    elif src_neg == 0 and rew_neg > 0:
        warnings.append(f"Rewrite introduced negation cues not seen in source: {rew_inv['negation_cues']}")

    # 7. Normative modal preservation (must/shall/必须/方可 must not weaken to will/将)
    if src_inv["normative_modals"] and not rew_inv["normative_modals"]:
        errors.append(
            f"Normative modal weakened/dropped: source had {src_inv['normative_modals']}, rewrite has none."
        )

    # 8. Uncompleted research status preservation
    if src_inv["uncompleted_status_cues"] and not rew_inv["uncompleted_status_cues"]:
        errors.append(
            f"Uncompleted/planned/hypothetical status lost: source had {src_inv['uncompleted_status_cues']}, rewrite has none."
        )

    # 9. Causal overclaim check
    if not src_inv["overclaim_cues"] and rew_inv["overclaim_cues"]:
        errors.append(f"Unsupported causal/universal overclaim introduced: {rew_inv['overclaim_cues']}")

    # 10. Measurable de-AI-fication checks
    if rew_ai["cliche_count"] > max_cliches:
        errors.append(
            f"Residual AI clichés in rewrite ({rew_ai['cliche_count']} > {max_cliches}): {rew_ai['cliches']}"
        )
    if rew_ai["participle_cliche_tails"]:
        errors.append(
            f"Residual AI participle/formulaic tail-clauses in rewrite: {rew_ai['participle_cliche_tails']}"
        )
    if rew_ai["participle_soft_tails"]:
        if src_ai["participle_soft_tails"]:
            errors.append(
                f"Residual participle tail-clauses not dismantled from source: {rew_ai['participle_soft_tails']}"
            )
        else:
            warnings.append(
                f"Participle tail-clause present in rewrite: {rew_ai['participle_soft_tails']}"
            )
    if rew_ai["triad_count"] > 0 and src_ai["triad_count"] > 0:
        errors.append(f"Residual template triads in rewrite: {rew_ai['triads']}")
    if rew_ai["nominalization_count"] > max(1, src_ai["nominalization_count"]):
        warnings.append(f"Rewrite increased nominalizations: {rew_ai['nominalizations']}")

    # Burstiness CV check
    if rew_ai["sentence_count"] >= 3 and rew_ai["burstiness_cv"] < min_burstiness_cv:
        if src_ai["flat_cadence"] and rew_ai["burstiness_cv"] <= src_ai["burstiness_cv"]:
            errors.append(
                f"Flat sentence cadence not improved: burstiness CV {rew_ai['burstiness_cv']} <= source {src_ai['burstiness_cv']} (min {min_burstiness_cv})."
            )
        else:
            warnings.append(
                f"Low sentence-length burstiness CV ({rew_ai['burstiness_cv']} < {min_burstiness_cv})."
            )

    if (
        rew_ai["repeated_opener_count"] > 0
        and rew_ai["repeated_opener_count"] >= src_ai["repeated_opener_count"]
        and src_ai["repeated_opener_count"] > 0
    ):
        warnings.append(f"Repetitive sentence openers remain: {rew_ai['repeated_openers']}")

    # 11. Length bounds
    src_len = max(1, src_ai["char_count"])
    rew_len = rew_ai["char_count"]
    length_ratio = round(rew_len / src_len, 4)
    if length_ratio < min_length_ratio:
        errors.append(f"Possible truncation: length ratio {length_ratio} < {min_length_ratio}.")
    elif length_ratio > max_length_ratio:
        errors.append(f"Verbose bloat: length ratio {length_ratio} > {max_length_ratio}.")

    return {
        "passed": len(errors) == 0,
        "errors": errors,
        "warnings": warnings,
        "metrics": {
            "length_ratio": length_ratio,
            "cliche_delta": rew_ai["cliche_count"] - src_ai["cliche_count"],
            "participle_tail_delta": rew_ai["participle_tail_count"] - src_ai["participle_tail_count"],
            "burstiness_cv_source": src_ai["burstiness_cv"],
            "burstiness_cv_rewrite": rew_ai["burstiness_cv"],
            "burstiness_cv_delta": round(rew_ai["burstiness_cv"] - src_ai["burstiness_cv"], 4),
            "repeated_opener_delta": rew_ai["repeated_opener_count"] - src_ai["repeated_opener_count"],
            "transition_delta": rew_ai["transition_count"] - src_ai["transition_count"],
            "source_invariants": src_inv,
            "rewrite_invariants": rew_inv,
        },
    }


def _is_safe_posix_path(p: str) -> bool:
    """Allow relative POSIX paths and sandbox absolute paths (/input/..., /app/...); reject backslashes & traversal."""
    if not p or "\\" in p or re.match(r"^[A-Za-z]:", p):
        return False
    parts = [seg for seg in p.split("/") if seg]
    return ".." not in parts


def _flatten_checklist_text(checklist: Any) -> str:
    """Extract human-readable text from fidelity_checklist (str, list, or dict)."""
    if isinstance(checklist, str):
        return checklist
    if isinstance(checklist, list):
        return " ".join(_flatten_checklist_text(x) for x in checklist)
    if isinstance(checklist, dict):
        # Skip technical keys like target_id/status enum tokens when checking prose language
        skip_keys = {"target_id", "id", "status", "verdict", "result"}
        parts = [
            _flatten_checklist_text(v)
            for k, v in checklist.items()
            if str(k).lower() not in skip_keys
        ]
        return " ".join(parts)
    return ""


def _validate_result_payload(
    res_data: Any,
    label: str,
    errors: list[str],
    warnings: list[str],
) -> None:
    if not isinstance(res_data, dict):
        errors.append(f"{label} top-level must be a JSON object.")
        return
    check_finite(res_data, path=label, issues=errors)
    for req in ("case_id", "result", "evidence", "status", "uncertainties"):
        if req not in res_data:
            errors.append(f"{label} missing required outer field: {req}")

    unc = res_data.get("uncertainties")
    if unc is not None and not isinstance(unc, list):
        errors.append(f"{label}.uncertainties must be a list.")

    items = res_data.get("result")
    if not isinstance(items, list):
        if "result" in res_data:
            errors.append(f"{label}.result must be a list of passage items.")
        return

    for j, item in enumerate(items):
        if not isinstance(item, dict):
            errors.append(f"{label}.result[{j}] must be an object.")
            continue
        tid = item.get("target_id") or f"idx_{j}"
        rep = str(item.get("replacement_text", ""))
        if not rep.strip():
            errors.append(f"{label}.result[{j}] ({tid}) has empty replacement_text.")
            continue
        for pat in META_LEAK_PATTERNS:
            if re.search(pat, rep):
                errors.append(f"{label}.result[{j}] ({tid}) contains meta-commentary ({pat}).")

        # Checklist language-match verification
        if "fidelity_checklist" in item and item["fidelity_checklist"] is not None:
            chk_text = _flatten_checklist_text(item["fidelity_checklist"]).strip()
            if len(re.sub(r"\s+", "", chk_text)) >= 6:
                rep_lang = detect_language(rep)
                chk_lang = detect_language(chk_text)
                if rep_lang != chk_lang:
                    errors.append(
                        f"Checklist language drift in {label}.result[{j}] ({tid}): "
                        f"replacement_text is '{rep_lang}' but fidelity_checklist is '{chk_lang}'."
                    )
        else:
            warnings.append(f"{label}.result[{j}] ({tid}) omits fidelity_checklist.")


def verify_package(
    package_dir: Path,
    audit_filename: str = "rewrite_audit.json",
    result_path: Path | None = None,
) -> dict[str, Any]:
    errors: list[str] = []
    warnings: list[str] = []

    if not package_dir.is_dir():
        return {"passed": False, "errors": [f"Package directory not found: {package_dir}"], "warnings": []}

    audit_path = package_dir / audit_filename
    res_file = result_path if result_path is not None else (package_dir / "result.json")
    has_audit = audit_path.is_file()
    has_result = res_file.is_file()

    if not has_audit and not has_result:
        return {
            "passed": False,
            "errors": [f"Neither result.json nor {audit_filename} found in {package_dir}"],
            "warnings": [],
        }

    case_id = None
    status = None
    sources_verified = 0
    uncertainty_count = 0
    checked_result_files: set[Path] = set()

    # 1. Validate native result.json if present
    if has_result:
        try:
            res_data = json.loads(_read_text_any(res_file), parse_constant=reject_nonfinite)
            _validate_result_payload(res_data, res_file.name, errors, warnings)
            checked_result_files.add(res_file.resolve())
            if isinstance(res_data, dict):
                case_id = res_data.get("case_id")
                status = res_data.get("status")
                if isinstance(res_data.get("uncertainties"), list):
                    uncertainty_count = len(res_data["uncertainties"])
        except Exception as exc:
            errors.append(f"Invalid strict JSON in {res_file.name}: {exc}")

    # 2. Validate optional companion rewrite_audit.json if present
    if has_audit:
        try:
            audit = json.loads(_read_text_any(audit_path), parse_constant=reject_nonfinite)
        except Exception as exc:
            return {"passed": False, "errors": errors + [f"Invalid strict JSON in {audit_filename}: {exc}"], "warnings": warnings}

        if not isinstance(audit, dict):
            errors.append(f"{audit_filename} top-level must be a JSON object.")
        else:
            check_finite(audit, path=audit_filename, issues=errors)
            case_id = case_id or audit.get("case_id")
            status = status or audit.get("status")

            sources = audit.get("sources")
            if sources is not None:
                if not isinstance(sources, list):
                    errors.append("sources must be a list.")
                else:
                    for i, entry in enumerate(sources):
                        if isinstance(entry, str):
                            if not _is_safe_posix_path(entry):
                                errors.append(f"sources[{i}] is not a valid POSIX path: {entry!r}")
                                continue
                            target_file = Path(entry) if entry.startswith("/") else (package_dir / entry)
                            if target_file.is_file():
                                sources_verified += 1
                            elif entry.startswith("/"):
                                warnings.append(f"External sandbox source path not present locally: {entry}")
                            else:
                                errors.append(f"sources[{i}] file does not exist: {entry}")
                            continue
                        if not isinstance(entry, dict):
                            errors.append(f"sources[{i}] must be a path string or object.")
                            continue
                        raw_path = entry.get("path") or entry.get("file") or ""
                        expected_sha = entry.get("sha256")
                        if not isinstance(raw_path, str) or not _is_safe_posix_path(raw_path):
                            errors.append(f"sources[{i}].path is not a valid POSIX path: {raw_path!r}")
                            continue
                        target_file = Path(raw_path) if raw_path.startswith("/") else (package_dir / raw_path)
                        if not target_file.is_file():
                            if raw_path.startswith("/"):
                                warnings.append(f"External sandbox source path not present locally: {raw_path}")
                            else:
                                errors.append(f"sources[{i}] file does not exist: {raw_path}")
                            continue
                        sources_verified += 1
                        if expected_sha is not None and str(expected_sha).strip():
                            actual_sha = sha256_file(target_file)
                            if str(expected_sha).strip().lower() != actual_sha:
                                errors.append(
                                    f"sources[{i}] SHA-256 mismatch for {raw_path}: "
                                    f"expected {expected_sha}, actual {actual_sha}"
                                )
                        role = str(entry.get("role", "")).lower()
                        if role in ("rewrite", "result"):
                            if target_file.suffix.lower() == ".json":
                                if target_file.resolve() not in checked_result_files:
                                    try:
                                        r_obj = json.loads(
                                            _read_text_any(target_file),
                                            parse_constant=reject_nonfinite,
                                        )
                                        _validate_result_payload(r_obj, raw_path, errors, warnings)
                                        checked_result_files.add(target_file.resolve())
                                    except Exception as exc:
                                        errors.append(f"Invalid strict JSON in {raw_path}: {exc}")
                            else:
                                content = _read_text_any(target_file)
                                for pat in META_LEAK_PATTERNS:
                                    if re.search(pat, content):
                                        errors.append(f"{raw_path} contains meta-commentary ({pat}).")

            unc = audit.get("uncertainties")
            if unc is not None:
                if not isinstance(unc, list):
                    errors.append("uncertainties must be a list (may be empty []).")
                else:
                    uncertainty_count = max(uncertainty_count, len(unc))
                    for i, item in enumerate(unc):
                        if isinstance(item, str):
                            if not item.strip():
                                warnings.append(f"uncertainties[{i}] is an empty string.")
                        elif isinstance(item, dict):
                            if not any(item.get(k) for k in ("description", "message", "detail", "reason")):
                                warnings.append(f"uncertainties[{i}] object lacks a descriptive text field.")
                        else:
                            errors.append(f"uncertainties[{i}] must be a string or object.")

    return {
        "passed": len(errors) == 0,
        "case_id": case_id,
        "status": status,
        "sources_verified": sources_verified,
        "uncertainty_count": uncertainty_count,
        "errors": errors,
        "warnings": warnings,
    }


def _emit(payload: dict[str, Any], out_path: Path | None) -> None:
    rendered = json.dumps(payload, ensure_ascii=False, indent=2)
    if out_path:
        out_path.parent.mkdir(parents=True, exist_ok=True)
        out_path.write_text(rendered + "\n", encoding="utf-8")
    print(rendered)


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description=__doc__)
    sub = parser.add_subparsers(dest="command", required=True)

    p_prof = sub.add_parser("profile-source", help="Extract invariants and diagnose AI-style markers.")
    p_prof.add_argument("--source", type=Path, required=True, help="Input .txt, .md, .json, or .docx")
    p_prof.add_argument("--target-id", type=str, default=None, help="Optional target ID (e.g. E01) for .docx/.json")
    p_prof.add_argument("--out", type=Path, default=None, help="Optional JSON output path")
    p_prof.add_argument("--strict", action="store_true", help="Exit non-zero on errors.")

    p_ver = sub.add_parser("verify-rewrite", help="Verify invariant fidelity and de-AI-fication.")
    p_ver.add_argument("--source", type=Path, required=True)
    p_ver.add_argument("--rewrite", type=Path, required=True)
    p_ver.add_argument("--target-id", type=str, default=None)
    p_ver.add_argument("--min-length-ratio", type=float, default=0.40)
    p_ver.add_argument("--max-length-ratio", type=float, default=1.25)
    p_ver.add_argument("--max-cliches", type=int, default=0)
    p_ver.add_argument("--min-burstiness-cv", type=float, default=0.25)
    p_ver.add_argument("--allow-translation", action="store_true")
    p_ver.add_argument("--out", type=Path, default=None)
    p_ver.add_argument("--strict", action="store_true", help="Exit non-zero when verification errors occur.")

    p_pkg = sub.add_parser("verify-package", help="Validate native result.json and/or companion rewrite_audit.json.")
    p_pkg.add_argument("--package-dir", type=Path, required=True)
    p_pkg.add_argument("--result", type=Path, default=None, help="Optional explicit path to result.json")
    p_pkg.add_argument("--audit-file", type=str, default="rewrite_audit.json")
    p_pkg.add_argument("--out", type=Path, default=None)
    p_pkg.add_argument("--strict", action="store_true", help="Exit non-zero when verification errors occur.")

    return parser


def main(argv: list[str] | None = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)

    if args.command == "profile-source":
        if args.source.suffix.lower() == ".docx" and not args.target_id:
            extracted = extract_docx_targets(args.source)
            if not extracted.get("ok"):
                _emit(extracted, args.out)
                return 1 if args.strict else 0
            text, sha = load_text(args.source)
            rep = profile_text(text, source_label=str(args.source), sha256=sha)
            rep["docx_structure"] = {
                "paragraph_count": extracted["paragraph_count"],
                "target_ids": extracted["target_ids"],
                "targets": extracted["targets"],
                "readonly_context_count": len(extracted["readonly_context"]),
            }
            _emit(rep, args.out)
            return 0
        try:
            text, sha = load_text(args.source, target_id=args.target_id)
        except Exception as exc:
            _emit({"ok": False, "error": f"{type(exc).__name__}: {exc}"}, args.out)
            return 1 if args.strict else 0
        rep = profile_text(text, source_label=str(args.source), sha256=sha)
        _emit(rep, args.out)
        return 0

    if args.command == "verify-rewrite":
        try:
            src_text, _ = load_text(args.source, target_id=args.target_id)
            rew_text, _ = load_text(args.rewrite, target_id=args.target_id)
        except Exception as exc:
            _emit({"passed": False, "errors": [f"{type(exc).__name__}: {exc}"], "warnings": []}, args.out)
            return 1 if args.strict else 0
        rep = verify_rewrite_texts(
            src_text,
            rew_text,
            min_length_ratio=args.min_length_ratio,
            max_length_ratio=args.max_length_ratio,
            max_cliches=args.max_cliches,
            min_burstiness_cv=args.min_burstiness_cv,
            allow_translation=args.allow_translation,
        )
        _emit(rep, args.out)
        if args.strict and not rep["passed"]:
            return 1
        return 0

    if args.command == "verify-package":
        rep = verify_package(args.package_dir, audit_filename=args.audit_file, result_path=args.result)
        _emit(rep, args.out)
        if args.strict and not rep["passed"]:
            return 1
        return 0

    return 2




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
    sys.exit(main())
