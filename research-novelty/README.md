# Research Topic Selection & Novelty Evaluation Skill

A deterministic, evidence-grounded Agent Skill for **Research Topic Selection & Novelty Evaluation** (`科研选题与创新性评估`).

## Overview
This skill converts an ambiguous research idea plus a provided prior-art corpus into an auditable, decision-ready evaluation covering:
1. **Falsifiable research problem formulation** (object, variables, baselines, testable hypothesis, falsification criteria).
2. **Prior-art overlap & comparison matrix** (task, method, data, metrics, conclusions, locators, non-comparability notes).
3. **Conflicting-evidence log** (contradictory findings with exact source locators and methodological trade-offs).
4. **Corpus-bounded novelty & gap identification** (standardized taxonomy, explicit gap-to-citation mapping, zero unhedged absolute claims).
5. **Conditional feasibility & falsifiable Go/No-Go milestones** (tagged source-backed premises vs. explicit assumptions, concrete failure risks).
6. **Deterministic self-audit CLI** (`scripts/novelty_audit.py`) enforcing citation grounding, anti-overclaim rules, and honest `partial`/`insufficient_evidence` status reporting.

## Directory Layout
```text
.
├── SKILL.md                  # Agent execution workflow and Harbor runtime contract
├── README.md                 # Documentation, CLI usage, scope, and self-check guide
├── references/
│   └── scorecard.md          # Reusable rubric, novelty taxonomy, wording & milestone templates
├── scripts/
│   └── novelty_audit.py      # Pure Python 3 stdlib deterministic verification CLI
└── example/                  # Clearly marked SYNTHETIC end-to-end example
    ├── README.md
    ├── synthetic_corpus.jsonl
    ├── synthetic_assessment.json
    └── synthetic_result.json
```

## Requirements & Installation
- **Runtime:** Python 3.8+ standard library only (zero external packages, no network dependency).
- **Invocation path in Harbor:** `/skills/weekly-skill/scripts/novelty_audit.py`.

## CLI Usage (`scripts/novelty_audit.py`)

### 1. Inventory Prior-Art Corpus
Hashes the corpus (SHA-256), summarizes record counts, years, methods, missing-field rates, and flags small-N or narrow-year coverage limits.
```bash
python3 scripts/novelty_audit.py inventory-prior-art \
  --corpus example/synthetic_corpus.jsonl \
  --min-records 5
```

### 2. Verify Novelty Assessment
Checks that:
- Every cited prior-art ID exists in the corpus (rejects hallucinated IDs).
- Zero unhedged absolute novelty claims (`"first ever"`, `"no prior work exists"`, `"zero prior work"`, `"全球首次"`, `"空白"`, `"尚无人研究"`, etc.) appear unless explicitly scoped to the observed corpus.
- Every novelty claim maps to an explicit `prior_art_gap` and cites compared prior-art IDs.
- Feasibility risks are explicitly stated.
```bash
python3 scripts/novelty_audit.py verify-novelty \
  --assessment example/synthetic_assessment.json \
  --corpus example/synthetic_corpus.jsonl
```

### 3. Verify Harbor `result.json`
Validates `case_id`, `status`, `sources`, `uncertainties`, checks for unhedged absolute claims, and enforces `partial` / `insufficient_evidence` whenever required prior-art/data slices are missing or `sources` is empty.
```bash
python3 scripts/novelty_audit.py verify-result \
  --result example/synthetic_result.json \
  --expected-case-id "SYNTH-CASE-001"
```

Exit codes: `0` = passed (`ok: true`), `1` = validation errors found (`ok: false`), `2` = CLI or file I/O error.

## Applicability, Boundaries & Failure Handling
- **Bounded scope:** Novelty judgments apply strictly to the provided corpus. Absence in the observed corpus is never equated with global absence.
- **No fabrication:** If source files are empty, unreadable, or missing required data slices, the workflow records exact errors in `uncertainties` and sets `status` to `partial`, `insufficient_evidence`, or `failed`.
- **Synthetic example disclaimer:** All files in `example/` are synthetic illustrations of the interface and workflow; they are not real benchmark cases or formal evaluation answers.
