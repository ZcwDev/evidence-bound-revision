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
    "row",
    "field",
    "xpath",
    "json_path",
)
EXACT_LOCATOR_KEYS = ("line", "lines", "xpath", "json_path", "paragraph", "row")
PLACEHOLDER_LOCATORS = {"", "unknown", "n/a", "na", "none", "null", "-", "—", "tbd"}
UNREADABLE_STATUSES = {"missing", "unreadable", "unavailable", "corrupted", "error", "not_found"}
COMPLETE_STATUSES = {"complete", "success", "ok"}
NON_COMPLETE_STATUSES = {"partial", "insufficient_evidence", "failed", "refused"}
ALLOWED_STATUSES = COMPLETE_STATUSES | NON_COMPLETE_STATUSES

MISSING_SEMANTIC_STATUSES = {
    "not_detected",
    "not_reported",
    "not_applicable",
    "below_loq",
    "below_lod",
    "unreadable_or_missing_source",
    "pending_clarification",
}
COLLAPSED_MISSING_TOKENS = {"declared_missing", "declared_missing_value", "missing"}

NUMERIC_RE = re.compile(
    r"(?<![A-Za-z0-9_])([+-]?(?:\d{1,3}(?:,\d{3})+|\d+)(?:\.\d+)?|\d+,\d+)(%?)(?![A-Za-z0-9_])"
)
LINE_RANGE_RE = re.compile(
    r"(?:\bL(\d+)(?:\s*[-–]\s*L?(\d+))?\b|\blines?\s*(\d+)(?:\s*[-–]\s*(\d+))?\b)",
    re.IGNORECASE,
)
EXACT_ELEMENT_RE = re.compile(
    r"(\bL\d+|\blines?\s*\d+|\bpara(?:graph)?\.?\s*\d+|\btable\s*\w+.*\brow\s*\w+|\brow\s*\d+|\bfig(?:ure)?\.?\s*\d+|\bcell\s*\w+|//|\$\.)",
    re.IGNORECASE,
)
WINDOWS_ABS_RE = re.compile(r"^[A-Za-z]:[\\/]")

CONTEXT_STOPWORDS = {
    "with", "from", "that", "this", "were", "have", "been", "into", "over",
    "only", "also", "than", "then", "when", "where", "both", "each", "more",
    "most", "some", "such", "very", "just", "after", "before", "under",
    "between", "during", "group", "data", "value", "values", "total", "mean",
    "median", "rate", "score", "study", "table", "figure", "result", "results",
    "cohort", "sample", "analysis", "report", "reported",
}


def _normalize_ws(text: str) -> str:
    return re.sub(r"\s+", " ", text).strip()


def _parse_decimal(token: str) -> Decimal | None:
    s = str(token).strip()
    if not s:
        return None
    if s.endswith("%"):
        s = s[:-1].strip()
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


def _read_source_views(path: Path) -> tuple[str, str, list[str]]:
    """Return (normalized_raw_text, normalized_structured_text, raw_lines) for a source file."""
    raw = path.read_text(encoding="utf-8", errors="replace")
    raw_lines = raw.splitlines()
    norm_raw = _normalize_ws(raw)
    suffix = path.suffix.lower()

    if suffix in {".xml", ".xhtml", ".html", ".svg"}:
        try:
            root = ET.fromstring(raw)
            extracted = _normalize_ws(" ".join(t for t in root.itertext() if t))
            return norm_raw, extracted, raw_lines
        except ET.ParseError:
            stripped = _normalize_ws(re.sub(r"<[^>]+>", " ", raw))
            return norm_raw, stripped, raw_lines

    if suffix == ".json":
        try:
            data = json.loads(raw)
            parts: list[str] = []
            _collect_json_strings(data, parts)
            return norm_raw, _normalize_ws(" ".join(parts)), raw_lines
        except json.JSONDecodeError:
            return norm_raw, norm_raw, raw_lines

    if suffix == ".jsonl":
        parts = []
        for line in raw_lines:
            line_s = line.strip()
            if not line_s:
                continue
            try:
                _collect_json_strings(json.loads(line_s), parts)
            except json.JSONDecodeError:
                parts.append(line_s)
        return norm_raw, _normalize_ws(" ".join(parts)), raw_lines

    return norm_raw, norm_raw, raw_lines


def _classify_source_path(ref: str) -> str:
    """Return 'portable_relative', 'bare_basename', or 'non_portable'."""
    s = ref.strip()
    if not s:
        return "non_portable"
    if s.startswith("/") or s.startswith("\\") or WINDOWS_ABS_RE.match(s):
        return "non_portable"
    normalized = s.replace("\\", "/")
    parts = [p for p in normalized.split("/") if p]
    if ".." in parts:
        return "non_portable"
    if "/" not in normalized:
        return "bare_basename"
    return "portable_relative"


def _resolve_source_file(ref: str, sources_dir: Path) -> Path | None:
    if not ref or not isinstance(ref, str):
        return None
    norm_ref = ref.strip().replace("\\", "/")
    root_resolved = sources_dir.resolve()

    # 1) Direct relative path under sources_dir
    if not norm_ref.startswith("/") and not WINDOWS_ABS_RE.match(norm_ref):
        candidate = (sources_dir / norm_ref).resolve()
        try:
            candidate.relative_to(root_resolved)
            if candidate.is_file():
                return candidate
        except ValueError:
            pass

        # 2) Relative path prefixed with sources_dir.name (e.g. "sources/foo.txt" when --sources-dir ends in "sources")
        prefix = f"{sources_dir.name}/"
        if norm_ref.startswith(prefix):
            stripped = norm_ref[len(prefix):]
            candidate2 = (sources_dir / stripped).resolve()
            try:
                candidate2.relative_to(root_resolved)
                if candidate2.is_file():
                    return candidate2
            except ValueError:
                pass

    # 3) Absolute path (for diagnostic resolution only; path portability is checked separately)
    direct = Path(ref)
    if direct.is_absolute() and direct.is_file():
        return direct

    # 4) Unique basename fallback inside sources_dir (for diagnostic resolution; bare_basename is flagged separately)
    basename = Path(norm_ref).name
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
        if isinstance(val, list) and len(val) > 0:
            return True
        if isinstance(val, str) and val.strip().casefold() not in PLACEHOLDER_LOCATORS:
            return True
        if isinstance(val, dict) and any(
            str(v).strip().casefold() not in PLACEHOLDER_LOCATORS for v in val.values() if v is not None
        ):
            return True
    return False


def _parse_line_range(item: dict) -> tuple[int, int] | None:
    """Extract 1-based inclusive (start_line, end_line) if specified on item."""
    for key in ("lines", "line"):
        val = item.get(key)
        if isinstance(val, int) and not isinstance(val, bool):
            return (val, val)
        if isinstance(val, list) and len(val) >= 1:
            nums = [x for x in val if isinstance(x, int) and not isinstance(x, bool)]
            if len(nums) == 1:
                return (nums[0], nums[0])
            if len(nums) >= 2:
                return (nums[0], nums[-1])
        if isinstance(val, str):
            m = LINE_RANGE_RE.search(val)
            if m:
                s = int(m.group(1) or m.group(3))
                e = int(m.group(2) or m.group(4) or s)
                return (s, e)
            if val.strip().isdigit():
                n = int(val.strip())
                return (n, n)

    for key in ("location", "locator"):
        val = item.get(key)
        if isinstance(val, str):
            m = LINE_RANGE_RE.search(val)
            if m:
                s = int(m.group(1) or m.group(3))
                e = int(m.group(2) or m.group(4) or s)
                return (s, e)
        elif isinstance(val, dict):
            sub = _parse_line_range(val)
            if sub is not None:
                return sub
    return None


def _has_exact_locator(item: dict) -> bool:
    if _parse_line_range(item) is not None:
        return True
    for key in EXACT_LOCATOR_KEYS:
        val = item.get(key)
        if val is None:
            continue
        if isinstance(val, int) and not isinstance(val, bool):
            return True
        if isinstance(val, str) and val.strip().casefold() not in PLACEHOLDER_LOCATORS:
            return True
    if item.get("table") is not None and item.get("row") is not None:
        return True
    for key in ("location", "locator"):
        val = item.get(key)
        if isinstance(val, str) and EXACT_ELEMENT_RE.search(val):
            return True
        if isinstance(val, dict) and _has_exact_locator(val):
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


def _has_verbatim_value(item: dict, change_ids_with_raw: set[str], item_id: str) -> bool:
    for key in ("raw_value", "verbatim_value", "original_value", "value_raw"):
        val = item.get(key)
        if isinstance(val, str) and val.strip():
            return True
    if item_id in change_ids_with_raw:
        return True
    return False


def _build_grounded_conversions(data: dict) -> tuple[dict[Decimal, list[tuple[Decimal, str | None]]], set[str]]:
    """Map converted Decimal values to (raw_decimal, source_ref) and collect change IDs with raw values."""
    mapping: dict[Decimal, list[tuple[Decimal, str | None]]] = defaultdict(list)
    change_ids_with_raw: set[str] = set()
    changes = data.get("changes")
    if not isinstance(changes, list):
        return mapping, change_ids_with_raw
    for ch in changes:
        if not isinstance(ch, dict):
            continue
        raw_obj = ch.get("raw") if isinstance(ch.get("raw"), dict) else {}
        res_obj = ch.get("result") if isinstance(ch.get("result"), dict) else {}
        ch_id = ch.get("id") or raw_obj.get("id") or res_obj.get("id")
        if ch_id is not None and raw_obj.get("value") is not None and str(raw_obj.get("value")).strip():
            change_ids_with_raw.add(str(ch_id))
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
    return mapping, change_ids_with_raw


def _extract_claim_numbers(item: dict) -> list[tuple[str, Decimal]]:
    found: list[tuple[str, Decimal]] = []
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
    for key in ("claim", "statement", "finding"):
        text = item.get(key)
        if isinstance(text, str) and text.strip():
            for match in NUMERIC_RE.finditer(text):
                raw_num = match.group(1) + match.group(2)
                val = _parse_decimal(raw_num)
                if val is not None:
                    found.append((raw_num, val.normalize() if val != 0 else Decimal("0")))
    seen: set[tuple[str, Decimal]] = set()
    unique: list[tuple[str, Decimal]] = []
    for pair in found:
        if pair not in seen:
            seen.add(pair)
            unique.append(pair)
    return unique


def _extract_context_phrases(context: str) -> list[str]:
    parts = re.split(r"[,;|/()]+", context)
    phrases: list[str] = []
    for p in parts:
        cleaned = _normalize_ws(p)
        if len(cleaned) >= 4:
            phrases.append(cleaned)
    return phrases


def _significant_tokens(phrase: str) -> list[str]:
    tokens = re.findall(r"[A-Za-z][A-Za-z0-9_-]{3,}", phrase.casefold())
    return [t for t in tokens if t not in CONTEXT_STOPWORDS]


def _check_context_bleed(
    item: dict,
    resolved: Path,
    raw_lines: list[str],
    line_range: tuple[int, int] | None,
    all_source_texts: dict[Path, str],
) -> list[dict]:
    """Detect context qualifiers absent from the cited line range/source that appear elsewhere."""
    context = item.get("context") or item.get("condition") or item.get("cohort")
    if not isinstance(context, str) or not context.strip():
        return []

    quote = _get_quote(item) or ""
    if line_range is not None:
        s_ln, e_ln = line_range
        local_lines = raw_lines[s_ln - 1 : e_ln]
        outside_lines = raw_lines[: s_ln - 1] + raw_lines[e_ln:]
        local_text = _normalize_ws(" ".join(local_lines) + " " + quote).casefold()
        outside_same_file = _normalize_ws(" ".join(outside_lines)).casefold()
    else:
        local_text = _normalize_ws(quote).casefold() if quote else _normalize_ws(" ".join(raw_lines)).casefold()
        outside_same_file = _normalize_ws(" ".join(raw_lines)).casefold() if quote else ""

    bleed_hits: list[dict] = []
    for phrase in _extract_context_phrases(context):
        phrase_low = phrase.casefold()
        if phrase_low in local_text:
            continue
        sig_tokens = _significant_tokens(phrase)
        if not sig_tokens:
            continue
        # If all significant tokens already appear in local_text, no bleed
        missing_tokens = [t for t in sig_tokens if t not in local_text]
        if not missing_tokens:
            continue

        found_elsewhere: list[str] = []
        # Check outside the cited line range in the same file
        if outside_same_file:
            if phrase_low in outside_same_file or (len(sig_tokens) >= 2 and all(t in outside_same_file for t in sig_tokens)):
                found_elsewhere.append(f"other lines of {resolved.name}")
        # Check other source files under sources_dir
        for other_path, other_text in all_source_texts.items():
            if other_path == resolved:
                continue
            if phrase_low in other_text or (len(sig_tokens) >= 2 and all(t in other_text for t in sig_tokens)):
                found_elsewhere.append(other_path.name)

        if found_elsewhere:
            bleed_hits.append({
                "phrase": phrase,
                "missing_tokens": missing_tokens,
                "found_in": sorted(set(found_elsewhere)),
            })
    return bleed_hits


def _is_number_grounded(
    dec_val: Decimal,
    target_nums: set[Decimal],
    item: dict,
    conversions: dict[Decimal, list[tuple[Decimal, str | None]]],
) -> bool:
    if dec_val in target_nums:
        return True
    if (dec_val * Decimal("100")).normalize() in target_nums and (
        str(item.get("unit", "")).casefold() in {"fraction", "ratio", "proportion"}
        or dec_val in conversions
    ):
        return True
    if dec_val in conversions:
        for raw_dec, _src in conversions[dec_val]:
            if raw_dec in target_nums:
                return True
    return False


def cmd_verify_citations(result_path: Path, sources_dir: Path) -> tuple[int, dict]:
    data = json.loads(result_path.read_text(encoding="utf-8"))
    if not isinstance(data, dict):
        raise ValueError("Result JSON must be a top-level object.")
    if not sources_dir.is_dir():
        raise ValueError(f"Sources directory does not exist: {sources_dir}")

    conversions, change_ids_with_raw = _build_grounded_conversions(data)
    source_cache: dict[Path, tuple[str, str, list[str], set[Decimal]]] = {}

    def get_views(p: Path) -> tuple[str, str, list[str], set[Decimal]]:
        if p not in source_cache:
            norm_raw, norm_struct, raw_lines = _read_source_views(p)
            nums = _extract_numbers_from_text(norm_raw) | _extract_numbers_from_text(norm_struct)
            source_cache[p] = (norm_raw, norm_struct, raw_lines, nums)
        return source_cache[p]

    # Preload text of all source files under sources_dir for cross-source context-bleed detection
    all_source_texts: dict[Path, str] = {}
    for p in sources_dir.rglob("*"):
        if p.is_file() and p.suffix.lower() in {".txt", ".md", ".csv", ".tsv", ".json", ".jsonl", ".xml", ".html", ".xhtml"}:
            norm_raw, norm_struct, _lines, _nums = get_views(p.resolve())
            all_source_texts[p.resolve()] = (norm_raw + " " + norm_struct).casefold()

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

    source_id_map: dict[str, str] = {}
    source_entry_map: dict[str, dict] = {}
    has_sources_table = isinstance(data.get("sources"), list) and len(data["sources"]) > 0
    if isinstance(data.get("sources"), list):
        for s in data["sources"]:
            if isinstance(s, dict):
                sid = s.get("id") or s.get("source_id")
                sref = _get_source_ref(s)
                if isinstance(sid, str) and sid.strip():
                    source_entry_map[sid.strip()] = s
                    if sref:
                        source_id_map[sid.strip()] = sref

    findings: list[dict] = []
    summary = {
        "missing_source_file": 0,
        "non_portable_source_path": 0,
        "bare_basename_path": 0,
        "missing_source_id": 0,
        "dangling_source_id": 0,
        "source_id_file_mismatch": 0,
        "fabricated_quote": 0,
        "missing_locator": 0,
        "missing_exact_locator": 0,
        "line_range_out_of_bounds": 0,
        "quote_outside_line_range": 0,
        "number_outside_line_range": 0,
        "ungrounded_numeric_claim": 0,
        "non_native_numeric_value": 0,
        "missing_verbatim_value": 0,
        "context_bleed_warning": 0,
        "declared_unreadable_source": 0,
    }

    for container, idx, item in items_to_check:
        item_id = str(item.get("id") or f"{container}[{idx}]")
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

        is_claim_container = container in {"citations", "claims", "findings", "normalized", "records"}

        # Check source_id linkage to top-level sources[]
        linked_ref: str | None = None
        if is_claim_container and has_sources_table:
            raw_sid = item.get("source_id")
            if not isinstance(raw_sid, str) or not raw_sid.strip():
                summary["missing_source_id"] += 1
                findings.append({
                    "severity": "error",
                    "code": "missing_source_id",
                    "item_id": item_id,
                    "container": container,
                    "detail": "Claim/record must link directly to top-level `sources[].id` via `source_id`.",
                })
            else:
                sid = raw_sid.strip()
                if sid not in source_entry_map:
                    summary["dangling_source_id"] += 1
                    findings.append({
                        "severity": "error",
                        "code": "dangling_source_id",
                        "item_id": item_id,
                        "container": container,
                        "source_id": sid,
                        "detail": f"`source_id` '{sid}' does not match any `sources[].id` entry.",
                    })
                else:
                    linked_ref = source_id_map.get(sid)

        # Resolve source file reference
        direct_ref = _get_source_ref(item)
        if direct_ref and direct_ref in source_id_map:
            ref = source_id_map[direct_ref]
        else:
            ref = direct_ref or linked_ref

        # Check portable relative path on explicit path fields
        if direct_ref and direct_ref not in source_id_map:
            path_kind = _classify_source_path(direct_ref)
            if path_kind == "non_portable":
                summary["non_portable_source_path"] += 1
                findings.append({
                    "severity": "error",
                    "code": "non_portable_source_path",
                    "item_id": item_id,
                    "container": container,
                    "source_ref": direct_ref,
                    "detail": f"Source path '{direct_ref}' must be a portable relative path (no absolute or '..' paths).",
                })
            elif path_kind == "bare_basename":
                summary["bare_basename_path"] += 1
                findings.append({
                    "severity": "error",
                    "code": "bare_basename_path",
                    "item_id": item_id,
                    "container": container,
                    "source_ref": direct_ref,
                    "detail": f"Source path '{direct_ref}' is a bare basename; use a portable relative path such as 'sources/{direct_ref}'.",
                })

        # Locator checks
        require_locator = is_claim_container or _get_quote(item) is not None
        if require_locator:
            if not _has_valid_locator(item):
                summary["missing_locator"] += 1
                findings.append({
                    "severity": "error",
                    "code": "missing_locator",
                    "item_id": item_id,
                    "container": container,
                    "detail": "Citation or claim is missing a concrete page/section/paragraph/table/line locator.",
                })
            elif not _has_exact_locator(item):
                summary["missing_exact_locator"] += 1
                findings.append({
                    "severity": "error",
                    "code": "missing_exact_locator",
                    "item_id": item_id,
                    "container": container,
                    "detail": "Locator is too vague; include an exact line range (e.g. L4-L5) or structured element locator (paragraph/table+row/xpath/json_path).",
                })

        # Native JSON numeric type + verbatim string preservation check
        if container in {"claims", "findings", "normalized", "records"} and "value" in item and item["value"] is not None:
            val = item["value"]
            if isinstance(val, str):
                if _parse_decimal(val) is not None:
                    summary["non_native_numeric_value"] += 1
                    findings.append({
                        "severity": "error",
                        "code": "non_native_numeric_value",
                        "item_id": item_id,
                        "container": container,
                        "value": val,
                        "detail": f"Numeric `value` '{val}' is stored as a string; store a native JSON number and preserve the original string in `raw_value`.",
                    })
            elif isinstance(val, (int, float)) and not isinstance(val, bool):
                if not _has_verbatim_value(item, change_ids_with_raw, item_id):
                    summary["missing_verbatim_value"] += 1
                    findings.append({
                        "severity": "error",
                        "code": "missing_verbatim_value",
                        "item_id": item_id,
                        "container": container,
                        "value": val,
                        "detail": "Native numeric `value` must preserve the original verbatim string in `raw_value` (or `changes[].raw.value`).",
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

        # Verify source_id and direct_ref resolve to the same file if both given
        if linked_ref and direct_ref and direct_ref not in source_id_map:
            linked_resolved = _resolve_source_file(linked_ref, sources_dir)
            if linked_resolved is not None and linked_resolved != resolved:
                summary["source_id_file_mismatch"] += 1
                findings.append({
                    "severity": "error",
                    "code": "source_id_file_mismatch",
                    "item_id": item_id,
                    "container": container,
                    "source_id": item.get("source_id"),
                    "source_ref": direct_ref,
                    "detail": f"`source_id` resolves to '{linked_resolved.name}' but item path resolves to '{resolved.name}'.",
                })

        norm_raw, norm_struct, raw_lines, source_nums = get_views(resolved)

        # Line-range slice validation
        line_range = _parse_line_range(item)
        valid_line_range: tuple[int, int] | None = None
        norm_slice: str | None = None
        slice_nums: set[Decimal] | None = None
        if line_range is not None:
            s_ln, e_ln = line_range
            if s_ln < 1 or e_ln < s_ln or e_ln > len(raw_lines):
                summary["line_range_out_of_bounds"] += 1
                findings.append({
                    "severity": "error",
                    "code": "line_range_out_of_bounds",
                    "item_id": item_id,
                    "container": container,
                    "source_file": resolved.name,
                    "line_range": f"L{s_ln}-L{e_ln}",
                    "total_lines": len(raw_lines),
                    "detail": f"Line range L{s_ln}-L{e_ln} is out of bounds for '{resolved.name}' ({len(raw_lines)} lines).",
                })
            else:
                valid_line_range = (s_ln, e_ln)
                slice_raw = "\n".join(raw_lines[s_ln - 1 : e_ln])
                norm_slice = _normalize_ws(slice_raw)
                slice_nums = _extract_numbers_from_text(norm_slice)

        # Quote verification (whole file + exact line range)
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
                    "source_file": resolved.name,
                    "quote": quote[:160],
                    "detail": "Verbatim quote snippet was not found in the cited source text/XML/JSON.",
                })
            elif norm_slice is not None and norm_quote not in norm_slice:
                summary["quote_outside_line_range"] += 1
                findings.append({
                    "severity": "error",
                    "code": "quote_outside_line_range",
                    "item_id": item_id,
                    "container": container,
                    "source_file": resolved.name,
                    "line_range": f"L{valid_line_range[0]}-L{valid_line_range[1]}",
                    "quote": quote[:160],
                    "detail": f"Quote exists in '{resolved.name}' but NOT inside cited line range L{valid_line_range[0]}-L{valid_line_range[1]}.",
                })

        # Numeric grounding check (whole file + exact line range)
        claim_nums = _extract_claim_numbers(item)
        for raw_token, dec_val in claim_nums:
            if not _is_number_grounded(dec_val, source_nums, item, conversions):
                summary["ungrounded_numeric_claim"] += 1
                findings.append({
                    "severity": "error",
                    "code": "ungrounded_numeric_claim",
                    "item_id": item_id,
                    "container": container,
                    "source_file": resolved.name,
                    "number": raw_token,
                    "detail": f"Numeric claim '{raw_token}' is not grounded in '{resolved.name}' or a verified change record.",
                })
            elif slice_nums is not None and not _is_number_grounded(dec_val, slice_nums, item, conversions):
                summary["number_outside_line_range"] += 1
                findings.append({
                    "severity": "error",
                    "code": "number_outside_line_range",
                    "item_id": item_id,
                    "container": container,
                    "source_file": resolved.name,
                    "line_range": f"L{valid_line_range[0]}-L{valid_line_range[1]}",
                    "number": raw_token,
                    "detail": f"Numeric claim '{raw_token}' appears in '{resolved.name}' but NOT inside cited line range L{valid_line_range[0]}-L{valid_line_range[1]}.",
                })

        # Cross-source / cross-section context-bleed warning
        if is_claim_container:
            bleed_hits = _check_context_bleed(item, resolved, raw_lines, valid_line_range, all_source_texts)
            for hit in bleed_hits:
                summary["context_bleed_warning"] += 1
                findings.append({
                    "severity": "warning",
                    "code": "context_bleed_warning",
                    "item_id": item_id,
                    "container": container,
                    "source_file": resolved.name,
                    "phrase": hit["phrase"],
                    "found_in": hit["found_in"],
                    "detail": (
                        f"Context qualifier '{hit['phrase']}' does not appear in the cited evidence window of "
                        f"'{resolved.name}', but appears in {', '.join(hit['found_in'])} (possible context bleed)."
                    ),
                })

    error_count = sum(1 for f in findings if f["severity"] == "error")
    warning_count = sum(1 for f in findings if f["severity"] == "warning")
    report = {
        "command": "verify-citations",
        "passed": error_count == 0,
        "checked_items": len(items_to_check),
        "error_count": error_count,
        "warning_count": warning_count,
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


def _claim_group_key(item: dict) -> tuple[str, str, str, str, str]:
    subject = _normalize_ws(str(item.get("subject") or item.get("entity") or item.get("target") or "")).casefold()
    measure = _normalize_ws(str(item.get("measure") or item.get("metric") or item.get("field") or item.get("attribute") or "")).casefold()
    context = _normalize_ws(str(item.get("context") or item.get("condition") or "")).casefold()
    denominator = _normalize_ws(str(item.get("denominator") or item.get("population") or item.get("cohort") or "")).casefold()
    unit = _normalize_ws(str(item.get("unit") or "")).casefold()
    return (subject, measure, context, denominator, unit)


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

    claims: list[dict] = []
    for container in ("claims", "normalized", "records", "rows", "extracted_claims"):
        entries = data.get(container)
        if isinstance(entries, list):
            for idx, entry in enumerate(entries):
                if isinstance(entry, dict):
                    copied = dict(entry)
                    copied.setdefault("_id", str(entry.get("id") or f"{container}[{idx}]"))
                    claims.append(copied)

    tables = data.get("tables")
    if isinstance(tables, list):
        for t_idx, table in enumerate(tables):
            if isinstance(table, dict) and isinstance(table.get("rows"), list):
                for r_idx, row in enumerate(table["rows"]):
                    if isinstance(row, dict):
                        copied = dict(row)
                        copied.setdefault("_id", str(row.get("id") or f"tables[{t_idx}].rows[{r_idx}]"))
                        claims.append(copied)

    all_claim_ids = {str(c["_id"]) for c in claims}
    findings: list[dict] = []
    detected_conflicts: list[dict] = []

    # Check silent conflict resolutions & erratum supersession links
    active_claims: list[dict] = []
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

        c_status = str(c.get("status", "")).strip().casefold()
        if c_status == "superseded":
            sup_by = c.get("superseded_by")
            sup_ev = c.get("correction_scope") or c.get("supersession_evidence") or c.get("rationale")
            if not isinstance(sup_by, str) or sup_by.strip() not in all_claim_ids or not sup_ev or not str(sup_ev).strip():
                findings.append({
                    "severity": "error",
                    "code": "unverified_supersession",
                    "item_id": c["_id"],
                    "detail": "Superseded record must link `superseded_by` to an existing claim ID and document `correction_scope` / `supersession_evidence`.",
                })
            continue
        active_claims.append(c)

    grouped: dict[tuple[str, str, str, str, str], dict[str, list[dict]]] = defaultdict(lambda: defaultdict(list))
    for c in active_claims:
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
        sources = sorted({str(_get_source_ref(i) or i.get("source_id") or "") for i in all_items if _get_source_ref(i) or i.get("source_id")})
        ids = [str(i["_id"]) for i in all_items]
        values = list(val_map.keys())
        conflict_obj = {
            "key": {
                "subject": key[0],
                "measure": key[1],
                "context": key[2],
                "denominator": key[3],
                "unit": key[4],
            },
            "ids": ids,
            "sources": sources,
            "values": values,
            "cross_source": len(sources) > 1,
        }
        sig = (key, tuple(sorted(values)))
        seen_signatures.add(sig)
        detected_conflicts.append(conflict_obj)

    for idx, ec in enumerate(explicit_conflicts):
        if not isinstance(ec, dict):
            continue
        ident = ec.get("identity") if isinstance(ec.get("identity"), dict) else {}
        key = (
            _normalize_ws(str(ident.get("subject") or "")).casefold(),
            _normalize_ws(str(ident.get("measure") or "")).casefold(),
            _normalize_ws(str(ident.get("context") or "")).casefold(),
            _normalize_ws(str(ident.get("denominator") or ident.get("population") or "")).casefold(),
            _normalize_ws(str(ident.get("unit") or "")).casefold(),
        )
        values = [_canonical_value(v) for v in ec.get("values", [])] if isinstance(ec.get("values"), list) else []
        sig = (key, tuple(sorted(values)))
        if sig in seen_signatures:
            continue
        detected_conflicts.append({
            "key": {
                "subject": key[0],
                "measure": key[1],
                "context": key[2],
                "denominator": key[3],
                "unit": key[4],
            },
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


def _audit_missing_semantics(data: dict, findings: list[dict]) -> None:
    """Enforce granular missing_status semantics, no numeric imputation, and limit provenance."""
    for container in ("issues", "claims", "normalized", "records", "uncertainties"):
        entries = data.get(container)
        if not isinstance(entries, list):
            continue
        for idx, item in enumerate(entries):
            if not isinstance(item, dict):
                continue
            item_id = str(item.get("id") or f"{container}[{idx}]")
            reason = str(item.get("reason") or item.get("type") or "").strip().casefold()
            raw_mstatus = item.get("missing_status")
            mstatus = str(raw_mstatus).strip().casefold() if isinstance(raw_mstatus, str) else ""
            item_status = str(item.get("status") or "").strip().casefold()

            is_missing_item = (
                reason in COLLAPSED_MISSING_TOKENS
                or item_status in COLLAPSED_MISSING_TOKENS
                or bool(mstatus)
            )
            if not is_missing_item:
                continue

            if mstatus not in MISSING_SEMANTIC_STATUSES:
                findings.append({
                    "severity": "error",
                    "code": "collapsed_missing_semantics",
                    "item_id": item_id,
                    "container": container,
                    "missing_status": raw_mstatus,
                    "detail": (
                        "Missing-value record must specify granular `missing_status` in "
                        f"{sorted(MISSING_SEMANTIC_STATUSES)} rather than collapsing into a generic 'declared_missing' bucket."
                    ),
                })

            # Missing items must never impute a numeric value (value must be null or omitted)
            if "value" in item and item["value"] is not None and not isinstance(item["value"], bool):
                if isinstance(item["value"], (int, float)) or _parse_decimal(str(item["value"])) is not None:
                    findings.append({
                        "severity": "error",
                        "code": "imputed_missing_value",
                        "item_id": item_id,
                        "container": container,
                        "value": item["value"],
                        "detail": "Missing-value item must keep `value` as null; do not impute 0 or a threshold into `value`.",
                    })

            # below_loq / below_lod with numeric limit must carry provenance
            if mstatus in {"below_loq", "below_lod"}:
                has_limit = any(item.get(k) is not None for k in ("limit_value", "loq", "lod"))
                has_prov = any(
                    isinstance(item.get(k), str) and item[k].strip()
                    for k in ("limit_source", "declaration", "location", "footnote")
                )
                if has_limit and not has_prov:
                    findings.append({
                        "severity": "error",
                        "code": "ungrounded_limit_threshold",
                        "item_id": item_id,
                        "container": container,
                        "detail": "LOD/LOQ threshold must include provenance (`limit_source`, `declaration`, `footnote`, or `location`).",
                    })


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

    # Strict missing-semantic checks
    _audit_missing_semantics(data, findings)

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

    p_cit = sub.add_parser("verify-citations", help="Verify cited files, portable paths, source_id linkage, line-range quotes, native numbers, and context bleed.")
    p_cit.add_argument("--result", type=Path, required=True, help="Path to result JSON.")
    p_cit.add_argument("--sources-dir", type=Path, required=True, help="Directory containing source text/XML/JSON files.")

    p_conf = sub.add_parser("check-conflicts", help="Detect contradictions across claims/tables, verify supersession, and ensure surfacing in uncertainties.")
    p_conf.add_argument("--claims", type=Path, required=True, help="Path to claims or result JSON.")

    p_res = sub.add_parser("verify-result", help="Validate case_id, status, sources, uncertainties, granular missing semantics, and honest status.")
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
