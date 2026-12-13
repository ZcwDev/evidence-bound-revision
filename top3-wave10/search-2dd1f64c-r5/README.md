# Literature Screening & Intelligent Ranking Skill (`r5-candidate`)

An ultra-lean, single-pass, fairness-guarded Agent Skill for **Literature Screening & Intelligent Ranking** (`文献筛选与智能排序`, Bohrium 2026-12 `challenge-2dd1f64c`).

## What This Skill Solves

- **Fast 1-Pass Workflow + `--sync-computed` Deterministic Sync**: Reads `/input/` directly, emits canonical `/app/output/result.json`, and runs **1 single non-blocking CLI audit** (`verify-result --sync-computed`) that locks exact `composite_score`, tie-broken ranks, `prisma_summary`, and LOCO + `±0.10` sensitivity without wasting turns on intermediate files or arithmetic drift.
- **PRISMA-Style 100% Conservation Ledger & Actionable Triage Queue**: Enforces `total_candidates = included + excluded + needs_fulltext` and `unique_after_dedup = total - duplicates_removed` with per-code `EXC-*`/`NFT-*` audit breakdowns, verbatim evidence grounding & zero-fabricated metadata checks against `--candidates`, duplicate-cluster integrity (no chains/cycles), strict bucket isolation, and an ordered `triage_priority[]` queue for `needs_fulltext`.
- **Citation-Bias & Recency-Bias Fairness Guard**: Balances seminal foundational papers and recent empirical studies fairly by capping recency/citation weights (`<= 0.20` recommended, error if `> 0.35` or dominating relevance/rigor), warning against `year`/`citations` as tie-breaker #1, flagging recency/citation-driven top-k reversals, and guarding against title-keyword lexical traps.
- **Calibrated Study-Design Hierarchy & LOCO Rank-Reversal Diagnosis**: Anchors `methodological_rigor` to the evidence hierarchy (`meta-analysis / multi-center RCT > prospective cohort > retrospective > case report > preprint`) with sample-size (`n`) and RoB modifiers, strict no-silent-zero-fill checks, exact `composite_score = sum(w * s)`, contiguous ranks `1..N`, deterministic tie-breaking (`id asc` final), and LOCO + `±0.10` perturbation sensitivity.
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

The command prints a structured JSON audit report (`ok`, `counts`, `prisma_summary`, `traceability`, `grounding`, `dropped_ids`, `fabricated_ids`, `blocking_conditions`, `bias_guard`, `sensitivity`, `errors`, `warnings`) and exits `0` by default (or `1` with `--strict` when `"ok": false`). Pass `--sync-computed` to deterministically sync `composite_score`, tie-broken ranks, `ranking_meta.sensitivity`, and `prisma_summary` in-place.

## Scope & Limitations

- Operates strictly on the provided finite candidate snapshot; does not query live bibliographic databases or claim global recall.
- Never fabricates or silently zero-fills missing abstracts, publication years, DOIs, or ranking metrics; unjudgeable records remain in `needs_fulltext` with `status: "partial"`.
- Full-text systematic review meta-analysis and manuscript drafting are out of scope.
