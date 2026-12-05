#!/usr/bin/env python3
"""Deterministic audit CLI for Latest Literature Discovery & Tracking Skill.

Pure Python 3 standard library implementation with three subcommands:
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
from datetime import date, datetime
from pathlib import Path
from typing import Any

VALID_DELTA_STATUSES = {
    "new",
    "updated",
    "already_known",
    "retracted_or_withdrawn",
}

VALID_DATE_BASES = {
    "publication_date",
    "preprint_posted_date",
    "indexing_date",
}

VALID_RESULT_STATUSES = {"completed", "partial", "failed", "blocked"}

FAILED_FEED_STATUSES = {
    "failed",
    "rate_limited",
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

SHA256_RE = re.compile(r"^[0-9a-f]{64}$")
DOI_PREFIX_RE = re.compile(r"^(?:https?://(?:dx\.)?doi\.org/|doi:\s*)", re.IGNORECASE)
ARXIV_PREFIX_RE = re.compile(r"^(?:https?://arxiv\.org/(?:abs|pdf)/|arxiv:\s*)", re.IGNORECASE)
ARXIV_NEW_RE = re.compile(r"^(\d{4}\.\d{4,5})(?:v(\d+))?(?:\.pdf)?$", re.IGNORECASE)
ARXIV_OLD_RE = re.compile(r"^([a-z\-]+(?:\.[a-z\-]+)?/\d{7})(?:v(\d+))?(?:\.pdf)?$", re.IGNORECASE)
DATE_ISO_RE = re.compile(r"^(\d{4})-(\d{2})-(\d{2})(?:[T\s]\d{2}:\d{2}(?::\d{2}(?:\.\d+)?)?(?:Z|[+-]\d{2}:?\d{2})?)?$")
INT_DATE_RE = re.compile(r"^(\d{4})(\d{2})(\d{2})$")
NON_ALNUM_RE = re.compile(r"[^a-z0-9]+")
DRIVE_LETTER_RE = re.compile(r"^[A-Za-z]:")


def load_json(path: str) -> Any:
    p = Path(path)
    if not p.is_file():
        raise FileNotFoundError(f"JSON file not found: {path}")
    with p.open("r", encoding="utf-8") as fh:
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


def is_portable_rel_path(raw: Any) -> bool:
    if not isinstance(raw, str) or not raw.strip():
        return False
    s = raw.strip()
    if s.startswith("/") or s.startswith("\\") or "\\" in s:
        return False
    if DRIVE_LETTER_RE.match(s):
        return False
    parts = s.split("/")
    if any(part in ("", ".", "..") for part in parts):
        return False
    return True


def is_strict_int(value: Any) -> bool:
    return isinstance(value, int) and not isinstance(value, bool)


def validate_int_year(raw: Any) -> tuple[int | None, str | None]:
    if raw is None:
        return None, None
    if not is_strict_int(raw):
        return None, f"year must be an integer (not {type(raw).__name__}): {raw!r}"
    if raw < 1900 or raw > 2100:
        return None, f"year out of plausible range [1900, 2100]: {raw}"
    return raw, None


def parse_date_value(raw: Any) -> tuple[str | None, int | None, date | None, str | None]:
    """Parse ISO YYYY-MM-DD (or ISO-8601 timestamp) or integer YYYYMMDD.

    Returns (iso_yyyy_mm_dd, int_yyyymmdd, date_obj, error_msg).
    """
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
    if s.isdigit():
        return s
    return None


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


def infer_version_type(record: dict[str, Any]) -> str:
    vt = str(record.get("version_type") or record.get("publication_type") or "").strip().lower()
    if vt in FORMAL_VERSION_TYPES:
        return "formal_publication"
    if vt in PREPRINT_VERSION_TYPES:
        return "preprint"
    if record.get("journal") or record.get("publication_date"):
        return "formal_publication"
    if record.get("arxiv_id") or record.get("preprint_id") or record.get("preprint_posted_date"):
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


def extract_record_list(payload: Any) -> tuple[list[dict[str, Any]], list[dict[str, Any]]]:
    """Extract (records, feeds) from flexible JSON shapes."""
    feeds: list[dict[str, Any]] = []
    if isinstance(payload, list):
        return [r for r in payload if isinstance(r, dict)], feeds
    if isinstance(payload, dict):
        if isinstance(payload.get("feeds"), list):
            feeds = [f for f in payload["feeds"] if isinstance(f, dict)]
        for key in ("records", "canonical_works", "tracked_items", "items", "papers"):
            val = payload.get(key)
            if isinstance(val, list):
                return [r for r in val if isinstance(r, dict)], feeds
    return [], feeds


def inspect_record_dates(record: dict[str, Any], rid: str) -> tuple[dict[str, Any], list[dict[str, Any]], list[dict[str, Any]]]:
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
        iso_s, int_d, dt_obj, derr = parse_date_value(record.get(field))
        if derr:
            errors.append({"code": "invalid_date", "record_id": rid, "field": field, "detail": derr})
        parsed[field] = iso_s
        parsed[f"{field}_int"] = int_d
        date_objs[field] = dt_obj

    pub_dt = date_objs["publication_date"]
    pre_dt = date_objs["preprint_posted_date"]
    idx_dt = date_objs["indexing_date"]

    # Chronological inversion checks
    if pub_dt and pre_dt and pub_dt < pre_dt:
        conflicts.append(
            {
                "code": "chronological_inversion",
                "record_id": rid,
                "detail": f"publication_date ({pub_dt.isoformat()}) precedes preprint_posted_date ({pre_dt.isoformat()}).",
            }
        )
    if idx_dt and pub_dt and idx_dt < pub_dt:
        # Indexing before formal publication can happen for online-first/ahead-of-print,
        # so flag as conflict only if > 365 days or explicitly inconsistent; warn otherwise.
        delta_days = (pub_dt - idx_dt).days
        if delta_days > 365:
            conflicts.append(
                {
                    "code": "chronological_inversion",
                    "record_id": rid,
                    "detail": f"indexing_date ({idx_dt.isoformat()}) precedes publication_date ({pub_dt.isoformat()}) by {delta_days} days.",
                }
            )

    # Year vs primary date consistency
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
    if arxiv_ver is None and is_strict_int(record.get("version_num")):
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

    # Explicit cross-links for preprint-to-journal linking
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
    records: list[dict[str, Any]],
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
            errors.append({"code": "duplicate_record_id", "record_id": rid, "detail": f"Duplicate record id '{rid}' in input snapshot."})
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
        # Choose canonical member: formal_publication > preprint > unknown, higher version, more complete dates, lexical id
        def rank_member(m: dict[str, Any]) -> tuple[int, int, int, str]:
            vt = m["version_type"]
            vt_rank = 2 if vt == "formal_publication" else (1 if vt == "preprint" else 0)
            ver_num = m["keys"]["arxiv_ver"] or 0
            completeness = sum(
                1
                for f in ("publication_date", "preprint_posted_date", "indexing_date", "year")
                if m["dates"].get(f) is not None
            )
            return (vt_rank, ver_num, completeness, m["id"])

        ordered = sorted(members, key=rank_member, reverse=True)
        canon = ordered[0]
        rec_c = canon["record"]

        # Merge best available dates & identifiers across the linked cluster
        all_keys = [m["keys"] for m in members]
        dedup_key = compute_dedup_key(all_keys, canon["id"])
        all_link_keys = sorted({lk for k in all_keys for lk in k["link_keys"]})

        # Detect cross-record conflicts within cluster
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

        retracted_flags = {m["retracted"] for m in members}
        cluster_retracted = True in retracted_flags

        # Merged dates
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

        # Cross-member chronological inversion check
        if merged_pub and merged_pre and merged_pub < merged_pre:
            conflicts.append(
                {
                    "code": "chronological_inversion",
                    "dedup_key": dedup_key,
                    "record_ids": [m["id"] for m in members],
                    "detail": f"Merged publication_date ({merged_pub}) precedes preprint_posted_date ({merged_pre}).",
                }
            )

        max_ver = max((m["keys"]["arxiv_ver"] or 0 for m in members), default=0) or None
        merged_doi = canon["keys"]["doi"] or next((m["keys"]["doi"] for m in ordered if m["keys"]["doi"]), None)
        merged_arxiv = canon["keys"]["arxiv_root"] or next(
            (m["keys"]["arxiv_root"] for m in ordered if m["keys"]["arxiv_root"]), None
        )

        version_chain = []
        for m in members:
            version_chain.append(
                {
                    "record_id": m["id"],
                    "version_type": m["version_type"],
                    "version_num": m["keys"]["arxiv_ver"],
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
                "version_num": max_ver,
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
    current_records, current_feeds = extract_record_list(current_payload)

    baseline_records: list[dict[str, Any]] = []
    baseline_missing = False
    if args.baseline:
        baseline_payload = load_json(args.baseline)
        baseline_records, _ = extract_record_list(baseline_payload)
    else:
        baseline_missing = True

    cur_clusters, cur_suppressed, cur_errors, cur_conflicts = cluster_records(current_records)
    base_clusters, _, base_errors, _ = cluster_records(baseline_records) if baseline_records else ([], [], [], [])

    warnings: list[dict[str, Any]] = []
    if baseline_missing:
        warnings.append(
            {
                "code": "missing_baseline",
                "detail": "No baseline snapshot provided; all non-retracted records default to 'new' and status must be 'partial'.",
            }
        )

    # Index baseline clusters by every link_key and dedup_key
    base_index: dict[str, dict[str, Any]] = {}
    for bc in base_clusters:
        base_index[bc["dedup_key"]] = bc
        for lk in bc["link_keys"]:
            base_index[lk] = bc

    delta_counts = {k: 0 for k in sorted(VALID_DELTA_STATUSES)}
    canonical_works: list[dict[str, Any]] = []

    for cc in cur_clusters:
        matched_base = base_index.get(cc["dedup_key"])
        if matched_base is None:
            for lk in cc["link_keys"]:
                if lk in base_index:
                    matched_base = base_index[lk]
                    break

        update_reasons: list[str] = []
        if cc["retracted"]:
            delta_status = "retracted_or_withdrawn"
            suppress_alert = False
            update_reasons.append("retraction_or_withdrawal_notice")
        elif matched_base is None:
            delta_status = "new"
            suppress_alert = False
        else:
            # Check for material updates since baseline
            if matched_base["version_type"] == "preprint" and cc["version_type"] == "formal_publication":
                update_reasons.append("preprint_to_journal_upgrade")
            if (cc["version_num"] or 0) > (matched_base["version_num"] or 0):
                update_reasons.append(f"preprint_version_bump:v{matched_base['version_num'] or 1}->v{cc['version_num']}")
            if cc["doi"] and not matched_base["doi"]:
                update_reasons.append("doi_assigned")
            if cc["publication_date"] and cc["publication_date"] != matched_base["publication_date"]:
                update_reasons.append("publication_date_updated")
            if any(v.get("version_type") == "erratum" for v in cc["version_chain"]):
                update_reasons.append("erratum_or_corrigendum")

            if update_reasons:
                delta_status = "updated"
                suppress_alert = False
            else:
                delta_status = "already_known"
                suppress_alert = True

        delta_counts[delta_status] += 1
        work_out = {k: v for k, v in cc.items() if k != "link_keys"}
        work_out["delta_status"] = delta_status
        work_out["suppress_alert"] = suppress_alert
        work_out["baseline_match_key"] = matched_base["dedup_key"] if matched_base else None
        work_out["update_reasons"] = update_reasons
        canonical_works.append(work_out)

    # 100% conservation verification
    accounted_ids = {m for w in canonical_works for m in w["member_ids"]}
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
            "canonical_work_count": len(canonical_works),
            "suppressed_duplicate_count": len(cur_suppressed),
            "conservation_ok": conservation_ok,
            "delta_counts": delta_counts,
            "conflict_count": len(cur_conflicts),
            "error_count": len(all_errors),
            "warning_count": len(warnings),
        },
        "canonical_works": canonical_works,
        "suppressed_duplicates": cur_suppressed,
        "feeds": current_feeds,
        "conflicts": cur_conflicts,
        "errors": all_errors,
        "warnings": warnings,
    }
    write_output(report, args.out)
    return 0 if ok else 1


def cmd_verify_window(args: argparse.Namespace) -> int:
    window_cfg = load_json(args.window)
    records_payload = load_json(args.records)
    records, rec_feeds = extract_record_list(records_payload)

    errors: list[dict[str, Any]] = []
    warnings: list[dict[str, Any]] = []
    conflicts: list[dict[str, Any]] = []

    if not isinstance(window_cfg, dict):
        errors.append({"code": "invalid_window_config", "detail": "window config must be a JSON object."})
        write_output({"ok": False, "errors": errors}, args.out)
        return 1

    ws_iso, _, ws_dt, ws_err = parse_date_value(window_cfg.get("window_start"))
    we_iso, _, we_dt, we_err = parse_date_value(window_cfg.get("window_end"))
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

    # Window continuity / drift check against previous_window_end
    prev_end_raw = window_cfg.get("previous_window_end")
    window_drift_detected = False
    if prev_end_raw is not None:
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

    # Check feeds from window config or records payload
    feeds = []
    if isinstance(window_cfg.get("feeds"), list):
        feeds.extend(f for f in window_cfg["feeds"] if isinstance(f, dict))
    feeds.extend(rec_feeds)

    failed_feeds: list[dict[str, Any]] = []
    for f in feeds:
        fstatus = str(f.get("access_status") or f.get("status") or "ok").strip().lower()
        if fstatus in FAILED_FEED_STATUSES:
            failed_feeds.append(
                {
                    "feed_id": f.get("feed_id") or f.get("name") or "<unnamed_feed>",
                    "access_status": fstatus,
                }
            )

    in_window_ids: list[str] = []
    out_of_window_ids: list[str] = []
    delayed_indexing_ids: list[str] = []
    missing_date_ids: list[str] = []

    for idx, rec in enumerate(records):
        rid = str(rec.get("canonical_id") or rec.get("id") or rec.get("record_id") or f"rec-{idx + 1}")
        delta_status = str(rec.get("delta_status") or "new").strip().lower()
        parsed, d_errs, d_confs = inspect_record_dates(rec, rid)
        errors.extend(d_errs)
        conflicts.extend(d_confs)

        pub_iso = parsed["publication_date"]
        pre_iso = parsed["preprint_posted_date"]
        idx_iso = parsed["indexing_date"]

        # Choose evaluated date according to date_basis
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
            missing_date_ids.append(rid)
            if delta_status == "new":
                errors.append(
                    {
                        "code": "missing_date_for_new_record",
                        "record_id": rid,
                        "detail": f"Record '{rid}' marked '{delta_status}' lacks required '{date_basis}' date.",
                    }
                )
            continue

        if ws_iso is None or we_iso is None:
            continue

        in_win = ws_iso <= eval_iso <= we_iso
        idx_in_win = bool(idx_iso and ws_iso <= idx_iso <= we_iso)
        is_delayed_flagged = bool(rec.get("delayed_indexing")) and bool(str(rec.get("backfill_reason") or "").strip())

        if in_win:
            in_window_ids.append(rid)
        else:
            out_of_window_ids.append(rid)
            if delta_status == "new":
                if idx_in_win and eval_iso < ws_iso:
                    delayed_indexing_ids.append(rid)
                    if is_delayed_flagged:
                        warnings.append(
                            {
                                "code": "disclosed_delayed_indexing",
                                "record_id": rid,
                                "detail": (
                                    f"Record '{rid}' ({eval_field}={eval_iso} < window_start={ws_iso}) "
                                    f"was indexed on {idx_iso} and properly disclosed as delayed_indexing backfill."
                                ),
                            }
                        )
                    else:
                        errors.append(
                            {
                                "code": "undisclosed_delayed_indexing",
                                "record_id": rid,
                                "detail": (
                                    f"Old record '{rid}' ({eval_field}={eval_iso} < window_start={ws_iso}) "
                                    f"has indexing_date={idx_iso} inside window but is pushed as 'new' without "
                                    "delayed_indexing=true and backfill_reason."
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

    requires_partial = bool(failed_feeds or missing_date_ids or conflicts or window_drift_detected)
    ok = len(errors) == 0 and (not args.strict or (not conflicts and not failed_feeds))
    verification_status = (
        "failed"
        if errors
        else ("conflict_detected" if conflicts else ("verified_with_warnings" if (warnings or requires_partial) else "verified"))
    )

    report = {
        "ok": ok,
        "verification_status": verification_status,
        "requires_partial": requires_partial,
        "window": {
            "window_start": ws_iso,
            "window_end": we_iso,
            "timezone": tz,
            "date_basis": date_basis,
        },
        "summary": {
            "total_records": len(records),
            "in_window_count": len(in_window_ids),
            "out_of_window_count": len(out_of_window_ids),
            "delayed_indexing_count": len(delayed_indexing_ids),
            "missing_date_count": len(missing_date_ids),
            "failed_feed_count": len(failed_feeds),
            "conflict_count": len(conflicts),
            "error_count": len(errors),
            "warning_count": len(warnings),
        },
        "in_window_ids": in_window_ids,
        "out_of_window_ids": out_of_window_ids,
        "delayed_indexing_ids": delayed_indexing_ids,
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

    for key in ("id", "category", "severity", "affected_ids", "description"):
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

    # 3. sources (portable relative POSIX paths + 64-hex lowercase SHA-256)
    sources = data.get("sources")
    if not isinstance(sources, list):
        errors.append({"code": "missing_sources", "detail": "result.json must include a 'sources' list."})
    else:
        if len(sources) == 0 and status != "failed":
            errors.append({"code": "empty_sources", "detail": "'sources' cannot be empty unless status is 'failed'."})
        for idx, src in enumerate(sources):
            if not isinstance(src, dict):
                errors.append({"code": "invalid_source_entry", "index": idx, "detail": "Source entry must be an object."})
                continue
            spath = src.get("path")
            if not is_portable_rel_path(spath):
                errors.append(
                    {
                        "code": "non_portable_source_path",
                        "index": idx,
                        "path": spath,
                        "detail": f"Source path '{spath}' must be a portable relative POSIX path.",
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
                if root is not None and is_portable_rel_path(spath):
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

    # 4. feeds disclosure
    feeds = data.get("feeds", [])
    failed_feed_ids: list[str] = []
    if isinstance(feeds, list):
        for idx, feed in enumerate(feeds):
            if not isinstance(feed, dict):
                errors.append({"code": "invalid_feed_entry", "index": idx, "detail": "Feed entry must be an object."})
                continue
            fid = str(feed.get("feed_id") or feed.get("name") or f"feed-{idx + 1}")
            fstatus = str(feed.get("access_status") or feed.get("status") or "ok").strip().lower()
            if fstatus in FAILED_FEED_STATUSES:
                failed_feed_ids.append(fid)
                partial_reasons.append(f"feed:{fid}:{fstatus}")

    # 5. structured typed uncertainties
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

    # Ensure every failed feed is disclosed in uncertainties
    for fid in failed_feed_ids:
        if fid not in unc_affected and not ({"failed_feed", "rate_limited"} & unc_categories):
            errors.append(
                {
                    "code": "undisclosed_failed_feed",
                    "feed_id": fid,
                    "detail": f"Failed/rate-limited feed '{fid}' must be disclosed in structured 'uncertainties'.",
                }
            )

    # 6. baseline_status check
    baseline_status = str(data.get("baseline_status") or "present").strip().lower()
    if baseline_status in {"missing", "incomplete", "unavailable", "corrupted"}:
        partial_reasons.append(f"baseline:{baseline_status}")

    # 7. tracked_items / records / canonical_works validation
    items = (
        data.get("tracked_items")
        if isinstance(data.get("tracked_items"), list)
        else (
            data.get("canonical_works")
            if isinstance(data.get("canonical_works"), list)
            else (data.get("records") if isinstance(data.get("records"), list) else [])
        )
    )

    seen_alert_keys: set[str] = set()
    for idx, item in enumerate(items):
        if not isinstance(item, dict):
            errors.append({"code": "invalid_tracked_item", "index": idx, "detail": "Tracked item must be an object."})
            continue
        rid = str(item.get("canonical_id") or item.get("id") or f"item-{idx + 1}")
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

        parsed, d_errs, d_confs = inspect_record_dates(item, rid)
        errors.extend(d_errs)
        conflicts.extend(d_confs)

        if dstatus == "new" and not (parsed["publication_date"] or parsed["preprint_posted_date"] or parsed["indexing_date"]):
            partial_reasons.append(f"missing_date:{rid}")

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

    # 8. Embedded conflicts list
    embedded_conflicts = data.get("conflicts")
    if isinstance(embedded_conflicts, list) and len(embedded_conflicts) > 0:
        for c in embedded_conflicts:
            conflicts.append(c if isinstance(c, dict) else {"code": "embedded_conflict", "detail": str(c)})

    if conflicts:
        partial_reasons.append(f"unresolved_conflicts:{len(conflicts)}")

    # 9. Honest partial & conflict-aware status enforcement
    if status == "completed" and partial_reasons:
        errors.append(
            {
                "code": "dishonest_completed_status",
                "detail": (
                    f"status is 'completed' despite unresolved blockers/gaps: {sorted(set(partial_reasons))}. "
                    "Must use status='partial' and disclose all blockers in 'uncertainties'."
                ),
            }
        )

    if status == "partial" and len(uncertainties) == 0:
        errors.append(
            {
                "code": "empty_uncertainties_on_partial",
                "detail": "status is 'partial' but 'uncertainties' is empty; every gap/blocker must be explicitly logged.",
            }
        )

    if data.get("global_completeness_claimed") is True and (failed_feed_ids or partial_reasons):
        errors.append(
            {
                "code": "invalid_global_completeness_claim",
                "detail": "Cannot set global_completeness_claimed=true when feeds failed or snapshot coverage is partial.",
            }
        )

    # Conflict-aware verification status
    has_errors = len(errors) > 0
    has_conflicts = len(conflicts) > 0
    if has_errors:
        verification_status = "failed"
    elif has_conflicts:
        verification_status = "conflict_detected"
    elif status == "partial" or warnings:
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
        description="Deterministic audit CLI for Latest Literature Discovery & Tracking Skill.",
    )
    sub = parser.add_subparsers(dest="command", required=True)

    p_dd = sub.add_parser(
        "dedup-delta",
        help="Canonicalize IDs, link preprint-to-journal versions, and compute delta against baseline.",
    )
    p_dd.add_argument("--current", required=True, help="Path to current snapshot JSON.")
    p_dd.add_argument("--baseline", default=None, help="Path to prior baseline snapshot JSON.")
    p_dd.add_argument("--out", default=None, help="Optional output JSON report path.")
    p_dd.add_argument("--strict", action="store_true", help="Exit non-zero if conflicts or missing baseline occur.")
    p_dd.set_defaults(func=cmd_dedup_delta)

    p_vw = sub.add_parser(
        "verify-window",
        help="Verify exact date-window filtering, delayed-indexing disclosures, and feed coverage.",
    )
    p_vw.add_argument("--window", required=True, help="Path to window configuration JSON.")
    p_vw.add_argument("--records", required=True, help="Path to delta report or records JSON.")
    p_vw.add_argument("--out", default=None, help="Optional output JSON report path.")
    p_vw.add_argument("--strict", action="store_true", help="Exit non-zero if conflicts or failed feeds occur.")
    p_vw.set_defaults(func=cmd_verify_window)

    p_vr = sub.add_parser(
        "verify-result",
        help="Verify Harbor result.json schema, portable SHA-256 sources, typed uncertainties, and honest status.",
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


if __name__ == "__main__":
    sys.exit(main())
