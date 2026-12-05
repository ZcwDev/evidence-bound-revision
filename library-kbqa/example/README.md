# Synthetic Example (Illustration Only)

> **Notice:** All files under `example/` are **synthetic demonstration data** created solely to illustrate the input/output interface and self-check workflow of `scripts/kb_qa_audit.py`. They are **not** official benchmark cases, hidden test data, or real formal evaluation outputs.

## Contents

- `kb/protocol_v1.md`: Superseded v1 protocol specifying a 30-minute annealing step at 250 °C.
- `kb/protocol_v2.md`: Active v2 protocol superseding v1, changing annealing to 45 minutes at 280 °C.
- `kb/实验记录_温度校准.md`: UTF-8 Chinese calibration log demonstrating Unicode path preservation.
- `sample_answers.json`: Illustrative QA output showing (Q1) multi-version surfacing with verbatim citations, (Q2) UTF-8 Chinese file citation, and (Q3) honest `insufficient_evidence` for an unanswerable question.
- `sample_result.json`: Illustrative `result.json` with `status: "partial"` because Q3 lacks evidence in the synthetic KB.

## Run Locally

```bash
python3 scripts/kb_qa_audit.py index-kb --root example/kb
python3 scripts/kb_qa_audit.py verify-answers --answers example/sample_answers.json --kb-root example/kb
python3 scripts/kb_qa_audit.py verify-result --result example/sample_result.json --kb-root example/kb
```
