# Academic PPT Generation & Surgical Editing Checklist

## 1. Narrative Architecture by Paper Type
- **Experimental / Empirical**: Title & Motivation -> Research Gap & Hypothesis -> Experimental Setup / Dataset -> Main Quantitative Results -> Ablations / Controls -> Limitations & Takeaway.
- **Survey / Review**: Scope & Taxonomy -> Comparison Matrix (native table) -> Key Trade-offs & Bottlenecks -> Open Challenges & Synthesis.
- **Theoretical / Method**: Problem Formulation -> Core Assumptions & Notation -> Main Theorem / Algorithm Intuition -> Complexity / Proof Sketch -> Empirical Validation & Boundaries.
- **1-Message-Per-Slide Rule**: Every slide must have a unique claim-oriented title and `<= 6` concise bullets (`<= 120` words, `<= 600` visible chars). Move equations, secondary caveats, and talking script to speaker notes.

## 2. Surgical In-Place Editing & Version Control
- **Snapshot First**: Copy starter `.pptx` to `/app/work/v0_starter.pptx` before making any edits so rollback is always one command away.
- **Scope Lock**: Edit only the slides explicitly requested by the instruction (compression, expansion, audience shift for advisor/reviewer/peer, or language translation). Never modify untouched slides, `<p:sldSz>`, slide masters (`ppt/slideMasters/`), or theme color/font schemes (`ppt/theme/`).
- **Terminology & Symbol Fidelity**: When translating or adapting audience register, keep exact mathematical notation, variable names, units, sample sizes, and numeric precision unchanged.
- **Diff Verification**: Run `ppt_edit_audit.py diff-deck --before <starter.pptx> --after <edited.pptx> --allowed-slides <list>` after each round and log per-slide changes (`slide`, `what`, `why`, `rollback_ref`).

## 3. Figures & Tables: Native Rebuild vs. Original Embed
| Source Asset | Action | Requirements |
|---|---|---|
| Paper data table / CSV / JSON metrics | Build native editable OOXML table or chart | Exact values, units, sample sizes (`n`), error bars/p-values, clear header contrast, font `>= 12pt` |
| Microscopy, gel, photo, schematic, complex bitmap plot | Embed original image asset with locked aspect ratio | Preserve caption, figure number (`Fig. X`), units, and source locator; never crop axis labels |
| Bitmap chart whose raw numbers are requested but unreadable | Do NOT guess/digitize from memory | Cite qualitative trend only or mark `status: "partial"` and log exact limitation in `uncertainties` |
| Requested figure missing from `/input` | Do NOT invent placeholder curves | Leave clear honest gap note, set `status: "partial"`, document missing asset path in `uncertainties` |

## 4. Layout, Typography & Export QA
- **Typography**: Body & table text `>= 12pt` (`14–16pt` preferred for body, `>= 22pt` for slide titles). Condense copy rather than shrinking fonts below `12pt`.
- **Contrast & Geometry**: WCAG sRGB contrast `>= 4.5:1` (`>= 3.0:1` for `>= 18pt` or `>= 14pt` bold). Zero shapes outside `<p:sldSz>` bounds and zero overlapping content shapes (`<= 15%` overlap tolerance).
- **On-Slide Source Locators**: Place exact locators (`Source: Section 3.2, Page 6, Table 2`) on the slide or footer; do not hide them solely in speaker notes.
- **Visual Render QA**: Convert `.pptx` -> `.pdf` via `soffice --headless --convert-to pdf` and `.pdf` -> `.png` via `pdftoppm -png -r 150`. Inspect every PNG for font substitution wrap, clipped edges, overlap, or blank renders.

## 5. Edge-Case Disposition
- **Missing figure/asset**: Keep deck valid without fake curves; set `status: "partial"` and list missing asset in `uncertainties`.
- **Missing font in container**: Note font fallback observed in rendered PDF/PNG, verify zero text overflow after fallback, and log fallback in `uncertainties`.
- **Insufficient template slots / slide count cap**: Prioritize core claims/results within the cap, move secondary detail to speaker notes, and record omitted secondary items in `uncertainties`.
- **Renderer unavailable**: Deliver valid `.pptx` + `evidence.json`, set `status: "partial"`, and report missing renderer in `uncertainties` without fabricating previews.
