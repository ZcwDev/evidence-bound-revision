# Synthetic End-to-End Example (Illustrative Only)

> **Notice**: All documents and outputs in this directory are **synthetic** examples created solely to demonstrate the interface, common-field matrix structure, locator syntax, comparability gate, and CLI usage. They do not represent real evaluation cases or formal answers.

## 1. Synthetic Input Corpus

Suppose `/input` contains:
- `comparison-workorder.json` listing two synthetic photocatalytic degradation papers: `doc_alpha` and `doc_beta`.
- `doc_alpha.txt` — Reports TiO2-N catalyst degrading **methylene blue** (MB) with `91.4%` removal in `60 min` under UV-A (`n=3` replicates; paragraph `P2`); does not report pseudo-first-order rate constant $k$.
- `doc_beta.txt` — Reports TiO2-N catalyst degrading **rhodamine B** (RhB) with `74.8%` removal in `60 min` under UV-A (`n=3` replicates; paragraph `P3`) and rate constant `0.023 min^-1` (paragraph `P4`).

For plain-text corpora the native anchor is the paragraph label (`P2`); for Markdown line-oriented files the native anchor is `file.md#L4`. Reported cells repeat the anchor in `paragraph_id` and `locator`; `not_reported` cells set `paragraph_id: null` and use `locator: full_document_searched: not_reported` with `full_document_searched: true`, `document_scope`, `absence_scope` and `checked_lines`. An unreported cell that quotes the author's own "not tested" sentence anchors `paragraph_id` to that sentence's line and repeats the anchor in `author_statement_locator`, while keeping the whole-document fields.

## 2. Step 1 — Run Corpus Inventory

```bash
python3 /skills/weekly-skill/scripts/multidoc_audit.py inventory \
  --root /input \
  --out /app/work/inventory.json
```

This records `source_document_id`, `sha256`, `readable: true`, and `paragraph_count` for every file in `/input`.

## 3. Step 2 — Build Grounded Multi-Document `result.json` (Synthetic Output Example)

```json
{
  "case_id": "SYNTHETIC_EXAMPLE_01",
  "status": "partial",
  "sources": ["/input/doc_alpha.txt", "/input/doc_beta.txt"],
  "comparison_matrix": [
    {
      "source_document_id": "doc_alpha",
      "fields": {
        "task": {"value": "photocatalytic dye degradation", "paragraph_id": "P1", "locator": "doc_alpha.txt P1"},
        "material": {"value": "TiO2-N", "paragraph_id": "P1", "locator": "doc_alpha.txt P1"},
        "pollutant": {"value": "methylene blue", "paragraph_id": "P2", "locator": "doc_alpha.txt P2"},
        "sample_source": {"value": "powders as described in the catalyst-preparation sentence", "paragraph_id": "P1", "locator": "doc_alpha.txt P1", "quote": "TiO2-N catalyst powder was prepared as described in Section 2."},
        "budget": {"value": "60 min UV-A", "paragraph_id": "P2", "locator": "doc_alpha.txt P2"},
        "metric": {"value": "removal efficiency", "paragraph_id": "P2", "locator": "doc_alpha.txt P2"},
        "value": {"value": 91.4, "units": "%", "denominator": "n=3", "paragraph_id": "P2", "locator": "doc_alpha.txt P2", "quote": "TiO2-N achieved 91.4% removal of methylene blue in 60 min (n=3)."},
        "rate_constant_k": {
          "value": "not_reported",
          "reported": false,
          "paragraph_id": null,
          "locator": "full_document_searched: not_reported",
          "full_document_searched": true,
          "document_scope": "doc_alpha.txt: entire supplied document (P1-P4)",
          "absence_scope": "entire supplied document searched (P1-P4); the rate constant appears nowhere in the file",
          "checked_lines": "P1-P4",
          "note": "no pseudo-first-order rate constant is reported"
        },
        "effect_direction": {"value": "positive", "paragraph_id": "P2", "locator": "doc_alpha.txt P2"},
        "limitations": {"value": "single dye tested", "paragraph_id": "P4", "locator": "doc_alpha.txt P4"}
      }
    },
    {
      "source_document_id": "doc_beta",
      "fields": {
        "task": {"value": "photocatalytic dye degradation", "paragraph_id": "P1", "locator": "doc_beta.txt P1"},
        "material": {"value": "TiO2-N", "paragraph_id": "P1", "locator": "doc_beta.txt P1"},
        "pollutant": {"value": "rhodamine B", "paragraph_id": "P3", "locator": "doc_beta.txt P3"},
        "sample_source": {"value": "powders as described in the catalyst-preparation sentence", "paragraph_id": "P1", "locator": "doc_beta.txt P1", "quote": "TiO2-N catalyst powder was prepared as described in Section 2."},
        "budget": {"value": "60 min UV-A", "paragraph_id": "P3", "locator": "doc_beta.txt P3"},
        "metric": {"value": "removal efficiency", "paragraph_id": "P3", "locator": "doc_beta.txt P3"},
        "value": {"value": 74.8, "units": "%", "denominator": "n=3", "paragraph_id": "P3", "locator": "doc_beta.txt P3", "quote": "TiO2-N achieved 74.8% removal of rhodamine B in 60 min (n=3)."},
        "rate_constant_k": {"value": 0.023, "units": "min^-1", "paragraph_id": "P4", "locator": "doc_beta.txt P4"},
        "effect_direction": {"value": "positive", "paragraph_id": "P3", "locator": "doc_beta.txt P3"},
        "limitations": {"value": "no reuse cycle data", "paragraph_id": "P5", "locator": "doc_beta.txt P5"}
      }
    }
  ],
  "comparability_partition": {
    "comparable_subsets": [],
    "noncomparable_items": [
      {
        "item_id": "NC-01",
        "source_document_ids": ["doc_alpha", "doc_beta"],
        "axis": "pollutant",
        "why_incomparable": "doc_alpha evaluates methylene blue while doc_beta evaluates rhodamine B; quantitative pooling is prohibited."
      }
    ]
  },
  "pooling_decision": {
    "decision": "not_pooled",
    "rationale": "the two studies target different dyes, so a pooled removal percentage would mix two different chemical systems",
    "blocking_confounders": ["pollutant: methylene blue (doc_alpha) vs rhodamine B (doc_beta)"]
  },
  "evidence_synthesis": {
    "verdicts": [
      {
        "verdict_id": "V-01",
        "question": "can removal efficiency be pooled across the two dyes?",
        "verdict": "conditional_divergence",
        "attribution": "different target dye",
        "source_document_ids": ["doc_alpha", "doc_beta"],
        "statement": "both studies report positive removal under 60 min UV-A, but methylene blue and rhodamine B are different targets and are retained separately"
      }
    ]
  },
  "syntheses": [
    {
      "verdict_id": "V-01",
      "verdict": "conditional_divergence",
      "one_line": "same method, different dye; values kept separate",
      "detail_ref": "evidence_synthesis.verdicts[0]"
    }
  ],
  "uncertainties": [
    "Rate constant k is not_reported in doc_alpha (whole document searched).",
    "Cross-paper pooling blocked because pollutant dyes differ (methylene blue vs rhodamine B)."
  ]
}
```

Note the shape of the `syntheses` block: it repeats only the verdict id, the verdict label, a one-line summary and a pointer. The full statement lives once in `evidence_synthesis.verdicts`, so no reader has to reconcile two versions.

## 4. Step 3 — Run Non-Blocking Self-Audit

```bash
python3 /skills/weekly-skill/scripts/multidoc_audit.py audit \
  --result /app/output/result.json \
  --corpus-dir /input
```

Expected output: `"ok": true`, `"error_count": 0`, exit code `0`. If a draft erroneously pooled `91.4%` and `74.8%` into `pooled_mean: 83.1%` across methylene blue and rhodamine B, the auditor would immediately flag `SILENT_POOLING_INCOMPARABLE` on axis `pollutant`. If a reported cell were written with a doubled hash before the paragraph label, the auditor would emit a non-blocking `LOCATOR_SYNTAX_MALFORMED` warning instead of failing the run.
