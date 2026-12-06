# Scholarly De-AI & Fidelity-Locked Rewriting (R3)

Entry point: `SKILL.md`. Deterministic stdlib audit CLI: `scripts/rewrite_audit.py`. Reference guide: `references/de-ai-rubric.md`. Verified worked example: `example/`.

## Quickstart (3-Gate Workflow)

1. **Gate 1 — Profile source & lock invariants** (supports `.docx`, `.txt`, `.md`, `.json`):
   ```bash
   python3 scripts/rewrite_audit.py profile-source --source example/source_passage.txt
   ```
   For Word manuscripts (`.docx`), `profile-source` parses body paragraphs, tables, highlight spans, and `word/comments.xml`, separating numbered targets (`E01..E0N`) from read-only context.

2. **Rewrite** using the structural de-AI and invariant-locking protocol in `SKILL.md` and `references/de-ai-rubric.md`.

3. **Gate 2 — Verify invariant fidelity & de-AI-fication**:
   ```bash
   python3 scripts/rewrite_audit.py verify-rewrite \
     --source example/source_passage.txt \
     --rewrite example/rewritten_passage.txt
   ```
   Checks zero drift in numbers/units/stats/citations, negation polarity, normative modals, research status, zero residual AI clichés, burstiness CV, meta-commentary leaks, and length bounds.

4. **Gate 3 — Verify delivery package & provenance**:
   ```bash
   python3 scripts/rewrite_audit.py verify-package --package-dir example
   ```
   Validates clean rewritten text/JSON plus compact `rewrite_audit.json` (portable relative POSIX `sources[]` with verified SHA-256 digests and structured `uncertainties[]`).

## Dependencies & Reproducibility

- Pure Python 3.9+ standard library (`zipfile`, `xml.etree.ElementTree`, `hashlib`, `json`, `re`, `math`). Zero third-party packages, zero network calls.
- No hardcoded paths, no private data, no pre-baked competition answers.
