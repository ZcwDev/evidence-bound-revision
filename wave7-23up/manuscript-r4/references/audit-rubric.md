# Manuscript Consistency & Grounding Audit Rubric (R4)

`scripts/manuscript_audit.py` enforces five deterministic quality gates without polluting the manuscript body or overriding the task's `output_contract`.

## 1. IMRaD Section Completeness (`imrad`)
- **Full manuscript (`--mode full` or auto-detected ≥3 IMRaD headings)**: Requires `# Title`, `Abstract`, `Introduction`, `Methods`, `Results`, `Discussion`, `Limitations` (own heading or explicit discussion), and `References`.
- **Single-section / revision tasks (`--mode section`)**: Skips full-IMRaD section requirements so partial-draft tasks are audited cleanly without false positives.

## 2. Cross-Section Numerical Consistency (`numerical_consistency`)
- **Sample-size parity**: Every `n = X` / `N = X` in Abstract must match Results/Methods/Tables (prevents silent cohort attrition or technical-replicate inflation).
- **Measured value & rounding parity**: Percentages and unit-bearing values in Abstract must match Results/Methods/Tables in magnitude, sign, and unit (catches rounding drift, sign flips like `+8.5%` vs `-8.5%`, and unit drift like `mg/L` vs `ug/L`).
- **Statistical & p-value integrity**: Effect sizes (`OR`, `HR`, `RR`, `AUC`, `R²`) and `p`-values in Abstract must match Results; rejects impossible `p`-values (`p < 0`, `p > 1`, `p = 0.000`) and flags `p`-values reported when input evidence states no hypothesis testing was performed.

## 3. Citation-Key, DOI/PMID, and Figure/Table Integrity (`reference_integrity`)
- Supports both key-based (`[Ref-1]`, `[Smith2024]`) and numeric (`[1]`, `[1, 2]`, `[1-3]`) academic citations.
- Zero orphan in-text citations (every cited key/number must exist in `References`); flags uncited references as warnings (errors under `--strict`).
- Rejects placeholder/dummy DOIs (`10.1234/...`, `10.0000/...`, `doi:TBD`) and flags DOIs/PMIDs absent from inventoried text evidence.
- Zero orphan `Figure X` / `Table Y` / `图 X` / `表 Y` references; every referenced Figure/Table must have a matching caption/definition.

## 4. Claim-Strength Calibration (`claim_calibration`)
- Auto-detects observational/retrospective/cohort designs (or uses `--study-design observational`) and rejects unhedged causal claims (`proves that`, `demonstrates causation`, `caused a`, `证明了因果`) while permitting properly negated statements (`cannot prove causation`).
- Rejects null-as-equivalence fallacies (`proves no difference`, `证明无差异`) and flags uncalibrated hype.

## 5. Academic Prose Hygiene & Package Verification (`prose_hygiene`, `verify-package`)
- Rejects unresolved placeholders (`TBD`, `TODO`, `FIXME`, `XXX`, `[INSERT ...]`, `待补充`) and AI meta-chatter (`As an AI`, `Here is your manuscript`, `以下是我为您撰写`), while explicitly permitting honest author-confirmation markers (`待作者确认`, `[Author confirmation required]`).
- `verify-package` validates strict JSON (no `NaN`/`Infinity`), portable relative POSIX `sources[]` with verified SHA-256 hashes, structured `uncertainties[]`, and contract-agnostic `result.json` + `case_id` match.
