#!/usr/bin/env python3
"""Deterministic search and retrieval audit tooling (pure Python 3 stdlib, r9).

Subcommands:
  dedup-records   --records <json> [--output <json>]
  verify-coverage --plan <json> --results <json> [--base-dir <dir>] [--output <json>]
  verify-result   --result <json> [--base-dir <dir>] [--output <json>]
"""

from __future__ import annotations

import argparse
from collections import defaultdict
import hashlib
import json
from pathlib import Path
import re
import sys
import unicodedata
from typing import Any
from urllib.parse import parse_qs, unquote, urlsplit


VALID_RESULT_STATUSES = {"complete", "partial", "failed", "blocked"}
VALID_UNCERTAINTY_SEVERITIES = {"low", "medium", "high", "critical"}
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
    "partial",
    "blocked",
    "unavailable",
    "denied",
    "forbidden",
    "unauthorized",
}
DEGRADED_KEYWORDS = (
    "timeout",
    "timed out",
    "timed_out",
    "rate limit",
    "rate-limit",
    "rate_limit",
    "throttl",
    "429",
    "503",
    "504",
    "502",
    "403",
    "401",
    "failed",
    "error",
    "unobserved",
)
LEAK_IDENTITY_STATUSES = {
    "excluded_version",
    "conflicting_doi",
    "conflicting_identifier",
    "pending_identity",
    "identity_pending",
}
EVIDENCE_KEYS = {
    "evidence",
    "evidence_pointer",
    "evidence_pointers",
    "source_pointer",
    "line_pointer",
}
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


def canonical_doi(raw: Any) -> str:
    """Canonicalize DOI strings, decoding URL percent-encoding and stripping browser fragments/queries."""
    if raw is None:
        return ""
    text = str(raw).strip()
    if not text:
        return ""

    # 1. Strip browser fragment (#...) separately so it never corrupts the DOI suffix
    if "#" in text:
        text = text.split("#", 1)[0].strip()

    # 2. Extract DOI from resolver/proxy URLs if present (query ?doi=... or path)
    if re.match(r"^https?://", text, flags=re.IGNORECASE):
        parsed = urlsplit(text)
        qs = parse_qs(parsed.query)
        if "doi" in qs and qs["doi"]:
            text = qs["doi"][0].strip()
        else:
            text = parsed.path.lstrip("/")
    else:
        # Strip inline query parameters if present on non-URL DOI strings
        if "?" in text:
            text = text.split("?", 1)[0].strip()

    # 3. Decode percent-encoding (up to 2 passes for double-encoded proxy URLs)
    for _ in range(2):
        decoded = unquote(text)
        if decoded == text:
            break
        text = decoded

    # 4. Strip doi: prefix or leading path segments before 10.<registrant>/
    cleaned = re.sub(
        r"^(?:https?://(?:dx\.)?doi\.org/|doi:\s*)", "", text, flags=re.IGNORECASE
    ).strip()
    if not re.match(r"^10\.\d{4,9}/", cleaned):
        match = re.search(r"(10\.\d{4,9}/\S+)", cleaned)
        if match:
            cleaned = match.group(1)

    cleaned = cleaned.rstrip(".,;)")
    cleaned = cleaned.casefold()
    if re.fullmatch(r"10\.\d{4,9}/\S+", cleaned):
        return cleaned
    return ""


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
    if re.fullmatch(r"\d+", cleaned):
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
    cleaned = cleaned.casefold()
    if re.fullmatch(r"(?:\d{4}\.\d{4,5}|[a-z\-]+(?:\.[a-z\-]+)?/\d{7})", cleaned):
        return cleaned
    return ""


def normalize_text(raw: Any) -> str:
    if raw is None:
        return ""
    value = unicodedata.normalize("NFKC", str(raw)).casefold()
    return " ".join(re.findall(r"[^\W_]+", value))


def canonical_year(raw: Any) -> int | None:
    """Parse publication year as a consistent integer (never a string)."""
    if raw is None or isinstance(raw, bool):
        return None
    if isinstance(raw, int):
        return raw if 1800 <= raw <= 2099 else None
    match = re.search(r"\b(1[89]\d{2}|20\d{2})\b", str(raw))
    return int(match.group(1)) if match else None


def extract_author_norm(record: dict[str, Any]) -> tuple[str, str]:
    """Return (normalized_author_for_comparison, display_author)."""
    raw_author = record.get("author")
    raw_authors = record.get("authors")
    display = ""
    if isinstance(raw_author, str) and raw_author.strip():
        display = raw_author.strip()
    elif isinstance(raw_authors, list) and raw_authors:
        first = raw_authors[0]
        if isinstance(first, dict):
            display = str(first.get("family") or first.get("name") or "").strip()
        else:
            display = str(first).strip()
    elif isinstance(raw_authors, str) and raw_authors.strip():
        display = raw_authors.split(";")[0].split(",")[0].strip()

    if not display:
        return "", ""
    if "," in display:
        surname = display.split(",", 1)[0].strip()
    else:
        parts = [p for p in re.split(r"\s+", display) if p]
        surname = parts[-1] if parts else display
    return normalize_text(surname), display


def extract_venue_norm(record: dict[str, Any]) -> tuple[str, str]:
    for key in ("venue", "journal", "container_title", "source_venue"):
        val = record.get(key)
        if isinstance(val, str) and val.strip():
            return normalize_text(val), val.strip()
    return "", ""


def extract_identifiers(record: dict[str, Any]) -> dict[str, str]:
    return {
        "doi": canonical_doi(record.get("doi")),
        "pmid": canonical_pmid(record.get("pmid")),
        "arxiv_id": canonical_arxiv(record.get("arxiv_id") or record.get("arxiv")),
    }


def load_json(path: Path) -> Any:
    return json.loads(path.read_text(encoding="utf-8"))


def emit_json(payload: dict[str, Any], output_path: Path | None) -> None:
    rendered = json.dumps(payload, ensure_ascii=False, indent=2) + "\n"
    if output_path is not None:
        output_path.parent.mkdir(parents=True, exist_ok=True)
        output_path.write_text(rendered, encoding="utf-8")
    sys.stdout.write(rendered)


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


def _ids_conflict(id_a: dict[str, str], id_b: dict[str, str]) -> list[str]:
    conflicts = []
    for field in ("doi", "pmid", "arxiv_id"):
        if id_a[field] and id_b[field] and id_a[field] != id_b[field]:
            conflicts.append(field)
    return conflicts


def dedup_records(raw_data: Any) -> dict[str, Any]:
    if isinstance(raw_data, dict):
        raw_records = raw_data.get("records")
    else:
        raw_records = raw_data
    if not isinstance(raw_records, list):
        raise ValueError("Input must be a JSON list of records or an object containing a 'records' list")

    n = len(raw_records)
    uf = UnionFind(n)
    parsed: list[dict[str, Any]] = []
    by_exact_id: dict[tuple[str, str], list[int]] = defaultdict(list)
    by_title_year: dict[tuple[str, int], list[int]] = defaultdict(list)

    for idx, rec in enumerate(raw_records):
        if not isinstance(rec, dict):
            raise ValueError(f"Record at index {idx} must be a JSON object")
        ids = extract_identifiers(rec)
        title_norm = normalize_text(rec.get("title"))
        year_norm = canonical_year(rec.get("year"))
        author_norm, author_display = extract_author_norm(rec)
        venue_norm, venue_display = extract_venue_norm(rec)
        entry = {
            "index": idx,
            "record": rec,
            "ids": ids,
            "title_norm": title_norm,
            "year_norm": year_norm,
            "author_norm": author_norm,
            "author_display": author_display,
            "venue_norm": venue_norm,
            "venue_display": venue_display,
        }
        parsed.append(entry)
        for field in ("doi", "pmid", "arxiv_id"):
            if ids[field]:
                by_exact_id[(field, ids[field])].append(idx)
        if title_norm and year_norm is not None:
            by_title_year[(title_norm, year_norm)].append(idx)

    # 1. Merge on exact canonical identifiers (DOI, PMID, arXiv ID)
    for indices in by_exact_id.values():
        first = indices[0]
        for other in indices[1:]:
            uf.union(first, other)

    # 2. Merge on normalized title+year ONLY when identifiers do not conflict
    identifier_conflict_pairs: list[dict[str, Any]] = []
    seen_conflict_pairs: set[tuple[int, int]] = set()
    for (title_norm, year_norm), indices in sorted(by_title_year.items()):
        if len(indices) < 2:
            continue
        for i_pos in range(len(indices)):
            for j_pos in range(i_pos + 1, len(indices)):
                i_idx, j_idx = indices[i_pos], indices[j_pos]
                conflicts = _ids_conflict(parsed[i_idx]["ids"], parsed[j_idx]["ids"])
                if conflicts:
                    pair = (min(i_idx, j_idx), max(i_idx, j_idx))
                    if pair not in seen_conflict_pairs:
                        seen_conflict_pairs.add(pair)
                        identifier_conflict_pairs.append(
                            {
                                "record_indices": list(pair),
                                "title_norm": title_norm,
                                "year": year_norm,
                                "conflicting_id_fields": conflicts,
                                "identifiers_a": parsed[pair[0]]["ids"],
                                "identifiers_b": parsed[pair[1]]["ids"],
                                "reason": "same_title_year_with_distinct_identifiers",
                            }
                        )
                else:
                    uf.union(i_idx, j_idx)

    clusters: dict[int, list[int]] = defaultdict(list)
    for idx in range(n):
        clusters[uf.find(idx)].append(idx)

    deduped_records: list[dict[str, Any]] = []
    conflict_cluster_count = 0

    for root in sorted(clusters.keys()):
        member_indices = clusters[root]
        members = [parsed[i] for i in member_indices]

        dois = sorted({m["ids"]["doi"] for m in members if m["ids"]["doi"]})
        pmids = sorted({m["ids"]["pmid"] for m in members if m["ids"]["pmid"]})
        arxivs = sorted({m["ids"]["arxiv_id"] for m in members if m["ids"]["arxiv_id"]})

        match_keys: list[str] = []
        for d in dois:
            match_keys.append(f"doi:{d}")
        for p in pmids:
            match_keys.append(f"pmid:{p}")
        for a in arxivs:
            match_keys.append(f"arxiv:{a}")
        title_years = sorted(
            {
                f"{m['title_norm']}|{m['year_norm']}"
                for m in members
                if m["title_norm"] and m["year_norm"] is not None
            }
        )
        for ty in title_years:
            match_keys.append(f"title_year:{ty}")

        if dois:
            canonical_id = f"doi:{dois[0]}"
        elif pmids:
            canonical_id = f"pmid:{pmids[0]}"
        elif arxivs:
            canonical_id = f"arxiv:{arxivs[0]}"
        elif title_years:
            digest = hashlib.sha256(title_years[0].encode("utf-8")).hexdigest()[:12]
            canonical_id = f"title_year:{digest}"
        else:
            canonical_id = f"record:{root}"

        provenance: list[dict[str, Any]] = []
        sources_set: set[str] = set()
        for m in members:
            rec = m["record"]
            src = str(rec.get("source") or rec.get("database") or "unknown").strip() or "unknown"
            sources_set.add(src)
            prov_item: dict[str, Any] = {
                "record_index": m["index"],
                "record_id": rec.get("id") or rec.get("record_id"),
                "source": src,
                "query_id": rec.get("query_id"),
                "year": m["year_norm"],
                "evidence": rec.get("evidence") or rec.get("url"),
                "raw_identifiers": {
                    "doi": rec.get("doi"),
                    "pmid": rec.get("pmid"),
                    "arxiv_id": rec.get("arxiv_id") or rec.get("arxiv"),
                },
            }
            provenance.append(prov_item)

        metadata_conflicts: list[dict[str, Any]] = []

        # Year conflict (consistent integer values)
        year_non_empty = [
            (
                m["year_norm"],
                str(m["record"].get("source") or m["record"].get("database") or "unknown"),
            )
            for m in members
            if m["year_norm"] is not None
        ]
        distinct_years = sorted({y for y, _ in year_non_empty})
        if len(distinct_years) > 1:
            metadata_conflicts.append(
                {
                    "field": "year",
                    "normalized_values": distinct_years,
                    "observed": [{"source": s, "value": y} for y, s in year_non_empty],
                }
            )

        def check_text_field_conflict(field_name: str, values_by_src: list[tuple[str, str, str]]) -> None:
            non_empty = [(nv, dv, s) for nv, dv, s in values_by_src if nv]
            distinct_norms = sorted({nv for nv, _, _ in non_empty})
            if len(distinct_norms) > 1:
                metadata_conflicts.append(
                    {
                        "field": field_name,
                        "normalized_values": distinct_norms,
                        "observed": [{"source": s, "value": dv} for _, dv, s in non_empty],
                    }
                )

        check_text_field_conflict(
            "author",
            [
                (
                    m["author_norm"],
                    m["author_display"],
                    str(m["record"].get("source") or m["record"].get("database") or "unknown"),
                )
                for m in members
            ],
        )
        check_text_field_conflict(
            "venue",
            [
                (
                    m["venue_norm"],
                    m["venue_display"],
                    str(m["record"].get("source") or m["record"].get("database") or "unknown"),
                )
                for m in members
            ],
        )
        for id_field, id_vals in (("doi", dois), ("pmid", pmids), ("arxiv_id", arxivs)):
            if len(id_vals) > 1:
                metadata_conflicts.append(
                    {
                        "field": id_field,
                        "normalized_values": id_vals,
                        "observed": [
                            {
                                "source": str(
                                    m["record"].get("source") or m["record"].get("database") or "unknown"
                                ),
                                "value": m["ids"][id_field],
                            }
                            for m in members
                            if m["ids"][id_field]
                        ],
                    }
                )

        has_conflicts = bool(metadata_conflicts)
        if has_conflicts:
            conflict_cluster_count += 1

        rep_title = next((str(m["record"].get("title")).strip() for m in members if m["record"].get("title")), "")
        rep_year = next((m["year_norm"] for m in members if m["year_norm"] is not None), None)
        rep_author = next((m["author_display"] for m in members if m["author_display"]), "")
        rep_venue = next((m["venue_display"] for m in members if m["venue_display"]), "")

        deduped_records.append(
            {
                "canonical_id": canonical_id,
                "match_keys": match_keys,
                "identifiers": {
                    "doi": dois,
                    "pmid": pmids,
                    "arxiv_id": arxivs,
                },
                "title": rep_title,
                "year": rep_year,
                "author": rep_author,
                "venue": rep_venue,
                "sources": sorted(sources_set),
                "merged_count": len(members),
                "provenance": provenance,
                "has_metadata_conflicts": has_conflicts,
                "metadata_conflicts": metadata_conflicts,
                "verification_status": "verified_with_conflict" if has_conflicts else "unverified",
            }
        )

    return {
        "ok": True,
        "command": "dedup-records",
        "input_count": n,
        "unique_count": len(deduped_records),
        "duplicate_count": n - len(deduped_records),
        "conflict_cluster_count": conflict_cluster_count,
        "identifier_conflict_pairs": identifier_conflict_pairs,
        "records": deduped_records,
    }


def _extract_name_list(raw: Any) -> list[str]:
    if not raw:
        return []
    result: list[str] = []
    for item in raw:
        if isinstance(item, str) and item.strip():
            result.append(item.strip())
        elif isinstance(item, dict):
            val = item.get("id") or item.get("name") or item.get("criterion")
            if isinstance(val, str) and val.strip():
                result.append(val.strip())
    return result


def _is_degraded_item(item: dict[str, Any]) -> tuple[bool, list[str]]:
    reasons: list[str] = []
    status_val = str(item.get("status") or "").strip().lower()
    if status_val and status_val not in HEALTHY_QUERY_STATUSES:
        if status_val in DEGRADED_STATUS_TOKENS or any(kw in status_val for kw in DEGRADED_KEYWORDS):
            reasons.append(f"status={status_val}")
        else:
            reasons.append(f"non_complete_status={status_val}")

    for code_key in ("http_status", "status_code"):
        code = item.get(code_key)
        if isinstance(code, int) and code >= 400:
            reasons.append(f"{code_key}={code}")

    for flag_key in ("rate_limited", "timed_out", "timeout", "failed"):
        if item.get(flag_key) is True:
            reasons.append(f"{flag_key}=true")

    for err_key in ("error", "failure_reason", "error_message"):
        err_val = item.get(err_key)
        if isinstance(err_val, str) and err_val.strip():
            reasons.append(f"{err_key}={err_val.strip()}")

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


def _check_year_typing(container: dict[str, Any], violations: list[dict[str, Any]]) -> None:
    """Enforce consistent integer typing for all non-null 'year' fields across record & provenance lists."""
    def inspect_list(items: Any, path: str) -> None:
        if not isinstance(items, list):
            return
        for idx, item in enumerate(items):
            if not isinstance(item, dict):
                continue
            if "year" in item and item["year"] is not None:
                y = item["year"]
                if isinstance(y, bool) or not isinstance(y, int):
                    violations.append(
                        {
                            "code": "inconsistent_year_type",
                            "location": f"{path}[{idx}].year",
                            "expected": "int",
                            "actual_type": type(y).__name__,
                            "value": y,
                            "message": f"year must be an integer (or null), got {type(y).__name__} ({y!r})",
                        }
                    )
            if isinstance(item.get("provenance"), list):
                inspect_list(item["provenance"], f"{path}[{idx}].provenance")

    for col in YEAR_CHECK_COLLECTIONS:
        inspect_list(container.get(col), col)


def _check_conflict_verification(container: dict[str, Any], violations: list[dict[str, Any]]) -> None:
    """Reject ambiguous verified=true or verification_status='verified' when unresolved metadata conflicts exist."""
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
                violations.append(
                    {
                        "code": "ambiguous_verified_with_conflict",
                        "location": f"{col}[{idx}]",
                        "record_id": rec.get("id") or rec.get("record_id") or rec.get("canonical_id"),
                        "message": (
                            "Record has unresolved metadata conflicts; do not set verified=true or "
                            "verification_status='verified' (use verification_status='verified_with_conflict' "
                            "without verified=true, or set verified=false until resolved)."
                        ),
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


def _validate_single_evidence_pointer(
    pointer: str,
    location: str,
    violations: list[dict[str, Any]],
    base_dir: Path | None,
    file_line_cache: dict[Path, int],
    json_cache: dict[Path, Any],
) -> None:
    text = pointer.strip()
    if not text:
        return

    # 1. Check 1-based line pointers: path:L12, path:L12-L15, path#L12-L15, path:12, path:12-15
    line_match = re.match(
        r"^(?P<fpath>[^:#\s][^:#]*?)(?:[:#]L?(?P<start>\d+)(?:\s*-\s*L?(?P<end>\d+))?)$",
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
                    "message": "Evidence line offsets must be 1-based (L1..LN), never 0-based.",
                }
            )
            return
        if end < start:
            violations.append(
                {
                    "code": "inverted_line_range",
                    "location": location,
                    "pointer": text,
                    "message": f"Evidence line range is inverted ({start}..{end}).",
                }
            )
            return
        if base_dir is not None and not re.match(r"^https?://", fpath_str, flags=re.IGNORECASE):
            resolved = (base_dir / fpath_str).resolve()
            if resolved.is_file():
                if resolved not in file_line_cache:
                    file_line_cache[resolved] = len(resolved.read_text(encoding="utf-8").splitlines())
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

    # 2. Check RFC 6901 JSON pointers: path.json#/a/b/0
    if "#/" in text and base_dir is not None:
        fpath_str, jptr = text.split("#", 1)
        if not re.match(r"^https?://", fpath_str, flags=re.IGNORECASE):
            resolved = (base_dir / fpath_str.strip()).resolve()
            if resolved.is_file():
                if resolved not in json_cache:
                    try:
                        json_cache[resolved] = json.loads(resolved.read_text(encoding="utf-8"))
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

        # Monotonic timestamp / order check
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

        # Backfill detection: an ID listed as newly_confirmed in batch idx must NOT already be
        # confirmed in an earlier batch (unless revoked in between).
        backfilled = sorted((newly_confirmed & confirmed_so_far) - revoked_since_confirm)
        if backfilled:
            violations.append(
                {
                    "code": "temporal_backfill_violation",
                    "location": f"batches[{idx}]",
                    "batch_id": batch_id,
                    "items": backfilled,
                    "message": (
                        "Earlier batch snapshot already marked these IDs as confirmed even though they are "
                        "reported as newly_confirmed in a later batch (retroactive backfill prohibited)."
                    ),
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

    synthesis_records = (
        results.get("final_synthesis")
        if isinstance(results.get("final_synthesis"), list)
        else results.get("included_records")
        if isinstance(results.get("included_records"), list)
        else results.get("selected_records")
        if isinstance(results.get("selected_records"), list)
        else []
    )

    leaked_records: list[dict[str, Any]] = []
    for idx, rec in enumerate(synthesis_records):
        if not isinstance(rec, dict):
            continue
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
        if rec.get("verified") is False:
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
            issues.append(
                {
                    "code": "unreported_failed_queries",
                    "items": unreported,
                }
            )

    # r9 RSI checks: integer year typing, conflict-aware verification, evidence pointers, temporal batches
    _check_year_typing(results, issues)
    _check_conflict_verification(results, issues)
    _check_evidence_pointers(results, issues, base_dir=base_dir)
    _check_temporal_batches(results, issues)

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
    }


def _validate_uncertainties(uncertainties: Any, missing_fields: list[str], violations: list[dict[str, Any]]) -> None:
    if uncertainties is None:
        missing_fields.append("uncertainties")
        violations.append(
            {
                "code": "missing_uncertainties",
                "message": "uncertainties must be a non-empty list of structured objects {id, category, severity, affected_ids, description}",
            }
        )
        return

    if not isinstance(uncertainties, list):
        violations.append(
            {
                "code": "unstructured_uncertainties",
                "message": "uncertainties must be a non-empty list of structured objects {id, category, severity, affected_ids, description}, not a plain string or scalar",
            }
        )
        return

    if len(uncertainties) == 0:
        violations.append({"code": "empty_uncertainties", "message": "uncertainties list cannot be empty"})
        return

    for idx, item in enumerate(uncertainties):
        if not isinstance(item, dict):
            violations.append(
                {
                    "code": "unstructured_uncertainty_item",
                    "location": f"uncertainties[{idx}]",
                    "message": "Each uncertainty entry must be a structured object {id, category, severity, affected_ids, description}, not a plain string",
                }
            )
            continue

        bad_fields: list[str] = []
        if not isinstance(item.get("id"), str) or not item["id"].strip():
            bad_fields.append("id")
        if not isinstance(item.get("category"), str) or not item["category"].strip():
            bad_fields.append("category")
        sev = item.get("severity")
        if not isinstance(sev, str) or sev.strip().lower() not in VALID_UNCERTAINTY_SEVERITIES:
            bad_fields.append("severity")
        aff = item.get("affected_ids")
        if not isinstance(aff, list) or any(not isinstance(x, str) or not x.strip() for x in aff):
            bad_fields.append("affected_ids")
        if not isinstance(item.get("description"), str) or not item["description"].strip():
            bad_fields.append("description")

        if bad_fields:
            violations.append(
                {
                    "code": "invalid_uncertainty_schema",
                    "location": f"uncertainties[{idx}]",
                    "missing_or_invalid_fields": bad_fields,
                    "message": (
                        f"uncertainties[{idx}] failed structured schema check for fields: {', '.join(bad_fields)} "
                        "(required: id, category, severity in low|medium|high|critical, affected_ids list[str], description)"
                    ),
                }
            )


def verify_result(result: dict[str, Any], base_dir: Path | None = None) -> dict[str, Any]:
    if not isinstance(result, dict):
        raise ValueError("Result must be a JSON object")

    missing_fields: list[str] = []
    violations: list[dict[str, Any]] = []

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

    # 3. sources
    sources = result.get("sources")
    if sources is None:
        missing_fields.append("sources")
        violations.append({"code": "missing_sources", "message": "sources must be a non-empty list"})
    elif not isinstance(sources, list) or len(sources) == 0:
        violations.append({"code": "empty_sources", "message": "sources must be a non-empty list"})

    # 4. structured typed uncertainties
    _validate_uncertainties(result.get("uncertainties"), missing_fields, violations)

    # 5. Detect any failed / rate-limited / timed-out databases or endpoints
    degraded_endpoints: list[dict[str, Any]] = []

    def inspect_collection(field_name: str, items: Any) -> None:
        if not isinstance(items, list):
            return
        for idx, item in enumerate(items):
            if isinstance(item, dict):
                degraded, reasons = _is_degraded_item(item)
                if degraded:
                    degraded_endpoints.append(
                        {
                            "location": f"{field_name}[{idx}]",
                            "name": item.get("id") or item.get("source") or item.get("database") or item.get("endpoint") or item.get("name"),
                            "reasons": reasons,
                        }
                    )
            elif isinstance(item, str) and field_name in ("incomplete_queries", "failed_queries", "errors"):
                if item.strip():
                    degraded_endpoints.append(
                        {
                            "location": f"{field_name}[{idx}]",
                            "name": item.strip(),
                            "reasons": [f"listed_in_{field_name}"],
                        }
                    )

    for col in ("queries", "sources", "endpoints", "databases", "incomplete_queries", "failed_queries", "errors"):
        inspect_collection(col, result.get(col))

    enforced_status = "partial" if degraded_endpoints else (declared_status or "complete")
    if degraded_endpoints and declared_status == "complete":
        violations.append(
            {
                "code": "partial_status_required",
                "message": "status must be 'partial' (not 'complete') when any database/endpoint failed, timed out, or was rate-limited",
                "triggers": degraded_endpoints,
            }
        )

    # 6. r9 RSI checks: integer year typing, conflict-aware verification, evidence pointers, temporal batches
    _check_year_typing(result, violations)
    _check_conflict_verification(result, violations)
    _check_evidence_pointers(result, violations, base_dir=base_dir)
    _check_temporal_batches(result, violations)

    ok = len(violations) == 0
    return {
        "ok": ok,
        "command": "verify-result",
        "case_id": case_id,
        "declared_status": declared_status or None,
        "enforced_status": enforced_status,
        "degraded_endpoints": degraded_endpoints,
        "missing_fields": missing_fields,
        "violations": violations,
    }


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="search_audit.py",
        description="Deterministic search/retrieval deduplication, coverage, and result-contract auditor (r9).",
    )
    subparsers = parser.add_subparsers(dest="command", required=True)

    p_dedup = subparsers.add_parser(
        "dedup-records",
        help="Deduplicate records by DOI/PMID/arXiv/title+year with integer year typing, provenance & conflict flags.",
    )
    p_dedup.add_argument("--records", required=True, type=Path, help="Path to input records JSON.")
    p_dedup.add_argument("--output", type=Path, default=None, help="Optional path to write output JSON.")

    p_cov = subparsers.add_parser(
        "verify-coverage",
        help="Verify plan queries/facets/criteria, flag zero-hit/failed/unobserved queries, leaks, year typing & temporal non-backfill.",
    )
    p_cov.add_argument("--plan", required=True, type=Path, help="Path to search plan JSON.")
    p_cov.add_argument("--results", required=True, type=Path, help="Path to search results JSON.")
    p_cov.add_argument("--base-dir", type=Path, default=None, help="Optional base directory to resolve evidence pointers.")
    p_cov.add_argument("--output", type=Path, default=None, help="Optional path to write output JSON.")

    p_res = subparsers.add_parser(
        "verify-result",
        help="Validate result.json contract (typed uncertainties, integer year, conflict-aware verification, 1-based evidence pointers, partial status).",
    )
    p_res.add_argument("--result", required=True, type=Path, help="Path to result.json.")
    p_res.add_argument("--base-dir", type=Path, default=None, help="Optional base directory to resolve evidence pointers.")
    p_res.add_argument("--output", type=Path, default=None, help="Optional path to write output JSON.")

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
    except (OSError, json.JSONDecodeError, ValueError, KeyError, TypeError) as exc:
        err_payload = {"ok": False, "command": args.command, "error": str(exc)}
        emit_json(err_payload, getattr(args, "output", None))
        return 2

    emit_json(payload, args.output)
    return 0 if payload.get("ok", False) else 1


if __name__ == "__main__":
    raise SystemExit(main())
