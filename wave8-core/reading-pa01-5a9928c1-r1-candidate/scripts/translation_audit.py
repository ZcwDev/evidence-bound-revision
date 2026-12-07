#!/usr/bin/env python3
"""Deterministic segmentation and fidelity auditor for scientific literature translation.

Pure Python 3.9+ stdlib CLI supporting:
  - `segment`: Semantic paragraph segmentation & cross-line de-hyphenation.
  - `audit`: Non-blocking-by-default (exit 0; --strict exits 1 on hard errors)
    translation fidelity audit honoring native output_contract shapes.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import os
import re
import sys
from pathlib import Path
from typing import Any, Dict, List, Optional, Sequence, Set, Tuple

# ---------------------------------------------------------------------------
# Normalization & Token Extraction Helpers
# ---------------------------------------------------------------------------

_FULLWIDTH_TRANS = str.maketrans({
    "０": "0", "１": "1", "２": "2", "３": "3", "４": "4",
    "５": "5", "６": "6", "７": "7", "８": "8", "９": "9",
    "％": "%", "－": "-", "−": "-", "–": "-", "—": "-",
    "＋": "+", "．": ".", "，": ",", "（": "(", "）": ")",
    "µ": "μ", "℃": "°C",
})

_CJK_RE = re.compile(r"[\u4e00-\u9fff]")
_LATIN_WORD_RE = re.compile(r"[A-Za-z]{2,}")

# Quantitative / scientific numbers
_SCI_NOTATION_RE = re.compile(
    r"(?<![A-Za-z0-9_])([+-]?\d+(?:\.\d+)?)\s*(?:[eE]([+-]?\d+)|[×xX\*]\s*10\^?\{?([+-]?\d+)\}?)"
)
_PVAL_RE = re.compile(
    r"(?<![A-Za-z])([pP])\s*([<>=≤≥])\s*(0?\.\d+(?:[eE][+-]?\d+)?|\d+(?:\.\d+)?\s*[×xX]\s*10\^?\{?[+-]?\d+\}?)"
)
_NUMBER_RE = re.compile(
    r"(?<![A-Za-z0-9_])([+-]?(?:\d{1,3}(?:,\d{3})+|\d+)(?:\.\d+)?)(%)?(?![A-Za-z0-9_])"
)

# Critical SI / scientific units that must not be silently dropped or mutated
_CRITICAL_UNITS: Tuple[Tuple[str, Tuple[str, ...]], ...] = (
    ("mg/kg", ("mg/kg", "mg·kg-1", "mg kg-1")),
    ("mg/mL", ("mg/ml", "mg·ml-1", "mg ml-1")),
    ("μg/mL", ("μg/ml", "ug/ml", "μg·ml-1")),
    ("ng/mL", ("ng/ml", "ng·ml-1")),
    ("mol/L", ("mol/l", "mol·l-1", "m")),
    ("kJ/mol", ("kj/mol", "kj·mol-1")),
    ("kcal/mol", ("kcal/mol", "kcal·mol-1")),
    ("J/mol", ("j/mol", "j·mol-1")),
    ("μM", ("μm", "um")),
    ("mM", ("mm",)),
    ("nM", ("nm",)),
    ("pM", ("pm",)),
    ("kDa", ("kda",)),
    ("mL", ("ml",)),
    ("μL", ("μl", "ul")),
    ("GHz", ("ghz",)),
    ("MHz", ("mhz",)),
    ("kHz", ("khz",)),
    ("GPa", ("gpa",)),
    ("MPa", ("mpa",)),
    ("kPa", ("kpa",)),
    ("GeV", ("gev",)),
    ("MeV", ("mev",)),
    ("keV", ("kev",)),
    ("°C", ("°c", "摄氏度")),
    ("°F", ("°f", "华氏度")),
    ("nm", ("nm", "纳米")),
    ("μm", ("μm", "um", "微米")),
    ("mm", ("mm", "毫米")),
    ("cm", ("cm", "厘米")),
    ("km", ("km", "千米", "公里")),
    ("mg", ("mg", "毫克")),
    ("kg", ("kg", "千克", "公斤")),
    ("ppm", ("ppm",)),
    ("ppb", ("ppb",)),
    ("rpm", ("rpm", "转/分")),
)

_UNIT_WITH_NUM_RE = re.compile(
    r"(?<!\w)\d+(?:\.\d+)?\s*(mg/kg|mg/mL|μg/mL|ng/mL|mol/L|kJ/mol|kcal/mol|J/mol|"
    r"μM|mM|nM|pM|kDa|mL|μL|GHz|MHz|kHz|GPa|MPa|kPa|GeV|MeV|keV|°C|°F|"
    r"nm|μm|mm|cm|km|mg|kg|ppm|ppb|rpm)(?![A-Za-z])"
)

# Citations and cross-references
_BRACKET_CITE_RE = re.compile(r"\[(\d+(?:\s*[-–—,]\s*\d+)*)\]")
_AUTHOR_YEAR_RE = re.compile(
    r"\(([A-Z][A-Za-z'\-]+(?:\s+et\s+al\.|\s*(?:&|and)\s*[A-Z][A-Za-z'\-]+)?),\s*((?:19|20)\d{2}[a-z]?)\)"
)
_FIG_REF_RE = re.compile(r"\bFig(?:ure|s)?\.?\s*(\d+[A-Za-z]?)\b", re.IGNORECASE)
_TAB_REF_RE = re.compile(r"\bTable\s*(\d+[A-Za-z]?)\b", re.IGNORECASE)
_EQ_REF_RE = re.compile(r"\bEq(?:uation|s)?\.?\s*\(?(\d+[A-Za-z]?)\)?", re.IGNORECASE)

# LaTeX math
_LATEX_BLOCK_RE = re.compile(
    r"(\$\$[\s\S]+?\$\$|\\\[[\s\S]+?\\\]|\\\([\s\S]+?\\\)|(?<!\$)\$(?!\$)[^$\n]+?(?<!\$)\$(?!\$))"
)
_LATEX_MACRO_RE = re.compile(r"\\([A-Za-z]+)")

_GREEK_UNICODE_EQUIV: Dict[str, str] = {
    "alpha": "α", "beta": "β", "gamma": "γ", "delta": "δ", "epsilon": "ε",
    "varepsilon": "ε", "zeta": "ζ", "eta": "η", "theta": "θ", "lambda": "λ",
    "mu": "μ", "nu": "ν", "xi": "ξ", "pi": "π", "rho": "ρ", "sigma": "σ",
    "tau": "τ", "phi": "φ", "chi": "χ", "psi": "ψ", "omega": "ω",
    "Delta": "Δ", "Gamma": "Γ", "Lambda": "Λ", "Sigma": "Σ", "Omega": "Ω",
    "pm": "±", "times": "×", "leq": "≤", "le": "≤", "geq": "≥", "ge": "≥",
    "neq": "≠", "approx": "≈", "infty": "∞", "cdot": "·", "rightarrow": "→",
}

# Negation & Hedging patterns
_EN_EXPLICIT_NEG_RE = re.compile(
    r"\b(?:"
    r"no\s+significant(?:\s+\w+)?|"
    r"not\s+statistically\s+significant|"
    r"did\s+not|does\s+not|do\s+not|cannot|can\s+not|could\s+not|"
    r"failed\s+to|fail\s+to|"
    r"neither\b.{1,60}\bnor\b|"
    r"without\s+(?:significant|any|observable|detectable)|"
    r"no\s+(?:effect|difference|differences|correlation|association|evidence|change|improvement|increase|decrease|reduction)|"
    r"not\s+(?:observe|observed|detect|detected|find|found|show|shown|indicate|support|affect|alter|reduce|increase|significantly)|"
    r"ruled\s+out|unlikely\s+to"
    r")\b",
    re.IGNORECASE,
)

_EN_ANY_NEG_CUE_RE = re.compile(
    r"\b(?:no|not|never|neither|nor|without|fail\w*|lack\w*|absen\w*|none|null|"
    r"unable|cannot|unlikely|ruled\s+out|exclud\w*|insignificant|non-?significant|"
    r"negligible|zero|unobserved|undetected|hardly|rarely|seldom|prevent\w*|inhibit\w*)\b|n't\b",
    re.IGNORECASE,
)

_TARGET_NEG_MARKERS: Tuple[str, ...] = (
    "无", "未", "不", "没有", "并非", "非", "未能", "无法", "不能", "不可",
    "排除", "均未", "缺乏", "缺少", "免于", "毫无", "并未", "并不", "不太可能",
    "not ", "no ", "neither", "nor", "without", "never", "fail", "cannot", "unlikely",
)

_ZH_STRONG_NEG_PHRASES: Tuple[str, ...] = (
    "无显著差异", "不具有统计学意义", "未观察到", "未能观察到", "没有显著",
    "不存在", "没有影响", "无明显变化", "排除了", "无法证实", "均未发现",
)

_EN_HEDGE_RE = re.compile(
    r"\b(?:may|might|could(?:\s+potentially)?|suggests?|appears?\s+to|seems?\s+to|"
    r"(?:is|was|are|were)\s+associated\s+with|correlates?\s+with|correlated\s+with|"
    r"potentially|preliminary|tentatively|plausib(?:le|ly))\b",
    re.IGNORECASE,
)

_EN_STRONG_CAUSAL_RE = re.compile(
    r"\b(?:proves?|proved|proven|demonstrates?\s+conclusively|definitively\s+establish\w*|"
    r"causes?|caused|causally|undoubtedly|unequivocally)\b",
    re.IGNORECASE,
)

_TARGET_OVERCLAIM_MARKERS: Tuple[str, ...] = (
    "证明了", "证实了", "确凿证明", "毫无疑问", "必然导致", "完全证明",
    "直接导致了", "肯定导致", "proves", "definitively proves", "undoubtedly causes",
)

_TARGET_HEDGE_MARKERS: Tuple[str, ...] = (
    "可能", "或许", "提示", "暗示", "似乎", "倾向于", "相关", "关联",
    "初步", "潜在", "尚不确定", "有待", "may", "might", "suggest", "associated", "correlat",
)

_EXEMPT_STATUSES: Set[str] = {
    "untranslatable", "illegible", "omitted_with_reason", "skipped_by_scope",
    "image_unverified", "keep_verbatim",
}

_VERBATIM_MARKERS: Tuple[str, ...] = (
    "[KEEP_VERBATIM]", "[ILLEGIBLE]", "[IMAGE_EQUATION_UNVERIFIED]",
    "[IMAGE_TABLE_UNVERIFIED]", "[REF_UNPARSED]",
)


def normalize_text(text: str) -> str:
    return text.translate(_FULLWIDTH_TRANS)


def load_json_file(path: Path) -> Any:
    with path.open("r", encoding="utf-8") as fh:
        return json.load(fh)


def compute_sha256(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as fh:
        for chunk in iter(lambda: fh.read(65536), b""):
            h.update(chunk)
    return h.hexdigest()


# ---------------------------------------------------------------------------
# Segmentation Helper (`segment` subcommand)
# ---------------------------------------------------------------------------

def dehyphenate(text: str) -> str:
    """Repair cross-line word hyphenation (`algo-\\nrithm` -> `algorithm`)."""
    return re.sub(r"([A-Za-z]{2,})-\n([a-z]{2,})", r"\1\2", text)


def classify_block(block: str) -> str:
    stripped = block.strip()
    if stripped.startswith("#") or re.match(r"^(?:\d+(?:\.\d+)*\.?\s+)[A-Z\u4e00-\u9fff]", stripped) and len(stripped) < 120:
        return "heading"
    if re.match(r"^(?:Fig(?:ure)?\.?\s*\d+|Table\s*\d+|图\s*\d+|表\s*\d+)", stripped, re.IGNORECASE):
        return "caption"
    if stripped.startswith("|") and "\n|" in stripped:
        return "table"
    if stripped.startswith("$$") or stripped.startswith(r"\["):
        return "equation"
    if re.match(r"^(?:\[\^\d+\]|\*\s|†\s|Footnote)", stripped):
        return "footnote"
    return "paragraph"


def segment_text(raw_text: str, source_name: str = "") -> List[Dict[str, Any]]:
    """Split text/markdown into deterministic semantic paragraphs with P001..Pnnn IDs."""
    text = raw_text.replace("\r\n", "\n").replace("\r", "\n")
    pages = text.split("\f")
    segments: List[Dict[str, Any]] = []
    current_section = "Document"
    seq = 0

    for page_idx, page_text in enumerate(pages, start=1):
        cleaned = dehyphenate(page_text)
        blocks = [b.strip() for b in re.split(r"\n\s*\n+", cleaned) if b.strip()]
        for block in blocks:
            # Skip isolated running page numbers
            if re.fullmatch(r"(?:Page\s*)?\d{1,4}", block, re.IGNORECASE):
                continue
            kind = classify_block(block)
            # Collapse internal soft newlines for prose paragraphs, preserve for tables/equations
            if kind in ("paragraph", "caption", "footnote", "heading"):
                joined = re.sub(r"\s*\n\s*", " ", block).strip()
            else:
                joined = block
            if kind == "heading":
                current_section = joined.lstrip("#").strip()
            seq += 1
            segments.append({
                "para_id": f"P{seq:03d}",
                "page": page_idx if len(pages) > 1 else 1,
                "section": current_section,
                "kind": kind,
                "source": joined,
                "source_ref": f"{source_name}#P{seq:03d}" if source_name else f"P{seq:03d}",
            })
    return segments


def cmd_segment(args: argparse.Namespace) -> int:
    in_path = Path(args.input)
    if not in_path.exists():
        print(json.dumps({"status": "error", "message": f"Input file not found: {in_path}"}, ensure_ascii=False))
        return 1

    if in_path.suffix.lower() == ".json":
        data = load_json_file(in_path)
        if isinstance(data, dict) and isinstance(data.get("paragraphs"), list):
            segments = data["paragraphs"]
        elif isinstance(data, dict) and isinstance(data.get("segments"), list):
            segments = data["segments"]
        elif isinstance(data, dict) and isinstance(data.get("text"), str):
            segments = segment_text(data["text"], source_name=in_path.name)
        else:
            segments = segment_text(json.dumps(data, ensure_ascii=False), source_name=in_path.name)
    else:
        raw = in_path.read_text(encoding="utf-8", errors="replace")
        segments = segment_text(raw, source_name=in_path.name)

    payload = {
        "case_id": args.case_id or "",
        "source_path": str(args.input),
        "segment_count": len(segments),
        "segments": segments,
    }
    if args.output:
        out_path = Path(args.output)
        out_path.parent.mkdir(parents=True, exist_ok=True)
        out_path.write_text(json.dumps(payload, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    else:
        print(json.dumps(payload, ensure_ascii=False, indent=2))
    return 0


# ---------------------------------------------------------------------------
# Flexible Contract Extractors (Law 2)
# ---------------------------------------------------------------------------

def extract_paragraphs(data: Any) -> List[Dict[str, Any]]:
    """Extract aligned paragraph objects from diverse native output_contract shapes."""
    raw_list: Optional[List[Any]] = None
    if isinstance(data, list):
        raw_list = data
    elif isinstance(data, dict):
        for key in ("paragraphs", "aligned_paragraphs", "bilingual_paragraphs", "translations", "segments", "items"):
            if isinstance(data.get(key), list):
                raw_list = data[key]
                break
        if raw_list is None and isinstance(data.get("sections"), list):
            flattened: List[Any] = []
            for sec in data["sections"]:
                if isinstance(sec, dict):
                    if isinstance(sec.get("paragraphs"), list):
                        sec_title = sec.get("title") or sec.get("section") or ""
                        for p in sec["paragraphs"]:
                            if isinstance(p, dict) and not p.get("section") and sec_title:
                                p = {**p, "section": sec_title}
                            flattened.append(p)
                    elif any(k in sec for k in ("source", "source_text", "original", "target", "translation")):
                        flattened.append(sec)
            if flattened:
                raw_list = flattened
        if raw_list is None:
            for wrapper in ("result", "translation", "data", "output"):
                sub = data.get(wrapper)
                if isinstance(sub, dict):
                    found = extract_paragraphs(sub)
                    if found:
                        return found

    if not raw_list:
        return []

    normalized: List[Dict[str, Any]] = []
    for idx, item in enumerate(raw_list, start=1):
        if not isinstance(item, dict):
            continue
        para_id = str(
            item.get("para_id")
            or item.get("id")
            or item.get("segment_id")
            or item.get("paragraph_id")
            or f"P{idx:03d}"
        )
        source = str(
            item.get("source")
            if item.get("source") is not None
            else item.get("source_text")
            if item.get("source_text") is not None
            else item.get("original")
            if item.get("original") is not None
            else item.get("src")
            if item.get("src") is not None
            else item.get("en")
            or ""
        )
        target = str(
            item.get("target")
            if item.get("target") is not None
            else item.get("target_text")
            if item.get("target_text") is not None
            else item.get("translation")
            if item.get("translation") is not None
            else item.get("translated")
            if item.get("translated") is not None
            else item.get("tgt")
            if item.get("tgt") is not None
            else item.get("zh")
            or ""
        )
        normalized.append({
            "para_id": para_id,
            "source": source,
            "target": target,
            "kind": str(item.get("kind") or item.get("type") or "paragraph").lower(),
            "section": str(item.get("section") or ""),
            "page": item.get("page") if item.get("page") is not None else item.get("source_page"),
            "source_ref": str(item.get("source_ref") or item.get("evidence") or item.get("locator") or ""),
            "status": str(item.get("status") or "translated").lower(),
            "rationale": str(item.get("rationale") or item.get("notes") or ""),
        })
    return normalized


def extract_glossary(data: Any, glossary_file: Optional[Path]) -> List[Dict[str, Any]]:
    raw_entries: List[Any] = []
    if glossary_file is not None and glossary_file.exists():
        gdata = load_json_file(glossary_file)
        if isinstance(gdata, list):
            raw_entries.extend(gdata)
        elif isinstance(gdata, dict):
            for k in ("glossary", "terms", "terminology", "entries"):
                if isinstance(gdata.get(k), list):
                    raw_entries.extend(gdata[k])
                    break
            else:
                for k, v in gdata.items():
                    if isinstance(v, str):
                        raw_entries.append({"source": k, "target": v, "locked": True})

    if isinstance(data, dict):
        for k in ("glossary", "terminology", "terms", "term_table"):
            val = data.get(k)
            if isinstance(val, list):
                raw_entries.extend(val)
            elif isinstance(val, dict):
                for tk, tv in val.items():
                    if isinstance(tv, str):
                        raw_entries.append({"source": tk, "target": tv, "locked": True})

    entries: List[Dict[str, Any]] = []
    seen: Set[Tuple[str, str]] = set()
    for item in raw_entries:
        if not isinstance(item, dict):
            continue
        src = str(item.get("source") or item.get("term") or item.get("en") or "").strip()
        tgt = str(item.get("target") or item.get("translation") or item.get("zh") or "").strip()
        if not src or not tgt:
            continue
        key = (src.lower(), tgt)
        if key in seen:
            continue
        seen.add(key)
        entries.append({
            "source": src,
            "target": tgt,
            "locked": bool(item.get("locked", True)),
            "case_sensitive": bool(item.get("case_sensitive", False)),
            "aliases": [str(a) for a in (item.get("aliases") or []) if str(a).strip()],
            "accepted_variants": [str(v) for v in (item.get("accepted_variants") or []) if str(v).strip()],
            "scope_sections": [str(s).lower() for s in (item.get("scope_sections") or []) if str(s).strip()],
        })
    return entries


# ---------------------------------------------------------------------------
# Fidelity Auditors (Law 5 — Strictly True Scientific/Translation Failures)
# ---------------------------------------------------------------------------

def _expand_bracket_nums(spec: str) -> Set[int]:
    nums: Set[int] = set()
    norm = normalize_text(spec)
    for part in norm.split(","):
        part = part.strip()
        if "-" in part:
            bounds = [b.strip() for b in part.split("-") if b.strip().isdigit()]
            if len(bounds) == 2:
                lo, hi = int(bounds[0]), int(bounds[1])
                if lo <= hi and (hi - lo) <= 200:
                    nums.update(range(lo, hi + 1))
        elif part.isdigit():
            nums.add(int(part))
    return nums


def _extract_numeric_tokens(text: str) -> Tuple[Set[str], Set[str]]:
    """Return (required_numbers, quantitative_numbers_for_hallucination_check)."""
    norm = normalize_text(text)
    required: Set[str] = set()
    quantitative: Set[str] = set()

    # Scientific notation
    for m in _SCI_NOTATION_RE.finditer(norm):
        mantissa = m.group(1).lstrip("+")
        exp = (m.group(2) or m.group(3) or "").lstrip("+")
        canon = f"{mantissa}e{exp}"
        required.add(canon)
        quantitative.add(canon)

    # p-values
    for m in _PVAL_RE.finditer(norm):
        op = m.group(2)
        val = re.sub(r"\s+", "", m.group(3))
        if val.startswith("."):
            val = "0" + val
        canon = f"p{op}{val}"
        required.add(canon)
        quantitative.add(canon)

    # General numbers (decimals, percentages, multi-digit integers)
    # Remove bracket citations like [1, 2-4] first so citation indices are checked by CITATION_DRIFT
    no_cites = _BRACKET_CITE_RE.sub(" ", norm)
    for m in _NUMBER_RE.finditer(no_cites):
        raw_num = m.group(1).replace(",", "").lstrip("+")
        pct = m.group(2) or ""
        token = raw_num + pct
        has_decimal = "." in raw_num
        is_pct = bool(pct)
        try:
            abs_val = abs(float(raw_num))
        except ValueError:
            continue
        if has_decimal or is_pct or abs_val >= 10:
            required.add(token)
        if has_decimal or is_pct:
            quantitative.add(token)

    # Numbers directly attached to critical SI units
    for m in _UNIT_WITH_NUM_RE.finditer(norm):
        num_match = re.match(r"(\d+(?:\.\d+)?)", m.group(0))
        if num_match:
            quantitative.add(num_match.group(1))
            required.add(num_match.group(1))

    return required, quantitative


def _token_present_in_text(token: str, norm_text: str) -> bool:
    if token.startswith("p") and len(token) > 2 and token[1] in "<>=≤≥":
        op = token[1]
        val = token[2:]
        op_alts = {
            "<": r"<", ">": r">", "=": r"=",
            "≤": r"(?:≤|<=|\\leq|\\le)", "≥": r"(?:≥|>=|\\geq|\\ge)",
        }.get(op, re.escape(op))
        val_clean = val.lstrip("0") if val.startswith("0.") else val
        pat = rf"[pP]\s*{op_alts}\s*(?:0?{re.escape(val_clean)}|{re.escape(val)})"
        return bool(re.search(pat, norm_text))
    if "e" in token and re.match(r"^-?\d+(?:\.\d+)?e-?\d+$", token):
        mantissa, exp = token.split("e", 1)
        pat = rf"{re.escape(mantissa)}\s*(?:[eE]\+?{re.escape(exp)}|[×xX\*]\s*10\^?\{{?\+?{re.escape(exp)}\}}?)"
        return bool(re.search(pat, norm_text))
    # Comma-insensitive numeric check
    no_commas = re.sub(r"(?<=\d),(?=\d{3}\b)", "", norm_text)
    if token.endswith("%"):
        num_part = token[:-1]
        return bool(re.search(rf"(?<![0-9.]){re.escape(num_part)}\s*%", no_commas))
    return bool(re.search(rf"(?<![0-9.]){re.escape(token)}(?![0-9.])", no_commas))


def audit_result(
    data: Any,
    result_path: str,
    source_segments: Optional[List[Dict[str, Any]]] = None,
    glossary_file: Optional[Path] = None,
    strict: bool = False,
) -> Dict[str, Any]:
    errors: List[Dict[str, Any]] = []
    warnings: List[Dict[str, Any]] = []
    manual_review: List[Dict[str, Any]] = []

    def add_error(code: str, para_id: str, message: str, detail: Optional[Dict[str, Any]] = None) -> None:
        errors.append({"code": code, "para_id": para_id, "message": message, "detail": detail or {}})

    def add_warning(code: str, para_id: str, message: str, detail: Optional[Dict[str, Any]] = None) -> None:
        warnings.append({"code": code, "para_id": para_id, "message": message, "detail": detail or {}})

    # Metadata advisory checks (Law 2: NEVER hard-fail on cosmetic contract fields)
    if isinstance(data, dict):
        if not data.get("case_id"):
            add_warning("MISSING_CASE_ID", "GLOBAL", "case_id not present in result payload.")
        if not data.get("status"):
            add_warning("MISSING_STATUS", "GLOBAL", "status not present in result payload.")

        # Verify optional sha256 on sources[] (plain strings OR objects accepted)
        sources = data.get("sources")
        if isinstance(sources, list):
            for idx, src_item in enumerate(sources):
                if isinstance(src_item, dict):
                    declared_sha = src_item.get("sha256")
                    src_path_str = src_item.get("path") or src_item.get("file") or src_item.get("uri") or ""
                    if declared_sha and src_path_str:
                        p = Path(str(src_path_str))
                        if p.exists() and p.is_file():
                            actual_sha = compute_sha256(p)
                            if actual_sha.lower() != str(declared_sha).lower():
                                add_error(
                                    "SHA256_MISMATCH",
                                    "GLOBAL",
                                    f"SHA-256 mismatch for source {src_path_str}",
                                    {"expected": declared_sha, "actual": actual_sha},
                                )
                        else:
                            add_warning(
                                "UNVERIFIED_SOURCE_PATH",
                                "GLOBAL",
                                f"Source path not mounted locally for sha256 check: {src_path_str}",
                                {"index": idx},
                            )
        elif sources is None:
            add_warning("MISSING_SOURCES", "GLOBAL", "sources[] not present in result payload.")

        uncertainties = data.get("uncertainties")
        has_declared_uncertainties = isinstance(uncertainties, list) and len(uncertainties) > 0
    else:
        has_declared_uncertainties = False

    paragraphs = extract_paragraphs(data)
    glossary = extract_glossary(data, glossary_file)

    if not paragraphs:
        add_error("PARAGRAPH_OMISSION", "GLOBAL", "No aligned bilingual paragraphs found in result payload.")

    # Check source segment coverage if --source provided
    if source_segments:
        present_ids = {p["para_id"] for p in paragraphs}
        for seg in source_segments:
            sid = str(seg.get("para_id") or seg.get("id") or "")
            if sid and sid not in present_ids:
                add_error(
                    "PARAGRAPH_OMISSION",
                    sid,
                    f"Source segment {sid} is missing from translated output.",
                    {"source_preview": str(seg.get("source", ""))[:120]},
                )

    # Check P### numbering gaps
    p_nums: List[int] = []
    for p in paragraphs:
        m = re.fullmatch(r"P(\d+)", p["para_id"])
        if m:
            p_nums.append(int(m.group(1)))
    if len(p_nums) >= 2:
        sorted_nums = sorted(set(p_nums))
        expected = set(range(sorted_nums[0], sorted_nums[-1] + 1))
        missing_nums = sorted(expected - set(sorted_nums))
        for mn in missing_nums:
            add_error(
                "PARAGRAPH_OMISSION",
                f"P{mn:03d}",
                f"Gap in sequential paragraph numbering: missing P{mn:03d}.",
            )

    # Detect overall translation direction (EN->ZH vs ZH->EN)
    cjk_targets = sum(1 for p in paragraphs if _CJK_RE.search(p["target"]))
    latin_sources = sum(1 for p in paragraphs if _LATIN_WORD_RE.search(p["source"]))
    is_en_to_zh = cjk_targets >= max(1, len(paragraphs) // 3) and latin_sources >= max(1, len(paragraphs) // 3)

    cjk_sources = sum(1 for p in paragraphs if _CJK_RE.search(p["source"]))
    latin_targets = sum(1 for p in paragraphs if _LATIN_WORD_RE.search(p["target"]) and not _CJK_RE.search(p["target"]))
    is_zh_to_en = (not is_en_to_zh) and cjk_sources >= max(1, len(paragraphs) // 3) and latin_targets >= max(1, len(paragraphs) // 3)

    seen_targets: Dict[str, Tuple[str, str]] = {}
    numeric_checked = 0
    citations_checked = 0
    latex_checked = 0
    glossary_checks = 0
    uncertain_markers_found = False

    for p in paragraphs:
        pid = p["para_id"]
        src = p["source"].strip()
        tgt = p["target"].strip()
        kind = p["kind"]
        status = p["status"]
        norm_src = normalize_text(src)
        norm_tgt = normalize_text(tgt)

        if not p["source_ref"] and p["page"] is None and not p["section"]:
            add_warning("MISSING_SOURCE_LOCATOR", pid, f"Paragraph {pid} lacks page/section/source_ref locator.")

        if any(m in tgt for m in ("[UNCERTAIN]", "[ILLEGIBLE]", "[IMAGE_EQUATION_UNVERIFIED]", "[IMAGE_TABLE_UNVERIFIED]", "[REF_UNPARSED]")):
            uncertain_markers_found = True
            manual_review.append({
                "para_id": pid,
                "reason": "explicit_uncertainty_marker",
                "target_preview": tgt[:140],
            })

        # 1. Empty target check
        if src and not tgt:
            if status not in _EXEMPT_STATUSES:
                add_error("PARAGRAPH_OMISSION", pid, f"Empty translation for non-empty source paragraph {pid}.")
            continue

        if status in _EXEMPT_STATUSES or any(m in tgt for m in _VERBATIM_MARKERS):
            continue

        # 2. Paragraph duplication check
        norm_tgt_key = re.sub(r"\s+", " ", norm_tgt).strip().lower()
        norm_src_key = re.sub(r"\s+", " ", norm_src).strip().lower()
        if len(norm_tgt_key) >= 30:
            if norm_tgt_key in seen_targets:
                prev_pid, prev_src_key = seen_targets[norm_tgt_key]
                if prev_src_key != norm_src_key:
                    add_error(
                        "PARAGRAPH_DUPLICATION",
                        pid,
                        f"Duplicated translation text between {prev_pid} and {pid} for different source paragraphs.",
                        {"duplicate_of": prev_pid},
                    )
            else:
                seen_targets[norm_tgt_key] = (pid, norm_src_key)

        # 3. Untranslated residual check
        if kind in ("paragraph", "abstract", "caption", "footnote", "body"):
            if is_en_to_zh and len(src) >= 40 and not _CJK_RE.search(tgt):
                src_words = set(re.findall(r"[a-z]+", src.lower()))
                tgt_words = set(re.findall(r"[a-z]+", tgt.lower()))
                overlap = len(src_words & tgt_words) / max(1, len(src_words))
                if overlap >= 0.85:
                    add_error(
                        "UNTRANSLATED_RESIDUAL",
                        pid,
                        f"Paragraph {pid} appears untranslated (no target-language CJK text, {overlap:.0%} source overlap).",
                        {"overlap": round(overlap, 3)},
                    )
            elif is_zh_to_en and len(src) >= 25 and _CJK_RE.search(tgt) and not _LATIN_WORD_RE.search(tgt):
                src_chars = set(_CJK_RE.findall(src))
                tgt_chars = set(_CJK_RE.findall(tgt))
                overlap = len(src_chars & tgt_chars) / max(1, len(src_chars))
                if overlap >= 0.85:
                    add_error(
                        "UNTRANSLATED_RESIDUAL",
                        pid,
                        f"Paragraph {pid} appears untranslated (retained CJK source with {overlap:.0%} overlap).",
                        {"overlap": round(overlap, 3)},
                    )

        # 4. Numeric & Unit Drift + Hallucinated Numeric Claim
        src_req_nums, _ = _extract_numeric_tokens(src)
        _, tgt_quant_nums = _extract_numeric_tokens(tgt)
        numeric_checked += len(src_req_nums)
        missing_nums = [tok for tok in sorted(src_req_nums) if not _token_present_in_text(tok, norm_tgt)]
        if missing_nums:
            add_error(
                "NUMERIC_UNIT_DRIFT",
                pid,
                f"Numeric value(s) missing or altered in {pid}: {', '.join(missing_nums)}",
                {"missing_numbers": missing_nums},
            )

        # Unit preservation check
        src_units = set(_UNIT_WITH_NUM_RE.findall(norm_src))
        tgt_lower = norm_tgt.lower()
        unit_map = {u: alts for u, alts in _CRITICAL_UNITS}
        missing_units: List[str] = []
        for u in sorted(src_units):
            alts = unit_map.get(u, (u.lower(),))
            if not any(alt in tgt_lower for alt in alts):
                missing_units.append(u)
        if missing_units:
            add_error(
                "NUMERIC_UNIT_DRIFT",
                pid,
                f"Scientific unit(s) missing or altered in {pid}: {', '.join(missing_units)}",
                {"missing_units": missing_units},
            )

        # Hallucinated quantitative numbers in target not grounded in source
        hallucinated = [tok for tok in sorted(tgt_quant_nums) if not _token_present_in_text(tok, norm_src)]
        if hallucinated:
            add_error(
                "HALLUCINATED_NUMERIC_CLAIM",
                pid,
                f"Target introduces ungrounded quantitative number(s) in {pid}: {', '.join(hallucinated)}",
                {"ungrounded_numbers": hallucinated},
            )

        # 5. Citation & Figure/Table/Equation Reference Drift
        src_bracket_nums: Set[int] = set()
        for m in _BRACKET_CITE_RE.finditer(norm_src):
            src_bracket_nums.update(_expand_bracket_nums(m.group(1)))
        if src_bracket_nums:
            citations_checked += len(src_bracket_nums)
            tgt_bracket_nums: Set[int] = set()
            for m in _BRACKET_CITE_RE.finditer(norm_tgt):
                tgt_bracket_nums.update(_expand_bracket_nums(m.group(1)))
            dropped_cites = sorted(src_bracket_nums - tgt_bracket_nums)
            if dropped_cites:
                add_error(
                    "CITATION_DRIFT",
                    pid,
                    f"Numeric citation(s) missing or altered in {pid}: {dropped_cites}",
                    {"missing_citations": dropped_cites},
                )

        for m in _AUTHOR_YEAR_RE.finditer(norm_src):
            citations_checked += 1
            author_full, year = m.group(1), m.group(2)
            surname = author_full.split()[0]
            if year not in norm_tgt or surname.lower() not in norm_tgt.lower():
                add_error(
                    "CITATION_DRIFT",
                    pid,
                    f"Author-year citation ({author_full}, {year}) missing or altered in {pid}.",
                    {"expected": f"{author_full}, {year}"},
                )

        for m in _FIG_REF_RE.finditer(norm_src):
            citations_checked += 1
            fnum = m.group(1)
            if not re.search(rf"(?:Fig(?:ure|s)?\.?|图)\s*{re.escape(fnum)}(?![0-9])", norm_tgt, re.IGNORECASE):
                add_error("CITATION_DRIFT", pid, f"Figure reference Fig. {fnum} missing or altered in {pid}.")

        for m in _TAB_REF_RE.finditer(norm_src):
            citations_checked += 1
            tnum = m.group(1)
            if not re.search(rf"(?:Table|表)\s*{re.escape(tnum)}(?![0-9])", norm_tgt, re.IGNORECASE):
                add_error("CITATION_DRIFT", pid, f"Table reference Table {tnum} missing or altered in {pid}.")

        for m in _EQ_REF_RE.finditer(norm_src):
            citations_checked += 1
            enum = m.group(1)
            if not re.search(rf"(?:Eq(?:uation|s)?\.?|公式|方程|式)\s*[\(（]?\s*{re.escape(enum)}\s*[\)）]?(?![0-9])", norm_tgt, re.IGNORECASE):
                add_error("CITATION_DRIFT", pid, f"Equation reference Eq. ({enum}) missing or altered in {pid}.")

        # 6. LaTeX / Math Preservation
        src_math_blocks = _LATEX_BLOCK_RE.findall(src)
        tgt_math_blocks = _LATEX_BLOCK_RE.findall(tgt)
        # Check unbalanced $ delimiters in target
        unescaped_dollars = re.findall(r"(?<!\\)\$\$?", tgt)
        single_dollars = [d for d in unescaped_dollars if d == "$"]
        double_dollars = [d for d in unescaped_dollars if d == "$$"]
        if len(single_dollars) % 2 != 0 or len(double_dollars) % 2 != 0:
            add_error("LATEX_MATH_DRIFT", pid, f"Unbalanced LaTeX $ delimiters in {pid}.")
        if src_math_blocks:
            latex_checked += len(src_math_blocks)
            src_macros: Set[str] = set()
            for mb in src_math_blocks:
                src_macros.update(_LATEX_MACRO_RE.findall(mb))
            missing_macros: List[str] = []
            for macro in sorted(src_macros):
                if f"\\{macro}" in tgt:
                    continue
                equiv = _GREEK_UNICODE_EQUIV.get(macro)
                if equiv and equiv in tgt:
                    continue
                missing_macros.append(f"\\{macro}")
            if missing_macros:
                add_error(
                    "LATEX_MATH_DRIFT",
                    pid,
                    f"LaTeX math macro(s) dropped or corrupted in {pid}: {', '.join(missing_macros)}",
                    {"missing_macros": missing_macros},
                )
            elif not tgt_math_blocks and not any(ch in tgt for ch in ("=", "α", "β", "γ", "σ", "μ", "∑", "∫", "≤", "≥")):
                add_error("LATEX_MATH_DRIFT", pid, f"LaTeX math expression(s) dropped in {pid}.")

        # 7. Locked Glossary Enforcement
        sec_lower = p["section"].lower()
        for entry in glossary:
            if not entry["locked"]:
                continue
            if entry["scope_sections"] and not any(s in sec_lower for s in entry["scope_sections"]):
                continue
            flags = 0 if entry["case_sensitive"] else re.IGNORECASE
            terms_to_match = [entry["source"]] + entry["aliases"]
            matched = False
            for term in terms_to_match:
                pat = rf"(?<![A-Za-z0-9_]){re.escape(term)}(?![A-Za-z0-9_])"
                if re.search(pat, src, flags):
                    matched = True
                    break
            if matched:
                glossary_checks += 1
                accepted = [entry["target"]] + entry["accepted_variants"]
                if not any(acc.lower() in tgt.lower() for acc in accepted):
                    add_error(
                        "GLOSSARY_VIOLATION",
                        pid,
                        f"Locked term '{entry['source']}' missing canonical translation '{entry['target']}' in {pid}.",
                        {"term": entry["source"], "expected_target": entry["target"]},
                    )

        # 8. Negation Polarity Flip
        if _EN_EXPLICIT_NEG_RE.search(src):
            tgt_lower_check = tgt.lower()
            if not any(m in tgt_lower_check for m in _TARGET_NEG_MARKERS):
                add_error(
                    "NEGATION_POLARITY_FLIP",
                    pid,
                    f"Explicit negation in source paragraph {pid} is missing in translation.",
                    {"direction": "negation_dropped"},
                )
        elif any(phrase in tgt for phrase in _ZH_STRONG_NEG_PHRASES):
            if not _EN_ANY_NEG_CUE_RE.search(src):
                add_error(
                    "NEGATION_POLARITY_FLIP",
                    pid,
                    f"Translation introduces strong negation in {pid} without negation cue in source.",
                    {"direction": "spurious_negation_added"},
                )

        # 9. Modality / Hedging Overclaim Flip
        if _EN_HEDGE_RE.search(src) and not _EN_STRONG_CAUSAL_RE.search(src):
            tgt_lower_check = tgt.lower()
            if any(oc in tgt_lower_check for oc in _TARGET_OVERCLAIM_MARKERS):
                if not any(hm in tgt_lower_check for hm in _TARGET_HEDGE_MARKERS):
                    add_error(
                        "MODALITY_HEDGING_FLIP",
                        pid,
                        f"Cautious hedging in {pid} was upgraded to an absolute certainty/causal claim.",
                        {"source_preview": src[:140], "target_preview": tgt[:140]},
                    )

    if uncertain_markers_found and not has_declared_uncertainties:
        add_warning(
            "UNDECLARED_UNCERTAINTY_MARKERS",
            "GLOBAL",
            "Translation contains [UNCERTAIN]/[ILLEGIBLE] markers but uncertainties[] is empty.",
        )

    status = "fail" if errors else ("warn" if warnings else "pass")
    return {
        "status": status,
        "strict": strict,
        "result_path": result_path,
        "metrics": {
            "paragraph_count": len(paragraphs),
            "aligned_pairs": sum(1 for p in paragraphs if p["source"].strip() and p["target"].strip()),
            "glossary_terms_checked": glossary_checks,
            "numeric_tokens_checked": numeric_checked,
            "citation_tokens_checked": citations_checked,
            "latex_tokens_checked": latex_checked,
            "error_count": len(errors),
            "warning_count": len(warnings),
        },
        "errors": errors,
        "warnings": warnings,
        "manual_review_checklist": manual_review,
    }


def cmd_audit(args: argparse.Namespace) -> int:
    res_path = Path(args.result)
    if not res_path.exists():
        report = {
            "status": "fail",
            "strict": args.strict,
            "result_path": str(args.result),
            "metrics": {"error_count": 1, "warning_count": 0},
            "errors": [{"code": "RESULT_NOT_FOUND", "para_id": "GLOBAL", "message": f"Result file not found: {res_path}", "detail": {}}],
            "warnings": [],
            "manual_review_checklist": [],
        }
        print(json.dumps(report, ensure_ascii=False, indent=2))
        return 1 if args.strict else 0

    try:
        data = load_json_file(res_path)
    except Exception as exc:
        report = {
            "status": "fail",
            "strict": args.strict,
            "result_path": str(args.result),
            "metrics": {"error_count": 1, "warning_count": 0},
            "errors": [{"code": "INVALID_JSON", "para_id": "GLOBAL", "message": f"Failed to parse JSON: {exc}", "detail": {}}],
            "warnings": [],
            "manual_review_checklist": [],
        }
        print(json.dumps(report, ensure_ascii=False, indent=2))
        return 1 if args.strict else 0

    source_segments: Optional[List[Dict[str, Any]]] = None
    if args.source:
        sp = Path(args.source)
        if sp.exists():
            if sp.suffix.lower() == ".json":
                sdata = load_json_file(sp)
                if isinstance(sdata, dict) and isinstance(sdata.get("segments"), list):
                    source_segments = sdata["segments"]
                elif isinstance(sdata, dict) and isinstance(sdata.get("paragraphs"), list):
                    source_segments = sdata["paragraphs"]
                elif isinstance(sdata, list):
                    source_segments = sdata
            else:
                source_segments = segment_text(sp.read_text(encoding="utf-8", errors="replace"), source_name=sp.name)

    glossary_path = Path(args.glossary) if args.glossary else None
    report = audit_result(
        data=data,
        result_path=str(args.result),
        source_segments=source_segments,
        glossary_file=glossary_path,
        strict=args.strict,
    )

    if args.report:
        rp = Path(args.report)
        rp.parent.mkdir(parents=True, exist_ok=True)
        rp.write_text(json.dumps(report, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")

    print(json.dumps(report, ensure_ascii=False, indent=2))
    if args.strict and report["errors"]:
        return 1
    return 0


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="translation_audit.py",
        description="Deterministic segmentation and fidelity auditor for scientific literature translation.",
    )
    sub = parser.add_subparsers(dest="command")

    p_seg = sub.add_parser("segment", help="Segment source text/markdown/json into P001..Pnnn semantic blocks.")
    p_seg.add_argument("--input", required=True, help="Path to source text, markdown, or JSON file.")
    p_seg.add_argument("--output", help="Optional output JSON path (prints to stdout if omitted).")
    p_seg.add_argument("--case-id", default="", help="Optional case identifier.")

    p_aud = sub.add_parser("audit", help="Audit bilingual translation result.json for fidelity errors.")
    p_aud.add_argument("--result", required=True, help="Path to translation result JSON.")
    p_aud.add_argument("--source", help="Optional path to segmented source JSON or raw source text.")
    p_aud.add_argument("--glossary", help="Optional path to locked glossary JSON.")
    p_aud.add_argument("--report", help="Optional path to write audit report JSON.")
    p_aud.add_argument("--strict", action="store_true", help="Exit 1 when hard errors are detected (default exits 0).")

    return parser


def main(argv: Optional[Sequence[str]] = None) -> int:
    raw_argv = list(sys.argv[1:] if argv is None else argv)
    # Allow direct `--result ...` shorthand without typing `audit`
    if raw_argv and raw_argv[0].startswith("-") and "--result" in raw_argv:
        raw_argv = ["audit"] + raw_argv
    parser = build_parser()
    args = parser.parse_args(raw_argv)
    if args.command == "segment":
        return cmd_segment(args)
    if args.command == "audit":
        return cmd_audit(args)
    parser.print_help()
    return 0


if __name__ == "__main__":
    sys.exit(main())
