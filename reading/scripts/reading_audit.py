#!/usr/bin/env python3
"""Deterministic reading and evidence verification CLI (pure Python 3 stdlib).

Subcommands:
  verify-citations --result <json> --sources-dir <dir>
  check-conflicts  --claims <json>
  verify-result    --result <json>
"""
from __future__ import annotations

import argparse
from collections import defaultdict
from decimal import Decimal, InvalidOperation
import json
from pathlib import Path
import re
import sys
import xml.etree.ElementTree as ET


LOCATOR_KEYS = (
    "location",
    "locator",
    "page",
    "pages",
    "section",
    "paragraph",
    "table",
    "figure",
    "line",
    "lines",
    "field",
    "xpath",
    "json_path",
)
PLACEHOLDER_LOCATORS = {"", "unknown", "n/a", "na", "none", "null", "-", "—", "tbd"}
UNREADABLE_STATUSES = {"missing", "unreadable", "unavailable", "corrupted", "error", "not_found"}
COMPLETE_STATUSES = {"complete", "success", "ok"}
NON_COMPLETE_STATUSES = {"partial", "insufficient_evidence", "failed", "refused"}
ALLOWED_STATUSES = COMPLETE_STATUSES | NON_COMPLETE_STATUSES

NUMERIC_RE = re.compile(r"(?<![A-Za-z0-9_])([+-]?(?:\d{1,3}(?:,\d{3})+|\d+)(?:\.\d+)?|\d+,\d+)(%?)(?![A-Za-z0-9_])")


def _normalize_ws(text: str) -> str:
    return re.sub(r"\s+", " ", text).strip()


def _parse_decimal(token: str) -> Decimal | None:
    s = str(token).strip()
    if not s:
        return None
    if s.endswith("%"):
        s = s[:-1].strip()
    # Handle comma-decimal like "66,7" when there is a single comma and not a 3-digit grouping
    if "," in s and "." not in s:
        parts = s.split(",")
        if len(parts) == 2 and len(parts[1]) != 3:
            s = s.replace(",", ".")
        else:
            s = s.replace(",", "")
    elif "," in s and "." in s:
        s = s.replace(",", "")
    try:
        return Decimal(s)
    except InvalidOperation:
        return None


def _extract_numbers_from_text(text: str) -> set[Decimal]:
    nums: set[Decimal] = set()
    for match in NUMERIC_RE.finditer(text):
        raw_num, pct = match.group(1), match.group(2)
        val = _parse_decimal(raw_num)
        if val is None:
            continue
        nums.add(val.normalize() if val != 0 else Decimal("0"))
        if pct == "%":
            scaled = val * Decimal("0.01")
            nums.add(scaled.normalize() if scaled != 0 else Decimal("0"))
    return nums


def _collect_json_strings(obj, out: list[str]) -> None:
    if isinstance(obj, str):
        out.append(obj)
    elif isinstance(obj, (int, float)) and not isinstance(obj, bool):
        out.append(str(obj))
    elif isinstance(obj, list):
        for item in obj:
            _collect_json_strings(item, out)
    elif isinstance(obj, dict):
        for k, v in obj.items():
            out.append(str(k))
            _collect_json_strings(v, out)


def _read_source_views(path: Path) -> tuple[str, str]:
    """Return (normalized_raw_text, normalized_structured_text) for a source file."""
    raw = path.read_text(encoding="utf-8", errors="replace")
    norm_raw = _normalize_ws(raw)
    suffix = path.suffix.lower()

    if suffix in {".xml", ".xhtml", ".html", ".svg"}:
        try:
            root = ET.fromstring(raw)
            extracted = _normalize_ws(" ".join(t for t in root.itertext() if t))
            return norm_raw, extracted
        except ET.ParseError:
            stripped = _normalize_ws(re.sub(r"<[^>]+>", " ", raw))
            return norm_raw, stripped

    if suffix == ".json":
        try:
            data = json.loads(raw)
            parts: list[str] = []
            _collect_json_strings(data, parts)
            return norm_raw, _normalize_ws(" ".join(parts))
        except json.JSONDecodeError:
            return norm_raw, norm_raw

    if suffix == ".jsonl":
        parts = []
        for line in raw.splitlines():
            line = line.strip()
            if not line:
                continue
            try:
                _collect_json_strings(json.loads(line), parts)
            except json.JSONDecodeError:
                parts.append(line)
        return norm_raw, _normalize_ws(" ".join(parts))

    return norm_raw, norm_raw


def _resolve_source_file(ref: str, sources_dir: Path) -> Path | None:
    if not ref or not isinstance(ref, str):
        return None
    candidate = (sources_dir / ref).resolve()
    try:
        candidate.relative_to(sources_dir.resolve())
        if candidate.is_file():
            return candidate
    except ValueError:
        pass

    direct = Path(ref)
    if direct.is_absolute() and direct.is_file():
        return direct

    # Unique basename fallback inside sources_dir
    basename = Path(ref).name
    matches = [p for p in sources_dir.rglob(basename) if p.is_file()]
    if len(matches) == 1:
        return matches[0]
    return None


def _has_valid_locator(item: dict) -> bool:
    for key in LOCATOR_KEYS:
        val = item.get(key)
        if val is None:
            continue
        if isinstance(val, int):
            return True
        if isinstance(val, str) and val.strip().casefold() not in PLACEHOLDER_LOCATORS:
            return True
        if isinstance(val, dict) and any(str(v).strip().casefold() not in PLACEHOLDER_LOCATORS for v in val.values() if v is not None):
            return True
    return False


def _get_source_ref(item: dict) -> str | None:
    for key in ("source_file", "file", "path", "filename", "source"):
        val = item.get(key)
        if isinstance(val, str) and val.strip():
            return val.strip()
    return None


def _get_quote(item: dict) -> str | None:
    for key in ("quote", "verbatim_quote", "snippet", "excerpt"):
        val = item.get(key)
        if isinstance(val, str) and val.strip():
            return val.strip()
    return None


def _is_declared_unreadable(item: dict) -> bool:
    status = str(item.get("status", "")).strip().casefold()
    if status in UNREADABLE_STATUSES:
        return True
    if item.get("readable") is False or item.get("exists") is False:
        return True
    return False


def _build_grounded_conversions(data: dict) -> dict[Decimal, list[tuple[Decimal, str | None]]]:
    """Map converted Decimal values to their (raw_decimal, source_ref) from `changes`."""
    mapping: dict[Decimal, list[tuple[Decimal, str | None]]] = defaultdict(list)
    changes = data.get("changes")
    if not isinstance(changes, list):
        return mapping
    for ch in changes:
        if not isinstance(ch, dict):
            continue
        raw_obj = ch.get("raw") if isinstance(ch.get("raw"), dict) else {}
        res_obj = ch.get("result") if isinstance(ch.get("result"), dict) else {}
        raw_val = _parse_decimal(str(raw_obj.get("value", "")))
        res_val = _parse_decimal(str(res_obj.get("value", "")))
        factor = _parse_decimal(str(ch.get("factor", "")))
        if raw_val is None or res_val is None:
            continue
        if factor is not None and (raw_val * factor) != res_val:
            continue
        src_ref = _get_source_ref(raw_obj) or _get_source_ref(res_obj)
        key = res_val.normalize() if res_val != 0 else Decimal("0")
        raw_norm = raw_val.normalize() if raw_val != 0 else Decimal("0")
        mapping[key].append((raw_norm, src_ref))
    return mapping


def _extract_claim_numbers(item: dict) -> list[tuple[str, Decimal]]:
    found: list[tuple[str, Decimal]] = []
    # Explicit value / values / numbers fields
    for key in ("value", "converted_value", "numeric_value"):
        if key in item and item[key] is not None and not isinstance(item[key], bool):
            val = _parse_decimal(str(item[key]))
            if val is not None:
                found.append((str(item[key]), val.normalize() if val != 0 else Decimal("0")))
    for key in ("values", "numbers"):
        arr = item.get(key)
        if isinstance(arr, list):
            for elem in arr:
                if elem is None or isinstance(elem, bool):
                    continue
                val = _parse_decimal(str(elem))
                if val is not None:
                    found.append((str(elem), val.normalize() if val != 0 else Decimal("0")))
    # Textual claim fields (only if explicit numeric fields not already covering it, or check both)
    for key in ("claim", "statement", "finding"):
        text = item.get(key)
        if isinstance(text, str) and text.strip():
            for match in NUMERIC_RE.finditer(text):
                raw_num = match.group(1) + match.group(2)
                val = _parse_decimal(raw_num)
                if val is not None:
                    found.append((raw_num, val.normalize() if val != 0 else Decimal("0")))
    # Deduplicate preserving order
    seen: set[tuple[str, Decimal]] = set()
    unique: list[tuple[str, Decimal]] = []
    for pair in found:
        if pair not in seen:
            seen.add(pair)
            unique.append(pair)
    return unique


def cmd_verify_citations(result_path: Path, sources_dir: Path) -> tuple[int, dict]:
    data = json.loads(result_path.read_text(encoding="utf-8"))
    if not isinstance(data, dict):
        raise ValueError("Result JSON must be a top-level object.")
    if not sources_dir.is_dir():
        raise ValueError(f"Sources directory does not exist: {sources_dir}")

    conversions = _build_grounded_conversions(data)
    source_cache: dict[Path, tuple[str, str, set[Decimal]]] = {}

    def get_views(p: Path) -> tuple[str, str, set[Decimal]]:
        if p not in source_cache:
            norm_raw, norm_struct = _read_source_views(p)
            nums = _extract_numbers_from_text(norm_raw) | _extract_numbers_from_text(norm_struct)
            source_cache[p] = (norm_raw, norm_struct, nums)
        return source_cache[p]

    # Collect items to audit from standard containers
    items_to_check: list[tuple[str, int, dict]] = []
    for container in ("sources", "citations", "claims", "findings", "normalized", "records"):
        entries = data.get(container)
        if not isinstance(entries, list):
            continue
        for idx, entry in enumerate(entries):
            if isinstance(entry, dict):
                items_to_check.append((container, idx, entry))
            elif isinstance(entry, str) and container == "sources":
                items_to_check.append((container, idx, {"source": entry}))

    # Also build a map of source_id -> source_file from top-level `sources`
    source_id_map: dict[str, str] = {}
    if isinstance(data.get("sources"), list):
        for s in data["sources"]:
            if isinstance(s, dict):
                sid = s.get("id") or s.get("source_id")
                sref = _get_source_ref(s)
                if isinstance(sid, str) and sref:
                    source_id_map[sid] = sref

    findings: list[dict] = []
    summary = {
        "missing_source_file": 0,
        "fabricated_quote": 0,
        "missing_locator": 0,
        "ungrounded_numeric_claim": 0,
        "declared_unreadable_source": 0,
    }

    for container, idx, item in items_to_check:
        item_id = item.get("id") or f"{container}[{idx}]"
        if _is_declared_unreadable(item):
            summary["declared_unreadable_source"] += 1
            findings.append({
                "severity": "info",
                "code": "declared_unreadable_source",
                "item_id": item_id,
                "container": container,
                "detail": "Source is explicitly marked missing/unreadable; verify-result will enforce non-complete status.",
            })
            continue

        # Resolve source file reference
        ref = _get_source_ref(item)
        if ref and ref in source_id_map:
            ref = source_id_map[ref]
        elif not ref and isinstance(item.get("source_id"), str) and item["source_id"] in source_id_map:
            ref = source_id_map[item["source_id"]]

        # Locator check (required on citations/claims/findings/normalized/records, and on sources if they carry quotes or claims)
        require_locator = container in {"citations", "claims", "findings", "normalized", "records"} or _get_quote(item) is not None
        if require_locator and not _has_valid_locator(item):
            summary["missing_locator"] += 1
            findings.append({
                "severity": "error",
                "code": "missing_locator",
                "item_id": item_id,
                "container": container,
                "detail": "Citation or claim is missing a concrete page/section/paragraph/table/line locator.",
            })

        if not ref:
            summary["missing_source_file"] += 1
            findings.append({
                "severity": "error",
                "code": "missing_source_file",
                "item_id": item_id,
                "container": container,
                "detail": "Item has no source file reference.",
            })
            continue

        resolved = _resolve_source_file(ref, sources_dir)
        if resolved is None:
            summary["missing_source_file"] += 1
            findings.append({
                "severity": "error",
                "code": "missing_source_file",
                "item_id": item_id,
                "container": container,
                "source_ref": ref,
                "detail": f"Cited source file '{ref}' was not found under '{sources_dir}'.",
            })
            continue

        norm_raw, norm_struct, source_nums = get_views(resolved)

        # Quote verification
        quote = _get_quote(item)
        if quote is not None:
            norm_quote = _normalize_ws(quote)
            if norm_quote not in norm_raw and norm_quote not in norm_struct:
                summary["fabricated_quote"] += 1
                findings.append({
                    "severity": "error",
                    "code": "fabricated_quote",
                    "item_id": item_id,
                    "container": container,
                    "source_file": str(resolved.name),
                    "quote": quote[:160],
                    "detail": "Verbatim quote snippet was not found in the cited source text/XML/JSON.",
                })

        # Numeric grounding check
        claim_nums = _extract_claim_numbers(item)
        for raw_token, dec_val in claim_nums:
            if dec_val in source_nums:
                continue
            # Also allow percentage-to-fraction or fraction-to-percentage if exact
            if (dec_val * Decimal("100")).normalize() in source_nums and (
                str(item.get("unit", "")).casefold() in {"fraction", "ratio", "proportion"}
                or dec_val in conversions
            ):
                continue
            # Check explicit change records
            grounded_via_change = False
            if dec_val in conversions:
                for raw_dec, _src in conversions[dec_val]:
                    if raw_dec in source_nums:
                        grounded_via_change = True
                        break
            if grounded_via_change:
                continue

            summary["ungrounded_numeric_claim"] += 1
            findings.append({
                "severity": "error",
                "code": "ungrounded_numeric_claim",
                "item_id": item_id,
                "container": container,
                "source_file": str(resolved.name),
                "number": raw_token,
                "detail": f"Numeric claim '{raw_token}' is not grounded in '{resolved.name}' or a verified change record.",
            })

    error_count = (
        summary["missing_source_file"]
        + summary["fabricated_quote"]
        + summary["missing_locator"]
        + summary["ungrounded_numeric_claim"]
    )
    report = {
        "command": "verify-citations",
        "passed": error_count == 0,
        "checked_items": len(items_to_check),
        "summary": summary,
        "findings": findings,
    }
    return (0 if report["passed"] else 1), report


def _canonical_value(val) -> str:
    if val is None:
        return ""
    dec = _parse_decimal(str(val))
    if dec is not None:
        return format(dec.normalize() if dec != 0 else Decimal("0"), "f")
    return _normalize_ws(str(val)).casefold()


def _claim_group_key(item: dict) -> tuple[str, str, str, str]:
    subject = _normalize_ws(str(item.get("subject") or item.get("entity") or item.get("target") or "")).casefold()
    measure = _normalize_ws(str(item.get("measure") or item.get("metric") or item.get("field") or item.get("attribute") or "")).casefold()
    context = _normalize_ws(str(item.get("context") or item.get("condition") or "")).casefold()
    unit = _normalize_ws(str(item.get("unit") or "")).casefold()
    return (subject, measure, context, unit)


def _uncertainty_mentions_conflict(uncertainties: list, conflict: dict) -> bool:
    c_ids = {str(x).casefold() for x in conflict.get("ids", []) if x}
    key = conflict.get("key", {})
    measure = str(key.get("measure", "")).casefold()
    subject = str(key.get("subject", "")).casefold()
    values = [str(v).casefold() for v in conflict.get("values", []) if v]

    for entry in uncertainties:
        if isinstance(entry, str):
            text = entry.casefold()
            has_conflict_word = any(w in text for w in ("conflict", "contradict", "discrepanc", "mismatch", "冲突", "矛盾", "不一致"))
            if not has_conflict_word:
                continue
            if any(cid in text for cid in c_ids):
                return True
            if (measure and measure in text) or (subject and subject in text):
                if not values or any(v in text for v in values):
                    return True
        elif isinstance(entry, dict):
            blob = json.dumps(entry, ensure_ascii=False).casefold()
            kind = str(entry.get("type") or entry.get("kind") or entry.get("reason") or "").casefold()
            has_conflict_word = any(w in kind or w in blob for w in ("conflict", "contradict", "discrepanc", "mismatch", "冲突", "矛盾", "不一致"))
            if not has_conflict_word:
                continue
            entry_ids = set()
            for field in ("id", "conflict_id", "ids", "claim_ids", "row_ids"):
                val = entry.get(field)
                if isinstance(val, str):
                    entry_ids.add(val.casefold())
                elif isinstance(val, list):
                    entry_ids.update(str(v).casefold() for v in val)
            if c_ids and (c_ids & entry_ids):
                return True
            if any(cid in blob for cid in c_ids):
                return True
            if (measure and measure in blob) or (subject and subject in blob):
                return True
    return False


def cmd_check_conflicts(claims_path: Path) -> tuple[int, dict]:
    raw = json.loads(claims_path.read_text(encoding="utf-8"))
    if isinstance(raw, list):
        data = {"claims": raw, "uncertainties": [], "conflicts": []}
    elif isinstance(raw, dict):
        data = raw
    else:
        raise ValueError("Claims JSON must be an object or array.")

    uncertainties = data.get("uncertainties") if isinstance(data.get("uncertainties"), list) else []
    explicit_conflicts = data.get("conflicts") if isinstance(data.get("conflicts"), list) else []

    # Gather claims from supported list containers
    claims: list[dict] = []
    for container in ("claims", "normalized", "records", "rows", "extracted_claims"):
        entries = data.get(container)
        if isinstance(entries, list):
            for idx, entry in enumerate(entries):
                if isinstance(entry, dict):
                    copied = dict(entry)
                    copied.setdefault("_id", entry.get("id") or f"{container}[{idx}]")
                    claims.append(copied)

    # Also inspect table rows if `tables` is present
    tables = data.get("tables")
    if isinstance(tables, list):
        for t_idx, table in enumerate(tables):
            if isinstance(table, dict) and isinstance(table.get("rows"), list):
                for r_idx, row in enumerate(table["rows"]):
                    if isinstance(row, dict):
                        copied = dict(row)
                        copied.setdefault("_id", row.get("id") or f"tables[{t_idx}].rows[{r_idx}]")
                        claims.append(copied)

    findings: list[dict] = []
    detected_conflicts: list[dict] = []

    # Check for silently resolved claims lacking evidence/rationale
    for c in claims:
        if c.get("resolved_conflict") is True or c.get("conflict_resolved") is True or c.get("resolution"):
            rationale = c.get("resolution_evidence") or c.get("adjudication_evidence") or c.get("rationale")
            if not rationale or not str(rationale).strip():
                findings.append({
                    "severity": "error",
                    "code": "silent_conflict_resolution",
                    "item_id": c["_id"],
                    "detail": "Claim marks a conflict as resolved without explicit adjudication evidence/rationale.",
                })

    # Group claims to find contradictions across sources/tables/rows
    grouped: dict[tuple[str, str, str, str], dict[str, list[dict]]] = defaultdict(lambda: defaultdict(list))
    for c in claims:
        key = _claim_group_key(c)
        if not key[0] and not key[1]:
            continue
        val = c.get("value")
        if val is None:
            val = c.get("claim_value")
        if val is None or str(val).strip() == "":
            continue
        canon_val = _canonical_value(val)
        grouped[key][canon_val].append(c)

    seen_signatures: set[tuple] = set()
    for key, val_map in grouped.items():
        if len(val_map) <= 1:
            continue
        all_items = [item for items in val_map.values() for item in items]
        sources = sorted({str(_get_source_ref(i) or "") for i in all_items if _get_source_ref(i)})
        ids = [str(i["_id"]) for i in all_items]
        values = list(val_map.keys())
        conflict_obj = {
            "key": {"subject": key[0], "measure": key[1], "context": key[2], "unit": key[3]},
            "ids": ids,
            "sources": sources,
            "values": values,
            "cross_source": len(sources) > 1,
        }
        sig = (key, tuple(sorted(values)))
        seen_signatures.add(sig)
        detected_conflicts.append(conflict_obj)

    # Include any pre-declared conflicts not already captured
    for idx, ec in enumerate(explicit_conflicts):
        if not isinstance(ec, dict):
            continue
        ident = ec.get("identity") if isinstance(ec.get("identity"), dict) else {}
        key = (
            _normalize_ws(str(ident.get("subject") or "")).casefold(),
            _normalize_ws(str(ident.get("measure") or "")).casefold(),
            _normalize_ws(str(ident.get("context") or "")).casefold(),
            _normalize_ws(str(ident.get("unit") or "")).casefold(),
        )
        values = [_canonical_value(v) for v in ec.get("values", [])] if isinstance(ec.get("values"), list) else []
        sig = (key, tuple(sorted(values)))
        if sig in seen_signatures:
            continue
        detected_conflicts.append({
            "key": {"subject": key[0], "measure": key[1], "context": key[2], "unit": key[3]},
            "ids": [str(x) for x in ec.get("ids", [f"conflicts[{idx}]"])],
            "sources": [str(ident["source"])] if ident.get("source") else [],
            "values": values,
            "cross_source": False,
        })

    unsurfaced: list[dict] = []
    surfaced_count = 0
    for conflict in detected_conflicts:
        if _uncertainty_mentions_conflict(uncertainties, conflict):
            surfaced_count += 1
        else:
            unsurfaced.append(conflict)
            findings.append({
                "severity": "error",
                "code": "unsurfaced_conflict",
                "conflict": conflict,
                "detail": "Detected contradiction across claims/tables is not explicitly surfaced in `uncertainties`.",
            })

    error_count = sum(1 for f in findings if f["severity"] == "error")
    report = {
        "command": "check-conflicts",
        "passed": error_count == 0,
        "claims_checked": len(claims),
        "detected_conflicts": detected_conflicts,
        "surfaced_in_uncertainties": surfaced_count,
        "unsurfaced_conflicts": unsurfaced,
        "findings": findings,
    }
    return (0 if report["passed"] else 1), report


def cmd_verify_result(result_path: Path) -> tuple[int, dict]:
    data = json.loads(result_path.read_text(encoding="utf-8"))
    if not isinstance(data, dict):
        raise ValueError("Result JSON must be a top-level object.")

    findings: list[dict] = []

    case_id = data.get("case_id")
    if not isinstance(case_id, str) or not case_id.strip():
        findings.append({
            "severity": "error",
            "code": "invalid_case_id",
            "detail": "`case_id` must be a non-empty string.",
        })

    status_raw = data.get("status")
    status = status_raw.strip().casefold() if isinstance(status_raw, str) else ""
    if status not in ALLOWED_STATUSES:
        findings.append({
            "severity": "error",
            "code": "invalid_status",
            "detail": f"`status` must be one of {sorted(ALLOWED_STATUSES)}; got {status_raw!r}.",
        })

    sources = data.get("sources")
    if not isinstance(sources, list):
        findings.append({
            "severity": "error",
            "code": "invalid_sources",
            "detail": "`sources` must be present and must be a list.",
        })
        sources = []

    uncertainties = data.get("uncertainties")
    if not isinstance(uncertainties, list):
        findings.append({
            "severity": "error",
            "code": "invalid_uncertainties",
            "detail": "`uncertainties` must be present and must be a list.",
        })
        uncertainties = []

    # Detect conditions that require non-complete status
    reasons_for_non_complete: list[str] = []

    if len(sources) == 0:
        reasons_for_non_complete.append("empty_sources")

    for idx, src in enumerate(sources):
        if isinstance(src, dict) and _is_declared_unreadable(src):
            reasons_for_non_complete.append(f"unreadable_source:{src.get('file') or src.get('source') or idx}")

    for field in ("missing_materials", "unreadable_files", "issues", "conflicts"):
        val = data.get(field)
        if isinstance(val, list) and len(val) > 0:
            reasons_for_non_complete.append(f"non_empty_{field}({len(val)})")

    for idx, u in enumerate(uncertainties):
        if isinstance(u, dict):
            u_type = str(u.get("type") or u.get("reason") or u.get("kind") or "").casefold()
            u_sev = str(u.get("severity") or "").casefold()
            if u_sev in {"blocking", "high", "error"} or any(
                kw in u_type for kw in ("missing", "unreadable", "conflict", "insufficient", "unmapped", "unsupported")
            ):
                reasons_for_non_complete.append(f"uncertainty[{idx}]:{u_type or u_sev}")
        elif isinstance(u, str):
            low = u.casefold()
            if any(kw in low for kw in ("missing", "unreadable", "not found", "cannot read", "conflict", "insufficient", "缺失", "无法读取", "冲突")):
                reasons_for_non_complete.append(f"uncertainty[{idx}]")

    requires_non_complete = len(reasons_for_non_complete) > 0
    if requires_non_complete and status in COMPLETE_STATUSES:
        findings.append({
            "severity": "error",
            "code": "dishonest_complete_status",
            "reasons": reasons_for_non_complete,
            "detail": f"Result claims status='{status_raw}' despite missing/unreadable material or unresolved issues/conflicts; must be 'partial' or 'insufficient_evidence'.",
        })

    if status in NON_COMPLETE_STATUSES and len(uncertainties) == 0:
        findings.append({
            "severity": "error",
            "code": "missing_uncertainty_disclosure",
            "detail": f"Non-complete status '{status_raw}' must explain limitations in `uncertainties`.",
        })

    # Optional normalize.py row-conservation invariant check
    if "input_count" in data and isinstance(data["input_count"], int):
        norm_n = len(data.get("normalized", [])) if isinstance(data.get("normalized"), list) else 0
        dup_n = len(data.get("duplicates", [])) if isinstance(data.get("duplicates"), list) else 0
        iss_n = len(data.get("issues", [])) if isinstance(data.get("issues"), list) else 0
        if data["input_count"] != norm_n + dup_n + iss_n:
            findings.append({
                "severity": "error",
                "code": "row_conservation_mismatch",
                "detail": f"input_count ({data['input_count']}) != normalized ({norm_n}) + duplicates ({dup_n}) + issues ({iss_n}).",
            })

    error_count = sum(1 for f in findings if f["severity"] == "error")
    report = {
        "command": "verify-result",
        "passed": error_count == 0,
        "case_id": case_id,
        "status": status_raw,
        "requires_non_complete_status": requires_non_complete,
        "reasons_for_non_complete": reasons_for_non_complete,
        "findings": findings,
    }
    return (0 if report["passed"] else 1), report


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Deterministic reading and evidence verification CLI.")
    sub = parser.add_subparsers(dest="command", required=True)

    p_cit = sub.add_parser("verify-citations", help="Verify cited files, verbatim quotes, locators, and numeric grounding.")
    p_cit.add_argument("--result", type=Path, required=True, help="Path to result JSON.")
    p_cit.add_argument("--sources-dir", type=Path, required=True, help="Directory containing source text/XML/JSON files.")

    p_conf = sub.add_parser("check-conflicts", help="Detect contradictions across claims/tables and ensure surfacing in uncertainties.")
    p_conf.add_argument("--claims", type=Path, required=True, help="Path to claims or result JSON.")

    p_res = sub.add_parser("verify-result", help="Validate case_id, status, sources, uncertainties, and honest partial/insufficient_evidence enforcement.")
    p_res.add_argument("--result", type=Path, required=True, help="Path to result JSON.")

    args = parser.parse_args(argv)
    try:
        if args.command == "verify-citations":
            code, report = cmd_verify_citations(args.result, args.sources_dir)
        elif args.command == "check-conflicts":
            code, report = cmd_check_conflicts(args.claims)
        elif args.command == "verify-result":
            code, report = cmd_verify_result(args.result)
        else:
            parser.error(f"Unknown command: {args.command}")
            return 2
    except (OSError, ValueError, json.JSONDecodeError) as exc:
        err = {"command": args.command, "passed": False, "error": str(exc)}
        print(json.dumps(err, ensure_ascii=False, indent=2))
        return 2

    print(json.dumps(report, ensure_ascii=False, indent=2))
    return code


if __name__ == "__main__":
    sys.exit(main())
