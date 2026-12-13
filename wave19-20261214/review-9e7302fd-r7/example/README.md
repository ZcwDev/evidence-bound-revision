# Illustrative Example (Not a Formal Benchmark Case)

> **NOTE**: All files in `example/` are synthetic, minimal examples created solely to illustrate the input/output schema and CLI usage of `anchors.py` and `scripts/review_audit.py`. They are **not** official evaluation cases or prepared answers.

## Files

- `manuscript.txt`: A synthetic 2-page UTF-8 manuscript snippet separated by a form-feed (`\f`) containing an intentional arithmetic discrepancy (`60/120 (68%)`) and an unreported multiple-comparison adjustment.
- `review.json`: An illustrative structured review JSON passing both `verify-issues` and `check-consistency`.
- `result.json`: An illustrative delivery `result.json` passing `verify-result` with honest `status: "partial"` because supplementary code/raw data are unavailable.

## Example Commands

```bash
python3 ../anchors.py index manuscript.txt /tmp/example-anchors.json
python3 ../scripts/review_audit.py verify-issues --review review.json --manuscript manuscript.txt
python3 ../scripts/review_audit.py check-consistency --review review.json
python3 ../scripts/review_audit.py verify-result --result result.json
```
