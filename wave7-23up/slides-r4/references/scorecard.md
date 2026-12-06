# Academic Slides Audit Scorecard

Use this checklist alongside `scripts/slides_audit.py` to verify all six core dimensions of an academic presentation before finalizing `/app/output/result.json`.

## 1. Paper Storyline (论文主线)
- [ ] Deck progresses logically: research question -> method/setup -> core results -> ablations/limitations -> takeaway.
- [ ] Every slide has one clear, defensible claim tailored to the specified audience and talk duration.
- [ ] Scope limitations, negative results, and unresolved uncertainties are stated honestly rather than omitted.

## 2. Slide Structure, Density & Readability (页结构与版式可读性约束)
- [ ] Slide count matches the case specification, and slide-to-slide titles are unique (`duplicate_slide_title` = 0).
- [ ] `slides_audit.py inspect-pptx` passes with zero `empty_slide`, `overflow_risk`, `small_body_font`, `low_contrast`, or `placeholder_text` findings.
- [ ] Default layout guardrails respected (`<= 600` visible chars/slide, `<= 6` body bullets/slide, `<= 450` chars/text box, body/table font `>= 12pt`, explicit sRGB text/background contrast `>= 4.5:1` normal / `>= 3.0:1` large).
- [ ] Copy is condensed before shrinking font size; secondary derivations live in speaker notes.

## 3. Figure, Table & Numeric Grounding (图表引用与证据映射)
- [ ] Every slide maps to exact source locators (file path + PDF page/section/figure/table) in `evidence.json`.
- [ ] Full page/table/figure/section locators appear directly on the visible slide or footer (never dropping `Page N` or `Table M` into speaker notes alone).
- [ ] `slides_audit.py verify-grounding` passes with zero `metric_mismatch`, `ungrounded_numeric_claim`, `missing_source_locator`, or `missing_on_slide_locator` findings.
- [ ] Units, denominators, cohorts, error bars, and p-values match the original paper.
- [ ] Figures preserve native aspect ratios; axes, legends, and figure numbers remain legible and consistent with slide text.

## 4. Speaking Logic & Notes (讲解逻辑与讲稿备注)
- [ ] Speaker notes cover slides (`>= 80%` default coverage, zero `low_speaker_notes_coverage` findings) and capture transition cues and talking points.
- [ ] Total speaking time aligns with the target talk duration.

## 5. Template & Consistency Constraints (模板套用与批量一致性)
- [ ] Supplied master, slide layouts (`layout_target`), theme fonts/colors, and recurring logos/footers are inherited rather than overwritten.
- [ ] Native editable placeholders, tables, and charts are used (no flattened text/table screenshots).
- [ ] No leftover `TODO`, `TBD`, `Click to add`, `Lorem ipsum`, or `{{TOKEN}}` strings in slides, footers, or speaker notes.

## 6. Export Rendering & Harbor Contract (导出渲染与结果规范)
- [ ] Real rendered PDF and/or per-slide PNG previews exist in `/app/output`, match the `.pptx` slide count, and pass pure-Python PNG header/IDAT integrity & pixel non-blankness checks (zero `corrupt_png_preview` or `blank_png_preview` findings).
- [ ] Visual inspection confirms no clipped text, font-fallback overflow, missing images, or misaligned footers.
- [ ] `slides_audit.py verify-result` passes: valid `case_id`, honest `status`, non-empty `sources`, explicit `uncertainties` (mandatory when `partial`), and valid preview artifact references.
