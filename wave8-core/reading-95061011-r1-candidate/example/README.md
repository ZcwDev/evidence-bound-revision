# Synthetic End-to-End Example (Illustrative Only)

> **Notice**: All documents and outputs in this directory are **synthetic** examples created solely to demonstrate the interface, common-field matrix structure, comparability gate, and CLI usage. They do not represent real evaluation cases or formal answers.

## 1. Synthetic Input Corpus

Suppose `/input` contains:
- `comparison-workorder.json` listing two synthetic photocatalytic degradation papers: `doc_alpha` and `doc_beta`.
- `doc_alpha.txt` — Reports TiO2-N catalyst degrading **methylene blue** (MB) with `91.4%` removal in `60 min` under UV-A (`n=3` replicates; paragraph `P2`); does not report pseudo-first-order rate constant $k$.
- `doc_beta.txt` — Reports TiO2-N catalyst degrading **rhodamine B** (RhB) with `74.8%` removal in `60 min` under UV-A (`n=3` replicates; paragraph `P3`) and rate constant `0.023 min^-1` (paragraph `P4`).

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
  "sources": [
    "/input/doc_alpha.txt",
    "/input/doc_beta.txt"
  ],
  "comparison_matrix": [
    {
      "source_document_id": "doc_alpha",
      "fields": {
        "task": {"value": "photocatalytic dye degradation", "paragraph_id": "P1"},
        "material": {"value": "TiO2-N", "paragraph_id": "P1"},
        "pollutant": {"value": "methylene blue", "paragraph_id": "P2"},
        "metric": {"value": "removal efficiency", "paragraph_id": "P2"},
        "value": {"value": 91.4, "units": "%", "denominator": "n=3", "paragraph_id": "P2", "quote": "TiO2-N achieved 91.4% removal of methylene blue in 60 min (n=3)."},
        "rate_constant_k": {"value": "not_reported", "note": "Not reported in doc_alpha"},
        "budget": {"value": "60 min UV-A", "paragraph_id": "P2"},
        "effect_direction": {"value": "positive", "paragraph_id": "P2"},
        "limitations": {"value": "Single dye tested", "paragraph_id": "P4"}
      }
    },
    {
      "source_document_id": "doc_beta",
      "fields": {
        "task": {"value": "photocatalytic dye degradation", "paragraph_id": "P1"},
        "material": {"value": "TiO2-N", "paragraph_id": "P1"},
        "pollutant": {"value": "rhodamine B", "paragraph_id": "P3"},
        "metric": {"value": "removal efficiency", "paragraph_id": "P3"},
        "value": {"value": 74.8, "units": "%", "denominator": "n=3", "paragraph_id": "P3", "quote": "TiO2-N achieved 74.8% removal of rhodamine B in 60 min (n=3)."},
        "rate_constant_k": {"value": 0.023, "units": "min^-1", "paragraph_id": "P4"},
        "budget": {"value": "60 min UV-A", "paragraph_id": "P3"},
        "effect_direction": {"value": "positive", "paragraph_id": "P3"},
        "limitations": {"value": "No reuse cycle data", "paragraph_id": "P5"}
      }
    }
  ],
  "comparable_subsets": [],
  "noncomparable_items": [
    {
      "source_document_ids": ["doc_alpha", "doc_beta"],
      "differing_axes": ["pollutant"],
      "reason": "doc_alpha evaluates methylene blue while doc_beta evaluates rhodamine B; quantitative pooling is prohibited."
    }
  ],
  "syntheses": [
    {
      "theme": "TiO2-N degradation across dyes",
      "source_document_ids": ["doc_alpha", "doc_beta"],
      "verdict": "noncomparable",
      "pooled": false,
      "summary": "Both studies show positive degradation under 60 min UV-A, but target dyes differ (MB vs RhB) and doc_alpha omits rate constant k; values are retained separately."
    }
  ],
  "uncertainties": [
    "Rate constant k is not_reported in doc_alpha.",
    "Cross-paper quantitative pooling blocked because pollutant dyes differ (methylene blue vs rhodamine B)."
  ]
}
```

## 4. Step 3 — Run Non-Blocking Self-Audit

```bash
python3 /skills/weekly-skill/scripts/multidoc_audit.py audit \
  --result /app/output/result.json \
  --corpus-dir /input
```

Expected output: `"ok": true`, `"error_count": 0`, exit code `0`. If a draft erroneously pooled `91.4%` and `74.8%` into `pooled_mean: 83.1%` across methylene blue and rhodamine B, the auditor would immediately flag `SILENT_POOLING_INCOMPARABLE` on axis `pollutant`.
