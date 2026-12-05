# Synthetic Walkthrough (`example/`)

> **SYNTHETIC EXAMPLE ONLY**: All records, DOIs (`10.1000/synth.*`), arXiv IDs, and outputs in this directory are fabricated solely to demonstrate the CLI interface and audit workflow. They are **not** official competition case data.

## Scenario Demonstrated

1. **`cur-01-journal` + `cur-01-preprint-dup`**: Linked into one canonical work (`doi:10.1000/synth.2026.0101`), preventing double-counting and classifying the upgrade from `base-01` (`2611.01001v1`) as `updated` (`preprint_to_journal_upgrade`).
2. **`cur-02-known`**: Unchanged from `base-02` -> classified as `already_known` (`suppress_alert: true`).
3. **`cur-03-retracted`**: Retraction notice on `base-03` -> classified as `retracted_or_withdrawn` (high-priority alert).
4. **`cur-04-new`**: Genuinely new formal publication inside `[2026-12-01, 2026-12-07]` -> classified as `new`.
5. **`cur-05-backfill`**: 2025 paper indexed on `2026-12-04` -> explicitly labeled `delayed_indexing: true` with `backfill_reason`.
6. **`feed-arxiv`**: Returned `rate_limited`, forcing `status: "partial"` in `sample_result.json` with a structured `rate_limited` uncertainty.

## Run Commands

From the submission root directory:

```bash
python3 scripts/tracking_audit.py dedup-delta \
  --baseline example/sample_baseline.json \
  --current example/sample_current.json

python3 scripts/tracking_audit.py verify-window \
  --window example/sample_window.json \
  --records example/sample_result.json

python3 scripts/tracking_audit.py verify-result \
  --result example/sample_result.json \
  --root example
```
