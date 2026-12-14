# Publication-Grade LaTeX Authoring, Compilation & Visual Audit (R6)

Standalone skill (`SKILL.md`), domain typography/template guide (`references/typography-and-build.md`), and pure Python 3.9+ stdlib auditing CLI (`scripts/latex_audit.py`) for authoring, typesetting, compiling, visually inspecting, and verifying publication-grade LaTeX manuscripts.

## Key Upgrades in R6
- **Harbor-Safe Absolute CLI Paths**: All skill commands invoke `python3 /skills/weekly-skill/scripts/latex_audit.py` so they work from any working directory (`/app/work`, `/tmp`, etc.).
- **Contract-Friendly, Non-Blocking-by-Default Auditor**: Every subcommand exits `0` by default with structured `{status, errors, warnings, summary}` JSON (use `--strict` in CI/tests for non-zero exit on errors). `verify-package` works standalone on `.tex` + `.log` + `.pdf` + native `result.json` without forcing a private `latex_audit.json`, accepts `/input/...` and `/app/...` paths alongside relative POSIX paths, accepts plain-string or object `sources[]`/`uncertainties[]`, and treats `sha256` digests as optional (verified whenever declared).
- **Deep Academic Typesetting & Template Preservation**:
  - Template-class preservation (`IEEEtran`, `llncs`, `acmart`, `elsarticle`, `neurips_*`, `mdpi`, `svjour3`, `ctexart`), `--expected-class` verification, and `geometry` override warnings on locked journal classes.
  - Multi-file `\input`/`\include` label discovery, `\label`-before-`\caption` detection, deprecated `eqnarray` warning, and `siunitx` v3/v2 compatibility guidance.
  - CJK font discovery (`fc-list :lang=zh`), multi-pass compilation + visual PDF rendering (`pdfinfo`/`pdftotext`/`pdftoppm`), and clean-room recipient rebuild verification.

## CLI Usage

```sh
# 1. Pre-compile static lint (non-blocking by default; add --strict for CI)
python3 /skills/weekly-skill/scripts/latex_audit.py audit-tex \
  --tex /skills/weekly-skill/example/main.tex.txt \
  --bib /skills/weekly-skill/example/refs.bib.txt

# 2. Post-compile log overflow, font/glyph & cross-ref gate
python3 /skills/weekly-skill/scripts/latex_audit.py audit-compile-log \
  --log /skills/weekly-skill/example/compile_log.txt \
  --blg /skills/weekly-skill/example/bibtex_log.txt \
  --max-overfull-pt 1.0

# 3. Contract-friendly package verification (standalone or with native result.json)
python3 /skills/weekly-skill/scripts/latex_audit.py verify-package \
  --tex /skills/weekly-skill/example/main.tex.txt \
  --bib /skills/weekly-skill/example/refs.bib.txt \
  --log /skills/weekly-skill/example/compile_log.txt \
  --blg /skills/weekly-skill/example/bibtex_log.txt \
  --result-json /skills/weekly-skill/example/result.json \
  --root /skills/weekly-skill/example
```

## Example Directory
`example/` contains a self-contained synthetic manuscript (`main.tex.txt`, `refs.bib.txt`, `compile_log.txt`, `bibtex_log.txt`, and `result.json`) demonstrating clean pass across all three gates. It is an interface example only; real runs must read `/input/case.json`, `task.md`, and provided templates.

## Boundaries
- Pure Python 3.9+ stdlib; zero third-party packages or network calls.
- Text-only skill bundle (`.md`, `.py`, `.json`, `.txt` only; zero binaries or symlinks).
- TeX engines (`pdflatex`/`xelatex`/`lualatex`/`latexmk`) and poppler tools (`pdfinfo`/`pdftotext`/`pdftoppm`) are used from the local environment when installed; when absent, verified `.tex` and explicit `uncertainties` are delivered without claiming PDF compilation success.
