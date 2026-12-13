# Illustrative Example Bundle (Not Official Case Data)

> **Notice**: All files in this directory are synthetic **illustrative examples** demonstrating the interface, recall-safe native multi-DB query translation, deduplication, DOI-less fuzzy arbitration, full-name journal/author preference, conflict surfacing, PRISMA conservation, and strict-null `partial` degradation. They do **not** represent official benchmark cases or pre-computed answers.

## Files

- `sample_queries.json`: Facet-translated native queries for PubMed, Scopus, Web of Science, arXiv, and IEEE Xplore with cutoff `2025-12-31`.
- `sample_raw_records.json`: Synthetic heterogeneous raw records across PubMed, Crossref, OpenAlex, Scopus, and arXiv (including exact DOI duplicate, year conflict `2023` vs `2024`, DOI-less preprint-to-journal fuzzy linking, and unique single-DB papers).
- `sample_result.json`: Illustrative `result.json` demonstrating PRISMA flow conservation (ignoring `null` failed DBs), preserved `source_dbs[]` / `conflicts[]`, mandatory `arbitration_queue[]` for DOI-less fuzzy merge, and strict-null `status: "partial"` because IEEE Xplore returned HTTP `403` (paywalled).
