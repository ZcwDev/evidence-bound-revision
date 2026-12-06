# Research Topic Selection & Novelty Evaluation Skill (r2)

A deterministic, evidence-grounded Agent Skill for **Research Topic Selection & Novelty Evaluation** (`科研选题与创新性评估`).

## Overview
Converts a research proposal plus a bounded prior-art corpus into an auditable, single-schema Harbor `result.json` covering:
1. **Falsifiable problem definition** (`problem_definition`: object, variables, baselines, hypothesis, falsification criteria).
2. **Canonical overlap matrix & conflicting evidence** (`overlap_matrix`, `conflicting_evidence` — zero duplicate alias arrays).
3. **Corpus-bounded novelty assessment** (`novelty_assessment.claims` mapped to documented gaps & corpus IDs; strict EN/ZH anti-overclaim enforcement).
4. **Conditional feasibility & Go/No-Go milestones** (`feasibility.premises`, `feasibility.risks`, `feasibility.milestones`).
5. **Uniform provenance & typed uncertainties** (`sources[]` with portable relative POSIX paths and verified 64-hex SHA-256 digests; structured `uncertainties[]` with `{id, category, severity, affected_ids, description}`).
6. **Deterministic self-audit CLI** (`scripts/novelty_audit.py`) enforcing all schema, provenance, anti-overclaim, and honest `partial` status gates.

## Directory Layout
```text
.
├── SKILL.md                  # Crisp 52-line execution workflow and hard schema gates
├── README.md                 # Documentation, CLI usage, and boundary guarantees
├── references/
│   └── scorecard.md          # Canonical schema rules, novelty taxonomy, EN/ZH wording guide
├── scripts/
│   └── novelty_audit.py      # Pure Python 3 stdlib deterministic verification CLI
└── example/                  # Clearly marked SYNTHETIC canonical end-to-end walkthrough
    ├── README.md
    ├── synthetic_corpus.jsonl
    ├── synthetic_assessment.json
    └── synthetic_result.json
```

## Requirements
- **Runtime:** Python 3.8+ standard library only (zero external packages, no network dependency).
- **Harbor path:** `/skills/weekly-skill/scripts/novelty_audit.py`.

## CLI Usage (`scripts/novelty_audit.py`)

### 1. Inventory Prior-Art Corpus
```bash
python3 scripts/novelty_audit.py inventory-prior-art \
  --corpus example/synthetic_corpus.jsonl \
  --min-records 5
```

### 2. Verify Novelty Assessment
Checks cited IDs against corpus, rejects redundant schema aliases, rejects global/unhedged EN & ZH absolute claims, verifies gap mapping, and checks feasibility risks.
```bash
python3 scripts/novelty_audit.py verify-novelty \
  --assessment example/synthetic_assessment.json \
  --corpus example/synthetic_corpus.jsonl
```

### 3. Verify Harbor `result.json`
Validates `case_id`, `status`, single canonical schema (rejecting duplicate `overlap_matrix`/`prior_art_matrix`, `novelty_assessment.claims`/`novelty_claims`, `feasibility.milestones`/`milestones`), uniform `sources[]` with portable relative POSIX paths and verified 64-hex SHA-256 digests, structured typed `uncertainties[]`, anti-overclaim rules, and honest `partial`/`insufficient_evidence` status.
```bash
python3 scripts/novelty_audit.py verify-result \
  --result example/synthetic_result.json \
  --expected-case-id "SYNTH-CASE-001" \
  --base-dir .
```

Exit codes: `0` = passed (`ok: true`), `1` = validation errors found (`ok: false`), `2` = CLI or file I/O error.

## Boundaries & Synthetic Example Disclaimer
- Novelty judgments apply strictly to the provided corpus; absence in the observed corpus never implies global primacy.
- All files under `example/` are synthetic illustrations of the canonical contract and CLI gates, not real benchmark cases.
