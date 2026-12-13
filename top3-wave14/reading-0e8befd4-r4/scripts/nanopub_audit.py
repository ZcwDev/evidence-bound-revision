#!/usr/bin/env python3
"""Nanopublication audit & deduplication CLI (pure Python 3.9+ stdlib).

Contract-friendly, non-blocking by default (exit 0 with structured errors/warnings JSON;
pass --strict to exit 1 when hard errors are present).

Usage:
  python3 /skills/weekly-skill/scripts/nanopub_audit.py audit <result.json> [--source <file> ...] [--strict] [--out <report.json>]
  python3 /skills/weekly-skill/scripts/nanopub_audit.py dedupe <input.json> [--out <deduped.json>]
"""

from __future__ import annotations

import argparse
import hashlib
import json
import os
import re
import sys
import unicodedata
from pathlib import Path
from typing import Any, Dict, List, Optional, Sequence, Tuple

CONTROLLED_PREDICATES = {
    "increases",
    "decreases",
    "causes",
    "inhibits",
    "activates",
    "induces",
    "reduces",
    "suppresses",
    "promotes",
    "correlates_with",
    "associated_with",
    "measured_as",
    "outperforms",
    "underperforms",
    "equivalent_to",
    "no_significant_effect_on",
    "contradicts",
    "supports",
    "part_of",
    "expressed_in",
    "catalyzed_by",
    "binds_to",
    "interacts_with",
    "localized_in",
    "regulates",
    "required_for",
    "is_not_required_for",
    "predicts",
    "differs_from",
}

INHERENTLY_NEGATIVE_PREDICATES = {
    "no_significant_effect_on",
    "does_not_affect",
    "is_not_required_for",
    "independent_of",
    "not_associated_with",
    "not_required_for",
}

UNREPORTED_TOKENS = {
    "unreported",
    "unverified",
    "not_reported",
    "not reported",
    "not_verified",
    "not verified",
    "not_provided",
    "not provided",
    "unknown",
    "unavailable",
    "n/a",
    "na",
    "none",
    "absent",
    "missing",
}

URI_SCHEMES = {
    "http",
    "https",
    "urn",
    "mailto",
    "ftp",
    "doi",
    "file",
    "data",
    "tag",
    "uuid",
}

AFFIRMATIVE_EFFECT_PREDICATES = {
    "increases",
    "decreases",
    "causes",
    "inhibits",
    "activates",
    "induces",
    "reduces",
    "suppresses",
    "promotes",
    "outperforms",
    "underperforms",
    "required_for",
}

NON_SIG_P_RE = re.compile(
    r"(?:"
    r"\bp\s*(?:=|≥|>=|>)\s*0?\.(?:0[5-9]\d*|[1-9]\d*)"
    r"|\bp\s*(?:>|≥|>=)\s*0?\.05\b"
    r"|\bp\s*=\s*n\.?s\.?\b"
    r"|\bnot\s+statistically\s+significant\b"
    r")",
    re.IGNORECASE,
)

CURIE_TOKEN_RE = re.compile(r"^([A-Za-z][A-Za-z0-9_.\-]{0,24}):([^\s]+)$")

TRUSTY_URI_RE = re.compile(r"https?://(?:purl\.org/np|w3id\.org/np)/(RA[A-Za-z0-9_\-]+)", re.IGNORECASE)
FAKE_TRUSTY_ARTIFACT_RE = re.compile(
    r"^RA(?:0{4,}|1234|9999|xxxx|abcd|fake|test|dummy|mock|placeholder|sample)",
    re.IGNORECASE,
)

HOST_ABS_PATH_RE = re.compile(r"(?:^|/)(?:Users|home|private/var)/|^[A-Za-z]:\\")

UNSUPPORTED_STATUSES = {
    "unsupported",
    "unverifiable",
    "no_evidence",
    "not_supported",
    "cannot_verify",
    "missing_evidence",
}

PRIOR_WORK_RE = re.compile(
    r"(?:"
    r"\b[A-Z][A-Za-z\-]+(?:\s+and\s+[A-Z][A-Za-z\-]+|\s+et\s+al\.?)\s*\(\s*(?:19|20)\d{2}[a-z]?\s*\)"
    r"|\b(?:previous|prior|earlier)\s+(?:studies|work|research|reports|experiments|authors)\s+(?:showed|found|demonstrated|reported|suggested|observed|indicated)"
    r"|\bas\s+(?:previously\s+)?(?:reported|shown|demonstrated|described)\s+(?:by|in)\b"
    r"|\baccording\s+to\s+(?:[A-Z][A-Za-z\-]+\s+et\s+al\.?|\[\d+\])"
    r"|\b(?:ref\.?|reference)\s*\d+\s+(?:showed|found|reported|demonstrated)"
    r"|\[\d+(?:\s*[-,]\s*\d+)*\]\s+(?:showed|found|reported|demonstrated)"
    r")",
    re.IGNORECASE,
)

PRIMARY_ORIGIN_VALUES = {
    "primary_empirical",
    "primary",
    "this_study",
    "current_paper",
    "current_study",
    "original_finding",
    "empirical_primary",
}

CITED_ORIGIN_VALUES = {
    "cited_prior_work",
    "secondary_citation",
    "prior_work",
    "cited_work",
    "cited",
    "background_citation",
    "literature_citation",
}

DIRECT_EVIDENCE_VALUES = {
    "direct_evidence",
    "direct",
}

NEGATION_RE = re.compile(
    r"\b(?:"
    r"no\s+significant(?:\s+\w+){0,2}"
    r"|did\s+not\b"
    r"|does\s+not\b"
    r"|do\s+not\b"
    r"|failed\s+to\b"
    r"|not\s+(?:significantly\s+)?(?:associated|correlated|affected|changed|different|observed|detected|found|increase|decrease|cause|inhibit|induce)"
    r"|no\s+(?:statistically\s+significant\s+)?(?:effect|difference|association|correlation|change|improvement|benefit|relationship|evidence\s+of)"
    r"|neither\b.+\bnor\b"
    r"|without\s+(?:any\s+)?(?:significant\s+)?(?:effect|change|difference|increase|decrease)"
    r"|null\s+effect"
    r"|non-significant"
    r"|insignificant"
    r")\b",
    re.IGNORECASE,
)

HEDGING_OR_CORR_RE = re.compile(
    r"\b(?:"
    r"associated\s+with"
    r"|correlated\s+with"
    r"|correlation\s+between"
    r"|may\s+(?:suggest|indicate|reflect|contribute|cause|lead|increase|decrease|be)"
    r"|might\s+(?:suggest|indicate|reflect|cause|lead|be)"
    r"|could\s+(?:suggest|indicate|reflect|cause|lead|be)"
    r"|potentially\b"
    r"|possibly\b"
    r"|hypothesi[sz]ed?\b"
    r"|speculat(?:e|ed|es|ion)\b"
    r"|trend\s+toward"
    r"|preliminary\s+evidence"
    r"|observational(?:ly)?"
    r")\b",
    re.IGNORECASE,
)

STRONG_CAUSAL_RE = re.compile(
    r"\b(?:"
    r"directly\s+causes?"
    r"|proves?\s+that"
    r"|definitively\s+(?:causes?|proves?|demonstrates?)"
    r"|establishes?\s+causation"
    r"|causally\s+drives?"
    r"|causes?\b"
    r")\b",
    re.IGNORECASE,
)

CONDITION_PATTERNS = [
    ("only_in", re.compile(r"\bonly\s+(?:in|when|at|under|for)\s+([^,.;()]{3,60})", re.IGNORECASE)),
    ("in_vitro_vivo", re.compile(r"\b(in\s+vitro|in\s+vivo|ex\s+vivo|in\s+silico)\b", re.IGNORECASE)),
    ("temperature", re.compile(r"\b(?:at|under)\s+(-?\d+(?:\.\d+)?\s*(?:°\s*[CFK]|K\b|deg\s*[CF]))", re.IGNORECASE)),
    ("ph", re.compile(r"\b(?:at\s+)?(pH\s*[=<>≤≥]?\s*\d+(?:\.\d+)?(?:\s*[-–]\s*\d+(?:\.\d+)?)?)\b")),
    ("species_cohort", re.compile(r"\b(?:in)\s+(mice|rats|zebrafish|drosophila|yeast|e\.?\s*coli|human\s+patients|pediatric\s+patients|elderly\s+patients|patients\s+with\s+[^,.;()]{3,40})\b", re.IGNORECASE)),
    ("under_condition", re.compile(r"\bunder\s+([a-z0-9\-/\s]{3,40}\s+conditions?)\b", re.IGNORECASE)),
    ("except", re.compile(r"\b(except\s+(?:in|for|when)\s+[^,.;()]{3,50})", re.IGNORECASE)),
]

DOI_RE = re.compile(r"^10\.\d{4,9}/[-._;()/:A-Za-z0-9]+$")
PMID_RE = re.compile(r"^(?:PMID:)?\d{5,9}$", re.IGNORECASE)
ORCID_RE = re.compile(r"^(?:https?://orcid\.org/)?\d{4}-\d{4}-\d{4}-\d{3}[\dX]$")
ARXIV_RE = re.compile(r"^(?:arXiv:)?(?:\d{4}\.\d{4,5}(?:v\d+)?|[a-z\-]+(?:\.[A-Z]{2})?/\d{7}(?:v\d+)?)$", re.IGNORECASE)
CURIE_OR_URI_RE = re.compile(r"^(?:https?://\S+|urn:\S+|[A-Za-z][A-Za-z0-9_.\-]{1,20}:[A-Za-z0-9_.\-/]+)$")

PLACEHOLDER_ID_RE = re.compile(
    r"(?:10\.1234/|10\.0000/|10\.9999/|0000-0000-0000-0000|PMID:0{5,}|example\.org|example\.com|placeholder|dummy|fake|todo|tbd|xxxx)",
    re.IGNORECASE,
)

# Specific quantitative tokens (decimals, percentages, p-values, values with units)
QUANT_TOKEN_RE = re.compile(
    r"(?:"
    r"(?:p\s*[=<>≤≥]\s*0?\.\d+(?:e-?\d+)?)"
    r"|(?:\d+(?:,\d{3})*\.\d+\s*%?)"
    r"|(?:\d+(?:,\d{3})*\s*%)"
    r"|(?:\d+(?:,\d{3})*(?:\.\d+)?\s*(?:mg/kg|ug/mL|μg/mL|ng/mL|mmol/L|mM|μM|uM|nM|pM|kDa|MeV|GeV|eV|nm|μm|um|mm|cm|mL|ms|Hz|kHz|MHz|GHz|°C|K|Pa|kPa|MPa|GPa|mol|kcal/mol|kJ/mol)\b)"
    r")",
    re.IGNORECASE,
)

NUM_EXTRACT_RE = re.compile(r"\d+(?:,\d{3})*(?:\.\d+)?(?:e-?\d+)?", re.IGNORECASE)


def normalize_ws(text: str) -> str:
    text = unicodedata.normalize("NFKC", text)
    text = text.replace("\u2018", "'").replace("\u2019", "'")
    text = text.replace("\u201c", '"').replace("\u201d", '"')
    text = text.replace("\u2013", "-").replace("\u2014", "-").replace("\u2212", "-")
    return re.sub(r"\s+", " ", text).strip()


def normalize_key(text: str) -> str:
    return re.sub(r"[^a-z0-9]+", " ", normalize_ws(text).lower()).strip()


def is_unreported(val: Any) -> bool:
    if val is None:
        return True
    if isinstance(val, str):
        return val.strip().lower() in UNREPORTED_TOKENS or val.strip() == ""
    if isinstance(val, (list, dict)):
        return len(val) == 0
    return False


def as_str_list(val: Any) -> List[str]:
    if val is None:
        return []
    if isinstance(val, str):
        return [val] if val.strip() else []
    if isinstance(val, list):
        out: List[str] = []
        for item in val:
            if isinstance(item, str) and item.strip():
                out.append(item)
            elif isinstance(item, dict):
                for k in ("quote", "text", "span", "evidence_span", "statement", "label", "value", "description", "path", "source"):
                    if isinstance(item.get(k), str) and item[k].strip():
                        out.append(item[k])
                        break
        return out
    if isinstance(val, dict):
        for k in ("quote", "text", "span", "evidence_span", "statement", "label", "value"):
            if isinstance(val.get(k), str) and val[k].strip():
                return [val[k]]
    return []


def extract_locator_present(obj: Dict[str, Any]) -> bool:
    loc_keys = (
        "locator",
        "locators",
        "location",
        "evidence_location",
        "source_location",
        "source_locator",
        "page",
        "pages",
        "section",
        "paragraph",
        "table",
        "table_id",
        "figure",
        "figure_id",
        "formula",
        "line",
        "char_offset",
        "span_offset",
    )
    for k in loc_keys:
        v = obj.get(k)
        if not is_unreported(v):
            if isinstance(v, dict):
                if any(not is_unreported(sv) for sv in v.values()):
                    return True
            elif isinstance(v, list):
                if any(not is_unreported(sv) for sv in v):
                    return True
            else:
                return True
    return False


def extract_items(data: Any) -> Tuple[List[Dict[str, Any]], Optional[str]]:
    """Locate the list of Nanopublication / assertion records in any native contract."""
    if isinstance(data, list):
        return [x for x in data if isinstance(x, dict)], None
    if not isinstance(data, dict):
        return [], None

    candidate_keys = (
        "nanopublications",
        "nanopubs",
        "assertions",
        "claims",
        "items",
        "records",
        "knowledge_units",
    )
    for k in candidate_keys:
        v = data.get(k)
        if isinstance(v, list):
            return [x for x in v if isinstance(x, dict)], k

    # Check single 4-graph nanopub object
    if any(k in data for k in ("head", "assertion", "provenance", "pubinfo")):
        return [data], None

    # Check nested containers like result / output / data
    for wrapper in ("result", "output", "data", "payload"):
        sub = data.get(wrapper)
        if isinstance(sub, dict):
            for k in candidate_keys:
                v = sub.get(k)
                if isinstance(v, list):
                    return [x for x in v if isinstance(x, dict)], f"{wrapper}.{k}"
            if any(k in sub for k in ("head", "assertion", "provenance", "pubinfo")):
                return [sub], wrapper
    return [], None


def extract_graph_id(graph_obj: Any) -> Optional[str]:
    if isinstance(graph_obj, dict):
        for k in ("id", "@id", "graph_id", "uri"):
            v = graph_obj.get(k)
            if isinstance(v, str) and v.strip():
                return v.strip()
    return None


def parse_item_view(item: Dict[str, Any], idx: int) -> Dict[str, Any]:
    """Normalize either a 4-graph Nanopublication or flat assertion record into an audit view."""
    is_four_graph = any(k in item for k in ("head", "provenance", "pubinfo")) and (
        isinstance(item.get("head"), dict)
        or isinstance(item.get("assertion"), dict)
        or isinstance(item.get("provenance"), dict)
        or isinstance(item.get("pubinfo"), dict)
    )

    head = item.get("head") if isinstance(item.get("head"), dict) else {}
    assertion_obj = item.get("assertion") if isinstance(item.get("assertion"), dict) else {}
    prov_obj = item.get("provenance") if isinstance(item.get("provenance"), dict) else {}
    pubinfo_obj = item.get("pubinfo") if isinstance(item.get("pubinfo"), dict) else {}
    if not pubinfo_obj and isinstance(item.get("publication_info"), dict):
        pubinfo_obj = item["publication_info"]
    if not prov_obj and isinstance(item.get("evidence"), dict):
        prov_obj = item["evidence"]
    if not pubinfo_obj and isinstance(item.get("source"), dict):
        pubinfo_obj = item["source"]
    if not pubinfo_obj and isinstance(item.get("metadata"), dict):
        pubinfo_obj = item["metadata"]

    item_id = (
        item.get("nanopub_id")
        or item.get("assertion_id")
        or item.get("claim_id")
        or item.get("id")
        or item.get("@id")
        or extract_graph_id(head)
        or f"item_{idx + 1}"
    )

    # Assertion text
    assertion_text = ""
    for candidate in (
        assertion_obj.get("statement"),
        assertion_obj.get("claim"),
        assertion_obj.get("text"),
        assertion_obj.get("assertion"),
        item.get("assertion") if isinstance(item.get("assertion"), str) else None,
        item.get("claim") if isinstance(item.get("claim"), str) else None,
        item.get("statement") if isinstance(item.get("statement"), str) else None,
        item.get("text") if isinstance(item.get("text"), str) else None,
    ):
        if isinstance(candidate, str) and candidate.strip():
            assertion_text = candidate.strip()
            break

    # Triple fields
    def pick_field(*names: str) -> Any:
        for container in (assertion_obj, item):
            for n in names:
                if n in container and container[n] is not None:
                    return container[n]
        return None

    subject = pick_field("subject", "entity_subject", "source_entity")
    predicate = pick_field("predicate", "relation", "relation_type")
    obj_val = pick_field("object", "entity_object", "target_entity")

    def entity_label(val: Any) -> str:
        if isinstance(val, str):
            return val.strip()
        if isinstance(val, dict):
            for k in ("label", "name", "text", "value", "id"):
                if isinstance(val.get(k), str) and val[k].strip():
                    return val[k].strip()
        return ""

    subject_str = entity_label(subject)
    predicate_str = entity_label(predicate)
    object_str = entity_label(obj_val)

    if not assertion_text and (subject_str or predicate_str or object_str):
        assertion_text = " ".join(p for p in (subject_str, predicate_str, object_str) if p)

    conditions = pick_field("conditions", "qualifiers", "scope", "experimental_conditions", "context")
    polarity = str(pick_field("polarity", "direction_polarity") or "").strip().lower()
    negated_raw = pick_field("negated", "is_negated")
    negated = negated_raw is True or (isinstance(negated_raw, str) and negated_raw.strip().lower() == "true")
    if negated and not polarity:
        polarity = "negative"
    hedging = str(pick_field("hedging", "epistemic_status", "certainty", "modality") or "").strip().lower()
    status = str(item.get("status") or assertion_obj.get("status") or prov_obj.get("status") or "").strip().lower()

    # Evidence spans
    evidence_spans: List[str] = []
    for container in (prov_obj, item, assertion_obj):
        for k in ("evidence_spans", "evidence_span", "quotes", "quote", "evidence_quote", "evidence_text", "supporting_text"):
            if k in container:
                evidence_spans.extend(as_str_list(container[k]))
        if isinstance(container.get("evidence"), str) and container["evidence"].strip():
            evidence_spans.append(container["evidence"].strip())
        elif isinstance(container.get("evidence"), list):
            evidence_spans.extend(as_str_list(container["evidence"]))
    # Deduplicate preserving order
    seen_sp = set()
    uniq_spans = []
    for sp in evidence_spans:
        n = normalize_ws(sp)
        if n and n not in seen_sp:
            seen_sp.add(n)
            uniq_spans.append(sp)

    has_locator = extract_locator_present(prov_obj) or extract_locator_present(item)
    if not has_locator and isinstance(item.get("evidence"), list):
        for ev in item["evidence"]:
            if isinstance(ev, dict) and extract_locator_present(ev):
                has_locator = True
                break

    evidence_type = str(
        prov_obj.get("evidence_type")
        or item.get("evidence_type")
        or prov_obj.get("support_type")
        or item.get("support_type")
        or ""
    ).strip().lower()

    claim_origin = str(
        prov_obj.get("claim_origin")
        or item.get("claim_origin")
        or assertion_obj.get("claim_origin")
        or prov_obj.get("source_role")
        or item.get("source_role")
        or ""
    ).strip().lower()

    confidence_basis = (
        prov_obj.get("confidence_basis")
        or item.get("confidence_basis")
        or prov_obj.get("confidence_rationale")
        or item.get("confidence_rationale")
    )

    # Identifiers collected across item, assertion, pubinfo, provenance
    identifiers: Dict[str, Any] = {}
    for container in (pubinfo_obj, prov_obj, assertion_obj, head, item):
        for k in ("doi", "pmid", "pmcid", "arxiv", "orcid", "trusty_uri", "nanopub_uri"):
            if k in container and container[k] is not None and k not in identifiers:
                identifiers[k] = container[k]
        if isinstance(container.get("identifiers"), dict):
            for ik, iv in container["identifiers"].items():
                if iv is not None and ik not in identifiers:
                    identifiers[ik] = iv
        for ent_key in ("subject", "object"):
            ent = container.get(ent_key)
            if isinstance(ent, dict):
                for ek in ("id", "uri", "curie", "ontology_id"):
                    if isinstance(ent.get(ek), str) and ent[ek].strip():
                        identifiers[f"{ent_key}.{ek}"] = ent[ek].strip()
    head_id = extract_graph_id(head)
    if head_id and TRUSTY_URI_RE.search(head_id) and "trusty_uri" not in identifiers:
        identifiers["trusty_uri"] = head_id

    return {
        "index": idx,
        "id": str(item_id),
        "raw": item,
        "is_four_graph": is_four_graph,
        "head": head,
        "assertion_obj": assertion_obj,
        "prov_obj": prov_obj,
        "pubinfo_obj": pubinfo_obj,
        "assertion_text": assertion_text,
        "subject": subject_str,
        "predicate": predicate_str,
        "object": object_str,
        "conditions": conditions,
        "polarity": polarity,
        "negated": negated,
        "hedging": hedging,
        "status": status,
        "evidence_spans": uniq_spans,
        "has_locator": has_locator,
        "evidence_type": evidence_type,
        "claim_origin": claim_origin,
        "confidence_basis": confidence_basis,
        "identifiers": identifiers,
    }


def check_four_graph_linkage(view: Dict[str, Any], errors: List[Dict[str, Any]]) -> None:
    if not view["is_four_graph"]:
        return
    raw = view["raw"]
    head = view["head"]
    item_id = view["id"]

    # Check required graphs exist and are non-empty dicts
    has_pubinfo = isinstance(raw.get("pubinfo"), dict) or isinstance(raw.get("publication_info"), dict)
    if not isinstance(raw.get("assertion"), dict) or not raw.get("assertion"):
        errors.append({
            "code": "missing_graph_linkage",
            "item_id": item_id,
            "message": "Four-graph Nanopublication is missing a non-empty 'assertion' graph.",
        })
    if not isinstance(raw.get("provenance"), dict) or not raw.get("provenance"):
        errors.append({
            "code": "missing_graph_linkage",
            "item_id": item_id,
            "message": "Four-graph Nanopublication is missing a non-empty 'provenance' graph.",
        })
    if not has_pubinfo or not view["pubinfo_obj"]:
        errors.append({
            "code": "missing_graph_linkage",
            "item_id": item_id,
            "message": "Four-graph Nanopublication is missing a non-empty 'pubinfo' graph.",
        })

    if not head:
        errors.append({
            "code": "missing_graph_linkage",
            "item_id": item_id,
            "message": "Four-graph Nanopublication is missing a 'head' graph.",
        })
        return

    # Verify head pointer references match actual graph IDs if declared
    ref_map = [
        (("hasAssertion", "np:hasAssertion", "has_assertion", "assertion_graph", "assertion_id"), view["assertion_obj"], "assertion"),
        (("hasProvenance", "np:hasProvenance", "has_provenance", "provenance_graph", "provenance_id"), view["prov_obj"], "provenance"),
        (("hasPublicationInfo", "np:hasPublicationInfo", "has_publication_info", "pubinfo_graph", "pubinfo_id"), view["pubinfo_obj"], "pubinfo"),
    ]
    for head_keys, graph_obj, graph_name in ref_map:
        ref_val = None
        for hk in head_keys:
            if isinstance(head.get(hk), str) and head[hk].strip():
                ref_val = head[hk].strip()
                break
        if ref_val is not None:
            actual_id = extract_graph_id(graph_obj)
            if actual_id is None:
                errors.append({
                    "code": "orphan_graph_ref",
                    "item_id": item_id,
                    "message": f"Head references {graph_name} graph '{ref_val}', but '{graph_name}' graph has no matching id/@id.",
                })
            elif actual_id != ref_val:
                errors.append({
                    "code": "orphan_graph_ref",
                    "item_id": item_id,
                    "message": f"Head references {graph_name} graph '{ref_val}', which does not match '{graph_name}' id '{actual_id}'.",
                })

    # Verify optional #provenance -> #assertion back-link when declared
    prov_obj = view["prov_obj"]
    assertion_id = extract_graph_id(view["assertion_obj"])
    for back_key in ("about_graph", "describes_graph", "assertion_ref"):
        back_val = prov_obj.get(back_key)
        if isinstance(back_val, str) and back_val.strip():
            if assertion_id is None or back_val.strip() != assertion_id:
                errors.append({
                    "code": "orphan_graph_ref",
                    "item_id": item_id,
                    "message": f"Provenance '{back_key}' references '{back_val.strip()}', which does not match assertion id '{assertion_id}'.",
                })
            break


def collect_declared_prefixes(data: Any, item: Dict[str, Any]) -> Tuple[set, bool, bool]:
    """Collect declared CURIE prefixes and detect explicit @context vs prefixed RDF keys."""
    declared: set = set()
    has_context = False
    has_prefixed_rdf_keys = False

    def ingest_ctx(ctx: Any) -> None:
        nonlocal has_context
        if isinstance(ctx, dict):
            has_context = True
            for k, v in ctx.items():
                if not isinstance(k, str) or k.startswith("@"):
                    continue
                if isinstance(v, str) or (isinstance(v, dict) and "@id" in v):
                    declared.add(k)
        elif isinstance(ctx, list):
            has_context = True
            for sub in ctx:
                ingest_ctx(sub)

    containers: List[Any] = []
    if isinstance(data, dict):
        containers.append(data)
    containers.append(item)
    for gkey in ("head", "assertion", "provenance", "pubinfo", "publication_info"):
        if isinstance(item.get(gkey), dict):
            containers.append(item[gkey])

    for c in containers:
        if not isinstance(c, dict):
            continue
        for ctx_key in ("@context", "prefixes", "namespaces"):
            if ctx_key in c:
                ingest_ctx(c[ctx_key])
        for k in c.keys():
            if isinstance(k, str) and ":" in k and not k.startswith("@"):
                m = CURIE_TOKEN_RE.match(k)
                if m and m.group(1).lower() not in URI_SCHEMES:
                    has_prefixed_rdf_keys = True

    return declared, has_context, has_prefixed_rdf_keys


def check_jsonld_prefix_closure(data: Any, view: Dict[str, Any], errors: List[Dict[str, Any]]) -> None:
    """Enforce CURIE prefix closure on JSON-LD / RDF prefixed keys and RDF type/graph-ref values without false positives on plain JSON ontology CURIEs."""
    raw = view["raw"]
    declared, has_context, has_prefixed_rdf_keys = collect_declared_prefixes(data, raw)
    if not has_context and not has_prefixed_rdf_keys:
        return

    item_id = view["id"]
    reported: set = set()

    def check_curie_str(val: Any, context_field: str) -> None:
        if not isinstance(val, str):
            return
        s = val.strip()
        if not s or is_unreported(s) or " " in s:
            return
        # Skip multi-colon local identifiers like np:ex:001#head unless @context explicitly binds the prefix
        if s.count(":") > 1 and not has_context:
            return
        m = CURIE_TOKEN_RE.match(s)
        if not m:
            return
        pfx = m.group(1)
        if pfx.lower() in URI_SCHEMES:
            return
        if pfx not in declared:
            dedup_key = (pfx, s)
            if dedup_key not in reported:
                reported.add(dedup_key)
                errors.append({
                    "code": "undeclared_curie_prefix",
                    "item_id": item_id,
                    "field": context_field,
                    "prefix": pfx,
                    "curie": s,
                    "message": f"CURIE '{s}' uses undeclared prefix '{pfx}'; declare it in '@context'/'prefixes' or use 'urn:local:...'.",
                })

    rdf_value_keys = {
        "@type",
        "np:hasAssertion",
        "np:hasProvenance",
        "np:hasPublicationInfo",
        "prov:wasDerivedFrom",
        "prov:wasQuotedFrom",
    }
    if has_context:
        rdf_value_keys |= {"@id", "hasAssertion", "hasProvenance", "hasPublicationInfo", "about_graph"}

    def walk(obj: Any, path: str) -> None:
        if isinstance(obj, dict):
            for k, v in obj.items():
                if k in {"@context", "prefixes", "namespaces"}:
                    continue
                if isinstance(k, str) and ":" in k and not k.startswith("@"):
                    check_curie_str(k, f"{path}.{k}" if path else k)
                if k in rdf_value_keys:
                    if isinstance(v, list):
                        for elem in v:
                            check_curie_str(elem, f"{path}.{k}" if path else k)
                    else:
                        check_curie_str(v, f"{path}.{k}" if path else k)
                if isinstance(v, (dict, list)):
                    walk(v, f"{path}.{k}" if path else k)
        elif isinstance(obj, list):
            for idx_e, elem in enumerate(obj):
                if isinstance(elem, (dict, list)):
                    walk(elem, f"{path}[{idx_e}]")

    walk(raw, "")


def audit_trig_text(
    trig_text: str,
    source_label: str,
    errors: List[Dict[str, Any]],
) -> None:
    """Validate TriG syntax, 4-graph Nanopublication structure, and @prefix closure."""
    declared_prefixes: set = set()
    brace_depth = 0
    graph_blocks = 0
    in_uri = False
    in_quote: Optional[str] = None
    i = 0
    n = len(trig_text)
    stripped_chars: List[str] = []

    while i < n:
        ch = trig_text[i]
        if in_quote is not None:
            if ch == "\\" and i + 1 < n:
                i += 2
                continue
            if trig_text.startswith(in_quote, i):
                i += len(in_quote)
                in_quote = None
                stripped_chars.append(" ")
                continue
            i += 1
            continue
        if in_uri:
            if ch == ">":
                in_uri = False
                stripped_chars.append(">")
            elif ch == "\n":
                errors.append({
                    "code": "malformed_trig_syntax",
                    "source": source_label,
                    "message": "Unclosed IRI '<...>' before newline in TriG document.",
                })
                in_uri = False
            else:
                stripped_chars.append(ch)
            i += 1
            continue
        if ch == "#":
            while i < n and trig_text[i] != "\n":
                i += 1
            continue
        if trig_text.startswith('"""', i) or trig_text.startswith("'''", i):
            in_quote = trig_text[i : i + 3]
            i += 3
            continue
        if ch in {'"', "'"}:
            in_quote = ch
            i += 1
            continue
        if ch == "<":
            in_uri = True
            stripped_chars.append(ch)
            i += 1
            continue
        if ch == "{":
            brace_depth += 1
            if brace_depth == 1:
                graph_blocks += 1
            stripped_chars.append(ch)
            i += 1
            continue
        if ch == "}":
            brace_depth -= 1
            if brace_depth < 0:
                errors.append({
                    "code": "malformed_trig_syntax",
                    "source": source_label,
                    "message": "Unbalanced closing '}' in TriG document.",
                })
                return
            stripped_chars.append(ch)
            i += 1
            continue
        stripped_chars.append(ch)
        i += 1

    if in_quote is not None:
        errors.append({
            "code": "malformed_trig_syntax",
            "source": source_label,
            "message": f"Unclosed string literal ({in_quote}) in TriG document.",
        })
        return
    if brace_depth != 0:
        errors.append({
            "code": "malformed_trig_syntax",
            "source": source_label,
            "message": f"Unbalanced curly braces in TriG document (unclosed depth={brace_depth}).",
        })
        return
    if graph_blocks == 0:
        errors.append({
            "code": "malformed_trig_syntax",
            "source": source_label,
            "message": "TriG document contains no named graph blocks '{ ... }'.",
        })
        return

    cleaned = "".join(stripped_chars)

    body_lines: List[str] = []
    for raw_line in cleaned.splitlines():
        line = raw_line.strip()
        if not line:
            continue
        if re.match(r"^@prefix\b", line, re.IGNORECASE):
            m = re.match(r"^@prefix\s+([A-Za-z][A-Za-z0-9_.\-]*)?:\s*<[^>]+>\s*\.\s*$", line, re.IGNORECASE)
            if not m:
                errors.append({
                    "code": "malformed_trig_syntax",
                    "source": source_label,
                    "line": line[:120],
                    "message": f"Malformed @prefix directive in TriG (expected '@prefix pfx: <iri> .'): '{line[:120]}'",
                })
            else:
                declared_prefixes.add(m.group(1) or "")
            continue
        if re.match(r"^PREFIX\b", line, re.IGNORECASE):
            m = re.match(r"^PREFIX\s+([A-Za-z][A-Za-z0-9_.\-]*)?:\s*<[^>]+>\s*$", line, re.IGNORECASE)
            if not m:
                errors.append({
                    "code": "malformed_trig_syntax",
                    "source": source_label,
                    "line": line[:120],
                    "message": f"Malformed PREFIX directive in TriG: '{line[:120]}'",
                })
            else:
                declared_prefixes.add(m.group(1) or "")
            continue
        body_lines.append(line)

    body = "\n".join(body_lines)
    body_no_iris = re.sub(r"<[^>]*>", " ", body)

    reported_pfx: set = set()
    for m in re.finditer(r"(?<![A-Za-z0-9_.\-/:])([A-Za-z][A-Za-z0-9_.\-]*)?:([A-Za-z0-9_.\-#/]+)", body_no_iris):
        pfx = m.group(1) or ""
        local = m.group(2)
        if pfx.lower() in URI_SCHEMES:
            continue
        if pfx not in declared_prefixes and pfx not in reported_pfx:
            reported_pfx.add(pfx)
            errors.append({
                "code": "undeclared_curie_prefix",
                "source": source_label,
                "prefix": pfx or ":",
                "curie": f"{pfx}:{local}",
                "message": f"TriG CURIE '{pfx}:{local}' uses undeclared prefix '{pfx or ':'}'.",
            })

    missing_links = [
        link
        for link in ("hasAssertion", "hasProvenance", "hasPublicationInfo")
        if link not in body
    ]
    if missing_links or graph_blocks < 4:
        errors.append({
            "code": "missing_graph_linkage",
            "source": source_label,
            "graph_blocks": graph_blocks,
            "missing_links": missing_links,
            "message": (
                f"TriG Nanopublication is incomplete: found {graph_blocks} named graph block(s) (need >=4: head/assertion/provenance/pubinfo)"
                + (f", missing links {missing_links}." if missing_links else ".")
            ),
        })


def check_identifiers(view: Dict[str, Any], errors: List[Dict[str, Any]]) -> None:
    item_id = view["id"]
    for key, val in view["identifiers"].items():
        if is_unreported(val):
            continue
        vals = val if isinstance(val, list) else [val]
        for v in vals:
            if not isinstance(v, str) or is_unreported(v):
                continue
            s = v.strip()
            if PLACEHOLDER_ID_RE.search(s):
                errors.append({
                    "code": "fabricated_identifier",
                    "item_id": item_id,
                    "field": key,
                    "value": s,
                    "message": f"Identifier '{key}' contains placeholder/fabricated pattern: '{s}'.",
                })
                continue
            kl = key.lower()
            if kl == "doi":
                clean = re.sub(r"^https?://(?:dx\.)?doi\.org/", "", s, flags=re.IGNORECASE)
                clean = re.sub(r"^doi:\s*", "", clean, flags=re.IGNORECASE)
                if not DOI_RE.match(clean):
                    errors.append({
                        "code": "fabricated_identifier",
                        "item_id": item_id,
                        "field": key,
                        "value": s,
                        "message": f"Malformed DOI '{s}' (expected 10.XXXX/...).",
                    })
            elif kl == "pmid":
                if not PMID_RE.match(s):
                    errors.append({
                        "code": "fabricated_identifier",
                        "item_id": item_id,
                        "field": key,
                        "value": s,
                        "message": f"Malformed PMID '{s}' (expected 5-9 digits).",
                    })
            elif kl == "orcid":
                if not ORCID_RE.match(s):
                    errors.append({
                        "code": "fabricated_identifier",
                        "item_id": item_id,
                        "field": key,
                        "value": s,
                        "message": f"Malformed ORCID '{s}'.",
                    })
            elif kl == "arxiv":
                if not ARXIV_RE.match(s):
                    errors.append({
                        "code": "fabricated_identifier",
                        "item_id": item_id,
                        "field": key,
                        "value": s,
                        "message": f"Malformed arXiv ID '{s}'.",
                    })
            elif kl in {"trusty_uri", "nanopub_uri"} or TRUSTY_URI_RE.search(s):
                tm = TRUSTY_URI_RE.search(s)
                if tm:
                    artifact = tm.group(1)
                    if FAKE_TRUSTY_ARTIFACT_RE.match(artifact) or len(artifact) != 45:
                        errors.append({
                            "code": "fabricated_identifier",
                            "item_id": item_id,
                            "field": key,
                            "value": s,
                            "message": f"Suspicious or malformed Trusty URI '{s}' (never fabricate Trusty URIs; use 'unreported' or 'urn:local:...').",
                        })
            elif kl.endswith(".uri") or kl.endswith(".curie") or kl.endswith(".ontology_id"):
                if not CURIE_OR_URI_RE.match(s):
                    errors.append({
                        "code": "fabricated_identifier",
                        "item_id": item_id,
                        "field": key,
                        "value": s,
                        "message": f"Malformed ontology URI/CURIE '{s}'.",
                    })


def count_sentences(text: str) -> int:
    # Mask common abbreviations like et al., Fig., Eq., Dr., e.g., i.e., vs.
    cleaned = re.sub(
        r"\b(?:et\s+al|Fig|Figs|Eq|Eqs|Ref|Refs|Tab|Table|Dr|Mr|Ms|Prof|vs|e\.g|i\.e|No|Vol)\.",
        "ABBR",
        text,
        flags=re.IGNORECASE,
    )
    # Mask decimal points
    cleaned = re.sub(r"\d\.\d", "NUM", cleaned)
    parts = [p.strip() for p in re.split(r"[.!?。！？]+(?:\s+|$)", cleaned) if len(p.strip()) >= 12]
    return len(parts)


def extract_numbers_normalized(text: str) -> List[str]:
    nums = []
    for m in NUM_EXTRACT_RE.findall(text):
        clean = m.replace(",", "").lower()
        try:
            # Canonical numeric string for comparison (e.g. 0.05 == .05 == 0.050)
            val = float(clean)
            nums.append(f"{val:.6g}")
        except ValueError:
            nums.append(clean)
    return nums


def check_quantitative_grounding(
    view: Dict[str, Any],
    source_norm_texts: List[str],
    errors: List[Dict[str, Any]],
) -> None:
    assertion_text = view["assertion_text"]
    if not assertion_text or not view["evidence_spans"]:
        return

    quant_matches = QUANT_TOKEN_RE.findall(assertion_text)
    if not quant_matches:
        return

    evidence_combined = " ".join(view["evidence_spans"])
    ev_nums = set(extract_numbers_normalized(evidence_combined))
    # Also check raw normalized substring in evidence or source
    ev_norm = normalize_ws(evidence_combined).lower()
    src_nums_cache: Optional[set] = None

    missing_tokens = []
    for token in quant_matches:
        tok_nums = extract_numbers_normalized(token)
        if not tok_nums:
            continue
        if all(n in ev_nums for n in tok_nums):
            continue
        if normalize_ws(token).lower() in ev_norm:
            continue
        # Check source texts if provided
        if source_norm_texts:
            if src_nums_cache is None:
                src_nums_cache = set()
                for st in source_norm_texts:
                    src_nums_cache.update(extract_numbers_normalized(st))
            if all(n in src_nums_cache for n in tok_nums):
                continue
        missing_tokens.append(token.strip())

    if missing_tokens:
        errors.append({
            "code": "ungrounded_quantitative_value",
            "item_id": view["id"],
            "values": missing_tokens,
            "message": f"Quantitative value(s) {missing_tokens} in assertion do not appear in its bound evidence span.",
        })


def check_semantic_fidelity(view: Dict[str, Any], errors: List[Dict[str, Any]]) -> None:
    item_id = view["id"]
    assertion_text = view["assertion_text"]
    pred_lower = view["predicate"].lower()
    polarity = view["polarity"]
    hedging = view["hedging"]

    # 0a. Secondary citation / cited prior work MUST NOT use evidence_type='direct_evidence'
    if view["claim_origin"] in CITED_ORIGIN_VALUES and view["evidence_type"] in DIRECT_EVIDENCE_VALUES:
        errors.append({
            "code": "CITED_WORK_DIRECT_EVIDENCE_CONTRADICTION",
            "item_id": item_id,
            "claim_origin": view["claim_origin"],
            "evidence_type": view["evidence_type"],
            "message": "Cited prior work (secondary citation) MUST NOT use evidence_type='direct_evidence'; use 'secondary_citation', 'cited_prior_work', or 'quoted_background'.",
        })

    # 0b. Anti-double-negation: inherently negative/null predicates must NOT be paired with negated=true
    if pred_lower in INHERENTLY_NEGATIVE_PREDICATES and view.get("negated"):
        errors.append({
            "code": "DOUBLE_NEGATION_PREDICATE",
            "item_id": item_id,
            "predicate": view["predicate"],
            "message": f"Double-negation ambiguity: inherently negative/null predicate '{view['predicate']}' must NOT be combined with negated=true.",
        })

    if not assertion_text or not view["evidence_spans"]:
        return

    ev_text = " ".join(view["evidence_spans"])
    a_lower = normalize_ws(assertion_text).lower()
    ev_lower = normalize_ws(ev_text).lower()

    # 1. Prior-work conflation
    if view["claim_origin"] in PRIMARY_ORIGIN_VALUES and PRIOR_WORK_RE.search(ev_text):
        errors.append({
            "code": "prior_work_conflation",
            "item_id": item_id,
            "message": "Evidence span attributes finding to cited prior work, but claim_origin is marked as primary empirical finding.",
        })

    # 2. Dropped negation / polarity flip & flattened null/negative findings
    ev_has_neg = bool(NEGATION_RE.search(ev_text))
    ev_has_nonsig_p = bool(NON_SIG_P_RE.search(ev_text))
    a_has_neg = (
        bool(NEGATION_RE.search(assertion_text))
        or pred_lower in INHERENTLY_NEGATIVE_PREDICATES
        or pred_lower == "contradicts"
    )
    if ev_has_neg and not a_has_neg and polarity not in {"negative", "null", "refuted", "absent", "no_effect"}:
        errors.append({
            "code": "dropped_negation_or_polarity_flip",
            "item_id": item_id,
            "message": "Evidence span contains explicit negation/null-effect language that is dropped or flipped in the assertion.",
        })
    elif ev_has_nonsig_p and not a_has_neg and (
        polarity == "positive" or (pred_lower in AFFIRMATIVE_EFFECT_PREDICATES and polarity not in {"null", "negative", "refuted", "absent", "no_effect"})
    ):
        errors.append({
            "code": "flattened_null_or_negative_claim",
            "item_id": item_id,
            "message": "Evidence span reports a non-significant statistical result (e.g., p >= 0.05) that was flattened into an affirmative/positive claim.",
        })

    # 3. Dropped hedging / causal overclaim & flattened hedged certainty
    ev_hedged = bool(HEDGING_OR_CORR_RE.search(ev_text))
    a_strong_causal = bool(STRONG_CAUSAL_RE.search(assertion_text)) or pred_lower in {"causes", "directly_causes", "proves"}
    a_has_hedge = bool(HEDGING_OR_CORR_RE.search(assertion_text)) or hedging in {
        "hedged",
        "hypothesis",
        "speculative",
        "tentative",
        "correlational",
        "uncertain",
    }
    if ev_hedged and a_strong_causal and not a_has_hedge:
        errors.append({
            "code": "dropped_hedging_or_causal_overclaim",
            "item_id": item_id,
            "message": "Evidence span uses correlational/hedged language, but assertion upgrades it to unqualified causation.",
        })
    elif ev_hedged and hedging in {"established", "certain", "confirmed", "definitive"} and not bool(HEDGING_OR_CORR_RE.search(assertion_text)):
        errors.append({
            "code": "flattened_hedged_claim",
            "item_id": item_id,
            "hedging": hedging,
            "message": f"Evidence span uses hedged/correlational language, but assertion flattens certainty to hedging='{hedging}'.",
        })

    # 4. Dropped condition / scope qualifier
    has_structured_conditions = not is_unreported(view["conditions"])
    if not has_structured_conditions:
        missing_conds: List[str] = []
        for _cname, pat in CONDITION_PATTERNS:
            for m in pat.finditer(ev_text):
                phrase = normalize_ws(m.group(0)).lower()
                core = normalize_ws(m.group(1)).lower()
                if phrase not in a_lower and core not in a_lower:
                    missing_conds.append(m.group(0).strip())
        if missing_conds:
            errors.append({
                "code": "dropped_condition_or_scope",
                "item_id": item_id,
                "missing_conditions": missing_conds[:3],
                "message": f"Scope/condition qualifier(s) {missing_conds[:3]} present in evidence are missing from assertion and conditions field.",
            })


def verify_optional_sha256(data: Any, errors: List[Dict[str, Any]]) -> None:
    """Verify sha256 ONLY when explicitly declared AND the referenced file exists locally."""
    if not isinstance(data, dict):
        return
    sources = data.get("sources")
    if not isinstance(sources, list):
        return
    for entry in sources:
        if not isinstance(entry, dict):
            continue
        declared = entry.get("sha256")
        path_val = entry.get("path") or entry.get("file") or entry.get("source")
        if not isinstance(declared, str) or not declared.strip() or not isinstance(path_val, str) or not path_val.strip():
            continue
        p = Path(path_val)
        if not p.is_file():
            # Do NOT hard-fail when sandbox paths like /input/... are audited from another environment
            continue
        actual = hashlib.sha256(p.read_bytes()).hexdigest()
        if actual.lower() != declared.strip().lower():
            errors.append({
                "code": "sha256_mismatch",
                "path": path_val,
                "declared": declared.strip(),
                "actual": actual,
                "message": f"Declared sha256 for '{path_val}' does not match file contents.",
            })


def load_source_texts(source_paths: Sequence[str]) -> Tuple[List[str], List[Dict[str, Any]]]:
    texts: List[str] = []
    warnings: List[Dict[str, Any]] = []
    for sp in source_paths:
        p = Path(sp)
        if not p.is_file():
            warnings.append({
                "code": "source_file_not_found",
                "path": sp,
                "message": f"Provided --source path '{sp}' does not exist locally; skipping quote verification against it.",
            })
            continue
        try:
            raw = p.read_text(encoding="utf-8", errors="replace")
            texts.append(normalize_ws(raw).lower())
        except OSError as exc:
            warnings.append({
                "code": "source_file_unreadable",
                "path": sp,
                "message": f"Could not read --source '{sp}': {exc}",
            })
    return texts, warnings


def check_contract_hygiene(data: Any, warnings: List[Dict[str, Any]]) -> None:
    """Warn on duplicated top-level + result.* arrays and host absolute path leaks."""
    if not isinstance(data, dict):
        return
    array_keys = ("nanopublications", "nanopubs", "assertions", "claims", "items", "records", "knowledge_units")
    top_arrays = [k for k in array_keys if isinstance(data.get(k), list) and len(data[k]) > 0]
    res = data.get("result")
    if top_arrays and isinstance(res, dict):
        nested_arrays = [k for k in array_keys if isinstance(res.get(k), list) and len(res[k]) > 0]
        if nested_arrays:
            warnings.append({
                "code": "duplicated_result_array",
                "top_keys": top_arrays,
                "nested_keys": [f"result.{k}" for k in nested_arrays],
                "message": "Both top-level and 'result.*' contain populated assertion arrays; keep a single compact native output_contract copy.",
            })

    # Check host absolute path leaks in sources[]
    sources = data.get("sources")
    if isinstance(sources, list):
        for entry in sources:
            val = entry if isinstance(entry, str) else (
                entry.get("path") or entry.get("file") or entry.get("source") if isinstance(entry, dict) else None
            )
            if isinstance(val, str) and HOST_ABS_PATH_RE.search(val):
                warnings.append({
                    "code": "absolute_path_leak",
                    "value": val,
                    "message": f"Host absolute path '{val}' detected in sources[]; use portable relative paths.",
                })


def audit_file(
    result_path: str,
    source_paths: Sequence[str],
    trig_paths: Sequence[str] = (),
) -> Dict[str, Any]:
    errors: List[Dict[str, Any]] = []
    warnings: List[Dict[str, Any]] = []

    p = Path(result_path)
    if not p.is_file():
        errors.append({
            "code": "missing_file",
            "path": result_path,
            "message": f"Result file not found: '{result_path}'.",
        })
        return {
            "status": "fail",
            "result_path": result_path,
            "summary": {"total_items": 0, "error_count": len(errors), "warning_count": 0},
            "errors": errors,
            "warnings": warnings,
        }

    # Direct TriG file audit support
    if p.suffix.lower() == ".trig":
        trig_text = p.read_text(encoding="utf-8", errors="replace")
        audit_trig_text(trig_text, result_path, errors)
        overall_status = "fail" if errors else ("warn" if warnings else "pass")
        return {
            "status": overall_status,
            "result_path": result_path,
            "container_key": "trig",
            "summary": {
                "total_items": 1,
                "error_count": len(errors),
                "warning_count": len(warnings),
            },
            "errors": errors,
            "warnings": warnings,
        }

    try:
        data = json.loads(p.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as exc:
        errors.append({
            "code": "invalid_json",
            "path": result_path,
            "message": f"Failed to parse JSON: {exc}",
        })
        return {
            "status": "fail",
            "result_path": result_path,
            "summary": {"total_items": 0, "error_count": len(errors), "warning_count": 0},
            "errors": errors,
            "warnings": warnings,
        }

    for tp in trig_paths:
        tp_path = Path(tp)
        if not tp_path.is_file():
            errors.append({
                "code": "missing_file",
                "path": tp,
                "message": f"TriG file not found: '{tp}'.",
            })
        else:
            audit_trig_text(tp_path.read_text(encoding="utf-8", errors="replace"), tp, errors)

    if isinstance(data, dict):
        for tk in ("trig", "rdf_trig", "nanopub_trig"):
            tv = data.get(tk)
            if isinstance(tv, str) and tv.strip():
                audit_trig_text(tv, f"{result_path}#{tk}", errors)

    check_contract_hygiene(data, warnings)
    verify_optional_sha256(data, errors)
    source_norm_texts, src_warnings = load_source_texts(source_paths)
    warnings.extend(src_warnings)

    items, container_key = extract_items(data)
    top_status = str(data.get("status", "")).strip().lower() if isinstance(data, dict) else ""
    top_uncertainties = data.get("uncertainties") if isinstance(data, dict) else None
    has_uncertainties = isinstance(top_uncertainties, list) and len(top_uncertainties) > 0

    if len(items) == 0 and top_status in {"success", "completed", "ok", "complete"}:
        errors.append({
            "code": "empty_nanopublications",
            "message": f"Top-level status is '{top_status}' but 0 Nanopublications/assertions were extracted.",
        })

    seen_signatures: Dict[str, str] = {}
    any_missing_metadata = False

    for idx, item in enumerate(items):
        view = parse_item_view(item, idx)
        item_id = view["id"]

        # 1. Four-graph integrity & JSON-LD/TriG prefix closure
        check_four_graph_linkage(view, errors)
        check_jsonld_prefix_closure(data, view, errors)
        for tk in ("trig", "rdf_trig"):
            tv = item.get(tk)
            if isinstance(tv, str) and tv.strip():
                audit_trig_text(tv, f"{item_id}#{tk}", errors)

        pub = view["pubinfo_obj"]
        if pub:
            doi_val = view["identifiers"].get("doi")
            if is_unreported(pub.get("title")) or is_unreported(pub.get("authors")) or (doi_val is not None and is_unreported(doi_val)):
                any_missing_metadata = True
            sp_val = pub.get("source_path")
            if isinstance(sp_val, str) and HOST_ABS_PATH_RE.search(sp_val):
                warnings.append({
                    "code": "absolute_path_leak",
                    "item_id": item_id,
                    "value": sp_val,
                    "message": f"Host absolute path '{sp_val}' detected in pubinfo.source_path; use portable relative paths.",
                })

        # 2. Identifier fabrication / syntax
        check_identifiers(view, errors)

        # 3. Granularity: detect bundled multi-claim paragraphs
        a_text = view["assertion_text"]
        if a_text:
            sent_count = count_sentences(a_text)
            if sent_count >= 3 or (len(a_text) > 500 and (sent_count >= 2 or a_text.count(";") >= 2)):
                errors.append({
                    "code": "bundled_multi_claim_assertion",
                    "item_id": item_id,
                    "char_length": len(a_text),
                    "sentence_count": sent_count,
                    "message": "Assertion appears to bundle multiple claims/sentences into one field instead of atomic decomposition.",
                })
            elif len(a_text) > 280:
                warnings.append({
                    "code": "long_assertion_text",
                    "item_id": item_id,
                    "char_length": len(a_text),
                    "message": "Assertion text exceeds 280 characters; verify whether it can be split into finer atomic claims.",
                })

        # 4. Evidence span & locator presence
        if view["status"] not in UNSUPPORTED_STATUSES:
            if not view["evidence_spans"] or not view["has_locator"]:
                missing_parts = []
                if not view["evidence_spans"]:
                    missing_parts.append("evidence_span")
                if not view["has_locator"]:
                    missing_parts.append("source locator")
                errors.append({
                    "code": "missing_evidence_or_locator",
                    "item_id": item_id,
                    "missing": missing_parts,
                    "message": f"Assertion is missing required {', '.join(missing_parts)}.",
                })

        # 5. Quote grounding against provided --source files
        if source_norm_texts and view["evidence_spans"]:
            for sp in view["evidence_spans"]:
                sp_norm = normalize_ws(sp).lower()
                if len(sp_norm) < 8:
                    continue
                if not any(sp_norm in st for st in source_norm_texts):
                    errors.append({
                        "code": "ungrounded_evidence_quote",
                        "item_id": item_id,
                        "quote": sp[:140],
                        "message": "Evidence span quote could not be matched verbatim in any provided --source text.",
                    })

        # 6. Quantitative grounding
        check_quantitative_grounding(view, source_norm_texts, errors)

        # 7. Semantic fidelity (prior work, negation, hedging/causation, conditions)
        check_semantic_fidelity(view, errors)

        # 8. Non-blocking advisory warnings
        pred = view["predicate"]
        if pred and pred.lower() not in CONTROLLED_PREDICATES:
            warnings.append({
                "code": "uncontrolled_predicate",
                "item_id": item_id,
                "predicate": pred,
                "message": f"Predicate '{pred}' is outside the recommended controlled vocabulary.",
            })

        if not view["evidence_type"] and view["status"] not in UNSUPPORTED_STATUSES:
            warnings.append({
                "code": "missing_evidence_type",
                "item_id": item_id,
                "message": "Consider declaring evidence_type ('direct_evidence', 'indirect_inference', or 'secondary_citation').",
            })

        if is_unreported(view["confidence_basis"]) and view["status"] not in UNSUPPORTED_STATUSES:
            warnings.append({
                "code": "missing_confidence_basis",
                "item_id": item_id,
                "message": "Consider recording confidence_basis explaining why the evidence span supports the assertion.",
            })

        # Duplicate detection (advisory warning)
        cond_key = normalize_key(json.dumps(view["conditions"], sort_keys=True, ensure_ascii=False)) if not is_unreported(view["conditions"]) else ""
        if view["subject"] and view["predicate"] and view["object"]:
            sig = f"{normalize_key(view['subject'])}|{normalize_key(view['predicate'])}|{normalize_key(view['object'])}|{view['polarity']}|{cond_key}"
        else:
            sig = f"{normalize_key(a_text)}|{view['polarity']}|{cond_key}"
        if sig.strip("|"):
            if sig in seen_signatures:
                warnings.append({
                    "code": "duplicate_assertion",
                    "item_id": item_id,
                    "duplicate_of": seen_signatures[sig],
                    "message": f"Assertion duplicates '{seen_signatures[sig]}'; consider merging via 'dedupe'.",
                })
            else:
                seen_signatures[sig] = item_id

    if any_missing_metadata and top_status in {"success", "completed", "ok", "complete"} and not has_uncertainties:
        warnings.append({
            "code": "missing_partial_or_uncertainty_disclosure",
            "message": "Some source metadata/identifiers are unreported; set status='partial' or document gaps in uncertainties[].",
        })

    overall_status = "fail" if errors else ("warn" if warnings else "pass")
    return {
        "status": overall_status,
        "result_path": result_path,
        "container_key": container_key,
        "summary": {
            "total_items": len(items),
            "error_count": len(errors),
            "warning_count": len(warnings),
        },
        "errors": errors,
        "warnings": warnings,
    }


def merge_list_unique(a: List[Any], b: List[Any]) -> List[Any]:
    out = list(a)
    seen = {json.dumps(x, sort_keys=True, ensure_ascii=False) for x in out}
    for x in b:
        key = json.dumps(x, sort_keys=True, ensure_ascii=False)
        if key not in seen:
            seen.add(key)
            out.append(x)
    return out


def dedupe_file(input_path: str, out_path: Optional[str]) -> Dict[str, Any]:
    p = Path(input_path)
    data = json.loads(p.read_text(encoding="utf-8"))
    items, container_key = extract_items(data)

    merged_items: List[Dict[str, Any]] = []
    sig_to_idx: Dict[str, int] = {}

    for idx, item in enumerate(items):
        view = parse_item_view(item, idx)
        cond_key = normalize_key(json.dumps(view["conditions"], sort_keys=True, ensure_ascii=False)) if not is_unreported(view["conditions"]) else ""
        if view["subject"] and view["predicate"] and view["object"]:
            sig = f"{normalize_key(view['subject'])}|{normalize_key(view['predicate'])}|{normalize_key(view['object'])}|{view['polarity']}|{cond_key}"
        else:
            sig = f"{normalize_key(view['assertion_text'])}|{view['polarity']}|{cond_key}"

        if sig in sig_to_idx:
            target = merged_items[sig_to_idx[sig]]
            # Merge evidence spans & locators without losing provenance
            t_prov = target.get("provenance") if isinstance(target.get("provenance"), dict) else target
            s_prov = item.get("provenance") if isinstance(item.get("provenance"), dict) else item

            # Merge spans into evidence_spans list
            t_spans = as_str_list(t_prov.get("evidence_spans") or t_prov.get("evidence_span"))
            s_spans = as_str_list(s_prov.get("evidence_spans") or s_prov.get("evidence_span"))
            combined_spans = merge_list_unique(t_spans, s_spans)
            if len(combined_spans) > 1:
                t_prov["evidence_spans"] = combined_spans
            elif len(combined_spans) == 1 and "evidence_span" not in t_prov:
                t_prov["evidence_span"] = combined_spans[0]

            # Merge locators
            t_locs = t_prov.get("locators")
            if not isinstance(t_locs, list):
                t_locs = [t_prov["locator"]] if "locator" in t_prov and t_prov["locator"] is not None else []
            s_locs = s_prov.get("locators")
            if not isinstance(s_locs, list):
                s_locs = [s_prov["locator"]] if "locator" in s_prov and s_prov["locator"] is not None else []
            combined_locs = merge_list_unique(t_locs, s_locs)
            if len(combined_locs) > 1:
                t_prov["locators"] = combined_locs

            merged_from = target.get("merged_from")
            if not isinstance(merged_from, list):
                merged_from = []
            if view["id"] not in merged_from:
                merged_from.append(view["id"])
            target["merged_from"] = merged_from
        else:
            sig_to_idx[sig] = len(merged_items)
            merged_items.append(json.loads(json.dumps(item)))

    # Write back into original native contract structure verbatim
    result_obj = json.loads(json.dumps(data))
    if isinstance(result_obj, list):
        result_obj = merged_items
    elif isinstance(result_obj, dict) and container_key:
        if "." in container_key:
            w, k = container_key.split(".", 1)
            result_obj[w][k] = merged_items
        else:
            result_obj[container_key] = merged_items

    if out_path:
        out_p = Path(out_path)
        out_p.parent.mkdir(parents=True, exist_ok=True)
        out_p.write_text(json.dumps(result_obj, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")

    return {
        "status": "ok",
        "input_count": len(items),
        "output_count": len(merged_items),
        "merged_duplicates": len(items) - len(merged_items),
        "out_path": out_path,
    }


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        description="Nanopublication audit & deduplication CLI (pure stdlib, non-blocking by default)."
    )
    sub = parser.add_subparsers(dest="command")

    p_audit = sub.add_parser("audit", help="Audit a Nanopublication result JSON file.")
    p_audit.add_argument("result_json", help="Path to result.json (relative, /input/..., or /app/...).")
    p_audit.add_argument(
        "--source",
        action="append",
        default=[],
        help="Optional source text file(s) to verify verbatim quote & numeric grounding (repeatable).",
    )
    p_audit.add_argument(
        "--trig",
        action="append",
        default=[],
        help="Optional TriG file(s) to verify 4-graph Nanopublication syntax & @prefix closure (repeatable).",
    )
    p_audit.add_argument("--out", default=None, help="Optional path to write the JSON audit report.")
    p_audit.add_argument(
        "--strict",
        action="store_true",
        help="Exit with code 1 when hard errors are found (default: non-blocking exit 0).",
    )

    p_dedupe = sub.add_parser("dedupe", help="Deduplicate Nanopublication assertions while merging provenance.")
    p_dedupe.add_argument("input_json", help="Path to input JSON containing assertions/nanopublications.")
    p_dedupe.add_argument("--out", required=True, help="Output path for deduplicated JSON.")

    return parser


def main(argv: Optional[Sequence[str]] = None) -> int:
    raw_argv = list(sys.argv[1:] if argv is None else argv)
    # Ergonomic shorthand: if first arg is a path (not a subcommand or flag), default to 'audit'
    if raw_argv and raw_argv[0] not in {"audit", "dedupe", "-h", "--help"} and not raw_argv[0].startswith("-"):
        raw_argv = ["audit"] + raw_argv

    parser = build_parser()
    args = parser.parse_args(raw_argv)

    if args.command == "audit":
        report = audit_file(args.result_json, args.source, args.trig)
        report_str = json.dumps(report, indent=2, ensure_ascii=False)
        if args.out:
            out_p = Path(args.out)
            out_p.parent.mkdir(parents=True, exist_ok=True)
            out_p.write_text(report_str + "\n", encoding="utf-8")
        print(report_str)
        if args.strict and report["summary"]["error_count"] > 0:
            return 1
        return 0

    if args.command == "dedupe":
        summary = dedupe_file(args.input_json, args.out)
        print(json.dumps(summary, indent=2, ensure_ascii=False))
        return 0

    parser.print_help()
    return 0


if __name__ == "__main__":
    sys.exit(main())
