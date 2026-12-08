---
name: diagram-arrows-layout-reflow
description: Correct scientific relationship diagram arrow endpoints, directions, and semantic styles (solid activation, dashed feedback, T-bar inhibition, bidirectional equilibrium), reflow nodes into a clean obstacle-free left-to-right or top-to-bottom grid while honoring protected/locked nodes, and deliver editable SVG + >=300 DPI PNG artifacts.
---

# Diagram Arrows Correction & Layout Reflow (G02)

## START HERE — run the generator, then audit

```sh
python3 /skills/weekly-skill/scripts/diagram_reflow.py --case /input/case.json --output-dir /app/output
```

Reflows the declared diagram into an editable SVG + PNG + layout.json and writes a contract-complete result.json (names follow `output_contract.required_files`). Then run the three gates with `--strict`. Public example: `skills/example_run.sh`.


Operate directly on `/input/case.json`, `task.md`, `environment/resources.yaml`, and all diagram specs or source SVGs under `/input`. Work in `/app/work`, deliver verified editable `.svg` (plus `>= 300 DPI` `.png` when a rasterizer is available) and `/app/output/result.json`. Never mutate `/input`, never drop or reverse scientific pathways, and never deliver prose suggestions in place of rendered diagram artifacts.

## Core Diagram Reflow & Arrow-Correction Workflow

1. **Contract & Topology Inventory.** Read `case_id`, `output_contract`, and all input diagram files (JSON/YAML/Mermaid/DOT/SVG) under `/input`. Honor the native `output_contract` schema verbatim. Extract every scientific node, edge `(source -> target)`, relation semantic, edge label, group/container, and any `protected`/`locked` node coordinates. Never drop entities, invent spurious pathways, or reverse causal direction.
2. **Consistent Primary Flow & Topological Layering.** Establish a single primary flow axis—left-to-right (`LR`) for pathways/pipelines or top-to-bottom (`TB`) for hierarchies—via topological layering and barycenter crossing minimization. Preserve `locked`/`protected` node coordinates verbatim while snapping reflowed nodes to an `8 px` uniform grid with consistent tier widths/heights, `>= 28 px` inter-node gaps, and `>= 36 px` balanced canvas margins.
3. **Semantic Arrow Encoding & Explicit Legend.** Visually distinguish every scientific relation type—never reuse identical arrows for opposite semantics:
   - **Activation / Forward flow**: solid stroke, filled triangle arrowhead (`marker-end="url(#arrow-solid)"`).
   - **Feedback / Optional / Indirect**: dashed stroke (`stroke-dasharray="6,4"`), distinct arrowhead.
   - **Inhibition / Repression / Blocking**: flat perpendicular **T-bar** cap (`marker-end="url(#tbar-inhibit)"`), never a pointed arrowhead.
   - **Bidirectional / Equilibrium**: dual arrowheads (`marker-start` + `marker-end`) or antiparallel paired arrows.
   - Whenever `>= 2` arrow semantics appear, render an explicit **Arrow Semantic Legend** (`<g id="legend">`) inside the canvas.
4. **Exact Boundary Anchor Attachment.** Snap every arrow start and end coordinate strictly to the outer perimeter (N/S/E/W port or ray-box intersection) of its source and target nodes (`<= 4.5 px` snap tolerance). Spread multi-incident ports along the node edge so parallel arrows never stack; eliminate floating/disconnected tips and deeply penetrating arrowheads (`> 6 px` inside node boxes).
5. **Obstacle-Free Orthogonal Routing & Label Clearance.** Route edges orthogonally (or with smooth detours) along dedicated inter-layer gutter channels so **zero** arrow segments pass through any non-endpoint node box (including protected nodes). Place edge labels offset from the arrow shaft with an opaque halo, strictly clear of all node boxes and sibling labels; minimize edge-edge crossings.
6. **Colorblind-Safe Editable Vector & Raster Export.** Render via `/skills/weekly-skill/scripts/diagram_reflow.py` using the **Okabe-Ito** palette (`#0072B2`, `#E69F00`, `#009E73`, `#D55E00`, `#CC79A7`, `#56B4E9`):
   - **Editable `.svg`**: explicit `viewBox` with zero canvas clipping, true `<text>` nodes (`>= 10 pt`, single sans-serif family), semantic `data-node-id` / `data-edge-id` / `data-relation` attributes.
   - **`>= 300 DPI` `.png`**: export via `cairosvg`/`rsvg-convert`/`inkscape` when available; if raster tools are absent and PNG is requested, report `status: "partial"` honestly with the missing tool in `uncertainties`—never fabricate a blank PNG.
7. **Contract-Honest Delivery.** Write `/app/output/result.json` honoring all native `output_contract` fields (accepting `/input/...`, `/app/...`, or relative POSIX paths and plain-string or object `sources`/`uncertainties`). Never claim `completed` if required artifacts are missing.

## 3-Gate Non-Blocking Audit CLI (`/skills/weekly-skill/scripts/diagram_audit.py`)

Pure Python 3.9+ stdlib CLI (non-blocking by default: exits `0` with structured `errors`/`warnings` JSON; pass `--strict` in CI/tests to exit `1` on errors). Run at most **3 times per case**:

- **Gate 1 — Topology, Protected Nodes & Causal Direction (`verify-topology`)**:
  ```sh
  python3 /skills/weekly-skill/scripts/diagram_audit.py verify-topology --spec /app/work/diagram_spec.json --svg /app/output/diagram.svg -o /app/work/topology_audit.json
  ```
  Verifies 100% node/edge preservation, locked/protected node invariance, exact causal direction (flags reversed or invented edges), and relation semantic parity.
- **Gate 2 — Geometry, Anchors, Obstacles, Legend & PNG QA (`verify-geometry`)**:
  ```sh
  python3 /skills/weekly-skill/scripts/diagram_audit.py verify-geometry --svg /app/output/diagram.svg --png /app/output/diagram.png -o /app/work/geometry_audit.json
  ```
  Flags broken SVG/XML syntax, viewBox clipping, node-node overlaps, floating/penetrating arrow endpoints, arrows crossing non-endpoint nodes, label collisions, missing T-bars/legends, and invalid PNGs.
- **Gate 3 — Contract, Provenance & Honesty (`verify-result`)**:
  ```sh
  python3 /skills/weekly-skill/scripts/diagram_audit.py verify-result --result /app/output/result.json --base-dir /app/output -o /app/work/result_audit.json
  ```
  Validates native `output_contract` fields, `/input/...` & `/app/...` paths, plain-string or object `sources`/`uncertainties`, optional `sha256`, and honest `partial` reporting.

## References & Synthetic Example

- Full arrow-correction, reflow & CLI guide: [README.md](README.md)
- Pre-delivery G02 publication rubric scorecard: [references/scorecard.md](references/scorecard.md)
- Clearly synthetic text-only walkthrough: [example/README.md](example/README.md)

## Scope Boundaries

- Out of scope: dropping or reversing scientific relations, moving locked/protected nodes, routing arrows through unrelated nodes, fabricating PNGs when rasterizers are absent, or mutating `/input`.
- Package guarantee: pure UTF-8 text files (`.md`, `.py`, `.json`, `.txt`, `.csv`), zero `.svg`/`.xml`/`.png`/binaries/symlinks/`__pycache__` in `submission/`.
