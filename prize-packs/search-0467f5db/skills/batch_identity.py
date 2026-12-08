"""Audit arrival-ordered candidate identity against namespaced document keys."""

import argparse
from collections import defaultdict
from dataclasses import dataclass, field
import hashlib
import json
from pathlib import Path
import sys

sys.dont_write_bytecode = True

from coverage import doi


def required_text(item, name):
    value = item.get(name)
    if not isinstance(value, str) or not value.strip():
        raise ValueError(f"Missing or empty {name}")
    return value


def document_keys(item):
    raw = item.get("keys", {})
    if not isinstance(raw, dict):
        raise ValueError("keys must be a mapping of namespace to document identifier")
    keys = {}
    for namespace in raw:
        if not namespace or namespace != namespace.strip():
            raise ValueError("A key namespace must be nonempty and have no outer whitespace")
        value = required_text(raw, namespace)
        keys[namespace] = doi(value) if namespace == "doi" else value
        if not keys[namespace]:
            raise ValueError(f"Empty document identifier for {namespace}")
    return keys


def reference_index(references):
    if not references:
        raise ValueError("The frozen reference set must be nonempty")
    by_id, owners = {}, {}
    for ref in references:
        ref_id = required_text(ref, "id")
        required_text(ref, "evidence")
        if ref_id in by_id:
            raise ValueError(f"Duplicate reference ID: {ref_id}")
        keys = document_keys(ref)
        by_id[ref_id] = keys
        for key in keys.items():
            if key in owners:
                raise ValueError(f"Shared reference identifier {key!r}; resolve before freezing")
            owners[key] = ref_id
    return by_id, owners


@dataclass
class Candidate:
    keys: dict = field(default_factory=lambda: defaultdict(set))
    hints: set = field(default_factory=set)
    evidence: list = field(default_factory=list)

    def observe(self, row, references):
        pointer = required_text(row, "evidence")
        hints = row.get("possible_reference_ids", [])
        if not isinstance(hints, list) or any(
            not isinstance(ref_id, str) or ref_id not in references for ref_id in hints
        ):
            raise ValueError("possible_reference_ids must list frozen reference IDs")
        self.hints.update(hints)
        for namespace, value in document_keys(row).items():
            self.keys[namespace].add(value)
        if pointer not in self.evidence:
            self.evidence.append(pointer)

    def decide(self, references, owners):
        exact = {owners[(namespace, value)] for namespace, values in self.keys.items()
                 for value in values if (namespace, value) in owners}
        options = self.hints | exact
        conflicts = {
            ref_id for ref_id in options
            if any(namespace in self.keys and self.keys[namespace] != {value}
                   for namespace, value in references[ref_id].items())
        }
        inconsistent = sorted(namespace for namespace, values in self.keys.items() if len(values) > 1)
        pending, confirmed = set(), None
        if inconsistent or len(exact) > 1 or exact & conflicts:
            status = "identity_pending"
            pending = exact | (self.hints - conflicts)
        elif exact:
            status = "confirmed"
            confirmed = next(iter(exact))
        elif options - conflicts:
            status = "identity_pending"
            pending = options - conflicts
        elif conflicts:
            status = "conflicting_identifier"
        else:
            status = "no_supported_reference_link"
        return {
            "identity_status": status, "confirmed_reference_id": confirmed,
            "possible_reference_ids": sorted(options), "pending_reference_ids": sorted(pending),
            "conflicting_reference_ids": sorted(conflicts), "inconsistent_namespaces": inconsistent,
            "observed_keys": {key: sorted(values) for key, values in sorted(self.keys.items())},
            "evidence": list(self.evidence),
        }


def observed_rows(query):
    status = query.get("status")
    rows = query.get("records", [])
    if not isinstance(rows, list) or status not in ("complete", "partial", "unobserved"):
        raise ValueError("Queries require complete, partial or unobserved status and an array of records")
    if query.get("status_code") in (401, 403) and status != "unobserved":
        raise ValueError("An access denial cannot be recorded as observed results")
    if (status == "unobserved" and rows or status == "partial" and not rows
            or status == "complete" and "records" not in query):
        raise ValueError("Query status and returned records disagree")
    return rows


def audit(case):
    references, owners = reference_index(case["reference"])
    candidate_states, latest, first = {}, {}, {}
    prior_confirmed = set()
    seen_batches, seen_queries = set(), set()
    incomplete, batches = [], []
    ever_observed = False
    for batch in case["batches"]:
        batch_id = required_text(batch, "id")
        if batch_id in seen_batches:
            raise ValueError(f"Duplicate batch ID: {batch_id}")
        seen_batches.add(batch_id)
        touched, observed, query_log = set(), False, []
        for query in batch["queries"]:
            query_id = required_text(query, "id")
            required_text(query, "evidence")
            if query_id in seen_queries:
                raise ValueError(f"Duplicate query ID: {query_id}")
            seen_queries.add(query_id)
            rows = observed_rows(query)
            available = query["status"] != "unobserved"
            observed |= available
            if query["status"] != "complete":
                incomplete.append(query_id)
            query_log.append({**query, "seen_records": len(rows) if available else None})
            for row in rows:
                key = required_text(row, "candidate_key")
                if key not in candidate_states:
                    candidate_states[key] = Candidate()
                candidate_states[key].observe(row, references)
                touched.add(key)

        decisions = []
        for key in sorted(touched):
            previous = latest.get(key, {})
            decision = candidate_states[key].decide(references, owners)
            latest[key] = decision
            decisions.append({"candidate_key": key, **decision, "prior_identity_status": previous.get("identity_status")})
        confirmed = {item["confirmed_reference_id"] for item in latest.values() if item["confirmed_reference_id"]}
        pending = {ref_id for item in latest.values() for ref_id in item["pending_reference_ids"]} - confirmed
        no_match = references.keys() - confirmed - pending
        added = sorted(confirmed - prior_confirmed)
        for ref_id in added:
            first.setdefault(ref_id, batch_id)
        ever_observed |= observed
        denominator = len(references)
        batches.append({
            "id": batch_id, "queries": query_log, "candidate_decisions": decisions, "denominator": denominator,
            "confirmed_reference_ids": sorted(confirmed), "identity_pending_reference_ids": sorted(pending),
            "no_verified_match_reference_ids": sorted(no_match) if ever_observed else None,
            "newly_confirmed_reference_ids": added if observed else None,
            "revoked_reference_ids": sorted(prior_confirmed - confirmed) if observed else None,
            "confirmed_coverage": len(confirmed) / denominator if ever_observed else None,
            "unconfirmed_share": (denominator - len(confirmed)) / denominator if ever_observed else None,
        })
        prior_confirmed = confirmed

    partial = incomplete or not ever_observed or any(
        item["identity_status"] == "identity_pending" for item in latest.values()
    )
    return {
        "case_id": case.get("case_id"), "status": "partial" if partial else "complete",
        "reference": case["reference"],
        "reference_sha256": hashlib.sha256(
            json.dumps(case["reference"], ensure_ascii=False, sort_keys=True).encode()
        ).hexdigest(),
        "batches": batches, "first_confirmed_batch": first, "incomplete_queries": incomplete,
        "uncertainty": "Confirmed coverage is a lower bound within the frozen reference set and observed evidence. Unconfirmed share includes unresolved identity.",
    }


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description="Audit arrival-ordered candidate identity (non-blocking by default).")
    parser.add_argument("source", type=Path, help="Input batch JSON.")
    parser.add_argument("output", type=Path, help="Output JSON path.")
    parser.add_argument("--strict", action="store_true", help="Return non-zero on invalid input; default exit is 0.")
    args = parser.parse_args()
    try:
        case = json.loads(args.source.read_text(encoding="utf-8"))
        payload = {"ok": True, "command": "batch-identity", **audit(case)}
    except (KeyError, TypeError, ValueError, json.JSONDecodeError) as error:
        payload = {"ok": False, "command": "batch-identity", "error": str(error), "warnings": []}
        rendered = json.dumps(payload, ensure_ascii=False, indent=2) + "\n"
        args.output.write_text(rendered, encoding="utf-8")
        sys.stdout.write(rendered)
        raise SystemExit(1 if args.strict else 0)
    args.output.write_text(json.dumps(payload, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
