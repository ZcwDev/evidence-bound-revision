# Patent & Technical Literature Search Methodology Reference

This reference supports `SKILL.md` with concrete domain rules for query design, multi-jurisdiction identifier/kind-code handling, claim-element mapping, legal-status verification, and facsimile/OCR provenance.

## 1. Structured Query Formulation (Patent vs. Scientific Literature)

Keep **patent queries** and **scientific/technical literature queries** structurally separate:

| Dimension | Patent Literature Query | Scientific / Technical Literature Query |
|-----------|------------------------|-----------------------------------------|
| **Controlled Vocabulary** | **CPC / IPC** symbols (e.g., `H01M10/0562`, `C07D401/12`, `G06N3/08`) | MeSH / IEEE / ACM / arXiv subject classes |
| **Keyword Expansion** | Structural + functional synonyms, claim terminology (`comprising`, `disposed on`, `coupled to`), Boolean `AND`/`OR`/`NEAR` | Domain terminology, method names, benchmarks, author/institution terms |
| **Jurisdiction Coverage** | Explicit multi-office scope: **US, EP, CN, WO, JP** (+ KR/DE when relevant) | Global journals, preprints (arXiv/bioRxiv), conference proceedings, standards (ISO/IEEE) |
| **Citation / Entity Filters** | Applicant/assignee normalization, backward/forward patent citations, inventor names | DOI / PMID / arXiv ID, reference list chaining, venue filters |
| **Temporal Cutoff** | Earliest qualifying **priority / filing / publication date** strictly before target priority date | Publication / preprint posting date strictly before target priority date |

## 2. Multi-Jurisdiction Kind Codes & Prosecution Stages

Never conflate a pre-grant application publication with an enforceable granted patent:

| Office | Pre-Grant Publication | Granted Patent | Corrected / Reexamined | Notes |
|--------|-----------------------|----------------|------------------------|-------|
| **US** | `A1` (published app), `A2` (republished), `A9` (corrected app) | `B1` (granted without prior pub), `B2` (granted after pub), `E` (reissue), `S` (design) | `C1`/`C2`/`C3` (reexamination) | 11-digit `YYYYNNNNNNN` for `A1`; 6–8 digits for `B1`/`B2`. |
| **EP** | `A1` (with search report), `A2` (without search report), `A3` (search report) | `B1` (granted), `B2` (amended after opposition) | `B8`/`B9` (corrected) | Grant requires national validation in EPC states. |
| **CN** | `A` (invention app publication) | `B` (granted invention), `U` (utility model), `S` (design) | `C` (reexamined) | `U` utility models have shorter term and different examination. |
| **WO** | `A1` (PCT with ISR), `A2` (without ISR), `A3` (ISR only) | *(None — PCT does not grant patents)* | `A8`/`A9` (corrected) | Always leads to national/regional phase entries; watch for merged OCR PDFs. |
| **JP** | `A` (unexamined Kokai), `T` (PCT translation) | `B2` (granted), `B1` (granted without pub) | — | Distinguish Kokai (`A`) from granted (`B2`). |

## 3. Patent Families, Continuations & Date Separation

- **Date separation**: Always store `priority_date`, `filing_date`, `publication_date`, and `grant_date` as distinct fields. Flag inversions (`filing_date < priority_date` or `publication_date < filing_date`).
- **Family basis**: Explicitly label `simple_docdb` (same exact priority set), `extended_inpadoc` (any shared priority, including continuations/divisionals/CIPs), or `observed_links_only` (finite local corpus).
- **Continuations & divisionals**: Note continuation/divisional/CIP relationships because claim scope and effective filing dates can differ per claim element.
- **No overclaiming**: Observed links in a finite corpus are **never** an exhaustive family and **never** imply equal claim scope across jurisdictions or between `A1` and `B2`.

## 4. Claim-by-Claim Element Mapping & Prior-Art Cutoff

1. **Independent vs. dependent claims**: Map every element of each independent claim (`1a`, `1b`, `1c`, ...) before mapping dependent claims.
2. **Source-located claim versions**: Always anchor claim text to a specific document version and locator (e.g., `US10456789B2 granted Claim 1, col. 14 ll. 3-22` vs. `WO2019087654A1 published Claim 1, p. 28`).
3. **Novelty vs. inventive step / obviousness**:
   - **Novelty (anticipation)**: A *single* prior-art reference discloses every element of the independent claim.
   - **Inventive step (obviousness)**: Two or more prior-art references combined disclose all elements, with explicit gap analysis and motivation to combine.
4. **Strict temporal cutoff**: Prior art must have an effective date **strictly before** (`<`) the target patent's effective priority date. Post-priority-date documents must be excluded (`exclusion_reason: "post_cutoff"`).

## 5. Legal Status & Source Authorization Tiers (Green / Yellow / Red)

| Tier | Source Type | Required Handling |
|------|-------------|-------------------|
| **Green** | Provided local corpus, USPTO facsimiles, open official APIs | Query directly; log `source`, `version`/`snapshot`, `query_date`, and locators. |
| **Yellow** | Rate-limited or metadata-only public endpoints | Respect rate limits; log field truncation and registry lag. |
| **Red** | Paywalled, login-gated, or enterprise-restricted databases | Do **not** bypass or scrape; log `status: "paywalled"` / `"unavailable"` and set `status: "partial"`. |

- **Official legal-status rule**: Report `pending`, `granted`, `expired`, or `abandoned`/`withdrawn`/`rejected` **only** when verified against an authoritative official registry (USPTO Patent Center/PAIR, EP Register, CNIPA, J-PlatPat, KIPRIS, etc.) with `status_source`, `effective_date`, and `query_date`.
- **Fallback rule**: If official registries are offline/unavailable, set `legal_status: "unknown"`, set overall `status: "partial"`, record the gap in `uncertainties`, and **never** assert freedom-to-operate (FTO) clearance or infringement rulings.
- **USPTO facsimiles & merged WO OCR**: Preserve `file`, `page`, `column/line`, and `claim_number`; keep merged-OCR document boundaries explicit and log OCR ambiguities in `uncertainties`.
