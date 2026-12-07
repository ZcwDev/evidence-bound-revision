# Diagram Arrows Correction & Layout Reflow (G02)

Reusable scientific-plotting Skill for **correcting relationship-diagram arrow endpoints, causal directions, and semantic styles**, and **reflowing messy diagrams into clean, publication-grade editable SVGs** (plus `>= 300 DPI` PNG exports when a rasterizer is available).

## Package Layout

- `SKILL.md`: Concise execution guide & 3-gate CLI reference.
- `scripts/diagram_reflow.py`: Pure Python 3.9+ stdlib deterministic topological-layering layout engine, obstacle-avoiding orthogonal router, semantic marker & legend renderer, and optional `>= 300 DPI` PNG exporter.
- `scripts/diagram_audit.py`: Pure Python 3.9+ stdlib 3-gate non-blocking auditor (`verify-topology`, `verify-geometry`, `verify-result`).
- `references/scorecard.md`: Pre-delivery G02 publication rubric scorecard.
- `example/README.md`: Clearly synthetic text-only walkthrough.

## Semantic Arrow Conventions

| Scientific Relation | Canonical Key | Visual Encoding | SVG Marker / Stroke |
|---|---|---|---|
| Activation / Forward / Data flow | `activation` | Solid dark-ink shaft + filled triangle | `marker-end="url(#arrow-solid)"` |
| Feedback / Optional / Indirect | `feedback` | Dashed Okabe-Ito blue shaft + triangle | `stroke-dasharray="6,4"`, `marker-end="url(#arrow-dashed)"` |
| Inhibition / Repression / Blocking | `inhibition` | Solid Okabe-Ito vermilion shaft + flat **T-bar** | `marker-end="url(#tbar-inhibit)"` |
| Bidirectional / Equilibrium | `bidirectional` | Solid Okabe-Ito green shaft + dual arrowheads | `marker-start` + `marker-end` |

Whenever `>= 2` distinct relation semantics appear in a diagram, `diagram_reflow.py` automatically renders an explicit **Arrow Semantic Legend** (`<g id="legend">`) at the bottom of the canvas.

## CLI Quick Reference

### 1. Reflow & Render Diagram
```sh
python3 /skills/weekly-skill/scripts/diagram_reflow.py \
  --spec /app/work/diagram_spec.json \
  --svg /app/output/diagram.svg \
  --png /app/output/diagram.png \
  --layout-out /app/work/layout_summary.json
```
- Honors `direction` (`LR` or `TB`), `locked`/`protected` node coordinates, multi-port spreading, and obstacle-free detours.
- If no local rasterizer (`cairosvg`, `rsvg-convert`, `inkscape`) is available when `--png` is passed, `png_exported` is reported as `false` with an explicit diagnostic note—never fabricating a blank PNG.

### 2. Audit Diagram & Result (Non-Blocking by Default)
```sh
# Gate 1: Topology, protected nodes, causal direction & relation parity
python3 /skills/weekly-skill/scripts/diagram_audit.py verify-topology \
  --spec /app/work/diagram_spec.json --svg /app/output/diagram.svg -o /app/work/topology_audit.json

# Gate 2: Geometry, viewBox, overlaps, anchors, obstacle pass-through, legend & PNG QA
python3 /skills/weekly-skill/scripts/diagram_audit.py verify-geometry \
  --svg /app/output/diagram.svg --png /app/output/diagram.png -o /app/work/geometry_audit.json

# Gate 3: Contract-friendly result.json & honesty gate
python3 /skills/weekly-skill/scripts/diagram_audit.py verify-result \
  --result /app/output/result.json --base-dir /app/output -o /app/work/result_audit.json
```
Pass `--strict` in CI/tests to exit `1` whenever `errors` is non-empty.
