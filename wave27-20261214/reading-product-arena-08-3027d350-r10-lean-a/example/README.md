# Minimal Synthetic Worked Example (Illustrative Only — Not a Formal Case Answer)

> **Notice**: All filenames, text, metrics, and outputs below are 100% synthetic examples illustrating the Skill interface and end-to-end workflow.

## 1. Synthetic Input

Suppose `/input` contains:
- `/input/case.json` (`case_id: "demo-pdf-parse-001"`, native `output_contract`)
- `/input/task.md` (requesting structured parsing of a 2-column paper with a table, an equation, and a scanned appendix page)
- `/input/synthetic_paper.pdf` (3 pages: pages 1–2 clean two-column digital text; page 3 unreadable scanned appendix without OCR layer)

## 2. Step-by-Step Invocation

```bash
# Step 1: Inspect input files and runtime tools
python3 /skills/weekly-skill/scripts/docparse_audit.py inspect \
  --root /input \
  --out /app/work/doc_inventory.json

# Step 2: Clean repeating running headers/footers/page numbers and de-hyphenate
python3 /skills/weekly-skill/scripts/docparse_audit.py clean \
  --input /app/work/raw_pages.txt \
  --out /app/work/cleaned_pages.json

# Step 3: Audit final structured deliverable (non-blocking by default; exit 0)
python3 /skills/weekly-skill/scripts/docparse_audit.py audit \
  --result /app/output/result.json \
  --source-dir /input \
  --out /app/work/audit_report.json
```

## 3. Illustrative Synthetic Output (`/app/output/result.json`)

```json
{
  "case_id": "demo-pdf-parse-001",
  "status": "partial",
  "sources": [
    "/input/synthetic_paper.pdf#page=1-3"
  ],
  "parsed_document": {
    "title": "Synthetic Two-Column Catalysis Study",
    "authors": ["A. Researcher", "B. Coauthor"],
    "abstract": "We report a synthetic benchmark demonstrating clean two-column parsing.",
    "sections": [
      {
        "heading": "1. Introduction",
        "level": 1,
        "page": 1,
        "bbox": [48, 180, 290, 420],
        "extraction_method": "text_layer",
        "text": "Catalyst performance depends on surface area and temperature (Table 1, Eq. 1)."
      },
      {
        "heading": "2. Results",
        "level": 1,
        "page": 2,
        "bbox": [310, 120, 555, 390],
        "extraction_method": "text_layer",
        "text": "At 350 K, conversion reached 92.4% with selectivity 88.1%."
      }
    ],
    "tables": [
      {
        "table_id": "Table 1",
        "caption": "Table 1. Synthetic catalyst metrics (350 K).",
        "page": 2,
        "bbox": [50, 420, 555, 560],
        "headers": ["Catalyst", "Conversion (%)", "Selectivity (%)"],
        "rows": [
          ["Cat-A", "92.4", "88.1"],
          ["Cat-B", "84.0", "not_reported"]
        ],
        "markdown": "| Catalyst | Conversion (%) | Selectivity (%) |\n| --- | --- | --- |\n| Cat-A | 92.4 | 88.1 |\n| Cat-B | 84.0 | not_reported |"
      }
    ],
    "equations": [
      {
        "equation_number": "(1)",
        "latex": "$$k = A \\exp\\left(-\\frac{E_a}{RT}\\right)$$",
        "page": 1,
        "bbox": [60, 450, 280, 490]
      }
    ],
    "figures": [
      {
        "figure_id": "Fig. 1",
        "caption": "Fig. 1. Synthetic Arrhenius plot.",
        "page": 2,
        "bbox": [50, 120, 290, 340]
      }
    ],
    "references": [
      {
        "ref_id": "[1]",
        "raw_text": "[1] A. Example, J. Synth. Chem. 12, 100-112 (2024).",
        "page": 2
      }
    ]
  },
  "page_diagnostics": [
    {"page": 1, "status": "ok", "extraction_method": "text_layer"},
    {"page": 2, "status": "ok", "extraction_method": "text_layer"},
    {"page": 3, "status": "unreadable", "extraction_method": "none", "text": ""}
  ],
  "uncertainties": [
    "Page 3 is a low-resolution scanned appendix with no recoverable text layer; requires manual review or higher-resolution scan."
  ]
}
```

## 4. Expected Audit Result

Running `docparse_audit.py audit --result /app/output/result.json --strict` on the synthetic output above returns `"passed": true`, `"error_count": 0`, exit code `0`.
