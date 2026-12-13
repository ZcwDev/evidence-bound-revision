#!/usr/bin/env python3
"""Surgical SVG bilingual text repair, font-fallback & ledger engine (G04 r2).

Pure Python 3.9+ stdlib. Splices ONLY targeted <text>/<tspan> spans inside the
raw SVG text so 100% of non-target vector geometry (<path>, <rect>, <circle>,
<line>, <polygon>, <image>, viewBox, transforms, comments, XML header) remains
byte-for-byte identical.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import re
import shutil
import subprocess
import sys
import xml.etree.ElementTree as ET
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple
from xml.sax.saxutils import escape as xml_escape

SVG_NS = "http://www.w3.org/2000/svg"

DEFAULT_BILINGUAL_SANS = (
    "'Noto Sans CJK SC', 'PingFang SC', 'Microsoft YaHei', "
    "'DejaVu Sans', Arial, sans-serif"
)
DEFAULT_BILINGUAL_SERIF = (
    "'Noto Serif CJK SC', 'Songti SC', 'SimSun', "
    "'DejaVu Serif', 'Times New Roman', serif"
)

CJK_FONT_HINTS = (
    "noto sans cjk",
    "noto serif cjk",
    "source han",
    "pingfang",
    "hiragino",
    "microsoft yahei",
    "yahei",
    "simhei",
    "simsun",
    "songti",
    "heiti",
    "kaiti",
    "fangsong",
    "wenquanyi",
    "wqy",
    "droid sans fallback",
    "stheit",
    "stsong",
    "stkaiti",
    "ar pl",
    "cjk",
    "han sans",
    "han serif",
    "sarasa",
)

TOFU_CHARS = ("\u25a1", "\u25af", "\u2b1c", "\ufffd")
MOJIBAKE_RE = re.compile(
    r"(?:Ã[\x80-\xbf]|â€[™œ\x9d\x93\x94\xa2]|Â[\xa0-\xbf]|"
    r"ï¼[\x80-\xbf]|æ[\x80-\xbf]{2}|å[\x80-\xbf]{2}|ç[\x80-\xbf]{2}|"
    r"é[\x80-\xbf]{2}|è[\x80-\xbf]{2})"
)
RAW_MARKUP_RE = re.compile(
    r"(?:&amp;(?:mu|alpha|beta|gamma|delta|deg|plusmn|times|le|ge|Omega|lambda);|"
    r"[A-Za-z0-9]_\{\d+\}|[A-Za-z0-9]\^\{[+-]?\d+[+-]?\})"
)

TEXT_SPAN_RE = re.compile(
    r"(<(?P<prefix>[A-Za-z0-9_-]+:)?text\b(?P<attrs>[^>]*)>)(?P<body>.*?)(</(?P=prefix)?text>)",
    re.DOTALL,
)


def sha256_file(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as fh:
        for chunk in iter(lambda: fh.read(65536), b""):
            h.update(chunk)
    return h.hexdigest()


def strip_ns(tag: str) -> str:
    return tag.split("}", 1)[1] if "}" in tag else tag


def contains_cjk(text: str) -> bool:
    for ch in text:
        cp = ord(ch)
        if (
            0x4E00 <= cp <= 0x9FFF
            or 0x3400 <= cp <= 0x4DBF
            or 0x3000 <= cp <= 0x303F
            or 0xFF00 <= cp <= 0xFFEF
        ):
            return True
    return False


def has_cjk_font(font_family: str) -> bool:
    low = (font_family or "").lower()
    return any(hint in low for hint in CJK_FONT_HINTS)


def detect_text_defects(text: str) -> List[str]:
    defects: List[str] = []
    for ch in text:
        cp = ord(ch)
        if ch in TOFU_CHARS:
            defects.append(f"tofu_or_replacement:U+{cp:04X}")
        elif 0xE000 <= cp <= 0xF8FF or 0xF0000 <= cp <= 0xFFFFD:
            defects.append(f"pua_char:U+{cp:04X}")
        elif cp < 0x20 and ch not in ("\n", "\r", "\t"):
            defects.append(f"control_char:U+{cp:04X}")
    if MOJIBAKE_RE.search(text):
        defects.append("suspected_mojibake")
    if RAW_MARKUP_RE.search(text):
        defects.append("raw_markup_or_entity")
    return sorted(set(defects))


def parse_style(style_str: str) -> Dict[str, str]:
    out: Dict[str, str] = {}
    for part in (style_str or "").split(";"):
        if ":" in part:
            k, v = part.split(":", 1)
            k, v = k.strip(), v.strip()
            if k:
                out[k] = v
    return out


def dump_style(style_map: Dict[str, str]) -> str:
    return "; ".join(f"{k}: {v}" for k, v in style_map.items() if v)


def get_effective_attr(elem: ET.Element, name: str, default: str = "") -> str:
    val = elem.get(name)
    if val is not None and val.strip():
        return val.strip()
    style_map = parse_style(elem.get("style", ""))
    if name in style_map and style_map[name].strip():
        return style_map[name].strip()
    return default


def extract_text_content(elem: ET.Element) -> str:
    parts: List[str] = []
    if elem.text:
        parts.append(elem.text)
    for child in elem:
        if strip_ns(child.tag) == "tspan":
            child_text = "".join(child.itertext())
            if parts and child_text and not parts[-1].endswith("\n"):
                dy = child.get("dy", "")
                if dy and not dy.startswith("0"):
                    parts.append("\n")
            parts.append(child_text)
        if child.tail:
            parts.append(child.tail)
    return "".join(parts).strip()


def ensure_bilingual_font_family(current: str, text: str, default_stack: str) -> str:
    if not contains_cjk(text):
        return current or default_stack
    if current and has_cjk_font(current):
        return current
    if current:
        return f"{default_stack}, {current}"
    return default_stack


def _xml_attr_quote(value: str) -> str:
    escaped = xml_escape(value, {'"': "&quot;"})
    return f'"{escaped}"'


def _update_raw_attr(attr_str: str, name: str, value: str) -> str:
    """Update or insert an attribute in a raw opening XML tag attribute string."""
    # Check if attribute is defined inside style="..."
    style_re = re.compile(r'(\bstyle\s*=\s*)(["\'])(.*?)\2', re.DOTALL)
    m_style = style_re.search(attr_str)
    if m_style:
        style_map = parse_style(m_style.group(3))
        if name in style_map:
            style_map[name] = value
            new_style = dump_style(style_map)
            q = m_style.group(2)
            escaped_style = xml_escape(new_style, {q: "&quot;" if q == '"' else "&apos;"})
            return (
                attr_str[: m_style.start()]
                + f"{m_style.group(1)}{q}{escaped_style}{q}"
                + attr_str[m_style.end() :]
            )

    attr_re = re.compile(rf'(\b{re.escape(name)}\s*=\s*)(["\'])(.*?)\2', re.DOTALL)
    m_attr = attr_re.search(attr_str)
    if m_attr:
        return (
            attr_str[: m_attr.start()]
            + f"{m_attr.group(1)}{_xml_attr_quote(value)}"
            + attr_str[m_attr.end() :]
        )
    return f"{attr_str} {name}={_xml_attr_quote(value)}"


def _build_text_body(
    new_text: str,
    x_val: str,
    prefix: str,
    line_height_em: float = 1.3,
) -> str:
    lines = new_text.split("\n")
    if len(lines) == 1:
        return xml_escape(lines[0])
    tag = f"{prefix}tspan" if prefix else "tspan"
    parts: List[str] = []
    for idx, line in enumerate(lines):
        dy = "0" if idx == 0 else f"{line_height_em}em"
        parts.append(
            f'<{tag} x={_xml_attr_quote(x_val)} dy={_xml_attr_quote(dy)}>{xml_escape(line)}</{tag}>'
        )
    return "".join(parts)


def _parse_text_fragment(fragment: str) -> ET.Element:
    wrapped = (
        f'<svg xmlns="{SVG_NS}" xmlns:xlink="http://www.w3.org/1999/xlink">'
        f"{fragment}</svg>"
    )
    return ET.fromstring(wrapped)[0]


def _snapshot_attrs(elem: ET.Element) -> Dict[str, str]:
    return {
        "x": elem.get("x", ""),
        "y": elem.get("y", ""),
        "text-anchor": get_effective_attr(elem, "text-anchor", ""),
        "font-family": get_effective_attr(elem, "font-family", ""),
        "font-size": get_effective_attr(elem, "font-size", ""),
    }


def render_png_preview(svg_path: Path, png_path: Path, dpi: int = 300) -> Dict[str, Any]:
    """Render PNG preview if cairosvg, rsvg-convert, or inkscape is available."""
    png_path.parent.mkdir(parents=True, exist_ok=True)
    # 1. Try Python cairosvg
    try:
        import cairosvg  # type: ignore

        cairosvg.svg2png(url=str(svg_path), write_to=str(png_path), dpi=dpi)
        return {"rendered": True, "engine": "cairosvg", "png": str(png_path), "dpi": dpi}
    except Exception:
        pass
    # 2. Try rsvg-convert
    rsvg = shutil.which("rsvg-convert")
    if rsvg:
        proc = subprocess.run(
            [rsvg, "-d", str(dpi), "-p", str(dpi), "-o", str(png_path), str(svg_path)],
            capture_output=True,
            text=True,
            timeout=30,
            check=False,
        )
        if proc.returncode == 0 and png_path.exists():
            return {"rendered": True, "engine": "rsvg-convert", "png": str(png_path), "dpi": dpi}
    # 3. Try inkscape
    inkscape = shutil.which("inkscape")
    if inkscape:
        proc = subprocess.run(
            [inkscape, str(svg_path), f"--export-dpi={dpi}", f"--export-filename={png_path}"],
            capture_output=True,
            text=True,
            timeout=60,
            check=False,
        )
        if proc.returncode == 0 and png_path.exists():
            return {"rendered": True, "engine": "inkscape", "png": str(png_path), "dpi": dpi}
    return {
        "rendered": False,
        "engine": "none",
        "png": str(png_path),
        "note": "No SVG->PNG renderer (cairosvg, rsvg-convert, inkscape) found in environment.",
    }


def cmd_inspect(args: argparse.Namespace) -> int:
    svg_path = Path(args.input)
    tree = ET.parse(svg_path)
    root = tree.getroot()
    items: List[Dict[str, Any]] = []
    for idx, elem in enumerate(root.iter()):
        if strip_ns(elem.tag) != "text":
            continue
        txt = extract_text_content(elem)
        ff = get_effective_attr(elem, "font-family", "")
        fs = get_effective_attr(elem, "font-size", "")
        items.append(
            {
                "index": idx,
                "id": elem.get("id", ""),
                "text": txt,
                "x": elem.get("x", ""),
                "y": elem.get("y", ""),
                "font_family": ff,
                "font_size": fs,
                "text_anchor": get_effective_attr(elem, "text-anchor", "start"),
                "has_cjk": contains_cjk(txt),
                "has_cjk_font": has_cjk_font(ff),
                "defects": detect_text_defects(txt),
            }
        )
    payload = {
        "svg": str(svg_path),
        "viewBox": root.get("viewBox", ""),
        "text_count": len(items),
        "texts": items,
    }
    text_out = json.dumps(payload, ensure_ascii=False, indent=2)
    if args.output:
        out_path = Path(args.output)
        out_path.parent.mkdir(parents=True, exist_ok=True)
        out_path.write_text(text_out + "\n", encoding="utf-8")
    else:
        print(text_out)
    return 0


def cmd_check_fonts(args: argparse.Namespace) -> int:
    detected: List[str] = []
    method = "none"
    fc_list = shutil.which("fc-list")
    if fc_list:
        method = "fc-list"
        try:
            proc = subprocess.run(
                [fc_list, ":lang=zh", "family"],
                capture_output=True,
                text=True,
                timeout=10,
                check=False,
            )
            if proc.returncode == 0:
                for line in proc.stdout.splitlines():
                    fam = line.split(",")[0].strip()
                    if fam and fam not in detected:
                        detected.append(fam)
        except Exception:
            pass
    if not detected:
        font_dirs = [
            Path("/System/Library/Fonts"),
            Path("/Library/Fonts"),
            Path("/usr/share/fonts"),
            Path("/usr/local/share/fonts"),
        ]
        for fdir in font_dirs:
            if not fdir.is_dir():
                continue
            method = "dir-scan" if method == "none" else f"{method}+dir-scan"
            try:
                for p in fdir.rglob("*"):
                    if p.suffix.lower() not in (".ttf", ".otf", ".ttc"):
                        continue
                    low = p.stem.lower()
                    if any(h.replace(" ", "") in low.replace(" ", "") for h in CJK_FONT_HINTS):
                        if p.stem not in detected:
                            detected.append(p.stem)
                        if len(detected) >= 12:
                            break
            except Exception:
                pass
            if len(detected) >= 12:
                break

    available = len(detected) > 0
    payload = {
        "cjk_fonts_available": available,
        "probe_method": method,
        "detected_cjk_fonts": detected[:12],
        "recommended_sans_stack": DEFAULT_BILINGUAL_SANS,
        "recommended_serif_stack": DEFAULT_BILINGUAL_SERIF,
        "warning": (
            ""
            if available
            else "No system CJK fonts detected; headless PNG rasterization may render tofu boxes. "
            "Report status='partial' or 'needs_verification' if PNG CJK rendering cannot be verified."
        ),
    }
    text_out = json.dumps(payload, ensure_ascii=False, indent=2)
    if args.output:
        out_path = Path(args.output)
        out_path.parent.mkdir(parents=True, exist_ok=True)
        out_path.write_text(text_out + "\n", encoding="utf-8")
    else:
        print(text_out)
    return 0


def cmd_apply(args: argparse.Namespace) -> int:
    svg_path = Path(args.input)
    plan_path = Path(args.plan)
    out_svg_path = Path(args.output)
    ledger_path = Path(args.ledger) if args.ledger else None

    raw_svg = svg_path.read_text(encoding="utf-8")
    plan = json.loads(plan_path.read_text(encoding="utf-8"))
    repairs_spec = plan.get("repairs", [])
    glossary = plan.get("glossary", {})
    default_stack = plan.get("default_font_family", DEFAULT_BILINGUAL_SANS)

    # Locate all <text ...>...</text> spans in raw SVG so non-target bytes stay untouched.
    matches = list(TEXT_SPAN_RE.finditer(raw_svg))
    parsed_nodes: List[Dict[str, Any]] = []
    by_id: Dict[str, int] = {}
    for idx, m in enumerate(matches):
        elem = _parse_text_fragment(m.group(0))
        tid = elem.get("id", "")
        node = {
            "idx": idx,
            "match": m,
            "elem": elem,
            "id": tid,
            "text": extract_text_content(elem),
            "attrs_raw": m.group("attrs"),
            "body_raw": m.group("body"),
            "prefix": m.group("prefix") or "",
            "close_tag": m.group(5),
            "modified": False,
        }
        parsed_nodes.append(node)
        if tid:
            by_id[tid] = idx

    ledger_entries: List[Dict[str, Any]] = []
    unmatched: List[str] = []

    for r_idx, spec in enumerate(repairs_spec):
        rid = str(spec.get("id") or f"repair-{r_idx + 1}")
        match_id = spec.get("match_id") or spec.get("target_id")
        match_text = spec.get("match_text") if "match_text" in spec else spec.get("before")
        after = str(spec.get("after", ""))
        edit_type = str(spec.get("edit_type", "text_repair"))
        reason = str(spec.get("reason", "Designated scientific label repair"))
        allow_num = bool(spec.get("allow_numeric_change", False))

        target_node: Optional[Dict[str, Any]] = None
        if match_id and match_id in by_id:
            target_node = parsed_nodes[by_id[match_id]]
        elif match_text is not None:
            wanted = str(match_text).strip()
            for node in parsed_nodes:
                if node["text"] == wanted:
                    target_node = node
                    break

        if target_node is None:
            unmatched.append(rid)
            ledger_entries.append(
                {
                    "id": rid,
                    "target_id": match_id or "",
                    "before": str(match_text or ""),
                    "after": after,
                    "edit_type": edit_type,
                    "reason": reason,
                    "allow_numeric_change": allow_num,
                    "matched": False,
                }
            )
            continue

        elem = target_node["elem"]
        before_actual = target_node["text"]
        before_attrs = _snapshot_attrs(elem)
        attrs_raw = target_node["attrs_raw"]

        # Optional position/anchor/size updates
        for attr_key, spec_key in (
            ("x", "x"),
            ("y", "y"),
            ("dx", "dx"),
            ("dy", "dy"),
            ("font-size", "font_size"),
            ("text-anchor", "text_anchor"),
        ):
            if spec.get(spec_key) is not None:
                attrs_raw = _update_raw_attr(attrs_raw, attr_key, str(spec[spec_key]))

        req_font = spec.get("font_family")
        cur_font = before_attrs["font-family"]
        new_font = req_font if req_font else ensure_bilingual_font_family(cur_font, after, default_stack)
        if new_font:
            attrs_raw = _update_raw_attr(attrs_raw, "font-family", new_font)

        x_for_tspan = str(spec["x"]) if spec.get("x") is not None else elem.get("x", "0")
        new_body = _build_text_body(after, x_for_tspan, target_node["prefix"])

        target_node["attrs_raw"] = attrs_raw
        target_node["body_raw"] = new_body
        target_node["text"] = after
        target_node["modified"] = True

        new_fragment = (
            f"<{target_node['prefix']}text{attrs_raw}>{new_body}{target_node['close_tag']}"
        )
        new_elem = _parse_text_fragment(new_fragment)
        target_node["elem"] = new_elem
        after_attrs = _snapshot_attrs(new_elem)

        ledger_entries.append(
            {
                "id": rid,
                "target_id": target_node["id"],
                "before": before_actual,
                "after": after,
                "before_attrs": before_attrs,
                "after_attrs": after_attrs,
                "edit_type": edit_type,
                "reason": reason,
                "allow_numeric_change": allow_num,
                "font_family": after_attrs["font-family"],
                "matched": True,
            }
        )

    # Ensure any pre-existing CJK <text> elements also have CJK fallback font
    if plan.get("enforce_cjk_fallback_all", True):
        for node in parsed_nodes:
            if contains_cjk(node["text"]):
                cur_font = get_effective_attr(node["elem"], "font-family", "")
                if not has_cjk_font(cur_font):
                    new_ff = ensure_bilingual_font_family(cur_font, node["text"], default_stack)
                    node["attrs_raw"] = _update_raw_attr(node["attrs_raw"], "font-family", new_ff)
                    node["modified"] = True

    # Surgically splice ONLY modified <text> spans from right to left
    repaired_svg = raw_svg
    for node in reversed(parsed_nodes):
        if not node["modified"]:
            continue
        m = node["match"]
        replacement = (
            f"<{node['prefix']}text{node['attrs_raw']}>{node['body_raw']}{node['close_tag']}"
        )
        repaired_svg = repaired_svg[: m.start()] + replacement + repaired_svg[m.end() :]

    out_svg_path.parent.mkdir(parents=True, exist_ok=True)
    out_svg_path.write_text(repaired_svg, encoding="utf-8")

    png_info: Optional[Dict[str, Any]] = None
    if args.render_png:
        png_info = render_png_preview(out_svg_path, Path(args.render_png), dpi=args.dpi)

    ledger_payload: Dict[str, Any] = {
        "source_svg": str(svg_path),
        "output_svg": str(out_svg_path),
        "source_sha256": sha256_file(svg_path),
        "output_sha256": sha256_file(out_svg_path),
        "non_text_preserved": True,
        "unmatched_repairs": unmatched,
        "glossary": glossary,
        "repairs": ledger_entries,
    }
    if png_info is not None:
        ledger_payload["png_preview"] = png_info

    if ledger_path is not None:
        ledger_path.parent.mkdir(parents=True, exist_ok=True)
        ledger_path.write_text(
            json.dumps(ledger_payload, ensure_ascii=False, indent=2) + "\n",
            encoding="utf-8",
        )
    else:
        print(json.dumps(ledger_payload, ensure_ascii=False, indent=2))
    return 0


def build_parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(
        description="Surgical SVG bilingual text repair & font-fallback helper (G04 r2)."
    )
    sub = p.add_subparsers(dest="cmd", required=True)

    p_ins = sub.add_parser("inspect", help="Inspect <text> elements and defects in an SVG.")
    p_ins.add_argument("--input", required=True, help="Input SVG path.")
    p_ins.add_argument("-o", "--output", help="Optional JSON output path.")
    p_ins.set_defaults(func=cmd_inspect)

    p_fnt = sub.add_parser("check-fonts", help="Probe available system CJK fonts.")
    p_fnt.add_argument("-o", "--output", help="Optional JSON output path.")
    p_fnt.set_defaults(func=cmd_check_fonts)

    p_app = sub.add_parser("apply", help="Surgically apply text-only repairs to an SVG.")
    p_app.add_argument("--input", required=True, help="Source SVG path.")
    p_app.add_argument("--plan", required=True, help="Repair plan JSON path.")
    p_app.add_argument("--output", required=True, help="Repaired SVG output path.")
    p_app.add_argument("--ledger", help="Output before->after repair ledger JSON path.")
    p_app.add_argument("--render-png", help="Optional PNG preview output path (if renderer available).")
    p_app.add_argument("--dpi", type=int, default=300, help="PNG preview DPI (default: 300).")
    p_app.set_defaults(func=cmd_apply)

    return p


def main(argv: Optional[List[str]] = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)
    return int(args.func(args))


if __name__ == "__main__":
    sys.exit(main())
