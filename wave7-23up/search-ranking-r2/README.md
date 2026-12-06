# Literature Screening & Intelligent Ranking Skill (`r2-candidate`)

An auditable, deterministic Agent Skill for **Literature Screening & Intelligent Ranking** (`文献筛选与智能排序`, Bohrium 2026-12 `challenge-2dd1f64c`).

## What This Skill Solves

- **100% Candidate Conservation & Isolation**: Every record in a finite candidate snapshot is assigned once in `screening_decisions[]` (`included`, `excluded`, or `needs_fulltext`) — zero dropped, duplicated, or fabricated IDs, and zero leakage of non-included records into `ranked_included[]`.
- **Single-Canonical Schema (Zero Redundancy)**: Enforces one canonical container per concept (`screening_decisions[]`, `dedup_clusters[]`, `ranking_meta`, top-level `ranked_included[]`) and rejects duplicate alias keys or formatted-string math breakdowns.
- **Transparent Multi-Criteria Ranking + Sensitivity Ablation**: Verifies normalized weights (`sum == 1.0`), forbids silent zero-filling of missing metrics, recomputes exact native numeric `composite_score`, verifies monotonic order and deterministic tie-breaking (`id asc` final), and runs leave-one-criterion-out (LOCO) + `±0.10` weight-perturbation stability checks.
- **Portable Provenance & Honest `partial` Reporting**: Enforces directory-prefixed relative POSIX `sources[]` with verified 64-hex SHA-256 digests, structured typed `uncertainties[]` (`{id, category, severity, affected_ids, description}`), and `status: "partial"` whenever `needs_fulltext`, missing metrics, or conflicts block final decisions.

## Package Layout

```text
submission/
├── SKILL.md                         # Crisp 51-line Agent workflow & Harbor runtime invariants
├── README.md                        # Usage, methodology, CLI reference, and limits
├── references/
│   └── scorecard.md                 # Screening codes, ranking/sensitivity protocol, schema contract
├── scripts/
│   └── screening_rank_audit.py      # Pure Python 3.9+ stdlib 3-gate deterministic audit CLI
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

Run all three subcommands before final delivery (example commands from `submission/`):

```bash
# Gate 1: Verify 100% candidate conservation, single-canonical schema, exclusion codes & isolation
python3 scripts/screening_rank_audit.py verify-screening \
  --candidates example/sample_candidates.json \
  --decisions example/sample_decisions.json

# Gate 2: Verify weights, no-zero-fill sub-scores, exact composite scores, tie-breaks & sensitivity
python3 scripts/screening_rank_audit.py verify-ranking \
  --weights example/sample_weights.json \
  --ranked example/sample_decisions.json \
  --check-sensitivity

# Gate 3: Verify single-canonical result.json, portable SHA-256 sources, typed uncertainties & honest partial
python3 scripts/screening_rank_audit.py verify-result \
  --result example/sample_result.json \
  --base-dir .
```

Each subcommand prints a structured JSON audit report and exits `0` on `"ok": true` or `1` on any violation.

## Scope & Limitations

- Operates strictly on the provided finite candidate snapshot; does not query live bibliographic databases or claim global recall.
- Never fabricates or silently zero-fills missing abstracts, publication years, DOIs, or ranking metrics; unjudgeable records remain in `needs_fulltext` with `status: "partial"`.
- Full-text systematic review meta-analysis and manuscript drafting are out of scope.
