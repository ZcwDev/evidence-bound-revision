# Pre-Delivery Rubric Scorecard — Fluorescence Microscopy Panels & Scale Bars (S03)

Verify every item before finalizing `/app/output/result.json`:

| Dimension | Check | Hard Gate / Target |
| :--- | :--- | :--- |
| **1. Scale-Bar Math** | `bar_px == (bar_um / um_per_px) * scale_factor` verified against source metadata | Exact within `max(0.5 px, 1%)`; `um_per_px > 0` |
| **2. Isotropic Scaling** | `scale_x == scale_y` on every panel and inset | Zero aspect-ratio distortion |
| **3. Inset Zoom Calibration** | Inset ROI `[x0, y0, w, h]` inside parent bounds; inset carries recalibrated `bar_px_inset` | Never reuse parent scale bar on zoomed inset |
| **4. Cross-Group LUT Parity** | Identical `(display_min, display_max, gamma)` per fluorophore across Control/Treated groups | Zero undisclosed contrast bias |
| **5. Linear Honesty** | `gamma == 1.0` globally; zero selective/local region brightness editing or signal fabrication | Hard error if undisclosed non-linear or local edit |
| **6. Colorblind-Safe LUTs** | Magenta+Green / Cyan+Magenta / Cyan+Magenta+Yellow instead of Red+Green | Warning on Red+Green unless contract mandates it |
| **7. Multi-Panel Grid & Merge** | Uniform grid alignment, consistent headers, additive RGB merge fidelity, crisp ROI box | Zero missing channels or misaligned gutters |
| **8. Editable SVG + 300-DPI PNG** | SVG has explicit `viewBox`, true `<text>` `>= 10 pt`, zero overlaps; PNG is lossless `>= 300 DPI`, non-blank | Zero JPEG artifacts; zero rasterized text |
| **9. Contract & Honesty Gate** | Native `output_contract` fields preserved; `status != completed` if calibration/channels missing | Zero fabricated metadata or prose-only substitutes |
