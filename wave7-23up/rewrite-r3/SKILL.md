---
name: meaning-preserving-passage-rewrite
description: Use when rewriting designated passages of a scientific or academic manuscript to eliminate AI writing traces while strictly preserving technical facts, numbers, citations, research status, hedging, and editing boundaries.
---

# Scholarly De-AI & Fidelity-Locked Rewriting (R3)

Rewrite designated manuscript passages into natural, concrete, human-grade scholarly prose while locking every factual, statistical, citational, and epistemic invariant. Never substitute synonyms or pad length; rebuild sentence structure and rhythm from the underlying scientific propositions.

## 1. Gate 1 — Profile Source & Lock Invariants

Read `input.json`, author directives, output contract, and the manuscript (`.docx`, `.md`, `.txt`, or `.json`). Run Gate 1 before drafting:

```bash
python3 scripts/rewrite_audit.py profile-source --source <manuscript_or_passage> [--target-id E01]
```

Lock from the profile and author comments:
- **Editing boundary**: Rewrite ONLY numbered/designated targets (`E01..E0N`). Unnumbered paragraphs are read-only context. Honor explicit keep-verbatim exceptions (e.g., if `E01` is already crisp and clear, keep it verbatim and state why).
- **Hard invariants**: Every number, unit, percentage, sample size, statistical value (`p`, `95% CI`, `r`, `R²`, `κ`, `SES`), citation key and exact claim attachment, negation scope, normative modal (`must`/`必须`/`方可` vs `will`/`将`), and research status (`planned`/`拟开展`, `constructed example`/`构造示例`, `self-report`/`自述`, `observed`).
- **Target language**: Match the author's language directive for both `replacement_text` and `fidelity_checklist` (English targets -> English checklist; Chinese targets -> Chinese checklist).

## 2. Structural De-AI-fication & Natural Scholarly Cadence

Rebuild each target passage directly from its locked propositions (see [de-ai-rubric.md](references/de-ai-rubric.md)):
1. **Strip AI scaffolding**: Delete empty openers (*It is worth noting*, *值得注意的是*, *在……背景下*), summary padding (*In conclusion*, *综上所述*), and inflated value claims (*transformative insights*, *理论宝库*, *前瞻性与完备性*).
2. **Break template structures**: Dissolve `firstly/secondly/thirdly`, `其一/其二/其三`, `not only...but also`, and stacked formulaic transitions (`Furthermore,`, `Moreover,`, `此外，`).
3. **Lead with concrete subjects and verbs**: Replace nominalizations (*conduct an analysis of*, *utilization of*, *进行了系统比对*) with direct actors and verbs (*we analyzed*, *used*, *compared against null models*).
4. **Restore human burstiness**: Vary sentence length deliberately (mix crisp 8–14 word / short Chinese anchor sentences with developed 22–32 word analytical sentences; target burstiness CV ≥ 0.25) and avoid repeating identical sentence openers.
5. **Protect epistemic boundaries**: Never upgrade correlation to causation, drop necessary hedges (`may`, `consistent with`, `不构成因果`, `不宜推广`), weaken normative obligations (`must` -> `will`), or turn planned/hypothetical items into completed findings.
6. **Zero prose bloat**: `replacement_text` must be clean, drop-in scholarly prose—no meta-commentary (*建议改为*, *Here is the revised*), no inline JSON, no editorial notes.

## 3. Gate 2 & Gate 3 — Deterministic Audit & Packaging

After drafting, verify every rewritten passage against its source (Gate 2):

```bash
python3 scripts/rewrite_audit.py verify-rewrite --source <source> --rewrite <rewrite> [--target-id E01]
```

Confirm zero invariant drift (0 dropped/rounded numbers, 0 lost/added citations, preserved negation polarity, normative modals, and status), zero residual AI clichés, improved burstiness CV, and healthy length ratio (`0.40–1.25`). Also perform a quick bidirectional check:
- **Source -> Rewrite**: every locked proposition, exception subgroup, and citation attachment survives intact.
- **Rewrite -> Source**: no invented mechanism, significance claim, or unauthorized causal bridge was added.
- **Source conflicts**: never silently pick one value when the source contradicts itself; log both spans in `uncertainties[]`.

Deliver clean outputs per the task contract (`result.json` with `case_id`, `result[]`, `evidence`, `status`, `uncertainties`—each `result[]` item holding `target_id`, clean `replacement_text`, and a concise, source-aligned `fidelity_checklist`) plus a compact companion `rewrite_audit.json` recording portable relative POSIX `sources[]` with SHA-256 digests and structured `uncertainties[]` for any ambiguous or conflicting source claims. Validate the package (Gate 3):

```bash
python3 scripts/rewrite_audit.py verify-package --package-dir <output_dir>
```

If source files are missing or corrupted, never fabricate replacements—report exact missing paths in `uncertainties[]` and set `status` to `partial` or `unable_to_judge`.
