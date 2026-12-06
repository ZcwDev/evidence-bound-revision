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

Canonicalizes patent publication numbers (`<CC><SERIAL><KIND>`) and DOIs, merges exact duplicates while preserving full provenance and metadata (`title`, `cpc`/`ipc`, `filing_date`), builds structured family clusters without collapsing distinct kind codes, emits zero duplicate alias keys, and flags kind-code or date conflicts.

```bash
python3 scripts/patent_search_audit.py dedup-patents \
  --records example/sample_records.json \
  --out /tmp/dedup_report.json
```

Pass `--strict` to exit with code `1` whenever any kind-code, date, or family conflict is detected.

### 2. Verify Screening & Coverage (`verify-screening`)

Checks planned query and IPC/CPC coverage, emits quantitative `query_coverage` (`completed_count`, `required_count`, `coverage_ratio`, `complete`), enforces preserved patent metadata (`title`, `cpc`/`ipc`, `filing_date`) in `final_prior_art`, rejects duplicate alias keys and ungrounded `access_tier` labels, blocks excluded/irrelevant/expired records from `final_prior_art`, and flags failed or timed-out sources.

```bash
python3 scripts/patent_search_audit.py verify-screening \
  --plan example/sample_plan.json \
  --results example/sample_screening.json \
  --out /tmp/screening_audit.json
```

### 3. Verify Final Harbor Result (`verify-result`)

Validates `case_id`, `status`, portable relative `sources` with 64-hex `sha256` digests, quantitative `query_coverage`, structured typed `uncertainties` (`{id, category, severity, affected_ids, description}` — rejecting plain strings), preserved `title`/`cpc`/`ipc`/`filing_date` in both `families[].members` and `final_prior_art`, absence of duplicate alias keys and ungrounded `access_tier` labels, and honest `status: "partial"` whenever any source, query, or official legal-status check is incomplete.

```bash
python3 scripts/patent_search_audit.py verify-result \
  --result example/sample_result.json \
  --out /tmp/result_audit.json
```

## Source Provenance & Authorization Rules

- Record observed source `status` (`ok`, `offline`, `timeout`, `rate_limited`, `paywalled`, `unavailable`) and `query_date` (or `null` if omitted in inputs).
- Do **not** invent ungrounded `access_tier` (`green`/`yellow`/`red`) labels absent from input metadata.
- Every accessed local/input source must use a **portable relative `path`** (no leading `/`, `~`, drive letters, or `..`) and a **64-character lowercase hex `sha256`** digest.
- Never bypass paywalls, scrape login-gated commercial databases, or fabricate missing registry data.

## Scope & Limitations

- Focuses on reproducible search scoping, identifier normalization, family/kind-code disambiguation, legal-status provenance, structured uncertainty tracking, and technical literature alignment.
- Does **not** perform patent drafting, infringement determination, freedom-to-operate (FTO) legal opinions, or patent valuation.
- Never fabricates missing registry data, claim text, or exhaustive patent families from partial local links.
