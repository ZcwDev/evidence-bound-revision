# Synthetic Walkthrough Example (Illustrative Only)

> **Note**: All records and outputs in this folder are **clearly labeled synthetic examples** demonstrating the CLI interface and patent-search workflow. They do **not** represent official benchmark cases or real patent evaluations.

## Step 1: Build a Tiered Facet-Recall Plan

```bash
python3 /skills/weekly-skill/scripts/query_plan.py plan \
  --facets example/sample_query_facets.json \
  --out /tmp/sample_query_plan.json
```

Expected highlights:
- One `classification_anchor` sub-query per facet (`F1_SUBJECT`, `F2_PROCESS`, `F3_MATERIAL`) plus one independent `keyword_synonym_group` sub-query per synonym group (7 sub-queries total).
- Every sub-query carries `jurisdictions` (`US/EP/CN/WO/JP`), `cpc_ipc`, and a strict `date_filter` (`operator: "<"`, `value: "2020-06-15"`) with `date_filter_applied_at: "after_merge"`.
- The plan declares `merge_and_dedup` (union first, canonical key, kind-code preservation, family folding after dedup) and a `zero_hit_guard`.
- `query_plan.py check --plan /tmp/sample_query_plan.json` returns zero errors and zero warnings.

## Step 2: Merge Per-Sub-Query Hits

```bash
python3 /skills/weekly-skill/scripts/query_plan.py merge \
  --plan /tmp/sample_query_plan.json \
  --hits example/sample_hits.json \
  --out /tmp/sample_merged.json
```

Expected highlights:
- `WO 2019/142810 A1` and `US10847291B2` appear in several sub-query hit sets but merge into one record each, with `matched_subqueries` and `provenance_sources` unioned.
- `EP3691042A1` and `EP3691042B1` share a doc root but remain distinct records because kind codes are preserved.
- The DOI record is deduplicated by normalized DOI.
- `CN112849201A` (filing `2020-11-03`) is not strictly before the `2020-06-15` cutoff and moves to `excluded_post_cutoff` with `exclusion_reason: "post_cutoff"` and `matched_subqueries_before_date_exclusion`.
- Retained records are ranked by `facet_coverage_count` descending (tie-break: `cross_facet_symbol_count` ascending, then earliest qualifying date); the US record covers `F1_SUBJECT` and `F2_PROCESS`.

## Step 3: Normalize & Deduplicate Raw Records

```bash
python3 /skills/weekly-skill/scripts/patent_audit.py normalize \
  --records example/sample_records.json \
  --out /tmp/sample_normalized.json
```

Expected highlights:
- Canonicalizes `US 10,847,291 B2` and `US10847291B2` into one deduplicated record with merged `provenance_sources`.
- Canonicalizes `WO 2019/142810 A1` -> `WO2019142810A1` and keeps pre-grant `A1` separate from granted `B2` inside the same patent family (`FAM-SYNTH-01`).
- Canonicalizes the scientific comparison paper DOI (`https://doi.org/10.1038/s41560-019-0421-x` -> `10.1038/s41560-019-0421-x`).

## Step 4: Audit Final Harbor `result.json`

```bash
python3 /skills/weekly-skill/scripts/patent_audit.py audit \
  --result example/sample_result.json \
  --strict \
  --out /tmp/sample_audit.json
```

Expected highlights:
- Verifies all `final_prior_art` items strictly precede `target_priority_date` (`2020-06-15`), while the post-cutoff patent (`CN112849201A`, filed `2020-11-03`) is properly segregated in `excluded_records`.
- Verifies independent claim elements (`1a`, `1b`, `1c`) are mapped with source-located claim versions and correctly classified under inventive-step combination rather than invalid single-reference novelty.
- Confirms honest `status: "partial"` because live official legal-status registries were offline (`legal_status: "unknown"` recorded with explicit `uncertainties`).
- Confirms the Green source declares `field_limits`, every source carries `detail`, and a prioritized `human_review_checklist` is present.
