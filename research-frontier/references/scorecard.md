# Research Frontier & Trend Analysis — Verification Scorecard

This checklist maps the five evaluation dimensions of the Research Frontier & Trend Analysis challenge (`challenge-073af7d3`) to concrete, auditable gates before finalizing `/app/output/result.json`.

## 1. Core Artifact Completeness & Correctness (实际效果: 40 pts)

- [ ] **Temporal Trends (`时间趋势`)**:
  - Per-year and time-window counts, shares, and YoY deltas are computed directly by `scripts/trend_audit.py compute-trends`.
  - No missing calendar years are interpolated; `missing_calendar_years` and `missing_year_ids` are explicitly reported.
  - Date basis (`published`, `online_first`, `preprint`, `unknown`) is documented and its impact on temporal counts is explained.
  - Small-sample fluctuations (`n < 5`) are distinguished from genuine inflection points.
- [ ] **Topic Evolution (`主题演化`)**:
  - Chronological phases (emergence, merge, split, decline) are anchored to dated records.
  - Terminology drift, synonym merging rules, and homonym/polysemy exclusions (`术语漂移与同名异义`) are explicitly documented.
- [ ] **Representative Works (`代表性工作`)**:
  - Each phase has representative records selected by explicit criteria (method origination, benchmark/evaluation shift, turning-point synthesis, or conflict anchor)—not raw citation rank.
  - Long-tail method-originating works are preserved.
- [ ] **Research Gaps (`研究空白`)**:
  - Every gap claim is grounded in recurring unresolved problems, method failure regimes, unresolved conflicts, or explicit screening/exclusion boundaries—never "not retrieved = gap".
  - Neither global completeness/novelty nor completed experiments are claimed from a bounded corpus.
- [ ] **Provenance & Evidence Matrix (`证据矩阵与回链`)**:
  - Every quantitative and qualitative claim cites exact `record_id`s and verbatim excerpts with locators.
  - `verify-claims` exits with code `0` (`ok: true`, zero `FABRICATED_RECORD_ID`, `EXCLUDED_RECORD_CITED`, or `QUANTITATIVE_MISMATCH` errors).

## 2. Usage Gain & Innovation Gain (使用增益 25 pts + 创新增益 15 pts)

- [ ] **Deterministic Reproducibility**: `corpus_sha256` and script-generated JSON tables allow independent recomputation of every number without manual recounting.
- [ ] **Explicit Screening & Normalization Rules**: Inclusion/exclusion rules and topic canonicalization rules are written out so a reviewer can audit why each record was included or excluded.
- [ ] **Bounded Honesty Over Hype**: Separates (a) material facts, (b) reasonable inferences, and (c) indeterminate/unverified items.

## 3. Reliability & Exception Handling (可靠体验: 10 pts)

- [ ] **Honest Status Enforcement**: `verify-result` exits with code `0` (`ok: true`).
- [ ] Whenever missing time windows, missing corpora, or missing metadata are recorded in `uncertainties`, `status` is `"partial"` or `"insufficient_evidence"` (NEVER `"complete"` / `"completed"`).
- [ ] Missing materials (`缺失`), indeterminate judgments (`无法判断`), and runtime failures (`运行失败`) are clearly distinguished.
- [ ] Early partial checkpoint saved under `/app/output/result.json` well within the 64-request / 900s runtime budget.

## 4. Ecosystem & Package Hygiene (生态贡献: 10 pts)

- [ ] `SKILL.md` has valid YAML frontmatter (`name`, `description`) and matches the exact shipped script CLI.
- [ ] Zero external dependencies (Python 3 stdlib only).
- [ ] Package contains <= 50 UTF-8 text files, each < 500KB, total < 2MB, zero symlinks.
- [ ] All examples are explicitly labeled as synthetic and never impersonate formal test cases.
