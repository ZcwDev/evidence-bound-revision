# Scientific Literature Translation Protocol & Reference Guide

## 1. Glossary Schema & Locking Rules
Store locked terminology in `/app/work/glossary.json` (and include in `/app/output/result.json` under `glossary`):

```json
[
  {
    "source": "heterogeneous catalysis",
    "target": "多相催化",
    "locked": true,
    "case_sensitive": false,
    "aliases": ["heterogeneous catalytic"],
    "accepted_variants": [],
    "scope_sections": [],
    "evidence_para": "P001",
    "rationale": "Standard IUPAC/Chinese Chemical Society term across title, methods, and conclusions."
  }
]
```

- **Cross-Section Uniformity**: Once locked, the exact `target` string must be used consistently in title, abstract, body, table headers, figure captions, and conclusions.
- **Disambiguating Polysemes**: When a single source word has distinct domain meanings in different sections (e.g., *cell* = `细胞` in Biology vs. `电池` in Electrochemistry; *expression* = `表达` vs. `表达式`), create separate entries with `scope_sections` and explicit `rationale`.
- **Untranslatable Identifiers (Keep Verbatim)**:
  - DOIs (`10.1038/s41586-024-00001-x`), URLs, arXiv IDs, accession numbers (`GSE123456`, `PDB: 6VXX`).
  - Gene/protein symbols (`TP53`, `BRCA1`, `EGFR`), chemical formulas (`H2O2`, `LiFePO4`, `CO2`), IUPAC stereodescriptors (`(R)-`, `trans-`).
  - Software, model, dataset, and benchmark names (`PyTorch`, `AlphaFold2`, `ImageNet`, `BERT`).
  - Author surnames in citations (`Smith et al., 2023` -> `Smith 等，2023` or `(Smith et al., 2023)`).

## 2. Epistemic Hedging, Negation & Logical Connector Mapping (EN ↔ ZH)

| Category | Source (EN) | Faithful Target (ZH) | Forbidden Distortion |
|---|---|---|---|
| Epistemic hedging | `may`, `might`, `could` | `可能`、`或许` | `必然`、`肯定会` |
| Tentative inference | `suggests`, `appears to`, `indicates` | `提示`、`表明可能`、`似乎` | `证明了`、`证实了`、`确凿证明` |
| Associational claim | `is associated with`, `correlates with` | `与……相关`、`与……存在关联` | `导致了`、`直接引起` |
| Statistical negation | `no significant difference (p = 0.42)` | `无显著差异（p = 0.42）` | Dropping `无`/`不` or changing `0.42` |
| Failed / null result | `failed to detect`, `did not observe` | `未能检测到`、`未观察到` | `检测到`、`观察到` |
| Concessive connector | `although`, `whereas`, `despite` | `尽管`、`而`、`尽管存在` | Replacing with `因为`/`因此` |
| Conditional scope | `only when`, `under 4 °C`, `unless` | `仅当……时`、`在 4 °C 条件下`、`除非` | Dropping scope restriction |

## 3. Math, Units, Citations & Structural Integrity
- **Numbers & Units**: Never round (`0.0034` ≠ `0.003`), never silently convert units (`37 °C` ≠ `310 K`, `50 μM` ≠ `0.05 mM`), and never introduce quantitative claims absent from the source paragraph.
- **Equations & LaTeX**: Keep `$...$`, `$$...$$`, `\(...\)`, `\[...\]`, macros (`\frac`, `\sum`, `\int`, `\nabla`, `\alpha`), subscripts/superscripts, and equation numbers intact.
- **Cross-References**: Map `Fig. 2a` -> `图2a` (or `Fig. 2a`), `Table 1` -> `表1`, `Eq. (4)` -> `式(4)` while preserving the exact numbering and sub-panel letters.
- **Citations**: Keep `[1]`, `[2, 5–7]`, `(Smith et al., 2023)` exact; never renumber, drop, or merge citations.

## 4. Exception Handling Matrix

| Failure / Edge Mode | Required Action | Marker & Status |
|---|---|---|
| PDF missing text layer / scanned / OCR-garbled spans | Render via `pdftoppm -png -r 200`, run `tesseract` or inspect visually; never fabricate text | `[UNREADABLE / MISSING IN SOURCE]` (or `[ILLEGIBLE]`) + `status: "partial"` |
| Image-only equation or table | Keep caption & numbering; transcribe only clearly readable items | `[IMAGE_EQUATION_UNVERIFIED]` / `[IMAGE_TABLE_UNVERIFIED]` |
| Ambiguous polysemy or OCR corruption | Give context-best rendering + candidate alternatives + rationale | `[UNCERTAIN]` + entry in `uncertainties[]` |
| Unparseable or truncated bibliography | Keep raw string verbatim; never invent DOI/year/authors | `[REF_UNPARSED]` + entry in `uncertainties[]` |
| Mixed-language source paragraph | Translate target-scope prose; preserve embedded quotes/identifiers | Note language switch in `rationale` |

## 5. Auditor Error Codes (Hard Scientific/Fidelity Failures)
- `PARAGRAPH_OMISSION`: Missing source segment, numbering gap, or empty target for non-exempt source.
- `PARAGRAPH_DUPLICATION`: Identical target text duplicated across distinct source paragraphs.
- `UNTRANSLATED_RESIDUAL`: Prose paragraph left untranslated in source language.
- `NUMERIC_UNIT_DRIFT`: Dropped or altered number, negative sign, inequality (`<`, `>`, `≤`, `≥`, `±`, `~`), statistical value (`p`, `n`), percentage, scientific notation, or SI unit (including case-sensitive `mS`, `mW`/`MW`, `meV`/`MeV`, `K`, `V`).
- `HALLUCINATED_NUMERIC_CLAIM`: Target introduces quantitative decimal/percent/unit number absent from source.
- `SYMBOL_FORMULA_DRIFT`: Chemical formula (`Li6PS5Cl`, `H2O2`, `CO₂`) or gene/protein symbol (`TP53`, `BRCA1`) dropped or mutated.
- `CITATION_DRIFT`: Dropped or altered numeric citation, author-year/multi-citation, or Fig./Table/Eq. reference.
- `LATEX_MATH_DRIFT`: Unbalanced `$` delimiters or dropped/corrupted LaTeX math macros.
- `GLOSSARY_VIOLATION`: Locked glossary term missing its canonical translation or conflicting unscoped glossary entries.
- `NEGATION_POLARITY_FLIP`: Explicit negation dropped (not masked by benign `不` compounds like `不同`) or spurious strong negation injected.
- `MODALITY_HEDGING_FLIP`: Cautious hedging upgraded to absolute proof/causality.
- `DISHONEST_STATUS`: Top-level `status` claims completion (`completed`/`success`) despite `[UNREADABLE / MISSING IN SOURCE]` or partial segments.
- `SHA256_MISMATCH`: Declared `sources[].sha256` disagrees with the actual local file digest.
- Advisory warnings (non-blocking): `META_COMMENTARY_LEAK`, `REDUNDANT_RESULT_DUPLICATION`, `ABSOLUTE_HOST_PATH_LEAK`, `UNDECLARED_UNCERTAINTY_MARKERS`.
