---
name: publication-latex-audit
description: Author, format, compile, and verify publication-grade LaTeX manuscripts with deterministic pre-compile linting, multi-pass compilation log overflow/cross-ref gating, and portable delivery verification.
---

# Publication-Grade LaTeX & Deterministic Audit

Deliver editable, template-compliant `.tex` source and cleanly compiled `.pdf` with zero unresolved references, zero layout overflows, and exact fidelity to source numbers, formulas, and citations.

## 1. Scope & Template Inspection
1. Read actual `/input/case.json`, `task.md`, template/class files (`.cls`, `.sty`, `.bst`), `.bib`, figures, and `output_contract`. Never assume content from domain labels.
2. Copy inputs to an isolated working directory (`/app/work/`); keep `/input/` read-only and separate build artifacts from `/app/output/`.
3. Preserve the required document class, margins, citation style, and numbering. Never downgrade a journal template to plain `article` or drop required sections to dodge errors.
4. Detect available compilers (`latexmk`, `xelatex`, `lualatex`, `pdflatex`, `bibtex`, `biber`, `tectonic`) before editing; choose `xelatex`/`lualatex` whenever `xeCJK`, `ctex`, `fontspec`, or `unicode-math` is used.

## 2. Publication Authoring & Pre-Compile Lint
1. Preserve every source number, unit, sign, sample size, equation symbol, subscript, and citation key verbatim. Never fabricate DOIs, references, or figures.
2. Follow publication typography (see [references/typography-and-build.md](references/typography-and-build.md)): `booktabs` (`\toprule`/`\midrule`/`\bottomrule`, no vertical rules), width-controlled wide tables (`tabularx`, `\resizebox`, or `p{}`/`X`), `siunitx` decimal alignment, `microtype`, `cleveref`, `[htbp]` floats, and relative POSIX paths.
3. Escape LaTeX specials (`\%`, `\_`, `\&`, `\#`, `\$`) in prose only—never blindly across math mode or keys. Wrap URLs in `\url{}` or `\href{}{}`.
4. Run the deterministic static linter before compiling and fix every reported error:
   ```sh
   python3 scripts/latex_audit.py audit-tex --tex main.tex --bib refs.bib
   ```
   This blocks unbalanced braces/environments, unescaped specials, orphan `\ref`/`\eqref`/`\cite`, duplicate `\label`, wide tables lacking width control, raw Unicode math in `pdflatex`, CJK engine mismatch, hardcoded absolute paths, and `TBD`/`TODO`/`[INSERT]` placeholders.

## 3. Multi-Pass Compilation & Log Overflow Gate
1. Compile into a clean build directory using the template's recipe (`latexmk -pdf`/`-xelatex` or explicit `engine -> bibtex/biber -> engine -> engine`) with `-interaction=nonstopmode -file-line-error`.
2. On error, fix the **first** root-cause error in `.tex` rather than chasing cascading errors.
3. Run the deterministic log gate on the final `.log` (and `.blg` if bibliography is used):
   ```sh
   python3 scripts/latex_audit.py audit-compile-log --log build/main.log --blg build/main.blg --max-overfull-pt 1.0
   ```
   Iterate until the gate reports `"status": "pass"`: zero fatal errors, zero undefined refs (`??`) or citations (`[?]`), zero missing figures/fonts, zero unconverged rerun warnings, and zero Overfull `\hbox`/`\vbox` exceeding `1.0pt`.
4. Triage layout overflows cleanly without shrinking text below readable size or dropping data:
   - Wide tables: switch to `tabularx` with `X`/`p{}` columns, wrap with `\resizebox{\linewidth}{!}{...}`, or tighten `\tabcolsep`.
   - Long inline math/URLs: break equations with `align`/`multline` and load `microtype` + `xurl`/`hyperref`.
   - Bibliography mismatches: match `natbib` -> `bibtex` and `biblatex` -> `biber`; never drop citations to silence `[?]`.
5. When PDF tools (`pdfinfo`, `pdftotext`, `pdftoppm`) are available, inspect rendered pages for equation alignment, table fit, and page breaks.

## 4. Portable Packaging & Contract Verification
1. Place clean editable `.tex`, required `.bib`/styles/figures, compiled `.pdf` (when TeX engine is available), and build logs in the requested output path. Keep relative paths so recipients can rebuild cleanly.
2. Write a compact companion `latex_audit.json` containing:
   - `sources[]`: portable relative POSIX `path` and real `sha256` for each source/deliverable file.
   - `uncertainties[]`: structured `{item, reason, impact}` entries whenever a TeX engine, package, font, or figure is missing in the environment (or `[]` when fully verified).
3. Preserve every original field name and type in `result.json` per the task's `output_contract` without inventing extra mandatory schemas.
4. Run final package verification before finishing:
   ```sh
   python3 scripts/latex_audit.py verify-package --tex main.tex --bib refs.bib --log build/main.log --pdf build/main.pdf --audit-json latex_audit.json
   ```
   Never claim compilation success if the engine is absent or the log gate failed; deliver clean verified `.tex` plus explicit `uncertainties[]`.

## 5. Boundaries
- Pure local stdlib tooling; zero network dependencies or hardcoded host paths.
- Never fabricate scientific values, references, figures, or synthetic pass logs.
