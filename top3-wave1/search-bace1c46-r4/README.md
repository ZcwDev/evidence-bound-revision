# Literature Research Quality Appraisal Skill

Evidence-anchored critical appraisal Skill for scientific literature (`文献研究质量评价`). Matches each paper's actual study design to formal Risk of Bias frameworks (**RoB 2**, **ROBINS-I/NOS**, **AMSTAR 2**, **QUADAS-2**, **SYRCLE**, **CASP/MMAT**), separates reporting checklists (**CONSORT/STROBE/PRISMA/STARD/ARRIVE**) from methodological quality, computes transparent **GRADE** certainty ledgers, flags statistical and integrity red flags (retraction, expression of concern, preprint, COI/funding), and enforces honest abstention (`insufficient_information` / `unclear`) whenever full text or protocols are unavailable.

## Package Structure

- `SKILL.md` — Agent execution instructions and domain methodology.
- `scripts/quality_audit.py` — Pure Python 3.9+ stdlib CLI (`route`, `grade`, `audit`). Zero external dependencies.
- `references/appraisal_frameworks.md` — Full study-design framework matrix, 4-state bias scale, GRADE ledger rules, red-flag checklist, and human-review adjudication protocol.
- `example/` — Minimal illustrative input/output pair (`is_example: true`).

## CLI Usage (Pure Python 3.9+ Stdlib)

```bash
# 1. Route a study design to formal frameworks, reporting checklists, and required domains
python3 /skills/weekly-skill/scripts/quality_audit.py route --design rct

# 2. Compute deterministic GRADE certainty from study design + downgrades/upgrades
python3 /skills/weekly-skill/scripts/quality_audit.py grade --design rct --downgrades 1 --upgrades 0

# 3. Audit an appraisal result.json (non-blocking by default: exits 0 with errors/warnings JSON)
python3 /skills/weekly-skill/scripts/quality_audit.py audit /app/output/result.json --input-case /input/case.json

# 4. Strict mode (exits 1 if hard methodological/fabrication errors are found)
python3 /skills/weekly-skill/scripts/quality_audit.py audit /app/output/result.json --source-text /input/paper.txt --strict
```

## Hard Errors Checked by `quality_audit.py`

1. `framework_design_mismatch` — Wrong appraisal framework for study design (e.g., RoB 2 on observational cohort, or reporting checklist like CONSORT/STROBE/PRISMA used as sole RoB tool).
2. `unsupported_judgment` / `isolated_overall_grade` — Definitive domain or overall rating with zero verbatim quote and zero page/section/table locator.
3. `journal_prestige_bias` — Using Journal Impact Factor, Q1 rank, or journal prestige as evidence of methodological quality.
4. `ignored_integrity_red_flag` — Failing to disclose retraction, expression of concern, preprint, or COI/industry-funding flags present in metadata or source text.
5. `grade_missing_domain_accounting` / `grade_domain_inconsistency` — Bare GRADE label without downgrade/upgrade ledger, or arithmetic mismatch between starting level, adjustments, and final certainty.
6. `guessed_missing_evidence` — Rating full-text-only domains as `low` risk on an abstract-only / missing-full-text paper instead of `insufficient_information` / `unclear`.
7. `fabricated_statistics` / `fabricated_quote` — Impossible statistics (`p < 0`, `p > 1`, `CI_low > CI_high`, `n < 0`, `attrition > 100`) or claimed sample size / verbatim quote contradicting supplied source text.
8. `sha256_mismatch` / `case_id_mismatch` — Optional SHA-256 digest mismatch when declared on an existing file, or `case_id` mismatch against `--input-case`.

## Scope & Limitations

- Assists structured, reproducible critical appraisal and evidence localization; does **not** replace formal peer review, clinical/policy decisions, or independent statistical re-analysis of raw patient-level data.
- Operates strictly on local `/input/` documents and metadata snapshots; never fabricates live remote coverage or missing full text.
