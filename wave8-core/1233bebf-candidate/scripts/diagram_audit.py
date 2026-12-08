#!/usr/bin/env python3
"""3-Gate non-blocking audit CLI for scientific relationship diagrams (G02).

Pure Python 3.9+ standard library.
- Non-blocking by default: exits 0 with structured JSON (errors + warnings).
- Pass --strict (in CI / unit tests) to exit 1 when errors is non-empty.
- Gates:
    1. verify-topology : node/edge preservation, locked-node invariance, causal direction & relation parity
    2. verify-geometry : SVG syntax, viewBox clipping, node-node overlap, boundary anchor snap,
                         obstacle pass-through, label collisions, semantic arrow styles & legend, PNG QA
    3. verify-result   : contract-friendly result.json validation (/input & /app paths, plain-string
                         or object sources/uncertainties, optional sha256, honesty gate)
"""

from __future__ import annotations

import argparse
import hashlib
import json
import math
import re
import struct
import sys
import xml.etree.ElementTree as ET
from pathlib import Path
from typing import Any, Dict, List, Optional, Sequence, Tuple

CANONICAL_RELATIONS = {
    "activation": "activation",
    "activate": "activation",
    "forward": "activation",
    "flow": "activation",
    "data": "activation",
    "default": "activation",
    "feedback": "feedback",
    "optional": "feedback",
    "indirect": "feedback",
    "regulatory": "feedback",
    "inhibition": "inhibition",
    "inhibit": "inhibition",
    "repression": "inhibition",
    "repress": "inhibition",
    "block": "inhibition",
    "bidirectional": "bidirectional",
    "equilibrium": "bidirectional",
    "reversible": "bidirectional",
    "interaction": "bidirectional",
}


def canonical_relation(raw: Optional[str]) -> str:
    if not raw:
        return "activation"
    key = str(raw).strip().lower().replace("-", "_").replace(" ", "_")
    return CANONICAL_RELATIONS.get(key, key)


def strip_ns(tag: str) -> str:
    return tag.split("}", 1)[-1] if "}" in tag else tag


def parse_float(val: Optional[str], default: float = 0.0) -> float:
    if val is None:
        return default
    m = re.search(r"-?\d+(?:\.\d+)?", str(val))
    return float(m.group(0)) if m else default


def parse_points_attr(points_str: str) -> List[Tuple[float, float]]:
    nums = [float(x) for x in re.findall(r"-?\d+(?:\.\d+)?", points_str or "")]
    pts: List[Tuple[float, float]] = []
    for i in range(0, len(nums) - 1, 2):
        pts.append((nums[i], nums[i + 1]))
    return pts


def parse_path_d(d_str: str) -> List[Tuple[float, float]]:
    """Extract coarse anchor/vertex points from simple SVG path d commands (M/L/H/V/C/Q)."""
    tokens = re.findall(r"[MmLlHhVvCcQqZz]|-?\d+(?:\.\d+)?", d_str or "")
    pts: List[Tuple[float, float]] = []
    cmd = ""
    cx, cy = 0.0, 0.0
    i = 0
    while i < len(tokens):
        tok = tokens[i]
        if re.match(r"^[A-Za-z]$", tok):
            cmd = tok
            i += 1
            if cmd in ("Z", "z") and pts:
                pts.append(pts[0])
            continue
        if cmd in ("M", "L"):
            if i + 1 < len(tokens):
                cx, cy = float(tokens[i]), float(tokens[i + 1])
                pts.append((cx, cy))
                i += 2
            else:
                break
        elif cmd in ("m", "l"):
            if i + 1 < len(tokens):
                cx += float(tokens[i])
                cy += float(tokens[i + 1])
                pts.append((cx, cy))
                i += 2
            else:
                break
        elif cmd == "H":
            cx = float(tokens[i])
            pts.append((cx, cy))
            i += 1
        elif cmd == "h":
            cx += float(tokens[i])
            pts.append((cx, cy))
            i += 1
        elif cmd == "V":
            cy = float(tokens[i])
            pts.append((cx, cy))
            i += 1
        elif cmd == "v":
            cy += float(tokens[i])
            pts.append((cx, cy))
            i += 1
        elif cmd == "C":
            if i + 5 < len(tokens):
                cx, cy = float(tokens[i + 4]), float(tokens[i + 5])
                pts.append((cx, cy))
                i += 6
            else:
                break
        elif cmd == "c":
            if i + 5 < len(tokens):
                cx += float(tokens[i + 4])
                cy += float(tokens[i + 5])
                pts.append((cx, cy))
                i += 6
            else:
                break
        elif cmd == "Q":
            if i + 3 < len(tokens):
                cx, cy = float(tokens[i + 2]), float(tokens[i + 3])
                pts.append((cx, cy))
                i += 4
            else:
                break
        elif cmd == "q":
            if i + 3 < len(tokens):
                cx += float(tokens[i + 2])
                cy += float(tokens[i + 3])
                pts.append((cx, cy))
                i += 4
            else:
                break
        else:
            i += 1
    return pts


def boxes_overlap(
    a: Tuple[float, float, float, float],
    b: Tuple[float, float, float, float],
    eps: float = 0.5,
) -> bool:
    ax1, ay1, ax2, ay2 = a
    bx1, by1, bx2, by2 = b
    return not (ax2 <= bx1 + eps or bx2 <= ax1 + eps or ay2 <= by1 + eps or by2 <= ay1 + eps)


def segment_hits_box(
    p1: Tuple[float, float],
    p2: Tuple[float, float],
    box: Tuple[float, float, float, float],
    eps: float = 1e-6,
) -> bool:
    x1, y1 = p1
    x2, y2 = p2
    xmin, ymin, xmax, ymax = box
    dx = x2 - x1
    dy = y2 - y1
    p = [-dx, dx, -dy, dy]
    q = [x1 - xmin, xmax - x1, y1 - ymin, ymax - y1]
    u1, u2 = 0.0, 1.0
    for pi, qi in zip(p, q):
        if abs(pi) < eps:
            if qi < -eps:
                return False
        else:
            t = qi / pi
            if pi < 0:
                if t > u2:
                    return False
                if t > u1:
                    u1 = t
            else:
                if t < u1:
                    return False
                if t < u2:
                    u2 = t
    return u1 <= u2 + eps


def segments_properly_intersect(
    a1: Tuple[float, float],
    a2: Tuple[float, float],
    b1: Tuple[float, float],
    b2: Tuple[float, float],
    eps: float = 1e-6,
) -> bool:
    def cross(o: Tuple[float, float], p: Tuple[float, float], q: Tuple[float, float]) -> float:
        return (p[0] - o[0]) * (q[1] - o[1]) - (p[1] - o[1]) * (q[0] - o[0])

    d1 = cross(a1, a2, b1)
    d2 = cross(a1, a2, b2)
    d3 = cross(b1, b2, a1)
    d4 = cross(b1, b2, a2)
    return ((d1 > eps and d2 < -eps) or (d1 < -eps and d2 > eps)) and (
        (d3 > eps and d4 < -eps) or (d3 < -eps and d4 > eps)
    )


def point_to_box_signed_distance(
    pt: Tuple[float, float], box: Tuple[float, float, float, float]
) -> Tuple[float, float]:
    """Return (outside_dist, inside_depth).

    - If pt is outside box: outside_dist > 0, inside_depth == 0.
    - If pt is on boundary: outside_dist == 0, inside_depth == 0.
    - If pt is strictly inside box: outside_dist == 0, inside_depth > 0.
    """
    x, y = pt
    xmin, ymin, xmax, ymax = box
    dx = max(xmin - x, 0.0, x - xmax)
    dy = max(ymin - y, 0.0, y - ymax)
    if dx > 0.0 or dy > 0.0:
        return math.hypot(dx, dy), 0.0
    inside_depth = min(x - xmin, xmax - x, y - ymin, ymax - y)
    return 0.0, max(0.0, inside_depth)


def estimate_text_width(text: str, font_size: float) -> float:
    width = 0.0
    for ch in text:
        if ord(ch) > 127:
            width += font_size * 0.95
        elif ch in "ilIjtf.,:;!|":
            width += font_size * 0.36
        elif ch in "MWmw@#%&":
            width += font_size * 0.85
        else:
            width += font_size * 0.58
    return width


def parse_svg_diagram(svg_path: Path) -> Tuple[Optional[Dict[str, Any]], Optional[str]]:
    if not svg_path.exists():
        return None, f"SVG file not found: {svg_path}"
    try:
        raw = svg_path.read_text(encoding="utf-8")
        root = ET.fromstring(raw)
    except Exception as exc:
        return None, f"Malformed SVG/XML syntax: {exc}"

    if strip_ns(root.tag) != "svg":
        return None, f"Root XML tag is <{strip_ns(root.tag)}>, expected <svg>"

    vb_raw = root.attrib.get("viewBox")
    viewbox: Optional[Tuple[float, float, float, float]] = None
    if vb_raw:
        nums = [float(x) for x in re.findall(r"-?\d+(?:\.\d+)?", vb_raw)]
        if len(nums) == 4 and nums[2] > 0 and nums[3] > 0:
            viewbox = (nums[0], nums[1], nums[2], nums[3])

    nodes: Dict[str, Dict[str, Any]] = {}
    edges: List[Dict[str, Any]] = []
    texts: List[Dict[str, Any]] = []
    edge_labels: List[Dict[str, Any]] = []
    has_legend = False

    # Walk tree with parent tracking
    for elem in root.iter():
        tag = strip_ns(elem.tag)
        eid = elem.attrib.get("id", "")
        role = elem.attrib.get("data-role", "")
        if tag == "g" and (eid == "legend" or role == "legend"):
            has_legend = True

        if tag == "g" and "data-node-id" in elem.attrib:
            nid = elem.attrib["data-node-id"]
            rect = None
            node_texts: List[Dict[str, Any]] = []
            for child in elem:
                ctag = strip_ns(child.tag)
                if ctag == "rect" and rect is None:
                    rect = child
                elif ctag == "text":
                    t_str = "".join(child.itertext()).strip()
                    fs = parse_float(child.attrib.get("font-size"), 12.0)
                    tx = parse_float(child.attrib.get("x"), 0.0)
                    ty = parse_float(child.attrib.get("y"), 0.0)
                    node_texts.append({"text": t_str, "x": tx, "y": ty, "font_size": fs})
            if rect is not None:
                x = parse_float(rect.attrib.get("x"))
                y = parse_float(rect.attrib.get("y"))
                w = parse_float(rect.attrib.get("width"))
                h = parse_float(rect.attrib.get("height"))
                nodes[nid] = {
                    "id": nid,
                    "x": x,
                    "y": y,
                    "w": w,
                    "h": h,
                    "bbox": (x, y, x + w, y + h),
                    "locked": elem.attrib.get("data-locked", "").lower() == "true",
                    "texts": node_texts,
                }

        if tag in ("polyline", "line", "path") and (
            "data-edge-id" in elem.attrib
            or ("data-source" in elem.attrib and "data-target" in elem.attrib)
        ):
            pts: List[Tuple[float, float]] = []
            if tag == "polyline":
                pts = parse_points_attr(elem.attrib.get("points", ""))
            elif tag == "line":
                pts = [
                    (parse_float(elem.attrib.get("x1")), parse_float(elem.attrib.get("y1"))),
                    (parse_float(elem.attrib.get("x2")), parse_float(elem.attrib.get("y2"))),
                ]
            elif tag == "path":
                pts = parse_path_d(elem.attrib.get("d", ""))
            edges.append(
                {
                    "id": elem.attrib.get("data-edge-id", eid or f"edge-{len(edges) + 1}"),
                    "source": elem.attrib.get("data-source", ""),
                    "target": elem.attrib.get("data-target", ""),
                    "relation": canonical_relation(elem.attrib.get("data-relation", "activation")),
                    "dasharray": elem.attrib.get("stroke-dasharray", ""),
                    "marker_start": elem.attrib.get("marker-start", ""),
                    "marker_end": elem.attrib.get("marker-end", ""),
                    "points": pts,
                }
            )

        if tag == "text":
            t_str = "".join(elem.itertext()).strip()
            fs = parse_float(elem.attrib.get("font-size"), 11.0)
            tx = parse_float(elem.attrib.get("x"), 0.0)
            ty = parse_float(elem.attrib.get("y"), 0.0)
            anchor = elem.attrib.get("text-anchor", "start")
            tw = estimate_text_width(t_str, fs)
            if anchor == "middle":
                bx1, bx2 = tx - tw / 2.0, tx + tw / 2.0
            elif anchor == "end":
                bx1, bx2 = tx - tw, tx
            else:
                bx1, bx2 = tx, tx + tw
            by1, by2 = ty - fs * 0.85, ty + fs * 0.25
            t_obj = {
                "text": t_str,
                "x": tx,
                "y": ty,
                "font_size": fs,
                "bbox": (bx1, by1, bx2, by2),
                "edge_label": elem.attrib.get("data-edge-label"),
                "role": role,
            }
            texts.append(t_obj)
            if elem.attrib.get("data-edge-label"):
                edge_labels.append(t_obj)

    return {
        "viewBox": viewbox,
        "nodes": nodes,
        "edges": edges,
        "texts": texts,
        "edge_labels": edge_labels,
        "has_legend": has_legend,
    }, None


def cmd_verify_topology(args: argparse.Namespace) -> Dict[str, Any]:
    errors: List[Dict[str, Any]] = []
    warnings: List[Dict[str, Any]] = []

    spec_path = Path(args.spec)
    if not spec_path.exists():
        errors.append({"code": "missing_spec", "message": f"Spec file not found: {spec_path}"})
        return {"ok": False, "gate": "verify-topology", "errors": errors, "warnings": warnings, "metrics": {}}

    try:
        spec = json.loads(spec_path.read_text(encoding="utf-8"))
    except Exception as exc:
        errors.append({"code": "invalid_spec_json", "message": f"Malformed spec JSON: {exc}"})
        return {"ok": False, "gate": "verify-topology", "errors": errors, "warnings": warnings, "metrics": {}}

    # Load diagram from --svg or --layout
    actual_nodes: Dict[str, Dict[str, Any]] = {}
    actual_edges: List[Dict[str, Any]] = []

    if args.svg:
        parsed, err = parse_svg_diagram(Path(args.svg))
        if err or parsed is None:
            errors.append({"code": "invalid_svg", "message": err or "Failed to parse SVG"})
            return {"ok": False, "gate": "verify-topology", "errors": errors, "warnings": warnings, "metrics": {}}
        actual_nodes = parsed["nodes"]
        actual_edges = parsed["edges"]
    elif args.layout:
        lp = Path(args.layout)
        if not lp.exists():
            errors.append({"code": "missing_layout", "message": f"Layout file not found: {lp}"})
            return {"ok": False, "gate": "verify-topology", "errors": errors, "warnings": warnings, "metrics": {}}
        try:
            ldata = json.loads(lp.read_text(encoding="utf-8"))
        except Exception as exc:
            errors.append({"code": "invalid_layout_json", "message": f"Malformed layout JSON: {exc}"})
            return {"ok": False, "gate": "verify-topology", "errors": errors, "warnings": warnings, "metrics": {}}
        for n in ldata.get("nodes", []):
            actual_nodes[str(n["id"])] = n
        actual_edges = ldata.get("edges", [])
    else:
        errors.append({"code": "missing_target", "message": "Provide --svg or --layout to verify topology."})
        return {"ok": False, "gate": "verify-topology", "errors": errors, "warnings": warnings, "metrics": {}}

    spec_nodes = {str(n["id"]): n for n in spec.get("nodes", [])}
    spec_edges = [
        {
            "id": str(e.get("id", f"E{i + 1}")),
            "source": str(e["source"]),
            "target": str(e["target"]),
            "relation": canonical_relation(e.get("relation", e.get("type", "activation"))),
        }
        for i, e in enumerate(spec.get("edges", []))
    ]

    # 1. Node preservation & protected/locked node coordinates
    for nid, sn in spec_nodes.items():
        if nid not in actual_nodes:
            errors.append({"code": "missing_node", "node_id": nid, "message": f"Spec node '{nid}' missing from diagram."})
            continue
        if (sn.get("locked") or sn.get("protected")) and ("x" in sn and "y" in sn):
            an = actual_nodes[nid]
            dx = abs(float(an["x"]) - float(sn["x"]))
            dy = abs(float(an["y"]) - float(sn["y"]))
            if dx > 2.0 or dy > 2.0:
                errors.append(
                    {
                        "code": "locked_node_moved",
                        "node_id": nid,
                        "message": f"Protected/locked node '{nid}' moved by (dx={dx:.1f}, dy={dy:.1f}) > 2.0 px.",
                    }
                )

    for nid in actual_nodes:
        if nid not in spec_nodes:
            errors.append({"code": "invented_node", "node_id": nid, "message": f"Spurious node '{nid}' not present in spec."})

    # 2. Edge preservation, direction parity & relation semantics
    actual_pair_rels: Dict[Tuple[str, str], List[str]] = {}
    for ae in actual_edges:
        pair = (str(ae.get("source", "")), str(ae.get("target", "")))
        actual_pair_rels.setdefault(pair, []).append(canonical_relation(ae.get("relation", "activation")))

    spec_pairs: set[Tuple[str, str]] = set()
    for se in spec_edges:
        pair = (se["source"], se["target"])
        rev_pair = (se["target"], se["source"])
        spec_pairs.add(pair)
        if pair in actual_pair_rels:
            if se["relation"] not in actual_pair_rels[pair]:
                errors.append(
                    {
                        "code": "relation_semantic_mismatch",
                        "edge_id": se["id"],
                        "source": se["source"],
                        "target": se["target"],
                        "expected": se["relation"],
                        "actual": actual_pair_rels[pair],
                        "message": f"Edge {se['source']}->{se['target']} expected relation '{se['relation']}', got {actual_pair_rels[pair]}.",
                    }
                )
        elif rev_pair in actual_pair_rels and se["relation"] != "bidirectional":
            errors.append(
                {
                    "code": "reversed_causal_direction",
                    "edge_id": se["id"],
                    "source": se["source"],
                    "target": se["target"],
                    "message": f"Causal/pathway edge {se['source']}->{se['target']} was reversed to {se['target']}->{se['source']}.",
                }
            )
        else:
            errors.append(
                {
                    "code": "missing_edge",
                    "edge_id": se["id"],
                    "source": se["source"],
                    "target": se["target"],
                    "message": f"Spec edge {se['source']}->{se['target']} ({se['relation']}) missing from diagram.",
                }
            )

    for ae in actual_edges:
        pair = (str(ae.get("source", "")), str(ae.get("target", "")))
        rev = (pair[1], pair[0])
        if pair not in spec_pairs and not (
            canonical_relation(ae.get("relation")) == "bidirectional" and rev in spec_pairs
        ):
            # Avoid double-reporting if already flagged as reversed
            if rev not in spec_pairs:
                errors.append(
                    {
                        "code": "spurious_edge",
                        "edge_id": ae.get("id"),
                        "source": pair[0],
                        "target": pair[1],
                        "message": f"Spurious/invented edge {pair[0]}->{pair[1]} not in input spec.",
                    }
                )

    return {
        "ok": len(errors) == 0,
        "gate": "verify-topology",
        "errors": errors,
        "warnings": warnings,
        "metrics": {
            "spec_nodes": len(spec_nodes),
            "actual_nodes": len(actual_nodes),
            "spec_edges": len(spec_edges),
            "actual_edges": len(actual_edges),
        },
    }


def inspect_png(png_path: Path) -> Tuple[List[Dict[str, Any]], List[Dict[str, Any]], Dict[str, Any]]:
    errors: List[Dict[str, Any]] = []
    warnings: List[Dict[str, Any]] = []
    meta: Dict[str, Any] = {"exists": png_path.exists()}
    if not png_path.exists():
        errors.append({"code": "missing_png", "message": f"Declared PNG not found: {png_path}"})
        return errors, warnings, meta
    data = png_path.read_bytes()
    if len(data) < 24 or data[:8] != b"\x89PNG\r\n\x1a\n":
        errors.append({"code": "invalid_png", "message": f"File is not a valid PNG: {png_path}"})
        return errors, warnings, meta
    w, h = struct.unpack(">II", data[16:24])
    meta["width_px"] = w
    meta["height_px"] = h
    if w <= 0 or h <= 0:
        errors.append({"code": "blank_png", "message": f"PNG has zero dimensions: {w}x{h}"})
    # Parse pHYs chunk for DPI if present
    pos = 8
    dpi_x: Optional[float] = None
    while pos + 8 <= len(data):
        length = struct.unpack(">I", data[pos : pos + 4])[0]
        ctype = data[pos + 4 : pos + 8]
        chunk = data[pos + 8 : pos + 8 + length]
        if ctype == b"pHYs" and len(chunk) == 9:
            ppu_x, ppu_y, unit = struct.unpack(">IIB", chunk)
            if unit == 1:  # meters
                dpi_x = round(ppu_x / 39.3700787, 1)
                meta["dpi_x"] = dpi_x
                meta["dpi_y"] = round(ppu_y / 39.3700787, 1)
        pos += 12 + length
    if dpi_x is not None and dpi_x < 295.0:
        warnings.append(
            {"code": "low_png_dpi", "dpi": dpi_x, "message": f"PNG DPI ({dpi_x}) is below 300 DPI."}
        )
    return errors, warnings, meta


def cmd_verify_geometry(args: argparse.Namespace) -> Dict[str, Any]:
    errors: List[Dict[str, Any]] = []
    warnings: List[Dict[str, Any]] = []
    snap_tol = float(args.snap_tol)

    parsed, err = parse_svg_diagram(Path(args.svg))
    if err or parsed is None:
        errors.append({"code": "invalid_svg", "message": err or "SVG parse failure"})
        return {"ok": False, "gate": "verify-geometry", "errors": errors, "warnings": warnings, "metrics": {}}

    vb = parsed["viewBox"]
    nodes = parsed["nodes"]
    edges = parsed["edges"]
    texts = parsed["texts"]
    edge_labels = parsed["edge_labels"]
    has_legend = parsed["has_legend"]

    if vb is None:
        errors.append({"code": "missing_viewbox", "message": "SVG lacks a valid positive viewBox attribute."})
    else:
        vx1, vy1, vw, vh = vb
        vx2, vy2 = vx1 + vw, vy1 + vh
        clip_tol = 1.5
        for nid, n in nodes.items():
            x1, y1, x2, y2 = n["bbox"]
            if x1 < vx1 - clip_tol or y1 < vy1 - clip_tol or x2 > vx2 + clip_tol or y2 > vy2 + clip_tol:
                errors.append(
                    {
                        "code": "canvas_clipping_node",
                        "node_id": nid,
                        "message": f"Node '{nid}' bbox {n['bbox']} clips outside viewBox {vb}.",
                    }
                )
        for e in edges:
            for px, py in e["points"]:
                if px < vx1 - clip_tol or py < vy1 - clip_tol or px > vx2 + clip_tol or py > vy2 + clip_tol:
                    errors.append(
                        {
                            "code": "canvas_clipping_edge",
                            "edge_id": e["id"],
                            "point": [px, py],
                            "message": f"Edge '{e['id']}' point ({px}, {py}) clips outside viewBox {vb}.",
                        }
                    )
                    break
        for t in texts:
            tx1, ty1, tx2, ty2 = t["bbox"]
            if tx1 < vx1 - 4.0 or ty1 < vy1 - 4.0 or tx2 > vx2 + 4.0 or ty2 > vy2 + 4.0:
                errors.append(
                    {
                        "code": "canvas_clipping_text",
                        "text": t["text"],
                        "message": f"Text '{t['text']}' clips outside viewBox {vb}.",
                    }
                )

    # 1. Node-node bounding-box overlap
    node_ids = sorted(nodes.keys())
    overlap_pairs = 0
    for i in range(len(node_ids)):
        for j in range(i + 1, len(node_ids)):
            a, b = nodes[node_ids[i]], nodes[node_ids[j]]
            if boxes_overlap(a["bbox"], b["bbox"], eps=0.5):
                overlap_pairs += 1
                errors.append(
                    {
                        "code": "node_node_overlap",
                        "nodes": [a["id"], b["id"]],
                        "message": f"Nodes '{a['id']}' and '{b['id']}' have overlapping bounding boxes.",
                    }
                )

    # 2. Arrow endpoint boundary attachment & obstacle pass-through
    obstacle_hits = 0
    anchor_errors = 0
    for e in edges:
        pts = e["points"]
        if len(pts) < 2:
            errors.append({"code": "degenerate_edge", "edge_id": e["id"], "message": f"Edge '{e['id']}' has < 2 points."})
            continue
        src_id, dst_id = e["source"], e["target"]
        if src_id in nodes:
            out_d, in_d = point_to_box_signed_distance(pts[0], nodes[src_id]["bbox"])
            if out_d > snap_tol:
                anchor_errors += 1
                errors.append(
                    {
                        "code": "floating_arrow_start",
                        "edge_id": e["id"],
                        "node_id": src_id,
                        "distance_px": round(out_d, 2),
                        "message": f"Edge '{e['id']}' start floats {out_d:.1f} px from source '{src_id}' boundary (> {snap_tol} px).",
                    }
                )
            elif in_d > max(6.0, snap_tol):
                anchor_errors += 1
                errors.append(
                    {
                        "code": "penetrating_arrow_start",
                        "edge_id": e["id"],
                        "node_id": src_id,
                        "depth_px": round(in_d, 2),
                        "message": f"Edge '{e['id']}' start penetrates {in_d:.1f} px inside source '{src_id}'.",
                    }
                )
        if dst_id in nodes:
            out_d, in_d = point_to_box_signed_distance(pts[-1], nodes[dst_id]["bbox"])
            if out_d > snap_tol:
                anchor_errors += 1
                errors.append(
                    {
                        "code": "floating_arrow_end",
                        "edge_id": e["id"],
                        "node_id": dst_id,
                        "distance_px": round(out_d, 2),
                        "message": f"Edge '{e['id']}' arrowhead floats {out_d:.1f} px from target '{dst_id}' boundary (> {snap_tol} px).",
                    }
                )
            elif in_d > max(6.0, snap_tol):
                anchor_errors += 1
                errors.append(
                    {
                        "code": "penetrating_arrow_end",
                        "edge_id": e["id"],
                        "node_id": dst_id,
                        "depth_px": round(in_d, 2),
                        "message": f"Edge '{e['id']}' arrowhead penetrates {in_d:.1f} px inside target '{dst_id}'.",
                    }
                )

        # Check non-endpoint obstacle nodes
        for nid, n in nodes.items():
            if nid == src_id or nid == dst_id:
                continue
            x1, y1, x2, y2 = n["bbox"]
            inset = (x1 + 1.5, y1 + 1.5, x2 - 1.5, y2 - 1.5)
            if inset[0] >= inset[2] or inset[1] >= inset[3]:
                inset = n["bbox"]
            hit = False
            for idx in range(len(pts) - 1):
                if segment_hits_box(pts[idx], pts[idx + 1], inset):
                    hit = True
                    break
            if hit:
                obstacle_hits += 1
                errors.append(
                    {
                        "code": "arrow_crosses_obstacle_node",
                        "edge_id": e["id"],
                        "obstacle_node": nid,
                        "message": f"Edge '{e['id']}' ({src_id}->{dst_id}) passes through unrelated node '{nid}'.",
                    }
                )

    # 3. Arrow-label vs node and label-label collisions
    for lbl in edge_labels:
        for nid, n in nodes.items():
            if boxes_overlap(lbl["bbox"], n["bbox"], eps=0.5):
                errors.append(
                    {
                        "code": "arrow_label_node_collision",
                        "edge_id": lbl["edge_label"],
                        "node_id": nid,
                        "message": f"Edge label '{lbl['text']}' overlaps node '{nid}'.",
                    }
                )
    for i in range(len(edge_labels)):
        for j in range(i + 1, len(edge_labels)):
            if boxes_overlap(edge_labels[i]["bbox"], edge_labels[j]["bbox"], eps=0.5):
                errors.append(
                    {
                        "code": "arrow_label_overlap",
                        "labels": [edge_labels[i]["text"], edge_labels[j]["text"]],
                        "message": f"Edge labels '{edge_labels[i]['text']}' and '{edge_labels[j]['text']}' overlap.",
                    }
                )

    # 4. Semantic arrow style checks & Legend check
    distinct_relations = sorted({e["relation"] for e in edges})
    if len(distinct_relations) >= 2 and not has_legend:
        errors.append(
            {
                "code": "missing_semantic_legend",
                "relations": distinct_relations,
                "message": f"Diagram uses {len(distinct_relations)} arrow semantics ({distinct_relations}) without a legend (<g id='legend'>).",
            }
        )
    for e in edges:
        rel = e["relation"]
        if rel == "inhibition":
            me = e["marker_end"].lower()
            if not any(tok in me for tok in ("tbar", "inhibit", "blunt", "bar")):
                errors.append(
                    {
                        "code": "inhibition_missing_tbar",
                        "edge_id": e["id"],
                        "marker_end": e["marker_end"],
                        "message": f"Inhibition edge '{e['id']}' must use a T-bar/blunt marker, got '{e['marker_end']}'.",
                    }
                )
        elif rel == "bidirectional":
            if not e["marker_start"] or not e["marker_end"]:
                errors.append(
                    {
                        "code": "bidirectional_missing_dual_markers",
                        "edge_id": e["id"],
                        "message": f"Bidirectional edge '{e['id']}' must declare both marker-start and marker-end.",
                    }
                )
        elif rel == "feedback":
            if not e["dasharray"] or e["dasharray"].strip().lower() == "none":
                warnings.append(
                    {
                        "code": "feedback_not_dashed",
                        "edge_id": e["id"],
                        "message": f"Feedback/optional edge '{e['id']}' should use stroke-dasharray for visual distinction.",
                    }
                )

    # 5. Edge-edge crossings count
    crossings = 0
    for i in range(len(edges)):
        for j in range(i + 1, len(edges)):
            e1, e2 = edges[i], edges[j]
            # Ignore edges sharing an endpoint for crossing count
            if {e1["source"], e1["target"]} & {e2["source"], e2["target"]}:
                continue
            p1, p2 = e1["points"], e2["points"]
            for s1 in range(len(p1) - 1):
                for s2 in range(len(p2) - 1):
                    if segments_properly_intersect(p1[s1], p1[s1 + 1], p2[s2], p2[s2 + 1]):
                        crossings += 1
    if crossings > 0:
        warnings.append(
            {
                "code": "edge_crossings_detected",
                "count": crossings,
                "message": f"Detected {crossings} edge-edge crossing(s); consider reordering layers or detours.",
            }
        )

    # 6. Editable text check
    if not texts:
        warnings.append({"code": "no_editable_text", "message": "SVG contains zero <text> nodes."})
    small_texts = [t["text"] for t in texts if t["font_size"] < 9.0]
    if small_texts:
        warnings.append(
            {"code": "small_font_size", "count": len(small_texts), "message": f"{len(small_texts)} text labels are < 9 pt."}
        )

    metrics: Dict[str, Any] = {
        "node_count": len(nodes),
        "edge_count": len(edges),
        "distinct_relations": distinct_relations,
        "has_legend": has_legend,
        "node_overlaps": overlap_pairs,
        "anchor_errors": anchor_errors,
        "obstacle_hits": obstacle_hits,
        "edge_crossings": crossings,
        "text_count": len(texts),
    }

    if args.png:
        p_err, p_warn, p_meta = inspect_png(Path(args.png))
        errors.extend(p_err)
        warnings.extend(p_warn)
        metrics["png"] = p_meta

    return {
        "ok": len(errors) == 0,
        "gate": "verify-geometry",
        "errors": errors,
        "warnings": warnings,
        "metrics": metrics,
    }


def sha256_file(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as f:
        for chunk in iter(lambda: f.read(65536), b""):
            h.update(chunk)
    return h.hexdigest()


def resolve_path(raw_path: str, base_dir: Optional[Path]) -> Optional[Path]:
    """Resolve declared artifact paths; Harbor prefixes (/app/output/, /app/work/) map onto base_dir."""
    text = str(raw_path).strip()
    for prefix in ("/app/output/", "/app/work/"):
        if text.startswith(prefix) and base_dir is not None:
            return base_dir / text[len(prefix):]
    p = Path(text)
    if p.is_absolute():
        return p
    if base_dir is not None:
        return base_dir / p
    return p


def cmd_verify_result(args: argparse.Namespace) -> Dict[str, Any]:
    errors: List[Dict[str, Any]] = []
    warnings: List[Dict[str, Any]] = []

    res_path = Path(args.result)
    if not res_path.exists():
        errors.append({"code": "missing_result", "message": f"result.json not found: {res_path}"})
        return {"ok": False, "gate": "verify-result", "errors": errors, "warnings": warnings, "metrics": {}}

    try:
        data = json.loads(res_path.read_text(encoding="utf-8"))
    except Exception as exc:
        errors.append({"code": "invalid_result_json", "message": f"Malformed result.json: {exc}"})
        return {"ok": False, "gate": "verify-result", "errors": errors, "warnings": warnings, "metrics": {}}

    if not isinstance(data, dict):
        errors.append({"code": "result_not_object", "message": "result.json root must be a JSON object."})
        return {"ok": False, "gate": "verify-result", "errors": errors, "warnings": warnings, "metrics": {}}

    base_dir = Path(args.base_dir) if args.base_dir else res_path.parent

    # Native output_contract fields check if --contract supplied
    if args.contract:
        cp = Path(args.contract)
        if cp.exists():
            try:
                cdata = json.loads(cp.read_text(encoding="utf-8"))
                oc = cdata.get("output_contract", cdata)
                req_fields = oc.get("required_fields", []) if isinstance(oc, dict) else []
                for field in req_fields:
                    if field not in data or data[field] is None:
                        errors.append(
                            {
                                "code": "missing_contract_field",
                                "field": field,
                                "message": f"Required output_contract field '{field}' is missing or null.",
                            }
                        )
            except Exception as exc:
                warnings.append({"code": "contract_parse_warning", "message": f"Could not parse contract: {exc}"})

    # Basic case_id & status checks
    if not data.get("case_id"):
        warnings.append({"code": "missing_case_id", "message": "result.json does not declare case_id."})

    status = str(data.get("status", "")).strip().lower()
    if not status:
        warnings.append({"code": "missing_status", "message": "result.json does not declare status."})

    # Law 2: Accept plain-string OR object sources[] and uncertainties[]; verify optional sha256 when present
    sources = data.get("sources", [])
    if sources is not None and not isinstance(sources, list):
        errors.append({"code": "invalid_sources_type", "message": "'sources' must be a list of strings or objects."})
    elif isinstance(sources, list):
        for idx, s in enumerate(sources):
            if isinstance(s, str):
                continue
            if isinstance(s, dict):
                sp = s.get("path") or s.get("file") or s.get("uri")
                declared_sha = s.get("sha256")
                if sp and declared_sha:
                    resolved = resolve_path(str(sp), base_dir)
                    if resolved and resolved.exists() and resolved.is_file():
                        actual_sha = sha256_file(resolved)
                        if actual_sha.lower() != str(declared_sha).strip().lower():
                            errors.append(
                                {
                                    "code": "sha256_mismatch",
                                    "index": idx,
                                    "path": str(sp),
                                    "message": f"Declared sha256 for '{sp}' does not match file content.",
                                }
                            )
            else:
                errors.append({"code": "invalid_source_item", "index": idx, "message": "Source item must be string or object."})

    uncertainties = data.get("uncertainties", [])
    if uncertainties is not None and not isinstance(uncertainties, list):
        errors.append({"code": "invalid_uncertainties_type", "message": "'uncertainties' must be a list of strings or objects."})

    # Check declared output artifacts & honesty gate
    artifact_paths: List[Tuple[str, Optional[str]]] = []
    for key in ("outputs", "artifacts", "deliverables"):
        val = data.get(key)
        if isinstance(val, dict):
            for k, v in val.items():
                if isinstance(v, str) and ("/" in v or v.endswith((".svg", ".png", ".json", ".pdf"))):
                    artifact_paths.append((v, None))
                elif isinstance(v, dict) and v.get("path"):
                    artifact_paths.append((str(v["path"]), v.get("sha256")))
        elif isinstance(val, list):
            for item in val:
                if isinstance(item, str):
                    artifact_paths.append((item, None))
                elif isinstance(item, dict) and item.get("path"):
                    artifact_paths.append((str(item["path"]), item.get("sha256")))

    for direct_key in ("svg_path", "png_path", "figure_svg", "figure_png", "output_svg", "output_png"):
        if isinstance(data.get(direct_key), str) and data[direct_key].strip():
            artifact_paths.append((data[direct_key].strip(), None))

    missing_artifacts: List[str] = []
    for raw_p, expected_sha in artifact_paths:
        resolved = resolve_path(raw_p, base_dir)
        if resolved is None or not resolved.exists():
            # Allow /input/... references in case they are inputs, but flag missing output deliverables
            if not raw_p.startswith("/input/"):
                missing_artifacts.append(raw_p)
        elif expected_sha and resolved.is_file():
            actual_sha = sha256_file(resolved)
            if actual_sha.lower() != str(expected_sha).strip().lower():
                errors.append(
                    {
                        "code": "artifact_sha256_mismatch",
                        "path": raw_p,
                        "message": f"Artifact '{raw_p}' sha256 mismatch.",
                    }
                )

    if status == "completed" and missing_artifacts:
        errors.append(
            {
                "code": "honesty_missing_artifact",
                "missing": missing_artifacts,
                "message": f"status='completed' claimed, but declared output artifact(s) are missing: {missing_artifacts}",
            }
        )
    elif status in ("partial", "insufficient_evidence") and not uncertainties:
        warnings.append(
            {
                "code": "partial_without_uncertainties",
                "message": f"status='{status}' should explain blocking gaps (e.g., missing rasterizer) in uncertainties[].",
            }
        )

    return {
        "ok": len(errors) == 0,
        "gate": "verify-result",
        "errors": errors,
        "warnings": warnings,
        "metrics": {
            "status": status or None,
            "sources_count": len(sources) if isinstance(sources, list) else 0,
            "uncertainties_count": len(uncertainties) if isinstance(uncertainties, list) else 0,
            "checked_artifacts": len(artifact_paths),
            "missing_artifacts": len(missing_artifacts),
        },
    }


def main(argv: Optional[Sequence[str]] = None) -> int:
    parser = argparse.ArgumentParser(
        description="3-Gate non-blocking audit CLI for scientific relationship diagrams (G02)."
    )
    sub = parser.add_subparsers(dest="command", required=True)

    p1 = sub.add_parser("verify-topology", help="Gate 1: Verify node/edge preservation, locked nodes, and causal direction.")
    p1.add_argument("--spec", required=True, help="Input diagram specification JSON.")
    p1.add_argument("--svg", default=None, help="Rendered/repaired SVG path.")
    p1.add_argument("--layout", default=None, help="Computed layout JSON path (alternative to --svg).")
    p1.add_argument("-o", "--out", default=None, help="Optional JSON report output path.")
    p1.add_argument("--strict", action="store_true", help="Exit 1 when errors is non-empty (default exits 0).")

    p2 = sub.add_parser("verify-geometry", help="Gate 2: Verify SVG syntax, layout geometry, anchors, routing, and legend.")
    p2.add_argument("--svg", required=True, help="Rendered/repaired SVG path.")
    p2.add_argument("--png", default=None, help="Optional PNG export to verify.")
    p2.add_argument("--snap-tol", type=float, default=4.5, help="Boundary anchor snap tolerance in px (default: 4.5).")
    p2.add_argument("-o", "--out", default=None, help="Optional JSON report output path.")
    p2.add_argument("--strict", action="store_true", help="Exit 1 when errors is non-empty (default exits 0).")

    p3 = sub.add_parser("verify-result", help="Gate 3: Verify result.json contract, paths, sha256, and honesty gate.")
    p3.add_argument("--result", required=True, help="Path to result.json.")
    p3.add_argument("--base-dir", default=None, help="Base directory for resolving relative artifact paths.")
    p3.add_argument("--contract", default=None, help="Optional case.json / output_contract JSON.")
    p3.add_argument("-o", "--out", default=None, help="Optional JSON report output path.")
    p3.add_argument("--strict", action="store_true", help="Exit 1 when errors is non-empty (default exits 0).")

    args = parser.parse_args(argv)
    if args.command == "verify-topology":
        report = cmd_verify_topology(args)
    elif args.command == "verify-geometry":
        report = cmd_verify_geometry(args)
    elif args.command == "verify-result":
        report = cmd_verify_result(args)
    else:
        report = {"ok": False, "errors": [{"code": "unknown_command", "message": str(args.command)}], "warnings": []}

    payload = json.dumps(report, indent=2, ensure_ascii=False) + "\n"
    if args.out:
        out_p = Path(args.out)
        out_p.parent.mkdir(parents=True, exist_ok=True)
        out_p.write_text(payload, encoding="utf-8")
    sys.stdout.write(payload)

    if args.strict and not report.get("ok", False):
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
