# Paper Reproduction & Method Verification Skill (`challenge-da62e8d4`)

A contract-friendly, evidence-backed Skill for **paper reproduction and numerical method verification** (*参数/代码/指标验算与差异归因*). It guides an agent through native-contract preservation, enriched environment capture, 4-way parameter provenance recovery, logged candidate method execution, controlled sensitivity/ablation probes on deviations, exact signed/relative delta parity audits, and neutral evidence-bounded discrepancy attribution.

## Key Upgrades in R3

1. **Native-Contract-First & Non-Blocking CLI**: Honors each case's `output_contract` verbatim—accepting `/input/...` paths and both plain-string and structured-object `sources[]`/`uncertainties[]` without false schema rejections, while keeping hard error gates for genuine reproduction failures (arithmetic mismatches, fabricated/inconsistent runs, causal overclaiming, dishonest `complete`/`reproducible` status, and provenance fraud). Pass `--strict` for full structured schema enforcement.
2. **Exact Harness CLI Paths**: All `SKILL.md` commands invoke `/skills/weekly-skill/scripts/reading_task_audit.py` directly so execution from `/app/work` never fails on relative paths.
3. **Executable Run Telemetry (`run-method`)**: Captures real command execution (`command`, `cwd`, `timestamp_utc`, `duration_sec`, `exit_code`, `status`, `stdout`, `stderr`, `stdout_sha256`, parsed JSON `outputs`) and cross-checks `metric_comparisons[].reproduced_value` against logged `method_runs[].outputs`.
4. **Enriched Environment & 4-Way Parameter Provenance**: Records `python_version`, installed scientific libraries (`numpy`, `scipy`, `pandas`, `scikit-learn`, `torch`, etc.), CPU/hardware, and seeds; distinguishes `paper_explicit`, `code_default` (`code_inferred`), `missing_underspecified`, and `self_configured`.
5. **Controlled Sensitivity / Ablation Probes (`sensitivity_probes[]`)**: When a metric deviates out of tolerance, runs targeted probes (`seed_variance`, `parameter_override`, `normalization_check`, `split_check`, `implementation_check`) to distinguish direct verified causes from `undetermined_multi_factor` gaps.

## Package Contents

- `SKILL.md` — Concise 50-line operational workflow and Harbor runtime contract.
- `scripts/reading_task_audit.py` — Pure Python 3.9+ stdlib deterministic 4-subcommand CLI (zero external dependencies).
- `references/scorecard.md` — Reproduction checklist, taxonomies, and hard-error vs advisory-warning matrix.
- `example/` — Clearly labeled **synthetic** illustration (`example/README.md`, synthetic paper excerpt, two synthetic candidate scripts, and a passing `synthetic_result.json` including a controlled parameter-override probe).

## CLI Usage (`scripts/reading_task_audit.py`)

Requires Python 3.9+ (standard library only). Inside Harness, invoke via `/skills/weekly-skill/scripts/reading_task_audit.py`.

### 1. `inventory` — Hash Sources & Capture Enriched Environment
```bash
python3 /skills/weekly-skill/scripts/reading_task_audit.py inventory --root /input --out /app/work/inventory.json
python3 /skills/weekly-skill/scripts/reading_task_audit.py inventory --root /input --declared /input/case.json --out /app/work/inventory.json
```

### 2. `run-method` — Execute Candidate Method & Log Telemetry
```bash
python3 /skills/weekly-skill/scripts/reading_task_audit.py run-method \
  --method-id method_a \
  --cmd "python3 /input/method_a.py" \
  --cwd /app/work \
  --seed 42 \
  --out /app/work/run_method_a.json
```

### 3. `verify-extraction` — Audit Parity Math, Run Consistency, Quotes & Attributions
```bash
python3 /skills/weekly-skill/scripts/reading_task_audit.py verify-extraction \
  --result /app/output/result.json \
  --sources-dir /input
```

### 4. `verify-result` — Audit Contract Integrity, Probes, Neutrality & Honest Status
```bash
python3 /skills/weekly-skill/scripts/reading_task_audit.py verify-result \
  --result /app/output/result.json
```

By default, `verify-extraction` and `verify-result` exit `0` with structured `ok`, `errors`, and `warnings` JSON (non-blocking); add `--strict` to promote style/schema advisories to errors and exit `1` on any error.

### Source numbers and units

- In `claims[]` and `parameters[]`, pair `value` with `raw_value`. In metric comparisons, pair `paper_value` with `paper_raw_value`. For an optional parameter `paper_value`, provide `paper_raw_value` when its cited evidence supplies that value. The verifier checks the complete printed token within the cited lines or quote and compares its parsed value to the paired JSON number.
- Use the source's scale by default. For a printed `25%`, use `25` or set `unit` to `fraction` and use `0.25`. For a printed `0.25` that is explicitly a fraction, use `raw_unit: "fraction"` with `unit: "%"` to report `25`. Metric equivalents are `paper_raw_unit` and `paper_unit`. Record the original percentage marker in the raw field.
- Ordinary decimals, signed values, grouped thousands, and e-notation are supported. Keep other source units such as `mm` in the raw field and leave the paired native `value` or `paper_value` in that source unit. Record and independently verify any physical-unit conversion in a separate calculation before comparing results. Check the reported `ok` field when using the CLI without `--strict`.

## Quick Self-Check on Synthetic Example

From the submission root directory:
```bash
python3 scripts/reading_task_audit.py inventory --root example
python3 scripts/reading_task_audit.py run-method --method-id synthetic_method_a --cmd "python3 example/sources/synthetic_method_a.py" --seed 42
python3 scripts/reading_task_audit.py verify-extraction --result example/synthetic_result.json --sources-dir example --strict
python3 scripts/reading_task_audit.py verify-result --result example/synthetic_result.json --strict
```

## Limitations & Failure Handling

- **Binary / PDF sources**: Quote verification checks UTF-8 text files; for PDFs or binary inputs, extract text into `/app/work` while keeping original SHA-256 digests and page/table/figure locators.
- **Unavailable repositories, weights, or datasets**: Never fabricate missing inputs. Log them as `missing`/`external_unavailable`, cite them in `uncertainties`, use `undetermined_multi_factor` with `>= 2` `candidate_causes` if gaps cannot be isolated, and downgrade `status` to `partial` or `insufficient_evidence`.
- **Execution errors or timeouts**: `run-method` records non-zero exit codes (and exit code `124` on timeout) with captured `stderr`; log `execution_error` in `uncertainties` and downgrade `status`.
