# Scientific Data Cleaning & Processing — Pre-Delivery Scorecard (R3)

Use this checklist before finalizing `/app/output/result.json`. Record only verifiable execution evidence; never fabricate scores, hidden gold files or benchmark results.

## 1. Actual Effect (40 pts)
- [ ] **Actual files, dictionary and workorder**: `/input` raw bytes, `dictionary.json` and `workorder.json` were read (SHA-256 recorded), processed in `/app/work`, and deliverables written to `/app/output`.
- [ ] **Parsing traps handled**: BOM stripped, CRLF/LF normalized, blank/whitespace-only lines excluded from `raw_rows`, non-UTF-8 bytes recovered and logged, ragged rows quarantined, header whitespace normalized.
- [ ] **Measurement-scoped taxonomy**: `true_zero`, `below_lod` (including `<0.05 mg/L`), `not_detected`, `entry_missing` (blank/`NA`/`n.a.`/`-999`) and `invalid_token` are distinguished on measurement columns only; free-text `notes`/`备注` are excluded.
- [ ] **No silent substitution**: no zero-fill, no mean/median imputation, no small-value substitution for censored cells; status columns agree with raw evidence.
- [ ] **Row conservation and report parity**: `raw_rows (non-blank) == kept_rows + dropped_rows + quarantined_rows`; report counts and hashes match the actual tables.

## 2. Usage Gain (25 pts)
- [ ] **Deterministic duplicate resolution**: agreeing duplicates keep the greater `run_id` and drop the rest; conflicting duplicates keep the greater `run_id` and quarantine earlier rows with `duplicate_conflict`.
- [ ] **Verified unit normalization**: `µg/mL`/`mg/L` and `K -> °C` conversions log source/target unit, factor/offset, and the arithmetic is re-checked, not just counted.
- [ ] **QC transparency**: values outside dictionary ranges are quarantined with rule ids after taxonomy and unit conversion; nothing is clipped.
- [ ] **Budget discipline**: at most three `cleaning_audit.py` calls per case; the CLI is non-blocking by default and its errors/warnings are recorded as evidence.

## 3. Innovation Gain (15 pts)
- [ ] **Taxonomy-boundary coverage**: threshold-with-unit below-LOD, `n.a.`, dictionary sentinels, Chinese free-text headers and duplicate value conflicts are handled explicitly.
- [ ] **Self-verifying unit arithmetic**: a wrong conversion (`298.15 K -> 30.0`) is rejected instead of being counted as a normalization.
- [ ] **Native-contract compatibility**: `/input/...` and `/app/output/...` paths, plain-string sources/uncertainties and omitted optional sha256 are accepted; declared digests and `provenance[]` are still verified when resolvable.
- [ ] **Self-contained report and result**: quality report has no `work/`/`audit/` references; result inlines table/accounting/report/change-record summaries.

## 4. Reliable Experience (10 pts)
- [ ] **Non-destructive raw safety**: `/input` is never modified; `raw` and `cleaned` are distinct files.
- [ ] **Honest status**: `partial` or `insufficient_evidence` when blocking gaps exist; uncertainties use `{id, category, severity, affected_ids, description}`.
- [ ] **Graceful failure**: missing files, malformed JSON, duplicate headers and unresolvable native paths produce structured `input_error`/`errors` without crashing or overwriting outputs.

## 5. Ecosystem Contribution (10 pts)
- [ ] **Zero-dependency stdlib tool**: `scripts/cleaning_audit.py` runs on stock Python 3.9+ with no external packages.
- [ ] **Clear docs and synthetic example**: `SKILL.md` (48–56 lines), `README.md` and `example/` match the shipped CLI and are labelled synthetic.
- [ ] **Reusable rules**: dictionary/QC rule schema, status-column convention and change-log fields are documented and reusable on other tables.
