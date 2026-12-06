#!/usr/bin/env python3
"""Deterministic De-AI & Fidelity Audit CLI for scholarly passage rewriting.

Pure Python 3.9+ stdlib. Provides three verification gates:
  1. profile-source  Extract locked factual invariants (numbers, units, stats,
                     citations, acronyms, negation/modal/status cues) and
                     diagnose AI-style markers (EN/ZH clichés, transitions,
                     flat burstiness CV, repetitive openers, triads,
                     inflated nominalizations). Supports .txt, .md, .json, .docx.
  2. verify-rewrite  Compare source vs rewritten text for zero invariant drift,
                     measurable de-AI-fication, and length/register bounds.
  3. verify-package  Validate clean rewritten output + compact companion
                     rewrite_audit.json (portable relative POSIX sources[] with
                     verified SHA-256 digests and structured uncertainties[]).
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
TARGET_RE = re.compile(r"^\s*(E\d{2})\s*[:：]")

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

EN_ABBREV_RE = re.compile(r"\b(?:et al|e\.g|i\.e|Fig|Eq|vs|Dr|Prof|No|St|Jan|Feb|Mar|Apr|Aug|Sep|Oct|Nov|Dec)\.", re.IGNORECASE)
ACRONYM_STOP = {"I", "A", "IN", "OF", "TO", "AS", "IS", "IT", "AT", "BY", "OR", "AN", "ON", "NO", "WE", "IF", "THE", "AND", "FOR", "NOT", "BUT"}
UNIT_LIST = r"(?:%|mm|cm|m|km|mg|g|kg|ml|mL|L|Hz|kHz|MHz|kW|MW|ms|s|min|h|°C|K|Pa|kPa|MPa)"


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


def extract_docx_targets(docx_path: Path) -> dict[str, Any]:
    """Extract ordered paragraphs (body + tables), yellow highlights, and comments from .docx."""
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
                yield child
            elif child.tag == f"{W_NS}tbl":
                for p in child.findall(f".//{W_NS}p"):
                    yield p

    paragraphs, targets, readonly_context = [], [], []
    for idx, p in enumerate(iter_paragraphs(body), 1):
        full_parts: list[str] = []
        highlights: list[str] = []
        cur_hl: list[str] = []
        comment_ids: list[str] = []
        for elem in p:
            tag = elem.tag
            if tag == f"{W_NS}commentRangeStart":
                cid = elem.attrib.get(f"{W_NS}id")
                if cid and cid not in comment_ids:
                    comment_ids.append(cid)
            elif tag == f"{W_NS}r":
                cref = elem.find(f"{W_NS}commentReference")
                if cref is not None:
                    cid = cref.attrib.get(f"{W_NS}id")
                    if cid and cid not in comment_ids:
                        comment_ids.append(cid)
                rpr = elem.find(f"{W_NS}rPr")
                hl_el = rpr.find(f"{W_NS}highlight") if rpr is not None else None
                is_hl = hl_el is not None and hl_el.attrib.get(f"{W_NS}val", "").lower() not in ("", "none")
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
    raw = path.read_text(encoding="utf-8")
    if suffix == ".json":
        data = json.loads(raw, parse_constant=reject_nonfinite)
        if isinstance(data, dict) and "result" in data and isinstance(data["result"], list):
            if target_id:
                for item in data["result"]:
                    if isinstance(item, dict) and item.get("target_id") == target_id:
                        return str(item.get("replacement_text", "")), sha
                raise ValueError(f"Target ID {target_id!r} not found in {path}")
            return "\n".join(str(it.get("replacement_text", "")) for it in data["result"] if isinstance(it, dict)), sha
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
    # Protect decimals and abbreviations in English
    protected = re.sub(r"(\d)\.(\d)", r"\1<DOT>\2", clean)
    protected = EN_ABBREV_RE.sub(lambda m: m.group(0)[:-1] + "<DOT>", protected)
    parts = re.split(r"(?:[.!?]+(?:\s+|$)|\n+)", protected)
    return [p.replace("<DOT>", ".").strip() for p in parts if p.strip()]


def sentence_length(sentence: str, lang: str) -> int:
    if lang == "zh":
        return len(re.findall(r"[\u4e00-\u9fff]|[A-Za-z0-9]+(?:\.[A-Za-z0-9]+)?", sentence))
    return len(re.findall(r"[A-Za-z0-9]+(?:[-'][A-Za-z0-9]+)*", sentence))


def _normalize_num_token(tok: str) -> str:
    t = tok.strip().replace(",", "")
    t = re.sub(r"\s+", " ", t)
    t = re.sub(r"\s*%", "%", t)
    return t


def extract_citations(text: str) -> list[str]:
    found: list[str] = []
    # Bracketed numeric citations: [1], [1, 2], [1-3]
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
    # Author-year parenthetical: (Smith et al., 2021) or (Smith & Lee, 2020)
    for m in re.finditer(
        r"\(([A-Z][A-Za-z\-]+)(?:\s+et\s+al\.|\s*(?:&|and)\s*[A-Z][A-Za-z\-]+)?,\s*((?:19|20)\d{2}[a-z]?)\)",
        text,
    ):
        found.append(f"({m.group(1)}, {m.group(2)})")
    # Inline Author et al. (2021)
    for m in re.finditer(
        r"\b([A-Z][A-Za-z\-]+)(?:\s+et\s+al\.|\s*(?:&|and)\s*[A-Z][A-Za-z\-]+)?\s*\(((?:19|20)\d{2}[a-z]?)\)",
        text,
    ):
        key = f"({m.group(1)}, {m.group(2)})"
        if key not in found:
            found.append(key)
    return sorted(set(found))


def extract_invariants(text: str, lang: str) -> dict[str, Any]:
    # Statistical expressions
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

    # Remove bracketed citations before scanning general numbers so [1] isn't double-counted
    text_no_bracket_cites = re.sub(r"\[\s*\d+(?:\s*[-–—,]\s*\d+)*\s*\]", " ", text)
    # Remove leading target label like E01:
    text_no_bracket_cites = TARGET_RE.sub("", text_no_bracket_cites)

    num_re = re.compile(
        rf"(?<![A-Za-z0-9_])([-+]?\d+(?:,\d{{3}})*(?:\.\d+)?(?:\s*{UNIT_LIST})?)(?![A-Za-z0-9_])"
    )
    numbers: list[str] = []
    for m in num_re.finditer(text_no_bracket_cites):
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

    sentences = split_sentences(text, lang)
    lengths = [sentence_length(s, lang) for s in sentences]
    n_sent = len(lengths)
    mean_len = sum(lengths) / n_sent if n_sent else 0.0
    std_len = math.sqrt(sum((x - mean_len) ** 2 for x in lengths) / n_sent) if n_sent >= 2 else 0.0
    cv = round(std_len / mean_len, 4) if mean_len > 0 else 0.0

    # Repetitive sentence openers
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
        "source": source_label,
        "sha256": sha256,
        "language": lang,
        "invariants": invariants,
        "ai_style": ai_style,
    }


def _numeric_core(tok: str) -> str:
    m = re.match(r"([-+]?\d+(?:\.\d+)?)", tok)
    return m.group(1) if m else tok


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

    # 3. Numbers & units fidelity (catches dropped numbers & silent rounding)
    rew_nums = set(rew_inv["numbers_and_units"])
    rew_cores = {_numeric_core(n) for n in rew_nums}
    missing_nums = []
    for n in src_inv["numbers_and_units"]:
        if n in rew_nums:
            continue
        # Allow unit-spacing normalization, but exact numeric digits must remain
        core = _numeric_core(n)
        unit = n[len(core):].strip().lower()
        if unit:
            if not any(_numeric_core(rn) == core and rn[len(_numeric_core(rn)):].strip().lower() == unit for rn in rew_nums):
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

    if rew_ai["repeated_opener_count"] > 0 and rew_ai["repeated_opener_count"] >= src_ai["repeated_opener_count"] and src_ai["repeated_opener_count"] > 0:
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
            "burstiness_cv_source": src_ai["burstiness_cv"],
            "burstiness_cv_rewrite": rew_ai["burstiness_cv"],
            "burstiness_cv_delta": round(rew_ai["burstiness_cv"] - src_ai["burstiness_cv"], 4),
            "repeated_opener_delta": rew_ai["repeated_opener_count"] - src_ai["repeated_opener_count"],
            "transition_delta": rew_ai["transition_count"] - src_ai["transition_count"],
            "source_invariants": src_inv,
            "rewrite_invariants": rew_inv,
        },
    }


def _is_portable_posix_relpath(p: str) -> bool:
    if not p or "\\" in p or p.startswith("/") or re.match(r"^[A-Za-z]:", p):
        return False
    parts = p.split("/")
    return ".." not in parts and "." not in parts


def verify_package(package_dir: Path, audit_filename: str = "rewrite_audit.json") -> dict[str, Any]:
    errors: list[str] = []
    warnings: list[str] = []

    if not package_dir.is_dir():
        return {"passed": False, "errors": [f"Package directory not found: {package_dir}"], "warnings": []}

    audit_path = package_dir / audit_filename
    if not audit_path.is_file():
        return {"passed": False, "errors": [f"Missing companion audit file: {audit_path}"], "warnings": []}

    try:
        audit = json.loads(audit_path.read_text(encoding="utf-8"), parse_constant=reject_nonfinite)
    except Exception as exc:
        return {"passed": False, "errors": [f"Invalid strict JSON in {audit_filename}: {exc}"], "warnings": []}

    if not isinstance(audit, dict):
        return {"passed": False, "errors": [f"{audit_filename} top-level must be a JSON object."], "warnings": []}

    check_finite(audit, path=audit_filename, issues=errors)

    for key in ("schema_version", "case_id", "status", "sources", "audit_summary", "uncertainties"):
        if key not in audit:
            errors.append(f"Missing required field in {audit_filename}: {key}")

    # Validate portable relative POSIX sources[] and SHA-256 digests
    sources = audit.get("sources")
    if not isinstance(sources, list) or not sources:
        errors.append("sources[] must be a non-empty list of source/output file entries.")
    else:
        for i, entry in enumerate(sources):
            if not isinstance(entry, dict):
                errors.append(f"sources[{i}] must be an object.")
                continue
            rel = entry.get("path", "")
            expected_sha = entry.get("sha256", "")
            if not isinstance(rel, str) or not _is_portable_posix_relpath(rel):
                errors.append(f"sources[{i}].path is not a portable relative POSIX path: {rel!r}")
                continue
            target_file = package_dir / rel
            if not target_file.is_file():
                errors.append(f"sources[{i}] file does not exist: {rel}")
                continue
            actual_sha = sha256_file(target_file)
            if not isinstance(expected_sha, str) or expected_sha.lower() != actual_sha:
                errors.append(
                    f"sources[{i}] SHA-256 mismatch for {rel}: expected {expected_sha}, actual {actual_sha}"
                )
            # If this entry is a rewritten text or result.json, check for meta-commentary leaks
            role = entry.get("role", "")
            if role in ("rewrite", "result"):
                content = target_file.read_text(encoding="utf-8")
                if target_file.suffix.lower() == ".json":
                    try:
                        res_data = json.loads(content, parse_constant=reject_nonfinite)
                    except Exception as exc:
                        errors.append(f"Invalid strict JSON in {rel}: {exc}")
                        continue
                    check_finite(res_data, path=rel, issues=errors)
                    for req in ("case_id", "result", "evidence", "status", "uncertainties"):
                        if req not in res_data:
                            errors.append(f"{rel} missing required outer field: {req}")
                    for j, item in enumerate(res_data.get("result", []) if isinstance(res_data.get("result"), list) else []):
                        rep = str(item.get("replacement_text", "")) if isinstance(item, dict) else ""
                        for pat in META_LEAK_PATTERNS:
                            if re.search(pat, rep):
                                errors.append(f"{rel} result[{j}] contains meta-commentary ({pat}).")
                else:
                    for pat in META_LEAK_PATTERNS:
                        if re.search(pat, content):
                            errors.append(f"{rel} contains meta-commentary ({pat}).")

    # Validate uncertainties[] structure
    unc = audit.get("uncertainties")
    if not isinstance(unc, list):
        errors.append("uncertainties must be a list (may be empty []).")
    else:
        for i, item in enumerate(unc):
            if not isinstance(item, dict):
                errors.append(f"uncertainties[{i}] must be a structured object.")
                continue
            for req in ("id", "severity", "location", "description", "action"):
                if not item.get(req):
                    errors.append(f"uncertainties[{i}] missing non-empty field: {req}")

    return {
        "passed": len(errors) == 0,
        "case_id": audit.get("case_id"),
        "status": audit.get("status"),
        "sources_verified": len(sources) if isinstance(sources, list) else 0,
        "uncertainty_count": len(unc) if isinstance(unc, list) else 0,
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

    p_pkg = sub.add_parser("verify-package", help="Validate rewritten deliverables + companion rewrite_audit.json.")
    p_pkg.add_argument("--package-dir", type=Path, required=True)
    p_pkg.add_argument("--audit-file", type=str, default="rewrite_audit.json")
    p_pkg.add_argument("--out", type=Path, default=None)

    return parser


def main(argv: list[str] | None = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)

    if args.command == "profile-source":
        if args.source.suffix.lower() == ".docx" and not args.target_id:
            extracted = extract_docx_targets(args.source)
            if not extracted.get("ok"):
                _emit(extracted, args.out)
                return 1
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
        text, sha = load_text(args.source, target_id=args.target_id)
        rep = profile_text(text, source_label=str(args.source), sha256=sha)
        _emit(rep, args.out)
        return 0

    if args.command == "verify-rewrite":
        src_text, _ = load_text(args.source, target_id=args.target_id)
        rew_text, _ = load_text(args.rewrite, target_id=args.target_id)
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
        return 0 if rep["passed"] else 1

    if args.command == "verify-package":
        rep = verify_package(args.package_dir, audit_filename=args.audit_file)
        _emit(rep, args.out)
        return 0 if rep["passed"] else 1

    return 2


if __name__ == "__main__":
    sys.exit(main())
