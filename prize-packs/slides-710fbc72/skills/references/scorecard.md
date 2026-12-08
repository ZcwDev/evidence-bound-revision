# Academic Slides Audit Scorecard

Use this checklist alongside `/skills/weekly-skill/scripts/slides_audit.py` to verify all six core dimensions of an academic presentation before finalizing `/app/output/result.json`.

## 1. Paper Storyline (论文主线)
- [ ] Deck progresses logically: research question -> method/setup -> core results -> ablations/limitations -> takeaway.
- [ ] Every slide delivers **one clear, defensible core message** tailored to the specified audience and talk duration.
- [ ] Scope limitations, negative results, and unresolved uncertainties are stated honestly rather than omitted.

## 2. Slide Structure, Geometry & Readability (页结构与版式可读性约束)
- [ ] Slide count matches the case specification, and slide-to-slide titles are unique (`duplicate_slide_title` = 0).
- [ ] `slides_audit.py inspect-pptx` reports zero `corrupt_pptx`, `empty_slide`, `overflow_risk`, `small_body_font`, `low_contrast`, `shape_out_of_bounds`, `shape_overlap`, `placeholder_text`, or `internal_artifact_leak` errors.
- [ ] Every editable slide (title and content alike) has a standalone visible page number in one fixed bottom-right slot; `missing_slide_number` = 0 (or exemptions declared for contract-frozen pages).
- [ ] Title, accent rule, subtitle, body, table, and footer share one left grid line; all text frames use `margin_left = 0`, so `title_grid_misalignment` = 0.
- [ ] Default layout guardrails respected (`<= 120` words/slide, `<= 600` visible chars/slide, `<= 6` body bullets/slide, `<= 450` chars/text box, body/table font `>= 12pt`, explicit sRGB text/background contrast `>= 4.5:1` normal / `>= 3.0:1` large).
- [ ] Copy is condensed before shrinking font size; generous whitespace is preserved; secondary derivations live in speaker notes.

## 3. Figure, Table & Numeric Grounding (图表引用与证据映射)
- [ ] Every slide maps to exact source locators (file path + PDF page/section/figure/table) in `evidence.json`.
- [ ] Full page/table/figure/section locators appear directly on the visible slide or footer (never dropping `Page N` or `Table M` into speaker notes alone).
- [ ] Visible footers cite the real paper/data document only (e.g. `Source: paper_2026_catalyst.txt, Section 2.1, p.3`); internal artifact names (`evidence.json`, `result.json`, `inputs/...`, `work/...`) never appear on a visible page.
- [ ] `slides_audit.py verify-grounding` reports zero `metric_mismatch`, `ungrounded_numeric_claim`, `missing_source_locator`, or `missing_on_slide_locator` errors.
- [ ] Units, denominators, cohorts, error bars, and p-values match the original paper.
- [ ] Figures preserve native aspect ratios; axes, legends, and figure numbers remain legible and consistent with slide text.

## 4. Speaking Logic & Notes (讲解逻辑与讲稿备注)
- [ ] Speaker notes cover slides (`>= 80%` default coverage, zero `low_speaker_notes_coverage` errors) and capture transition cues and talking points.
- [ ] Total speaking time aligns with the target talk duration.

## 5. Template & Consistency Constraints (模板套用与批量一致性)
- [ ] Supplied master, slide layouts (`layout_target`), theme fonts/colors, and recurring logos/footers are inherited rather than overwritten.
- [ ] Native editable placeholders, tables, and charts are used (no flattened text/table screenshots).
- [ ] No leftover `TODO`, `TBD`, `Click to add`, `Lorem ipsum`, or `{{TOKEN}}` strings in slides, footers, or speaker notes.

## 6. Export Rendering & Native Harbor Contract (导出渲染与结果规范)
- [ ] Real rendered PDF and/or per-slide PNG previews exist in `/app/output`, match the `.pptx` slide count, and pass pure-Python PNG header/IDAT integrity & pixel non-blankness checks (zero `corrupt_png_preview` or `blank_png_preview` errors).
- [ ] Visual inspection confirms no clipped text, overlapping shapes, font-fallback overflow, missing images, or misaligned footers.
- [ ] `slides_audit.py verify-result` reports zero errors: valid `case_id`, all native `output_contract` fields preserved verbatim, honest `status`, non-empty `sources` (plain strings or objects; optional `sha256` verified if declared), explicit `uncertainties` (mandatory when `partial`), and valid preview artifact references.
