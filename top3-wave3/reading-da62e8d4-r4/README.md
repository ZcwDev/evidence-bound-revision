# Paper Reproduction & Numerical Method Verification Skill (`challenge-da62e8d4` — R4)

An ultra-lean, single-pass Skill for **paper numerical method execution and verification** (*论文数值方法的运行与验算*). It guides an agent to separate verbatim paper parameters/ICs/BCs from assumed or missing specs, run real executable Python numerical code with convergence/sensitivity checks, compute exact `abs_err` and `rel_err_pct` against tolerances, classify every target honestly, and run **at most 1** non-blocking self-audit at the end.

## Key Upgrades in R4

1. **Ultra-Lean Single-Pass Workflow (`SKILL.md` = 40 lines)**: Eliminates multi-gate CLI chains so the agent spends its 64-request budget on real reading, numerical execution, and verification, writing an honest `/app/output/result.json` + runnable `/app/output/verify_repro.py` within 50% of the budget (`<= 32` requests).
2. **Explicit Verbatim vs Assumed/Missing Spec Separation**: Strictly distinguishes `paper_explicit` parameters, initial conditions (ICs), and boundary conditions (BCs) from `assumed` (requiring `assumption_rationale`), `code_default`/`code_inferred`, and `missing_underspecified` (`value: null`) — never silently inventing missing parameters.
3. **Exact Numerical Parity & Target Classification**: Computes native JSON `delta`, `abs_err`, `rel_err_pct` (`null` when `paper_value == 0`), and `within_tolerance`, classifying every target as `reproduced_within_tolerance`, `discrepancy_detected`, or `blocked_missing_spec`.
4. **Anti-Fabrication & Single Non-Blocking Audit**: Cross-checks `reproduced_value` against logged `method_runs[].outputs` and `stdout`, validates `convergence_checks[]` data points, enforces honest `status: "partial"` whenever specs/sources/runs block full reproduction, and exits `0` by default (`--strict` exits `1`).

## Package Contents

- `SKILL.md` — Ultra-lean 40-line single-pass workflow and Harbor runtime contract.
- `scripts/reading_task_audit.py` — Pure Python 3.9+ stdlib single-pass `audit` CLI (zero external dependencies).
- `references/scorecard.md` — Verification checklist, taxonomies, and hard-error vs advisory rules.
- `example/` — Clearly labeled **synthetic** illustration (`example/README.md`, synthetic paper excerpt, two synthetic candidate scripts, and a passing `synthetic_result.json`).

## Single-Pass CLI Usage (`scripts/reading_task_audit.py`)

Inside Harness, run at most 1 audit call at the end:
```bash
python3 /skills/weekly-skill/scripts/reading_task_audit.py audit \
  --result /app/output/result.json \
  --sources-dir /input
```
Default mode prints structured JSON (`ok`, `errors`, `warnings`) and exits `0` (non-blocking). Add `--strict` to promote advisories to errors and exit `1` if any errors exist.

## Quick Self-Check on Synthetic Example

From the submission root directory:
```bash
python3 scripts/reading_task_audit.py audit --result example/synthetic_result.json --sources-dir example --strict
```
