# Literature Screening & Intelligent Ranking Skill (`r4-candidate`)

An ultra-lean, single-pass, contract-friendly Agent Skill for **Literature Screening & Intelligent Ranking** (`文献筛选与智能排序`, Bohrium 2026-12 `challenge-2dd1f64c`).

## What This Skill Solves

- **Fast 1-Pass Workflow (Zero Intermediate Gate Overhead)**: Reads `/input/` directly, emits canonical `/app/output/result.json`, and runs **1 single non-blocking CLI audit** (`verify-result`) instead of 3 mandatory blocking gates and 3 intermediate work files.
- **PICO-Traceable 100% Candidate Conservation & Strict Isolation**: Every record in a finite snapshot is assigned once (`included`, `excluded`, or `needs_fulltext`) with explicit PICO/eligibility criterion codes (`EXC-*` / `NFT-*`), verbatim abstract evidence quotes, duplicate-cluster integrity (no chains/cycles), and zero leakage of non-included records into `ranked_included[]`.
- **Calibrated Study-Design Hierarchy & RoB/Sample-Size Ranking**: Anchors `methodological_rigor` to the evidence hierarchy (`meta-analysis / multi-center RCT > prospective cohort > retrospective > case report > preprint`), sample-size (`n`) and risk-of-bias (RoB) weighting, strict no-silent-zero-fill checks, exact `composite_score = sum(w * s)`, contiguous ranks `1..N`, and deterministic tie-breaking (`id asc` final).
- **LOCO & Perturbation Sensitivity + Rank-Reversal Diagnosis**: Deterministically computes leave-one-criterion-out (LOCO) + `±0.10` weight perturbation sensitivity, emitting `top1_stable`, `top_k_set_stable`, `top_k_order_stable`, `kendall_tau_min`, `max_rank_shift`, `most_influential_criterion`, and exact `rank_reversals[]`.
- **Native-Contract-First Harbor Packaging**: Honors the case's native `output_contract` verbatim (accepting `/input/...` paths and plain-string or structured `sources[]` / `uncertainties[]`), avoids redundant alias containers, verifies declared SHA-256 digests on disk, and enforces honest `status: "partial"` whenever blocking conditions exist.

## Package Layout

```text
submission/
├── SKILL.md                         # Ultra-lean <=48-line 1-pass Agent workflow & Harbor invariants
├── README.md                        # Usage, methodology, single-pass CLI reference, and limits
├── references/
│   └── scorecard.md                 # PICO codes, study-design/RoB rubric, sensitivity & contract guide
├── scripts/
│   └── screening_rank_audit.py      # Pure Python 3.9+ stdlib single-pass non-blocking audit CLI
└── example/                         # Synthetic end-to-end fixture with verified SHA-256 digests
    ├── README.md
    ├── sample_candidates.json
    ├── sample_weights.json
    ├── sample_decisions.json
    └── sample_result.json
```

## Dependencies & Environment

- **Python**: Python 3.9+ standard library only (`argparse`, `functools`, `hashlib`, `json`, `math`, `pathlib`, `re`, `sys`). Zero external packages or network access required.
- **Platform compliance**: Pure UTF-8 text files only (`.md`, `.py`, `.json`), no symlinks, no binaries, no `__pycache__`, well within 50 files / 500KB per file / 2MB total limits.

## Single-Pass CLI Verification Reference

In Harbor runtime, invoke `/skills/weekly-skill/scripts/screening_rank_audit.py`. Local smoke test from `submission/`:

```bash
# Single-pass non-blocking audit (exits 0 by default with structured errors/warnings; --strict exits 1)
python3 scripts/screening_rank_audit.py verify-result \
  --result example/sample_result.json \
  --candidates example/sample_candidates.json \
  --base-dir . \
  --strict
```

The command prints a structured JSON audit report (`ok`, `counts`, `traceability`, `dropped_ids`, `fabricated_ids`, `blocking_conditions`, `sensitivity`, `errors`, `warnings`) and exits `0` by default (or `1` with `--strict` when `"ok": false`).

## Scope & Limitations

- Operates strictly on the provided finite candidate snapshot; does not query live bibliographic databases or claim global recall.
- Never fabricates or silently zero-fills missing abstracts, publication years, DOIs, or ranking metrics; unjudgeable records remain in `needs_fulltext` with `status: "partial"`.
- Full-text systematic review meta-analysis and manuscript drafting are out of scope.
