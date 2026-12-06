# Synthetic Walkthrough (`example/`)

> **SYNTHETIC EXAMPLE ONLY**: All records, DOIs (`10.1000/synth.*`), arXiv IDs, and outputs in this directory are fabricated solely to demonstrate the R2 CLI interface and audit workflow. They are **not** official competition case data.

## Scenario Demonstrated

1. **`cur-01-journal` + `cur-01-preprint-dup`**: Linked into one canonical work (`doi:10.1000/synth.2026.0101`), preventing double-counting, advancing integer `version_num` from `base-01` (`v1`) and `cur-01-preprint-dup` (`v2`) to `version_num: 3` (`formal_publication`), and classifying the upgrade as `updated` (`window_status: "in_window"`).
2. **`cur-02-known`**: Unchanged from `base-02` -> classified as `already_known` (`suppress_alert: true`, `window_status: "out_of_window"`, `version_num: 1`).
3. **`cur-03-retracted`**: Retraction notice on `base-03` -> classified as `retracted_or_withdrawn` (`suppress_alert: false`, `window_status: "out_of_window"`, `version_num: 1`).
4. **`cur-04-new`**: Genuinely new formal publication inside `[2026-12-01, 2026-12-07]` -> classified as `new` (`window_status: "in_window"`, `version_num: 1`).
5. **`cur-05-backfill`**: 2025 paper indexed on `2026-12-04` -> explicitly labeled `window_status: "delayed_indexing_backfill"`, `delayed_indexing: true`, and `backfill_reason`.
6. **`feed-arxiv`**: Returned `rate_limited` with integer `http_status: 429`, forcing `status: "partial"` in `sample_result.json` with a 7-field typed `uncertainties[]` entry including `http_status: 429` and `recommended_action`.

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
  --root .
```
