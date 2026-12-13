# Cross-Database Syntax Matrix, Field Mapping & Reconciliation Reference

## 1. Native Query Syntax Matrix (Zero Cross-DB Leakage)

| Database | Title / Abstract | Controlled Vocabulary | Date / Cutoff Filter | Boolean & Proximity | Forbidden Foreign Syntax |
|---|---|---|---|---|---|
| **PubMed / MEDLINE** | `"term"[tiab]` | `"MeSH Term"[MeSH]` / `[mh]` | `2020/01/01:2025/12/31[dp]` | `AND`, `OR`, `NOT` (uppercase) | `TITLE-ABS-KEY`, `TS=`, `ti:`, `"All Metadata":` |
| **Web of Science (WoS)** | `TS=("term")` / `TI=` / `AB=` | `AK=` (Author Keywords), `KP=` | `PY=(2020-2025)` | `AND`, `OR`, `NOT`, `NEAR/n` | `[MeSH]`, `[tiab]`, `TITLE-ABS-KEY`, `ti:` |
| **Scopus** | `TITLE-ABS-KEY("term")` | `INDEXTERMS("term")` / `AUTHKEY()` | `PUBYEAR > 2019 AND PUBYEAR < 2026` | `AND`, `OR`, `AND NOT`, `W/n` | `[MeSH]`, `[tiab]`, `TS=`, `PY=`, `ti:` |
| **IEEE Xplore** | `"Document Title":"term"` / `"Abstract":"term"` / `"All Metadata":"term"` | `"IEEE Terms":"term"` / `"Index Terms":` | API `start_year`/`end_year` | `AND`, `OR`, `NOT`, `NEAR/n` | `[MeSH]`, `TITLE-ABS-KEY`, `TS=`, `ti:` |
| **arXiv** | `ti:"term"` / `abs:"term"` | `cat:cs.LG` (subject category) | API `submittedDate:[20200101 TO 20251231]` | `AND`, `OR`, `ANDNOT` | `[MeSH]`, `TITLE-ABS-KEY`, `TS=`, `PY=` |
| **CNKI (中国知网)** | `SU='term'` / `TI='term'` / `AB='term'` | `KY='term'` (Keywords), `TKA=` | `YE=2020-2025` / `YE<=2025` | `AND`/`*`, `OR`/`+`, `NOT`/`-` (explicit parens) | `[MeSH]`, `[tiab]`, `TITLE-ABS-KEY`, `TS=`, `ti:` |
| **Crossref** | `query.bibliographic` / `query.title` | None (free-text + `filter=type:`) | `filter=from-pub-date:2020-01-01,until-pub-date:2025-12-31` | Space/boolean query params | `[MeSH]`, `TITLE-ABS-KEY`, `TS=`, `ti:` |
| **OpenAlex** | `title_and_abstract.search` | `topics.id` / `concepts.id` | `filter=publication_year:2020-2025` | `AND`, `OR`, `NOT` in search string | `[MeSH]`, `TITLE-ABS-KEY`, `TS=` |
| **EuropePMC** | `TITLE:"term"` / `ABSTRACT:"term"` | `MESH:"term"` | `FIRST_PDATE:[2020-01-01 TO 2025-12-31]` | `AND`, `OR`, `NOT` | `[MeSH]`, `[tiab]`, `TITLE-ABS-KEY`, `TS=` |

### 1.1 Recall-Safe Plural & Wildcard Discipline

- **PubMed**: Double-quoting a multi-word phrase (e.g., `"Li-metal anode"[tiab]`) disables Automatic Term Mapping (ATM) and lemmatization, silently missing plural forms (`"Li-metal anodes"`). Furthermore, PubMed does **not** support `*` inside double quotes. Always enumerate singular and plural explicitly: `("Li-metal anode"[tiab] OR "Li-metal anodes"[tiab])` and `("artificial interlayer"[tiab] OR "artificial interlayers"[tiab])`, or use unquoted single-word truncation (`interlayer*[tiab]`).
- **Web of Science (WoS)**: Exact double quotes disable lemmatization unless wildcard truncation is used. Use valid `*` right-truncation inside or outside quotes (`TS=("Li-metal anode*" OR "lithium metal anode*") AND TS=(interlayer*)`) or enumerate both singular and plural.
- **Scopus**: `TITLE-ABS-KEY("Li-metal anode*")` supports `*` truncation and loose phrase lemmatization; prefer explicit `*` truncation on countable nouns for consistent recall across engines.

### 1.2 Boolean Precedence, Negation & PRISMA-S Reproducibility Discipline

- **Never mix `AND` and `OR` at the same parenthesis depth**: PubMed evaluates Boolean operators strictly **left-to-right** (`A OR B AND C` = `(A OR B) AND C`), whereas WoS, Scopus, IEEE, and CNKI bind `AND` tighter than `OR` (`A OR (B AND C)`). Always wrap every `OR` synonym block in explicit parentheses: `(A OR B) AND (C OR D)`.
- **Engine-native negation**: Use `AND NOT` in Scopus (never bare `NOT`), `ANDNOT` in arXiv (never bare `NOT`), and `NOT` in PubMed/WoS/IEEE.
- **PRISMA-S Query Reproducibility Log**: For every target database (including failed/offline DBs), record `database`, `query` (exact native string), `cutoff_date` / `date_range` (or `params`), `snapshot_file` or `executed_at`, `status` / `http_status`, and `retrieved` (`int` for `ok`, `null` for failed/offline). Never claim live remote coverage or global novelty when operating on local snapshots.

## 2. Canonical Field Standardization Map

| Canonical Field | PubMed | EuropePMC | Crossref | OpenAlex | Scopus | WoS | arXiv | Missing vs Unknown Rule |
|---|---|---|---|---|---|---|---|---|
| `title` | `title` | `title` | `title[0]` | `title` | `dc:title` | `TI` | `title` | Strip HTML tags; NFKC normalize |
| `authors` | `authors[]` | `authorString` | `author[].family,given` | `authorships[].author.display_name` | `dc:creator` | `AU` / `AF` | `authors[]` | Preserve order; prefer full given names over initials |
| `year` | `pub_date` (YYYY) | `pubYear` | `issued.date-parts[0][0]` | `publication_year` | `prism:coverDate` | `PY` | `published` | Native `int`; note epub vs print conflicts |
| `journal` | `journal` | `journalTitle` | `container-title[0]` | `primary_location.source.display_name` | `prism:publicationName` | `SO` | `"arXiv"` / `null` | Prefer full unabbreviated name over ISO/MEDLINE abbrev |
| `doi` | `doi` | `doi` | `DOI` | `doi` | `prism:doi` | `DI` | `doi` (if linked) | Lowercase, strip `https://doi.org/` & `doi:` |
| `pmid` | `pmid` | `pmid` | — (`missing`) | `ids.pmid` | `pubmed-id` | `PM` | — (`missing`) | Digits only; `null` if DB unsupported |
| `arxiv_id` | — (`missing`) | — (`missing`) | — (`missing`) | `ids.arxiv` | — (`missing`) | — (`missing`) | `id` | Strip `vN` for base matching; keep full ID |
| `doc_type` | `pub_type` | `pubType` | `type` | `type` | `subtypeDescription` | `DT` | `"preprint"` | Map to `journal-article`, `preprint`, `review`, `conference-paper`, `retracted`, `unknown` |

## 3. Multi-Stage Deduplication, Full-Name Preference & Arbitration Rules

1. **Stage 1 — Exact Identifier Match (`score = 1.0`)**:
   - Normalized `doi`, `pmid`, `pmcid`, or version-stripped `arxiv_base`.
2. **Stage 2 — Fuzzy Bibliographic Match (Mandatory Arbitration for DOI-less Pairs)**:
   - Normalized title similarity `>= 0.95` (with year within `±1` or one missing), OR `>= 0.90` with matching first-author surname and year within `±1`.
   - **Mandatory DOI-less Arbitration**: Whenever two records are merged via Stage-2 fuzzy matching AND neither shares a verified DOI/PMID (e.g., both `doi is None`, one lacks both DOI & PMID, or `pub_date` differs), `dedup` MUST emit an `arbitration_queue[]` entry with `needs_arbitration: true`, `reason: "doi_less_fuzzy_match"`, raw vs normalized title similarity, and author/journal/abstract overlap evidence — even if normalized title similarity is `1.0`.
   - **Distinct-DOI Guardrail**: Never auto-merge two records carrying *distinct* valid DOIs; route high-title-similarity distinct-DOI pairs (`>= 0.88`) to `arbitration_queue[]`.
3. **Stage 3 — Borderline Arbitration Queue (`0.78 <= title_sim < 0.90`)**:
   - Emit explicit `arbitration_queue[]` items with both raw records, similarity score, and reason.
4. **Canonical Full-Name Preference & Conflict Preservation**:
   - Canonical identity: peer-reviewed record always supersedes preprint (`preprint_superseded: true`), while retaining preprint ID and `source_dbs[]` provenance.
   - **Full-name preference**: For `journal`, prefer the full unabbreviated journal title (e.g., `"Journal of the American Chemical Society"`) over abbreviated forms (`"J. Am. Chem. Soc."`). For `authors`, prefer full given names (`"Smith, John"`) over initials (`"Smith, J."`). Fall back to database precedence (`crossref > pubmed > europepmc > wos > scopus > ieee > cnki > embase > cochrane > openalex > semanticscholar > arxiv > googlescholar`) when equally complete.
   - **Zero silent resolution**: Log every `year`, `journal`, `authors` (when full-name preference resolves initials vs full), and `retracted` discrepancy in `conflicts[]` / `normalization_notes` and `field_provenance`.
   - **Retraction propagation**: If *any* source DB marks a record retracted, set `retracted: true` and `doc_type: "retracted"` on the canonical record.

## 4. Strict-Null Failure Degradation & Status Taxonomy

| Database Status | Meaning | Permitted `retrieved` / `per_db_retrieved[db]` | Top-Level `status` |
|---|---|---|---|
| `ok` | Query completed normally within pagination/quota limits | Integer `>= 0` (included in PRISMA sum) | `complete` (if all DBs `ok`) |
| `partial` / `truncated` / `quota_capped` | Pagination or API quota stopped early | Actual retrieved subset (`int > 0`) | Must be `partial` |
| `rate_limited` (`http_status: 429`) | Blocked by rate limit before completion | `null` (NEVER `0` or `"0 hits"`) | Must be `partial` (or `blocked`) |
| `unauthorized` / `forbidden` / `paywalled` (`401`/`403`) | Missing API key or institutional license | `null` (NEVER `0` or `"0 hits"`) | Must be `partial` (or `blocked`) |
| `offline` / `unavailable` / `timeout` / `failed` (`5xx`) | Network/service unreachable or local snapshot missing | `null` (NEVER `0` or `"0 hits"`) | Must be `partial` (or `blocked`) |
