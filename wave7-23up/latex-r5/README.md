# Publication-Grade LaTeX & Deterministic Audit (R5)

Standalone skill (`SKILL.md`) and pure Python 3.9+ stdlib auditing CLI (`scripts/latex_audit.py`) for authoring, formatting, compiling, and verifying publication-grade LaTeX manuscripts.

## What's New in R5
- **Lean 54-line `SKILL.md`**: Keeps agent turn budget focused on publication-grade `.tex` authoring, template fidelity, and real compilation rather than bloated JSON provenance schemas.
- **Deterministic 3-Gate Audit CLI (`scripts/latex_audit.py`)**:
  1. `audit-tex`: Static pre-compile linter catching unbalanced braces/environments, unescaped LaTeX specials (`%`, `_`, `&`, `#`, `$`) in prose/URLs, orphan `\ref`/`\eqref`/`\cref`/`\cite` and duplicate `\label`, oversized wide tables lacking `booktabs` or width control, raw Unicode math in `pdflatex`, CJK engine mismatch, hardcoded absolute paths, and `TBD`/`TODO`/`[INSERT]` placeholders.
  2. `audit-compile-log`: Parses `pdflatex`/`xelatex`/`lualatex` `.log` and `bibtex`/`biber` `.blg` files to enforce zero fatal errors, zero undefined references (`??`) or citations (`[?]`), zero missing figures/fonts, zero unconverged rerun warnings, and quantifies `Overfull \hbox` (> `1.0pt`) and `Overfull \vbox` overflows with line numbers and pt excess.
  3. `verify-package`: Verifies deliverable `.tex`, optional `.pdf` header (`%PDF-`) and compile log, compact companion `latex_audit.json` (portable relative POSIX `sources[]` with verified SHA-256 digests and structured `uncertainties[]`), and optional contract-agnostic `result.json` strict JSON syntax.

## CLI Usage

```sh
# 1. Pre-compile static lint
python3 scripts/latex_audit.py audit-tex --tex example/main.tex.txt --bib example/refs.bib.txt

# 2. Post-compile log overflow & cross-ref gate
python3 scripts/latex_audit.py audit-compile-log --log example/compile_log.txt --blg example/bibtex_log.txt --max-overfull-pt 1.0

# 3. Package & SHA-256 provenance verification
python3 scripts/latex_audit.py verify-package \
  --tex example/main.tex.txt \
  --bib example/refs.bib.txt \
  --log example/compile_log.txt \
  --blg example/bibtex_log.txt \
  --audit-json example/latex_audit.json \
  --root example
```

## Example Directory
`example/` is a self-contained synthetic publication-grade manuscript (`main.tex`, `refs.bib`, `compile_log.txt`, `bibtex_log.txt`, and `latex_audit.json` with verified SHA-256 digests) demonstrating clean pass across all three gates. It is not an official benchmark case; real runs must read `/input/case.json`, `task.md`, and provided templates.

## References & Boundaries
- [SKILL.md](SKILL.md): Core workflow and gating instructions.
- [references/typography-and-build.md](references/typography-and-build.md): Publication typography checklist (`booktabs`, `siunitx`, `microtype`, `cleveref`, `[htbp]` floats, wide-table recipes, CJK/Unicode engine selection, multi-pass build commands).
- Pure Python 3.9+ stdlib; zero third-party packages or network calls. TeX engines (`pdflatex`/`xelatex`/`lualatex`/`latexmk`/`tectonic`) are used from the local execution environment when available; when absent, clean verified `.tex` plus explicit `uncertainties[]` are delivered without claiming PDF compilation success.
