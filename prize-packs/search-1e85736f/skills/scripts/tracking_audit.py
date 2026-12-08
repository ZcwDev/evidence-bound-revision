#!/usr/bin/env python3
"""Deterministic 3-gate audit CLI for Latest Literature Discovery & Tracking Skill (R2).

Pure Python 3.9+ standard library implementation with three subcommands:
  1. dedup-delta    --current <json> [--baseline <json>] [--out <json>] [--strict]
  2. verify-window  --window <json> --records <json> [--out <json>] [--strict]
  3. verify-result  --result <json> [--root <dir>] [--out <json>]
"""

from __future__ import annotations

import argparse
import hashlib
import json
import re
import sys
from collections import defaultdict
from datetime import date
from pathlib import Path
from typing import Any

VALID_DELTA_STATUSES = {
    "new",
    "updated",
    "already_known",
    "retracted_or_withdrawn",
}

VALID_WINDOW_STATUSES = {
    "in_window",
    "out_of_window",
    "delayed_indexing_backfill",
    "unbounded",
    "missing_date",
}

VALID_DATE_BASES = {
    "publication_date",
    "preprint_posted_date",
    "indexing_date",
}

VALID_RESULT_STATUSES = {
    "completed",
    "partial",
    "insufficient_evidence",
    "failed",
    "blocked",
}

FAILED_FEED_STATUSES = {
    "failed",
    "rate_limited",
    "rate_limited_429",
    "timeout",
    "auth_failed",
    "paywalled",
    "unavailable",
    "offline",
    "degraded",
    "error",
    "blocked",
    "schema_changed",
}

UNREADABLE_SOURCE_STATUSES = {
    "unreadable",
    "missing",
    "skipped",
    "permission_denied",
    "failed",
}

VALID_UNCERTAINTY_CATEGORIES = {
    "failed_feed",
    "rate_limited",
    "missing_date",
    "date_conflict",
    "version_conflict",
    "delayed_indexing",
    "retraction_alert",
    "missing_baseline",
    "snapshot_boundary",
    "metadata_gap",
    "window_drift",
    "unbounded_window",
    "other",
}

PARTIAL_FORCING_UNCERTAINTY_CATEGORIES = {
    "failed_feed",
    "rate_limited",
    "missing_date",
    "date_conflict",
    "version_conflict",
    "missing_baseline",
    "window_drift",
    "unbounded_window",
}

VALID_SEVERITIES = {"low", "medium", "high", "blocking"}

RETRACTION_STATUS_TOKENS = {
    "retracted",
    "withdrawn",
    "expression_of_concern",
    "retraction",
    "withdrawal",
}

FORMAL_VERSION_TYPES = {
    "journal",
    "formal_publication",
    "conference",
    "proceedings",
    "book_chapter",
    "erratum",
    "corrigendum",
    "peer_reviewed",
}

PREPRINT_VERSION_TYPES = {
    "preprint",
    "arxiv",
    "biorxiv",
    "medrxiv",
    "chemrxiv",
    "ssrn",
    "working_paper",
}

ITEM_ALIAS_KEYS = ("delta_records", "canonical_works", "tracked_items", "records")
FEED_ALIAS_KEYS = ("feed_status", "feeds")
WINDOW_ALIAS_KEYS = ("window_summary", "window")

SHA256_RE = re.compile(r"^[0-9a-f]{64}$")
DOI_PREFIX_RE = re.compile(r"^(?:https?://(?:dx\.)?doi\.org/|doi:\s*)", re.IGNORECASE)
ARXIV_PREFIX_RE = re.compile(r"^(?:https?://arxiv\.org/(?:abs|pdf)/|arxiv:\s*)", re.IGNORECASE)
ARXIV_NEW_RE = re.compile(r"^(\d{4}\.\d{4,5})(?:v(\d+))?(?:\.pdf)?$", re.IGNORECASE)
ARXIV_OLD_RE = re.compile(r"^([a-z\-]+(?:\.[a-z\-]+)?/\d{7})(?:v(\d+))?(?:\.pdf)?$", re.IGNORECASE)
DATE_ISO_RE = re.compile(
    r"^(\d{4})-(\d{2})-(\d{2})(?:[T\s]\d{2}:\d{2}(?::\d{2}(?:\.\d+)?)?(?:Z|[+-]\d{2}:?\d{2})?)?$"
)
INT_DATE_RE = re.compile(r"^(\d{4})(\d{2})(\d{2})$")
NON_ALNUM_RE = re.compile(r"[^a-z0-9]+")
DRIVE_LETTER_RE = re.compile(r"^[A-Za-z]:")
HTTP_CODE_RE = re.compile(r"\b([45]\d{2})\b")


def load_json(path: str) -> Any:
    p = Path(path)
    if not p.is_file():
        raise FileNotFoundError(f"JSON file not found: {path}")
    with _open_any(p) as fh:
        return json.load(fh)


def write_output(payload: dict[str, Any], out_path: str | None) -> None:
    text = json.dumps(payload, ensure_ascii=False, indent=2)
    if out_path:
        out = Path(out_path)
        out.parent.mkdir(parents=True, exist_ok=True)
        out.write_text(text + "\n", encoding="utf-8")
    print(text)


def sha256_file(path: Path) -> tuple[str | None, str | None]:
    try:
        h = hashlib.sha256()
        with path.open("rb") as fh:
            for chunk in iter(lambda: fh.read(65536), b""):
                h.update(chunk)
        return h.hexdigest(), None
    except Exception as exc:
        return None, str(exc)


def is_portable_rel_path(raw: Any) -> tuple[bool, str | None]:
    """Validate portable relative POSIX path with at least one directory segment (no bare filenames)."""
    if not isinstance(raw, str) or not raw.strip():
        return False, "Source path must be a non-empty string."
    s = raw.strip()
    if s.startswith("/") or s.startswith("\\") or "\\" in s:
        return False, f"Source path '{s}' must be a relative POSIX path (no leading '/' or backslashes)."
    if DRIVE_LETTER_RE.match(s):
        return False, f"Source path '{s}' must not contain a Windows drive letter."
    parts = s.split("/")
    if any(part in ("", ".", "..") for part in parts):
        return False, f"Source path '{s}' must not contain empty, '.', or '..' path segments."
    if len(parts) < 2:
        return (
            False,
            f"Source path '{s}' is a bare filename; use a portable relative POSIX path with directory prefix (e.g., 'inputs/{s}').",
        )
    return True, None


def is_strict_int(value: Any) -> bool:
    return isinstance(value, int) and not isinstance(value, bool)


def validate_http_status(raw: Any, label: str) -> tuple[int | None, str | None]:
    if raw is None:
        return None, None
    if not is_strict_int(raw):
        return None, f"{label} 'http_status' must be an integer (100-599) or null, got {type(raw).__name__}: {raw!r}."
    if raw < 100 or raw > 599:
        return None, f"{label} 'http_status' out of valid HTTP range [100, 599]: {raw}."
    return int(raw), None


def validate_int_year(raw: Any) -> tuple[int | None, str | None]:
    if raw is None:
        return None, None
    if not is_strict_int(raw):
        return None, f"year must be an integer (not {type(raw).__name__}): {raw!r}"
    if raw < 1900 or raw > 2100:
        return None, f"year out of plausible range [1900, 2100]: {raw}"
    return int(raw), None


def parse_date_value(raw: Any) -> tuple[str | None, int | None, date | None, str | None]:
    """Parse ISO YYYY-MM-DD (or ISO-8601 timestamp) or integer YYYYMMDD."""
    if raw is None:
        return None, None, None, None
    if isinstance(raw, bool):
        return None, None, None, f"date cannot be boolean: {raw!r}"
    if isinstance(raw, int):
        s = str(raw)
        m = INT_DATE_RE.match(s)
        if not m:
            return None, None, None, f"integer date must be YYYYMMDD (8 digits): {raw}"
        y, mo, d = int(m.group(1)), int(m.group(2)), int(m.group(3))
        try:
            dt = date(y, mo, d)
        except ValueError as exc:
            return None, None, None, f"invalid calendar date {raw}: {exc}"
        return dt.isoformat(), y * 10000 + mo * 100 + d, dt, None
    if not isinstance(raw, str):
        return None, None, None, f"date must be ISO string or YYYYMMDD int, got {type(raw).__name__}"
    s = raw.strip()
    if not s:
        return None, None, None, None
    m = DATE_ISO_RE.match(s)
    if not m:
        return None, None, None, f"date must be ISO YYYY-MM-DD (or ISO-8601 timestamp): {s!r}"
    y, mo, d = int(m.group(1)), int(m.group(2)), int(m.group(3))
    try:
        dt = date(y, mo, d)
    except ValueError as exc:
        return None, None, None, f"invalid calendar date {s!r}: {exc}"
    return dt.isoformat(), y * 10000 + mo * 100 + d, dt, None


def normalize_doi(raw: Any) -> str | None:
    if not isinstance(raw, str):
        return None
    s = raw.strip()
    if not s:
        return None
    s = DOI_PREFIX_RE.sub("", s).strip().lower()
    if not s or "/" not in s:
        return None
    return s


def parse_arxiv(raw: Any) -> tuple[str | None, int | None]:
    if not isinstance(raw, str):
        return None, None
    s = raw.strip()
    if not s:
        return None, None
    s = ARXIV_PREFIX_RE.sub("", s).strip()
    m = ARXIV_NEW_RE.match(s) or ARXIV_OLD_RE.match(s)
    if not m:
        return None, None
    root = m.group(1).lower()
    ver = int(m.group(2)) if m.group(2) else None
    return root, ver


def normalize_pmid(raw: Any) -> str | None:
    if raw is None or isinstance(raw, bool):
        return None
    s = re.sub(r"^pmid:\s*", "", str(raw).strip(), flags=re.IGNORECASE)
    return s if s.isdigit() else None


def normalize_text(raw: Any) -> str:
    if not isinstance(raw, str):
        return ""
    return NON_ALNUM_RE.sub(" ", raw.lower()).strip()


def extract_first_author_surname(record: dict[str, Any]) -> str:
    authors = record.get("authors")
    first = None
    if isinstance(authors, list) and authors:
        first = authors[0]
    elif isinstance(record.get("first_author"), str):
        first = record.get("first_author")
    if not isinstance(first, str) or not first.strip():
        return ""
    s = first.strip()
    if "," in s:
        surname = s.split(",", 1)[0]
    else:
        parts = s.split()
        surname = parts[-1] if parts else s
    return normalize_text(surname)


def title_author_key(record: dict[str, Any]) -> str | None:
    title = normalize_text(record.get("title"))
    if not title or (len(title.split()) < 4 and len(title) < 20):
        return None
    author = extract_first_author_surname(record)
    if not author:
        return None
    return f"{title}::{author}"


def get_raw_date(record: dict[str, Any], canonical_field: str) -> Any:
    aliases = {
        "publication_date": ("publication_date", "published_date"),
        "preprint_posted_date": ("preprint_posted_date", "posted_date"),
        "indexing_date": ("indexing_date", "indexed_date"),
    }
    for key in aliases[canonical_field]:
        if key in record and record[key] is not None:
            return record[key]
    return None


def infer_version_type(record: dict[str, Any]) -> str:
    vt = str(record.get("version_type") or record.get("publication_type") or "").strip().lower()
    if vt in FORMAL_VERSION_TYPES:
        return "formal_publication"
    if vt in PREPRINT_VERSION_TYPES:
        return "preprint"
    if record.get("journal") or get_raw_date(record, "publication_date") is not None:
        return "formal_publication"
    if record.get("arxiv_id") or record.get("preprint_id") or get_raw_date(record, "preprint_posted_date") is not None:
        return "preprint"
    return "unknown"


def is_retracted_record(record: dict[str, Any]) -> bool:
    if record.get("retracted") is True or record.get("withdrawn") is True:
        return True
    for field in ("publication_status", "record_status", "delta_status", "status"):
        val = str(record.get(field) or "").strip().lower()
        if val in RETRACTION_STATUS_TOKENS or val == "retracted_or_withdrawn":
            return True
    if record.get("retraction_notice_doi") or record.get("retraction_date") or record.get("withdrawal_date"):
        return True
    return False


def normalize_feed_entry(raw_feed: dict[str, Any], idx: int) -> dict[str, Any]:
    fid = str(raw_feed.get("feed_id") or raw_feed.get("source") or raw_feed.get("name") or f"feed-{idx + 1}")
    raw_status = str(raw_feed.get("access_status") or raw_feed.get("status") or "ok").strip().lower()
    http_status = raw_feed.get("http_status")
    if http_status is None:
        for probe in (raw_status, str(raw_feed.get("error") or "")):
            m = HTTP_CODE_RE.search(probe)
            if m:
                http_status = int(m.group(1))
                break
    elif not is_strict_int(http_status):
        m = HTTP_CODE_RE.search(str(http_status))
        http_status = int(m.group(1)) if m else None

    if raw_status.startswith("rate_limited") or http_status == 429:
        access_status = "rate_limited"
    elif is_strict_int(http_status) and http_status >= 500:
        access_status = "unavailable"
    elif is_strict_int(http_status) and http_status >= 400:
        access_status = "failed"
    elif raw_status in FAILED_FEED_STATUSES:
        access_status = raw_status
    else:
        access_status = raw_status or "ok"

    retries = raw_feed.get("retry_count", raw_feed.get("retries", 0))
    if not is_strict_int(retries) or retries < 0:
        retries = 0

    return {
        "feed_id": fid,
        "query": raw_feed.get("query"),
        "access_status": access_status,
        "http_status": http_status,
        "retry_count": retries,
        "idempotency_key": raw_feed.get("idempotency_key"),
    }


def extract_record_list(payload: Any) -> tuple[list[dict[str, Any]], list[dict[str, Any]]]:
    """Extract (records, feeds) from flexible JSON shapes."""
    feeds: list[dict[str, Any]] = []
    if isinstance(payload, list):
        return [r for r in payload if isinstance(r, dict)], feeds
    if isinstance(payload, dict):
        for fkey in FEED_ALIAS_KEYS:
            if isinstance(payload.get(fkey), list):
                feeds = [f for f in payload[fkey] if isinstance(f, dict)]
                break
        for key in (*ITEM_ALIAS_KEYS, "items", "papers"):
            val = payload.get(key)
            if isinstance(val, list):
                return [r for r in val if isinstance(r, dict)], feeds
    return [], feeds


def inspect_record_dates(
    record: dict[str, Any], rid: str
) -> tuple[dict[str, Any], list[dict[str, Any]], list[dict[str, Any]]]:
    """Validate integer year, ISO/int dates, year-date consistency, and chronological order."""
    parsed: dict[str, Any] = {}
    errors: list[dict[str, Any]] = []
    conflicts: list[dict[str, Any]] = []

    year_val, year_err = validate_int_year(record.get("year"))
    if year_err:
        errors.append({"code": "invalid_year", "record_id": rid, "detail": year_err})
    parsed["year"] = year_val

    date_objs: dict[str, date | None] = {}
    for field in ("publication_date", "preprint_posted_date", "indexing_date"):
        iso_s, int_d, dt_obj, derr = parse_date_value(get_raw_date(record, field))
        if derr:
            errors.append({"code": "invalid_date", "record_id": rid, "field": field, "detail": derr})
        parsed[field] = iso_s
        parsed[f"{field}_int"] = int_d
        date_objs[field] = dt_obj

    pub_dt = date_objs["publication_date"]
    pre_dt = date_objs["preprint_posted_date"]
    idx_dt = date_objs["indexing_date"]

    if pub_dt and pre_dt and pub_dt < pre_dt:
        conflicts.append(
            {
                "code": "chronological_inversion",
                "record_id": rid,
                "detail": f"publication_date ({pub_dt.isoformat()}) precedes preprint_posted_date ({pre_dt.isoformat()}).",
            }
        )
    if idx_dt and pub_dt and idx_dt < pub_dt:
        delta_days = (pub_dt - idx_dt).days
        if delta_days > 365:
            conflicts.append(
                {
                    "code": "chronological_inversion",
                    "record_id": rid,
                    "detail": f"indexing_date ({idx_dt.isoformat()}) precedes publication_date ({pub_dt.isoformat()}) by {delta_days} days.",
                }
            )

    primary_dt = pub_dt or pre_dt
    if year_val is not None and primary_dt is not None and year_val != primary_dt.year:
        conflicts.append(
            {
                "code": "year_date_mismatch",
                "record_id": rid,
                "detail": f"integer year ({year_val}) does not match primary date year ({primary_dt.year}, {primary_dt.isoformat()}).",
            }
        )

    return parsed, errors, conflicts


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


def collect_record_keys(record: dict[str, Any]) -> dict[str, Any]:
    doi = normalize_doi(record.get("doi"))
    arxiv_root, arxiv_ver = parse_arxiv(record.get("arxiv_id") or record.get("preprint_id"))
    if arxiv_ver is None and is_strict_int(record.get("version_num")) and record["version_num"] >= 1:
        arxiv_ver = int(record["version_num"])
    pmid = normalize_pmid(record.get("pmid"))
    ta_key = title_author_key(record)

    link_keys: set[str] = set()
    if doi:
        link_keys.add(f"doi:{doi}")
    if arxiv_root:
        link_keys.add(f"arxiv:{arxiv_root}")
    if pmid:
        link_keys.add(f"pmid:{pmid}")
    if ta_key:
        link_keys.add(f"ta:{ta_key}")

    for doi_field in ("linked_doi", "related_doi", "journal_doi", "preprint_doi"):
        ld = normalize_doi(record.get(doi_field))
        if ld:
            link_keys.add(f"doi:{ld}")
    for ax_field in ("linked_arxiv_id", "related_arxiv_id", "preprint_id"):
        ar, _ = parse_arxiv(record.get(ax_field))
        if ar:
            link_keys.add(f"arxiv:{ar}")

    return {
        "doi": doi,
        "arxiv_root": arxiv_root,
        "arxiv_ver": arxiv_ver,
        "pmid": pmid,
        "ta_key": ta_key,
        "link_keys": link_keys,
    }


def compute_dedup_key(keys_list: list[dict[str, Any]], fallback_id: str) -> str:
    dois = sorted({k["doi"] for k in keys_list if k["doi"]})
    if dois:
        return f"doi:{dois[0]}"
    arxivs = sorted({k["arxiv_root"] for k in keys_list if k["arxiv_root"]})
    if arxivs:
        return f"arxiv:{arxivs[0]}"
    pmids = sorted({k["pmid"] for k in keys_list if k["pmid"]})
    if pmids:
        return f"pmid:{pmids[0]}"
    tas = sorted({k["ta_key"] for k in keys_list if k["ta_key"]})
    if tas:
        digest = hashlib.sha256(tas[0].encode("utf-8")).hexdigest()[:12]
        return f"title_author:{digest}"
    return f"id:{fallback_id}"


def cluster_records(
    records: list[dict[str, Any]], snapshot_label: str = "current"
) -> tuple[list[dict[str, Any]], list[dict[str, Any]], list[dict[str, Any]], list[dict[str, Any]]]:
    """Cluster records into canonical works, returning (clusters, suppressed_dups, errors, conflicts)."""
    n = len(records)
    uf = UnionFind(n)
    key_to_first_idx: dict[str, int] = {}
    meta_list: list[dict[str, Any]] = []
    errors: list[dict[str, Any]] = []
    conflicts: list[dict[str, Any]] = []

    seen_ids: set[str] = set()
    for idx, rec in enumerate(records):
        rid = str(rec.get("id") or rec.get("record_id") or f"rec-{idx + 1}")
        if rid in seen_ids:
            errors.append(
                {
                    "code": "duplicate_record_id",
                    "record_id": rid,
                    "detail": f"Duplicate record id '{rid}' in {snapshot_label} snapshot.",
                }
            )
        seen_ids.add(rid)

        parsed_dates, d_errs, d_confs = inspect_record_dates(rec, rid)
        errors.extend(d_errs)
        conflicts.extend(d_confs)

        kinfo = collect_record_keys(rec)
        for lk in sorted(kinfo["link_keys"]):
            if lk in key_to_first_idx:
                uf.union(key_to_first_idx[lk], idx)
            else:
                key_to_first_idx[lk] = idx

        meta_list.append(
            {
                "idx": idx,
                "id": rid,
                "record": rec,
                "keys": kinfo,
                "dates": parsed_dates,
                "version_type": infer_version_type(rec),
                "retracted": is_retracted_record(rec),
            }
        )

    groups: dict[int, list[dict[str, Any]]] = defaultdict(list)
    for item in meta_list:
        groups[uf.find(item["idx"])].append(item)

    clusters: list[dict[str, Any]] = []
    suppressed_dups: list[dict[str, Any]] = []

    for _, members in sorted(groups.items(), key=lambda kv: kv[0]):
        def rank_member(m: dict[str, Any]) -> tuple[int, int, int, str]:
            vt = m["version_type"]
            vt_rank = 2 if vt == "formal_publication" else (1 if vt == "preprint" else 0)
            ver_num = m["keys"]["arxiv_ver"] or 1
            completeness = sum(
                1
                for f in ("publication_date", "preprint_posted_date", "indexing_date", "year")
                if m["dates"].get(f) is not None
            )
            return (vt_rank, ver_num, completeness, m["id"])

        ordered = sorted(members, key=rank_member, reverse=True)
        canon = ordered[0]
        rec_c = canon["record"]

        all_keys = [m["keys"] for m in members]
        dedup_key = compute_dedup_key(all_keys, canon["id"])
        all_link_keys = sorted({lk for k in all_keys for lk in k["link_keys"]})

        formal_pub_dates = sorted(
            {m["dates"]["publication_date"] for m in members if m["dates"]["publication_date"]}
        )
        if len(formal_pub_dates) > 1:
            conflicts.append(
                {
                    "code": "cluster_date_conflict",
                    "dedup_key": dedup_key,
                    "record_ids": [m["id"] for m in members],
                    "detail": f"Conflicting publication_date values in linked cluster: {formal_pub_dates}.",
                }
            )

        formal_years = sorted(
            {
                m["dates"]["year"]
                for m in members
                if m["version_type"] == "formal_publication" and m["dates"]["year"] is not None
            }
        )
        if len(formal_years) > 1:
            conflicts.append(
                {
                    "code": "cluster_year_conflict",
                    "dedup_key": dedup_key,
                    "record_ids": [m["id"] for m in members],
                    "detail": f"Conflicting formal publication years in linked cluster: {formal_years}.",
                }
            )

        cluster_retracted = any(m["retracted"] for m in members)

        merged_pub = canon["dates"]["publication_date"] or next(
            (m["dates"]["publication_date"] for m in ordered if m["dates"]["publication_date"]), None
        )
        merged_pre = min(
            (m["dates"]["preprint_posted_date"] for m in members if m["dates"]["preprint_posted_date"]),
            default=None,
        )
        merged_idx = max(
            (m["dates"]["indexing_date"] for m in members if m["dates"]["indexing_date"]),
            default=None,
        )
        merged_year = canon["dates"]["year"]
        if merged_year is None and merged_pub:
            merged_year = int(merged_pub[:4])
        elif merged_year is None and merged_pre:
            merged_year = int(merged_pre[:4])

        if merged_pub and merged_pre and merged_pub < merged_pre:
            conflicts.append(
                {
                    "code": "chronological_inversion",
                    "dedup_key": dedup_key,
                    "record_ids": [m["id"] for m in members],
                    "detail": f"Merged publication_date ({merged_pub}) precedes preprint_posted_date ({merged_pre}).",
                }
            )

        # Explicit integer version_num >= 1
        preprint_max_ver = max(
            (m["keys"]["arxiv_ver"] or 1 for m in members if m["version_type"] == "preprint"),
            default=0,
        )
        has_formal = canon["version_type"] == "formal_publication"
        explicit_canon_ver = canon["keys"]["arxiv_ver"]
        if has_formal and preprint_max_ver > 0:
            cluster_ver = max(preprint_max_ver + 1, explicit_canon_ver or 0)
        elif explicit_canon_ver is not None and explicit_canon_ver >= 1:
            cluster_ver = explicit_canon_ver
        else:
            cluster_ver = max(preprint_max_ver, 1)

        merged_doi = canon["keys"]["doi"] or next((m["keys"]["doi"] for m in ordered if m["keys"]["doi"]), None)
        merged_arxiv = canon["keys"]["arxiv_root"] or next(
            (m["keys"]["arxiv_root"] for m in ordered if m["keys"]["arxiv_root"]), None
        )

        version_chain = []
        for m in members:
            m_ver = m["keys"]["arxiv_ver"]
            if m_ver is None:
                m_ver = cluster_ver if m["id"] == canon["id"] else 1
            version_chain.append(
                {
                    "record_id": m["id"],
                    "snapshot": snapshot_label,
                    "version_type": m["version_type"],
                    "version_num": int(m_ver),
                    "doi": m["keys"]["doi"],
                    "arxiv_root": m["keys"]["arxiv_root"],
                    "publication_date": m["dates"]["publication_date"],
                    "preprint_posted_date": m["dates"]["preprint_posted_date"],
                    "indexing_date": m["dates"]["indexing_date"],
                    "source_feed": m["record"].get("source_feed") or m["record"].get("source"),
                    "retracted": m["retracted"],
                }
            )
            if m["id"] != canon["id"]:
                reason = (
                    "preprint_linked_to_formal"
                    if canon["version_type"] == "formal_publication" and m["version_type"] == "preprint"
                    else "duplicate_in_snapshot"
                )
                suppressed_dups.append(
                    {
                        "record_id": m["id"],
                        "canonical_id": canon["id"],
                        "dedup_key": dedup_key,
                        "reason": reason,
                    }
                )

        clusters.append(
            {
                "canonical_id": canon["id"],
                "dedup_key": dedup_key,
                "title": rec_c.get("title"),
                "authors": rec_c.get("authors"),
                "venue": rec_c.get("journal") or rec_c.get("venue"),
                "doi": merged_doi,
                "arxiv_root": merged_arxiv,
                "version_type": canon["version_type"],
                "version_num": int(cluster_ver),
                "year": merged_year,
                "publication_date": merged_pub,
                "preprint_posted_date": merged_pre,
                "indexing_date": merged_idx,
                "retracted": cluster_retracted,
                "delayed_indexing": bool(rec_c.get("delayed_indexing", False)),
                "backfill_reason": rec_c.get("backfill_reason"),
                "member_ids": [m["id"] for m in members],
                "version_chain": version_chain,
                "link_keys": all_link_keys,
            }
        )

    return clusters, suppressed_dups, errors, conflicts


def cmd_dedup_delta(args: argparse.Namespace) -> int:
    current_payload = load_json(args.current)
    current_records, raw_feeds = extract_record_list(current_payload)
    feed_status = [normalize_feed_entry(f, i) for i, f in enumerate(raw_feeds)]

    baseline_records: list[dict[str, Any]] = []
    baseline_missing = False
    if args.baseline:
        baseline_payload = load_json(args.baseline)
        baseline_records, _ = extract_record_list(baseline_payload)
    else:
        baseline_missing = True

    cur_clusters, cur_suppressed, cur_errors, cur_conflicts = cluster_records(current_records, "current")
    base_clusters, _, base_errors, _ = (
        cluster_records(baseline_records, "baseline") if baseline_records else ([], [], [], [])
    )

    warnings: list[dict[str, Any]] = []
    if baseline_missing:
        warnings.append(
            {
                "code": "missing_baseline",
                "detail": "No baseline snapshot provided; all non-retracted records default to 'new' and status must be 'partial' or 'insufficient_evidence'.",
            }
        )

    base_index: dict[str, dict[str, Any]] = {}
    for bc in base_clusters:
        base_index[bc["dedup_key"]] = bc
        for lk in bc["link_keys"]:
            base_index[lk] = bc

    delta_counts = {k: 0 for k in sorted(VALID_DELTA_STATUSES)}
    delta_records: list[dict[str, Any]] = []

    for cc in cur_clusters:
        matched_base = base_index.get(cc["dedup_key"])
        if matched_base is None:
            for lk in cc["link_keys"]:
                if lk in base_index:
                    matched_base = base_index[lk]
                    break

        update_reasons: list[str] = []
        merged_pre = cc["preprint_posted_date"]
        version_num = cc["version_num"]
        full_chain = list(cc["version_chain"])

        if matched_base is not None:
            # Preserve baseline preprint_posted_date if current formal record omitted it
            if merged_pre is None and matched_base["preprint_posted_date"]:
                merged_pre = matched_base["preprint_posted_date"]
                if cc["publication_date"] and cc["publication_date"] < merged_pre:
                    cur_conflicts.append(
                        {
                            "code": "chronological_inversion",
                            "dedup_key": cc["dedup_key"],
                            "record_ids": [matched_base["canonical_id"], cc["canonical_id"]],
                            "detail": (
                                f"Current publication_date ({cc['publication_date']}) precedes "
                                f"baseline preprint_posted_date ({merged_pre})."
                            ),
                        }
                    )

            # Prepend baseline version_chain entries for full traceable lineage
            full_chain = list(matched_base["version_chain"]) + full_chain

        if cc["retracted"]:
            delta_status = "retracted_or_withdrawn"
            suppress_alert = False
            update_reasons.append("retraction_or_withdrawal_notice")
        elif matched_base is None:
            delta_status = "new"
            suppress_alert = False
        else:
            if matched_base["version_type"] == "preprint" and cc["version_type"] == "formal_publication":
                update_reasons.append("preprint_to_journal_upgrade")
                version_num = max(version_num, matched_base["version_num"] + 1)
                for vc in full_chain:
                    if vc["snapshot"] == "current" and vc["record_id"] == cc["canonical_id"]:
                        vc["version_num"] = version_num
            if cc["version_num"] > matched_base["version_num"] and "preprint_to_journal_upgrade" not in update_reasons:
                update_reasons.append(f"preprint_version_bump:v{matched_base['version_num']}->v{cc['version_num']}")
            if cc["doi"] and not matched_base["doi"]:
                update_reasons.append("doi_assigned")
            if cc["publication_date"] and cc["publication_date"] != matched_base["publication_date"]:
                update_reasons.append("publication_date_updated")
            if any(v.get("version_type") == "erratum" for v in cc["version_chain"]):
                update_reasons.append("erratum_or_corrigendum")

            # Chronological regression check for preprint version bumps
            if (
                cc["version_type"] == "preprint"
                and matched_base["version_type"] == "preprint"
                and cc["preprint_posted_date"]
                and matched_base["preprint_posted_date"]
                and cc["preprint_posted_date"] < matched_base["preprint_posted_date"]
            ):
                cur_conflicts.append(
                    {
                        "code": "chronological_inversion",
                        "dedup_key": cc["dedup_key"],
                        "record_ids": [matched_base["canonical_id"], cc["canonical_id"]],
                        "detail": (
                            f"Current preprint_posted_date ({cc['preprint_posted_date']}) precedes "
                            f"baseline preprint_posted_date ({matched_base['preprint_posted_date']})."
                        ),
                    }
                )

            if update_reasons:
                delta_status = "updated"
                suppress_alert = False
            else:
                delta_status = "already_known"
                suppress_alert = True

        delta_counts[delta_status] += 1
        work_out = {k: v for k, v in cc.items() if k != "link_keys"}
        work_out["preprint_posted_date"] = merged_pre
        work_out["version_num"] = int(version_num)
        work_out["version_chain"] = full_chain
        work_out["delta_status"] = delta_status
        work_out["suppress_alert"] = suppress_alert
        work_out["baseline_record_id"] = matched_base["canonical_id"] if matched_base else None
        work_out["baseline_match_key"] = matched_base["dedup_key"] if matched_base else None
        work_out["update_reasons"] = update_reasons
        delta_records.append(work_out)

    accounted_ids = {m for w in delta_records for m in w["member_ids"]}
    conservation_ok = len(accounted_ids) == len(current_records)
    if not conservation_ok:
        cur_errors.append(
            {
                "code": "conservation_mismatch",
                "detail": f"Accounted record count ({len(accounted_ids)}) != current input count ({len(current_records)}).",
            }
        )

    all_errors = cur_errors + base_errors
    has_conflicts = len(cur_conflicts) > 0
    ok = len(all_errors) == 0 and (not args.strict or (not has_conflicts and not baseline_missing))

    verification_status = (
        "failed"
        if all_errors
        else ("conflict_detected" if has_conflicts else ("verified_with_warnings" if warnings else "verified"))
    )

    report = {
        "ok": ok,
        "verification_status": verification_status,
        "summary": {
            "current_input_count": len(current_records),
            "baseline_input_count": len(baseline_records),
            "canonical_work_count": len(delta_records),
            "suppressed_duplicate_count": len(cur_suppressed),
            "conservation_ok": conservation_ok,
            "delta_counts": delta_counts,
            "conflict_count": len(cur_conflicts),
            "error_count": len(all_errors),
            "warning_count": len(warnings),
        },
        "delta_records": delta_records,
        "suppressed_duplicates": cur_suppressed,
        "feed_status": feed_status,
        "conflicts": cur_conflicts,
        "errors": all_errors,
        "warnings": warnings,
    }
    write_output(report, args.out)
    return 0 if ok else 1


def _evaluate_record_window_status(
    parsed: dict[str, Any],
    rec: dict[str, Any],
    ws_iso: str | None,
    we_iso: str | None,
    date_basis: str,
    allow_preprint_fallback: bool,
    unbounded: bool,
) -> tuple[str, str | None, str | None, bool]:
    """Return (window_status, eval_iso, eval_field, is_undisclosed_delayed_indexing)."""
    if unbounded:
        return "unbounded", None, None, False

    pub_iso = parsed["publication_date"]
    pre_iso = parsed["preprint_posted_date"]
    idx_iso = parsed["indexing_date"]

    eval_iso: str | None = None
    eval_field: str | None = None
    if date_basis == "publication_date":
        if pub_iso:
            eval_iso, eval_field = pub_iso, "publication_date"
        elif allow_preprint_fallback and pre_iso:
            eval_iso, eval_field = pre_iso, "preprint_posted_date"
    elif date_basis == "preprint_posted_date":
        if pre_iso:
            eval_iso, eval_field = pre_iso, "preprint_posted_date"
        elif pub_iso:
            eval_iso, eval_field = pub_iso, "publication_date"
    elif date_basis == "indexing_date":
        if idx_iso:
            eval_iso, eval_field = idx_iso, "indexing_date"

    if eval_iso is None:
        return "missing_date", None, None, False

    if ws_iso is None or we_iso is None:
        return "unbounded", eval_iso, eval_field, False

    if ws_iso <= eval_iso <= we_iso:
        return "in_window", eval_iso, eval_field, False

    idx_in_win = bool(idx_iso and ws_iso <= idx_iso <= we_iso)
    is_delayed_flagged = bool(rec.get("delayed_indexing")) and bool(str(rec.get("backfill_reason") or "").strip())
    if idx_in_win and eval_iso < ws_iso:
        if is_delayed_flagged:
            return "delayed_indexing_backfill", eval_iso, eval_field, False
        return "out_of_window", eval_iso, eval_field, True

    return "out_of_window", eval_iso, eval_field, False


def cmd_verify_window(args: argparse.Namespace) -> int:
    window_cfg = load_json(args.window)
    records_payload = load_json(args.records)
    records, rec_feeds = extract_record_list(records_payload)

    errors: list[dict[str, Any]] = []
    warnings: list[dict[str, Any]] = []
    conflicts: list[dict[str, Any]] = []

    if not isinstance(window_cfg, dict):
        errors.append({"code": "invalid_window_config", "detail": "window config must be a JSON object."})
        write_output({"ok": False, "verification_status": "failed", "errors": errors}, args.out)
        return 1

    unbounded = str(window_cfg.get("window_mode") or "").strip().lower() == "unbounded"
    ws_iso, we_iso, ws_dt, we_dt = None, None, None, None
    if unbounded:
        warnings.append(
            {
                "code": "unbounded_window",
                "detail": "window_mode is 'unbounded'; coverage cannot be bounded and status must be 'partial' or 'insufficient_evidence'.",
            }
        )
    else:
        ws_iso, _, ws_dt, ws_err = parse_date_value(window_cfg.get("window_start") or window_cfg.get("start"))
        we_iso, _, we_dt, we_err = parse_date_value(window_cfg.get("window_end") or window_cfg.get("end"))
        if ws_err or ws_dt is None:
            errors.append({"code": "invalid_window_start", "detail": ws_err or "window_start is required."})
        if we_err or we_dt is None:
            errors.append({"code": "invalid_window_end", "detail": we_err or "window_end is required."})
        if ws_dt and we_dt and ws_dt > we_dt:
            errors.append(
                {
                    "code": "inverted_window",
                    "detail": f"window_start ({ws_iso}) is after window_end ({we_iso}).",
                }
            )

    tz = window_cfg.get("timezone")
    if not isinstance(tz, str) or not tz.strip():
        errors.append({"code": "missing_timezone", "detail": "window config must declare explicit 'timezone' (e.g., 'UTC')."})

    date_basis = window_cfg.get("date_basis", "publication_date")
    if date_basis not in VALID_DATE_BASES:
        errors.append(
            {
                "code": "invalid_date_basis",
                "detail": f"date_basis '{date_basis}' must be one of {sorted(VALID_DATE_BASES)}.",
            }
        )

    allow_preprint_fallback = bool(window_cfg.get("allow_preprint_posted_date", True))
    max_gap_days = window_cfg.get("max_continuity_gap_days", 1)

    prev_end_raw = window_cfg.get("previous_window_end")
    window_drift_detected = False
    if prev_end_raw is not None and not unbounded:
        pe_iso, _, pe_dt, pe_err = parse_date_value(prev_end_raw)
        if pe_err or pe_dt is None:
            errors.append({"code": "invalid_previous_window_end", "detail": pe_err or "invalid previous_window_end."})
        elif ws_dt is not None:
            gap = (ws_dt - pe_dt).days
            if gap < 0:
                window_drift_detected = True
                warnings.append(
                    {
                        "code": "window_overlap",
                        "detail": f"window_start ({ws_iso}) overlaps previous_window_end ({pe_iso}) by {-gap} days.",
                    }
                )
            elif gap > max_gap_days:
                window_drift_detected = True
                errors.append(
                    {
                        "code": "window_gap_drift",
                        "detail": f"Gap of {gap} days between previous_window_end ({pe_iso}) and window_start ({ws_iso}) exceeds max {max_gap_days} day(s).",
                    }
                )

    raw_feeds: list[dict[str, Any]] = []
    for fkey in FEED_ALIAS_KEYS:
        if isinstance(window_cfg.get(fkey), list):
            raw_feeds.extend(f for f in window_cfg[fkey] if isinstance(f, dict))
    raw_feeds.extend(rec_feeds)

    failed_feeds: list[dict[str, Any]] = []
    for idx, f in enumerate(raw_feeds):
        nf = normalize_feed_entry(f, idx)
        if nf["access_status"] in FAILED_FEED_STATUSES or (is_strict_int(nf["http_status"]) and nf["http_status"] >= 400):
            failed_feeds.append(
                {
                    "feed_id": nf["feed_id"],
                    "access_status": nf["access_status"],
                    "http_status": nf["http_status"],
                }
            )

    in_window_ids: list[str] = []
    out_of_window_ids: list[str] = []
    delayed_indexing_ids: list[str] = []
    unbounded_ids: list[str] = []
    missing_date_ids: list[str] = []
    record_window_status: dict[str, str] = {}

    for idx, rec in enumerate(records):
        rid = str(rec.get("canonical_id") or rec.get("id") or rec.get("record_id") or f"rec-{idx + 1}")
        delta_status = str(rec.get("delta_status") or "new").strip().lower()
        parsed, d_errs, d_confs = inspect_record_dates(rec, rid)
        errors.extend(d_errs)
        conflicts.extend(d_confs)

        wstatus, eval_iso, eval_field, undisclosed_delayed = _evaluate_record_window_status(
            parsed, rec, ws_iso, we_iso, date_basis, allow_preprint_fallback, unbounded
        )
        record_window_status[rid] = wstatus

        if wstatus == "unbounded":
            unbounded_ids.append(rid)
        elif wstatus == "missing_date":
            missing_date_ids.append(rid)
            if delta_status == "new":
                errors.append(
                    {
                        "code": "missing_date_for_new_record",
                        "record_id": rid,
                        "detail": f"Record '{rid}' marked '{delta_status}' lacks required '{date_basis}' date.",
                    }
                )
        elif wstatus == "in_window":
            in_window_ids.append(rid)
        elif wstatus == "delayed_indexing_backfill":
            delayed_indexing_ids.append(rid)
            warnings.append(
                {
                    "code": "disclosed_delayed_indexing",
                    "record_id": rid,
                    "detail": (
                        f"Record '{rid}' ({eval_field}={eval_iso} < window_start={ws_iso}) "
                        f"was indexed on {parsed['indexing_date']} and properly disclosed as delayed_indexing_backfill."
                    ),
                }
            )
        else:  # out_of_window
            out_of_window_ids.append(rid)
            if delta_status == "new":
                if undisclosed_delayed:
                    delayed_indexing_ids.append(rid)
                    errors.append(
                        {
                            "code": "undisclosed_delayed_indexing",
                            "record_id": rid,
                            "detail": (
                                f"Old record '{rid}' ({eval_field}={eval_iso} < window_start={ws_iso}) "
                                f"has indexing_date={parsed['indexing_date']} inside window but is pushed as 'new' "
                                "without delayed_indexing=true and backfill_reason."
                            ),
                        }
                    )
                else:
                    errors.append(
                        {
                            "code": "out_of_window_new_record",
                            "record_id": rid,
                            "detail": (
                                f"Record '{rid}' marked 'new' has {eval_field}={eval_iso} outside "
                                f"[{ws_iso}, {we_iso}]."
                            ),
                        }
                    )

    requires_partial = bool(failed_feeds or missing_date_ids or conflicts or window_drift_detected or unbounded)
    ok = len(errors) == 0 and (not args.strict or (not conflicts and not failed_feeds and not unbounded))
    verification_status = (
        "failed"
        if errors
        else ("conflict_detected" if conflicts else ("verified_with_warnings" if (warnings or requires_partial) else "verified"))
    )

    report = {
        "ok": ok,
        "verification_status": verification_status,
        "requires_partial": requires_partial,
        "window_summary": {
            "window_start": ws_iso,
            "window_end": we_iso,
            "timezone": tz,
            "date_basis": date_basis,
            "window_mode": "unbounded" if unbounded else "bounded",
        },
        "summary": {
            "total_records": len(records),
            "in_window_count": len(in_window_ids),
            "out_of_window_count": len(out_of_window_ids),
            "delayed_indexing_count": len(delayed_indexing_ids),
            "unbounded_count": len(unbounded_ids),
            "missing_date_count": len(missing_date_ids),
            "failed_feed_count": len(failed_feeds),
            "conflict_count": len(conflicts),
            "error_count": len(errors),
            "warning_count": len(warnings),
        },
        "record_window_status": record_window_status,
        "in_window_ids": in_window_ids,
        "out_of_window_ids": out_of_window_ids,
        "delayed_indexing_ids": delayed_indexing_ids,
        "unbounded_ids": unbounded_ids,
        "missing_date_ids": missing_date_ids,
        "failed_feeds": failed_feeds,
        "conflicts": conflicts,
        "errors": errors,
        "warnings": warnings,
    }
    write_output(report, args.out)
    return 0 if ok else 1


def _validate_uncertainty(unc: Any, idx: int, seen_ids: set[str]) -> list[dict[str, Any]]:
    errs: list[dict[str, Any]] = []
    if not isinstance(unc, dict):
        return [{"code": "invalid_uncertainty_item", "index": idx, "detail": "Uncertainty entry must be an object."}]

    required_fields = (
        "id",
        "category",
        "severity",
        "affected_ids",
        "http_status",
        "recommended_action",
        "description",
    )
    for key in required_fields:
        if key not in unc:
            errs.append(
                {
                    "code": "missing_uncertainty_field",
                    "index": idx,
                    "field": key,
                    "detail": f"uncertainties[{idx}] missing required field '{key}'.",
                }
            )

    uid = unc.get("id")
    if not isinstance(uid, str) or not uid.strip():
        errs.append({"code": "invalid_uncertainty_id", "index": idx, "detail": "Uncertainty 'id' must be a non-empty string."})
    elif uid in seen_ids:
        errs.append({"code": "duplicate_uncertainty_id", "index": idx, "id": uid, "detail": f"Duplicate uncertainty id '{uid}'."})
    else:
        seen_ids.add(uid)

    cat = unc.get("category")
    if not isinstance(cat, str) or cat not in VALID_UNCERTAINTY_CATEGORIES:
        errs.append(
            {
                "code": "invalid_uncertainty_category",
                "index": idx,
                "category": cat,
                "detail": f"Uncertainty category '{cat}' not in {sorted(VALID_UNCERTAINTY_CATEGORIES)}.",
            }
        )

    sev = unc.get("severity")
    if not isinstance(sev, str) or sev not in VALID_SEVERITIES:
        errs.append(
            {
                "code": "invalid_uncertainty_severity",
                "index": idx,
                "severity": sev,
                "detail": f"Uncertainty severity '{sev}' not in {sorted(VALID_SEVERITIES)}.",
            }
        )

    aff = unc.get("affected_ids")
    if not isinstance(aff, list) or len(aff) == 0 or not all(isinstance(x, str) and x.strip() for x in aff):
        errs.append(
            {
                "code": "invalid_uncertainty_affected_ids",
                "index": idx,
                "detail": "Uncertainty 'affected_ids' must be a non-empty list of non-empty strings.",
            }
        )

    if "http_status" in unc:
        _, http_err = validate_http_status(unc.get("http_status"), f"uncertainties[{idx}]")
        if http_err:
            errs.append({"code": "invalid_uncertainty_http_status", "index": idx, "detail": http_err})

    action = unc.get("recommended_action")
    if not isinstance(action, str) or not action.strip():
        errs.append(
            {
                "code": "invalid_uncertainty_recommended_action",
                "index": idx,
                "detail": "Uncertainty 'recommended_action' must be a non-empty actionable string.",
            }
        )

    desc = unc.get("description")
    if not isinstance(desc, str) or not desc.strip():
        errs.append(
            {
                "code": "invalid_uncertainty_description",
                "index": idx,
                "detail": "Uncertainty 'description' must be a non-empty string.",
            }
        )

    return errs


def cmd_verify_result(args: argparse.Namespace) -> int:
    data = load_json(args.result)
    root = Path(args.root).resolve() if args.root else None

    errors: list[dict[str, Any]] = []
    warnings: list[dict[str, Any]] = []
    conflicts: list[dict[str, Any]] = []
    partial_reasons: list[str] = []

    if not isinstance(data, dict):
        errors.append({"code": "invalid_result_schema", "detail": "result.json root must be a JSON object."})
        write_output({"ok": False, "verification_status": "failed", "errors": errors}, args.out)
        return 1

    # 0. Anti-redundancy check: single canonical schema, zero duplicate alias arrays/objects
    present_item_keys = [k for k in ITEM_ALIAS_KEYS if k in data]
    if len(present_item_keys) > 1:
        errors.append(
            {
                "code": "redundant_alias_array",
                "keys": present_item_keys,
                "detail": f"Redundant item alias arrays {present_item_keys}; emit only one canonical list (e.g., 'delta_records').",
            }
        )
    present_feed_keys = [k for k in FEED_ALIAS_KEYS if k in data]
    if len(present_feed_keys) > 1:
        errors.append(
            {
                "code": "redundant_alias_array",
                "keys": present_feed_keys,
                "detail": f"Redundant feed alias arrays {present_feed_keys}; emit only one canonical list (e.g., 'feed_status').",
            }
        )
    present_window_keys = [k for k in WINDOW_ALIAS_KEYS if k in data]
    if len(present_window_keys) > 1:
        errors.append(
            {
                "code": "redundant_alias_object",
                "keys": present_window_keys,
                "detail": f"Redundant window alias objects {present_window_keys}; emit only one canonical object (e.g., 'window_summary').",
            }
        )

    # 1. case_id
    case_id = data.get("case_id")
    if not isinstance(case_id, str) or not case_id.strip():
        errors.append({"code": "missing_case_id", "detail": "result.json must include a non-empty string 'case_id'."})

    # 2. status
    status = data.get("status")
    if status not in VALID_RESULT_STATUSES:
        errors.append(
            {
                "code": "invalid_status",
                "status": status,
                "detail": f"status must be one of {sorted(VALID_RESULT_STATUSES)}.",
            }
        )

    # 3. window_summary / window extraction (for cross-checking item window_status)
    win_obj = data.get(present_window_keys[0]) if present_window_keys else None
    ws_iso, we_iso, win_unbounded, win_date_basis, win_allow_pre = None, None, False, "publication_date", True
    if isinstance(win_obj, dict):
        win_unbounded = str(win_obj.get("window_mode") or "").strip().lower() == "unbounded"
        if win_unbounded:
            partial_reasons.append("window:unbounded")
        else:
            ws_iso, _, ws_dt, ws_err = parse_date_value(win_obj.get("window_start") or win_obj.get("start"))
            we_iso, _, we_dt, we_err = parse_date_value(win_obj.get("window_end") or win_obj.get("end"))
            if ws_err:
                errors.append({"code": "invalid_window_start", "detail": ws_err})
            if we_err:
                errors.append({"code": "invalid_window_end", "detail": we_err})
            if ws_dt and we_dt and ws_dt > we_dt:
                errors.append({"code": "inverted_window", "detail": f"window_start ({ws_iso}) > window_end ({we_iso})."})
            if ws_iso is None or we_iso is None:
                partial_reasons.append("window:incomplete_bounds")
        win_date_basis = str(win_obj.get("date_basis") or "publication_date")
        win_allow_pre = bool(win_obj.get("allow_preprint_posted_date", True))

    # 4. sources (portable relative POSIX paths with directory prefix + 64-hex lowercase SHA-256)
    sources = data.get("sources")
    if not isinstance(sources, list):
        errors.append({"code": "missing_sources", "detail": "result.json must include a 'sources' list."})
    else:
        if len(sources) == 0 and status not in {"failed", "insufficient_evidence"}:
            errors.append(
                {
                    "code": "empty_sources",
                    "detail": "'sources' cannot be empty unless status is 'failed' or 'insufficient_evidence'.",
                }
            )
        for idx, src in enumerate(sources):
            if not isinstance(src, dict):
                errors.append({"code": "invalid_source_entry", "index": idx, "detail": "Source entry must be an object."})
                continue
            spath = src.get("path")
            portable_ok, portable_err = is_portable_rel_path(spath)
            if not portable_ok:
                errors.append(
                    {
                        "code": "non_portable_source_path",
                        "index": idx,
                        "path": spath,
                        "detail": portable_err,
                    }
                )
            src_status = str(src.get("status") or "readable").strip().lower()
            ssha = src.get("sha256")
            if src_status in UNREADABLE_SOURCE_STATUSES:
                partial_reasons.append(f"source:{spath}:{src_status}")
                if ssha is not None and (not isinstance(ssha, str) or not SHA256_RE.match(ssha)):
                    errors.append(
                        {
                            "code": "invalid_source_sha256",
                            "index": idx,
                            "path": spath,
                            "detail": f"Invalid sha256 '{ssha}' for source '{spath}'.",
                        }
                    )
            else:
                if not isinstance(ssha, str) or not SHA256_RE.match(ssha):
                    errors.append(
                        {
                            "code": "missing_or_invalid_source_sha256",
                            "index": idx,
                            "path": spath,
                            "detail": f"Readable source '{spath}' must include a valid 64-hex lowercase sha256.",
                        }
                    )
                if root is not None and portable_ok:
                    full = root / spath
                    if not full.is_file():
                        errors.append(
                            {
                                "code": "source_file_not_found",
                                "path": spath,
                                "detail": f"Source '{spath}' not found under root '{root}'.",
                            }
                        )
                    elif isinstance(ssha, str) and SHA256_RE.match(ssha):
                        actual_sha, err = sha256_file(full)
                        if err is not None:
                            errors.append({"code": "source_read_error", "path": spath, "detail": err})
                        elif actual_sha != ssha:
                            errors.append(
                                {
                                    "code": "source_sha256_mismatch",
                                    "path": spath,
                                    "detail": f"Source '{spath}' sha256 mismatch: expected {ssha}, actual {actual_sha}.",
                                }
                            )

    # 5. feeds disclosure (single canonical key: feed_status or feeds)
    feeds = data.get(present_feed_keys[0], []) if present_feed_keys else []
    failed_feed_ids: list[str] = []
    if isinstance(feeds, list):
        for idx, feed in enumerate(feeds):
            if not isinstance(feed, dict):
                errors.append({"code": "invalid_feed_entry", "index": idx, "detail": "Feed entry must be an object."})
                continue
            fid = str(feed.get("feed_id") or feed.get("source") or feed.get("name") or f"feed-{idx + 1}")
            fstatus = str(feed.get("access_status") or feed.get("status") or "ok").strip().lower()
            fhttp_val = None
            if "http_status" in feed:
                fhttp_val, fhttp_err = validate_http_status(feed.get("http_status"), f"feed[{fid}]")
                if fhttp_err:
                    errors.append({"code": "invalid_feed_http_status", "feed_id": fid, "detail": fhttp_err})
            is_failed = (
                fstatus in FAILED_FEED_STATUSES
                or fstatus.startswith("rate_limited")
                or (fhttp_val is not None and fhttp_val >= 400)
            )
            if is_failed:
                failed_feed_ids.append(fid)
                partial_reasons.append(f"feed:{fid}:{fstatus}")

    # 6. structured typed uncertainties (7 required fields including integer/null http_status & recommended_action)
    uncertainties = data.get("uncertainties")
    unc_affected: set[str] = set()
    unc_categories: set[str] = set()
    if not isinstance(uncertainties, list):
        errors.append({"code": "missing_uncertainties", "detail": "result.json must include an 'uncertainties' list."})
        uncertainties = []
    else:
        seen_unc_ids: set[str] = set()
        for idx, unc in enumerate(uncertainties):
            errors.extend(_validate_uncertainty(unc, idx, seen_unc_ids))
            if isinstance(unc, dict):
                cat = unc.get("category")
                sev = unc.get("severity")
                if isinstance(cat, str):
                    unc_categories.add(cat)
                    if cat in PARTIAL_FORCING_UNCERTAINTY_CATEGORIES:
                        partial_reasons.append(f"uncertainty:{unc.get('id')}:{cat}")
                    if cat in {"date_conflict", "version_conflict"}:
                        conflicts.append(
                            {
                                "code": cat,
                                "uncertainty_id": unc.get("id"),
                                "affected_ids": unc.get("affected_ids"),
                                "detail": unc.get("description"),
                            }
                        )
                if sev == "blocking":
                    partial_reasons.append(f"blocking_uncertainty:{unc.get('id')}")
                aff = unc.get("affected_ids")
                if isinstance(aff, list):
                    for aid in aff:
                        if isinstance(aid, str):
                            unc_affected.add(aid)

    for fid in failed_feed_ids:
        if fid not in unc_affected or not ({"failed_feed", "rate_limited"} & unc_categories):
            errors.append(
                {
                    "code": "undisclosed_failed_feed",
                    "feed_id": fid,
                    "detail": f"Failed/rate-limited feed '{fid}' must be disclosed in structured 'uncertainties' with affected_ids containing '{fid}'.",
                }
            )

    # 7. baseline_status check
    baseline_status = str(data.get("baseline_status") or "present").strip().lower()
    if baseline_status in {"missing", "incomplete", "unavailable", "corrupted"}:
        partial_reasons.append(f"baseline:{baseline_status}")

    # 8. tracked items validation (single canonical list)
    items = data.get(present_item_keys[0], []) if present_item_keys else []
    if not isinstance(items, list):
        errors.append({"code": "invalid_items_list", "detail": "Canonical items field must be a JSON list."})
        items = []

    seen_alert_keys: set[str] = set()
    for idx, item in enumerate(items):
        if not isinstance(item, dict):
            errors.append({"code": "invalid_tracked_item", "index": idx, "detail": "Tracked item must be an object."})
            continue
        rid = str(item.get("canonical_id") or item.get("id") or f"item-{idx + 1}")

        # Forbid nested alias arrays
        if "version_chain" in item and "versions" in item:
            errors.append(
                {
                    "code": "redundant_alias_array",
                    "record_id": rid,
                    "keys": ["version_chain", "versions"],
                    "detail": f"Item '{rid}' has redundant nested alias lists 'version_chain' and 'versions'.",
                }
            )

        # delta_status
        dstatus = item.get("delta_status")
        if dstatus not in VALID_DELTA_STATUSES:
            errors.append(
                {
                    "code": "invalid_delta_status",
                    "record_id": rid,
                    "detail": f"Item '{rid}' delta_status '{dstatus}' not in {sorted(VALID_DELTA_STATUSES)}.",
                }
            )
        if is_retracted_record(item) and dstatus in {"new", "already_known"}:
            errors.append(
                {
                    "code": "retracted_misclassified",
                    "record_id": rid,
                    "detail": f"Retracted/withdrawn item '{rid}' cannot have delta_status '{dstatus}'.",
                }
            )
        if dstatus == "already_known" and item.get("suppress_alert") is False:
            errors.append(
                {
                    "code": "invalid_alert_suppression",
                    "record_id": rid,
                    "detail": f"Item '{rid}' with delta_status='already_known' must have suppress_alert=true.",
                }
            )
        if dstatus == "retracted_or_withdrawn" and item.get("suppress_alert") is True:
            errors.append(
                {
                    "code": "invalid_alert_suppression",
                    "record_id": rid,
                    "detail": f"Retracted item '{rid}' must not be suppressed (suppress_alert must be false).",
                }
            )

        # Explicit integer version_num >= 1
        vnum = item.get("version_num")
        if not is_strict_int(vnum) or vnum < 1:
            errors.append(
                {
                    "code": "invalid_version_num",
                    "record_id": rid,
                    "version_num": vnum,
                    "detail": f"Item '{rid}' must have an explicit integer version_num >= 1 (got {vnum!r}).",
                }
            )

        # Check version_chain entries if present
        vchain = item.get("version_chain")
        if isinstance(vchain, list):
            for vidx, vc in enumerate(vchain):
                if isinstance(vc, dict) and "version_num" in vc:
                    vc_vnum = vc.get("version_num")
                    if not is_strict_int(vc_vnum) or vc_vnum < 1:
                        errors.append(
                            {
                                "code": "invalid_version_num",
                                "record_id": rid,
                                "detail": f"Item '{rid}' version_chain[{vidx}].version_num must be integer >= 1 (got {vc_vnum!r}).",
                            }
                        )

        # Explicit window_status
        wstatus = item.get("window_status")
        if not isinstance(wstatus, str) or wstatus not in VALID_WINDOW_STATUSES:
            errors.append(
                {
                    "code": "invalid_window_status",
                    "record_id": rid,
                    "window_status": wstatus,
                    "detail": f"Item '{rid}' must have explicit window_status in {sorted(VALID_WINDOW_STATUSES)} (got {wstatus!r}).",
                }
            )
        else:
            if "in_window" in item and isinstance(item["in_window"], bool):
                expected_in = wstatus == "in_window"
                if item["in_window"] != expected_in:
                    errors.append(
                        {
                            "code": "window_status_mismatch",
                            "record_id": rid,
                            "detail": f"Item '{rid}' has in_window={item['in_window']} conflicting with window_status='{wstatus}'.",
                        }
                    )
            if wstatus == "out_of_window" and dstatus == "new":
                errors.append(
                    {
                        "code": "out_of_window_new_record",
                        "record_id": rid,
                        "detail": f"Item '{rid}' cannot be delta_status='new' with window_status='out_of_window' (use 'delayed_indexing_backfill' if disclosed).",
                    }
                )
            if wstatus == "unbounded":
                partial_reasons.append(f"unbounded_item:{rid}")
            if wstatus == "missing_date":
                partial_reasons.append(f"missing_date:{rid}")

        # Dates & chronological checks
        parsed, d_errs, d_confs = inspect_record_dates(item, rid)
        errors.extend(d_errs)
        conflicts.extend(d_confs)

        if dstatus == "new" and not (parsed["publication_date"] or parsed["preprint_posted_date"] or parsed["indexing_date"]):
            partial_reasons.append(f"missing_date:{rid}")

        # Cross-verify window_status against window_summary bounds when bounded
        if isinstance(win_obj, dict) and not win_unbounded and ws_iso and we_iso and wstatus in VALID_WINDOW_STATUSES:
            expected_ws, _, _, _ = _evaluate_record_window_status(
                parsed, item, ws_iso, we_iso, win_date_basis, win_allow_pre, False
            )
            if expected_ws != wstatus:
                errors.append(
                    {
                        "code": "window_status_mismatch",
                        "record_id": rid,
                        "detail": (
                            f"Item '{rid}' declared window_status='{wstatus}' but dates evaluate to "
                            f"'{expected_ws}' for [{ws_iso}, {we_iso}] ({win_date_basis})."
                        ),
                    }
                )

        # Double-counting check
        dkey = item.get("dedup_key")
        if isinstance(dkey, str) and dkey.strip() and dstatus in {"new", "updated"}:
            if dkey in seen_alert_keys:
                errors.append(
                    {
                        "code": "duplicate_canonical_work",
                        "record_id": rid,
                        "dedup_key": dkey,
                        "detail": f"Duplicate canonical dedup_key '{dkey}' in active alerts (double-counting).",
                    }
                )
            seen_alert_keys.add(dkey)

    # 9. Embedded conflicts list
    embedded_conflicts = data.get("conflicts")
    if isinstance(embedded_conflicts, list) and len(embedded_conflicts) > 0:
        for c in embedded_conflicts:
            conflicts.append(c if isinstance(c, dict) else {"code": "embedded_conflict", "detail": str(c)})

    if conflicts:
        partial_reasons.append(f"unresolved_conflicts:{len(conflicts)}")

    # 10. Honest partial / insufficient_evidence & conflict-aware status enforcement
    if status == "completed" and partial_reasons:
        errors.append(
            {
                "code": "dishonest_completed_status",
                "detail": (
                    f"status is 'completed' despite unresolved blockers/gaps: {sorted(set(partial_reasons))}. "
                    "Must use status='partial' or 'insufficient_evidence' and disclose all blockers in 'uncertainties'."
                ),
            }
        )

    if status in {"partial", "insufficient_evidence"} and len(uncertainties) == 0:
        errors.append(
            {
                "code": "empty_uncertainties_on_partial",
                "detail": f"status is '{status}' but 'uncertainties' is empty; every gap/blocker must be explicitly logged.",
            }
        )

    if data.get("global_completeness_claimed") is True and (failed_feed_ids or partial_reasons):
        errors.append(
            {
                "code": "invalid_global_completeness_claim",
                "detail": "Cannot set global_completeness_claimed=true when feeds failed or snapshot coverage is partial.",
            }
        )

    has_errors = len(errors) > 0
    has_conflicts = len(conflicts) > 0
    if has_errors:
        verification_status = "failed"
    elif has_conflicts:
        verification_status = "conflict_detected"
    elif status in {"partial", "insufficient_evidence"} or warnings:
        verification_status = "verified_with_warnings"
    else:
        verification_status = "verified"

    ok = not has_errors
    report = {
        "ok": ok,
        "verification_status": verification_status,
        "result_status": status,
        "case_id": case_id,
        "summary": {
            "source_count": len(sources) if isinstance(sources, list) else 0,
            "feed_count": len(feeds) if isinstance(feeds, list) else 0,
            "failed_feed_count": len(failed_feed_ids),
            "tracked_item_count": len(items),
            "uncertainty_count": len(uncertainties),
            "conflict_count": len(conflicts),
            "partial_reason_count": len(set(partial_reasons)),
            "error_count": len(errors),
            "warning_count": len(warnings),
        },
        "partial_reasons": sorted(set(partial_reasons)),
        "conflicts": conflicts,
        "errors": errors,
        "warnings": warnings,
    }
    write_output(report, args.out)
    return 0 if ok else 1


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="tracking_audit.py",
        description="Deterministic 3-gate audit CLI for Latest Literature Discovery & Tracking Skill (R2).",
    )
    sub = parser.add_subparsers(dest="command", required=True)

    p_dd = sub.add_parser(
        "dedup-delta",
        help="Canonicalize IDs, link preprint-to-journal versions with integer version_num, and compute delta.",
    )
    p_dd.add_argument("--current", required=True, help="Path to current snapshot JSON.")
    p_dd.add_argument("--baseline", default=None, help="Path to prior baseline snapshot JSON.")
    p_dd.add_argument("--out", default=None, help="Optional output JSON report path.")
    p_dd.add_argument("--strict", action="store_true", help="Exit non-zero if conflicts or missing baseline occur.")
    p_dd.set_defaults(func=cmd_dedup_delta)

    p_vw = sub.add_parser(
        "verify-window",
        help="Verify exact date-window filtering, explicit window_status, delayed-indexing, and feed coverage.",
    )
    p_vw.add_argument("--window", required=True, help="Path to window configuration JSON.")
    p_vw.add_argument("--records", required=True, help="Path to delta report or records JSON.")
    p_vw.add_argument("--out", default=None, help="Optional output JSON report path.")
    p_vw.add_argument("--strict", action="store_true", help="Exit non-zero if conflicts, unbounded window, or failed feeds occur.")
    p_vw.set_defaults(func=cmd_verify_window)

    p_vr = sub.add_parser(
        "verify-result",
        help="Verify single-canonical result.json, portable POSIX SHA-256 sources, typed uncertainties, and honest status.",
    )
    p_vr.add_argument("--result", required=True, help="Path to result.json.")
    p_vr.add_argument("--root", default=None, help="Optional root directory to verify source file existence & SHA-256.")
    p_vr.add_argument("--out", default=None, help="Optional output JSON report path.")
    p_vr.set_defaults(func=cmd_verify_result)

    return parser


def main(argv: list[str] | None = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)
    try:
        return int(args.func(args))
    except FileNotFoundError as exc:
        err = {"ok": False, "verification_status": "failed", "errors": [{"code": "file_not_found", "detail": str(exc)}]}
        print(json.dumps(err, ensure_ascii=False, indent=2))
        return 1
    except json.JSONDecodeError as exc:
        err = {"ok": False, "verification_status": "failed", "errors": [{"code": "invalid_json", "detail": str(exc)}]}
        print(json.dumps(err, ensure_ascii=False, indent=2))
        return 1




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
    sys.exit(main())
