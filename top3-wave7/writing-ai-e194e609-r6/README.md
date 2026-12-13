# Scholarly De-AI & Fidelity-Locked Rewriting (R6)

R6 adds a mandatory silent adversarial self-review before delivery: after the first rewrite, re-check invariants, authorial stance, argument turn, over-compression, and template residue; revise once if any check fails, then re-run Gate 2. It retains R5's authorial-stance and argument-turn rules.

Entry point: `SKILL.md`. Deterministic stdlib audit CLI: `scripts/rewrite_audit.py`. Reference guide: `references/de-ai-rubric.md`. Verified worked example: `example/`.

## Quickstart (3-Gate Workflow)

1. **Gate 1 — Profile source & lock invariants** (supports `.docx`, `.txt`, `.md`, `.json`):
   ```bash
   python3 /skills/weekly-skill/scripts/rewrite_audit.py profile-source --source example/source_passage.txt
   ```
   For Word manuscripts (`.docx`), `profile-source` parses body paragraphs, `w:tbl` tables, yellow highlights (`w:highlight` and shading), and `word/comments.xml`, separating numbered targets (`E01..E0N`) from untouched read-only context.

2. **Rewrite** using the structural de-AI and invariant-locking protocol in `SKILL.md` and `references/de-ai-rubric.md`.

3. **Gate 2 — Verify invariant fidelity & de-AI-fication**:
   ```bash
   python3 /skills/weekly-skill/scripts/rewrite_audit.py verify-rewrite \
     --source example/source_passage.txt \
     --rewrite example/rewritten_passage.txt
   ```
   Non-blocking by default (`exit 0` with structured `errors` and `warnings`; pass `--strict` to exit non-zero on errors). Checks exact numbers, compound units/exponents (`150 mA cm^-2`), statistics, citations, negation polarity, normative modals, research status, causal overclaims, residual AI clichés, participle tail-clauses, burstiness CV, meta-commentary leaks, and length bounds.

4. **Gate 3 — Verify delivery package & native contract**:
   ```bash
   python3 /skills/weekly-skill/scripts/rewrite_audit.py verify-package --package-dir example
   ```
   Honors the task's native `output_contract` (`result.json` with `case_id`, `result`, `evidence`, `status`, `uncertainties`) and optional `rewrite_audit.json`. Accepts `/input/...`, `/app/...`, and relative POSIX paths, plain-string or object `sources[]`/`uncertainties[]`, optional `sha256` verification, and checks `fidelity_checklist` language consistency.

## Dependencies & Reproducibility

- Pure Python 3.9+ standard library (`zipfile`, `xml.etree.ElementTree`, `hashlib`, `json`, `re`, `math`). Zero third-party packages, zero network calls.
- No hardcoded data paths, no private data, no pre-baked competition answers.
