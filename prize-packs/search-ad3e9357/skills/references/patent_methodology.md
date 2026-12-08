# Patent & Technical Literature Search Methodology Reference

This reference supports `SKILL.md` with concrete domain rules for tiered query design, multi-jurisdiction identifier/kind-code handling, claim-element mapping, legal-status verification, and facsimile/OCR provenance.

## 1. Structured Query Formulation (Patent vs. Scientific Literature)

Keep **patent queries** and **scientific/technical literature queries** structurally separate:

| Dimension | Patent Literature Query | Scientific / Technical Literature Query |
|-----------|------------------------|-----------------------------------------|
| **Controlled Vocabulary** | **CPC / IPC** symbols (e.g., `H01M10/0562`, `C07D401/12`, `G06N3/08`) | MeSH / IEEE / ACM / arXiv subject classes |
| **Keyword Expansion** | Structural + functional synonyms, claim terminology (`comprising`, `disposed on`, `coupled to`), Boolean `AND`/`OR`/`NEAR` | Domain terminology, method names, benchmarks, author/institution terms |
| **Jurisdiction Coverage** | Explicit multi-office scope: **US, EP, CN, WO, JP** (+ KR/DE when relevant) | Global journals, preprints (arXiv/bioRxiv), conference proceedings, standards (ISO/IEEE) |
| **Citation / Entity Filters** | Applicant/assignee normalization, backward/forward patent citations, inventor names | DOI / PMID / arXiv ID, reference list chaining, venue filters |
| **Temporal Cutoff** | Earliest qualifying **priority / filing / publication date** strictly before target priority date | Publication / preprint posting date strictly before target priority date |

## 2. Tiered Facet Recall (Required Pattern for Topic Searches)

A single Boolean string that ANDs every dimension (`sulfide AND ALD AND LiNbO3 AND 2-5 nm AND 4.5 V AND US AND <cutoff`) is a zero-hit trap: one absent synonym or one missing facet eliminates every record, including strong prior art that discloses four of five facets. Decompose the topic instead.

### 2.1 Facet matrix

| Facet role | Example facet | CPC/IPC anchor (illustrative) | Synonym groups (one sub-query each) |
|---|---|---|---|
| Subject / material class | sulfide solid electrolyte | `H01M10/0562` | `sulfide`, `sulphide`; `Li6PS5Cl`, `argyrodite`, `thio-LISICON`, `Li10GeP2S12`; `solid electrolyte`, `solid-state electrolyte` |
| Process | atomic layer deposition | `C23C16/455`, `C23C16/40` | `atomic layer deposition`, `ALD` |
| Coating material | lithium niobate | `H01M4/62`, `H01M4/366` | `LiNbO3`, `lithium niobate` |
| Structure / thickness | 2-5 nm interfacial layer | `C23C16/40` (own anchor) or `C23C16/455` as a cross-facet hint owned by the process facet | `2 nm`, `3 nm`, `4 nm`, `5 nm`, `nanolayer`, `nanometer` |
| Performance | >= 4.5 V cycling | `H01M10/0525` (secondary Li cells) | `4.5 V`, `4.6 V`, `high voltage`, `high-voltage` |
| Applicant / citation | assignee, backward/forward citations | n/a | separate citation tier; run only when a citation index is reachable |

### 2.2 Sub-query generation

- Run one **classification anchor** per facet: `CPC:(<symbols>) OR IPC:(<symbols>)`.
- Run one **keyword sub-query** per synonym group, OR-ing only the members of that group.
- Carry `jurisdictions`, `date_filter` (`operator: "<"`, `value: <target_priority_date>`), and `cpc_ipc` on every sub-query. When the offline replay applies the cutoff only after the union, add `date_filter_applied_at: "after_merge"` to each `date_filter`; `hits_retrieved` is then a pre-cutoff-filter recall count, not a date-filtered count. Do not claim per-sub-query date execution. CPC is a preferred scope hint for keyword sub-queries, not a hard AND; a hard CPC restriction would drop records classified in a neighbouring group.
- Keep every sub-query `independent: true`. Never combine two facets in one sub-query.
- **Assign each CPC/IPC symbol to exactly one primary facet.** Keep the only `facet_symbol_ownership` map under `coverage_scoring`. A facet that reuses another facet's symbol (e.g. thickness borrowing the ALD symbol) sets `cpc_scope: "cross_facet_hint"`, `primary_facet: "<owner>"`, and its anchor sub-query sets `counts_toward_coverage: false`. The anchor still runs and its hits stay in `matched_subqueries`/`matched_subqueries_before_date_exclusion`, but it adds no second facet credit.
- Add citation/assignee as a separate tier; mark it `deferred_offline` when no citation index is reachable instead of dropping it silently.

### 2.3 Merge and dedup rules (apply in this order)

1. **Union first.** Union every sub-query hit set; never intersect facets at query time.
2. **Canonical key.** Patents: `<CC><SERIAL><KIND>`. NPL: lowercase DOI, arXiv ID, or PMID.
3. **Exact dedup.** Same canonical key -> one record; union `matched_subqueries` and `provenance_sources`; fill missing fields; log conflicting values.
4. **Kind-code preservation.** Same `doc_root` with different kind codes (`A1` vs `B1`/`B2`) remains distinct documents; never collapse a pre-grant publication into a grant.
5. **Family folding last.** Fold observed families only after dedup, on `family_id` / `priority_number` / `doc_root`, and label `family_basis`.
6. **Cutoff after merge.** Apply the strict `< target_priority_date` filter to the merged pool; on-or-after records move to `excluded_records` with `exclusion_reason: "post_cutoff"` and `date_evidence` (candidate dates, earliest qualifying date, comparison, result). Keep their `matched_subqueries_before_date_exclusion` and facet coverage: these are recall hits before the cutoff filter, not pre-cutoff matches, and exclusion changes record status, not retrieval provenance.
7. **Unique-facet coverage ranking.** Rank by `facet_coverage_count` descending, then `cross_facet_symbol_count` ascending (fewer shared anchors means more independent breadth), then earliest qualifying date ascending, then kind-code specificity. The declared ranking string must produce the actual `prior_art` order; if the first key is coverage count, a 5-facet record must precede a 2-facet record. Coverage is a ranking signal, not a hard gate.

### 2.4 Zero-hit guard and execution log

- Record both counts: all-facet AND hits (after negation-aware reading) and tiered-union unique/retained hits. A zero from the monolithic string is **not** evidence of no prior art.
- Log per-sub-query `hits_retrieved` and the final merge summary (`hit_entries`, `unique_records`, `duplicates_merged`, `retained_count`, `excluded_post_cutoff_count`).
- Keyword recall includes negation false positives: a reference stating "no sulfide solid electrolyte" matches the literal token `sulfide`. Read the hit before scoring the element; keep the record for other facets and mark the mismatched element `not_disclosed`.

### 2.5 Coverage arithmetic (no double counting)

- `coverage_count(record) = |{ facet_id f : some q in matched_subqueries(record) has q.facet_id == f and q.counts_toward_coverage == true }|`. For an excluded record, read `matched_subqueries_before_date_exclusion` as the matched set.
- A facet's `counts_toward_coverage` is true iff at least one of its sub-queries has `counts_toward_coverage: true`. The facet flag, sub-query flags, and per-record `unique_facets_matched` must therefore agree; a facet with a credit-earning keyword group cannot be flagged false just because its anchor is a cross-facet hint.
- `cross_facet_symbol_count` is reported beside the count and contributes **zero** to `unique_facet_count`.
- A record's `facet_coverage` object carries `unique_facets_matched`, `unique_facet_count`, `facet_credit` (which sub-queries earned each facet), and `cross_facet_symbol_count`; it references the canonical ownership map instead of copying it. Do not sum per-record counts across records: there is no corpus-level "total facets" metric.
- Excluded records use the same object, so a post-cutoff hit with nine `matched_subqueries_before_date_exclusion` still shows nine recall hits and its five unique facets instead of an empty provenance list.

## 3. Multi-Jurisdiction Kind Codes & Prosecution Stages

Never conflate a pre-grant application publication with an enforceable granted patent:

| Office | Pre-Grant Publication | Granted Patent | Corrected / Reexamined | Notes |
|--------|-----------------------|----------------|------------------------|-------|
| **US** | `A1` (published app), `A2` (republished), `A9` (corrected app) | `B1` (granted without prior pub), `B2` (granted after pub), `E` (reissue), `S` (design) | `C1`/`C2`/`C3` (reexamination) | 11-digit `YYYYNNNNNNN` for `A1`; 6–8 digits for `B1`/`B2`. |
| **EP** | `A1` (with search report), `A2` (without search report), `A3` (search report) | `B1` (granted), `B2` (amended after opposition) | `B8`/`B9` (corrected) | Grant requires national validation in EPC states. |
| **CN** | `A` (invention app publication) | `B` (granted invention), `U` (utility model), `S` (design) | `C` (reexamined) | `U` utility models have shorter term and different examination. |
| **WO** | `A1` (PCT with ISR), `A2` (without ISR), `A3` (ISR only) | *(None — PCT does not grant patents)* | `A8`/`A9` (corrected) | Always leads to national/regional phase entries; watch for merged OCR PDFs. |
| **JP** | `A` (unexamined Kokai), `T` (PCT translation) | `B2` (granted), `B1` (granted without pub) | — | Distinguish Kokai (`A`) from granted (`B2`). |

**Grant date is not implied by a grant kind code.** `EP...B1` establishes that the EPO published a grant; it does not establish the date of national validation, renewal, opposition outcome, or current in-force status. When the corpus supplies no separate `grant_date`, keep it `null` and explain in `uncertainties`. Never infer a grant date from `publication_date`.

## 4. Patent Families, Continuations & Date Separation

- **Date separation**: Store `priority_date`, `filing_date`, `publication_date`, and `grant_date` as distinct fields. Flag inversions (`filing_date < priority_date`, `publication_date < filing_date`).
- **Family basis**: Label `simple_docdb` (same exact priority set), `extended_inpadoc` (any shared priority, including continuations/divisionals/CIPs), or `observed_links_only` (finite local corpus).
- **Continuations & divisionals**: Note continuation/divisional/CIP relationships because claim scope and effective filing dates can differ per claim element.
- **No overclaiming**: Observed links in a finite corpus are **never** an exhaustive family and **never** imply equal claim scope across jurisdictions or between `A1` and `B2`.

## 5. Claim-by-Claim Element Mapping & Prior-Art Cutoff

1. **Independent vs. dependent claims**: Map every element of each independent claim (`1a`, `1b`, `1c`, ...) before mapping dependent claims.
2. **Source-located claim versions**: Anchor claim text to a specific document version and locator (e.g., `US10456789B2 granted Claim 1, col. 14 ll. 3-22` vs. `WO2019087654A1 published Claim 1, p. 28`).
3. **Substrate/process mismatch -> `partial`**: An element is `disclosed` only when the reference teaches the claimed combination. `3 nm LiNbO3 by ALD` on an oxide cathode does not disclose `2-5 nm LiNbO3 by ALD` on a sulfide electrolyte: the substrate chemistry (moisture- and precursor-sensitive sulfide vs. oxide) and the interfacial function differ. Mark `partial`, state the mismatch in `evidence`, and count the element as unmet in novelty analysis.
4. **Unstated limitation -> `partial` / `not_verifiable_from_snapshot`**: A voltage, thickness, unit, or reference electrode that the snapshot does not state cannot be scored `disclosed`. Example: "stable 4.5 V cycling" without "vs Li/Li+" leaves the reference electrode unverified; mark E3 `partial` and record `not_verifiable_from_snapshot` rather than assuming a Li counter electrode.
5. **Novelty vs. inventive step**:
   - **Novelty (anticipation)**: A *single* prior-art reference discloses every element of the independent claim.
   - **Inventive step (obviousness)**: Two or more references combined disclose all elements, with explicit gap analysis and motivation to combine.
6. **Strict temporal cutoff**: Prior art must have an effective date **strictly before** (`<`) the target patent's effective priority date. Same-day disclosures are not prior art. Post-priority-date documents go to `excluded_records` with `exclusion_reason: "post_cutoff"`.

## 6. Legal Status & Source Authorization Tiers (Green / Yellow / Red)

| Tier | Source Type | Required Handling |
|------|-------------|-------------------|
| **Green** | Provided local corpus, USPTO facsimiles, open official APIs | Query directly; log `source`, `version`/`snapshot`, `query_date`, `field_limits`, and locators. |
| **Yellow** | Rate-limited or metadata-only public endpoints | Respect rate limits; log field truncation and registry lag. |
| **Red** | Paywalled, login-gated, or enterprise-restricted databases | Do **not** bypass or scrape; log `status: "paywalled"` / `"unavailable"` and set `status: "partial"`. |

- **Field limits**: Every source entry states what it can and cannot support (e.g., "bibliographic metadata, CPC, title, abstract only; no full claims, prosecution history, or legal-status data"). A Green corpus is authoritative for what it contains, not for what it omits.
- **Official legal-status rule**: Report `pending`, `granted`, `expired`, or `abandoned`/`withdrawn`/`rejected` **only** when verified against an authoritative official registry (USPTO Patent Center/PAIR, EP Register, CNIPA, J-PlatPat, KIPRIS, etc.) with `status_source`, `effective_date`, and `query_date`.
- **Fallback rule**: If official registries are offline/unavailable, set `legal_status: "unknown"`, `status: "partial"`, record the gap in `uncertainties`, and **never** assert freedom-to-operate (FTO) clearance or infringement rulings.
- **USPTO facsimiles & merged WO OCR**: Preserve `file`, `page`, `column/line`, and `claim_number`; keep merged-OCR document boundaries explicit and log OCR ambiguities in `uncertainties`.

## 7. Uncertainty and Human-Review Checklist

Write `uncertainties` as concrete limits, not boilerplate: offline registries, abstract-only claim mapping, finite `observed_links_only` families, null `grant_date` rationale, and unexecuted NPL/citation tiers. Then add a prioritized `human_review_checklist` (highest risk first) covering at least:

1. Official legal status and national validation for every granted member.
2. Full claim text for each retained reference and the target, including dependent claims.
3. Substrate/process compatibility for any `partial` element.
4. Exhaustive family expansion (DOCDB/INPADOC) and continuation/divisional scope.
5. Live multi-jurisdiction and NPL/citation search to close offline gaps.
