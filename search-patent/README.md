# Patent & Technical Literature Search Skill

Competition-ready Skill for reproducible patent prior-art search, patent-family reconciliation, legal-status verification, and scientific/technical literature screening under authorized source boundaries.

## Requirements & Installation

- **Runtime**: Python 3.10+ (standard library only; zero third-party dependencies).
- **Files**: All resources are UTF-8 text files under this Skill directory. No external network credentials or private local files are required to run the audit CLI.

## Directory Layout

- `SKILL.md` — Core Skill instructions and 5-step operational workflow.
- `scripts/patent_search_audit.py` — Deterministic audit CLI with three subcommands.
- `references/scorecard.md` — Evaluation rubric alignment, domain pitfalls prevented, and pre-delivery checklist.
- `example/` — Clearly labeled synthetic demonstration inputs and outputs (not formal competition cases).

## CLI Usage

### 1. Deduplicate Patents & Technical Literature (`dedup-patents`)

Canonicalizes patent publication numbers (`<CC><SERIAL><KIND>`) and DOIs, merges exact duplicates while preserving full provenance, groups patent families without collapsing distinct publications/kind codes, and flags kind-code or date conflicts (`priority_date` vs. `filing_date` vs. `publication_date` vs. `grant_date`).

```bash
python3 scripts/patent_search_audit.py dedup-patents \
  --records example/sample_records.json \
  --out /tmp/dedup_report.json
```

Pass `--strict` to exit with code `1` whenever any kind-code, date, or family conflict is detected.

### 2. Verify Screening & Coverage (`verify-screening`)

Checks planned query and IPC/CPC coverage, blocks excluded/irrelevant/expired (when policy-disqualified) records from appearing in `final_prior_art`, enforces source/locator provenance, and flags failed or rate-limited sources.

```bash
python3 scripts/patent_search_audit.py verify-screening \
  --plan example/sample_plan.json \
  --results example/sample_screening.json \
  --out /tmp/screening_audit.json
```

### 3. Verify Final Harbor Result (`verify-result`)

Validates `case_id`, `status`, `sources`, and `uncertainties`, and enforces `status: "partial"` whenever any database or official legal-status check is unavailable or unverified.

```bash
python3 scripts/patent_search_audit.py verify-result \
  --result example/sample_result.json \
  --out /tmp/result_audit.json
```

## Source Authorization Tiers

| Tier | Description | Required Behavior |
|------|-------------|-------------------|
| **Green** | Provided local corpus/facsimiles or open official APIs | Query directly; log source, snapshot/version, and query date. |
| **Yellow** | Rate-limited or metadata-only public endpoints | Respect limits; log field truncation and snapshot lag. |
| **Red** | Paywalled, login-gated, or enterprise-restricted databases | Do NOT bypass or scrape; log `unavailable`/`paywalled` and downgrade `status` to `partial`. |

## Scope & Limitations

- Focuses on reproducible search scoping, identifier normalization, family/kind-code disambiguation, legal-status provenance, and technical literature alignment.
- Does **not** perform patent drafting, infringement determination, freedom-to-operate (FTO) legal opinions, or patent valuation.
- Never fabricates missing registry data, claim text, or exhaustive patent families from partial local links.
