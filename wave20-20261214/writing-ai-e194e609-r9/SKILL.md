---
name: meaning-preserving-passage-rewrite
description: Use when rewriting designated passages of a scientific or academic manuscript to eliminate AI writing traces while strictly preserving technical facts, numbers, citations, research status, hedging, and editing boundaries.
---

# Scholarly De-AI & Fidelity-Locked Rewriting (R6)

Rewrite designated manuscript passages into natural, concrete, human-grade scholarly prose while locking every factual, statistical, citational, and epistemic invariant. Never substitute synonyms or pad length; dismantle AI syntax and rebuild each sentence from its verified scientific propositions.

## 1. Gate 1 — Profile Source, DOCX Boundaries & Invariants

Read `input.json`, author directives, native `output_contract`, and the manuscript (`.docx`, `.md`, `.txt`, or `.json`). Run Gate 1 before drafting:

```bash
python3 /skills/weekly-skill/scripts/rewrite_audit.py profile-source --source <manuscript_or_passage> [--target-id E01]
```

Lock from the profile, body paragraphs, `w:tbl` tables, yellow highlights, and `word/comments.xml`:
- **Editing boundary**: Rewrite ONLY numbered/designated targets (`E01..E0N`). Unnumbered paragraphs are read-only context—preserve them untouched and never emit replacements for them. Honor explicit keep-verbatim exceptions (e.g., if `E01` is already crisp and unambiguous, keep it verbatim and state why in the checklist).
- **Hard invariants**: Every number, compound unit and exponent (`150 mA cm^-2`, `3.5 mm`, `12.7%`), sample size (`n = 48`), statistic (`p`, `95% CI`, `r`, `R²`, `κ`, `SES`), exception subgroup, citation key anchored to its exact claim, negation scope (`no significant`, `cannot`, `未见`, `不构成因果`, `不宜推广`), normative modal (`must`/`shall`/`必须`/`方可` distinct from `will`/`将`), and research status (`planned`/`拟开展`, `constructed example`/`构造示例`, `self-report`/`自述`, `observed`).
- **Target language**: Match the manuscript/author directive for BOTH `replacement_text` and `fidelity_checklist` (English targets -> English checklist; Chinese targets -> Chinese checklist).

## 2. Structural & Syntactic De-AI-fication (EN & ZH)

Rebuild each target passage directly from its locked propositions (see [de-ai-rubric.md](references/de-ai-rubric.md)):
1. **Strip AI scaffolding & value padding**: Delete empty openers (*It is worth noting*, *值得注意的是*, *需要强调的是*, *在……背景下*), summary fillers (*In summary*, *In conclusion*, *综上所述*), and inflated claims (*transformative insights*, *理论宝库*, *前瞻性与完备性*).
2. **Dismantle formulaic syntax**: Break `Not only X, but also Y` / `不仅……而且`, stacked transitions (`Furthermore,`, `Moreover,`, `Additionally,`, `此外，`, `另外，`), and template triads (`firstly/secondly/thirdly`, `其一/其二/其三`) into direct, logically subordinated prose.
3. **Cut participle & formulaic tail-clauses**: Eliminate trailing AI participle clauses (*..., highlighting/underscoring/demonstrating/paving the way...*; *……，从而实现了/进而为……提供了……*) by turning real evidence into its own crisp clause or merging it with the main predicate.
4. **Front concrete actors & verbs**: Replace abstract nominalizations (*conduct an analysis of*, *utilization of*, *进行了系统比对*) with concrete experimental subjects and verbs (*we analyzed*, *used*, *compared against null models*).
5. **Restore natural scholarly cadence**: Vary sentence length and openings deliberately (mix crisp 8–14 word / short Chinese anchor sentences with developed 22–32 word analytical sentences; target burstiness CV ≥ 0.25) while keeping functional transitions and exceptions intact.
6. **Protect epistemic boundaries**: Never upgrade correlation to causation, drop hedges (`may`, `consistent with`, `不能排除`), weaken normative obligations (`must` -> `will`), or turn planned/hypothetical items into completed findings.
7. **Drop-in prose only**: `replacement_text` must be clean, paste-ready prose—zero meta-commentary (*建议改为*, *Here is the revised*), inline JSON, or editorial notes.
8. **Preserve authorial stance and planned status**: Keep first-person possessives and attribution exactly where the source assigns them (*our planned synchrotron XAS campaign* must not become a passive or third-person plan). Do not silently reassign the authors' work, data, or intentions.
9. **Keep the source's argumentative turn**: Preserve contrast/concession relations (*Although X, Y*; *X, because Y*; *X, however Y*) as one coherent logical structure. Do not split a single source concession into three flat declaratives, and do not insert a mid-sentence *however* that changes the emphasis. Avoid over-compression: unless the source is repetitive, keep a length ratio of at least 0.75 and retain at least one developed analytical sentence.
10. **Preserve inferential links**: Keep evidential hedges and interpretive connectors (`suggesting that`, `consistent with`, `提示`, `可能与`) as hedged inference—do not delete them as filler or promote them to causal claims.

## 2.5 Adversarial self-review before delivery

After the first rewrite, silently perform one adversarial pass before finalizing; do not print the critique. Check:
1. every number, unit, statistic, citation, negation, normative modal, planned/uncompleted status, and observation boundary still matches the source;
2. authorial attribution is intact (e.g. *our planned XAS campaign* has not become passive or third-person);
3. the source's contrast/concession/causal turn is still one coherent argument, not flattened into disconnected declaratives;
4. length ratio is at least 0.75 unless the source is genuinely repetitive, and at least one developed analytical sentence remains;
5. no new template phrase, mid-sentence *however*, or checklist-like staccato was introduced;
6. the output is pure paste-ready prose with no meta-commentary.

If any check fails, revise the passage once and re-run Gate 2. Only then deliver.

## 3. Gate 2 & Gate 3 — Non-Blocking Audit & Native-Contract Delivery

Verify every rewritten passage against its source (Gate 2; exits `0` by default with structured `errors`/`warnings`, `--strict` for hard gating):

```bash
python3 /skills/weekly-skill/scripts/rewrite_audit.py verify-rewrite --source <source> --rewrite <rewrite> [--target-id E01]
```

Resolve every reported error (dropped/rounded numbers or exponents, lost/fabricated citations, flipped negations, weakened normative modals, lost uncompleted status, residual AI clichés or participle tails, meta-leaks) and run a bidirectional check:
- **Source -> Rewrite**: every locked proposition, exception subgroup, and citation attachment survives intact.
- **Rewrite -> Source**: no invented mechanism, significance claim, or unauthorized causal bridge was added.
- **Source conflicts**: never silently pick one value when the source contradicts itself; log both spans in `uncertainties[]`.

Honor the task's native `output_contract` verbatim (`case_id`, `result`, `evidence`, `status`, `uncertainties`—each `result[]` item holding `target_id`, clean `replacement_text`, and a concise, language-matched `fidelity_checklist`). Validate the delivered package (Gate 3):
- **Raw JSON only**: Emit parseable JSON without Markdown fences or surrounding prose; use the supplied `case_id` verbatim (e.g. `C01`/`C02`/`C03`) and never invent case labels or renumber targets.
- **Checklist traceability**: In `fidelity_checklist`, map each original span→replacement, list locked numbers/citations/status, and if `E01` is kept verbatim, state the reason and exact status.

```bash
python3 /skills/weekly-skill/scripts/rewrite_audit.py verify-package --package-dir <output_dir>
```

If source files are missing or corrupted, never fabricate replacements—report exact missing paths in `uncertainties[]` and set `status` to `partial` or `unable_to_judge`.
