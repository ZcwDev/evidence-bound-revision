# Multi-Document Comparison & Synthesis (`multidoc-comparison-synthesis`)

A reusable scientific-reading Skill for comparing and synthesizing multiple research papers onto a unified common-field matrix with exact `source_document_id` + single-hash `paragraph_id` grounding, strict apples-to-apples comparability testing, consensus-vs-contradiction attribution, and deterministic anti-pooling auditing.

## Overview

Designed for multi-document scientific reading tasks (typically 2–10+ papers on a shared research question), this Skill addresses five core failure modes:

1. **Alignment (`对得齐`)**: Maps every paper onto a uniform 7-group common-field schema (study object/task, data/sample/denominator, method & baseline, experimental conditions and resource/compute `budget`, evaluation metrics & units, main conclusions & effect direction, explicit limitations).
2. **Locator integrity (`查得回`)**: Every cell carries `source_document_id` plus a resolvable ground. Reported cells use one single-hash anchor such as `paper_a_zhang2023.md#L4` in `paragraph_id` and `locator`; a line range belongs in `supporting_locators[]`, not in `paragraph_id`. `not_reported` cells set `paragraph_id: null` and carry `locator: full_document_searched: not_reported`, `full_document_searched: true`, `document_scope`, `absence_scope` and `checked_lines`; a phrase is never written into `paragraph_id`. When the author states the absence on a real line, `paragraph_id` and `locator` name that line instead, the whole-document fields stay, and the quote must sit verbatim on the cited line.
3. **Attribution accuracy (`填得准`)**: Binds every cell value to its own quote on its own cited line, and forbids qualifiers the source does not contain (invented sample origins, suppliers, "purchased vs synthesized" claims). Unreported dimensions stay `not_reported`, never `0` or a borrowed value.
4. **Comparability & conflict explanation (`说得清`)**: Tests pairwise comparability across `task`, `metric`, `units`, `material`, `pollutant`/`dye`, `dataset`/`population`/`denominator`, `budget`, fit/measurement basis and physical conditions. Partitions papers into `comparable_subsets[]` and `noncomparable_items[]`, forbids silent pooling, and classifies cross-document findings as `consensus`, `conditional_divergence`, `contradiction`, or `unattributable_conflict`.
5. **Reproducibility & non-duplication**: Detailed verdicts live once in `evidence_synthesis.verdicts`; a top-level `syntheses` block is only a short index. Multi-convention sensitivity bounds (e.g. ln σ vs ln σT) are reported per convention, with any combined range explicitly labelled an envelope rather than a single-model interval.

## Package Structure

- `SKILL.md` — Core Skill instructions loaded at `/skills/weekly-skill/SKILL.md`.
- `scripts/multidoc_audit.py` — Pure Python 3.9+ standard-library CLI (`inventory` and `audit`). Zero external dependencies.
- `references/scorecard.md` — Unified 7-group field dictionary, comparability matrix, conflict attribution taxonomy, and self-audit rubric.
- `example/README.md` — Synthetic end-to-end walkthrough (marked explicitly as synthetic; never substitutes for real evaluation cases).
- `example/minimal/` — Runnable example with two synthetic source files, `result.json`, and expected audit output.

### Minimal Local Example

From the extracted Skill root, run the audit on the two synthetic papers and compare the output with `example/minimal/expected-audit.json`.

```bash
python3 scripts/multidoc_audit.py audit --strict \
  --result example/minimal/result.json --corpus-dir example/minimal/input
```

## Requirements & Invocation

- **Runtime**: Python 3.9+ (standard library only; no `pip install` needed).
- **Paths in Harbor**: Always invoke via `/skills/weekly-skill/scripts/multidoc_audit.py` so commands work regardless of `cwd` (`/app/work`, `/tmp`, etc.).

### 1. Corpus Inventory

```bash
python3 /skills/weekly-skill/scripts/multidoc_audit.py inventory \
  --root /input \
  --out /app/work/inventory.json
```

Scans `/input` (and `/input/comparison-workorder.json` when present), computes SHA-256 digests, checks file readability (`.txt`, `.md`, `.json`, `.csv`, `.docx`, `.pdf`), and counts paragraphs without silently skipping unreadable files.

### 2. Contract-Friendly Result Audit

```bash
python3 /skills/weekly-skill/scripts/multidoc_audit.py audit \
  --result /app/output/result.json \
  --corpus-dir /input
```

- **Non-blocking by default**: Exits `0` with structured JSON containing `ok`, `errors[]`, `warnings[]`, and `summary`. Pass `--strict` in CI/unit tests to exit `1` when errors are present.
- **Native `output_contract` compatible**: Preserves all native contract fields verbatim; accepts `/input/...`, `/app/...`, and relative paths; accepts plain-string or object `sources[]` and `uncertainties[]`; verifies `sha256` digests when declared without failing when omitted.

### Hard Errors Checked by `multidoc_audit.py`

| Error Code | What It Catches |
|---|---|
| `DOC_COVERAGE_MISSING` | Corpus or workorder document silently dropped from matrix and triage |
| `SINGLE_PAPER_SUMMARY` | Only 1 document compared when ≥ 2 readable corpus documents exist |
| `MATRIX_DIMENSION_DRIFT` | Inconsistent comparison columns across included paper rows |
| `SILENT_ZERO_FILL` | Unreported cell filled with `0`/`0.0`/`0%` instead of `"not_reported"` |
| `MISSING_LOCATOR` | Reported value or evidence card missing `paragraph_id`/page/section/table locator |
| `MISSING_ABSENCE_LOCATOR` | `not_reported` cell lacks an absence locator and `full_document_searched: true` / `checked_lines` evidence |
| `SPURIOUS_NOT_REPORTED_LOCATOR` | `not_reported` cell given a single-line/section locator where the value cannot exist |
| `ABSENCE_QUOTE_WITHOUT_ANCHOR` | `not_reported` cell embeds an author quote but leaves `paragraph_id: null`; the quote has no resolvable anchor |
| `ABSENCE_AUTHOR_ANCHOR_UNRESOLVED` | Author-statement absence cell whose `paragraph_id` and `author_statement_locator` name different lines, or whose quote does not appear on the cited line, or which drops the whole-document evidence |
| `CROSS_DOC_MISATTRIBUTION` | Verbatim quote or distinctive number absent from attributed paper but present in another corpus paper |
| `INVALID_UNIT_CONVERSION` | A claimed conversion cannot connect the participating studies' reported units using exact equalities of dimension and scale |
| `SILENT_POOLING_INCOMPARABLE` | Quantitative pooling/averaging across papers with mismatched task, metric, units without validated conversion, material, pollutant/dye, dataset, denominator, or budget |
| `UNSURFACED_CONTRADICTION` | Opposite effect directions on the same task/metric with no contradiction/divergence synthesis or uncertainty entry |
| `DISHONEST_COMPLETE_STATUS` | `status="complete"` despite unreadable documents, blocking uncertainties, unattributable conflicts, or ≥ 40% unreported cells |
| `SHA256_MISMATCH` | Declared SHA-256 digest does not match actual file bytes |
| `PLACEHOLDER_VALUE` | Unfinished `TBD`/`TODO`/`FIXME`/`PLACEHOLDER`/`???` strings |

### Warnings (non-blocking, delivered as fixes)

| Warning Code | What It Flags |
|---|---|
| `LOCATOR_SYNTAX_MALFORMED` | `paragraph_id` with a doubled hash before the line marker, or with no `#L<k>` / absence anchor |
| `ABSENCE_PHRASE_IN_PARAGRAPH_ID` | `not_reported` cell puts a whole-document phrase in `paragraph_id` instead of `null` + `full_document_searched` |
| `UNQUOTED_VALUE_QUALIFIER` | A value qualifier (sample origin, supplier, purchased vs synthesized) that is absent from its own quote |
| `DUPLICATE_SYNTHESIS_BLOCK` | `syntheses` is a verbatim duplicate of `evidence_synthesis.verdicts` |
| `UNSURFACED_FIT_BASIS_GAP` | Unspecified fit/measurement basis not logged in `uncertainties[]` |
| `NONCOMPARABLE_WITH_COMPLETE_STATUS` | Noncomparable items exist while `status="complete"` |

## Scope, Limitations & Exception Handling

- **Unit conversion**: Use positive numerical equalities such as `1 mg/L = 1 µg/mL` or `1 m = 1000 mm`. Use a list of equalities to connect three or more unit labels. Symbols are case-sensitive. The audit supports common multiplicative SI units, prefixes, mass/volume expressions and integer powers such as `cm^-1`. Express multiple denominator factors with explicit negative powers, such as `m*s^-1*kg^-1`. Keep unknown and affine scales separate and document the limit. Validating units leaves the sources' measurements and all other comparability checks in place.
- **PDF / Figure Extraction**: `multidoc_audit.py` uses pure stdlib for deterministic auditing; during execution, extract dense PDFs/tables/figures with preinstalled `pdftotext`, `pypdf`, or OCR tools into `/app/work` before populating `result.json`.
- **Edge Cases**: Explicitly triage `duplicate_version` (link preprint & journal versions instead of double-counting), `out_of_scope` (record exclusion reason), `unreadable` (corrupted PDF/table), and `unattributable_conflict` (record in `uncertainties[]` and downgrade `status` to `"partial"` or `"insufficient_evidence"`).
- **Report hygiene**: the human-readable report is self-contained. It states cell counts, locators and interval conventions directly; it does not explain the auditor's internal parsing rules.
