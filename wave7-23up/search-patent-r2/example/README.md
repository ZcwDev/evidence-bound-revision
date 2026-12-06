# Synthetic Example Walkthrough

> **Notice**: All files in this `example/` directory are **synthetic demonstration data** created solely to illustrate the CLI interfaces and output contracts. They are **not** formal competition cases or official answers.

## Files

- `sample_records.json`: Synthetic raw records containing two duplicate entries for `US10999001B2`, a related `WO` family member (`WO2020099001A1`) with `observed_links_only` basis, CPC/IPC codes, and a technical journal article with a DOI.
- `sample_plan.json`: Synthetic search plan specifying planned queries, IPC/CPC codes (`H01M10/0562`, `H01M4/62`), claim elements, and a cutoff date.
- `sample_screening.json`: Synthetic screening output with `final_prior_art` (preserving `title`, `cpc`, `filing_date` with canonical keys only), `excluded_records`, and an offline official legal-status registry entry.
- `sample_result.json`: Synthetic Harbor-compliant `result.json` demonstrating portable relative `sources` with 64-hex `sha256` digests, quantitative `query_coverage`, structured typed `uncertainties`, preserved metadata in `families[].members` and `final_prior_art`, and honest `status: "partial"`.

## Run Locally

```bash
python3 scripts/patent_search_audit.py dedup-patents --records example/sample_records.json
python3 scripts/patent_search_audit.py verify-screening --plan example/sample_plan.json --results example/sample_screening.json
python3 scripts/patent_search_audit.py verify-result --result example/sample_result.json
```
