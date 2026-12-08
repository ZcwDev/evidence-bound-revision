#!/usr/bin/env python3
"""Deterministic MathML/JATS formula parser, variable provenance auditor,
safe AST numerical/dimensional verifier, and output contract checker.

Pure Python 3 standard library implementation (Python 3.9+).
"""

from __future__ import annotations

import argparse
import ast
import json
import math
import re
import sys
import xml.etree.ElementTree as ET
from pathlib import Path
from typing import Any, Dict, List, Optional, Sequence, Set, Tuple

# ---------------------------------------------------------------------------
# Constants & Symbol Maps
# ---------------------------------------------------------------------------

GREEK_AND_SYMBOL_MAP: Dict[str, str] = {
    # Lowercase Greek
    "α": r"\alpha",
    "β": r"\beta",
    "γ": r"\gamma",
    "δ": r"\delta",
    "ε": r"\epsilon",
    "ϵ": r"\varepsilon",
    "ζ": r"\zeta",
    "η": r"\eta",
    "θ": r"\theta",
    "ϑ": r"\vartheta",
    "ι": r"\iota",
    "κ": r"\kappa",
    "λ": r"\lambda",
    "μ": r"\mu",
    "ν": r"\nu",
    "ξ": r"\xi",
    "π": r"\pi",
    "ϖ": r"\varpi",
    "ρ": r"\rho",
    "ϱ": r"\varrho",
    "σ": r"\sigma",
    "ς": r"\varsigma",
    "τ": r"\tau",
    "υ": r"\upsilon",
    "φ": r"\phi",
    "ϕ": r"\varphi",
    "χ": r"\chi",
    "ψ": r"\psi",
    "ω": r"\omega",
    # Uppercase Greek
    "Γ": r"\Gamma",
    "Δ": r"\Delta",
    "Θ": r"\Theta",
    "Λ": r"\Lambda",
    "Ξ": r"\Xi",
    "Π": r"\Pi",
    "Σ": r"\Sigma",
    "Υ": r"\Upsilon",
    "Φ": r"\Phi",
    "Ψ": r"\Psi",
    "Ω": r"\Omega",
    # Operators & Math Symbols
    "±": r"\pm",
    "∓": r"\mp",
    "×": r"\times",
    "·": r"\cdot",
    "⋅": r"\cdot",
    "÷": r"\div",
    "≤": r"\le",
    "≥": r"\ge",
    "≠": r"\ne",
    "≈": r"\approx",
    "≡": r"\equiv",
    "∼": r"\sim",
    "≃": r"\simeq",
    "∝": r"\propto",
    "∞": r"\infty",
    "∑": r"\sum",
    "∏": r"\prod",
    "∫": r"\int",
    "∬": r"\iint",
    "∭": r"\iiint",
    "∮": r"\oint",
    "∂": r"\partial",
    "∇": r"\nabla",
    "∈": r"\in",
    "∉": r"\notin",
    "⊂": r"\subset",
    "⊆": r"\subseteq",
    "⊃": r"\supset",
    "⊇": r"\supseteq",
    "∪": r"\cup",
    "∩": r"\cap",
    "∅": r"\emptyset",
    "→": r"\to",
    "←": r"\leftarrow",
    "⇒": r"\Rightarrow",
    "⇐": r"\Leftarrow",
    "⇔": r"\Leftrightarrow",
    "↔": r"\leftrightarrow",
    "↦": r"\mapsto",
    "∀": r"\forall",
    "∃": r"\exists",
    "¬": r"\neg",
    "∧": r"\land",
    "∨": r"\lor",
    "⊥": r"\perp",
    "∥": r"\parallel",
    "°": r"^{\circ}",
    "′": "'",
    "″": "''",
    "−": "-",
    "–": "-",
    "…": r"\dots",
    "⋯": r"\cdots",
    "⋮": r"\vdots",
    "⋱": r"\ddots",
    "⟨": r"\langle",
    "⟩": r"\rangle",
    "⌊": r"\lfloor",
    "⌋": r"\rfloor",
    "⌈": r"\lceil",
    "⌉": r"\rceil",
    "ℝ": r"\mathbb{R}",
    "ℕ": r"\mathbb{N}",
    "ℤ": r"\mathbb{Z}",
    "ℂ": r"\mathbb{C}",
    "𝔼": r"\mathbb{E}",
}

FUNCTION_NAMES: Set[str] = {
    "sin", "cos", "tan", "cot", "sec", "csc",
    "arcsin", "arccos", "arctan", "sinh", "cosh", "tanh",
    "log", "ln", "lg", "exp", "lim", "limsup", "liminf",
    "min", "max", "argmin", "argmax", "sup", "inf",
    "det", "dim", "ker", "deg", "gcd", "Pr", "Tr", "tr", "diag",
    "mod", "erf", "erfc", "sgn", "sign", "abs", "Re", "Im",
}

NON_VARIABLE_IDENTIFIERS: Set[str] = FUNCTION_NAMES | {
    "if", "for", "and", "or", "where", "otherwise", "else",
    "const", "constant", "s.t.", "subject", "to", "with",
    "dx", "dy", "dt", "dz", "d", "e", "i",
}

BIG_OPERATORS: Set[str] = {
    r"\sum", r"\prod", r"\int", r"\iint", r"\iiint", r"\oint",
    r"\bigcup", r"\bigcap", r"\lim", r"\min", r"\max", r"\sup", r"\inf",
    r"\operatorname{argmin}", r"\operatorname{argmax}",
}

ACCENT_MAP: Dict[str, str] = {
    "^": r"\hat",
    "ˆ": r"\hat",
    "~": r"\tilde",
    "˜": r"\tilde",
    "-": r"\bar",
    "−": r"\bar",
    "¯": r"\bar",
    "_": r"\bar",
    "→": r"\vec",
    "⃗": r"\vec",
    ".": r"\dot",
    "˙": r"\dot",
    "..": r"\ddot",
    "¨": r"\ddot",
}

VALID_PROVENANCES: Set[str] = {
    "explicit_source_definition",
    "context_inferred",
    "unreported_in_source",
}

# Units and domain/positivity constraints are separate provenance axes. A symbol
# can be defined explicitly by the source while its unit is only inferred from
# dimensional analysis, or while its positivity domain is only inferred from
# physics. Tagging the axes separately keeps inference out of explicit claims.
VALID_UNITS_PROVENANCES: Set[str] = {
    "explicit_source_definition",
    "dimensionally_inferred",
    "context_inferred",
    "unreported_in_source",
}

VALID_DOMAIN_PROVENANCES: Set[str] = {
    "explicit_source_definition",
    "inferred",
    "unreported_in_source",
}

# A numeric check may only carry a reported_value that the source itself states.
# Values recomputed locally, including values propagated from a sibling check,
# must stay out of reported_value and be reported as computed_only.
SOURCE_REPORTED_ORIGINS: Set[str] = {
    "source_reported",
    "source_text",
    "paper_reported",
    "reported_in_source",
}

COMPUTED_VALUE_ORIGINS: Set[str] = {
    "computed",
    "computed_here",
    "recomputed",
    "recomputation",
    "derived",
    "self",
    "self_computed",
    "prior_check",
    "propagated",
    "propagated_from_prior_check",
}

VALID_STATUSES: Set[str] = {
    "answered",
    "completed",
    "success",
    "partial",
    "insufficient_evidence",
    "failed",
    "refused",
}

VALID_UNCERTAINTY_CATEGORIES: Set[str] = {
    "missing_source_material",
    "unreported_variable",
    "unreported_units",
    "unit_mismatch",
    "numeric_discrepancy",
    "derivation_gap",
    "context_inference",
    "ocr_or_parse_ambiguity",
    "scope_limitation",
    "other",
}

VALID_UNCERTAINTY_SEVERITIES: Set[str] = {
    "low",
    "medium",
    "high",
    "critical",
}

SHA256_RE = re.compile(r"^[0-9a-fA-F]{64}$")
XML_ID_ATTR = "{http://www.w3.org/XML/1998/namespace}id"


# ---------------------------------------------------------------------------
# XML / MathML Helpers
# ---------------------------------------------------------------------------

def local_name(tag: str) -> str:
    if not isinstance(tag, str):
        return ""
    return tag.rsplit("}", 1)[-1]


def get_elem_id(elem: ET.Element) -> Optional[str]:
    return elem.attrib.get("id") or elem.attrib.get(XML_ID_ATTR)


def map_text(text: str) -> str:
    out: List[str] = []
    for ch in text:
        mapped = GREEK_AND_SYMBOL_MAP.get(ch)
        out.append(mapped if mapped is not None else ch)
    return "".join(out)


def escape_fence(ch: str, is_open: bool) -> str:
    ch = ch.strip()
    if not ch:
        return "."
    if ch in ("{", "}"):
        return "\\" + ch
    if ch in GREEK_AND_SYMBOL_MAP:
        return GREEK_AND_SYMBOL_MAP[ch]
    return ch


def wrap_base_if_needed(base: str) -> str:
    s = base.strip()
    if not s:
        return "{}"
    if re.fullmatch(r"[A-Za-z0-9]", s) or re.fullmatch(r"\\[A-Za-z]+", s):
        return s
    if s.startswith("{") and s.endswith("}"):
        return s
    return "{" + s + "}"


def normalize_symbol(sym: str) -> str:
    """Normalize trivial LaTeX bracing differences for symbol comparison."""
    s = sym.strip()
    s = re.sub(r"\s+", " ", s)
    s = re.sub(r"_\{([A-Za-z0-9])\}", r"_\1", s)
    s = re.sub(r"\^\{([A-Za-z0-9])\}", r"^\1", s)
    return s


def _element_text(elem: ET.Element) -> str:
    return "".join(elem.itertext()).strip()


def _is_multi_letter_text_token(raw: str) -> bool:
    return bool(re.fullmatch(r"[A-Za-z]{2,}", raw))


def _render_script_child(
    elem: ET.Element,
) -> Tuple[str, bool, List[str], List[str]]:
    """Render a subscript/superscript child, returning (latex, is_text_label, syms, base_syms).

    Multi-letter ASCII identifiers or simple text tokens inside sub/sup render as
    \\mathrm{...} and do not leak into symbols or base_symbols.
    """
    tag = local_name(elem.tag)
    if tag == "mi":
        raw = (elem.text or "").strip()
        if _is_multi_letter_text_token(raw):
            return rf"\mathrm{{{raw}}}", True, [], []
    if tag == "mtext":
        raw = (elem.text or "").strip()
        if re.fullmatch(r"[A-Za-z][A-Za-z0-9_-]*", raw):
            return rf"\mathrm{{{raw}}}", True, [], []

    local_syms: List[str] = []
    local_base: List[str] = []
    rendered = mathml_to_latex(elem, local_syms, local_base, in_script=True)
    if _is_multi_letter_text_token(rendered):
        return rf"\mathrm{{{rendered}}}", True, [], []
    return rendered, False, local_syms, local_base


def mathml_to_latex(
    elem: ET.Element,
    symbols: List[str],
    base_symbols: List[str],
    in_script: bool = False,
) -> str:
    """Recursively convert a MathML element to LaTeX and collect symbols."""
    tag = local_name(elem.tag)

    if tag in ("math", "mrow", "mstyle", "mpadded", "mphantom", "maction", "menclose"):
        parts = [mathml_to_latex(child, symbols, base_symbols, in_script=in_script) for child in elem]
        parts = [p for p in parts if p != ""]
        if tag == "mphantom":
            return r"\phantom{" + " ".join(parts) + "}"
        return " ".join(parts)

    if tag == "semantics":
        for child in elem:
            ctag = local_name(child.tag)
            if ctag not in ("annotation", "annotation-xml"):
                return mathml_to_latex(child, symbols, base_symbols, in_script=in_script)
        return ""

    if tag == "mi":
        raw = (elem.text or "").strip()
        if not raw:
            return ""
        if in_script and _is_multi_letter_text_token(raw):
            return rf"\mathrm{{{raw}}}"
        if raw in FUNCTION_NAMES:
            if raw in ("argmin", "argmax", "diag", "Tr", "tr", "sgn", "sign", "erf", "erfc"):
                return r"\operatorname{" + raw + "}"
            return "\\" + raw if raw in {
                "sin", "cos", "tan", "cot", "sec", "csc",
                "arcsin", "arccos", "arctan", "sinh", "cosh", "tanh",
                "log", "ln", "lg", "exp", "lim", "limsup", "liminf",
                "min", "max", "sup", "inf", "det", "dim", "ker", "deg", "gcd", "Pr",
            } else r"\operatorname{" + raw + "}"
        latex = map_text(raw)
        if raw not in NON_VARIABLE_IDENTIFIERS and not re.fullmatch(r"[0-9.]+", raw):
            symbols.append(latex)
            base_symbols.append(latex)
        return latex

    if tag == "mn":
        return map_text((elem.text or "").strip())

    if tag == "mo":
        raw = (elem.text or "").strip()
        if not raw:
            return ""
        if raw == "{":
            return r"\{"
        if raw == "}":
            return r"\}"
        return map_text(raw)

    if tag == "mtext":
        raw = (elem.text or "").strip()
        if not raw:
            return ""
        if in_script and re.fullmatch(r"[A-Za-z][A-Za-z0-9_-]*", raw):
            return rf"\mathrm{{{raw}}}"
        return r"\text{" + raw + "}"

    if tag == "ms":
        raw = (elem.text or "").strip()
        return r'\text{"' + raw + '"}'

    if tag == "mspace":
        return r"\,"

    if tag == "mfrac":
        children = list(elem)
        num = mathml_to_latex(children[0], symbols, base_symbols, in_script=in_script) if len(children) > 0 else ""
        den = mathml_to_latex(children[1], symbols, base_symbols, in_script=in_script) if len(children) > 1 else ""
        if elem.attrib.get("linethickness") in ("0", "0px", "0pt"):
            return r"\binom{" + num + "}{" + den + "}"
        return r"\frac{" + num + "}{" + den + "}"

    if tag == "msqrt":
        parts = [mathml_to_latex(c, symbols, base_symbols, in_script=in_script) for c in elem]
        inner = " ".join(p for p in parts if p)
        return r"\sqrt{" + inner + "}"

    if tag == "mroot":
        children = list(elem)
        base = mathml_to_latex(children[0], symbols, base_symbols, in_script=in_script) if len(children) > 0 else ""
        idx = mathml_to_latex(children[1], symbols, base_symbols, in_script=in_script) if len(children) > 1 else ""
        if idx:
            return r"\sqrt[" + idx + "]{" + base + "}"
        return r"\sqrt{" + base + "}"

    if tag == "msub":
        children = list(elem)
        sub_syms_base: List[str] = []
        base_base_syms: List[str] = []
        base = mathml_to_latex(children[0], sub_syms_base, base_base_syms) if len(children) > 0 else ""
        if len(children) > 1:
            sub, _is_text, sub_syms_sub, sub_base_syms = _render_script_child(children[1])
        else:
            sub, sub_syms_sub, sub_base_syms = "", [], []
        res = f"{wrap_base_if_needed(base)}_{{{sub}}}"
        if base and base not in BIG_OPERATORS and not base.startswith(r"\operatorname") and len(sub_syms_base) > 0:
            symbols.append(res)
            base_symbols.extend(base_base_syms)
        else:
            symbols.extend(sub_syms_base)
            symbols.extend(sub_syms_sub)
            base_symbols.extend(base_base_syms)
            base_symbols.extend(sub_base_syms)
        return res

    if tag == "msup":
        children = list(elem)
        base_syms_local: List[str] = []
        base_base_syms: List[str] = []
        base = mathml_to_latex(children[0], base_syms_local, base_base_syms) if len(children) > 0 else ""
        if len(children) > 1:
            sup, is_text_sup, sup_syms_local, sup_base_syms = _render_script_child(children[1])
        else:
            sup, is_text_sup, sup_syms_local, sup_base_syms = "", False, [], []
        res = f"{wrap_base_if_needed(base)}^{{{sup}}}"
        if is_text_sup and base and base not in BIG_OPERATORS and not base.startswith(r"\operatorname") and len(base_syms_local) > 0:
            symbols.append(res)
            base_symbols.extend(base_base_syms)
        else:
            symbols.extend(base_syms_local)
            symbols.extend(sup_syms_local)
            base_symbols.extend(base_base_syms)
            base_symbols.extend(sup_base_syms)
        return res

    if tag == "msubsup":
        children = list(elem)
        sub_syms_base: List[str] = []
        base_base_syms: List[str] = []
        base = mathml_to_latex(children[0], sub_syms_base, base_base_syms) if len(children) > 0 else ""
        if len(children) > 1:
            sub, _is_text_sub, sub_syms_sub, sub_base_syms = _render_script_child(children[1])
        else:
            sub, sub_syms_sub, sub_base_syms = "", [], []
        if len(children) > 2:
            sup, is_text_sup, sub_syms_sup, sup_base_syms = _render_script_child(children[2])
        else:
            sup, is_text_sup, sub_syms_sup, sup_base_syms = "", False, [], []
        res = f"{wrap_base_if_needed(base)}_{{{sub}}}^{{{sup}}}"
        if base and base not in BIG_OPERATORS and not base.startswith(r"\operatorname") and len(sub_syms_base) > 0:
            if is_text_sup:
                symbols.append(res)
            else:
                symbols.append(f"{wrap_base_if_needed(base)}_{{{sub}}}")
                symbols.extend(sub_syms_sup)
                base_symbols.extend(sup_base_syms)
            base_symbols.extend(base_base_syms)
        else:
            symbols.extend(sub_syms_base)
            symbols.extend(sub_syms_sub)
            symbols.extend(sub_syms_sup)
            base_symbols.extend(base_base_syms)
            base_symbols.extend(sub_base_syms)
            base_symbols.extend(sup_base_syms)
        return res

    if tag == "mover":
        children = list(elem)
        sub_syms_base: List[str] = []
        base = mathml_to_latex(children[0], sub_syms_base, base_symbols) if len(children) > 0 else ""
        over_raw = _element_text(children[1]) if len(children) > 1 else ""
        accent = ACCENT_MAP.get(over_raw)
        if accent:
            res = f"{accent}{{{base}}}"
            if sub_syms_base:
                symbols.append(res)
            return res
        over = mathml_to_latex(children[1], symbols, base_symbols) if len(children) > 1 else ""
        symbols.extend(sub_syms_base)
        return r"\overset{" + over + "}{" + base + "}"

    if tag == "munder":
        children = list(elem)
        base = mathml_to_latex(children[0], symbols, base_symbols) if len(children) > 0 else ""
        under = mathml_to_latex(children[1], symbols, base_symbols) if len(children) > 1 else ""
        if base in BIG_OPERATORS:
            return f"{base}_{{{under}}}"
        return r"\underset{" + under + "}{" + base + "}"

    if tag == "munderover":
        children = list(elem)
        base = mathml_to_latex(children[0], symbols, base_symbols) if len(children) > 0 else ""
        under = mathml_to_latex(children[1], symbols, base_symbols) if len(children) > 1 else ""
        over = mathml_to_latex(children[2], symbols, base_symbols) if len(children) > 2 else ""
        if base in BIG_OPERATORS:
            return f"{base}_{{{under}}}^{{{over}}}"
        return r"\underset{" + under + r"}{\overset{" + over + "}{" + base + "}}"

    if tag == "mfenced":
        open_ch = elem.attrib.get("open", "(")
        close_ch = elem.attrib.get("close", ")")
        seps = elem.attrib.get("separators", ",")
        children = list(elem)
        if open_ch == "{" and close_ch == "" and len(children) == 1 and local_name(children[0].tag) == "mtable":
            rows = _mtable_rows(children[0], symbols, base_symbols)
            return r"\begin{cases} " + r" \\ ".join(rows) + r" \end{cases}"
        rendered = [mathml_to_latex(c, symbols, base_symbols, in_script=in_script) for c in children]
        if len(rendered) <= 1:
            inner = rendered[0] if rendered else ""
        else:
            sep_chars = [ch for ch in seps if not ch.isspace()] or [","]
            buf: List[str] = []
            for idx, item in enumerate(rendered):
                buf.append(item)
                if idx < len(rendered) - 1:
                    s_ch = sep_chars[min(idx, len(sep_chars) - 1)]
                    buf.append(map_text(s_ch))
            inner = " ".join(buf)
        return r"\left" + escape_fence(open_ch, True) + " " + inner + " " + r"\right" + escape_fence(close_ch, False)

    if tag == "mtable":
        rows = _mtable_rows(elem, symbols, base_symbols)
        return r"\begin{matrix} " + r" \\ ".join(rows) + r" \end{matrix}"

    if tag in ("mtr", "mlabeledtr"):
        cells = [mathml_to_latex(c, symbols, base_symbols) for c in elem if local_name(c.tag) == "mtd"]
        return " & ".join(cells)

    if tag == "mtd":
        parts = [mathml_to_latex(c, symbols, base_symbols) for c in elem]
        return " ".join(p for p in parts if p)

    if tag == "mmultiscripts":
        children = list(elem)
        if not children:
            return ""
        base_syms_local: List[str] = []
        base_base_syms: List[str] = []
        base = mathml_to_latex(children[0], base_syms_local, base_base_syms)
        post_parts: List[str] = []
        pre_parts: List[str] = []
        in_pre = False
        idx = 1
        while idx < len(children):
            if local_name(children[idx].tag) == "mprescripts":
                in_pre = True
                idx += 1
                continue
            sub_str = "" if local_name(children[idx].tag) == "none" else _render_script_child(children[idx])[0]
            sup_str = ""
            if idx + 1 < len(children) and local_name(children[idx + 1].tag) != "mprescripts":
                sup_str = "" if local_name(children[idx + 1].tag) == "none" else _render_script_child(children[idx + 1])[0]
                idx += 2
            else:
                idx += 1
            frag = (f"_{{{sub_str}}}" if sub_str else "") + (f"^{{{sup_str}}}" if sup_str else "")
            if in_pre:
                pre_parts.append(frag)
            else:
                post_parts.append(frag)
        prefix = "{}" + "".join(pre_parts) if pre_parts else ""
        res = f"{prefix}{wrap_base_if_needed(base)}{''.join(post_parts)}"
        if base_syms_local:
            symbols.append(res)
            base_symbols.extend(base_base_syms)
        return res

    children = list(elem)
    if children:
        parts = [mathml_to_latex(c, symbols, base_symbols, in_script=in_script) for c in children]
        return " ".join(p for p in parts if p)
    return map_text((elem.text or "").strip())


def _mtable_rows(table_elem: ET.Element, symbols: List[str], base_symbols: List[str]) -> List[str]:
    rows: List[str] = []
    for child in table_elem:
        ctag = local_name(child.tag)
        if ctag in ("mtr", "mlabeledtr"):
            mtds = [c for c in child if local_name(c.tag) == "mtd"]
            if ctag == "mlabeledtr" and len(mtds) > 1:
                mtds = mtds[1:]
            cells = [mathml_to_latex(td, symbols, base_symbols) for td in mtds]
            rows.append(" & ".join(cells))
    return rows


def check_latex_balance(latex: str) -> Tuple[bool, List[str]]:
    """Check balanced {}, (), [], and \\left/\\right delimiters in LaTeX."""
    errors: List[str] = []
    left_count = len(re.findall(r"\\left(?![A-Za-z])", latex))
    right_count = len(re.findall(r"\\right(?![A-Za-z])", latex))
    if left_count != right_count:
        errors.append(f"Unbalanced \\left ({left_count}) vs \\right ({right_count})")

    cleaned = re.sub(r"\\left\s*[\(\[\{\|\.]|\\right\s*[\)\]\}\|\.]", "", latex)
    cleaned = re.sub(r"\\[\{\}\(\)\[\]]", "", cleaned)

    stack: List[str] = []
    pairs = {"}": "{", ")": "(", "]": "["}
    for ch in cleaned:
        if ch in "{([":
            stack.append(ch)
        elif ch in "})]":
            if not stack or stack[-1] != pairs[ch]:
                errors.append(f"Unmatched closing delimiter '{ch}'")
                break
            stack.pop()
    if stack:
        errors.append(f"Unclosed opening delimiter(s): {''.join(stack)}")

    return (len(errors) == 0), errors


def _dedupe_preserve_order(items: Sequence[str]) -> List[str]:
    seen: Set[str] = set()
    out: List[str] = []
    for item in items:
        norm = normalize_symbol(item)
        if norm and norm not in seen:
            seen.add(norm)
            out.append(item)
    return out


# ---------------------------------------------------------------------------
# Subcommand 1: parse-mathml
# ---------------------------------------------------------------------------

def parse_mathml_file(xml_path: Path) -> Dict[str, Any]:
    if not xml_path.exists():
        return {
            "source_file": str(xml_path),
            "status": "file_not_found",
            "formula_count": 0,
            "formulas": [],
            "all_symbols": [],
            "warnings": [f"XML file not found: {xml_path}"],
        }

    if xml_path.is_dir():
        return {
            "source_file": str(xml_path),
            "status": "read_error",
            "formula_count": 0,
            "formulas": [],
            "all_symbols": [],
            "warnings": [f"XML path is a directory, not a file: {xml_path}"],
        }

    try:
        raw_text = xml_path.read_text(encoding="utf-8", errors="replace").strip()
    except OSError as exc:
        return {
            "source_file": str(xml_path),
            "status": "read_error",
            "formula_count": 0,
            "formulas": [],
            "all_symbols": [],
            "warnings": [f"XML file could not be read: {exc}"],
        }
    if not raw_text:
        return {
            "source_file": str(xml_path),
            "status": "empty_file",
            "formula_count": 0,
            "formulas": [],
            "all_symbols": [],
            "warnings": ["XML file is empty."],
        }

    try:
        root = ET.fromstring(raw_text)
    except ET.ParseError as exc:
        return {
            "source_file": str(xml_path),
            "status": "xml_parse_error",
            "formula_count": 0,
            "formulas": [],
            "all_symbols": [],
            "warnings": [f"XML parse error: {exc}"],
        }

    formulas: List[Dict[str, Any]] = []
    warnings: List[str] = []
    global_symbols: List[str] = []
    formula_xrefs: List[Dict[str, Any]] = []

    def _has_bounds_construct(latex_str: str) -> bool:
        return bool(re.search(r"\\(int|sum|prod|lim|bigcup|bigcap)_|\\mathbb\{E\}", latex_str))

    def build_xpath(parent_path: str, tag: str, index: int, elem_id: Optional[str]) -> str:
        seg = f"{tag}[{index}]"
        if elem_id:
            seg += f"[@id='{elem_id}']"
        return f"{parent_path}/{seg}"

    def extract_from_container(elem: ET.Element, container_tag: str, xpath: str) -> None:
        container_id = get_elem_id(elem)
        label_text: Optional[str] = None
        for child in elem:
            if local_name(child.tag) == "label":
                label_text = _element_text(child) or None
                break

        math_elems = [e for e in elem.iter() if local_name(e.tag) == "math"]
        tex_elems = [e for e in elem.iter() if local_name(e.tag) == "tex-math"]

        if math_elems:
            for m_idx, m_elem in enumerate(math_elems, start=1):
                syms: List[str] = []
                base_syms: List[str] = []
                latex = re.sub(r"\s+", " ", mathml_to_latex(m_elem, syms, base_syms)).strip()
                bal_ok, bal_errs = check_latex_balance(latex)
                dedup_syms = _dedupe_preserve_order(syms)
                dedup_base = _dedupe_preserve_order(base_syms)
                global_symbols.extend(dedup_syms)

                math_id = get_elem_id(m_elem)
                fid = container_id or math_id or f"formula_{len(formulas) + 1}"
                if len(math_elems) > 1 and container_id:
                    fid = f"{container_id}_m{m_idx}"

                formulas.append({
                    "formula_id": fid,
                    "container_id": container_id,
                    "math_id": math_id,
                    "label": label_text,
                    "container_tag": container_tag,
                    "xpath": xpath,
                    "source_file": str(xml_path),
                    "representation": "mathml",
                    "tex_math_present": bool(tex_elems),
                    "latex": latex,
                    "symbols": dedup_syms,
                    "base_symbols": dedup_base,
                    "has_bounds": _has_bounds_construct(latex),
                    "balance_ok": bal_ok,
                    "balance_errors": bal_errs,
                })
        elif tex_elems:
            tex_text = _element_text(tex_elems[0])
            bal_ok, bal_errs = check_latex_balance(tex_text)
            fid = container_id or f"formula_{len(formulas) + 1}"
            formulas.append({
                "formula_id": fid,
                "container_id": container_id,
                "math_id": None,
                "label": label_text,
                "container_tag": container_tag,
                "xpath": xpath,
                "source_file": str(xml_path),
                "representation": "tex-math",
                "tex_math_present": True,
                "latex": tex_text,
                "symbols": [],
                "base_symbols": [],
                "has_bounds": _has_bounds_construct(tex_text),
                "balance_ok": bal_ok,
                "balance_errors": bal_errs,
            })
        else:
            warnings.append(f"Empty formula container at {xpath} (id={container_id})")

    def walk(elem: ET.Element, current_xpath: str) -> None:
        tag = local_name(elem.tag)
        if tag == "xref":
            ref_type = (elem.attrib.get("ref-type") or "").strip().lower()
            rid = (elem.attrib.get("rid") or "").strip()
            if rid and ref_type in ("disp-formula", "formula", "equation", "eq"):
                formula_xrefs.append({
                    "rid": rid,
                    "text": _element_text(elem),
                    "xpath": current_xpath,
                })
        if tag in ("disp-formula", "inline-formula"):
            extract_from_container(elem, tag, current_xpath)
            return
        if tag == "math":
            syms: List[str] = []
            base_syms: List[str] = []
            latex = re.sub(r"\s+", " ", mathml_to_latex(elem, syms, base_syms)).strip()
            bal_ok, bal_errs = check_latex_balance(latex)
            dedup_syms = _dedupe_preserve_order(syms)
            dedup_base = _dedupe_preserve_order(base_syms)
            global_symbols.extend(dedup_syms)
            math_id = get_elem_id(elem)
            fid = math_id or f"formula_{len(formulas) + 1}"
            formulas.append({
                "formula_id": fid,
                "container_id": None,
                "math_id": math_id,
                "label": None,
                "container_tag": "math",
                "xpath": current_xpath,
                "source_file": str(xml_path),
                "representation": "mathml",
                "tex_math_present": False,
                "latex": latex,
                "symbols": dedup_syms,
                "base_symbols": dedup_base,
                "has_bounds": _has_bounds_construct(latex),
                "balance_ok": bal_ok,
                "balance_errors": bal_errs,
            })
            return

        tag_counts: Dict[str, int] = {}
        for child in elem:
            ctag = local_name(child.tag)
            tag_counts[ctag] = tag_counts.get(ctag, 0) + 1
            child_xpath = build_xpath(current_xpath, ctag, tag_counts[ctag], get_elem_id(child))
            walk(child, child_xpath)

    root_tag = local_name(root.tag)
    root_xpath = build_xpath("", root_tag, 1, get_elem_id(root))
    walk(root, root_xpath)

    equation_index: Dict[str, Optional[str]] = {}
    duplicate_formula_ids: List[str] = []
    seen_labels: Dict[str, str] = {}
    duplicate_labels: List[str] = []
    for f in formulas:
        fid = f["formula_id"]
        lbl = f.get("label")
        if fid in equation_index:
            duplicate_formula_ids.append(fid)
        equation_index[fid] = lbl
        if f.get("container_id") and f["container_id"] not in equation_index:
            equation_index[f["container_id"]] = lbl
        if lbl:
            if lbl in seen_labels and seen_labels[lbl] != fid:
                duplicate_labels.append(lbl)
            else:
                seen_labels[lbl] = fid

    dangling_xml_xrefs = [
        xr for xr in formula_xrefs if xr["rid"] not in equation_index
    ]
    if duplicate_formula_ids:
        warnings.append(f"Duplicate formula IDs detected: {duplicate_formula_ids}")
    if duplicate_labels:
        warnings.append(f"Duplicate equation labels detected: {duplicate_labels}")
    if dangling_xml_xrefs:
        warnings.append(
            f"Dangling XML formula cross-references: {[x['rid'] for x in dangling_xml_xrefs]}"
        )

    status = "ok" if formulas else "no_formulas_found"
    if not formulas:
        warnings.append("No MathML or JATS formula nodes found in XML.")

    return {
        "source_file": str(xml_path),
        "status": status,
        "formula_count": len(formulas),
        "formulas": formulas,
        "equation_index": equation_index,
        "formula_xrefs": formula_xrefs,
        "dangling_xml_xrefs": dangling_xml_xrefs,
        "duplicate_formula_ids": duplicate_formula_ids,
        "duplicate_labels": duplicate_labels,
        "all_symbols": _dedupe_preserve_order(global_symbols),
        "warnings": warnings,
    }


# ---------------------------------------------------------------------------
# Subcommand 2: check-vars
# ---------------------------------------------------------------------------

def check_variables(formulas_data: Any, vars_data: Any) -> Dict[str, Any]:
    formula_symbols: List[str] = []
    if isinstance(formulas_data, dict):
        if "formulas" in formulas_data and isinstance(formulas_data["formulas"], list):
            for f in formulas_data["formulas"]:
                if isinstance(f, dict):
                    formula_symbols.extend(f.get("symbols", []))
        elif "all_symbols" in formulas_data and isinstance(formulas_data["all_symbols"], list):
            formula_symbols.extend(formulas_data["all_symbols"])
        elif "symbols" in formulas_data and isinstance(formulas_data["symbols"], list):
            formula_symbols.extend(formulas_data["symbols"])
    elif isinstance(formulas_data, list):
        for f in formulas_data:
            if isinstance(f, dict):
                formula_symbols.extend(f.get("symbols", []))
            elif isinstance(f, str):
                formula_symbols.append(f)

    formula_symbols = _dedupe_preserve_order(formula_symbols)

    if isinstance(vars_data, dict) and isinstance(vars_data.get("variables"), list):
        var_entries = vars_data["variables"]
    elif isinstance(vars_data, list):
        var_entries = vars_data
    else:
        return {
            "passed": False,
            "error": "Variable table must be a JSON list or an object with a 'variables' list.",
        }

    var_by_norm: Dict[str, Dict[str, Any]] = {}
    duplicate_symbols: List[str] = []
    invalid_provenance: List[Dict[str, Any]] = []
    ungrounded_explicit: List[Dict[str, Any]] = []
    missing_definition: List[Dict[str, Any]] = []
    missing_units: List[str] = []
    missing_domain: List[str] = []
    units_provenance_unstated: List[str] = []
    domain_provenance_unstated: List[str] = []
    invalid_units_provenance: List[Dict[str, Any]] = []
    invalid_domain_provenance: List[Dict[str, Any]] = []
    inconsistent_provenance_axes: List[Dict[str, Any]] = []
    provenance_counts: Dict[str, int] = {p: 0 for p in sorted(VALID_PROVENANCES)}
    units_provenance_counts: Dict[str, int] = {p: 0 for p in sorted(VALID_UNITS_PROVENANCES)}
    domain_provenance_counts: Dict[str, int] = {p: 0 for p in sorted(VALID_DOMAIN_PROVENANCES)}

    def _is_unreported(value: Any) -> bool:
        return isinstance(value, str) and value.strip().lower() in ("", "unreported", "none", "null", "n/a")

    for idx, entry in enumerate(var_entries):
        if not isinstance(entry, dict):
            invalid_provenance.append({"index": idx, "reason": "Entry is not a JSON object"})
            continue
        sym = str(entry.get("symbol", "")).strip()
        if not sym:
            invalid_provenance.append({"index": idx, "reason": "Missing 'symbol' field"})
            continue
        norm = normalize_symbol(sym)
        if norm in var_by_norm:
            duplicate_symbols.append(sym)
        var_by_norm[norm] = entry

        prov = entry.get("provenance")
        if prov not in VALID_PROVENANCES:
            invalid_provenance.append({
                "symbol": sym,
                "provenance": prov,
                "allowed": sorted(VALID_PROVENANCES),
            })
        else:
            provenance_counts[prov] += 1

        locator = entry.get("source_locator")
        definition = entry.get("definition")
        units_val = entry.get("units")
        if not isinstance(units_val, str) or not units_val.strip():
            missing_units.append(sym)
        domain_val = entry.get("range_or_domain") if "range_or_domain" in entry else entry.get("domain")
        if not isinstance(domain_val, str) or not domain_val.strip():
            missing_domain.append(sym)

        units_prov = entry.get("units_provenance")
        if units_prov is not None:
            if units_prov not in VALID_UNITS_PROVENANCES:
                invalid_units_provenance.append({
                    "symbol": sym,
                    "units_provenance": units_prov,
                    "allowed": sorted(VALID_UNITS_PROVENANCES),
                })
            else:
                units_provenance_counts[units_prov] += 1
        elif isinstance(units_val, str) and units_val.strip() and not _is_unreported(units_val):
            units_provenance_unstated.append(sym)

        domain_prov = entry.get("domain_provenance")
        if domain_prov is not None:
            if domain_prov not in VALID_DOMAIN_PROVENANCES:
                invalid_domain_provenance.append({
                    "symbol": sym,
                    "domain_provenance": domain_prov,
                    "allowed": sorted(VALID_DOMAIN_PROVENANCES),
                })
            else:
                domain_provenance_counts[domain_prov] += 1
        elif isinstance(domain_val, str) and domain_val.strip() and not _is_unreported(domain_val):
            domain_provenance_unstated.append(sym)

        if units_prov == "explicit_source_definition" and _is_unreported(units_val):
            inconsistent_provenance_axes.append({
                "symbol": sym,
                "axis": "units",
                "reason": "units_provenance says explicit_source_definition but units is unreported/empty",
            })
        if domain_prov == "explicit_source_definition" and _is_unreported(domain_val):
            inconsistent_provenance_axes.append({
                "symbol": sym,
                "axis": "domain",
                "reason": "domain_provenance says explicit_source_definition but range_or_domain is unreported/empty",
            })

        if prov == "explicit_source_definition":
            if not isinstance(locator, str) or not locator.strip():
                ungrounded_explicit.append({
                    "symbol": sym,
                    "reason": "explicit_source_definition requires a non-empty source_locator",
                })
            if not isinstance(definition, str) or not definition.strip():
                missing_definition.append({
                    "symbol": sym,
                    "reason": "explicit_source_definition requires a non-empty definition",
                })
        elif prov == "context_inferred":
            if not isinstance(definition, str) or not definition.strip():
                missing_definition.append({
                    "symbol": sym,
                    "reason": "context_inferred requires a non-empty definition explaining the inference",
                })

    missing_symbols: List[str] = []
    covered_count = 0
    formula_norm_set: Set[str] = set()
    for sym in formula_symbols:
        norm = normalize_symbol(sym)
        formula_norm_set.add(norm)
        if norm in var_by_norm:
            covered_count += 1
        else:
            missing_symbols.append(sym)

    unused_variables = [
        entry.get("symbol")
        for norm, entry in var_by_norm.items()
        if formula_norm_set and norm not in formula_norm_set
    ]

    total_formula_syms = len(formula_symbols)
    coverage_ratio = (covered_count / total_formula_syms) if total_formula_syms > 0 else 1.0

    warnings: List[str] = []
    if missing_units:
        warnings.append(
            f"Symbols lacking explicit 'units' (use SI/natural unit, 'dimensionless', or 'unreported'): {missing_units}"
        )
    if missing_domain:
        warnings.append(
            f"Symbols lacking 'range_or_domain' (use explicit bounds or 'unreported'): {missing_domain}"
        )
    if units_provenance_unstated:
        warnings.append(
            f"Symbols with units but no 'units_provenance' tag (explicit_source_definition | "
            f"dimensionally_inferred | context_inferred | unreported_in_source): {units_provenance_unstated}"
        )
    if domain_provenance_unstated:
        warnings.append(
            f"Symbols with a domain but no 'domain_provenance' tag (explicit_source_definition | inferred | "
            f"unreported_in_source): {domain_provenance_unstated}"
        )

    passed = (
        len(missing_symbols) == 0
        and len(invalid_provenance) == 0
        and len(ungrounded_explicit) == 0
        and len(missing_definition) == 0
        and len(duplicate_symbols) == 0
        and len(invalid_units_provenance) == 0
        and len(invalid_domain_provenance) == 0
        and len(inconsistent_provenance_axes) == 0
    )

    return {
        "passed": passed,
        "formula_symbol_count": total_formula_syms,
        "variable_entry_count": len(var_entries),
        "covered_symbol_count": covered_count,
        "coverage_ratio": round(coverage_ratio, 4),
        "provenance_counts": provenance_counts,
        "units_provenance_counts": units_provenance_counts,
        "domain_provenance_counts": domain_provenance_counts,
        "missing_symbols": missing_symbols,
        "invalid_provenance": invalid_provenance,
        "ungrounded_explicit_definitions": ungrounded_explicit,
        "missing_definitions": missing_definition,
        "duplicate_symbols": duplicate_symbols,
        "unused_variables": unused_variables,
        "missing_units": missing_units,
        "missing_domain": missing_domain,
        "units_provenance_unstated": units_provenance_unstated,
        "domain_provenance_unstated": domain_provenance_unstated,
        "invalid_units_provenance": invalid_units_provenance,
        "invalid_domain_provenance": invalid_domain_provenance,
        "inconsistent_provenance_axes": inconsistent_provenance_axes,
        "warnings": warnings,
    }


# ---------------------------------------------------------------------------
# Subcommand 3: verify-numeric (Safe AST Evaluator + Dimensional/Unit Checker)
# ---------------------------------------------------------------------------

SAFE_MATH_FUNCS: Dict[str, Any] = {
    "sqrt": math.sqrt,
    "exp": math.exp,
    "log": math.log,
    "log10": math.log10,
    "log2": math.log2,
    "sin": math.sin,
    "cos": math.cos,
    "tan": math.tan,
    "abs": abs,
    "fabs": math.fabs,
    "pow": pow,
    "min": min,
    "max": max,
}

SAFE_MATH_CONSTS: Dict[str, float] = {
    "pi": math.pi,
    "e": math.e,
}

SAFE_BINOPS = {
    ast.Add: lambda a, b: a + b,
    ast.Sub: lambda a, b: a - b,
    ast.Mult: lambda a, b: a * b,
    ast.Div: lambda a, b: a / b,
    ast.Pow: lambda a, b: a ** b,
}

SAFE_UNARYOPS = {
    ast.UAdd: lambda a: +a,
    ast.USub: lambda a: -a,
}

# Unit registry: unit_token -> (scale_to_SI_base, dimension_vector)
UNIT_TABLE: Dict[str, Tuple[float, Dict[str, float]]] = {
    # Dimensionless & ratios
    "1": (1.0, {}),
    "dimensionless": (1.0, {}),
    "unitless": (1.0, {}),
    "none": (1.0, {}),
    "ratio": (1.0, {}),
    "%": (1e-2, {}),
    "percent": (1e-2, {}),
    "ppm": (1e-6, {}),
    "ppb": (1e-9, {}),
    "rad": (1.0, {}),
    "deg": (math.pi / 180.0, {}),
    # Length (L)
    "m": (1.0, {"L": 1.0}),
    "km": (1e3, {"L": 1.0}),
    "cm": (1e-2, {"L": 1.0}),
    "mm": (1e-3, {"L": 1.0}),
    "um": (1e-6, {"L": 1.0}),
    "nm": (1e-9, {"L": 1.0}),
    "pm": (1e-12, {"L": 1.0}),
    "angstrom": (1e-10, {"L": 1.0}),
    # Time (T)
    "s": (1.0, {"T": 1.0}),
    "sec": (1.0, {"T": 1.0}),
    "ms": (1e-3, {"T": 1.0}),
    "us": (1e-6, {"T": 1.0}),
    "ns": (1e-9, {"T": 1.0}),
    "min": (60.0, {"T": 1.0}),
    "h": (3600.0, {"T": 1.0}),
    "hr": (3600.0, {"T": 1.0}),
    "day": (86400.0, {"T": 1.0}),
    # Mass (M)
    "kg": (1.0, {"M": 1.0}),
    "g": (1e-3, {"M": 1.0}),
    "mg": (1e-6, {"M": 1.0}),
    "ug": (1e-9, {"M": 1.0}),
    # Temperature (Theta)
    "K": (1.0, {"Theta": 1.0}),
    "degC": (1.0, {"degC": 1.0}),
    # Electric current (I) & electrical derived
    "A": (1.0, {"I": 1.0}),
    "mA": (1e-3, {"I": 1.0}),
    "uA": (1e-6, {"I": 1.0}),
    "V": (1.0, {"M": 1.0, "L": 2.0, "T": -3.0, "I": -1.0}),
    "mV": (1e-3, {"M": 1.0, "L": 2.0, "T": -3.0, "I": -1.0}),
    "kV": (1e3, {"M": 1.0, "L": 2.0, "T": -3.0, "I": -1.0}),
    "Ohm": (1.0, {"M": 1.0, "L": 2.0, "T": -3.0, "I": -2.0}),
    # Amount & volume & concentration
    "mol": (1.0, {"N": 1.0}),
    "mmol": (1e-3, {"N": 1.0}),
    "umol": (1e-6, {"N": 1.0}),
    "L": (1e-3, {"L": 3.0}),
    "mL": (1e-6, {"L": 3.0}),
    "uL": (1e-9, {"L": 3.0}),
    "M": (1e3, {"N": 1.0, "L": -3.0}),
    "mM": (1.0, {"N": 1.0, "L": -3.0}),
    "uM": (1e-3, {"N": 1.0, "L": -3.0}),
    # Frequency, Force, Energy, Power, Pressure
    "Hz": (1.0, {"T": -1.0}),
    "kHz": (1e3, {"T": -1.0}),
    "MHz": (1e6, {"T": -1.0}),
    "GHz": (1e9, {"T": -1.0}),
    "N": (1.0, {"M": 1.0, "L": 1.0, "T": -2.0}),
    "kN": (1e3, {"M": 1.0, "L": 1.0, "T": -2.0}),
    "mN": (1e-3, {"M": 1.0, "L": 1.0, "T": -2.0}),
    "J": (1.0, {"M": 1.0, "L": 2.0, "T": -2.0}),
    "kJ": (1e3, {"M": 1.0, "L": 2.0, "T": -2.0}),
    "MJ": (1e6, {"M": 1.0, "L": 2.0, "T": -2.0}),
    "mJ": (1e-3, {"M": 1.0, "L": 2.0, "T": -2.0}),
    "eV": (1.602176634e-19, {"M": 1.0, "L": 2.0, "T": -2.0}),
    "keV": (1.602176634e-16, {"M": 1.0, "L": 2.0, "T": -2.0}),
    "MeV": (1.602176634e-13, {"M": 1.0, "L": 2.0, "T": -2.0}),
    "cal": (4.184, {"M": 1.0, "L": 2.0, "T": -2.0}),
    "kcal": (4184.0, {"M": 1.0, "L": 2.0, "T": -2.0}),
    "W": (1.0, {"M": 1.0, "L": 2.0, "T": -3.0}),
    "kW": (1e3, {"M": 1.0, "L": 2.0, "T": -3.0}),
    "MW": (1e6, {"M": 1.0, "L": 2.0, "T": -3.0}),
    "mW": (1e-3, {"M": 1.0, "L": 2.0, "T": -3.0}),
    "uW": (1e-6, {"M": 1.0, "L": 2.0, "T": -3.0}),
    "Pa": (1.0, {"M": 1.0, "L": -1.0, "T": -2.0}),
    "kPa": (1e3, {"M": 1.0, "L": -1.0, "T": -2.0}),
    "MPa": (1e6, {"M": 1.0, "L": -1.0, "T": -2.0}),
    "GPa": (1e9, {"M": 1.0, "L": -1.0, "T": -2.0}),
    "bar": (1e5, {"M": 1.0, "L": -1.0, "T": -2.0}),
    "atm": (101325.0, {"M": 1.0, "L": -1.0, "T": -2.0}),
}

SUPERSCRIPT_TRANS = str.maketrans("⁰¹²³⁴⁵⁶⁷⁸⁹⁻", "0123456789-")


class UnsafeExpressionError(ValueError):
    """Raised when an expression uses disallowed AST syntax or calls."""


class UnitMismatchError(ValueError):
    """Raised when dimensional or unit-scale consistency fails."""


def _clean_dim(dim: Dict[str, float]) -> Dict[str, float]:
    return {k: round(v, 6) for k, v in dim.items() if abs(v) > 1e-9}


def _mul_unit(u1: Tuple[float, Dict[str, float]], u2: Tuple[float, Dict[str, float]]) -> Tuple[float, Dict[str, float]]:
    d = dict(u1[1])
    for k, v in u2[1].items():
        d[k] = d.get(k, 0.0) + v
    return (u1[0] * u2[0], _clean_dim(d))


def _div_unit(u1: Tuple[float, Dict[str, float]], u2: Tuple[float, Dict[str, float]]) -> Tuple[float, Dict[str, float]]:
    d = dict(u1[1])
    for k, v in u2[1].items():
        d[k] = d.get(k, 0.0) - v
    return (u1[0] / u2[0], _clean_dim(d))


def _pow_unit(u: Tuple[float, Dict[str, float]], exp: float) -> Tuple[float, Dict[str, float]]:
    d = {k: v * exp for k, v in u[1].items()}
    return (u[0] ** exp, _clean_dim(d))


def parse_unit_expr(unit_str: str) -> Tuple[float, Dict[str, float]]:
    """Parse a scientific unit expression (e.g. 'kg*m/s^2', 'm/s', 'kJ/(mol*K)') into (scale, dim_vec)."""
    s = unit_str.strip()
    if not s or s.lower() in ("dimensionless", "unitless", "none", "1", "ratio"):
        return (1.0, {})

    # Normalize unicode symbols and superscripts
    s = s.replace("µ", "u").replace("μ", "u").replace("Ω", "Ohm").replace("Å", "angstrom")
    s = s.replace("°C", "degC").replace("°", "deg").replace("·", "*").replace("⋅", "*").replace("−", "-")
    s = re.sub(r"([⁰¹²³⁴⁵⁶⁷⁸⁹⁻]+)", lambda m: "^" + m.group(1).translate(SUPERSCRIPT_TRANS), s)
    s = s.replace("**", "^")

    token_re = re.compile(r"\s*([A-Za-z%][A-Za-z0-9_]*|[0-9]+(?:\.[0-9]+)?|[*/^()])\s*")
    pos = 0
    tokens: List[str] = []
    while pos < len(s):
        m = token_re.match(s, pos)
        if not m:
            raise ValueError(f"Cannot parse unit token near {s[pos:]!r} in {unit_str!r}")
        tokens.append(m.group(1))
        pos = m.end()

    # Insert implicit '*' between adjacent unit atoms (e.g. 'm s^-1')
    expanded: List[str] = []
    for tok in tokens:
        if expanded:
            prev = expanded[-1]
            prev_is_atom = prev not in ("*", "/", "^", "(")
            curr_is_atom = tok not in ("*", "/", "^", ")")
            if prev_is_atom and curr_is_atom:
                expanded.append("*")
        expanded.append(tok)

    idx = 0

    def parse_prod() -> Tuple[float, Dict[str, float]]:
        nonlocal idx
        val = parse_pow()
        while idx < len(expanded) and expanded[idx] in ("*", "/"):
            op = expanded[idx]
            idx += 1
            rhs = parse_pow()
            val = _mul_unit(val, rhs) if op == "*" else _div_unit(val, rhs)
        return val

    def parse_pow() -> Tuple[float, Dict[str, float]]:
        nonlocal idx
        val = parse_atom()
        if idx < len(expanded) and expanded[idx] == "^":
            idx += 1
            sign = 1.0
            if idx < len(expanded) and expanded[idx] == "-":
                sign = -1.0
                idx += 1
            if idx >= len(expanded):
                raise ValueError(f"Missing exponent in unit {unit_str!r}")
            exp_tok = expanded[idx]
            idx += 1
            exp_val = sign * float(exp_tok)
            val = _pow_unit(val, exp_val)
        return val

    def parse_atom() -> Tuple[float, Dict[str, float]]:
        nonlocal idx
        if idx >= len(expanded):
            raise ValueError(f"Unexpected end of unit expression {unit_str!r}")
        tok = expanded[idx]
        if tok == "(":
            idx += 1
            val = parse_prod()
            if idx >= len(expanded) or expanded[idx] != ")":
                raise ValueError(f"Unclosed '(' in unit {unit_str!r}")
            idx += 1
            return val
        idx += 1
        if re.fullmatch(r"[0-9]+(?:\.[0-9]+)?", tok):
            return (float(tok), {})
        if tok in UNIT_TABLE:
            return UNIT_TABLE[tok]
        if tok.lower() in UNIT_TABLE:
            return UNIT_TABLE[tok.lower()]
        # Unknown custom unit token gets its own orthogonal dimension
        return (1.0, {tok: 1.0})

    # Support negative exponent token like '-1' directly after '^'
    # Re-tokenize if '-' appeared inside exponent
    if "-" in s:
        token_re_neg = re.compile(r"\s*([A-Za-z%][A-Za-z0-9_]*|-?[0-9]+(?:\.[0-9]+)?|[*/^()])\s*")
        pos = 0
        tokens = []
        while pos < len(s):
            m = token_re_neg.match(s, pos)
            if not m:
                raise ValueError(f"Cannot parse unit token near {s[pos:]!r} in {unit_str!r}")
            tokens.append(m.group(1))
            pos = m.end()
        expanded = []
        for tok in tokens:
            if expanded:
                prev = expanded[-1]
                prev_is_atom = prev not in ("*", "/", "^", "(")
                curr_is_atom = tok not in ("*", "/", "^", ")")
                if prev_is_atom and curr_is_atom:
                    expanded.append("*")
            expanded.append(tok)

    result = parse_prod()
    if idx != len(expanded):
        raise ValueError(f"Trailing tokens in unit expression {unit_str!r}")
    return result


def compare_units(u1_str: str, u2_str: str) -> Tuple[bool, Optional[str], Optional[float]]:
    """Compare two unit strings. Returns (is_consistent, mismatch_reason, scale_ratio)."""
    u1 = parse_unit_expr(u1_str)
    u2 = parse_unit_expr(u2_str)
    if u1[1] != u2[1]:
        return False, f"Incompatible dimensions: '{u1_str}' ({u1[1]}) vs '{u2_str}' ({u2[1]})", None
    ratio = u1[0] / u2[0] if u2[0] != 0 else float("inf")
    if not math.isclose(u1[0], u2[0], rel_tol=1e-6, abs_tol=1e-15):
        return False, f"Unit scale mismatch: '{u1_str}' vs '{u2_str}' (scale ratio {ratio:g})", ratio
    return True, None, 1.0


def _eval_ast_units(
    node: ast.AST,
    unit_env: Dict[str, Tuple[float, Dict[str, float]]],
    num_env: Dict[str, float],
) -> Tuple[float, Dict[str, float]]:
    if isinstance(node, ast.Expression):
        return _eval_ast_units(node.body, unit_env, num_env)
    if isinstance(node, ast.Constant):
        return (1.0, {})
    if isinstance(node, ast.Name):
        if node.id in unit_env:
            return unit_env[node.id]
        return (1.0, {})
    if isinstance(node, ast.UnaryOp):
        return _eval_ast_units(node.operand, unit_env, num_env)
    if isinstance(node, ast.BinOp):
        left = _eval_ast_units(node.left, unit_env, num_env)
        right = _eval_ast_units(node.right, unit_env, num_env)
        if isinstance(node.op, (ast.Add, ast.Sub)):
            if left[1] != right[1]:
                raise UnitMismatchError(
                    f"Cannot add/subtract incompatible dimensions: {left[1]} vs {right[1]}"
                )
            if left[1] and not math.isclose(left[0], right[0], rel_tol=1e-6, abs_tol=1e-15):
                raise UnitMismatchError(
                    f"Additive unit scale mismatch (ratio {left[0] / right[0]:g}) without explicit conversion"
                )
            return left
        if isinstance(node.op, ast.Mult):
            return _mul_unit(left, right)
        if isinstance(node.op, ast.Div):
            return _div_unit(left, right)
        if isinstance(node.op, ast.Pow):
            if right[1]:
                raise UnitMismatchError(f"Exponent must be dimensionless, got {right[1]}")
            exp_val = _eval_ast_node(node.right, num_env)
            return _pow_unit(left, exp_val)
    if isinstance(node, ast.Call) and isinstance(node.func, ast.Name):
        fn = node.func.id
        arg_units = [_eval_ast_units(a, unit_env, num_env) for a in node.args]
        if fn == "sqrt":
            return _pow_unit(arg_units[0], 0.5)
        if fn in ("abs", "fabs"):
            return arg_units[0]
        if fn == "pow" and len(arg_units) == 2:
            if arg_units[1][1]:
                raise UnitMismatchError(f"Exponent must be dimensionless, got {arg_units[1][1]}")
            exp_val = _eval_ast_node(node.args[1], num_env)
            return _pow_unit(arg_units[0], exp_val)
        if fn in ("min", "max") and arg_units:
            first = arg_units[0]
            for other in arg_units[1:]:
                if first[1] != other[1] or not math.isclose(first[0], other[0], rel_tol=1e-6, abs_tol=1e-15):
                    raise UnitMismatchError(f"Incompatible units in {fn}(): {first} vs {other}")
            return first
        if fn in ("exp", "log", "log10", "log2", "sin", "cos", "tan"):
            if arg_units and arg_units[0][1]:
                raise UnitMismatchError(f"Function '{fn}' requires dimensionless argument, got {arg_units[0][1]}")
            return (1.0, {})
    return (1.0, {})


def _collect_ast_names(node: ast.AST) -> Set[str]:
    names: Set[str] = set()
    for child in ast.walk(node):
        if isinstance(child, ast.Name):
            names.add(child.id)
    return names


def _eval_ast_node(node: ast.AST, env: Dict[str, float]) -> float:
    if isinstance(node, ast.Expression):
        return _eval_ast_node(node.body, env)
    if isinstance(node, ast.Constant):
        if isinstance(node.value, (int, float)) and not isinstance(node.value, bool):
            return float(node.value)
        raise UnsafeExpressionError(f"Unsupported constant type: {type(node.value).__name__}")
    if isinstance(node, ast.Name):
        if node.id in env:
            return env[node.id]
        if node.id in SAFE_MATH_CONSTS:
            return SAFE_MATH_CONSTS[node.id]
        raise KeyError(f"Undefined symbol: {node.id}")
    if isinstance(node, ast.UnaryOp):
        op_fn = SAFE_UNARYOPS.get(type(node.op))
        if op_fn is None:
            raise UnsafeExpressionError(f"Disallowed unary operator: {type(node.op).__name__}")
        return float(op_fn(_eval_ast_node(node.operand, env)))
    if isinstance(node, ast.BinOp):
        op_fn = SAFE_BINOPS.get(type(node.op))
        if op_fn is None:
            raise UnsafeExpressionError(f"Disallowed binary operator: {type(node.op).__name__}")
        left = _eval_ast_node(node.left, env)
        right = _eval_ast_node(node.right, env)
        return float(op_fn(left, right))
    if isinstance(node, ast.Call):
        if not isinstance(node.func, ast.Name):
            raise UnsafeExpressionError("Only direct whitelisted math function calls are allowed.")
        fn_name = node.func.id
        if fn_name not in SAFE_MATH_FUNCS:
            raise UnsafeExpressionError(f"Disallowed function call: '{fn_name}'")
        if node.keywords:
            raise UnsafeExpressionError("Keyword arguments are not supported in math expressions.")
        args = [_eval_ast_node(arg, env) for arg in node.args]
        return float(SAFE_MATH_FUNCS[fn_name](*args))
    raise UnsafeExpressionError(f"Disallowed AST node: {type(node).__name__}")


def _check_dimensional_consistency(
    spec: Dict[str, Any],
    tree: ast.AST,
    numeric_env: Dict[str, float],
) -> Dict[str, Any]:
    """Run dimensional/unit consistency checks across input_units, expected/computed units, and reported_units."""
    issues: List[str] = []
    units_field = spec.get("units")
    expected_u: Optional[str] = spec.get("computed_units") or spec.get("expected_units")
    reported_u: Optional[str] = spec.get("reported_units")

    if isinstance(units_field, dict):
        expected_u = expected_u or units_field.get("computed") or units_field.get("expected")
        reported_u = reported_u or units_field.get("reported")
    elif isinstance(units_field, str) and units_field.strip():
        expected_u = expected_u or units_field.strip()

    input_units_raw = spec.get("input_units")
    derived_unit: Optional[Tuple[float, Dict[str, float]]] = None

    if isinstance(input_units_raw, dict) and input_units_raw:
        parsed_env: Dict[str, Tuple[float, Dict[str, float]]] = {}
        for var, u_str in input_units_raw.items():
            if isinstance(u_str, str) and u_str.strip() and u_str.strip().lower() != "unreported":
                try:
                    parsed_env[var] = parse_unit_expr(u_str)
                except ValueError as exc:
                    issues.append(f"Invalid input unit for '{var}': {exc}")
        if not issues:
            try:
                derived_unit = _eval_ast_units(tree, parsed_env, numeric_env)
            except UnitMismatchError as exc:
                issues.append(str(exc))

    # Compare explicit expected/computed unit vs reported unit
    if (
        isinstance(expected_u, str)
        and expected_u.strip()
        and expected_u.strip().lower() != "unreported"
        and isinstance(reported_u, str)
        and reported_u.strip()
        and reported_u.strip().lower() != "unreported"
    ):
        try:
            ok, reason, _ratio = compare_units(expected_u, reported_u)
            if not ok and reason:
                issues.append(reason)
        except ValueError as exc:
            issues.append(str(exc))

    # Compare derived unit from input_units against reported_u (or expected_u)
    if derived_unit is not None:
        target_u = reported_u if (isinstance(reported_u, str) and reported_u.strip() and reported_u.strip().lower() != "unreported") else expected_u
        if isinstance(target_u, str) and target_u.strip() and target_u.strip().lower() != "unreported":
            try:
                t_scale, t_dim = parse_unit_expr(target_u)
                if derived_unit[1] != t_dim:
                    issues.append(
                        f"Derived expression dimension {derived_unit[1]} conflicts with target unit '{target_u}' ({t_dim})"
                    )
                elif not math.isclose(derived_unit[0], t_scale, rel_tol=1e-6, abs_tol=1e-15):
                    issues.append(
                        f"Derived expression unit scale conflicts with target unit '{target_u}' "
                        f"(scale ratio {derived_unit[0] / t_scale:g})"
                    )
            except ValueError as exc:
                issues.append(str(exc))

    return {
        "consistent": len(issues) == 0,
        "expected_units": expected_u,
        "reported_units": reported_u,
        "issues": issues,
    }


def evaluate_single_numeric_check(spec: Dict[str, Any]) -> Dict[str, Any]:
    check_id = spec.get("check_id") or spec.get("formula_id") or "check"
    expr = spec.get("expression")
    inputs = spec.get("inputs", {})
    reported = spec.get("reported_value")
    rel_tol = float(spec.get("rel_tol", 1e-3))
    abs_tol = float(spec.get("abs_tol", 1e-9))
    origin_raw = spec.get("reported_value_origin")
    origin = origin_raw.strip().lower() if isinstance(origin_raw, str) and origin_raw.strip() else None

    base_out: Dict[str, Any] = {
        "check_id": check_id,
        "expression": expr,
        "reported_value": reported,
        "rel_tol": rel_tol,
        "abs_tol": abs_tol,
    }
    if "units" in spec:
        base_out["units"] = spec["units"]
    if origin is not None:
        base_out["reported_value_origin"] = origin
    if "reported_value_source" in spec:
        base_out["reported_value_source"] = spec["reported_value_source"]
    if "source_locator" in spec:
        base_out["source_locator"] = spec["source_locator"]

    if origin is not None and origin not in SOURCE_REPORTED_ORIGINS and origin not in COMPUTED_VALUE_ORIGINS:
        return {
            **base_out,
            "status": "error",
            "error": "Unknown 'reported_value_origin'; use one of "
                     f"{sorted(SOURCE_REPORTED_ORIGINS | COMPUTED_VALUE_ORIGINS)}.",
        }
    # A locally recomputed value can never stand in for a source-reported value.
    misgrounded = reported is not None and origin in COMPUTED_VALUE_ORIGINS

    if not isinstance(expr, str) or not expr.strip():
        return {**base_out, "status": "error", "error": "Missing or empty 'expression'."}
    if not isinstance(inputs, dict):
        return {**base_out, "status": "error", "error": "'inputs' must be a JSON object."}

    try:
        tree = ast.parse(expr, mode="eval")
    except SyntaxError as exc:
        return {**base_out, "status": "error", "error": f"Syntax error in expression: {exc}"}

    for node in ast.walk(tree):
        if isinstance(node, (ast.Attribute, ast.Subscript, ast.Lambda, ast.ListComp, ast.DictComp, ast.SetComp, ast.GeneratorExp)):
            return {
                **base_out,
                "status": "unsafe_expression",
                "error": f"Disallowed syntax node: {type(node).__name__}",
            }
        if isinstance(node, ast.Call):
            if not isinstance(node.func, ast.Name) or node.func.id not in SAFE_MATH_FUNCS:
                fn_label = node.func.id if isinstance(node.func, ast.Name) else type(node.func).__name__
                return {
                    **base_out,
                    "status": "unsafe_expression",
                    "error": f"Disallowed function call: {fn_label}",
                }

    referenced_names = _collect_ast_names(tree)
    required_vars = sorted(n for n in referenced_names if n not in SAFE_MATH_FUNCS and n not in SAFE_MATH_CONSTS)

    missing_or_null: List[str] = []
    numeric_env: Dict[str, float] = {}
    for var in required_vars:
        if var not in inputs or inputs[var] is None:
            missing_or_null.append(var)
        else:
            val = inputs[var]
            if isinstance(val, bool) or not isinstance(val, (int, float)) or not math.isfinite(float(val)):
                missing_or_null.append(var)
            else:
                numeric_env[var] = float(val)

    if missing_or_null:
        return {
            **base_out,
            "status": "insufficient_evidence",
            "computed_value": None,
            "missing_inputs": missing_or_null,
            "reason": "One or more required inputs are missing, null, or non-finite; never substituting 0.",
        }

    try:
        computed = _eval_ast_node(tree, numeric_env)
    except UnsafeExpressionError as exc:
        return {**base_out, "status": "unsafe_expression", "computed_value": None, "error": str(exc)}
    except (ZeroDivisionError, ValueError, OverflowError) as exc:
        return {**base_out, "status": "math_domain_error", "computed_value": None, "error": str(exc)}

    if not math.isfinite(computed):
        return {**base_out, "status": "math_domain_error", "computed_value": None, "error": "Computed value is not finite."}

    unit_check = _check_dimensional_consistency(spec, tree, numeric_env)
    anomalies: List[str] = []
    if not unit_check["consistent"]:
        anomalies.append("unit_mismatch")

    result: Dict[str, Any] = {
        **base_out,
        "computed_value": computed,
        "unit_check": unit_check,
        "anomalies": anomalies,
    }

    # Optional limiting-case / boundary-condition spot checks
    limiting_cases_raw = spec.get("limiting_cases")
    limiting_results: List[Dict[str, Any]] = []
    limiting_failed = False
    if isinstance(limiting_cases_raw, list) and limiting_cases_raw:
        for lc_idx, lc in enumerate(limiting_cases_raw):
            if not isinstance(lc, dict):
                continue
            lc_name = str(lc.get("name") or f"limit_{lc_idx + 1}")
            lc_inputs = lc.get("inputs", {})
            lc_expected = lc.get("expected")
            lc_rel_tol = float(lc.get("rel_tol", rel_tol))
            lc_abs_tol = float(lc.get("abs_tol", abs_tol))
            lc_meta: Dict[str, Any] = {}
            if isinstance(lc.get("limit"), str) and lc["limit"].strip():
                lc_meta["limit"] = lc["limit"].strip()
            if isinstance(lc.get("rationale"), str) and lc["rationale"].strip():
                lc_meta["rationale"] = lc["rationale"].strip()
            if isinstance(lc.get("source_locator"), str) and lc["source_locator"].strip():
                lc_meta["source_locator"] = lc["source_locator"].strip()
            if not isinstance(lc_inputs, dict):
                limiting_results.append({
                    "name": lc_name, **lc_meta, "status": "error", "reason": "inputs must be an object",
                })
                limiting_failed = True
                continue
            lc_missing = []
            lc_env: Dict[str, float] = {}
            for var in required_vars:
                if var not in lc_inputs or lc_inputs[var] is None:
                    lc_missing.append(var)
                else:
                    v = lc_inputs[var]
                    if isinstance(v, bool) or not isinstance(v, (int, float)) or not math.isfinite(float(v)):
                        lc_missing.append(var)
                    else:
                        lc_env[var] = float(v)
            if lc_missing:
                limiting_results.append({
                    "name": lc_name,
                    **lc_meta,
                    "status": "insufficient_evidence",
                    "missing_inputs": lc_missing,
                })
                continue
            try:
                lc_comp = _eval_ast_node(tree, lc_env)
            except (ZeroDivisionError, ValueError, OverflowError) as exc:
                limiting_results.append({
                    "name": lc_name, **lc_meta, "status": "math_domain_error", "error": str(exc),
                })
                limiting_failed = True
                continue
            if not math.isfinite(lc_comp):
                limiting_results.append({
                    "name": lc_name, **lc_meta, "status": "math_domain_error", "error": "non-finite",
                })
                limiting_failed = True
                continue
            if lc_expected is None:
                limiting_results.append({
                    "name": lc_name, **lc_meta, "status": "computed_only", "computed_value": lc_comp,
                })
                continue
            exp_val = float(lc_expected)
            lc_abs_err = abs(lc_comp - exp_val)
            lc_denom = max(abs(lc_comp), abs(exp_val))
            lc_ok = lc_abs_err <= max(lc_abs_tol, lc_rel_tol * lc_denom)
            limiting_results.append({
                "name": lc_name,
                **lc_meta,
                "status": "verified" if lc_ok else "mismatch",
                "computed_value": lc_comp,
                "expected": exp_val,
                "abs_error": lc_abs_err,
            })
            if not lc_ok:
                limiting_failed = True
        result["limiting_case_results"] = limiting_results
        result["limiting_case_summary"] = {
            "total": len(limiting_results),
            "verified": sum(1 for lc in limiting_results if lc.get("status") == "verified"),
            "mismatch": sum(1 for lc in limiting_results if lc.get("status") == "mismatch"),
            "insufficient_evidence": sum(
                1 for lc in limiting_results if lc.get("status") == "insufficient_evidence"
            ),
        }
        if limiting_failed:
            anomalies.append("limiting_case_mismatch")

    if misgrounded:
        anomalies.append("reported_value_not_source_grounded")
        result["anomalies"] = anomalies
        result["status"] = "misgrounded_reported_value"
        result["reason"] = (
            "reported_value was tagged as locally computed/derived. A recomputed value must never be written "
            "into reported_value: use reported_value: null, status: computed_only, and document the comparison "
            "in description/notes (or compare against a separate check with a source locator)."
        )
        return result

    if reported is None:
        if not unit_check["consistent"]:
            result["status"] = "unit_mismatch"
        elif limiting_failed:
            result["status"] = "mismatch"
        else:
            result["status"] = "computed_only"
        return result

    if isinstance(reported, bool) or not isinstance(reported, (int, float)) or not math.isfinite(float(reported)):
        result["status"] = "insufficient_evidence"
        result["reason"] = "reported_value is non-numeric or non-finite."
        return result

    rep_val = float(reported)
    abs_err = abs(computed - rep_val)
    denom = max(abs(computed), abs(rep_val))
    rel_err = (abs_err / denom) if denom > 0 else 0.0

    result["abs_error"] = abs_err
    result["rel_error"] = rel_err

    within_tol = abs_err <= max(abs_tol, rel_tol * denom)
    if not within_tol:
        if computed != 0.0 and rep_val != 0.0 and (computed * rep_val < 0):
            anomalies.append("sign_flip")
        if computed != 0.0 and rep_val != 0.0:
            ratio = max(abs(computed / rep_val), abs(rep_val / computed))
            result["magnitude_ratio"] = ratio
            result["log10_ratio"] = round(math.log10(ratio), 4)
            if ratio >= 10.0:
                anomalies.append("order_of_magnitude_error")

    result["anomalies"] = anomalies
    if not unit_check["consistent"]:
        result["status"] = "unit_mismatch"
    elif within_tol and not limiting_failed:
        result["status"] = "verified"
    else:
        result["status"] = "mismatch"
    return result


def verify_numeric_spec(spec_data: Any) -> Dict[str, Any]:
    if isinstance(spec_data, dict) and isinstance(spec_data.get("checks"), list):
        checks = spec_data["checks"]
    elif isinstance(spec_data, list):
        checks = spec_data
    elif isinstance(spec_data, dict) and "expression" in spec_data:
        checks = [spec_data]
    else:
        return {"passed": False, "error": "Spec must be a check object, a list of checks, or {'checks': [...]}."}

    results = [evaluate_single_numeric_check(c) for c in checks]
    counts: Dict[str, int] = {}
    for r in results:
        st = r.get("status", "unknown")
        counts[st] = counts.get(st, 0) + 1

    all_ok = all(r.get("status") in ("verified", "computed_only") for r in results) and len(results) > 0
    return {
        "passed": all_ok,
        "total_checks": len(results),
        "status_counts": counts,
        "results": results,
    }


# ---------------------------------------------------------------------------
# Subcommand 4 & 5: check-refs & contract-friendly verify-output
# ---------------------------------------------------------------------------

def _extract_contract_fields(contract_data: Any) -> List[str]:
    if not isinstance(contract_data, dict):
        return []
    oc = contract_data.get("output_contract", contract_data)
    if isinstance(oc, list):
        return [str(x) for x in oc if isinstance(x, str)]
    if isinstance(oc, dict):
        if isinstance(oc.get("required_fields"), list):
            return [str(x) for x in oc["required_fields"] if isinstance(x, str)]
        if isinstance(oc.get("required"), list):
            return [str(x) for x in oc["required"] if isinstance(x, str)]
        if isinstance(oc.get("fields"), list):
            return [str(x) for x in oc["fields"] if isinstance(x, str)]
        if isinstance(oc.get("fields"), dict):
            return [str(k) for k in oc["fields"].keys()]
        return [str(k) for k in oc.keys()]
    return []


def _validate_source_entry(src: Any, idx: int) -> List[str]:
    """Contract-friendly source validation: accepts string locators or objects with any evidence locator.
    Never requires foreign fields like sha256; validates sha256 format only when present.
    """
    errs: List[str] = []
    if isinstance(src, str):
        if not src.strip():
            errs.append(f"sources[{idx}] is an empty string.")
        return errs
    if not isinstance(src, dict):
        return [f"sources[{idx}] must be a non-empty string or JSON object with an evidence locator."]

    has_loc = False
    for key in ("locator", "source_locator", "xpath", "page", "section", "formula_id", "file", "path", "id", "url", "ref"):
        val = src.get(key)
        if isinstance(val, (str, int)) and str(val).strip():
            has_loc = True
            break
    if not has_loc:
        errs.append(f"sources[{idx}] lacks a non-empty evidence locator.")

    if "sha256" in src and src["sha256"] is not None:
        sha = src["sha256"]
        if not isinstance(sha, str) or not SHA256_RE.fullmatch(sha.strip()):
            errs.append(f"sources[{idx}] has malformed 'sha256' (expected 64-char hex).")

    return errs


def _validate_uncertainty_entry(entry: Any, idx: int) -> List[str]:
    """Contract-friendly uncertainty validation: accepts non-empty strings OR structured objects."""
    if isinstance(entry, str):
        if not entry.strip():
            return [f"uncertainties[{idx}] is an empty string."]
        return []
    if isinstance(entry, dict):
        for key in ("description", "message", "reason", "summary", "text", "issue", "detail"):
            val = entry.get(key)
            if isinstance(val, str) and val.strip():
                return []
        return [f"uncertainties[{idx}] object must include a non-empty description/message/reason field."]
    return [f"uncertainties[{idx}] must be a non-empty string or descriptive JSON object."]


def check_formula_references(
    result_data: Any,
    formulas_data: Optional[Any] = None,
) -> Dict[str, Any]:
    """Verify equation-numbering parity, LaTeX brace balance, and cross-formula references."""
    known_ids: Set[str] = set()
    known_labels: Set[str] = set()
    source_id_to_label: Dict[str, Optional[str]] = {}

    if isinstance(formulas_data, dict):
        for f in formulas_data.get("formulas", []):
            if isinstance(f, dict):
                fid = f.get("formula_id")
                cid = f.get("container_id")
                lbl = f.get("label")
                if isinstance(fid, str) and fid.strip():
                    known_ids.add(fid.strip())
                    source_id_to_label[fid.strip()] = lbl
                if isinstance(cid, str) and cid.strip():
                    known_ids.add(cid.strip())
                    source_id_to_label.setdefault(cid.strip(), lbl)
                if isinstance(lbl, str) and lbl.strip():
                    known_labels.add(lbl.strip())

    duplicate_formula_ids: List[str] = []
    duplicate_labels: List[str] = []
    label_mismatches: List[Dict[str, Any]] = []
    latex_balance_errors: List[Dict[str, Any]] = []
    seen_res_ids: Set[str] = set()
    seen_res_labels: Dict[str, str] = {}

    if isinstance(result_data, dict):
        res_formulas = result_data.get("formulas")
        if isinstance(res_formulas, list):
            for idx, f in enumerate(res_formulas):
                if not isinstance(f, dict):
                    continue
                fid = str(f.get("formula_id") or f.get("id") or "").strip()
                lbl = f.get("label")
                lbl_s = lbl.strip() if isinstance(lbl, str) and lbl.strip() else None
                if fid:
                    if fid in seen_res_ids:
                        duplicate_formula_ids.append(fid)
                    seen_res_ids.add(fid)
                    known_ids.add(fid)
                if lbl_s:
                    known_labels.add(lbl_s)
                    if lbl_s in seen_res_labels and seen_res_labels[lbl_s] != fid:
                        duplicate_labels.append(lbl_s)
                    else:
                        seen_res_labels[lbl_s] = fid or f"index_{idx}"
                if fid and fid in source_id_to_label:
                    expected_lbl = source_id_to_label[fid]
                    if expected_lbl and lbl_s and expected_lbl.strip() != lbl_s:
                        label_mismatches.append({
                            "formula_id": fid,
                            "expected_label": expected_lbl,
                            "actual_label": lbl_s,
                        })
                latex_val = f.get("latex")
                if isinstance(latex_val, str) and latex_val.strip():
                    bal_ok, bal_errs = check_latex_balance(latex_val)
                    if not bal_ok:
                        latex_balance_errors.append({
                            "formula_id": fid or f"index_{idx}",
                            "errors": bal_errs,
                        })

    # Scan derivation/step cross-references against known formula IDs and labels
    dangling_refs: List[Dict[str, Any]] = []
    self_dependency_steps: List[Dict[str, Any]] = []
    if isinstance(result_data, dict) and (known_ids or known_labels):
        ref_containers: List[Tuple[str, Any]] = []
        for key in ("derivations", "derivation", "derivation_steps", "steps"):
            val = result_data.get(key)
            if isinstance(val, list):
                ref_containers.append((key, val))
        for container_name, items in ref_containers:
            for idx, item in enumerate(items):
                if not isinstance(item, dict):
                    continue
                step_list = [item]
                if isinstance(item.get("steps"), list):
                    step_list.extend(s for s in item["steps"] if isinstance(s, dict))
                for s_idx, step in enumerate(step_list):
                    step_fid = step.get("formula_id") or step.get("formula")
                    step_fid = step_fid.strip() if isinstance(step_fid, str) and step_fid.strip() else None
                    for rkey in ("depends_on", "dependencies", "formula_refs", "equation_refs", "equation_ids"):
                        refs = step.get(rkey)
                        if isinstance(refs, str) and refs.strip():
                            refs = [refs.strip()]
                        if isinstance(refs, list):
                            for r in refs:
                                if not isinstance(r, str) or not r.strip():
                                    continue
                                r_clean = r.strip()
                                if step_fid and r_clean == step_fid:
                                    self_dependency_steps.append({
                                        "location": f"{container_name}[{idx}]" + (f".steps[{s_idx - 1}]" if s_idx > 0 else ""),
                                        "field": rkey,
                                        "formula_id": step_fid,
                                    })
                                if r_clean not in known_ids and r_clean not in known_labels:
                                    dangling_refs.append({
                                        "location": f"{container_name}[{idx}]" + (f".steps[{s_idx - 1}]" if s_idx > 0 else ""),
                                        "field": rkey,
                                        "ref": r_clean,
                                    })

    passed = (
        len(duplicate_formula_ids) == 0
        and len(duplicate_labels) == 0
        and len(label_mismatches) == 0
        and len(latex_balance_errors) == 0
        and len(dangling_refs) == 0
    )
    return {
        "passed": passed,
        "known_formula_ids": sorted(known_ids),
        "known_labels": sorted(known_labels),
        "duplicate_formula_ids": duplicate_formula_ids,
        "duplicate_labels": duplicate_labels,
        "label_mismatches": label_mismatches,
        "latex_balance_errors": latex_balance_errors,
        "dangling_formula_refs": dangling_refs,
        "self_dependency_steps": self_dependency_steps,
    }


def _finite_number(value: Any) -> Optional[float]:
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        return None
    if not math.isfinite(float(value)):
        return None
    return float(value)


def _close_enough(a: float, b: float, rel_tol: float = 1e-9, abs_tol: float = 1e-15) -> bool:
    return abs(a - b) <= max(abs_tol, rel_tol * max(abs(a), abs(b)))


def audit_numeric_check_grounding(result_data: Any) -> Dict[str, Any]:
    """Audit that reported_value values are source-reported, never recomputed.

    Catches the classic provenance bug where a value computed by the solver (or
    propagated from a sibling check) is written into reported_value to fabricate
    a comparison. Recomputed quantities must use reported_value: null and
    status: computed_only.
    """
    errors: List[str] = []
    warnings: List[str] = []
    checks_without_locator: List[str] = []
    checks_without_tolerances: List[str] = []
    echoed_reported_values: List[Dict[str, Any]] = []
    misgrounded_origins: List[Dict[str, Any]] = []
    status_contradictions: List[Dict[str, Any]] = []

    if not isinstance(result_data, dict) or "numeric_checks" not in result_data:
        return {
            "present": False,
            "passed": True,
            "numeric_check_count": 0,
            "errors": errors,
            "warnings": warnings,
            "checks_without_locator": checks_without_locator,
            "checks_without_tolerances": checks_without_tolerances,
            "echoed_reported_values": echoed_reported_values,
            "misgrounded_origins": misgrounded_origins,
            "status_contradictions": status_contradictions,
        }

    raw = result_data.get("numeric_checks")
    if not isinstance(raw, list):
        return {
            "present": True,
            "passed": False,
            "numeric_check_count": 0,
            "errors": ["'numeric_checks' must be a JSON array."],
            "warnings": warnings,
            "checks_without_locator": checks_without_locator,
            "checks_without_tolerances": checks_without_tolerances,
            "echoed_reported_values": echoed_reported_values,
            "misgrounded_origins": misgrounded_origins,
            "status_contradictions": status_contradictions,
        }

    entries: List[Dict[str, Any]] = []
    for idx, entry in enumerate(raw):
        if not isinstance(entry, dict):
            errors.append(f"numeric_checks[{idx}] must be a JSON object.")
            continue
        cid = str(entry.get("check_id") or f"numeric_checks[{idx}]")
        origin_raw = entry.get("reported_value_origin")
        origin = origin_raw.strip().lower() if isinstance(origin_raw, str) and origin_raw.strip() else None
        status = entry.get("status")
        reported = entry.get("reported_value")
        computed = _finite_number(entry.get("computed_value"))
        locator = entry.get("source_locator") or entry.get("evidence_locator")
        rel_tol = entry.get("rel_tol")
        abs_tol = entry.get("abs_tol")

        if not isinstance(locator, str) or not locator.strip():
            checks_without_locator.append(cid)
            warnings.append(f"{cid} lacks a per-check 'source_locator'; every check should point back to the source.")
        if rel_tol is None or abs_tol is None:
            checks_without_tolerances.append(cid)
            warnings.append(f"{cid} lacks 'rel_tol' and/or 'abs_tol'; declare both so the comparison is reproducible.")

        if origin is not None and origin not in SOURCE_REPORTED_ORIGINS and origin not in COMPUTED_VALUE_ORIGINS:
            warnings.append(f"{cid} has unknown reported_value_origin '{origin}'.")
        if origin in COMPUTED_VALUE_ORIGINS and reported is not None:
            misgrounded_origins.append({"check_id": cid, "reported_value_origin": origin})
            errors.append(
                f"{cid} sets reported_value from a local computation (reported_value_origin='{origin}'). "
                "The source did not report this value: set reported_value to null, status to 'computed_only', "
                "and document the comparison in description/notes."
            )
        if reported is not None and status == "computed_only":
            status_contradictions.append({"check_id": cid, "status": status, "reported_value": reported})
            errors.append(
                f"{cid} has a non-null reported_value but status 'computed_only'; "
                "either the value is source-reported (then compare it) or it must be null."
            )
        if reported is None and status in ("verified", "mismatch"):
            status_contradictions.append({"check_id": cid, "status": status, "reported_value": None})
            errors.append(
                f"{cid} declares status '{status}' with reported_value null; comparison statuses require a "
                "source-reported baseline. Use 'computed_only' for recomputation-only checks."
            )

        entries.append({
            "index": idx,
            "check_id": cid,
            "reported_value": reported,
            "computed_value": computed,
            "reported_value_origin": origin,
            "reported_value_source": entry.get("reported_value_source"),
            "status": status,
        })

    # Detect a recomputed sibling value being reused as a "reported" baseline.
    for entry in entries:
        reported = _finite_number(entry["reported_value"])
        if reported is None:
            continue
        if entry["reported_value_origin"] in SOURCE_REPORTED_ORIGINS:
            continue
        if isinstance(entry["reported_value_source"], str) and entry["reported_value_source"].strip():
            continue
        own = entry["computed_value"]
        if own is not None and _close_enough(reported, own):
            continue
        for other in entries:
            sibling = other["computed_value"]
            if other["check_id"] == entry["check_id"] or sibling is None:
                continue
            if _close_enough(reported, sibling):
                echo = {
                    "check_id": entry["check_id"],
                    "reported_value": reported,
                    "matches_computed_value_of": other["check_id"],
                }
                echoed_reported_values.append(echo)
                errors.append(
                    f"{entry['check_id']} uses {reported!r} as reported_value, but that number is exactly the "
                    f"computed_value of sibling check {other['check_id']}, and no reported_value_source is given. "
                    "A recomputation is not a source-reported value: keep reported_value null and status "
                    "'computed_only', and record the comparison in description/notes."
                )
                break

    return {
        "present": True,
        "passed": len(errors) == 0,
        "numeric_check_count": len(raw),
        "errors": errors,
        "warnings": warnings,
        "checks_without_locator": checks_without_locator,
        "checks_without_tolerances": checks_without_tolerances,
        "echoed_reported_values": echoed_reported_values,
        "misgrounded_origins": misgrounded_origins,
        "status_contradictions": status_contradictions,
    }


def verify_output_result(
    result_data: Any,
    contract_data: Optional[Any] = None,
    formulas_data: Optional[Any] = None,
) -> Dict[str, Any]:
    errors: List[str] = []
    warnings: List[str] = []
    checked_fields: List[str] = []

    if not isinstance(result_data, dict):
        return {
            "passed": False,
            "errors": ["Result JSON root must be an object."],
            "warnings": [],
            "checked_fields": [],
        }

    # 1. case_id
    case_id = result_data.get("case_id")
    checked_fields.append("case_id")
    if not isinstance(case_id, str) or not case_id.strip():
        errors.append("Missing or empty 'case_id'.")

    # 2. status
    status = result_data.get("status")
    checked_fields.append("status")
    if status not in VALID_STATUSES:
        errors.append(f"Invalid or missing 'status': {status!r}. Allowed: {sorted(VALID_STATUSES)}")

    # 3. sources with non-empty locators (contract-friendly: strings or objects, sha256 optional)
    sources = result_data.get("sources")
    checked_fields.append("sources")
    if not isinstance(sources, list) or len(sources) == 0:
        errors.append("Missing or empty 'sources' list.")
    else:
        for i, src in enumerate(sources):
            errors.extend(_validate_source_entry(src, i))

    # 4. uncertainties (contract-friendly: plain strings or descriptive objects)
    uncertainties = result_data.get("uncertainties")
    if uncertainties is None and "uncertainty" in result_data:
        uncertainties = result_data.get("uncertainty")
    checked_fields.append("uncertainties")
    if not isinstance(uncertainties, list):
        errors.append("Missing 'uncertainties' list (must be a JSON array, even if empty for completed cases).")
    else:
        for i, unc in enumerate(uncertainties):
            errors.extend(_validate_uncertainty_entry(unc, i))

    # 5. partial / insufficient_evidence requirements
    if status in ("partial", "insufficient_evidence"):
        missing_list = None
        for key in ("missing_items", "missing_materials", "missing_evidence", "limitations"):
            val = result_data.get(key)
            if isinstance(val, list) and len(val) > 0:
                missing_list = val
                break
        if missing_list is None:
            errors.append(
                f"Status '{status}' requires explicitly listing missing items in "
                "'missing_items' (or 'missing_materials'/'missing_evidence'/'limitations')."
            )
        if not isinstance(uncertainties, list) or len(uncertainties) == 0:
            errors.append(f"Status '{status}' requires at least one entry in 'uncertainties'.")
        reason = result_data.get("status_reason") or result_data.get("reason")
        if not isinstance(reason, str) or not reason.strip():
            warnings.append(f"Status '{status}' should include a concise 'status_reason'.")

    # 6. Optional output_contract check
    if contract_data is not None:
        req_fields = _extract_contract_fields(contract_data)
        for field in req_fields:
            checked_fields.append(field)
            if field not in result_data:
                errors.append(f"Missing required output_contract field: '{field}'.")

    # 7. Equation-numbering, LaTeX balance, and cross-formula reference parity
    ref_audit = check_formula_references(result_data, formulas_data)
    if ref_audit["duplicate_formula_ids"]:
        errors.append(f"Duplicate formula_id in result: {ref_audit['duplicate_formula_ids']}")
    if ref_audit["duplicate_labels"]:
        errors.append(f"Duplicate equation label in result: {ref_audit['duplicate_labels']}")
    if ref_audit["label_mismatches"]:
        errors.append(f"Equation label mismatch vs parsed source XML: {ref_audit['label_mismatches']}")
    if ref_audit["latex_balance_errors"]:
        errors.append(f"Unbalanced LaTeX in result formulas: {ref_audit['latex_balance_errors']}")
    if ref_audit["dangling_formula_refs"]:
        errors.append(f"Dangling equation references in derivations: {ref_audit['dangling_formula_refs']}")
    if ref_audit.get("self_dependency_steps"):
        warnings.append(
            "Trivial self-dependency in derivation steps (a step depends on its own formula): "
            f"{ref_audit['self_dependency_steps']}"
        )

    # 8. reported_value grounding: recomputed values must never masquerade as source-reported values
    grounding_audit = audit_numeric_check_grounding(result_data)
    errors.extend(grounding_audit["errors"])
    warnings.extend(grounding_audit["warnings"])

    return {
        "passed": len(errors) == 0,
        "status": status,
        "case_id": case_id,
        "checked_fields": list(dict.fromkeys(checked_fields)),
        "reference_audit": ref_audit,
        "numeric_grounding_audit": grounding_audit,
        "errors": errors,
        "warnings": warnings,
    }


# ---------------------------------------------------------------------------
# CLI Entrypoint
# ---------------------------------------------------------------------------

def _emit_json(data: Dict[str, Any], out_path: Optional[str]) -> None:
    text = json.dumps(data, ensure_ascii=False, indent=2)
    if out_path:
        Path(out_path).parent.mkdir(parents=True, exist_ok=True)
        Path(out_path).write_text(text + "\n", encoding="utf-8")
    print(text)


def _load_json_input(path: str, label: str) -> Tuple[Optional[Any], Optional[str]]:
    """Load a JSON input without raising; returns (data, error_message)."""
    try:
        return json.loads(_read_text_any(Path(path))), None
    except FileNotFoundError:
        return None, f"{label} file not found: {path}"
    except IsADirectoryError:
        return None, f"{label} path is a directory, not a JSON file: {path}"
    except json.JSONDecodeError as exc:
        return None, f"{label} is not valid JSON ({exc}): {path}"
    except UnicodeDecodeError as exc:
        return None, f"{label} is not UTF-8 text ({exc}): {path}"
    except OSError as exc:
        return None, f"{label} could not be read ({exc}): {path}"


def _emit_input_error(message: str, out_path: Optional[str], strict: bool) -> int:
    _emit_json({"status": "error", "passed": False, "error": message, "errors": [message]}, out_path)
    return 1 if strict else 0


def main(argv: Optional[Sequence[str]] = None) -> int:
    parser = argparse.ArgumentParser(
        prog="formula_audit.py",
        description="Deterministic MathML parser, variable provenance auditor, safe numeric/unit verifier, and output contract checker.",
    )
    sub = parser.add_subparsers(dest="command", required=True)

    p_parse = sub.add_parser("parse-mathml", help="Parse MathML/JATS XML into LaTeX and symbol inventory.")
    p_parse.add_argument("--xml", required=True, help="Path to publisher-source.xml or source-formulas.xml")
    p_parse.add_argument("--out", help="Optional path to write JSON output")

    p_vars = sub.add_parser("check-vars", help="Audit variable table coverage and provenance grounding.")
    p_vars.add_argument("--formulas", required=True, help="Path to JSON output from parse-mathml")
    p_vars.add_argument("--vars", required=True, help="Path to variable table JSON")
    p_vars.add_argument("--out", help="Optional path to write JSON output")
    p_vars.add_argument("--strict", action="store_true", help="Optional: exit 1 on audit failure (default non-blocking)")

    p_num = sub.add_parser("verify-numeric", help="Safely evaluate and compare numerical formulas and units.")
    p_num.add_argument("--spec", required=True, help="Path to numeric verification spec JSON")
    p_num.add_argument("--out", help="Optional path to write JSON output")
    p_num.add_argument("--strict", action="store_true", help="Optional: exit 1 on verification failure (default non-blocking)")

    p_refs = sub.add_parser("check-refs", help="Audit equation numbering, LaTeX balance, and cross-formula references.")
    p_refs.add_argument("--result", required=True, help="Path to result.json")
    p_refs.add_argument("--formulas", help="Optional path to parse-mathml JSON for label parity")
    p_refs.add_argument("--out", help="Optional path to write JSON output")
    p_refs.add_argument("--strict", action="store_true", help="Optional: exit 1 on reference failure (default non-blocking)")

    p_out = sub.add_parser("verify-output", help="Verify final result.json against output contract and reference parity.")
    p_out.add_argument("--result", required=True, help="Path to result.json")
    p_out.add_argument("--contract", help="Optional path to case.json or output_contract JSON")
    p_out.add_argument("--formulas", help="Optional path to parse-mathml JSON for equation-label/reference parity")
    p_out.add_argument("--out", help="Optional path to write JSON output")
    p_out.add_argument("--strict", action="store_true", help="Optional: exit 1 on output failure (default non-blocking)")

    args = parser.parse_args(argv)

    if args.command == "parse-mathml":
        res = parse_mathml_file(Path(args.xml))
        _emit_json(res, args.out)
        return 0

    if args.command == "check-vars":
        formulas_data, err = _load_json_input(args.formulas, "formulas")
        if err:
            return _emit_input_error(err, args.out, args.strict)
        vars_data, err = _load_json_input(args.vars, "vars")
        if err:
            return _emit_input_error(err, args.out, args.strict)
        res = check_variables(formulas_data, vars_data)
        _emit_json(res, args.out)
        return 1 if (args.strict and not res.get("passed")) else 0

    if args.command == "verify-numeric":
        spec_data, err = _load_json_input(args.spec, "numeric spec")
        if err:
            return _emit_input_error(err, args.out, args.strict)
        res = verify_numeric_spec(spec_data)
        _emit_json(res, args.out)
        return 1 if (args.strict and not res.get("passed")) else 0

    if args.command == "check-refs":
        result_data, err = _load_json_input(args.result, "result")
        if err:
            return _emit_input_error(err, args.out, args.strict)
        formulas_data = None
        if args.formulas:
            formulas_data, err = _load_json_input(args.formulas, "formulas")
            if err:
                return _emit_input_error(err, args.out, args.strict)
        res = check_formula_references(result_data, formulas_data)
        _emit_json(res, args.out)
        return 1 if (args.strict and not res.get("passed")) else 0

    if args.command == "verify-output":
        result_data, err = _load_json_input(args.result, "result")
        if err:
            return _emit_input_error(err, args.out, args.strict)
        contract_data = None
        if args.contract:
            contract_data, err = _load_json_input(args.contract, "contract")
            if err:
                return _emit_input_error(err, args.out, args.strict)
        formulas_data = None
        if args.formulas:
            formulas_data, err = _load_json_input(args.formulas, "formulas")
            if err:
                return _emit_input_error(err, args.out, args.strict)
        res = verify_output_result(result_data, contract_data, formulas_data)
        _emit_json(res, args.out)
        return 1 if (args.strict and not res.get("passed")) else 0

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
