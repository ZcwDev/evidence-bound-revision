"""Build a new, editable relationship figure from an approved directed graph.

Coordinates use a 16 px lattice. Sources and targets use distinct boundary ports.
Every edge is independently routed; no traversed grid link may be reused.
"""

import argparse
from collections import defaultdict, Counter
from hashlib import sha256
import heapq
import itertools
import json
import math
import re
import shutil
import subprocess
from pathlib import Path
import xml.etree.ElementTree as ET

SVG = "http://www.w3.org/2000/svg"
ET.register_namespace("", SVG)
STEP = 16
# Kind, stroke, dash, source symbol, end symbol
STYLE = {
    "flow": ("#1C4C60", "", None, "arrow"),
    "activation": ("#1C4C60", "", None, "arrow"),
    "feedback": ("#825529", "7 5", None, "arrow"),
    "bidirectional": ("#007977", "", "arrow", "arrow"),
    "undirected": ("#4F6174", "", None, None),
    "inhibition": ("#AB392A", "", None, "bar"),
    "dashed": ("#56687A", "5 5", None, "arrow"),
}
DIR = ((1, 0), (0, 1), (-1, 0), (0, -1))


def need(ok, msg):
    if not ok:
        raise ValueError(msg)


def unique(pairs):
    d = dict(pairs)
    need(len(d) == len(pairs), "Duplicate JSON field")
    return d


def read(p):
    return json.loads(p.read_text(encoding="utf-8-sig"), object_pairs_hook=unique)


def encode(x):
    return (
        json.dumps(x, ensure_ascii=False, indent=2, allow_nan=False) + "\n"
    ).encode()


def name(x):
    need(
        type(x) is str and re.fullmatch("[A-Za-z0-9_.:-]{1,80}", x),
        "Use short distinct node or edge IDs",
    )
    return x


def clean(s):
    need(
        type(s) is str and s and s == s.strip() and all(c.isprintable() for c in s),
        "Use one printable line per label",
    )
    return s


def paint(s):
    need(
        type(s) is str and re.fullmatch("#[a-fA-F0-9]{6}", s),
        "Use six-digit literal color values",
    )
    return s


def width(s, size):
    return math.ceil(
        sum(
            1.05 if ord(c) > 127 or c in "WM@%" else 0.42 if c in "ilI. " else 0.76
            for c in s
        )
        * size
    )


def xyn(p, u, k=1):
    return (p[0] + u[0] * k, p[1] + u[1] * k)


def unit(p, q):
    dx, dy = q[0] - p[0], q[1] - p[1]
    need((dx == 0) != (dy == 0), "Each segment must be nonzero and orthogonal")
    return (
        int(math.copysign(1, dx)) if dx else 0,
        int(math.copysign(1, dy)) if dy else 0,
    )


def length(p, q):
    return abs(p[0] - q[0]) + abs(p[1] - q[1])


def walk(p, q):
    d = unit(p, q)
    return [xyn(p, d, i) for i in range(length(p, q) + 1)]


def line(points):
    return (
        [points[0]]
        + [
            b
            for a, b, c in zip(points, points[1:], points[2:])
            if unit(a, b) != unit(b, c)
        ]
        + [points[-1]]
    )


def nodes(spec):
    need(
        set(spec) <= set("direction title nodes edges font".split()),
        "Unknown graph property",
    )
    direction = spec["direction"]
    need(direction in ("TB", "LR", "BT", "RL"), "Specify TB, BT, LR or RL")
    if spec.get("title"):
        clean(spec["title"])
    need(
        re.fullmatch(r"[a-zA-Z0-9][a-zA-Z0-9 -]{0,43}", spec.get("font", "Arial")),
        "Use an installed font family",
    )
    data = spec["nodes"]
    arrows = spec["edges"]
    need(
        isinstance(data, list)
        and 1 <= len(data) <= 36
        and isinstance(arrows, list)
        and len(arrows) <= 60,
        "Graph size unsupported",
    )
    need(len({name(n["id"]) for n in data}) == len(data), "Duplicate node ID")
    need(len({name(e["id"]) for e in arrows}) == len(arrows), "Duplicate edge ID")
    names = {n["id"] for n in data}
    levels = defaultdict(list)
    deg = Counter()
    for edge in arrows:
        need(
            set(edge) <= {"id", "source", "target", "relation", "label", "stroke"},
            "Unknown edge property",
        )
        a, b = edge["source"], edge["target"]
        need(a in names and b in names, "Missing endpoint for " + edge["id"])
        need(edge["relation"] in STYLE, "Unrecognized relationship for " + edge["id"])
        if edge.get("label", ""):
            clean(edge["label"])
        if "stroke" in edge:
            paint(edge["stroke"])
        deg.update([a, b])
    sizes = {}
    wd = 0
    ht = 0
    for n in data:
        need(
            set(n)
            <= {"id", "label", "layer", "fill", "stroke", "text", "fixed", "lines"},
            "Unsupported node property",
        )
        clean(n["label"])
        for key in ["fill", "stroke", "text"]:
            if key in n:
                paint(n[key])
        lines = n.get("lines", [n["label"]])
        need(
            type(lines) is list
            and 1 <= len(lines) <= 5
            and (
                " ".join(map(clean, lines)) == n["label"]
                or "".join(lines) == n["label"]
            ),
            "Wrapped lines must preserve the label",
        )
        w = max(5, math.ceil((max(width(t, 16) for t in lines) + 40) / (STEP * 2)))
        h = max(2, math.ceil((len(lines) * 23 + 30) / (STEP * 2)))
        sizes[n["id"]] = (w, h)
        wd = max(wd, w)
        ht = max(ht, h)
        need(
            type(n["layer"]) is int and 0 <= n["layer"] <= 99,
            "Use an integer layer for each node",
        )
        levels[n["layer"]].append(n)
    vertical = direction in ("TB", "BT")
    gap = max(
        8,
        math.ceil(max([width(x.get("label", ""), 14) for x in arrows] + [0]) / STEP)
        + 5,
    )
    maxrow = max(map(len, levels.values()))
    boxes = {}
    for i, lay in enumerate(sorted(levels, reverse=direction in ("RL", "BT"))):
        for j, n in enumerate(levels[lay]):
            lane = j + (maxrow - len(levels[lay])) * 0.5
            x = round(lane * (2 * wd + 6)) if vertical else i * (2 * wd + gap)
            y = i * (2 * ht + 8) if vertical else round(lane * (2 * ht + 6))
            w, h = sizes[n["id"]]
            left, top = x + wd - w, y + ht - h
            if "fixed" in n:
                f = n["fixed"]
                need(
                    len(f) == 4 and all(type(v) is int and v % STEP == 0 for v in f),
                    "Fixed rectangle must be on the grid",
                )
                left, top, W, H = (v // STEP for v in f)
                need(
                    2 * w <= W <= 76 and 2 * h <= H <= 30,
                    "Locked rectangle cannot fit its label",
                )
                rect = (left, top, left + W, top + H)
            else:
                rect = (left, top, left + 2 * w, top + 2 * h)
            need(
                -360 <= rect[0] < rect[2] <= 640 and -360 <= rect[1] < rect[3] <= 640,
                "Choose a smaller diagram",
            )
            boxes[n["id"]] = rect
    for a, b in itertools.combinations(boxes.values(), 2):
        need(not touches(a, b, 2), "Rectangles overlap or leave no room for connectors")
    return boxes


def touches(a, b, d=0):
    return not (
        a[0] > b[2] + d or b[0] > a[2] + d or a[1] > b[3] + d or b[1] > a[3] + d
    )


def boundary(box):
    x, y, r, b = box
    for level in (0, 1):
        # The center first. Keep at least one grid interval from each corner.
        low, high = (y, b) if level == 0 else (x, r)
        for pos in sorted(
            range(low + 1, high), key=lambda v: abs(v - (low + high) / 2)
        ):
            deviation = abs(2 * pos - low - high)
            if level == 0:
                yield (r, pos), (1, 0), deviation
                yield (x, pos), (-1, 0), deviation
            else:
                yield (pos, b), (0, 1), deviation
                yield (pos, y), (0, -1), deviation


def route(boxes, edge, used, occupied, port_taken, bounds):
    start = boxes[edge["source"]]
    end = boxes[edge["target"]]
    x0, y0, x1, y1 = bounds
    ban = {
        (x, y)
        for a, b, c, d in boxes.values()
        for x in range(a, c + 1)
        for y in range(b, d + 1)
    }
    delta = [end[i] + end[i + 2] - start[i] - start[i + 2] for i in range(2)]

    def exits(rect, sgn):
        valid = {}
        for pt, u, off in boundary(rect):
            ext = xyn(pt, u)
            if pt in port_taken or ext in ban or ext in occupied:
                continue
            toward = (delta[0] * u[0] + delta[1] * u[1]) * sgn
            cost = off * 2 + (0 if toward > 0 else 16 if toward == 0 else 40)
            valid[ext] = (pt, u, cost)
        return valid

    out = exits(start, 1)
    incoming = exits(end, -1)
    need(out and incoming, "All ports occupied for " + edge["id"])
    if start == end:
        distances = {
            (1, 0): x1 - start[2],
            (-1, 0): start[0] - x0,
            (0, 1): y1 - start[3],
            (0, -1): start[1] - y0,
        }
        for side in sorted(distances, key=distances.get):
            possible = [k for k, (p, dr, c) in out.items() if dr == side]
            if len(possible) < 2:
                continue
            a, b = sorted(possible)[0], sorted(possible)[-1]
            for length_pad in [3, 5, 7, 9]:
                u = xyn(a, side, length_pad)
                v = xyn(b, side, length_pad)
                seq = walk(out[a][0], u) + walk(u, v)[1:] + walk(v, out[b][0])[1:]
                if not any(p in ban or p in occupied for p in seq[1:-1]):
                    return seq
        raise ValueError("No room for the requested self-loop")
    # Each queue item has grid position and travel direction. Changing direction costs
    # more than a few extra pixels. Only orthogonal crossings of straight spans are eligible.
    queue = []
    prev = {}
    costs = {}
    found = None

    def push(pos, dr, g, parent):
        key = (pos, dr)
        if g >= costs.get(key, 10**10):
            return
        heuristic = 10 * (
            max(0, end[0] - pos[0], pos[0] - end[2])
            + max(0, end[1] - pos[1], pos[1] - end[3])
        )
        prev[key] = parent
        costs[key] = g
        heapq.heappush(queue, (g + heuristic, g, pos, dr))

    for pos, (pt, dr, g) in out.items():
        push(pos, dr, g, None)
    while queue:
        f, g, pos, dr = heapq.heappop(queue)
        key = (pos, dr)
        if costs[key] != g:
            continue
        if found and f > found[0] + 10:
            break
        if pos in incoming:
            anchor, u, extra = incoming[pos]
            final = (-u[0], -u[1])
            if dr == final:
                if not found or g + extra < found[0]:
                    found = (g + extra, key, anchor)
        for v in DIR:
            if v[0] == -dr[0] and v[1] == -dr[1]:
                continue
            if pos in occupied and v != dr:
                continue
            if prev[key] is None and v != dr:
                continue
            nxt = xyn(pos, v)
            if nxt in ban or not (x0 <= nxt[0] <= x1 and y0 <= nxt[1] <= y1):
                continue
            if frozenset([pos, nxt]) in used:
                continue
            penalty = 0
            if nxt in occupied:
                before = occupied[nxt]
                if not before or v[0] * before[0] + v[1] * before[1] != 0:
                    continue
                penalty = 280
            push(nxt, v, g + 10 + penalty + (37 if v != dr else 0), key)
    need(found is not None, "No unambiguous route for " + edge["id"])
    _, key, anchor = found
    seq = [anchor]
    while key:
        seq.append(key[0])
        key = prev[key]
    seq.append(out[seq[-1]][0])
    seq.reverse()
    need(len(seq) == len(set(seq)), "Self-crossing route")
    return seq


def chains(spec, rectangles, order):
    used = set()
    occupied = {}
    ports = set()
    paths = {}
    cross = []
    x, y, r, b = zip(*rectangles.values())
    limits = (min(x) - 12, min(y) - 12, max(r) + 12, max(b) + 12)
    for e in order:
        seq = route(rectangles, e, used, occupied, ports, limits)
        for a, c in zip(seq, seq[1:]):
            link = frozenset([a, c])
            need(link not in used, "Overlapping links")
            used.add(link)
        ports.update((seq[0], seq[-1]))
        for i, p in enumerate(seq):
            if p in occupied:
                cross.append(p)
                occupied[p] = None
            elif 2 <= i < len(seq) - 2 and unit(seq[i - 1], p) == unit(p, seq[i + 1]):
                occupied[p] = unit(seq[i - 1], p)
            else:
                occupied[p] = None
        paths[e["id"]] = line(seq)
    return paths, cross


def badges(spec, boxes, paths):
    occupied = [tuple(x * STEP for x in box) for box in boxes.values()]
    obstacles = []
    for pts in paths.values():
        for p, q in zip(pts, pts[1:]):
            obstacles.append(
                (
                    min(p[0], q[0]) * STEP,
                    min(p[1], q[1]) * STEP,
                    max(p[0], q[0]) * STEP,
                    max(p[1], q[1]) * STEP,
                )
            )
    flags = {}
    blocked = []
    for e in sorted(spec["edges"], key=lambda k: -len(k.get("label", ""))):
        text = e.get("label")
        if not text:
            continue
        w = width(text, 14) + 16
        h = 26
        pts = paths[e["id"]]
        choices = []
        for j, (a, b) in enumerate(zip(pts, pts[1:])):
            x, y = a
            u, v = b
            for r in (0.5, 0.35, 0.65, 0.2, 0.8):
                cx = round((x * (1 - r) + u * r) * STEP)
                cy = round((y * (1 - r) + v * r) * STEP)
                for k in (-1, 1):
                    dx = 0 if y == v else k * (w // 2 + 10)
                    dy = 0 if x == u else k * (h // 2 + 9)
                    left = cx + dx - w // 2
                    top = cy + dy - h // 2
                    box = (left, top, left + w, top + h)
                    if any(touches(box, thing, 6) for thing in occupied + obstacles):
                        continue
                    # Prefer the middle of a long horizontal stretch and close to the edge.
                    cost = (
                        (0 if y == v else 1)
                        + abs(r - 0.5) * 2
                        - 0.025 * length(a, b)
                        + 0.01 * j
                    )
                    choices.append((cost, box))
        if choices:
            box = min(choices)[1]
            flags[e["id"]] = box
            occupied.append(box)
        else:
            blocked.append(e["id"])
    return flags, blocked


def plan(spec):
    boxes = nodes(spec)
    edges = spec["edges"]
    heuristics = [
        edges,
        sorted(
            edges,
            key=lambda e: (
                e["relation"] == "feedback",
                e["source"] != e["target"],
                abs(boxes[e["source"]][0] - boxes[e["target"]][0])
                + abs(boxes[e["source"]][1] - boxes[e["target"]][1]),
            ),
        ),
        sorted(edges, key=lambda e: (not e.get("label"), e["relation"] != "feedback")),
        list(reversed(edges)),
    ]
    best = None
    problem = ""
    for order in heuristics:
        try:
            paths, crossings = chains(spec, boxes, order)
            labels, blocked = badges(spec, boxes, paths)
        except ValueError as err:
            problem = str(err)
            continue
        if blocked:
            problem = "No unoccluded caption location for " + str(blocked)
            continue
        cost = (len(crossings), sum(len(x) for x in paths.values()))
        if best is None or cost < best[0]:
            best = (cost, paths, crossings, labels)
        if not crossings:
            break
    need(best is not None, problem)
    _, paths, crossings, labels = best
    art = [tuple(v * STEP for v in rect) for rect in boxes.values()] + list(
        labels.values()
    )
    for pts in paths.values():
        for x, y in pts:
            art.append((x * STEP, y * STEP, x * STEP, y * STEP))
    x, y, r, b = zip(*art)
    left = min(x) - 36
    top = min(y) - (86 if spec.get("title") else 36)
    w = max(r) - left + 36
    h = max(b) - top + 36
    wanted = max(w, width(spec.get("title", ""), 22) + 78)
    if spec["direction"] in ["LR", "RL"]:
        wanted = max(wanted, math.ceil(h * 1.18))
    if spec["direction"] in ["TB", "BT"]:
        target = max(h, math.ceil(wanted * 1.1))
        top -= (target - h) // 2
        h = target
    left -= (wanted - w) // 2
    w = wanted
    need(w * h <= 12_000_000 and max(w, h) <= 7200, "Layout exceeds supported size")
    return dict(
        viewBox=[left, top, w, h],
        boxes=boxes,
        paths=paths,
        captions=labels,
        crossings=crossings,
        step=STEP,
    )


def add(parent, tag, **attrs):
    return ET.SubElement(
        parent,
        "{" + SVG + "}" + tag,
        {k.replace("_", "-"): str(v) for k, v in attrs.items()},
    )


def document(spec, g):
    x, y, w, h = g["viewBox"]
    if "font" in spec:
        font = spec["font"]
    else:
        texts = [spec.get("title", "")]
        texts.extend(n["label"] for n in spec["nodes"])
        texts.extend(e.get("label", "") for e in spec["edges"])
        has_cjk = any(ord(c) > 127 for s in texts for c in s)
        font = (
            "Noto Sans CJK SC, Noto Sans SC, PingFang SC, Microsoft YaHei, DejaVu Sans, Arial, sans-serif"
            if has_cjk
            else "Arial"
        )
    root = ET.Element(
        "{" + SVG + "}svg",
        dict(width=str(w), height=str(h), viewBox=" ".join(map(str, g["viewBox"]))),
    )
    defs = add(root, "defs")
    add(root, "rect", x=x, y=y, width=w, height=h, fill="#FFFFFF")
    if spec.get("title"):
        title = add(
            root,
            "text",
            x=x + w / 2,
            y=y + 40,
            font_size=22,
            font_family=font,
            font_weight="bold",
            text_anchor="middle",
            fill="#153548",
            data_kind="title",
        )
        title.text = spec["title"]
    # Nodes and text stay editable. Arrow tips are exactly at the destination boundary.
    for n in spec["nodes"]:
        key = n["id"]
        a, b, c, d = [STEP * z for z in g["boxes"][key]]
        node = add(root, "g", data_node_id=key, id="node-" + key)
        add(
            node,
            "rect",
            x=a,
            y=b,
            width=c - a,
            height=d - b,
            rx=8,
            stroke_width=2,
            stroke=n.get("stroke", "#326278"),
            fill=n.get("fill", "#EFF6F8"),
        )
        parts = n.get("lines", [n["label"]])
        for i, s in enumerate(parts):
            t = add(
                node,
                "text",
                x=(a + c) / 2,
                y=(b + d) / 2 + 5.5 + (i - (len(parts) - 1) / 2) * 23,
                text_anchor="middle",
                font_family=font,
                font_size=16,
                fill=n.get("text", "#142D40"),
            )
            t.text = s
    for i, e in enumerate(spec["edges"]):
        key = e["id"]
        kind = e["relation"]
        ink, dash, start, end = STYLE[kind]
        ink = e.get("stroke", ink)
        pts = [(px * STEP, py * STEP) for px, py in g["paths"][key]]
        path = add(
            root,
            "polyline",
            id="edge-" + key,
            data_edge_id=key,
            data_source=e["source"],
            data_target=e["target"],
            data_relation=kind,
            points=" ".join(str(a) + "," + str(b) for a, b in pts),
            stroke=ink,
            stroke_width=2.3,
            fill="none",
            stroke_linejoin="round",
        )
        if dash:
            path.set("stroke-dasharray", dash)
        for boundary_name, shape in [("start", start), ("end", end)]:
            if not shape:
                continue
            mid = "endpoint-" + str(i) + "-" + boundary_name
            symbol = add(
                defs,
                "marker",
                id=mid,
                markerWidth=16,
                markerHeight=16,
                markerUnits="userSpaceOnUse",
                viewBox="0 0 16 16",
                refY=8,
                refX=1 if boundary_name == "start" else 15,
                orient="auto",
            )
            if shape == "bar":
                add(
                    symbol,
                    "path",
                    d="M 13 1 V 15",
                    fill="none",
                    stroke=ink,
                    stroke_width=3,
                )
            else:
                contour = (
                    "M 15 2 L 1 8 L 15 14 L 12 8 Z"
                    if boundary_name == "start"
                    else "M 1 2 L 15 8 L 1 14 L 4 8 Z"
                )
                add(symbol, "path", d=contour, fill=ink)
            path.set("marker-" + boundary_name, "url(#" + mid + ")")
        if e.get("label"):
            a, b, c, d = g["captions"][key]
            t = add(
                root,
                "text",
                x=(a + c) / 2,
                y=(b + d) / 2 + 5,
                text_anchor="middle",
                font_family=font,
                font_size=14,
                fill=ink,
                data_edge_label=key,
            )
            t.text = e["label"]
    return ET.tostring(root, encoding="utf-8")


def check(spec, geometry, svg):
    root = ET.fromstring(svg)
    actual_nodes = {g.get("data-node-id"): g for g in root.findall("{*}g")}
    expected = {n["id"]: n for n in spec["nodes"]}
    need(
        actual_nodes.keys() == expected.keys()
        and len(actual_nodes) == len(root.findall("{*}g")),
        "Unexpected nodes",
    )
    blocks = {}
    for k, n in expected.items():
        g = actual_nodes[k]
        box = g.find("{*}rect")
        a, b, w, h = [int(box.get(key)) for key in ["x", "y", "width", "height"]]
        blocks[k] = [a, b, a + w, b + h]
        expected_rect = [z * STEP for z in geometry["boxes"][k]]
        need(
            blocks[k] == expected_rect and n.get("fixed", [a, b, w, h]) == [a, b, w, h],
            "Node moved unexpectedly",
        )
        need(
            [x.text for x in g.findall("{*}text")] == n.get("lines", [n["label"]]),
            "Changed node label",
        )
    expected_edges = {e["id"]: e for e in spec["edges"]}
    links = root.findall("{*}polyline")
    need(
        len(links) == len(expected_edges)
        and {e.get("data-edge-id") for e in links} == set(expected_edges),
        "Unexpected edge list",
    )
    captions = {
        t.get("data-edge-label"): t.text
        for t in root.findall("{*}text")
        if t.get("data-edge-label")
    }
    need(
        captions
        == {k: e["label"] for k, e in expected_edges.items() if e.get("label")},
        "Changed caption",
    )
    touched = set()
    for p in links:
        key = p.get("data-edge-id")
        e = expected_edges[key]
        kind = e["relation"]
        need(
            [p.get("data-" + x) for x in ["source", "target", "relation"]]
            == [e[x] for x in ["source", "target", "relation"]],
            "Metadata change",
        )
        coords = [tuple(map(int, pt.split(","))) for pt in p.get("points").split()]
        need(len(coords) >= 2 and coords[0] != coords[-1], "Empty edge")
        for a, b in zip(coords, coords[1:]):
            unit(a, b)
            need(length(a, b) >= STEP, "Short or invisible edge")
            segment = (
                min(a[0], b[0]),
                min(a[1], b[1]),
                max(a[0], b[0]),
                max(a[1], b[1]),
            )
            for r, s, t, u in blocks.values():
                need(
                    not touches(segment, (r + 1, s + 1, t - 1, u - 1)),
                    "Link passes through a node",
                )
            for box in geometry["captions"].values():
                need(not touches(segment, box, 5), "Text intersects a line")
        for i, j, field in [(0, 1, "source"), (-1, -2, "target")]:
            pt = coords[i]
            x, y = pt
            a, b, c, d = blocks[e[field]]
            need(
                (x in (a, c) and b < y < d) or (y in (b, d) and a < x < c),
                "Displaced endpoint",
            )
            unit_step = unit(pt, coords[j])
            nx, ny = xyn(pt, unit_step)
            need(
                nx < a or nx > c or ny < b or ny > d,
                "Endpoint tangent to or inside node",
            )
            need(pt not in touched, "Shared terminal port")
            touched.add(pt)
        for side, symbol in zip(("start", "end"), STYLE[kind][2:]):
            ref = p.get("marker-" + side)
            need(bool(ref) == bool(symbol), "Arrow count mismatch")
            if symbol:
                pattern = re.fullmatch(r"url\(#(endpoint-[0-9]+-(?:start|end))\)", ref)
                need(
                    pattern
                    and root.find(".//{*}marker[@id='" + pattern[1] + "']") is not None,
                    "Missing endpoint symbol",
                )
    # Independently read actual coordinates first. Include styles, markers and all text in byte check.
    need(svg == document(spec, geometry), "Changed artwork, marker, direction or style")
    return {
        "nodes": len(actual_nodes),
        "relations": len(links),
        "ports": len(touched),
        "crossings": len(geometry["crossings"]),
        "arrow_ends": sum(
            1 for e in links for b in ["start", "end"] if e.get("marker-" + b)
        ),
    }


def png(data):
    if shutil.which("rsvg-convert"):
        return subprocess.run(
            ["rsvg-convert", "-f", "png"],
            input=data,
            capture_output=True,
            timeout=30,
            check=True,
        ).stdout
    import cairosvg

    return cairosvg.svg2png(bytestring=data)


def operate(order, dest, preview, verify):
    spec = read(order)
    g = plan(spec)
    image = dest / "diagram.svg"
    svg = image.read_bytes() if verify else document(spec, g)
    report = check(spec, g, svg)
    data = {"diagram.svg": svg, "layout.json": encode(g)}
    if preview:
        data["diagram.png"] = png(svg)
    report.update(
        input_sha256=sha256(order.read_bytes()).hexdigest(),
        files={k: sha256(v).hexdigest() for k, v in data.items()},
    )
    data["drawing_check.json"] = encode(report)
    if verify:
        need(
            all((dest / k).read_bytes() == v for k, v in data.items()),
            "Export or layout differs from the approved graph",
        )
    else:
        need(not dest.exists() and not dest.is_symlink(), "Use a fresh destination")
        dest.mkdir(parents=True)
        for k, v in data.items():
            with (dest / k).open("xb") as f:
                f.write(v)
    print(json.dumps(report))


if __name__ == "__main__":
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("order", type=Path)
    ap.add_argument("destination", type=Path)
    ap.add_argument("--png", action="store_true")
    ap.add_argument("--verify", action="store_true")
    args = ap.parse_args()
    operate(args.order, args.destination, args.png, args.verify)
