---
name: paper-reproduction-method-verification
description: Audit paper reproduction and numerical method verification tasks by capturing runtime environments, inventorying sources, recovering paper/code/missing parameters, executing bundled methods with logged telemetry, running sensitivity/ablation probes on deviations, auditing exact signed/relative deltas against tolerances, and writing neutral evidence-bounded attributions via /skills/weekly-skill/scripts/reading_task_audit.py. Use when verifying paper claims, reproducing candidate methods, or auditing scientific reading outputs.
---

# Paper Reproduction & Method Verification

Execute evidence-backed parameter, code, and metric verification grounded strictly in `/input/` files. Never infer content from labels, fabricate missing software/data/run outputs, or present organizer synthetic trials as original author repositories, physical experiments, or full benchmark reproductions.

## 1. Native Contract, Source Inventory & Environment Capture

1. Read `/input/case.json`, `task.md`, `output_contract`, and all actual source files (paper text/PDF, appendices, code, configs, logs) first. **Honor the case's native `output_contract` keys, path style (including `/input/...`), and field shapes verbatim** before adding supplementary audit fields.
2. Inventory inputs and capture the exact runtime environment (`python_version`, installed libraries, CPU/hardware, `timestamp_utc`, seeds):
   ```bash
   python3 /skills/weekly-skill/scripts/reading_task_audit.py inventory --root /input --out /app/work/inventory.json
   ```
3. Record SHA-256 digests for present files and log missing/unreadable repos, weights, or datasets explicitly. Flag organizer synthetic trials as `synthetic_proxy_scope`.

## 2. Parameter Recovery, Logged Execution & Sensitivity Probes

1. **Parameter Extraction Matrix**: Extract hyperparameters, preprocessing, data splits, evaluation metrics, and pre-declared tolerances across paper text, appendices, and code. Distinguish `paper_explicit`, `code_default` (`code_inferred`), `missing_underspecified`, and `self_configured`. Retain conflicting values with exact locators and log conflicts in `uncertainties`.
2. **Logged Method Execution**: Run all bundled candidate numerical methods under `/app/work` with exact stdout/stderr/exit-code logging (never copy paper values as run outputs):
   ```bash
   python3 /skills/weekly-skill/scripts/reading_task_audit.py run-method --method-id <id> --cmd "<cmd>" --cwd /app/work --out /app/work/run_<id>.json
   ```
3. **Sensitivity / Ablation Probes on Deviations**: When a reproduced metric falls outside tolerance, run targeted controlled probes (`sensitivity_probes[]`) when feasible—e.g., `seed_variance` across multiple seeds, `parameter_override` aligning conflicting code defaults to paper values, or `normalization_check` / `split_check` / `implementation_check`—and record observed deltas.

## 3. Exact Numerical Parity & Evidence-Bounded Attribution

Keep each source scalar's sign, decimal notation, and percent marker verbatim in its `raw_value` or `paper_raw_value`. Pair it with a finite JSON number in the source scale. For an explicit percentage-to-fraction normalization, declare `unit: "fraction"` (or `paper_unit` for a paper metric). Review any extraction findings before using the value in a comparison.

1. **Exact Parity Math**: For every comparable metric, compute native JSON `delta = reproduced_value - paper_value`, `abs_delta = |delta|`, `rel_delta_pct = (delta / |paper_value|) * 100` (`null` if `paper_value == 0`), and `within_tolerance = |delta| <= max(abs_tol, rel_tol * |paper_value|)`. Ensure `reproduced_value` matches logged `method_runs[].outputs`.
2. **Evidence-Bounded Discrepancy Attribution**: Cover every out-of-tolerance metric in `discrepancy_attributions[]`:
   - Use `confidence: "verified_direct"` **ONLY** with direct controlled diagnostic proof (a controlled `sensitivity_probes[]` override or exact line-level code/formula proof).
   - When original private data, weights, or author code are unavailable and multiple factors remain unisolated, use `cause_category: "undetermined_multi_factor"` with `>= 2` concrete `candidate_causes` and neutral wording (`confidence: "undetermined"` or `"plausible_unverified"`). Never assert unverified causal certainty (`"proves that"`, `"definitely caused by"`, `"solely caused by"`).

## 4. Contract-Friendly Self-Audit & Honest Status

1. Work in `/app/work`; save an honest partial `/app/output/result.json` early and refine within the 64-request / 900s / 16384-token budget.
2. Preserve all native `output_contract` fields and `case_id` verbatim, and include supplementary audit evidence where helpful:
   - `environment_snapshot`: `{timestamp_utc, python_version, platform, cpu_count, packages, seeds}`
   - `parameters[]`: `{id, name, value, raw_value, provenance, source_id, location, lines, quote}`
   - `method_runs[]` & `sensitivity_probes[]`: real logged commands, exit codes, stdout/stderr, outputs, and controlled probe deltas
   - `metric_comparisons[]`, `discrepancy_attributions[]`, `uncertainties[]`, and `change_records[]`
3. Run the contract-friendly, non-blocking-by-default self-audit (accepts `/input/...` paths and flexible `sources`/`uncertainties` shapes while catching arithmetic mismatches, fabricated/inconsistent runs, causal overclaiming, and dishonest status):
   ```bash
   python3 /skills/weekly-skill/scripts/reading_task_audit.py verify-extraction --result /app/output/result.json --sources-dir /input
   python3 /skills/weekly-skill/scripts/reading_task_audit.py verify-result --result /app/output/result.json
   ```
4. **Blocking-Uncertainty Honesty**: Whenever any source is missing/unreadable, any blocking uncertainty exists (missing code/data/hyperparams/seeds, conflicts, synthetic proxy scope, execution errors), any method run fails, or any metric is out of tolerance, `status` MUST be `partial`, `insufficient_evidence`, or `failed` (never `complete`) and `reproduction_verdict` MUST NOT be `reproducible`.
5. Never invent benchmark scores, zero-fill missing numbers, or leave `TBD`/`TODO` placeholders.
6. Full schema, checklist, and verified synthetic example: [README.md](README.md), [references/scorecard.md](references/scorecard.md), [example/README.md](example/README.md).
