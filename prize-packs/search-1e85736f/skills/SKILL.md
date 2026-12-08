---
name: latest-literature-discovery-tracking
description: Reproducible latest literature discovery and incremental tracking with exact date-window status, preprint-to-journal integer version linking, single-canonical baseline delta, typed uncertainties, and honest partial/insufficient_evidence auditing.
---

# Latest Literature Discovery & Tracking Skill

Use this skill for ongoing scientific literature tracking across fixed time windows where every new discovery, version upgrade, suppression, and retraction alert must be reproducible against a prior baseline snapshot and auditable by an independent reviewer.

## Runtime & Source Boundaries

- **Inputs**: Read `/input/case.json`, `task.md`, baseline snapshots, and provided local source/API payloads directly. Never infer paper content, dates, or statuses from filenames or topic labels.
- **Outputs & budget**: Write intermediate artifacts under `/app/work` and final `/app/output/result.json` (`case_id`, all `output_contract` fields, `status`, `sources`, `uncertainties`, and tracking logs). Respect the 64-request / 900s / 16384-token budget: emit an honest partial `result.json` early, then refine and audit.
- **No fabrication / no unauthorized scraping**: Never invent DOIs, arXiv IDs, dates, citations, or retraction statuses. Never claim live remote coverage or global completeness on local or degraded snapshots. Never treat alerts as scientific conclusions.

## 5-Step Tracking Workflow

### 1. Lock Window, Timezone, Date-Basis & `window_status`
1. Record exact `[window_start, window_end]` in ISO-8601 (`YYYY-MM-DD`) with explicit `timezone`, `date_basis`, and `previous_window_end` to verify continuity (or explicitly set `window_mode: "unbounded"`).
2. Separate three date fields: `publication_date` (peer-reviewed), `preprint_posted_date` (e.g., arXiv `v1`/`v2`), and `indexing_date` (database ingestion). Keep `year` as a strict integer matching the primary date and flag chronological inversions (`publication_date < preprint_posted_date`).
3. Assign every record an explicit `window_status`: `in_window`, `out_of_window`, `delayed_indexing_backfill` (requires `delayed_indexing: true` + `backfill_reason`), `unbounded`, or `missing_date`.

### 2. Canonicalize IDs, Link Versions & Enforce Integer `version_num`
1. Normalize identifiers: lowercase bare DOI, arXiv root + integer version (`2409.00111v1` -> root `2409.00111`, `version_num: 1`), PMID, and normalized title + first author.
2. Link preprints, revisions, errata, and formal journal versions into one canonical work (`dedup_key`) with a complete `version_chain` (baseline + current). Assign every work and chain entry an explicit integer `version_num >= 1` (e.g., preprint `v1` -> formal journal `version_num: 2`) with zero double-counting.

### 3. Compute Deterministic 4-State Delta Against Baseline
Classify every canonical work into exactly one `delta_status`:
- `new`: Absent from baseline and inside window (or explicitly disclosed `delayed_indexing_backfill`).
- `updated`: Present in baseline with material upgrade (`preprint_to_journal_upgrade`, `preprint_version_bump`, `doi_assigned`, `publication_date_updated`, or `erratum_or_corrigendum`).
- `already_known`: Unchanged from baseline (`suppress_alert: true`; retained in audit log for idempotency).
- `retracted_or_withdrawn`: Retraction, withdrawal, or expression of concern (`suppress_alert: false`; high-priority alert).

### 4. Emit Single-Canonical Schema, Provenance & Typed `uncertainties`
1. **Zero redundant alias arrays**: Emit one canonical item list (`delta_records`, or the exact single key named in `output_contract`), one feed list (`feed_status`), and one window object (`window_summary`). Never duplicate `delta_records`/`canonical_works` or `feed_status`/`feeds`.
2. **Feeds & integer HTTP codes**: Record every feed with `feed_id`, `access_status`, `http_status` (strict integer `100-599` or `null`, never `"HTTP 429"`), `retry_count`, and `idempotency_key`.
3. **Portable POSIX `sources[]`**: Record every local input with a relative POSIX path containing a directory prefix (e.g., `inputs/baseline.json`; never bare filenames, absolute paths, Windows paths, or `..`) and verified 64-hex lowercase `sha256`.
4. **Typed `uncertainties[]`**: Log every feed failure, conflict, missing date, backfill, or baseline/window gap as `{id, category, severity, affected_ids, http_status, recommended_action, description}`.

### 5. Run 3-Gate Audit CLI & Enforce Honest Status
Run `scripts/tracking_audit.py` before finalizing `/app/output/result.json`:

```bash
python3 scripts/tracking_audit.py dedup-delta --baseline /app/work/baseline.json --current /app/work/current.json --out /app/work/delta_report.json
python3 scripts/tracking_audit.py verify-window --window /app/work/window.json --records /app/work/delta_report.json --out /app/work/window_audit.json
python3 scripts/tracking_audit.py verify-result --result /app/output/result.json --root /input --out /app/work/result_audit.json
```

**Honest status rule**: Set `status: "partial"` or `"insufficient_evidence"` whenever any feed fails (`HTTP 429`/`5xx`, timeout, degraded), baseline or snapshot is missing, window is incomplete/unbounded/drifted, or any date/version conflict is unresolved. Use `status: "completed"` only when all scoped feeds succeed with zero blockers.

## Bundled Resources
- [scripts/tracking_audit.py](scripts/tracking_audit.py): Python 3.9+ stdlib 3-gate CLI (`dedup-delta`, `verify-window`, `verify-result`).
- [references/scorecard.md](references/scorecard.md): Rubric alignment and R2 pre-delivery checklist.
- [README.md](README.md) & [example/README.md](example/README.md): Canonical schemas, troubleshooting, and synthetic walkthrough.
