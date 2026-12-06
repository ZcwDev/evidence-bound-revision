#!/usr/bin/env python3
"""Deterministic audit CLI for Patent & Technical Literature Search Skill (r2).

Pure Python 3 standard library implementation with three subcommands:
  1. dedup-patents     --records <json> [--out <json>] [--strict]
  2. verify-screening  --plan <json> --results <json> [--out <json>]
  3. verify-result     --result <json> [--out <json>] [--allow-input-access-tier]
"""

from __future__ import annotations

import argparse
import json
import re
import sys
from collections import defaultdict
from datetime import datetime
from pathlib import Path
from typing import Any

# WIPO ST.16 common patent kind codes (ordered longest-first for suffix matching)
KNOWN_KIND_CODES = (
    "A1", "A2", "A3", "A4", "A8", "A9",
    "B1", "B2", "B3", "B8", "B9",
    "C1", "C2", "C3",
    "P1", "P2", "P3",
    "S1", "T1", "T2", "T3", "U1", "U8", "Y1", "Y2",
    "A", "B", "C", "E", "H", "P", "S", "T", "U", "Y",
)

PREGRANT_KIND_PREFIXES = ("A",)
GRANTED_KIND_PREFIXES = ("B", "C", "E", "P", "S", "Y")

FAILED_SOURCE_STATUSES = {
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
}

INACTIVE_LEGAL_STATUSES = {
    "expired",
    "withdrawn",
    "rejected",
    "lapsed",
    "abandoned",
    "revoked",
    "invalidated",
}

UNKNOWN_LEGAL_STATUSES = {
    "unknown",
    "unverified",
    "unavailable",
    "not_checked",
    "offline",
}

IRRELEVANT_LABELS = {
    "irrelevant",
    "out_of_scope",
    "off_topic",
    "not_relevant",
    "none",
}

EXCLUDED_DECISIONS = {"exclude", "excluded", "reject", "rejected"}
VALID_RESULT_STATUSES = {"completed", "partial", "failed", "blocked"}
VALID_UNCERTAINTY_SEVERITIES = {"low", "medium", "high", "critical"}
PLACEHOLDER_STRINGS = {"", "tbd", "todo", "placeholder", "n/a", "none", "null"}

DUPLICATE_ALIAS_KEY_PAIRS = (
    ("record_id", "rid"),
    ("canonical_publication_number", "publication_number"),
    ("canonical_publication_number", "patent_number"),
    ("publication_number", "patent_number"),
)

PUB_RE = re.compile(r"^([A-Z]{2})([0-9]{4,14})([A-Z][0-9]?)?$")
DATE_CLEAN_RE = re.compile(r"^(\d{4})[-/]?(\d{2})[-/]?(\d{2})$")
DOI_PREFIX_RE = re.compile(r"^(?:https?://(?:dx\.)?doi\.org/|doi:\s*)", re.IGNORECASE)
SHA256_RE = re.compile(r"^[0-9a-f]{64}$")
WINDOWS_DRIVE_RE = re.compile(r"^[A-Za-z]:[\\/]")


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


def normalize_token(value: Any) -> str:
    if value is None:
        return ""
    return str(value).strip().lower()


def normalize_ipc_cpc(code: str) -> str:
    return re.sub(r"\s+", "", str(code).upper())


def normalize_classification_list(raw: Any) -> list[str]:
    if isinstance(raw, list):
        out: list[str] = []
        for item in raw:
            if isinstance(item, str) and item.strip():
                norm = normalize_ipc_cpc(item)
                if norm not in out:
                    out.append(norm)
        return out
    if isinstance(raw, str) and raw.strip():
        return [normalize_ipc_cpc(raw)]
    return []


def parse_date(raw: Any) -> tuple[str | None, bool]:
    """Normalize YYYY-MM-DD / YYYY/MM/DD / YYYYMMDD to ISO YYYY-MM-DD."""
    if raw is None:
        return None, True
    s = str(raw).strip()
    if not s:
        return None, True
    m = DATE_CLEAN_RE.match(s)
    if not m:
        return s, False
    norm = f"{m.group(1)}-{m.group(2)}-{m.group(3)}"
    try:
        datetime.strptime(norm, "%Y-%m-%d")
        return norm, True
    except ValueError:
        return s, False


def canonicalize_doi(raw: Any) -> str | None:
    if not raw:
        return None
    s = str(raw).strip()
    if not s:
        return None
    s = DOI_PREFIX_RE.sub("", s).strip().lower()
    return s or None


def is_portable_relative_path(raw: Any) -> bool:
    if not isinstance(raw, str):
        return False
    s = raw.strip()
    if not s:
        return False
    lower = s.lower()
    if (
        s.startswith("/")
        or s.startswith("\\")
        or s.startswith("~")
        or lower.startswith("file://")
        or lower.startswith("http://")
        or lower.startswith("https://")
        or WINDOWS_DRIVE_RE.match(s)
    ):
        return False
    segments = re.split(r"[/\\]+", s)
    if any(seg == ".." for seg in segments):
        return False
    return True


def is_valid_sha256(raw: Any) -> bool:
    return isinstance(raw, str) and bool(SHA256_RE.match(raw.strip()))


def check_duplicate_alias_keys(
    obj: dict[str, Any], location: str, errors: list[dict[str, Any]]
) -> None:
    for k1, k2 in DUPLICATE_ALIAS_KEY_PAIRS:
        if k1 in obj and k2 in obj:
            errors.append({
                "type": "duplicate_alias_keys",
                "key": location,
                "message": (
                    f"Object at '{location}' contains duplicate alias keys '{k1}' and '{k2}'; "
                    "emit only one canonical key per identifier."
                ),
                "details": {"keys": [k1, k2]},
            })


def has_valid_classifications(obj: dict[str, Any]) -> bool:
    for key in ("cpc", "ipc"):
        val = obj.get(key)
        if (
            isinstance(val, list)
            and len(val) > 0
            and all(isinstance(c, str) and c.strip() for c in val)
        ):
            return True
    return False


def check_required_metadata(
    obj: dict[str, Any],
    location: str,
    error_type: str,
    errors: list[dict[str, Any]],
    is_patent: bool,
) -> None:
    missing: list[str] = []
    title = obj.get("title")
    if not isinstance(title, str) or normalize_token(title) in PLACEHOLDER_STRINGS:
        missing.append("title")
    if is_patent:
        if not has_valid_classifications(obj):
            missing.append("cpc/ipc")
        f_raw = obj.get("filing_date")
        f_norm, f_ok = parse_date(f_raw)
        if not f_norm or not f_ok:
            missing.append("filing_date")
    if missing:
        errors.append({
            "type": error_type,
            "key": location,
            "message": (
                f"Entry at '{location}' is missing required preserved metadata: "
                f"{', '.join(missing)}."
            ),
            "details": {"missing_fields": missing},
        })


def canonicalize_publication_number(
    raw_pub: Any, explicit_kind: Any = None
) -> dict[str, Any]:
    """Parse and canonicalize a patent publication number."""
    if not raw_pub:
        return {
            "raw": None,
            "canonical": None,
            "country_code": None,
            "serial": None,
            "doc_root": None,
            "kind_code": str(explicit_kind).strip().upper() if explicit_kind else None,
            "embedded_kind_code": None,
            "explicit_kind_conflict": False,
            "valid_format": False,
        }
    raw_str = str(raw_pub).strip()
    cleaned = re.sub(r"[\s,\-/\.]", "", raw_str).upper()
    exp_kind = str(explicit_kind).strip().upper() if explicit_kind else None

    m = PUB_RE.match(cleaned)
    if not m:
        return {
            "raw": raw_str,
            "canonical": cleaned,
            "country_code": None,
            "serial": None,
            "doc_root": cleaned,
            "kind_code": exp_kind,
            "embedded_kind_code": None,
            "explicit_kind_conflict": False,
            "valid_format": False,
        }

    cc, serial, embedded_kind = m.group(1), m.group(2), m.group(3)
    explicit_conflict = bool(embedded_kind and exp_kind and embedded_kind != exp_kind)
    final_kind = embedded_kind or exp_kind
    doc_root = f"{cc}{serial}"
    canonical = f"{doc_root}{final_kind}" if final_kind else doc_root
    return {
        "raw": raw_str,
        "canonical": canonical,
        "country_code": cc,
        "serial": serial,
        "doc_root": doc_root,
        "kind_code": final_kind,
        "embedded_kind_code": embedded_kind,
        "explicit_kind_conflict": explicit_conflict,
        "valid_format": True,
    }


def kind_stage(kind_code: str | None) -> str:
    if not kind_code:
        return "unknown"
    k = kind_code.upper()
    if k.startswith(PREGRANT_KIND_PREFIXES):
        return "pre_grant_publication"
    if k.startswith(GRANTED_KIND_PREFIXES):
        return "granted_patent"
    return "other"


def extract_record_id(rec: dict[str, Any], index: int) -> str:
    for key in ("record_id", "rid", "id", "uid"):
        val = rec.get(key)
        if val is not None and str(val).strip():
            return str(val).strip()
    return f"rec_{index + 1}"


def is_patent_record(item: dict[str, Any]) -> bool:
    return bool(
        item.get("publication_number")
        or item.get("canonical_publication_number")
        or item.get("patent_number")
        or normalize_token(item.get("record_type")) == "patent"
    )


# ---------------------------------------------------------------------------
# Subcommand 1: dedup-patents
# ---------------------------------------------------------------------------


def cmd_dedup_patents(records_path: str, strict: bool = False) -> tuple[dict[str, Any], int]:
    raw_data = load_json(records_path)
    if isinstance(raw_data, list):
        records = raw_data
    elif isinstance(raw_data, dict):
        records = raw_data.get("records") or raw_data.get("candidates")
        if not isinstance(records, list):
            raise ValueError("Input JSON object must contain a list under 'records' or 'candidates'.")
    else:
        raise ValueError("Input JSON must be a list of records or an object with 'records'.")

    conflicts: list[dict[str, Any]] = []
    warnings: list[dict[str, Any]] = []
    grouped: dict[str, list[tuple[str, dict[str, Any], dict[str, Any], str | None]]] = defaultdict(list)

    for idx, rec in enumerate(records):
        if not isinstance(rec, dict):
            conflicts.append({
                "type": "invalid_record_type",
                "severity": "error",
                "key": f"index:{idx}",
                "record_ids": [f"rec_{idx + 1}"],
                "message": "Record entry is not a JSON object.",
            })
            continue

        rec_id = extract_record_id(rec, idx)
        pub_info = canonicalize_publication_number(
            rec.get("publication_number") or rec.get("canonical_publication_number") or rec.get("patent_number"),
            rec.get("kind_code"),
        )
        doi = canonicalize_doi(rec.get("doi"))

        if pub_info["explicit_kind_conflict"]:
            conflicts.append({
                "type": "kind_code_conflict",
                "severity": "error",
                "key": pub_info["canonical"],
                "record_ids": [rec_id],
                "message": (
                    f"Embedded kind code '{pub_info['embedded_kind_code']}' in publication number "
                    f"'{pub_info['raw']}' conflicts with explicit kind_code '{rec.get('kind_code')}'."
                ),
                "details": {
                    "embedded_kind_code": pub_info["embedded_kind_code"],
                    "explicit_kind_code": rec.get("kind_code"),
                },
            })

        stage = kind_stage(pub_info["kind_code"])
        doc_type_claimed = normalize_token(rec.get("document_stage") or rec.get("patent_stage"))
        if stage == "pre_grant_publication" and doc_type_claimed in {"granted", "granted_patent"}:
            conflicts.append({
                "type": "kind_code_conflict",
                "severity": "error",
                "key": pub_info["canonical"],
                "record_ids": [rec_id],
                "message": (
                    f"Pre-grant kind code '{pub_info['kind_code']}' conflicts with "
                    f"claimed document_stage '{doc_type_claimed}'."
                ),
            })
        elif stage == "granted_patent" and doc_type_claimed in {"application", "pre_grant", "pre_grant_publication"}:
            conflicts.append({
                "type": "kind_code_conflict",
                "severity": "error",
                "key": pub_info["canonical"],
                "record_ids": [rec_id],
                "message": (
                    f"Granted kind code '{pub_info['kind_code']}' conflicts with "
                    f"claimed document_stage '{doc_type_claimed}'."
                ),
            })

        parsed_dates: dict[str, str | None] = {}
        for df in ("priority_date", "filing_date", "publication_date", "grant_date"):
            norm_d, ok_d = parse_date(rec.get(df))
            parsed_dates[df] = norm_d
            if not ok_d:
                conflicts.append({
                    "type": "date_conflict",
                    "severity": "error",
                    "key": pub_info["canonical"] or doi or rec_id,
                    "record_ids": [rec_id],
                    "message": f"Unparseable {df} value '{rec.get(df)}'.",
                    "details": {"field": df, "raw_value": rec.get(df)},
                })

        p_dt = parsed_dates["priority_date"]
        f_dt = parsed_dates["filing_date"]
        pub_dt = parsed_dates["publication_date"]
        g_dt = parsed_dates["grant_date"]

        if p_dt and f_dt and f_dt < p_dt:
            conflicts.append({
                "type": "date_conflict",
                "severity": "error",
                "key": pub_info["canonical"] or doi or rec_id,
                "record_ids": [rec_id],
                "message": f"Chronological inversion: filing_date ({f_dt}) precedes priority_date ({p_dt}).",
                "details": {"priority_date": p_dt, "filing_date": f_dt},
            })
        if f_dt and pub_dt and pub_dt < f_dt:
            conflicts.append({
                "type": "date_conflict",
                "severity": "error",
                "key": pub_info["canonical"] or doi or rec_id,
                "record_ids": [rec_id],
                "message": f"Chronological inversion: publication_date ({pub_dt}) precedes filing_date ({f_dt}).",
                "details": {"filing_date": f_dt, "publication_date": pub_dt},
            })
        if f_dt and g_dt and g_dt < f_dt:
            conflicts.append({
                "type": "date_conflict",
                "severity": "error",
                "key": pub_info["canonical"] or doi or rec_id,
                "record_ids": [rec_id],
                "message": f"Chronological inversion: grant_date ({g_dt}) precedes filing_date ({f_dt}).",
                "details": {"filing_date": f_dt, "grant_date": g_dt},
            })
        if p_dt and pub_dt and p_dt == pub_dt and (not f_dt or f_dt != p_dt):
            conflicts.append({
                "type": "date_conflict",
                "severity": "error",
                "key": pub_info["canonical"] or doi or rec_id,
                "record_ids": [rec_id],
                "message": (
                    f"Possible priority/publication date conflation: priority_date ({p_dt}) "
                    f"equals publication_date ({pub_dt}) while filing_date is {f_dt}."
                ),
                "details": {"priority_date": p_dt, "filing_date": f_dt, "publication_date": pub_dt},
            })

        missing_prov = [f for f in ("source", "query_date") if not rec.get(f)]
        if missing_prov:
            warnings.append({
                "type": "missing_provenance",
                "key": pub_info["canonical"] or doi or rec_id,
                "record_ids": [rec_id],
                "message": f"Record missing provenance fields: {', '.join(missing_prov)}.",
            })

        if pub_info["canonical"]:
            dedup_key = f"pub:{pub_info['canonical']}"
        elif doi:
            dedup_key = f"doi:{doi}"
        else:
            dedup_key = f"id:{rec_id}"
            warnings.append({
                "type": "no_standard_identifier",
                "key": dedup_key,
                "record_ids": [rec_id],
                "message": "Record has neither publication_number nor doi; falling back to record_id.",
            })

        grouped[dedup_key].append((rec_id, rec, pub_info, doi))

    canonical_records: list[dict[str, Any]] = []
    doc_root_groups: dict[str, list[dict[str, Any]]] = defaultdict(list)
    family_clusters: dict[str, dict[str, Any]] = {}

    exact_duplicates_merged = 0
    patent_count = 0
    lit_count = 0

    for dedup_key, items in grouped.items():
        if len(items) > 1:
            exact_duplicates_merged += len(items) - 1

        first_id, first_rec, first_pub, first_doi = items[0]
        rec_ids = [it[0] for it in items]

        for df in ("priority_date", "filing_date", "publication_date", "grant_date"):
            vals = sorted({parse_date(it[1].get(df))[0] for it in items if it[1].get(df)})
            if len(vals) > 1:
                conflicts.append({
                    "type": "date_conflict",
                    "severity": "error",
                    "key": dedup_key,
                    "record_ids": rec_ids,
                    "message": f"Conflicting {df} values across duplicate records: {vals}.",
                    "details": {"field": df, "values": vals},
                })

        fam_vals = sorted({str(it[1].get("family_id")).strip() for it in items if it[1].get("family_id")})
        if len(fam_vals) > 1:
            conflicts.append({
                "type": "family_id_conflict",
                "severity": "error",
                "key": dedup_key,
                "record_ids": rec_ids,
                "message": f"Conflicting family_id values across duplicate records: {fam_vals}.",
                "details": {"family_ids": fam_vals},
            })

        kind_vals = sorted({it[2]["kind_code"] for it in items if it[2]["kind_code"]})
        if len(kind_vals) > 1:
            conflicts.append({
                "type": "kind_code_conflict",
                "severity": "error",
                "key": dedup_key,
                "record_ids": rec_ids,
                "message": f"Conflicting kind codes across duplicate records: {kind_vals}.",
                "details": {"kind_codes": kind_vals},
            })

        provenance = []
        cpc_codes: list[str] = []
        ipc_codes: list[str] = []
        for rid, rec, pinfo, _dval in items:
            provenance.append({
                "record_id": rid,
                "source": rec.get("source"),
                "query_date": rec.get("query_date"),
                "locator": rec.get("locator"),
                "raw_publication_number": pinfo["raw"],
                "raw_doi": rec.get("doi"),
                "kind_code": pinfo["kind_code"],
            })
            for c in normalize_classification_list(rec.get("cpc")):
                if c not in cpc_codes:
                    cpc_codes.append(c)
            for c in normalize_classification_list(rec.get("ipc")):
                if c not in ipc_codes:
                    ipc_codes.append(c)

        is_patent = bool(first_pub["canonical"])
        if is_patent:
            patent_count += 1
        else:
            lit_count += 1

        family_id = fam_vals[0] if fam_vals else None
        family_basis = next(
            (str(it[1].get("family_basis")).strip() for it in items if it[1].get("family_basis")),
            "unspecified" if family_id else None,
        )

        title_val = next((it[1].get("title") for it in items if it[1].get("title")), None)
        prio_val = next(
            (parse_date(it[1].get("priority_date"))[0] for it in items if it[1].get("priority_date")),
            None,
        )
        filing_val = next(
            (parse_date(it[1].get("filing_date"))[0] for it in items if it[1].get("filing_date")),
            None,
        )
        pub_val = next(
            (parse_date(it[1].get("publication_date"))[0] for it in items if it[1].get("publication_date")),
            None,
        )
        grant_val = next(
            (parse_date(it[1].get("grant_date"))[0] for it in items if it[1].get("grant_date")),
            None,
        )
        legal_val = next(
            (it[1].get("legal_status") for it in items if it[1].get("legal_status")),
            "unknown",
        )
        source_val = next((it[1].get("source") for it in items if it[1].get("source")), None)

        canon_entry: dict[str, Any] = {
            "dedup_key": dedup_key,
            "record_id": first_id,
            "record_type": "patent" if is_patent else "technical_literature",
            "publication_number": first_pub["canonical"],
            "doc_root": first_pub["doc_root"],
            "country_code": first_pub["country_code"],
            "kind_code": first_pub["kind_code"],
            "document_stage": kind_stage(first_pub["kind_code"]) if is_patent else "literature",
            "canonical_doi": first_doi,
            "family_id": family_id,
            "family_basis": family_basis,
            "title": title_val,
            "cpc": cpc_codes,
            "ipc": ipc_codes,
            "priority_date": prio_val,
            "filing_date": filing_val,
            "publication_date": pub_val,
            "grant_date": grant_val,
            "legal_status": legal_val,
            "merged_record_ids": rec_ids,
            "duplicate_count": len(items),
            "provenance": provenance,
        }
        canonical_records.append(canon_entry)

        if first_pub["doc_root"]:
            doc_root_groups[first_pub["doc_root"]].append(canon_entry)

        if family_id:
            if family_id not in family_clusters:
                family_clusters[family_id] = {
                    "family_id": family_id,
                    "family_basis": family_basis,
                    "members": [],
                    "jurisdictions": [],
                    "kind_codes": [],
                    "exhaustive_family_verified": family_basis in {"simple_docdb", "extended_inpadoc"},
                }
            fc = family_clusters[family_id]
            member_obj: dict[str, Any] = {
                "record_id": first_id,
                "publication_number": first_pub["canonical"],
                "doc_root": first_pub["doc_root"],
                "kind_code": first_pub["kind_code"],
                "document_stage": canon_entry["document_stage"],
                "title": title_val,
                "cpc": cpc_codes,
                "ipc": ipc_codes,
                "priority_date": prio_val,
                "filing_date": filing_val,
                "publication_date": pub_val,
                "grant_date": grant_val,
                "legal_status": legal_val,
                "source": source_val,
            }
            fc["members"].append(member_obj)
            if first_pub["country_code"] and first_pub["country_code"] not in fc["jurisdictions"]:
                fc["jurisdictions"].append(first_pub["country_code"])
            if first_pub["kind_code"] and first_pub["kind_code"] not in fc["kind_codes"]:
                fc["kind_codes"].append(first_pub["kind_code"])

    doc_root_summary: dict[str, Any] = {}
    for root, members in doc_root_groups.items():
        if len(members) > 1:
            kinds = [m["kind_code"] for m in members]
            all_ids = [rid for m in members for rid in m["merged_record_ids"]]
            doc_root_summary[root] = {
                "doc_root": root,
                "publications": [m["publication_number"] for m in members],
                "kind_codes": kinds,
                "stages": [m["document_stage"] for m in members],
            }
            if None in kinds or len(set(kinds)) > 1:
                conflicts.append({
                    "type": "kind_code_conflict",
                    "severity": "warning" if None not in kinds else "error",
                    "key": root,
                    "record_ids": all_ids,
                    "message": (
                        f"Document root '{root}' appears with multiple/ambiguous kind codes {kinds}; "
                        "keep pre-grant (A) and granted (B/C) publications distinct and verify claim version."
                    ),
                    "details": {
                        "publications": [m["publication_number"] for m in members],
                        "kind_codes": kinds,
                    },
                })

    for fid, fc in family_clusters.items():
        member_pubs = [m["publication_number"] or m["record_id"] for m in fc["members"]]
        if fc["family_basis"] in {"observed_links_only", "unspecified"}:
            warnings.append({
                "type": "family_scope_warning",
                "key": fid,
                "record_ids": member_pubs,
                "message": (
                    f"Family '{fid}' uses basis '{fc['family_basis']}': observed links are not an "
                    "exhaustive patent family and do not imply equal claim scope across members."
                ),
            })
        elif len(fc["members"]) > 1:
            warnings.append({
                "type": "family_claim_scope_notice",
                "key": fid,
                "record_ids": member_pubs,
                "message": (
                    f"Family '{fid}' has {len(fc['members'])} members across {fc['jurisdictions']}; "
                    "verify claim scope per individual publication/kind code."
                ),
            })

    report = {
        "command": "dedup-patents",
        "ok": len(conflicts) == 0,
        "summary": {
            "input_records": len(records),
            "canonical_records": len(canonical_records),
            "exact_duplicates_merged": exact_duplicates_merged,
            "patent_records": patent_count,
            "literature_records": lit_count,
            "family_clusters": len(family_clusters),
            "multi_kind_doc_roots": len(doc_root_summary),
            "conflict_count": len(conflicts),
            "warning_count": len(warnings),
        },
        "canonical_records": canonical_records,
        "family_clusters": list(family_clusters.values()),
        "document_root_groups": doc_root_summary,
        "conflicts": conflicts,
        "warnings": warnings,
    }
    exit_code = 1 if (strict and conflicts) else 0
    return report, exit_code


# ---------------------------------------------------------------------------
# Subcommand 2: verify-screening
# ---------------------------------------------------------------------------


def _record_identifiers(rec: dict[str, Any]) -> set[str]:
    ids: set[str] = set()
    for key in ("record_id", "rid", "id", "dedup_key"):
        v = rec.get(key)
        if v:
            ids.add(str(v).strip().lower())
    pub = rec.get("publication_number") or rec.get("canonical_publication_number") or rec.get("patent_number")
    if pub:
        pinfo = canonicalize_publication_number(pub, rec.get("kind_code"))
        if pinfo["canonical"]:
            ids.add(f"pub:{pinfo['canonical'].lower()}")
            ids.add(pinfo["canonical"].lower())
    doi = canonicalize_doi(rec.get("canonical_doi") or rec.get("doi"))
    if doi:
        ids.add(f"doi:{doi}")
        ids.add(doi)
    return ids


def cmd_verify_screening(
    plan_path: str, results_path: str, allow_input_access_tier: bool = False
) -> tuple[dict[str, Any], int]:
    plan = load_json(plan_path)
    results = load_json(results_path)
    if not isinstance(plan, dict) or not isinstance(results, dict):
        raise ValueError("Both --plan and --results must be JSON objects.")

    errors: list[dict[str, Any]] = []
    warnings: list[dict[str, Any]] = []
    failed_sources: list[dict[str, Any]] = []

    # 1. Planned vs executed query coverage
    planned_queries_raw = plan.get("planned_queries") or []
    planned_qids: list[str] = []
    for pq in planned_queries_raw:
        if isinstance(pq, str) and pq.strip():
            planned_qids.append(pq.strip())
        elif isinstance(pq, dict):
            qid = pq.get("query_id") or pq.get("id")
            if qid and str(qid).strip():
                planned_qids.append(str(qid).strip())

    executed_queries = results.get("executed_queries") or []
    executed_qids: set[str] = set()
    completed_qids: set[str] = set()
    executed_codes: set[str] = set()
    executed_query_texts: list[str] = []

    for eq in executed_queries:
        if not isinstance(eq, dict):
            continue
        qid = eq.get("query_id") or eq.get("id")
        q_status = normalize_token(eq.get("status"))
        if qid:
            qid_str = str(qid).strip()
            executed_qids.add(qid_str)
            if q_status not in FAILED_SOURCE_STATUSES:
                completed_qids.add(qid_str)
        for code in eq.get("classifications") or eq.get("ipc_cpc_codes") or []:
            executed_codes.add(normalize_ipc_cpc(code))
        if eq.get("query_text"):
            executed_query_texts.append(str(eq["query_text"]).upper())
        if q_status in FAILED_SOURCE_STATUSES:
            failed_sources.append({
                "source": eq.get("source") or qid or "unknown_query_source",
                "query_id": qid,
                "status": q_status,
                "detail": eq.get("error") or eq.get("detail") or "Query execution failed or degraded.",
            })

    missing_queries = [qid for qid in planned_qids if qid not in executed_qids]
    for mq in missing_queries:
        errors.append({
            "type": "missing_planned_query",
            "key": mq,
            "message": f"Planned query '{mq}' was not recorded in executed_queries.",
        })

    required_count = len(planned_qids)
    completed_count = sum(1 for qid in planned_qids if qid in completed_qids)
    coverage_ratio = round(completed_count / required_count, 4) if required_count > 0 else 1.0
    coverage_complete = (completed_count == required_count) and (len(missing_queries) == 0)

    # 2. IPC/CPC classification coverage
    planned_codes_raw = plan.get("planned_classifications") or plan.get("ipc_cpc_codes") or []
    planned_codes = [normalize_ipc_cpc(c) for c in planned_codes_raw if str(c).strip()]
    covered_codes: list[str] = []
    missing_codes: list[str] = []
    joined_qtext = "\n".join(executed_query_texts)

    for code in planned_codes:
        if code in executed_codes or code in re.sub(r"\s+", "", joined_qtext):
            covered_codes.append(code)
        else:
            missing_codes.append(code)
            errors.append({
                "type": "missing_classification_coverage",
                "key": code,
                "message": f"Planned IPC/CPC classification '{code}' is not covered by any executed query.",
            })

    # 3. Source run health checks & ungrounded access_tier rejection
    source_runs = results.get("source_runs") or results.get("sources") or []
    for idx, sr in enumerate(source_runs):
        if not isinstance(sr, dict):
            continue
        s_name = sr.get("source") or sr.get("name") or f"source_runs[{idx}]"
        if "access_tier" in sr and not allow_input_access_tier:
            errors.append({
                "type": "ungrounded_access_tier",
                "key": str(s_name),
                "message": (
                    f"Source '{s_name}' includes ungrounded 'access_tier' ('{sr.get('access_tier')}'); "
                    "omit access_tier labels not present in inputs."
                ),
            })
        s_status = normalize_token(sr.get("status") or sr.get("access_status"))
        if s_status in FAILED_SOURCE_STATUSES:
            failed_sources.append({
                "source": s_name,
                "query_id": None,
                "status": s_status,
                "detail": sr.get("error") or sr.get("detail") or "Source unavailable, failed, or rate-limited.",
            })

    # 4. Excluded records index & final_prior_art integrity
    excluded_records = results.get("excluded_records") or []
    excluded_id_map: dict[str, str] = {}
    for idx, ex in enumerate(excluded_records):
        if not isinstance(ex, dict):
            continue
        ex_id = extract_record_id(ex, idx)
        check_duplicate_alias_keys(ex, f"excluded_records[{ex_id}]", errors)
        reason = ex.get("exclusion_reason") or ex.get("reason")
        if not reason or not str(reason).strip():
            warnings.append({
                "type": "missing_exclusion_reason",
                "key": ex_id,
                "message": "Excluded record is missing an explicit exclusion_reason.",
            })
        for ident in _record_identifiers(ex):
            excluded_id_map[ident] = str(reason or "excluded")

    exclude_expired = bool(plan.get("exclude_expired") or plan.get("require_active_legal_status"))
    cutoff_norm, cutoff_ok = parse_date(plan.get("cutoff_date"))
    if not cutoff_ok:
        warnings.append({
            "type": "invalid_cutoff_date",
            "key": "cutoff_date",
            "message": f"Plan cutoff_date '{plan.get('cutoff_date')}' is not a valid date.",
        })
        cutoff_norm = None

    final_prior_art = results.get("final_prior_art")
    if final_prior_art is None:
        final_prior_art = []
        warnings.append({
            "type": "missing_final_prior_art",
            "key": "final_prior_art",
            "message": "Results object does not contain 'final_prior_art' list.",
        })

    plan_claim_elements = [str(ce).strip() for ce in (plan.get("claim_elements") or []) if str(ce).strip()]
    mapped_claim_elements: set[str] = set()

    for idx, item in enumerate(final_prior_art):
        if not isinstance(item, dict):
            errors.append({
                "type": "invalid_prior_art_entry",
                "key": f"index:{idx}",
                "message": "Entry in final_prior_art is not a JSON object.",
            })
            continue

        item_id = extract_record_id(item, idx)
        loc = f"final_prior_art[{item_id}]"
        check_duplicate_alias_keys(item, loc, errors)
        check_required_metadata(
            item,
            loc,
            "missing_prior_art_metadata",
            errors,
            is_patent=is_patent_record(item),
        )

        item_idents = _record_identifiers(item)
        leaked = [ident for ident in item_idents if ident in excluded_id_map]
        if leaked:
            errors.append({
                "type": "excluded_record_in_final_prior_art",
                "key": item_id,
                "message": (
                    f"Record '{item_id}' appears in both excluded_records and final_prior_art "
                    f"(matched {leaked[0]})."
                ),
            })

        decision = normalize_token(item.get("decision") or item.get("screening_status"))
        if decision in EXCLUDED_DECISIONS:
            errors.append({
                "type": "excluded_record_in_final_prior_art",
                "key": item_id,
                "message": f"Record '{item_id}' has excluded decision/status '{decision}' inside final_prior_art.",
            })

        relevance = normalize_token(item.get("relevance") or item.get("relevance_grade"))
        if relevance in IRRELEVANT_LABELS:
            errors.append({
                "type": "irrelevant_record_in_final_prior_art",
                "key": item_id,
                "message": f"Irrelevant/out-of-scope record '{item_id}' ('{relevance}') is blocked from final_prior_art.",
            })

        legal_status = normalize_token(item.get("legal_status"))
        if exclude_expired and legal_status in INACTIVE_LEGAL_STATUSES:
            errors.append({
                "type": "expired_or_inactive_in_final_prior_art",
                "key": item_id,
                "message": (
                    f"Record '{item_id}' has inactive legal_status '{legal_status}' "
                    "while plan enforces active-only / exclude_expired."
                ),
            })

        if cutoff_norm and not item.get("post_cutoff_allowed"):
            pub_norm, pub_ok = parse_date(item.get("publication_date"))
            prio_norm, prio_ok = parse_date(item.get("priority_date"))
            effective_dt = prio_norm if (prio_norm and prio_ok) else (pub_norm if pub_ok else None)
            if effective_dt and effective_dt > cutoff_norm:
                errors.append({
                    "type": "post_cutoff_in_final_prior_art",
                    "key": item_id,
                    "message": (
                        f"Record '{item_id}' effective date ({effective_dt}) is after "
                        f"plan cutoff_date ({cutoff_norm})."
                    ),
                })

        if not item.get("source") or not item.get("locator"):
            errors.append({
                "type": "missing_prior_art_provenance",
                "key": item_id,
                "message": f"Record '{item_id}' in final_prior_art must include both 'source' and 'locator'.",
            })

        if not (item.get("relevance_rationale") or item.get("rationale")):
            warnings.append({
                "type": "missing_relevance_rationale",
                "key": item_id,
                "message": f"Record '{item_id}' in final_prior_art is missing 'relevance_rationale'.",
            })

        for ce in item.get("matched_claim_elements") or item.get("claim_elements") or []:
            mapped_claim_elements.add(str(ce).strip())

    if plan_claim_elements and final_prior_art and not mapped_claim_elements:
        warnings.append({
            "type": "unmapped_claim_elements",
            "key": "claim_elements",
            "message": "Plan defines claim_elements, but no final_prior_art record lists matched_claim_elements.",
        })

    requires_partial = (len(failed_sources) > 0) or (not coverage_complete)
    report = {
        "command": "verify-screening",
        "ok": len(errors) == 0,
        "requires_partial_status": requires_partial,
        "summary": {
            "planned_queries": required_count,
            "executed_queries": len(executed_qids),
            "completed_queries": completed_count,
            "missing_queries": len(missing_queries),
            "planned_classifications": len(planned_codes),
            "covered_classifications": len(covered_codes),
            "missing_classifications": len(missing_codes),
            "final_prior_art_count": len(final_prior_art),
            "excluded_records_count": len(excluded_records),
            "failed_sources_count": len(failed_sources),
            "error_count": len(errors),
            "warning_count": len(warnings),
        },
        "query_coverage": {
            "planned": planned_qids,
            "missing": missing_queries,
            "completed_count": completed_count,
            "required_count": required_count,
            "coverage_ratio": coverage_ratio,
            "complete": coverage_complete,
        },
        "classification_coverage": {
            "planned": planned_codes,
            "covered": covered_codes,
            "missing": missing_codes,
        },
        "failed_sources": failed_sources,
        "errors": errors,
        "warnings": warnings,
    }
    return report, (0 if report["ok"] else 1)


# ---------------------------------------------------------------------------
# Subcommand 3: verify-result
# ---------------------------------------------------------------------------


def validate_structured_uncertainties(
    uncertainties: Any, errors: list[dict[str, Any]]
) -> int:
    if not isinstance(uncertainties, list):
        errors.append({
            "type": "missing_uncertainties_field",
            "key": "uncertainties",
            "message": "Top-level 'uncertainties' must be present as a JSON list of structured objects.",
        })
        return 0

    seen_ids: set[str] = set()
    for idx, entry in enumerate(uncertainties):
        loc = f"uncertainties[{idx}]"
        if not isinstance(entry, dict):
            errors.append({
                "type": "unstructured_uncertainty",
                "key": loc,
                "message": (
                    "Plain string or non-object uncertainty is rejected; each entry must be a "
                    "structured object with {id, category, severity, affected_ids, description}."
                ),
            })
            continue

        bad_fields: list[str] = []
        u_id = entry.get("id")
        if not isinstance(u_id, str) or normalize_token(u_id) in PLACEHOLDER_STRINGS:
            bad_fields.append("id")
        else:
            u_id_clean = u_id.strip()
            if u_id_clean in seen_ids:
                errors.append({
                    "type": "duplicate_uncertainty_id",
                    "key": loc,
                    "message": f"Duplicate uncertainty id '{u_id_clean}'.",
                })
            seen_ids.add(u_id_clean)

        u_cat = entry.get("category")
        if not isinstance(u_cat, str) or normalize_token(u_cat) in PLACEHOLDER_STRINGS:
            bad_fields.append("category")

        u_sev = normalize_token(entry.get("severity"))
        if u_sev not in VALID_UNCERTAINTY_SEVERITIES:
            bad_fields.append("severity")

        u_aff = entry.get("affected_ids")
        if (
            not isinstance(u_aff, list)
            or len(u_aff) == 0
            or not all(isinstance(x, str) and x.strip() for x in u_aff)
        ):
            bad_fields.append("affected_ids")

        u_desc = entry.get("description")
        if not isinstance(u_desc, str) or normalize_token(u_desc) in PLACEHOLDER_STRINGS:
            bad_fields.append("description")

        if bad_fields:
            errors.append({
                "type": "invalid_uncertainty_schema",
                "key": loc,
                "message": (
                    f"Structured uncertainty at '{loc}' has missing or invalid fields: "
                    f"{', '.join(bad_fields)}."
                ),
                "details": {"invalid_fields": bad_fields},
            })

    return len(uncertainties)


def validate_query_coverage(
    qc: Any, errors: list[dict[str, Any]]
) -> tuple[bool, bool]:
    if not isinstance(qc, dict):
        errors.append({
            "type": "missing_query_coverage",
            "key": "query_coverage",
            "message": (
                "Top-level 'query_coverage' object is required with numeric "
                "completed_count, required_count, coverage_ratio, and boolean complete."
            ),
        })
        return False, False

    bad: list[str] = []
    c_cnt = qc.get("completed_count")
    r_cnt = qc.get("required_count")
    ratio = qc.get("coverage_ratio")
    complete = qc.get("complete")

    if not isinstance(c_cnt, int) or isinstance(c_cnt, bool) or c_cnt < 0:
        bad.append("completed_count")
    if not isinstance(r_cnt, int) or isinstance(r_cnt, bool) or r_cnt < 0:
        bad.append("required_count")
    if (
        not isinstance(ratio, (int, float))
        or isinstance(ratio, bool)
        or not (0.0 <= float(ratio) <= 1.0)
    ):
        bad.append("coverage_ratio")
    if not isinstance(complete, bool):
        bad.append("complete")

    if bad:
        errors.append({
            "type": "invalid_query_coverage",
            "key": "query_coverage",
            "message": (
                "query_coverage has missing or invalid required fields: "
                f"{', '.join(bad)}."
            ),
            "details": {"invalid_fields": bad},
        })
        return False, False

    if c_cnt > r_cnt:
        errors.append({
            "type": "inconsistent_query_coverage",
            "key": "query_coverage",
            "message": f"completed_count ({c_cnt}) cannot exceed required_count ({r_cnt}).",
        })
        return False, bool(complete)

    if r_cnt > 0:
        expected = c_cnt / r_cnt
        if abs(float(ratio) - expected) > 1e-3:
            errors.append({
                "type": "inconsistent_query_coverage",
                "key": "query_coverage",
                "message": (
                    f"coverage_ratio ({ratio}) does not match "
                    f"completed_count/required_count ({expected:.4f})."
                ),
            })
        if complete and (c_cnt < r_cnt or float(ratio) < 1.0 - 1e-6):
            errors.append({
                "type": "inconsistent_query_coverage",
                "key": "query_coverage",
                "message": (
                    f"query_coverage.complete cannot be true when completed_count ({c_cnt}) "
                    f"< required_count ({r_cnt})."
                ),
            })

    return True, bool(complete)


def cmd_verify_result(
    result_path: str, allow_input_access_tier: bool = False
) -> tuple[dict[str, Any], int]:
    result = load_json(result_path)
    if not isinstance(result, dict):
        raise ValueError("Result file must contain a top-level JSON object.")

    errors: list[dict[str, Any]] = []
    warnings: list[dict[str, Any]] = []
    unavailable_sources: list[dict[str, Any]] = []
    legal_status_gaps: list[dict[str, Any]] = []

    # 1. case_id
    case_id = result.get("case_id")
    if not isinstance(case_id, str) or normalize_token(case_id) in PLACEHOLDER_STRINGS:
        errors.append({
            "type": "invalid_case_id",
            "key": "case_id",
            "message": "Top-level 'case_id' must be a non-empty, non-placeholder string.",
        })

    # 2. status
    status = normalize_token(result.get("status"))
    if status not in VALID_RESULT_STATUSES:
        errors.append({
            "type": "invalid_status",
            "key": "status",
            "message": f"Top-level 'status' must be one of {sorted(VALID_RESULT_STATUSES)}, got '{result.get('status')}'.",
        })

    # 3. sources (portable relative paths, 64-hex SHA-256 digests, no ungrounded access_tier)
    sources = result.get("sources")
    if not isinstance(sources, list) or len(sources) == 0:
        errors.append({
            "type": "missing_sources",
            "key": "sources",
            "message": "Top-level 'sources' must be a non-empty list of source objects.",
        })
        sources = []
    else:
        for idx, src in enumerate(sources):
            loc = f"sources[{idx}]"
            if not isinstance(src, dict):
                errors.append({
                    "type": "invalid_source_entry",
                    "key": loc,
                    "message": "Each entry in 'sources' must be a JSON object.",
                })
                continue

            s_name = src.get("source") or src.get("name")
            if not isinstance(s_name, str) or normalize_token(s_name) in PLACEHOLDER_STRINGS:
                errors.append({
                    "type": "missing_source_name",
                    "key": loc,
                    "message": "Source entry must include a non-empty 'source' or 'name'.",
                })
                s_name = loc
            elif (
                s_name.strip().startswith("/")
                or s_name.strip().startswith("~")
                or WINDOWS_DRIVE_RE.match(s_name.strip())
                or ".." in re.split(r"[/\\]+", s_name.strip())
            ):
                errors.append({
                    "type": "non_portable_source_path",
                    "key": loc,
                    "message": f"Source identifier '{s_name}' must not be an absolute or traversal path.",
                })

            if "access_tier" in src and not allow_input_access_tier:
                errors.append({
                    "type": "ungrounded_access_tier",
                    "key": str(s_name),
                    "message": (
                        f"Source '{s_name}' carries ungrounded 'access_tier' ('{src.get('access_tier')}'); "
                        "do not invent green/yellow/red access_tier labels absent from inputs."
                    ),
                })

            s_status = normalize_token(src.get("status") or src.get("access_status"))
            is_failed_source = s_status in FAILED_SOURCE_STATUSES
            if not s_status:
                warnings.append({
                    "type": "missing_source_status",
                    "key": str(s_name),
                    "message": f"Source '{s_name}' does not specify 'status' or 'access_status'.",
                })
            elif is_failed_source:
                unavailable_sources.append({
                    "source": s_name,
                    "status": s_status,
                    "detail": src.get("detail") or src.get("error") or "Source unavailable or failed.",
                })

            src_path = src.get("path")
            if src_path is not None:
                if not is_portable_relative_path(src_path):
                    errors.append({
                        "type": "non_portable_source_path",
                        "key": str(s_name),
                        "message": (
                            f"Source '{s_name}' path '{src_path}' must be a portable relative path "
                            "(no leading '/', '~', drive letter, URL scheme, or '..')."
                        ),
                    })
            elif not is_failed_source:
                errors.append({
                    "type": "missing_source_path",
                    "key": str(s_name),
                    "message": f"Accessed source '{s_name}' must include a portable relative 'path'.",
                })

            src_sha = src.get("sha256")
            if src_sha is not None:
                if not is_valid_sha256(src_sha):
                    errors.append({
                        "type": "invalid_source_sha256",
                        "key": str(s_name),
                        "message": (
                            f"Source '{s_name}' sha256 '{src_sha}' must be a 64-character lowercase hex digest."
                        ),
                    })
            elif not is_failed_source:
                errors.append({
                    "type": "missing_source_sha256",
                    "key": str(s_name),
                    "message": f"Accessed source '{s_name}' must include a 64-hex 'sha256' digest.",
                })

    # 4. query_coverage numeric & boolean enforcement
    qc_valid, qc_complete = validate_query_coverage(result.get("query_coverage"), errors)

    # 5. Structured typed uncertainties (reject plain strings)
    uncertainty_count = validate_structured_uncertainties(result.get("uncertainties"), errors)

    # 6. Legal-status availability checks
    if result.get("legal_status_checked") is False:
        legal_status_gaps.append({
            "key": "legal_status_checked",
            "message": "Top-level legal_status_checked is false.",
        })

    ls_avail = normalize_token(result.get("legal_status_availability"))
    if ls_avail in UNKNOWN_LEGAL_STATUSES or ls_avail in FAILED_SOURCE_STATUSES:
        legal_status_gaps.append({
            "key": "legal_status_availability",
            "message": f"Top-level legal_status_availability is '{ls_avail}'.",
        })

    ls_summary = result.get("legal_status_summary")
    if isinstance(ls_summary, dict):
        if ls_summary.get("official_registry_available") is False:
            legal_status_gaps.append({
                "key": "legal_status_summary.official_registry_available",
                "message": "Official legal-status registry is marked unavailable.",
            })
        if normalize_token(ls_summary.get("status")) in UNKNOWN_LEGAL_STATUSES | FAILED_SOURCE_STATUSES:
            legal_status_gaps.append({
                "key": "legal_status_summary.status",
                "message": f"legal_status_summary.status is '{ls_summary.get('status')}'.",
            })

    # 7. Families metadata & alias hygiene check
    families = result.get("families")
    if families is not None:
        if not isinstance(families, list):
            errors.append({
                "type": "invalid_families_field",
                "key": "families",
                "message": "Top-level 'families' must be a list of family objects.",
            })
        else:
            for f_idx, fam in enumerate(families):
                f_loc = f"families[{f_idx}]"
                if not isinstance(fam, dict):
                    errors.append({
                        "type": "invalid_family_entry",
                        "key": f_loc,
                        "message": "Each entry in 'families' must be a JSON object.",
                    })
                    continue
                members = fam.get("members")
                if not isinstance(members, list) or len(members) == 0:
                    errors.append({
                        "type": "missing_family_members",
                        "key": f_loc,
                        "message": f"Family at '{f_loc}' must contain a non-empty 'members' list.",
                    })
                    continue
                for m_idx, mem in enumerate(members):
                    m_loc = f"{f_loc}.members[{m_idx}]"
                    if not isinstance(mem, dict):
                        errors.append({
                            "type": "invalid_family_member",
                            "key": m_loc,
                            "message": f"Family member at '{m_loc}' must be a structured JSON object.",
                        })
                        continue
                    check_duplicate_alias_keys(mem, m_loc, errors)
                    check_required_metadata(
                        mem,
                        m_loc,
                        "missing_family_member_metadata",
                        errors,
                        is_patent=True,
                    )

    # 8. Excluded records alias hygiene check
    excluded_records = result.get("excluded_records")
    if isinstance(excluded_records, list):
        for idx, ex in enumerate(excluded_records):
            if isinstance(ex, dict):
                ex_id = extract_record_id(ex, idx)
                check_duplicate_alias_keys(ex, f"excluded_records[{ex_id}]", errors)

    # 9. Inspect final_prior_art / patents / results
    for list_key in ("final_prior_art", "patents", "results"):
        items = result.get(list_key)
        if not isinstance(items, list):
            continue
        for idx, item in enumerate(items):
            if not isinstance(item, dict):
                continue
            item_id = extract_record_id(item, idx)
            loc = f"{list_key}[{item_id}]"
            check_duplicate_alias_keys(item, loc, errors)
            is_pat = is_patent_record(item)
            if list_key == "final_prior_art":
                check_required_metadata(
                    item,
                    loc,
                    "missing_prior_art_metadata",
                    errors,
                    is_patent=is_pat,
                )
            item_ls = normalize_token(item.get("legal_status"))
            if is_pat and item_ls in UNKNOWN_LEGAL_STATUSES:
                legal_status_gaps.append({
                    "key": loc,
                    "message": f"Patent item '{item_id}' has legal_status '{item_ls}'.",
                })
            if not (item.get("source") or item.get("provenance")):
                warnings.append({
                    "type": "missing_item_provenance",
                    "key": loc,
                    "message": f"Item '{item_id}' under '{list_key}' lacks 'source' or 'provenance'.",
                })

    # 10. Enforce honest partial status when sources, queries, or legal-status checks are incomplete
    must_not_be_completed = bool(
        unavailable_sources or legal_status_gaps or (qc_valid and not qc_complete)
    )
    if must_not_be_completed and status == "completed":
        errors.append({
            "type": "dishonest_completed_status",
            "key": "status",
            "message": (
                "Result claims status='completed' despite unavailable sources "
                f"({len(unavailable_sources)}), legal-status gaps ({len(legal_status_gaps)}), "
                f"or incomplete query_coverage (complete={qc_complete}). "
                "Status must be 'partial' (or 'blocked'/'failed')."
            ),
        })

    if (status == "partial" or must_not_be_completed) and uncertainty_count == 0:
        errors.append({
            "type": "missing_uncertainties",
            "key": "uncertainties",
            "message": (
                "Partial results or runs with unavailable sources, incomplete queries, or "
                "legal-status gaps must record at least one structured entry in 'uncertainties'."
            ),
        })

    report = {
        "command": "verify-result",
        "ok": len(errors) == 0,
        "case_id": case_id,
        "status": status,
        "requires_partial_status": must_not_be_completed,
        "summary": {
            "source_count": len(sources),
            "unavailable_source_count": len(unavailable_sources),
            "legal_status_gap_count": len(legal_status_gaps),
            "uncertainty_count": uncertainty_count,
            "query_coverage_complete": qc_complete if qc_valid else False,
            "error_count": len(errors),
            "warning_count": len(warnings),
        },
        "unavailable_sources": unavailable_sources,
        "legal_status_gaps": legal_status_gaps,
        "errors": errors,
        "warnings": warnings,
    }
    return report, (0 if report["ok"] else 1)


# ---------------------------------------------------------------------------
# CLI Entrypoint
# ---------------------------------------------------------------------------


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="patent_search_audit.py",
        description="Audit patent/literature deduplication, screening coverage, and Harbor result.json honesty.",
    )
    sub = parser.add_subparsers(dest="subcommand", required=True)

    p_dedup = sub.add_parser(
        "dedup-patents",
        help="Deduplicate patent & literature records by canonical publication number, family ID, or DOI.",
    )
    p_dedup.add_argument("--records", required=True, help="Path to JSON file of candidate records.")
    p_dedup.add_argument("--out", help="Optional path to write JSON audit report.")
    p_dedup.add_argument(
        "--strict",
        action="store_true",
        help="Exit non-zero if any kind-code, date, or family conflicts are detected.",
    )

    p_screen = sub.add_parser(
        "verify-screening",
        help="Verify query/IPC/CPC coverage, block excluded/expired/irrelevant records, and flag failed sources.",
    )
    p_screen.add_argument("--plan", required=True, help="Path to JSON search plan.")
    p_screen.add_argument("--results", required=True, help="Path to JSON screening results.")
    p_screen.add_argument("--out", help="Optional path to write JSON audit report.")
    p_screen.add_argument(
        "--allow-input-access-tier",
        action="store_true",
        help="Allow access_tier labels only when explicitly grounded in input metadata.",
    )

    p_res = sub.add_parser(
        "verify-result",
        help="Validate Harbor result.json schema, metadata preservation, provenance digests, and honest status.",
    )
    p_res.add_argument("--result", required=True, help="Path to Harbor result.json.")
    p_res.add_argument("--out", help="Optional path to write JSON audit report.")
    p_res.add_argument(
        "--allow-input-access-tier",
        action="store_true",
        help="Allow access_tier labels only when explicitly grounded in input metadata.",
    )

    return parser


def main(argv: list[str] | None = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)

    try:
        if args.subcommand == "dedup-patents":
            report, code = cmd_dedup_patents(args.records, strict=args.strict)
        elif args.subcommand == "verify-screening":
            report, code = cmd_verify_screening(
                args.plan,
                args.results,
                allow_input_access_tier=args.allow_input_access_tier,
            )
        elif args.subcommand == "verify-result":
            report, code = cmd_verify_result(
                args.result,
                allow_input_access_tier=args.allow_input_access_tier,
            )
        else:
            parser.error(f"Unknown subcommand: {args.subcommand}")
            return 2
    except (FileNotFoundError, ValueError, json.JSONDecodeError) as exc:
        err_payload = {
            "command": args.subcommand,
            "ok": False,
            "errors": [{"type": "input_error", "message": str(exc)}],
        }
        write_output(err_payload, getattr(args, "out", None))
        return 2

    write_output(report, getattr(args, "out", None))
    return code


if __name__ == "__main__":
    sys.exit(main())
