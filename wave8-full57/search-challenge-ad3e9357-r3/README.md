# Patent & Technical Literature Search Skill

Reproducible patent and technical literature search skill with structured CPC/IPC + Boolean multi-jurisdiction query guidance, claim-by-claim element mapping, strict prior-art temporal cutoff enforcement, legal-status verification, and a lean, contract-friendly Python 3.9+ stdlib audit CLI.

## Package Structure

```text
.
├── SKILL.md                           # Concise 5-step workflow & runtime contract
├── README.md                          # Usage, CLI reference, and scope boundaries
├── references/
│   └── patent_methodology.md          # CPC/IPC query matrix, kind codes, claim charts, auth tiers
├── scripts/
│   └── patent_audit.py                # Lean Python 3.9+ stdlib CLI (normalize & audit)
└── example/
    ├── README.md                      # Clearly labeled synthetic walkthrough
    ├── sample_records.json            # Synthetic raw records for normalize
    └── sample_result.json             # Synthetic Harbor result.json for audit
```

## Dependencies

- Python **3.9+** standard library only (zero third-party packages required).

## CLI Usage (`scripts/patent_audit.py`)

### 1. Normalize & Deduplicate Raw Records (`normalize`)

Canonicalizes patent publication numbers (`<CC><SERIAL><KIND>`) and DOIs, merges exact duplicates while preserving provenance, groups patent families without collapsing distinct kind codes (`A1` vs `B2`), and flags malformed/synthetic numbers, kind-code mismatches, and date inversions/conflicts.

```bash
python3 scripts/patent_audit.py normalize \
  --records /app/work/raw_records.json \
  --out /app/work/normalized.json
```

### 2. Contract-Friendly Audit of Final Result (`audit`)

Audits `/app/output/result.json` **without** requiring extra wrapper fields or conflicting with a case's `output_contract`. **Non-blocking by default** (returns exit code `0` with a structured JSON report so the agent is never trapped in validator-schema friction); pass `--strict` to exit `1` when `error_count > 0`.

```bash
python3 scripts/patent_audit.py audit \
  --result /app/output/result.json \
  --out /app/work/audit_report.json
```

Optional flags:
- `--target-priority-date YYYY-MM-DD`: Override or supply the target patent's effective priority date for strict prior-art cutoff checking.
- `--corpus-ids /path/to/ids.json`: Optional allowlist of valid corpus patent numbers to detect ungrounded/fabricated citations.
- `--strict`: Exit `1` if any domain error is found.

#### Real Patent-Domain Errors Caught by `audit`
1. **Post-priority-date "prior art" temporal leakage**: Flags any prior-art candidate whose earliest qualifying date is `>= target_priority_date`, plus chronological inversions (`filing_date < priority_date`, `publication_date < filing_date`).
2. **Fabricated / malformed patent numbers**: Validates `<CC><SERIAL><KIND>` across major WIPO offices (`US`, `EP`, `CN`, `WO`, `JP`, etc.), rejects synthetic/placeholder serials (`US00000000A1`, `US12345678B2`, `USXXXXXXX`), and optionally checks against `--corpus-ids`.
3. **Kind-code / stage conflation**: Flags pre-grant publications (`A1`/`A2`) mislabeled as `legal_status: "granted"`.
4. **Missing claim-element coverage & invalid novelty claims**: Detects unmapped independent claim elements and flags single-reference novelty/anticipation assertions that have unmet claim elements (requiring inventive-step/obviousness analysis instead).
5. **Unverified legal status & FTO overclaiming**: Flags definitive legal statuses lacking official registry `status_source` or citing secondary aggregators, and blocks FTO/infringement clearance claims when legal status is unknown or sources are unavailable.
6. **Excluded-record leakage, family overclaiming & dishonest `completed` status**: Catches excluded records appearing in `final_prior_art`, `observed_links_only` claiming exhaustive families/equal claim scope, and `status: "completed"` when sources or official legal-status checks are unavailable.

## Scope & Limitations

- Supports reproducible search scoping, CPC/IPC query design, identifier/family reconciliation, claim-element mapping, legal-status provenance, and technical literature alignment.
- Does **not** perform patent drafting, infringement rulings, freedom-to-operate (FTO) legal opinions, or patent valuation.
- Never bypasses paywalls, scrapes login-gated commercial databases, or fabricates missing registry or facsimile data.
