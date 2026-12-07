# G02 Pre-Delivery Publication Scorecard

Use this checklist before finalizing `/app/output/result.json` and rendered diagram deliverables.

## 1. Scientific Fidelity & Topology Preservation
- [ ] **100% Entity Preservation**: Every scientific node/step from the input spec or source diagram is present with accurate spelling and units.
- [ ] **Exact Causal Direction**: Zero edges are reversed (`A -> B` never flipped to `B -> A`), dropped, or invented.
- [ ] **Protected/Locked Nodes Honored**: Any node declared `protected` or `locked` retains its required coordinates and label untouched.

## 2. Arrow Semantics & Legend Clarity
- [ ] **Distinct Relation Encodings**:
  - Activation / forward flow uses solid line + pointed arrowhead.
  - Feedback / optional / indirect regulation uses dashed line (`stroke-dasharray`).
  - Inhibition / blocking uses a flat perpendicular **T-bar** cap (never a standard pointy arrow).
  - Bidirectional / equilibrium uses dual arrowheads (`marker-start` + `marker-end`).
- [ ] **Explicit Arrow Legend**: Whenever `>= 2` distinct arrow semantics appear, a clear legend explains every line/marker style.

## 3. Geometric Precision & Layout Quality
- [ ] **Consistent Primary Flow**: Clean left-to-right (`LR`) or top-to-bottom (`TB`) topological layering without spaghetti crossings.
- [ ] **Exact Boundary Attachment**: Every arrow start and tip snaps cleanly to its source/target node perimeter (`<= 4.5 px`), with zero floating endpoints and zero arrowheads buried inside node text (`<= 6 px`).
- [ ] **Zero Obstacle Pass-Through**: No arrow segment crosses through any unrelated (non-endpoint) node bounding box.
- [ ] **Zero Collisions & Clipping**: Zero node-node overlaps, zero edge-label vs node or label-label overlaps, and zero clipping outside `viewBox`.
- [ ] **Uniform Grid & Typography**: Balanced margins (`>= 36 px`), aligned columns/rows, Okabe-Ito colorblind-safe palette, editable `<text>` nodes (`>= 10 pt`, single sans-serif family).

## 4. Contract & Honesty Gate
- [ ] **Native `output_contract` Honored**: All mandatory fields present in `/app/output/result.json`.
- [ ] **Honest Raster Reporting**: If `>= 300 DPI` PNG export is requested but no rasterizer is installed, report `status: "partial"` with the missing tool in `uncertainties`—never fabricate a blank PNG or claim `completed`.
