---
name: publication-latex-compile-audit
description: Author, typeset, compile, visually inspect, and verify publication-grade LaTeX manuscripts with strict journal-template preservation, multi-pass compilation, PDF rendering checks, and contract-friendly auditing.
---

# Publication-Grade LaTeX Authoring, Compilation & Visual Audit

Deliver editable, template-compliant `.tex` source, cleanly compiled `.pdf`, and honest contract-faithful `result.json` with zero unresolved references, zero layout overflows, and exact fidelity to source facts, math, tables, and citations.

## 1. Template, Environment & Font Discovery
1. Read actual `/input/case.json`, `task.md`, provided `.cls`/`.sty`/`.bst`, `.bib`, figures, and `output_contract`. Copy inputs into `/app/work/`; keep `/input/` read-only and separate build artifacts from `/app/output/`.
2. **Preserve journal/conference templates strictly**: keep the required `\documentclass`, options, margins, 1-col vs 2-col layout (`table*`/`figure*`), `\bibliographystyle`, and mandatory sections for `IEEEtran`, `llncs`, `acmart`, `elsarticle`, `neurips_*`, `mdpi`, `svjour3`, or `ctexart`. Never downgrade to `article` or override locked class margins with `\usepackage{geometry}`.
3. Probe local tools before editing: `latexmk`, `xelatex`, `lualatex`, `pdflatex`, `bibtex`, `biber`, `pdfinfo`, `pdftotext`, `pdftoppm`, and `fc-list`. Choose `xelatex`/`lualatex` whenever `xeCJK`, `ctex`, `fontspec`, or `unicode-math` is needed, and run `fc-list :lang=zh` to pick an actually installed CJK font (e.g., `Noto Serif CJK SC`, `FandolSong`) instead of guessing absent fonts.

## 2. Publication Typesetting & Pre-Compile Static Lint
1. Preserve every source number, unit, sign, inequality, sample size, equation symbol, subscript, table footnote, citation key, and epistemic scope verbatim. Never fabricate data, DOIs, or figures, and never upgrade observational findings to causal claims.
2. Apply publication typography (see [references/typography-and-build.md](references/typography-and-build.md)):
   - **Tables**: `booktabs` (`\toprule`/`\midrule`/`\bottomrule`, no vertical rules `|`), width control for wide tables (`tabularx`, `\resizebox{\linewidth}{!}{...}`, `p{}`/`X`, or `longtable`), and `siunitx` `S[table-format=...]` alignment.
   - **Units & Math**: Use `siunitx` v3 (`\qty`/`\unit`) when TeX Live >= 2021 (or `\SI`/`\si` compatibility on older TeX Live), `amsmath` `align`/`multline`/`split` (avoid deprecated `eqnarray`), upright operators/units, and place `\label` **after** `\caption` in floats.
   - **Escaping & Refs**: Escape `\%`, `\_`, `\&`, `\#`, `\$` in prose only; wrap URLs in `\url{}`/`\href{}{}` with `xurl`; load `hyperref` before `cleveref`; use relative POSIX paths for `\includegraphics`/`\input`.
3. Run the static pre-compile linter from any working directory and fix every reported error:
   ```sh
   python3 /skills/weekly-skill/scripts/latex_audit.py audit-tex --tex main.tex --bib refs.bib
   ```
   Pass `--expected-class <cls>` when a specific template class is required.

## 3. Multi-Pass Compilation, Log Gate & Visual PDF Inspection
1. Compile into an isolated build directory (`-outdir=build` or `-output-directory=build`) with `-interaction=nonstopmode -file-line-error`:
   - `latexmk -pdf`/`-xelatex` when available, or explicit `engine -> bibtex/biber -> engine -> engine` (match `natbib` -> `bibtex`, `biblatex` -> `biber`).
   - **Single-pass gate**: run the recorded canonical chain once, end to end — `pdflatex -interaction=nonstopmode -file-line-error -halt-on-error main.tex` -> `bibtex main` -> `pdflatex` -> `pdflatex` (or `xelatex` throughout when `xeCJK`/`fontspec`/`unicode-math` is loaded) — and capture every stage's exit code; a build that only passes from cached `/app/work` aux files is unverified.
2. On error, fix the **first** root-cause error in `.tex` rather than chasing cascading messages. Never delete citations, tables, or equations just to silence warnings.
3. Audit the final `.log` (and `.blg` if bibliography is used):
   ```sh
   python3 /skills/weekly-skill/scripts/latex_audit.py audit-compile-log --log build/main.log --blg build/main.blg --max-overfull-pt 1.0
   ```
   Iterate until zero fatal errors, zero undefined refs (`??`) or cites (`[?]`), zero missing fonts/glyphs/figures, zero unconverged rerun warnings, and zero `Overfull \hbox`/`\vbox` > `1.0pt`.
   Quote every residual fatal error, undefined reference (`??`), undefined citation (`[?]`), and missing glyph/figure as the exact verbatim `.log`/`.blg` line (file, line number, root cause) in `result.json`; never paraphrase, summarize, or drop an unresolved one to declare success.
4. **Visual PDF verification**: When `pdfinfo`, `pdftotext`, and `pdftoppm` are installed, render pages (`pdftoppm -png -r 150 build/main.pdf /app/work/preview/page`) and inspect page count, equation alignment, table margins, bad page breaks, orphan headings, and CJK glyph rendering. Fix visual defects and recompile.

## 4. Clean-Room Rebuild, Contract Fidelity & Verification
1. Place clean editable `.tex`, required `.bib`/`.cls`/`.sty`/figures, compiled `.pdf`, and build logs under `/app/output/` using relative POSIX paths. When a TeX engine is available, copy the `/app/output/` deliverables to a fresh `/app/work/rebuild_check/` directory and rebuild once with the documented command to confirm zero hidden local dependencies.
2. Write `/app/output/result.json` honoring the task's native `output_contract` verbatim (exact `case_id`, field names, and types—do not invent mandatory private schemas). Record honest build commands, changed files, and any missing engine/font/resource limits in `uncertainties`.
3. Run final contract-friendly package verification before finishing:
   ```sh
   python3 /skills/weekly-skill/scripts/latex_audit.py verify-package --tex /app/output/main.tex --bib /app/output/refs.bib --log /app/output/build/main.log --pdf /app/output/main.pdf --result-json /app/output/result.json
   ```
   Never claim compilation success if the engine is absent or the log gate failed; deliver verified `.tex` plus explicit limits.

## 5. Boundaries
- Pure local stdlib tooling; zero network dependencies or hardcoded host paths.
- Never fabricate scientific values, references, figures, or synthetic compile logs.
