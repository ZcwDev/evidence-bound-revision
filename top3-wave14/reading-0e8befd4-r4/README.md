# Nanopublication Scientific Reading Skill (`nanopublication-reading`)

A self-contained Skill for decomposing scientific papers into atomic, independently verifiable **Nanopublication** assertions with minimal sufficient verbatim evidence spans, exact source locators, full four-graph provenance chains, and machine-readable structured export.

## Core Capabilities

1. **Atomic Assertion Decomposition (拆得细)**: Splits complex scientific paragraphs, parallel coordinations, and causal chains into single, falsifiable `(subject, predicate, object)` assertions while preserving quantitative values, units, statistical qualifiers, polarity/negation, hedging, and experimental conditions.
2. **Minimal Sufficient Evidence Binding (对得上)**: Binds every assertion to verbatim minimal sufficient text/table/figure excerpts and exact locators (`page`, `section`, `paragraph`, `table/row/col`, `figure/panel`), distinguishing `direct_evidence`, `indirect_inference`, and `secondary_citation` (`primary_empirical` vs `cited_prior_work`).
3. **Four-Graph Provenance Traceability (追得回)**: Links `head`, `assertion`, `provenance`, and `pubinfo` graphs (or maps cleanly to any native `output_contract`) with verified bibliographic metadata and persistent identifiers (`"unreported"` when absent — never fabricated).
4. **Machine-Readable Audit & Deduplication (读得懂)**: Ships a pure Python 3.9+ stdlib CLI (`scripts/nanopub_audit.py`) that audits semantic fidelity, numeric/quote grounding, graph linkage, and identifier validity, and merges duplicate assertions while preserving full provenance.

## Package Structure

| Path | Role |
|---|---|
| `SKILL.md` | Core Agent execution instructions, edge-case rules, and CLI invocation |
| `scripts/nanopub_audit.py` | Pure Python 3.9+ stdlib CLI (`audit` and `dedupe`, non-blocking by default) |
| `references/schema_and_vocab.md` | Field dictionary, four-graph RDF specification, 29 controlled predicates, and dedupe rules |
| `references/examples_20_assertions.json` | 20 reusable illustrative Nanopublication examples covering key edge cases |
| `example/README.md` | Minimal end-to-end invocation example with clearly labeled illustrative output |

## Dependencies & Installation

- **Runtime**: Python 3.9+ standard library only (zero external Python packages required for `scripts/nanopub_audit.py`).
- **Document Parsing**: Uses standard sandbox tools when present (`pdftotext`/`pypdf` for native PDFs, `pdf-render-tool` + `ocr-tool` for scanned PDFs).
- **Installation Path (Harbor)**: Installed at `/skills/weekly-skill/`.

## CLI Usage

```bash
# Audit result.json against extracted source text and optional TriG file (non-blocking exit 0 by default)
python3 /skills/weekly-skill/scripts/nanopub_audit.py audit /app/output/result.json \
  --source /app/work/paper_text.txt \
  --trig /app/output/nanopubs.trig \
  --out /app/work/audit_report.json

# Strict CI gating (exits 1 if any hard error is detected)
python3 /skills/weekly-skill/scripts/nanopub_audit.py audit /app/output/result.json --strict

# Deduplicate assertions while merging evidence_spans, locators, and merged_from IDs
python3 /skills/weekly-skill/scripts/nanopub_audit.py dedupe /app/work/raw_nanopubs.json \
  --out /app/output/result.json
```

## Applicable Scope, Limitations & Failure Handling

- **Applicable Scope**: Peer-reviewed articles, preprints (PDF/XML/HTML/Markdown), technical reports, and tables/figures across biomedical, physical, materials, and computational sciences.
- **Limitations**: Verbatim quote matching (`--source`) requires text extracted from the source file; for scanned PDFs without a text layer, run OCR first or report `status: "partial"`/`"unverifiable"` with exact page/figure takeover points.
- **Honest Boundary Reporting**: Missing DOIs/authors/ontology IDs/Trusty URIs are recorded as `"unreported"` (with `status: "partial"` or explicit `uncertainties[]`; use `urn:local:...` only when RDF/TriG requires a URI); unsupported claims are flagged `status: "unsupported"`; internal text-vs-table contradictions are flagged `conflict: true` with both locators.

## Maintenance

- Version: `1.3.0` (`r4-candidate`)
- Compatibility: Python 3.9+, Harbor DeepSeek Harness, native `output_contract` pass-through.
