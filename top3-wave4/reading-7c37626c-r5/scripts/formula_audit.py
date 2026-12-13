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
    "arcsin", "arccos", "arctan", "asin", "acos", "atan",
    "sinh", "cosh", "tanh",
    "log", "ln", "lg", "exp", "sqrt", "lim", "limsup", "liminf",
    "min", "max", "argmin", "argmax", "sup", "inf",
    "det", "dim", "ker", "deg", "gcd", "Pr", "Tr", "tr", "diag",
    "mod", "erf", "erfc", "sgn", "sign", "abs", "Re", "Im",
}

LATEX_BACKSLASH_FUNCS: Set[str] = {
    "sin", "cos", "tan", "cot", "sec", "csc",
    "arcsin", "arccos", "arctan", "sinh", "cosh", "tanh",
    "log", "ln", "lg", "exp", "lim", "limsup", "liminf",
    "min", "max", "sup", "inf", "det", "dim", "ker", "deg", "gcd", "Pr",
}

# Ordered longest-first so sinh/cosh/tanh/arcsin/sqrt match before sin/cos/tan
ELEMENTARY_SPLIT_FUNCS: Tuple[str, ...] = (
    "arcsin", "arccos", "arctan",
    "sinh", "cosh", "tanh", "sqrt", "erfc",
    "asin", "acos", "atan",
    "cos", "sin", "tan", "exp", "log", "erf", "ln",
)

SPLIT_FUNC_3PLUS: Tuple[str, ...] = (
    "arcsin", "arccos", "arctan",
    "sinh", "cosh", "tanh", "sqrt", "erfc",
    "asin", "acos", "atan",
    "cos", "sin", "tan", "exp", "log", "erf",
)

INVISIBLE_MATH_OPS: Set[str] = {"\u2061", "\u2062", "\u2063", "\u2064"}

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


def _format_function_latex(fn: str) -> str:
    if fn == "sqrt":
        return r"\sqrt"
    if fn in LATEX_BACKSLASH_FUNCS:
        return "\\" + fn
    return r"\operatorname{" + fn + "}"


def _match_split_elementary_func(
    children: Sequence[ET.Element],
    start: int,
) -> Optional[Tuple[str, int]]:
    """Detect consecutive single-letter <mi> nodes spelling an elementary function.

    Returns (func_name, next_index) if matched, else None.
    """
    letters: List[str] = []
    end_indices: List[int] = []
    idx = start
    while idx < len(children) and len(letters) < 6:
        child = children[idx]
        ctag = local_name(child.tag)
        if ctag == "mi":
            raw = (child.text or "").strip()
            if len(raw) == 1 and raw.isascii() and raw.isalpha():
                letters.append(raw)
                end_indices.append(idx + 1)
                idx += 1
                continue
            break
        if ctag == "mo" and letters:
            raw = (child.text or "").strip()
            if raw in INVISIBLE_MATH_OPS or raw == "":
                idx += 1
                continue
            break
        break

    if len(letters) < 2:
        return None

    joined = "".join(letters)
    for fn in ELEMENTARY_SPLIT_FUNCS:
        if joined.startswith(fn):
            n = len(fn)
            next_idx = end_indices[n - 1]
            # For 2-letter 'ln', require a following sibling argument in the container
            if n == 2 and next_idx >= len(children):
                continue
            return fn, next_idx
    return None


def mathml_to_latex(
    elem: ET.Element,
    symbols: List[str],
    base_symbols: List[str],
    in_script: bool = False,
) -> str:
    """Recursively convert a MathML element to LaTeX and collect symbols."""
    tag = local_name(elem.tag)

    if tag in ("math", "mrow", "mstyle", "mpadded", "mphantom", "maction", "menclose"):
        children = list(elem)
        parts: List[str] = []
        i = 0
        while i < len(children):
            if not in_script:
                matched = _match_split_elementary_func(children, i)
                if matched is not None:
                    fn, next_i = matched
                    if fn == "sqrt" and next_i < len(children):
                        arg_latex = mathml_to_latex(children[next_i], symbols, base_symbols, in_script=in_script)
                        parts.append(r"\sqrt{" + arg_latex + "}")
                        i = next_i + 1
                    else:
                        parts.append(_format_function_latex(fn))
                        i = next_i
                    continue
            rendered = mathml_to_latex(children[i], symbols, base_symbols, in_script=in_script)
            if rendered != "":
                parts.append(rendered)
            i += 1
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
            return _format_function_latex(raw)
        latex = map_text(raw)
        if raw not in NON_VARIABLE_IDENTIFIERS and not re.fullmatch(r"[0-9.]+", raw):
            symbols.append(latex)
            base_symbols.append(latex)
        return latex

    if tag == "mn":
        return map_text((elem.text or "").strip())

    if tag == "mo":
        raw = (elem.text or "").strip()
        if not raw or raw in INVISIBLE_MATH_OPS:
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

    raw_text = xml_path.read_text(encoding="utf-8", errors="replace").strip()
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
                "balance_ok": bal_ok,
                "balance_errors": bal_errs,
            })
        else:
            warnings.append(f"Empty formula container at {xpath} (id={container_id})")

    def walk(elem: ET.Element, current_xpath: str) -> None:
        tag = local_name(elem.tag)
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

    status = "ok" if formulas else "no_formulas_found"
    if not formulas:
        warnings.append("No MathML or JATS formula nodes found in XML.")

    return {
        "source_file": str(xml_path),
        "status": status,
        "formula_count": len(formulas),
        "formulas": formulas,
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
    provenance_counts: Dict[str, int] = {p: 0 for p in sorted(VALID_PROVENANCES)}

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

    passed = (
        len(missing_symbols) == 0
        and len(invalid_provenance) == 0
        and len(ungrounded_explicit) == 0
        and len(missing_definition) == 0
        and len(duplicate_symbols) == 0
    )

    return {
        "passed": passed,
        "formula_symbol_count": total_formula_syms,
        "variable_entry_count": len(var_entries),
        "covered_symbol_count": covered_count,
        "coverage_ratio": round(coverage_ratio, 4),
        "provenance_counts": provenance_counts,
        "missing_symbols": missing_symbols,
        "invalid_provenance": invalid_provenance,
        "ungrounded_explicit_definitions": ungrounded_explicit,
        "missing_definitions": missing_definition,
        "duplicate_symbols": duplicate_symbols,
        "unused_variables": unused_variables,
    }


# ---------------------------------------------------------------------------
# Subcommand 3: verify-numeric (Safe AST Evaluator + Dimensional/Unit Checker)
# ---------------------------------------------------------------------------

SAFE_MATH_FUNCS: Dict[str, Any] = {
    "sqrt": math.sqrt,
    "exp": math.exp,
    "log": math.log,
    "ln": math.log,
    "log10": math.log10,
    "log2": math.log2,
    "sin": math.sin,
    "cos": math.cos,
    "tan": math.tan,
    "sinh": math.sinh,
    "cosh": math.cosh,
    "tanh": math.tanh,
    "asin": math.asin,
    "acos": math.acos,
    "atan": math.atan,
    "arcsin": math.asin,
    "arccos": math.acos,
    "arctan": math.atan,
    "erf": math.erf,
    "erfc": math.erfc,
    "radians": math.radians,
    "degrees": math.degrees,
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
    # Explicit angle dimension (distinct from dimensionless ratios/efficiencies)
    "rad": (1.0, {"angle": 1.0}),
    "radian": (1.0, {"angle": 1.0}),
    "radians": (1.0, {"angle": 1.0}),
    "deg": (math.pi / 180.0, {"angle": 1.0}),
    "degree": (math.pi / 180.0, {"angle": 1.0}),
    "degrees": (math.pi / 180.0, {"angle": 1.0}),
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
        if fn in ("sin", "cos", "tan"):
            if arg_units:
                scale, dim = arg_units[0]
                if dim == {"angle": 1.0}:
                    if not math.isclose(scale, 1.0, rel_tol=1e-6, abs_tol=1e-15):
                        raise UnitMismatchError(
                            f"Trigonometric function '{fn}' expects radians ('rad'), got degree-scaled angle "
                            f"(scale {scale:g}); convert degrees to radians via radians(...) or * pi / 180"
                        )
                elif dim:
                    raise UnitMismatchError(
                        f"Trigonometric function '{fn}' requires angle in 'rad' or dimensionless argument, got {dim}"
                    )
            return (1.0, {})
        if fn == "radians":
            if arg_units:
                scale, dim = arg_units[0]
                if dim == {"angle": 1.0} and math.isclose(scale, 1.0, rel_tol=1e-6, abs_tol=1e-15):
                    raise UnitMismatchError("radians() received an argument already in 'rad'")
                if dim and dim != {"angle": 1.0}:
                    raise UnitMismatchError(f"radians() requires angle in 'deg' or dimensionless, got {dim}")
            return (1.0, {"angle": 1.0})
        if fn == "degrees":
            if arg_units:
                scale, dim = arg_units[0]
                if dim == {"angle": 1.0} and not math.isclose(scale, 1.0, rel_tol=1e-6, abs_tol=1e-15):
                    raise UnitMismatchError("degrees() received an argument already in 'deg'")
                if dim and dim != {"angle": 1.0}:
                    raise UnitMismatchError(f"degrees() requires angle in 'rad' or dimensionless, got {dim}")
            return (math.pi / 180.0, {"angle": 1.0})
        if fn in ("asin", "acos", "atan", "arcsin", "arccos", "arctan"):
            if arg_units and arg_units[0][1]:
                raise UnitMismatchError(
                    f"Inverse trig function '{fn}' requires dimensionless argument, got {arg_units[0][1]}"
                )
            return (1.0, {"angle": 1.0})
        if fn in ("exp", "log", "ln", "log10", "log2", "sinh", "cosh", "tanh", "erf", "erfc"):
            if arg_units and arg_units[0][1]:
                raise UnitMismatchError(
                    f"Function '{fn}' requires dimensionless argument, got {arg_units[0][1]}"
                )
            return (1.0, {})
    return (1.0, {})


def _flatten_mult_factors(node: ast.AST) -> List[ast.AST]:
    if isinstance(node, ast.BinOp) and isinstance(node.op, ast.Mult):
        return _flatten_mult_factors(node.left) + _flatten_mult_factors(node.right)
    return [node]


def _detect_split_elementary_functions(tree: ast.AST) -> List[str]:
    """Detect elementary functions misparsed as single-letter multiplication (e.g. c*o*s*x)."""
    detected: List[str] = []

    def visit(node: ast.AST, in_mult: bool = False) -> None:
        if isinstance(node, ast.BinOp) and isinstance(node.op, ast.Mult):
            if not in_mult:
                factors = _flatten_mult_factors(node)
                run: List[str] = []
                runs: List[str] = []
                for f in factors:
                    if isinstance(f, ast.Name) and len(f.id) == 1 and f.id.isascii() and f.id.isalpha():
                        run.append(f.id)
                    else:
                        if len(run) >= 3:
                            runs.append("".join(run))
                        run = []
                if len(run) >= 3:
                    runs.append("".join(run))
                for joined in runs:
                    for fn in SPLIT_FUNC_3PLUS:
                        if fn in joined and fn not in detected:
                            detected.append(fn)
                for f in factors:
                    visit(f, in_mult=False)
                return
        for child in ast.iter_child_nodes(node):
            visit(child, in_mult=False)

    visit(tree, in_mult=False)
    return detected


def _detect_split_functions_in_latex(text: str) -> List[str]:
    """Detect split elementary functions like 'c * o * s' or 'c \\cdot o \\cdot s' in LaTeX/text."""
    if not isinstance(text, str) or not text:
        return []
    found: List[str] = []
    sep = r"\s*(?:\*|\\cdot|\\times)\s*"
    for fn in SPLIT_FUNC_3PLUS:
        pattern = r"(?<![A-Za-z\\])" + sep.join(list(fn)) + r"(?![A-Za-z])"
        if re.search(pattern, text):
            found.append(fn)
    return found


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

    checked_any_unit = False
    if isinstance(input_units_raw, dict) and input_units_raw:
        parsed_env: Dict[str, Tuple[float, Dict[str, float]]] = {}
        for var, u_str in input_units_raw.items():
            if isinstance(u_str, str) and u_str.strip() and u_str.strip().lower() != "unreported":
                try:
                    parsed_env[var] = parse_unit_expr(u_str)
                except ValueError as exc:
                    issues.append(f"Invalid input unit for '{var}': {exc}")
        if parsed_env and not issues:
            checked_any_unit = True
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
        checked_any_unit = True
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
            checked_any_unit = True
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

    if issues:
        dim_status = "fail"
    elif checked_any_unit:
        dim_status = "pass"
    else:
        dim_status = "unverifiable"

    return {
        "consistent": len(issues) == 0,
        "dimensional_check": dim_status,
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

    base_out: Dict[str, Any] = {
        "check_id": check_id,
        "expression": expr,
        "reported_value": reported,
        "rel_tol": rel_tol,
        "abs_tol": abs_tol,
    }
    if "units" in spec:
        base_out["units"] = spec["units"]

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

    split_fns = _detect_split_elementary_functions(tree)
    if split_fns:
        return {
            **base_out,
            "status": "parse_error",
            "computed_value": None,
            "reproduced_value": None,
            "dimensional_check": "unverifiable",
            "anomalies": ["split_function_parse_error"],
            "split_functions_detected": split_fns,
            "error": (
                f"Detected elementary function(s) split as variable multiplication: {split_fns}. "
                "Use explicit function-call syntax (e.g., cos(x), exp(x))."
            ),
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
            "status": "partial",
            "computed_value": None,
            "reproduced_value": None,
            "dimensional_check": "unverifiable",
            "missing_spec": missing_or_null,
            "missing_inputs": missing_or_null,
            "reason": "One or more required inputs/constants are missing, null, or non-finite; never substituting 0.",
        }

    try:
        computed = _eval_ast_node(tree, numeric_env)
    except UnsafeExpressionError as exc:
        return {**base_out, "status": "unsafe_expression", "computed_value": None, "reproduced_value": None, "dimensional_check": "unverifiable", "error": str(exc)}
    except (ZeroDivisionError, ValueError, OverflowError) as exc:
        return {**base_out, "status": "math_domain_error", "computed_value": None, "reproduced_value": None, "dimensional_check": "unverifiable", "error": str(exc)}

    if not math.isfinite(computed):
        return {**base_out, "status": "math_domain_error", "computed_value": None, "reproduced_value": None, "dimensional_check": "unverifiable", "error": "Computed value is not finite."}

    unit_check = _check_dimensional_consistency(spec, tree, numeric_env)
    anomalies: List[str] = []
    if not unit_check["consistent"]:
        anomalies.append("unit_mismatch")

    result: Dict[str, Any] = {
        **base_out,
        "computed_value": computed,
        "reproduced_value": computed,
        "dimensional_check": unit_check["dimensional_check"],
        "unit_check": unit_check,
        "anomalies": anomalies,
    }

    if reported is None:
        result["status"] = "unit_mismatch" if not unit_check["consistent"] else "computed_only"
        return result

    if isinstance(reported, bool) or not isinstance(reported, (int, float)) or not math.isfinite(float(reported)):
        result["status"] = "partial"
        result["missing_spec"] = ["reported_value"]
        result["reason"] = "reported_value is non-numeric or non-finite."
        return result

    rep_val = float(reported)
    abs_err = abs(computed - rep_val)
    denom = max(abs(computed), abs(rep_val))
    rel_err = (abs_err / denom) if denom > 0 else 0.0

    result["abs_error"] = abs_err
    result["abs_err"] = abs_err
    result["rel_error"] = rel_err
    result["rel_err_pct"] = round(rel_err * 100.0, 6)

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
    elif within_tol:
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
# Subcommand 4: verify-output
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


def _is_portable_relative_path(path_val: str) -> Tuple[bool, Optional[str]]:
    p = path_val.strip()
    if not p:
        return False, "empty path"
    if p.startswith(("/", "\\", "~")) or re.match(r"^[A-Za-z]:[\\/]", p) or p.lower().startswith("file://"):
        return False, f"non-portable absolute path '{p}'"
    parts = re.split(r"[\\/]+", p)
    if ".." in parts:
        return False, f"path traversal ('..') not allowed in '{p}'"
    return True, None


def _validate_source_entry(src: Any, idx: int, seen_ids: Set[str]) -> List[str]:
    errs: List[str] = []
    if isinstance(src, str):
        if not src.strip():
            return [f"sources[{idx}] must be a non-empty string or source object."]
        return errs
    if not isinstance(src, dict):
        return [f"sources[{idx}] must be a non-empty string or JSON object with portable relative 'path' and locator."]

    src_id = src.get("id")
    if src_id is not None:
        if not isinstance(src_id, str) or not src_id.strip():
            errs.append(f"sources[{idx}].id must be a non-empty string if present.")
        elif src_id in seen_ids:
            errs.append(f"Duplicate sources id '{src_id}' at sources[{idx}].")
        else:
            seen_ids.add(src_id)

    raw_path = src.get("path") if "path" in src else src.get("file")
    if not isinstance(raw_path, str) or not raw_path.strip():
        errs.append(f"sources[{idx}] missing portable relative 'path' (or 'file').")
    else:
        ok, reason = _is_portable_relative_path(raw_path)
        if not ok:
            errs.append(f"sources[{idx}] invalid path: {reason}.")

    if "sha256" in src and src.get("sha256") is not None:
        sha = src.get("sha256")
        if not isinstance(sha, str) or not SHA256_RE.fullmatch(sha.strip()):
            errs.append(f"sources[{idx}] invalid 64-hex 'sha256' digest.")

    has_loc = False
    for key in ("locator", "source_locator", "xpath", "page", "section", "formula_id", "eq_id", "eq_num", "id"):
        val = src.get(key)
        if isinstance(val, (str, int)) and str(val).strip():
            has_loc = True
            break
    if not has_loc:
        errs.append(f"sources[{idx}] lacks a non-empty evidence locator.")

    return errs


def _validate_uncertainty_entry(entry: Any, idx: int, seen_ids: Set[str]) -> List[str]:
    errs: List[str] = []
    if isinstance(entry, str):
        if not entry.strip():
            return [f"uncertainties[{idx}] string must be non-empty."]
        return errs
    if not isinstance(entry, dict):
        return [
            f"uncertainties[{idx}] must be a non-empty string or structured object "
            "{{id, category, severity, affected_ids, description}}."
        ]

    uid = entry.get("id")
    if not isinstance(uid, str) or not uid.strip():
        errs.append(f"uncertainties[{idx}] missing non-empty string 'id'.")
    elif uid in seen_ids:
        errs.append(f"Duplicate uncertainties id '{uid}' at uncertainties[{idx}].")
    else:
        seen_ids.add(uid)

    cat = entry.get("category")
    if not isinstance(cat, str) or cat not in VALID_UNCERTAINTY_CATEGORIES:
        errs.append(
            f"uncertainties[{idx}] invalid or missing 'category': {cat!r}. "
            f"Allowed: {sorted(VALID_UNCERTAINTY_CATEGORIES)}"
        )

    sev = entry.get("severity")
    if not isinstance(sev, str) or sev not in VALID_UNCERTAINTY_SEVERITIES:
        errs.append(
            f"uncertainties[{idx}] invalid or missing 'severity': {sev!r}. "
            f"Allowed: {sorted(VALID_UNCERTAINTY_SEVERITIES)}"
        )

    affected = entry.get("affected_ids")
    if not isinstance(affected, list) or not all(isinstance(x, str) and x.strip() for x in affected):
        errs.append(f"uncertainties[{idx}].affected_ids must be a list of non-empty strings.")

    desc = entry.get("description")
    if not isinstance(desc, str) or not desc.strip():
        errs.append(f"uncertainties[{idx}] missing non-empty string 'description'.")

    return errs


def verify_output_result(result_data: Any, contract_data: Optional[Any] = None) -> Dict[str, Any]:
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

    # 3. sources with portable relative paths, 64-hex sha256, and locators
    sources = result_data.get("sources")
    checked_fields.append("sources")
    if not isinstance(sources, list) or len(sources) == 0:
        errors.append("Missing or empty 'sources' list.")
    else:
        seen_src_ids: Set[str] = set()
        for i, src in enumerate(sources):
            errors.extend(_validate_source_entry(src, i, seen_src_ids))

    # 4. structured typed uncertainties
    uncertainties = result_data.get("uncertainties")
    if uncertainties is None and "uncertainty" in result_data:
        uncertainties = result_data.get("uncertainty")
    checked_fields.append("uncertainties")
    if not isinstance(uncertainties, list):
        errors.append("Missing 'uncertainties' list (must be a JSON array, even if empty for completed cases).")
    else:
        seen_unc_ids: Set[str] = set()
        for i, unc in enumerate(uncertainties):
            errors.extend(_validate_uncertainty_entry(unc, i, seen_unc_ids))

    # 5. partial / insufficient_evidence requirements
    if status in ("partial", "insufficient_evidence"):
        missing_list = None
        for key in ("missing_spec", "missing_items", "missing_materials", "missing_evidence", "limitations"):
            val = result_data.get(key)
            if isinstance(val, list) and len(val) > 0:
                missing_list = val
                break
        if missing_list is None:
            errors.append(
                f"Status '{status}' requires explicitly listing missing items in "
                "'missing_spec' (or 'missing_items'/'missing_materials'/'missing_evidence'/'limitations')."
            )
        if not isinstance(uncertainties, list) or len(uncertainties) == 0:
            errors.append(f"Status '{status}' requires at least one entry in 'uncertainties'.")
        reason = result_data.get("status_reason") or result_data.get("reason")
        if not isinstance(reason, str) or not reason.strip():
            warnings.append(f"Status '{status}' should include a concise 'status_reason'.")

    # 6. Elementary-function integrity & dimensional_check validation
    formulas_list = result_data.get("formulas")
    if isinstance(formulas_list, list):
        for i, f_item in enumerate(formulas_list):
            if isinstance(f_item, dict):
                latex_val = f_item.get("latex")
                if isinstance(latex_val, str) and latex_val.strip():
                    bal_ok, bal_errs = check_latex_balance(latex_val)
                    if not bal_ok:
                        errors.append(f"formulas[{i}] unbalanced LaTeX: {'; '.join(bal_errs)}")
                    split_hits = _detect_split_functions_in_latex(latex_val)
                    if split_hits:
                        errors.append(
                            f"formulas[{i}] contains split elementary function(s) {split_hits} in LaTeX."
                        )

    checks_list = result_data.get("numeric_checks")
    if isinstance(checks_list, list):
        for i, chk in enumerate(checks_list):
            if isinstance(chk, dict):
                expr_val = chk.get("expression")
                if isinstance(expr_val, str) and expr_val.strip():
                    try:
                        chk_tree = ast.parse(expr_val, mode="eval")
                        split_hits = _detect_split_elementary_functions(chk_tree)
                        if split_hits:
                            errors.append(
                                f"numeric_checks[{i}] contains split elementary function(s) {split_hits} in expression."
                            )
                    except SyntaxError:
                        pass
                dim_chk = chk.get("dimensional_check")
                if dim_chk is not None and dim_chk not in ("pass", "fail", "unverifiable"):
                    errors.append(
                        f"numeric_checks[{i}].dimensional_check must be 'pass', 'fail', or 'unverifiable', got {dim_chk!r}."
                    )

    # 7. Optional output_contract check
    if contract_data is not None:
        req_fields = _extract_contract_fields(contract_data)
        for field in req_fields:
            checked_fields.append(field)
            if field not in result_data:
                errors.append(f"Missing required output_contract field: '{field}'.")

    return {
        "passed": len(errors) == 0,
        "status": status,
        "case_id": case_id,
        "checked_fields": list(dict.fromkeys(checked_fields)),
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
    p_vars.add_argument("--strict", action="store_true", help="Exit with code 1 if audit fails")

    p_num = sub.add_parser("verify-numeric", help="Safely evaluate and compare numerical formulas and units.")
    p_num.add_argument("--spec", required=True, help="Path to numeric verification spec JSON")
    p_num.add_argument("--out", help="Optional path to write JSON output")
    p_num.add_argument("--strict", action="store_true", help="Exit with code 1 if verification fails")

    p_out = sub.add_parser("verify-output", help="Verify final result.json against output contract.")
    p_out.add_argument("--result", required=True, help="Path to result.json")
    p_out.add_argument("--contract", help="Optional path to case.json or output_contract JSON")
    p_out.add_argument("--out", help="Optional path to write JSON output")
    p_out.add_argument("--strict", action="store_true", help="Exit with code 1 if output check fails")

    args = parser.parse_args(argv)

    if args.command == "parse-mathml":
        res = parse_mathml_file(Path(args.xml))
        _emit_json(res, args.out)
        return 0

    if args.command == "check-vars":
        formulas_data = json.loads(Path(args.formulas).read_text(encoding="utf-8"))
        vars_data = json.loads(Path(args.vars).read_text(encoding="utf-8"))
        res = check_variables(formulas_data, vars_data)
        _emit_json(res, args.out)
        return 1 if (args.strict and not res.get("passed")) else 0

    if args.command == "verify-numeric":
        spec_data = json.loads(Path(args.spec).read_text(encoding="utf-8"))
        res = verify_numeric_spec(spec_data)
        _emit_json(res, args.out)
        return 1 if (args.strict and not res.get("passed")) else 0

    if args.command == "verify-output":
        result_data = json.loads(Path(args.result).read_text(encoding="utf-8"))
        contract_data = json.loads(Path(args.contract).read_text(encoding="utf-8")) if args.contract else None
        res = verify_output_result(result_data, contract_data)
        _emit_json(res, args.out)
        return 1 if (args.strict and not res.get("passed")) else 0

    return 2


if __name__ == "__main__":
    sys.exit(main())
