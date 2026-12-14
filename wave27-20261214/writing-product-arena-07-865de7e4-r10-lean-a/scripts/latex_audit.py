#!/usr/bin/env python3
"""Deterministic, contract-friendly LaTeX source, compilation log, and package auditor.

Pure Python 3.9+ stdlib CLI with three gates (non-blocking exit 0 by default; --strict exits 1 on failure):
  1. audit-tex         Static pre-compile lint for .tex (with multi-file \\input discovery) and .bib files.
  2. audit-compile-log Parses pdflatex/xelatex/lualatex .log and bibtex/biber .blg.
  3. verify-package    Contract-friendly verification of .tex, optional .pdf/.log/.blg, result.json / latex_audit.json.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import re
import sys
from pathlib import Path
from typing import Any, Dict, List, Optional, Sequence, Set, Tuple

VERBATIM_ENVS = {
    "verbatim",
    "verbatim*",
    "lstlisting",
    "minted",
    "comment",
    "filecontents",
    "filecontents*",
}

MATH_ENVS = {
    "math",
    "displaymath",
    "equation",
    "equation*",
    "align",
    "align*",
    "alignat",
    "alignat*",
    "flalign",
    "flalign*",
    "gather",
    "gather*",
    "multline",
    "multline*",
    "eqnarray",
    "eqnarray*",
    "split",
    "aligned",
    "gathered",
    "cases",
    "dcases",
    "matrix",
    "pmatrix",
    "bmatrix",
    "vmatrix",
    "Bmatrix",
    "Vmatrix",
    "smallmatrix",
    "IEEEeqnarray",
    "IEEEeqnarray*",
}

ALIGN_ENVS = MATH_ENVS | {
    "tabular",
    "tabular*",
    "tabularx",
    "tabulary",
    "longtable",
    "supertabular",
    "array",
    "tikzcd",
    "blkarray",
}

TABLE_ENVS = {"tabular", "tabular*", "tabularx", "tabulary", "longtable"}
FLOAT_ENVS = {"figure", "figure*", "table", "table*", "sidewaystable", "sidewaystable*"}

LOCKED_TEMPLATE_CLASSES = {
    "IEEEtran",
    "llncs",
    "acmart",
    "elsarticle",
    "revtex4-2",
    "revtex4-1",
    "svjour3",
    "mdpi",
}

UNICODE_MATH_CHARS = set(
    "αβγδεζηθικλμνξπρστυφχψω"
    "ΓΔΘΛΞΠΣΥΦΨΩ"
    "±×÷≤≥≠≈∞→←↔⇒⇔∂∇∑∏∫√·−′″°∈∉⊂⊃∪∩∀∃"
)

CJK_RE = re.compile(r"[\u4e00-\u9fff\u3400-\u4dbf]")
PLACEHOLDER_RE = re.compile(
    r"(?:\b(?:TBD|TODO|FIXME|XXX|PLACEHOLDER)\b|"
    r"\[\s*(?:INSERT|TBD|TODO|FILL)[^\]]*\]|"
    r"<\s*(?:INSERT|TBD|TODO)[^>]*>)",
    re.IGNORECASE,
)

SAFE_UNDERSCORE_CMDS = (
    r"\\(?:label|ref|eqref|pageref|autoref|cref|Cref|nameref|vref|"
    r"cite[a-zA-Z*]*|nocite|includegraphics|input|include|"
    r"bibliography|addbibresource|url|href|path|graphicspath|"
    r"hypertarget|hyperlink|lstinputlisting|usepackage|documentclass|"
    r"bibliographystyle|DeclareMathOperator|newcommand|renewcommand|"
    r"setCJKmainfont|setmainfont|setsansfont|setmonofont)"
)

ABS_PATH_CMD_RE = re.compile(
    r"\\(includegraphics|input|include|bibliography|addbibresource|graphicspath)"
    r"(?:\[[^\]]*\])?\{([^}]+)\}"
)

HOST_ABS_RE = re.compile(r"^(?:/Users/|/home/|/tmp/|/var/|/opt/|/root/|/mnt/|/etc/|/private/)")
SANDBOX_ABS_RE = re.compile(r"^(?:/input/|/app/)")
WIN_ABS_RE = re.compile(r"^(?:[A-Za-z]:[/\\]|\\\\)")

MAGIC_ENGINE_RE = re.compile(r"^\s*%\s*!TEX\s+(?:TS-)?program\s*=\s*([a-zA-Z0-9_-]+)", re.IGNORECASE)
FILE_LIKE_EXT_RE = re.compile(
    r"\.(?:tex|bib|cls|sty|bst|pdf|png|jpg|jpeg|eps|svg|log|blg|aux|csv|tsv|json|jsonl|txt|md|py|sh|yaml|yml)$",
    re.IGNORECASE,
)


def sha256_file(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as fh:
        for chunk in iter(lambda: fh.read(65536), b""):
            h.update(chunk)
    return h.hexdigest()


def is_escaped(text: str, idx: int) -> bool:
    bs = 0
    j = idx - 1
    while j >= 0 and text[j] == "\\":
        bs += 1
        j -= 1
    return (bs % 2) == 1


def strip_comment(line: str) -> str:
    for i, ch in enumerate(line):
        if ch == "%" and not is_escaped(line, i):
            return line[:i]
    return line


def mask_inline_verb(line: str) -> str:
    """Replace \\verb<d>...<d> and \\lstinline<d>...<d> with spaces of equal length."""
    out = list(line)
    i = 0
    n = len(line)
    while i < n:
        m = re.match(r"\\(?:verb\*?|lstinline)(?:\[[^\]]*\])?", line[i:])
        if m:
            start = i
            j = i + m.end()
            if j < n:
                delim = line[j]
                if delim == "{" and m.group(0).startswith("\\lstinline"):
                    close = line.find("}", j + 1)
                else:
                    close = line.find(delim, j + 1)
                if close != -1:
                    for k in range(start, close + 1):
                        out[k] = " "
                    i = close + 1
                    continue
        i += 1
    return "".join(out)


def mask_command_args(line: str) -> str:
    """Mask arguments of commands that legitimately contain _, %, #, &."""
    pattern = re.compile(SAFE_UNDERSCORE_CMDS + r"(?:\[[^\]]*\])?\{([^}]*)\}")
    res = line
    for _ in range(3):
        new_res = pattern.sub(lambda m: " " * len(m.group(0)), res)
        if new_res == res:
            break
        res = new_res
    return res


def count_tabular_columns(spec: str) -> int:
    """Estimate number of columns from a LaTeX tabular column specification."""
    expanded = spec
    for _ in range(5):
        m = re.search(r"\*\{(\d+)\}\{([^{}]*)\}", expanded)
        if not m:
            break
        expanded = expanded[: m.start()] + (m.group(2) * int(m.group(1))) + expanded[m.end() :]

    def strip_braced_modifier(s: str) -> str:
        out = []
        i = 0
        while i < len(s):
            if s[i] in "@!><" and i + 1 < len(s) and s[i + 1] == "{":
                depth = 1
                i += 2
                while i < len(s) and depth > 0:
                    if s[i] == "{":
                        depth += 1
                    elif s[i] == "}":
                        depth -= 1
                    i += 1
            else:
                out.append(s[i])
                i += 1
        return "".join(out)

    cleaned = strip_braced_modifier(expanded)
    cols = 0
    i = 0
    while i < len(cleaned):
        ch = cleaned[i]
        if ch in "lcrX":
            cols += 1
            i += 1
        elif ch in "pmb" and i + 1 < len(cleaned) and cleaned[i + 1] == "{":
            cols += 1
            depth = 1
            i += 2
            while i < len(cleaned) and depth > 0:
                if cleaned[i] == "{":
                    depth += 1
                elif cleaned[i] == "}":
                    depth -= 1
                i += 1
        elif ch == "S":
            cols += 1
            i += 1
            if i < len(cleaned) and cleaned[i] == "[":
                end_b = cleaned.find("]", i + 1)
                if end_b != -1:
                    i = end_b + 1
        else:
            i += 1
    return cols


def parse_bib_files(bib_paths: Sequence[Path]) -> Tuple[Set[str], List[Dict[str, Any]]]:
    keys: Set[str] = set()
    duplicates: List[Dict[str, Any]] = []
    entry_re = re.compile(r"@([a-zA-Z]+)\s*\{\s*([^,\s]+)\s*,")
    for bp in bib_paths:
        if not bp.is_file():
            continue
        text = bp.read_text(encoding="utf-8", errors="replace")
        for lineno, line in enumerate(text.splitlines(), 1):
            for m in entry_re.finditer(line):
                etype = m.group(1).lower()
                if etype in ("string", "preamble", "comment"):
                    continue
                key = m.group(2).strip()
                if key in keys:
                    duplicates.append({"file": str(bp), "line": lineno, "key": key})
                keys.add(key)
    return keys, duplicates


def _expand_tex_inputs(tex_paths: Sequence[Path], follow_inputs: bool) -> List[Path]:
    queue: List[Path] = list(tex_paths)
    ordered: List[Path] = []
    seen: Set[Path] = set()
    while queue:
        cur = queue.pop(0)
        resolved = cur.resolve() if cur.exists() else cur
        if resolved in seen:
            continue
        seen.add(resolved)
        ordered.append(cur)
        if not follow_inputs or not cur.is_file():
            continue
        text = cur.read_text(encoding="utf-8", errors="replace")
        no_comments = "\n".join(strip_comment(l) for l in text.splitlines())
        for m in re.finditer(r"\\(?:input|include)\{([^}]+)\}", no_comments):
            raw_ref = m.group(1).strip()
            if not raw_ref or raw_ref.startswith("/") or WIN_ABS_RE.match(raw_ref) or ".." in raw_ref.split("/"):
                continue
            cand = cur.parent / raw_ref
            if not cand.is_file() and not raw_ref.endswith(".tex"):
                cand = cur.parent / f"{raw_ref}.tex"
            if cand.is_file() and cand.resolve() not in seen:
                queue.append(cand)
    return ordered


def audit_tex_files(
    tex_paths: Sequence[Path],
    bib_paths: Sequence[Path] = (),
    engine: str = "auto",
    expected_class: Optional[str] = None,
    follow_inputs: bool = True,
) -> Dict[str, Any]:
    errors: List[Dict[str, Any]] = []
    warnings: List[Dict[str, Any]] = []

    expanded_tex = _expand_tex_inputs(tex_paths, follow_inputs=follow_inputs)

    defined_labels: Dict[str, Tuple[str, int]] = {}
    referenced_labels: List[Tuple[str, str, int]] = []
    cited_keys: List[Tuple[str, str, int]] = []
    discovered_bibs: List[Path] = list(bib_paths)
    seen_bib_resolved: Set[Path] = {p.resolve() for p in discovered_bibs if p.exists()}

    detected_magic_engine: Optional[str] = None
    detected_class: Optional[str] = None
    detected_class_options: str = ""
    detected_bib_styles: List[str] = []
    uses_unicode_pkg = False
    uses_cjk_pkg = False
    uses_geometry_pkg = False
    uses_siunitx_pkg = False
    uses_siunitx_cmds = False
    has_cjk_chars = False
    table_reports: List[Dict[str, Any]] = []

    for tex_path in expanded_tex:
        if not tex_path.is_file():
            errors.append({"code": "missing_tex", "file": str(tex_path), "line": 0, "message": "TeX file not found"})
            continue

        raw_text = tex_path.read_text(encoding="utf-8", errors="replace")
        lines = raw_text.splitlines()
        fname = str(tex_path)

        for ln in lines[:10]:
            mm = MAGIC_ENGINE_RE.match(ln)
            if mm and not detected_magic_engine:
                detected_magic_engine = mm.group(1).lower()

        full_no_comments = "\n".join(strip_comment(l) for l in lines)

        m_cls = re.search(r"\\documentclass(?:\[([^\]]*)\])?\{([^}]+)\}", full_no_comments)
        if m_cls and detected_class is None:
            detected_class_options = (m_cls.group(1) or "").strip()
            detected_class = m_cls.group(2).strip()

        for m_bst in re.finditer(r"\\bibliographystyle\{([^}]+)\}", full_no_comments):
            detected_bib_styles.append(m_bst.group(1).strip())

        if re.search(r"\\usepackage(?:\[[^\]]*\])?\{[^}]*\b(?:xeCJK|ctex|fontspec|unicode-math)\b", full_no_comments):
            uses_unicode_pkg = True
        if re.search(r"\\documentclass(?:\[[^\]]*\])?\{[^}]*\b(?:ctexart|ctexrep|ctexbook|ctexbeamer)\b", full_no_comments):
            uses_unicode_pkg = True
            uses_cjk_pkg = True
        if re.search(r"\\usepackage(?:\[[^\]]*\])?\{[^}]*\b(?:xeCJK|ctex|CJKutf8)\b", full_no_comments):
            uses_cjk_pkg = True
        if re.search(r"\\usepackage(?:\[[^\]]*\])?\{[^}]*\bgeometry\b", full_no_comments):
            uses_geometry_pkg = True
        if re.search(r"\\usepackage(?:\[[^\]]*\])?\{[^}]*\bsiunitx\b", full_no_comments):
            uses_siunitx_pkg = True

        # Discover bib files referenced in TeX
        for m in re.finditer(r"\\(?:bibliography|addbibresource)(?:\[[^\]]*\])?\{([^}]+)\}", full_no_comments):
            for item in m.group(1).split(","):
                item = item.strip()
                if not item:
                    continue
                cand = tex_path.parent / (item if item.endswith(".bib") else f"{item}.bib")
                if cand.is_file() and cand.resolve() not in seen_bib_resolved:
                    discovered_bibs.append(cand)
                    seen_bib_resolved.add(cand.resolve())

        brace_stack: List[int] = []
        env_stack: List[Tuple[str, int]] = []
        float_stack: List[Dict[str, Any]] = []
        in_verbatim: Optional[str] = None
        in_document = False
        has_begin_document = r"\begin{document}" in full_no_comments

        active_table: Optional[Dict[str, Any]] = None
        prev_line_clean = ""

        for lineno, raw_line in enumerate(lines, 1):
            if in_verbatim:
                if re.search(r"\\end\{" + re.escape(in_verbatim) + r"\}", raw_line):
                    in_verbatim = None
                continue

            code_before_verb = mask_inline_verb(raw_line)
            if in_document or not has_begin_document:
                for pm in re.finditer(r"(?<=\d)%(?=\s*[A-Za-z\u4e00-\u9fff,;:\)\]])", code_before_verb):
                    if not is_escaped(code_before_verb, pm.start()):
                        earlier = code_before_verb[: pm.start()]
                        if not any(c == "%" and not is_escaped(earlier, idx) for idx, c in enumerate(earlier)):
                            errors.append(
                                {
                                    "code": "unescaped_percent",
                                    "file": fname,
                                    "line": lineno,
                                    "message": "Unescaped '%' after digit truncates remainder of line as a comment; use '\\%'.",
                                }
                            )
                            break

            line = strip_comment(code_before_verb)

            if r"\begin{document}" in line:
                in_document = True
            if r"\end{document}" in line:
                in_document = False

            vm = re.search(r"\\begin\{(" + "|".join(re.escape(e) for e in VERBATIM_ENVS) + r")\}", line)
            if vm:
                if not re.search(r"\\end\{" + re.escape(vm.group(1)) + r"\}", line[vm.end() :]):
                    in_verbatim = vm.group(1)
                continue

            # 1. Brace balance
            for idx, ch in enumerate(line):
                if ch == "{" and not is_escaped(line, idx):
                    brace_stack.append(lineno)
                elif ch == "}" and not is_escaped(line, idx):
                    if not brace_stack:
                        errors.append(
                            {
                                "code": "unbalanced_brace",
                                "file": fname,
                                "line": lineno,
                                "message": "Unmatched closing brace '}'.",
                            }
                        )
                    else:
                        brace_stack.pop()

            # 2. Environment balance + float/table capture
            for em in re.finditer(r"\\(begin|end)\{([a-zA-Z0-9*]+)\}", line):
                kind, env_name = em.group(1), em.group(2)
                if kind == "begin":
                    env_stack.append((env_name, lineno))
                    if env_name in ("eqnarray", "eqnarray*"):
                        warnings.append(
                            {
                                "code": "deprecated_eqnarray",
                                "file": fname,
                                "line": lineno,
                                "message": f"Environment '{env_name}' is deprecated and causes inconsistent spacing; prefer amsmath 'align'.",
                            }
                        )
                    if env_name in FLOAT_ENVS:
                        float_stack.append(
                            {"env": env_name, "line": lineno, "seen_caption": False, "labels_before_caption": []}
                        )
                    if env_name in TABLE_ENVS:
                        rest = line[em.end() :]
                        col_spec = ""
                        if env_name in ("tabularx", "tabular*", "tabulary"):
                            sm = re.match(r"\s*\{[^}]*\}(?:\[[^\]]*\])?\{([^}]*)\}", rest)
                            if sm:
                                col_spec = sm.group(1)
                        else:
                            sm = re.match(r"\s*(?:\[[^\]]*\])?\{([^}]*)\}", rest)
                            if sm:
                                col_spec = sm.group(1)
                        cols = count_tabular_columns(col_spec)
                        has_width_ctrl = (
                            env_name in ("tabularx", "tabular*", "tabulary")
                            or bool(re.search(r"(?:\\resizebox|\\adjustbox|sidewaystable|landscape)", prev_line_clean + " " + line))
                            or bool(re.search(r"[pmb]\{|X", col_spec))
                            or any(e in ("sidewaystable", "sidewaystable*", "landscape") for e, _ in env_stack)
                        )
                        active_table = {
                            "file": fname,
                            "line": lineno,
                            "env": env_name,
                            "columns": cols,
                            "col_spec": col_spec,
                            "has_booktabs": False,
                            "has_width_control": has_width_ctrl,
                            "has_vertical_rules": "|" in col_spec,
                        }
                else:
                    if not env_stack:
                        errors.append(
                            {
                                "code": "unbalanced_environment",
                                "file": fname,
                                "line": lineno,
                                "message": f"Stray \\end{{{env_name}}} without matching \\begin.",
                            }
                        )
                    elif env_stack[-1][0] != env_name:
                        open_env, open_line = env_stack.pop()
                        errors.append(
                            {
                                "code": "mismatched_environment",
                                "file": fname,
                                "line": lineno,
                                "message": f"Mismatched \\end{{{env_name}}} for \\begin{{{open_env}}} opened at line {open_line}.",
                            }
                        )
                    else:
                        env_stack.pop()
                        if float_stack and float_stack[-1]["env"] == env_name:
                            flt = float_stack.pop()
                            if flt["seen_caption"] and flt["labels_before_caption"]:
                                for lbl, lno in flt["labels_before_caption"]:
                                    errors.append(
                                        {
                                            "code": "label_before_caption",
                                            "file": fname,
                                            "line": lno,
                                            "message": f"\\label{{{lbl}}} placed before \\caption in {env_name}; place \\label after \\caption so \\ref resolves to the float number.",
                                        }
                                    )
                        if active_table and env_name == active_table["env"]:
                            table_reports.append(active_table)
                            if active_table["columns"] >= 5 and not active_table["has_width_control"]:
                                warnings.append(
                                    {
                                        "code": "wide_table_no_width_control",
                                        "file": fname,
                                        "line": active_table["line"],
                                        "message": (
                                            f"Wide {env_name} ({active_table['columns']} cols) lacks width control "
                                            "(tabularx, \\resizebox, adjustbox, or p{}/X columns)."
                                        ),
                                    }
                                )
                            if active_table["columns"] >= 3 and not active_table["has_booktabs"]:
                                warnings.append(
                                    {
                                        "code": "table_missing_booktabs",
                                        "file": fname,
                                        "line": active_table["line"],
                                        "message": f"{env_name} at line {active_table['line']} does not use booktabs (\\toprule/\\midrule/\\bottomrule).",
                                    }
                                )
                            if active_table["has_vertical_rules"]:
                                warnings.append(
                                    {
                                        "code": "table_vertical_rules",
                                        "file": fname,
                                        "line": active_table["line"],
                                        "message": f"{env_name} uses vertical rules '|'; publication tables prefer booktabs without vertical rules.",
                                    }
                                )
                            active_table = None

            if active_table and re.search(r"\\(?:toprule|midrule|bottomrule)\b", line):
                active_table["has_booktabs"] = True

            # Track \caption vs \label ordering in floats (handle same-line \caption{...}\label{...})
            caption_pos = None
            m_cap = re.search(r"\\caption(?:of)?(?:\[[^\]]*\])?\{", line)
            if m_cap:
                caption_pos = m_cap.start()
                if float_stack:
                    float_stack[-1]["seen_caption"] = True

            # 3. Labels, Refs, Citations
            for lm in re.finditer(r"\\label\{([^}]+)\}", line):
                lbl = lm.group(1).strip()
                if float_stack:
                    top_flt = float_stack[-1]
                    in_subfloat = any(e in ("subfigure", "subtable", "minipage") for e, _ in env_stack)
                    if not in_subfloat:
                        if not top_flt["seen_caption"]:
                            top_flt["labels_before_caption"].append((lbl, lineno))
                        elif caption_pos is not None and lm.start() < caption_pos:
                            top_flt["labels_before_caption"].append((lbl, lineno))
                if lbl in defined_labels:
                    prev_f, prev_l = defined_labels[lbl]
                    errors.append(
                        {
                            "code": "duplicate_label",
                            "file": fname,
                            "line": lineno,
                            "message": f"Duplicate \\label{{{lbl}}} (first defined at {prev_f}:{prev_l}).",
                        }
                    )
                else:
                    defined_labels[lbl] = (fname, lineno)

            for rm in re.finditer(r"\\(?:ref|eqref|pageref|autoref|cref|Cref|nameref|vref)\{([^}]+)\}", line):
                for key in rm.group(1).split(","):
                    k = key.strip()
                    if k:
                        referenced_labels.append((k, fname, lineno))

            for cm in re.finditer(
                r"\\(?:cite[a-zA-Z*]*|autocite|textcite|parencite|footcite|fullcite|nocite)"
                r"(?:\[[^\]]*\])*\{([^}]+)\}",
                line,
            ):
                for key in cm.group(1).split(","):
                    k = key.strip()
                    if k and k != "*":
                        cited_keys.append((k, fname, lineno))

            # 4. Hardcoded absolute paths in .tex
            for apm in ABS_PATH_CMD_RE.finditer(line):
                cmd_name, arg = apm.group(1), apm.group(2).strip()
                for part in arg.split(","):
                    p = part.strip().strip("{}")
                    if HOST_ABS_RE.match(p) or WIN_ABS_RE.match(p):
                        errors.append(
                            {
                                "code": "hardcoded_absolute_path",
                                "file": fname,
                                "line": lineno,
                                "message": f"\\{cmd_name} uses non-portable host path '{p}'.",
                            }
                        )
                    elif SANDBOX_ABS_RE.match(p):
                        warnings.append(
                            {
                                "code": "sandbox_absolute_path_in_tex",
                                "file": fname,
                                "line": lineno,
                                "message": f"\\{cmd_name} uses sandbox path '{p}'; prefer relative POSIX path in delivered .tex for recipient portability.",
                            }
                        )

            # Body-only checks
            if in_document or not has_begin_document:
                if re.search(r"\\(?:qty|unit|SI|si)\{", line):
                    uses_siunitx_cmds = True

                masked_for_url = mask_command_args(line)
                for um in re.finditer(r"https?://[^\s\}]+", masked_for_url):
                    url_str = um.group(0)
                    if any(ch in url_str for ch in ("_", "#", "%")):
                        errors.append(
                            {
                                "code": "unescaped_url_special",
                                "file": fname,
                                "line": lineno,
                                "message": f"Raw URL '{url_str}' contains unescaped LaTeX specials; wrap in \\url{{...}} or \\href{{...}}{{...}}.",
                            }
                        )

                in_math_env = any(e in MATH_ENVS for e, _ in env_stack)
                in_align_env = any(e in ALIGN_ENVS for e, _ in env_stack)
                prose = masked_for_url
                if not in_math_env:
                    no_dd = re.sub(r"(?<!\\)\$\$", "  ", prose)
                    dollar_positions = [i for i, c in enumerate(no_dd) if c == "$" and not is_escaped(no_dd, i)]
                    if len(dollar_positions) % 2 == 1:
                        errors.append(
                            {
                                "code": "unbalanced_math_dollar",
                                "file": fname,
                                "line": lineno,
                                "message": "Unbalanced '$' on line (possible unescaped currency '$' or unclosed inline math).",
                            }
                        )
                    prose_no_math = re.sub(r"(?<!\\)\$[^$]*(?<!\\)\$", " ", no_dd)
                    prose_no_math = re.sub(r"\\\(.*?\\\)", " ", prose_no_math)
                    prose_no_math = re.sub(r"\\\[.*?\\\]", " ", prose_no_math)

                    for idx, ch in enumerate(prose_no_math):
                        if ch == "_" and not is_escaped(prose_no_math, idx):
                            errors.append(
                                {
                                    "code": "unescaped_underscore",
                                    "file": fname,
                                    "line": lineno,
                                    "message": "Unescaped '_' in prose outside math mode; use '\\_' or math mode.",
                                }
                            )
                            break

                    if not in_align_env:
                        for idx, ch in enumerate(prose_no_math):
                            if ch == "&" and not is_escaped(prose_no_math, idx):
                                errors.append(
                                    {
                                        "code": "unescaped_ampersand",
                                        "file": fname,
                                        "line": lineno,
                                        "message": "Unescaped '&' outside tabular/alignment environment; use '\\&'.",
                                    }
                                )
                                break

                    if not re.search(r"\\(?:newcommand|renewcommand|def|edef|gdef|xdef)\b", line):
                        for idx, ch in enumerate(prose_no_math):
                            if ch == "#" and not is_escaped(prose_no_math, idx):
                                errors.append(
                                    {
                                        "code": "unescaped_hash",
                                        "file": fname,
                                        "line": lineno,
                                        "message": "Unescaped '#' in prose; use '\\#'.",
                                    }
                                )
                                break

                pm = PLACEHOLDER_RE.search(line)
                if pm:
                    errors.append(
                        {
                            "code": "placeholder_token",
                            "file": fname,
                            "line": lineno,
                            "message": f"Unresolved placeholder token '{pm.group(0)}' in document text.",
                        }
                    )

                if CJK_RE.search(line):
                    has_cjk_chars = True

                bad_uni = sorted({c for c in line if c in UNICODE_MATH_CHARS})
                if bad_uni:
                    eff_eng = engine if engine != "auto" else (detected_magic_engine or ("xelatex" if uses_unicode_pkg else "pdflatex"))
                    if eff_eng == "pdflatex":
                        errors.append(
                            {
                                "code": "unicode_math_in_pdflatex",
                                "file": fname,
                                "line": lineno,
                                "message": f"Raw Unicode math symbol(s) {''.join(bad_uni)} in pdflatex mode; use LaTeX math commands or XeLaTeX/LuaLaTeX.",
                            }
                        )

            prev_line_clean = line

        for unclosed_line in brace_stack:
            errors.append(
                {
                    "code": "unbalanced_brace",
                    "file": fname,
                    "line": unclosed_line,
                    "message": f"Unclosed opening brace '{{' from line {unclosed_line}.",
                }
            )
        for env_name, open_line in env_stack:
            errors.append(
                {
                    "code": "unbalanced_environment",
                    "file": fname,
                    "line": open_line,
                    "message": f"Unclosed \\begin{{{env_name}}} from line {open_line}.",
                }
            )

    # Template preservation checks
    if expected_class:
        if detected_class is None:
            errors.append(
                {
                    "code": "missing_documentclass",
                    "file": str(expanded_tex[0]) if expanded_tex else "",
                    "line": 1,
                    "message": f"Expected \\documentclass{{{expected_class}}} but no \\documentclass found.",
                }
            )
        elif detected_class != expected_class.strip():
            errors.append(
                {
                    "code": "documentclass_mismatch",
                    "file": str(expanded_tex[0]) if expanded_tex else "",
                    "line": 1,
                    "message": f"Template class mismatch: expected '{expected_class}', found '{detected_class}'. Do not downgrade or replace journal templates.",
                }
            )

    if detected_class in LOCKED_TEMPLATE_CLASSES and uses_geometry_pkg:
        warnings.append(
            {
                "code": "template_geometry_override",
                "file": str(expanded_tex[0]) if expanded_tex else "",
                "line": 1,
                "message": f"Loaded 'geometry' with locked journal class '{detected_class}'; this may break required publisher margins.",
            }
        )

    if uses_siunitx_cmds and not uses_siunitx_pkg:
        warnings.append(
            {
                "code": "siunitx_not_loaded",
                "file": str(expanded_tex[0]) if expanded_tex else "",
                "line": 1,
                "message": "Uses \\qty/\\unit/\\SI/\\si without loading \\usepackage{siunitx}.",
            }
        )

    # Cross-reference integrity across all input .tex files
    for key, fname, lineno in referenced_labels:
        if key not in defined_labels:
            errors.append(
                {
                    "code": "orphan_ref",
                    "file": fname,
                    "line": lineno,
                    "message": f"Reference '{key}' has no matching \\label{{{key}}}.",
                }
            )

    bib_keys, bib_dups = parse_bib_files(discovered_bibs)
    for dup in bib_dups:
        warnings.append(
            {
                "code": "duplicate_bib_key",
                "file": dup["file"],
                "line": dup["line"],
                "message": f"Duplicate bibliography key '{dup['key']}'.",
            }
        )
    if discovered_bibs:
        for key, fname, lineno in cited_keys:
            if key not in bib_keys:
                errors.append(
                    {
                        "code": "orphan_cite",
                        "file": fname,
                        "line": lineno,
                        "message": f"Citation key '{key}' not found in loaded .bib file(s).",
                    }
                )

    # CJK / engine mismatch check
    eff_engine = engine if engine != "auto" else (detected_magic_engine or ("xelatex" if (uses_unicode_pkg or has_cjk_chars) else "pdflatex"))
    if (uses_unicode_pkg or has_cjk_chars) and (engine == "pdflatex" or detected_magic_engine == "pdflatex"):
        errors.append(
            {
                "code": "cjk_engine_mismatch",
                "file": str(expanded_tex[0]) if expanded_tex else "",
                "line": 1,
                "message": "Document uses CJK/xeCJK/ctex/fontspec/unicode-math, which requires xelatex or lualatex (not pdflatex).",
            }
        )
    elif has_cjk_chars and not uses_cjk_pkg:
        errors.append(
            {
                "code": "cjk_without_package",
                "file": str(expanded_tex[0]) if expanded_tex else "",
                "line": 1,
                "message": "Document contains CJK characters without loading xeCJK, ctex, or CJKutf8.",
            }
        )

    return {
        "gate": "audit-tex",
        "status": "pass" if not errors else "fail",
        "recommended_engine": eff_engine,
        "template": {
            "documentclass": detected_class,
            "options": detected_class_options,
            "twocolumn": "twocolumn" in detected_class_options or detected_class == "IEEEtran",
            "bibliographystyles": detected_bib_styles,
        },
        "summary": {
            "tex_files": len(expanded_tex),
            "bib_files": len(discovered_bibs),
            "labels_defined": len(defined_labels),
            "refs_checked": len(referenced_labels),
            "cites_checked": len(cited_keys),
            "tables_inspected": len(table_reports),
            "error_count": len(errors),
            "warning_count": len(warnings),
        },
        "errors": errors,
        "warnings": warnings,
        "tables": table_reports,
    }


def audit_compile_log(
    log_path: Path,
    blg_path: Optional[Path] = None,
    max_overfull_pt: float = 1.0,
) -> Dict[str, Any]:
    if not log_path.is_file():
        err = {"code": "missing_log", "message": f"Log file not found: {log_path}"}
        return {
            "gate": "audit-compile-log",
            "status": "fail",
            "errors": [err],
            "warnings": [],
            "summary": {"error_count": 1, "warning_count": 0},
        }

    text = log_path.read_text(encoding="utf-8", errors="replace")
    lines = text.splitlines()

    fatal_errors: List[Dict[str, Any]] = []
    undefined_refs: List[Dict[str, Any]] = []
    undefined_cites: List[Dict[str, Any]] = []
    missing_assets: List[Dict[str, Any]] = []
    unconverged: List[Dict[str, Any]] = []
    multiply_defined: List[Dict[str, Any]] = []
    overfull_hbox: List[Dict[str, Any]] = []
    overfull_vbox: List[Dict[str, Any]] = []
    blg_errors: List[Dict[str, Any]] = []
    layout_warnings: List[Dict[str, Any]] = []

    i = 0
    while i < len(lines):
        ln = lines[i]

        if ln.startswith("! "):
            src_line = None
            for look in range(1, min(6, len(lines) - i)):
                lm = re.match(r"^l\.(\d+)\b", lines[i + look])
                if lm:
                    src_line = int(lm.group(1))
                    break
            fatal_errors.append({"log_line": i + 1, "source_line": src_line, "message": ln.strip()})
            if "not found" in ln.lower() or "font" in ln.lower():
                missing_assets.append({"log_line": i + 1, "message": ln.strip()})
        elif re.match(r"^[^:\s]+\.tex:(\d+):\s+(.+)$", ln):
            fm = re.match(r"^([^:\s]+\.tex):(\d+):\s+(.+)$", ln)
            if fm:
                fatal_errors.append(
                    {"log_line": i + 1, "file": fm.group(1), "source_line": int(fm.group(2)), "message": fm.group(3).strip()}
                )
        elif "Fatal error occurred" in ln or "Emergency stop" in ln or "Runaway argument?" in ln or "Package siunitx Error:" in ln:
            fatal_errors.append({"log_line": i + 1, "message": ln.strip()})

        m_ref = re.search(r"LaTeX Warning: Reference `([^']+)' on page (\S+) undefined on input line (\d+)", ln)
        if m_ref:
            undefined_refs.append({"key": m_ref.group(1), "page": m_ref.group(2), "source_line": int(m_ref.group(3))})
        elif "There were undefined references" in ln and not undefined_refs:
            undefined_refs.append({"key": "<summary>", "message": ln.strip()})

        m_cite = re.search(r"(?:LaTeX|Package natbib) Warning: Citation `([^']+)' on page (\S+) undefined(?: on input line (\d+))?", ln)
        if m_cite:
            undefined_cites.append(
                {
                    "key": m_cite.group(1),
                    "page": m_cite.group(2),
                    "source_line": int(m_cite.group(3)) if m_cite.group(3) else None,
                }
            )
        elif "Package biblatex Warning: The following entry could not be found" in ln:
            undefined_cites.append({"key": "<biblatex>", "message": ln.strip()})

        m_dup = re.search(r"LaTeX Warning: Label `([^']+)' multiply defined", ln)
        if m_dup:
            multiply_defined.append({"label": m_dup.group(1), "log_line": i + 1})

        if (
            "Label(s) may have changed. Rerun" in ln
            or "Rerun to get cross-references right" in ln
            or "Please (re)run Biber" in ln
            or "Rerun LaTeX" in ln
        ):
            unconverged.append({"log_line": i + 1, "message": ln.strip()})

        if re.search(r"File `([^']+)' not found", ln) or "Missing character: There is no " in ln or re.search(r"Font .+ not loadable", ln):
            if not ln.startswith("! "):
                missing_assets.append({"log_line": i + 1, "message": ln.strip()})

        m_oh = re.search(
            r"Overfull \\hbox \((\d+(?:\.\d+)?)pt too wide\) (?:in (?:paragraph|alignment) at lines (\d+)--(\d+)|detected at line (\d+)|has occurred while \\output is active)",
            ln,
        )
        if m_oh:
            pt = float(m_oh.group(1))
            l_start = int(m_oh.group(2) or m_oh.group(4)) if (m_oh.group(2) or m_oh.group(4)) else None
            l_end = int(m_oh.group(3)) if m_oh.group(3) else l_start
            overfull_hbox.append(
                {
                    "pt_excess": pt,
                    "line_start": l_start,
                    "line_end": l_end,
                    "exceeds_threshold": pt > max_overfull_pt,
                    "message": ln.strip(),
                }
            )

        m_ov = re.search(r"Overfull \\vbox \((\d+(?:\.\d+)?)pt too high\)", ln)
        if m_ov:
            pt = float(m_ov.group(1))
            overfull_vbox.append(
                {
                    "pt_excess": pt,
                    "exceeds_threshold": pt > max_overfull_pt,
                    "message": ln.strip(),
                }
            )

        if "Float too large for page" in ln:
            layout_warnings.append({"code": "float_too_large", "log_line": i + 1, "message": ln.strip()})
        elif "LaTeX Font Warning: Some font shapes were not available" in ln:
            layout_warnings.append({"code": "font_substitution", "log_line": i + 1, "message": ln.strip()})
        elif "Underfull \\hbox (badness 10000)" in ln:
            layout_warnings.append({"code": "underfull_hbox_10000", "log_line": i + 1, "message": ln.strip()})

        i += 1

    if blg_path:
        if not blg_path.is_file():
            blg_errors.append({"message": f"Bibliography log not found: {blg_path}"})
        else:
            for blino, bln in enumerate(blg_path.read_text(encoding="utf-8", errors="replace").splitlines(), 1):
                m_bcite = re.search(r"I didn't find a database entry for [\"']([^\"']+)[\"']", bln)
                if m_bcite:
                    undefined_cites.append({"key": m_bcite.group(1), "source": "blg", "log_line": blino})
                elif re.search(r"^ERROR\s+-|\(There (?:was|were) [1-9]\d* error message", bln):
                    blg_errors.append({"log_line": blino, "message": bln.strip()})
                elif re.search(r"^WARN\s+-", bln):
                    layout_warnings.append({"code": "biber_warning", "log_line": blino, "message": bln.strip()})

    oh_bad = [x for x in overfull_hbox if x["exceeds_threshold"]]
    ov_bad = [x for x in overfull_vbox if x["exceeds_threshold"]]

    errors: List[Dict[str, Any]] = []
    for item in fatal_errors:
        errors.append({"code": "fatal_error", **item})
    for item in undefined_refs:
        errors.append({"code": "undefined_ref", **item})
    for item in undefined_cites:
        errors.append({"code": "undefined_cite", **item})
    for item in missing_assets:
        errors.append({"code": "missing_asset_or_font", **item})
    for item in unconverged:
        errors.append({"code": "unconverged_rerun", **item})
    for item in multiply_defined:
        errors.append({"code": "multiply_defined_label", **item})
    for item in oh_bad:
        errors.append({"code": "overfull_hbox", **item})
    for item in ov_bad:
        errors.append({"code": "overfull_vbox", **item})
    for item in blg_errors:
        errors.append({"code": "blg_error", **item})

    warnings: List[Dict[str, Any]] = list(layout_warnings)
    for item in overfull_hbox:
        if not item["exceeds_threshold"]:
            warnings.append({"code": "minor_overfull_hbox", **item})

    return {
        "gate": "audit-compile-log",
        "status": "fail" if errors else "pass",
        "max_overfull_pt_threshold": max_overfull_pt,
        "summary": {
            "fatal_errors": len(fatal_errors),
            "undefined_refs": len(undefined_refs),
            "undefined_cites": len(undefined_cites),
            "missing_assets_or_fonts": len(missing_assets),
            "unconverged_warnings": len(unconverged),
            "multiply_defined_labels": len(multiply_defined),
            "overfull_hbox_total": len(overfull_hbox),
            "overfull_hbox_over_threshold": len(oh_bad),
            "max_overfull_hbox_pt": max((x["pt_excess"] for x in overfull_hbox), default=0.0),
            "overfull_vbox_over_threshold": len(ov_bad),
            "max_overfull_vbox_pt": max((x["pt_excess"] for x in overfull_vbox), default=0.0),
            "blg_errors": len(blg_errors),
            "error_count": len(errors),
            "warning_count": len(warnings),
        },
        "errors": errors,
        "warnings": warnings,
        "fatal_errors": fatal_errors,
        "undefined_refs": undefined_refs,
        "undefined_cites": undefined_cites,
        "missing_assets_or_fonts": missing_assets,
        "unconverged_warnings": unconverged,
        "multiply_defined_labels": multiply_defined,
        "overfull_hbox": overfull_hbox,
        "overfull_vbox": overfull_vbox,
        "blg_errors": blg_errors,
        "layout_warnings": layout_warnings,
    }


def is_allowed_source_path(p: str) -> Tuple[bool, str]:
    """Accept portable relative POSIX paths as well as Harbor /input/... and /app/... paths."""
    if not p:
        return False, "empty path"
    if "\\" in p or WIN_ABS_RE.match(p):
        return False, f"non-portable Windows path '{p}'"
    if HOST_ABS_RE.match(p):
        return False, f"non-portable host path '{p}'"
    parts = [seg for seg in p.split("/") if seg]
    if any(seg == ".." for seg in parts):
        return False, f"parent traversal '..' not allowed in '{p}'"
    if p.startswith("/"):
        if SANDBOX_ABS_RE.match(p):
            return True, "sandbox"
        return False, f"non-portable absolute path '{p}'"
    return True, "relative"


def _looks_like_path(s: str) -> bool:
    return (
        s.startswith(("/", "./", "../"))
        or bool(WIN_ABS_RE.match(s))
        or bool(FILE_LIKE_EXT_RE.search(s))
    )


def _validate_metadata_json(
    meta_path: Path,
    label: str,
    base_dir: Path,
    errors: List[Dict[str, Any]],
    warnings: List[Dict[str, Any]],
) -> Tuple[int, int, Optional[bool]]:
    verified_sources = 0
    uncertainties_count = 0
    pdf_compiled_flag: Optional[bool] = None

    if not meta_path.is_file():
        errors.append({"code": "missing_json", "message": f"{label} not found: {meta_path}"})
        return 0, 0, None

    try:
        data = json.loads(meta_path.read_text(encoding="utf-8"))
    except Exception as exc:
        errors.append({"code": "invalid_json", "message": f"{label} invalid JSON: {exc}"})
        return 0, 0, None

    if not isinstance(data, dict):
        errors.append({"code": "invalid_json_root", "message": f"{label} root must be a JSON object"})
        return 0, 0, None

    if "pdf_compiled" in data and isinstance(data["pdf_compiled"], bool):
        pdf_compiled_flag = data["pdf_compiled"]

    if "sources" in data:
        sources = data["sources"]
        if not isinstance(sources, list):
            errors.append({"code": "invalid_sources_type", "message": f"{label}.sources must be an array"})
        else:
            for idx, item in enumerate(sources):
                if isinstance(item, str):
                    s = item.strip()
                    if not s:
                        warnings.append({"code": "empty_source_entry", "message": f"{label}.sources[{idx}] is empty"})
                        continue
                    if _looks_like_path(s):
                        ok, _kind = is_allowed_source_path(s)
                        if not ok:
                            errors.append({"code": "nonportable_source_path", "message": f"{label}.sources[{idx}] has { _kind }"})
                            continue
                    verified_sources += 1
                elif isinstance(item, dict):
                    raw_path = item.get("path") or item.get("file") or item.get("uri") or ""
                    raw_path = str(raw_path).strip() if raw_path is not None else ""
                    digest = str(item.get("sha256", "")).strip().lower() if item.get("sha256") is not None else ""

                    if raw_path:
                        ok, kind = is_allowed_source_path(raw_path)
                        if not ok:
                            errors.append({"code": "nonportable_source_path", "message": f"{label}.sources[{idx}].path has {kind}"})
                            continue
                        target = Path(raw_path) if kind == "sandbox" else (base_dir / raw_path)
                        if digest:
                            if not re.fullmatch(r"[0-9a-f]{64}", digest):
                                errors.append({"code": "invalid_sha256", "message": f"{label}.sources[{idx}].sha256 is not a valid 64-char hex digest"})
                                continue
                            if not target.is_file():
                                errors.append({"code": "missing_hashed_source", "message": f"{label}.sources[{idx}].path missing on disk for sha256 check: '{raw_path}'"})
                                continue
                            actual = sha256_file(target)
                            if actual != digest:
                                errors.append(
                                    {
                                        "code": "sha256_mismatch",
                                        "message": f"{label}.sources[{idx}].sha256 mismatch for '{raw_path}' (expected {digest[:12]}, got {actual[:12]})",
                                    }
                                )
                                continue
                        elif kind == "relative" and not target.is_file():
                            warnings.append({"code": "source_not_found_locally", "message": f"{label}.sources[{idx}].path not found under root: '{raw_path}'"})
                    elif digest:
                        if not re.fullmatch(r"[0-9a-f]{64}", digest):
                            errors.append({"code": "invalid_sha256", "message": f"{label}.sources[{idx}].sha256 is not a valid 64-char hex digest"})
                            continue
                    verified_sources += 1
                else:
                    errors.append({"code": "invalid_source_entry", "message": f"{label}.sources[{idx}] must be a string or object"})

    if "uncertainties" in data:
        unc = data["uncertainties"]
        if not isinstance(unc, list):
            errors.append({"code": "invalid_uncertainties_type", "message": f"{label}.uncertainties must be an array"})
        else:
            uncertainties_count = len(unc)
            for idx, u in enumerate(unc):
                if isinstance(u, str):
                    if not u.strip():
                        warnings.append({"code": "empty_uncertainty", "message": f"{label}.uncertainties[{idx}] is empty"})
                elif isinstance(u, dict):
                    if not any(bool(v) for v in u.values()):
                        warnings.append({"code": "empty_uncertainty", "message": f"{label}.uncertainties[{idx}] has no non-empty fields"})
                else:
                    errors.append({"code": "invalid_uncertainty_entry", "message": f"{label}.uncertainties[{idx}] must be a string or object"})

    return verified_sources, uncertainties_count, pdf_compiled_flag


def verify_package(
    tex_paths: Sequence[Path],
    audit_json_path: Optional[Path] = None,
    root: Optional[Path] = None,
    pdf_path: Optional[Path] = None,
    require_pdf: bool = False,
    log_path: Optional[Path] = None,
    blg_path: Optional[Path] = None,
    bib_paths: Sequence[Path] = (),
    result_json_path: Optional[Path] = None,
    engine: str = "auto",
    expected_class: Optional[str] = None,
    max_overfull_pt: float = 1.0,
) -> Dict[str, Any]:
    errors: List[Dict[str, Any]] = []
    warnings: List[Dict[str, Any]] = []

    if root:
        base_dir = root.resolve()
    elif result_json_path:
        base_dir = result_json_path.resolve().parent
    elif audit_json_path:
        base_dir = audit_json_path.resolve().parent
    elif tex_paths:
        base_dir = tex_paths[0].resolve().parent
    else:
        base_dir = Path.cwd().resolve()

    # 1. Static TeX audit
    tex_report = audit_tex_files(tex_paths, bib_paths=bib_paths, engine=engine, expected_class=expected_class)
    if tex_report["status"] != "pass":
        errors.append({"code": "tex_audit_failed", "message": f"audit-tex failed with {tex_report['summary']['error_count']} error(s)"})
    warnings.extend(tex_report["warnings"])

    # 2. Optional compile log audit
    log_report = None
    if log_path:
        log_report = audit_compile_log(log_path, blg_path=blg_path, max_overfull_pt=max_overfull_pt)
        if log_report["status"] != "pass":
            errors.append({"code": "log_audit_failed", "message": f"audit-compile-log failed with {log_report['summary']['error_count']} error(s)"})
        warnings.extend(log_report["warnings"])

    # 3. Optional PDF check
    pdf_verified = False
    if pdf_path:
        if not pdf_path.is_file():
            errors.append({"code": "missing_pdf", "message": f"PDF not found: {pdf_path}"})
        else:
            head = pdf_path.read_bytes()[:5]
            if head != b"%PDF-":
                errors.append({"code": "invalid_pdf_header", "message": f"PDF header invalid (expected %PDF-): {pdf_path}"})
            else:
                pdf_verified = True
    elif require_pdf:
        errors.append({"code": "pdf_required", "message": "--require-pdf set but no --pdf provided"})

    # 4. Optional contract-friendly metadata validation (result.json and/or latex_audit.json)
    verified_sources = 0
    uncertainties_count = 0
    pdf_compiled_flag: Optional[bool] = None

    if audit_json_path:
        vs, uc, pf = _validate_metadata_json(audit_json_path, "latex_audit.json", base_dir, errors, warnings)
        verified_sources += vs
        uncertainties_count += uc
        if pf is not None:
            pdf_compiled_flag = pf

    if result_json_path:
        vs, uc, pf = _validate_metadata_json(result_json_path, "result.json", base_dir, errors, warnings)
        verified_sources += vs
        uncertainties_count += uc
        if pf is not None and pdf_compiled_flag is None:
            pdf_compiled_flag = pf

    if not pdf_verified and pdf_compiled_flag is False and uncertainties_count == 0:
        warnings.append(
            {
                "code": "pdf_absent_without_uncertainty_note",
                "message": "No compiled PDF verified and uncertainties[] is empty; record why PDF compilation was skipped.",
            }
        )

    issue_messages = [e["message"] for e in errors]

    return {
        "gate": "verify-package",
        "status": "pass" if not errors else "fail",
        "summary": {
            "tex_status": tex_report["status"],
            "log_status": log_report["status"] if log_report else "skipped",
            "pdf_verified": pdf_verified,
            "verified_sources": verified_sources,
            "uncertainties_count": uncertainties_count,
            "error_count": len(errors),
            "warning_count": len(warnings),
        },
        "errors": errors,
        "warnings": warnings,
        "issues": issue_messages,
        "tex_audit": tex_report["summary"],
        "log_audit": log_report["summary"] if log_report else None,
    }


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        description="Deterministic, contract-friendly LaTeX source, log, and package auditor (exits 0 by default; --strict exits 1 on failure)."
    )
    parser.add_argument("--strict", dest="strict_top", action="store_true", help="Exit with code 1 when status != pass.")
    sub = parser.add_subparsers(dest="command", required=True)

    p_tex = sub.add_parser("audit-tex", help="Static pre-compile lint on .tex (and optional .bib) files.")
    p_tex.add_argument("--tex", required=True, action="append", help="Path to .tex file (repeatable).")
    p_tex.add_argument("--bib", action="append", default=[], help="Optional path to .bib file (repeatable).")
    p_tex.add_argument("--engine", choices=("auto", "pdflatex", "xelatex", "lualatex"), default="auto")
    p_tex.add_argument("--expected-class", help="Optional required \\documentclass name to enforce template preservation.")
    p_tex.add_argument("--no-follow-inputs", action="store_true", help="Disable automatic relative \\input/\\include discovery.")
    p_tex.add_argument("--strict", dest="strict_sub", action="store_true", help="Exit with code 1 when status != pass.")

    p_log = sub.add_parser("audit-compile-log", help="Audit pdflatex/xelatex/lualatex .log and optional .blg.")
    p_log.add_argument("--log", required=True, help="Path to LaTeX compilation log.")
    p_log.add_argument("--blg", help="Optional path to BibTeX/Biber .blg log.")
    p_log.add_argument("--max-overfull-pt", type=float, default=1.0, help="Max allowed Overfull hbox/vbox in pt (default 1.0).")
    p_log.add_argument("--strict", dest="strict_sub", action="store_true", help="Exit with code 1 when status != pass.")

    p_pkg = sub.add_parser("verify-package", help="Contract-friendly verification of .tex, optional .pdf/.log, and optional JSON.")
    p_pkg.add_argument("--tex", required=True, action="append", help="Deliverable .tex file (repeatable).")
    p_pkg.add_argument("--audit-json", help="Optional companion latex_audit.json.")
    p_pkg.add_argument("--result-json", help="Optional native-contract result.json to validate.")
    p_pkg.add_argument("--root", help="Base directory for relative POSIX paths in sources[].")
    p_pkg.add_argument("--pdf", help="Optional compiled PDF to verify.")
    p_pkg.add_argument("--require-pdf", action="store_true", help="Flag error if compiled PDF is not provided.")
    p_pkg.add_argument("--log", help="Optional compilation log to audit.")
    p_pkg.add_argument("--blg", help="Optional .blg log to audit.")
    p_pkg.add_argument("--bib", action="append", default=[], help="Optional .bib file (repeatable).")
    p_pkg.add_argument("--engine", choices=("auto", "pdflatex", "xelatex", "lualatex"), default="auto")
    p_pkg.add_argument("--expected-class", help="Optional required \\documentclass name to enforce template preservation.")
    p_pkg.add_argument("--max-overfull-pt", type=float, default=1.0)
    p_pkg.add_argument("--strict", dest="strict_sub", action="store_true", help="Exit with code 1 when status != pass.")

    return parser


def main(argv: Optional[Sequence[str]] = None) -> int:
    args = build_parser().parse_args(argv)
    strict = bool(getattr(args, "strict_top", False) or getattr(args, "strict_sub", False))

    if args.command == "audit-tex":
        res = audit_tex_files(
            [Path(p) for p in args.tex],
            [Path(p) for p in args.bib],
            engine=args.engine,
            expected_class=args.expected_class,
            follow_inputs=not args.no_follow_inputs,
        )
    elif args.command == "audit-compile-log":
        res = audit_compile_log(
            Path(args.log),
            Path(args.blg) if args.blg else None,
            max_overfull_pt=args.max_overfull_pt,
        )
    else:
        res = verify_package(
            tex_paths=[Path(p) for p in args.tex],
            audit_json_path=Path(args.audit_json) if args.audit_json else None,
            root=Path(args.root) if args.root else None,
            pdf_path=Path(args.pdf) if args.pdf else None,
            require_pdf=args.require_pdf,
            log_path=Path(args.log) if args.log else None,
            blg_path=Path(args.blg) if args.blg else None,
            bib_paths=[Path(p) for p in args.bib],
            result_json_path=Path(args.result_json) if args.result_json else None,
            engine=args.engine,
            expected_class=args.expected_class,
            max_overfull_pt=args.max_overfull_pt,
        )

    print(json.dumps(res, ensure_ascii=False, indent=2))
    if strict and res.get("status") != "pass":
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
