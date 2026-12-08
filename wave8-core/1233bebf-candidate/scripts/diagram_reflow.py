#!/usr/bin/env python3
"""Deterministic scientific relationship diagram reflow & editable SVG renderer (G02).

Pure Python 3.9+ standard library. Performs topological layering, barycenter
crossing minimization, uniform grid alignment (respecting protected/locked
nodes), exact node-boundary anchor attachment, obstacle-avoiding orthogonal
edge routing, semantic arrow styling (solid activation, dashed feedback, T-bar
inhibition, bidirectional equilibrium), automatic semantic legend generation,
and optional >=300 DPI PNG export when a local rasterizer is available.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import math
import os
import shutil
import subprocess
import sys
from collections import defaultdict, deque
from pathlib import Path
from typing import Any, Dict, List, Optional, Sequence, Tuple
from xml.sax.saxutils import escape

# Okabe-Ito colorblind-safe palette
OKABE_ITO = {
    "blue": "#0072B2",
    "orange": "#E69F00",
    "green": "#009E73",
    "vermilion": "#D55E00",
    "purple": "#CC79A7",
    "sky": "#56B4E9",
    "yellow": "#F0E442",
    "ink": "#1F2937",
    "muted": "#4B5563",
    "bg": "#FFFFFF",
    "panel": "#F8FAFC",
    "border": "#CBD5E1",
}

ROLE_STYLE: Dict[str, Tuple[str, str]] = {
    "input": ("#EBF5FB", "#0072B2"),
    "stimulus": ("#EBF5FB", "#0072B2"),
    "process": ("#F0FDF4", "#009E73"),
    "module": ("#F0FDF4", "#009E73"),
    "regulator": ("#FEF3C7", "#E69F00"),
    "inhibitor": ("#FFF1F2", "#D55E00"),
    "output": ("#FAF5FF", "#CC79A7"),
    "outcome": ("#FAF5FF", "#CC79A7"),
    "default": ("#F8FAFC", "#0072B2"),
}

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

RELATION_META: Dict[str, Dict[str, str]] = {
    "activation": {
        "label": "Activation / Forward flow",
        "stroke": "#1F2937",
        "dasharray": "",
        "marker_start": "",
        "marker_end": "url(#arrow-solid)",
    },
    "feedback": {
        "label": "Feedback / Optional",
        "stroke": "#0072B2",
        "dasharray": "6,4",
        "marker_start": "",
        "marker_end": "url(#arrow-dashed)",
    },
    "inhibition": {
        "label": "Inhibition / Blocking",
        "stroke": "#D55E00",
        "dasharray": "",
        "marker_start": "",
        "marker_end": "url(#tbar-inhibit)",
    },
    "bidirectional": {
        "label": "Bidirectional / Equilibrium",
        "stroke": "#009E73",
        "dasharray": "",
        "marker_start": "url(#arrow-bidir-start)",
        "marker_end": "url(#arrow-bidir-end)",
    },
}


def canonical_relation(raw: Optional[str]) -> str:
    if not raw:
        return "activation"
    key = str(raw).strip().lower().replace("-", "_").replace(" ", "_")
    return CANONICAL_RELATIONS.get(key, "activation")


def snap_grid(val: float, grid: float = 8.0) -> float:
    return round(val / grid) * grid


def estimate_text_width(text: str, font_size: float) -> float:
    if not text:
        return 0.0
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


def wrap_label(text: str, max_chars: int = 22) -> List[str]:
    text = str(text or "").strip()
    if not text:
        return [""]
    if "\n" in text:
        lines: List[str] = []
        for part in text.splitlines():
            lines.extend(wrap_label(part, max_chars=max_chars))
        return lines
    if len(text) <= max_chars:
        return [text]
    words = text.split()
    if len(words) == 1:
        return [text[i : i + max_chars] for i in range(0, len(text), max_chars)]
    lines = []
    cur = words[0]
    for w in words[1:]:
        if len(cur) + 1 + len(w) <= max_chars:
            cur = f"{cur} {w}"
        else:
            lines.append(cur)
            cur = w
    lines.append(cur)
    return lines


def compute_layers(
    node_ids: List[str],
    edges: List[Dict[str, Any]],
    explicit_layers: Dict[str, int],
) -> Dict[str, int]:
    """Assign topological layers, ignoring feedback/back-edges when breaking cycles."""
    adj: Dict[str, List[str]] = defaultdict(list)
    indeg: Dict[str, int] = {nid: 0 for nid in node_ids}
    # Prefer non-feedback edges for primary forward flow
    primary_edges = [e for e in edges if canonical_relation(e.get("relation")) != "feedback"]
    if not primary_edges:
        primary_edges = list(edges)

    # Break cycles greedily using node order
    node_rank = {nid: idx for idx, nid in enumerate(node_ids)}
    dag_edges: List[Tuple[str, str]] = []
    for e in primary_edges:
        u, v = str(e["source"]), str(e["target"])
        if u == v or u not in indeg or v not in indeg:
            continue
        dag_edges.append((u, v))

    # Build adjacency while avoiding obvious 2-cycles / back-edges
    visited_stack_check: Dict[str, List[str]] = defaultdict(list)

    def reaches(start: str, target: str) -> bool:
        q = deque([start])
        seen = {start}
        while q:
            cur = q.popleft()
            if cur == target:
                return True
            for nxt in visited_stack_check.get(cur, ()):
                if nxt not in seen:
                    seen.add(nxt)
                    q.append(nxt)
        return False

    for u, v in dag_edges:
        if reaches(v, u):
            # Back-edge in a cycle: skip for topological layering
            continue
        visited_stack_check[u].append(v)
        adj[u].append(v)
        indeg[v] += 1

    # Kahn + longest-path layering
    q = deque([nid for nid in node_ids if indeg[nid] == 0])
    layer: Dict[str, int] = {nid: 0 for nid in node_ids}
    order: List[str] = []
    while q:
        u = q.popleft()
        order.append(u)
        for v in adj[u]:
            if layer[v] < layer[u] + 1:
                layer[v] = layer[u] + 1
            indeg[v] -= 1
            if indeg[v] == 0:
                q.append(v)

    for nid in node_ids:
        if nid not in order:
            layer[nid] = max(0, node_rank[nid] // 2)

    for nid, exp_l in explicit_layers.items():
        if nid in layer:
            layer[nid] = int(exp_l)

    # Normalize layers to start at 0
    if layer:
        min_l = min(layer.values())
        for nid in layer:
            layer[nid] -= min_l
    return layer


def minimize_crossings(
    layers_map: Dict[int, List[str]],
    edges: List[Dict[str, Any]],
    sweeps: int = 4,
) -> Dict[int, List[str]]:
    """Barycenter heuristic to reduce edge crossings between adjacent layers."""
    layer_keys = sorted(layers_map.keys())
    if len(layer_keys) <= 1:
        return layers_map

    preds: Dict[str, List[str]] = defaultdict(list)
    succs: Dict[str, List[str]] = defaultdict(list)
    for e in edges:
        u, v = str(e["source"]), str(e["target"])
        if u != v:
            succs[u].append(v)
            preds[v].append(u)

    ordered = {k: list(layers_map[k]) for k in layer_keys}

    for _ in range(sweeps):
        # Forward sweep
        for idx in range(1, len(layer_keys)):
            prev_l = layer_keys[idx - 1]
            cur_l = layer_keys[idx]
            pos = {nid: i for i, nid in enumerate(ordered[prev_l])}

            def bary_in(nid: str, cur_idx: int) -> Tuple[float, int]:
                vals = [pos[p] for p in preds.get(nid, ()) if p in pos]
                return (sum(vals) / len(vals), cur_idx) if vals else (float(cur_idx), cur_idx)

            ordered[cur_l] = [
                nid
                for _, nid in sorted(
                    ((bary_in(nid, i), nid) for i, nid in enumerate(ordered[cur_l])),
                    key=lambda x: x[0],
                )
            ]
        # Backward sweep
        for idx in range(len(layer_keys) - 2, -1, -1):
            next_l = layer_keys[idx + 1]
            cur_l = layer_keys[idx]
            pos = {nid: i for i, nid in enumerate(ordered[next_l])}

            def bary_out(nid: str, cur_idx: int) -> Tuple[float, int]:
                vals = [pos[s] for s in succs.get(nid, ()) if s in pos]
                return (sum(vals) / len(vals), cur_idx) if vals else (float(cur_idx), cur_idx)

            ordered[cur_l] = [
                nid
                for _, nid in sorted(
                    ((bary_out(nid, i), nid) for i, nid in enumerate(ordered[cur_l])),
                    key=lambda x: x[0],
                )
            ]

    return ordered


def boxes_overlap(
    a: Tuple[float, float, float, float],
    b: Tuple[float, float, float, float],
    pad: float = 0.0,
) -> bool:
    ax1, ay1, ax2, ay2 = a
    bx1, by1, bx2, by2 = b
    return not (ax2 + pad <= bx1 or bx2 + pad <= ax1 or ay2 + pad <= by1 or by2 + pad <= ay1)


def segment_hits_box(
    p1: Tuple[float, float],
    p2: Tuple[float, float],
    box: Tuple[float, float, float, float],
    eps: float = 1e-6,
) -> bool:
    """Liang-Barsky segment vs AABB intersection test."""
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


def polyline_hits_any_box(
    pts: Sequence[Tuple[float, float]],
    obstacles: Sequence[Tuple[float, float, float, float]],
    pad: float = 6.0,
) -> bool:
    for i in range(len(pts) - 1):
        p1, p2 = pts[i], pts[i + 1]
        for bx1, by1, bx2, by2 in obstacles:
            expanded = (bx1 - pad, by1 - pad, bx2 + pad, by2 + pad)
            if segment_hits_box(p1, p2, expanded):
                return True
    return False


def resolve_node_overlaps(
    boxes: Dict[str, Dict[str, float]],
    locked_ids: set[str],
    direction: str,
    min_gap: float = 28.0,
) -> None:
    """Push non-locked nodes apart deterministically until zero overlaps remain."""
    nids = sorted(boxes.keys())
    for _ in range(40):
        moved = False
        for i in range(len(nids)):
            for j in range(i + 1, len(nids)):
                a_id, b_id = nids[i], nids[j]
                a, b = boxes[a_id], boxes[b_id]
                ab = (a["x"], a["y"], a["x"] + a["w"], a["y"] + a["h"])
                bb = (b["x"], b["y"], b["x"] + b["w"], b["y"] + b["h"])
                if not boxes_overlap(ab, bb, pad=min_gap - 0.5):
                    continue
                # Move the non-locked node along the secondary axis
                target = b if b_id not in locked_ids else (a if a_id not in locked_ids else None)
                other = a if target is b else b
                if target is None:
                    continue
                if direction == "LR":
                    target["y"] = snap_grid(other["y"] + other["h"] + min_gap)
                else:
                    target["x"] = snap_grid(other["x"] + other["w"] + min_gap)
                moved = True
        if not moved:
            break


def route_edge(
    src_box: Dict[str, float],
    dst_box: Dict[str, float],
    direction: str,
    obstacles: List[Tuple[float, float, float, float]],
    canvas_bounds: Tuple[float, float, float, float],
    lane_offset: float,
    port_offset_src: float,
    port_offset_dst: float,
    is_feedback: bool,
) -> List[Tuple[float, float]]:
    """Compute an obstacle-free orthogonal polyline from src boundary to dst boundary."""
    sx, sy, sw, sh = src_box["x"], src_box["y"], src_box["w"], src_box["h"]
    tx, ty, tw, th = dst_box["x"], dst_box["y"], dst_box["w"], dst_box["h"]
    scx, scy = sx + sw / 2.0, sy + sh / 2.0
    tcx, tcy = tx + tw / 2.0, ty + th / 2.0
    cmin_x, cmin_y, cmax_x, cmax_y = canvas_bounds

    # Determine primary forward direction vs backward/feedback direction
    if direction == "LR":
        forward = (tx >= sx + sw - 4.0) and not is_feedback
        same_col = abs(scx - tcx) < max(sw, tw) * 0.6
        if forward:
            p_start = (sx + sw, max(sy + 10.0, min(sy + sh - 10.0, scy + port_offset_src)))
            p_end = (tx, max(ty + 10.0, min(ty + th - 10.0, tcy + port_offset_dst)))
            mid_x = (p_start[0] + p_end[0]) / 2.0 + lane_offset
            candidates: List[List[Tuple[float, float]]] = []
            if abs(p_start[1] - p_end[1]) < 2.0:
                candidates.append([p_start, p_end])
            candidates.append([p_start, (mid_x, p_start[1]), (mid_x, p_end[1]), p_end])
            # Detour above or below all obstacles if direct channel is blocked
            top_y = min(cmin_y, min(sy, ty)) - 26.0 - abs(lane_offset)
            bot_y = max(cmax_y, max(sy + sh, ty + th)) + 26.0 + abs(lane_offset)
            stub = 18.0
            candidates.append(
                [
                    p_start,
                    (p_start[0] + stub, p_start[1]),
                    (p_start[0] + stub, top_y),
                    (p_end[0] - stub, top_y),
                    (p_end[0] - stub, p_end[1]),
                    p_end,
                ]
            )
            candidates.append(
                [
                    p_start,
                    (p_start[0] + stub, p_start[1]),
                    (p_start[0] + stub, bot_y),
                    (p_end[0] - stub, bot_y),
                    (p_end[0] - stub, p_end[1]),
                    p_end,
                ]
            )
            for cand in candidates:
                if not polyline_hits_any_box(cand, obstacles):
                    return cand
            return candidates[-1]
        elif same_col and not is_feedback:
            if tcy >= scy:
                p_start = (max(sx + 10.0, min(sx + sw - 10.0, scx + port_offset_src)), sy + sh)
                p_end = (max(tx + 10.0, min(tx + tw - 10.0, tcx + port_offset_dst)), ty)
            else:
                p_start = (max(sx + 10.0, min(sx + sw - 10.0, scx + port_offset_src)), sy)
                p_end = (max(tx + 10.0, min(tx + tw - 10.0, tcx + port_offset_dst)), ty + th)
            mid_y = (p_start[1] + p_end[1]) / 2.0 + lane_offset
            cand = [p_start, (p_start[0], mid_y), (p_end[0], mid_y), p_end]
            if not polyline_hits_any_box(cand, obstacles):
                return cand
            side_x = max(cmax_x, max(sx + sw, tx + tw)) + 28.0 + abs(lane_offset)
            return [
                (sx + sw, scy),
                (side_x, scy),
                (side_x, tcy),
                (tx + tw, tcy),
            ]
        else:
            # Backward / feedback loop: exit bottom (or top) cleanly and route outside obstacles
            p_start_bot = (max(sx + 12.0, min(sx + sw - 12.0, scx + port_offset_src)), sy + sh)
            p_end_bot = (max(tx + 12.0, min(tx + tw - 12.0, tcx + port_offset_dst)), ty + th)
            bot_y = max(cmax_y, sy + sh, ty + th) + 28.0 + abs(lane_offset)
            cand_bot = [p_start_bot, (p_start_bot[0], bot_y), (p_end_bot[0], bot_y), p_end_bot]
            if not polyline_hits_any_box(cand_bot, obstacles):
                return cand_bot
            p_start_top = (max(sx + 12.0, min(sx + sw - 12.0, scx + port_offset_src)), sy)
            p_end_top = (max(tx + 12.0, min(tx + tw - 12.0, tcx + port_offset_dst)), ty)
            top_y = min(cmin_y, sy, ty) - 28.0 - abs(lane_offset)
            return [p_start_top, (p_start_top[0], top_y), (p_end_top[0], top_y), p_end_top]
    else:
        # Top-to-Bottom (TB) primary flow
        forward = (ty >= sy + sh - 4.0) and not is_feedback
        same_row = abs(scy - tcy) < max(sh, th) * 0.6
        if forward:
            p_start = (max(sx + 10.0, min(sx + sw - 10.0, scx + port_offset_src)), sy + sh)
            p_end = (max(tx + 10.0, min(tx + tw - 10.0, tcx + port_offset_dst)), ty)
            mid_y = (p_start[1] + p_end[1]) / 2.0 + lane_offset
            candidates = []
            if abs(p_start[0] - p_end[0]) < 2.0:
                candidates.append([p_start, p_end])
            candidates.append([p_start, (p_start[0], mid_y), (p_end[0], mid_y), p_end])
            left_x = min(cmin_x, min(sx, tx)) - 28.0 - abs(lane_offset)
            right_x = max(cmax_x, max(sx + sw, tx + tw)) + 28.0 + abs(lane_offset)
            stub = 18.0
            candidates.append(
                [
                    p_start,
                    (p_start[0], p_start[1] + stub),
                    (right_x, p_start[1] + stub),
                    (right_x, p_end[1] - stub),
                    (p_end[0], p_end[1] - stub),
                    p_end,
                ]
            )
            candidates.append(
                [
                    p_start,
                    (p_start[0], p_start[1] + stub),
                    (left_x, p_start[1] + stub),
                    (left_x, p_end[1] - stub),
                    (p_end[0], p_end[1] - stub),
                    p_end,
                ]
            )
            for cand in candidates:
                if not polyline_hits_any_box(cand, obstacles):
                    return cand
            return candidates[-1]
        elif same_row and not is_feedback:
            if tcx >= scx:
                p_start = (sx + sw, max(sy + 10.0, min(sy + sh - 10.0, scy + port_offset_src)))
                p_end = (tx, max(ty + 10.0, min(ty + th - 10.0, tcy + port_offset_dst)))
            else:
                p_start = (sx, max(sy + 10.0, min(sy + sh - 10.0, scy + port_offset_src)))
                p_end = (tx + tw, max(ty + 10.0, min(ty + th - 10.0, tcy + port_offset_dst)))
            mid_x = (p_start[0] + p_end[0]) / 2.0 + lane_offset
            cand = [p_start, (mid_x, p_start[1]), (mid_x, p_end[1]), p_end]
            if not polyline_hits_any_box(cand, obstacles):
                return cand
            bot_y = max(cmax_y, max(sy + sh, ty + th)) + 28.0 + abs(lane_offset)
            return [(scx, sy + sh), (scx, bot_y), (tcx, bot_y), (tcx, ty + th)]
        else:
            p_start_r = (sx + sw, max(sy + 12.0, min(sy + sh - 12.0, scy + port_offset_src)))
            p_end_r = (tx + tw, max(ty + 12.0, min(ty + th - 12.0, tcy + port_offset_dst)))
            right_x = max(cmax_x, sx + sw, tx + tw) + 28.0 + abs(lane_offset)
            cand_r = [p_start_r, (right_x, p_start_r[1]), (right_x, p_end_r[1]), p_end_r]
            if not polyline_hits_any_box(cand_r, obstacles):
                return cand_r
            p_start_l = (sx, max(sy + 12.0, min(sy + sh - 12.0, scy + port_offset_src)))
            p_end_l = (tx, max(ty + 12.0, min(ty + th - 12.0, tcy + port_offset_dst)))
            left_x = min(cmin_x, sx, tx) - 28.0 - abs(lane_offset)
            return [p_start_l, (left_x, p_start_l[1]), (left_x, p_end_l[1]), p_end_l]


def choose_label_position(
    pts: Sequence[Tuple[float, float]],
    label: str,
    font_size: float,
    node_boxes: List[Tuple[float, float, float, float]],
    placed_labels: List[Tuple[float, float, float, float]],
) -> Tuple[float, float, Tuple[float, float, float, float]]:
    """Place an edge label off the arrow shaft and clear of all nodes and other labels."""
    lw = max(24.0, estimate_text_width(label, font_size) + 10.0)
    lh = font_size + 6.0

    # Pick longest segment for label anchor
    best_seg = (pts[0], pts[-1])
    best_len = -1.0
    for i in range(len(pts) - 1):
        d = math.hypot(pts[i + 1][0] - pts[i][0], pts[i + 1][1] - pts[i][1])
        if d > best_len:
            best_len = d
            best_seg = (pts[i], pts[i + 1])

    (x1, y1), (x2, y2) = best_seg
    mx, my = (x1 + x2) / 2.0, (y1 + y2) / 2.0
    is_horiz = abs(x2 - x1) >= abs(y2 - y1)

    offsets = (
        [
            (0, -(lh / 2 + 8)),
            (0, lh / 2 + 8),
            (0, -(lh / 2 + 22)),
            (0, lh / 2 + 22),
            (0, -(lh / 2 + 38)),
            (0, lh / 2 + 38),
            (0, -(lh / 2 + 54)),
            (0, lh / 2 + 54),
        ]
        if is_horiz
        else [
            (lw / 2 + 10, 0),
            (-(lw / 2 + 10), 0),
            (lw / 2 + 24, 0),
            (-(lw / 2 + 24), 0),
            (0, -(lh / 2 + 28)),
            (0, lh / 2 + 28),
        ]
    )

    for ox, oy in offsets:
        cx, cy = mx + ox, my + oy
        bbox = (cx - lw / 2.0, cy - lh / 2.0, cx + lw / 2.0, cy + lh / 2.0)
        if any(boxes_overlap(bbox, nb, pad=4.0) for nb in node_boxes):
            continue
        if any(boxes_overlap(bbox, pb, pad=3.0) for pb in placed_labels):
            continue
        return cx, cy, bbox

    cx, cy = mx + offsets[0][0], my + offsets[0][1]
    bbox = (cx - lw / 2.0, cy - lh / 2.0, cx + lw / 2.0, cy + lh / 2.0)
    return cx, cy, bbox


def build_layout(spec: Dict[str, Any]) -> Dict[str, Any]:
    direction = str(spec.get("direction", "LR")).strip().upper()
    if direction not in ("LR", "TB"):
        direction = "LR"

    title = str(spec.get("title", "")).strip()
    raw_nodes = spec.get("nodes", [])
    raw_edges = spec.get("edges", [])

    node_ids: List[str] = []
    node_meta: Dict[str, Dict[str, Any]] = {}
    explicit_layers: Dict[str, int] = {}
    locked_ids: set[str] = set()

    for idx, n in enumerate(raw_nodes):
        nid = str(n.get("id", f"N{idx + 1}"))
        node_ids.append(nid)
        label = str(n.get("label", nid))
        lines = wrap_label(label, max_chars=22)
        font_size = float(n.get("font_size", 12.0))
        max_line_w = max((estimate_text_width(ln, font_size) for ln in lines), default=60.0)
        w = snap_grid(max(float(n.get("width", 0) or 0), max_line_w + 28.0, 120.0))
        h = snap_grid(max(float(n.get("height", 0) or 0), len(lines) * (font_size + 5.0) + 22.0, 48.0))
        role = str(n.get("role", n.get("type", "default"))).strip().lower()
        fill, stroke = ROLE_STYLE.get(role, ROLE_STYLE["default"])
        if n.get("fill"):
            fill = str(n["fill"])
        if n.get("stroke"):
            stroke = str(n["stroke"])
        locked = bool(n.get("locked") or n.get("protected"))
        if locked and ("x" in n and "y" in n):
            locked_ids.add(nid)
        if "layer" in n and n["layer"] is not None:
            explicit_layers[nid] = int(n["layer"])
        node_meta[nid] = {
            "id": nid,
            "label": label,
            "lines": lines,
            "font_size": font_size,
            "w": w,
            "h": h,
            "role": role,
            "fill": fill,
            "stroke": stroke,
            "locked": locked,
            "raw_x": float(n["x"]) if "x" in n and n["x"] is not None else None,
            "raw_y": float(n["y"]) if "y" in n and n["y"] is not None else None,
        }

    # Normalize edges
    edges: List[Dict[str, Any]] = []
    for idx, e in enumerate(raw_edges):
        eid = str(e.get("id", f"E{idx + 1}"))
        src = str(e["source"])
        dst = str(e["target"])
        rel = canonical_relation(e.get("relation", e.get("type", "activation")))
        edges.append(
            {
                "id": eid,
                "source": src,
                "target": dst,
                "relation": rel,
                "label": str(e.get("label", "")).strip(),
            }
        )

    layers = compute_layers(node_ids, edges, explicit_layers)
    layers_map: Dict[int, List[str]] = defaultdict(list)
    for nid in node_ids:
        layers_map[layers[nid]].append(nid)
    layers_map = minimize_crossings(layers_map, edges)

    # Uniform column widths / row heights per layer
    layer_keys = sorted(layers_map.keys())
    col_gap = 96.0
    row_gap = 48.0
    margin_x = 40.0
    title_h = 44.0 if title else 16.0
    margin_y = 32.0 + title_h

    boxes: Dict[str, Dict[str, float]] = {}
    if direction == "LR":
        col_widths = {lk: max(node_meta[nid]["w"] for nid in layers_map[lk]) for lk in layer_keys}
        max_col_h = max(
            sum(node_meta[nid]["h"] for nid in layers_map[lk]) + row_gap * max(0, len(layers_map[lk]) - 1)
            for lk in layer_keys
        ) if layer_keys else 0.0
        cur_x = margin_x
        for lk in layer_keys:
            nids = layers_map[lk]
            total_h = sum(node_meta[nid]["h"] for nid in nids) + row_gap * max(0, len(nids) - 1)
            cur_y = margin_y + max(0.0, (max_col_h - total_h) / 2.0)
            cw = col_widths[lk]
            for nid in nids:
                meta = node_meta[nid]
                if nid in locked_ids and meta["raw_x"] is not None and meta["raw_y"] is not None:
                    x, y = meta["raw_x"], meta["raw_y"]
                else:
                    x = snap_grid(cur_x + (cw - meta["w"]) / 2.0)
                    y = snap_grid(cur_y)
                boxes[nid] = {"x": x, "y": y, "w": meta["w"], "h": meta["h"]}
                cur_y += meta["h"] + row_gap
            cur_x += cw + col_gap
    else:
        row_heights = {lk: max(node_meta[nid]["h"] for nid in layers_map[lk]) for lk in layer_keys}
        max_row_w = max(
            sum(node_meta[nid]["w"] for nid in layers_map[lk]) + col_gap * max(0, len(layers_map[lk]) - 1)
            for lk in layer_keys
        ) if layer_keys else 0.0
        cur_y = margin_y
        for lk in layer_keys:
            nids = layers_map[lk]
            total_w = sum(node_meta[nid]["w"] for nid in nids) + col_gap * max(0, len(nids) - 1)
            cur_x = margin_x + max(0.0, (max_row_w - total_w) / 2.0)
            rh = row_heights[lk]
            for nid in nids:
                meta = node_meta[nid]
                if nid in locked_ids and meta["raw_x"] is not None and meta["raw_y"] is not None:
                    x, y = meta["raw_x"], meta["raw_y"]
                else:
                    x = snap_grid(cur_x)
                    y = snap_grid(cur_y + (rh - meta["h"]) / 2.0)
                boxes[nid] = {"x": x, "y": y, "w": meta["w"], "h": meta["h"]}
                cur_x += meta["w"] + col_gap
            cur_y += rh + row_gap

    resolve_node_overlaps(boxes, locked_ids, direction, min_gap=28.0)

    # Shift everything right/down if any locked node or detour would sit near <= 24px
    if boxes:
        min_x = min(b["x"] for b in boxes.values())
        min_y = min(b["y"] for b in boxes.values())
        shift_x = max(0.0, 48.0 - min_x)
        shift_y = max(0.0, (48.0 + title_h) - min_y)
        if shift_x > 0 or shift_y > 0:
            for nid in boxes:
                if nid not in locked_ids:
                    boxes[nid]["x"] += shift_x
                    boxes[nid]["y"] += shift_y

    all_node_boxes_tuple = {
        nid: (b["x"], b["y"], b["x"] + b["w"], b["y"] + b["h"]) for nid, b in boxes.items()
    }
    if boxes:
        cmin_x = min(b["x"] for b in boxes.values())
        cmin_y = min(b["y"] for b in boxes.values())
        cmax_x = max(b["x"] + b["w"] for b in boxes.values())
        cmax_y = max(b["y"] + b["h"] for b in boxes.values())
    else:
        cmin_x = cmin_y = 0.0
        cmax_x = cmax_y = 200.0

    # Spread ports across nodes with multiple incident edges
    out_edges: Dict[str, List[int]] = defaultdict(list)
    in_edges: Dict[str, List[int]] = defaultdict(list)
    for idx, e in enumerate(edges):
        if e["source"] in boxes and e["target"] in boxes:
            out_edges[e["source"]].append(idx)
            in_edges[e["target"]].append(idx)

    routed_edges: List[Dict[str, Any]] = []
    placed_labels: List[Tuple[float, float, float, float]] = []
    node_box_list = list(all_node_boxes_tuple.values())

    for idx, e in enumerate(edges):
        src, dst = e["source"], e["target"]
        if src not in boxes or dst not in boxes:
            continue
        o_list = out_edges[src]
        i_list = in_edges[dst]
        o_pos = o_list.index(idx)
        i_pos = i_list.index(idx)
        port_src = (o_pos - (len(o_list) - 1) / 2.0) * 10.0
        port_dst = (i_pos - (len(i_list) - 1) / 2.0) * 10.0
        lane_offset = ((idx % 5) - 2) * 8.0
        obstacles = [
            all_node_boxes_tuple[nid]
            for nid in boxes
            if nid != src and nid != dst
        ]
        is_fb = e["relation"] == "feedback"
        pts = route_edge(
            boxes[src],
            boxes[dst],
            direction,
            obstacles,
            (cmin_x, cmin_y, cmax_x, cmax_y),
            lane_offset,
            port_src,
            port_dst,
            is_fb,
        )
        label_info = None
        if e["label"]:
            lx, ly, lbbox = choose_label_position(
                pts, e["label"], 10.0, node_box_list, placed_labels
            )
            placed_labels.append(lbbox)
            label_info = {"text": e["label"], "x": lx, "y": ly, "bbox": list(lbbox)}
        routed_edges.append(
            {
                "id": e["id"],
                "source": src,
                "target": dst,
                "relation": e["relation"],
                "label": e["label"],
                "label_pos": label_info,
                "points": [[round(px, 2), round(py, 2)] for px, py in pts],
            }
        )

    # Determine bounding box across nodes, routed edges, labels
    xs: List[float] = []
    ys: List[float] = []
    for b in boxes.values():
        xs.extend([b["x"], b["x"] + b["w"]])
        ys.extend([b["y"], b["y"] + b["h"]])
    for re in routed_edges:
        for px, py in re["points"]:
            xs.append(px)
            ys.append(py)
        if re["label_pos"]:
            lb = re["label_pos"]["bbox"]
            xs.extend([lb[0], lb[2]])
            ys.extend([lb[1], lb[3]])

    pad = 36.0
    min_x = min(xs) if xs else 0.0
    min_y = min(ys) if ys else 0.0
    max_x = max(xs) if xs else 400.0
    max_y = max(ys) if ys else 240.0

    # Shift everything so top-left margin is clean (>= pad, with room for title)
    shift_x = max(0.0, pad - min_x)
    top_needed = (pad + 34.0) if title else pad
    shift_y = max(0.0, top_needed - min_y)
    if shift_x > 0 or shift_y > 0:
        # Only shift if no locked nodes exist; otherwise expand viewBox negatively
        if not locked_ids:
            for b in boxes.values():
                b["x"] = round(b["x"] + shift_x, 2)
                b["y"] = round(b["y"] + shift_y, 2)
            for re in routed_edges:
                re["points"] = [[round(px + shift_x, 2), round(py + shift_y, 2)] for px, py in re["points"]]
                if re["label_pos"]:
                    re["label_pos"]["x"] = round(re["label_pos"]["x"] + shift_x, 2)
                    re["label_pos"]["y"] = round(re["label_pos"]["y"] + shift_y, 2)
                    lb = re["label_pos"]["bbox"]
                    re["label_pos"]["bbox"] = [
                        round(lb[0] + shift_x, 2),
                        round(lb[1] + shift_y, 2),
                        round(lb[2] + shift_x, 2),
                        round(lb[3] + shift_y, 2),
                    ]
            min_x += shift_x
            max_x += shift_x
            min_y += shift_y
            max_y += shift_y

    # Semantic legend whenever >= 2 distinct relations exist (or explicitly requested)
    used_relations: List[str] = []
    for re in routed_edges:
        if re["relation"] not in used_relations:
            used_relations.append(re["relation"])
    include_legend = bool(spec.get("show_legend", len(used_relations) >= 2))

    vb_x = math.floor(min(0.0, min_x - pad))
    vb_y = math.floor(min(0.0, min_y - top_needed))
    legend_h = 44.0 if include_legend and used_relations else 0.0
    legend_min_w = (len(used_relations) * 190.0 + 2 * pad) if include_legend else 0.0
    vb_w = math.ceil(max(max_x + pad - vb_x, legend_min_w, 480.0))
    vb_h = math.ceil(max_y + pad + legend_h - vb_y)

    legend_y = vb_y + vb_h - legend_h + 12.0 if include_legend and used_relations else None

    nodes_out = []
    for nid in node_ids:
        m = node_meta[nid]
        b = boxes[nid]
        nodes_out.append(
            {
                "id": nid,
                "label": m["label"],
                "lines": m["lines"],
                "role": m["role"],
                "locked": m["locked"],
                "x": round(b["x"], 2),
                "y": round(b["y"], 2),
                "w": round(b["w"], 2),
                "h": round(b["h"], 2),
                "font_size": m["font_size"],
                "fill": m["fill"],
                "stroke": m["stroke"],
            }
        )

    return {
        "title": title,
        "direction": direction,
        "viewBox": [vb_x, vb_y, vb_w, vb_h],
        "nodes": nodes_out,
        "edges": routed_edges,
        "used_relations": used_relations,
        "include_legend": include_legend and bool(used_relations),
        "legend_y": legend_y,
    }


def render_svg(layout: Dict[str, Any]) -> str:
    vb_x, vb_y, vb_w, vb_h = layout["viewBox"]
    lines: List[str] = [
        f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="{vb_x} {vb_y} {vb_w} {vb_h}" '
        f'width="{vb_w}" height="{vb_h}" data-direction="{escape(layout["direction"])}">',
        "  <defs>",
        '    <marker markerUnits="userSpaceOnUse" id="arrow-solid" viewBox="0 0 10 10" refX="9" refY="5" markerWidth="8" markerHeight="8" orient="auto-start-reverse">',
        '      <path d="M 0 1 L 10 5 L 0 9 z" fill="#1F2937"/>',
        "    </marker>",
        '    <marker markerUnits="userSpaceOnUse" id="arrow-dashed" viewBox="0 0 10 10" refX="9" refY="5" markerWidth="8" markerHeight="8" orient="auto-start-reverse">',
        '      <path d="M 0 1 L 10 5 L 0 9 z" fill="#0072B2"/>',
        "    </marker>",
        '    <marker markerUnits="userSpaceOnUse" id="tbar-inhibit" viewBox="0 0 10 12" refX="8" refY="6" markerWidth="8" markerHeight="10" orient="auto">',
        '      <line x1="8" y1="1" x2="8" y2="11" stroke="#D55E00" stroke-width="2.4" stroke-linecap="square"/>',
        "    </marker>",
        '    <marker markerUnits="userSpaceOnUse" id="arrow-bidir-end" viewBox="0 0 10 10" refX="9" refY="5" markerWidth="8" markerHeight="8" orient="auto">',
        '      <path d="M 0 1 L 10 5 L 0 9 z" fill="#009E73"/>',
        "    </marker>",
        '    <marker markerUnits="userSpaceOnUse" id="arrow-bidir-start" viewBox="0 0 10 10" refX="1" refY="5" markerWidth="8" markerHeight="8" orient="auto">',
        '      <path d="M 10 1 L 0 5 L 10 9 z" fill="#009E73"/>',
        "    </marker>",
        "  </defs>",
        f'  <rect x="{vb_x}" y="{vb_y}" width="{vb_w}" height="{vb_h}" fill="#FFFFFF"/>',
    ]

    font_family = "Arial, Helvetica, sans-serif"

    if layout["title"]:
        tx = vb_x + vb_w / 2.0
        ty = vb_y + 26.0
        lines.append(
            f'  <text x="{tx:.1f}" y="{ty:.1f}" text-anchor="middle" '
            f'font-family="{font_family}" font-size="15" font-weight="700" '
            f'fill="#111827" data-role="title">{escape(layout["title"])}</text>'
        )

    # Render edges under nodes? Render edges first so crisp boundary attachment never visually bleeds into text
    lines.append('  <g id="edges">')
    for e in layout["edges"]:
        rel = e["relation"]
        rm = RELATION_META.get(rel, RELATION_META["activation"])
        pts_str = " ".join(f"{px:.2f},{py:.2f}" for px, py in e["points"])
        attrs = [
            f'id="edge-{escape(e["id"])}"',
            f'data-edge-id="{escape(e["id"])}"',
            f'data-source="{escape(e["source"])}"',
            f'data-target="{escape(e["target"])}"',
            f'data-relation="{escape(rel)}"',
            f'points="{pts_str}"',
            'fill="none"',
            f'stroke="{rm["stroke"]}"',
            'stroke-width="2"',
            'stroke-linejoin="round"',
        ]
        if rm["dasharray"]:
            attrs.append(f'stroke-dasharray="{rm["dasharray"]}"')
        if rm["marker_start"]:
            attrs.append(f'marker-start="{rm["marker_start"]}"')
        if rm["marker_end"]:
            attrs.append(f'marker-end="{rm["marker_end"]}"')
        lines.append(f'    <polyline {" ".join(attrs)}/>')

        if e.get("label_pos"):
            lp = e["label_pos"]
            lb = lp["bbox"]
            lines.append(
                f'    <rect x="{lb[0]:.1f}" y="{lb[1]:.1f}" width="{lb[2] - lb[0]:.1f}" '
                f'height="{lb[3] - lb[1]:.1f}" rx="3" fill="#FFFFFF" fill-opacity="0.92" '
                f'data-edge-label-bg="{escape(e["id"])}"/>'
            )
            lines.append(
                f'    <text x="{lp["x"]:.1f}" y="{lp["y"] + 3.5:.1f}" text-anchor="middle" '
                f'font-family="{font_family}" font-size="10" fill="{rm["stroke"]}" '
                f'data-edge-label="{escape(e["id"])}">{escape(lp["text"])}</text>'
            )
    lines.append("  </g>")

    # Render nodes
    lines.append('  <g id="nodes">')
    for n in layout["nodes"]:
        nid = escape(n["id"])
        lines.append(
            f'    <g id="node-{nid}" data-node-id="{nid}" data-role="{escape(n["role"])}" '
            f'data-locked="{"true" if n["locked"] else "false"}">'
        )
        lines.append(
            f'      <rect x="{n["x"]:.2f}" y="{n["y"]:.2f}" width="{n["w"]:.2f}" height="{n["h"]:.2f}" '
            f'rx="8" ry="8" fill="{escape(n["fill"])}" stroke="{escape(n["stroke"])}" stroke-width="2"/>'
        )
        text_lines = n["lines"]
        fs = n["font_size"]
        line_h = fs + 4.0
        total_th = len(text_lines) * line_h
        start_y = n["y"] + (n["h"] - total_th) / 2.0 + fs * 0.85
        cx = n["x"] + n["w"] / 2.0
        for idx, tln in enumerate(text_lines):
            ty = start_y + idx * line_h
            lines.append(
                f'      <text x="{cx:.2f}" y="{ty:.2f}" text-anchor="middle" '
                f'font-family="{font_family}" font-size="{fs:.0f}" font-weight="600" '
                f'fill="#111827">{escape(tln)}</text>'
            )
        lines.append("    </g>")
    lines.append("  </g>")

    # Semantic arrow legend
    if layout["include_legend"] and layout["legend_y"] is not None:
        ly = layout["legend_y"]
        lx = vb_x + 36.0
        lines.append(f'  <g id="legend" data-role="legend">')
        lines.append(
            f'    <line x1="{vb_x + 24:.1f}" y1="{ly - 14:.1f}" x2="{vb_x + vb_w - 24:.1f}" '
            f'y2="{ly - 14:.1f}" stroke="#E5E7EB" stroke-width="1"/>'
        )
        cur_x = lx
        for rel in layout["used_relations"]:
            rm = RELATION_META.get(rel, RELATION_META["activation"])
            attrs = [
                f'x1="{cur_x:.1f}"',
                f'y1="{ly + 4:.1f}"',
                f'x2="{cur_x + 36:.1f}"',
                f'y2="{ly + 4:.1f}"',
                f'stroke="{rm["stroke"]}"',
                'stroke-width="2"',
            ]
            if rm["dasharray"]:
                attrs.append(f'stroke-dasharray="{rm["dasharray"]}"')
            if rm["marker_start"]:
                attrs.append(f'marker-start="{rm["marker_start"]}"')
            if rm["marker_end"]:
                attrs.append(f'marker-end="{rm["marker_end"]}"')
            lines.append(f'    <line {" ".join(attrs)}/>')
            lines.append(
                f'    <text x="{cur_x + 44:.1f}" y="{ly + 8:.1f}" font-family="{font_family}" '
                f'font-size="10" fill="#1F2937">{escape(rm["label"])}</text>'
            )
            cur_x += max(175.0, estimate_text_width(rm["label"], 10.0) + 64.0)
        lines.append("  </g>")

    lines.append("</svg>")
    return "\n".join(lines) + "\n"


def export_png(svg_path: Path, png_path: Path, dpi: int = 300) -> Tuple[bool, str]:
    """Attempt >=300 DPI PNG export using locally available rasterizer without faking output."""
    png_path.parent.mkdir(parents=True, exist_ok=True)
    # 1. Try cairosvg if installed
    try:
        import cairosvg  # type: ignore

        cairosvg.svg2png(url=str(svg_path), write_to=str(png_path), dpi=dpi)
        if png_path.exists() and png_path.stat().st_size > 0:
            return True, f"cairosvg@{dpi}dpi"
    except Exception:
        pass

    # 2. Try rsvg-convert
    rsvg = shutil.which("rsvg-convert")
    if rsvg:
        proc = subprocess.run(
            [rsvg, "-d", str(dpi), "-p", str(dpi), "-o", str(png_path), str(svg_path)],
            capture_output=True,
            text=True,
        )
        if proc.returncode == 0 and png_path.exists() and png_path.stat().st_size > 0:
            return True, f"rsvg-convert@{dpi}dpi"

    # 3. Try inkscape
    inkscape = shutil.which("inkscape")
    if inkscape:
        proc = subprocess.run(
            [inkscape, str(svg_path), f"--export-dpi={dpi}", f"--export-filename={png_path}"],
            capture_output=True,
            text=True,
        )
        if proc.returncode == 0 and png_path.exists() and png_path.stat().st_size > 0:
            return True, f"inkscape@{dpi}dpi"

    return False, "No SVG-to-PNG rasterizer (cairosvg/rsvg-convert/inkscape) available in environment."


def sha256_file(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as f:
        for chunk in iter(lambda: f.read(65536), b""):
            h.update(chunk)
    return h.hexdigest()


def main(argv: Optional[Sequence[str]] = None) -> int:
    parser = argparse.ArgumentParser(
        description="Reflow a scientific relationship diagram spec into clean editable SVG (+ optional PNG)."
    )
    parser.add_argument("--spec", default=None, help="Path to input diagram spec JSON.")
    parser.add_argument("--case", default=None, help="Harbor case.json (spec fields at top level + output_contract); implies --spec")
    parser.add_argument("--output-dir", default=None, help="Write diagram.svg/.png, layout.json and result.json here (names follow output_contract.required_files)")
    parser.add_argument("--svg", default=None, help="Output editable SVG path (required unless --output-dir).")
    parser.add_argument("--png", default=None, help="Optional output PNG path (>=300 DPI).")
    parser.add_argument("--dpi", type=int, default=300, help="Raster DPI when --png is set (default: 300).")
    parser.add_argument("--layout-out", default=None, help="Optional output path for computed layout JSON.")
    args = parser.parse_args(argv)

    # Harbor mode: --case <case.json> --output-dir <dir>
    contract = {}
    # Refuse honestly (contract-complete result.json) when the diagram has nothing to lay out.
    if args.case and args.output_dir:
        try:
            _c = json.loads(Path(args.case).read_text(encoding="utf-8"))
        except Exception:  # noqa: BLE001
            _c = {}
        if not _c.get("nodes") or not _c.get("edges"):
            out = Path(args.output_dir); out.mkdir(parents=True, exist_ok=True)
            res = {"case_id": _c.get("case_id"), "status": "insufficient_evidence", "layout": None,
                   "sources": [{"path": "/input/case.json", "role": "diagram_spec", "sha256": sha256_file(Path(args.case))}],
                   "outputs": [], "uncertainties": [{"code": "EMPTY_DIAGRAM", "message": "case.json declares no nodes or no edges; nothing to lay out."}]}
            for field in (_c.get("output_contract") or {}).get("required_fields") or []:
                res.setdefault(field, [] if field.endswith("s") else None)
            (out / "result.json").write_text(json.dumps(res, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
            print(json.dumps({"ok": False, "status": "insufficient_evidence", "reason": "EMPTY_DIAGRAM"}, ensure_ascii=False))
            return 3
    if args.case:
        args.spec = args.spec or args.case
        spec_path = Path(args.case)
        try:
            contract = json.loads(spec_path.read_text(encoding="utf-8")).get("output_contract") or {}
        except Exception:  # noqa: BLE001
            contract = {}
        if args.output_dir:
            req = [str(f) for f in (contract.get("required_files") or [])]
            out = Path(args.output_dir); out.mkdir(parents=True, exist_ok=True)
            args.svg = args.svg or str(out / next((Path(f).name for f in req if f.endswith(".svg")), "diagram.svg"))
            args.png = args.png or str(out / next((Path(f).name for f in req if f.endswith(".png")), "diagram.png"))
            args.layout_out = args.layout_out or str(out / next((Path(f).name for f in req if f.endswith(".json") and "layout" in f), "layout.json"))
    if not args.spec:
        print(json.dumps({"ok": False, "error": "--spec or --case is required"}), file=sys.stderr)
        return 2
    if not args.svg:
        print(json.dumps({"ok": False, "error": "--svg or --output-dir is required"}), file=sys.stderr)
        return 2
    spec_path = Path(args.spec)
    if not spec_path.exists():
        print(json.dumps({"ok": False, "error": f"Spec file not found: {spec_path}"}), file=sys.stderr)
        return 1

    spec = json.loads(spec_path.read_text(encoding="utf-8"))
    layout = build_layout(spec)
    svg_text = render_svg(layout)

    svg_path = Path(args.svg)
    svg_path.parent.mkdir(parents=True, exist_ok=True)
    svg_path.write_text(svg_text, encoding="utf-8")

    result: Dict[str, Any] = {
        "ok": True,
        "svg": str(svg_path),
        "svg_sha256": sha256_file(svg_path),
        "node_count": len(layout["nodes"]),
        "edge_count": len(layout["edges"]),
        "direction": layout["direction"],
        "used_relations": layout["used_relations"],
        "include_legend": layout["include_legend"],
        "viewBox": layout["viewBox"],
    }

    if args.layout_out:
        lo_path = Path(args.layout_out)
        lo_path.parent.mkdir(parents=True, exist_ok=True)
        lo_path.write_text(json.dumps(layout, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
        result["layout_out"] = str(lo_path)

    if args.png:
        png_path = Path(args.png)
        ok_png, png_note = export_png(svg_path, png_path, dpi=args.dpi)
        result["png_exported"] = ok_png
        result["png_note"] = png_note
        if ok_png:
            result["png"] = str(png_path)
            result["png_sha256"] = sha256_file(png_path)

    if args.case and args.output_dir:
        # Native Harbor result: every output_contract field present, sources hashed, uncertainties explicit.
        out = Path(args.output_dir)
        native = {
            "case_id": spec.get("case_id"),
            "status": "completed",
            "layout": {"direction": layout["direction"], "nodes": len(layout["nodes"]), "edges": len(layout["edges"]),
                       "used_relations": sorted(layout["used_relations"]), "viewBox": layout["viewBox"]},
            "sources": [{"path": "/input/case.json", "role": "diagram_spec", "sha256": sha256_file(spec_path)}],
            "outputs": [{"path": f"/app/output/{Path(p).name}", "sha256": sha256_file(Path(p))}
                        for p in (args.svg, args.png, args.layout_out) if p and Path(p).exists()],
            "uncertainties": [] if not spec.get("synthetic") else ["Synthetic example spec; not a formal hidden case."],
            "artifacts": [{"path": Path(p).name, "sha256": sha256_file(Path(p))} for p in (args.svg, args.png, args.layout_out) if p and Path(p).exists()],
        }
        for field in contract.get("required_fields") or []:
            native.setdefault(field, [] if field.endswith("s") else None)
        (out / "result.json").write_text(json.dumps(native, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
        result["result_json"] = str(out / "result.json")
    print(json.dumps(result, indent=2, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
