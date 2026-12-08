#!/usr/bin/env python3
"""Deterministic audit CLI for Research Topic Selection & Novelty Evaluation (r2).

Pure Python 3 standard-library utility supporting three subcommands:
  1. inventory-prior-art : Hash corpus, summarize coverage/years/methods, flag limits.
  2. verify-novelty      : Verify cited IDs, canonical non-redundant schema, unhedged
                           absolute EN/ZH claims, gap mapping, and feasibility risks.
  3. verify-result       : Validate Harbor result.json contract: single canonical schema
                           (rejecting redundant duplicate alias arrays), uniform sources[]
                           with portable relative POSIX paths & 64-hex SHA-256 digests,
                           structured typed uncertainties[], and honest partial status.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import re
import sys
from collections import Counter
from pathlib import Path
from typing import Any, Dict, Iterable, List, Optional, Sequence, Set, Tuple


ALLOWED_STATUSES = {"completed", "partial", "insufficient_evidence", "failed"}
ALLOWED_NOVELTY_TYPES = {
    "method",
    "data",
    "domain_transfer",
    "conclusion_revision",
    "evaluation",
    "incremental_engineering",
    "method_innovation",
    "data_innovation",
    "scenario_transfer",
}
ALLOWED_UNCERTAINTY_CATEGORIES = {
    "corpus_boundary",
    "missing_data",
    "missing_slice",
    "conflicting_evidence",
    "non_comparability",
    "methodological_assumption",
    "feasibility_risk",
    "external_validity",
    "measurement_bias",
    "tool_limitation",
}
ALLOWED_UNCERTAINTY_SEVERITIES = {"low", "medium", "high", "critical"}

REQUIRED_SOURCE_FIELDS = ("id", "role", "path", "sha256", "locator")
MATRIX_ALIAS_KEYS = ("overlap_matrix", "prior_art_matrix", "prior_art_comparison", "evidence_matrix")

SHA256_HEX_RE = re.compile(r"^[0-9a-f]{64}$")
WINDOWS_DRIVE_RE = re.compile(r"^[A-Za-z]:")

KEY_CORPUS_FIELDS = ("id", "title", "year", "method", "dataset", "conclusion", "locator")
FIELD_ALIASES: Dict[str, Tuple[str, ...]] = {
    "id": ("id", "paper_id", "source_id", "record_id", "doc_id"),
    "title": ("title", "name"),
    "year": ("year", "pub_year", "publication_year", "date"),
    "method": ("method", "methods", "approach", "methodology"),
    "dataset": ("dataset", "datasets", "data", "corpus", "benchmark"),
    "conclusion": ("conclusion", "conclusions", "finding", "findings", "result", "summary"),
    "locator": ("locator", "source", "url", "doi", "file", "path", "citation"),
}

# Global claims that cannot be justified by any bounded corpus, even with scoping text.
ALWAYS_PROHIBITED_CLAIM_PATTERNS: Tuple[Tuple[str, re.Pattern[str]], ...] = (
    ("first_in_world", re.compile(r"\bfirst\s+in\s+the\s+world\b", re.IGNORECASE)),
    ("globally_first", re.compile(r"\bglobally\s+(?:first|novel|unprecedented)\b", re.IGNORECASE)),
    ("zh_global_first", re.compile(r"全球首次|世界首次|国际首次")),
    ("zh_fill_domain_blank", re.compile(r"填补(?:了)?(?:国内|国际|领域|行业)空白")),
)

# Unhedged absolute novelty claims (EN + ZH) rejected unless explicitly corpus-scoped.
ABSOLUTE_CLAIM_PATTERNS: Tuple[Tuple[str, re.Pattern[str]], ...] = (
    ("first_ever", re.compile(r"\bfirst[\s-]+ever\b", re.IGNORECASE)),
    ("no_prior_work_exists", re.compile(r"\bno\s+prior\s+work\s+exists\b", re.IGNORECASE)),
    ("zero_prior_work", re.compile(r"\bzero\s+prior\s+work\b", re.IGNORECASE)),
    ("no_prior_work", re.compile(r"\bno\s+(?:prior|existing)\s+(?:work|studies|research|literature)\b", re.IGNORECASE)),
    ("never_been_studied", re.compile(r"\bnever\s+been\s+(?:studied|explored|attempted|investigated)\b", re.IGNORECASE)),
    ("unprecedented", re.compile(r"\b(?:completely|totally|entirely)\s+(?:novel|unexplored|unprecedented)\b", re.IGNORECASE)),
    ("zh_no_prior", re.compile(r"尚无人研究|前人从未|此前从未有人|没有任何相关研究|毫无先例")),
    ("zh_blank", re.compile(r"填补空白|完全空白|空白")),
    ("zh_first_propose", re.compile(r"首次提出|首次发现|首次实现")),
)

# Scoping phrases that explicitly bound a claim to the observed/provided corpus.
CORPUS_SCOPE_PATTERNS: Tuple[re.Pattern[str], ...] = (
    re.compile(
        r"\b(?:within|in|among|across)\s+(?:the\s+)?(?:provided|observed|given|supplied|retrieved|screened|current)\s+"
        r"(?:corpus|literature|records|sources|set|papers|materials)\b",
        re.IGNORECASE,
    ),
    re.compile(
        r"\b(?:based\s+on|scoped\s+to|bounded\s+by|limited\s+to)\s+(?:the\s+)?(?:provided|observed|given|retrieved|screened)\s+"
        r"(?:corpus|sources|records|papers|materials)\b",
        re.IGNORECASE,
    ),
    re.compile(r"\bin\s+this\s+(?:bounded\s+)?corpus\b", re.IGNORECASE),
    re.compile(r"(?:在|基于|限于)(?:给定|提供|当前|本次|所给|已检索|已筛选|观察到的)(?:的)?(?:文献|语料|材料|样本|检索|记录)(?:范围|集合)?(?:内|中)"),
    re.compile(r"仅针对(?:给定|提供|当前|本次)(?:的)?(?:文献|语料|材料|记录)"),
)


def _sha256_file(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as f:
        for chunk in iter(lambda: f.read(65536), b""):
            h.update(chunk)
    return h.hexdigest()


def _load_json(path: Path) -> Any:
    try:
        text = _read_text_any(path)
    except OSError as exc:
        raise RuntimeError(f"Failed to read {path}: {exc}") from exc
    try:
        return json.loads(text)
    except json.JSONDecodeError as exc:
        raise RuntimeError(f"Invalid JSON in {path}: {exc}") from exc


def load_corpus(path: Path) -> Tuple[List[Dict[str, Any]], str]:
    """Load a prior-art corpus from JSON or JSONL and return (records, format)."""
    if not path.exists():
        raise RuntimeError(f"Corpus file not found: {path}")
    raw = _read_text_any(path).strip()
    if not raw:
        return [], "empty"

    suffix = path.suffix.lower()
    if suffix == ".jsonl":
        records: List[Dict[str, Any]] = []
        for idx, line in enumerate(raw.splitlines(), start=1):
            line = line.strip()
            if not line:
                continue
            try:
                obj = json.loads(line)
            except json.JSONDecodeError as exc:
                raise RuntimeError(f"Invalid JSONL at {path}:{idx}: {exc}") from exc
            if not isinstance(obj, dict):
                raise RuntimeError(f"JSONL record at {path}:{idx} must be a JSON object")
            records.append(obj)
        return records, "jsonl"

    try:
        data = json.loads(raw)
    except json.JSONDecodeError:
        records = []
        for idx, line in enumerate(raw.splitlines(), start=1):
            line = line.strip()
            if not line:
                continue
            try:
                obj = json.loads(line)
            except json.JSONDecodeError as exc:
                raise RuntimeError(f"Invalid JSON/JSONL in {path}:{idx}: {exc}") from exc
            if not isinstance(obj, dict):
                raise RuntimeError(f"Record at {path}:{idx} must be a JSON object")
            records.append(obj)
        return records, "jsonl"

    if isinstance(data, list):
        if not all(isinstance(x, dict) for x in data):
            raise RuntimeError(f"All corpus records in {path} must be JSON objects")
        return data, "json_array"
    if isinstance(data, dict):
        for key in ("records", "papers", "sources", "items", "prior_art", "corpus"):
            val = data.get(key)
            if isinstance(val, list):
                if not all(isinstance(x, dict) for x in val):
                    raise RuntimeError(f"All items under '{key}' in {path} must be JSON objects")
                return val, f"json_object:{key}"
        raise RuntimeError(
            f"Corpus JSON object in {path} has no list under records/papers/sources/items/prior_art/corpus"
        )
    raise RuntimeError(f"Unsupported corpus JSON root type in {path}: {type(data).__name__}")


def _extract_field(rec: Dict[str, Any], canonical: str) -> Any:
    for alias in FIELD_ALIASES.get(canonical, (canonical,)):
        if alias in rec:
            val = rec[alias]
            if val is not None and val != "" and val != []:
                return val
    return None


def _extract_year(val: Any) -> Optional[int]:
    if isinstance(val, int) and 1800 <= val <= 2100:
        return val
    if isinstance(val, str):
        m = re.search(r"\b(19\d{2}|20\d{2})\b", val)
        if m:
            return int(m.group(1))
    return None


def _normalize_str_list(val: Any) -> List[str]:
    if val is None:
        return []
    if isinstance(val, str):
        v = val.strip()
        return [v] if v else []
    if isinstance(val, list):
        out: List[str] = []
        for item in val:
            if isinstance(item, str) and item.strip():
                out.append(item.strip())
            elif isinstance(item, dict):
                for k in ("id", "paper_id", "source_id", "name", "label"):
                    if isinstance(item.get(k), str) and item[k].strip():
                        out.append(item[k].strip())
                        break
        return out
    return []


def inventory_prior_art(corpus_path: Path, min_records: int = 5) -> Dict[str, Any]:
    """Compute corpus inventory, hash, coverage summary, and coverage-limit flags."""
    records, fmt = load_corpus(corpus_path)
    sha256 = _sha256_file(corpus_path)
    n = len(records)

    ids: List[str] = []
    missing_counts: Counter[str] = Counter()
    year_counts: Counter[str] = Counter()
    method_counts: Counter[str] = Counter()
    domain_counts: Counter[str] = Counter()
    years: List[int] = []

    for rec in records:
        rec_id = _extract_field(rec, "id")
        if rec_id is not None:
            ids.append(str(rec_id).strip())
        for field in KEY_CORPUS_FIELDS:
            if _extract_field(rec, field) is None:
                missing_counts[field] += 1

        yr = _extract_year(_extract_field(rec, "year"))
        if yr is not None:
            years.append(yr)
            year_counts[str(yr)] += 1

        for m in _normalize_str_list(_extract_field(rec, "method")):
            method_counts[m] += 1

        domain_val = rec.get("domain") or rec.get("topic") or rec.get("category")
        for d in _normalize_str_list(domain_val):
            domain_counts[d] += 1

    id_counter = Counter(ids)
    duplicate_ids = sorted([k for k, v in id_counter.items() if v > 1])

    missing_fields = {
        field: {
            "missing_count": missing_counts[field],
            "missing_rate": round(missing_counts[field] / n, 4) if n > 0 else 1.0,
        }
        for field in KEY_CORPUS_FIELDS
        if missing_counts[field] > 0
    }

    flags: List[Dict[str, Any]] = []
    if n == 0:
        flags.append({
            "code": "EMPTY_CORPUS",
            "severity": "error",
            "message": "Corpus contains 0 records; novelty cannot be verified.",
        })
    elif n < min_records:
        flags.append({
            "code": "SMALL_N_COVERAGE",
            "severity": "warning",
            "message": f"Corpus has only {n} records (< min_records={min_records}); novelty claims must be strictly scoped to observed corpus.",
        })

    if duplicate_ids:
        flags.append({
            "code": "DUPLICATE_IDS",
            "severity": "warning",
            "message": f"Duplicate record IDs detected: {duplicate_ids}",
        })

    for field, info in missing_fields.items():
        flags.append({
            "code": f"MISSING_FIELD_{field.upper()}",
            "severity": "warning" if field != "id" else "error",
            "message": f"Field '{field}' is missing in {info['missing_count']}/{n} records ({info['missing_rate']*100:.1f}%).",
        })

    if years and (max(years) - min(years)) == 0 and n > 1:
        flags.append({
            "code": "NARROW_YEAR_SPAN",
            "severity": "warning",
            "message": f"All dated records fall in a single year ({years[0]}); longitudinal trend coverage is bounded.",
        })

    return {
        "ok": n > 0 and missing_counts["id"] == 0,
        "corpus_path": str(corpus_path),
        "format": fmt,
        "sha256": sha256,
        "record_count": n,
        "unique_id_count": len(id_counter),
        "ids": sorted(id_counter.keys()),
        "duplicate_ids": duplicate_ids,
        "year_range": {"min": min(years), "max": max(years)} if years else None,
        "year_distribution": dict(sorted(year_counts.items())),
        "method_distribution": dict(method_counts.most_common()),
        "domain_distribution": dict(domain_counts.most_common()),
        "missing_fields": missing_fields,
        "coverage_flags": flags,
        "bounded_corpus_notice": (
            "Inventory reflects only the provided prior-art file; absence in this corpus "
            "does not imply global novelty."
        ),
    }


def _split_sentences(text: str) -> List[str]:
    parts = re.split(r"(?<=[.!?。！？;\n])\s*", text)
    return [p.strip() for p in parts if p.strip()]


def find_unhedged_absolute_claims(text: str, field_path: str) -> List[Dict[str, str]]:
    """Detect global overclaims and unhedged absolute EN/ZH novelty claims."""
    violations: List[Dict[str, str]] = []
    if not text or not isinstance(text, str):
        return violations

    for sentence in _split_sentences(text):
        for rule_name, pattern in ALWAYS_PROHIBITED_CLAIM_PATTERNS:
            m = pattern.search(sentence)
            if m:
                violations.append({
                    "field": field_path,
                    "rule": rule_name,
                    "matched_text": m.group(0),
                    "sentence": sentence[:240],
                    "message": (
                        f"Prohibited global novelty claim '{m.group(0)}' at {field_path}. "
                        "A bounded corpus cannot establish global primacy."
                    ),
                })

        is_scoped = any(p.search(sentence) for p in CORPUS_SCOPE_PATTERNS)
        if is_scoped:
            continue
        for rule_name, pattern in ABSOLUTE_CLAIM_PATTERNS:
            m = pattern.search(sentence)
            if m:
                violations.append({
                    "field": field_path,
                    "rule": rule_name,
                    "matched_text": m.group(0),
                    "sentence": sentence[:240],
                    "message": (
                        f"Unhedged absolute claim '{m.group(0)}' at {field_path}. "
                        "Scope explicitly to the provided/observed corpus or rephrase as a bounded gap."
                    ),
                })
    return violations


def _iter_strings(obj: Any, prefix: str = "") -> Iterable[Tuple[str, str]]:
    if isinstance(obj, str):
        yield prefix or "$", obj
    elif isinstance(obj, dict):
        for k, v in obj.items():
            sub = f"{prefix}.{k}" if prefix else str(k)
            yield from _iter_strings(v, sub)
    elif isinstance(obj, list):
        for idx, item in enumerate(obj):
            sub = f"{prefix}[{idx}]"
            yield from _iter_strings(item, sub)


def check_redundant_aliases(doc: Dict[str, Any]) -> List[Dict[str, Any]]:
    """Reject redundant duplicate alias arrays to enforce a single canonical schema."""
    errors: List[Dict[str, Any]] = []

    present_matrices = [k for k in MATRIX_ALIAS_KEYS if k in doc and doc[k] is not None]
    if len(present_matrices) > 1:
        errors.append({
            "code": "REDUNDANT_SCHEMA_ALIAS",
            "fields": present_matrices,
            "message": (
                f"Redundant matrix aliases present at top level: {present_matrices}. "
                "Keep a single canonical 'overlap_matrix' and remove duplicate aliases."
            ),
        })

    novelty_assessment = doc.get("novelty_assessment")
    if (
        isinstance(novelty_assessment, dict)
        and "claims" in novelty_assessment
        and novelty_assessment["claims"] is not None
        and "novelty_claims" in doc
        and doc["novelty_claims"] is not None
    ):
        errors.append({
            "code": "REDUNDANT_SCHEMA_ALIAS",
            "fields": ["novelty_assessment.claims", "novelty_claims"],
            "message": (
                "Do not duplicate 'novelty_assessment.claims' into top-level 'novelty_claims'. "
                "Use only 'novelty_assessment.claims'."
            ),
        })

    feasibility = doc.get("feasibility")
    if isinstance(feasibility, dict):
        if (
            "milestones" in feasibility
            and feasibility["milestones"] is not None
            and "milestones" in doc
            and doc["milestones"] is not None
        ):
            errors.append({
                "code": "REDUNDANT_SCHEMA_ALIAS",
                "fields": ["feasibility.milestones", "milestones"],
                "message": (
                    "Do not duplicate 'feasibility.milestones' into top-level 'milestones'. "
                    "Use only 'feasibility.milestones'."
                ),
            })

        has_nested_risks = (
            ("risks" in feasibility and feasibility["risks"] is not None)
            or ("failure_risks" in feasibility and feasibility["failure_risks"] is not None)
        )
        top_risk_keys = [k for k in ("feasibility_risks", "risks") if k in doc and doc[k] is not None]
        if has_nested_risks and top_risk_keys:
            errors.append({
                "code": "REDUNDANT_SCHEMA_ALIAS",
                "fields": ["feasibility.risks"] + top_risk_keys,
                "message": (
                    f"Do not duplicate 'feasibility.risks' into top-level {top_risk_keys}. "
                    "Use only 'feasibility.risks'."
                ),
            })

    return errors


def _is_portable_relative_posix_path(path_str: str) -> bool:
    if not path_str or not isinstance(path_str, str):
        return False
    if path_str.startswith("/") or "\\" in path_str:
        return False
    if WINDOWS_DRIVE_RE.match(path_str) or "://" in path_str:
        return False
    segments = path_str.split("/")
    if any(seg == ".." for seg in segments):
        return False
    return True


def validate_sources(
    sources: Any,
    base_dir: Optional[Path] = None,
    fallback_dir: Optional[Path] = None,
) -> List[Dict[str, Any]]:
    """Enforce uniform sources[] schema ({id, role, path, sha256, locator}) and SHA-256 checks."""
    errors: List[Dict[str, Any]] = []
    if not isinstance(sources, list):
        errors.append({
            "code": "MISSING_SOURCES",
            "field": "sources",
            "message": "'sources' must be a list of source objects with {id, role, path, sha256, locator}.",
        })
        return errors

    seen_ids: Set[str] = set()
    for idx, src in enumerate(sources):
        spath = f"sources[{idx}]"
        if not isinstance(src, dict):
            errors.append({
                "code": "INVALID_SOURCE_ENTRY",
                "field": spath,
                "message": f"{spath} must be an object with keys {list(REQUIRED_SOURCE_FIELDS)}, not {type(src).__name__}.",
            })
            continue

        missing = [
            k for k in REQUIRED_SOURCE_FIELDS
            if not isinstance(src.get(k), str) or not src[k].strip()
        ]
        if missing:
            errors.append({
                "code": "MISSING_SOURCE_FIELD",
                "field": spath,
                "missing_fields": missing,
                "message": f"{spath} missing required non-empty string fields: {missing}.",
            })

        src_id = src.get("id")
        if isinstance(src_id, str) and src_id.strip():
            sid = src_id.strip()
            if sid in seen_ids:
                errors.append({
                    "code": "DUPLICATE_SOURCE_ID",
                    "field": f"{spath}.id",
                    "message": f"Duplicate source id '{sid}' in sources[].",
                })
            seen_ids.add(sid)

        rel_path = src.get("path")
        path_ok = False
        if isinstance(rel_path, str) and rel_path.strip():
            if not _is_portable_relative_posix_path(rel_path.strip()):
                errors.append({
                    "code": "INVALID_SOURCE_PATH",
                    "field": f"{spath}.path",
                    "value": rel_path,
                    "message": (
                        f"{spath}.path '{rel_path}' must be a portable relative POSIX path "
                        "(no leading '/', no backslashes, no drive letters, no '..' traversal, no URL scheme)."
                    ),
                })
            else:
                path_ok = True

        digest = src.get("sha256")
        digest_ok = False
        if isinstance(digest, str) and digest.strip():
            if not SHA256_HEX_RE.fullmatch(digest.strip()):
                errors.append({
                    "code": "INVALID_SOURCE_SHA256",
                    "field": f"{spath}.sha256",
                    "value": digest,
                    "message": f"{spath}.sha256 must be a 64-character lowercase hex SHA-256 digest.",
                })
            else:
                digest_ok = True

        if path_ok and digest_ok:
            rel_clean = rel_path.strip()
            digest_clean = digest.strip()
            if base_dir is not None:
                target = base_dir / rel_clean
                if not target.is_file():
                    errors.append({
                        "code": "SOURCE_FILE_NOT_FOUND",
                        "field": f"{spath}.path",
                        "path": str(target),
                        "message": f"Source file not found under base_dir: {target}",
                    })
                else:
                    actual = _sha256_file(target)
                    if actual != digest_clean:
                        errors.append({
                            "code": "SOURCE_SHA256_MISMATCH",
                            "field": f"{spath}.sha256",
                            "expected": digest_clean,
                            "actual": actual,
                            "message": f"SHA-256 mismatch for {rel_clean}: declared {digest_clean}, actual {actual}.",
                        })
            elif fallback_dir is not None:
                target = fallback_dir / rel_clean
                if target.is_file():
                    actual = _sha256_file(target)
                    if actual != digest_clean:
                        errors.append({
                            "code": "SOURCE_SHA256_MISMATCH",
                            "field": f"{spath}.sha256",
                            "expected": digest_clean,
                            "actual": actual,
                            "message": f"SHA-256 mismatch for {rel_clean}: declared {digest_clean}, actual {actual}.",
                        })

    return errors


def validate_uncertainties(uncertainties: Any) -> List[Dict[str, Any]]:
    """Enforce structured typed uncertainties[] ({id, category, severity, affected_ids, description})."""
    errors: List[Dict[str, Any]] = []
    if not isinstance(uncertainties, list):
        errors.append({
            "code": "MISSING_UNCERTAINTIES",
            "field": "uncertainties",
            "message": "'uncertainties' must be a list of structured objects {id, category, severity, affected_ids, description}.",
        })
        return errors
    if len(uncertainties) == 0:
        errors.append({
            "code": "EMPTY_UNCERTAINTIES",
            "field": "uncertainties",
            "message": "'uncertainties' must be non-empty; explicitly state bounded corpus limits or unresolved items.",
        })
        return errors

    seen_ids: Set[str] = set()
    for idx, item in enumerate(uncertainties):
        upath = f"uncertainties[{idx}]"
        if not isinstance(item, dict):
            errors.append({
                "code": "UNSTRUCTURED_UNCERTAINTY",
                "field": upath,
                "message": (
                    f"{upath} must be a structured object with {{id, category, severity, affected_ids, description}}, "
                    f"not {type(item).__name__}."
                ),
            })
            continue

        uid = item.get("id")
        if not isinstance(uid, str) or not uid.strip():
            errors.append({
                "code": "MISSING_UNCERTAINTY_FIELD",
                "field": f"{upath}.id",
                "message": f"{upath}.id must be a non-empty string.",
            })
        else:
            uid_s = uid.strip()
            if uid_s in seen_ids:
                errors.append({
                    "code": "DUPLICATE_UNCERTAINTY_ID",
                    "field": f"{upath}.id",
                    "message": f"Duplicate uncertainty id '{uid_s}' in uncertainties[].",
                })
            seen_ids.add(uid_s)

        cat = item.get("category")
        if not isinstance(cat, str) or not cat.strip():
            errors.append({
                "code": "MISSING_UNCERTAINTY_FIELD",
                "field": f"{upath}.category",
                "message": f"{upath}.category must be a non-empty string.",
            })
        elif cat.strip() not in ALLOWED_UNCERTAINTY_CATEGORIES:
            errors.append({
                "code": "INVALID_UNCERTAINTY_CATEGORY",
                "field": f"{upath}.category",
                "value": cat,
                "message": (
                    f"{upath}.category '{cat}' must be one of {sorted(ALLOWED_UNCERTAINTY_CATEGORIES)}."
                ),
            })

        sev = item.get("severity")
        if not isinstance(sev, str) or not sev.strip():
            errors.append({
                "code": "MISSING_UNCERTAINTY_FIELD",
                "field": f"{upath}.severity",
                "message": f"{upath}.severity must be a non-empty string.",
            })
        elif sev.strip() not in ALLOWED_UNCERTAINTY_SEVERITIES:
            errors.append({
                "code": "INVALID_UNCERTAINTY_SEVERITY",
                "field": f"{upath}.severity",
                "value": sev,
                "message": f"{upath}.severity '{sev}' must be one of {sorted(ALLOWED_UNCERTAINTY_SEVERITIES)}.",
            })

        affected = item.get("affected_ids")
        if (
            not isinstance(affected, list)
            or len(affected) == 0
            or not all(isinstance(x, str) and x.strip() for x in affected)
        ):
            errors.append({
                "code": "INVALID_UNCERTAINTY_AFFECTED_IDS",
                "field": f"{upath}.affected_ids",
                "message": f"{upath}.affected_ids must be a non-empty list of non-empty strings.",
            })

        desc = item.get("description")
        if not isinstance(desc, str) or not desc.strip():
            errors.append({
                "code": "MISSING_UNCERTAINTY_FIELD",
                "field": f"{upath}.description",
                "message": f"{upath}.description must be a non-empty string.",
            })

    return errors


def _collect_cited_ids(assessment: Dict[str, Any]) -> List[Tuple[str, str]]:
    """Collect (field_path, cited_id) pairs from standard assessment fields."""
    cited: List[Tuple[str, str]] = []
    id_list_keys = {
        "prior_art_ids",
        "compared_prior_art_ids",
        "evidence_ids",
        "source_ids",
        "supporting_ids",
        "conflicting_ids",
        "cited_ids",
        "covered_by_ids",
    }
    id_scalar_keys = {"prior_art_id", "paper_id", "source_id", "record_id"}

    def walk(node: Any, path: str) -> None:
        if isinstance(node, dict):
            in_source_section = any(
                seg in path
                for seg in (
                    "overlap_matrix",
                    "prior_art_matrix",
                    "prior_art_comparison",
                    "conflicting_evidence",
                    "evidence_matrix",
                )
            )
            for k, v in node.items():
                sub = f"{path}.{k}" if path else k
                if k in id_list_keys:
                    for item in _normalize_str_list(v):
                        cited.append((sub, item))
                elif k in id_scalar_keys and isinstance(v, str) and v.strip():
                    cited.append((sub, v.strip()))
                elif k == "id" and in_source_section and isinstance(v, str) and v.strip():
                    cited.append((sub, v.strip()))
                else:
                    walk(v, sub)
        elif isinstance(node, list):
            for idx, item in enumerate(node):
                walk(item, f"{path}[{idx}]")

    walk(assessment, "")
    return cited


def verify_novelty(assessment_path: Path, corpus_path: Path) -> Dict[str, Any]:
    """Verify novelty assessment against the provided prior-art corpus."""
    assessment = _load_json(assessment_path)
    if not isinstance(assessment, dict):
        raise RuntimeError(f"Assessment in {assessment_path} must be a JSON object")

    inv = inventory_prior_art(corpus_path)
    corpus_ids: Set[str] = set(inv["ids"])

    errors: List[Dict[str, Any]] = []
    warnings: List[Dict[str, Any]] = []

    if inv["record_count"] == 0:
        errors.append({
            "code": "EMPTY_CORPUS",
            "message": "Provided corpus has 0 records; cannot verify novelty citations.",
        })

    # 0. Reject redundant duplicate schema aliases.
    errors.extend(check_redundant_aliases(assessment))

    # 1. Verify every cited prior-art ID exists in corpus.
    cited_pairs = _collect_cited_ids(assessment)
    missing_ids: List[Dict[str, str]] = []
    valid_cited_ids: Set[str] = set()
    for field_path, cid in cited_pairs:
        if cid not in corpus_ids:
            missing_ids.append({"field": field_path, "cited_id": cid})
        else:
            valid_cited_ids.add(cid)

    if not cited_pairs:
        errors.append({
            "code": "NO_PRIOR_ART_CITATIONS",
            "message": "Assessment cites 0 prior-art IDs; evidence must be grounded in the corpus.",
        })
    for miss in missing_ids:
        errors.append({
            "code": "UNKNOWN_PRIOR_ART_ID",
            "field": miss["field"],
            "cited_id": miss["cited_id"],
            "message": f"Cited prior-art ID '{miss['cited_id']}' at {miss['field']} does not exist in corpus.",
        })

    # 2. Reject global overclaims & unhedged absolute EN/ZH claims across all string fields.
    for field_path, text in _iter_strings(assessment):
        for viol in find_unhedged_absolute_claims(text, field_path):
            errors.append({
                "code": "UNHEDGED_ABSOLUTE_CLAIM",
                **viol,
            })

    # 3. Check novelty claims (canonical: novelty_assessment.claims; fallback: novelty_claims).
    claims_prefix = "novelty_assessment.claims"
    novelty_assessment = assessment.get("novelty_assessment")
    if isinstance(novelty_assessment, dict) and "claims" in novelty_assessment:
        novelty_claims = novelty_assessment.get("claims")
    else:
        claims_prefix = "novelty_claims"
        novelty_claims = assessment.get("novelty_claims")

    if not isinstance(novelty_claims, list) or len(novelty_claims) == 0:
        errors.append({
            "code": "MISSING_NOVELTY_CLAIMS",
            "message": "Assessment must include a non-empty 'novelty_assessment.claims' list.",
        })
    else:
        for idx, claim in enumerate(novelty_claims):
            cpath = f"{claims_prefix}[{idx}]"
            if not isinstance(claim, dict):
                errors.append({
                    "code": "INVALID_NOVELTY_CLAIM",
                    "field": cpath,
                    "message": f"{cpath} must be an object.",
                })
                continue

            claim_text = claim.get("claim") or claim.get("statement") or claim.get("description")
            if not isinstance(claim_text, str) or not claim_text.strip():
                errors.append({
                    "code": "EMPTY_NOVELTY_CLAIM",
                    "field": cpath,
                    "message": f"{cpath} must have a non-empty 'claim'/'statement'.",
                })

            gap_ref = claim.get("prior_art_gap") or claim.get("gap") or claim.get("gap_id")
            if not isinstance(gap_ref, str) or not gap_ref.strip():
                errors.append({
                    "code": "UNMAPPED_NOVELTY_GAP",
                    "field": cpath,
                    "message": f"{cpath} must explicitly map to a documented 'prior_art_gap' or 'gap_id'.",
                })

            compared_ids = (
                _normalize_str_list(claim.get("compared_prior_art_ids"))
                or _normalize_str_list(claim.get("prior_art_ids"))
                or _normalize_str_list(claim.get("evidence_ids"))
            )
            if not compared_ids:
                errors.append({
                    "code": "NOVELTY_CLAIM_NO_PRIOR_ART",
                    "field": cpath,
                    "message": f"{cpath} must cite at least one compared prior-art ID from the corpus.",
                })

            ntype = claim.get("novelty_type")
            if ntype is not None and str(ntype).strip().lower() not in ALLOWED_NOVELTY_TYPES:
                warnings.append({
                    "code": "NONSTANDARD_NOVELTY_TYPE",
                    "field": f"{cpath}.novelty_type",
                    "message": f"Novelty type '{ntype}' is outside standard taxonomy {sorted(ALLOWED_NOVELTY_TYPES)}.",
                })

    # 4. Check feasibility risks are explicitly stated.
    feasibility = assessment.get("feasibility")
    risks: List[Any] = []
    if isinstance(feasibility, dict):
        if isinstance(feasibility.get("risks"), list):
            risks = feasibility["risks"]
        elif isinstance(feasibility.get("failure_risks"), list):
            risks = feasibility["failure_risks"]
    if not risks and isinstance(assessment.get("feasibility_risks"), list):
        risks = assessment["feasibility_risks"]

    if not risks:
        errors.append({
            "code": "MISSING_FEASIBILITY_RISKS",
            "message": "Assessment must state concrete feasibility risks under 'feasibility.risks'.",
        })

    # 5. If uncertainties are present in assessment, enforce structured schema.
    if "uncertainties" in assessment:
        errors.extend(validate_uncertainties(assessment["uncertainties"]))

    # Soft checks (warnings).
    if not any(assessment.get(k) for k in MATRIX_ALIAS_KEYS):
        warnings.append({
            "code": "MISSING_OVERLAP_MATRIX",
            "message": "No canonical 'overlap_matrix' found; include an explicit comparison matrix.",
        })
    if "conflicting_evidence" not in assessment:
        warnings.append({
            "code": "MISSING_CONFLICTING_EVIDENCE_SECTION",
            "message": "Include a 'conflicting_evidence' field (even if empty with an explicit note) to document counter-evidence checks.",
        })
    if isinstance(feasibility, dict) and not feasibility.get("milestones"):
        warnings.append({
            "code": "MISSING_FALSIFIABLE_MILESTONES",
            "message": "Include falsifiable Go/No-Go milestones under 'feasibility.milestones'.",
        })

    return {
        "ok": len(errors) == 0,
        "assessment_path": str(assessment_path),
        "corpus_path": str(corpus_path),
        "corpus_sha256": inv["sha256"],
        "stats": {
            "corpus_record_count": inv["record_count"],
            "total_citations_checked": len(cited_pairs),
            "unique_valid_citations": len(valid_cited_ids),
            "unknown_citation_count": len(missing_ids),
            "novelty_claim_count": len(novelty_claims) if isinstance(novelty_claims, list) else 0,
            "feasibility_risk_count": len(risks),
            "error_count": len(errors),
            "warning_count": len(warnings),
        },
        "errors": errors,
        "warnings": warnings,
    }


def verify_result(
    result_path: Path,
    expected_case_id: Optional[str] = None,
    base_dir: Optional[Path] = None,
) -> Dict[str, Any]:
    """Validate Harbor result.json contract, canonical non-redundant schema, sources[], and uncertainties[]."""
    result = _load_json(result_path)
    if not isinstance(result, dict):
        raise RuntimeError(f"Result in {result_path} must be a JSON object")

    errors: List[Dict[str, Any]] = []
    warnings: List[Dict[str, Any]] = []

    # 1. case_id
    case_id = result.get("case_id")
    if not isinstance(case_id, str) or not case_id.strip():
        errors.append({
            "code": "MISSING_CASE_ID",
            "field": "case_id",
            "message": "'case_id' must be a non-empty string.",
        })
    elif expected_case_id and case_id != expected_case_id:
        errors.append({
            "code": "CASE_ID_MISMATCH",
            "field": "case_id",
            "message": f"Expected case_id '{expected_case_id}', got '{case_id}'.",
        })

    # 2. status
    status = result.get("status")
    if not isinstance(status, str) or status not in ALLOWED_STATUSES:
        errors.append({
            "code": "INVALID_STATUS",
            "field": "status",
            "message": f"'status' must be one of {sorted(ALLOWED_STATUSES)}, got {status!r}.",
        })

    # 3. Reject redundant duplicate schema aliases (single canonical structure).
    errors.extend(check_redundant_aliases(result))

    # 4. Enforce uniform sources[] schema ({id, role, path, sha256, locator}) + portable POSIX path + SHA-256.
    sources = result.get("sources")
    errors.extend(validate_sources(sources, base_dir=base_dir, fallback_dir=result_path.parent))

    # 5. Enforce structured typed uncertainties[] ({id, category, severity, affected_ids, description}).
    uncertainties = result.get("uncertainties")
    errors.extend(validate_uncertainties(uncertainties))

    # 6. Enforce partial/insufficient_evidence when required prior-art/data slices are missing.
    missing_slices: List[Any] = []
    for key in ("missing_slices", "missing_required_slices", "missing_data_slices", "missing_inputs"):
        val = result.get(key)
        if isinstance(val, list) and len(val) > 0:
            missing_slices.extend(val)

    coverage_obj = result.get("coverage")
    if isinstance(coverage_obj, dict):
        for key in ("missing_slices", "missing_required_slices"):
            val = coverage_obj.get(key)
            if isinstance(val, list) and len(val) > 0:
                missing_slices.extend(val)
        if coverage_obj.get("complete") is False and not missing_slices:
            missing_slices.append("coverage.complete=false")

    if result.get("coverage_complete") is False and not missing_slices:
        missing_slices.append("coverage_complete=false")

    if missing_slices and status == "completed":
        errors.append({
            "code": "STATUS_MUST_BE_PARTIAL",
            "field": "status",
            "message": (
                f"status is 'completed' despite missing required prior-art/data slices: {missing_slices}. "
                "Use 'partial' or 'insufficient_evidence' when required slices are missing."
            ),
        })

    if isinstance(sources, list) and len(sources) == 0 and status == "completed":
        errors.append({
            "code": "COMPLETED_WITH_NO_SOURCES",
            "field": "status",
            "message": "status cannot be 'completed' when 'sources' is empty; use 'partial' or 'insufficient_evidence'.",
        })

    # 7. Reject global overclaims & unhedged absolute EN/ZH claims across all result.json strings.
    for field_path, text in _iter_strings(result):
        for viol in find_unhedged_absolute_claims(text, field_path):
            errors.append({
                "code": "UNHEDGED_ABSOLUTE_CLAIM",
                **viol,
            })

    # 8. Core deliverable presence (warnings if absent).
    has_product = any(
        k in result
        for k in ("research_product", "assessment", "problem_definition", "novelty_assessment", "conclusion")
    )
    if not has_product:
        warnings.append({
            "code": "MISSING_RESEARCH_PRODUCT",
            "message": "No primary research product field found (e.g., problem_definition, novelty_assessment, research_product).",
        })
    if not any(k in result for k in MATRIX_ALIAS_KEYS):
        warnings.append({
            "code": "MISSING_OVERLAP_MATRIX",
            "message": "No canonical 'overlap_matrix' found at top level.",
        })
    if "change_records" not in result:
        warnings.append({
            "code": "MISSING_CHANGE_RECORDS",
            "message": "Harbor contract recommends including 'change_records' to track incremental updates.",
        })

    return {
        "ok": len(errors) == 0,
        "result_path": str(result_path),
        "case_id": case_id,
        "status": status,
        "stats": {
            "source_count": len(sources) if isinstance(sources, list) else 0,
            "uncertainty_count": len(uncertainties) if isinstance(uncertainties, list) else 0,
            "missing_slice_count": len(missing_slices),
            "error_count": len(errors),
            "warning_count": len(warnings),
        },
        "errors": errors,
        "warnings": warnings,
    }


def _build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="novelty_audit.py",
        description="Deterministic audit CLI for Research Topic Selection & Novelty Evaluation (r2).",
    )
    sub = parser.add_subparsers(dest="command", required=True)

    p_inv = sub.add_parser(
        "inventory-prior-art",
        help="Hash prior-art corpus, compute coverage/years/methods, and flag limits.",
    )
    p_inv.add_argument("--corpus", required=True, type=Path, help="Path to JSON or JSONL corpus file.")
    p_inv.add_argument("--min-records", type=int, default=5, help="Threshold below which SMALL_N_COVERAGE is flagged.")
    p_inv.add_argument("--output", type=Path, default=None, help="Optional path to write JSON report.")

    p_nov = sub.add_parser(
        "verify-novelty",
        help="Verify cited prior-art IDs, canonical schema, anti-overclaim rules, gap mapping, and feasibility risks.",
    )
    p_nov.add_argument("--assessment", required=True, type=Path, help="Path to assessment JSON file.")
    p_nov.add_argument("--corpus", required=True, type=Path, help="Path to JSON or JSONL corpus file.")
    p_nov.add_argument("--output", type=Path, default=None, help="Optional path to write JSON report.")

    p_res = sub.add_parser(
        "verify-result",
        help="Validate result.json contract, canonical schema, uniform sources[], typed uncertainties[], and partial status.",
    )
    p_res.add_argument("--result", required=True, type=Path, help="Path to result.json file.")
    p_res.add_argument("--expected-case-id", type=str, default=None, help="Optional expected case_id.")
    p_res.add_argument(
        "--base-dir",
        type=Path,
        default=None,
        help="Optional root directory to verify portable relative source paths and exact SHA-256 digests.",
    )
    p_res.add_argument("--output", type=Path, default=None, help="Optional path to write JSON report.")

    return parser


def main(argv: Optional[Sequence[str]] = None) -> int:
    parser = _build_parser()
    args = parser.parse_args(argv)

    try:
        if args.command == "inventory-prior-art":
            report = inventory_prior_art(args.corpus, min_records=args.min_records)
        elif args.command == "verify-novelty":
            report = verify_novelty(args.assessment, args.corpus)
        elif args.command == "verify-result":
            report = verify_result(
                args.result,
                expected_case_id=args.expected_case_id,
                base_dir=args.base_dir,
            )
        else:
            parser.error(f"Unknown command: {args.command}")
            return 2
    except RuntimeError as exc:
        err_report = {"ok": False, "error": str(exc)}
        print(json.dumps(err_report, ensure_ascii=False, indent=2))
        return 2

    output_text = json.dumps(report, ensure_ascii=False, indent=2)
    if args.output is not None:
        args.output.parent.mkdir(parents=True, exist_ok=True)
        args.output.write_text(output_text + "\n", encoding="utf-8")
    print(output_text)
    return 0 if report.get("ok") else 1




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
