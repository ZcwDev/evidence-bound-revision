---
name: paper-reproduction-method-verification
description: Audit paper reproduction and numerical method verification tasks by inventorying sources with unified portable POSIX paths and SHA-256 hashes, capturing timestamped runtime environments, recovering parameters across paper/appendix/code, executing candidate numerical methods with exact signed/relative delta and tolerance checks, writing neutral evidence-bounded discrepancy attributions, and running deterministic 3-gate JSON verification via scripts/reading_task_audit.py. Use when verifying paper claims, reproducing candidate methods, or auditing scientific reading outputs.
---

# Paper Reproduction & Method Verification

Execute evidence-backed verification for parameter, code, and metric reproduction grounded strictly in `/input/` files. Never infer content from labels, fabricate missing software/data, or present organizer synthetic trials as original author repositories, physical experiments, or full PMLB reproductions.

## 1. Source Inventory & Scope Boundary

1. Read `/input/case.json`, `task.md`, `output_contract`, and all actual source files (paper text/PDF, appendices, code, configs, logs) before making any claim.
2. Inventory and hash all input artifacts with the bundled pure-stdlib CLI (`/skills/weekly-skill/scripts/reading_task_audit.py` in Harness):
   ```bash
   python3 scripts/reading_task_audit.py inventory --root /input --out /app/work/inventory.json
   ```
3. Use a single unified portable relative POSIX prefix across `sources[]` (e.g., `sources/paper.txt`; no bare filenames, no mismatched prefixes, no absolute/Windows/`..` paths) with verified 64-hex lowercase `sha256` digests for every `present` file. Log missing/unreadable repos or datasets in both `sources[]` (`missing`|`unreadable`|`external_unavailable`) and `uncertainties[]`.
4. Flag organizer-supplied synthetic trials explicitly with `category: "synthetic_proxy_scope"`.

## 2. Environment, Parameters, Execution & Neutral Attribution

1. **Timestamped Environment Snapshot**: Record `timestamp_utc` (ISO-8601 UTC), `python_version`, `platform`, `system`, `machine`, key libraries, seeds, and exact commands run in `/app/work`. Flag mismatches as `environment_mismatch`.
2. **Parameter Recovery**: Align hyperparameters across paper, appendix, and code defaults, labeling provenance (`paper_explicit`, `code_inferred`, `self_configured`). Retain conflicting values with exact locators and log `parameter_conflict` in `uncertainties[]`.
3. **Execute Both Candidate Methods**: Run both bundled candidate numerical methods under `/app/work`, capturing exact commands, exit codes, and outputs. Never copy paper values as run outputs.
4. **Exact Delta, Tolerance & Neutral Attribution**: Use single canonical `metric_comparisons[]` (never emit a duplicate `comparisons[]` alias). Compute native JSON `delta` (`reproduced_value - paper_value`), `abs_delta`, `rel_delta_pct` (`(delta / |paper_value|) * 100`, or `null` if `paper_value == 0`), and `within_tolerance` (`|delta| <= max(abs_tol, rel_tol * |paper_value|)`). For every out-of-tolerance metric, add a neutral, evidence-bounded `discrepancy_attributions[]` entry (`confidence: "verified_direct"|"plausible_unverified"|"undetermined"`). When multiple factors could explain a gap, use `cause_category: "undetermined_multi_factor"` with `candidate_causes` (`>= 2`) — never assert unverified causal root causes.

## 3. Evidence Provenance & 3-Gate Deterministic Self-Audit

Every item in `claims[]`, `parameters[]`, and `metric_comparisons[]` MUST include:
- Valid `source_id` matching `sources[].id`, exact `location`/`lines` within bounds, and verbatim `quote` from that window (zero cross-source context bleed).
- Native JSON `int`/`float` numeric fields (`0` stays `0`, missing stays `null`, never numeric strings) paired with verbatim `raw_value`/`paper_raw_value` grounded in the cited text.

Before finishing `/app/output/result.json`, run all three gates and fix every failure:
```bash
python3 scripts/reading_task_audit.py inventory --root /input --out /app/work/inventory.json
python3 scripts/reading_task_audit.py verify-extraction --result /app/output/result.json --sources-dir /input
python3 scripts/reading_task_audit.py verify-result --result /app/output/result.json
```

## 4. Output Contract, Honest Status & Guardrails

- Work in `/app/work`; save an honest partial `/app/output/result.json` early and refine within the 64-request / 900s / 16384-token budget.
- Canonical `/app/output/result.json` skeleton (plus all original `output_contract` fields):
  - `environment_snapshot`: `{timestamp_utc, python_version, platform, system, machine, seeds?}`
  - `sources[]`: `{id, path: "sources/...", status: "present|missing|unreadable|external_unavailable", sha256?}`
  - `parameters[]`: `{id, name, value, raw_value, provenance, source_id, location, lines, quote}`
  - `metric_comparisons[]` (canonical only): `{id, method_id, metric, source_id, location, lines, quote, paper_value, paper_raw_value, reproduced_value, delta, abs_delta, rel_delta_pct, abs_tol, rel_tol, within_tolerance}`
  - `discrepancy_attributions[]`: `{id, affected_ids, cause_category, confidence, candidate_causes?, evidence, explanation}`
  - `uncertainties[]`: `{id, category, severity: "high|medium|low", affected_ids: [...], description}`
- Include `case_id`, `status` (`complete`|`partial`|`insufficient_evidence`|`failed`), `reproduction_verdict` (`reproducible`|`partially_reproducible`|`not_reproducible`|`insufficient_evidence`), `method_runs[]`, `claims[]`, and `change_records[]`.
- **Blocking-Uncertainty Honesty**: Whenever any source is non-present, any high/medium blocking uncertainty exists (missing code/data/hyperparams/seeds, conflicts, synthetic proxy scope, execution errors), any method run fails, or any metric is out of tolerance, `status` MUST be `partial`, `insufficient_evidence`, or `failed` (never `complete`) and `reproduction_verdict` MUST NOT be `reproducible`.
- Never invent benchmark scores, zero-fill missing numbers, or leave `TBD`/`TODO` placeholders.
- Full schema, rubric, and verified synthetic example: [README.md](README.md), [references/scorecard.md](references/scorecard.md), [example/README.md](example/README.md).
