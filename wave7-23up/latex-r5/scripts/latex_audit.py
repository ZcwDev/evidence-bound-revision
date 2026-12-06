#!/usr/bin/env python3
"""Deterministic LaTeX source, compilation log, and delivery package auditor.

Pure Python 3.9+ stdlib CLI with three gates:
  1. audit-tex         Static pre-compile lint for .tex (and optional .bib) files.
  2. audit-compile-log Parses pdflatex/xelatex/lualatex .log and bibtex/biber .blg.
  3. verify-package    Validates deliverable .tex, optional .pdf, and latex_audit.json.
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
    r"bibliographystyle|DeclareMathOperator|newcommand|renewcommand)"
)

ABS_PATH_CMD_RE = re.compile(
    r"\\(includegraphics|input|include|bibliography|addbibresource|graphicspath)"
    r"(?:\[[^\]]*\])?\{([^}]+)\}"
)

POSIX_ABS_RE = re.compile(r"^(?:/Users/|/home/|/tmp/|/var/|/opt/|/root/|/mnt/|/app/|/etc/|/private/)")
WIN_ABS_RE = re.compile(r"^(?:[A-Za-z]:[/\\]|\\\\)")

MAGIC_ENGINE_RE = re.compile(r"^\s*%\s*!TEX\s+(?:TS-)?program\s*=\s*([a-zA-Z0-9_-]+)", re.IGNORECASE)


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
    # Also mask second arg of \href{url}{text} only for url (first arg already masked above)
    return res


def count_tabular_columns(spec: str) -> int:
    """Estimate number of columns from a LaTeX tabular column specification."""
    # Expand *{N}{...}
    expanded = spec
    for _ in range(5):
        m = re.search(r"\*\{(\d+)\}\{([^{}]*)\}", expanded)
        if not m:
            break
        expanded = expanded[: m.start()] + (m.group(2) * int(m.group(1))) + expanded[m.end() :]

    # Remove @{...}, !{...}, >{...}, <{...}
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


def audit_tex_files(
    tex_paths: Sequence[Path],
    bib_paths: Sequence[Path] = (),
    engine: str = "auto",
) -> Dict[str, Any]:
    errors: List[Dict[str, Any]] = []
    warnings: List[Dict[str, Any]] = []

    defined_labels: Dict[str, Tuple[str, int]] = {}
    referenced_labels: List[Tuple[str, str, int]] = []
    cited_keys: List[Tuple[str, str, int]] = []
    discovered_bibs: List[Path] = list(bib_paths)
    seen_bib_resolved: Set[Path] = {p.resolve() for p in discovered_bibs if p.exists()}

    detected_magic_engine: Optional[str] = None
    uses_unicode_pkg = False
    uses_cjk_pkg = False
    has_cjk_chars = False
    table_reports: List[Dict[str, Any]] = []

    for tex_path in tex_paths:
        if not tex_path.is_file():
            errors.append({"code": "missing_tex", "file": str(tex_path), "line": 0, "message": "TeX file not found"})
            continue

        raw_text = tex_path.read_text(encoding="utf-8", errors="replace")
        lines = raw_text.splitlines()
        fname = str(tex_path)

        # Check magic comment in top 10 lines
        for ln in lines[:10]:
            mm = MAGIC_ENGINE_RE.match(ln)
            if mm and not detected_magic_engine:
                detected_magic_engine = mm.group(1).lower()

        # Detect packages & documentclass
        full_no_comments = "\n".join(strip_comment(l) for l in lines)
        if re.search(r"\\usepackage(?:\[[^\]]*\])?\{[^}]*\b(?:xeCJK|ctex|fontspec|unicode-math)\b", full_no_comments):
            uses_unicode_pkg = True
        if re.search(r"\\documentclass(?:\[[^\]]*\])?\{[^}]*\b(?:ctexart|ctexrep|ctexbook|ctexbeamer)\b", full_no_comments):
            uses_unicode_pkg = True
            uses_cjk_pkg = True
        if re.search(r"\\usepackage(?:\[[^\]]*\])?\{[^}]*\b(?:xeCJK|ctex|CJKutf8)\b", full_no_comments):
            uses_cjk_pkg = True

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
        in_verbatim: Optional[str] = None
        in_document = False
        has_begin_document = r"\begin{document}" in full_no_comments

        # Table tracking
        active_table: Optional[Dict[str, Any]] = None
        prev_line_clean = ""

        for lineno, raw_line in enumerate(lines, 1):
            # Check for verbatim exit first
            if in_verbatim:
                if re.search(r"\\end\{" + re.escape(in_verbatim) + r"\}", raw_line):
                    in_verbatim = None
                continue

            # Check for percent-after-digit in raw line BEFORE stripping comment (excluding comments at line start)
            # Only flag when digit% is followed by text on the same line (not end-of-line formatting %)
            code_before_verb = mask_inline_verb(raw_line)
            if in_document or not has_begin_document:
                for pm in re.finditer(r"(?<=\d)%(?=\s*[A-Za-z\u4e00-\u9fff,;:\)\]])", code_before_verb):
                    if not is_escaped(code_before_verb, pm.start()):
                        # Ensure no earlier unescaped % on this line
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

            # Check verbatim entry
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

            # 2. Environment balance + table capture
            for em in re.finditer(r"\\(begin|end)\{([a-zA-Z0-9*]+)\}", line):
                kind, env_name = em.group(1), em.group(2)
                if kind == "begin":
                    env_stack.append((env_name, lineno))
                    if env_name in TABLE_ENVS:
                        # Extract column spec
                        rest = line[em.end() :]
                        # tabularx{width}{spec} or tabular*{width}{spec}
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

            # 3. Labels, Refs, Citations
            for lm in re.finditer(r"\\label\{([^}]+)\}", line):
                lbl = lm.group(1).strip()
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

            # 4. Hardcoded absolute paths
            for apm in ABS_PATH_CMD_RE.finditer(line):
                cmd_name, arg = apm.group(1), apm.group(2).strip()
                for part in arg.split(","):
                    p = part.strip().strip("{}")
                    if POSIX_ABS_RE.match(p) or WIN_ABS_RE.match(p):
                        errors.append(
                            {
                                "code": "hardcoded_absolute_path",
                                "file": fname,
                                "line": lineno,
                                "message": f"\\{cmd_name} uses non-portable absolute path '{p}'.",
                            }
                        )

            # Body-only checks
            if in_document or not has_begin_document:
                # 5. Raw URLs with unescaped specials outside \url / \href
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

                # 6. Unescaped specials in prose (_, &, #, $)
                in_math_env = any(e in MATH_ENVS for e, _ in env_stack)
                in_align_env = any(e in ALIGN_ENVS for e, _ in env_stack)
                prose = masked_for_url
                # Strip inline math $...$ and \(...\) for prose checking, after checking $ balance
                if not in_math_env:
                    # Count unescaped single $ (ignore $$)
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
                    # Remove balanced $...$ and \(...\)
                    prose_no_math = re.sub(r"(?<!\\)\$[^$]*(?<!\\)\$", " ", no_dd)
                    prose_no_math = re.sub(r"\\\(.*?\\\)", " ", prose_no_math)
                    prose_no_math = re.sub(r"\\\[.*?\\\]", " ", prose_no_math)

                    # Unescaped underscore in prose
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

                    # Unescaped & outside alignment/tabular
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

                    # Unescaped # in prose (outside macro definitions)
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

                # 7. Placeholder tokens in visible text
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

                # 8. CJK detection
                if CJK_RE.search(line):
                    has_cjk_chars = True

                # 9. Raw Unicode math detection (recorded per line; filtered by effective engine below)
                bad_uni = sorted({c for c in line if c in UNICODE_MATH_CHARS})
                if bad_uni:
                    # Decide effective engine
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
                "file": str(tex_paths[0]) if tex_paths else "",
                "line": 1,
                "message": "Document uses CJK/xeCJK/ctex/fontspec/unicode-math, which requires xelatex or lualatex (not pdflatex).",
            }
        )
    elif has_cjk_chars and not uses_cjk_pkg:
        errors.append(
            {
                "code": "cjk_without_package",
                "file": str(tex_paths[0]) if tex_paths else "",
                "line": 1,
                "message": "Document contains CJK characters without loading xeCJK, ctex, or CJKutf8.",
            }
        )

    return {
        "gate": "audit-tex",
        "status": "pass" if not errors else "fail",
        "recommended_engine": eff_engine,
        "summary": {
            "tex_files": len(tex_paths),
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
        return {
            "gate": "audit-compile-log",
            "status": "fail",
            "errors": [{"code": "missing_log", "message": f"Log file not found: {log_path}"}],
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

    i = 0
    while i < len(lines):
        ln = lines[i]

        # Fatal TeX/LaTeX errors starting with "! "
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
        elif "Fatal error occurred" in ln or "Emergency stop" in ln or "Runaway argument?" in ln:
            fatal_errors.append({"log_line": i + 1, "message": ln.strip()})

        # Undefined references
        m_ref = re.search(r"LaTeX Warning: Reference `([^']+)' on page (\S+) undefined on input line (\d+)", ln)
        if m_ref:
            undefined_refs.append({"key": m_ref.group(1), "page": m_ref.group(2), "source_line": int(m_ref.group(3))})
        elif "There were undefined references" in ln and not undefined_refs:
            undefined_refs.append({"key": "<summary>", "message": ln.strip()})

        # Undefined citations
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

        # Multiply defined labels
        m_dup = re.search(r"LaTeX Warning: Label `([^']+)' multiply defined", ln)
        if m_dup:
            multiply_defined.append({"label": m_dup.group(1), "log_line": i + 1})

        # Unconverged multi-pass warnings
        if (
            "Label(s) may have changed. Rerun" in ln
            or "Rerun to get cross-references right" in ln
            or "Please (re)run Biber" in ln
            or "Rerun LaTeX" in ln
        ):
            unconverged.append({"log_line": i + 1, "message": ln.strip()})

        # Missing assets / fonts / characters
        if re.search(r"File `([^']+)' not found", ln) or "Missing character: There is no " in ln or re.search(r"Font .+ not loadable", ln):
            if not ln.startswith("! "):
                missing_assets.append({"log_line": i + 1, "message": ln.strip()})

        # Overfull \hbox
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

        # Overfull \vbox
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

        i += 1

    # Optional .blg parsing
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

    oh_bad = [x for x in overfull_hbox if x["exceeds_threshold"]]
    ov_bad = [x for x in overfull_vbox if x["exceeds_threshold"]]

    failed = bool(
        fatal_errors
        or undefined_refs
        or undefined_cites
        or missing_assets
        or unconverged
        or multiply_defined
        or oh_bad
        or ov_bad
        or blg_errors
    )

    return {
        "gate": "audit-compile-log",
        "status": "fail" if failed else "pass",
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
        },
        "fatal_errors": fatal_errors,
        "undefined_refs": undefined_refs,
        "undefined_cites": undefined_cites,
        "missing_assets_or_fonts": missing_assets,
        "unconverged_warnings": unconverged,
        "multiply_defined_labels": multiply_defined,
        "overfull_hbox": overfull_hbox,
        "overfull_vbox": overfull_vbox,
        "blg_errors": blg_errors,
    }


def is_portable_rel_posix(p: str) -> bool:
    if not p or p.startswith("/") or "\\" in p or re.match(r"^[A-Za-z]:", p):
        return False
    parts = p.split("/")
    return all(part not in ("", "..") for part in parts)


def verify_package(
    tex_paths: Sequence[Path],
    audit_json_path: Path,
    root: Optional[Path] = None,
    pdf_path: Optional[Path] = None,
    require_pdf: bool = False,
    log_path: Optional[Path] = None,
    blg_path: Optional[Path] = None,
    bib_paths: Sequence[Path] = (),
    result_json_path: Optional[Path] = None,
    engine: str = "auto",
    max_overfull_pt: float = 1.0,
) -> Dict[str, Any]:
    issues: List[str] = []
    base_dir = root.resolve() if root else audit_json_path.resolve().parent

    # 1. Static TeX audit
    tex_report = audit_tex_files(tex_paths, bib_paths=bib_paths, engine=engine)
    if tex_report["status"] != "pass":
        issues.append(f"audit-tex failed with {tex_report['summary']['error_count']} error(s)")

    # 2. Optional compile log audit
    log_report = None
    if log_path:
        log_report = audit_compile_log(log_path, blg_path=blg_path, max_overfull_pt=max_overfull_pt)
        if log_report["status"] != "pass":
            issues.append("audit-compile-log failed")

    # 3. Optional PDF check
    pdf_verified = False
    if pdf_path:
        if not pdf_path.is_file():
            issues.append(f"PDF not found: {pdf_path}")
        else:
            head = pdf_path.read_bytes()[:5]
            if head != b"%PDF-":
                issues.append(f"PDF header invalid (expected %PDF-): {pdf_path}")
            else:
                pdf_verified = True
    elif require_pdf:
        issues.append("--require-pdf set but no --pdf provided")

    # 4. Companion latex_audit.json validation
    verified_sources = 0
    uncertainties_count = 0
    if not audit_json_path.is_file():
        issues.append(f"latex_audit.json not found: {audit_json_path}")
    else:
        try:
            adata = json.loads(audit_json_path.read_text(encoding="utf-8"))
        except Exception as exc:
            issues.append(f"latex_audit.json invalid JSON: {exc}")
            adata = None
        if isinstance(adata, dict):
            sources = adata.get("sources")
            if not isinstance(sources, list) or not sources:
                issues.append("latex_audit.json must contain non-empty sources[]")
            else:
                for idx, item in enumerate(sources):
                    if not isinstance(item, dict):
                        issues.append(f"sources[{idx}] must be an object")
                        continue
                    rel_p = str(item.get("path", ""))
                    digest = str(item.get("sha256", "")).lower()
                    if not is_portable_rel_posix(rel_p):
                        issues.append(f"sources[{idx}].path is not a portable relative POSIX path: '{rel_p}'")
                        continue
                    if not re.fullmatch(r"[0-9a-f]{64}", digest):
                        issues.append(f"sources[{idx}].sha256 is not a valid 64-char hex digest")
                        continue
                    target = base_dir / rel_p
                    if not target.is_file():
                        issues.append(f"sources[{idx}].path missing on disk: '{rel_p}'")
                        continue
                    actual = sha256_file(target)
                    if actual != digest:
                        issues.append(f"sources[{idx}].sha256 mismatch for '{rel_p}' (expected {digest[:12]}, got {actual[:12]})")
                        continue
                    verified_sources += 1

            uncertainties = adata.get("uncertainties")
            if not isinstance(uncertainties, list):
                issues.append("latex_audit.json must contain uncertainties[] array")
            else:
                uncertainties_count = len(uncertainties)
                for idx, u in enumerate(uncertainties):
                    if not isinstance(u, dict):
                        issues.append(f"uncertainties[{idx}] must be an object")
                        continue
                    has_what = bool(u.get("item") or u.get("description"))
                    has_why = bool(u.get("reason") or u.get("impact"))
                    if not (has_what and has_why):
                        issues.append(f"uncertainties[{idx}] must include non-empty item/description and reason/impact")
                if not pdf_verified and not adata.get("pdf_compiled", False) and uncertainties_count == 0:
                    issues.append("No compiled PDF verified; uncertainties[] must record why compilation/PDF is absent")
        elif adata is not None:
            issues.append("latex_audit.json root must be a JSON object")

    # 5. Optional contract-agnostic result.json strict JSON check
    if result_json_path:
        if not result_json_path.is_file():
            issues.append(f"result.json not found: {result_json_path}")
        else:
            try:
                rdata = json.loads(result_json_path.read_text(encoding="utf-8"))
                if not isinstance(rdata, dict):
                    issues.append("result.json root must be a JSON object")
            except Exception as exc:
                issues.append(f"result.json invalid JSON: {exc}")

    return {
        "gate": "verify-package",
        "status": "pass" if not issues else "fail",
        "summary": {
            "tex_status": tex_report["status"],
            "log_status": log_report["status"] if log_report else "skipped",
            "pdf_verified": pdf_verified,
            "verified_sources": verified_sources,
            "uncertainties_count": uncertainties_count,
            "issue_count": len(issues),
        },
        "issues": issues,
        "tex_audit": tex_report["summary"],
        "log_audit": log_report["summary"] if log_report else None,
    }


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description="Deterministic LaTeX source, log, and package auditor.")
    sub = parser.add_subparsers(dest="command", required=True)

    p_tex = sub.add_parser("audit-tex", help="Static pre-compile lint on .tex (and optional .bib) files.")
    p_tex.add_argument("--tex", required=True, action="append", help="Path to .tex file (repeatable).")
    p_tex.add_argument("--bib", action="append", default=[], help="Optional path to .bib file (repeatable).")
    p_tex.add_argument("--engine", choices=("auto", "pdflatex", "xelatex", "lualatex"), default="auto")

    p_log = sub.add_parser("audit-compile-log", help="Audit pdflatex/xelatex/lualatex .log and optional .blg.")
    p_log.add_argument("--log", required=True, help="Path to LaTeX compilation log.")
    p_log.add_argument("--blg", help="Optional path to BibTeX/Biber .blg log.")
    p_log.add_argument("--max-overfull-pt", type=float, default=1.0, help="Max allowed Overfull hbox/vbox in pt (default 1.0).")

    p_pkg = sub.add_parser("verify-package", help="Verify deliverable .tex, optional .pdf/.log, and latex_audit.json.")
    p_pkg.add_argument("--tex", required=True, action="append", help="Deliverable .tex file (repeatable).")
    p_pkg.add_argument("--audit-json", required=True, help="Path to companion latex_audit.json.")
    p_pkg.add_argument("--root", help="Base directory for relative POSIX paths in sources[].")
    p_pkg.add_argument("--pdf", help="Optional compiled PDF to verify.")
    p_pkg.add_argument("--require-pdf", action="store_true", help="Fail if compiled PDF is not provided.")
    p_pkg.add_argument("--log", help="Optional compilation log to audit.")
    p_pkg.add_argument("--blg", help="Optional .blg log to audit.")
    p_pkg.add_argument("--bib", action="append", default=[], help="Optional .bib file (repeatable).")
    p_pkg.add_argument("--result-json", help="Optional contract-agnostic result.json to validate as strict JSON.")
    p_pkg.add_argument("--engine", choices=("auto", "pdflatex", "xelatex", "lualatex"), default="auto")
    p_pkg.add_argument("--max-overfull-pt", type=float, default=1.0)

    return parser


def main(argv: Optional[Sequence[str]] = None) -> int:
    args = build_parser().parse_args(argv)
    if args.command == "audit-tex":
        res = audit_tex_files([Path(p) for p in args.tex], [Path(p) for p in args.bib], engine=args.engine)
    elif args.command == "audit-compile-log":
        res = audit_compile_log(Path(args.log), Path(args.blg) if args.blg else None, max_overfull_pt=args.max_overfull_pt)
    else:
        res = verify_package(
            tex_paths=[Path(p) for p in args.tex],
            audit_json_path=Path(args.audit_json),
            root=Path(args.root) if args.root else None,
            pdf_path=Path(args.pdf) if args.pdf else None,
            require_pdf=args.require_pdf,
            log_path=Path(args.log) if args.log else None,
            blg_path=Path(args.blg) if args.blg else None,
            bib_paths=[Path(p) for p in args.bib],
            result_json_path=Path(args.result_json) if args.result_json else None,
            engine=args.engine,
            max_overfull_pt=args.max_overfull_pt,
        )
    print(json.dumps(res, ensure_ascii=False, indent=2))
    return 0 if res.get("status") == "pass" else 1


if __name__ == "__main__":
    raise SystemExit(main())
