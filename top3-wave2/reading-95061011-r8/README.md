# Multi-Document Comparison & Synthesis (`multidoc-comparison-synthesis`)

A reusable scientific-reading Skill for comparing and synthesizing multiple research papers onto a unified common-field matrix with exact `source_document_id` + `paragraph_id` grounding, strict apples-to-apples comparability testing, consensus-vs-contradiction attribution, and deterministic anti-pooling auditing.

## Overview

Designed for multi-document scientific reading tasks (typically 2–10+ papers on a shared research question), this Skill addresses four core failure modes:

1. **Alignment (`对得齐`)**: Maps every paper onto a uniform 7-group common-field schema (study object/task, data/sample/denominator, method & baseline, experimental conditions & budget, evaluation metrics & units, main conclusions & effect direction, explicit limitations).
2. **Attribution Accuracy (`填得准`)**: Binds every cell value to its own `source_document_id`, `paragraph_id`/page/table locator, units, and denominator—preventing cross-paper context bleed and silent zero-filling of unreported dimensions (`"not_reported"`).
3. **Comparability & Conflict Explanation (`说得清`)**: Tests pairwise comparability across `task`, `metric`, `units`, `material`, `pollutant`/`dye`, `dataset`/`population`/`denominator`, and `budget` before quantitative synthesis. Partitions papers into `comparable_subsets[]` and `noncomparable_items[]`, forbids silent pooling of unlike denominators/dyes/datasets, and classifies cross-document findings as `consensus`, `conditional_divergence`, `contradiction`, or `unattributable_conflict`.
4. **Reproducibility & Re-Audit (`查得回`)**: Every cell and synthesis claim traces back to exact source locators so others can spot-check, recompute, or append new papers without rebuilding the entire table.

## Package Structure

- `SKILL.md` — Core Skill instructions loaded at `/skills/weekly-skill/SKILL.md`.
- `scripts/multidoc_audit.py` — Pure Python 3.9+ standard-library CLI (`inventory` and `audit`). Zero external dependencies.
- `references/scorecard.md` — Unified 7-group field dictionary, 6-axis comparability matrix, conflict attribution taxonomy, and self-audit rubric.
- `example/README.md` — Synthetic end-to-end walkthrough (marked explicitly as synthetic; never substitutes for real evaluation cases).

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
| `CROSS_DOC_MISATTRIBUTION` | Verbatim quote or distinctive number absent from attributed paper but present in another corpus paper |
| `SILENT_POOLING_INCOMPARABLE` | Quantitative pooling/averaging across papers with mismatched task, metric, units (without explicit conversion), material, pollutant/dye, dataset, denominator, or budget |
| `UNSURFACED_CONTRADICTION` | Opposite effect directions on the same task/metric with no contradiction/divergence synthesis or uncertainty entry |
| `DISHONEST_COMPLETE_STATUS` | `status="complete"` despite unreadable documents, blocking uncertainties, unattributable conflicts, or ≥ 40% unreported cells |
| `SHA256_MISMATCH` | Declared SHA-256 digest does not match actual file bytes |
| `PLACEHOLDER_VALUE` | Unfinished `TBD`/`TODO`/`FIXME`/`PLACEHOLDER`/`???` strings |

## Scope, Limitations & Exception Handling

- **PDF / Figure Extraction**: `multidoc_audit.py` uses pure stdlib for deterministic auditing; during execution, extract dense PDFs/tables/figures with preinstalled `pdftotext`, `pypdf`, or OCR tools into `/app/work` before populating `result.json`.
- **Edge Cases**: Explicitly triage `duplicate_version` (link preprint & journal versions instead of double-counting), `out_of_scope` (record exclusion reason), `unreadable` (corrupted PDF/table), and `unattributable_conflict` (record in `uncertainties[]` and downgrade `status` to `"partial"` or `"insufficient_evidence"`).
