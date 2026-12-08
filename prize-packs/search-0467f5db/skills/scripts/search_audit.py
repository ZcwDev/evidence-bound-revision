#!/usr/bin/env python3
"""Deterministic, contract-friendly search and retrieval audit tooling (Python 3.9+ stdlib, r11).

Subcommands:
  dedup-records   --records <json> [--output <json>] [--strict]
  verify-coverage --plan <json> --results <json> [--base-dir <dir>] [--output <json>] [--strict]
  verify-result   --result <json> [--base-dir <dir>] [--output <json>] [--strict]

Default is non-blocking (exit 0 even when ok is false); --strict restores CI-friendly non-zero exits.
"""

from __future__ import annotations

import argparse
from collections import defaultdict
import json
from pathlib import Path
import re
import sys
import unicodedata
from typing import Any
from urllib.parse import parse_qs, unquote, urlsplit


VALID_RESULT_STATUSES = {"complete", "partial", "failed", "blocked"}
HEALTHY_QUERY_STATUSES = {"complete", "ok", "success"}
DEGRADED_STATUS_TOKENS = {
    "failed",
    "error",
    "timeout",
    "timed_out",
    "rate_limited",
    "rate_limit",
    "throttled",
    "unobserved",
    "unavailable",
    "denied",
    "forbidden",
    "unauthorized",
    "partial_failure",
    "http_429",
    "http_401",
    "http_403",
    "http_500",
    "http_502",
    "http_503",
    "http_504",
}
DEGRADED_ERROR_SUBSTRINGS = (
    "429",
    "rate limit",
    "rate-limit",
    "too many requests",
    "timeout",
    "timed out",
    "401",
    "403",
    "unauthorized",
    "forbidden",
    "connection refused",
    "service unavailable",
    "502",
    "503",
    "504",
)
LEAK_IDENTITY_STATUSES = {
    "excluded_version",
    "conflicting_doi",
    "conflicting_identifier",
    "pending_identity",
    "identity_pending",
}
R11_SEVERITY_ORDER = {"high": 0, "medium": 1, "low": 2}
PREPRINT_DOI_PREFIXES = (
    "10.1101/",    # bioRxiv / medRxiv
    "10.48550/",   # arXiv
    "10.21203/",   # Research Square
    "10.31219/",   # OSF Preprints
    "10.26434/",   # ChemRxiv
    "10.20944/",   # Preprints.org
    "10.2139/",    # SSRN
    "10.1002/essoar",
)
PREPRINT_VENUE_TOKENS = (
    "arxiv",
    "biorxiv",
    "medrxiv",
    "chemrxiv",
    "preprint",
    "research square",
    "ssrn",
    "osf preprints",
    "techrxiv",
)
PLACEHOLDER_DOI_PATTERNS = (
    re.compile(r"^10\.0{4,}/", re.IGNORECASE),
    re.compile(r"^10\.x+/", re.IGNORECASE),
    re.compile(r"(?:fake|dummy|placeholder|tbd|todo|unknown|n/a|invalid)", re.IGNORECASE),
)
EVIDENCE_KEYS = {
    "evidence",
    "evidence_pointer",
    "evidence_pointers",
    "source_pointer",
    "line_pointer",
}
SYNTHESIS_COLLECTIONS = (
    "final_synthesis",
    "included_records",
    "selected_records",
)
YEAR_CHECK_COLLECTIONS = (
    "deduplicated_records",
    "final_synthesis",
    "included_records",
    "selected_records",
    "excluded_records",
    "records",
    "screening_log",
    "reference",
)
CONFLICT_CHECK_COLLECTIONS = (
    "deduplicated_records",
    "final_synthesis",
    "included_records",
    "selected_records",
    "records",
)


def _strip_url_and_decode(text: str) -> str:
    if "#" in text:
        text = text.split("#", 1)[0].strip()
    if re.match(r"^https?://", text, flags=re.IGNORECASE):
        parsed = urlsplit(text)
        qs = parse_qs(parsed.query)
        if "doi" in qs and qs["doi"]:
            text = qs["doi"][0].strip()
        else:
            text = parsed.path.lstrip("/")
    elif "?" in text:
        text = text.split("?", 1)[0].strip()
    for _ in range(2):
        decoded = unquote(text)
        if decoded == text:
            break
        text = decoded
    return text.strip()


def canonical_doi(raw: Any) -> str:
    """Canonicalize DOI strings, decoding URL percent-encoding and stripping fragments/queries."""
    if raw is None:
        return ""
    text = str(raw).strip()
    if not text:
        return ""
    text = _strip_url_and_decode(text)
    cleaned = re.sub(
        r"^(?:https?://(?:dx\.)?doi\.org/|doi:\s*)", "", text, flags=re.IGNORECASE
    ).strip()
    if not re.match(r"^10\.\d{4,9}/", cleaned):
        match = re.search(r"(10\.\d{4,9}/\S+)", cleaned)
        if match:
            cleaned = match.group(1)
    cleaned = cleaned.rstrip(".,;)").casefold()
    if re.fullmatch(r"10\.\d{4,9}/\S+", cleaned):
        return cleaned
    return ""


def is_placeholder_or_malformed_doi(raw: Any) -> tuple[bool, str]:
    """Return (is_bad, reason) when a non-empty DOI field is syntactically invalid or fabricated."""
    if raw is None:
        return False, ""
    text = str(raw).strip()
    if not text:
        return False, ""
    norm = canonical_doi(text)
    if not norm:
        return True, f"Malformed DOI syntax: {text!r}"
    for pat in PLACEHOLDER_DOI_PATTERNS:
        if pat.search(norm):
            return True, f"Placeholder or fabricated DOI detected: {text!r}"
    return False, ""


def canonical_pmid(raw: Any) -> str:
    if raw is None:
        return ""
    text = str(raw).strip()
    if not text:
        return ""
    if "#" in text:
        text = text.split("#", 1)[0].strip()
    if "?" in text:
        text = text.split("?", 1)[0].strip()
    cleaned = re.sub(
        r"^(?:https?://pubmed\.ncbi\.nlm\.nih\.gov/|pmid:\s*)",
        "",
        text,
        flags=re.IGNORECASE,
    ).strip().strip("/")
    if re.fullmatch(r"\d{4,10}", cleaned):
        return cleaned
    return ""


def canonical_arxiv(raw: Any) -> str:
    if raw is None:
        return ""
    text = str(raw).strip()
    if not text:
        return ""
    if "#" in text:
        text = text.split("#", 1)[0].strip()
    if "?" in text:
        text = text.split("?", 1)[0].strip()
    text = unquote(text)
    cleaned = re.sub(
        r"^(?:https?://arxiv\.org/(?:abs|pdf)/|arxiv:\s*)",
        "",
        text,
        flags=re.IGNORECASE,
    ).strip()
    cleaned = re.sub(r"\.pdf$", "", cleaned, flags=re.IGNORECASE)
    cleaned = re.sub(r"v\d+$", "", cleaned, flags=re.IGNORECASE)
    if re.fullmatch(r"(?:\d{4}\.\d{4,5}|[a-z\-]+(?:\.[a-z\-]+)?/\d{7})", cleaned, flags=re.IGNORECASE):
        return cleaned.casefold()
    return ""


def normalize_text(raw: Any) -> str:
    value = unicodedata.normalize("NFKC", str(raw or "")).casefold()
    return " ".join(re.findall(r"[^\W_]+", value))


def canonical_year(raw: Any) -> int | None:
    """Parse publication year as a consistent integer."""
    if raw is None or isinstance(raw, bool):
        return None
    if isinstance(raw, int):
        return raw if 1800 <= raw <= 2099 else None
    match = re.search(r"\b(1[89]\d{2}|20\d{2})\b", str(raw))
    return int(match.group(1)) if match else None


def normalize_author_list(rec: dict[str, Any]) -> list[str]:
    authors = rec.get("authors")
    if isinstance(authors, list):
        out = [str(a).strip() for a in authors if str(a).strip()]
        if out:
            return out
    elif isinstance(authors, str) and authors.strip():
        parts = [p.strip() for p in re.split(r"[;,]|(?:\band\b)", authors) if p.strip()]
        if parts:
            return parts
    author = rec.get("author")
    if isinstance(author, str) and author.strip():
        return [author.strip()]
    return []


def author_key(rec: dict[str, Any]) -> str:
    authors = normalize_author_list(rec)
    if not authors:
        return ""
    first = normalize_text(authors[0])
    tokens = first.split()
    return tokens[-1] if tokens else ""


def venue_text(rec: dict[str, Any]) -> str:
    for field in ("venue", "journal", "container_title", "conference", "booktitle", "publisher"):
        val = rec.get(field)
        if isinstance(val, str) and val.strip():
            return val.strip()
    return ""


def is_preprint_record(rec: dict[str, Any]) -> bool:
    doi = canonical_doi(rec.get("doi"))
    if doi and any(doi.startswith(prefix) for prefix in PREPRINT_DOI_PREFIXES):
        return True
    arxiv = canonical_arxiv(rec.get("arxiv_id") or rec.get("arxiv"))
    if arxiv and not (doi and not any(doi.startswith(prefix) for prefix in PREPRINT_DOI_PREFIXES)):
        return True
    pub_type = str(rec.get("publication_type") or rec.get("type") or rec.get("version_type") or "").strip().lower()
    if "preprint" in pub_type:
        return True
    v = venue_text(rec).lower()
    if v and any(tok in v for tok in PREPRINT_VENUE_TOKENS):
        return True
    return False


def is_journal_record(rec: dict[str, Any]) -> bool:
    if is_preprint_record(rec):
        return False
    doi = canonical_doi(rec.get("doi"))
    pmid = canonical_pmid(rec.get("pmid"))
    pub_type = str(rec.get("publication_type") or rec.get("type") or rec.get("version_type") or "").strip().lower()
    if pub_type in ("journal-article", "journal", "proceedings-article", "peer_reviewed", "published"):
        return True
    return bool(doi or pmid)


def _parse_iso_date(raw: Any) -> tuple[int, int, int] | None:
    """Parse YYYY, YYYY-MM, or YYYY-MM-DD into a comparable (Y, M, D) tuple."""
    if raw is None or isinstance(raw, bool):
        return None
    if isinstance(raw, int):
        return (raw, 1, 1) if 1800 <= raw <= 2099 else None
    text = str(raw).strip()
    if not text:
        return None
    m = re.match(r"^(1[89]\d{2}|20\d{2})(?:-(\d{1,2})(?:-(\d{1,2}))?)?", text)
    if not m:
        return None
    y = int(m.group(1))
    mo = int(m.group(2)) if m.group(2) else 1
    d = int(m.group(3)) if m.group(3) else 1
    if not (1 <= mo <= 12 and 1 <= d <= 31):
        return None
    return (y, mo, d)


def _extract_cutoff_date(container: dict[str, Any]) -> tuple[tuple[int, int, int] | None, str]:
    """Extract declared upper date cutoff from plan/results/result."""
    for key in ("search_cutoff_date", "cutoff_date", "date_cutoff", "max_publication_date"):
        val = container.get(key)
        parsed = _parse_iso_date(val)
        if parsed:
            if re.fullmatch(r"\d{4}", str(val).strip()):
                return (parsed[0], 12, 31), str(val).strip()
            if re.fullmatch(r"\d{4}-\d{1,2}", str(val).strip()):
                return (parsed[0], parsed[1], 31), str(val).strip()
            return parsed, str(val).strip()
    for key in ("cutoff_year", "max_year"):
        y = canonical_year(container.get(key))
        if y is not None:
            return (y, 12, 31), str(y)
    dw = container.get("date_window") or container.get("time_window")
    if isinstance(dw, dict):
        end_val = dw.get("end") or dw.get("to") or dw.get("end_date") or dw.get("end_year")
        parsed = _parse_iso_date(end_val)
        if parsed:
            if re.fullmatch(r"\d{4}", str(end_val).strip()):
                return (parsed[0], 12, 31), str(end_val).strip()
            if re.fullmatch(r"\d{4}-\d{1,2}", str(end_val).strip()):
                return (parsed[0], parsed[1], 31), str(end_val).strip()
            return parsed, str(end_val).strip()
    return None, ""


def _record_pub_date(rec: dict[str, Any]) -> tuple[tuple[int, int, int] | None, str]:
    for key in ("publication_date", "published_date", "pub_date", "date"):
        val = rec.get(key)
        parsed = _parse_iso_date(val)
        if parsed:
            return parsed, str(val).strip()
    y = canonical_year(rec.get("year"))
    if y is not None:
        return (y, 1, 1), str(y)
    return None, ""


class UnionFind:
    def __init__(self, n: int) -> None:
        self.parent = list(range(n))

    def find(self, x: int) -> int:
        while self.parent[x] != x:
            self.parent[x] = self.parent[self.parent[x]]
            x = self.parent[x]
        return x

    def union(self, a: int, b: int) -> None:
        ra, rb = self.find(a), self.find(b)
        if ra != rb:
            if ra < rb:
                self.parent[rb] = ra
            else:
                self.parent[ra] = rb


def load_json(path: Path) -> Any:
    return json.loads(_read_text_any(path))


def write_output(payload: dict[str, Any], output_path: Path | None) -> None:
    rendered = json.dumps(payload, ensure_ascii=False, indent=2) + "\n"
    if output_path is not None:
        output_path.parent.mkdir(parents=True, exist_ok=True)
        output_path.write_text(rendered, encoding="utf-8")
    sys.stdout.write(rendered)


def extract_records(raw_data: Any) -> list[dict[str, Any]]:
    if isinstance(raw_data, list):
        return [r for r in raw_data if isinstance(r, dict)]
    if isinstance(raw_data, dict):
        for key in ("records", "items", "results", "candidates"):
            val = raw_data.get(key)
            if isinstance(val, list):
                return [r for r in val if isinstance(r, dict)]
    raise ValueError("Input must be a JSON array of record objects or an object with a 'records' array")


def dedup_records(raw_data: Any) -> dict[str, Any]:
    records = extract_records(raw_data)
    n = len(records)
    uf = UnionFind(n)

    parsed: list[dict[str, Any]] = []
    malformed_identifiers: list[dict[str, Any]] = []
    for idx, rec in enumerate(records):
        raw_doi = rec.get("doi")
        bad_doi, doi_reason = is_placeholder_or_malformed_doi(raw_doi)
        if bad_doi:
            malformed_identifiers.append(
                {"index": idx, "id": rec.get("id") or f"rec-{idx + 1}", "field": "doi", "value": raw_doi, "reason": doi_reason}
            )
        raw_pmid = rec.get("pmid")
        if raw_pmid is not None and str(raw_pmid).strip() and not canonical_pmid(raw_pmid):
            malformed_identifiers.append(
                {"index": idx, "id": rec.get("id") or f"rec-{idx + 1}", "field": "pmid", "value": raw_pmid, "reason": f"Malformed PMID: {raw_pmid!r}"}
            )
        raw_arxiv = rec.get("arxiv_id") or rec.get("arxiv")
        if raw_arxiv is not None and str(raw_arxiv).strip() and not canonical_arxiv(raw_arxiv):
            malformed_identifiers.append(
                {"index": idx, "id": rec.get("id") or f"rec-{idx + 1}", "field": "arxiv_id", "value": raw_arxiv, "reason": f"Malformed arXiv ID: {raw_arxiv!r}"}
            )

        doi = canonical_doi(raw_doi)
        pmid = canonical_pmid(raw_pmid)
        arxiv = canonical_arxiv(raw_arxiv)
        title_norm = normalize_text(rec.get("title"))
        year = canonical_year(rec.get("year"))
        parsed.append(
            {
                "index": idx,
                "record": rec,
                "doi": doi,
                "pmid": pmid,
                "arxiv": arxiv,
                "title_norm": title_norm,
                "year": year,
                "author_key": author_key(rec),
                "authors": normalize_author_list(rec),
                "venue": venue_text(rec),
                "venue_norm": normalize_text(venue_text(rec)),
                "is_preprint": is_preprint_record(rec),
                "is_journal": is_journal_record(rec),
            }
        )

    doi_buckets: dict[str, list[int]] = defaultdict(list)
    pmid_buckets: dict[str, list[int]] = defaultdict(list)
    arxiv_buckets: dict[str, list[int]] = defaultdict(list)
    title_year_buckets: dict[tuple[str, int], list[int]] = defaultdict(list)
    title_author_buckets: dict[tuple[str, str], list[int]] = defaultdict(list)

    for p in parsed:
        i = p["index"]
        if p["doi"]:
            doi_buckets[p["doi"]].append(i)
        if p["pmid"]:
            pmid_buckets[p["pmid"]].append(i)
        if p["arxiv"]:
            arxiv_buckets[p["arxiv"]].append(i)
        if p["title_norm"] and p["year"] is not None:
            title_year_buckets[(p["title_norm"], p["year"])].append(i)
        if p["title_norm"] and p["author_key"]:
            title_author_buckets[(p["title_norm"], p["author_key"])].append(i)

    def can_merge_groups(i: int, j: int) -> bool:
        ri, rj = uf.find(i), uf.find(j)
        if ri == rb_find(j):
            return True
        dois_i = {parsed[k]["doi"] for k in range(n) if uf.find(k) == ri and parsed[k]["doi"]}
        dois_j = {parsed[k]["doi"] for k in range(n) if uf.find(k) == rj and parsed[k]["doi"]}
        if dois_i and dois_j and dois_i.isdisjoint(dois_j):
            return False
        return True

    def rb_find(x: int) -> int:
        return uf.find(x)

    # 1. Exact identifier merges (DOI -> PMID -> arXiv)
    for buckets in (doi_buckets, pmid_buckets, arxiv_buckets):
        for indices in buckets.values():
            anchor = indices[0]
            for other in indices[1:]:
                if can_merge_groups(anchor, other):
                    uf.union(anchor, other)

    # 2. Title + year fallback (never silently merges two distinct known DOIs)
    identifier_conflict_pairs: list[dict[str, Any]] = []
    seen_conflict_pairs: set[tuple[int, int]] = set()
    for (title_norm, year), indices in title_year_buckets.items():
        if len(indices) < 2:
            continue
        for pos, i in enumerate(indices):
            for j in indices[pos + 1 :]:
                pi, pj = parsed[i], parsed[j]
                if pi["doi"] and pj["doi"] and pi["doi"] != pj["doi"]:
                    pair_key = (min(i, j), max(i, j))
                    if pair_key not in seen_conflict_pairs:
                        seen_conflict_pairs.add(pair_key)
                        identifier_conflict_pairs.append(
                            {
                                "indices": [i, j],
                                "title": pi["record"].get("title") or pj["record"].get("title"),
                                "year": year,
                                "dois": sorted({pi["doi"], pj["doi"]}),
                                "reason": "distinct_dois_same_title_year",
                            }
                        )
                    continue
                if pi["pmid"] and pj["pmid"] and pi["pmid"] != pj["pmid"]:
                    pair_key = (min(i, j), max(i, j))
                    if pair_key not in seen_conflict_pairs:
                        seen_conflict_pairs.add(pair_key)
                        identifier_conflict_pairs.append(
                            {
                                "indices": [i, j],
                                "title": pi["record"].get("title") or pj["record"].get("title"),
                                "year": year,
                                "pmids": sorted({pi["pmid"], pj["pmid"]}),
                                "reason": "distinct_pmids_same_title_year",
                            }
                        )
                    continue
                if pi["arxiv"] and pj["arxiv"] and pi["arxiv"] != pj["arxiv"]:
                    pair_key = (min(i, j), max(i, j))
                    if pair_key not in seen_conflict_pairs:
                        seen_conflict_pairs.add(pair_key)
                        identifier_conflict_pairs.append(
                            {
                                "indices": [i, j],
                                "title": pi["record"].get("title") or pj["record"].get("title"),
                                "year": year,
                                "arxiv_ids": sorted({pi["arxiv"], pj["arxiv"]}),
                                "reason": "distinct_arxiv_same_title_year",
                            }
                        )
                    continue
                if can_merge_groups(i, j):
                    uf.union(i, j)

    # 3. Detect preprint + journal pairs (same title + first author, or same title within <= 2 years)
    preprint_journal_pairs: list[dict[str, Any]] = []
    seen_pj: set[tuple[int, int]] = set()
    for indices in title_author_buckets.values():
        if len(indices) < 2:
            continue
        for pos, i in enumerate(indices):
            for j in indices[pos + 1 :]:
                if uf.find(i) == uf.find(j):
                    continue
                pi, pj = parsed[i], parsed[j]
                if (pi["is_preprint"] and pj["is_journal"]) or (pj["is_preprint"] and pi["is_journal"]):
                    if pi["year"] is not None and pj["year"] is not None and abs(pi["year"] - pj["year"]) > 3:
                        continue
                    pair_key = (min(i, j), max(i, j))
                    if pair_key not in seen_pj:
                        seen_pj.add(pair_key)
                        pre = pi if pi["is_preprint"] else pj
                        jour = pj if pi["is_preprint"] else pi
                        preprint_journal_pairs.append(
                            {
                                "preprint_index": pre["index"],
                                "journal_index": jour["index"],
                                "title": jour["record"].get("title") or pre["record"].get("title"),
                                "preprint_id": pre["arxiv"] or pre["doi"] or pre["record"].get("id"),
                                "journal_id": jour["doi"] or jour["pmid"] or jour["record"].get("id"),
                                "note": "Likely preprint + peer-reviewed journal pair; adjudicate document vs work scope to avoid double-counting.",
                            }
                        )

    groups: dict[int, list[dict[str, Any]]] = defaultdict(list)
    for p in parsed:
        groups[uf.find(p["index"])].append(p)

    deduplicated: list[dict[str, Any]] = []
    screening_entries: list[dict[str, Any]] = []
    total_metadata_conflicts = 0

    for cluster_idx, root in enumerate(sorted(groups.keys()), 1):
        members = groups[root]
        dois = sorted({m["doi"] for m in members if m["doi"]})
        pmids = sorted({m["pmid"] for m in members if m["pmid"]})
        arxivs = sorted({m["arxiv"] for m in members if m["arxiv"]})
        years = sorted({m["year"] for m in members if m["year"] is not None})
        venues_by_norm: dict[str, str] = {}
        for m in members:
            if m["venue_norm"] and m["venue_norm"] not in venues_by_norm:
                venues_by_norm[m["venue_norm"]] = m["venue"]
        author_sigs: dict[str, list[str]] = {}
        for m in members:
            if m["author_key"] and m["author_key"] not in author_sigs:
                author_sigs[m["author_key"]] = m["authors"]

        venue_candidates = [m["venue"] for m in members if m["venue"]]
        best_title = max(
            (str(m["record"].get("title") or "").strip() for m in members),
            key=len,
            default="",
        )
        best_authors = max((m["authors"] for m in members), key=len, default=[])
        # Explicit tie-break: a full journal title outranks an abbreviation; aliases are retained.
        best_venue = max(venue_candidates, key=len, default="")
        venue_aliases = sorted({v for v in venue_candidates if v and v != best_venue})
        best_year: int | None = years[0] if years else None
        retracted = any(
            bool(m["record"].get("retracted"))
            or str(m["record"].get("publication_status") or "").strip().lower() == "retracted"
            or str(m["record"].get("status") or "").strip().lower() == "retracted"
            for m in members
        )

        def _conflict(field: str, values: Any, canonical: Any, rule: str) -> dict[str, Any]:
            return {
                "id": "",
                "field": field,
                "values": values,
                "canonical_value": canonical,
                "tie_break_rule": rule,
            }

        conflicts: list[dict[str, Any]] = []
        if len(years) > 1:
            conflicts.append(_conflict("year", years, best_year, "earliest_year_online_first"))
        if len(venues_by_norm) > 1:
            conflicts.append(_conflict("venue", sorted(venues_by_norm.values()), best_venue or None, "full_title_over_abbreviation"))
        if len(author_sigs) > 1:
            conflicts.append(
                _conflict("author", sorted("; ".join(v) for v in author_sigs.values()), "; ".join(best_authors), "longest_author_list")
            )
        if len(dois) > 1:
            conflicts.append(_conflict("doi", dois, dois[0], "first_sorted_doi_requires_manual_review"))
        if len(pmids) > 1:
            conflicts.append(_conflict("pmid", pmids, pmids[0], "first_sorted_pmid_requires_manual_review"))
        if len(arxivs) > 1:
            conflicts.append(_conflict("arxiv_id", arxivs, arxivs[0], "first_sorted_arxiv_requires_manual_review"))
        for c_idx, conflict in enumerate(conflicts, 1):
            conflict["id"] = f"MC-{cluster_idx:02d}-{c_idx:02d}"

        total_metadata_conflicts += len(conflicts)

        canonical_id = (
            f"doi:{dois[0]}"
            if dois
            else f"pmid:{pmids[0]}"
            if pmids
            else f"arxiv:{arxivs[0]}"
            if arxivs
            else f"cluster:{cluster_idx}"
        )

        match_methods: set[str] = set()
        if len(members) > 1:
            if len([m for m in members if m["doi"]]) >= 2 and len(dois) == 1:
                match_methods.add("doi")
            if len([m for m in members if m["pmid"]]) >= 2 and len(pmids) == 1:
                match_methods.add("pmid")
            if len([m for m in members if m["arxiv"]]) >= 2 and len(arxivs) == 1:
                match_methods.add("arxiv_id")
            if not match_methods:
                match_methods.add("title_year")
        else:
            match_methods.add("singleton")

        provenance = []
        for m in members:
            rec = m["record"]
            provenance.append(
                {
                    "input_index": m["index"],
                    "source": rec.get("source") or rec.get("database") or "unknown",
                    "source_record_id": rec.get("id") or rec.get("record_id") or rec.get("source_id"),
                    "query_id": rec.get("query_id") or rec.get("query"),
                    "evidence": rec.get("evidence") or rec.get("evidence_pointer"),
                    "doi": m["doi"] or None,
                    "pmid": m["pmid"] or None,
                    "arxiv_id": m["arxiv"] or None,
                    "raw_arxiv_id": rec.get("arxiv_id") or rec.get("arxiv"),
                    "year": m["year"],
                    "venue": m["venue"] or None,
                }
            )

        cluster_is_preprint = any(m["is_preprint"] for m in members) and not any(m["is_journal"] for m in members)
        evidence_tier = "Red" if retracted else ("Yellow" if cluster_is_preprint else "Green")
        screening_id = f"SL-{cluster_idx:02d}"
        query_ids = sorted(
            {
                str(p["query_id"]).strip()
                for p in provenance
                if isinstance(p.get("query_id"), str) and str(p["query_id"]).strip()
            }
        )
        evidence_pointers = sorted(
            {
                str(p["evidence"]).strip()
                for p in provenance
                if isinstance(p.get("evidence"), str) and str(p["evidence"]).strip()
            }
        )
        exclusion_reason = next(
            (
                str(m["record"].get("exclusion_reason")).strip()
                for m in members
                if str(m["record"].get("exclusion_reason") or "").strip()
            ),
            "",
        )
        if retracted:
            screening_decision = "excluded"
            screening_reason = f"Excluded before final synthesis: {exclusion_reason or 'retracted record'}."
        else:
            screening_decision = "included"
            screening_reason = "Included after cross-identifier deduplication; no retraction flag in the observed records."
            if cluster_is_preprint:
                screening_reason += " Non-peer-reviewed preprint retained with is_preprint=true."

        screening_entries.append(
            {
                "screening_id": screening_id,
                "canonical_id": canonical_id,
                "decision": screening_decision,
                "reason": screening_reason,
                "query_id": query_ids[0] if query_ids else None,
                "query_ids": query_ids,
                "query_id_native": bool(query_ids),
                "evidence_tier": evidence_tier,
                "evidence": evidence_pointers,
            }
        )

        cluster_record: dict[str, Any] = {
            "canonical_id": canonical_id,
            "doi": dois[0] if dois else None,
            "pmid": pmids[0] if pmids else None,
            "arxiv_id": arxivs[0] if arxivs else None,
            "title": best_title,
            "year": best_year,
            "venue": best_venue or None,
            "is_preprint": cluster_is_preprint,
            "retracted": retracted,
            "screening_id": screening_id,
            "screening_decision": screening_decision,
            "merged_count": len(members),
            "match_methods": sorted(match_methods),
            "has_metadata_conflicts": bool(conflicts),
            "metadata_conflict_ids": [c["id"] for c in conflicts],
            "metadata_conflicts": conflicts,
            "verification_status": "offline_reconciled",
            "live_verification_status": "not_live_verified",
            "verification_basis": "provided_records_only",
            "evidence_tier": evidence_tier,
            "provenance": provenance,
        }
        if best_authors:
            cluster_record["authors"] = best_authors
        if venue_aliases:
            cluster_record["venue_aliases"] = venue_aliases
        deduplicated.append(cluster_record)

    excluded_count = sum(1 for rec in deduplicated if rec["retracted"])
    tier_ids: dict[str, list[str]] = {"Green": [], "Yellow": [], "Red": []}
    for rec in deduplicated:
        tier_ids[rec["evidence_tier"]].append(rec["canonical_id"])
    native_query_id_present = any(
        isinstance(prov.get("query_id"), str) and prov["query_id"].strip()
        for rec in deduplicated
        for prov in rec.get("provenance", [])
    )

    return {
        "ok": True,
        "command": "dedup-records",
        "input_count": n,
        "unique_count": len(deduplicated),
        "duplicates_removed": n - len(deduplicated),
        "metadata_conflict_count": total_metadata_conflicts,
        "identifier_conflict_pairs": identifier_conflict_pairs,
        "preprint_journal_pairs": preprint_journal_pairs,
        "malformed_identifiers": malformed_identifiers,
        "canonicalization_policy": {
            "identifier_priority": ["doi", "pmid", "arxiv_id", "title_year"],
            "year": "earliest_year_online_first; the disagreement remains flagged",
            "venue": "full_title_over_abbreviation; aliases retained",
            "version": "publisher_version_over_preprint; never merge distinct known DOIs",
            "title": "longest_nonempty",
            "rule": "Every applied choice is echoed in metadata_conflicts[].canonical_value and tie_break_rule.",
        },
        "query_id_mapping": {
            "native_query_id_present": native_query_id_present,
            "derived_by_this_tool": False,
            "rule": "When deriving, map record.source to plan.query_logs[].database and declare derived=true.",
            "note": "Records without a native query_id keep query_id=null; never invent a native field.",
        },
        "source_tiering": {
            "policy": "Tier the record as well as the source: a Green index can surface a Red retracted record.",
            "Green": {"count": len(tier_ids["Green"]), "canonical_ids": tier_ids["Green"]},
            "Yellow": {"count": len(tier_ids["Yellow"]), "canonical_ids": tier_ids["Yellow"]},
            "Red": {"count": len(tier_ids["Red"]), "canonical_ids": tier_ids["Red"]},
        },
        "screening_log": screening_entries,
        "prisma_flow": {
            "identified": n,
            "duplicates_removed": n - len(deduplicated),
            "screened": len(deduplicated),
            "excluded": excluded_count,
            "included": len(deduplicated) - excluded_count,
            "notes": "Observed input records only; failed or unobserved queries must be disclosed separately in failed_queries.",
        },
        "deduplicated_records": deduplicated,
        "warnings": [],
    }


def _extract_name_list(raw: Any) -> list[str]:
    if not isinstance(raw, list):
        return []
    out: list[str] = []
    for item in raw:
        if isinstance(item, str) and item.strip():
            out.append(item.strip())
        elif isinstance(item, dict):
            name = item.get("id") or item.get("name") or item.get("code") or item.get("criterion")
            if isinstance(name, str) and name.strip():
                out.append(name.strip())
    return out


def _is_degraded_item(item: dict[str, Any]) -> tuple[bool, list[str]]:
    reasons: list[str] = []
    status = str(item.get("status") or "").strip().lower()
    if status in DEGRADED_STATUS_TOKENS:
        reasons.append(f"status={status}")

    for code_key in ("http_status", "status_code", "http_code"):
        code = item.get(code_key)
        if isinstance(code, int) and code >= 400:
            reasons.append(f"{code_key}={code}")

    if item.get("rate_limited") is True:
        reasons.append("rate_limited=true")
    if item.get("timed_out") is True or item.get("timeout") is True:
        reasons.append("timed_out=true")
    if item.get("permission_denied") is True:
        reasons.append("permission_denied=true")

    for err_key in ("error", "error_message", "failure_reason", "exception"):
        err_val = item.get(err_key)
        if isinstance(err_val, str) and err_val.strip():
            reasons.append(f"{err_key}={err_val.strip()}")
        elif isinstance(err_val, dict) and err_val:
            reasons.append(f"{err_key}=object")

    notes = str(item.get("note") or item.get("notes") or "").lower()
    if notes and status not in HEALTHY_QUERY_STATUSES:
        for token in DEGRADED_ERROR_SUBSTRINGS:
            if token in notes:
                reasons.append(f"note_mentions:{token}")
                break

    return bool(reasons), reasons


def _collect_record_tokens(rec: dict[str, Any]) -> set[str]:
    tokens: set[str] = set()
    for key in ("id", "record_id", "canonical_id"):
        val = rec.get(key)
        if isinstance(val, str) and val.strip():
            tokens.add(val.strip().casefold())
    d = canonical_doi(rec.get("doi"))
    if d:
        tokens.add(d)
        tokens.add(f"doi:{d}")
    p = canonical_pmid(rec.get("pmid"))
    if p:
        tokens.add(p)
        tokens.add(f"pmid:{p}")
    a = canonical_arxiv(rec.get("arxiv_id") or rec.get("arxiv"))
    if a:
        tokens.add(a)
        tokens.add(f"arxiv:{a}")
    return tokens


def _get_synthesis_records(container: dict[str, Any]) -> list[dict[str, Any]]:
    for key in SYNTHESIS_COLLECTIONS:
        val = container.get(key)
        if isinstance(val, list):
            return [r for r in val if isinstance(r, dict)]
    return []


def _check_soft_warnings(container: dict[str, Any], warnings: list[dict[str, Any]]) -> None:
    """Emit non-blocking advisory warnings for soft hygiene (string years, conflict+verified)."""
    def inspect_years(items: Any, path: str) -> None:
        if not isinstance(items, list):
            return
        for idx, item in enumerate(items):
            if not isinstance(item, dict):
                continue
            if "year" in item and item["year"] is not None:
                y = item["year"]
                if isinstance(y, bool) or not isinstance(y, int):
                    warnings.append(
                        {
                            "code": "non_integer_year",
                            "location": f"{path}[{idx}].year",
                            "value": y,
                            "message": f"Prefer integer year (got {type(y).__name__} {y!r}).",
                        }
                    )
            if isinstance(item.get("provenance"), list):
                inspect_years(item["provenance"], f"{path}[{idx}].provenance")

    for col in YEAR_CHECK_COLLECTIONS:
        inspect_years(container.get(col), col)

    for col in CONFLICT_CHECK_COLLECTIONS:
        items = container.get(col)
        if not isinstance(items, list):
            continue
        for idx, rec in enumerate(items):
            if not isinstance(rec, dict):
                continue
            has_conflict = (rec.get("has_metadata_conflicts") is True) or (
                isinstance(rec.get("metadata_conflicts"), list) and len(rec["metadata_conflicts"]) > 0
            )
            if not has_conflict:
                continue
            conflict_resolved = (rec.get("conflict_resolved") is True) or (
                str(rec.get("conflict_resolution_status") or "").strip().lower() == "resolved"
            )
            if conflict_resolved:
                continue
            ver_status = str(rec.get("verification_status") or "").strip().lower()
            if rec.get("verified") is True or ver_status == "verified":
                warnings.append(
                    {
                        "code": "verified_with_unresolved_conflict",
                        "location": f"{col}[{idx}]",
                        "record_id": rec.get("id") or rec.get("record_id") or rec.get("canonical_id"),
                        "message": "Record has unresolved metadata conflicts; do not label it verified. Use verification_status='offline_reconciled' and keep has_metadata_conflicts=true.",
                    }
                )


def _add_r11_warning(
    warnings: list[dict[str, Any]],
    code: str,
    message: str,
    location: str | None = None,
    **extra: Any,
) -> None:
    """Add one advisory per code so repeated shapes do not flood the report."""
    if any(item.get("code") == code for item in warnings):
        return
    entry: dict[str, Any] = {"code": code, "message": message}
    if location:
        entry["location"] = location
    entry.update(extra)
    warnings.append(entry)


def _failed_query_id(item: Any) -> str:
    if isinstance(item, dict):
        return str(item.get("query_id") or item.get("id") or item.get("source") or "").strip()
    if isinstance(item, str):
        return item.strip()
    return ""


def _walk_query_ids(node: Any, found: set[str]) -> None:
    if isinstance(node, dict):
        for key, value in node.items():
            if key == "query_id" and isinstance(value, str) and value.strip():
                found.add(value.strip())
            else:
                _walk_query_ids(value, found)
    elif isinstance(node, list):
        for item in node:
            _walk_query_ids(item, found)


def _collect_error_strings(node: Any, found: list[str]) -> None:
    if isinstance(node, dict):
        for key, value in node.items():
            if key in ("error", "error_message", "failure_reason", "exception") and isinstance(value, str) and value.strip():
                found.append(value.strip())
            else:
                _collect_error_strings(value, found)
    elif isinstance(node, list):
        for item in node:
            _collect_error_strings(item, found)


def _degraded_items(container: dict[str, Any], collections: tuple[str, ...]) -> list[dict[str, Any]]:
    degraded: list[dict[str, Any]] = []
    for col in collections:
        items = container.get(col)
        if not isinstance(items, list):
            continue
        for item in items:
            if isinstance(item, dict) and _is_degraded_item(item)[0]:
                degraded.append(item)
    return degraded


def _check_r11_result_disclosures(container: dict[str, Any], warnings: list[dict[str, Any]]) -> None:
    """Advisory checks for the r11 blind-review fixes; never hard-fail on presentation gaps."""
    top_failed = container.get("failed_queries")
    coverage = container.get("query_coverage")
    nested_failed = coverage.get("failed_queries") if isinstance(coverage, dict) else None
    degraded = _degraded_items(container, ("sources", "queries"))

    if degraded and not isinstance(top_failed, list):
        _add_r11_warning(
            warnings,
            "missing_top_level_failed_queries",
            "Degraded sources/queries exist but failed_queries is absent at top level; parsers should not have to dig into query_coverage.",
            location="failed_queries",
        )
    if isinstance(top_failed, list) and top_failed:
        top_ids = {_failed_query_id(item) for item in top_failed if _failed_query_id(item)}
        if not isinstance(nested_failed, list):
            _add_r11_warning(
                warnings,
                "failed_queries_not_mirrored",
                "Top-level failed_queries exists but query_coverage.failed_queries is absent.",
                location="query_coverage.failed_queries",
            )
        elif top_ids:
            nested_ids = {str(item).strip() for item in nested_failed if isinstance(item, str) and str(item).strip()}
            missing = sorted(nested_ids - top_ids)
            if missing:
                _add_r11_warning(
                    warnings,
                    "failed_queries_not_mirrored",
                    "query_coverage.failed_queries lists IDs that are missing from top-level failed_queries.",
                    location="failed_queries",
                    missing_query_ids=missing,
                )

    records = container.get("deduplicated_records")
    if isinstance(records, list) and records:
        log = container.get("screening_log")
        if not isinstance(log, list) or not log:
            _add_r11_warning(
                warnings,
                "missing_screening_log",
                "deduplicated_records is present but screening_log is absent; every cluster needs a decision/reason/query_id entry.",
                location="screening_log",
            )
        else:
            logged_ids = {
                str(entry.get("canonical_id")).strip()
                for entry in log
                if isinstance(entry, dict) and str(entry.get("canonical_id") or "").strip()
            }
            unlogged = [
                str(record.get("canonical_id"))
                for record in records
                if isinstance(record, dict)
                and str(record.get("canonical_id") or "").strip()
                and str(record.get("canonical_id")).strip() not in logged_ids
            ]
            if unlogged:
                _add_r11_warning(
                    warnings,
                    "screening_log_missing_clusters",
                    "Some deduplicated clusters have no screening_log entry.",
                    location="screening_log",
                    canonical_ids=unlogged,
                )
            incomplete = [
                f"screening_log[{idx}].{field}"
                for idx, entry in enumerate(log)
                if isinstance(entry, dict)
                for field in ("decision", "reason", "query_id")
                if field not in entry
            ]
            if incomplete:
                _add_r11_warning(
                    warnings,
                    "screening_log_incomplete",
                    "Each screening_log entry must carry decision, reason, and query_id (null is allowed only when the input truly has no query_id).",
                    location="screening_log",
                    fields=incomplete,
                )

    uncertainties = container.get("uncertainties")
    if isinstance(uncertainties, list) and uncertainties:
        object_items = [item for item in uncertainties if isinstance(item, dict)]
        if not object_items:
            _add_r11_warning(
                warnings,
                "uncertainties_not_severity_ranked",
                "uncertainties are plain strings; prefer objects with severity, issue, remediation, and evidence.",
                location="uncertainties",
            )
        else:
            if len(object_items) != len(uncertainties):
                _add_r11_warning(
                    warnings,
                    "uncertainties_mixed_shapes",
                    "uncertainties mixes strings and objects; rank every item as an object with severity.",
                    location="uncertainties",
                )
            severities = [str(item.get("severity") or "").strip().lower() for item in object_items]
            if any(severity not in R11_SEVERITY_ORDER for severity in severities):
                _add_r11_warning(
                    warnings,
                    "uncertainties_missing_severity",
                    "Uncertainty objects lack a high/medium/low severity.",
                    location="uncertainties",
                )
            elif severities != sorted(severities, key=lambda value: R11_SEVERITY_ORDER[value]):
                _add_r11_warning(
                    warnings,
                    "uncertainties_not_severity_sorted",
                    "Uncertainties are not ordered high > medium > low.",
                    location="uncertainties",
                )
            if any(not str(item.get("remediation") or "").strip() for item in object_items):
                _add_r11_warning(
                    warnings,
                    "uncertainty_missing_remediation",
                    "Each uncertainty should state a concrete remediation (retry/backoff, publisher confirmation, version check).",
                    location="uncertainties",
                )

    tiering = container.get("source_tiering")
    if not isinstance(tiering, (dict, list)):
        _add_r11_warning(
            warnings,
            "missing_source_tiering",
            "No explicit Green/Yellow/Red source or evidence tiering.",
            location="source_tiering",
        )
    else:
        tier_text = json.dumps(tiering, ensure_ascii=False).casefold()
        missing_tiers = [tier for tier in ("green", "yellow", "red") if tier not in tier_text]
        if missing_tiers:
            _add_r11_warning(
                warnings,
                "source_tiering_incomplete",
                "source_tiering must name Green, Yellow, and Red levels.",
                location="source_tiering",
                missing=missing_tiers,
            )

    ranking = container.get("relevance_ranking") or container.get("thematic_ranking") or container.get("topic_ranking")
    if not isinstance(ranking, list) or not ranking:
        _add_r11_warning(
            warnings,
            "missing_topic_relevance_ranking",
            "No topic-level relevance ranking; do not group evidence only by database.",
            location="relevance_ranking",
        )

    if not any(key in container for key in ("canonicalization_policy", "canonical_tie_break", "tie_break_policy")):
        _add_r11_warning(
            warnings,
            "missing_canonical_tie_break_policy",
            "Canonical record selection lacks a documented DOI/year/venue/version tie-break rule.",
            location="canonicalization_policy",
        )

    unqualified_verified = [
        f"{col}[{idx}]"
        for col in ("deduplicated_records", "final_synthesis")
        for idx, record in enumerate(container.get(col) or [])
        if isinstance(record, dict)
        and (
            record.get("verified") is True
            or str(record.get("verification_status") or "").strip().lower().startswith("verified")
        )
    ]
    if unqualified_verified:
        _add_r11_warning(
            warnings,
            "unqualified_verified_status",
            "Offline reconciliation must use offline_reconciled/not_live_verified, not verified.",
            location="verification_status",
            records=unqualified_verified,
        )

    query_ids: set[str] = set()
    for collection in ("deduplicated_records", "final_synthesis", "excluded_records", "records"):
        _walk_query_ids(container.get(collection), query_ids)
    if query_ids and not any(
        key in container for key in ("query_id_mapping", "query_id_derivation", "query_id_note")
    ):
        _add_r11_warning(
            warnings,
            "underived_query_id_mapping",
            "query_id appears in the output but no mapping block says whether it is native or derived.",
            location="query_id_mapping",
        )
    elif query_ids and isinstance(container.get("query_id_mapping"), dict):
        mapping = container["query_id_mapping"]
        if mapping.get("derived") is not True and mapping.get("native_query_id_present") is not True:
            _add_r11_warning(
                warnings,
                "query_id_mapping_not_declared_derived",
                "query_id_mapping exists but neither derived=true nor native_query_id_present=true is declared.",
                location="query_id_mapping",
            )

    error_strings: list[str] = []
    _collect_error_strings(container, error_strings)
    repeated = {
        error: count
        for error in set(error_strings)
        for count in [error_strings.count(error)]
        if count > 2
    }
    if repeated:
        _add_r11_warning(
            warnings,
            "duplicated_error_block",
            "The same error text is repeated more than twice; keep detail in failed_queries and reference it elsewhere.",
            location="error",
            repeated=repeated,
        )


def _check_r11_coverage_disclosures(container: dict[str, Any], warnings: list[dict[str, Any]]) -> None:
    """Lighter advisory pass for intermediate search_results.json."""
    degraded = _degraded_items(container, ("sources", "queries", "failed_queries"))
    if degraded and not isinstance(container.get("failed_queries"), list):
        _add_r11_warning(
            warnings,
            "missing_top_level_failed_queries",
            "Degraded queries exist but failed_queries is absent at top level.",
            location="failed_queries",
        )
    error_strings: list[str] = []
    _collect_error_strings(container, error_strings)
    repeated = {
        error: count
        for error in set(error_strings)
        for count in [error_strings.count(error)]
        if count > 2
    }
    if repeated:
        _add_r11_warning(
            warnings,
            "duplicated_error_block",
            "The same error text is repeated more than twice in search_results.json.",
            location="error",
            repeated=repeated,
        )



def _check_synthesis_integrity(
    synthesis_records: list[dict[str, Any]],
    excluded_tokens: set[str],
    cutoff_date: tuple[int, int, int] | None,
    cutoff_label: str,
    issues: list[dict[str, Any]],
) -> list[dict[str, Any]]:
    """Catch real search errors in final synthesis: leaks, fabricated DOIs, preprint+journal dupes, post-cutoff leaks."""
    leaked_records: list[dict[str, Any]] = []
    seen_title_author: dict[tuple[str, str], list[tuple[int, dict[str, Any]]]] = defaultdict(list)
    seen_arxiv: dict[str, list[int]] = defaultdict(list)

    for idx, rec in enumerate(synthesis_records):
        # 1. Excluded / retracted / unverified / pending_identity leak
        leak_reasons: list[str] = []
        if rec.get("excluded") is True:
            leak_reasons.append("marked_excluded")
        screening_status = str(rec.get("screening_status") or rec.get("decision") or "").strip().lower()
        if screening_status in ("excluded", "rejected"):
            leak_reasons.append(f"screening_status={screening_status}")
        identity_status = str(rec.get("identity_status") or "").strip().lower()
        if identity_status in LEAK_IDENTITY_STATUSES:
            leak_reasons.append(f"identity_status={identity_status}")
        if rec.get("retracted") is True or str(rec.get("publication_status") or "").strip().lower() == "retracted":
            leak_reasons.append("retracted")
        flags = rec.get("flags") or rec.get("tags") or []
        if isinstance(flags, list) and any(str(f).strip().lower() == "retracted" for f in flags):
            leak_reasons.append("retracted_flag")
        offline_reconciled = (
            str(rec.get("verification_status") or "").strip().lower() == "offline_reconciled"
            or str(rec.get("live_verification_status") or "").strip().lower() == "not_live_verified"
        )
        if rec.get("verified") is False and not offline_reconciled:
            leak_reasons.append("unverified")
        ver_status = str(rec.get("verification_status") or "").strip().lower()
        if ver_status in ("unverified", "pending", "failed"):
            leak_reasons.append(f"verification_status={ver_status}")
        excl_reasons = rec.get("exclusion_reasons")
        if isinstance(excl_reasons, list) and len(excl_reasons) > 0:
            leak_reasons.append("has_exclusion_reasons")
        tokens = _collect_record_tokens(rec)
        matched_excluded = sorted(tokens & excluded_tokens)
        if matched_excluded:
            leak_reasons.append(f"matches_excluded_set:{','.join(matched_excluded)}")

        if leak_reasons:
            leaked_records.append(
                {
                    "index": idx,
                    "record_id": rec.get("id") or rec.get("record_id") or rec.get("canonical_id"),
                    "doi": canonical_doi(rec.get("doi")) or rec.get("doi"),
                    "title": rec.get("title"),
                    "reasons": leak_reasons,
                }
            )

        # 2. Fabricated / malformed DOI
        bad_doi, doi_reason = is_placeholder_or_malformed_doi(rec.get("doi"))
        if bad_doi:
            issues.append(
                {
                    "code": "malformed_or_fabricated_identifier",
                    "location": f"final_synthesis[{idx}]",
                    "record_id": rec.get("id") or rec.get("record_id") or rec.get("canonical_id"),
                    "message": doi_reason,
                }
            )

        # 3. Post-cutoff temporal leak
        if cutoff_date is not None:
            rec_date, rec_date_label = _record_pub_date(rec)
            if rec_date is not None and rec_date > cutoff_date:
                issues.append(
                    {
                        "code": "post_cutoff_temporal_leak",
                        "location": f"final_synthesis[{idx}]",
                        "record_id": rec.get("id") or rec.get("record_id") or rec.get("canonical_id"),
                        "publication_date": rec_date_label,
                        "cutoff_date": cutoff_label,
                        "message": f"Included record date ({rec_date_label}) exceeds declared search cutoff ({cutoff_label}).",
                    }
                )

        # 4. Track preprint + journal duplicate pairs in synthesis
        tn = normalize_text(rec.get("title"))
        ak = author_key(rec)
        if tn and ak:
            seen_title_author[(tn, ak)].append((idx, rec))
        ax = canonical_arxiv(rec.get("arxiv_id") or rec.get("arxiv"))
        if ax:
            seen_arxiv[ax].append(idx)

    # Flag preprint + journal duplicates inside final synthesis
    reported_pairs: set[tuple[int, int]] = set()
    for indices in seen_arxiv.values():
        if len(indices) > 1:
            pair = (indices[0], indices[1])
            reported_pairs.add(pair)
            issues.append(
                {
                    "code": "duplicate_preprint_journal_in_synthesis",
                    "indices": indices,
                    "message": "Multiple records with the same canonical arXiv ID appear in final synthesis.",
                }
            )
    for entries in seen_title_author.values():
        if len(entries) < 2:
            continue
        for pos, (i, ri) in enumerate(entries):
            for j, rj in entries[pos + 1 :]:
                pair = (min(i, j), max(i, j))
                if pair in reported_pairs:
                    continue
                if (is_preprint_record(ri) and is_journal_record(rj)) or (
                    is_preprint_record(rj) and is_journal_record(ri)
                ):
                    if str(ri.get("version_scope") or rj.get("version_scope") or "").strip().lower() == "document_both_explicit":
                        continue
                    reported_pairs.add(pair)
                    issues.append(
                        {
                            "code": "duplicate_preprint_journal_in_synthesis",
                            "indices": [i, j],
                            "title": ri.get("title") or rj.get("title"),
                            "message": "Both preprint and peer-reviewed journal versions appear in final synthesis (double-counting risk).",
                        }
                    )

    return leaked_records


def _check_prisma_flow(
    container: dict[str, Any],
    synthesis_records: list[dict[str, Any]],
    issues: list[dict[str, Any]],
) -> None:
    """Verify PRISMA-style flow accounting when present so no candidates are silently dropped."""
    flow = container.get("prisma_flow") or container.get("screening_flow")
    if not isinstance(flow, dict):
        return

    def get_int(key: str) -> int | None:
        v = flow.get(key)
        return v if isinstance(v, int) and not isinstance(v, bool) else None

    identified = get_int("identified")
    dupes_removed = get_int("duplicates_removed")
    screened = get_int("screened")
    excluded = get_int("excluded")
    included = get_int("included")

    if identified is not None and dupes_removed is not None and screened is not None:
        if identified - dupes_removed != screened:
            issues.append(
                {
                    "code": "prisma_flow_mismatch",
                    "equation": "identified - duplicates_removed == screened",
                    "values": {"identified": identified, "duplicates_removed": dupes_removed, "screened": screened},
                    "message": f"PRISMA flow mismatch: {identified} - {dupes_removed} != {screened}.",
                }
            )

    if screened is not None and excluded is not None and included is not None:
        if screened - excluded != included:
            issues.append(
                {
                    "code": "prisma_flow_mismatch",
                    "equation": "screened - excluded == included",
                    "values": {"screened": screened, "excluded": excluded, "included": included},
                    "message": f"PRISMA flow mismatch (dropped candidates): {screened} - {excluded} != {included}.",
                }
            )

    has_synthesis_key = any(isinstance(container.get(k), list) for k in SYNTHESIS_COLLECTIONS)
    if included is not None and has_synthesis_key and included != len(synthesis_records):
        issues.append(
            {
                "code": "prisma_flow_mismatch",
                "equation": "prisma_flow.included == len(final_synthesis)",
                "values": {"prisma_included": included, "synthesis_count": len(synthesis_records)},
                "message": f"PRISMA included count ({included}) disagrees with synthesis record count ({len(synthesis_records)}).",
            }
        )


def _resolve_json_pointer(doc: Any, pointer: str) -> tuple[bool, str]:
    if pointer == "" or pointer == "/":
        return True, ""
    if not pointer.startswith("/"):
        return False, f"JSON pointer must start with '/': {pointer!r}"
    cur = doc
    for raw_seg in pointer.split("/")[1:]:
        seg = raw_seg.replace("~1", "/").replace("~0", "~")
        if isinstance(cur, dict):
            if seg not in cur:
                return False, f"Missing object key {seg!r} in pointer {pointer!r}"
            cur = cur[seg]
        elif isinstance(cur, list):
            if not seg.isdigit():
                return False, f"Non-integer list index {seg!r} in pointer {pointer!r}"
            idx = int(seg)
            if idx < 0 or idx >= len(cur):
                return False, f"List index {idx} out of range (len={len(cur)}) in pointer {pointer!r}"
            cur = cur[idx]
        else:
            return False, f"Cannot traverse into {type(cur).__name__} at segment {seg!r}"
    return True, ""


def _resolve_pointer_path(fpath_str: str, base_dir: Path | None) -> Path | None:
    p = Path(fpath_str)
    if p.is_absolute():
        return p.resolve() if p.is_file() else None
    if base_dir is not None:
        cand = (base_dir / p).resolve()
        if cand.is_file():
            return cand
    return None


def _validate_single_evidence_pointer(
    pointer: str,
    location: str,
    violations: list[dict[str, Any]],
    base_dir: Path | None,
    file_line_cache: dict[Path, int],
    json_cache: dict[Path, Any],
) -> None:
    text = pointer.strip()
    if not text or re.match(r"^(?:https?://|doi:|pmid:|arxiv:)", text, flags=re.IGNORECASE):
        return

    # 1. Explicit 1-based line pointers: path:L12, path:L12-L15, path#L12-L15
    line_match = re.match(
        r"^(?P<fpath>[^:#\s][^:#]*?)(?:[:#]L(?P<start>\d+)(?:\s*-\s*L?(?P<end>\d+))?)$",
        text,
    )
    if line_match and ("." in line_match.group("fpath") or "/" in line_match.group("fpath")):
        fpath_str = line_match.group("fpath").strip()
        start = int(line_match.group("start"))
        end = int(line_match.group("end")) if line_match.group("end") is not None else start
        if start <= 0 or end <= 0:
            violations.append(
                {
                    "code": "zero_based_line_pointer",
                    "location": location,
                    "pointer": text,
                    "message": "Evidence line offsets must be 1-based (L1..LN), never L0.",
                }
            )
            return
        if end < start:
            violations.append(
                {
                    "code": "inverted_line_range",
                    "location": location,
                    "pointer": text,
                    "message": f"Evidence line range is inverted (L{start}-L{end}).",
                }
            )
            return
        resolved = _resolve_pointer_path(fpath_str, base_dir)
        if resolved is not None:
            if resolved not in file_line_cache:
                file_line_cache[resolved] = len(_read_text_any(resolved).splitlines())
            total_lines = file_line_cache[resolved]
            if start > total_lines or end > total_lines:
                violations.append(
                    {
                        "code": "evidence_line_out_of_bounds",
                        "location": location,
                        "pointer": text,
                        "total_lines": total_lines,
                        "message": f"Evidence line range L{start}-L{end} exceeds file length ({total_lines} lines).",
                    }
                )
        return

    # 2. RFC 6901 JSON pointers (only verified when target file actually exists)
    if "#/" in text:
        fpath_str, jptr = text.split("#", 1)
        resolved = _resolve_pointer_path(fpath_str.strip(), base_dir)
        if resolved is not None:
            if resolved not in json_cache:
                try:
                    json_cache[resolved] = json.loads(_read_text_any(resolved))
                except json.JSONDecodeError as exc:
                    violations.append(
                        {
                            "code": "invalid_evidence_json",
                            "location": location,
                            "pointer": text,
                            "message": f"Referenced JSON file is not valid JSON: {exc}",
                        }
                    )
                    return
            ok, err = _resolve_json_pointer(json_cache[resolved], jptr)
            if not ok:
                violations.append(
                    {
                        "code": "invalid_json_pointer",
                        "location": location,
                        "pointer": text,
                        "message": err,
                    }
                )


def _check_evidence_pointers(
    obj: Any,
    violations: list[dict[str, Any]],
    base_dir: Path | None = None,
) -> None:
    file_line_cache: dict[Path, int] = {}
    json_cache: dict[Path, Any] = {}

    def walk(node: Any, path: str) -> None:
        if isinstance(node, dict):
            for k, v in node.items():
                child_path = f"{path}.{k}" if path else k
                if k in EVIDENCE_KEYS:
                    if isinstance(v, str):
                        _validate_single_evidence_pointer(
                            v, child_path, violations, base_dir, file_line_cache, json_cache
                        )
                    elif isinstance(v, list):
                        for i, item in enumerate(v):
                            if isinstance(item, str):
                                _validate_single_evidence_pointer(
                                    item, f"{child_path}[{i}]", violations, base_dir, file_line_cache, json_cache
                                )
                            else:
                                walk(item, f"{child_path}[{i}]")
                    else:
                        walk(v, child_path)
                else:
                    walk(v, child_path)
        elif isinstance(node, list):
            for i, item in enumerate(node):
                walk(item, f"{path}[{i}]")

    walk(obj, "")


def _check_temporal_batches(container: dict[str, Any], violations: list[dict[str, Any]]) -> None:
    """Verify temporal ordering and non-backfill invariants across batch snapshots when present."""
    batches = container.get("batches")
    if not isinstance(batches, list) or not batches:
        return

    prev_ts: str | None = None
    prev_order: int | None = None
    confirmed_so_far: set[str] = set()
    revoked_since_confirm: set[str] = set()

    for idx, batch in enumerate(batches):
        if not isinstance(batch, dict):
            continue
        batch_id = str(batch.get("id") or batch.get("batch_id") or f"batch[{idx}]")

        ts = batch.get("timestamp")
        if isinstance(ts, str) and ts.strip():
            if prev_ts is not None and ts.strip() < prev_ts:
                violations.append(
                    {
                        "code": "non_monotonic_batch_order",
                        "location": f"batches[{idx}]",
                        "batch_id": batch_id,
                        "message": f"Batch timestamp {ts!r} precedes earlier batch timestamp {prev_ts!r}.",
                    }
                )
            prev_ts = ts.strip()

        order = batch.get("order")
        if isinstance(order, int) and not isinstance(order, bool):
            if prev_order is not None and order < prev_order:
                violations.append(
                    {
                        "code": "non_monotonic_batch_order",
                        "location": f"batches[{idx}]",
                        "batch_id": batch_id,
                        "message": f"Batch order {order} precedes earlier batch order {prev_order}.",
                    }
                )
            prev_order = order

        confirmed_ids = set(_extract_name_list(batch.get("confirmed_reference_ids")))
        pending_ids = set(
            _extract_name_list(batch.get("identity_pending_reference_ids") or batch.get("pending_reference_ids"))
        )
        newly_confirmed = set(_extract_name_list(batch.get("newly_confirmed_reference_ids")))
        revoked_ids = set(_extract_name_list(batch.get("revoked_reference_ids")))

        overlap = sorted(confirmed_ids & pending_ids)
        if overlap:
            violations.append(
                {
                    "code": "contradictory_batch_state",
                    "location": f"batches[{idx}]",
                    "batch_id": batch_id,
                    "items": overlap,
                    "message": "Reference IDs cannot be simultaneously confirmed and pending in the same batch.",
                }
            )

        backfilled = sorted((newly_confirmed & confirmed_so_far) - revoked_since_confirm)
        if backfilled:
            violations.append(
                {
                    "code": "temporal_backfill_violation",
                    "location": f"batches[{idx}]",
                    "batch_id": batch_id,
                    "items": backfilled,
                    "message": "Earlier batch snapshot already confirmed IDs reported as newly_confirmed later (no retroactive backfill).",
                }
            )

        revoked_since_confirm.update(revoked_ids)
        revoked_since_confirm.difference_update(confirmed_ids)
        confirmed_so_far.update(confirmed_ids)


def verify_coverage(
    plan: dict[str, Any], results: dict[str, Any], base_dir: Path | None = None
) -> dict[str, Any]:
    if not isinstance(plan, dict) or not isinstance(results, dict):
        raise ValueError("Both plan and results must be JSON objects")

    required_queries = _extract_name_list(plan.get("required_queries"))
    required_facets = _extract_name_list(plan.get("required_facets"))
    inclusion_criteria = _extract_name_list(plan.get("inclusion_criteria"))
    exclusion_criteria = _extract_name_list(plan.get("exclusion_criteria"))
    required_criteria = inclusion_criteria + exclusion_criteria

    executed_queries = results.get("queries")
    if not isinstance(executed_queries, list):
        executed_queries = []

    executed_query_ids: set[str] = set()
    covered_facets: set[str] = set()
    zero_hit_queries: list[dict[str, Any]] = []
    failed_queries: list[dict[str, Any]] = []
    issues: list[dict[str, Any]] = []
    warnings: list[dict[str, Any]] = []

    for q in executed_queries:
        if not isinstance(q, dict):
            continue
        qid = str(q.get("id") or q.get("query_id") or "").strip()
        if qid:
            executed_query_ids.add(qid)
        for facet in _extract_name_list(q.get("facets")):
            covered_facets.add(facet)
        if isinstance(q.get("facet"), str) and q["facet"].strip():
            covered_facets.add(q["facet"].strip())

        http_code = q.get("http_status") if isinstance(q.get("http_status"), int) else q.get("status_code")
        q_status = str(q.get("status") or "").strip().lower()
        q_records = q.get("records")
        is_unobserved_http = isinstance(http_code, int) and http_code in (401, 403)
        if is_unobserved_http or q.get("timed_out") is True or q_status == "unobserved":
            if q_status in HEALTHY_QUERY_STATUSES:
                issues.append(
                    {
                        "code": "dishonest_unobserved_status",
                        "query_id": qid or "<unnamed>",
                        "message": f"Query with http_status={http_code}/timeout cannot declare status={q_status!r}.",
                    }
                )
            if isinstance(q_records, list) and len(q_records) > 0:
                issues.append(
                    {
                        "code": "unobserved_query_has_records",
                        "query_id": qid or "<unnamed>",
                        "message": "Unobserved/401/403/timeout query must not carry candidate records.",
                    }
                )

        degraded, reasons = _is_degraded_item(q)
        if degraded:
            failed_queries.append(
                {
                    "query_id": qid or "<unnamed>",
                    "source": q.get("source") or q.get("database"),
                    "status": q.get("status"),
                    "reasons": reasons,
                }
            )
        else:
            hit_count = q.get("hit_count")
            is_zero = (isinstance(hit_count, int) and hit_count == 0) or (
                isinstance(q_records, list) and len(q_records) == 0
            )
            if is_zero:
                zero_hit_queries.append(
                    {
                        "query_id": qid or "<unnamed>",
                        "source": q.get("source") or q.get("database"),
                        "query": q.get("query"),
                        "status": q.get("status"),
                    }
                )

    for facet in _extract_name_list(results.get("covered_facets")):
        covered_facets.add(facet)

    accounted_criteria: set[str] = set()
    criteria_checks = results.get("criteria_checks")
    if isinstance(criteria_checks, dict):
        for k, v in criteria_checks.items():
            if v is not None and v is not False:
                accounted_criteria.add(str(k).strip())
    elif isinstance(criteria_checks, list):
        accounted_criteria.update(_extract_name_list(criteria_checks))

    for list_key in ("inclusion_criteria_checked", "exclusion_criteria_checked"):
        accounted_criteria.update(_extract_name_list(results.get(list_key)))

    missing_queries = [q for q in required_queries if q not in executed_query_ids]
    missing_facets = [f for f in required_facets if f not in covered_facets]
    missing_criteria = [c for c in required_criteria if c not in accounted_criteria]

    excluded_tokens: set[str] = set()
    for raw_excl in list(plan.get("excluded_ids") or []) + list(results.get("excluded_ids") or []):
        if isinstance(raw_excl, str) and raw_excl.strip():
            excluded_tokens.add(raw_excl.strip().casefold())
            d = canonical_doi(raw_excl)
            if d:
                excluded_tokens.add(d)
                excluded_tokens.add(f"doi:{d}")

    for entry in results.get("screening_log") or []:
        if not isinstance(entry, dict):
            continue
        decision = str(entry.get("decision") or entry.get("status") or "").strip().lower()
        if (
            entry.get("excluded") is True
            or entry.get("retracted") is True
            or decision in ("excluded", "rejected", "retracted")
        ):
            excluded_tokens.update(_collect_record_tokens(entry))

    synthesis_records = _get_synthesis_records(results)
    cutoff_date, cutoff_label = _extract_cutoff_date(plan)
    if cutoff_date is None:
        cutoff_date, cutoff_label = _extract_cutoff_date(results)

    leaked_records = _check_synthesis_integrity(
        synthesis_records, excluded_tokens, cutoff_date, cutoff_label, issues
    )

    if missing_queries:
        issues.append({"code": "missing_required_queries", "items": missing_queries})
    if missing_facets:
        issues.append({"code": "missing_required_facets", "items": missing_facets})
    if missing_criteria:
        issues.append({"code": "missing_criteria_accounting", "items": missing_criteria})
    if leaked_records:
        issues.append({"code": "excluded_or_unverified_leak", "count": len(leaked_records)})

    declared_status = str(results.get("status") or "").strip().lower()
    if failed_queries and declared_status == "complete":
        issues.append(
            {
                "code": "dishonest_complete_status",
                "message": "results.status is 'complete' despite failed/degraded queries",
                "failed_query_ids": [fq["query_id"] for fq in failed_queries],
            }
        )

    if failed_queries and "incomplete_queries" in results and isinstance(results["incomplete_queries"], list):
        reported_incomplete = {str(x).strip() for x in results["incomplete_queries"]}
        unreported = [fq["query_id"] for fq in failed_queries if fq["query_id"] not in reported_incomplete]
        if unreported:
            issues.append({"code": "unreported_failed_queries", "items": unreported})

    _check_prisma_flow(results, synthesis_records, issues)
    _check_evidence_pointers(results, issues, base_dir=base_dir)
    _check_temporal_batches(results, issues)
    _check_soft_warnings(results, warnings)
    _check_r11_coverage_disclosures(results, warnings)

    ok = len(issues) == 0
    return {
        "ok": ok,
        "command": "verify-coverage",
        "case_id": results.get("case_id") or plan.get("case_id"),
        "recommended_status": "partial" if failed_queries else "complete",
        "missing_queries": missing_queries,
        "missing_facets": missing_facets,
        "missing_criteria": missing_criteria,
        "zero_hit_queries": zero_hit_queries,
        "failed_queries": failed_queries,
        "leaked_records": leaked_records,
        "issues": issues,
        "warnings": warnings,
    }


def _validate_uncertainties_contract_friendly(
    result: dict[str, Any], missing_fields: list[str], violations: list[dict[str, Any]]
) -> None:
    """Accept uncertainties/uncertainty in any native output_contract shape (str, list[str], list[dict])."""
    uncertainties = result.get("uncertainties")
    if uncertainties is None and "uncertainty" in result:
        uncertainties = result.get("uncertainty")

    if uncertainties is None:
        missing_fields.append("uncertainties")
        violations.append(
            {
                "code": "missing_uncertainties",
                "message": "uncertainties (or uncertainty) must be present and non-empty",
            }
        )
        return

    if isinstance(uncertainties, str):
        if not uncertainties.strip():
            violations.append({"code": "empty_uncertainties", "message": "uncertainties string cannot be empty"})
        return

    if isinstance(uncertainties, list):
        if len(uncertainties) == 0:
            violations.append({"code": "empty_uncertainties", "message": "uncertainties list cannot be empty"})
            return
        for idx, item in enumerate(uncertainties):
            if isinstance(item, str):
                if not item.strip():
                    violations.append(
                        {"code": "empty_uncertainty_item", "location": f"uncertainties[{idx}]", "message": "Empty uncertainty string"}
                    )
            elif isinstance(item, dict):
                if len(item) == 0:
                    violations.append(
                        {"code": "empty_uncertainty_item", "location": f"uncertainties[{idx}]", "message": "Empty uncertainty object"}
                    )
            else:
                violations.append(
                    {
                        "code": "invalid_uncertainty_item",
                        "location": f"uncertainties[{idx}]",
                        "message": f"Uncertainty item must be a non-empty string or object, got {type(item).__name__}",
                    }
                )
        return

    if isinstance(uncertainties, dict):
        if len(uncertainties) == 0:
            violations.append({"code": "empty_uncertainties", "message": "uncertainties object cannot be empty"})
        return

    violations.append(
        {
            "code": "invalid_uncertainties",
            "message": "uncertainties must be a non-empty string, list, or object",
        }
    )


def verify_result(result: dict[str, Any], base_dir: Path | None = None) -> dict[str, Any]:
    if not isinstance(result, dict):
        raise ValueError("Result must be a JSON object")

    missing_fields: list[str] = []
    violations: list[dict[str, Any]] = []
    warnings: list[dict[str, Any]] = []

    # 1. case_id
    case_id = result.get("case_id")
    if not isinstance(case_id, str) or not case_id.strip():
        missing_fields.append("case_id")
        violations.append({"code": "invalid_case_id", "message": "case_id must be a non-empty string"})

    # 2. status
    status = result.get("status")
    declared_status = status.strip().lower() if isinstance(status, str) else ""
    if not declared_status:
        missing_fields.append("status")
        violations.append({"code": "missing_status", "message": "status is required"})
    elif declared_status not in VALID_RESULT_STATUSES:
        violations.append(
            {
                "code": "invalid_status",
                "message": f"status must be one of {sorted(VALID_RESULT_STATUSES)}, got {status!r}",
            }
        )

    # 3. sources (accepts non-empty list[str|dict] OR non-empty dict to stay native-contract friendly)
    sources = result.get("sources")
    if sources is None:
        missing_fields.append("sources")
        violations.append({"code": "missing_sources", "message": "sources must be present and non-empty"})
    elif isinstance(sources, list):
        if len(sources) == 0:
            violations.append({"code": "empty_sources", "message": "sources list cannot be empty"})
    elif isinstance(sources, dict):
        if len(sources) == 0:
            violations.append({"code": "empty_sources", "message": "sources object cannot be empty"})
    else:
        violations.append({"code": "invalid_sources", "message": "sources must be a non-empty list or object"})

    # 4. contract-friendly uncertainties
    _validate_uncertainties_contract_friendly(result, missing_fields, violations)

    # 5. Detect failed / rate-limited / timed-out / 401/403 endpoints
    degraded_endpoints: list[dict[str, Any]] = []

    def inspect_collection(field_name: str, items: Any) -> None:
        if not isinstance(items, list):
            return
        for idx, item in enumerate(items):
            if not isinstance(item, dict):
                continue
            degraded, reasons = _is_degraded_item(item)
            if degraded:
                degraded_endpoints.append(
                    {
                        "location": f"{field_name}[{idx}]",
                        "name": item.get("id") or item.get("query_id") or item.get("source") or item.get("database") or f"item_{idx}",
                        "reasons": reasons,
                    }
                )

    for col in ("sources", "queries", "databases", "endpoints", "source_status", "failed_queries"):
        inspect_collection(col, result.get(col))

    incomplete_queries = result.get("incomplete_queries")
    if isinstance(incomplete_queries, list) and len(incomplete_queries) > 0:
        degraded_endpoints.append(
            {
                "location": "incomplete_queries",
                "name": "incomplete_queries",
                "reasons": [f"count={len(incomplete_queries)}"],
            }
        )

    for bool_flag in ("has_failed_queries", "has_rate_limit", "has_timeout", "degraded"):
        if result.get(bool_flag) is True:
            degraded_endpoints.append(
                {
                    "location": bool_flag,
                    "name": bool_flag,
                    "reasons": [f"{bool_flag}=true"],
                }
            )

    enforced_status = "partial" if degraded_endpoints else (declared_status or "complete")
    if degraded_endpoints and declared_status == "complete":
        violations.append(
            {
                "code": "partial_status_required",
                "message": "Result declares status='complete' despite failed, rate-limited, timed-out, or permission-denied sources/queries; status must be 'partial'.",
                "degraded_endpoints": degraded_endpoints,
            }
        )

    # 6. Scientific integrity checks on synthesis, PRISMA flow, cutoffs, evidence pointers, temporal batches
    excluded_tokens: set[str] = set()
    for raw_excl in list(result.get("excluded_ids") or []):
        if isinstance(raw_excl, str) and raw_excl.strip():
            excluded_tokens.add(raw_excl.strip().casefold())
            d = canonical_doi(raw_excl)
            if d:
                excluded_tokens.add(d)
                excluded_tokens.add(f"doi:{d}")
    for entry in result.get("screening_log") or []:
        if not isinstance(entry, dict):
            continue
        decision = str(entry.get("decision") or entry.get("status") or "").strip().lower()
        if entry.get("excluded") is True or entry.get("retracted") is True or decision in ("excluded", "rejected", "retracted"):
            excluded_tokens.update(_collect_record_tokens(entry))

    synthesis_records = _get_synthesis_records(result)
    cutoff_date, cutoff_label = _extract_cutoff_date(result)
    leaked_records = _check_synthesis_integrity(
        synthesis_records, excluded_tokens, cutoff_date, cutoff_label, violations
    )
    if leaked_records:
        violations.append({"code": "excluded_or_unverified_leak", "count": len(leaked_records), "leaked_records": leaked_records})

    _check_prisma_flow(result, synthesis_records, violations)
    _check_evidence_pointers(result, violations, base_dir=base_dir)
    _check_temporal_batches(result, violations)
    _check_soft_warnings(result, warnings)
    _check_r11_result_disclosures(result, warnings)

    ok = len(violations) == 0
    return {
        "ok": ok,
        "command": "verify-result",
        "case_id": case_id if isinstance(case_id, str) else None,
        "declared_status": declared_status or None,
        "enforced_status": enforced_status,
        "missing_fields": missing_fields,
        "degraded_endpoints": degraded_endpoints,
        "violations": violations,
        "warnings": warnings,
    }


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="search_audit.py",
        description="Deterministic, contract-friendly search/retrieval deduplication, coverage, and result auditor (r11).",
    )
    subparsers = parser.add_subparsers(dest="command", required=True)

    p_dedup = subparsers.add_parser(
        "dedup-records",
        help="Deduplicate records across DOI/PMID/arXiv/title+year with preprint-journal & metadata conflict flags.",
    )
    p_dedup.add_argument("--records", required=True, type=Path, help="Path to input records JSON.")
    p_dedup.add_argument("--output", type=Path, default=None, help="Optional path to write output JSON.")
    p_dedup.add_argument("--strict", action="store_true", help="Return non-zero when ok is false (default is non-blocking exit 0).")

    p_cov = subparsers.add_parser(
        "verify-coverage",
        help="Verify plan queries/facets/criteria, PRISMA flow, cutoff compliance, preprint-journal dupes & leaks.",
    )
    p_cov.add_argument("--plan", required=True, type=Path, help="Path to search plan JSON.")
    p_cov.add_argument("--results", required=True, type=Path, help="Path to search results JSON.")
    p_cov.add_argument("--base-dir", type=Path, default=None, help="Optional base directory to resolve relative evidence pointers.")
    p_cov.add_argument("--output", type=Path, default=None, help="Optional path to write output JSON.")
    p_cov.add_argument("--strict", action="store_true", help="Return non-zero when ok is false (default is non-blocking exit 0).")

    p_res = subparsers.add_parser(
        "verify-result",
        help="Validate result.json integrity (contract-friendly shapes, honest partial status, PRISMA flow, leaks, cutoffs).",
    )
    p_res.add_argument("--result", required=True, type=Path, help="Path to result.json.")
    p_res.add_argument("--base-dir", type=Path, default=None, help="Optional base directory to resolve relative evidence pointers.")
    p_res.add_argument("--output", type=Path, default=None, help="Optional path to write output JSON.")
    p_res.add_argument("--strict", action="store_true", help="Return non-zero when ok is false (default is non-blocking exit 0).")

    return parser


def main(argv: list[str] | None = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)
    try:
        if args.command == "dedup-records":
            payload = dedup_records(load_json(args.records))
        elif args.command == "verify-coverage":
            payload = verify_coverage(load_json(args.plan), load_json(args.results), base_dir=args.base_dir)
        elif args.command == "verify-result":
            payload = verify_result(load_json(args.result), base_dir=args.base_dir)
        else:
            parser.error(f"Unknown command: {args.command}")
            return 2
    except Exception as exc:
        err_payload = {
            "ok": False,
            "command": getattr(args, "command", None),
            "error": str(exc),
            "warnings": [],
        }
        write_output(err_payload, getattr(args, "output", None))
        return 2 if getattr(args, "strict", False) else 0

    write_output(payload, args.output)
    if getattr(args, "strict", False) and not payload.get("ok"):
        return 1
    return 0




# --- real-scenario robustness (added 2026-12-09): encoding fallback for input text -------------
# UTF-8 is tried first, so every input that decoded before decodes to the identical string.
# Only when UTF-8 fails do we fall back to the encodings common in Chinese research files.
def _read_text_any(path, encoding="utf-8"):
    import io as _io
    raw = _io.open(path, "rb").read()
    try:
        return raw.decode("utf-8")
    except UnicodeDecodeError:
        pass
    for enc in ("gb18030", "cp1252", "latin-1"):
        try:
            return raw.decode(enc)
        except UnicodeDecodeError:
            continue
    return raw.decode("utf-8", errors="replace")


def _open_any(path, encoding="utf-8"):
    import io as _io
    return _io.StringIO(_read_text_any(path))
# --- end encoding fallback -------------------------------------------------------------------

if __name__ == "__main__":
    raise SystemExit(main())
