#!/usr/bin/env python3
"""Deterministic Multi-Database Federated Search & Deduplication Audit CLI (R5).

Pure Python 3.9+ stdlib. Supports three subcommands (designed for fast 1-pass verify-result):
  - verify-result : Single-pass audit of final result.json for 1:1 cross-DB concept parity, syntax hygiene,
                    Boolean precedence & CNKI/multi-DB translation fidelity, PRISMA-S conservation & explicit
                    retraction exclusion, strict-null HTTP 403/failed DB integrity, full substantive conflict
                    preservation (pub_date, year, title, abstract, retracted, doi, authors, journal),
                    DOI-less fuzzy arbitration, unbacked/fabricated identifier detection, coverage consistency,
                    cutoff compliance, honest partial/source-bound status, and optional sha256.
  - audit-queries : Validate cross-DB native syntax (PubMed/Scopus/WoS/IEEE/arXiv/CNKI/Crossref/OpenAlex/EuropePMC),
                    Boolean precedence, 1:1 concept parity, recall safety, and cutoff dates.
  - dedup         : Normalize, deduplicate, preserve full source snapshots & substantive conflicts, and compute
                    PRISMA flow (with retraction exclusion) + coverage + systematic field gaps (including citations).

Contract-friendly by default (Meta-RSI Law 2): exits 0 with structured JSON errors/warnings.
Pass --strict to exit 1 when errors are present.
"""

from __future__ import annotations

import argparse
import difflib
import hashlib
import json
import re
import sys
import unicodedata
from collections import Counter, defaultdict
from pathlib import Path
from typing import Any, Dict, Iterable, List, Optional, Sequence, Set, Tuple

# ---------------------------------------------------------------------------
# Database Normalization & Syntax Rules
# ---------------------------------------------------------------------------

DB_ALIASES: Dict[str, str] = {
    "pubmed": "pubmed",
    "medline": "pubmed",
    "pubmed/medline": "pubmed",
    "wos": "wos",
    "web of science": "wos",
    "web_of_science": "wos",
    "webofscience": "wos",
    "scopus": "scopus",
    "ieee": "ieee",
    "ieee xplore": "ieee",
    "ieee_xplore": "ieee",
    "ieeexplore": "ieee",
    "arxiv": "arxiv",
    "crossref": "crossref",
    "openalex": "openalex",
    "open_alex": "openalex",
    "europepmc": "europepmc",
    "europe pmc": "europepmc",
    "europe_pmc": "europepmc",
    "embase": "embase",
    "cochrane": "cochrane",
    "semantic scholar": "semanticscholar",
    "semanticscholar": "semanticscholar",
    "semantic_scholar": "semanticscholar",
    "google scholar": "googlescholar",
    "googlescholar": "googlescholar",
    "cnki": "cnki",
    "中国知网": "cnki",
    "知网": "cnki",
    "china national knowledge infrastructure": "cnki",
}

DB_PRECEDENCE: List[str] = [
    "crossref",
    "pubmed",
    "europepmc",
    "wos",
    "scopus",
    "ieee",
    "cnki",
    "embase",
    "cochrane",
    "openalex",
    "semanticscholar",
    "arxiv",
    "googlescholar",
]

# Syntax patterns that belong ONLY to specific databases
SYNTAX_SIGNATURES: List[Tuple[str, Set[str], re.Pattern[str], str]] = [
    (
        "pubmed_field_tag",
        {"pubmed"},
        re.compile(
            r"\[(?:MeSH(?:\s+Terms)?|mh|majr|tiab|Title/Abstract|tw|Text\s+Word|au|dp|pt|la|sh|nm|rn|edat|crdt|pdat)\]",
            re.IGNORECASE,
        ),
        "PubMed field tag (e.g., [MeSH], [tiab], [dp]) used in non-PubMed database",
    ),
    (
        "scopus_field_wrapper",
        {"scopus"},
        re.compile(
            r"\b(?:TITLE-ABS-KEY|TITLE-ABS|SRCTITLE|AUTHKEY|INDEXTERMS|SUBJAREA|PUBYEAR\s*(?:>|<|=|AFT|BEF|IS)|LIMIT-TO\s*\()",
            re.IGNORECASE,
        ),
        "Scopus syntax (e.g., TITLE-ABS-KEY, PUBYEAR, LIMIT-TO) used in non-Scopus database",
    ),
    (
        "wos_field_tag",
        {"wos"},
        re.compile(r"(?:^|[\s(])(?:TS|AK|KP|WC|PY|SO|DO)\s*="),
        "Web of Science field tag (e.g., TS=, PY=, SO=) used in non-WoS database",
    ),
    (
        "wos_or_cnki_field_tag",
        {"wos", "cnki"},
        re.compile(r"(?:^|[\s(])(?:TI|AB|SU)\s*="),
        "WoS/CNKI field tag (TI=, AB=, SU=) used in incompatible database",
    ),
    (
        "cnki_field_tag",
        {"cnki"},
        re.compile(r"(?:^|[\s(])(?:KY|FT|TKA|YE|SU%|TI%|AB%)\s*="),
        "CNKI field tag (e.g., KY=, FT=, TKA=, YE=, SU%=) used in non-CNKI database",
    ),
    (
        "ieee_field_quote",
        {"ieee"},
        re.compile(
            r'"(?:All Metadata|Document Title|Index Terms|Author Keywords|IEEE Terms|INSPEC Controlled Terms)"\s*:',
            re.IGNORECASE,
        ),
        "IEEE Xplore quoted field syntax used in non-IEEE database",
    ),
    (
        "arxiv_prefix",
        {"arxiv"},
        re.compile(r"(?:^|[\s(])(?:ti|abs|au|cat|co|jr|rn|all):(?:\S|\")"),
        "arXiv query prefix (e.g., ti:, abs:, cat:) used in non-arXiv database",
    ),
    (
        "embase_tag",
        {"embase"},
        re.compile(r":(?:ti,ab,kw|ti,ab|de|exp)\b", re.IGNORECASE),
        "Embase field suffix (e.g., :ti,ab,kw, /exp) used in non-Embase database",
    ),
]

FAILED_DB_STATUSES: Set[str] = {
    "failed",
    "error",
    "offline",
    "unavailable",
    "rate_limited",
    "rate-limited",
    "timeout",
    "timed_out",
    "unauthorized",
    "forbidden",
    "paywalled",
    "blocked",
    "http_401",
    "http_403",
    "http_429",
    "http_500",
    "http_502",
    "http_503",
    "http_504",
}

PARTIAL_DB_STATUSES: Set[str] = {
    "partial",
    "truncated",
    "capped",
    "degraded",
    "quota_capped",
}

HARD_NO_DATA_STATUSES: Set[str] = {
    "failed",
    "error",
    "offline",
    "unavailable",
    "unauthorized",
    "forbidden",
    "paywalled",
    "blocked",
    "http_401",
    "http_403",
    "http_429",
    "http_500",
    "http_502",
    "http_503",
    "http_504",
}

VALID_RESULT_STATUSES: Set[str] = {"complete", "partial", "blocked", "failed"}

DOI_RE = re.compile(r"^10\.\d{4,9}/\S+$")
PMID_RE = re.compile(r"^\d{1,10}$")
ARXIV_NEW_RE = re.compile(r"^\d{4}\.\d{4,5}(?:v\d+)?$", re.IGNORECASE)
ARXIV_OLD_RE = re.compile(r"^[a-z-]+(?:\.[A-Z]{2})?/\d{7}(?:v\d+)?$")

FAKE_DOI_PATTERNS: List[re.Pattern[str]] = [
    re.compile(r"^10\.0000/", re.IGNORECASE),
    re.compile(r"^10\.1234/(?:fake|test|example|placeholder|xxx|tbd)", re.IGNORECASE),
    re.compile(r"(?:placeholder|example\.doi|fake[-_]?doi|tbd|xxxx)", re.IGNORECASE),
]

FAKE_PMID_PATTERNS: Set[str] = {"0", "00000000", "99999999"}

ZERO_HITS_PROSE_RE = re.compile(
    r"\b0\s+(?:hits?|records?\s+retrieved|results?\s+retrieved)\b",
    re.IGNORECASE,
)

NEGATED_ZERO_HITS_RE = re.compile(
    r"\b(?:not|never|no|vs\.?|instead\s+of)\s+[\"']?0\s+(?:hits?|records?\s+retrieved|results?\s+retrieved)[\"']?\b",
    re.IGNORECASE,
)

FAILURE_PROSE_HINT_RE = re.compile(
    r"\b(?:401|403|429|500|502|503|504|offline|unavailable|paywalled|unauthorized|forbidden|rate[-_\s]?limited|timeout|timed[-_\s]?out|failed|blocked|error)\b",
    re.IGNORECASE,
)

GLOBAL_COVERAGE_OVERCLAIM_RE = re.compile(
    r"\b(?:exhaustive\s+global\s+(?:search|coverage)|live\s+remote\s+coverage|all\s+published\s+literature\s+worldwide|no\s+prior\s+(?:study|studies|work)\s+exists?\s+worldwide)\b",
    re.IGNORECASE,
)

NEGATED_OVERCLAIM_RE = re.compile(
    r"\b(?:no|not|without|cannot\s+claim|does\s+not\s+claim|never)\s+(?:exhaustive\s+global|live\s+remote|all\s+published\s+literature)\b",
    re.IGNORECASE,
)

NON_PLURAL_SUFFIXES: Tuple[str, ...] = (
    "ing",
    "ology",
    "logy",
    "cy",
    "ity",
    "ness",
    "ism",
    "ics",
    "ation",
    "ition",
    "sion",
    "ware",
    "care",
    "data",
)

UNCOUNTABLE_PHRASES: Set[str] = {
    "hydrogen sulfide",
    "carbon dioxide",
    "carbon monoxide",
    "sulfur dioxide",
    "nitrogen dioxide",
    "nitric oxide",
    "nitrous oxide",
    "hydrogen peroxide",
    "lithium metal",
    "sodium metal",
    "solid state",
    "ambient air",
    "humid air",
    "moist air",
    "room temperature",
}

MEDLINE_ABBREV_TOKENS: Set[str] = {
    "j", "am", "chem", "soc", "nat", "adv", "mater", "sci", "eng", "engl",
    "med", "proc", "natl", "acad", "int", "rev", "lett", "phys", "biol",
    "clin", "appl", "res", "trans", "ann", "arch", "br", "eur", "mol",
    "comput", "syst", "technol", "commun", "environ", "pharmacol", "immunol",
    "oncol", "cardiol", "neurol", "radiol", "pathol", "surg", "pediatr",
    "psychiatr", "microbiol", "biochem", "biotechnol", "nanotechnol",
    "electrochem", "energ", "mech", "opt", "struct", "theor", "exp", "gen",
    "hum", "dev", "immuno",
}

IEEE_FIELD_LABELS: Set[str] = {
    "all metadata",
    "document title",
    "abstract",
    "index terms",
    "author keywords",
    "ieee terms",
    "inspec controlled terms",
}

PUBMED_MESH_TAG_RE = re.compile(
    r"^\s*\[(?:MeSH(?:\s+Terms)?|mh|majr|sh|pt|la)\]",
    re.IGNORECASE,
)

PUBMED_MESH_CLAUSE_RE = re.compile(
    r'"[^"]+"\s*\[(?:MeSH(?:\s+Terms)?|mh|majr|sh|pt|la)\]',
    re.IGNORECASE,
)

DISABLED_QUERY_STATUSES: Set[str] = {"disabled", "skipped", "not_queried"}

OVERBROAD_WILDCARD_RE = re.compile(r"\b(batter\*)", re.IGNORECASE)

SINGULAR_KEEP_S_WORDS: Set[str] = {
    "h2s", "lps", "gas", "stress", "analysis", "synthesis", "diagnosis",
    "prognosis", "metastasis", "sepsis", "fibrosis", "necrosis", "apoptosis",
    "osmosis", "thrombosis", "atherosclerosis", "electrolysis", "catalysis",
    "hydrolysis", "pyrolysis", "photolysis", "physics", "optics", "acoustics",
    "robotics", "genetics", "genomics", "proteomics", "metabolomics",
    "bioinformatics", "informatics", "statistics", "mathematics", "mechanics",
    "thermodynamics", "kinetics", "dynamics", "electronics", "photonics",
    "spintronics", "nanoporous", "porous", "aqueous", "gaseous", "amorphous",
    "heterogeneous", "homogeneous", "continuous", "spontaneous", "simultaneous",
    "synchronous", "asynchronous", "autonomous", "virus", "fungus", "focus",
    "status", "apparatus", "corpus", "genus", "radius", "modulus", "nucleus",
    "phosphorus", "ferrous", "cuprous", "nitrous", "sulfurous", "class",
    "mass", "glass", "pass", "loss", "cross", "process", "access", "excess",
    "series", "species", "facies", "debris", "chassis", "basis", "axis",
    "crisis", "thesis", "hypothesis", "parenthesis",
}


def canonical_db(name: Any) -> str:
    if not name:
        return "unknown"
    raw = str(name).strip().lower()
    return DB_ALIASES.get(raw, re.sub(r"[^a-z0-9]+", "_", raw).strip("_") or "unknown")


def db_rank(db: str) -> int:
    c = canonical_db(db)
    try:
        return DB_PRECEDENCE.index(c)
    except ValueError:
        return len(DB_PRECEDENCE)


# ---------------------------------------------------------------------------
# Normalization & Full-Name Preference Helpers
# ---------------------------------------------------------------------------


def normalize_doi(raw: Any) -> Optional[str]:
    if raw is None:
        return None
    s = str(raw).strip()
    if not s:
        return None
    s = re.sub(r"^https?://(?:dx\.)?doi\.org/", "", s, flags=re.IGNORECASE)
    s = re.sub(r"^doi:\s*", "", s, flags=re.IGNORECASE)
    s = s.strip().rstrip(".").lower()
    return s or None


def normalize_pmid(raw: Any) -> Optional[str]:
    if raw is None:
        return None
    s = str(raw).strip()
    s = re.sub(r"^pmid:\s*", "", s, flags=re.IGNORECASE).strip()
    return s or None


def normalize_pmcid(raw: Any) -> Optional[str]:
    if raw is None:
        return None
    s = str(raw).strip().upper()
    if not s:
        return None
    if s.isdigit():
        return f"PMC{s}"
    return s


def normalize_arxiv(raw: Any) -> Tuple[Optional[str], Optional[str]]:
    """Return (base_id_without_version, full_id_with_optional_version)."""
    if raw is None:
        return None, None
    s = str(raw).strip()
    if not s:
        return None, None
    s = re.sub(r"^https?://arxiv\.org/(?:abs|pdf)/", "", s, flags=re.IGNORECASE)
    s = re.sub(r"^arxiv:\s*", "", s, flags=re.IGNORECASE)
    s = re.sub(r"\.pdf$", "", s, flags=re.IGNORECASE).strip()
    if not s:
        return None, None
    base = re.sub(r"v\d+$", "", s, flags=re.IGNORECASE)
    return base.lower(), s.lower()


def normalize_title(raw: Any) -> str:
    if not raw:
        return ""
    s = unicodedata.normalize("NFKC", str(raw))
    s = re.sub(r"<[^>]+>", " ", s)
    s = s.lower()
    s = re.sub(r"[^a-z0-9\u4e00-\u9fff]+", " ", s)
    return re.sub(r"\s+", " ", s).strip()


def normalize_journal(raw: Any) -> str:
    if not raw:
        return ""
    s = unicodedata.normalize("NFKC", str(raw)).lower()
    s = re.sub(r"[^a-z0-9\u4e00-\u9fff]+", " ", s)
    return re.sub(r"\s+", " ", s).strip()


def journal_abbrev_penalty(name: Optional[str]) -> int:
    """Return 0 for full unabbreviated journal, 1 for MEDLINE token abbrev, 2 for dot-abbrev."""
    if not name:
        return 3
    s = str(name).strip()
    if re.search(r"\b[A-Za-z]{1,6}\.", s):
        return 2
    tokens = [re.sub(r"[^a-z]", "", t.lower()) for t in re.split(r"\s+", s) if t]
    tokens = [t for t in tokens if t]
    if len(tokens) >= 2 and any(t in MEDLINE_ABBREV_TOKENS for t in tokens):
        return 1
    return 0


def author_has_full_given_name(author: str) -> bool:
    s = unicodedata.normalize("NFKC", str(author)).strip()
    if not s:
        return False
    if "," in s:
        given = s.split(",", 1)[1].strip()
        tokens = [t.strip(".") for t in re.split(r"[\s-]+", given) if t.strip(".")]
        return any(len(t) >= 2 and not (len(t) <= 3 and t.isupper()) for t in tokens)
    tokens = [t.strip(".") for t in re.split(r"\s+", s) if t.strip(".")]
    if len(tokens) < 2:
        return False
    # Handle "Surname J" or "Surname JA" (PubMed/MEDLINE initials format)
    if len(tokens[-1]) <= 2 and tokens[-1].isupper():
        return False
    return any(len(t) >= 2 and not (len(t) <= 3 and t.isupper()) for t in tokens[:-1])


def authors_full_given_count(authors: Sequence[str]) -> int:
    return sum(1 for a in authors if author_has_full_given_name(a))


def extract_year(raw: Any) -> Optional[int]:
    if raw is None or isinstance(raw, bool):
        return None
    if isinstance(raw, int):
        return raw if 1800 <= raw <= 2100 else None
    if isinstance(raw, float) and raw.is_integer():
        y = int(raw)
        return y if 1800 <= y <= 2100 else None
    if isinstance(raw, dict):
        dp = raw.get("date-parts")
        if isinstance(dp, list) and dp and isinstance(dp[0], list) and dp[0]:
            return extract_year(dp[0][0])
        for k in ("year", "pub_year", "date"):
            if k in raw:
                y = extract_year(raw[k])
                if y is not None:
                    return y
        return None
    s = str(raw).strip()
    m = re.search(r"\b(19\d{2}|20\d{2}|2100)\b", s)
    if m:
        return int(m.group(1))
    return None


def parse_date_tuple(raw: Any) -> Optional[Tuple[int, int, int]]:
    """Parse YYYY[-MM[-DD]] into (year, month, day) for cutoff comparison."""
    if raw is None:
        return None
    if isinstance(raw, dict):
        dp = raw.get("date-parts")
        if isinstance(dp, list) and dp and isinstance(dp[0], list) and dp[0]:
            parts = dp[0]
            y = int(parts[0])
            m = int(parts[1]) if len(parts) > 1 else 1
            d = int(parts[2]) if len(parts) > 2 else 1
            return (y, m, d)
        return None
    s = str(raw).strip()
    m = re.match(r"^(\d{4})(?:[-/](\d{1,2})(?:[-/](\d{1,2}))?)?", s)
    if m:
        y = int(m.group(1))
        mo = int(m.group(2)) if m.group(2) else 1
        da = int(m.group(3)) if m.group(3) else 1
        return (y, mo, da)
    return None


def parse_cutoff_upper(cutoff: str) -> Optional[Tuple[int, int, int]]:
    """Parse cutoff date into inclusive upper bound (YYYY, MM, DD)."""
    s = str(cutoff).strip()
    m = re.match(r"^(\d{4})(?:[-/](\d{1,2})(?:[-/](\d{1,2}))?)?$", s)
    if not m:
        return None
    y = int(m.group(1))
    mo = int(m.group(2)) if m.group(2) else 12
    da = int(m.group(3)) if m.group(3) else 31
    return (y, mo, da)


def extract_authors(raw: Any) -> List[str]:
    if not raw:
        return []
    if isinstance(raw, str):
        parts = [p.strip() for p in re.split(r";|\band\b", raw) if p.strip()]
        if len(parts) == 1 and "," in parts[0]:
            sub = [p.strip() for p in parts[0].split(",") if p.strip()]
            if len(sub) > 2:
                return sub
        return parts
    if isinstance(raw, list):
        out: List[str] = []
        for item in raw:
            if isinstance(item, str):
                if item.strip():
                    out.append(item.strip())
            elif isinstance(item, dict):
                if "family" in item:
                    fam = str(item.get("family", "")).strip()
                    giv = str(item.get("given", "")).strip()
                    out.append(f"{fam}, {giv}".strip(", "))
                elif "author" in item and isinstance(item["author"], dict):
                    dn = item["author"].get("display_name")
                    if dn:
                        out.append(str(dn).strip())
                else:
                    name = (
                        item.get("name")
                        or item.get("display_name")
                        or item.get("fullName")
                        or item.get("full_name")
                    )
                    if name:
                        out.append(str(name).strip())
        return out
    return []


def author_surname(author: str) -> str:
    s = unicodedata.normalize("NFKC", str(author)).strip().lower()
    if not s:
        return ""
    if "," in s:
        surname = s.split(",", 1)[0].strip()
    else:
        tokens = [t for t in re.split(r"\s+", s) if t]
        if len(tokens) >= 2 and len(tokens[-1].rstrip(".")) <= 2 and re.match(r"^[a-z]{1,2}\.?$", tokens[-1]):
            surname = tokens[0]
        else:
            surname = tokens[-1] if tokens else ""
    return re.sub(r"[^a-z\u4e00-\u9fff]", "", surname)


def first_author_surname(authors: Sequence[str]) -> str:
    if not authors:
        return ""
    return author_surname(authors[0])


def extract_author_surnames(authors: Sequence[str]) -> Set[str]:
    return {sn for a in authors if (sn := author_surname(a))}


def is_retracted_record(rec: Dict[str, Any]) -> bool:
    for k in ("retracted", "is_retracted"):
        v = rec.get(k)
        if isinstance(v, bool) and v:
            return True
        if isinstance(v, str) and v.strip().lower() in {"true", "yes", "retracted"}:
            return True
    rs = str(rec.get("retraction_status") or "").strip().lower()
    if rs in {"retracted", "withdrawn"}:
        return True
    dt = str(rec.get("doc_type") or rec.get("type") or rec.get("pubType") or "").lower()
    if "retract" in dt:
        return True
    title = str(rec.get("title") or "").lower()
    if title.startswith("retracted:") or title.startswith("retraction notice:"):
        return True
    return False


def infer_doc_type(rec: Dict[str, Any], db: str) -> str:
    raw = (
        rec.get("doc_type")
        or rec.get("document_type")
        or rec.get("type")
        or rec.get("pubType")
    )
    if isinstance(raw, list):
        raw = raw[0] if raw else ""
    s = str(raw or "").strip().lower()
    if "retract" in s or is_retracted_record(rec):
        return "retracted"
    if "preprint" in s or db == "arxiv":
        return "preprint"
    if "review" in s:
        return "review"
    if "conference" in s or "proceedings" in s:
        return "conference-paper"
    if "journal" in s or "article" in s:
        return "journal-article"
    return s if s else "unknown"


# ---------------------------------------------------------------------------
# Subcommand 1: audit-queries
# ---------------------------------------------------------------------------


def check_balanced_delimiters(query: str) -> List[str]:
    issues: List[str] = []
    depth = 0
    in_quotes = False
    for ch in query:
        if ch == '"':
            in_quotes = not in_quotes
        elif not in_quotes:
            if ch == "(":
                depth += 1
            elif ch == ")":
                depth -= 1
                if depth < 0:
                    issues.append("Unbalanced closing parenthesis ')' before matching '('")
                    depth = 0
    if in_quotes:
        issues.append('Unclosed double quote (") in Boolean query')
    if depth > 0:
        issues.append(f"Unclosed opening parenthesis '(' ({depth} unclosed)")
    return issues


def check_boolean_precedence(query: str) -> List[str]:
    """Detect unparenthesized mixed AND + OR operators at the same nesting level.

    PubMed evaluates Boolean operators strictly left-to-right, whereas WoS/Scopus/IEEE
    bind AND tighter than OR; mixing AND and OR without explicit parentheses produces
    semantically non-equivalent result sets across databases.
    """
    issues: List[str] = []
    # Mask quoted phrases so words like "research and development" are ignored
    masked = re.sub(r'"[^"]*"', ' "Q" ', query)
    masked = re.sub(r"'[^']*'", " 'Q' ", masked)
    # Normalize Scopus "AND NOT" so it is not miscounted as a standalone AND
    masked = re.sub(r"\bAND\s+NOT\b", " ANDNOT ", masked, flags=re.IGNORECASE)

    group_stack: List[int] = [0]
    next_gid = 1
    group_ops: Dict[int, Set[str]] = defaultdict(set)
    token_re = re.compile(r"\(|\)|\bAND\b|\bOR\b", re.IGNORECASE)
    for m in token_re.finditer(masked):
        tok = m.group(0).upper()
        if tok == "(":
            group_stack.append(next_gid)
            next_gid += 1
        elif tok == ")":
            if len(group_stack) > 1:
                group_stack.pop()
        elif tok in {"AND", "OR"}:
            group_ops[group_stack[-1]].add(tok)

    mixed_groups = [gid for gid, ops in group_ops.items() if "AND" in ops and "OR" in ops]
    if mixed_groups:
        issues.append(
            "Unparenthesized mixed AND and OR operators at the same nesting level; wrap OR clauses in parentheses for cross-DB precedence equivalence (PubMed evaluates left-to-right while WoS/Scopus/IEEE bind AND before OR)"
        )
    return issues


def extract_query_max_year(query: str) -> Optional[int]:
    years: List[int] = []
    for m in re.finditer(r"PUBYEAR\s*(?:<(?!\s*=)|BEF)\s*(\d{4})", query, re.IGNORECASE):
        y = int(m.group(1)) - 1
        if 1900 <= y <= 2100:
            years.append(y)
    patterns = [
        re.compile(r"PY\s*=\s*\(?\s*(?:\d{4}\s*-\s*)?(\d{4})", re.IGNORECASE),
        re.compile(r"PUBYEAR\s*(?:<=|=|IS)\s*(\d{4})", re.IGNORECASE),
        re.compile(r"(\d{4})(?:/\d{1,2}(?:/\d{1,2})?)?\s*\[(?:dp|pdat|edat)\]", re.IGNORECASE),
        re.compile(r":\s*(\d{4})(?:/\d{1,2}(?:/\d{1,2})?)?\s*\[(?:dp|pdat|edat)\]", re.IGNORECASE),
        re.compile(r"(?:to-pub-date|until-pub-date|to_publication_date)\s*[:=]\s*(\d{4})", re.IGNORECASE),
        re.compile(r"FIRST_PDATE\s*:\s*\[\s*\d{4}(?:-\d{2}-\d{2})?\s+TO\s+(\d{4})", re.IGNORECASE),
        re.compile(r"submittedDate\s*:\s*\[\s*\d{4}(?:-?\d{2}-?\d{2})?\s+TO\s+(\d{4})", re.IGNORECASE),
        re.compile(r"publication_year\s*:\s*(?:\d{4}\s*-\s*)?(\d{4})", re.IGNORECASE),
        re.compile(r"\bYE\s*(?:<=|=)\s*['\"]?(?:\d{4}\s*-\s*)?(\d{4})", re.IGNORECASE),
    ]
    for pat in patterns:
        for m in pat.finditer(query):
            y = int(m.group(1))
            if 1900 <= y <= 2100:
                years.append(y)
    return max(years) if years else None


def find_singular_only_quoted_phrases(db: str, qstr: str) -> List[str]:
    """Detect singular-only quoted multi-word phrases in PubMed/WoS lacking plural siblings or truncation."""
    if db not in {"pubmed", "wos"}:
        return []
    q_lower = qstr.lower()
    flagged: List[str] = []
    seen: Set[str] = set()
    for m in re.finditer(r'"([^"]+)"', qstr):
        phrase = m.group(1).strip()
        if not phrase or phrase.lower() in seen:
            continue
        if any(ch in phrase for ch in ("*", "?", "$")):
            continue
        # Skip PubMed controlled vocabulary MeSH headings
        if db == "pubmed" and re.match(
            r"\s*\[(?:MeSH(?:\s+Terms)?|mh|majr|sh|pt|la)\]",
            qstr[m.end():],
            re.IGNORECASE,
        ):
            continue
        words = phrase.split()
        if len(words) < 2:
            continue
        last = re.sub(r"[^a-zA-Z]+$", "", words[-1]).lower()
        if not last or len(last) < 3 or last.endswith("s"):
            continue
        if last.endswith(NON_PLURAL_SUFFIXES):
            continue
        # Check whether plural sibling or wildcard truncation exists elsewhere in the query
        p_low = phrase.lower()
        if p_low in UNCOUNTABLE_PHRASES:
            continue
        plural_cands = [f"{p_low}s", f"{p_low}es", f"{p_low}*"]
        if last.endswith("y") and len(last) > 2 and last[-2] not in "aeiou":
            plural_cands.append(f"{p_low[:-1]}ies")
        if any(cand in q_lower for cand in plural_cands):
            continue
        seen.add(p_low)
        flagged.append(phrase)
    return flagged


def _singularize_word(word: str) -> str:
    w = word.lower()
    if not w or len(w) <= 3 or w in SINGULAR_KEEP_S_WORDS:
        return w
    if len(w) > 4 and w.endswith("ies"):
        return w[:-3] + "y"
    if len(w) > 4 and w.endswith(("ches", "shes", "xes", "zes", "sses")):
        return w[:-2]
    if w.endswith("s") and not w.endswith(("ss", "us", "is", "as", "os")):
        return w[:-1]
    return w


def normalize_concept_term(raw: str) -> str:
    """Normalize a search concept/synonym into a canonical stem for cross-DB parity comparison."""
    s = unicodedata.normalize("NFKC", str(raw or "")).strip().strip('"').strip("'").lower()
    s = re.sub(r"[*?$]+", "", s)
    s = re.sub(r"[-_/]+", " ", s)
    s = re.sub(r"[^a-z0-9\u4e00-\u9fff\s]+", " ", s)
    tokens = [t for t in s.split() if t]
    if not tokens:
        return ""
    tokens[-1] = _singularize_word(tokens[-1])
    return " ".join(tokens)


def _normalize_free_text_for_parity(db: str, qstr: str) -> str:
    """Return normalized free-text portion of a query (excluding PubMed [MeSH]-only clauses and field tags)."""
    text = qstr
    if db == "pubmed":
        # Strip MeSH-only quoted clauses so [MeSH] alone cannot satisfy free-text [tiab] parity
        text = PUBMED_MESH_CLAUSE_RE.sub(" ", text)
        text = re.sub(r"\[[^\]]+\]", " ", text)
    elif db == "ieee":
        text = re.sub(
            r'"(?:All Metadata|Document Title|Abstract|Index Terms|Author Keywords|IEEE Terms|INSPEC Controlled Terms)"\s*:',
            " ",
            text,
            flags=re.IGNORECASE,
        )
    elif db == "scopus":
        text = re.sub(
            r"\b(?:TITLE-ABS-KEY|TITLE-ABS|SRCTITLE|AUTHKEY|INDEXTERMS|SUBJAREA|PUBYEAR|LIMIT-TO)\b",
            " ",
            text,
            flags=re.IGNORECASE,
        )
    elif db == "wos":
        text = re.sub(r"\b(?:TS|TI|AB|AK|KP|WC|SU|PY|SO|DO)\s*=", " ", text)
    elif db == "arxiv":
        text = re.sub(r"\b(?:ti|abs|au|cat|co|jr|rn|all):", " ", text, flags=re.IGNORECASE)
    elif db == "cnki":
        text = re.sub(r"\b(?:SU|TI|AB|KY|FT|TKA|AU|YE|SU%|TI%|AB%)\s*=", " ", text, flags=re.IGNORECASE)
        text = text.replace("'", " ")
    text = unicodedata.normalize("NFKC", text).lower()
    text = re.sub(r"[-_/]+", " ", text)
    text = re.sub(r"[^a-z0-9\u4e00-\u9fff*\s]+", " ", text)
    return re.sub(r"\s+", " ", text).strip()


def extract_db_query_concepts(db: str, queries: Sequence[str]) -> Dict[str, Any]:
    """Extract normalized free-text concepts, MeSH-only concepts, and wildcard stems from DB queries."""
    free_text_concepts: Dict[str, str] = {}
    mesh_only_concepts: Dict[str, str] = {}
    wildcard_stems: Set[str] = set()
    free_text_parts: List[str] = []

    for qstr in queries:
        free_text_parts.append(_normalize_free_text_for_parity(db, qstr))
        for m in re.finditer(r'"([^"]+)"', qstr):
            raw_phrase = m.group(1).strip()
            if not raw_phrase:
                continue
            low = raw_phrase.lower()
            if low in IEEE_FIELD_LABELS and re.match(r"\s*:", qstr[m.end():]):
                continue
            if re.match(r"^\d{4}(?:[-/]\d{1,2}(?:[-/]\d{1,2})?)?$", raw_phrase):
                continue
            is_pubmed_mesh = db == "pubmed" and bool(PUBMED_MESH_TAG_RE.match(qstr[m.end():]))
            has_wildcard = "*" in raw_phrase
            stem = normalize_concept_term(raw_phrase)
            if not stem or stem.isdigit():
                continue
            if is_pubmed_mesh:
                mesh_only_concepts.setdefault(stem, raw_phrase)
            else:
                free_text_concepts.setdefault(stem, raw_phrase)
                if has_wildcard:
                    w_prefix = re.sub(r"[-_/]+", " ", low.replace("*", "")).strip()
                    w_prefix = re.sub(r"[^a-z0-9\u4e00-\u9fff\s]+", " ", w_prefix)
                    w_prefix = re.sub(r"\s+", " ", w_prefix).strip()
                    if len(w_prefix) >= 4:
                        wildcard_stems.add(w_prefix)

        ft_norm = free_text_parts[-1]
        if db == "cnki":
            for sm in re.finditer(r"'([^']+)'", qstr):
                raw_phrase = sm.group(1).strip()
                if not raw_phrase or re.match(r"^\d{4}(?:-\d{4})?$", raw_phrase):
                    continue
                stem = normalize_concept_term(raw_phrase)
                if stem and not stem.isdigit():
                    free_text_concepts.setdefault(stem, raw_phrase)
        for wm in re.finditer(r"\b([a-z0-9]{4,})\*", ft_norm):
            wildcard_stems.add(wm.group(1))

    return {
        "free_text_concepts": free_text_concepts,
        "mesh_only_concepts": mesh_only_concepts,
        "wildcard_stems": wildcard_stems,
        "free_text_norm": " ".join(p for p in free_text_parts if p),
    }


def _concept_covered_by_db(concept_stem: str, db_info: Dict[str, Any]) -> bool:
    """Return True if concept_stem is represented in the DB's free-text query."""
    if not concept_stem:
        return True
    if concept_stem in db_info["free_text_concepts"]:
        return True
    c_tokens = concept_stem.split()
    for ws in db_info["wildcard_stems"]:
        w_tokens = ws.split()
        if len(w_tokens) == len(c_tokens) and len(w_tokens) >= 1:
            if w_tokens[:-1] == c_tokens[:-1] and c_tokens[-1].startswith(w_tokens[-1]):
                return True
        elif len(w_tokens) == 1 and len(c_tokens) == 1 and c_tokens[0].startswith(w_tokens[0]):
            return True
    ft = db_info["free_text_norm"]
    if not ft:
        return False
    last = c_tokens[-1]
    if last.endswith("y") and len(last) > 3:
        last_pat = f"(?:{re.escape(last)}|{re.escape(last[:-1])}ies|{re.escape(last[:-1])}[a-z]*\\*)"
    else:
        last_pat = f"{re.escape(last)}(?:s|es|\\*)?"
    if len(c_tokens) > 1:
        prefix_pat = r"\s+".join(re.escape(t) for t in c_tokens[:-1])
        full_pat = rf"\b{prefix_pat}\s+{last_pat}\b"
    else:
        full_pat = rf"\b{last_pat}\b"
    return bool(re.search(full_pat, ft))


def _extract_declared_facet_concepts(raw_obj: Any) -> List[Tuple[str, str]]:
    """Extract (facet_name, term) pairs from optional conceptual_facets in queries JSON."""
    if not isinstance(raw_obj, dict):
        return []
    facets = raw_obj.get("conceptual_facets") or raw_obj.get("facets") or raw_obj.get("concepts")
    out: List[Tuple[str, str]] = []
    if isinstance(facets, dict):
        for fname, terms in facets.items():
            if isinstance(terms, list):
                for t in terms:
                    if isinstance(t, str) and t.strip():
                        out.append((str(fname), t.strip()))
            elif isinstance(terms, str) and terms.strip():
                out.append((str(fname), terms.strip()))
    elif isinstance(facets, list):
        for idx, item in enumerate(facets):
            if isinstance(item, str) and item.strip():
                out.append((f"facet_{idx + 1}", item.strip()))
            elif isinstance(item, dict):
                fname = str(item.get("name") or item.get("facet") or f"facet_{idx + 1}")
                terms = item.get("terms") or item.get("synonyms") or []
                if isinstance(terms, list):
                    for t in terms:
                        if isinstance(t, str) and t.strip():
                            out.append((fname, t.strip()))
    return out


def audit_queries_data(
    raw_obj: Any, cutoff: Optional[str] = None
) -> Dict[str, Any]:
    errors: List[Dict[str, Any]] = []
    warnings: List[Dict[str, Any]] = []
    entries: List[Tuple[str, str, Dict[str, Any]]] = []

    if isinstance(raw_obj, dict):
        if cutoff is None:
            cutoff = raw_obj.get("cutoff_date") or raw_obj.get("date_cutoff")
        qlist = (
            raw_obj.get("queries")
            or raw_obj.get("database_queries")
            or raw_obj.get("search_queries")
        )
        if isinstance(qlist, list):
            for item in qlist:
                if isinstance(item, dict):
                    db = canonical_db(item.get("database") or item.get("db") or item.get("source"))
                    qstr = str(item.get("query") or item.get("native_query") or item.get("query_string") or "")
                    entries.append((db, qstr, item))
        elif isinstance(qlist, dict):
            for k, v in qlist.items():
                db = canonical_db(k)
                if isinstance(v, str):
                    entries.append((db, v, {}))
                elif isinstance(v, dict):
                    qstr = str(v.get("query") or v.get("native_query") or v.get("query_string") or "")
                    entries.append((db, qstr, v))
        else:
            for k, v in raw_obj.items():
                if k in {"cutoff_date", "date_cutoff", "case_id", "conceptual_facets", "notes"}:
                    continue
                db = canonical_db(k)
                if isinstance(v, str):
                    entries.append((db, v, {}))
                elif isinstance(v, dict) and any(f in v for f in ("query", "native_query", "query_string")):
                    qstr = str(v.get("query") or v.get("native_query") or v.get("query_string") or "")
                    entries.append((db, qstr, v))
    elif isinstance(raw_obj, list):
        for item in raw_obj:
            if isinstance(item, dict):
                db = canonical_db(item.get("database") or item.get("db") or item.get("source"))
                qstr = str(item.get("query") or item.get("native_query") or item.get("query_string") or "")
                entries.append((db, qstr, item))

    cutoff_bound = parse_cutoff_upper(cutoff) if cutoff else None
    normalized_queries: Dict[str, List[str]] = defaultdict(list)

    for idx, (db, qstr, meta) in enumerate(entries):
        if not qstr.strip():
            st = str(meta.get("status") or "").lower()
            if st not in FAILED_DB_STATUSES and st != "not_queried":
                errors.append({
                    "code": "EMPTY_QUERY",
                    "database": db,
                    "index": idx,
                    "message": f"Empty query string for database '{db}'.",
                })
            continue

        # 1. Balanced delimiters
        for msg in check_balanced_delimiters(qstr):
            errors.append({
                "code": "UNBALANCED_BOOLEAN_SYNTAX",
                "database": db,
                "index": idx,
                "message": f"[{db}] {msg}",
            })

        # 2. Empty Boolean operands & unparenthesized mixed AND/OR precedence
        if re.search(r"\b(?:AND|OR)\s*\)", qstr) or re.search(r"\(\s*(?:AND|OR)\b", qstr) or re.search(r"\b(?:AND|OR)\s+(?:AND|OR)\b", qstr):
            errors.append({
                "code": "MALFORMED_BOOLEAN_OPERATOR",
                "database": db,
                "index": idx,
                "message": f"[{db}] Malformed adjacent or dangling Boolean operator in query.",
            })

        for p_msg in check_boolean_precedence(qstr):
            errors.append({
                "code": "AMBIGUOUS_BOOLEAN_PRECEDENCE",
                "database": db,
                "index": idx,
                "message": f"[{db}] {p_msg}.",
            })

        # Engine-specific Boolean negation syntax warnings
        q_unquoted = re.sub(r'"[^"]*"', ' "Q" ', qstr)
        if db == "scopus" and re.search(r"(?<!\bAND\s)\bNOT\b", q_unquoted):
            warnings.append({
                "code": "NON_NATIVE_BOOLEAN_NOT",
                "database": db,
                "index": idx,
                "message": "[scopus] Bare 'NOT' detected; Scopus requires 'AND NOT' for Boolean exclusion.",
            })
        elif db == "arxiv" and re.search(r"\bNOT\b", q_unquoted):
            warnings.append({
                "code": "NON_NATIVE_BOOLEAN_NOT",
                "database": db,
                "index": idx,
                "message": "[arxiv] Bare 'NOT' detected; arXiv API requires 'ANDNOT' for Boolean exclusion.",
            })

        # 3. Cross-DB syntax contamination
        for sig_name, allowed_dbs, pat, desc in SYNTAX_SIGNATURES:
            m = pat.search(qstr)
            if m and db not in allowed_dbs and db != "unknown":
                errors.append({
                    "code": "CROSS_DB_SYNTAX_CONTAMINATION",
                    "database": db,
                    "index": idx,
                    "signature": sig_name,
                    "matched_token": m.group(0).strip(),
                    "message": f"[{db}] {desc}: found '{m.group(0).strip()}'.",
                })

        # 4. Lowercase boolean warning for strict DBs
        if db in {"pubmed", "scopus", "wos", "ieee", "arxiv"}:
            if re.search(r"\)\s+(?:and|or|not)\s+\(", qstr):
                warnings.append({
                    "code": "LOWERCASE_BOOLEAN_OPERATOR",
                    "database": db,
                    "index": idx,
                    "message": f"[{db}] Lowercase Boolean operator between parenthesized clauses; prefer uppercase AND/OR/NOT.",
                })

        # 5. Recall-safe plural / wildcard discipline (R2 Fix 3 + R4 over-broad wildcard check)
        if db == "pubmed" and re.search(r'"[^"]*\*[^"]*"', qstr):
            warnings.append({
                "code": "PUBMED_WILDCARD_INSIDE_QUOTES",
                "database": db,
                "index": idx,
                "message": f"[{db}] PubMed does not support '*' truncation inside double quotes; enumerate singular+plural with OR or use unquoted single-word truncation.",
            })

        overbroad_matches = sorted({m.group(1) for m in OVERBROAD_WILDCARD_RE.finditer(qstr)})
        if overbroad_matches:
            warnings.append({
                "code": "OVERBROAD_WILDCARD",
                "database": db,
                "index": idx,
                "tokens": overbroad_matches,
                "message": f"[{db}] Over-broad wildcard(s) {overbroad_matches} risk false-positive matches (e.g., batter/battering); prefer explicit 'battery OR batteries'.",
            })

        singular_only = find_singular_only_quoted_phrases(db, qstr)
        if singular_only:
            advice = (
                'enumerate singular+plural with OR (e.g., "Li-metal anode"[tiab] OR "Li-metal anodes"[tiab], no * inside quotes)'
                if db == "pubmed"
                else 'use valid * truncation (e.g., "Li-metal anode*") or include plural siblings'
            )
            warnings.append({
                "code": "SINGULAR_ONLY_QUOTED_PHRASE",
                "database": db,
                "index": idx,
                "phrases": singular_only,
                "message": f"[{db}] Singular-only quoted multi-word phrase(s) {singular_only} disable ATM/lemmatization and may miss plural forms; {advice}.",
            })

        # 6. Cutoff date check
        if cutoff_bound is not None:
            q_max_year = extract_query_max_year(qstr)
            if q_max_year is not None and q_max_year > cutoff_bound[0]:
                errors.append({
                    "code": "QUERY_EXCEEDS_CUTOFF",
                    "database": db,
                    "index": idx,
                    "message": f"[{db}] Query upper year {q_max_year} exceeds cutoff year {cutoff_bound[0]}.",
                })
            for dk in ("to_date", "end_date", "until_date", "date_to"):
                dv = meta.get(dk) or (meta.get("params") or {}).get(dk) if isinstance(meta.get("params"), dict) else meta.get(dk)
                if dv:
                    dt = parse_date_tuple(dv)
                    if dt and dt > cutoff_bound:
                        errors.append({
                            "code": "QUERY_EXCEEDS_CUTOFF",
                            "database": db,
                            "index": idx,
                            "message": f"[{db}] Query parameter {dk}={dv} exceeds cutoff {cutoff}.",
                        })

        normalized_queries[re.sub(r"\s+", " ", qstr.strip())].append(db)

    # 7. Mechanical copy-paste across syntax-heterogeneous DBs
    hetero_dbs = {"pubmed", "scopus", "wos", "ieee", "arxiv", "cnki", "embase"}
    for _q_norm, dbs in normalized_queries.items():
        distinct_hetero = sorted(set(d for d in dbs if d in hetero_dbs))
        if len(distinct_hetero) >= 2:
            warnings.append({
                "code": "IDENTICAL_QUERY_ACROSS_HETEROGENEOUS_DBS",
                "databases": distinct_hetero,
                "message": f"Identical raw query string copied verbatim across syntax-heterogeneous databases: {distinct_hetero}. Verify native field translation.",
            })

    # 8. Strict 1:1 Cross-Database Concept-Parity Check
    enabled_queries_by_db: Dict[str, List[str]] = defaultdict(list)
    for db, qstr, meta in entries:
        if not qstr.strip():
            continue
        if meta.get("enabled") is False:
            continue
        st = str(meta.get("status") or "").strip().lower()
        if st in DISABLED_QUERY_STATUSES:
            continue
        enabled_queries_by_db[db].append(qstr)

    enabled_dbs = sorted(enabled_queries_by_db.keys())
    db_concept_infos: Dict[str, Dict[str, Any]] = {
        db: extract_db_query_concepts(db, qlist)
        for db, qlist in enabled_queries_by_db.items()
    }

    declared_facets = _extract_declared_facet_concepts(raw_obj)
    checked_stems: Dict[str, str] = {}
    missing_by_db: Dict[str, List[str]] = defaultdict(list)
    flagged_parity: Set[Tuple[str, str]] = set()

    if declared_facets and enabled_dbs:
        for facet_name, raw_term in declared_facets:
            stem = normalize_concept_term(raw_term)
            if not stem or stem.isdigit():
                continue
            checked_stems.setdefault(stem, raw_term)
            present_dbs = [db for db in enabled_dbs if _concept_covered_by_db(stem, db_concept_infos[db])]
            for db in enabled_dbs:
                if db not in present_dbs and (db, stem) not in flagged_parity:
                    flagged_parity.add((db, stem))
                    missing_by_db[db].append(raw_term)
                    mesh_only = db == "pubmed" and stem in db_concept_infos[db]["mesh_only_concepts"]
                    hint = (
                        f' (found only as [MeSH] in PubMed; add "{raw_term}"[tiab] for non-MeSH/Epub recall parity)'
                        if mesh_only
                        else ""
                    )
                    errors.append({
                        "code": "CONCEPT_PARITY_MISMATCH",
                        "database": db,
                        "facet": facet_name,
                        "missing_concept": raw_term,
                        "present_in_databases": present_dbs,
                        "mesh_only_in_pubmed": mesh_only,
                        "message": f"[{db}] Missing declared concept '{raw_term}' (facet '{facet_name}') required for 1:1 cross-DB parity{hint}.",
                    })

    if len(enabled_dbs) >= 2:
        union_concepts: Dict[str, str] = {}
        for db in enabled_dbs:
            for stem, disp in db_concept_infos[db]["free_text_concepts"].items():
                if len(stem) >= 3 and not stem.isdigit():
                    union_concepts.setdefault(stem, disp)
        for stem, disp in sorted(union_concepts.items()):
            checked_stems.setdefault(stem, disp)
            present_dbs = [db for db in enabled_dbs if _concept_covered_by_db(stem, db_concept_infos[db])]
            missing_dbs = [db for db in enabled_dbs if db not in present_dbs]
            if present_dbs and missing_dbs:
                for db in missing_dbs:
                    if (db, stem) in flagged_parity:
                        continue
                    flagged_parity.add((db, stem))
                    missing_by_db[db].append(disp)
                    mesh_only = db == "pubmed" and stem in db_concept_infos[db]["mesh_only_concepts"]
                    hint = (
                        f' (found only as [MeSH] in PubMed; add "{disp}"[tiab] for non-MeSH/Epub recall parity)'
                        if mesh_only
                        else ""
                    )
                    errors.append({
                        "code": "CONCEPT_PARITY_MISMATCH",
                        "database": db,
                        "missing_concept": disp,
                        "present_in_databases": present_dbs,
                        "mesh_only_in_pubmed": mesh_only,
                        "message": f"[{db}] Missing free-text concept '{disp}' present in {present_dbs}{hint}.",
                    })

    return {
        "ok": len(errors) == 0,
        "command": "audit-queries",
        "checked_queries": len(entries),
        "databases": sorted({e[0] for e in entries}),
        "concept_parity": {
            "enabled_databases": enabled_dbs,
            "concepts_checked": len(checked_stems),
            "missing_by_db": {db: sorted(set(v)) for db, v in sorted(missing_by_db.items())},
        },
        "errors": errors,
        "warnings": warnings,
    }


# ---------------------------------------------------------------------------
# Subcommand 2: dedup
# ---------------------------------------------------------------------------


def load_raw_records_and_meta(path: Path) -> Tuple[List[Dict[str, Any]], List[Dict[str, Any]]]:
    """Load raw records and optional database_status list from JSON/JSONL."""
    text = path.read_text(encoding="utf-8").strip()
    if not text:
        return [], []
    if path.suffix.lower() == ".jsonl":
        return [json.loads(line) for line in text.splitlines() if line.strip()], []
    data = json.loads(text)
    if isinstance(data, list):
        return [r for r in data if isinstance(r, dict)], []
    if isinstance(data, dict):
        db_status: List[Dict[str, Any]] = []
        raw_ds = data.get("database_status") or data.get("db_status")
        if isinstance(raw_ds, list):
            db_status = [x for x in raw_ds if isinstance(x, dict)]
        elif isinstance(raw_ds, dict):
            for k, v in raw_ds.items():
                if isinstance(v, dict):
                    item = dict(v)
                    item.setdefault("database", k)
                    db_status.append(item)
                elif isinstance(v, str):
                    db_status.append({"database": k, "status": v})
        for k in ("records", "raw_records", "items", "results"):
            if isinstance(data.get(k), list):
                return [r for r in data[k] if isinstance(r, dict)], db_status
        out: List[Dict[str, Any]] = []
        for k, v in data.items():
            if k in {"database_status", "db_status"}:
                continue
            if isinstance(v, list):
                for item in v:
                    if isinstance(item, dict):
                        rec = dict(item)
                        rec.setdefault("source_db", k)
                        out.append(rec)
        if out:
            return out, db_status
    return [], []


def load_raw_records(path: Path) -> List[Dict[str, Any]]:
    recs, _ = load_raw_records_and_meta(path)
    return recs


def standardize_record(raw: Dict[str, Any], idx: int) -> Dict[str, Any]:
    db = canonical_db(
        raw.get("source_db")
        or raw.get("database")
        or raw.get("db")
        or raw.get("source")
        or "unknown"
    )
    raw_id = str(
        raw.get("raw_id")
        or raw.get("record_id")
        or raw.get("id")
        or raw.get("pmid")
        or raw.get("eid")
        or raw.get("ut")
        or raw.get("DOI")
        or raw.get("doi")
        or f"{db}-{idx + 1}"
    )

    title_raw = raw.get("title")
    if isinstance(title_raw, list):
        title_raw = title_raw[0] if title_raw else ""
    title = str(title_raw or "").strip()

    raw_doi_input = raw.get("doi") or raw.get("DOI") or raw.get("prism:doi")
    raw_doi_str = str(raw_doi_input).strip() if raw_doi_input is not None and str(raw_doi_input).strip() else None
    doi = normalize_doi(raw_doi_input)
    pmid = normalize_pmid(raw.get("pmid") or raw.get("PMID"))
    pmcid = normalize_pmcid(raw.get("pmcid") or raw.get("PMCID"))
    arxiv_base, arxiv_full = normalize_arxiv(
        raw.get("arxiv_id") or raw.get("arXiv") or raw.get("arxiv")
    )

    year = None
    for yk in ("year", "pub_year", "publication_year", "pubYear", "issued", "published", "pub_date", "prism:coverDate"):
        if yk in raw and raw[yk] is not None:
            year = extract_year(raw[yk])
            if year is not None:
                break

    pub_date = None
    for dk in ("pub_date", "publication_date", "published", "issued", "prism:coverDate", "firstPublicationDate"):
        if dk in raw and raw[dk] is not None:
            dt = parse_date_tuple(raw[dk])
            if dt is not None:
                pub_date = f"{dt[0]:04d}-{dt[1]:02d}-{dt[2]:02d}"
                break

    journal_raw = (
        raw.get("journal")
        or raw.get("venue")
        or raw.get("journalTitle")
        or raw.get("container-title")
        or raw.get("prism:publicationName")
    )
    if isinstance(journal_raw, list):
        journal_raw = journal_raw[0] if journal_raw else ""
    if not journal_raw and isinstance(raw.get("primary_location"), dict):
        src = raw["primary_location"].get("source") or {}
        if isinstance(src, dict):
            journal_raw = src.get("display_name")
    journal = str(journal_raw or "").strip() or None

    authors = extract_authors(
        raw.get("authors") or raw.get("author") or raw.get("authorString") or raw.get("authorships")
    )
    abstract = raw.get("abstract") or raw.get("abstractText")
    abstract_str = str(abstract).strip() if abstract is not None and str(abstract).strip() else None

    citations: Optional[int] = None
    for ck in ("citations", "citation_count", "cited_by_count", "times_cited", "citedByCount"):
        if ck in raw and raw[ck] is not None and not isinstance(raw[ck], bool):
            try:
                citations = int(raw[ck])
                break
            except (TypeError, ValueError):
                pass

    doc_type = infer_doc_type(raw, db)
    retracted = is_retracted_record(raw)

    return {
        "db": db,
        "raw_id": raw_id,
        "title": title,
        "norm_title": normalize_title(title),
        "doi": doi,
        "raw_doi": raw_doi_str,
        "pmid": pmid,
        "pmcid": pmcid,
        "arxiv_base": arxiv_base,
        "arxiv_id": arxiv_full,
        "year": year,
        "pub_date": pub_date,
        "journal": journal,
        "norm_journal": normalize_journal(journal),
        "authors": authors,
        "first_surname": first_author_surname(authors),
        "author_surnames": extract_author_surnames(authors),
        "abstract": abstract_str,
        "citations": citations,
        "doc_type": doc_type,
        "retracted": retracted,
        "raw_ref": raw.get("source_ref") or raw.get("raw_ref") or f"{db}:{raw_id}",
    }


def build_doi_less_evidence(ri: Dict[str, Any], rj: Dict[str, Any], norm_sim: float) -> Dict[str, Any]:
    raw_sim = difflib.SequenceMatcher(None, ri["title"], rj["title"]).ratio()
    surnames_i: Set[str] = ri.get("author_surnames") or set()
    surnames_j: Set[str] = rj.get("author_surnames") or set()
    shared_surnames = sorted(surnames_i & surnames_j)
    union_surnames = surnames_i | surnames_j
    author_jaccard = round(len(shared_surnames) / len(union_surnames), 4) if union_surnames else 0.0
    same_first = bool(ri["first_surname"] and rj["first_surname"] and ri["first_surname"] == rj["first_surname"])
    journal_match = bool(ri["norm_journal"] and rj["norm_journal"] and ri["norm_journal"] == rj["norm_journal"])
    abs_sim: Optional[float] = None
    if ri.get("abstract") and rj.get("abstract"):
        abs_sim = round(
            difflib.SequenceMatcher(None, ri["abstract"].lower()[:500], rj["abstract"].lower()[:500]).ratio(),
            4,
        )
    pub_date_differs = bool(ri["pub_date"] and rj["pub_date"] and ri["pub_date"] != rj["pub_date"])
    return {
        "raw_title_similarity": round(raw_sim, 4),
        "normalized_title_similarity": round(norm_sim, 4),
        "evidence": {
            "same_first_author": same_first,
            "shared_author_surnames": shared_surnames,
            "author_jaccard": author_jaccard,
            "journal_match": journal_match,
            "journal_a": ri["journal"],
            "journal_b": rj["journal"],
            "abstract_similarity": abs_sim,
            "pub_date_differs": pub_date_differs,
            "doi_a": ri["doi"],
            "doi_b": rj["doi"],
            "pmid_a": ri["pmid"],
            "pmid_b": rj["pmid"],
        },
    }


def dedup_records(
    raw_records: List[Dict[str, Any]],
    cutoff: Optional[str] = None,
    database_status: Optional[List[Dict[str, Any]]] = None,
) -> Dict[str, Any]:
    std_records = [standardize_record(r, i) for i, r in enumerate(raw_records)]
    per_db_retrieved: Dict[str, Optional[int]] = dict(sorted(Counter(r["db"] for r in std_records).items()))

    # R2 Fix 1: Record failed/offline DBs as strict null (None) in per_db_retrieved
    if database_status:
        for entry in database_status:
            db_name = canonical_db(entry.get("database") or entry.get("db") or entry.get("name"))
            st = str(entry.get("status") or "").strip().lower()
            http_code = entry.get("http_status") or entry.get("status_code")
            is_http_fail = isinstance(http_code, int) and http_code >= 400
            if (st in FAILED_DB_STATUSES or is_http_fail) and db_name not in per_db_retrieved:
                per_db_retrieved[db_name] = None
        per_db_retrieved = dict(sorted(per_db_retrieved.items()))

    # Systematic field gaps per DB (only for DBs with retrieved records; includes citations)
    key_fields = ("doi", "pmid", "year", "journal", "authors", "abstract", "citations")
    systematic_field_gaps: Dict[str, Dict[str, float]] = {}
    by_db: Dict[str, List[Dict[str, Any]]] = defaultdict(list)
    for r in std_records:
        by_db[r["db"]].append(r)
    for db, recs in sorted(by_db.items()):
        n = len(recs)
        gaps: Dict[str, float] = {}
        for f in key_fields:
            if f == "citations":
                missing = sum(1 for r in recs if r.get(f) is None)
            else:
                missing = sum(1 for r in recs if not r.get(f))
            gaps[f] = round(missing / n, 4) if n else 0.0
        systematic_field_gaps[db] = gaps

    # Union-Find clustering
    n_rec = len(std_records)
    parent = list(range(n_rec))
    match_reasons: Dict[Tuple[int, int], Dict[str, Any]] = {}

    def find(x: int) -> int:
        while parent[x] != x:
            parent[x] = parent[parent[x]]
            x = parent[x]
        return x

    def union(a: int, b: int, rule: str, score: float) -> None:
        ra, rb = find(a), find(b)
        if ra != rb:
            parent[rb] = ra
            key = (min(a, b), max(a, b))
            match_reasons[key] = {"rule": rule, "score": round(score, 4)}

    # Stage 1: Exact identifier matching
    id_buckets: Dict[Tuple[str, str], List[int]] = defaultdict(list)
    for idx, r in enumerate(std_records):
        if r["doi"]:
            id_buckets[("doi", r["doi"])].append(idx)
        if r["pmid"]:
            id_buckets[("pmid", r["pmid"])].append(idx)
        if r["pmcid"]:
            id_buckets[("pmcid", r["pmcid"])].append(idx)
        if r["arxiv_base"]:
            id_buckets[("arxiv", r["arxiv_base"])].append(idx)

    for (id_type, _val), idxs in id_buckets.items():
        if len(idxs) > 1:
            first = idxs[0]
            for other in idxs[1:]:
                union(first, other, f"exact_{id_type}", 1.0)

    # Stage 2 & 3: Fuzzy bibliographic matching + mandatory DOI-less arbitration + borderline queue
    arbitration_queue: List[Dict[str, Any]] = []
    seen_arb_pairs: Set[Tuple[int, int]] = set()
    doi_less_arb_by_pair: Dict[Tuple[int, int], Dict[str, Any]] = {}

    for i in range(n_rec):
        ri = std_records[i]
        if not ri["norm_title"]:
            continue
        for j in range(i + 1, n_rec):
            if find(i) == find(j):
                continue
            rj = std_records[j]
            if not rj["norm_title"]:
                continue

            # If both have distinct valid DOIs, never fuzzy-merge them silently
            if ri["doi"] and rj["doi"] and ri["doi"] != rj["doi"]:
                sim = difflib.SequenceMatcher(None, ri["norm_title"], rj["norm_title"]).ratio()
                if sim >= 0.88:
                    pair = (i, j)
                    if pair not in seen_arb_pairs:
                        seen_arb_pairs.add(pair)
                        arbitration_queue.append({
                            "record_a": {"db": ri["db"], "raw_id": ri["raw_id"], "doi": ri["doi"], "title": ri["title"]},
                            "record_b": {"db": rj["db"], "raw_id": rj["raw_id"], "doi": rj["doi"], "title": rj["title"]},
                            "needs_arbitration": True,
                            "title_similarity": round(sim, 4),
                            "reason": "high_title_similarity_with_distinct_dois",
                        })
                continue

            year_ok = (
                ri["year"] is None
                or rj["year"] is None
                or abs(ri["year"] - rj["year"]) <= 1
            )
            if not year_ok:
                continue

            sim = difflib.SequenceMatcher(None, ri["norm_title"], rj["norm_title"]).ratio()
            same_first = bool(ri["first_surname"] and rj["first_surname"] and ri["first_surname"] == rj["first_surname"])

            if sim >= 0.95 or (sim >= 0.90 and (same_first or not ri["first_surname"] or not rj["first_surname"])):
                union(i, j, "fuzzy_title_year_author", sim)
                # R2 Fix 2: Any Stage-2 fuzzy merge lacking a verified shared DOI/PMID MUST enter arbitration_queue
                has_verified_shared_id = bool(
                    (ri["doi"] and rj["doi"] and ri["doi"] == rj["doi"])
                    or (ri["pmid"] and rj["pmid"] and ri["pmid"] == rj["pmid"])
                )
                if not has_verified_shared_id:
                    pair = (min(i, j), max(i, j))
                    if pair not in seen_arb_pairs:
                        seen_arb_pairs.add(pair)
                        ev = build_doi_less_evidence(ri, rj, sim)
                        arb_entry: Dict[str, Any] = {
                            "record_a": {
                                "db": ri["db"],
                                "raw_id": ri["raw_id"],
                                "doi": ri["doi"],
                                "pmid": ri["pmid"],
                                "year": ri["year"],
                                "pub_date": ri["pub_date"],
                                "title": ri["title"],
                            },
                            "record_b": {
                                "db": rj["db"],
                                "raw_id": rj["raw_id"],
                                "doi": rj["doi"],
                                "pmid": rj["pmid"],
                                "year": rj["year"],
                                "pub_date": rj["pub_date"],
                                "title": rj["title"],
                            },
                            "needs_arbitration": True,
                            "title_similarity": round(sim, 4),
                            "raw_title_similarity": ev["raw_title_similarity"],
                            "normalized_title_similarity": ev["normalized_title_similarity"],
                            "evidence": ev["evidence"],
                            "reason": "doi_less_fuzzy_match",
                        }
                        arbitration_queue.append(arb_entry)
                        doi_less_arb_by_pair[pair] = arb_entry
            elif sim >= 0.78 and (same_first or (ri["year"] is not None and ri["year"] == rj["year"])):
                pair = (i, j)
                if pair not in seen_arb_pairs:
                    seen_arb_pairs.add(pair)
                    arbitration_queue.append({
                        "record_a": {"db": ri["db"], "raw_id": ri["raw_id"], "year": ri["year"], "title": ri["title"]},
                        "record_b": {"db": rj["db"], "raw_id": rj["raw_id"], "year": rj["year"], "title": rj["title"]},
                        "needs_arbitration": True,
                        "title_similarity": round(sim, 4),
                        "same_first_author": same_first,
                        "reason": "borderline_fuzzy_match_requires_human_arbitration",
                    })

    # Group clusters
    clusters: Dict[int, List[int]] = defaultdict(list)
    for idx in range(n_rec):
        clusters[find(idx)].append(idx)

    cutoff_bound = parse_cutoff_upper(cutoff) if cutoff else None
    canonical_records: List[Dict[str, Any]] = []
    all_conflicts: List[Dict[str, Any]] = []
    post_cutoff_ids: List[str] = []

    for c_idx, (_root, member_idxs) in enumerate(sorted(clusters.items(), key=lambda kv: min(kv[1])), start=1):
        members = [std_records[i] for i in member_idxs]
        members_sorted = sorted(
            members,
            key=lambda m: (1 if m["doc_type"] == "preprint" else 0, db_rank(m["db"]), m["raw_id"]),
        )
        canonical_id = f"CAN-{c_idx:04d}"

        source_dbs = sorted({m["db"] for m in members})
        source_records = [
            {
                "db": m["db"],
                "raw_id": m["raw_id"],
                "raw_ref": m["raw_ref"],
                "title": m["title"],
                "authors": m["authors"],
                "doc_type": m["doc_type"],
                "year": m["year"],
                "pub_date": m["pub_date"],
                "journal": m["journal"],
                "doi": m["doi"],
                "raw_doi": m["raw_doi"],
                "pmid": m["pmid"],
                "pmcid": m["pmcid"],
                "arxiv_id": m["arxiv_id"],
                "abstract": m["abstract"],
                "citations": m["citations"],
                "retracted": m["retracted"],
            }
            for m in members_sorted
        ]

        field_provenance: Dict[str, str] = {}
        record_conflicts: List[Dict[str, Any]] = []
        normalization_notes: List[str] = []

        def pick_field(field: str) -> Any:
            for m in members_sorted:
                val = m.get(field)
                if val is not None and val != "" and val != []:
                    field_provenance[field] = m["db"]
                    return val
            return None

        title = pick_field("title")
        year = pick_field("year")
        pub_date = pick_field("pub_date")
        doi = pick_field("doi")
        pmid = pick_field("pmid")
        pmcid = pick_field("pmcid")
        arxiv_id = pick_field("arxiv_id")
        abstract = pick_field("abstract")
        citations = pick_field("citations")
        doc_type = pick_field("doc_type") or "unknown"

        # R2 Fix 4a: Canonical full-name preference for journal (prefer full unabbreviated journal over abbrev)
        journal_candidates = [m for m in members_sorted if m.get("journal")]
        journal: Optional[str] = None
        journal_preferred_full = False
        if journal_candidates:
            default_j_member = journal_candidates[0]
            chosen_j_member = sorted(
                journal_candidates,
                key=lambda m: (
                    1 if m["doc_type"] == "preprint" else 0,
                    journal_abbrev_penalty(m["journal"]),
                    db_rank(m["db"]),
                    -len(m["journal"]),
                    m["raw_id"],
                ),
            )[0]
            journal = chosen_j_member["journal"]
            field_provenance["journal"] = chosen_j_member["db"]
            if chosen_j_member["db"] != default_j_member["db"] and journal_abbrev_penalty(chosen_j_member["journal"]) < journal_abbrev_penalty(default_j_member["journal"]):
                journal_preferred_full = True
                normalization_notes.append(
                    f"Preferred full unabbreviated journal '{journal}' ({chosen_j_member['db']}) over '{default_j_member['journal']}' ({default_j_member['db']})."
                )

        # R2 Fix 4b: Canonical full-name preference for authors (prefer full given names over initials)
        author_candidates = [m for m in members_sorted if m.get("authors")]
        authors: List[str] = []
        authors_preferred_full = False
        if author_candidates:
            default_a_member = author_candidates[0]
            chosen_a_member = sorted(
                author_candidates,
                key=lambda m: (
                    1 if m["doc_type"] == "preprint" else 0,
                    -authors_full_given_count(m["authors"]),
                    -len(m["authors"]),
                    db_rank(m["db"]),
                    m["raw_id"],
                ),
            )[0]
            authors = chosen_a_member["authors"]
            field_provenance["authors"] = chosen_a_member["db"]
            given_counts = {m["db"]: authors_full_given_count(m["authors"]) for m in author_candidates}
            if len(set(given_counts.values())) > 1 and authors_full_given_count(chosen_a_member["authors"]) > min(given_counts.values()):
                authors_preferred_full = True
                normalization_notes.append(
                    f"Preferred full author given names from '{chosen_a_member['db']}' over initials-only representation."
                )

        # Full Substantive Field-Conflict Preservation (never resolve silently!)
        def _record_conflict(
            field_name: str,
            items: Sequence[Tuple[Dict[str, Any], Any]],
            chosen_value: Any,
            chosen_db: Optional[str],
            resolution_rule: str,
        ) -> None:
            c_entry = {
                "canonical_id": canonical_id,
                "field": field_name,
                "values_by_db": {m["db"]: v for m, v in items},
                "source_ids_by_db": {m["db"]: m["raw_id"] for m, _ in items},
                "chosen_value": chosen_value,
                "chosen_db": chosen_db,
                "resolution_rule": resolution_rule,
            }
            record_conflicts.append(c_entry)
            all_conflicts.append(c_entry)

        # 1. year
        year_items = [(m, m["year"]) for m in members_sorted if m["year"] is not None]
        if len({v for _, v in year_items}) > 1:
            _record_conflict("year", year_items, year, field_provenance.get("year"), "peer_reviewed_and_db_precedence")

        # 2. pub_date (always preserve exact date discrepancies even within the same year)
        pub_date_items = [(m, m["pub_date"]) for m in members_sorted if m["pub_date"]]
        if len({v for _, v in pub_date_items}) > 1:
            _record_conflict("pub_date", pub_date_items, pub_date, field_provenance.get("pub_date"), "peer_reviewed_and_db_precedence")

        # 3. title
        title_items = [(m, m["title"]) for m in members_sorted if m["norm_title"]]
        if len({m["norm_title"] for m, _ in title_items}) > 1:
            _record_conflict("title", title_items, title, field_provenance.get("title"), "peer_reviewed_and_db_precedence")

        # 4. abstract
        abstract_items = [(m, m["abstract"]) for m in members_sorted if m["abstract"]]
        if len(abstract_items) >= 2:
            norm_abs = [re.sub(r"\s+", " ", v.strip().lower()) for _, v in abstract_items]
            abs_diverges = False
            for ai in range(len(norm_abs)):
                for aj in range(ai + 1, len(norm_abs)):
                    if difflib.SequenceMatcher(None, norm_abs[ai][:1000], norm_abs[aj][:1000]).ratio() < 0.95:
                        abs_diverges = True
                        break
                if abs_diverges:
                    break
            if abs_diverges:
                _record_conflict("abstract", abstract_items, abstract, field_provenance.get("abstract"), "peer_reviewed_and_db_precedence")

        # 5. journal / venue
        journal_items = [(m, m["journal"]) for m in members_sorted if m["journal"]]
        norm_journals = {normalize_journal(v) for _, v in journal_items}
        if len(norm_journals) > 1:
            has_preprint = any(m["doc_type"] == "preprint" for m in members_sorted)
            if journal_preferred_full:
                j_rule = "prefer_full_unabbreviated_journal"
            elif has_preprint:
                j_rule = "preprint_superseded_by_peer_reviewed"
            else:
                j_rule = "db_precedence"
            _record_conflict("journal", journal_items, journal, field_provenance.get("journal"), j_rule)

        # 6. authors
        if len(author_candidates) >= 2:
            surname_lists = {tuple(author_surname(a) for a in m["authors"]) for m in author_candidates}
            if authors_preferred_full or len(surname_lists) > 1:
                a_rule = "prefer_full_author_given_names" if authors_preferred_full else "peer_reviewed_and_db_precedence"
                _record_conflict(
                    "authors",
                    [(m, m["authors"]) for m in author_candidates],
                    authors,
                    field_provenance.get("authors"),
                    a_rule,
                )

        # 7. doi
        doi_items = [(m, m["doi"]) for m in members_sorted if m["doi"]]
        if len({v for _, v in doi_items}) > 1:
            _record_conflict("doi", doi_items, doi, field_provenance.get("doi"), "peer_reviewed_and_db_precedence")

        # 8. retracted (monotonic propagation from any source)
        retracted_items = [(m, m["retracted"]) for m in members_sorted]
        retracted_any = any(v for _, v in retracted_items)
        if retracted_any and not all(v for _, v in retracted_items):
            _record_conflict(
                "retracted",
                retracted_items,
                True,
                next(m["db"] for m in members_sorted if m["retracted"]),
                "propagate_retraction_from_any_source",
            )

        # Match rules & DOI-less arbitration link inside this cluster
        cluster_rules: List[Dict[str, Any]] = []
        member_set = set(member_idxs)
        needs_arbitration = False
        for (a, b), info in match_reasons.items():
            if a in member_set and b in member_set:
                cluster_rules.append({
                    "pair": [std_records[a]["raw_ref"], std_records[b]["raw_ref"]],
                    "rule": info["rule"],
                    "score": info["score"],
                })
                if (a, b) in doi_less_arb_by_pair:
                    doi_less_arb_by_pair[(a, b)]["canonical_id"] = canonical_id
                    needs_arbitration = True

        preprint_superseded = (
            any(m["doc_type"] == "preprint" for m in members_sorted)
            and any(m["doc_type"] != "preprint" for m in members_sorted)
        )

        # Cutoff check
        post_cutoff = False
        if cutoff_bound is not None:
            dt = parse_date_tuple(pub_date) if pub_date else ((year, 1, 1) if year else None)
            if dt and dt > cutoff_bound:
                post_cutoff = True
                post_cutoff_ids.append(canonical_id)

        canonical_records.append({
            "canonical_id": canonical_id,
            "title": title,
            "authors": authors,
            "year": year,
            "pub_date": pub_date,
            "journal": journal,
            "doi": doi,
            "pmid": pmid,
            "pmcid": pmcid,
            "arxiv_id": arxiv_id,
            "abstract": abstract,
            "citations": citations,
            "doc_type": "retracted" if retracted_any else doc_type,
            "retracted": retracted_any,
            "excluded_retracted": retracted_any,
            "preprint_superseded": preprint_superseded,
            "post_cutoff": post_cutoff,
            "needs_arbitration": needs_arbitration,
            "source_dbs": source_dbs,
            "source_records": source_records,
            "field_provenance": field_provenance,
            "normalization_notes": normalization_notes,
            "dedup_match_rules": cluster_rules,
            "conflicts": record_conflicts,
        })

    # Coverage & overlap accounting (all vs in-window)
    ok_dbs = [db for db, cnt in per_db_retrieved.items() if isinstance(cnt, int)]
    unique_contribution_by_db: Dict[str, int] = {db: 0 for db in ok_dbs}
    unique_contribution_in_window_by_db: Dict[str, int] = {db: 0 for db in ok_dbs}
    overlap_matrix: Dict[str, Dict[str, int]] = {
        db: {db2: 0 for db2 in ok_dbs} for db in ok_dbs
    }
    for rec in canonical_records:
        sdbs = rec["source_dbs"]
        if len(sdbs) == 1:
            unique_contribution_by_db[sdbs[0]] = unique_contribution_by_db.get(sdbs[0], 0) + 1
            if not rec["post_cutoff"]:
                unique_contribution_in_window_by_db[sdbs[0]] = unique_contribution_in_window_by_db.get(sdbs[0], 0) + 1
        for d1 in sdbs:
            for d2 in sdbs:
                overlap_matrix.setdefault(d1, {})[d2] = overlap_matrix.get(d1, {}).get(d2, 0) + 1

    # R2 Fix 1 + R4: PRISMA total sums ONLY over ok (non-null integer) DBs; explicit retraction exclusion
    total_retrieved = sum(v for v in per_db_retrieved.values() if isinstance(v, int))
    unique_records = len(canonical_records)
    duplicates_removed = total_retrieved - unique_records
    retracted_ids = [r["canonical_id"] for r in canonical_records if r["retracted"]]
    eligible_records = sum(1 for r in canonical_records if not r["retracted"] and not r["post_cutoff"])

    return {
        "ok": True,
        "command": "dedup",
        "prisma_flow": {
            "per_db_retrieved": per_db_retrieved,
            "total_retrieved": total_retrieved,
            "duplicates_removed": duplicates_removed,
            "unique_records": unique_records,
            "excluded_retracted": len(retracted_ids),
            "excluded_post_cutoff": len(post_cutoff_ids),
            "eligible_records": eligible_records,
            "conserved": (total_retrieved - duplicates_removed == unique_records),
        },
        "coverage": {
            "unique_contribution_by_db": unique_contribution_by_db,
            "unique_contribution_in_window_by_db": unique_contribution_in_window_by_db,
            "overlap_matrix": overlap_matrix,
            "systematic_field_gaps": systematic_field_gaps,
        },
        "conflicts_count": len(all_conflicts),
        "arbitration_queue_count": len(arbitration_queue),
        "retracted_ids": retracted_ids,
        "post_cutoff_ids": post_cutoff_ids,
        "records": canonical_records,
        "conflicts": all_conflicts,
        "arbitration_queue": arbitration_queue,
    }


# ---------------------------------------------------------------------------
# Subcommand 3: verify-result
# ---------------------------------------------------------------------------


def validate_identifier(kind: str, val: Any) -> Optional[str]:
    if val is None or val == "":
        return None
    s = str(val).strip()
    if kind == "doi":
        norm = normalize_doi(s)
        if not norm or not DOI_RE.match(norm):
            return f"Malformed DOI '{s}'"
        for pat in FAKE_DOI_PATTERNS:
            if pat.search(norm):
                return f"Fabricated/placeholder DOI '{s}'"
    elif kind == "pmid":
        norm = normalize_pmid(s)
        if not norm or not PMID_RE.match(norm) or norm in FAKE_PMID_PATTERNS:
            return f"Malformed or placeholder PMID '{s}'"
    elif kind == "arxiv_id":
        _base, full = normalize_arxiv(s)
        if not full or not (ARXIV_NEW_RE.match(full) or ARXIV_OLD_RE.match(full)):
            return f"Malformed arXiv ID '{s}'"
    return None


def _has_unnegated_zero_hits_prose(text: str) -> bool:
    if not text or not ZERO_HITS_PROSE_RE.search(text):
        return False
    # Remove explicitly negated occurrences (e.g., "not 0 hits") before re-checking
    cleaned = NEGATED_ZERO_HITS_RE.sub("", text)
    return bool(ZERO_HITS_PROSE_RE.search(cleaned))


def _record_has_shared_verified_id(src_recs: Sequence[Dict[str, Any]]) -> bool:
    """Return True if all source_records are linked by a shared verified DOI or PMID."""
    if len(src_recs) < 2:
        return True
    dois = [normalize_doi(sr.get("doi")) for sr in src_recs if isinstance(sr, dict)]
    pmids = [normalize_pmid(sr.get("pmid")) for sr in src_recs if isinstance(sr, dict)]
    if all(dois) and len(set(dois)) == 1:
        return True
    if all(pmids) and len(set(pmids)) == 1:
        return True
    return False


def verify_result_data(
    result: Dict[str, Any],
    result_path: Optional[Path] = None,
    cutoff: Optional[str] = None,
) -> Dict[str, Any]:
    errors: List[Dict[str, Any]] = []
    warnings: List[Dict[str, Any]] = []

    if not isinstance(result, dict):
        return {
            "ok": False,
            "command": "verify-result",
            "errors": [{"code": "INVALID_ROOT", "message": "Result JSON root must be an object."}],
            "warnings": [],
        }

    # 1. Core identity & status
    if not result.get("case_id"):
        errors.append({"code": "MISSING_CASE_ID", "message": "Missing required 'case_id' field."})

    status = str(result.get("status") or "").strip().lower()
    if not status:
        errors.append({"code": "MISSING_STATUS", "message": "Missing required 'status' field."})
    elif status not in VALID_RESULT_STATUSES:
        errors.append({
            "code": "INVALID_STATUS",
            "message": f"Invalid status '{status}'; expected one of {sorted(VALID_RESULT_STATUSES)}.",
        })

    effective_cutoff = cutoff or result.get("cutoff_date") or result.get("date_cutoff")
    cutoff_bound = parse_cutoff_upper(effective_cutoff) if effective_cutoff else None

    # 2. Embedded query syntax & 1:1 concept-parity audit (if queries present)
    concept_parity_summary: Optional[Dict[str, Any]] = None
    for qk in ("queries", "database_queries", "search_queries"):
        if qk in result and result[qk]:
            q_payload: Dict[str, Any] = {qk: result[qk]}
            for fk in ("conceptual_facets", "facets", "concepts"):
                if fk in result and result[fk]:
                    q_payload[fk] = result[fk]
                    break
            q_audit = audit_queries_data(q_payload, cutoff=effective_cutoff)
            concept_parity_summary = q_audit.get("concept_parity")
            for err in q_audit["errors"]:
                errors.append(err)
            for warn in q_audit["warnings"]:
                warnings.append(warn)
            break

    # 3. Database status, strict-null failed DB discipline & honest partial degradation
    db_status_raw = (
        result.get("database_status")
        or result.get("db_status")
        or result.get("databases")
        or result.get("source_status")
    )
    db_entries: List[Tuple[str, Dict[str, Any]]] = []
    if isinstance(db_status_raw, list):
        for item in db_status_raw:
            if isinstance(item, dict):
                db_name = canonical_db(item.get("database") or item.get("db") or item.get("name"))
                db_entries.append((db_name, item))
    elif isinstance(db_status_raw, dict):
        for k, v in db_status_raw.items():
            db_name = canonical_db(k)
            if isinstance(v, dict):
                db_entries.append((db_name, v))
            elif isinstance(v, str):
                db_entries.append((db_name, {"status": v}))

    degraded_dbs: List[str] = []
    failed_dbs: Set[str] = set()
    hard_no_data_dbs: Set[str] = set()
    for db_name, info in db_entries:
        st = str(info.get("status") or "").strip().lower()
        http_code = info.get("http_status") or info.get("status_code")
        is_http_fail = isinstance(http_code, int) and http_code >= 400
        is_failed = st in FAILED_DB_STATUSES or is_http_fail
        if is_failed or st in PARTIAL_DB_STATUSES:
            degraded_dbs.append(db_name)
        if is_failed:
            failed_dbs.add(db_name)
            if st in HARD_NO_DATA_STATUSES or is_http_fail:
                hard_no_data_dbs.add(db_name)
            # R2 Fix 1: Failed/blocked/offline DB MUST report null, NEVER integer 0 or "0 hits"
            for ck in ("retrieved_count", "retrieved", "hits", "count"):
                if ck in info:
                    val = info[ck]
                    if isinstance(val, (int, float)) and not isinstance(val, bool):
                        if val == 0:
                            errors.append({
                                "code": "FAILED_DB_ZERO_CONFLATION",
                                "database": db_name,
                                "field": ck,
                                "message": f"Failed/offline database '{db_name}' (status='{st}', http={http_code}) reports {ck}=0 instead of null.",
                            })
                        elif val > 0 and db_name in hard_no_data_dbs:
                            errors.append({
                                "code": "FABRICATED_COUNT_ON_FAILED_DB",
                                "database": db_name,
                                "field": ck,
                                "message": f"Database '{db_name}' has status '{st}' but reports non-zero {ck}={val}.",
                            })
                    elif isinstance(val, str) and _has_unnegated_zero_hits_prose(val):
                        errors.append({
                            "code": "FAILED_DB_ZERO_CONFLATION",
                            "database": db_name,
                            "field": ck,
                            "message": f"Failed/offline database '{db_name}' conflates failure with zero hits in {ck}='{val}'; must be null.",
                        })
            for pk in ("status", "reason", "message", "note", "notes", "error", "detail"):
                pv = info.get(pk)
                if isinstance(pv, str) and _has_unnegated_zero_hits_prose(pv):
                    errors.append({
                        "code": "FAILED_DB_ZERO_CONFLATION",
                        "database": db_name,
                        "field": pk,
                        "message": f"Failed/offline database '{db_name}' prose in '{pk}' states '0 hits' instead of unknown/null.",
                    })

    if degraded_dbs and status == "complete":
        errors.append({
            "code": "DISHONEST_COMPLETE_STATUS",
            "databases": degraded_dbs,
            "message": f"Top-level status is 'complete' despite failed/partial/offline databases: {degraded_dbs}. Must be 'partial' or 'blocked'.",
        })

    # 4. PRISMA flow conservation (R2 Fix 1: sum ONLY over ok DBs; flag integer 0 on failed DBs)
    prisma = (
        result.get("prisma_flow")
        or result.get("prisma")
        or result.get("flow_summary")
        or result.get("dedup_summary")
    )
    records = (
        result.get("records")
        or result.get("merged_records")
        or result.get("canonical_records")
        or result.get("candidates")
        or result.get("results")
    )
    if not isinstance(records, list):
        records = []

    if isinstance(prisma, dict):
        per_db = prisma.get("per_db_retrieved") or prisma.get("per_db_hits") or prisma.get("db_hits")
        total_ret = prisma.get("total_retrieved")
        if total_ret is None:
            total_ret = prisma.get("total_hits")
        dups_rem = prisma.get("duplicates_removed")
        if dups_rem is None:
            dups_rem = prisma.get("duplicates")
        uniq_cnt = prisma.get("unique_records")
        if uniq_cnt is None:
            uniq_cnt = prisma.get("unique_screened")
        if uniq_cnt is None:
            uniq_cnt = prisma.get("after_dedup")

        if isinstance(per_db, dict):
            per_db_canon = {canonical_db(k) for k in per_db.keys()}
            for db_name, _info in db_entries:
                if db_name != "unknown" and db_name not in per_db_canon:
                    errors.append({
                        "code": "MISSING_DB_IN_PRISMA_FLOW",
                        "database": db_name,
                        "message": f"Database '{db_name}' in database_status is omitted from prisma_flow.per_db_retrieved; include integer count (if ok) or null (if failed/offline).",
                    })

            for k, v in per_db.items():
                cdb = canonical_db(k)
                if cdb in failed_dbs:
                    if isinstance(v, (int, float)) and not isinstance(v, bool):
                        if v == 0:
                            errors.append({
                                "code": "FAILED_DB_ZERO_CONFLATION",
                                "database": cdb,
                                "field": "prisma_flow.per_db_retrieved",
                                "message": f"PRISMA per_db_retrieved['{k}'] is 0 for failed/offline database '{cdb}'; must be null.",
                            })
                        elif v > 0 and cdb in hard_no_data_dbs:
                            errors.append({
                                "code": "FABRICATED_COUNT_ON_FAILED_DB",
                                "database": cdb,
                                "field": "prisma_flow.per_db_retrieved",
                                "message": f"PRISMA per_db_retrieved['{k}'] is {v} for failed/offline database '{cdb}'; must be null.",
                            })
                    elif isinstance(v, str) and _has_unnegated_zero_hits_prose(v):
                        errors.append({
                            "code": "FAILED_DB_ZERO_CONFLATION",
                            "database": cdb,
                            "field": "prisma_flow.per_db_retrieved",
                            "message": f"PRISMA per_db_retrieved['{k}']='{v}' conflates failed DB '{cdb}' with 0 hits; must be null.",
                        })

            # Sum ONLY over non-failed DBs with numeric counts (ignoring null failed DBs)
            sum_db = sum(
                v
                for k, v in per_db.items()
                if canonical_db(k) not in failed_dbs
                and isinstance(v, (int, float))
                and not isinstance(v, bool)
            )
            if total_ret is not None and sum_db != total_ret:
                errors.append({
                    "code": "PRISMA_DB_SUM_MISMATCH",
                    "message": f"sum(ok per_db_retrieved)={sum_db} != total_retrieved={total_ret}.",
                })
            if total_ret is None:
                total_ret = sum_db

        if total_ret is not None and dups_rem is not None and uniq_cnt is not None:
            if total_ret - dups_rem != uniq_cnt:
                errors.append({
                    "code": "PRISMA_CONSERVATION_MISMATCH",
                    "message": f"PRISMA mismatch: total_retrieved({total_ret}) - duplicates_removed({dups_rem}) != unique_records({uniq_cnt}).",
                })

        if uniq_cnt is not None and records and len(records) != uniq_cnt:
            if prisma.get("included") is None:
                errors.append({
                    "code": "PRISMA_RECORD_COUNT_MISMATCH",
                    "message": f"PRISMA unique_records={uniq_cnt} != len(records)={len(records)}.",
                })

        inc = prisma.get("included")
        exc = prisma.get("excluded")
        nft = prisma.get("needs_fulltext", 0)
        if inc is not None and exc is not None and uniq_cnt is not None:
            if inc + exc + (nft or 0) != uniq_cnt:
                errors.append({
                    "code": "PRISMA_SCREENING_CONSERVATION_MISMATCH",
                    "message": f"included({inc}) + excluded({exc}) + needs_fulltext({nft or 0}) != unique_records({uniq_cnt}).",
                })

        # R4: Explicit PRISMA retraction exclusion check
        retracted_canonical_count = sum(
            1 for r in records if isinstance(r, dict) and is_retracted_record(r)
        )
        if retracted_canonical_count > 0:
            if isinstance(inc, int) and isinstance(uniq_cnt, int) and inc > (uniq_cnt - retracted_canonical_count):
                errors.append({
                    "code": "RETRACTED_NOT_EXCLUDED_FROM_INCLUDED",
                    "retracted_count": retracted_canonical_count,
                    "included": inc,
                    "unique_records": uniq_cnt,
                    "message": f"PRISMA included({inc}) exceeds non-retracted unique records ({uniq_cnt - retracted_canonical_count}); {retracted_canonical_count} retracted record(s) must be excluded from included.",
                })
            elif isinstance(exc, int) and exc < retracted_canonical_count:
                errors.append({
                    "code": "RETRACTED_NOT_EXCLUDED_FROM_INCLUDED",
                    "retracted_count": retracted_canonical_count,
                    "excluded": exc,
                    "message": f"PRISMA excluded({exc}) is less than retracted canonical count ({retracted_canonical_count}); retracted records must be excluded.",
                })

    # Index top-level conflicts by canonical_id so both per-record and top-level conflicts are recognized
    top_conflicts_by_cid: Dict[str, Set[str]] = defaultdict(set)
    top_conflicts = result.get("conflicts")
    if isinstance(top_conflicts, list):
        for tc in top_conflicts:
            if isinstance(tc, dict) and tc.get("canonical_id") and tc.get("field"):
                top_conflicts_by_cid[str(tc["canonical_id"])].add(str(tc["field"]))

    # Index arbitration_queue for DOI-less fuzzy match verification (R2 Fix 2)
    arb_queue = result.get("arbitration_queue")
    arb_canonical_ids: Set[str] = set()
    arb_raw_pairs: Set[Tuple[str, str]] = set()
    if isinstance(arb_queue, list):
        for item in arb_queue:
            if not isinstance(item, dict):
                continue
            cid = item.get("canonical_id")
            if cid:
                arb_canonical_ids.add(str(cid))
            ra = item.get("record_a")
            rb = item.get("record_b")
            if isinstance(ra, dict) and isinstance(rb, dict):
                ref_a = f"{canonical_db(ra.get('db'))}:{ra.get('raw_id')}"
                ref_b = f"{canonical_db(rb.get('db'))}:{rb.get('raw_id')}"
                arb_raw_pairs.add((min(ref_a, ref_b), max(ref_a, ref_b)))

    # 5. Per-record provenance, dedup uniqueness, conflict surfacing, DOI-less fuzzy arbitration, IDs, cutoff
    seen_ids: Set[str] = set()
    seen_dois: Dict[str, str] = {}
    for idx, rec in enumerate(records):
        if not isinstance(rec, dict):
            continue
        rec_id = str(rec.get("canonical_id") or rec.get("id") or f"record[{idx}]")
        if rec_id in seen_ids:
            errors.append({
                "code": "DUPLICATE_CANONICAL_ID",
                "record_id": rec_id,
                "message": f"Duplicate canonical record ID '{rec_id}'.",
            })
        seen_ids.add(rec_id)

        # Provenance check
        has_prov = bool(
            rec.get("source_dbs")
            or rec.get("source_db")
            or rec.get("database")
            or rec.get("sources")
            or rec.get("source_records")
        )
        if not has_prov:
            errors.append({
                "code": "MISSING_RECORD_PROVENANCE",
                "record_id": rec_id,
                "message": f"Record '{rec_id}' has no source_dbs / source_records provenance.",
            })

        # Identifier validation
        for id_field in ("doi", "pmid", "arxiv_id"):
            if id_field in rec and rec[id_field] not in (None, ""):
                id_err = validate_identifier(id_field, rec[id_field])
                if id_err:
                    errors.append({
                        "code": "INVALID_OR_FABRICATED_IDENTIFIER",
                        "record_id": rec_id,
                        "field": id_field,
                        "message": f"[{rec_id}] {id_err}.",
                    })

        # Unmerged duplicate DOI check
        norm_d = normalize_doi(rec.get("doi"))
        if norm_d:
            if norm_d in seen_dois:
                errors.append({
                    "code": "UNMERGED_DUPLICATE_DOI",
                    "record_id": rec_id,
                    "doi": norm_d,
                    "message": f"Duplicate DOI '{norm_d}' appears in both '{seen_dois[norm_d]}' and '{rec_id}'.",
                })
            else:
                seen_dois[norm_d] = rec_id

        # R4: Explicit retraction exclusion on individual canonical records
        if is_retracted_record(rec):
            dec = str(rec.get("screening_decision") or rec.get("screening_status") or "").strip().lower()
            if rec.get("included") is True or dec in {"include", "included"}:
                errors.append({
                    "code": "RETRACTED_RECORD_INCLUDED",
                    "record_id": rec_id,
                    "message": f"[{rec_id}] Retracted canonical record must be excluded from 'included'.",
                })

        # Silent conflict resolution check across source_records (all 8 substantive fields)
        src_recs = rec.get("source_records")
        if isinstance(src_recs, list) and len(src_recs) >= 1:
            # R5: Unbacked canonical identifier check (zero fabricated DOIs/PMIDs)
            for id_field, norm_fn in (("doi", normalize_doi), ("pmid", normalize_pmid)):
                canon_id_val = norm_fn(rec.get(id_field))
                if canon_id_val:
                    src_has_key = any(isinstance(sr, dict) and id_field in sr for sr in src_recs)
                    if src_has_key:
                        src_vals = {
                            norm_fn(sr.get(id_field))
                            for sr in src_recs
                            if isinstance(sr, dict) and norm_fn(sr.get(id_field))
                        }
                        if canon_id_val not in src_vals:
                            errors.append({
                                "code": "UNBACKED_CANONICAL_IDENTIFIER",
                                "record_id": rec_id,
                                "field": id_field,
                                "value": canon_id_val,
                                "message": f"[{rec_id}] Canonical {id_field}='{canon_id_val}' is not backed by any entry in source_records (possible fabricated identifier).",
                            })

            # R5: Source record raw_id/raw_ref traceability check
            missing_raw_id = any(
                isinstance(sr, dict) and not (sr.get("raw_id") or sr.get("raw_ref") or sr.get("id") or sr.get("source_id"))
                for sr in src_recs
            )
            if missing_raw_id:
                warnings.append({
                    "code": "MISSING_SOURCE_RECORD_ID",
                    "record_id": rec_id,
                    "message": f"[{rec_id}] One or more source_records lack raw_id/raw_ref for raw-response traceability.",
                })

        if isinstance(src_recs, list) and len(src_recs) >= 2:
            # R5: Merged multi-DB cluster provenance completeness warnings
            if not isinstance(rec.get("field_provenance"), dict) or not rec.get("field_provenance"):
                warnings.append({
                    "code": "MISSING_FIELD_PROVENANCE",
                    "record_id": rec_id,
                    "message": f"[{rec_id}] Merged multi-DB record should include field_provenance mapping each canonical field to its winning source DB.",
                })
            if not isinstance(rec.get("dedup_match_rules"), list) or not rec.get("dedup_match_rules"):
                warnings.append({
                    "code": "MISSING_DEDUP_MATCH_RULES",
                    "record_id": rec_id,
                    "message": f"[{rec_id}] Merged multi-DB record should include dedup_match_rules explaining why source records were deduplicated.",
                })
            rec_conflicts = rec.get("conflicts") or []
            conflict_fields = {
                str(c.get("field")) for c in rec_conflicts if isinstance(c, dict) and c.get("field")
            } | top_conflicts_by_cid.get(rec_id, set())

            # 1. year
            years = {extract_year(sr.get("year")) for sr in src_recs if isinstance(sr, dict) and extract_year(sr.get("year")) is not None}
            if len(years) > 1 and "year" not in conflict_fields:
                errors.append({
                    "code": "SILENT_CONFLICT_RESOLUTION",
                    "record_id": rec_id,
                    "field": "year",
                    "message": f"[{rec_id}] Conflicting years {sorted(years)} across source_records without an explicit entry in 'conflicts'.",
                })

            # 2. pub_date
            pub_dates: Set[str] = set()
            for sr in src_recs:
                if isinstance(sr, dict):
                    raw_pd = sr.get("pub_date") or sr.get("publication_date") or sr.get("published")
                    if raw_pd:
                        dt = parse_date_tuple(raw_pd)
                        if dt:
                            pub_dates.add(f"{dt[0]:04d}-{dt[1]:02d}-{dt[2]:02d}")
            if len(pub_dates) > 1 and "pub_date" not in conflict_fields:
                errors.append({
                    "code": "SILENT_CONFLICT_RESOLUTION",
                    "record_id": rec_id,
                    "field": "pub_date",
                    "message": f"[{rec_id}] Conflicting pub_date values {sorted(pub_dates)} across source_records without an explicit entry in 'conflicts'.",
                })

            # 3. title
            norm_titles = {
                normalize_title(sr.get("title"))
                for sr in src_recs
                if isinstance(sr, dict) and normalize_title(sr.get("title"))
            }
            if len(norm_titles) > 1 and "title" not in conflict_fields:
                errors.append({
                    "code": "SILENT_CONFLICT_RESOLUTION",
                    "record_id": rec_id,
                    "field": "title",
                    "message": f"[{rec_id}] Conflicting titles across source_records without an explicit entry in 'conflicts'.",
                })

            # 4. abstract
            src_abstracts = [
                re.sub(r"\s+", " ", str(sr.get("abstract")).strip().lower())
                for sr in src_recs
                if isinstance(sr, dict) and sr.get("abstract") and str(sr.get("abstract")).strip()
            ]
            if len(src_abstracts) >= 2 and "abstract" not in conflict_fields:
                abs_diff = False
                for ai in range(len(src_abstracts)):
                    for aj in range(ai + 1, len(src_abstracts)):
                        if difflib.SequenceMatcher(None, src_abstracts[ai][:1000], src_abstracts[aj][:1000]).ratio() < 0.95:
                            abs_diff = True
                            break
                    if abs_diff:
                        break
                if abs_diff:
                    errors.append({
                        "code": "SILENT_CONFLICT_RESOLUTION",
                        "record_id": rec_id,
                        "field": "abstract",
                        "message": f"[{rec_id}] Substantively conflicting abstracts across source_records without an explicit entry in 'conflicts'.",
                    })

            # 5. doi
            src_dois = {
                normalize_doi(sr.get("doi"))
                for sr in src_recs
                if isinstance(sr, dict) and normalize_doi(sr.get("doi"))
            }
            if len(src_dois) > 1 and "doi" not in conflict_fields:
                errors.append({
                    "code": "SILENT_CONFLICT_RESOLUTION",
                    "record_id": rec_id,
                    "field": "doi",
                    "message": f"[{rec_id}] Conflicting DOIs {sorted(src_dois)} across source_records without an explicit entry in 'conflicts'.",
                })

            # 6. journal / venue
            src_venues = {
                normalize_journal(sr.get("journal") or sr.get("venue"))
                for sr in src_recs
                if isinstance(sr, dict) and normalize_journal(sr.get("journal") or sr.get("venue"))
            }
            if len(src_venues) > 1 and not ({"journal", "venue"} & conflict_fields):
                errors.append({
                    "code": "SILENT_CONFLICT_RESOLUTION",
                    "record_id": rec_id,
                    "field": "journal",
                    "message": f"[{rec_id}] Conflicting journal/venue names across source_records without an explicit entry in 'conflicts'.",
                })

            # 7. authors
            src_authors_lists = [
                extract_authors(sr.get("authors"))
                for sr in src_recs
                if isinstance(sr, dict) and extract_authors(sr.get("authors"))
            ]
            if len(src_authors_lists) >= 2 and "authors" not in conflict_fields:
                surname_tuples = {tuple(author_surname(a) for a in al) for al in src_authors_lists}
                given_counts = {authors_full_given_count(al) for al in src_authors_lists}
                if len(surname_tuples) > 1 or len(given_counts) > 1:
                    errors.append({
                        "code": "SILENT_CONFLICT_RESOLUTION",
                        "record_id": rec_id,
                        "field": "authors",
                        "message": f"[{rec_id}] Conflicting author representations across source_records without an explicit entry in 'conflicts'.",
                    })

            # 8. retracted
            retractions = {bool(sr.get("retracted")) for sr in src_recs if isinstance(sr, dict) and "retracted" in sr}
            if len(retractions) > 1 and "retracted" not in conflict_fields:
                errors.append({
                    "code": "SILENT_CONFLICT_RESOLUTION",
                    "record_id": rec_id,
                    "field": "retracted",
                    "message": f"[{rec_id}] Conflicting retraction flags across source_records without an explicit entry in 'conflicts'.",
                })
            if any(bool(sr.get("retracted")) for sr in src_recs if isinstance(sr, dict)) and not is_retracted_record(rec):
                errors.append({
                    "code": "UNPROPAGATED_RETRACTION",
                    "record_id": rec_id,
                    "message": f"[{rec_id}] A source record is marked retracted, but canonical record is not marked retracted.",
                })

            # R2 Fix 2: DOI-less Stage-2 fuzzy merge MUST be surfaced in arbitration_queue[]
            match_rules = rec.get("dedup_match_rules") or []
            fuzzy_rules = [
                mr for mr in match_rules
                if isinstance(mr, dict) and "fuzzy" in str(mr.get("rule") or "").lower()
            ]
            if fuzzy_rules and not _record_has_shared_verified_id(src_recs):
                covered = rec_id in arb_canonical_ids
                if not covered:
                    for fr in fuzzy_rules:
                        pair = fr.get("pair")
                        if isinstance(pair, list) and len(pair) == 2:
                            p_norm = (min(str(pair[0]), str(pair[1])), max(str(pair[0]), str(pair[1])))
                            if p_norm in arb_raw_pairs:
                                covered = True
                                break
                if not covered:
                    errors.append({
                        "code": "MISSING_DOI_LESS_FUZZY_ARBITRATION",
                        "record_id": rec_id,
                        "message": f"[{rec_id}] Merged via Stage-2 fuzzy matching without a verified shared DOI/PMID, but missing required entry in 'arbitration_queue'.",
                    })

        # Cutoff leakage check
        if cutoff_bound is not None and not rec.get("excluded_post_cutoff"):
            rec_date = rec.get("pub_date") or rec.get("publication_date")
            dt = parse_date_tuple(rec_date) if rec_date else None
            if dt is None:
                y = extract_year(rec.get("year"))
                if y is not None:
                    dt = (y, 1, 1)
            if dt and dt > cutoff_bound:
                errors.append({
                    "code": "POST_CUTOFF_LEAKAGE",
                    "record_id": rec_id,
                    "message": f"[{rec_id}] Publication date/year {dt[0]}-{dt[1]:02d}-{dt[2]:02d} exceeds cutoff {effective_cutoff}.",
                })

    # 5b. R5: Coverage accounting consistency (unique_contribution_by_db & systematic_field_gaps)
    coverage = result.get("coverage")
    if isinstance(coverage, dict):
        uniq_by_db = coverage.get("unique_contribution_by_db")
        if isinstance(uniq_by_db, dict) and records:
            actual_uniq: Dict[str, int] = Counter()
            for r in records:
                if not isinstance(r, dict):
                    continue
                sdbs = r.get("source_dbs")
                if isinstance(sdbs, list):
                    norm_sdbs = sorted({canonical_db(d) for d in sdbs if d})
                    if len(norm_sdbs) == 1:
                        actual_uniq[norm_sdbs[0]] += 1
            for k, v in uniq_by_db.items():
                cdb = canonical_db(k)
                if isinstance(v, int) and not isinstance(v, bool) and v != actual_uniq.get(cdb, 0):
                    errors.append({
                        "code": "COVERAGE_UNIQUE_CONTRIBUTION_MISMATCH",
                        "database": cdb,
                        "declared": v,
                        "actual": actual_uniq.get(cdb, 0),
                        "message": f"coverage.unique_contribution_by_db['{k}']={v} does not match actual single-DB record count ({actual_uniq.get(cdb, 0)}).",
                    })

        field_gaps = coverage.get("systematic_field_gaps")
        if isinstance(field_gaps, dict):
            for db_k, gap_map in field_gaps.items():
                if isinstance(gap_map, dict):
                    for f_k, rate in gap_map.items():
                        if isinstance(rate, (int, float)) and not isinstance(rate, bool):
                            if rate < 0.0 or rate > 1.0:
                                errors.append({
                                    "code": "INVALID_FIELD_GAP_RATE",
                                    "database": canonical_db(db_k),
                                    "field": f_k,
                                    "value": rate,
                                    "message": f"coverage.systematic_field_gaps['{db_k}']['{f_k}']={rate} must be in [0.0, 1.0].",
                                })

    # 6. Sources & Uncertainties (Law 2: accept plain strings OR objects; optional sha256)
    sources = result.get("sources")
    if sources is not None and isinstance(sources, list):
        for s_idx, item in enumerate(sources):
            if isinstance(item, str):
                continue
            if isinstance(item, dict):
                declared_sha = item.get("sha256")
                file_ref = item.get("path") or item.get("file")
                if declared_sha and file_ref:
                    p = Path(str(file_ref))
                    if not p.is_absolute() and result_path is not None:
                        cand = result_path.parent / p
                        if cand.exists():
                            p = cand
                    if p.exists() and p.is_file():
                        actual = hashlib.sha256(p.read_bytes()).hexdigest()
                        if actual.lower() != str(declared_sha).strip().lower():
                            errors.append({
                                "code": "SHA256_MISMATCH",
                                "index": s_idx,
                                "path": str(file_ref),
                                "message": f"SHA-256 mismatch for '{file_ref}': expected {declared_sha}, got {actual}.",
                            })
                    else:
                        warnings.append({
                            "code": "SHA256_FILE_NOT_FOUND_LOCALLY",
                            "index": s_idx,
                            "path": str(file_ref),
                            "message": f"Declared sha256 for '{file_ref}', but path not accessible in current environment.",
                        })

    uncertainties = result.get("uncertainties")
    if degraded_dbs:
        if not uncertainties:
            warnings.append({
                "code": "DEGRADED_DB_MISSING_UNCERTAINTY",
                "databases": degraded_dbs,
                "message": f"Degraded/failed databases {degraded_dbs} should be documented in 'uncertainties'.",
            })

    # R2 Fix 1 + R5: Flag "0 hits" prose when a DB failed, and warn on unverified global-coverage overclaims
    prose_items: List[Tuple[str, str]] = []
    if isinstance(uncertainties, list):
        for u_idx, u in enumerate(uncertainties):
            if isinstance(u, str):
                prose_items.append((f"uncertainties[{u_idx}]", u))
            elif isinstance(u, dict):
                txt = str(u.get("message") or u.get("text") or u.get("description") or "")
                if txt:
                    prose_items.append((f"uncertainties[{u_idx}]", txt))
    for tk in ("notes", "summary"):
        if isinstance(result.get(tk), str):
            prose_items.append((tk, result[tk]))

    if failed_dbs:
        for loc, txt in prose_items:
            if _has_unnegated_zero_hits_prose(txt):
                txt_low = txt.lower()
                mentions_failed = any(db in txt_low for db in failed_dbs) or bool(FAILURE_PROSE_HINT_RE.search(txt))
                if mentions_failed:
                    errors.append({
                        "code": "FAILED_DB_ZERO_CONFLATION",
                        "location": loc,
                        "message": f"Prose in '{loc}' conflates a failed/offline database with '0 hits'; report null/unknown instead.",
                    })

    cov_scope = str(result.get("coverage_scope") or result.get("mode") or "").strip().lower()
    is_bounded = bool(degraded_dbs) or cov_scope in {"local_snapshot", "offline", "source_bound"}
    if is_bounded:
        for loc, txt in prose_items:
            if GLOBAL_COVERAGE_OVERCLAIM_RE.search(txt) and not NEGATED_OVERCLAIM_RE.search(txt):
                warnings.append({
                    "code": "UNVERIFIED_GLOBAL_COVERAGE_CLAIM",
                    "location": loc,
                    "message": f"Prose in '{loc}' claims exhaustive/live global coverage despite degraded or source-bound snapshot scope.",
                })

    out: Dict[str, Any] = {
        "ok": len(errors) == 0,
        "command": "verify-result",
        "checked_records": len(records),
        "degraded_databases": degraded_dbs,
        "errors": errors,
        "warnings": warnings,
    }
    if concept_parity_summary is not None:
        out["concept_parity"] = concept_parity_summary
    return out


# ---------------------------------------------------------------------------
# CLI Entry Point
# ---------------------------------------------------------------------------


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        description="Multi-Database Federated Search & Deduplication Audit CLI (non-blocking by default; --strict exits 1 on errors)."
    )
    sub = parser.add_subparsers(dest="command", required=True)

    p_q = sub.add_parser("audit-queries", help="Audit cross-DB native query syntax, Boolean balance, recall safety, and cutoff dates.")
    p_q.add_argument("--queries", required=True, help="Path to queries JSON file.")
    p_q.add_argument("--cutoff", default=None, help="Optional upper cutoff date (YYYY-MM-DD).")
    p_q.add_argument("--strict", action="store_true", help="Exit 1 if errors are found.")

    p_d = sub.add_parser("dedup", help="Normalize, deduplicate, merge multi-DB records and compute PRISMA flow.")
    p_d.add_argument("--input", required=True, help="Path to raw multi-DB records JSON/JSONL file.")
    p_d.add_argument("--output", default=None, help="Optional path to write canonical merged JSON.")
    p_d.add_argument("--cutoff", default=None, help="Optional upper cutoff date (YYYY-MM-DD).")
    p_d.add_argument("--strict", action="store_true", help="Exit 1 if post-cutoff records or errors are found.")

    p_v = sub.add_parser("verify-result", help="Verify final result.json for PRISMA, strict-null failed DBs, provenance, conflicts, arbitration, IDs, cutoff, and honest status.")
    p_v.add_argument("--result", required=True, help="Path to result.json.")
    p_v.add_argument("--queries", default=None, help="Optional separate queries JSON to audit alongside result.json.")
    p_v.add_argument("--cutoff", default=None, help="Optional upper cutoff date (YYYY-MM-DD).")
    p_v.add_argument("--strict", action="store_true", help="Exit 1 if errors are found.")

    return parser


def main(argv: Optional[Sequence[str]] = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)

    if args.command == "audit-queries":
        qpath = Path(args.queries)
        data = json.loads(qpath.read_text(encoding="utf-8"))
        report = audit_queries_data(data, cutoff=args.cutoff)
        print(json.dumps(report, ensure_ascii=False, indent=2))
        return 1 if (args.strict and not report["ok"]) else 0

    if args.command == "dedup":
        ipath = Path(args.input)
        raw_records, db_status = load_raw_records_and_meta(ipath)
        report = dedup_records(raw_records, cutoff=args.cutoff, database_status=db_status or None)
        if args.output:
            out_path = Path(args.output)
            out_path.parent.mkdir(parents=True, exist_ok=True)
            out_path.write_text(json.dumps(report, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
        stdout_report = {k: v for k, v in report.items() if k != "records"} if args.output else report
        print(json.dumps(stdout_report, ensure_ascii=False, indent=2))
        has_issue = bool(report["post_cutoff_ids"])
        return 1 if (args.strict and has_issue) else 0

    if args.command == "verify-result":
        rpath = Path(args.result)
        res_data = json.loads(rpath.read_text(encoding="utf-8"))
        report = verify_result_data(res_data, result_path=rpath, cutoff=args.cutoff)
        if args.queries:
            qdata = json.loads(Path(args.queries).read_text(encoding="utf-8"))
            qrep = audit_queries_data(qdata, cutoff=args.cutoff or res_data.get("cutoff_date"))
            report["errors"].extend(qrep["errors"])
            report["warnings"].extend(qrep["warnings"])
            report["ok"] = len(report["errors"]) == 0
        print(json.dumps(report, ensure_ascii=False, indent=2))
        return 1 if (args.strict and not report["ok"]) else 0

    return 0


if __name__ == "__main__":
    sys.exit(main())
