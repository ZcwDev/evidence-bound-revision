# Literature Screening & Intelligent Ranking Skill (`r3-candidate`)

An auditable, contract-friendly Agent Skill for **Literature Screening & Intelligent Ranking** (`文献筛选与智能排序`, Bohrium 2026-12 `challenge-2dd1f64c`).

## What This Skill Solves

- **PICO-Traceable 100% Candidate Conservation & Strict Isolation**: Every record in a finite snapshot is assigned once (`included`, `excluded`, or `needs_fulltext`) with explicit PICO/eligibility criterion codes (`EXC-*` / `NFT-*`), verbatim abstract evidence quotes, duplicate-cluster integrity (no chains/cycles), and zero leakage of non-included records into `ranked_included[]`.
- **Calibrated Study-Design Hierarchy & RoB/Sample-Size Ranking**: Replaces ad-hoc scoring with calibrated `[0.0, 1.0]` / `[0, 5]` anchors anchored to the evidence hierarchy (`meta-analysis / multi-center RCT > prospective cohort > retrospective > case report > editorial/preprint`), sample-size (`n`) and risk-of-bias (RoB) weighting, strict no-silent-zero-fill checks, and deterministic tie-breaking (`id asc` final).
- **LOCO & Perturbation Sensitivity + Rank-Reversal Diagnosis**: Recomputes exact native numeric `composite_score` and runs leave-one-criterion-out (LOCO) + `±0.10` weight perturbation, emitting `top1_stable`, `top_k_set_stable`, `top_k_order_stable`, `kendall_tau_min`, `max_rank_shift`, `most_influential_criterion`, and exact `rank_reversals[]`.
- **Native-Contract-First Harbor Packaging**: Honors the case's native `output_contract` verbatim (accepting `/input/...` paths and plain-string or structured `sources[]` / `uncertainties[]`), avoids redundant alias containers, verifies declared SHA-256 digests on disk, and enforces honest `status: "partial"` whenever blocking conditions exist.

## Package Layout

```text
submission/
├── SKILL.md                         # Crisp 49-line Agent workflow & Harbor runtime invariants
├── README.md                        # Usage, methodology, CLI reference, and limits
├── references/
│   └── scorecard.md                 # PICO codes, study-design/RoB rubric, sensitivity & contract guide
├── scripts/
│   └── screening_rank_audit.py      # Pure Python 3.9+ stdlib contract-friendly 3-gate audit CLI
└── example/                         # Synthetic end-to-end fixture with verified SHA-256 digests
    ├── README.md
    ├── sample_candidates.json
    ├── sample_weights.json
    ├── sample_decisions.json
    └── sample_result.json
```

## Dependencies & Environment

- **Python**: Python 3.9+ standard library only (`argparse`, `functools`, `hashlib`, `json`, `math`, `pathlib`, `re`, `sys`). Zero external packages or network access required.
- **Platform compliance**: UTF-8 text files only (`.md`, `.py`, `.json`), no symlinks, no `.xml`/`.svg` assets, well within 50 files / 500KB per file / 2MB total limits.

## 3-Gate CLI Verification Reference

In Harbor runtime, invoke `/skills/weekly-skill/scripts/screening_rank_audit.py`. Local smoke test from `submission/`:

```bash
# Gate 1: Verify 100% conservation, PICO exclusion codes, dedup clusters & ranking isolation
python3 scripts/screening_rank_audit.py verify-screening \
  --candidates example/sample_candidates.json \
  --decisions example/sample_decisions.json

# Gate 2: Verify weights, no-zero-fill sub-scores, exact scores, tie-breaks & rank-reversal diagnosis
python3 scripts/screening_rank_audit.py verify-ranking \
  --weights example/sample_weights.json \
  --ranked example/sample_decisions.json \
  --check-sensitivity

# Gate 3: Contract-friendly result.json audit (sources, uncertainties, honest partial & embedded checks)
python3 scripts/screening_rank_audit.py verify-result \
  --result example/sample_result.json \
  --base-dir .
```

Each subcommand prints a structured JSON audit report and exits `0` on `"ok": true` or `1` on any real violation.

## Scope & Limitations

- Operates strictly on the provided finite candidate snapshot; does not query live bibliographic databases or claim global recall.
- Never fabricates or silently zero-fills missing abstracts, publication years, DOIs, or ranking metrics; unjudgeable records remain in `needs_fulltext` with `status: "partial"`.
- Full-text systematic review meta-analysis and manuscript drafting are out of scope.
