# Evaluation Scorecard & Pre-Delivery Checklist

This scorecard aligns the **Latest Literature Discovery & Tracking Skill** with the official 100-point rubric for `challenge-1e85736f` ("最新文献发现与追踪").

## Rubric Alignment (100 Points)

| Dimension | Weight | Key Criteria | Skill Implementation |
| --- | --- | --- | --- |
| **Actual Effect** | 40 | End-to-end tracking loop (15), result correctness & preprint-to-journal linking (15), window continuity & coverage (5), replayable provenance (5) | 5-step workflow + `dedup-delta` Union-Find version linking + `verify-window` continuity/date-basis checks + portable SHA-256 `sources` |
| **Usage Gain** | 25 | Discovery quality gain (15), noise/duplicate reduction efficiency (5), fair same-window verification (5) | Suppresses `already_known` & preprint duplicates (`suppress_alert: true`), blocks undisclosed delayed-indexing old papers from polluting `new` alerts |
| **Innovation Gain** | 15 | Incremental state & version-chain merging (5), window/alert method improvement (5), bounded evidence (5) | Deterministic `dedup_key`, 4-state delta classifier (`new`/`updated`/`already_known`/`retracted_or_withdrawn`), conflict-aware `verification_status` |
| **Reliability** | 10 | Triggerability & usability (3), idempotent multi-window runs (4), edge-case handling (3) | Pure Python 3 stdlib CLI (`scripts/tracking_audit.py`), explicit retry/feed failure disclosure, honest `partial` enforcement |
| **Ecosystem** | 10 | Complete docs & replay steps (3), reusable scripts/schemas/samples (4), transferable practice (3) | Concise `SKILL.md`, full `README.md`, synthetic `example/` walkthrough |

## Pre-Delivery Audit Checklist

- [ ] **Window & Timezone Locked**: `window_start`, `window_end`, `timezone`, `date_basis`, and `previous_window_end` are explicitly recorded with no unexplained gaps.
- [ ] **Three Dates Separated**: `publication_date`, `preprint_posted_date`, and `indexing_date` are kept distinct; `year` is a strict integer matching the primary date.
- [ ] **Delayed Indexing Disclosed**: Old papers newly indexed in the window are never pushed as normal `new` discoveries without `delayed_indexing: true` and `backfill_reason`.
- [ ] **Preprint-to-Journal Linked**: Preprint versions (`v1`/`v2`) and formal journal publications of the same study share one `dedup_key` and `version_chain` with zero double-counting.
- [ ] **Four-State Delta Enforced**: Every canonical work is classified into `new`, `updated`, `already_known`, or `retracted_or_withdrawn`; retractions/withdrawals are never misclassified as `new` or `already_known`.
- [ ] **Failed Feeds & Conflicts Disclosed**: Every failed, rate-limited, timed-out, or schema-changed feed and every date/version conflict is logged as a structured typed entry in `uncertainties`.
- [ ] **Portable Provenance**: Every local input file in `sources` uses a portable relative POSIX path and verified 64-hex lowercase `sha256`.
- [ ] **Honest `partial` Status**: `status` is `"partial"` whenever any feed failed/degraded, any record lacks dates, baseline is missing, or any unresolved conflict exists.
- [ ] **Automated CLI Passes**: `dedup-delta`, `verify-window`, and `verify-result` all exit `0` with `"ok": true`.
