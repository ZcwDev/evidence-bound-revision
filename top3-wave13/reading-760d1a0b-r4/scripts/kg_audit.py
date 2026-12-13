#!/usr/bin/env python3
"""Pure-stdlib Literature Knowledge Graph auditor, query engine, and incremental merger.

Supports:
  - validate: Non-blocking (exit 0) by default with structured errors/warnings JSON;
              --strict exits 1 when errors are found.
  - query:    Deterministic subgraph/provenance/conflict queries over graph JSON.
  - merge:    ID-preserving incremental graph merge with alias alignment & conflict tracking.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import os
import re
import sys
from collections import deque
from pathlib import Path
from typing import Any, Dict, List, Optional, Set, Tuple

# ---------------------------------------------------------------------------
# Constants & Domain Rules
# ---------------------------------------------------------------------------

CONTRADICTORY_RELATION_PAIRS: Set[Tuple[str, str]] = {
    ("supports", "contradicts"),
    ("supports", "refutes"),
    ("confirms", "contradicts"),
    ("confirms", "refutes"),
    ("increases", "decreases"),
    ("activates", "inhibits"),
    ("causes", "prevents"),
    ("improves", "degrades"),
    ("outperforms", "underperforms"),
}

ASYMMETRIC_RELATIONS: Set[str] = {
    "outperforms",
    "superior_to",
    "better_than",
    "causes",
    "precedes",
    "derived_from",
}

AFFIRMATIVE_RELATIONS: Set[str] = {
    "outperforms",
    "supports",
    "confirms",
    "causes",
    "increases",
    "improves",
    "activates",
    "demonstrates",
}

NEGATION_PATTERNS = [
    re.compile(r"\bno\s+significant\b", re.IGNORECASE),
    re.compile(r"\bdid\s+not\b", re.IGNORECASE),
    re.compile(r"\bdoes\s+not\b", re.IGNORECASE),
    re.compile(r"\bdo\s+not\b", re.IGNORECASE),
    re.compile(r"\bfailed\s+to\b", re.IGNORECASE),
    re.compile(r"\bno\s+evidence\b", re.IGNORECASE),
    re.compile(r"\bno\s+effect\b", re.IGNORECASE),
    re.compile(r"\bno\s+reaction\b", re.IGNORECASE),
    re.compile(r"\bnot\s+observed\b", re.IGNORECASE),
    re.compile(r"\bnot\s+outperform\b", re.IGNORECASE),
    re.compile(r"\bnot\s+support\b", re.IGNORECASE),
    re.compile(r"\bnot\s+improve\b", re.IGNORECASE),
    re.compile(r"\bneither\b", re.IGNORECASE),
    re.compile(r"无显著"),
    re.compile(r"未观察到"),
    re.compile(r"未能"),
    re.compile(r"并非"),
    re.compile(r"不支持"),
    re.compile(r"不优于"),
    re.compile(r"无反应"),
    re.compile(r"无明显"),
    re.compile(r"不影响"),
]

VALID_POLARITIES: Set[str] = {"positive", "negative", "neutral", "no_effect"}
VALID_CERTAINTIES: Set[str] = {"empirical", "hedged", "hypothesized"}

MUTUALLY_EXCLUSIVE_TYPE_GROUPS: List[Set[str]] = [
    {"researcher", "author", "person"},
    {"material", "compound", "chemical", "sample"},
    {"method", "algorithm", "model", "protocol"},
    {"metric", "measurement", "score"},
    {"conclusion", "claim", "finding"},
]

PLACEHOLDER_ID_PATTERNS = [
    re.compile(r"^10\.0000/", re.IGNORECASE),
    re.compile(r"^10\.xxxx/", re.IGNORECASE),
    re.compile(r"\b(?:TBD|TODO|PLACEHOLDER|FAKE|DUMMY|XXXXX|0000000)\b", re.IGNORECASE),
    re.compile(r"^https?://(?:www\.)?example\.(?:com|org|net)/", re.IGNORECASE),
]

DOI_REGEX = re.compile(r"^10\.\d{4,9}/\S+$")
PDF_PAGE_LOCATOR_REGEX = re.compile(
    r"(?:\bpdf\s*page\b|\bpage\s*\d+\b|\bp\.\s*\d+\b|\bpp\.\s*\d+\b|第\s*\d+\s*页)",
    re.IGNORECASE,
)

DISTINCT_INSTANCE_KEYS = ("sample_id", "dataset_id", "model_instance", "experimental_condition")
ABSOLUTE_LOCAL_PATH_REGEX = re.compile(r"^(?:/|[A-Za-z]:[\\/]|\\\\|~/)")


def _is_absolute_local_path(val: Any) -> bool:
    if not isinstance(val, str):
        return False
    s = val.strip()
    if not s or s.startswith(("http://", "https://")):
        return False
    return bool(ABSOLUTE_LOCAL_PATH_REGEX.match(s))


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------


def _load_json(path: str) -> Any:
    with open(path, "r", encoding="utf-8") as fh:
        return json.load(fh)


def _norm(text: Any) -> str:
    if text is None:
        return ""
    return re.sub(r"\s+", " ", str(text)).strip().lower()


def _extract_graph(data: Any) -> Dict[str, Any]:
    if not isinstance(data, dict):
        return {}
    if "nodes" in data or "edges" in data or "entities" in data or "relations" in data:
        return data
    for key in ("graph", "knowledge_graph", "kg"):
        sub = data.get(key)
        if isinstance(sub, dict):
            return sub
    return data


def _get_nodes(graph: Dict[str, Any]) -> List[Dict[str, Any]]:
    raw = graph.get("nodes")
    if raw is None:
        raw = graph.get("entities")
    return [n for n in raw if isinstance(n, dict)] if isinstance(raw, list) else []


def _get_edges(graph: Dict[str, Any]) -> List[Dict[str, Any]]:
    raw = graph.get("edges")
    if raw is None:
        raw = graph.get("relations")
    return [e for e in raw if isinstance(e, dict)] if isinstance(raw, list) else []


def _node_id(node: Dict[str, Any]) -> str:
    for k in ("id", "canonical_id", "node_id", "entity_id"):
        v = node.get(k)
        if v is not None and str(v).strip():
            return str(v).strip()
    return ""


def _node_name(node: Dict[str, Any]) -> str:
    for k in ("canonical_name", "name", "label", "surface_form"):
        v = node.get(k)
        if v is not None and str(v).strip():
            return str(v).strip()
    return ""


def _node_types(node: Dict[str, Any]) -> List[str]:
    for k in ("type", "entity_type", "category", "types"):
        v = node.get(k)
        if isinstance(v, str) and v.strip():
            return [v.strip()]
        if isinstance(v, list):
            cleaned = [str(x).strip() for x in v if str(x).strip()]
            if cleaned:
                return cleaned
    return []


def _edge_id(edge: Dict[str, Any], idx: int) -> str:
    for k in ("id", "edge_id", "relation_id"):
        v = edge.get(k)
        if v is not None and str(v).strip():
            return str(v).strip()
    return f"edge_{idx}"


def _edge_src(edge: Dict[str, Any]) -> str:
    for k in ("source", "subject", "from", "head", "source_id_node"):
        v = edge.get(k)
        if v is not None and str(v).strip():
            return str(v).strip()
    return ""


def _edge_dst(edge: Dict[str, Any]) -> str:
    for k in ("target", "object", "to", "tail", "target_id_node"):
        v = edge.get(k)
        if v is not None and str(v).strip():
            return str(v).strip()
    return ""


def _edge_rel(edge: Dict[str, Any]) -> str:
    for k in ("relation", "type", "predicate", "label"):
        v = edge.get(k)
        if v is not None and str(v).strip():
            return str(v).strip()
    return ""


def _extract_provenance_list(obj: Dict[str, Any]) -> List[Dict[str, Any]]:
    for k in ("provenance", "evidence", "evidences"):
        val = obj.get(k)
        if isinstance(val, dict):
            return [val]
        if isinstance(val, list):
            return [p for p in val if isinstance(p, dict)]
    # Inline provenance fields
    inline_keys = (
        "source_id", "source_doc", "paper_id", "doc_id", "document_id",
        "paragraph_id", "locator", "section", "line", "line_number",
        "table_id", "figure_id", "page",
        "evidence_quote", "quote", "excerpt", "text", "verbatim_quote",
    )
    if any(k in obj for k in inline_keys):
        return [obj]
    return []


def _prov_source(p: Dict[str, Any]) -> str:
    for k in ("source_id", "source_doc", "paper_id", "doc_id", "document_id", "source", "doi"):
        v = p.get(k)
        if v is not None and str(v).strip():
            return str(v).strip()
    return ""


def _prov_locator(p: Dict[str, Any]) -> str:
    for k in ("paragraph_id", "locator", "section", "line", "line_number", "table_id", "figure_id", "location", "page"):
        v = p.get(k)
        if v is not None and str(v).strip():
            return str(v).strip()
    return ""


def _prov_quote(p: Dict[str, Any]) -> str:
    for k in ("evidence_quote", "quote", "verbatim_quote", "excerpt", "text", "snippet"):
        v = p.get(k)
        if v is not None and str(v).strip():
            return str(v).strip()
    return ""


def _has_conflict_marker(edge: Dict[str, Any]) -> bool:
    for k in ("conflict_id", "conflict_status", "conflicts_with"):
        v = edge.get(k)
        if isinstance(v, str) and v.strip():
            return True
        if isinstance(v, list) and len(v) > 0:
            return True
    return False


def _is_negated(edge: Dict[str, Any]) -> bool:
    if edge.get("negated") is True:
        return True
    pol = _norm(edge.get("polarity"))
    if pol in ("negative", "negated", "false", "absent", "neutral", "null", "no_effect"):
        return True
    return False


def _numeric_values_conflict(e1: Dict[str, Any], e2: Dict[str, Any]) -> bool:
    v1, v2 = e1.get("value"), e2.get("value")
    if v1 is None or v2 is None or isinstance(v1, bool) or isinstance(v2, bool):
        return False
    u1, u2 = _norm(e1.get("units")), _norm(e2.get("units"))
    if u1 != u2:
        return False
    try:
        return float(v1) != float(v2)
    except (ValueError, TypeError):
        return _norm(v1) != _norm(v2)


def _conditions_signature(edge: Dict[str, Any]) -> str:
    cond = edge.get("conditions") or edge.get("qualifiers")
    if not cond:
        return ""
    if isinstance(cond, dict):
        return json.dumps({k: _norm(v) for k, v in sorted(cond.items())}, sort_keys=True)
    if isinstance(cond, list):
        return json.dumps(sorted(_norm(x) for x in cond))
    return _norm(cond)


def _are_contradictory_relations(rel1: str, rel2: str) -> bool:
    r1, r2 = _norm(rel1), _norm(rel2)
    return (r1, r2) in CONTRADICTORY_RELATION_PAIRS or (r2, r1) in CONTRADICTORY_RELATION_PAIRS


def _sha256_file(path: str) -> str:
    h = hashlib.sha256()
    with open(path, "rb") as fh:
        for chunk in iter(lambda: fh.read(65536), b""):
            h.update(chunk)
    return h.hexdigest()


def _extract_manifest_papers(manifest: Any) -> List[Dict[str, Any]]:
    if isinstance(manifest, list):
        return [p for p in manifest if isinstance(p, dict)]
    if isinstance(manifest, dict):
        for k in ("papers", "sources", "documents", "corpus", "items"):
            v = manifest.get(k)
            if isinstance(v, list):
                return [p for p in v if isinstance(p, dict)]
    return []


def _manifest_lacks_pdf_pages(manifest: Any, corpus_data: Any) -> bool:
    if isinstance(manifest, dict):
        if manifest.get("has_pdf_pages") is False:
            return True
        if _norm(manifest.get("locator_type")) in ("jats_paragraph_id", "paragraph_id", "jats"):
            return True
        papers = _extract_manifest_papers(manifest)
        if papers:
            has_pdf = any(
                str(p.get("path", p.get("file", ""))).lower().endswith(".pdf")
                for p in papers
            )
            has_jats = any(
                "jats" in _norm(p.get("format", p.get("locator_type", "")))
                or str(p.get("path", p.get("file", ""))).lower().endswith((".json", ".xml"))
                for p in papers
            )
            if has_jats and not has_pdf:
                return True
    if isinstance(corpus_data, dict):
        if corpus_data.get("has_pdf_pages") is False:
            return True
        if "paragraphs" in corpus_data and not corpus_data.get("pdf_pages"):
            return True
    return False


def _collect_corpus_text(corpus_data: Any) -> str:
    if corpus_data is None:
        return ""
    if isinstance(corpus_data, str):
        return corpus_data
    parts: List[str] = []

    def _walk(obj: Any) -> None:
        if isinstance(obj, str):
            parts.append(obj)
        elif isinstance(obj, list):
            for item in obj:
                _walk(item)
        elif isinstance(obj, dict):
            for v in obj.values():
                _walk(v)

    _walk(corpus_data)
    return "\n".join(parts)


def _strip_format_ext(ref: str) -> str:
    return re.sub(r"\.(?:json|md|markdown|txt|xml|pdf|html)$", "", _norm(ref))


def _is_placeholder_id(val: str) -> bool:
    s = val.strip()
    if not s:
        return False
    for pat in PLACEHOLDER_ID_PATTERNS:
        if pat.search(s):
            return True
    return False


def _number_in_text(num: Any, text: str) -> bool:
    if num is None or isinstance(num, bool):
        return True
    raw = str(num).strip()
    if not raw:
        return True
    if raw in text:
        return True
    try:
        fval = float(raw)
        # Match formatted variants (e.g. 92.0 vs 92, 0.92 vs 92%)
        candidates = {
            f"{fval:g}",
            f"{fval:.1f}",
            f"{fval:.2f}",
            f"{fval:.3f}",
            str(int(fval)) if fval.is_integer() else raw,
        }
        if 0 < abs(fval) <= 1.0:
            pct = fval * 100.0
            candidates.update({f"{pct:g}", f"{pct:.1f}", f"{pct:.2f}"})
        return any(c in text for c in candidates)
    except (ValueError, TypeError):
        return True


# ---------------------------------------------------------------------------
# Subcommand: validate
# ---------------------------------------------------------------------------


def validate_kg(
    graph_data: Dict[str, Any],
    result_data: Optional[Dict[str, Any]] = None,
    manifest_data: Optional[Any] = None,
    corpus_data: Optional[Any] = None,
) -> Dict[str, Any]:
    errors: List[Dict[str, Any]] = []
    warnings: List[Dict[str, Any]] = []

    def add_err(code: str, message: str, item_id: Optional[str] = None) -> None:
        entry: Dict[str, Any] = {"code": code, "message": message}
        if item_id is not None:
            entry["item_id"] = item_id
        errors.append(entry)

    def add_warn(code: str, message: str, item_id: Optional[str] = None) -> None:
        entry: Dict[str, Any] = {"code": code, "message": message}
        if item_id is not None:
            entry["item_id"] = item_id
        warnings.append(entry)

    graph = _extract_graph(graph_data)
    nodes = _get_nodes(graph)
    edges = _get_edges(graph)
    no_pdf_pages = _manifest_lacks_pdf_pages(manifest_data, corpus_data)
    corpus_text = _collect_corpus_text(corpus_data)

    # Collect documented non-merge pairs / surface forms
    non_merge_decisions = graph.get("non_merge_decisions") or []
    non_merge_pairs: Set[Tuple[str, str]] = set()
    non_merge_surfaces: Set[str] = set()
    for nmd in non_merge_decisions if isinstance(non_merge_decisions, list) else []:
        if not isinstance(nmd, dict):
            continue
        b_id = str(nmd.get("base_node_id") or "").strip()
        i_id = str(nmd.get("incoming_node_id") or "").strip()
        if b_id and i_id:
            non_merge_pairs.add((b_id, i_id))
            non_merge_pairs.add((i_id, b_id))
        pair = nmd.get("node_ids") or nmd.get("pair")
        if isinstance(pair, list) and len(pair) >= 2:
            for a_i in range(len(pair)):
                for b_i in range(a_i + 1, len(pair)):
                    non_merge_pairs.add((str(pair[a_i]).strip(), str(pair[b_i]).strip()))
                    non_merge_pairs.add((str(pair[b_i]).strip(), str(pair[a_i]).strip()))
        sf = _norm(nmd.get("surface_form"))
        if sf:
            non_merge_surfaces.add(sf)

    # 1. Node checks: duplicate IDs, self-contradictory types, provenance, fabricated IDs
    node_map: Dict[str, Dict[str, Any]] = {}
    node_names_by_id: Dict[str, List[str]] = {}
    seen_sources: Set[str] = set()

    for idx, node in enumerate(nodes):
        nid = _node_id(node)
        name = _node_name(node)
        types = _node_types(node)

        if not nid:
            add_err("missing_node_id", f"Node at index {idx} is missing an id.", f"node_{idx}")
            continue

        if nid in node_map:
            add_err(
                "duplicate_node_id",
                f"Duplicate node ID '{nid}' detected (existing='{_node_name(node_map[nid])}', new='{name}').",
                nid,
            )
        else:
            node_map[nid] = node

        aliases = [name] if name else []
        for ak in ("aliases", "surface_forms"):
            av = node.get(ak)
            if isinstance(av, list):
                aliases.extend(str(a).strip() for a in av if str(a).strip())
        node_names_by_id[nid] = aliases

        if not name:
            add_err("missing_node_name", f"Node '{nid}' has no canonical_name/name.", nid)

        if not types:
            add_err("self_contradictory_entity_type", f"Node '{nid}' has no entity type.", nid)
        else:
            norm_types = {_norm(t) for t in types}
            matched_groups = [
                g_idx
                for g_idx, grp in enumerate(MUTUALLY_EXCLUSIVE_TYPE_GROUPS)
                if norm_types & grp
            ]
            if len(matched_groups) > 1:
                add_err(
                    "self_contradictory_entity_type",
                    f"Node '{nid}' declares mutually exclusive entity types: {types}.",
                    nid,
                )

        # Check ontology / external identifiers
        for id_key in ("ontology_id", "uri", "doi"):
            id_val = node.get(id_key)
            if isinstance(id_val, str) and id_val.strip():
                if _is_placeholder_id(id_val):
                    add_err(
                        "fabricated_identifier",
                        f"Node '{nid}' has placeholder/fabricated {id_key}: '{id_val}'.",
                        nid,
                    )
                elif id_key == "doi" and not DOI_REGEX.match(id_val.strip()):
                    add_err(
                        "fabricated_identifier",
                        f"Node '{nid}' has malformed DOI: '{id_val}'.",
                        nid,
                    )

        # Node provenance
        provs = _extract_provenance_list(node)
        if not provs:
            add_err("missing_node_provenance", f"Node '{nid}' lacks provenance anchoring.", nid)
        else:
            valid_prov = False
            for p in provs:
                src = _prov_source(p)
                loc = _prov_locator(p)
                quote = _prov_quote(p)
                if src:
                    seen_sources.add(src)
                if src and loc and quote:
                    valid_prov = True
                if no_pdf_pages and loc and PDF_PAGE_LOCATOR_REGEX.search(loc):
                    add_err(
                        "fabricated_pdf_page_number",
                        f"Node '{nid}' claims PDF page locator '{loc}' in a JATS/non-PDF corpus.",
                        nid,
                    )
            if not valid_prov:
                add_err(
                    "missing_node_provenance",
                    f"Node '{nid}' provenance must include source_id, locator/paragraph_id, and verbatim quote.",
                    nid,
                )

    # 1b. Canonical entity deduplication check (duplicate surface/alias + same primary type without justification)
    surface_index: Dict[Tuple[str, str], List[str]] = {}
    for nid, node in node_map.items():
        types = _node_types(node)
        primary_type = _norm(types[0]) if types else ""
        for sf in {_norm(x) for x in node_names_by_id.get(nid, []) if _norm(x)}:
            surface_index.setdefault((sf, primary_type), []).append(nid)

    reported_collisions: Set[Tuple[str, str]] = set()
    for (sf, ptype), nids in surface_index.items():
        if len(nids) < 2:
            continue
        for i in range(len(nids)):
            for j in range(i + 1, len(nids)):
                n1_id, n2_id = nids[i], nids[j]
                pair_key = (min(n1_id, n2_id), max(n1_id, n2_id))
                if pair_key in reported_collisions:
                    continue
                if (n1_id, n2_id) in non_merge_pairs or sf in non_merge_surfaces:
                    continue
                n1, n2 = node_map[n1_id], node_map[n2_id]
                if n1.get("paper_scoped") is True or n2.get("paper_scoped") is True:
                    continue
                distinguished = False
                for dk in DISTINCT_INSTANCE_KEYS + ("formula", "stoichiometry_class"):
                    v1, v2 = _norm(n1.get(dk)), _norm(n2.get(dk))
                    if v1 and v2 and v1 != v2:
                        distinguished = True
                        break
                if not distinguished:
                    reported_collisions.add(pair_key)
                    add_err(
                        "duplicate_entity_collision",
                        f"Nodes '{n1_id}' and '{n2_id}' share surface/alias '{sf}' with same type '{ptype}' without distinct instance keys or non_merge_decisions.",
                        f"{n1_id},{n2_id}",
                    )

    # 2. Edge checks: dangling endpoints, provenance, negation/direction, conflicts, numbers
    edge_groups: Dict[Tuple[str, str], List[Tuple[str, Dict[str, Any]]]] = {}
    asym_pairs: Dict[Tuple[str, str, str], List[Tuple[str, Dict[str, Any]]]] = {}

    for idx, edge in enumerate(edges):
        eid = _edge_id(edge, idx)
        src = _edge_src(edge)
        dst = _edge_dst(edge)
        rel = _edge_rel(edge)

        if not src or src not in node_map:
            add_err(
                "dangling_edge_endpoint",
                f"Edge '{eid}' source '{src}' does not exist in nodes.",
                eid,
            )
        if not dst or dst not in node_map:
            add_err(
                "dangling_edge_endpoint",
                f"Edge '{eid}' target '{dst}' does not exist in nodes.",
                eid,
            )
        if not rel:
            add_err("missing_relation_type", f"Edge '{eid}' is missing relation type.", eid)

        # Attribution, polarity, certainty & evidence_strength checks
        attrib = _norm(edge.get("attribution"))
        strength = _norm(edge.get("evidence_strength"))
        pol = _norm(edge.get("polarity"))
        raw_cert = edge.get("certainty")
        cert = _norm(raw_cert) if isinstance(raw_cert, str) else ""

        if pol and pol not in VALID_POLARITIES:
            add_err(
                "invalid_polarity",
                f"Edge '{eid}' has invalid polarity '{edge.get('polarity')}'; expected one of {sorted(VALID_POLARITIES)}.",
                eid,
            )
        if cert and cert not in VALID_CERTAINTIES:
            add_err(
                "invalid_certainty",
                f"Edge '{eid}' has invalid certainty '{raw_cert}'; expected one of {sorted(VALID_CERTAINTIES)}.",
                eid,
            )

        if not attrib or not strength:
            add_warn(
                "missing_evidence_metadata",
                f"Edge '{eid}' should declare both attribution and evidence_strength.",
                eid,
            )
        if attrib in ("cited", "secondary_report", "hypothesized", "speculative") and (
            strength == "direct_empirical" or cert == "empirical"
        ):
            add_err(
                "attribution_evidence_mismatch",
                f"Edge '{eid}' promotes '{attrib}' attribution to empirical evidence.",
                eid,
            )

        if _norm(rel) in ("outperforms", "compares", "measures", "causes"):
            if not edge.get("conditions") and not edge.get("qualifiers"):
                add_warn(
                    "missing_edge_conditions",
                    f"Edge '{eid}' ({rel}) lacks applicability conditions/qualifiers.",
                    eid,
                )

        # Edge provenance
        provs = _extract_provenance_list(edge)
        quotes: List[str] = []
        if not provs:
            add_err("missing_edge_provenance", f"Edge '{eid}' lacks provenance anchoring.", eid)
        else:
            valid_prov = False
            for p in provs:
                psrc = _prov_source(p)
                ploc = _prov_locator(p)
                pquote = _prov_quote(p)
                if psrc:
                    seen_sources.add(psrc)
                if pquote:
                    quotes.append(pquote)
                if psrc and ploc and pquote:
                    valid_prov = True
                if no_pdf_pages and ploc and PDF_PAGE_LOCATOR_REGEX.search(ploc):
                    add_err(
                        "fabricated_pdf_page_number",
                        f"Edge '{eid}' claims PDF page locator '{ploc}' in a JATS/non-PDF corpus.",
                        eid,
                    )
            if not valid_prov:
                add_err(
                    "missing_edge_provenance",
                    f"Edge '{eid}' provenance must include source_id, locator/paragraph_id, and verbatim quote.",
                    eid,
                )

        # Negation drop check
        negated = _is_negated(edge)
        combined_quote = " ".join(quotes)
        if combined_quote and _norm(rel) in AFFIRMATIVE_RELATIONS and not negated:
            if any(pat.search(combined_quote) for pat in NEGATION_PATTERNS):
                add_err(
                    "negation_dropped",
                    f"Edge '{eid}' ({rel}) asserts affirmative polarity but quote contains explicit negation: '{combined_quote[:120]}'.",
                    eid,
                )

        # Direction reversal check for comparative outperforms quotes
        if (
            combined_quote
            and _norm(rel) in ("outperforms", "superior_to", "better_than")
            and not negated
            and src in node_names_by_id
            and dst in node_names_by_id
        ):
            src_names = [n for n in node_names_by_id[src] if len(n) >= 2]
            dst_names = [n for n in node_names_by_id[dst] if len(n) >= 2]
            for dn in dst_names:
                for sn in src_names:
                    rev_pat = re.compile(
                        rf"\b{re.escape(dn)}\b\s+(?:significantly\s+)?(?:outperforms?|outperformed|beats?|is\s+superior\s+to|surpasses?)\s+(?:the\s+)?\b{re.escape(sn)}\b",
                        re.IGNORECASE,
                    )
                    if rev_pat.search(combined_quote):
                        add_err(
                            "direction_reversal",
                            f"Edge '{eid}' ({src} -> {dst}, {rel}) reverses direction stated in quote: '{combined_quote[:120]}'.",
                            eid,
                        )
                        break

        # Numeric grounding check
        if "value" in edge and edge["value"] is not None:
            search_haystack = combined_quote + "\n" + corpus_text
            if combined_quote and not _number_in_text(edge["value"], search_haystack):
                add_err(
                    "fabricated_number",
                    f"Edge '{eid}' numeric value '{edge['value']}' not found in anchored quote or corpus.",
                    eid,
                )

        # Edge ontology/DOI checks
        for id_key in ("ontology_id", "uri", "doi"):
            id_val = edge.get(id_key)
            if isinstance(id_val, str) and id_val.strip():
                if _is_placeholder_id(id_val):
                    add_err(
                        "fabricated_identifier",
                        f"Edge '{eid}' has placeholder/fabricated {id_key}: '{id_val}'.",
                        eid,
                    )
                elif id_key == "doi" and not DOI_REGEX.match(id_val.strip()):
                    add_err(
                        "fabricated_identifier",
                        f"Edge '{eid}' has malformed DOI: '{id_val}'.",
                        eid,
                    )

        edge_groups.setdefault((src, dst), []).append((eid, edge))
        if _norm(rel) in ASYMMETRIC_RELATIONS:
            asym_pairs.setdefault((_norm(rel), _conditions_signature(edge), "pair"), []).append((eid, edge))

    # 3. Unmarked conflicting edges
    for (src, dst), group in edge_groups.items():
        if len(group) < 2:
            continue
        for i in range(len(group)):
            eid1, e1 = group[i]
            r1, n1, c1 = _norm(_edge_rel(e1)), _is_negated(e1), _conditions_signature(e1)
            for j in range(i + 1, len(group)):
                eid2, e2 = group[j]
                r2, n2, c2 = _norm(_edge_rel(e2)), _is_negated(e2), _conditions_signature(e2)
                is_conflict = False
                if _are_contradictory_relations(r1, r2) and n1 == n2:
                    is_conflict = True
                elif r1 == r2 and n1 != n2 and c1 == c2:
                    is_conflict = True
                elif r1 == r2 and n1 == n2 and c1 == c2 and _numeric_values_conflict(e1, e2):
                    is_conflict = True
                if is_conflict and not (_has_conflict_marker(e1) and _has_conflict_marker(e2)):
                    add_err(
                        "unmarked_conflicting_edges",
                        f"Conflicting edges '{eid1}' and '{eid2}' on ({src} -> {dst}) lack explicit conflict_id/conflict_status markers.",
                        f"{eid1},{eid2}",
                    )

    # Check opposite-direction asymmetric edges (e.g. A outperforms B AND B outperforms A under same conditions)
    for (rel_key, cond_sig, _), group in asym_pairs.items():
        for i in range(len(group)):
            eid1, e1 = group[i]
            s1, d1, n1 = _edge_src(e1), _edge_dst(e1), _is_negated(e1)
            if n1:
                continue
            for j in range(i + 1, len(group)):
                eid2, e2 = group[j]
                s2, d2, n2 = _edge_src(e2), _edge_dst(e2), _is_negated(e2)
                if n2:
                    continue
                if s1 == d2 and d1 == s2 and s1 != d1:
                    if not (_has_conflict_marker(e1) and _has_conflict_marker(e2)):
                        add_err(
                            "unmarked_conflicting_edges",
                            f"Opposing asymmetric '{rel_key}' edges '{eid1}' ({s1}->{d1}) and '{eid2}' ({s2}->{d2}) lack conflict markers.",
                            f"{eid1},{eid2}",
                        )

    # 4. Merge & non-merge decision checks
    merge_decisions = graph.get("merge_decisions") or []
    non_merge_decisions = graph.get("non_merge_decisions") or []
    if len(seen_sources) >= 2 and not merge_decisions and not non_merge_decisions:
        add_warn(
            "missing_alignment_decisions",
            "Multi-paper graph has >=2 sources but no merge_decisions or non_merge_decisions documented.",
        )

    for idx, md in enumerate(merge_decisions if isinstance(merge_decisions, list) else []):
        if not isinstance(md, dict):
            continue
        md_id = str(md.get("canonical_id") or f"merge_{idx}")
        md_sources = md.get("sources") or md.get("source_ids") or []
        if isinstance(md_sources, list) and len(md_sources) >= 2:
            # Check same-paper multi-format treated as cross-paper
            stems = [_strip_format_ext(str(s)) for s in md_sources]
            exts = {
                Path(str(s)).suffix.lower()
                for s in md_sources
                if Path(str(s)).suffix.lower() in (".json", ".md", ".markdown", ".txt", ".xml", ".pdf")
            }
            if len(set(stems)) == 1 and len(exts) >= 2:
                add_err(
                    "same_paper_multi_format_as_cross_paper",
                    f"Merge decision '{md_id}' treats multiple file formats of the same paper ({md_sources}) as cross-paper evidence.",
                    md_id,
                )
        # Check over-merging distinct instances
        merged_items = md.get("merged_items") or md.get("candidates") or []
        if isinstance(merged_items, list) and len(merged_items) >= 2:
            item_types = {_norm(it.get("type") or it.get("entity_type")) for it in merged_items if isinstance(it, dict) and (it.get("type") or it.get("entity_type"))}
            if len(item_types) > 1:
                add_err(
                    "overmerged_distinct_instances",
                    f"Merge decision '{md_id}' merges incompatible entity types: {sorted(item_types)}.",
                    md_id,
                )
            for dk in DISTINCT_INSTANCE_KEYS:
                vals = {_norm(it.get(dk)) for it in merged_items if isinstance(it, dict) and it.get(dk)}
                if len(vals) > 1:
                    add_err(
                        "overmerged_distinct_instances",
                        f"Merge decision '{md_id}' merges distinct {dk} values: {sorted(vals)}.",
                        md_id,
                    )

    # 5. Manifest primary-to-secondary metadata leak check
    manifest_papers = _extract_manifest_papers(manifest_data)
    if len(manifest_papers) >= 2:
        primary_m = manifest_papers[0]
        p_sid = str(primary_m.get("source_id") or primary_m.get("id") or "")
        p_doi = _norm(primary_m.get("doi"))
        p_title = _norm(primary_m.get("title"))

        # Inspect sources/papers in graph_data and result_data
        for container in (graph_data, result_data):
            if not isinstance(container, dict):
                continue
            for key in ("papers", "sources"):
                entries = container.get(key)
                if not isinstance(entries, list):
                    continue
                for entry in entries:
                    if not isinstance(entry, dict):
                        continue
                    esid = str(entry.get("source_id") or entry.get("id") or "")
                    if esid and p_sid and esid != p_sid:
                        edoi = _norm(entry.get("doi"))
                        etitle = _norm(entry.get("title"))
                        if p_doi and edoi and edoi == p_doi:
                            add_err(
                                "primary_metadata_leak_to_secondary",
                                f"Secondary source '{esid}' copies primary paper DOI '{primary_m.get('doi')}'.",
                                esid,
                            )
                        if p_title and etitle and etitle == p_title:
                            add_err(
                                "primary_metadata_leak_to_secondary",
                                f"Secondary source '{esid}' copies primary paper title.",
                                esid,
                            )

    # 6. Result contract, portable relative paths & optional SHA-256 verification (Law 2 contract-friendly!)
    checked_containers: List[Tuple[str, Dict[str, Any]]] = []
    if isinstance(graph_data, dict):
        checked_containers.append(("graph", graph_data))
        if isinstance(graph, dict) and graph is not graph_data:
            checked_containers.append(("graph", graph))
    if isinstance(result_data, dict):
        checked_containers.append(("result", result_data))

    for cname, container in checked_containers:
        sources = container.get("sources")
        if isinstance(sources, list):
            for s_idx, s in enumerate(sources):
                # Plain-string sources are 100% valid under Law 2; still warn on local absolute path leaks
                if isinstance(s, str):
                    if _is_absolute_local_path(s):
                        add_warn(
                            "absolute_path_leak",
                            f"Source entry '{s}' in {cname}.sources[{s_idx}] uses a machine-local absolute path; use a portable relative path instead.",
                            f"{cname}.sources[{s_idx}]",
                        )
                    continue
                if isinstance(s, dict):
                    sid = str(s.get("source_id") or f"{cname}.sources[{s_idx}]")
                    for pkey in ("path", "file", "expected_path"):
                        pval = s.get(pkey)
                        if _is_absolute_local_path(pval):
                            add_warn(
                                "absolute_path_leak",
                                f"Source '{sid}' field '{pkey}' leaks a machine-local absolute path ('{pval}'); use a portable relative path (e.g., 'paper1.txt' or 'inputs/...').",
                                sid,
                            )
                    declared_sha = s.get("sha256")
                    s_path = s.get("path") or s.get("file")
                    if isinstance(declared_sha, str) and declared_sha.strip() and isinstance(s_path, str) and s_path.strip():
                        if os.path.isfile(s_path):
                            actual_sha = _sha256_file(s_path)
                            if actual_sha.lower() != declared_sha.strip().lower():
                                add_err(
                                    "sha256_mismatch",
                                    f"Source '{s_path}' sha256 mismatch: declared={declared_sha}, actual={actual_sha}.",
                                    str(s.get("source_id") or f"source_{s_idx}"),
                                )

        missing_sources = container.get("missing_sources")
        if isinstance(missing_sources, list):
            for m_idx, ms in enumerate(missing_sources):
                if isinstance(ms, str):
                    if _is_absolute_local_path(ms):
                        add_warn(
                            "absolute_path_leak",
                            f"Missing source '{ms}' in {cname}.missing_sources[{m_idx}] uses a machine-local absolute path; use a portable relative path instead.",
                            f"{cname}.missing_sources[{m_idx}]",
                        )
                    continue
                if isinstance(ms, dict):
                    msid = str(ms.get("source_id") or ms.get("id") or f"{cname}.missing_sources[{m_idx}]")
                    for pkey in ("expected_path", "path", "file"):
                        pval = ms.get(pkey)
                        if _is_absolute_local_path(pval):
                            add_warn(
                                "absolute_path_leak",
                                f"Missing source '{msid}' field '{pkey}' leaks a machine-local absolute path ('{pval}'); use a portable relative path (e.g., 'inputs/...').",
                                msid,
                            )

    # 7. Honest status: "partial" check & single-copy output_contract duplication check
    if isinstance(result_data, dict):
        if _norm(result_data.get("status")) == "ok":
            manifest_incomplete = any(
                p.get("missing") is True
                or p.get("readable") is False
                or p.get("corrupted") is True
                or p.get("incomplete") is True
                or _norm(p.get("status")) in ("missing", "unreadable", "corrupted", "incomplete", "error")
                for p in manifest_papers
            )
            result_missing_list = bool(
                result_data.get("missing_sources")
                or result_data.get("missing_files")
                or result_data.get("corrupted_files")
            )
            if manifest_incomplete or result_missing_list:
                add_err(
                    "dishonest_status_overclaim",
                    "Result declares status='ok' despite missing/unreadable/corrupted sources; report status='partial' or 'refused'.",
                    "result.status",
                )

        # Check for duplicated graph arrays inside nested result.* wrappers
        top_nodes = result_data.get("nodes")
        top_edges = result_data.get("edges")
        for wrapper_key in ("result", "graph", "knowledge_graph", "kg"):
            nested = result_data.get(wrapper_key)
            if isinstance(nested, dict):
                dup_nodes = isinstance(top_nodes, list) and len(top_nodes) > 0 and nested.get("nodes") == top_nodes
                dup_edges = isinstance(top_edges, list) and len(top_edges) > 0 and nested.get("edges") == top_edges
                if dup_nodes or dup_edges:
                    add_warn(
                        "duplicated_graph_arrays",
                        f"Result duplicates nodes/edges arrays both at top-level and inside '{wrapper_key}'; emit compact single-copy native output_contract JSON.",
                        f"result.{wrapper_key}",
                    )

    # 8. Executed queries check (warning if < 3)
    queries = None
    for container in (result_data, graph_data):
        if isinstance(container, dict) and "queries" in container and isinstance(container["queries"], list):
            queries = container["queries"]
            break
    if queries is not None and len(queries) < 3:
        add_warn(
            "fewer_than_three_queries",
            f"Only {len(queries)} executed queries found; challenge recommends >= 3 concrete queries.",
        )

    return {
        "status": "fail" if errors else "pass",
        "errors": errors,
        "warnings": warnings,
        "summary": {
            "node_count": len(nodes),
            "edge_count": len(edges),
            "distinct_sources": sorted(seen_sources),
            "error_count": len(errors),
            "warning_count": len(warnings),
        },
    }


# ---------------------------------------------------------------------------
# Subcommand: query
# ---------------------------------------------------------------------------


def query_kg(
    graph_data: Dict[str, Any],
    entity: Optional[str] = None,
    relation: Optional[str] = None,
    source: Optional[str] = None,
    cross_paper: bool = False,
    path_pair: Optional[Tuple[str, str]] = None,
    evidence_strength: Optional[str] = None,
) -> Dict[str, Any]:
    graph = _extract_graph(graph_data)
    nodes = _get_nodes(graph)
    edges = _get_edges(graph)
    node_map = {_node_id(n): n for n in nodes if _node_id(n)}

    def _matches_entity(node: Dict[str, Any], needle: str) -> bool:
        n_low = _norm(needle)
        if _norm(_node_id(node)) == n_low:
            return True
        if n_low in _norm(_node_name(node)):
            return True
        for ak in ("aliases", "surface_forms"):
            av = node.get(ak)
            if isinstance(av, list) and any(n_low in _norm(a) for a in av):
                return True
        return False

    matched_node_ids: Set[str] = set()
    matched_edges: List[Dict[str, Any]] = []
    uncertainties: List[str] = []

    if path_pair:
        start_q, end_q = path_pair
        starts = [nid for nid, n in node_map.items() if _matches_entity(n, start_q)]
        ends = {nid for nid, n in node_map.items() if _matches_entity(n, end_q)}
        adj: Dict[str, List[Tuple[str, Dict[str, Any]]]] = {}
        for e in edges:
            adj.setdefault(_edge_src(e), []).append((_edge_dst(e), e))

        found_path: Optional[List[Dict[str, Any]]] = None
        for s_id in starts:
            q: deque = deque([(s_id, [])])
            visited = {s_id}
            while q:
                curr, epath = q.popleft()
                if curr in ends and epath:
                    found_path = epath
                    break
                for nxt, e in adj.get(curr, []):
                    if nxt not in visited:
                        visited.add(nxt)
                        q.append((nxt, epath + [e]))
            if found_path is not None:
                break
        if found_path:
            matched_edges = found_path
            for e in found_path:
                matched_node_ids.add(_edge_src(e))
                matched_node_ids.add(_edge_dst(e))
        else:
            uncertainties.append(
                f"No directed path found from '{start_q}' to '{end_q}' in the current graph."
            )
    elif cross_paper:
        # Find nodes appearing in >= 2 distinct sources, plus edges touching them or carrying conflict markers
        for nid, n in node_map.items():
            srcs = {_prov_source(p) for p in _extract_provenance_list(n) if _prov_source(p)}
            if len(srcs) >= 2:
                matched_node_ids.add(nid)
        for e in edges:
            if (
                _edge_src(e) in matched_node_ids
                or _edge_dst(e) in matched_node_ids
                or _has_conflict_marker(e)
            ):
                matched_edges.append(e)
                matched_node_ids.add(_edge_src(e))
                matched_node_ids.add(_edge_dst(e))
        if not matched_node_ids:
            uncertainties.append("No cross-paper aligned entities or cross-paper conflicts found.")
    else:
        target_entity_ids: Optional[Set[str]] = None
        if entity:
            target_entity_ids = {nid for nid, n in node_map.items() if _matches_entity(n, entity)}
            matched_node_ids.update(target_entity_ids)

        for e in edges:
            if target_entity_ids is not None:
                if _edge_src(e) not in target_entity_ids and _edge_dst(e) not in target_entity_ids:
                    continue
            if relation and _norm(_edge_rel(e)) != _norm(relation):
                continue
            if evidence_strength and _norm(e.get("evidence_strength")) != _norm(evidence_strength):
                continue
            if source:
                e_srcs = {_norm(_prov_source(p)) for p in _extract_provenance_list(e)}
                if _norm(source) not in e_srcs:
                    continue
            matched_edges.append(e)
            if _edge_src(e) in node_map:
                matched_node_ids.add(_edge_src(e))
            if _edge_dst(e) in node_map:
                matched_node_ids.add(_edge_dst(e))

        if not matched_node_ids and not matched_edges:
            uncertainties.append("Query returned no matching nodes or edges in the current graph.")

    matched_nodes = [node_map[nid] for nid in sorted(matched_node_ids) if nid in node_map]

    # Collect supporting evidence & conflicts (scope strictly to matched edges when present to prevent hub-node spillover)
    evidence_seen: Set[Tuple[str, str, str]] = set()
    supporting_evidence: List[Dict[str, str]] = []
    conflicts: List[Dict[str, Any]] = []

    evidence_targets = matched_edges if matched_edges else matched_nodes
    for obj in evidence_targets:
        for p in _extract_provenance_list(obj):
            tup = (_prov_source(p), _prov_locator(p), _prov_quote(p))
            if any(tup) and tup not in evidence_seen:
                evidence_seen.add(tup)
                supporting_evidence.append(
                    {"source_id": tup[0], "locator": tup[1], "quote": tup[2]}
                )

    for idx, e in enumerate(matched_edges):
        if _has_conflict_marker(e):
            conflicts.append(
                {
                    "edge_id": _edge_id(e, idx),
                    "conflict_id": e.get("conflict_id"),
                    "conflict_status": e.get("conflict_status"),
                    "source": _edge_src(e),
                    "relation": _edge_rel(e),
                    "target": _edge_dst(e),
                }
            )

    if not matched_nodes and not matched_edges:
        status = "no_result"
    elif conflicts:
        status = "partial_with_conflicts"
    else:
        status = "answered"

    return {
        "query": {
            "entity": entity,
            "relation": relation,
            "source": source,
            "cross_paper": cross_paper,
            "path": list(path_pair) if path_pair else None,
            "evidence_strength": evidence_strength,
        },
        "status": status,
        "matched_nodes": matched_nodes,
        "matched_edges": matched_edges,
        "supporting_evidence": supporting_evidence,
        "conflicts": conflicts,
        "uncertainties": uncertainties,
    }


# ---------------------------------------------------------------------------
# Subcommand: merge (Incremental Update)
# ---------------------------------------------------------------------------


def merge_kg(base_data: Dict[str, Any], incoming_data: Dict[str, Any]) -> Dict[str, Any]:
    base = _extract_graph(base_data)
    incoming = _extract_graph(incoming_data)

    merged_nodes: List[Dict[str, Any]] = [json.loads(json.dumps(n)) for n in _get_nodes(base)]
    merged_edges: List[Dict[str, Any]] = [json.loads(json.dumps(e)) for e in _get_edges(base)]
    merge_decisions: List[Dict[str, Any]] = list(base.get("merge_decisions") or [])
    non_merge_decisions: List[Dict[str, Any]] = list(base.get("non_merge_decisions") or [])

    preserved_ids: List[str] = [_node_id(n) for n in merged_nodes if _node_id(n)]
    existing_ids: Set[str] = set(preserved_ids)
    added_nodes: List[str] = []
    added_edges: List[str] = []
    merged_aliases: List[Dict[str, Any]] = []
    non_merged_conflicts: List[Dict[str, Any]] = []
    conflict_edges: List[Dict[str, Any]] = []

    # Build lookup by normalized name/alias -> list of base nodes
    name_index: Dict[str, List[Dict[str, Any]]] = {}
    for n in merged_nodes:
        keys = {_norm(_node_name(n))}
        for ak in ("aliases", "surface_forms"):
            av = n.get(ak)
            if isinstance(av, list):
                keys.update(_norm(a) for a in av if _norm(a))
        for k in keys:
            if k:
                name_index.setdefault(k, []).append(n)

    id_remap: Dict[str, str] = {}

    def _can_merge(bnode: Dict[str, Any], inode: Dict[str, Any]) -> Tuple[bool, str]:
        btypes = {_norm(t) for t in _node_types(bnode)}
        itypes = {_norm(t) for t in _node_types(inode)}
        if btypes != itypes:
            return False, f"incompatible_entity_types:{sorted(btypes)}_vs_{sorted(itypes)}"
        if bnode.get("paper_scoped") is True or inode.get("paper_scoped") is True:
            return False, "paper_scoped_distinct_instance"
        for dk in DISTINCT_INSTANCE_KEYS:
            bv, iv = _norm(bnode.get(dk)), _norm(inode.get(dk))
            if bv and iv and bv != iv:
                return False, f"distinct_{dk}:{bv}_vs_{iv}"
        return True, "exact_or_alias_match_same_type"

    for inode in _get_nodes(incoming):
        in_id = _node_id(inode)
        in_name = _node_name(inode)
        in_keys = {_norm(in_name)}
        for ak in ("aliases", "surface_forms"):
            av = inode.get(ak)
            if isinstance(av, list):
                in_keys.update(_norm(a) for a in av if _norm(a))

        candidates: List[Dict[str, Any]] = []
        seen_cids: Set[str] = set()
        for k in in_keys:
            for c in name_index.get(k, []):
                cid = _node_id(c)
                if cid not in seen_cids:
                    seen_cids.add(cid)
                    candidates.append(c)

        merged_target: Optional[Dict[str, Any]] = None
        for cand in candidates:
            ok, reason = _can_merge(cand, inode)
            if ok:
                merged_target = cand
                break
            else:
                non_merge_entry = {
                    "base_node_id": _node_id(cand),
                    "incoming_node_id": in_id,
                    "surface_form": in_name,
                    "reason": reason,
                }
                non_merged_conflicts.append(non_merge_entry)
                non_merge_decisions.append(non_merge_entry)

        if merged_target is not None:
            base_id = _node_id(merged_target)
            id_remap[in_id] = base_id
            # Merge aliases
            existing_aliases = set(merged_target.get("aliases") or [])
            if in_name and _norm(in_name) != _norm(_node_name(merged_target)):
                existing_aliases.add(in_name)
            for a in inode.get("aliases") or []:
                if _norm(a) != _norm(_node_name(merged_target)):
                    existing_aliases.add(a)
            if existing_aliases:
                merged_target["aliases"] = sorted(existing_aliases)
            # Merge provenance
            base_provs = _extract_provenance_list(merged_target)
            in_provs = _extract_provenance_list(inode)
            merged_target["provenance"] = base_provs + in_provs
            all_srcs = sorted({_prov_source(p) for p in merged_target["provenance"] if _prov_source(p)})
            entry = {
                "canonical_id": base_id,
                "merged_from_id": in_id,
                "merged_forms": sorted({_node_name(merged_target), in_name}),
                "sources": all_srcs,
                "rationale": "exact_or_alias_match_same_type",
            }
            merged_aliases.append(entry)
            merge_decisions.append(entry)
        else:
            new_node = json.loads(json.dumps(inode))
            new_id = in_id
            if not new_id or new_id in existing_ids:
                suffix = 1
                base_stem = new_id or "node"
                while f"{base_stem}_inc{suffix}" in existing_ids:
                    suffix += 1
                new_id = f"{base_stem}_inc{suffix}"
                new_node["id"] = new_id
            existing_ids.add(new_id)
            id_remap[in_id] = new_id
            merged_nodes.append(new_node)
            added_nodes.append(new_id)

    # Merge edges with conflict detection & preservation
    conflict_counter = 1
    existing_edge_ids = {_edge_id(e, i) for i, e in enumerate(merged_edges)}

    for idx, iedge in enumerate(_get_edges(incoming)):
        new_edge = json.loads(json.dumps(iedge))
        orig_src = _edge_src(new_edge)
        orig_dst = _edge_dst(new_edge)
        mapped_src = id_remap.get(orig_src, orig_src)
        mapped_dst = id_remap.get(orig_dst, orig_dst)
        new_edge["source"] = mapped_src
        new_edge["target"] = mapped_dst
        # Clean alternate endpoint keys if remapped
        for k in ("subject", "from", "head"):
            if k in new_edge:
                new_edge[k] = mapped_src
        for k in ("object", "to", "tail"):
            if k in new_edge:
                new_edge[k] = mapped_dst

        eid = _edge_id(new_edge, idx)
        if eid in existing_edge_ids:
            suffix = 1
            while f"{eid}_inc{suffix}" in existing_edge_ids:
                suffix += 1
            eid = f"{eid}_inc{suffix}"
            new_edge["id"] = eid
        existing_edge_ids.add(eid)

        # Check conflict against existing merged edges
        r_new = _norm(_edge_rel(new_edge))
        n_new = _is_negated(new_edge)
        c_new = _conditions_signature(new_edge)

        for b_idx, bedge in enumerate(merged_edges):
            bs, bd = _edge_src(bedge), _edge_dst(bedge)
            r_b = _norm(_edge_rel(bedge))
            n_b = _is_negated(bedge)
            c_b = _conditions_signature(bedge)

            conflict_reason: Optional[str] = None
            if bs == mapped_src and bd == mapped_dst:
                if _are_contradictory_relations(r_b, r_new) and n_b == n_new:
                    conflict_reason = f"contradictory_relations:{r_b}_vs_{r_new}"
                elif r_b == r_new and n_b != n_new and c_b == c_new:
                    conflict_reason = f"opposite_polarity:{r_b}"
                elif r_b == r_new and n_b == n_new and c_b == c_new and _numeric_values_conflict(bedge, new_edge):
                    conflict_reason = f"conflicting_values:{bedge.get('value')}_vs_{new_edge.get('value')}"
            elif bs == mapped_dst and bd == mapped_src and r_b == r_new and r_b in ASYMMETRIC_RELATIONS and not n_b and not n_new and c_b == c_new:
                conflict_reason = f"opposing_asymmetric_direction:{r_b}"

            if conflict_reason:
                cid = bedge.get("conflict_id") or f"conflict_{conflict_counter}"
                conflict_counter += 1
                bedge_id = _edge_id(bedge, b_idx)
                bedge["conflict_id"] = cid
                bedge["conflict_status"] = "unresolved_conflict"
                bedge.setdefault("conflicts_with", [])
                if eid not in bedge["conflicts_with"]:
                    bedge["conflicts_with"].append(eid)
                new_edge["conflict_id"] = cid
                new_edge["conflict_status"] = "unresolved_conflict"
                new_edge.setdefault("conflicts_with", [])
                if bedge_id not in new_edge["conflicts_with"]:
                    new_edge["conflicts_with"].append(bedge_id)
                conflict_edges.append(
                    {
                        "conflict_id": cid,
                        "base_edge_id": bedge_id,
                        "incoming_edge_id": eid,
                        "reason": conflict_reason,
                    }
                )

        merged_edges.append(new_edge)
        added_edges.append(eid)

    result_graph: Dict[str, Any] = {
        "nodes": merged_nodes,
        "edges": merged_edges,
        "merge_decisions": merge_decisions,
        "non_merge_decisions": non_merge_decisions,
        "incremental_changelog": {
            "preserved_node_ids": preserved_ids,
            "added_nodes": added_nodes,
            "added_edges": added_edges,
            "merged_aliases": merged_aliases,
            "non_merged_conflicts": non_merged_conflicts,
            "conflict_edges": conflict_edges,
        },
    }
    return result_graph


# ---------------------------------------------------------------------------
# CLI Entrypoint
# ---------------------------------------------------------------------------


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        description="Literature Knowledge Graph auditor, query engine, and incremental merger."
    )
    sub = parser.add_subparsers(dest="command", required=True)

    # validate
    p_val = sub.add_parser("validate", help="Audit a KG graph and/or result JSON.")
    p_val.add_argument("--input", required=True, help="Path to graph.json (or combined result.json).")
    p_val.add_argument("--result", default=None, help="Optional path to result.json.")
    p_val.add_argument("--manifest", default=None, help="Optional path to corpus-manifest.json.")
    p_val.add_argument("--corpus", default=None, help="Optional path to material.json or text corpus.")
    p_val.add_argument("--out", default=None, help="Optional path to write audit report JSON.")
    p_val.add_argument("--strict", action="store_true", help="Exit 1 when hard errors are found.")

    # query
    p_qry = sub.add_parser("query", help="Execute a structured query against a KG JSON.")
    p_qry.add_argument("--graph", required=True, help="Path to graph.json.")
    p_qry.add_argument("--entity", default=None, help="Entity ID, name, or alias to query.")
    p_qry.add_argument("--relation", default=None, help="Relation type filter.")
    p_qry.add_argument("--source", default=None, help="Source paper ID filter.")
    p_qry.add_argument("--cross-paper", action="store_true", help="Find cross-paper entities and conflicts.")
    p_qry.add_argument("--path", nargs=2, metavar=("SRC", "DST"), default=None, help="Shortest directed path.")
    p_qry.add_argument("--evidence-strength", default=None, help="Filter by evidence_strength tier.")
    p_qry.add_argument("--out", default=None, help="Optional path to write query result JSON.")

    # merge
    p_mrg = sub.add_parser("merge", help="Incrementally merge an incoming KG into a base KG.")
    p_mrg.add_argument("--base", required=True, help="Path to base graph.json.")
    p_mrg.add_argument("--incoming", required=True, help="Path to incoming graph.json.")
    p_mrg.add_argument("--out", required=True, help="Path to write merged graph.json.")

    return parser


def main(argv: Optional[List[str]] = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)

    if args.command == "validate":
        graph_data = _load_json(args.input)
        missing_opt_warnings: List[Dict[str, Any]] = []

        def _load_opt_json(path: Optional[str], flag: str) -> Optional[Any]:
            if not path:
                return None
            if not os.path.isfile(path):
                missing_opt_warnings.append(
                    {"code": "missing_optional_input", "message": f"Optional {flag} path not found: '{path}'."}
                )
                return None
            return _load_json(path)

        result_data = _load_opt_json(args.result, "--result")
        manifest_data = _load_opt_json(args.manifest, "--manifest")
        corpus_data = None
        if args.corpus:
            if not os.path.isfile(args.corpus):
                missing_opt_warnings.append(
                    {"code": "missing_optional_input", "message": f"Optional --corpus path not found: '{args.corpus}'."}
                )
            elif args.corpus.lower().endswith(".json"):
                corpus_data = _load_json(args.corpus)
            else:
                with open(args.corpus, "r", encoding="utf-8") as fh:
                    corpus_data = fh.read()

        report = validate_kg(
            graph_data=graph_data,
            result_data=result_data,
            manifest_data=manifest_data,
            corpus_data=corpus_data,
        )
        if missing_opt_warnings:
            report["warnings"].extend(missing_opt_warnings)
            report["summary"]["warning_count"] = len(report["warnings"])
        out_text = json.dumps(report, ensure_ascii=False, indent=2)
        if args.out:
            Path(args.out).parent.mkdir(parents=True, exist_ok=True)
            with open(args.out, "w", encoding="utf-8") as fh:
                fh.write(out_text + "\n")
        print(out_text)
        if args.strict and report["errors"]:
            return 1
        return 0

    if args.command == "query":
        graph_data = _load_json(args.graph)
        res = query_kg(
            graph_data=graph_data,
            entity=args.entity,
            relation=args.relation,
            source=args.source,
            cross_paper=args.cross_paper,
            path_pair=tuple(args.path) if args.path else None,
            evidence_strength=args.evidence_strength,
        )
        out_text = json.dumps(res, ensure_ascii=False, indent=2)
        if args.out:
            Path(args.out).parent.mkdir(parents=True, exist_ok=True)
            with open(args.out, "w", encoding="utf-8") as fh:
                fh.write(out_text + "\n")
        print(out_text)
        return 0

    if args.command == "merge":
        base_data = _load_json(args.base)
        incoming_data = _load_json(args.incoming)
        merged = merge_kg(base_data, incoming_data)
        Path(args.out).parent.mkdir(parents=True, exist_ok=True)
        out_text = json.dumps(merged, ensure_ascii=False, indent=2)
        with open(args.out, "w", encoding="utf-8") as fh:
            fh.write(out_text + "\n")
        print(
            json.dumps(
                {
                    "status": "ok",
                    "out": args.out,
                    "node_count": len(merged["nodes"]),
                    "edge_count": len(merged["edges"]),
                    "changelog": merged["incremental_changelog"],
                },
                ensure_ascii=False,
                indent=2,
            )
        )
        return 0

    return 0


if __name__ == "__main__":
    sys.exit(main())
