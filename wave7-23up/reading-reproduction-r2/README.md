# Paper Reproduction & Method Verification Skill (`challenge-da62e8d4` — R2)

A deterministic, evidence-backed Skill for **paper reproduction and numerical method verification** (*参数/代码/指标验算与差异归因*). It guides an agent through unified source inventory, timestamped environment capture, cross-source parameter recovery, executing bundled candidate numerical methods with exact signed/relative delta and tolerance verification, neutral evidence-bounded discrepancy attribution, and 3-gate JSON self-auditing.

## Scope & Core Principles

1. **Read Real Inputs First**: Inspect `/input/case.json`, `task.md`, `output_contract`, and all actual source files before making claims. Never infer content from labels or fabricate missing repositories, software state, or scientific data.
2. **Unified Portable Provenance**: Every `sources[].path` MUST share a single clean POSIX relative directory prefix (e.g., `sources/...`; no bare filenames, no mismatched prefixes, no absolute/Windows/`..` paths), and every `present` source MUST carry a verified 64-hex lowercase `sha256`.
3. **Single-Canonical Schema**: Emit `metric_comparisons[]` as the sole canonical comparison array. Never duplicate `metric_comparisons[]` and `comparisons[]` side by side.
4. **Exact Delta & Tolerance Math**: Recompute signed `delta = reproduced_value - paper_value`, `abs_delta`, `rel_delta_pct = (delta / |paper_value|) * 100` (`null` if `paper_value == 0`), and `within_tolerance` against pre-declared `abs_tol`/`rel_tol` using native JSON numbers paired with verbatim `paper_raw_value`.
5. **Neutral, Evidence-Bounded Attribution**: Never assert an unverified causal root cause when multiple factors could explain a reproduction gap. Use `cause_category: "undetermined_multi_factor"` with `candidate_causes` (`>= 2`) and `confidence: "undetermined"` or `"plausible_unverified"` unless direct evidence proves causation (`confidence: "verified_direct"`).
6. **Blocking-Uncertainty Honesty**: Missing code/data/hyperparameters/seeds, synthetic proxy trials, failed runs, or out-of-tolerance metrics MUST be logged in typed `uncertainties[]` and downgrade `status` to `partial`/`insufficient_evidence`/`failed` (never `complete` or `reproducible`).

## Package Contents

- `SKILL.md` — Concise operational workflow and Harbor runtime contract.
- `scripts/reading_task_audit.py` — Pure Python 3.9+ stdlib deterministic 3-gate audit CLI (zero external dependencies).
- `references/scorecard.md` — Canonical schema specification, taxonomies, and hard audit gates.
- `example/` — Clearly labeled **synthetic** illustration with verified SHA-256 digests (`example/README.md`, synthetic paper excerpt, two synthetic candidate methods, and a passing `synthetic_result.json`).

## CLI Usage (`scripts/reading_task_audit.py`)

Requires Python 3.9+ (standard library only).

### Gate 1: `inventory`
Hashes all files under `--root` with portable POSIX relative paths and SHA-256 digests, detects symlinks/unreadable files, checks optional `--declared` manifests for missing files, and captures a timestamped `environment_snapshot`:
```bash
python3 scripts/reading_task_audit.py inventory --root /input --out /app/work/inventory.json
python3 scripts/reading_task_audit.py inventory --root /input --declared /input/case.json --out /app/work/inventory.json
```

### Gate 2: `verify-extraction`
Enforces single-canonical `metric_comparisons[]`, unified `sources[]` prefixes & verified SHA-256 hashes, `source_id` linkage, exact locators & verbatim quotes, native JSON numbers + verbatim `raw_value`, exact signed `delta` / `rel_delta_pct` / `within_tolerance` recomputation, zero cross-source context bleed, conflict surfacing, and neutral `discrepancy_attributions[]`:
```bash
python3 scripts/reading_task_audit.py verify-extraction \
  --result /app/output/result.json \
  --sources-dir /input
```

### Gate 3: `verify-result`
Validates `case_id`, `status`, `environment_snapshot` (including ISO-8601 `timestamp_utc`), `sources[]`, structured typed `uncertainties[]`, neutral `discrepancy_attributions[]`, `method_runs[]`, and blocking-uncertainty honesty:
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

- **Binary / PDF sources**: `verify-extraction` checks verbatim quotes against UTF-8 text files; for PDFs or binary assets, extract text into `/app/work` while keeping original file SHA-256 hashes and page/table/figure locators.
- **Unreachable repositories or restricted datasets**: Never fabricate missing inputs. Record `sources[].status` as `"missing"` or `"external_unavailable"`, reference the source ID in `uncertainties[]`, and set `status` to `"partial"` or `"insufficient_evidence"`.
- **Execution failures**: Preserve exact commands, exit codes, and error summaries in `method_runs[]`, log `category: "execution_error"` in `uncertainties[]`, and downgrade `status`.
