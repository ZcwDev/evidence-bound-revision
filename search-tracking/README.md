# Latest Literature Discovery & Tracking Skill

Reproducible literature tracking workflow and pure Python 3 stdlib audit CLI for `challenge-1e85736f` ("最新文献发现与追踪").

## Overview

This Skill package separates **latest literature discovery and incremental tracking** from one-off keyword search:
- **Exact date-window filtering**: Strictly separates `publication_date`, `preprint_posted_date`, and `indexing_date`, enforces integer `year` and ISO date hygiene, checks window continuity against `previous_window_end`, and blocks undisclosed delayed-indexing old papers from masquerading as `new`.
- **Preprint-to-journal version linking**: Canonicalizes DOIs, arXiv IDs (root + version number), PMIDs, and normalized title + first author, linking preprints, revisions, errata, and peer-reviewed publications into one canonical work with a full `version_chain` and zero double-counting.
- **Deterministic baseline delta**: Classifies every canonical work into `new`, `updated`, `already_known` (`suppress_alert: true`), or `retracted_or_withdrawn`.
- **Failed-feed & conflict disclosure**: Enforces structured typed `uncertainties`, portable relative POSIX `sources` with SHA-256 digests, conflict-aware `verification_status`, and honest `partial` reporting.

## Requirements

- Python 3.10+ standard library only (zero third-party dependencies).

## CLI Reference (`scripts/tracking_audit.py`)

### 1. `dedup-delta`
Deduplicate a current snapshot, link preprint-to-journal versions, and compute deterministic delta against a baseline snapshot:

```bash
python3 scripts/tracking_audit.py dedup-delta \
  --baseline /app/work/baseline.json \
  --current /app/work/current.json \
  --out /app/work/delta_report.json
```

Optional flags:
- `--strict`: Exit non-zero if conflicts exist or `--baseline` is omitted.

### 2. `verify-window`
Verify exact date-window filtering, continuity against `previous_window_end`, delayed-indexing backfill disclosures, integer year/date hygiene, and feed statuses:

```bash
python3 scripts/tracking_audit.py verify-window \
  --window /app/work/window.json \
  --records /app/work/delta_report.json \
  --out /app/work/window_audit.json
```

### 3. `verify-result`
Audit final Harbor `/app/output/result.json` for schema completeness, portable SHA-256 `sources`, structured typed `uncertainties`, integer dates/years, conflict-aware `verification_status`, and honest `partial` enforcement:

```bash
python3 scripts/tracking_audit.py verify-result \
  --result /app/output/result.json \
  --root /input \
  --out /app/work/result_audit.json
```

## Key Schemas

### Structured `uncertainties` Entry
```json
{
  "id": "unc-feed-arxiv-01",
  "category": "rate_limited",
  "severity": "high",
  "affected_ids": ["feed-arxiv-cs"],
  "description": "arXiv API returned HTTP 429 during window fetch; partial snapshot retained."
}
```
Allowed `category` values: `failed_feed`, `rate_limited`, `missing_date`, `date_conflict`, `version_conflict`, `delayed_indexing`, `retraction_alert`, `missing_baseline`, `snapshot_boundary`, `metadata_gap`, `window_drift`, `other`.

Allowed `severity` values: `low`, `medium`, `high`, `blocking`.

### Portable `sources` Entry
```json
{
  "path": "sample_current.json",
  "status": "readable",
  "sha256": "<64-hex-lowercase-sha256>"
}
```

## Limitations & Scope Boundaries

- Does not perform unauthorized scraping, paywall bypass, or live global completeness claims outside provided/authorized feeds.
- Alerts and delta summaries are tracking outputs, not scientific conclusions or full-text peer review.
- See [example/README.md](example/README.md) for a clearly labeled synthetic walkthrough.
