# Pre-Delivery Rubric Scorecard — G04 Bilingual Text Repair & Typesetting

Check every item before finalizing `/app/output/result.json`:

1. **Zero Collateral Geometry Drift**: ALL non-target SVG geometry (`<path>`, `<rect>`, `<circle>`, `<line>`, `<polygon>`, `<image>`, `viewBox`, transforms) is preserved byte-for-byte / attribute-for-attribute (`non_text_preserved: true`).
2. **Exact Scientific Notation & Values**: Unicode subscripts/superscripts and symbols (`LiNbO₃`, `mAh g⁻¹`, `°C`, `µm`, `±`, `α, β, Δ`) are clean; zero numeric rounding, dropped signs, unit drift, or stoichiometry drift.
3. **Bilingual CJK+Latin Typography**: Explicit CJK+Latin fallback stack (`'Noto Sans CJK SC', 'PingFang SC', 'Microsoft YaHei', 'DejaVu Sans', Arial, sans-serif`) on every CJK `<text>`, readable font sizes (`>= 8 pt` annotations, `>= 10 pt` axis labels), consistent `en <-> zh` glossary.
4. **Collision-Free Layout**: CJK (`~1.0 em`) vs Latin (`~0.55 em`) width estimates stay strictly inside `viewBox` with zero clipping and zero text/data collisions.
5. **Single-Pass Audit & Honest `result.json`**: Exact before/after text change log present in `result.json` (or linked `repair_ledger`), zero residual tofu/mojibake/placeholders, portable relative artifact paths, and honest `partial`/`needs_verification` status if source raster text is illegible or CJK fonts are unavailable.
