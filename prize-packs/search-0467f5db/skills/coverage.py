"""Audit retrieval against a frozen and independently sourced reference set."""
import argparse
import hashlib
import json
from pathlib import Path
import re
import sys
import unicodedata
from urllib.parse import parse_qs, unquote, urlsplit


def doi(raw):
    text = str(raw or "").strip()
    if not text:
        return ""
    if "#" in text:
        text = text.split("#", 1)[0].strip()
    if re.match(r"^https?://", text, flags=re.I):
        parsed = urlsplit(text)
        qs = parse_qs(parsed.query)
        if "doi" in qs and qs["doi"]:
            text = qs["doi"][0].strip()
        else:
            text = parsed.path.lstrip("/")
    elif "?" in text:
        text = text.split("?", 1)[0].strip()
    for _ in range(2):
        decoded = unquote(text)
        if decoded == text:
            break
        text = decoded
    cleaned = re.sub(r"^(?:https?://(?:dx\.)?doi\.org/|doi:\s*)", "", text, flags=re.I).strip()
    if not re.match(r"^10\.\d{4,9}/", cleaned):
        match = re.search(r"(10\.\d{4,9}/\S+)", cleaned)
        if match:
            cleaned = match.group(1)
    return cleaned.rstrip(".,;)").casefold()


def normalized(raw):
    value = unicodedata.normalize("NFKC", str(raw or "")).casefold()
    return " ".join(re.findall(r"[^\W_]+", value))


def signature(record):
    return tuple(normalized(record.get(key)) for key in ("title", "author", "year"))


def reviewed_identifier(entry, context):
    value = doi(entry.get("doi"))
    evidence = entry.get("evidence")
    if not re.fullmatch(r"10\.\d{4,9}/\S+", value) or not isinstance(evidence, str) or not evidence.strip():
        raise ValueError(f"{context} requires a DOI and source evidence")
    return value


def review_index(references, reviews):
    primary = {ref["id"]: doi(ref.get("doi")) for ref in references}
    if not isinstance(reviews, dict) or reviews.keys() - primary.keys():
        raise ValueError("Identity reviews must be keyed by frozen reference ID")
    aliases, exclusions = [], {}
    for ref_id, review in reviews.items():
        if not isinstance(review, dict) or review.get("scope") not in ("document", "work"):
            raise ValueError(f"Identity review for {ref_id} requires document or work scope")
        verified = reviewed_identifier(review, f"Identity review for {ref_id}")
        if primary[ref_id] and primary[ref_id] != verified:
            raise ValueError(f"Identity review for {ref_id} conflicts with reference DOI")
        primary[ref_id] = verified
        relations = review.get("related_versions", [])
        if not isinstance(relations, list) or any(not isinstance(entry, dict) for entry in relations):
            raise ValueError(f"Related versions for {ref_id} must be a list of DOI and evidence entries")
        seen = {verified}
        for relation in relations:
            related = reviewed_identifier(relation, f"Related version for {ref_id}")
            if related in seen:
                raise ValueError(f"Duplicate DOI in identity review for {ref_id}")
            seen.add(related)
            if review["scope"] == "work":
                aliases.append((related, (ref_id, "reviewed_version")))
            else:
                exclusions.setdefault(related, []).append(ref_id)

    accepted = [(value, (ref_id, "doi")) for ref_id, value in primary.items() if value] + aliases
    by_doi = dict(accepted)
    if len(accepted) != len(by_doi):
        raise ValueError("Deduplicate reference DOIs and resolve shared work-version DOIs before auditing")
    return primary, by_doi, exclusions


def audit(case):
    references, queries = case["reference"], case["queries"]
    ref_ids = [r["id"] for r in references]
    if len(ref_ids) != len(set(ref_ids)) or not ref_ids:
        raise ValueError("Reference IDs must be unique and nonempty")
    reviews = case.get("identity_reviews", {})
    primary_dois, accepted_dois, excluded_dois = review_index(references, reviews)
    keys = [q["id"] for q in queries]
    if len(keys) != len(set(keys)) or any(q["phase"] not in ("baseline", "supplement") for q in queries):
        raise ValueError("Duplicate query ID or invalid phase")
    records, timeline, query_log = [], [], []
    hits = {"baseline": set(), "supplement": set()}
    pending = {"baseline": set(), "supplement": set()}
    signatures = {}
    signature_dois = {}
    for ref in references:
        key = signature(ref)
        if all(key):
            signatures.setdefault(key, []).append(ref)
            primary = primary_dois[ref["id"]]
            if primary:
                signature_dois.setdefault(key, set()).add(primary)
    duplicates = []
    for key, group in signatures.items():
        if len(group) < 2:
            continue
        unknown = [ref["id"] for ref in group if not primary_dois[ref["id"]]]
        identified = [ref["id"] for ref in group if primary_dois[ref["id"]]]
        if unknown:
            duplicates.append({"signature": key, "ids": [ref["id"] for ref in group],
                               "missing_doi_ids": unknown, "distinct_known_doi_alternatives": identified})

    observed_queries = {q["id"] for q in queries if q.get("records") or
                        (q.get("records") == [] and q["status"] == "complete")}
    observed = {q["phase"] for q in queries if q["id"] in observed_queries}
    for query in queries:
        for row in query.get("records") or []:
            key, row_doi = signature(row), doi(row.get("doi"))
            if key in signatures and row_doi:
                signature_dois.setdefault(key, set()).add(row_doi)

    initial = set()
    for phase in ("baseline", "supplement"):
        for query in [q for q in queries if q["phase"] == phase]:
            before = set(initial)
            query_pending = set()
            for index, row in enumerate(query.get("records") or [], 1):
                row_doi = doi(row.get("doi"))
                key = signature(row)
                related_exclusions = excluded_dois.get(row_doi, [])
                compatible = signatures.get(key, [])
                conflicts = [ref["id"] for ref in compatible if row_doi and primary_dois[ref["id"]]
                             and row_doi != primary_dois[ref["id"]]]
                exact = accepted_dois.get(row_doi)
                if exact:
                    matches = [exact]
                    if exact[1] == "reviewed_version":
                        conflicts = [ref_id for ref_id in conflicts if ref_id != exact[0]]
                else:
                    matches = [(ref["id"], "title_author_year") for ref in compatible
                               if ref["id"] not in related_exclusions
                               and (not row_doi or not primary_dois[ref["id"]])]
                result = {"query": query["id"], "rank": index, "record": row,
                          "matches": [{"id": key, "method": method} for key, method in matches]}
                result.update(phase=phase, conflicting_reference_ids=conflicts, relevance="pending_screening")
                candidate_dois = signature_dois.get(key, set())
                reason = None
                if matches and not exact:
                    if len(candidate_dois) > 1:
                        reason = "ambiguous_doi_across_windows"
                    elif len(matches) > 1:
                        reason = "ambiguous_identity"
                    elif matches[0][0] in reviews:
                        reason = "reviewed_version_requires_doi"
                if related_exclusions:
                    result["excluded_version_reference_ids"] = related_exclusions
                if reason:
                    result.update(identity_status="pending_identity", uncertainty=reason)
                    if candidate_dois:
                        result["candidate_dois"] = sorted(candidate_dois)
                    query_pending.update(ref_id for ref_id, _ in matches)
                elif matches:
                    result["identity_status"] = "matched"
                    ref, _ = matches[0]
                    initial.add(ref)
                    hits[phase].add(ref)
                elif related_exclusions:
                    result["identity_status"] = "excluded_version"
                elif conflicts:
                    result["identity_status"] = "conflicting_doi"
                elif row_doi or all(key):
                    result["identity_status"] = "outside_reference"
                else:
                    result["identity_status"] = "pending_identity"
                records.append(result)
            query_log.append({k: v for k, v in query.items() if k != "records"})
            query_observed = query["id"] in observed_queries
            pending[phase].update(query_pending)
            timeline.append({"query": query["id"],
                             "seen_records": len(query["records"]) if query_observed else None,
                             "incremental_reference_hits": sorted(initial - before) if
                             "baseline" in observed and query_observed else None})
            if query_pending:
                timeline[-1]["pending_identity_reference_ids"] = sorted(query_pending)
    total = len(ref_ids)
    def metrics(ids, undecided, measured):
        if not measured:
            return {"hits": None, "denominator": None if duplicates else total,
                    "coverage": None, "omission_rate": None, "missed": None}
        if duplicates:
            return {"hits": len(ids), "denominator": None, "coverage": None, "omission_rate": None, "missed": None}
        if undecided:
            return {"hits": len(ids), "denominator": total, "coverage": None, "omission_rate": None,
                    "missed": [key for key in ref_ids if key not in ids and key not in undecided],
                    "identity_pending": [key for key in ref_ids if key in undecided]}
        missed = [key for key in ref_ids if key not in ids]
        return {"hits": len(ids), "denominator": total, "coverage": len(ids) / total,
                "omission_rate": len(missed) / total, "missed": missed}
    combined = hits["baseline"] | hits["supplement"]
    baseline_pending = pending["baseline"] - hits["baseline"]
    supplement_pending = pending["supplement"] - hits["supplement"]
    combined_pending = (pending["baseline"] | pending["supplement"]) - combined
    failures = [q["id"] for q in queries if q["status"] != "complete" or q["id"] not in observed_queries]
    per_reference = []
    for key in ref_ids:
        baseline_hit = (key in hits["baseline"]) if "baseline" in observed and key not in baseline_pending else None
        combined_hit = (key in combined) if observed and key not in combined_pending else None
        unresolved = "identity_pending" if key in combined_pending else None
        if combined_hit is False:
            unresolved = "no_verified_match"
        per_reference.append({"id": key, "baseline_hit": baseline_hit, "combined_hit": combined_hit,
                              "unresolved_reason": unresolved})
    partial = failures or "baseline" not in observed or duplicates or any(pending.values())
    result = {"case_id": case.get("case_id"), "status": "partial" if partial else "complete",
            "reference_sha256": hashlib.sha256(json.dumps(references, ensure_ascii=False, sort_keys=True).encode()).hexdigest(),
            "reference": references, "queries": query_log, "timeline": timeline, "records": records,
            "potential_reference_duplicates": duplicates,
            "baseline": metrics(hits["baseline"], baseline_pending, "baseline" in observed),
            "supplement": metrics(hits["supplement"], supplement_pending, "supplement" in observed),
            "combined": metrics(combined, combined_pending, bool(observed)),
            "increment_vs_baseline": len(hits["supplement"] - hits["baseline"]) if
                {"baseline", "supplement"} <= observed and not (duplicates or baseline_pending or combined_pending) else None,
            "per_reference": per_reference,
            "incomplete_queries": failures, "uncertainty": "Coverage is conditional on this reference set and logged result limits."}
    if reviews:
        result["identity_reviews"] = reviews
    return result


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description="Audit retrieval against a frozen reference set (non-blocking by default).")
    parser.add_argument("source", type=Path, help="Input JSON with reference and queries.")
    parser.add_argument("output", type=Path, help="Output JSON path.")
    parser.add_argument("--strict", action="store_true", help="Return non-zero on invalid input; default exit is 0.")
    args = parser.parse_args()
    try:
        case = json.loads(args.source.read_text(encoding="utf-8"))
        payload = {"ok": True, "command": "coverage", **audit(case)}
    except Exception as error:
        payload = {"ok": False, "command": "coverage", "error": str(error), "warnings": []}
        rendered = json.dumps(payload, ensure_ascii=False, indent=2) + "\n"
        args.output.write_text(rendered, encoding="utf-8")
        sys.stdout.write(rendered)
        raise SystemExit(1 if args.strict else 0)
    args.output.write_text(json.dumps(payload, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
