"""Zero-dependency BibTeX & CSL-JSON metadata normalization and bibliographic integrity checks."""
from __future__ import annotations

import re
from typing import Any, Dict, List, Optional, Tuple


_DOI_PREFIX_RE = re.compile(r"^(?:https?://(?:dx\.)?doi\.org/|doi:\s*)", re.IGNORECASE)
_DOI_VALID_RE = re.compile(r"^10\.\d{4,9}/[^\s\"<>]+$")
_DOI_PLACEHOLDER_RE = re.compile(
    r"(?:^10\.(?:0000|1234|9999)/|10\.x+/|fake|placeholder|example\.doi|tbd|unknown|dummy|000000)",
    re.IGNORECASE,
)

_ARXIV_PREFIX_RE = re.compile(
    r"^(?:https?://arxiv\.org/(?:abs|pdf)/|arxiv:\s*)", re.IGNORECASE
)
_ARXIV_MODERN_RE = re.compile(r"^\d{4}\.\d{4,5}(?:v\d+)?$")
_ARXIV_OLD_RE = re.compile(r"^[a-z-]+(?:\.[A-Z]{2})?/\d{7}(?:v\d+)?$")

_PMID_PREFIX_RE = re.compile(
    r"^(?:https?://pubmed\.ncbi\.nlm\.nih\.gov/|pmid:\s*)", re.IGNORECASE
)
_PMID_VALID_RE = re.compile(r"^[1-9]\d{0,8}$")

_YEAR_MIN = 1665
_YEAR_MAX = 2030

_PARTICLES = {"van", "von", "de", "del", "della", "der", "den", "la", "le", "da", "di", "du", "st.", "al"}

_MIXED_CASE_ACRONYMS = {
    "pH", "mRNA", "tRNA", "rRNA", "siRNA", "miRNA", "snRNA", "cDNA", "gDNA", "dsDNA", "ssDNA",
    "qPCR", "RT-PCR", "fMRI", "LaTeX", "BibTeX", "PyTorch", "TensorFlow", "AlphaFold",
    "DeepSeek", "ChatGPT", "GPT-4", "GPT-3", "pKa", "kDa", "mV", "MHz", "GHz",
}
_ALLCAPS_TOKEN_RE = re.compile(r"^[A-Z]{2,}(?:-[A-Z0-9]{2,})*$")
_MIXED_ACRONYM_MAP = {tok: "{" + tok + "}" for tok in _MIXED_CASE_ACRONYMS}

_PLACEHOLDER_STRINGS = {"", "n/a", "na", "none", "null", "tbd", "todo", "unknown", "yyyy", "xxxx"}


def _clean_str(val: Any) -> Optional[str]:
    if not isinstance(val, str):
        return None
    s = val.strip()
    if not s or s.lower() in _PLACEHOLDER_STRINGS:
        return None
    return s


def canonicalize_doi(raw: Any) -> Tuple[Optional[str], Optional[Dict[str, Any]]]:
    """Normalize a DOI string and flag malformed or fabricated/placeholder DOIs."""
    if raw is None or (isinstance(raw, str) and not raw.strip()):
        return None, None
    if not isinstance(raw, str):
        return None, {
            "code": "fabricated_or_invalid_doi",
            "value": raw,
            "detail": f"DOI must be a string, got {type(raw).__name__}",
        }
    cleaned = _DOI_PREFIX_RE.sub("", raw.strip()).rstrip(".,;)")
    if not cleaned:
        return None, {
            "code": "fabricated_or_invalid_doi",
            "value": raw,
            "detail": f"Empty DOI after prefix stripping: {raw!r}",
        }
    if _DOI_PLACEHOLDER_RE.search(cleaned):
        return None, {
            "code": "fabricated_or_invalid_doi",
            "value": raw,
            "detail": f"Placeholder or fabricated DOI detected: {raw!r}",
        }
    if not _DOI_VALID_RE.match(cleaned):
        return None, {
            "code": "fabricated_or_invalid_doi",
            "value": raw,
            "detail": f"Malformed DOI syntax (expected 10.<registrant>/<suffix>): {raw!r}",
        }
    return cleaned.lower(), None


def canonicalize_arxiv(raw: Any) -> Tuple[Optional[str], Optional[Dict[str, Any]]]:
    """Normalize an arXiv identifier to 'arXiv:<id>'."""
    if raw is None or (isinstance(raw, str) and not raw.strip()):
        return None, None
    if not isinstance(raw, str):
        return None, {
            "code": "invalid_arxiv_id",
            "value": raw,
            "detail": f"arXiv ID must be a string, got {type(raw).__name__}",
        }
    cleaned = _ARXIV_PREFIX_RE.sub("", raw.strip())
    if cleaned.lower().endswith(".pdf"):
        cleaned = cleaned[:-4]
    cleaned = cleaned.strip().rstrip("/")
    if _ARXIV_MODERN_RE.match(cleaned) or _ARXIV_OLD_RE.match(cleaned):
        return f"arXiv:{cleaned}", None
    return None, {
        "code": "invalid_arxiv_id",
        "value": raw,
        "detail": f"Malformed arXiv identifier: {raw!r}",
    }


def canonicalize_pmid(raw: Any) -> Tuple[Optional[str], Optional[Dict[str, Any]]]:
    """Normalize a PubMed ID to a pure digit string."""
    if raw is None or (isinstance(raw, str) and not raw.strip()):
        return None, None
    if isinstance(raw, int) and not isinstance(raw, bool):
        raw_str = str(raw)
    elif isinstance(raw, str):
        raw_str = raw.strip()
    else:
        return None, {
            "code": "invalid_pmid",
            "value": raw,
            "detail": f"PMID must be a string or integer, got {type(raw).__name__}",
        }
    cleaned = _PMID_PREFIX_RE.sub("", raw_str).strip().rstrip("/")
    if _PMID_VALID_RE.match(cleaned):
        return cleaned, None
    return None, {
        "code": "invalid_pmid",
        "value": raw,
        "detail": f"Malformed PMID (expected 1-9 non-zero-leading digits): {raw!r}",
    }


def validate_year(raw: Any) -> Tuple[Optional[int], Optional[Dict[str, Any]]]:
    """Validate publication year is plausible (1665..2030) and not a placeholder."""
    if raw is None or (isinstance(raw, str) and not raw.strip()):
        return None, None
    if isinstance(raw, bool):
        return None, {"code": "invalid_year", "value": raw, "detail": "Year cannot be a boolean"}
    if isinstance(raw, int):
        year = raw
    elif isinstance(raw, str):
        s = raw.strip()
        if not re.fullmatch(r"\d{4}", s):
            return None, {
                "code": "invalid_year",
                "value": raw,
                "detail": f"Invalid or placeholder publication year: {raw!r}",
            }
        year = int(s)
    else:
        return None, {
            "code": "invalid_year",
            "value": raw,
            "detail": f"Year must be an integer or 4-digit string, got {type(raw).__name__}",
        }
    if not (_YEAR_MIN <= year <= _YEAR_MAX):
        return None, {
            "code": "invalid_year",
            "value": raw,
            "detail": f"Implausible publication year {year} (expected {_YEAR_MIN}..{_YEAR_MAX})",
        }
    return year, None


def normalize_author(raw: Any) -> Optional[Dict[str, str]]:
    """Standardize a single author into CSL-JSON fields and canonical BibTeX 'Last, First'."""
    if isinstance(raw, dict):
        family = str(raw.get("family", "")).strip()
        given = str(raw.get("given", "")).strip()
        literal = str(raw.get("literal", "")).strip()
        if family and given:
            return {"family": family, "given": given, "bibtex": f"{family}, {given}"}
        if family:
            return {"family": family, "bibtex": family}
        if literal:
            return {"literal": literal, "bibtex": "{" + literal + "}"}
        return None

    if not isinstance(raw, str):
        return None
    name = " ".join(raw.strip().split())
    if not name:
        return None

    # Already "Family, Given"
    if "," in name:
        parts = [p.strip() for p in name.split(",", 1)]
        family, given = parts[0], parts[1]
        if family and given:
            return {"family": family, "given": given, "bibtex": f"{family}, {given}"}
        if family:
            return {"family": family, "bibtex": family}
        return None

    tokens = name.split(" ")
    if len(tokens) == 1:
        # Single token (e.g., CJK name like 张三 or mononym)
        return {"family": tokens[0], "bibtex": tokens[0]}

    # Check for surname particles (e.g., "Ludwig van Beethoven", "Maria de la Cruz")
    family_start = len(tokens) - 1
    while family_start > 1 and tokens[family_start - 1].lower() in _PARTICLES:
        family_start -= 1
    given = " ".join(tokens[:family_start])
    family = " ".join(tokens[family_start:])
    return {"family": family, "given": given, "bibtex": f"{family}, {given}"}


def normalize_authors(raw_authors: Any) -> Tuple[List[Dict[str, str]], Optional[str]]:
    """Normalize author list or string into (csl_authors, bibtex_author_string)."""
    if raw_authors is None:
        return [], None
    items: List[Any] = []
    if isinstance(raw_authors, list):
        items = raw_authors
    elif isinstance(raw_authors, str):
        text = raw_authors.strip()
        if not text:
            return [], None
        if ";" in text:
            items = [p.strip() for p in text.split(";") if p.strip()]
        elif re.search(r"\s+and\s+", text, re.IGNORECASE):
            items = [p.strip() for p in re.split(r"\s+and\s+", text, flags=re.IGNORECASE) if p.strip()]
        else:
            items = [text]
    else:
        return [], None

    csl_authors: List[Dict[str, str]] = []
    bib_names: List[str] = []
    for item in items:
        parsed = normalize_author(item)
        if not parsed:
            continue
        bib_names.append(parsed["bibtex"])
        csl_entry = {k: v for k, v in parsed.items() if k != "bibtex"}
        csl_authors.append(csl_entry)

    bib_str = " and ".join(bib_names) if bib_names else None
    return csl_authors, bib_str


def protect_bibtex_acronyms(title: str) -> str:
    """Protect scientific acronyms ({DNA}, {LLM}, {pH}, etc.) in BibTeX titles without double-bracing."""
    if not isinstance(title, str) or not title:
        return title

    # Split into braced segments vs unbraced segments so existing braces are never double-wrapped.
    out: List[str] = []
    buf: List[str] = []
    depth = 0

    def flush_unbraced(segment: str) -> str:
        # Process token-by-token preserving punctuation and whitespace.
        parts = re.split(r"(\s+)", segment)
        rebuilt: List[str] = []
        for part in parts:
            if not part or part.isspace():
                rebuilt.append(part)
                continue
            m = re.match(r"^([^A-Za-z0-9]*)([A-Za-z0-9-]+)([^A-Za-z0-9]*)$", part)
            if not m:
                rebuilt.append(part)
                continue
            lead, core, trail = m.groups()
            if core in _MIXED_ACRONYM_MAP:
                rebuilt.append(f"{lead}{_MIXED_ACRONYM_MAP[core]}{trail}")
            elif _ALLCAPS_TOKEN_RE.match(core):
                rebuilt.append(f"{lead}{{{core}}}{trail}")
            else:
                rebuilt.append(part)
        return "".join(rebuilt)

    for ch in title:
        if ch == "{":
            if depth == 0 and buf:
                out.append(flush_unbraced("".join(buf)))
                buf = []
            depth += 1
            buf.append(ch)
        elif ch == "}":
            buf.append(ch)
            depth = max(0, depth - 1)
            if depth == 0:
                out.append("".join(buf))
                buf = []
        else:
            buf.append(ch)

    if buf:
        if depth == 0:
            out.append(flush_unbraced("".join(buf)))
        else:
            out.append("".join(buf))

    return "".join(out)


def _make_citekey(csl_authors: List[Dict[str, str]], year: Optional[int], title: Optional[str], fallback: str) -> str:
    surname = ""
    if csl_authors:
        surname = csl_authors[0].get("family") or csl_authors[0].get("literal") or ""
        surname = re.sub(r"[^A-Za-z0-9]+", "", surname).lower()
    yr = str(year) if year is not None else ""
    word = ""
    if title:
        for tok in re.findall(r"[A-Za-z0-9]+", title.lower()):
            if tok not in {"a", "an", "the", "of", "on", "in", "for", "to", "with"}:
                word = tok
                break
    key = "".join(p for p in (surname, yr, word) if p)
    if not key:
        key = re.sub(r"[^A-Za-z0-9_]+", "_", fallback).strip("_") or "entry"
    return key


def normalize_record(record: Dict[str, Any], key_hint: str = "entry") -> Dict[str, Any]:
    """Normalize a single bibliographic metadata dict to canonical CSL-JSON and BibTeX without fabricating missing fields."""
    issues: List[Dict[str, Any]] = []
    missing_fields: List[str] = []

    raw_title = _clean_str(record.get("title"))
    if raw_title is None:
        missing_fields.append("title")

    csl_authors, bib_authors = normalize_authors(record.get("authors") or record.get("author"))
    if not csl_authors:
        missing_fields.append("author")

    year_val, year_err = validate_year(record.get("year"))
    if year_err:
        issues.append(year_err)
    elif year_val is None:
        missing_fields.append("year")

    doi_val, doi_err = canonicalize_doi(record.get("doi"))
    if doi_err:
        issues.append(doi_err)

    arxiv_val, arxiv_err = canonicalize_arxiv(record.get("arxiv") or record.get("arxiv_id"))
    if arxiv_err:
        issues.append(arxiv_err)

    pmid_val, pmid_err = canonicalize_pmid(record.get("pmid"))
    if pmid_err:
        issues.append(pmid_err)

    journal = _clean_str(record.get("journal") or record.get("container-title") or record.get("venue"))
    entry_type = _clean_str(record.get("entry_type") or record.get("bibtex_type")) or (
        "article" if journal else "misc"
    )
    citekey = _clean_str(record.get("citekey") or record.get("id")) or _make_citekey(
        csl_authors, year_val, raw_title, key_hint
    )

    # Build CSL-JSON containing ONLY source-present verified fields (zero fabrication).
    csl: Dict[str, Any] = {"id": citekey, "type": "article-journal" if entry_type == "article" else "document"}
    if raw_title:
        csl["title"] = raw_title
    if csl_authors:
        csl["author"] = csl_authors
    if year_val is not None:
        csl["issued"] = {"date-parts": [[year_val]]}
    if journal:
        csl["container-title"] = journal
    if doi_val:
        csl["DOI"] = doi_val
    if pmid_val:
        csl["PMID"] = pmid_val
    if arxiv_val:
        csl["note"] = arxiv_val
    for extra_k, csl_k in (("volume", "volume"), ("issue", "issue"), ("pages", "page"), ("publisher", "publisher")):
        v = _clean_str(str(record[extra_k])) if record.get(extra_k) not in (None, "") else None
        if v:
            csl[csl_k] = v

    # Build BibTeX entry containing ONLY source-present verified fields.
    bib_fields: List[Tuple[str, str]] = []
    if raw_title:
        bib_fields.append(("title", protect_bibtex_acronyms(raw_title)))
    if bib_authors:
        bib_fields.append(("author", bib_authors))
    if journal:
        bib_fields.append(("journal", journal))
    if year_val is not None:
        bib_fields.append(("year", str(year_val)))
    if doi_val:
        bib_fields.append(("doi", doi_val))
    if arxiv_val:
        bib_fields.append(("eprint", arxiv_val.replace("arXiv:", "")))
        bib_fields.append(("archivePrefix", "arXiv"))
    if pmid_val:
        bib_fields.append(("pmid", pmid_val))
    for extra_k in ("volume", "number", "pages", "publisher"):
        v = _clean_str(str(record[extra_k])) if record.get(extra_k) not in (None, "") else None
        if v:
            bib_fields.append((extra_k, v))

    lines = [f"@{entry_type}{{{citekey},"]
    for i, (fk, fv) in enumerate(bib_fields):
        comma = "," if i < len(bib_fields) - 1 else ""
        lines.append(f"  {fk} = {{{fv}}}{comma}")
    lines.append("}")
    bibtex = "\n".join(lines)

    return {
        "citekey": citekey,
        "csl": csl,
        "bibtex": bibtex,
        "canonical_identifiers": {
            k: v
            for k, v in (("doi", doi_val), ("arxiv", arxiv_val), ("pmid", pmid_val))
            if v is not None
        },
        "missing_fields": missing_fields,
        "issues": issues,
    }


def audit_bibliographic_fields(obj: Any, path_prefix: str = "") -> List[Dict[str, Any]]:
    """Recursively audit a metadata/manifest/result structure for fabricated DOIs, invalid years, or bad arXiv/PMID."""
    findings: List[Dict[str, Any]] = []

    def walk(node: Any, prefix: str) -> None:
        if isinstance(node, dict):
            for key, val in node.items():
                loc = f"{prefix}.{key}" if prefix else str(key)
                klow = str(key).lower()
                if klow == "doi" and val not in (None, ""):
                    _, err = canonicalize_doi(val)
                    if err:
                        findings.append({**err, "field": loc})
                elif klow in ("arxiv", "arxiv_id") and val not in (None, ""):
                    _, err = canonicalize_arxiv(val)
                    if err:
                        findings.append({**err, "field": loc})
                elif klow == "pmid" and val not in (None, ""):
                    _, err = canonicalize_pmid(val)
                    if err:
                        findings.append({**err, "field": loc})
                elif klow in ("year", "publication_year", "pub_year") and val not in (None, ""):
                    _, err = validate_year(val)
                    if err:
                        findings.append({**err, "field": loc})
                elif isinstance(val, (dict, list)):
                    walk(val, loc)
        elif isinstance(node, list):
            for idx, item in enumerate(node):
                if isinstance(item, (dict, list)):
                    walk(item, f"{prefix}[{idx}]")

    walk(obj, path_prefix)
    return findings
