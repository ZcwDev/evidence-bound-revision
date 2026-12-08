#!/usr/bin/env python3
"""Deterministic, contract-friendly reading & evidence audit CLI (Python 3.9+ stdlib).

Subcommands:
  verify-citations  Verify cited source files, locators, verbatim quotes, numeric grounding,
                    unit/scale drift (e.g. % vs fraction), causal over-extrapolation, and
                    cross-source context bleed.
  check-conflicts   Detect cross-source/cross-table contradictions (separating distinct
                    denominators/contexts), silent conflict resolution, erratum supersession,
                    and missing baseline comparisons.
  verify-result     Validate case_id, status, sources, uncertainties, row conservation,
                    no numeric imputation on missing values, and honest status gating.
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


SOURCE_PATH_KEYS = ("file", "source_file", "source", "path", "document", "source_path")
QUOTE_KEYS = ("quote", "verbatim_quote", "evidence_quote", "snippet", "excerpt")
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
PLACEHOLDER_LOCATORS = {"", "unknown", "n/a", "na", "none", "null", "-", "—", "tbd"}
UNREADABLE_STATUSES = {"missing", "unreadable", "unavailable", "corrupted", "error", "not_found"}
COMPLETE_STATUSES = {"complete", "success", "ok"}
NON_COMPLETE_STATUSES = {"partial", "insufficient_evidence", "failed", "refused"}
ALLOWED_STATUSES = COMPLETE_STATUSES | NON_COMPLETE_STATUSES

MISSING_REASON_TOKENS = {
    "declared_missing",
    "declared_missing_value",
    "missing",
    "missing_value",
    "not_detected",
    "not_reported",
    "not_applicable",
    "below_loq",
    "below_lod",
    "unreadable_or_missing_source",
    "pending_clarification",
}

NUMERIC_RE = re.compile(
    r"(?<![A-Za-z0-9_])([+-]?(?:\d{1,3}(?:,\d{3})+|\d+)(?:\.\d+)?|\d+,\d+)(%?)(?![A-Za-z0-9_])"
)
LINE_RANGE_RE = re.compile(
    r"(?:\bL(\d+)(?:\s*[-–]\s*L?(\d+))?\b|\blines?\s*(\d+)(?:\s*[-–]\s*(\d+))?\b)",
    re.IGNORECASE,
)

# Scientific unit family tokens for detecting direct unit-mismatch drift
UNIT_FAMILIES: dict[str, set[str]] = {
    "mass": {"kg", "g", "mg", "ug", "μg", "ng", "pg"},
    "time": {"h", "hr", "hrs", "hour", "hours", "min", "mins", "s", "sec", "ms", "us", "μs"},
    "length": {"km", "m", "cm", "mm", "um", "μm", "nm"},
    "conc": {"mg/dl", "mmol/l", "umol/l", "μmol/l", "ug/ml", "μg/ml", "ng/ml", "mg/l", "g/l", "m", "mm", "um", "μm", "nm"},
    "temp": {"c", "°c", "k", "f", "°f"},
}

CAUSAL_CLAIM_RE = re.compile(
    r"\b(?:causes?|caused\s+by|proves?\s+that|proves?\s+causal|demonstrates?\s+causal|"
    r"establishes?\s+causality|directly\s+causes?|leads?\s+to\s+higher|results?\s+in\s+higher)\b|"
    r"(?:证明了?因果|直接导致|因果导致)",
    re.IGNORECASE,
)
OBSERVATIONAL_EVIDENCE_RE = re.compile(
    r"\b(?:associated\s+with|association\s+between|correlat(?:ed|ion)|observational|"
    r"retrospective|cross-sectional|non-causal|cannot\s+establish\s+causality|"
    r"no\s+causal\s+inference)\b|(?:相关性|显著相关|观察性研究|回顾性|横断面|不能证明因果)",
    re.IGNORECASE,
)
CAUSAL_DESIGN_RE = re.compile(
    r"\b(?:randomized|randomised|rct|double-blind|placebo-controlled|mendelian\s+randomization|"
    r"interventional\s+trial|causal\s+effect\s+estimated\s+via)\b|(?:随机对照|干预试验|孟德尔随机化)",
    re.IGNORECASE,
)

COMPARATIVE_CLAIM_RE = re.compile(
    r"\b(?:outperforms?|outperformed|beats?|improves?\s+(?:over|upon)|improvement\s+over|"
    r"superior\s+to|significantly\s+(?:higher|lower|better)\s+than|exceeds?)\b|"
    r"(?:优于|显著高于|显著低于|相比.*提升|超越基线)",
    re.IGNORECASE,
)
BASELINE_SIGNAL_RE = re.compile(
    r"\b(?:vs\.?|versus|compared\s+(?:to|with)|baseline|control\s+group|reference\s+method|"
    r"from\s+[+-]?\d+(?:\.\d+)?%?\s+to\s+[+-]?\d+(?:\.\d+)?%?|\+\d+(?:\.\d+)?\s*(?:%|pp|points?)|"
    r"over\s+[A-Za-z0-9_-]+\s*\([^)]*\d)\b|(?:基线|对照组|相比|对比|从\s*\d)",
    re.IGNORECASE,
)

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
    s = token.strip()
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
    else:
        s = s.replace(",", "")
    try:
        d = Decimal(s)
        return d.normalize() if d != 0 else Decimal("0")
    except InvalidOperation:
        return None


def _extract_numbers_from_text(text: str) -> set[Decimal]:
    nums: set[Decimal] = set()
    for match in NUMERIC_RE.finditer(text):
        raw_num, pct = match.group(1), match.group(2)
        d = _parse_decimal(raw_num)
        if d is not None:
            nums.add(d)
            if pct == "%":
                nums.add((d / Decimal("100")).normalize() if d != 0 else Decimal("0"))
    return nums


def _extract_percent_numbers(text: str) -> set[Decimal]:
    """Return raw percentage numbers explicitly written with '%' in source text (e.g. 66.7 for '66.7%')."""
    pcts: set[Decimal] = set()
    for match in NUMERIC_RE.finditer(text):
        raw_num, pct = match.group(1), match.group(2)
        if pct == "%":
            d = _parse_decimal(raw_num)
            if d is not None:
                pcts.add(d)
    return pcts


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

    if suffix in {".xml", ".xhtml", ".html"}:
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


def _resolve_source_file(ref: str, sources_dir: Path) -> Path | None:
    if not ref or not isinstance(ref, str):
        return None
    cleaned = ref.strip()
    if not cleaned:
        return None

    direct = sources_dir / cleaned
    if direct.is_file():
        return direct.resolve()

    p = Path(cleaned)
    if p.is_absolute() and p.is_file():
        return p.resolve()

    if len(p.parts) >= 2 and p.parts[0] == sources_dir.name:
        stripped = sources_dir / Path(*p.parts[1:])
        if stripped.is_file():
            return stripped.resolve()

    if len(p.parts) >= 2 and p.parts[0] == "sources":
        stripped = sources_dir / Path(*p.parts[1:])
        if stripped.is_file():
            return stripped.resolve()

    basename = p.name
    if basename:
        matches = [m for m in sources_dir.rglob(basename) if m.is_file()]
        if len(matches) == 1:
            return matches[0].resolve()
    return None


def _has_valid_locator(item: dict) -> bool:
    for key in LOCATOR_KEYS:
        val = item.get(key)
        if val is None:
            continue
        if isinstance(val, (int, float)) and not isinstance(val, bool):
            return True
        if isinstance(val, str) and val.strip().casefold() not in PLACEHOLDER_LOCATORS:
            return True
        if isinstance(val, list) and any(str(x).strip().casefold() not in PLACEHOLDER_LOCATORS for x in val):
            return True
        if isinstance(val, dict) and any(str(v).strip().casefold() not in PLACEHOLDER_LOCATORS for v in val.values()):
            return True
    return False


def _parse_line_range(item: dict) -> tuple[int, int] | None:
    """Extract (start_line, end_line) 1-indexed inclusive if explicitly present."""
    for key in ("lines", "line"):
        val = item.get(key)
        if isinstance(val, int) and not isinstance(val, bool):
            return (val, val)
        if isinstance(val, list) and len(val) == 2 and all(isinstance(x, int) for x in val):
            return (val[0], val[1])
        if isinstance(val, str):
            m = LINE_RANGE_RE.search(val)
            if m:
                s = int(m.group(1) or m.group(3))
                e = int(m.group(2) or m.group(4) or s)
                return (s, e)
            m2 = re.fullmatch(r"\s*(\d+)\s*(?:[-–]\s*(\d+))?\s*", val)
            if m2:
                s = int(m2.group(1))
                e = int(m2.group(2) or s)
                return (s, e)
    loc = item.get("location") or item.get("locator")
    if isinstance(loc, str):
        m = LINE_RANGE_RE.search(loc)
        if m:
            s = int(m.group(1) or m.group(3))
            e = int(m.group(2) or m.group(4) or s)
            return (s, e)
    return None


def _get_source_ref(item: dict) -> str | None:
    for key in SOURCE_PATH_KEYS:
        val = item.get(key)
        if isinstance(val, str) and val.strip():
            return val.strip()
    return None


def _get_quote(item: dict) -> str | None:
    for key in QUOTE_KEYS:
        val = item.get(key)
        if isinstance(val, str) and val.strip():
            return val.strip()
    return None


def _is_declared_unreadable(item: dict) -> bool:
    for key in ("status", "read_status", "availability"):
        val = item.get(key)
        if isinstance(val, str) and val.strip().casefold() in UNREADABLE_STATUSES:
            return True
    return bool(item.get("unreadable") is True or item.get("missing") is True)


def _build_grounded_conversions(data: dict) -> tuple[dict[Decimal, list[tuple[Decimal, str | None]]], set[str]]:
    """Map converted Decimal values -> list of (raw_Decimal, raw_unit) from `changes`, plus converted item IDs."""
    conversions: dict[Decimal, list[tuple[Decimal, str | None]]] = defaultdict(list)
    converted_ids: set[str] = set()
    changes = data.get("changes")
    if not isinstance(changes, list):
        return conversions, converted_ids
    for ch in changes:
        if not isinstance(ch, dict):
            continue
        cid = ch.get("id")
        raw = ch.get("raw") if isinstance(ch.get("raw"), dict) else {}
        res = ch.get("result") if isinstance(ch.get("result"), dict) else {}
        raw_val = raw.get("value", ch.get("raw_value"))
        res_val = res.get("value", ch.get("result_value", ch.get("value")))
        if raw_val is None or res_val is None:
            continue
        d_raw = _parse_decimal(str(raw_val))
        d_res = _parse_decimal(str(res_val))
        if d_raw is not None and d_res is not None:
            raw_unit = str(raw.get("unit") or "").strip().casefold() or None
            conversions[d_res].append((d_raw, raw_unit))
            if isinstance(cid, str) and cid.strip():
                converted_ids.add(cid.strip())
    return conversions, converted_ids


def _extract_claim_numbers(item: dict) -> list[tuple[str, Decimal]]:
    found: list[tuple[str, Decimal]] = []
    for key in ("value", "raw_value", "numeric_value", "claim_value"):
        val = item.get(key)
        if val is None or isinstance(val, bool):
            continue
        if isinstance(val, (int, float)):
            d = _parse_decimal(str(val))
            if d is not None:
                found.append((str(val), d))
        elif isinstance(val, str):
            d = _parse_decimal(val)
            if d is not None:
                found.append((val.strip(), d))

    if isinstance(item.get("numbers"), list):
        for n in item["numbers"]:
            d = _parse_decimal(str(n))
            if d is not None:
                found.append((str(n), d))

    seen: set[tuple[str, Decimal]] = set()
    unique: list[tuple[str, Decimal]] = []
    for pair in found:
        if pair not in seen:
            seen.add(pair)
            unique.append(pair)
    return unique


def _is_number_grounded(
    dec_val: Decimal,
    target_nums: set[Decimal],
    item: dict,
    conversions: dict[Decimal, list[tuple[Decimal, str | None]]],
) -> bool:
    if dec_val in target_nums:
        return True
    unit_cf = str(item.get("unit", "")).strip().casefold()
    if (dec_val * Decimal("100")).normalize() in target_nums and (
        unit_cf in {"fraction", "ratio", "proportion"} or dec_val in conversions
    ):
        return True
    if dec_val in conversions:
        for raw_dec, _raw_unit in conversions[dec_val]:
            if raw_dec in target_nums:
                return True
    return False


def _detect_unit_scale_drift(
    item: dict,
    item_id: str,
    source_text: str,
    source_pcts: set[Decimal],
    converted_ids: set[str],
    conversions: dict[Decimal, list[tuple[Decimal, str | None]]],
) -> str | None:
    """Detect % vs fraction 100x drift or direct unit-family mismatch without a conversion record."""
    if item_id in converted_ids:
        return None
    val = item.get("value")
    unit = str(item.get("unit") or "").strip()
    if val is None or isinstance(val, bool) or not unit:
        return None
    dec_val = _parse_decimal(str(val))
    if dec_val is None or dec_val == 0:
        return None
    if dec_val in conversions:
        return None

    unit_cf = unit.casefold()
    # Case 1: Claim claims '%' / 'percent', value is in (0, 1], and 100x appears as '%' in source
    if unit_cf in {"%", "percent", "percentage"} and Decimal("0") < abs(dec_val) <= Decimal("1"):
        scaled = (dec_val * Decimal("100")).normalize()
        if scaled in source_pcts and dec_val not in source_pcts:
            return (
                f"Unit/scale drift: claim reports '{dec_val} {unit}' while source reports '{scaled}%' "
                "(likely 100x fraction-vs-percent mix-up)."
            )

    # Case 2: Claim claims 'fraction'/'ratio'/'proportion', value > 1, and that number appears as '%' in source
    if unit_cf in {"fraction", "ratio", "proportion"} and abs(dec_val) > Decimal("1"):
        if dec_val in source_pcts:
            return (
                f"Unit/scale drift: claim reports '{dec_val}' with unit '{unit}' while source reports '{dec_val}%' "
                "(missing 0.01 percentage-to-fraction scaling)."
            )

    # Case 3: Direct unit-family mismatch next to the exact number in quote/source (e.g. '5.2 mg/dL' vs '5.2 mmol/L')
    family_units: set[str] | None = None
    for fam in UNIT_FAMILIES.values():
        if unit_cf in fam:
            family_units = fam
            break
    if family_units is not None:
        num_str = format(dec_val, "f")
        num_esc = re.escape(num_str)
        # Look for exact number followed by a DIFFERENT unit in the same physical family
        other_units = sorted(family_units - {unit_cf}, key=len, reverse=True)
        alt_pat = "|".join(re.escape(u) for u in other_units)
        same_pat = re.escape(unit_cf)
        window = _get_quote(item) or source_text
        has_same = re.search(rf"(?<![0-9.]){num_esc}\s*{same_pat}(?![A-Za-z/])", window, re.IGNORECASE)
        m_other = re.search(rf"(?<![0-9.]){num_esc}\s*({alt_pat})(?![A-Za-z/])", window, re.IGNORECASE)
        if m_other and not has_same:
            return (
                f"Unit drift: claim attaches unit '{unit}' to '{num_str}', but cited text reports "
                f"'{num_str} {m_other.group(1)}' with no conversion record in `changes`."
            )
    return None


def _check_causal_extrapolation(item: dict, source_text: str) -> str | None:
    """Warn if claim asserts strong causality while cited quote/source is observational/correlational."""
    claim_texts = [
        str(item.get(k))
        for k in ("claim", "finding", "conclusion", "summary", "statement", "text", "interpretation")
        if isinstance(item.get(k), str) and item.get(k).strip()
    ]
    if not claim_texts:
        return None
    combined_claim = " ".join(claim_texts)
    if not CAUSAL_CLAIM_RE.search(combined_claim):
        return None
    evidence_window = _get_quote(item) or source_text
    if CAUSAL_DESIGN_RE.search(evidence_window):
        return None
    if OBSERVATIONAL_EVIDENCE_RE.search(evidence_window):
        return (
            "Claim uses strong causal phrasing while the cited evidence describes observational/correlational "
            "findings; soften to associative wording or cite causal design evidence."
        )
    return None


def _extract_context_phrases(context: str) -> list[str]:
    parts = re.split(r"[;,|()/\n]+", context)
    phrases: list[str] = []
    for part in parts:
        cleaned = _normalize_ws(part)
        if len(cleaned) >= 4:
            phrases.append(cleaned)
    return phrases


def _significant_tokens(phrase: str) -> list[str]:
    tokens = re.findall(r"[A-Za-z]{4,}|[\u4e00-\u9fff]{2,}", phrase.casefold())
    return [t for t in tokens if t not in CONTEXT_STOPWORDS]


def _check_context_bleed(
    item: dict,
    resolved: Path,
    all_source_texts: dict[Path, str],
) -> list[dict]:
    context = item.get("context")
    if not isinstance(context, str) or not context.strip():
        return []
    own_text = all_source_texts.get(resolved, "")
    other_sources = {p: txt for p, txt in all_source_texts.items() if p != resolved}
    if not other_sources:
        return []

    warnings: list[dict] = []
    for phrase in _extract_context_phrases(context):
        sig = _significant_tokens(phrase)
        if len(sig) < 2:
            continue
        p_cf = phrase.casefold()
        if p_cf in own_text or all(tok in own_text for tok in sig):
            continue
        matched_others = [
            p.name
            for p, txt in other_sources.items()
            if p_cf in txt or all(tok in txt for tok in sig)
        ]
        if matched_others:
            warnings.append({"phrase": phrase, "found_in": sorted(matched_others)})
    return warnings


def cmd_verify_citations(result_path: Path, sources_dir: Path) -> tuple[int, dict]:
    data = json.loads(_read_text_any(result_path))
    if not isinstance(data, dict):
        raise ValueError("Result JSON must be a top-level object.")
    if not sources_dir.is_dir():
        raise ValueError(f"Sources directory does not exist: {sources_dir}")

    conversions, converted_ids = _build_grounded_conversions(data)
    source_cache: dict[Path, tuple[str, str, list[str], set[Decimal], set[Decimal]]] = {}

    def get_views(p: Path) -> tuple[str, str, list[str], set[Decimal], set[Decimal]]:
        if p not in source_cache:
            norm_raw, norm_struct, raw_lines = _read_source_views(p)
            nums = _extract_numbers_from_text(norm_raw) | _extract_numbers_from_text(norm_struct)
            pcts = _extract_percent_numbers(norm_raw) | _extract_percent_numbers(norm_struct)
            source_cache[p] = (norm_raw, norm_struct, raw_lines, nums, pcts)
        return source_cache[p]

    all_source_texts: dict[Path, str] = {}
    for p in sources_dir.rglob("*"):
        if p.is_file() and p.suffix.lower() in {".txt", ".md", ".csv", ".tsv", ".json", ".jsonl", ".xml", ".html", ".xhtml"}:
            norm_raw, norm_struct, _lines, _nums, _pcts = get_views(p.resolve())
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
        "dangling_source_id": 0,
        "source_id_file_mismatch": 0,
        "fabricated_quote": 0,
        "missing_locator": 0,
        "line_range_out_of_bounds": 0,
        "ungrounded_numeric_claim": 0,
        "unit_scale_drift": 0,
        "quote_outside_line_range": 0,
        "unsupported_causal_extrapolation": 0,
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

        # If source_id is explicitly provided on a claim, verify it links cleanly to sources[].id
        linked_ref: str | None = None
        raw_sid = item.get("source_id")
        if is_claim_container and isinstance(raw_sid, str) and raw_sid.strip() and source_entry_map:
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

        direct_ref = _get_source_ref(item)
        if direct_ref and direct_ref in source_id_map:
            ref = source_id_map[direct_ref]
        else:
            ref = direct_ref or linked_ref

        # Concrete locator check (accepts any page/section/table/figure/paragraph/line/xpath/json_path)
        require_locator = is_claim_container or _get_quote(item) is not None
        if require_locator and not _has_valid_locator(item):
            summary["missing_locator"] += 1
            findings.append({
                "severity": "error",
                "code": "missing_locator",
                "item_id": item_id,
                "container": container,
                "detail": "Citation or claim is missing a concrete page/section/paragraph/table/figure/line locator.",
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

        if linked_ref and direct_ref and direct_ref not in source_id_map:
            linked_resolved = _resolve_source_file(linked_ref, sources_dir)
            if linked_resolved is not None and linked_resolved != resolved:
                summary["source_id_file_mismatch"] += 1
                findings.append({
                    "severity": "error",
                    "code": "source_id_file_mismatch",
                    "item_id": item_id,
                    "container": container,
                    "source_id": raw_sid,
                    "source_ref": direct_ref,
                    "detail": f"`source_id` resolves to '{linked_resolved.name}' but item path resolves to '{resolved.name}'.",
                })

        norm_raw, norm_struct, raw_lines, source_nums, source_pcts = get_views(resolved)

        # Optional line-range validation (only when caller explicitly specifies Lstart-Lend)
        line_range = _parse_line_range(item)
        norm_slice: str | None = None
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
                norm_slice = _normalize_ws("\n".join(raw_lines[s_ln - 1 : e_ln]))

        # Verbatim quote verification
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
                    "severity": "warning",
                    "code": "quote_outside_line_range",
                    "item_id": item_id,
                    "container": container,
                    "source_file": resolved.name,
                    "detail": f"Quote exists in '{resolved.name}' but outside cited line range L{line_range[0]}-L{line_range[1]}.",
                })

        # Numeric grounding check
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

        # Unit / scale drift check (e.g. % vs fraction 100x drift, or mg/dL vs mmol/L without conversion)
        if is_claim_container:
            drift_msg = _detect_unit_scale_drift(
                item, item_id, norm_raw + " " + norm_struct, source_pcts, converted_ids, conversions
            )
            if drift_msg:
                summary["unit_scale_drift"] += 1
                findings.append({
                    "severity": "error",
                    "code": "unit_scale_drift",
                    "item_id": item_id,
                    "container": container,
                    "source_file": resolved.name,
                    "detail": drift_msg,
                })

            # Advisory warning: unsupported causal extrapolation
            causal_msg = _check_causal_extrapolation(item, norm_raw + " " + norm_struct)
            if causal_msg:
                summary["unsupported_causal_extrapolation"] += 1
                findings.append({
                    "severity": "warning",
                    "code": "unsupported_causal_extrapolation",
                    "item_id": item_id,
                    "container": container,
                    "source_file": resolved.name,
                    "detail": causal_msg,
                })

            # Advisory warning: cross-source context bleed
            for hit in _check_context_bleed(item, resolved, all_source_texts):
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
                        f"Context qualifier '{hit['phrase']}' does not appear in '{resolved.name}', "
                        f"but appears in {', '.join(hit['found_in'])} (possible context bleed)."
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


def _check_missing_baseline(claim: dict) -> bool:
    """Return True if a comparative/improvement claim omits baseline/comparator evidence."""
    has_baseline_field = any(
        claim.get(k) is not None and str(claim.get(k)).strip() != ""
        for k in ("baseline", "baseline_value", "comparator", "control_value", "reference_value")
    )
    if has_baseline_field:
        return False
    texts = [
        str(claim.get(k))
        for k in ("claim", "finding", "conclusion", "summary", "statement", "text")
        if isinstance(claim.get(k), str) and claim.get(k).strip()
    ]
    if not texts:
        return False
    combined = " ".join(texts)
    if not COMPARATIVE_CLAIM_RE.search(combined):
        return False
    return not bool(BASELINE_SIGNAL_RE.search(combined))


def cmd_check_conflicts(claims_path: Path) -> tuple[int, dict]:
    raw = json.loads(_read_text_any(claims_path))
    if isinstance(raw, list):
        data = {"claims": raw, "uncertainties": [], "conflicts": []}
    elif isinstance(raw, dict):
        data = raw
    else:
        raise ValueError("Claims JSON must be an object or array.")

    uncertainties = data.get("uncertainties") if isinstance(data.get("uncertainties"), list) else []
    explicit_conflicts = data.get("conflicts") if isinstance(data.get("conflicts"), list) else []

    claims: list[dict] = []
    for container in ("claims", "findings", "normalized", "records", "rows", "extracted_claims"):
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

        if _check_missing_baseline(c):
            findings.append({
                "severity": "warning",
                "code": "missing_baseline_comparison",
                "item_id": c["_id"],
                "detail": "Comparative/improvement claim does not state a baseline or comparator metric/value.",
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
        grouped[key][_canonical_value(val)].append(c)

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
        seen_signatures.add((key, tuple(sorted(values))))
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
    warning_count = sum(1 for f in findings if f["severity"] == "warning")
    report = {
        "command": "check-conflicts",
        "passed": error_count == 0,
        "claims_checked": len(claims),
        "error_count": error_count,
        "warning_count": warning_count,
        "detected_conflicts": detected_conflicts,
        "surfaced_in_uncertainties": surfaced_count,
        "unsurfaced_conflicts": unsurfaced,
        "findings": findings,
    }
    return (0 if report["passed"] else 1), report


def _audit_missing_integrity(data: dict, findings: list[dict]) -> None:
    """Catch numeric imputation on missing records and ungrounded LOD/LOQ limits without fighting normalize.py."""
    for container in ("issues", "claims", "normalized", "records", "uncertainties"):
        entries = data.get(container)
        if not isinstance(entries, list):
            continue
        for idx, item in enumerate(entries):
            if not isinstance(item, dict):
                continue
            item_id = str(item.get("id") or f"{container}[{idx}]")
            reason = str(item.get("reason") or item.get("type") or "").strip().casefold()
            mstatus = str(item.get("missing_status") or "").strip().casefold()
            item_status = str(item.get("status") or "").strip().casefold()

            is_missing = (
                reason in MISSING_REASON_TOKENS
                or mstatus in MISSING_REASON_TOKENS
                or item_status in MISSING_REASON_TOKENS
            )
            if not is_missing:
                continue

            # Never impute a numeric value (e.g. 0 or half-LOD) into `value` on a missing record
            if "value" in item and item["value"] is not None and not isinstance(item["value"], bool):
                if isinstance(item["value"], (int, float)) or _parse_decimal(str(item["value"])) is not None:
                    findings.append({
                        "severity": "error",
                        "code": "imputed_missing_value",
                        "item_id": item_id,
                        "container": container,
                        "value": item["value"],
                        "detail": "Missing-value item must keep `value` null or omitted; do not impute 0 or a threshold.",
                    })

            # If below_lod / below_loq provides a numeric limit, require provenance
            if mstatus in {"below_loq", "below_lod"} or reason in {"below_loq", "below_lod"}:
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
    data = json.loads(_read_text_any(result_path))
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

    _audit_missing_integrity(data, findings)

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
    parser = argparse.ArgumentParser(description="Contract-friendly scientific reading & evidence verification CLI.")
    sub = parser.add_subparsers(dest="command", required=True)

    p_cit = sub.add_parser("verify-citations", help="Verify cited files, locators, verbatim quotes, numeric/unit grounding, causal claims, and context bleed.")
    p_cit.add_argument("--result", type=Path, required=True, help="Path to result JSON.")
    p_cit.add_argument("--sources-dir", type=Path, required=True, help="Directory containing source text/XML/JSON files.")

    p_conf = sub.add_parser("check-conflicts", help="Detect cross-source contradictions, silent resolution, erratum supersession, and missing baselines.")
    p_conf.add_argument("--claims", type=Path, required=True, help="Path to claims or result JSON.")

    p_res = sub.add_parser("verify-result", help="Validate case_id, status, sources, uncertainties, row conservation, no missing-value imputation, and honest status.")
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
