# Deep Research Evidence Synthesis Skill (`deep-research-evidence-synthesis`)

A reproducible, audit-backed Skill package for multi-source scientific deep research (literature synthesis, prospective screening, trend analysis, and bounded topic/proposal evaluation).

## Contents

| Path | Purpose |
|---|---|
| `SKILL.md` | Agent workflow specification (5-phase research & audit protocol, Harbor runtime contract, exception handling) |
| `scripts/deep_research_audit.py` | Pure Python 3 stdlib audit CLI (`intake`, `verify-synthesis`, `verify-result`) |
| `references/scorecard.md` | Rubric alignment checklist and failure-mode red flags |
| `example/` | Minimal **synthetic** end-to-end example showing input/output schemas and CLI usage (not formal test answers) |

## Requirements

- **Runtime**: Python 3.9+ standard library only (zero external packages, zero network dependency).
- **Encoding & Hygiene**: All Skill assets are UTF-8 text files without symlinks.

## CLI Reference (`scripts/deep_research_audit.py`)

### 1. Deterministic Source Intake
Scans a source directory in sorted order, computes SHA-256 and whitespace-normalized text fingerprints, flags unreadable/empty/corrupted files, and detects exact or normalized duplicate files.

```bash
python3 scripts/deep_research_audit.py intake \
  --sources-dir example/sources \
  --output /tmp/source_manifest.json
```

### 2. Synthesis Evidence Audit
Verifies every claim in a `synthesis.json` against actual files in `--sources-dir`:
- Every cited `source_id` exists in the declared source registry and resolves to a readable file on disk.
- Every `verbatim_snippet` matches the actual source text (exact or whitespace-normalized; uses `<file>.txt` sidecars for PDFs when present).
- Sources marked `excluded`, `unavailable`, `missing`, `unreadable`, `corrupted`, or `parse_failed` are blocked from supporting positive claims.
- Multi-report double counting is rejected whenever multiple cited records share the same `study_id` without matching `deduplicated_study_ids`, or when `reported_study_count` / `unique_study_count` exceeds actual unique `study_id`s.
- Every sub-question marked `answered` must have at least one verified supporting claim; unanswered sub-questions must be explicitly marked `insufficient_evidence`.

```bash
python3 scripts/deep_research_audit.py verify-synthesis \
  --synthesis example/synthesis.json \
  --sources-dir example/sources
```

### 3. Final Result Contract & Honest Status Verification
Validates `result.json` required fields (`case_id`, `status`, `sources`, `uncertainties`) and enforces honest status gating:
- Rejects `status: "completed"` whenever any source is `unavailable`/`missing`/`unreadable`/`parse_failed` or any sub-question is `partial`/`insufficient_evidence`/`unanswered`.
- Requires non-empty `uncertainties` whenever `status` is `partial`, `insufficient_evidence`, or `failed`.

```bash
python3 scripts/deep_research_audit.py verify-result \
  --result example/result.json \
  --synthesis example/synthesis.json
```

## Scope, Limitations & Failure Handling

- **PDF text verification**: Because `deep_research_audit.py` uses only the Python standard library, raw `.pdf` files are checked for valid `%PDF-` headers unless an extracted `<file>.txt` sidecar is generated during Phase 1 (recommended so verbatim snippets are fully checked).
- **No fabricated claims**: When materials are missing, corrupted, or silent on a sub-question, the workflow mandates `insufficient_evidence` / `partial` rather than extrapolating or relying on domain labels.
- **No hidden test data**: The `example/` directory contains synthetic demonstration fixtures only.
