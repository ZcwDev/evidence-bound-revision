# Latest Literature Discovery & Tracking Skill (R2)

Reproducible literature tracking workflow and pure Python 3.9+ stdlib 3-gate audit CLI for `challenge-1e85736f` ("最新文献发现与追踪").

## Overview

This Skill package separates **latest literature discovery and incremental tracking** from one-off keyword search:
- **Single-canonical schema**: Emits one canonical item list (`delta_records`), one feed list (`feed_status`), and one window summary (`window_summary`) — strictly forbidding redundant alias arrays (`delta_records` + `canonical_works` or `feed_status` + `feeds`).
- **Exact date-window filtering & explicit `window_status`**: Separates `publication_date`, `preprint_posted_date`, and `indexing_date`, enforces strict integer `year`, checks continuity against `previous_window_end`, assigns explicit `window_status` (`in_window`, `out_of_window`, `delayed_indexing_backfill`, `unbounded`, `missing_date`) to every record, and blocks undisclosed delayed-indexing old papers from masquerading as `new`.
- **Preprint-to-journal linking & integer `version_num`**: Canonicalizes DOIs, arXiv IDs (root + integer version), PMIDs, and normalized title + first author, linking preprints, revisions, errata, and peer-reviewed publications into one canonical work with explicit integer `version_num >= 1` and full baseline-to-current `version_chain`.
- **Deterministic 4-state baseline delta**: Classifies every canonical work into `new`, `updated`, `already_known` (`suppress_alert: true`), or `retracted_or_withdrawn` (`suppress_alert: false`).
- **Failed-feed & conflict disclosure**: Enforces 7-field typed `uncertainties[]` (including strict integer/null `http_status` and actionable `recommended_action`), portable relative POSIX `sources[]` with directory prefix and verified 64-hex SHA-256 digests, and honest `partial` / `insufficient_evidence` reporting.

## Requirements

- Python 3.9+ standard library only (zero third-party dependencies).

## CLI Reference (`scripts/tracking_audit.py`)

### 1. `dedup-delta`
Deduplicate a current snapshot, link preprint-to-journal versions with monotonic integer `version_num`, preserve full baseline-to-current `version_chain`, and compute deterministic delta:

```bash
python3 scripts/tracking_audit.py dedup-delta \
  --baseline /app/work/baseline.json \
  --current /app/work/current.json \
  --out /app/work/delta_report.json
```

Optional flags:
- `--strict`: Exit non-zero if chronological/date conflicts exist or `--baseline` is omitted.

### 2. `verify-window`
Verify exact date-window bounds, continuity against `previous_window_end`, explicit per-record `window_status`, delayed-indexing backfill disclosures, integer year/date hygiene, and feed HTTP statuses:

```bash
python3 scripts/tracking_audit.py verify-window \
  --window /app/work/window.json \
  --records /app/work/delta_report.json \
  --out /app/work/window_audit.json
```

### 3. `verify-result`
Audit final Harbor `/app/output/result.json` for single-canonical schema (zero redundant alias arrays), explicit integer `version_num`, explicit `window_status`, portable POSIX SHA-256 `sources[]`, 7-field typed `uncertainties[]`, conflict-aware `verification_status`, and honest `partial` / `insufficient_evidence` enforcement:

```bash
python3 scripts/tracking_audit.py verify-result \
  --result /app/output/result.json \
  --root /input \
  --out /app/work/result_audit.json
```

## Key Canonical Schemas

### Structured `uncertainties[]` Entry (7 Required Fields)
```json
{
  "id": "unc-feed-arxiv-01",
  "category": "rate_limited",
  "severity": "high",
  "affected_ids": ["feed-arxiv"],
  "http_status": 429,
  "recommended_action": "Retry feed-arxiv with exponential backoff after Retry-After using the same idempotency_key.",
  "description": "feed-arxiv returned HTTP 429 during window fetch; preprint coverage is incomplete."
}
```
- `http_status`: Strict integer in `[100, 599]` or `null` (never a string like `"429"` or `"HTTP 429"`).
- `category`: `failed_feed`, `rate_limited`, `missing_date`, `date_conflict`, `version_conflict`, `delayed_indexing`, `retraction_alert`, `missing_baseline`, `snapshot_boundary`, `metadata_gap`, `window_drift`, `unbounded_window`, `other`.
- `severity`: `low`, `medium`, `high`, `blocking`.

### Portable `sources[]` Entry
```json
{
  "path": "example/sample_current.json",
  "status": "readable",
  "sha256": "<64-hex-lowercase-sha256>"
}
```
Paths must be relative POSIX paths with at least one directory segment (e.g., `inputs/baseline.json`, `example/sample_current.json`); bare filenames, leading `/`, Windows paths, `.` and `..` are rejected.

### Canonical `delta_records[]` Item Fields
Every item requires `canonical_id`, `dedup_key`, `delta_status`, explicit integer `version_num >= 1`, explicit `window_status` (`in_window`, `out_of_window`, `delayed_indexing_backfill`, `unbounded`, `missing_date`), integer `year`, separated ISO dates (`publication_date`, `preprint_posted_date`, `indexing_date`), and `suppress_alert`.

## Limitations & Scope Boundaries

- Does not perform unauthorized scraping, paywall bypass, or live global completeness claims outside provided/authorized feeds.
- Alerts and delta summaries are tracking outputs, not scientific conclusions or full-text peer review.
- See [example/README.md](example/README.md) for a clearly labeled synthetic walkthrough.
