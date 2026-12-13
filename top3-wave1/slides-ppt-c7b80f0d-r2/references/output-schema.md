# Output Contract & Audit Reference

## 1. Native `output_contract` Compatibility

Always honor every field required by `/input/case.json`'s `output_contract` verbatim, including `case_id`. Do not rename or drop native keys. Alongside native fields, include:

- `status`: `"completed"`, `"partial"`, `"blocked"`, or `"failed"`.
- `pptx_path` (or native deliverable path): path to the editable `.pptx` under `/app/output/`.
- `render_artifacts`: paths to exported `.pdf` and per-slide `.png` previews (or `null`/omitted with an explanation in `uncertainties` when renderers are unavailable).
- `sources`: list of plain strings (e.g. `"/input/paper.pdf"`) OR structured objects (`{"path": "/input/paper.pdf", "locator": "Sec. 1-6", "sha256": "..."}`). Optional `sha256` digests are verified when present.
- `uncertainties`: list of plain strings OR structured objects disclosing missing fonts, unextractable figures, encrypted pages, or skipped visual renders.
- `evidence_map` (or `slides`): per-slide list mapping each slide to:
  - `slide` (1-based index)
  - `role` (`title`, `problem`, `method`, `results`, `ablation`, `limitations`, `backup`, etc.)
  - `claim` (one-line slide assertion)
  - `locator` (exact paper `Fig. N`, `Table N`, `Eq. N`, `Sec. X`, `p. Y`)
  - `word_count` (exact per-slide total word count from `audit_paper2ppt.py` `slide_word_counts`)
  - optional `visual_type` (`schematic` vs `experimental_data`) and `result_origin` (`this_paper` vs `prior_work`)
- `render_and_version_record`: template used, fonts probed/substituted, software versions, and change log.

## 2. Auditor CLI Contract (`audit_paper2ppt.py`)

```bash
python3 /skills/weekly-skill/scripts/audit_paper2ppt.py \
  --result /app/output/result.json \
  --pptx /app/output/presentation.pptx \
  --source /app/work/paper_text.txt \
  --template /input/template.pptx \
  --max-words-per-slide 120
```

- **Default exit code**: `0` (non-blocking; emits structured JSON with `passed`, `errors`, `warnings`, `slide_word_counts`, `summary`, `pptx_metrics`).
- **`--strict`**: exits `1` when any hard error is present.
- **Hard errors (reserved for true fidelity/layout/density/integrity failures)**:
  - Corrupt/missing `.pptx` or malformed OOXML (`PPTX_CORRUPT_ZIP`, `PPTX_MISSING_OOXML_PART`, `SLIDE_CORRUPT_XML`)
  - Template size mismatch or stripped `slideMaster` (`TEMPLATE_SIZE_MISMATCH`, `TEMPLATE_MASTER_LOST`)
  - Per-slide word-count overflow (`SLIDE_WORD_LIMIT_EXCEEDED`, default `>120` words across text frames + tables), bullet list overflow (`BULLET_LIST_OVERFLOW`, default `>6` items), wall-of-text paragraph dump (`WALL_OF_TEXT`), or report-vs-deck word/bullet count contradiction (`REPORT_WORD_COUNT_CONTRADICTION`)
  - Unreadable `<10pt` text (`UNREADABLE_FONT_SIZE`), shape clipping (`SHAPE_CLIPPED`), or >25% shape overlap (`SHAPE_OVERLAP`)
  - Missing core paper sections (`method`, `results`, `limitations`) in a completed deck (`MISSING_CORE_PAPER_SECTION`)
  - Unattributed content slide with no paper locator (`UNATTRIBUTED_SLIDE_EVIDENCE`)
  - Non-existent figure/table reference or ungrounded quantitative metric (`NONEXISTENT_FIGURE_REF`, `NONEXISTENT_TABLE_REF`, `UNGROUNDED_NUMERIC_CLAIM`)
  - Schematic presented as experimental data (`SCHEMATIC_AS_EXPERIMENTAL_DATA`) or prior-work misattributed as this paper's results (`PRIOR_WORK_MISATTRIBUTED`)
  - Main slide count exceeding `max_slides` (`SLIDE_BUDGET_EXCEEDED`) or declared `sha256` mismatch (`SOURCE_SHA256_MISMATCH`).
- **Warnings (advisory, never fail `--strict`)**: dense slides (140–220 words), `10–12pt` font, missing or verbatim speaker notes, raster-only slide, talk-duration pacing too fast/sparse, or `partial` status without `uncertainties`.
