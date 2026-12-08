---
name: scientific-data-cleaning-v2
description: Clean a raw scientific table end-to-end from its data dictionary and cleaning workorder (missing-value taxonomy, censored values, unit conversion with header rewrite, date normalization, key-normalized duplicate resolution, declared outlier method, re-derived quality report), then prove the result with a correctness selfcheck. Deterministic, stdlib-only, non-destructive.
---

# Scientific Data Cleaning v2 — the model judges, the program executes and verifies

v1 of this skill asked the Agent to write cleaning code itself and only audited the
aftermath. The platform review found what that costs: a unit conversion that did not
update the header, a `continue` that skipped QC after conversion, `<0.05` collapsed into
`ND`, an unparsed date reported as success, and a self-check that only asked "did the
steps run?" v2 splits the work the way the review recommended:

- **You (the Agent) judge**: read `case.json`, the data dictionary and the workorder; decide
  anything the dictionary leaves open (date order, duplicate key, outlier policy) and write
  those decisions into a small rules file. You never write cleaning code and never edit cells.
- **`clean_table.py` executes**: one deterministic pass that always runs every step
  (taxonomy → unit → date → key → duplicates → QC → outliers), writes all deliverables,
  and re-derives every report number from the written tables.
- **`clean_table.py selfcheck` verifies correctness, not completeness**: it recomputes
  conversions, QC violations and report counts from the outputs and fails on any mismatch.
  If it exits non-zero, fix the *rules* and rerun; never hand-edit outputs.

Python 3.9+ standard library only. `/input` is read-only; write under `/app/work` and
deliver under `/app/output`.

## 1. Read before touching a cell

1. `/input/case.json` — keep `case_id` verbatim and every `output_contract.required_fields` in `result.json`.
2. The data dictionary (columns, roles, canonical units, QC ranges, missing sentinels, unit table).
3. The cleaning workorder (which conversions, which key, what to do with duplicates and outliers).
4. Raw bytes: encoding, BOM, line endings, delimiter. Decode strictly (`utf-8-sig` → `utf-8` → `gb18030` → `cp1252` → `latin-1`); the program records which one worked.

If the dictionary is missing a field you need, do **not** guess silently: put the decision in
`rules.json` with a `basis` string and list it under `uncertainties`.

## 2. Write the rules file (your judgment)

```json
{
  "case_id": "<copy from case.json>",
  "date_order_hint": "mdy",
  "duplicate_key": ["sample_id"],
  "keep_rule": "max_run_id",
  "outliers": {"min_n": 10, "iqr_k": 3.0, "small_sample_fallback": "physical_bounds+notes"},
  "decisions": [
    {"id": "D1", "what": "date order for d/m/yyyy vs m/d/yyyy", "choice": "mdy",
     "basis": "dictionary date_order_hint; all samples collected in 2026 in one lab"}
  ]
}
```

Pass the dictionary path and workorder path to the program; it already reads canonical units
and QC ranges from them. The rules file only carries what they do not.

## 3. Run the cleaner

```bash
python3 /skills/weekly-skill/scripts/clean_table.py clean \
  --raw /input/raw.csv --dictionary /input/dictionary.json \
  --workorder /input/workorder.md --out /app/output
```

Exit `0` completed, `1` completed with blocking gaps (see `result.json.gaps`), `2` input error.

Outputs in `/app/output`: `cleaned.csv` (converted headers, `<col>_status` columns, `unit_after`),
`quarantined.csv`, `change_log.jsonl` (row / column / before / after / reason / rule_id — reversible),
`rules.json`, `quality_report.json` (every number re-derived from the written tables), `result.json`.

What the pipeline guarantees, in order, with no step skipped:

| Step | Rule the review asked for | How v2 does it |
|---|---|---|
| Missing taxonomy | 未检测 ≠ 0 ≠ 缺失 | `true_zero` / `below_lod` / `above_limit` / `not_detected` / `entry_missing` / `invalid_token`; censored cells keep relation + bound verbatim (`<0.05` stays `<0.05`) |
| Units | header must follow conversion | header rewritten to target unit; `unit_after` column records source→target; `Decimal` arithmetic, significant digits preserved, no scientific notation |
| Dates | unparsed must be reported | ISO 8601; `M/D/YYYY` and `D.M.YYYY` recognized via the declared order hint; anything else becomes `UNPARSED_DATE:<value>` and is counted |
| Keys & duplicates | normalize before comparing | NFKC + strip + casefold; agreeing duplicates dropped, conflicting ones quarantined with the kept row |
| QC | must run after conversion | runs on every numeric cell in target units; flag is *added* to the status (`numeric|qc_violation|outlier_suspect`), never overwritten by a later step |
| Outliers | small samples must not trust IQR | IQR(k) when n ≥ min_n; otherwise physical bounds + notes keywords, and the method name says so |
| Report | numbers must match tables | every count is recounted from `cleaned.csv` / `quarantined.csv`, not from in-memory counters |

## 4. Prove it: selfcheck

```bash
python3 /skills/weekly-skill/scripts/clean_table.py selfcheck \
  --raw /input/raw.csv --dictionary /input/dictionary.json --out /app/output
```

Eight checks, each recomputed independently of the cleaning code path: row conservation against
a raw recount, header unit equals target, every conversion recomputed with `Decimal`, every date
ISO or flagged, censored semantics intact, QC violations recounted from values against dictionary
ranges, report counts equal table recounts, deliverables free of paths and work-directory references.
Non-zero exit means the deliverable is wrong somewhere — the `errors` list names where.

To show the selfcheck has teeth (roadshow / review): `clean_table.py inject --defect <name>` writes a
deliberately broken copy; `header_unit`, `collapse_censored`, `skip_qc`, `date_unflagged`,
`report_mismatch`, `drop_row` are each caught by a distinct error code.

## 5. Deliver

`result.json` carries `case_id`, `status` (`completed` / `partial`), `row_accounting`,
`sources[]` with SHA-256, `outputs[]` with SHA-256, the quality report, `gaps[]`
(`{id, severity, affected_ids, description}`) and `uncertainties[]` (plain strings).
When selfcheck fails and you cannot fix the rules, deliver with `status: partial` and the
failing check ids under `gaps` — never edit outputs to make a check pass.

## 6. Boundaries

- Out of scope: imputation, hypothesis testing, figures, database administration.
- The program proves the *table* is internally consistent and rule-conformant; it does not prove
  the experiment behind a row was correct.
- Ambiguous day/month dates are resolved by the declared hint and listed under `uncertainties`.
- Not supported yet: Excel input (convert to CSV first, mind date/leading-zero loss), cross-table joins.
