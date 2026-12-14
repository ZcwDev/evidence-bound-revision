# LaTeX Academic Typesetting, Template Preservation & Build Reference

## 1. Journal & Conference Template Preservation Matrix
Never downgrade a provided template to plain `article` or override its geometry/bibliography rules.

| Template / Class | Layout & Margins | Floats & Tables | Bibliography | Pitfalls to Avoid |
| --- | --- | --- | --- | --- |
| `IEEEtran` | 2-column (`journal`/`conference`); class controls margins | Use `table*`/`figure*` for full-width; `[tbp]` | `IEEEtran.bst` + `cite` or `natbib` | Do NOT load `geometry`; use `\IEEEPARstart` only if template uses it |
| `llncs` (Springer LNCS) | 1-column strict text block | `[tbp]`; table caption **above**, figure caption **below** | `splncs04.bst` | Do NOT load `geometry` or `titlesec`; keep `\orcidID` if present |
| `acmart` | 1- or 2-column (`sigconf`/`manuscript`) | `table*`/`figure*` in `sigconf`; `booktabs` built-in | `ACM-Reference-Format` + `natbib` | Do NOT load `geometry` or `xcolor` options conflicting with class |
| `elsarticle` | 1- or 2-column (`preprint`/`5p`) | `booktabs`, `tabularx` | `elsarticle-num` / `elsarticle-harv` | Keep `frontmatter` + `keyword` environments intact |
| `neurips_*` / `icml*` | Style file (`\usepackage{neurips_2024}`) over `article` | `[tbp]`; `booktabs` | `natbib` + required `.bst` | Preserve `[preprint]`/`[final]`/anonymized options |
| `mdpi` / `svjour3` | Class-controlled geometry & headers | `table*` / `adjustwidth` if class defines it | Class-supplied `.bst` | Keep required metadata macros (`\Title`, `\Author`, `\abstract`) |
| `ctexart` / `ctexbook` | Chinese academic layout | `booktabs`, `tabularx`, `siunitx` | `gbt7714` or `biblatex-gb7714-2015` | Requires `xelatex` or `lualatex`; never `pdflatex` |

## 2. Publication Typography, `siunitx` v3/v2, Math & CJK Rules
- **Tables (`booktabs` + width control)**:
  - Use `\toprule`, `\midrule`, `\bottomrule`, and `\cmidrule(lr){i-j}`; remove vertical rules `|` and `\hline\hline`.
  - Wide tables (>= 5 cols): prefer `\begin{tabularx}{\linewidth}{l*{4}{>{\centering\arraybackslash}X}}` or `p{}`/`m{}` columns; use `\resizebox{\linewidth}{!}{...}` only when column alignment must stay rigid (never shrink below readable `\footnotesize`). Use `longtable` for multi-page tables and `threeparttable` for table footnotes.
- **Numbers & Units (`siunitx` v3 vs v2 compatibility)**:
  - Check installed version (`kpsewhich siunitx.sty` or `grep -m1 ProvidesExplPackage $(kpsewhich siunitx.sty)`).
  - On TeX Live >= 2021 (`siunitx` v3): prefer `\qty{3.2}{\kelvin}`, `\unit{\meter\per\second}`, `\num{1.42e-3}`, and `S[table-format=2.2(2)]`.
  - On older TeX Live (`siunitx` v2): `\qty`/`\unit` are undefined; use `\SI{3.2}{\kelvin}` and `\si{\meter\per\second}` (which also remain valid compatibility shims in v3). Wrap non-numeric headers in `{Header}`.
- **Equations (`amsmath`)**:
  - Use `equation`, `align`, `multline`, `split`, and `cases`; avoid deprecated `eqnarray` (bad spacing around `=`).
  - Keep operators (`\mathrm{RMSE}`, `\DeclareMathOperator{\argmin}{arg\,min}`) and units upright; keep physical variables italic.
  - Always place `\label{...}` **after** `\caption{...}` inside `table`/`figure` so `\ref`/`\cref` resolves to the float number rather than the section number.
- **Cross-References & Micro-Typography**:
  - Load `microtype` and `xurl`; load `hyperref` **before** `cleveref` (except `cleveref` after `amsmath` and `hyperref`).
  - Use semantic prefixes (`sec:`, `fig:`, `tab:`, `eq:`). Escape `\%`, `\_`, `\&`, `\#`, `\$` in prose only.
- **CJK Font Fallback (`xelatex` / `lualatex`)**:
  - Run `fc-list :lang=zh family | sort -u` before setting `\setCJKmainfont{...}`.
  - Prefer installed Linux/TeX Live fonts (`Noto Serif CJK SC`, `Noto Sans CJK SC`, `FandolSong`, `WenQuanYi Micro Hei`) over macOS/Windows-only names (`PingFang SC`, `Songti SC`, `SimSun`) that fail with `Font ... not loadable` or `Missing character`.

## 3. Multi-Pass Compilation Recipes
Always compile into an isolated build directory (`-outdir=build` or `-output-directory=build`) with `-interaction=nonstopmode -file-line-error`:

- **`latexmk` (preferred when installed)**:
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

## 4. Log Gate, Visual PDF Check & Clean-Room Rebuild
1. **Log Gate**:
   ```sh
   python3 /skills/weekly-skill/scripts/latex_audit.py audit-compile-log --log build/main.log --blg build/main.blg --max-overfull-pt 1.0
   ```
   Fix: (a) first fatal error (`! ` or `file:line:`), (b) undefined refs (`??`) / cites (`[?]`) / rerun warnings, (c) missing figures/fonts/glyphs (`Missing character`), (d) `Overfull \hbox` (> `1.0pt`), `Overfull \vbox`, and `Float too large`.
2. **Visual PDF Inspection** (when `pdfinfo`/`pdftotext`/`pdftoppm` exist):
   ```sh
   pdfinfo build/main.pdf
   pdftotext build/main.pdf - | head -n 60
   mkdir -p /app/work/preview && pdftoppm -png -r 150 build/main.pdf /app/work/preview/page
   ```
   Inspect rendered PNG pages for table overflow, clipped margins, broken equations, orphan headings, bad page breaks, and missing CJK glyphs.
3. **Clean-Room Recipient Rebuild**: Copy `/app/output/` sources (`.tex`, `.bib`, `.cls`/`.sty`, figures) into `/app/work/rebuild_check/` and run the documented build command once to guarantee recipient reproducibility with zero reliance on `/app/work/` temp files.
