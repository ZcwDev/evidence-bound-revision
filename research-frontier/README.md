# Research Frontier & Trend Analysis Skill (`research-frontier-trend-analysis`)

A competition-grade, zero-dependency Skill for verifiable **Research Frontier & Trend Analysis** (`研究前沿与趋势分析`). It pairs a structured analytical workflow (`SKILL.md`) with a deterministic Python 3 stdlib auditor (`scripts/trend_audit.py`) to prevent common LLM literature-review failure modes: invented counts, missing-year interpolation, terminology-drift confusion, citation-only representative selection, ungrounded gap claims, and dishonest `"complete"` statuses on incomplete corpora.

## Contents

| Path | Purpose |
|---|---|
| `SKILL.md` | Agent-facing skill specification and Harbor execution workflow |
| `scripts/trend_audit.py` | Pure Python 3 stdlib CLI for deterministic trend stats, claim verification, and result contract auditing |
| `references/scorecard.md` | Pre-delivery self-audit checklist mapped to the evaluation rubric |
| `example/` | Clearly labeled **synthetic** walkthrough (`synthetic_corpus.jsonl`, `synthetic_claims.json`, `synthetic_result.json`, `README.md`) |

## Requirements

- Python 3.9+ (standard library only; no `pip install` or network access required).

## CLI Reference (`scripts/trend_audit.py`)

### 1. `compute-trends`
Computes exact per-year and per-cluster/topic counts, time-window shares, YoY deltas/growth rates, small-sample warnings (`n < 5` by default), missing-year/metadata lists, and the corpus SHA-256 digest without inventing missing years or counts.

```bash
python3 scripts/trend_audit.py compute-trends \
  --corpus example/synthetic_corpus.jsonl \
  --window-size 2 \
  --small-n 5
```

**Supported corpus formats**:
- JSONL (one JSON object per line)
- JSON array of record objects
- JSON object containing a list under `records`, `items`, `documents`, `papers`, `corpus`, or `data`

**Recognized record fields**:
- ID: `record_id` (or `id`, `doc_id`, `paper_id`, `source_id`)
- Exclusion: `excluded: true`, `included: false`, or `screening_status` in `{excluded, rejected, dropped, filtered_out, out_of_scope}`
- Year: `year` (or `pub_year`, `publication_year`, or 4-digit year parsed from `date`/`published_date`)
- Cluster/Topic: `cluster` / `clusters` / `topic` / `topics` / `theme` / `themes` / `subfield`
- Date basis: `date_basis` / `version_type` / `pub_type`

### 2. `verify-claims`
Verifies that every cited `record_id` exists in the corpus, rejects excluded or fabricated IDs, checks quantitative trend metrics (`total_included_records`, `year_count`, `year_share`, `yoy_delta`, `yoy_growth_rate`, `cluster_count`, `cluster_share`, `cluster_year_count`, `window_count`) against recomputed corpus statistics, and flags unsupported YoY claims across missing calendar years.

```bash
python3 scripts/trend_audit.py verify-claims \
  --claims example/synthetic_claims.json \
  --corpus example/synthetic_corpus.jsonl
```

Exit code is `0` when `ok: true` and `1` when any integrity error is detected.

### 3. `verify-result`
Validates `/app/output/result.json` for required provenance fields (`case_id`, `status`, `sources`, `uncertainties`), optionally cross-checks source `record_id`s against `--corpus`, blocks global-completeness/completed-experiment overclaims, and **enforces `status` in `{"partial", "insufficient_evidence"}` whenever missing time windows, corpora, or metadata are recorded**.

```bash
python3 scripts/trend_audit.py verify-result \
  --result example/synthetic_result.json \
  --corpus example/synthetic_corpus.jsonl
```

Exit code is `0` when `ok: true` and `1` when any contract violation is detected.

## Scope & Boundaries

- **Applicable**: Bounded literature corpora (JSON/JSONL/CSV/PDF extracted records) requiring auditable temporal trends, topic evolution, stage-balanced representative works, and evidence-bounded research gaps.
- **Not Applicable**: Claiming global literature completeness or novelty without an exhaustive external index, forecasting future publication counts, or fabricating missing bibliographic metadata.
