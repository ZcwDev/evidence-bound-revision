# Paper Reproduction & Method Verification Skill (`challenge-da62e8d4`)

A deterministic, evidence-backed Skill for **paper reproduction and numerical method verification** (*参数/代码/指标验算与差异归因*). It guides an agent through source inventory, actual runtime environment capture, cross-source parameter recovery, executing bundled candidate numerical methods against pre-declared tolerances, discrepancy attribution, and self-auditing the final JSON output.

## Scope & Core Principles

1. **Read Real Inputs First**: Inspect `/input/case.json`, `task.md`, `output_contract`, and all actual source files before making claims. Never infer content from labels or fabricate missing repositories, software state, or scientific data.
2. **Honest Reproduction Scope**: Organizer-supplied synthetic trials are **not** original author repositories, physical experiments, or full PMLB reproductions. Missing original datasets/code MUST remain explicitly logged in `sources[]` (`status: "missing"`) and `uncertainties[]` (`category: "missing_source"` / `"synthetic_proxy_scope"`).
3. **Execute Both Candidate Methods**: Actually run both bundled candidate numerical methods under `/app/work`, recording exact commands, exit codes, and outputs.
4. **Pre-Declared Tolerances & Attribution**: Compare reproduced metrics against paper targets under explicit `abs_tol` / `rel_tol` tolerances, separating numerical jitter (`within_tolerance: true`) from real discrepancies (`within_tolerance: false`) and attributing discrepancies to concrete verifiable causes.

## Package Contents

- `SKILL.md` — Operational workflow and Harbor runtime contract for the agent.
- `scripts/reading_task_audit.py` — Pure Python 3 standard-library deterministic audit CLI (zero external dependencies).
- `references/scorecard.md` — Output schema specification, provenance/attribution taxonomies, and self-audit rubric.
- `example/` — Clearly labeled **synthetic** illustration (`example/README.md`, synthetic paper excerpt, two synthetic candidate methods, and a passing `synthetic_result.json`).

## CLI Usage (`scripts/reading_task_audit.py`)

Requires Python 3.9+ (standard library only).

### 1. Inventory input sources
Hashes all files under `--root` with portable POSIX relative paths and SHA-256 digests, detects symlinks/unreadable files, checks optional declared manifests for missing files, and records an actual runtime environment snapshot:
```bash
python3 scripts/reading_task_audit.py inventory --root /input --out /app/work/inventory.json
# Optional declared manifest check:
python3 scripts/reading_task_audit.py inventory --root /input --declared /input/case.json --out /app/work/inventory.json
```

### 2. Verify extraction & cross-source provenance
Checks `source_id -> sources[].id` linkage, exact line/section locators, verbatim evidence quotes, native JSON numbers paired with verbatim `raw_value`, pre-declared tolerance arithmetic, zero cross-source context bleed, and explicit surfacing of cross-source conflicts in `uncertainties[]`:
```bash
python3 scripts/reading_task_audit.py verify-extraction \
  --result /app/output/result.json \
  --sources-dir /input
```

### 3. Verify final result contract & honest status
Validates `case_id`, `status`, `sources[]`, structured typed `uncertainties[]` (`{id, category, severity, affected_ids, description}`), `method_runs[]`, `environment_snapshot`, and enforces `partial`/`insufficient_evidence`/`failed` whenever missing/unreadable materials, unresolved conflicts, failed runs, or out-of-tolerance discrepancies exist:
```bash
python3 scripts/reading_task_audit.py verify-result \
  --result /app/output/result.json
```

## Quick Self-Check on Synthetic Example

From the submission root directory:
```bash
python3 scripts/reading_task_audit.py inventory --root example
python3 scripts/reading_task_audit.py verify-extraction --result example/synthetic_result.json --sources-dir example
python3 scripts/reading_task_audit.py verify-result --result example/synthetic_result.json
```

## Limitations & Failure Handling

- **Binary / PDF sources**: `verify-extraction` verifies verbatim quotes directly against UTF-8 text sources; for PDFs or binary assets, extract text into `/app/work` and still preserve page/table/figure locators and SHA-256 hashes of the original files.
- **Unreachable repositories or restricted datasets**: Never fabricate missing inputs. Mark `sources[].status` as `"missing"` or `"external_unavailable"`, log a typed uncertainty, and set `status` to `"partial"` or `"insufficient_evidence"`.
- **Execution failures**: If a candidate method fails (`exit_code != 0`), preserve the exact command, exit code, and error summary in `method_runs[]` and log `category: "execution_error"` in `uncertainties[]`.
