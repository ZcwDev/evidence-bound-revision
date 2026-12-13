"""Read a verified guide, then list its edges and a second counting check."""
import argparse
from collections import Counter
from hashlib import sha256
import json
from pathlib import Path

import route_map as routes


def brief(spec, geometry):
    words = {
        "feedback": "dashed line, arrowhead only at the destination",
        "dashed": "dashed line, arrowhead only at the destination",
        "flow": "solid line, arrowhead only at the destination",
        "activation": "solid line, arrowhead only at the destination",
        "bidirectional": "solid line, two arrowheads, one at each node",
        "undirected": "solid line, no arrowhead on either end",
        "inhibition": "solid line, perpendicular T bar only at the destination",
    }
    directions = {
        "LR": "landscape, left to right",
        "RL": "landscape, right to left",
        "TB": "portrait, top to bottom",
        "BT": "portrait, bottom to top",
    }
    names = {row["id"]: row["label"] for row in spec["nodes"]}
    refs = {k: k + " " + json.dumps(t, ensure_ascii=False) for k, t in names.items()}
    intr, outr, neutral = Counter(), Counter(), Counter()

    def side(p, q):
        dx, dy = routes.unit(p, q)
        return {(0, 1): "bottom", (0, -1): "top", (1, 0): "right", (-1, 0): "left"}[dx, dy]

    print("LAYOUT GUIDE. Draw each existing label only, never print internal IDs or these instructions.")
    print("Main direction", directions[spec["direction"]])
    print("Nodes", len(names), "connections", len(spec["edges"]))
    if spec.get("title"):
        print("Title", json.dumps(spec["title"], ensure_ascii=False))
    for n in spec["nodes"]:
        print("Level", n["layer"], refs[n["id"]])
    for edge in spec["edges"]:
        a, b, relation = edge["source"], edge["target"], edge["relation"]
        path = geometry["paths"][edge["id"]]
        start, end = side(*path[:2]), side(path[-1], path[-2])
        if relation == "undirected":
            neutral.update([a, b])
        else:
            outr.update([a])
            intr.update([b])
            if relation == "bidirectional":
                outr.update([b])
                intr.update([a])
        caption = json.dumps(edge["label"], ensure_ascii=False) if edge.get("label") else "(no caption)"
        print(edge["id"], "from", refs[a], start, "to", refs[b], end,
              "|", words[relation], "| caption", caption)
    print("COUNTS FOR REVIEW ONLY. For each double-headed link count both directions.")
    for k in names:
        print(k, "incoming", intr[k], "outgoing", outr[k], "undirected ends", neutral[k])
    if geometry["crossings"]:
        print("Review", len(geometry["crossings"]), "crossing(s). Do not introduce a junction.")


def main():
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("order", type=Path)
    ap.add_argument("layout", type=Path)
    args = ap.parse_args()
    spec = routes.read(args.order)
    geometry = routes.plan(spec)
    svg = (args.layout / "diagram.svg").read_bytes()
    routes.check(spec, geometry, svg)
    data = routes.read(args.layout / "drawing_check.json")
    routes.need(data["input_sha256"] == sha256(args.order.read_bytes()).hexdigest(), "Order changed")
    for key in ("diagram.svg", "layout.json", "diagram.png"):
        if key not in data["files"]:
            routes.need(key == "diagram.png" and not (args.layout / key).exists(), "Unexpected guide entry")
            continue
        content = (args.layout / key).read_bytes()
        routes.need(data["files"][key] == sha256(content).hexdigest(), "Changed " + key)
        if key == "layout.json":
            routes.need(content == routes.encode(geometry), "Changed geometry")
    brief(spec, geometry)


if __name__ == "__main__":
    main()
