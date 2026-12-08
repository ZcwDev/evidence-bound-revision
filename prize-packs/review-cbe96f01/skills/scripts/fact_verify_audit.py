#!/usr/bin/env python3
"""Contract-friendly deterministic citation & fact-verification audit CLI (R3, Python 3.9+ stdlib).

Design principle (non-blocking by default):
  - Honors native case output_contract shapes: accepts /input/... and portable relative paths,
    object or plain-string sources/uncertainties, structured dual-locators or string locators,
    and flat checks or decomposed sub_claims.
  - Default mode exits 0 and separates blocking `errors` (real verification defects: fabricated
    quotes, invented paths/quotes for unavailable sources, `supported` verdicts contradicting
    numeric/direction/significance evidence, SHA-256 mismatches) from advisory `warnings`.
  - Pass `--strict` to exit 2 whenever `errors` is non-empty (for CI or strict local gating).

Subcommands:
  inventory      Hash manuscript & available reference files (SHA-256) and explicitly flag
                 missing/unavailable references with path=null.
  verify-checks  Audit claim-citation checks (and atomic sub_claims) for verbatim dual-source
                 quotes, numeric/direction/significance consistency, dual-locator alignment,
                 missing-source anti-fabrication, and quote-grounded revision guidance.
  verify-result  Audit result.json for anti-fabrication (path=null on missing refs), real
                 SHA-256 integrity, source existence, and honest uncertainty/status alignment.
"""

import argparse
import hashlib
import json
from pathlib import Path, PurePosixPath
import re
import sys


VALID_VERDICTS = {
    "supported",
    "partially_supported",
    "contradicted",
    "misattributed_citation",
    "misattributed",  # R2 legacy alias
    "unverifiable_source_unavailable",
}

DEFECT_VERDICTS = {
    "partially_supported",
    "contradicted",
    "misattributed_citation",
    "misattributed",
}

VALID_DISTORTION_TYPES = {
    # partially_supported
    "overgeneralized_scope",
    "subgroup_as_overall",
    "relative_vs_absolute_risk",
    "omitted_qualifier",
    "correlation_as_causation",
    "secondary_citation_drift",
    # contradicted
    "reversed_direction_sign",
    "wrong_number_or_unit",
    "opposite_conclusion",
    "significance_inversion",
    "internal_numeric_inconsistency",
    # misattributed_citation
    "wrong_paper_cited",
    "claim_absent_from_source",
    "wrong_author_year_or_figure",
    "secondary_source_misattribution",
    # unverifiable_source_unavailable
    "fulltext_missing",
    "abstract_only_insufficient",
    "ocr_or_parse_failed",
    "retraction_or_version_unverified",
}

VALID_CLAIM_DIMENSIONS = {
    "numerical_value",
    "direction_effect_size",
    "statistical_significance",
    "population_scope",
    "citation_attribution",
}

VALID_SEVERITIES = {"critical", "major", "minor", "suggestion"}
VALID_UNCERTAINTY_SEVERITIES = {"blocking", "high", "medium", "low"}

UNAVAILABLE_STATUSES = {
    "missing",
    "unavailable",
    "not_provided",
    "inaccessible",
    "not_available",
    "retracted_fulltext_missing",
    "abstract_only_insufficient",
}

# Token-boundary-safe matcher so numbers, signs, units, and words cannot be clipped.
SOURCE_TOKEN = re.compile(
    r"(?:[+\-−±] ?)?(?:\d+(?:[.,'’ ]\d+)*|[.,]\d+)"
    r"(?:[eE][+\-−]?\d+)?\w*(?: ?[%‰])?|\w+"
)

SHA256_RE = re.compile(r"^[0-9a-f]{64}$")
LINE_SPEC_RE = re.compile(r"^([1-9][0-9]*)(?:\s*[-–]\s*([1-9][0-9]*))?$")
PAGE_LABEL_RE = re.compile(r"^(?:[1-9][0-9]*|[A-Za-z]{1,4}[1-9][0-9]*|[ivxlcdm]+)$", re.IGNORECASE)
WINDOWS_DRIVE_RE = re.compile(r"^[A-Za-z]:")
SPECULATIVE_FILENAME_RE = re.compile(
    r"(?:/|\\|\.(?:txt|pdf|md|csv|json|docx?|html?|rtf|tex)$)", re.IGNORECASE
)
LOCAL_FILE_HINT_RE = re.compile(
    r"^(?:/input/|/app/|\.?/|[\w.-]+/).+|\.(?:txt|pdf|md|csv|json|tsv|docx?|html?|tex)$",
    re.IGNORECASE,
)

VAGUE_LOCATORS = {
    "",
    "general",
    "global",
    "manuscript",
    "paper",
    "source",
    "reference",
    "whole paper",
    "entire manuscript",
    "throughout",
    "n/a",
    "na",
    "none",
    "unknown",
    "tbd",
    "全文",
    "整体",
    "无",
    "未知",
}

UNAVAILABLE_REF_RE = re.compile(
    r"(?:reference|citation|full[\s-]?text|source|paper|article|supplement|appendix|doi|preprint|引文|参考文献|文献|原文|全文|来源)",
    re.IGNORECASE,
)
UNAVAILABLE_STATE_RE = re.compile(
    r"(?:unavailable|missing|not\s+provided|not\s+available|inaccessible|paywall|omitted|absent|could\s+not\s+(?:be\s+)?(?:access|obtain|verify)|未提供|缺失|无法获取|不可访问|未附|无法核验|无法验证)",
    re.IGNORECASE,
)

# Deterministic polarity, significance, and percentage extractors for numerical consistency checks.
POS_DIRECTION_RE = re.compile(
    r"(?<!no\s)(?<!not\s)(?<!without\s)\b(?:increase[ds]?|increasing|higher|rise[sn]?|rising|gain[eds]*|elevated|improved|improvement|upregulat\w+|enhanced|greater|grew|growth)\b|上升|增加|提高|升高|增强",
    re.IGNORECASE,
)
NEG_DIRECTION_RE = re.compile(
    r"(?<!no\s)(?<!not\s)(?<!without\s)\b(?:decrease[ds]?|decreasing|lower|drop(?:ped|s)?|decline[ds]?|declining|reduc(?:ed|es|tion|ing)|downregulat\w+|diminished|fell|loss)\b|下降|减少|降低|减弱",
    re.IGNORECASE,
)
NON_SIG_RE = re.compile(
    r"\b(?:not\s+(?:statistically\s+)?significant|non[- ]?significant|no\s+(?:statistically\s+)?significant|failed\s+to\s+reach\s+(?:statistical\s+)?significance|insignificant)\b|不显著|无显著|未达显著",
    re.IGNORECASE,
)
SIG_RE = re.compile(
    r"(?<!not\s)(?<!no\s)(?<!non-)(?<!non\s)\b(?:statistically\s+significant|significant(?:ly)?\s+(?:increase|decrease|higher|lower|effect|difference|reduction|improvement|associated|association))\b|(?<!不)(?<!无)(?<!未达)显著",
    re.IGNORECASE,
)
PCT_VALUE_RE = re.compile(r"([+\-−]?)\s*(\d+(?:\.\d+)?)\s*%")
P_VALUE_RE = re.compile(r"\bp\s*([=<>≤≥])\s*(0?\.\d+|\d+(?:\.\d+)?(?:e[+\-−]?\d+)?)", re.IGNORECASE)


def norm(text: str) -> str:
    return " ".join(str(text).split())


def quote_matches(source: str, quote: str) -> bool:
    if not source or not quote:
        return False
    interior = {
        offset
        for token in SOURCE_TOKEN.finditer(source)
        for offset in range(token.start() + 1, token.end())
    }
    start = source.find(quote)
    while start != -1:
        if start not in interior and start + len(quote) not in interior:
            return True
        start = source.find(quote, start + 1)
    return False


def is_portable_relative_path(path_str) -> bool:
    if not isinstance(path_str, str):
        return False
    cleaned = path_str.strip()
    if not cleaned or cleaned != path_str:
        return False
    if "\\" in cleaned or "\x00" in cleaned:
        return False
    if cleaned.startswith("/") or cleaned.startswith("~") or WINDOWS_DRIVE_RE.match(cleaned):
        return False
    parts = PurePosixPath(cleaned).parts
    if not parts or any(part in ("", ".", "..") for part in parts):
        return False
    if cleaned.startswith("./") or "//" in cleaned:
        return False
    return True


def is_safe_container_path(path_str) -> bool:
    """Allow native Harbor container paths (/input/..., /app/...) without traversal."""
    if not isinstance(path_str, str):
        return False
    cleaned = path_str.strip()
    if not cleaned or "\\" in cleaned or "\x00" in cleaned:
        return False
    if not cleaned.startswith(("/input/", "/app/")):
        return False
    parts = PurePosixPath(cleaned).parts
    return not any(part == ".." for part in parts)


def resolve_material_path(root: Path, raw_path: str):
    """Resolve either a portable relative path under root OR a native /input/... or /app/... path."""
    if not raw_path or not isinstance(raw_path, str):
        return None
    cleaned = raw_path.strip()
    if not cleaned or "\\" in cleaned or "\x00" in cleaned:
        return None
    if ".." in PurePosixPath(cleaned).parts:
        return None

    # 1. Portable relative path under root
    if is_portable_relative_path(cleaned) and root is not None:
        candidate = (root / cleaned).resolve()
        try:
            candidate.relative_to(root.resolve())
            return candidate
        except ValueError:
            return None

    # 2. Leading "./" relative path under root
    if cleaned.startswith("./") and root is not None:
        stripped = cleaned[2:]
        if is_portable_relative_path(stripped):
            candidate = (root / stripped).resolve()
            try:
                candidate.relative_to(root.resolve())
                return candidate
            except ValueError:
                return None

    # 3. Native container path (/input/... or /app/...) or existing absolute path
    if cleaned.startswith("/"):
        abs_p = Path(cleaned)
        if abs_p.is_file():
            return abs_p.resolve()
        # Also support local testing where --root simulates /input/ or /app/work/materials/
        if root is not None:
            for prefix in ("/input/", "/app/work/materials/", "/app/work/", "/app/"):
                if cleaned.startswith(prefix):
                    rel = cleaned[len(prefix):]
                    if rel and is_portable_relative_path(rel):
                        candidate = (root / rel).resolve()
                        try:
                            candidate.relative_to(root.resolve())
                            if candidate.is_file():
                                return candidate
                        except ValueError:
                            pass
            # Fallback: try basename if unambiguous directly under root
            base = Path(cleaned).name
            if base:
                candidate = (root / base).resolve()
                try:
                    candidate.relative_to(root.resolve())
                    if candidate.is_file():
                        return candidate
                except ValueError:
                    pass
    return None


def parse_line_spec(value):
    if isinstance(value, bool):
        return None
    if isinstance(value, int):
        return (value, value) if value >= 1 else None
    if isinstance(value, str):
        m = LINE_SPEC_RE.fullmatch(value.strip())
        if not m:
            return None
        first = int(m.group(1))
        last = int(m.group(2)) if m.group(2) else first
        if first >= 1 and 0 <= last - first < 40:
            return (first, last)
    return None


def parse_positive_int(value):
    if isinstance(value, bool):
        return None
    if isinstance(value, int):
        return value if value >= 1 else None
    if isinstance(value, str) and re.fullmatch(r"[1-9][0-9]*", value.strip()):
        return int(value.strip())
    return None


def is_valid_page_label(value) -> bool:
    if isinstance(value, bool):
        return False
    if isinstance(value, int):
        return value >= 1
    if isinstance(value, str):
        cleaned = value.strip()
        if cleaned.lower() in VAGUE_LOCATORS:
            return False
        return bool(PAGE_LABEL_RE.fullmatch(cleaned))
    return False


def is_concrete_section(value) -> bool:
    if not isinstance(value, str):
        return False
    cleaned = norm(value)
    return bool(cleaned) and cleaned.lower() not in VAGUE_LOCATORS


def validate_dual_locator(loc, prefix: str) -> tuple:
    """Validate locator: prefers structured dual-locator dict, accepts non-vague string with warning."""
    warnings = []
    if isinstance(loc, str):
        cleaned = norm(loc)
        if not cleaned or cleaned.lower() in VAGUE_LOCATORS:
            warnings.append(f"vague_{prefix}_locator")
            return None, warnings
        warnings.append(f"unstructured_{prefix}_locator_string")
        return {"raw": cleaned, "file_line_range": None, "file_page": None, "schema": "string"}, warnings

    if not isinstance(loc, dict) or not loc:
        warnings.append(f"missing_{prefix}_locator")
        return None, warnings

    fl_range = parse_line_spec(loc.get("file_line"))
    if fl_range is None:
        warnings.append(f"missing_or_invalid_{prefix}_file_line")

    file_page = None
    if "file_page" in loc and loc.get("file_page") is not None:
        file_page = parse_positive_int(loc.get("file_page"))
        if file_page is None:
            warnings.append(f"invalid_{prefix}_file_page")

    has_form_a = (
        is_valid_page_label(loc.get("document_page"))
        and parse_line_spec(loc.get("document_line")) is not None
    )
    has_form_b = (
        is_concrete_section(loc.get("section"))
        and is_valid_page_label(loc.get("page"))
        and parse_line_spec(loc.get("line")) is not None
    )
    if not (has_form_a or has_form_b):
        warnings.append(f"incomplete_{prefix}_document_locator")

    if "section" in loc and loc.get("section") is not None and not is_concrete_section(loc.get("section")):
        warnings.append(f"vague_{prefix}_section")

    parsed = {
        "raw": loc,
        "file_line_range": fl_range,
        "file_page": file_page,
        "schema": "document_page_line" if has_form_a else ("section_page_line" if has_form_b else "partial"),
    }
    return parsed, warnings


def load_text_document(path: Path) -> dict:
    raw = path.read_bytes()
    sha256 = hashlib.sha256(raw).hexdigest()
    text = raw.decode("utf-8-sig")

    file_lines = {}
    for idx, line in enumerate(text.splitlines(), 1):
        file_lines[idx] = norm(line.replace("\f", " "))

    raw_pages = text.split("\f")
    page_lines = {}
    pages = {}
    for page_no, page in enumerate(raw_pages, 1):
        pages[page_no] = norm(page)
        for line_no, line in enumerate(page.splitlines(), 1):
            page_lines[(page_no, line_no)] = norm(line)

    full_text = norm(text.replace("\f", " "))
    if not full_text:
        raise ValueError(f"Document contains no readable text: {path}")
    return {
        "sha256": sha256,
        "bytes": len(raw),
        "file_lines": file_lines,
        "page_lines": page_lines,
        "pages": pages,
        "full_text": full_text,
    }


def classify_file(rel_posix: str, explicit_manuscript: str = "") -> str:
    lower = rel_posix.lower()
    if explicit_manuscript and rel_posix == explicit_manuscript:
        return "manuscript"
    name = Path(lower).name
    if "manuscript" in name or name.startswith("paper.") or name.startswith("draft."):
        return "manuscript"
    if (
        lower.startswith("references/")
        or lower.startswith("refs/")
        or lower.startswith("sources/")
        or name.startswith("ref_")
        or name.startswith("ref-")
        or name.startswith("source_")
    ):
        return "reference"
    if name in {"case.json", "expected_refs.json", "references_manifest.json", "checks.json", "result.json"}:
        return "metadata"
    return "other"


def parse_expected_refs(path: Path) -> list:
    data = json.loads(_read_text_any(path))
    if isinstance(data, dict):
        items = (
            data.get("expected_references")
            or data.get("references")
            or data.get("refs")
            or []
        )
    elif isinstance(data, list):
        items = data
    else:
        raise ValueError("Expected refs JSON must be a list or an object with 'references'")
    parsed = []
    for idx, entry in enumerate(items, 1):
        if isinstance(entry, str):
            parsed.append({"id": f"ref-{idx}", "path": entry, "citation": entry})
        elif isinstance(entry, dict):
            raw_path = entry.get("path")
            if raw_path is None:
                raw_path = entry.get("file") or entry.get("source_file")
            ref_path = str(raw_path).strip() if isinstance(raw_path, str) and raw_path.strip() else None
            ref_id = str(
                entry.get("id")
                or entry.get("ref_id")
                or (Path(ref_path).stem if ref_path else f"ref-{idx}")
            )
            parsed.append(
                {
                    "id": ref_id,
                    "path": ref_path,
                    "citation": str(entry.get("citation") or entry.get("title") or ref_id),
                }
            )
    return parsed


def cmd_inventory(args) -> tuple:
    root = args.root.resolve()
    if not root.exists() or not root.is_dir():
        raise ValueError(f"Root directory does not exist or is not a directory: {args.root}")

    explicit_ms = (args.manuscript or "").strip().lstrip("./")
    files = []
    manuscripts = []
    available_refs = []
    unreadable_files = []

    for p in sorted(root.rglob("*")):
        if not p.is_file() or p.is_symlink():
            continue
        rel = p.relative_to(root).as_posix()
        if any(part.startswith(".") or part == "__pycache__" for part in p.relative_to(root).parts):
            continue
        raw = p.read_bytes()
        sha256 = hashlib.sha256(raw).hexdigest()
        size = len(raw)
        role = classify_file(rel, explicit_ms)

        readable_utf8 = True
        line_count = 0
        nonempty = size > 0
        try:
            decoded = raw.decode("utf-8-sig")
            line_count = len(decoded.splitlines())
            nonempty = bool(norm(decoded))
        except UnicodeDecodeError:
            readable_utf8 = False

        entry = {
            "path": rel,
            "role": role,
            "available": readable_utf8 and nonempty,
            "sha256": sha256,
            "bytes": size,
            "readable_utf8": readable_utf8,
            "nonempty": nonempty,
            "line_count": line_count,
        }
        files.append(entry)
        if not readable_utf8 or not nonempty:
            unreadable_files.append(
                {
                    "path": rel,
                    "role": role,
                    "reason": "empty_file" if not nonempty else "unreadable_utf8",
                }
            )
        if role == "manuscript":
            manuscripts.append(entry)
        elif role == "reference":
            if readable_utf8 and nonempty:
                available_refs.append(entry)

    if not files:
        raise ValueError(f"No files found under root directory: {args.root}")

    by_rel = {f["path"]: f for f in files}
    by_name = {Path(f["path"]).name: f for f in files}

    missing_references = []
    expected_count = 0
    if args.expected_refs is not None:
        expected_list = parse_expected_refs(args.expected_refs)
        expected_count = len(expected_list)
        for ref in expected_list:
            rel_candidate = ref["path"].lstrip("./") if ref["path"] else None
            if rel_candidate and rel_candidate.startswith("input/"):
                rel_candidate = rel_candidate[len("input/"):]
            found = None
            if rel_candidate:
                found = by_rel.get(rel_candidate) or by_name.get(Path(rel_candidate).name)
            if found is None:
                missing_references.append(
                    {
                        "id": ref["id"],
                        "path": None,
                        "available": False,
                        "status": "missing",
                        "citation": ref["citation"],
                        "reason": "file_not_found",
                    }
                )
            elif not found["nonempty"]:
                missing_references.append(
                    {
                        "id": ref["id"],
                        "path": found["path"],
                        "sha256": found["sha256"],
                        "available": False,
                        "status": "unavailable",
                        "citation": ref["citation"],
                        "reason": "empty_file",
                    }
                )
            elif not found["readable_utf8"]:
                missing_references.append(
                    {
                        "id": ref["id"],
                        "path": found["path"],
                        "sha256": found["sha256"],
                        "available": False,
                        "status": "unavailable",
                        "citation": ref["citation"],
                        "reason": "unreadable_utf8",
                    }
                )

    has_unavailable = len(missing_references) > 0 or any(
        u["role"] == "reference" for u in unreadable_files
    )

    payload = {
        "command": "inventory",
        "passed": True,
        "root": root.name,
        "total_files": len(files),
        "manuscript_count": len(manuscripts),
        "available_reference_count": len(available_refs),
        "expected_reference_count": expected_count,
        "missing_reference_count": len(missing_references),
        "has_unavailable_references": has_unavailable,
        "manuscripts": manuscripts,
        "available_references": available_refs,
        "missing_references": missing_references,
        "unreadable_files": unreadable_files,
        "files": files,
    }
    return payload, 0


def find_default_manuscript(root: Path):
    for name in ("manuscript.txt", "manuscript.md", "paper.txt", "paper.md"):
        p = root / name
        if p.is_file():
            return name
    return None


def verify_quote_against_locator(doc: dict, parsed_loc, quote: str, prefix: str) -> tuple:
    """Returns (errors, warnings). Fabricated quotes are errors; file_line window drift is a warning."""
    errors = []
    warnings = []
    q_norm = norm(quote)
    if not quote_matches(doc["full_text"], q_norm):
        errors.append(f"fabricated_{prefix}_quote")
        return errors, warnings

    if not isinstance(parsed_loc, dict):
        return errors, warnings

    fl_range = parsed_loc.get("file_line_range")
    if fl_range is None:
        return errors, warnings

    first, last = fl_range
    file_page = parsed_loc.get("file_page")
    if file_page is not None:
        if file_page not in doc["pages"]:
            warnings.append(f"{prefix}_file_page_out_of_range")
            return errors, warnings
        lines = [doc["page_lines"].get((file_page, ln)) for ln in range(first, last + 1)]
    else:
        lines = [doc["file_lines"].get(ln) for ln in range(first, last + 1)]

    if any(line is None for line in lines):
        warnings.append(f"{prefix}_file_line_out_of_range")
        return errors, warnings

    window = norm(" ".join(lines))
    if not quote_matches(window, q_norm):
        # The quote exists in the document but not at the stated line: a wrong locator
        # defeats traceability ("按页码翻不到原句"), so it is an error, not a warning.
        errors.append(f"{prefix}_quote_not_at_stated_file_line")
    return errors, warnings


def extract_polarity(text: str) -> str:
    has_pos = bool(POS_DIRECTION_RE.search(text))
    has_neg = bool(NEG_DIRECTION_RE.search(text))
    if has_pos and not has_neg:
        return "positive"
    if has_neg and not has_pos:
        return "negative"
    return "neutral_or_mixed"


def extract_percentages(text: str) -> list:
    vals = []
    for sign, num_str in PCT_VALUE_RE.findall(text):
        val = float(num_str)
        if sign in ("-", "−"):
            val = -val
        vals.append(val)
    return vals


DECIMAL_PLAIN_RE = re.compile(r"(?<![\d.])(\d+\.\d+)(?![\d.%])")


def decimals_of(v: float) -> int:
    s = repr(v)
    return len(s.split(".")[1]) if "." in s else 0


def extract_plain_decimals(text: str) -> list:
    """Decimals with a fractional part, sign ignored (the source uses '-' as a dash in 'SD - 16.2')."""
    return [abs(float(x)) for x in DECIMAL_PLAIN_RE.findall(text)]


def extract_significance(text: str) -> str:
    has_non_sig = bool(NON_SIG_RE.search(text))
    has_sig = bool(SIG_RE.search(text))
    if has_non_sig and not has_sig:
        return "not_significant"
    if has_sig and not has_non_sig:
        return "significant"
    # Check explicit p-values if no verbal marker
    p_vals = []
    for op, num_str in P_VALUE_RE.findall(text):
        try:
            p_vals.append((op, float(num_str)))
        except ValueError:
            pass
    if p_vals:
        if all((op in ("=", ">", "≥") and v > 0.05) for op, v in p_vals):
            return "not_significant"
        if all((op in ("=", "<", "≤") and v < 0.05) for op, v in p_vals):
            return "significant"
    return "unspecified"


def detect_supported_numeric_contradiction(ms_quote: str, src_quote: str) -> list:
    """Detect glaring direction, significance, or percentage contradictions on a 'supported' verdict."""
    reasons = []
    if not ms_quote or not src_quote:
        return reasons

    # 1. Direction polarity inversion (e.g., manuscript says increase, source says decrease)
    ms_pol = extract_polarity(ms_quote)
    src_pol = extract_polarity(src_quote)
    if (ms_pol == "positive" and src_pol == "negative") or (ms_pol == "negative" and src_pol == "positive"):
        reasons.append(f"direction_inversion(manuscript={ms_pol},source={src_pol})")

    # 2. Significance inversion (e.g., manuscript says significant, source says not significant / p > 0.05)
    ms_sig = extract_significance(ms_quote)
    src_sig = extract_significance(src_quote)
    if (ms_sig == "significant" and src_sig == "not_significant") or (
        ms_sig == "not_significant" and src_sig == "significant"
    ):
        reasons.append(f"significance_inversion(manuscript={ms_sig},source={src_sig})")

    # 3b. Plain decimal mismatch (e.g., mean difference written as 27.92 against a source value of 17.92).
    #     Only decimals with a fractional part are compared; tolerance follows the manuscript's displayed precision.
    ms_decs = extract_plain_decimals(ms_quote)
    src_decs = extract_plain_decimals(src_quote)
    if ms_decs and src_decs:
        unmatched = [m for m in ms_decs if not any(abs(m - s_) <= 0.5 * 10 ** (-decimals_of(m)) + 1e-9 for s_ in src_decs)]
        if unmatched:
            reasons.append(f"decimal_mismatch(manuscript={unmatched},source={sorted(set(src_decs))})")

    # 3. Percentage value mismatch (both sides report %, none overlap within 0.15 rounding tolerance)
    ms_pcts = extract_percentages(ms_quote)
    src_pcts = extract_percentages(src_quote)
    if ms_pcts and src_pcts:
        overlap = any(abs(a - b) <= 0.15 for a in ms_pcts for b in src_pcts)
        if not overlap:
            reasons.append(f"percentage_mismatch(manuscript={ms_pcts},source={src_pcts})")

    return reasons


def expand_checks_with_subclaims(checks: list) -> list:
    """Support both flat check items and compound items containing atomic `sub_claims`."""
    expanded = []
    for idx, item in enumerate(checks, 1):
        if not isinstance(item, dict):
            raise ValueError(f"Check item at index {idx - 1} must be a JSON object")
        sub_claims = item.get("sub_claims")
        if isinstance(sub_claims, list) and len(sub_claims) > 0:
            parent_id = str(item.get("id") or f"check-{idx}")
            for s_idx, sub in enumerate(sub_claims, 1):
                if not isinstance(sub, dict):
                    raise ValueError(f"sub_claim at {parent_id}[{s_idx - 1}] must be a JSON object")
                merged = dict(item)
                merged.pop("sub_claims", None)
                merged.update(sub)
                merged["id"] = str(sub.get("id") or f"{parent_id}.{s_idx}")
                merged["_parent_id"] = parent_id
                expanded.append(merged)
        else:
            expanded.append(item)
    return expanded


def cmd_verify_checks(args) -> tuple:
    root = args.root.resolve()
    if not root.exists() or not root.is_dir():
        raise ValueError(f"Root directory does not exist: {args.root}")

    raw_data = json.loads(_read_text_any(args.checks))
    default_ms_rel = None
    if isinstance(raw_data, list):
        raw_checks = raw_data
    elif isinstance(raw_data, dict):
        default_ms_rel = raw_data.get("manuscript_file") or raw_data.get("manuscript")
        raw_checks = raw_data.get("checks")
        if raw_checks is None:
            raw_checks = raw_data.get("findings")
        if raw_checks is None:
            raw_checks = raw_data.get("claims")
    else:
        raise ValueError("Checks JSON must be a list or an object with 'checks'/'findings'/'claims'")

    if not isinstance(raw_checks, list) or not raw_checks:
        raise ValueError("Checks JSON must contain a non-empty list of checks")

    if not default_ms_rel:
        default_ms_rel = find_default_manuscript(root)

    checks = expand_checks_with_subclaims(raw_checks)
    doc_cache = {}

    def get_doc(file_path: str):
        if file_path in doc_cache:
            return doc_cache[file_path]
        resolved = resolve_material_path(root, file_path)
        if resolved is None or not resolved.is_file():
            doc_cache[file_path] = None
            return None
        try:
            doc = load_text_document(resolved)
        except (OSError, UnicodeDecodeError, ValueError):
            doc = None
        doc_cache[file_path] = doc
        return doc

    results = []
    verdict_counts = {
        "supported": 0,
        "partially_supported": 0,
        "contradicted": 0,
        "misattributed_citation": 0,
        "unverifiable_source_unavailable": 0,
    }

    for idx, item in enumerate(checks, 1):
        check_id = str(item.get("id") or f"check-{idx}")
        verdict = str(item.get("verdict") or "").strip().lower()
        canonical_verdict = "misattributed_citation" if verdict == "misattributed" else verdict
        errors = []
        warnings = []

        if verdict not in VALID_VERDICTS:
            errors.append("invalid_verdict")
        else:
            verdict_counts[canonical_verdict] += 1

        # 1. Manuscript file + locator + verbatim quote
        ms_path = str(item.get("manuscript_file") or default_ms_rel or "").strip()
        ms_doc = get_doc(ms_path) if ms_path else None
        if ms_doc is None:
            errors.append("manuscript_file_missing_or_unreadable")

        raw_ms_loc = (
            item.get("manuscript_locator")
            if "manuscript_locator" in item
            else item.get("claim_locator", item.get("locator"))
        )
        ms_parsed_loc, ms_loc_warns = validate_dual_locator(raw_ms_loc, "manuscript")
        warnings.extend(ms_loc_warns)

        ms_quote = str(item.get("manuscript_quote") or item.get("claim_quote") or "").strip()
        ms_quote_matched = False
        if not ms_quote:
            errors.append("missing_manuscript_quote")
        elif ms_doc is not None:
            q_errs, q_warns = verify_quote_against_locator(ms_doc, ms_parsed_loc, ms_quote, "manuscript")
            errors.extend(q_errs)
            warnings.extend(q_warns)
            if not q_errs:
                ms_quote_matched = True

        # 2. Source availability, anti-fabrication, & dual-source verification
        raw_source_file = item.get("source_file") if "source_file" in item else item.get("source_path")
        source_file = None
        if isinstance(raw_source_file, str):
            stripped = raw_source_file.strip()
            source_file = stripped if stripped else None
        elif raw_source_file is not None:
            errors.append("invalid_source_file_type")

        source_status = str(item.get("source_status") or "").strip().lower()
        explicit_available = item.get("source_available")

        source_resolved = resolve_material_path(root, source_file) if source_file else None
        source_exists_on_disk = source_resolved is not None and source_resolved.is_file()
        source_doc = get_doc(source_file) if source_file else None

        source_is_unavailable = (
            explicit_available is False
            or source_status in UNAVAILABLE_STATUSES
            or source_file is None
            or source_doc is None
        )

        raw_src_loc = item.get("source_locator")
        src_quote = str(item.get("source_quote") or "").strip()
        src_quote_matched = False

        if source_is_unavailable:
            if source_file is not None and not source_exists_on_disk:
                errors.append("invented_path_for_unavailable_source")
            if verdict in VALID_VERDICTS and canonical_verdict != "unverifiable_source_unavailable":
                errors.append("verdict_requires_available_source")
            if src_quote:
                errors.append("fabricated_quote_for_unavailable_source")
            if raw_src_loc is not None and not source_exists_on_disk:
                errors.append("fabricated_locator_for_unavailable_source")
            unavail_reason = norm(
                item.get("unavailability_reason")
                or item.get("rationale")
                or item.get("evidence")
                or ""
            )
            if len(unavail_reason) < 8:
                warnings.append("missing_unavailability_reason")
        else:
            if canonical_verdict == "unverifiable_source_unavailable":
                unavail_reason = norm(item.get("unavailability_reason") or item.get("rationale") or "")
                if len(unavail_reason) < 8:
                    warnings.append("source_available_without_unavailability_reason")
            elif verdict in VALID_VERDICTS:
                src_parsed_loc, src_loc_warns = validate_dual_locator(raw_src_loc, "source")
                warnings.extend(src_loc_warns)
                if not src_quote:
                    errors.append("missing_source_quote")
                else:
                    sq_errs, sq_warns = verify_quote_against_locator(
                        source_doc, src_parsed_loc, src_quote, "source"
                    )
                    errors.extend(sq_errs)
                    warnings.extend(sq_warns)
                    if not sq_errs:
                        src_quote_matched = True

                # 3. Numerical / direction / significance contradiction check on 'supported' verdicts
                if canonical_verdict == "supported" and ms_quote_matched and src_quote_matched:
                    contradiction_reasons = detect_supported_numeric_contradiction(ms_quote, src_quote)
                    if contradiction_reasons:
                        errors.append(
                            "supported_verdict_contradicts_numeric_evidence:"
                            + ";".join(contradiction_reasons)
                        )

        # 4. Advisory quality checks (rationale, severity, distortion_type, quote-grounded revision)
        rationale = norm(
            item.get("rationale")
            or item.get("evidence")
            or item.get("judgment_basis")
            or ""
        )
        if len(rationale) < 8:
            warnings.append("missing_or_short_rationale")

        if canonical_verdict in DEFECT_VERDICTS:
            severity = str(item.get("severity") or "").strip().lower()
            if severity not in VALID_SEVERITIES:
                warnings.append("missing_or_invalid_severity")
            guidance = norm(
                item.get("revision_guidance")
                or item.get("actionable_revision")
                or item.get("suggested_revision")
                or item.get("replacement_text")
                or ""
            )
            if len(guidance) < 10:
                warnings.append("missing_actionable_revision_guidance")
            if not norm(item.get("replacement_text") or ""):
                warnings.append("missing_replacement_text")
            dtype = str(item.get("distortion_type") or "").strip().lower()
            if not dtype:
                warnings.append("missing_distortion_type")

        passed_item = len(errors) == 0
        results.append(
            {
                "id": check_id,
                "parent_id": item.get("_parent_id"),
                "claim_dimension": item.get("claim_dimension"),
                "verdict": canonical_verdict or None,
                "distortion_type": item.get("distortion_type"),
                "source_file": source_file,
                "source_available": not source_is_unavailable,
                "manuscript_quote_matched": ms_quote_matched,
                "source_quote_matched": src_quote_matched if not source_is_unavailable else None,
                "errors": sorted(set(errors)),
                "warnings": sorted(set(warnings)),
                "passed": passed_item,
            }
        )

    total_errors = sum(len(r["errors"]) for r in results)
    total_warnings = sum(len(r["warnings"]) for r in results)
    failed_count = sum(1 for r in results if not r["passed"])
    payload = {
        "command": "verify-checks",
        "strict_mode": bool(args.strict),
        "passed": failed_count == 0,
        "total_checks": len(results),
        "verified_checks": len(results) - failed_count,
        "failed_checks": failed_count,
        "error_count": total_errors,
        "warning_count": total_warnings,
        "verdict_counts": verdict_counts,
        "checks": results,
    }
    exit_code = 2 if (args.strict and not payload["passed"]) else 0
    return payload, exit_code


def detect_unavailable_references(result_data: dict) -> list:
    reasons = []

    for key in (
        "missing_references",
        "unavailable_references",
        "missing_materials",
        "unavailable_materials",
    ):
        val = result_data.get(key)
        if isinstance(val, list) and len(val) > 0:
            reasons.append(f"{key} lists {len(val)} unavailable item(s)")
        elif isinstance(val, dict) and len(val) > 0:
            reasons.append(f"{key} lists {len(val)} unavailable item(s)")
        elif isinstance(val, str) and val.strip():
            reasons.append(f"{key}: {norm(val)}")

    sources = result_data.get("sources")
    if isinstance(sources, list):
        for idx, src in enumerate(sources):
            if isinstance(src, dict):
                avail = src.get("available")
                st = str(src.get("status") or "").strip().lower()
                if avail is False or st in UNAVAILABLE_STATUSES:
                    name = src.get("citation") or src.get("id") or src.get("name") or f"sources[{idx}]"
                    reasons.append(f"source '{name}' marked unavailable")

    for list_key in ("checks", "findings", "claims"):
        items = result_data.get(list_key)
        if isinstance(items, list):
            for idx, item in enumerate(items):
                if isinstance(item, dict):
                    v = str(item.get("verdict") or "").strip().lower()
                    if v == "unverifiable_source_unavailable":
                        cid = item.get("id") or f"{list_key}[{idx}]"
                        reasons.append(f"{cid} has verdict 'unverifiable_source_unavailable'")

    uncertainties = result_data.get("uncertainties")
    if isinstance(uncertainties, list):
        for idx, u in enumerate(uncertainties):
            if isinstance(u, dict):
                utype = str(u.get("type") or "").strip().lower()
                if utype == "source_unavailable":
                    desc = norm(u.get("description") or u.get("detail") or "")
                    reasons.append(f"uncertainties[{idx}] typed source_unavailable: {desc[:100]}")
            elif isinstance(u, str):
                text = norm(u)
                if UNAVAILABLE_REF_RE.search(text) and UNAVAILABLE_STATE_RE.search(text):
                    reasons.append(f"uncertainties[{idx}] notes unavailable reference: {text[:100]}")

    return reasons


def validate_sources_flexible(sources: list, root: Path = None) -> tuple:
    """Contract-friendly source audit: accepts plain strings, /input/... paths, and rich objects.

    Errors ONLY on real integrity/anti-fabrication bugs:
      - invented non-existent path for an unavailable source
      - fabricated sha256 on a path=null unavailable source
      - sha256 mismatch against the actual file bytes
      - available=true source file not found when --root is supplied
    """
    errors = []
    warnings = []

    for idx, src in enumerate(sources):
        if isinstance(src, str):
            cleaned = src.strip()
            if not cleaned:
                warnings.append(f"empty_source_string_at_{idx}")
                continue
            if root is not None and LOCAL_FILE_HINT_RE.match(cleaned) and not cleaned.startswith(("http://", "https://")):
                resolved = resolve_material_path(root, cleaned)
                if resolved is None or not resolved.is_file():
                    warnings.append(f"source_string_path_not_found_at_{idx}: '{cleaned}'")
            continue

        if not isinstance(src, dict):
            warnings.append(f"unexpected_source_entry_type_at_{idx}")
            continue

        avail = src.get("available")
        st = str(src.get("status") or "").strip().lower()
        is_unavail = (avail is False) or (st in UNAVAILABLE_STATUSES)

        raw_path = src.get("path") if "path" in src else src.get("file")
        raw_sha = src.get("sha256")

        if is_unavail:
            if raw_path is not None:
                existing_verified = False
                if isinstance(raw_path, str):
                    resolved = resolve_material_path(root, raw_path)
                    if resolved is not None and resolved.is_file():
                        existing_verified = True
                        if isinstance(raw_sha, str) and SHA256_RE.fullmatch(raw_sha):
                            actual = hashlib.sha256(resolved.read_bytes()).hexdigest()
                            if actual != raw_sha:
                                errors.append(
                                    f"source_sha256_mismatch_at_{idx}: expected {actual}, got {raw_sha}"
                                )
                if not existing_verified:
                    errors.append(
                        f"invented_path_for_unavailable_source_at_{idx}: "
                        f"unavailable reference must have path=null, got '{raw_path}'"
                    )
            else:
                if raw_sha is not None:
                    errors.append(
                        f"fabricated_sha256_for_unavailable_source_at_{idx}: "
                        "unavailable reference with path=null must not carry a sha256 digest"
                    )
        else:
            if raw_path is not None and not isinstance(raw_path, str):
                warnings.append(f"invalid_source_path_type_at_{idx}")
                continue
            if isinstance(raw_path, str) and raw_path.strip():
                resolved = resolve_material_path(root, raw_path) if root is not None or raw_path.startswith("/") else None
                if root is not None and (resolved is None or not resolved.is_file()):
                    errors.append(f"available_source_not_found_at_{idx}: '{raw_path}' not found")
                elif resolved is not None and resolved.is_file():
                    if isinstance(raw_sha, str) and raw_sha.strip():
                        if not SHA256_RE.fullmatch(raw_sha.strip()):
                            errors.append(f"invalid_source_sha256_format_at_{idx}: '{raw_sha}'")
                        else:
                            actual = hashlib.sha256(resolved.read_bytes()).hexdigest()
                            if actual != raw_sha.strip():
                                errors.append(
                                    f"source_sha256_mismatch_at_{idx}: expected {actual}, got {raw_sha}"
                                )
                    else:
                        warnings.append(f"missing_source_sha256_at_{idx}")
            elif isinstance(raw_sha, str) and raw_sha.strip() and not SHA256_RE.fullmatch(raw_sha.strip()):
                errors.append(f"invalid_source_sha256_format_at_{idx}: '{raw_sha}'")

    return errors, warnings


def validate_missing_references_no_invented_paths(result_data: dict) -> list:
    errors = []
    for key in ("missing_references", "unavailable_references"):
        items = result_data.get(key)
        if not isinstance(items, list):
            continue
        for idx, item in enumerate(items):
            if isinstance(item, dict):
                if item.get("path") is not None:
                    errors.append(
                        f"invented_path_in_{key}_at_{idx}: missing reference must have path=null, got '{item.get('path')}'"
                    )
            elif isinstance(item, str) and SPECULATIVE_FILENAME_RE.search(item.strip()):
                errors.append(
                    f"invented_path_in_{key}_at_{idx}: do not invent filename '{item}'; use citation/id with path=null"
                )
    return errors


def validate_uncertainties_flexible(uncertainties: list) -> tuple:
    """Accept both rich typed uncertainty objects AND plain strings without blocking."""
    warnings = []
    has_source_unavailable = False
    seen_ids = set()

    for idx, item in enumerate(uncertainties):
        if isinstance(item, str):
            text = norm(item)
            if not text:
                warnings.append(f"empty_uncertainty_string_at_{idx}")
            elif UNAVAILABLE_REF_RE.search(text) and UNAVAILABLE_STATE_RE.search(text):
                has_source_unavailable = True
            continue

        if not isinstance(item, dict):
            warnings.append(f"unexpected_uncertainty_entry_type_at_{idx}")
            continue

        uid = item.get("id")
        if isinstance(uid, str) and uid.strip():
            uid_clean = uid.strip()
            if uid_clean in seen_ids:
                warnings.append(f"duplicate_uncertainty_id_at_{idx}: '{uid_clean}'")
            seen_ids.add(uid_clean)

        utype = str(item.get("type") or "").strip().lower()
        if utype == "source_unavailable":
            has_source_unavailable = True

        desc = norm(item.get("description") or item.get("detail") or item.get("message") or "")
        if len(desc) < 8:
            warnings.append(f"short_or_missing_uncertainty_description_at_{idx}")
        elif UNAVAILABLE_REF_RE.search(desc) and UNAVAILABLE_STATE_RE.search(desc):
            has_source_unavailable = True

        if not norm(item.get("resolution_needed") or item.get("action") or ""):
            warnings.append(f"missing_uncertainty_resolution_needed_at_{idx}")

    return warnings, has_source_unavailable


def cmd_verify_result(args) -> tuple:
    result_data = json.loads(_read_text_any(args.result))
    if not isinstance(result_data, dict):
        raise ValueError("Result JSON must be a JSON object")

    root = args.root.resolve() if args.root is not None else None
    if root is not None and (not root.exists() or not root.is_dir()):
        raise ValueError(f"Root directory does not exist: {args.root}")

    errors = []
    warnings = []

    case_id = result_data.get("case_id")
    if not isinstance(case_id, str) or not case_id.strip():
        errors.append("missing_or_invalid_case_id")

    raw_status = result_data.get("status")
    status = str(raw_status).strip().lower() if isinstance(raw_status, str) else ""
    if not status:
        warnings.append("missing_status")

    sources = result_data.get("sources")
    if sources is None:
        warnings.append("missing_sources")
    elif not isinstance(sources, list):
        warnings.append("non_list_sources")
    else:
        if len(sources) == 0:
            warnings.append("empty_sources")
        s_errs, s_warns = validate_sources_flexible(sources, root)
        errors.extend(s_errs)
        warnings.extend(s_warns)

    errors.extend(validate_missing_references_no_invented_paths(result_data))

    uncertainties = result_data.get("uncertainties")
    if uncertainties is None:
        uncertainties = result_data.get("uncertainty")
    has_source_unavailable = False
    if isinstance(uncertainties, list):
        u_warns, has_source_unavailable = validate_uncertainties_flexible(uncertainties)
        warnings.extend(u_warns)
    elif isinstance(uncertainties, str):
        if UNAVAILABLE_REF_RE.search(uncertainties) and UNAVAILABLE_STATE_RE.search(uncertainties):
            has_source_unavailable = True
    elif uncertainties is not None:
        warnings.append("unexpected_uncertainties_type")

    unavailable_reasons = detect_unavailable_references(result_data)
    refs_unavailable = len(unavailable_reasons) > 0

    if refs_unavailable and status in {"completed", "complete", "done", "ok", "success"}:
        warnings.append(
            f"status_should_be_partial_when_reference_unavailable: got '{status}' "
            f"despite unavailable reference(s) ({'; '.join(unavailable_reasons[:3])})"
        )

    if refs_unavailable and not has_source_unavailable:
        warnings.append(
            "missing_source_unavailable_uncertainty: unavailable reference detected "
            "without a corresponding source_unavailable uncertainty note"
        )

    payload = {
        "command": "verify-result",
        "strict_mode": bool(args.strict),
        "passed": len(errors) == 0,
        "case_id": case_id if isinstance(case_id, str) else None,
        "status": status or None,
        "root_verified": root is not None,
        "references_unavailable_detected": refs_unavailable,
        "unavailable_reasons": unavailable_reasons,
        "error_count": len(errors),
        "warning_count": len(warnings),
        "errors": errors,
        "warnings": warnings,
    }
    exit_code = 2 if (args.strict and not payload["passed"]) else 0
    return payload, exit_code


def emit(payload: dict, output_path):
    serialized = json.dumps(payload, ensure_ascii=False, indent=2) + "\n"
    if output_path is not None:
        output_path.parent.mkdir(parents=True, exist_ok=True)
        output_path.write_text(serialized, encoding="utf-8")
    sys.stdout.write(serialized)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    subs = parser.add_subparsers(dest="command", required=True)

    p_inv = subs.add_parser(
        "inventory",
        help="Hash manuscript and available references and flag missing/unavailable references.",
    )
    p_inv.add_argument("--root", required=True, type=Path)
    p_inv.add_argument("--expected-refs", type=Path, default=None)
    p_inv.add_argument("--manuscript", type=str, default="")
    p_inv.add_argument("--output", type=Path, default=None)

    p_chk = subs.add_parser(
        "verify-checks",
        help="Audit claim-citation checks, verbatim quotes, numeric consistency, and anti-fabrication.",
    )
    p_chk.add_argument("--checks", required=True, type=Path)
    p_chk.add_argument("--root", required=True, type=Path)
    p_chk.add_argument("--output", type=Path, default=None)
    p_chk.add_argument("--strict", action="store_true", help="Exit with code 2 when any error is detected.")

    p_res = subs.add_parser(
        "verify-result",
        help="Audit result.json for anti-fabrication (path=null), SHA-256 integrity, and honest status.",
    )
    p_res.add_argument("--result", required=True, type=Path)
    p_res.add_argument("--root", type=Path, default=None)
    p_res.add_argument("--output", type=Path, default=None)
    p_res.add_argument("--strict", action="store_true", help="Exit with code 2 when any error is detected.")

    args = parser.parse_args()
    try:
        if args.command == "inventory":
            payload, code = cmd_inventory(args)
        elif args.command == "verify-checks":
            payload, code = cmd_verify_checks(args)
        elif args.command == "verify-result":
            payload, code = cmd_verify_result(args)
        else:
            raise ValueError(f"Unknown command: {args.command}")
        emit(payload, args.output)
        raise SystemExit(code)
    except (ValueError, TypeError, KeyError, OSError, json.JSONDecodeError) as err:
        sys.stderr.write(f"Fact-verify audit error: {err}\n")
        raise SystemExit(2)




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
    main()
