# Synthetic Walkthrough Example (Illustrative Only)

> **Note**: All records and outputs in this folder are **clearly labeled synthetic examples** demonstrating the CLI interface and patent-search workflow. They do **not** represent official benchmark cases or real patent evaluations.

## Step 1: Normalize & Deduplicate Raw Records

```bash
python3 scripts/patent_audit.py normalize \
  --records example/sample_records.json \
  --out /tmp/sample_normalized.json
```

Expected highlights:
- Canonicalizes `US 10,847,291 B2` and `US10847291B2` into one deduplicated record with merged `provenance_sources`.
- Canonicalizes `WO 2019/142810 A1` -> `WO2019142810A1` and keeps pre-grant `A1` separate from granted `B2` inside the same patent family (`FAM-SYNTH-01`).
- Canonicalizes the scientific comparison paper DOI (`https://doi.org/10.1038/s41560-019-0421-x` -> `10.1038/s41560-019-0421-x`).

## Step 2: Audit Final Harbor `result.json`

```bash
python3 scripts/patent_audit.py audit \
  --result example/sample_result.json \
  --strict \
  --out /tmp/sample_audit.json
```

Expected highlights:
- Verifies all `final_prior_art` items strictly precede `target_priority_date` (`2020-06-15`), while the post-cutoff patent (`CN112849201A`, filed `2020-11-03`) is properly segregated in `excluded_records`.
- Verifies independent claim elements (`1a`, `1b`, `1c`) are mapped with source-located claim versions and correctly classified under inventive-step combination rather than invalid single-reference novelty.
- Confirms honest `status: "partial"` because live official legal-status registries were offline (`legal_status: "unknown"` recorded with explicit `uncertainties`).
