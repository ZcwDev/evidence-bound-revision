# Synthetic Walkthrough (Text-Only, G02)

> **Synthetic Example Notice**: This walkthrough uses a small synthetic 4-node signaling pathway purely to illustrate the CLI workflow. No `.svg` or `.png` artifacts are stored inside `submission/`.

## 1. Synthetic Input Specification (`/app/work/diagram_spec.json`)

```json
{
  "title": "Synthetic MAPK Feedback Module",
  "direction": "LR",
  "nodes": [
    {"id": "Ligand", "label": "Growth Factor", "role": "input"},
    {"id": "RTK", "label": "Receptor Kinase", "role": "process"},
    {"id": "MAPK", "label": "MAPK Cascade", "role": "process"},
    {"id": "DUSP", "label": "DUSP Phosphatase", "role": "inhibitor"}
  ],
  "edges": [
    {"id": "E1", "source": "Ligand", "target": "RTK", "relation": "activation", "label": "bind"},
    {"id": "E2", "source": "RTK", "target": "MAPK", "relation": "activation", "label": "phosphorylate"},
    {"id": "E3", "source": "MAPK", "target": "DUSP", "relation": "feedback", "label": "induce"},
    {"id": "E4", "source": "DUSP", "target": "MAPK", "relation": "inhibition", "label": "dephosphorylate"}
  ]
}
```

## 2. Deterministic Reflow & Editable SVG Generation

```sh
python3 /skills/weekly-skill/scripts/diagram_reflow.py \
  --spec /app/work/diagram_spec.json \
  --svg /app/output/pathway.svg \
  --layout-out /app/work/layout_summary.json
```

Expected behavior:
- Places `Ligand -> RTK -> MAPK -> DUSP` cleanly left-to-right on an `8 px` grid.
- Renders `E1`/`E2` as solid arrows, `E3` as a dashed feedback arrow, and `E4` as a vermilion **T-bar** inhibition edge routed cleanly below the nodes without crossing any node box.
- Automatically appends an **Arrow Semantic Legend** (`<g id="legend">`) covering all three relations.

## 3. 3-Gate Non-Blocking Verification

```sh
python3 /skills/weekly-skill/scripts/diagram_audit.py verify-topology \
  --spec /app/work/diagram_spec.json --svg /app/output/pathway.svg -o /app/work/topology_audit.json

python3 /skills/weekly-skill/scripts/diagram_audit.py verify-geometry \
  --svg /app/output/pathway.svg -o /app/work/geometry_audit.json

python3 /skills/weekly-skill/scripts/diagram_audit.py verify-result \
  --result /app/output/result.json --base-dir /app/output -o /app/work/result_audit.json
```
