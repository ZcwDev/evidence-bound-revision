# Synthetic Example Walkthrough (仅作接口与流程示意，非正式案例)

> **NOTICE**: All documents, quotes, annotations, and outputs in `example/` are **100% synthetic** illustrations created solely to demonstrate the Skill interface and verify `scripts/annotation_audit.py`. They do not represent any official benchmark case.

## Contents

- `corpus/paper_v1.md` — Synthetic manuscript version 1 (reports 1.8% drift).
- `corpus/paper_v2.md` — Synthetic manuscript version 2 (supersedes v1 with 0.6% drift after recalibration).
- `corpus/批注笔记_光学测温.md` — Synthetic Chinese reading notes containing highlights, margin notes, and reader hypotheses.
- `sample_notes.json` — Structured output separating `source_quote`, `reader_annotation` (`status: "reader_opinion_only"`, linked via `related_note_ids`), and `inferred_synthesis`, with explicit cross-version conflict declaration.
- `sample_result.json` — Harbor-compatible `result.json` demonstrating portable relative `sources` with 64-hex SHA-256 digests, `reader_opinion_only` card status, structured typed `uncertainties`, self-contained `recovery_steps`, and honest `"partial"` status when `appendix_scan.pdf` is missing.

## Re-run Verification Commands

From the `submission/` root directory:
```bash
python3 scripts/annotation_audit.py inventory --root example/corpus
python3 scripts/annotation_audit.py verify-notes --notes example/sample_notes.json --root example/corpus
python3 scripts/annotation_audit.py verify-result --result example/sample_result.json
```
