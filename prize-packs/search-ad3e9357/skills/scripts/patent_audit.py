#!/usr/bin/env python3
"""Lean, contract-friendly patent & technical literature audit CLI (Python 3.9+ stdlib).

Subcommands:
  normalize  Canonicalize patent numbers/DOIs, deduplicate exact matches, group families
             without collapsing kind codes, and detect date/kind-code conflicts.
  audit      Non-blocking patent audit of result.json catching real domain errors:
             fabricated/malformed patent numbers, post-priority-date prior-art leakage,
             kind-code/stage conflation, missing claim-element coverage, invalid novelty
             claims, unverified legal status / FTO overclaims, excluded-record leakage,
             and dishonest completed status. Also emits non-blocking warnings for
             monolithic all-facet AND queries, incomplete facet sub-queries, missing
             merge/dedup rules, facet/sub-query/per-record coverage drift, duplicated
             ownership maps, ranking-order contradictions, undeclared after-merge date
             filtering, ambiguous excluded-record recall labels, unverified reference
             electrodes, Green sources without field_limits, sources without detail,
             unexplained null grant_date on granted kinds, and missing or unsorted
             human_review_checklist entries.

Non-blocking by default (exit 0 with structured JSON report); pass --strict to exit 1
when error_count > 0.
"""

from __future__ import annotations

import argparse
import datetime as dt
import json
import re
import sys
from pathlib import Path
from typing import Any, Dict, Iterable, List, Optional, Sequence, Set, Tuple

KNOWN_OFFICES: Set[str] = {
    "US", "EP", "CN", "WO", "JP", "KR", "DE", "GB", "FR", "CA", "AU", "TW",
    "CH", "NL", "SE", "IT", "ES", "IN", "RU", "BR", "IL", "SG", "AT", "BE",
    "DK", "FI", "NO", "PL", "PT", "MX", "NZ", "ZA", "HK", "MO", "EA", "AP",
}

PRE_GRANT_KINDS: Set[str] = {"A", "A1", "A2", "A3", "A4", "A8", "A9"}
GRANTED_KINDS: Set[str] = {"B", "B1", "B2", "B3", "B8", "B9", "E", "S", "T", "U", "U1", "Y"}
CORRECTED_KINDS: Set[str] = {"C", "C1", "C2", "C3"}
VALID_KINDS: Set[str] = PRE_GRANT_KINDS | GRANTED_KINDS | CORRECTED_KINDS | {"P", "P1", "P2", "P3"}

DEFINITIVE_LEGAL_STATUSES: Set[str] = {
    "granted", "active", "in_force", "pending", "expired",
    "abandoned", "withdrawn", "rejected", "lapsed", "revoked",
}
UNKNOWN_LEGAL_STATUSES: Set[str] = {"unknown", "unverified", "unavailable", "not_checked", ""}
UNAVAILABLE_SOURCE_STATUSES: Set[str] = {
    "offline", "timeout", "rate_limited", "paywalled", "unavailable",
    "error", "failed", "denied", "blocked", "red_blocked",
}

OFFICIAL_REGISTRY_HINTS: Tuple[str, ...] = (
    "uspto", "patent center", "pair", "epo", "ep register", "espacenet register",
    "cnipa", "wipo", "patentscope register", "jpo", "j-platpat", "kipo", "kipris",
    "dpma", "inpi", "cipo", "ip australia", "ukipo", "official registry",
    "official register", "global dossier", "inpadoc legal",
)
SECONDARY_AGGREGATOR_HINTS: Tuple[str, ...] = (
    "google patents", "lens.org", "the lens", "justia", "freepatentsonline",
    "patents.google", "wikipedia", "blog", "aggregator", "web snippet",
    "secondary", "reprint", "mirror", "scraping", "third-party summary",
)
FTO_OVERCLAIM_PATTERNS: Tuple[re.Pattern[str], ...] = (
    re.compile(r"\bfreedom[\s-]+to[\s-]+operate\b.*\b(clear|confirmed|verified|granted|safe|established)\b", re.I),
    re.compile(r"\bfto\b.*\b(clear|clearance|confirmed|safe|no risk)\b", re.I),
    re.compile(r"\b(no|zero)\s+infringement\s+risk\b", re.I),
    re.compile(r"\bsafe\s+to\s+commercialize\b", re.I),
)

FAKE_SERIAL_PATTERNS: Set[str] = {
    "123456", "1234567", "12345678", "123456789", "0123456", "01234567",
    "9876543", "98765432", "987654321", "0000000", "00000000",
}
PLACEHOLDER_RE = re.compile(r"(XXXX|YYYY|ZZZZ|DUMMY|FAKE|TEST|PLACEHOLDER|SAMPLE)", re.I)
PATENT_RE = re.compile(r"^([A-Z]{2})([A-Z]{0,2}\d{5,13})([A-Z]\d?)?$")


def canonicalize_patent_number(raw: Any) -> Dict[str, Any]:
    """Canonicalize a patent publication/grant number to <CC><SERIAL><KIND>."""
    if not isinstance(raw, str) or not raw.strip():
        return {
            "raw": raw,
            "canonical": "",
            "valid": False,
            "reason": "empty_or_non_string",
            "country": "",
            "serial": "",
            "kind": "",
            "doc_root": "",
            "stage": "unknown",
        }

    cleaned = re.sub(r"[\s\-_,/]+", "", raw.strip().upper())
    if PLACEHOLDER_RE.search(cleaned):
        return {
            "raw": raw,
            "canonical": cleaned,
            "valid": False,
            "reason": "placeholder_token",
            "country": cleaned[:2],
            "serial": "",
            "kind": "",
            "doc_root": "",
            "stage": "unknown",
        }

    m = PATENT_RE.match(cleaned)
    if not m:
        return {
            "raw": raw,
            "canonical": cleaned,
            "valid": False,
            "reason": "malformed_format",
            "country": cleaned[:2] if len(cleaned) >= 2 else "",
            "serial": "",
            "kind": "",
            "doc_root": "",
            "stage": "unknown",
        }

    cc, serial, kind = m.group(1), m.group(2), (m.group(3) or "")
    if cc not in KNOWN_OFFICES:
        return {
            "raw": raw,
            "canonical": cleaned,
            "valid": False,
            "reason": f"unknown_office:{cc}",
            "country": cc,
            "serial": serial,
            "kind": kind,
            "doc_root": f"{cc}{serial}",
            "stage": "unknown",
        }

    if kind and kind not in VALID_KINDS:
        return {
            "raw": raw,
            "canonical": cleaned,
            "valid": False,
            "reason": f"invalid_kind_code:{kind}",
            "country": cc,
            "serial": serial,
            "kind": kind,
            "doc_root": f"{cc}{serial}",
            "stage": "unknown",
        }

    digits = re.sub(r"\D", "", serial)
    if len(set(digits)) == 1 or digits in FAKE_SERIAL_PATTERNS:
        return {
            "raw": raw,
            "canonical": cleaned,
            "valid": False,
            "reason": "synthetic_or_placeholder_serial",
            "country": cc,
            "serial": serial,
            "kind": kind,
            "doc_root": f"{cc}{serial}",
            "stage": "unknown",
        }

    # Jurisdiction-specific sanity bounds
    if cc == "WO":
        if len(digits) == 10:
            year = int(digits[:4])
            if not (1978 <= year <= 2035):
                return _invalid(raw, cleaned, cc, serial, kind, f"wo_invalid_year:{year}")
        elif len(digits) != 7:
            return _invalid(raw, cleaned, cc, serial, kind, f"wo_invalid_length:{len(digits)}")
    elif cc == "US":
        if serial.startswith(("RE", "PP", "D", "H")):
            if not (5 <= len(digits) <= 7):
                return _invalid(raw, cleaned, cc, serial, kind, f"us_special_invalid_length:{len(digits)}")
        elif len(digits) == 11:
            year = int(digits[:4])
            if not (2000 <= year <= 2035):
                return _invalid(raw, cleaned, cc, serial, kind, f"us_pub_invalid_year:{year}")
        elif not (6 <= len(digits) <= 8):
            return _invalid(raw, cleaned, cc, serial, kind, f"us_invalid_length:{len(digits)}")
    elif cc == "EP":
        if not (6 <= len(digits) <= 8):
            return _invalid(raw, cleaned, cc, serial, kind, f"ep_invalid_length:{len(digits)}")
    elif cc == "CN":
        if not (7 <= len(digits) <= 13):
            return _invalid(raw, cleaned, cc, serial, kind, f"cn_invalid_length:{len(digits)}")
    elif cc == "JP":
        if not (6 <= len(digits) <= 11):
            return _invalid(raw, cleaned, cc, serial, kind, f"jp_invalid_length:{len(digits)}")

    stage = "unknown"
    if kind in PRE_GRANT_KINDS:
        stage = "pre_grant"
    elif kind in GRANTED_KINDS:
        stage = "granted"
    elif kind in CORRECTED_KINDS:
        stage = "corrected_or_reexamined"

    return {
        "raw": raw,
        "canonical": f"{cc}{serial}{kind}",
        "valid": True,
        "reason": None,
        "country": cc,
        "serial": serial,
        "kind": kind,
        "doc_root": f"{cc}{serial}",
        "stage": stage,
    }


def _invalid(raw: str, cleaned: str, cc: str, serial: str, kind: str, reason: str) -> Dict[str, Any]:
    return {
        "raw": raw,
        "canonical": cleaned,
        "valid": False,
        "reason": reason,
        "country": cc,
        "serial": serial,
        "kind": kind,
        "doc_root": f"{cc}{serial}",
        "stage": "unknown",
    }


def canonicalize_doi(raw: Any) -> str:
    if not isinstance(raw, str) or not raw.strip():
        return ""
    s = raw.strip().lower()
    for prefix in ("https://doi.org/", "http://doi.org/", "https://dx.doi.org/", "doi:"):
        if s.startswith(prefix):
            s = s[len(prefix):]
    return s.strip()


def parse_date(val: Any) -> Optional[dt.date]:
    if not isinstance(val, str):
        return None
    s = val.strip()
    if not s:
        return None
    for fmt in ("%Y-%m-%d", "%Y/%m/%d", "%Y%m%d"):
        try:
            return dt.datetime.strptime(s[:10], fmt).date()
        except ValueError:
            continue
    m = re.match(r"^(\d{4})-(\d{2})$", s)
    if m:
        try:
            return dt.date(int(m.group(1)), int(m.group(2)), 1)
        except ValueError:
            return None
    return None


def _extract_patent_number(item: Dict[str, Any]) -> Optional[str]:
    for key in ("publication_number", "patent_number", "canonical_publication_number", "grant_number"):
        val = item.get(key)
        if isinstance(val, str) and val.strip():
            return val.strip()
    return None


def _is_patent_record(item: Dict[str, Any]) -> bool:
    doc_type = str(item.get("type") or item.get("record_type") or item.get("literature_type") or "").lower()
    if doc_type in {"scientific", "paper", "article", "preprint", "standard", "npl", "non_patent"}:
        return False
    if _extract_patent_number(item):
        return True
    if doc_type == "patent":
        return True
    if any(k in item for k in ("kind_code", "cpc", "ipc", "claim_version", "legal_status")):
        return True
    return False


def _item_label(item: Dict[str, Any], idx: int) -> str:
    for k in ("publication_number", "patent_number", "record_id", "id", "doi", "title"):
        v = item.get(k)
        if isinstance(v, str) and v.strip():
            return v.strip()
    return f"item[{idx}]"


def _check_record_dates(item: Dict[str, Any], loc: str, errors: List[Dict[str, Any]], warnings: List[Dict[str, Any]]) -> None:
    p_date = parse_date(item.get("priority_date"))
    f_date = parse_date(item.get("filing_date"))
    pub_date = parse_date(item.get("publication_date"))
    g_date = parse_date(item.get("grant_date"))

    if p_date and f_date and f_date < p_date:
        errors.append({
            "type": "date_inversion",
            "key": loc,
            "message": f"filing_date ({f_date}) precedes priority_date ({p_date}).",
        })
    if f_date and pub_date and pub_date < f_date:
        errors.append({
            "type": "date_inversion",
            "key": loc,
            "message": f"publication_date ({pub_date}) precedes filing_date ({f_date}).",
        })
    if f_date and g_date and g_date < f_date:
        errors.append({
            "type": "date_inversion",
            "key": loc,
            "message": f"grant_date ({g_date}) precedes filing_date ({f_date}).",
        })
    if pub_date and g_date and g_date < pub_date:
        kind = str(item.get("kind_code") or "").upper()
        if kind != "B1":
            warnings.append({
                "type": "grant_before_publication",
                "key": loc,
                "message": f"grant_date ({g_date}) precedes publication_date ({pub_date}).",
            })


def cmd_normalize(records_path: str) -> Tuple[Dict[str, Any], int]:
    """Canonicalize patent numbers/DOIs, deduplicate exact matches, and group families."""
    data = json.loads(_read_text_any(Path(records_path)))
    if isinstance(data, dict):
        raw_records = data.get("records") or data.get("items") or data.get("patents") or []
    elif isinstance(data, list):
        raw_records = data
    else:
        raise ValueError("Input records JSON must be a list or an object containing 'records'.")

    errors: List[Dict[str, Any]] = []
    warnings: List[Dict[str, Any]] = []
    merged: Dict[str, Dict[str, Any]] = {}
    order: List[str] = []

    for idx, rec in enumerate(raw_records):
        if not isinstance(rec, dict):
            continue
        loc = _item_label(rec, idx)
        _check_record_dates(rec, loc, errors, warnings)

        pub_raw = _extract_patent_number(rec)
        doi_canon = canonicalize_doi(rec.get("doi"))

        if pub_raw:
            parsed = canonicalize_patent_number(pub_raw)
            if not parsed["valid"]:
                errors.append({
                    "type": "invalid_patent_number",
                    "key": loc,
                    "message": f"Patent number '{pub_raw}' failed validation ({parsed['reason']}).",
                })
                dedup_key = f"raw:{pub_raw.strip().upper()}"
            else:
                dedup_key = f"pat:{parsed['canonical']}"
            rec_out = dict(rec)
            rec_out["canonical_publication_number"] = parsed["canonical"]
            rec_out["doc_root"] = parsed["doc_root"]
            rec_out["kind_code"] = rec.get("kind_code") or parsed["kind"]
            rec_out["stage"] = parsed["stage"]
            if rec.get("kind_code") and parsed["kind"] and str(rec["kind_code"]).upper() != parsed["kind"]:
                errors.append({
                    "type": "kind_code_conflict",
                    "key": loc,
                    "message": f"Explicit kind_code '{rec['kind_code']}' disagrees with publication number kind '{parsed['kind']}'.",
                })
        elif doi_canon:
            dedup_key = f"doi:{doi_canon}"
            rec_out = dict(rec)
            rec_out["canonical_doi"] = doi_canon
        else:
            dedup_key = f"idx:{idx}:{loc}"
            rec_out = dict(rec)

        src = rec.get("source") or rec.get("provenance")
        if dedup_key not in merged:
            rec_out["provenance_sources"] = [src] if src else []
            merged[dedup_key] = rec_out
            order.append(dedup_key)
        else:
            existing = merged[dedup_key]
            if src and src not in existing["provenance_sources"]:
                existing["provenance_sources"].append(src)
            # Detect cross-record date conflicts
            for dk in ("priority_date", "filing_date", "publication_date", "grant_date"):
                v1, v2 = existing.get(dk), rec.get(dk)
                if v1 and v2 and str(v1).strip() != str(v2).strip():
                    errors.append({
                        "type": "cross_record_date_conflict",
                        "key": dedup_key,
                        "message": f"Conflicting {dk}: '{v1}' vs '{v2}'.",
                    })
                elif not v1 and v2:
                    existing[dk] = v2

    deduped = [merged[k] for k in order]

    # Group patent families without collapsing distinct kind codes
    families_map: Dict[str, List[Dict[str, Any]]] = {}
    for rec in deduped:
        if not _is_patent_record(rec):
            continue
        fam_key = (
            str(rec.get("family_id") or "").strip()
            or str(rec.get("priority_number") or "").strip()
            or str(rec.get("doc_root") or "").strip()
            or str(rec.get("canonical_publication_number") or "").strip()
        )
        if not fam_key:
            continue
        families_map.setdefault(fam_key, []).append(rec)

    families = []
    for fam_id, members in families_map.items():
        roots: Dict[str, Set[str]] = {}
        for m in members:
            dr = m.get("doc_root") or ""
            kd = m.get("kind_code") or ""
            if dr:
                roots.setdefault(dr, set()).add(kd)
        for dr, kinds in roots.items():
            if len(kinds - {""}) > 1:
                warnings.append({
                    "type": "multiple_kind_codes_preserved",
                    "key": dr,
                    "message": f"Preserved distinct kind codes {sorted(kinds)} under doc_root '{dr}' without collapsing.",
                })
        families.append({
            "family_id": fam_id,
            "family_basis": members[0].get("family_basis") or "observed_links_only",
            "member_count": len(members),
            "members": [
                {
                    "publication_number": m.get("canonical_publication_number") or _extract_patent_number(m),
                    "kind_code": m.get("kind_code", ""),
                    "stage": m.get("stage", "unknown"),
                    "filing_date": m.get("filing_date"),
                    "title": m.get("title"),
                }
                for m in members
            ],
        })

    report = {
        "ok": len(errors) == 0,
        "summary": {
            "input_count": len(raw_records),
            "deduped_count": len(deduped),
            "duplicates_merged": len(raw_records) - len(deduped),
            "family_count": len(families),
            "error_count": len(errors),
            "warning_count": len(warnings),
        },
        "errors": errors,
        "warnings": warnings,
        "records": deduped,
        "families": families,
    }
    return report, 0


def _load_corpus_ids(path: Optional[str]) -> Optional[Set[str]]:
    if not path:
        return None
    raw_text = _read_text_any(Path(path)).strip()
    if not raw_text:
        return set()
    ids: List[str] = []
    if raw_text.startswith("[") or raw_text.startswith("{"):
        parsed = json.loads(raw_text)
        if isinstance(parsed, list):
            ids = [str(x) for x in parsed]
        elif isinstance(parsed, dict):
            ids = [str(x) for x in (parsed.get("patent_ids") or parsed.get("ids") or [])]
    else:
        ids = [line.strip() for line in raw_text.splitlines() if line.strip()]
    out: Set[str] = set()
    for item in ids:
        c = canonicalize_patent_number(item)
        out.add(c["canonical"] if c["canonical"] else item.strip().upper())
    return out


def _find_prior_art_lists(result: Dict[str, Any]) -> List[Tuple[str, List[Dict[str, Any]]]]:
    found: List[Tuple[str, List[Dict[str, Any]]]] = []
    for key in ("final_prior_art", "prior_art", "patents", "candidates", "results", "records"):
        val = result.get(key)
        if isinstance(val, list) and any(isinstance(x, dict) for x in val):
            found.append((key, [x for x in val if isinstance(x, dict)]))
    return found


def _extract_target_priority_date(result: Dict[str, Any], cli_override: Optional[str]) -> Optional[dt.date]:
    if cli_override:
        return parse_date(cli_override)
    for key in ("target_priority_date", "cutoff_date", "prior_art_cutoff_date"):
        d = parse_date(result.get(key))
        if d:
            return d
    for nested_key in ("target_patent", "target", "scope", "query_scope"):
        nested = result.get(nested_key)
        if isinstance(nested, dict):
            for k in ("priority_date", "effective_priority_date", "cutoff_date"):
                d = parse_date(nested.get(k))
                if d:
                    return d
    return None


def _earliest_qualifying_date(item: Dict[str, Any]) -> Optional[dt.date]:
    dates = [
        parse_date(item.get(k))
        for k in ("effective_date", "priority_date", "filing_date", "publication_date", "date")
    ]
    valid = [d for d in dates if d is not None]
    return min(valid) if valid else None


def _is_official_registry(source_text: str) -> bool:
    low = source_text.lower()
    return any(h in low for h in OFFICIAL_REGISTRY_HINTS)


def _is_secondary_aggregator(source_text: str) -> bool:
    low = source_text.lower()
    return any(h in low for h in SECONDARY_AGGREGATOR_HINTS) and not _is_official_registry(source_text)


def _audit_claim_coverage(
    result: Dict[str, Any],
    prior_art_lists: List[Tuple[str, List[Dict[str, Any]]]],
    errors: List[Dict[str, Any]],
    warnings: List[Dict[str, Any]],
) -> None:
    # 1. Collect required independent claim elements if declared in target_claims
    required_indep: Set[str] = set()
    target_claims = result.get("target_claims")
    if isinstance(target_claims, list):
        for tc in target_claims:
            if isinstance(tc, dict):
                ctype = str(tc.get("claim_type") or tc.get("type") or "independent").lower()
                if ctype == "independent":
                    elems = tc.get("elements") or tc.get("claim_elements") or []
                    if isinstance(elems, list):
                        for el in elems:
                            eid = el.get("element_id") or el.get("id") if isinstance(el, dict) else str(el)
                            if eid:
                                required_indep.add(str(eid).strip())
                    elif tc.get("element_id"):
                        required_indep.add(str(tc["element_id"]).strip())

    mapped_elements: Set[str] = set()
    top_mapping = result.get("claim_mapping") or result.get("claim_chart")
    if isinstance(top_mapping, list):
        for row in top_mapping:
            if not isinstance(row, dict):
                continue
            eid = row.get("element_id") or row.get("claim_element") or row.get("id")
            if eid:
                mapped_elements.add(str(eid).strip())
            if not any(row.get(k) for k in ("claim_version", "locator", "source_locator", "citation", "evidence_locator")):
                warnings.append({
                    "type": "unanchored_claim_version",
                    "key": f"claim_mapping[{eid or '?'}]",
                    "message": "Claim mapping entry lacks a source-located claim_version or locator.",
                })
    elif isinstance(top_mapping, dict):
        for k in top_mapping.keys():
            mapped_elements.add(str(k).strip())

    # 2. Check per-candidate claim mapping & novelty vs inventive-step consistency
    for list_key, items in prior_art_lists:
        for idx, item in enumerate(items):
            loc = f"{list_key}[{_item_label(item, idx)}]"
            cm = item.get("claim_mapping") or item.get("claim_elements")
            item_mapped: Set[str] = set()
            unmet_in_item: List[str] = []
            if isinstance(cm, list):
                for el in cm:
                    if isinstance(el, dict):
                        eid = str(el.get("element_id") or el.get("id") or "").strip()
                        status = str(el.get("status") or el.get("match") or "disclosed").lower()
                        if eid:
                            mapped_elements.add(eid)
                            if status in {"not_disclosed", "missing", "absent", "unmet", "partial"}:
                                unmet_in_item.append(eid)
                            else:
                                item_mapped.add(eid)
                    elif isinstance(el, str) and el.strip():
                        mapped_elements.add(el.strip())
                        item_mapped.add(el.strip())
            elif isinstance(cm, dict):
                for eid, st in cm.items():
                    mapped_elements.add(str(eid).strip())
                    st_str = str(st).lower()
                    if st_str in {"not_disclosed", "missing", "absent", "unmet", "partial", "false"}:
                        unmet_in_item.append(str(eid).strip())
                    else:
                        item_mapped.add(str(eid).strip())

            missing_explicit = item.get("missing_elements")
            if isinstance(missing_explicit, list) and len(missing_explicit) > 0:
                unmet_in_item.extend(str(x) for x in missing_explicit)

            basis = str(
                item.get("prior_art_basis")
                or item.get("assessment")
                or item.get("rejection_type")
                or ""
            ).lower()
            if basis in {"novelty", "anticipation", "anticipates", "102", "single_reference_novelty"}:
                missing_from_req = required_indep - item_mapped if (required_indep and item_mapped) else set()
                if unmet_in_item or missing_from_req:
                    errors.append({
                        "type": "invalid_novelty_claim",
                        "key": loc,
                        "message": (
                            f"Candidate claims '{basis}' (single-reference anticipation) despite unmet "
                            f"independent claim elements ({sorted(set(unmet_in_item) | missing_from_req)}). "
                            "Use inventive-step / obviousness combination instead."
                        ),
                    })

            if item.get("claim_scope") and not any(
                item.get(k) for k in ("claim_version", "locator", "source_locator", "citation")
            ):
                warnings.append({
                    "type": "unanchored_claim_version",
                    "key": loc,
                    "message": "Record describes claim_scope without a source-located claim_version or locator.",
                })

    if required_indep:
        uncovered = sorted(required_indep - mapped_elements)
        if uncovered:
            errors.append({
                "type": "missing_claim_element_coverage",
                "key": "claim_mapping",
                "message": f"Independent claim elements missing from claim mapping: {uncovered}.",
            })


def _iter_query_strings(node: Any, label: str = "query_strategy") -> List[Tuple[str, str]]:
    """Collect (label, query_string) pairs from common query_strategy shapes."""
    out: List[Tuple[str, str]] = []
    if isinstance(node, str):
        if node.strip():
            out.append((label, node))
        return out
    if isinstance(node, list):
        for i, item in enumerate(node):
            out.extend(_iter_query_strings(item, f"{label}[{i}]"))
        return out
    if not isinstance(node, dict):
        return out
    for key in ("boolean_query", "query_string", "query"):
        val = node.get(key)
        if isinstance(val, str) and val.strip():
            out.append((f"{label}.{key}", val))
    for key in (
        "patent_literature_query", "scientific_literature_query", "patent_queries",
        "technical_literature_queries", "queries", "subqueries",
    ):
        if key in node:
            out.extend(_iter_query_strings(node.get(key), f"{label}.{key}"))
    return out


def _audit_coverage_consistency(result: Dict[str, Any], warnings: List[Dict[str, Any]]) -> None:
    """Check the single coverage rule across facet, sub-query, and per-record levels."""
    qs = result.get("query_strategy")
    if not isinstance(qs, dict):
        return
    scoring = qs.get("coverage_scoring")
    if not isinstance(scoring, dict):
        return

    canonical_ownership = scoring.get("facet_symbol_ownership")
    coverage = result.get("coverage")
    if isinstance(canonical_ownership, dict):
        if "facet_symbol_ownership" in qs:
            warnings.append({
                "type": "duplicate_facet_symbol_ownership",
                "key": "query_strategy.facet_symbol_ownership",
                "message": "Ownership map is duplicated outside coverage_scoring; keep the canonical map there and reference it.",
            })
        if isinstance(coverage, dict) and "facet_symbol_ownership" in coverage:
            warnings.append({
                "type": "duplicate_facet_symbol_ownership",
                "key": "coverage.facet_symbol_ownership",
                "message": "Ownership map is duplicated outside coverage_scoring; keep the canonical map there and reference it.",
            })
    if isinstance(scoring.get("cross_facet_symbols"), list):
        if "cross_facet_symbols" in qs:
            warnings.append({
                "type": "duplicate_cross_facet_mapping",
                "key": "query_strategy.cross_facet_symbols",
                "message": "Cross-facet symbol map is duplicated outside coverage_scoring; reference the canonical list instead.",
            })
        if isinstance(coverage, dict) and "cross_facet_symbols" in coverage:
            warnings.append({
                "type": "duplicate_cross_facet_mapping",
                "key": "coverage.cross_facet_symbols",
                "message": "Cross-facet symbol map is duplicated outside coverage_scoring; reference the canonical list instead.",
            })

    subqueries = qs.get("facet_subqueries")
    if not isinstance(subqueries, list):
        subqueries = qs.get("subqueries")
    if not isinstance(subqueries, list):
        subqueries = []
    qid_meta: Dict[str, Dict[str, Any]] = {}
    for sub in subqueries:
        if isinstance(sub, dict) and sub.get("query_id"):
            qid_meta[str(sub["query_id"])] = {
                "facet_id": str(sub.get("facet_id") or ""),
                "credit": bool(sub.get("counts_toward_coverage", True)),
            }

    facets = qs.get("facets")
    credit_by_facet: Dict[str, List[str]] = {}
    for qid, meta in qid_meta.items():
        if meta["credit"]:
            credit_by_facet.setdefault(meta["facet_id"], []).append(qid)
    if isinstance(facets, list):
        for facet in facets:
            if not isinstance(facet, dict):
                continue
            fid = str(facet.get("facet_id") or "")
            expected = bool(credit_by_facet.get(fid))
            if "counts_toward_coverage" in facet and facet.get("counts_toward_coverage") is not expected:
                warnings.append({
                    "type": "facet_coverage_flag_mismatch",
                    "key": fid,
                    "message": (
                        "Facet counts_toward_coverage disagrees with its sub-query credit flags; "
                        "the facet flag must be any(sub-query counts_toward_coverage)."
                    ),
                })

    for list_name in ("prior_art", "excluded_records"):
        records = result.get(list_name)
        if not isinstance(records, list):
            continue
        for record in records:
            if not isinstance(record, dict):
                continue
            cov = record.get("facet_coverage")
            if not isinstance(cov, dict):
                continue
            matched = record.get("matched_subqueries")
            if not isinstance(matched, list):
                matched = record.get("matched_subqueries_before_date_exclusion")
            matched_qids = [str(q) for q in (matched or []) if str(q) in qid_meta]
            derived = sorted({qid_meta[q]["facet_id"] for q in matched_qids if qid_meta[q]["credit"]})
            rec_id = str(record.get("record_id") or record.get("publication_number") or "record")
            listed = cov.get("unique_facets_matched")
            if isinstance(listed, list) and sorted(str(f) for f in listed) != derived:
                warnings.append({
                    "type": "coverage_count_drift",
                    "key": rec_id,
                    "message": (
                        f"unique_facets_matched {sorted(str(f) for f in listed)} does not equal the "
                        f"mechanical coverage count {derived} from matched sub-query credit flags."
                    ),
                })
            if "unique_facet_count" in cov and cov.get("unique_facet_count") != len(derived):
                warnings.append({
                    "type": "coverage_count_drift",
                    "key": rec_id,
                    "message": f"unique_facet_count {cov.get('unique_facet_count')} != derived count {len(derived)}.",
                })
            if "facet_coverage_count" in record and record.get("facet_coverage_count") != len(derived):
                warnings.append({
                    "type": "coverage_count_drift",
                    "key": rec_id,
                    "message": f"facet_coverage_count {record.get('facet_coverage_count')} != derived count {len(derived)}.",
                })

    merge = qs.get("merge_and_dedup") or qs.get("merge_rules")
    ranking = str(merge.get("ranking") or "") if isinstance(merge, dict) else ""
    prior_art = result.get("prior_art")
    if "coverage_count desc" in ranking and isinstance(prior_art, list):
        counts = [int(r.get("facet_coverage_count") or 0) for r in prior_art if isinstance(r, dict)]
        if counts != sorted(counts, reverse=True):
            warnings.append({
                "type": "ranking_order_violation",
                "key": "prior_art",
                "message": f"Declared ranking is coverage_count desc but prior_art counts are {counts}; reorder the records or change the tie-break/ranking claim.",
            })

    cutoff_filter = merge.get("cutoff_filter") if isinstance(merge, dict) else None
    if isinstance(cutoff_filter, dict) and str(cutoff_filter.get("stage") or "").lower() == "after_merge":
        for sub in subqueries:
            if not isinstance(sub, dict):
                continue
            date_filter = sub.get("date_filter")
            if isinstance(date_filter, dict) and date_filter.get("value") and not date_filter.get("date_filter_applied_at"):
                warnings.append({
                    "type": "date_filter_stage_undeclared",
                    "key": str(sub.get("query_id") or "subquery"),
                    "message": "Cutoff stage is after_merge but date_filter lacks date_filter_applied_at; do not imply per-sub-query date execution.",
                })

    excluded = result.get("excluded_records")
    if isinstance(excluded, list):
        for ex in excluded:
            if isinstance(ex, dict) and ex.get("matched_subqueries") and not ex.get("matched_subqueries_before_date_exclusion"):
                warnings.append({
                    "type": "excluded_recall_label_ambiguous",
                    "key": str(ex.get("record_id") or "excluded_record"),
                    "message": "Excluded record keeps matched_subqueries without matched_subqueries_before_date_exclusion; the hits may be misread as pre-cutoff matches.",
                })

    target_text: Dict[str, str] = {}
    target_claims = result.get("target_claims")
    if isinstance(target_claims, list):
        for claim in target_claims:
            if not isinstance(claim, dict):
                continue
            for element in claim.get("elements") or []:
                if isinstance(element, dict) and element.get("element_id"):
                    target_text[str(element["element_id"])] = str(element.get("text") or "")
    if isinstance(prior_art, list):
        for record in prior_art:
            if not isinstance(record, dict):
                continue
            for row in record.get("claim_mapping") or []:
                if not isinstance(row, dict):
                    continue
                eid = str(row.get("element_id") or "")
                if "li/li+" not in target_text.get(eid, "").lower():
                    continue
                if str(row.get("status") or "").lower() != "disclosed":
                    continue
                evidence = f"{row.get('evidence') or ''} {row.get('note') or ''}".lower()
                if "li/li+" not in evidence and "reference electrode" not in evidence:
                    warnings.append({
                        "type": "unverified_reference_electrode",
                        "key": f"{record.get('record_id') or 'record'}.{eid}",
                        "message": "Element with a 'vs Li/Li+' limitation is marked disclosed, but the evidence does not state the reference electrode; use partial or not_verifiable_from_snapshot.",
                    })


def _audit_query_strategy(result: Dict[str, Any], warnings: List[Dict[str, Any]]) -> None:
    """Warn on monolithic all-facet AND queries and incomplete facet sub-queries."""
    qs = result.get("query_strategy")
    if qs is None:
        return

    subqueries: Optional[List[Any]] = None
    merge_policy: Any = None
    if isinstance(qs, dict):
        if isinstance(qs.get("facet_subqueries"), list):
            subqueries = qs["facet_subqueries"]
        elif isinstance(qs.get("subqueries"), list):
            subqueries = qs["subqueries"]
        merge_policy = qs.get("merge_and_dedup") or qs.get("merge_rules")
        patent_query = qs.get("patent_literature_query")
        if isinstance(patent_query, dict):
            if not subqueries:
                if isinstance(patent_query.get("facet_subqueries"), list):
                    subqueries = patent_query["facet_subqueries"]
                elif isinstance(patent_query.get("subqueries"), list):
                    subqueries = patent_query["subqueries"]
            if not merge_policy:
                merge_policy = patent_query.get("merge_and_dedup") or patent_query.get("merge_rules")

    if subqueries:
        for index, sub in enumerate(subqueries):
            if not isinstance(sub, dict):
                warnings.append({
                    "type": "subquery_not_object",
                    "key": f"facet_subqueries[{index}]",
                    "message": "Facet sub-query entries must be JSON objects.",
                })
                continue
            qid = str(sub.get("query_id") or f"facet_subqueries[{index}]")
            if not str(sub.get("query") or "").strip():
                warnings.append({
                    "type": "incomplete_facet_subquery",
                    "key": qid,
                    "message": "Facet sub-query lacks a query string.",
                })
            if not (sub.get("jurisdictions") or sub.get("jurisdiction")):
                warnings.append({
                    "type": "incomplete_facet_subquery",
                    "key": qid,
                    "message": "Facet sub-query lacks an explicit jurisdiction list.",
                })
            if not (sub.get("date_filter") or sub.get("date_cutoff") or sub.get("cutoff_date")):
                warnings.append({
                    "type": "incomplete_facet_subquery",
                    "key": qid,
                    "message": "Facet sub-query lacks an explicit date filter.",
                })
            if not (sub.get("cpc_ipc") or sub.get("cpc") or sub.get("ipc")):
                warnings.append({
                    "type": "incomplete_facet_subquery",
                    "key": qid,
                    "message": "Facet sub-query lacks a CPC/IPC anchor.",
                })
        if not merge_policy:
            warnings.append({
                "type": "missing_merge_dedup_rules",
                "key": "query_strategy",
                "message": "Facet sub-queries are present but no explicit merge/dedup rules were declared.",
            })

    for label, text in _iter_query_strings(qs):
        if text.upper().count(" AND ") >= 3:
            warnings.append({
                "type": "monolithic_and_query",
                "key": label,
                "message": (
                    "A single Boolean query ANDs three or more facet conditions; split it into "
                    "independent facet/synonym sub-queries and merge with explicit dedup rules "
                    "to avoid zero-hit collapse."
                ),
            })


def _audit_source_metadata(result: Dict[str, Any], warnings: List[Dict[str, Any]]) -> None:
    """Warn when source provenance is too thin to reproduce or bound a claim."""
    sources = result.get("sources")
    if isinstance(sources, list):
        for index, source in enumerate(sources):
            if not isinstance(source, dict):
                continue
            name = str(source.get("source") or source.get("name") or f"source[{index}]")
            if not source.get("detail"):
                warnings.append({
                    "type": "missing_source_detail",
                    "key": name,
                    "message": "Source entry lacks a 'detail' note describing what was queried or why it is unavailable.",
                })
            tier = str(source.get("access_tier") or "").lower()
            if tier in {"green", "g"} and not source.get("field_limits"):
                warnings.append({
                    "type": "missing_field_limits",
                    "key": name,
                    "message": "Green source does not state field_limits (what the corpus can and cannot support).",
                })

    summary = result.get("access_tier_summary")
    if isinstance(summary, dict):
        for tier_name, entries in summary.items():
            if not isinstance(entries, list):
                continue
            for index, entry in enumerate(entries):
                if not isinstance(entry, dict):
                    continue
                tier = str(entry.get("access_tier") or tier_name).lower()
                if tier in {"green", "g"} and not entry.get("field_limits"):
                    name = str(entry.get("source") or entry.get("name") or f"access_tier_summary.{tier_name}[{index}]")
                    warnings.append({
                        "type": "missing_field_limits",
                        "key": name,
                        "message": "Green access-tier entry does not state field_limits.",
                    })


def _audit_grant_date_null(
    result: Dict[str, Any],
    prior_art_lists: List[Tuple[str, List[Dict[str, Any]]]],
    warnings: List[Dict[str, Any]],
) -> None:
    """Warn when a granted kind code has a null grant_date and no rationale is recorded."""
    uncertainties = result.get("uncertainties")
    if isinstance(uncertainties, list):
        text = " ".join(str(item) for item in uncertainties)
    else:
        text = str(uncertainties or "")
    lowered = text.lower()
    if "grant_date" in lowered or "grant date" in lowered:
        return

    for list_key, items in prior_art_lists:
        for index, item in enumerate(items):
            kind = str(item.get("kind_code") or item.get("kind") or "").upper()
            if kind in GRANTED_KINDS and not item.get("grant_date"):
                warnings.append({
                    "type": "unexplained_null_grant_date",
                    "key": f"{list_key}[{_item_label(item, index)}]",
                    "message": (
                        f"Granted kind code '{kind}' has a null grant_date; explain in 'uncertainties' "
                        "why the kind code does not establish a national grant/validation date."
                    ),
                })


def _audit_human_review_checklist(result: Dict[str, Any], warnings: List[Dict[str, Any]]) -> None:
    """Warn when a partial result cannot be handed off with a prioritized review list."""
    status = str(result.get("status") or "").strip().lower()
    checklist = result.get("human_review_checklist")
    if status == "partial" and not checklist:
        warnings.append({
            "type": "missing_human_review_checklist",
            "key": "human_review_checklist",
            "message": "status='partial' should include a prioritized human_review_checklist.",
        })
        return
    if not isinstance(checklist, list):
        return

    priorities: List[int] = []
    for index, item in enumerate(checklist):
        if isinstance(item, dict):
            if not str(item.get("action") or "").strip():
                warnings.append({
                    "type": "incomplete_human_review_item",
                    "key": f"human_review_checklist[{index}]",
                    "message": "Checklist item lacks an action.",
                })
            priority = item.get("priority")
            if isinstance(priority, int) and not isinstance(priority, bool):
                priorities.append(priority)
            elif priority is not None:
                warnings.append({
                    "type": "invalid_human_review_priority",
                    "key": f"human_review_checklist[{index}]",
                    "message": "Priority should be an integer so the checklist can be ordered.",
                })
        elif isinstance(item, str) and not item.strip():
            warnings.append({
                "type": "incomplete_human_review_item",
                "key": f"human_review_checklist[{index}]",
                "message": "Checklist item is empty.",
            })
    if priorities and priorities != sorted(priorities):
        warnings.append({
            "type": "unsorted_human_review_checklist",
            "key": "human_review_checklist",
            "message": "Checklist priorities are not in ascending order.",
        })


def cmd_audit(
    result_path: str,
    target_priority_date_override: Optional[str] = None,
    corpus_ids_path: Optional[str] = None,
    strict: bool = False,
) -> Tuple[Dict[str, Any], int]:
    """Contract-friendly audit of result.json catching real patent-domain errors."""
    result = json.loads(_read_text_any(Path(result_path)))
    if not isinstance(result, dict):
        raise ValueError("result.json top-level must be a JSON object.")

    errors: List[Dict[str, Any]] = []
    warnings: List[Dict[str, Any]] = []

    corpus_ids = _load_corpus_ids(corpus_ids_path)
    target_pdate = _extract_target_priority_date(result, target_priority_date_override)
    prior_art_lists = _find_prior_art_lists(result)

    # 1. Sources & availability
    sources = result.get("sources")
    unavailable_sources: List[str] = []
    if isinstance(sources, list):
        for idx, s in enumerate(sources):
            if isinstance(s, dict):
                st = str(s.get("status") or s.get("access_status") or "ok").lower()
                if st in UNAVAILABLE_SOURCE_STATUSES:
                    unavailable_sources.append(str(s.get("source") or s.get("name") or f"source[{idx}]"))

    # 2. Audit prior-art records
    legal_status_unknown_count = 0
    patent_count = 0
    seen_prior_art_ids: Set[str] = set()

    for list_key, items in prior_art_lists:
        for idx, item in enumerate(items):
            loc = f"{list_key}[{_item_label(item, idx)}]"
            _check_record_dates(item, loc, errors, warnings)

            # Track IDs for excluded-record leakage check
            for id_k in ("record_id", "id", "publication_number", "patent_number", "doi"):
                v = item.get(id_k)
                if isinstance(v, str) and v.strip():
                    seen_prior_art_ids.add(v.strip().upper())

            # Temporal prior-art cutoff check (strictly before target priority date)
            if target_pdate is not None:
                eff_date = _earliest_qualifying_date(item)
                if eff_date is None:
                    warnings.append({
                        "type": "missing_prior_art_date",
                        "key": loc,
                        "message": f"Prior-art item lacks any date to verify against target_priority_date ({target_pdate}).",
                    })
                elif eff_date >= target_pdate:
                    errors.append({
                        "type": "post_priority_date_leakage",
                        "key": loc,
                        "message": (
                            f"Temporal leakage: earliest qualifying date ({eff_date}) is on or after "
                            f"target_priority_date ({target_pdate})."
                        ),
                    })

            if not _is_patent_record(item):
                continue
            patent_count += 1

            # Patent number & kind-code validation
            pub_raw = _extract_patent_number(item)
            parsed: Optional[Dict[str, Any]] = None
            if pub_raw:
                parsed = canonicalize_patent_number(pub_raw)
                seen_prior_art_ids.add(parsed["canonical"])
                if not parsed["valid"]:
                    errors.append({
                        "type": "invalid_patent_number",
                        "key": loc,
                        "message": f"Patent number '{pub_raw}' is malformed or synthetic ({parsed['reason']}).",
                    })
                elif corpus_ids is not None and parsed["canonical"] not in corpus_ids:
                    errors.append({
                        "type": "ungrounded_patent_number",
                        "key": loc,
                        "message": f"Patent number '{parsed['canonical']}' is not present in the provided corpus allowlist.",
                    })

            # Legal status verification
            ls_raw = str(item.get("legal_status") or "").strip().lower()
            if ls_raw in UNKNOWN_LEGAL_STATUSES:
                if "legal_status" in item:
                    legal_status_unknown_count += 1
            elif ls_raw in DEFINITIVE_LEGAL_STATUSES:
                ls_src = str(
                    item.get("status_source")
                    or item.get("legal_status_source")
                    or item.get("registry_source")
                    or ""
                ).strip()
                if not ls_src:
                    errors.append({
                        "type": "unverified_legal_status",
                        "key": loc,
                        "message": f"Definitive legal_status '{ls_raw}' asserted without official status_source.",
                    })
                elif _is_secondary_aggregator(ls_src):
                    errors.append({
                        "type": "secondary_aggregator_legal_status",
                        "key": loc,
                        "message": f"Definitive legal_status '{ls_raw}' relies on secondary aggregator '{ls_src}' instead of an official registry.",
                    })
                if parsed and parsed["valid"]:
                    if ls_raw == "granted" and parsed["stage"] == "pre_grant":
                        errors.append({
                            "type": "kind_code_status_mismatch",
                            "key": loc,
                            "message": f"Pre-grant publication '{parsed['canonical']}' (kind {parsed['kind']}) cannot be labeled legal_status='granted'.",
                        })
                    if ls_raw == "pending" and parsed["stage"] == "granted":
                        warnings.append({
                            "type": "kind_code_status_mismatch",
                            "key": loc,
                            "message": f"Granted patent '{parsed['canonical']}' (kind {parsed['kind']}) is labeled legal_status='pending'.",
                        })

    # 3. Excluded records hygiene
    excluded = result.get("excluded_records")
    if isinstance(excluded, list):
        for idx, ex in enumerate(excluded):
            if not isinstance(ex, dict):
                continue
            loc = f"excluded_records[{_item_label(ex, idx)}]"
            if not (ex.get("exclusion_reason") or ex.get("reason")):
                warnings.append({
                    "type": "missing_exclusion_reason",
                    "key": loc,
                    "message": "Excluded record lacks an explicit exclusion_reason.",
                })
            for id_k in ("record_id", "id", "publication_number", "patent_number", "doi"):
                v = ex.get(id_k)
                if isinstance(v, str) and v.strip():
                    norm = canonicalize_patent_number(v)["canonical"] if id_k in ("publication_number", "patent_number") else v.strip().upper()
                    if norm in seen_prior_art_ids or v.strip().upper() in seen_prior_art_ids:
                        errors.append({
                            "type": "excluded_record_leakage",
                            "key": loc,
                            "message": f"Excluded record '{v}' also appears in active prior art list.",
                        })
                        break

    # 4. Family overclaim check
    families = result.get("families")
    if isinstance(families, list):
        for idx, fam in enumerate(families):
            if not isinstance(fam, dict):
                continue
            basis = str(fam.get("family_basis") or "").lower()
            if basis == "observed_links_only" and (fam.get("exhaustive") is True or fam.get("equal_claim_scope") is True):
                errors.append({
                    "type": "family_overclaim",
                    "key": f"families[{fam.get('family_id', idx)}]",
                    "message": "Family with basis 'observed_links_only' cannot claim exhaustive=true or equal_claim_scope=true.",
                })

    # 5. Claim-element coverage & novelty vs inventive-step
    _audit_claim_coverage(result, prior_art_lists, errors, warnings)

    # 5b. Query-design, provenance metadata, grant-date and review-checklist warnings
    _audit_query_strategy(result, warnings)
    _audit_coverage_consistency(result, warnings)
    _audit_source_metadata(result, warnings)
    _audit_grant_date_null(result, prior_art_lists, warnings)
    _audit_human_review_checklist(result, warnings)

    # 6. FTO overclaim check when legal status is unknown or sources are unavailable
    if legal_status_unknown_count > 0 or unavailable_sources:
        text_blobs: List[str] = []
        for k in ("summary", "conclusion", "fto_conclusion", "freedom_to_operate", "recommendation"):
            v = result.get(k)
            if isinstance(v, str):
                text_blobs.append(v)
        combined = " ".join(text_blobs)
        for pat in FTO_OVERCLAIM_PATTERNS:
            if pat.search(combined):
                errors.append({
                    "type": "unverified_fto_claim",
                    "key": "conclusion",
                    "message": (
                        "Result asserts freedom-to-operate / infringement clearance despite "
                        f"unverified legal status ({legal_status_unknown_count}) or unavailable sources ({len(unavailable_sources)})."
                    ),
                })
                break

    # 7. Honest status check
    status = str(result.get("status") or "").strip().lower()
    uncertainties = result.get("uncertainties")
    unc_count = len(uncertainties) if isinstance(uncertainties, list) else (1 if uncertainties else 0)
    if status == "completed" and (unavailable_sources or legal_status_unknown_count > 0):
        errors.append({
            "type": "dishonest_completed_status",
            "key": "status",
            "message": (
                f"status='completed' conflicts with unavailable sources ({len(unavailable_sources)}) "
                f"or unknown legal status ({legal_status_unknown_count}); use status='partial'."
            ),
        })
    if status == "partial" and unc_count == 0:
        warnings.append({
            "type": "empty_uncertainties_on_partial",
            "key": "uncertainties",
            "message": "status='partial' should document at least one limitation in 'uncertainties'.",
        })

    query_strategy = result.get("query_strategy")
    facet_subqueries = query_strategy.get("facet_subqueries") if isinstance(query_strategy, dict) else None
    subquery_count = len(facet_subqueries) if isinstance(facet_subqueries, list) else 0
    checklist = result.get("human_review_checklist")
    checklist_count = len(checklist) if isinstance(checklist, list) else 0

    report = {
        "ok": len(errors) == 0,
        "strict_mode": strict,
        "summary": {
            "case_id": result.get("case_id"),
            "status": status or None,
            "patent_count": patent_count,
            "target_priority_date": str(target_pdate) if target_pdate else None,
            "unavailable_source_count": len(unavailable_sources),
            "unknown_legal_status_count": legal_status_unknown_count,
            "uncertainty_count": unc_count,
            "facet_subquery_count": subquery_count,
            "human_review_checklist_count": checklist_count,
            "error_count": len(errors),
            "warning_count": len(warnings),
        },
        "errors": errors,
        "warnings": warnings,
    }
    exit_code = 1 if (strict and len(errors) > 0) else 0
    return report, exit_code


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="patent_audit.py",
        description="Lean, contract-friendly patent normalization and audit CLI (Python 3.9+ stdlib).",
    )
    sub = parser.add_subparsers(dest="subcommand", required=True)

    p_norm = sub.add_parser("normalize", help="Canonicalize patent numbers/DOIs, deduplicate, and group families.")
    p_norm.add_argument("--records", required=True, help="Path to JSON records file.")
    p_norm.add_argument("--out", help="Optional path to write JSON report.")

    p_aud = sub.add_parser("audit", help="Audit result.json for real patent-domain errors (non-blocking by default).")
    p_aud.add_argument("--result", required=True, help="Path to result.json.")
    p_aud.add_argument("--target-priority-date", help="Optional ISO date (YYYY-MM-DD) for strict prior-art cutoff.")
    p_aud.add_argument("--corpus-ids", help="Optional JSON/text allowlist of valid corpus patent numbers.")
    p_aud.add_argument("--out", help="Optional path to write JSON audit report.")
    p_aud.add_argument("--strict", action="store_true", help="Exit 1 if any errors are detected (default: non-blocking exit 0).")

    return parser


def main(argv: Optional[Sequence[str]] = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)
    try:
        if args.subcommand == "normalize":
            report, code = cmd_normalize(args.records)
        elif args.subcommand == "audit":
            report, code = cmd_audit(
                args.result,
                target_priority_date_override=args.target_priority_date,
                corpus_ids_path=args.corpus_ids,
                strict=args.strict,
            )
        else:
            parser.error(f"Unknown subcommand: {args.subcommand}")
            return 2
    except Exception as exc:
        err_payload = {"ok": False, "error": f"{type(exc).__name__}: {exc}"}
        print(json.dumps(err_payload, indent=2, ensure_ascii=False), file=sys.stderr)
        return 2

    payload = json.dumps(report, indent=2, ensure_ascii=False)
    if getattr(args, "out", None):
        out_path = Path(args.out)
        out_path.parent.mkdir(parents=True, exist_ok=True)
        out_path.write_text(payload + "\n", encoding="utf-8")
    print(payload)
    return code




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
