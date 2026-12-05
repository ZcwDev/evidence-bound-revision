---
name: paper-reproduction-method-verification
description: Audit paper reproduction and numerical method verification tasks by inventorying input sources with SHA-256 hashes, capturing actual runtime environments, recovering parameters across paper/appendix/code, executing bundled candidate numerical methods against pre-declared tolerances, attributing discrepancies, and running deterministic JSON verification via scripts/reading_task_audit.py. Use when verifying paper claims, reproducing candidate methods, or auditing evidence-backed scientific reading outputs.
---

# Paper Reproduction & Method Verification

Execute evidence-backed verification for parameter, code, and metric reproduction tasks grounded strictly in `/input/` files. Never infer source content from labels, fabricate missing software/data, or present organizer synthetic trials as original author code, physical experiments, or full PMLB reproductions.

## 1. Source Inventory & Scope Boundary

1. Read `/input/case.json`, `task.md`, `output_contract`, and all actual source files (paper text/PDF, appendices, code, configs, logs) before making any claim.
2. Hash and catalog all input artifacts with the bundled pure-stdlib CLI (`/skills/weekly-skill/scripts/reading_task_audit.py` in Harness):
   ```bash
   python3 scripts/reading_task_audit.py inventory --root /input --out /app/work/inventory.json
   ```
3. Preserve portable relative paths (e.g., `sources/paper.txt`; never host absolute paths or `..`) and 64-hex SHA-256 digests. Log missing or unreadable repositories/datasets explicitly as `status: "missing"` or `"unreadable"` in `sources[]` and in `uncertainties[]` — never skip or fabricate them.
4. State scope limits explicitly whenever running organizer-supplied synthetic trials instead of original author repositories, physical experiments, or full benchmark suites (`category: "synthetic_proxy_scope"`).

## 2. Environment, Parameters & Candidate Method Execution

1. **Actual Environment Snapshot**: Record actual Python version, OS/architecture, key library versions, random seeds, and exact shell commands executed in `/app/work`. Flag mismatches against paper-declared dependencies or hardware as `environment_mismatch`.
2. **Parameter Recovery**: Align hyperparameters across paper body, appendix, and code defaults. Label each parameter's provenance (`paper_explicit`, `code_inferred`, or `self_configured`). When paper and code disagree, retain both values, cite exact locators, and log a `parameter_conflict` uncertainty rather than silently overriding.
3. **Execute Both Candidate Methods**: Actually run both bundled candidate numerical methods under `/app/work` and capture commands, exit codes, and raw outputs. Never estimate or copy paper numbers as run outputs.
4. **Tolerance Comparison & Discrepancy Attribution**: Compare reproduced metrics against paper targets using pre-declared tolerances (`abs_tol`, `rel_tol`) and explicit statistical definitions. Distinguish numerical jitter (`within_tolerance: true`) from real discrepancies (`within_tolerance: false`), and attribute each discrepancy to verifiable causes (`environment`, `data_or_split`, `implementation`, `parameter_conflict`, `paper_underspecification`, `synthetic_proxy_scope`).

## 3. Evidence Provenance & Deterministic Self-Audit

Every extracted record (`claims[]`, `parameters[]`, `metric_comparisons[]`) MUST satisfy:
- **Source linkage & locators**: `source_id` matches `sources[].id`; include exact `location` (page/section/table/symbol) and `lines` (e.g., `L12-L15`) plus a verbatim `quote` from that source.
- **Native numbers + verbatim text**: Numeric `value`/`paper_value`/`reproduced_value` MUST be native JSON `int`/`float` (never numeric strings; `0` stays `0`, missing stays `null`), paired with verbatim `raw_value`/`paper_raw_value`.
- **Zero context bleed & explicit conflicts**: Never transplant qualifiers, cohorts, or denominators from one source onto another; surface all cross-source conflicts in `uncertainties[]`.

Before finishing `/app/output/result.json`, run all three verification gates and fix every failure:
```bash
python3 scripts/reading_task_audit.py inventory --root /input --out /app/work/inventory.json
python3 scripts/reading_task_audit.py verify-extraction --result /app/output/result.json --sources-dir /input
python3 scripts/reading_task_audit.py verify-result --result /app/output/result.json
```

## 4. Output Contract, Honest Status & Guardrails

- Work in `/app/work`; save an honest partial `/app/output/result.json` early and refine incrementally within the 64-request / 900s / 16384-token budget.
- Minimal provenance skeleton for `/app/output/result.json`:
  - `sources[]`: `{id, path: "sources/...", status: "present|missing|unreadable|external_unavailable", sha256?}`
  - `parameters[]`: `{id, name, value, raw_value, provenance, source_id, location, lines, quote}`
  - `metric_comparisons[]`: `{id, method_id, metric, source_id, location, lines, quote, paper_value, paper_raw_value, reproduced_value, abs_tol, rel_tol, within_tolerance}`
  - `uncertainties[]`: `{id, category, severity: "high|medium|low", affected_ids: [...], description}`
- Include `case_id`, `status` (`complete` | `partial` | `insufficient_evidence` | `failed`), `reproduction_verdict` (`reproducible` | `partially_reproducible` | `not_reproducible` | `insufficient_evidence`), `environment_snapshot`, `method_runs`, `discrepancy_attributions`, `claims`, `change_records`, and all original `output_contract` fields.
- Whenever any source is missing/unreadable, any cross-source conflict or out-of-tolerance metric remains unresolved, any candidate method run fails, or only synthetic proxy trials were available, `status` MUST be `partial`, `insufficient_evidence`, or `failed` (never `complete`), and `reproduction_verdict` MUST NOT be `reproducible`.
- Never invent benchmark scores, zero-fill missing numbers, or leave placeholder strings (`TBD`/`TODO`).
- Detailed usage, rubric, and synthetic examples: [README.md](README.md), [references/scorecard.md](references/scorecard.md), [example/README.md](example/README.md).
