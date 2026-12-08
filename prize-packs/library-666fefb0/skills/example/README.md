# Synthetic End-to-End Example (`SYNTHETIC DATA ONLY`)

> **Notice**: Every document, DOI, author, and classification output in this folder is **100% synthetic demonstration data** illustrating the CLI workflow. It is NOT an official benchmark case or prebuilt answer.

## Contents

- `corpus/`: 5 synthetic UTF-8 documents covering:
  - `raman_preprint_v1.md` & `raman_published_v2.md` (same family, different SHA-256 -> distinct version roles)
  - `raman_published_copy.md` (exact SHA-256 duplicate of `raman_published_v2.md`)
  - `中文综述_催化剂机器学习.md` (UTF-8 Chinese filename + interdisciplinary review paper disambiguated by primary contribution)
  - `ambiguous_note_2025.txt` (ambiguous scratch note -> `needs_review` with `candidate_labels`, `evidence_locator`, and `status: "partial"`)
- `taxonomy.json`: Controlled primary, secondary, and boundary label vocabulary.
- `assignments.json`: Validated assignments with `rationale`, calibrated `confidence`, and two verbatim evidence snippets per file (L1 title line + body line), plus `verified_metadata.title_source` carrying both locator and quote.
- `result.json`: Final Harbor-compatible `result.json` with `status: "partial"`, `sources`, `uncertainties`, `change_records`, and self-contained `recovery_steps`.

## Verification Commands

```bash
python3 /skills/weekly-skill/scripts/classify_audit.py inventory --root example/corpus --strict
python3 /skills/weekly-skill/scripts/classify_audit.py verify-classification \
  --taxonomy example/taxonomy.json --assignments example/assignments.json --root example/corpus --strict
python3 /skills/weekly-skill/scripts/classify_audit.py verify-result \
  --result example/result.json --root example/corpus --strict
```
