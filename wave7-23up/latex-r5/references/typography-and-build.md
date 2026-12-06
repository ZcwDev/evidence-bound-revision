# LaTeX Typography, Template Conformance & Multi-Pass Build Reference

## 1. Publication Typography Checklist
- **Tables (`booktabs`)**: Use `\toprule`, `\midrule`, `\bottomrule` and `\cmidrule(lr){i-j}`; eliminate vertical rules `|` and doubled `\hline\hline`.
- **Wide Tables (>= 5 columns)**: Prevent `Overfull \hbox` without shrinking font below `\footnotesize` or dropping columns:
  - Prefer `tabularx{\linewidth}{l*{5}{>{\centering\arraybackslash}X}}` or `p{}`/`m{}` wrapping columns.
  - Where fixed alignment is required, wrap in `\resizebox{\linewidth}{!}{...}` or `\adjustbox{max width=\linewidth}{...}`, or tighten `\setlength{\tabcolsep}{4pt}`.
  - Use `longtable` for multi-page tables; `sidewaystable` only if template permits landscape floats.
- **Numerical Alignment (`siunitx`)**: Align decimals and uncertainties with `S[table-format=2.2(2)]`; wrap non-numeric headers in `{Header}`.
- **Micro-Typography (`microtype`)**: Load `\usepackage{microtype}` (compatible with `pdflatex`, `lualatex`, and modern `xelatex`) to cut line-break overflows.
- **Cross-References (`cleveref` + `hyperref`)**: Load `hyperref` before `cleveref`; use `\cref{sec:methods,tab:results}` and `\eqref{eq:loss}` with unique semantic prefixes (`sec:`, `fig:`, `tab:`, `eq:`).
- **Float Placement**: Use `[htbp]` (or `[tbp]` in two-column templates) rather than brittle `[H]`; pair every figure/table with `\centering`, `\caption{...}`, and `\label{...}` (place `\label` *after* `\caption`).
- **URLs & Escaping**: Load `xurl` + `hyperref` and wrap URLs in `\url{...}` or `\href{url}{text}`. Escape `\%`, `\_`, `\&`, `\#`, `\$` in prose only.

## 2. Engine Selection & CJK/Unicode Rules
| Scenario | Required Engine | Notes |
| --- | --- | --- |
| Standard English/ASCII math (`amsmath`, `amssymb`) | `pdflatex` (or `xelatex`/`lualatex`) | Replace raw Unicode math (`α`, `±`, `≤`, `×`, `→`) with LaTeX commands (`\alpha`, `\pm`, `\le`, `\times`, `\to`). |
| Chinese/Japanese/Korean (`xeCJK`, `ctex`, `ctexart`) | `xelatex` or `lualatex` | Never run `pdflatex` on `xeCJK`/`ctex`/`fontspec`; verify system CJK fonts exist. |
| System OpenType fonts (`fontspec`, `unicode-math`) | `xelatex` or `lualatex` | Check `.log` for `Missing character: There is no ... in font`. |

## 3. Multi-Pass Compilation Recipes
Always compile into an isolated build directory (`-outdir=build` or `-output-directory=build`) with `-interaction=nonstopmode -file-line-error`:

- **`latexmk` (preferred when available)**:
  ```sh
  latexmk -pdf -interaction=nonstopmode -file-line-error -outdir=build main.tex
  latexmk -xelatex -interaction=nonstopmode -file-line-error -outdir=build main.tex
  ```
- **Manual BibTeX chain (`natbib` / `\bibliography{...}`)**:
  ```sh
  pdflatex -interaction=nonstopmode -file-line-error -output-directory=build main.tex
  bibtex build/main
  pdflatex -interaction=nonstopmode -file-line-error -output-directory=build main.tex
  pdflatex -interaction=nonstopmode -file-line-error -output-directory=build main.tex
  ```
- **Manual Biber chain (`biblatex` / `\addbibresource{...}`)**:
  ```sh
  xelatex -interaction=nonstopmode -file-line-error -output-directory=build main.tex
  biber --output-directory=build main
  xelatex -interaction=nonstopmode -file-line-error -output-directory=build main.tex
  xelatex -interaction=nonstopmode -file-line-error -output-directory=build main.tex
  ```
- **Tectonic (when installed with offline cache)**:
  ```sh
  tectonic --keep-logs --outdir build main.tex
  ```

## 4. Log Gate & PDF Visual Check
Run `python3 scripts/latex_audit.py audit-compile-log --log build/main.log --blg build/main.blg --max-overfull-pt 1.0`.
Fix all:
1. Fatal errors (`! ` or `file:line:`), starting with the **first** error.
2. Undefined references (`??`), undefined citations (`[?]`), and `Label(s) may have changed. Rerun`.
3. Missing figures/fonts (`File ... not found`, `Missing character`).
4. `Overfull \hbox` (> `1.0pt`) and `Overfull \vbox` overflows.

When `pdfinfo`, `pdftotext`, and `pdftoppm` are installed, verify page count, extracted equations/tables, and rendered PNG previews before delivery.
