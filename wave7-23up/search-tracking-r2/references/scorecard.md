# Evaluation Scorecard & Pre-Delivery Checklist (R2)

This scorecard aligns the **Latest Literature Discovery & Tracking Skill (R2)** with the official 100-point rubric for `challenge-1e85736f` ("最新文献发现与追踪").

## Rubric Alignment (100 Points)

| Dimension | Weight | Key Criteria | Skill Implementation |
| --- | --- | --- | --- |
| **Actual Effect** | 40 | End-to-end tracking loop (15), result correctness & preprint-to-journal linking (15), window continuity & coverage (5), replayable provenance (5) | 5-step workflow + `dedup-delta` Union-Find linking with monotonic integer `version_num` + `verify-window` continuity & explicit `window_status` + portable POSIX SHA-256 `sources[]` |
| **Usage Gain** | 25 | Discovery quality gain (15), noise/duplicate reduction efficiency (5), fair same-window verification (5) | Single-canonical schema (zero redundant alias arrays), suppresses `already_known` & preprint duplicates (`suppress_alert: true`), blocks undisclosed delayed-indexing old papers from polluting `new` alerts |
| **Innovation Gain** | 15 | Incremental state & version-chain merging (5), window/alert method improvement (5), bounded evidence (5) | Deterministic `dedup_key`, baseline-to-current `version_chain`, 4-state delta classifier, 7-field actionable `uncertainties[]` with integer `http_status`, conflict-aware `verification_status` |
| **Reliability** | 10 | Triggerability & usability (3), idempotent multi-window runs (4), edge-case handling (3) | Pure Python 3.9+ stdlib 3-gate CLI (`scripts/tracking_audit.py`), explicit retry/idempotency & HTTP 429/5xx disclosure, strict `partial`/`insufficient_evidence` enforcement |
| **Ecosystem** | 10 | Complete docs & replay steps (3), reusable scripts/schemas/samples (4), transferable practice (3) | Crisp 50–58 line `SKILL.md`, full `README.md`, verified synthetic `example/` walkthrough |

## Pre-Delivery Audit Checklist

- [ ] **Single-Canonical Schema**: Emit only one item list (`delta_records`), one feed list (`feed_status`), and one window object (`window_summary`) with zero duplicate alias arrays.
- [ ] **Window & Explicit `window_status`**: `window_start`, `window_end`, `timezone`, `date_basis`, and `previous_window_end` are locked; every record has explicit `window_status` (`in_window`, `out_of_window`, `delayed_indexing_backfill`, `unbounded`, or `missing_date`).
- [ ] **Three Dates Separated & Chronology Verified**: `publication_date`, `preprint_posted_date`, and `indexing_date` are kept distinct; `year` is a strict integer matching the primary date; no chronological inversions go undisclosed.
- [ ] **Preprint-to-Journal Linked & Integer `version_num`**: Preprints and formal publications share one `dedup_key` and full `version_chain` with explicit integer `version_num >= 1` and zero double-counting.
- [ ] **Four-State Delta Enforced**: Every canonical work is classified into `new`, `updated`, `already_known` (`suppress_alert: true`), or `retracted_or_withdrawn` (`suppress_alert: false`).
- [ ] **Typed `uncertainties[]` & Integer `http_status`**: Every feed failure (`HTTP 429/5xx`), conflict, missing date, backfill, or baseline/window gap is logged with `{id, category, severity, affected_ids, http_status (int|null), recommended_action, description}`.
- [ ] **Portable POSIX Provenance**: Every local input in `sources[]` uses a relative POSIX path with directory prefix (no bare filenames, no absolute/Windows/`..` paths) and verified 64-hex lowercase `sha256`.
- [ ] **Honest `partial` / `insufficient_evidence` Status**: `status` is `"partial"` or `"insufficient_evidence"` whenever any feed fails, baseline/snapshot is missing, window is incomplete/unbounded/drifted, or any conflict is unresolved.
- [ ] **3-Gate CLI Passes**: `dedup-delta`, `verify-window`, and `verify-result` all exit `0` with `"ok": true`.
