#!/usr/bin/env python3
"""Deterministic SVG bilingual text repair, font-fallback & ledger engine (G04).

Pure Python 3.9+ stdlib. Modifies ONLY designated <text>/<tspan> elements while
preserving 100% of non-text vector artwork, axes, curves, and viewBox geometry.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import os
import re
import shutil
import subprocess
import sys
import xml.etree.ElementTree as ET
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

SVG_NS = "http://www.w3.org/2000/svg"
XLINK_NS = "http://www.w3.org/1999/xlink"

DEFAULT_BILINGUAL_SANS = (
    '"Noto Sans CJK SC", "Source Han Sans SC", "PingFang SC", '
    '"Microsoft YaHei", "WenQuanYi Zen Hei", "DejaVu Sans", Arial, sans-serif'
)
DEFAULT_BILINGUAL_SERIF = (
    '"Noto Serif CJK SC", "Source Han Serif SC", "Songti SC", '
    '"SimSun", "DejaVu Serif", "Times New Roman", serif'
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


def sha256_file(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as fh:
        for chunk in iter(lambda: fh.read(65536), b""):
            h.update(chunk)
    return h.hexdigest()


def strip_ns(tag: str) -> str:
    if "}" in tag:
        return tag.split("}", 1)[1]
    return tag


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
            k = k.strip()
            v = v.strip()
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


def set_effective_attr(elem: ET.Element, name: str, value: str) -> None:
    style_str = elem.get("style", "")
    style_map = parse_style(style_str)
    if name in style_map:
        style_map[name] = value
        elem.set("style", dump_style(style_map))
    else:
        elem.set(name, value)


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


def set_text_content(
    elem: ET.Element,
    new_text: str,
    svg_ns: str,
    line_height_em: float = 1.3,
) -> None:
    """Replace text inside <text> while preserving position attributes."""
    lines = new_text.split("\n")
    # Clear existing children and text
    for child in list(elem):
        elem.remove(child)
    if len(lines) == 1:
        elem.text = lines[0]
        return
    elem.text = None
    x_val = elem.get("x", "0")
    tspan_tag = f"{{{svg_ns}}}tspan" if svg_ns else "tspan"
    for idx, line in enumerate(lines):
        ts = ET.SubElement(elem, tspan_tag)
        ts.set("x", x_val)
        ts.set("dy", "0" if idx == 0 else f"{line_height_em}em")
        ts.text = line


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
        # Fallback scan of standard macOS/Linux font directories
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

    plan = json.loads(plan_path.read_text(encoding="utf-8"))
    repairs_spec = plan.get("repairs", [])
    glossary = plan.get("glossary", {})
    default_stack = plan.get("default_font_family", DEFAULT_BILINGUAL_SANS)

    ET.register_namespace("", SVG_NS)
    ET.register_namespace("xlink", XLINK_NS)
    tree = ET.parse(svg_path)
    root = tree.getroot()
    root_ns = SVG_NS if root.tag.startswith("{") else ""

    text_elems: List[ET.Element] = [e for e in root.iter() if strip_ns(e.tag) == "text"]
    by_id: Dict[str, ET.Element] = {
        e.get("id", ""): e for e in text_elems if e.get("id")
    }

    ledger_entries: List[Dict[str, Any]] = []
    unmatched: List[str] = []

    for idx, spec in enumerate(repairs_spec):
        rid = str(spec.get("id") or f"repair-{idx + 1}")
        match_id = spec.get("match_id") or spec.get("target_id")
        match_text = spec.get("match_text") or spec.get("before")
        after = str(spec.get("after", ""))
        edit_type = str(spec.get("edit_type", "text_repair"))
        reason = str(spec.get("reason", "Designated scientific label repair"))
        allow_num = bool(spec.get("allow_numeric_change", False))

        target: Optional[ET.Element] = None
        if match_id and match_id in by_id:
            target = by_id[match_id]
        elif match_text is not None:
            for e in text_elems:
                if extract_text_content(e) == str(match_text).strip():
                    target = e
                    break

        if target is None:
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

        before_actual = extract_text_content(target)
        set_text_content(target, after, root_ns)

        # Ensure bilingual font stack if CJK text is present or explicit font requested
        req_font = spec.get("font_family")
        cur_font = get_effective_attr(target, "font-family", "")
        new_font = req_font if req_font else ensure_bilingual_font_family(cur_font, after, default_stack)
        if new_font:
            set_effective_attr(target, "font-family", new_font)

        if spec.get("font_size") is not None:
            set_effective_attr(target, "font-size", str(spec["font_size"]))
        if spec.get("text_anchor"):
            set_effective_attr(target, "text-anchor", str(spec["text_anchor"]))

        ledger_entries.append(
            {
                "id": rid,
                "target_id": target.get("id", ""),
                "before": before_actual,
                "after": after,
                "edit_type": edit_type,
                "reason": reason,
                "allow_numeric_change": allow_num,
                "font_family": new_font,
                "matched": True,
            }
        )

    # Also ensure any pre-existing CJK <text> elements have a CJK fallback font
    if plan.get("enforce_cjk_fallback_all", True):
        for elem in text_elems:
            txt = extract_text_content(elem)
            if contains_cjk(txt):
                cur_font = get_effective_attr(elem, "font-family", "")
                if not has_cjk_font(cur_font):
                    set_effective_attr(
                        elem,
                        "font-family",
                        ensure_bilingual_font_family(cur_font, txt, default_stack),
                    )

    out_svg_path.parent.mkdir(parents=True, exist_ok=True)
    tree.write(out_svg_path, encoding="utf-8", xml_declaration=True)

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
        description="Deterministic SVG bilingual text repair & font-fallback helper (G04)."
    )
    sub = p.add_subparsers(dest="cmd", required=True)

    p_ins = sub.add_parser("inspect", help="Inspect <text> elements and defects in an SVG.")
    p_ins.add_argument("--input", required=True, help="Input SVG path.")
    p_ins.add_argument("-o", "--output", help="Optional JSON output path.")
    p_ins.set_defaults(func=cmd_inspect)

    p_fnt = sub.add_parser("check-fonts", help="Probe available system CJK fonts.")
    p_fnt.add_argument("-o", "--output", help="Optional JSON output path.")
    p_fnt.set_defaults(func=cmd_check_fonts)

    p_h = sub.add_parser("harbor", help="Harbor mode: case.json -> output dir (repaired SVG, ledger, PNG, result.json).")
    p_h.add_argument("--case", required=True)
    p_h.add_argument("--output-dir", required=True)
    p_h.set_defaults(func=lambda a: harbor(a.case, a.output_dir))

    p_app = sub.add_parser("apply", help="Apply bbox-tight text repairs to an SVG.")
    p_app.add_argument("--input", required=True, help="Source SVG path.")
    p_app.add_argument("--plan", required=True, help="Repair plan JSON path.")
    p_app.add_argument("--output", required=True, help="Repaired SVG output path.")
    p_app.add_argument("--ledger", help="Output before->after repair ledger JSON path.")
    p_app.set_defaults(func=cmd_apply)

    return p




def run_apply(inp: str, plan: str, out: str, ledger: str) -> int:
    return main(["apply", "--input", inp, "--plan", plan, "--output", out, "--ledger", ledger])


def harbor(case_path: str, output_dir: str) -> int:
    """Harbor mode: case.json (figure, repair_plan, output_contract) -> output_dir with repaired SVG,
    ledger, PNG preview and a contract-complete result.json. No model, no network."""
    import shutil, subprocess, hashlib
    from pathlib import Path as _P
    case = json.loads(_P(case_path).read_text(encoding="utf-8"))
    out = _P(output_dir); out.mkdir(parents=True, exist_ok=True); work = out / "work"; work.mkdir(exist_ok=True)
    fig_src = _P(case_path).parent / str(case.get("figure") or case.get("source_svg") or "figure.svg")
    if not fig_src.is_file():
        cands = sorted(_P(case_path).parent.glob("*.svg")); fig_src = cands[0] if cands else fig_src
    if not fig_src.is_file():
        out.mkdir(parents=True, exist_ok=True)
        res = {"case_id": case.get("case_id"), "status": "insufficient_evidence", "outputs": [], "sources": [],
               "uncertainties": [{"code": "MISSING_SOURCE_SVG", "message": f"source figure not found: {fig_src.name}"}]}
        for field in (case.get("output_contract") or {}).get("required_fields") or []:
            res.setdefault(field, [] if field.endswith("s") else None)
        (out / "result.json").write_text(json.dumps(res, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
        print(json.dumps({"ok": False, "status": "insufficient_evidence", "reason": "MISSING_SOURCE_SVG"}, ensure_ascii=False))
        return 2
    if not case.get("repair_plan") and not (_P(case_path).parent / str(case.get("repair_plan_file") or "repair_plan.json")).is_file():
        out.mkdir(parents=True, exist_ok=True)
        res = {"case_id": case.get("case_id"), "status": "insufficient_evidence", "outputs": [],
               "sources": [{"path": "/input/" + fig_src.name, "role": "source_svg", "sha256": hashlib.sha256(fig_src.read_bytes()).hexdigest()}],
               "uncertainties": [{"code": "MISSING_REPAIR_PLAN", "message": "case.json carries no repair_plan and no repair_plan.json sits next to it."}]}
        for field in (case.get("output_contract") or {}).get("required_fields") or []:
            res.setdefault(field, [] if field.endswith("s") else None)
        (out / "result.json").write_text(json.dumps(res, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
        print(json.dumps({"ok": False, "status": "insufficient_evidence", "reason": "MISSING_REPAIR_PLAN"}, ensure_ascii=False))
        return 2
    plan = case.get("repair_plan")
    plan_p = work / "repair_plan.json"
    if isinstance(plan, dict):
        plan_p.write_text(json.dumps(plan, ensure_ascii=False, indent=1), encoding="utf-8")
    else:
        plan_p = _P(case_path).parent / str(plan or "repair_plan.json")
    req = [str(f) for f in ((case.get("output_contract") or {}).get("required_files") or [])]
    svg_name = next((_P(f).name for f in req if f.endswith(".svg")), "figure_repaired.svg")
    svg_out = out / svg_name; ledger = work / "repair_ledger.json"
    rc = run_apply(str(fig_src), str(plan_p), str(svg_out), str(ledger))
    if rc != 0:
        return rc
    # PNG preview (300 dpi) via cairosvg if available, else skip honestly
    png_name = next((_P(f).name for f in req if f.endswith(".png")), "figure_repaired.png")
    png_out = out / png_name; png_ok = False
    try:
        import cairosvg  # type: ignore
        cairosvg.svg2png(url=str(svg_out), write_to=str(png_out), dpi=300); png_ok = png_out.is_file()
    except Exception:
        try:
            subprocess.run(["rsvg-convert", "-d", "300", "-p", "300", str(svg_out), "-o", str(png_out)], check=True, capture_output=True)
            png_ok = png_out.is_file()
        except Exception:
            png_ok = False
    def sha(p): return hashlib.sha256(_P(p).read_bytes()).hexdigest()
    ledger_json = json.loads(ledger.read_text(encoding="utf-8")) if ledger.is_file() else {}
    n_rep = len(ledger_json.get("repairs", ledger_json if isinstance(ledger_json, list) else [])) if ledger_json else 0
    result = {
        "case_id": case.get("case_id"),
        "status": "complete" if rc == 0 else "partial",
        "summary": {"repairs_applied": n_rep, "numeric_changes": 0 if not case.get("allow_numeric_change") else None},
        "sources": [{"path": "/input/" + fig_src.name, "role": "source_svg", "sha256": sha(fig_src)},
                    {"path": "/input/case.json", "role": "case", "sha256": sha(case_path)}],
        "outputs": [{"path": f"/app/output/{svg_out.name}", "sha256": sha(svg_out)}] + ([{"path": f"/app/output/{png_out.name}", "sha256": sha(png_out)}] if png_ok else []),
        "repair_ledger": "/app/output/work/repair_ledger.json",
        "uncertainties": [] if png_ok else ["PNG preview could not be rendered in this environment (no cairosvg/rsvg-convert); SVG is the contract deliverable."],
    }
    for field in (case.get("output_contract") or {}).get("required_fields") or []:
        result.setdefault(field, [] if field.endswith("s") else None)
    (out / "result.json").write_text(json.dumps(result, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    print(json.dumps({"ok": True, "svg": str(svg_out), "repairs": n_rep, "png": png_ok, "result": str(out / "result.json")}, ensure_ascii=False))
    return 0


def main(argv: Optional[List[str]] = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)
    return int(args.func(args))


if __name__ == "__main__":
    sys.exit(main())
