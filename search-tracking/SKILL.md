---
name: latest-literature-discovery-tracking
description: Reproducible latest literature discovery and incremental tracking with exact date-window filtering, preprint-to-journal version linking, baseline delta classification, failed-feed disclosure, and honest partial-status auditing.
---

# Latest Literature Discovery & Tracking Skill

Use this skill for ongoing scientific literature tracking across fixed time windows where every new discovery, version upgrade, suppression, and retraction alert must be reproducible against a prior baseline snapshot and auditable by an independent reviewer.

## Runtime & Source Boundaries

- **Inputs**: Read `/input/case.json`, `task.md`, baseline snapshots, and provided local source/API payloads directly. Never assume paper content or dates from filenames or topic labels.
- **Outputs & budget**: Write intermediate artifacts under `/app/work` and final `/app/output/result.json` (`case_id`, all `output_contract` fields, `status`, `sources`, `uncertainties`, delta/tracking logs). Respect the 64-request / 900s / 16384-token budget: emit an honest partial `result.json` early, then refine and audit.
- **No fabrication / no unauthorized scraping**: Never invent DOIs, arXiv IDs, dates, citations, or retraction statuses. Never claim live remote coverage or global latest-publication completeness when operating on organizer-local or degraded snapshots. Never present alerts as scientific conclusions.

## 5-Step Tracking Workflow

### 1. Lock Window, Timezone & Date-Basis Rules
1. Define exact window bounds `[window_start, window_end]` in ISO-8601 (`YYYY-MM-DD` or UTC timestamp) with explicit `timezone` and `previous_window_end` to verify continuity and prevent window drift.
2. Strictly separate three date fields for every record:
   - `publication_date`: peer-reviewed formal publication date.
   - `preprint_posted_date`: preprint posting or version date (e.g., arXiv/bioRxiv `v1`/`v2`).
   - `indexing_date`: database ingestion/indexing timestamp.
3. Keep `year` as an integer matching the primary date. Flag chronological inversions (`publication_date < preprint_posted_date`) and never push old papers with a recent `indexing_date` as `new` without labeling `delayed_indexing` backfill.

### 2. Canonicalize IDs & Link Preprint-to-Journal Versions
1. Normalize identifiers: lowercase bare DOI, arXiv root ID plus integer version (`2501.01234v2` -> root `2501.01234`, `v2`), PMID, and normalized title + first author.
2. Link preprints, revisions, errata, and peer-reviewed journal versions of the same work into one canonical cluster with a stable `dedup_key`.
3. Retain the highest-authority record (formal journal > latest preprint) as canonical while preserving the full `version_chain` and logging suppressed duplicates so the same study is never double-counted.

### 3. Compute Deterministic Delta Against Baseline
Compare the deduplicated current snapshot against the prior baseline watermark/snapshot and classify every canonical work into exactly one `delta_status`:
- `new`: First seen in the current window and absent from baseline.
- `updated`: Present in baseline, now upgraded (preprint -> formal journal, new preprint `vN`, erratum/corrigendum, or material metadata change).
- `already_known`: Present in baseline with no material change (suppress from new-discovery alerts; keep in audit log for idempotency).
- `retracted_or_withdrawn`: Retraction, withdrawal, or expression of concern (surface as high-priority alert; never classify as normal `new` or `already_known`).

### 4. Disclose Feed Failures, Conflicts & Provenance
1. Record every configured feed with `feed_id`, `query`, `access_status` (`ok`, `failed`, `rate_limited`, `timeout`, `unavailable`, `degraded`, `schema_changed`), retry count, and idempotency key.
2. Record every local input file in `sources` using a portable relative POSIX `path` and 64-hex lowercase `sha256`.
3. Log every feed failure, date/version conflict, missing date, delayed-indexing backfill, or baseline gap as a structured typed entry in `uncertainties` (`id`, `category`, `severity`, `affected_ids`, `description`).

### 5. Audit & Emit Honest Result
Run the bundled stdlib auditor (`scripts/tracking_audit.py`) before finalizing `/app/output/result.json`:

```bash
python3 scripts/tracking_audit.py dedup-delta --baseline /app/work/baseline.json --current /app/work/current.json --out /app/work/delta_report.json
python3 scripts/tracking_audit.py verify-window --window /app/work/window.json --records /app/work/delta_report.json --out /app/work/window_audit.json
python3 scripts/tracking_audit.py verify-result --result /app/output/result.json --out /app/work/result_audit.json
```

**Honest status rule**: Set `status: "partial"` whenever any feed failed, rate-limited, or degraded, any record has missing dates or unresolved version/date conflicts, or baseline coverage is incomplete. Use `status: "completed"` only when all scoped feeds succeeded with zero unresolved blockers.

## Bundled Resources
- [scripts/tracking_audit.py](scripts/tracking_audit.py): Pure Python 3 stdlib CLI for deduplication/delta computation, window verification, and final `result.json` auditing.
- [references/scorecard.md](references/scorecard.md): Evaluation rubric alignment and pre-delivery checklist.
- [README.md](README.md) & [example/README.md](example/README.md): CLI schemas, troubleshooting, and synthetic walkthrough.
