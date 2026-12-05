# Literature Screening & Intelligent Ranking Skill (`r1-candidate`)

An auditable, deterministic Agent Skill for **Literature Screening & Intelligent Ranking** (`文献筛选与智能排序`, Bohrium 2026-12 `challenge-2dd1f64c`).

## What This Skill Solves

- **100% Candidate Conservation**: Every record in a finite candidate snapshot is explicitly assigned to `included`, `excluded`, or `needs_fulltext` — zero silent drops, zero duplicate counting, zero fabricated IDs.
- **Criterion-Mapped Screening & Dedup/Conflict Triage**: Every exclusion cites an explicit `EXC-*` reason code and evidence quote; preprint/duplicate exports are canonicalized (`EXC-DUP`, `EXC-PREPRINT-SUPERSEDED`); records with missing abstracts or unresolved reviewer conflicts are routed to `needs_fulltext` (`NFT-*`).
- **Transparent, Reproducible Multi-Criteria Ranking**: Ranks only `included` studies using declared weights (summing to `1.0`), per-criterion sub-scores, exact weighted composite score recomputation, and a deterministic tie-breaking chain.
- **Honest Harbor Reporting**: Enforces `status: "partial"` whenever missing abstracts, missing full-text, or unresolved conflicts block final inclusion decisions.

## Package Layout

```text
submission/
├── SKILL.md                         # Core Agent workflow & Harbor runtime instructions
├── README.md                        # Usage, methodology, CLI reference, and limits
├── references/
│   └── scorecard.md                 # Screening reason codes, ranking rubric, tie-break & dedup rules
├── scripts/
│   └── screening_rank_audit.py      # Pure Python 3 stdlib deterministic audit CLI
└── example/                         # Clearly synthetic end-to-end illustrative fixture
    ├── README.md
    ├── sample_candidates.json
    ├── sample_weights.json
    ├── sample_decisions.json
    └── sample_result.json
```

## Dependencies & Environment

- **Python**: Python 3.9+ standard library only (`argparse`, `json`, `math`, `pathlib`, `sys`). No external pip packages or network access required.
- **Platform compliance**: UTF-8 text files only (`.md`, `.py`, `.json`), no symlinks, well within 50 files / 500KB per file / 2MB total limits.

## CLI Verification Reference

Run all three subcommands against your working outputs before final delivery:

```bash
# 1. Verify 100% candidate conservation, exclusion reason codes, and ranking isolation
python3 scripts/screening_rank_audit.py verify-screening \
  --candidates example/sample_candidates.json \
  --decisions example/sample_decisions.json

# 2. Recompute weighted composite scores and verify monotonic rank order & tie-breaking
python3 scripts/screening_rank_audit.py verify-ranking \
  --weights example/sample_weights.json \
  --ranked example/sample_decisions.json

# 3. Validate Harbor result.json contract and enforce honest `partial` status
python3 scripts/screening_rank_audit.py verify-result \
  --result example/sample_result.json
```

Each subcommand prints a structured JSON audit report to stdout and exits `0` on `"ok": true` or `1` on any violation.

## Scope & Limitations

- Operates strictly on the provided finite candidate snapshot; does not query live bibliographic databases or claim global recall.
- Does not fabricate missing abstracts, publication years, DOIs, or full-text findings; unjudgeable records are held in `needs_fulltext` with `status: "partial"`.
- Full-text systematic review meta-analysis and manuscript drafting are out of scope.
