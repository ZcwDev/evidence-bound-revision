# Pre-Delivery Rubric Scorecard — G04 Bilingual Text Repair & Typesetting

Check every item before finalizing `/app/output/result.json`:

## 1. Glyph, Encoding & Scientific Symbol Integrity
- [ ] Zero residual tofu (`□`, `▯`, `⬜`), replacement characters (`\ufffd`), PUA glyphs, or control characters in all repaired labels.
- [ ] Zero mojibake sequences (broken UTF-8/GBK/Latin-1 re-encoding).
- [ ] All scientific units, Greek letters, and chemical formulas use clean Unicode or SVG `<tspan baseline-shift="sub|super">` (`μm`, `μM`, `°C`, `α`, `β`, `Δ`, `±`, `H₂O`, `CO₂`, `SO₄²⁻`, `Fe³⁺`, `mA cm⁻²`, `10⁻³`) — zero raw `&amp;mu;`, `_{2}`, `^{2}`, `degC`, or `uM`.

## 2. Scientific Value & Formula Preservation
- [ ] Every numeric value, axis tick, p-value, concentration, temperature, and error bound matches the source unless explicitly authorized (`allow_numeric_change: true`).
- [ ] Zero unit magnitude drift (e.g., `μm` never silently changed to `nm` or `mm`; `°C` never changed to `K`).
- [ ] Zero chemical stoichiometry or charge drift (e.g., `H₂O` never mutated to `H₂O₂`; `Fe³⁺` never mutated to `Fe²⁺`).

## 3. Bilingual Terminology & Typography
- [ ] Single canonical `en <-> zh` glossary enforced consistently across panel titles, axis labels, legends, and annotations.
- [ ] Every CJK `<text>` element includes a CJK+Latin fallback `font-family` stack (never Latin-only `Arial`/`Helvetica` for Chinese glyphs).
- [ ] Bilingual layout (stacked `中文\nEnglish`, inline `中文 (English)`, or dual-version) maintains balanced line-height (`1.25–1.4em`) and readable font sizes (`>= 7–8pt` annotations, `>= 9–10pt` axes).

## 4. Geometry & Zero Collateral Artwork Damage
- [ ] Zero text bounding boxes clip outside the SVG `viewBox`.
- [ ] Zero text-to-text overlaps or text-to-data collisions.
- [ ] 100% of non-text vector artwork (`<path>`, `<circle>`, `<rect>`, `<line>`, curves, axes, scale bars, `viewBox`) is structurally identical to the source SVG (`non_text_preserved: true`).

## 5. Ledger, Contract & Honesty Gate
- [ ] Structured before->after repair ledger emitted and passes `verify-ledger`.
- [ ] `/app/output/result.json` honors the case's native `output_contract` verbatim.
- [ ] If source image text is illegible or system CJK fonts are unavailable for headless PNG rasterization, `status` is honestly reported as `"partial"` or `"needs_verification"` with explicit `uncertainties[]`.
