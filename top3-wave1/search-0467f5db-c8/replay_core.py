"""Literal, read-only replay for explicit local catalogue snapshots. No network."""

from pathlib import Path
import html
from html.parser import HTMLParser
import re
import xml.etree.ElementTree as ET
from first_evidence import (
    original,
    checkpoint,
    excluded_source,
    bib_rows,
    json_bytes,
    json_doi,
    json_rows,
    normalized_json,
    evidence,
)
from local_declarations import declarations, catalogued_files, relative_entry
from tabular_reference import tabular_rows
from coverage import doi

STAGES = ("baseline", "expanded", "targeted")
FIELDS = {
    "crossref": {"title", "doi"},
    "openalex": {"title", "id", "doi"},
    "jats": {"title", "abstract", "doi"},
}


def require(condition, message):
    if not condition:
        raise ValueError(message)


def prepare_reference(directory, spec):
    # No result-row reads before the independent reference set has been fixed.
    root = Path(directory).resolve(strict=True)
    case_blob = original(root, spec["case"])
    case = json_bytes(case_blob)
    require(
        isinstance(case["case_id"], str) and case["case_id"].strip(), "case ID required"
    )
    contract = case["output_contract"]
    require("partial" in contract["status"], "an explicit partial status is required")
    name = relative_entry(spec["reference"])
    logname = relative_entry(case["local_log"])
    raw = original(root, logname)
    log = json_bytes(raw)
    excluded = catalogued_files(log) | {logname}
    require(
        not excluded_source(root, name, excluded),
        "cannot derive the reference from query inputs",
    )
    data = original(root, name)
    pins = [evidence(spec["case"], case_blob), evidence(name, data)]
    manifest = {}
    if spec.get("manifest"):
        md = original(root, spec["manifest"])
        for item in json_bytes(md):
            path = relative_entry(item["file"])
            require(
                path not in manifest and re.fullmatch("[0-9a-f]{64}", item["sha256"]),
                "duplicate or invalid checksum",
            )
            manifest[path] = item["sha256"]
        require(manifest.get(name) == pins[1]["sha256"], "reference checksum mismatch")
        pins.append(evidence(spec["manifest"], md))
    if spec.get("expected"):
        pins.append(evidence(spec["expected"], original(root, spec["expected"])))
    ext = Path(name).suffix.lower()
    if ext in (".csv", ".tsv"):
        rows = list(tabular_rows(data, "," if ext == ".csv" else "\t"))
    elif ext == ".bib":
        rows = [(r, k, None) for r, k in bib_rows(data.decode("utf-8-sig"))]
    elif ext == ".json":
        rows = [(normalized_json(x, k), k, None) for x, k in json_rows(json_bytes(data))]
    else:
        raise ValueError("unsupported reference file")
    pieces = checkpoint(
        case,
        rows,
        name,
        pins,
        spec["where"],
        spec.get("id_prefix"),
        spec.get("expected"),
        spec.get("unresolved"),
    )
    pieces["sources"].append(evidence(logname, raw))
    pieces["local_log_facts"] = declarations(log, logname)
    return pieces, log, case, manifest


class _Visible(HTMLParser):
    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.chunks = []

    def handle_data(self, data):
        self.chunks.append(data)

    def handle_starttag(self, tag, attrs):
        if tag in ("br", "p", "div", "li"):
            self.chunks.append(" ")

    def handle_endtag(self, tag):
        if tag in ("p", "div", "li"):
            self.chunks.append(" ")


def visible(value):
    if value is None:
        return ""
    require(isinstance(value, str), "expected textual field")
    view = _Visible()
    view.feed(value)
    view.close()
    return " ".join("".join(view.chunks).split())


def year_number(value):
    if value is None or value == "":
        return None
    require(
        type(value) in (int, str) and re.fullmatch(r"[0-9]{4}", str(value)),
        "invalid issue year",
    )
    return int(value)


def xml_text(node):
    if node is None:
        return ""
    return " ".join(html.unescape("".join(node.itertext())).split())


def article_rows(kind, blob, filename):
    if kind == "jats":
        require(
            not re.search(rb"<!ENTITY\b", blob, re.I),
            "entity declarations not supported",
        )
        doc = ET.fromstring(blob)
        for node in doc.iter():
            node.tag = node.tag.rsplit("}", 1)[-1]
        require(
            doc.tag == "article" and len(doc.findall("./front/article-meta")) == 1,
            "expected one article",
        )
        m = doc.find("./front/article-meta")
        years = {
            year_number(year.text)
            for date in m.findall("pub-date")
            if date.get("pub-type") == "epub"
            or (date.get("date-type"), date.get("publication-format")) == ("pub", "electronic")
            for year in date.findall("year")
        }
        identifiers = {doi(x.text) for x in m.findall("article-id[@pub-id-type='doi']")}
        titles = m.findall("title-group/article-title")
        require(len(years) <= 1, filename + ": conflicting JATS electronic publication years")
        require(
            len(identifiers) == 1 and len(titles) == 1,
            "ambiguous JATS metadata",
        )
        yield dict(
            position="/article/front/article-meta",
            doi=identifiers.pop(),
            year=next(iter(years), None),
            title=xml_text(titles[0]),
            abstract=" ".join(xml_text(x) for x in m.findall("abstract")),
        )
    elif kind == "crossref":
        payload = json_bytes(blob)
        require(payload.get("status", "ok") == "ok", "non-success Crossref response")
        m = payload["message"]
        records = m.get("items") if "items" in m else [m]
        require(type(records) is list, "invalid Crossref message")
        for j, item in enumerate(records):
            labels = item.get("title", [])
            require(
                type(labels) is list and len(labels) <= 1,
                "multiple titles require a policy",
            )
            parts = (item.get("issued") or {}).get("date-parts") or [[]]
            position = "/message/items/" + str(j) if "items" in m else "/message"
            yield dict(
                position=position,
                doi=doi(json_doi(item, filename + "#" + position)),
                year=year_number(parts[0][0] if parts[0] else None),
                title=visible(labels[0]) if labels else "",
            )
    elif kind == "openalex":
        obj = json_bytes(blob)
        require("error" not in obj, "non-success OpenAlex response")
        rows = obj["results"] if "results" in obj else [obj]
        require(type(rows) is list, "invalid OpenAlex response")
        for i, item in enumerate(rows):
            native = item.get("id")
            require(isinstance(native, str) and native.strip(), "missing catalogue ID")
            position = "/results/" + str(i) if "results" in obj else ""
            yield dict(
                position=position,
                doi=doi(json_doi(item, filename + "#" + (position or "/"))),
                id=native,
                year=year_number(item.get("publication_year")),
                title=visible(item.get("display_name")),
            )
    else:
        raise ValueError("unsupported source " + str(kind))


def norm(value):
    return " ".join(value.split()).casefold()


def predicate(q, item):
    if "year" in q and (
        item["year"] is None or not q["year"][0] <= item["year"] <= q["year"][1]
    ):
        return False
    field = q["field"]
    if field == "doi":
        return item["doi"] == doi(q["value"])
    if field == "id":
        return item["id"] == q["value"]
    return "any" not in q or any(norm(s) in norm(item[field]) for s in q["any"])


def validate_query(q):
    source = q["source"]
    field = q["field"]
    require(
        q["stage"] in STAGES and q["state"] in ("executed", "blocked", "timeout"),
        "unsupported stage or state",
    )
    require(source in FIELDS, "unsupported catalogue")
    if q["state"] != "executed":
        return
    require(field in FIELDS[source], "unsupported search field")
    if field in ("title", "abstract"):
        require(q.get("any") and "value" not in q, "literal OR terms required")
    else:
        require(
            "any" not in q and isinstance(q.get("value"), str) and q["value"].strip(),
            "exact identifier required",
        )
        if field == "doi":
            require(
                re.fullmatch(r"10\.\d{4,9}/\S+", doi(q["value"])),
                "malformed DOI lookup",
            )


def record_ref(item):
    return item["file"] + "#" + item["position"]


def reader(root, log, manifest, pins):
    cached = {}
    ids = {}
    signatures = {}

    def select(snapshot, source):
        if (snapshot, source) in cached:
            return cached[snapshot, source]
        chosen = [
            (j, row)
            for j, row in enumerate(log["snapshots"][snapshot])
            if row["source"] == source
        ]
        require(bool(chosen), "unknown source for snapshot")
        results = []
        seen = set()
        for j, slot in chosen:
            require(
                set(slot) == {"source", "file", "imported"}
                and type(slot["imported"]) is bool,
                "unmapped snapshot metadata",
            )
            file = relative_entry(slot["file"])
            require(file not in seen, "duplicate snapshot file")
            seen.add(file)
            if not slot["imported"]:
                continue
            data = original(root, file)
            proof = evidence(file, data)
            if manifest:
                require(
                    manifest.get(file) == proof["sha256"],
                    "checksum mismatch for " + file,
                )
            if proof not in pins:
                pins.append(proof)
            for entry in article_rows(source, data, file):
                code = entry["doi"]
                native = entry.get("id")
                require(
                    re.fullmatch(r'10\.\d{4,9}/[^\s<>\x00-\x1f"]+', code),
                    "unresolved work, use manual identity review",
                )
                if native:
                    require(
                        ids.setdefault((source, native), code) == code,
                        "catalogue ID conflict",
                    )
                key = (source, code)
                text = norm(entry["title"])
                if text:
                    require(
                        signatures.setdefault(key, text) == text,
                        "catalogue title conflict",
                    )
                entry.update(file=file, source=source, slot=j)
                results.append(entry)
        cached[snapshot, source] = results
        return results

    return select


def findings(root, spec, frozen, log, case, manifest):
    refs = frozen["reference"]
    index = {r["doi"]: r["id"] for r in refs if r.get("doi")}
    require(
        len(index) == frozen["denominator"]
        and all(type(r["id"]) is str and r["id"].strip() for r in refs),
        "recheck identities",
    )
    require(
        not any(
            x.get("unmapped_source_fields")
            for x in frozen["local_log_facts"]["queries"]
        ),
        "unmapped query predicate",
    )
    nominal = frozen["nominal_denominator"]
    listed = len(refs)
    if spec.get("nominal_listed"):
        nominal = listed
    take = reader(root, log, manifest, frozen["sources"])
    sequence = []
    labels = [x["id"] for x in refs]
    first = {}
    by_ref = {k: [] for k in labels}
    if spec.get("compare_snapshot"):
        require(
            spec["compare_snapshot"] in log["snapshots"], "unknown comparison snapshot"
        )
    if spec.get("compare_source"):
        require(
            spec["compare_source"] in FIELDS
            and any(
                q["source"] == spec["compare_source"]
                for rows in log["snapshots"].values()
                for q in rows
            ),
            "unknown comparison source",
        )
    aliases = {k: [] for k in labels}
    denied = []
    stages = {}
    matches = {}
    conditions = []

    def ordered(vals):
        return [r for r in labels if r in vals]

    def ratio(n, d):
        return str(n) + "/" + str(d) if d else None

    logname = case["local_log"]
    for pos, q in enumerate(log["queries"]):
        validate_query(q)
        tag = q["id"]
        stage = q["stage"]
        require(
            not sequence or STAGES.index(sequence[-1]["stage"]) <= STAGES.index(stage),
            "unordered query stages",
        )
        row = {**q, "location": logname + "#/queries/" + str(pos)}
        if q["state"] != "executed":
            denied.append(tag)
            row.update(
                raw_result_count=None,
                distinct_work_count=None,
                new_reference_hit_count=None,
                new_references=None,
                matched_refs=None,
                rows=None,
            )
        else:
            available = take(q["snapshot"], q["source"])
            actual = []
            increment = []
            unique = set()
            covered = set()
            for record in available:
                work = record["doi"]
                ref = index.get(work)
                where = record_ref(record)
                if ref and where not in aliases[ref]:
                    aliases[ref].append(where)
                if not predicate(q, record):
                    continue
                unique.add(work)
                descriptor = {k: v for k, v in record.items() if k != "abstract"}
                descriptor.update(
                    ref=ref,
                    evidence=where,
                    screening="verified_reference" if ref else "outside_frozen_doi_set",
                )
                if q["field"] in ("title", "abstract"):
                    descriptor["matched_terms"] = [
                        t for t in q["any"] if norm(t) in norm(record[q["field"]])
                    ]
                actual.append(descriptor)
                if ref:
                    covered.add(ref)
                    by_ref[ref].append({"query": tag, "at": where})
                    if ref not in first:
                        first[ref] = tag
                        increment.append(ref)
            row.update(
                raw_result_count=len(actual),
                distinct_work_count=len(unique),
                new_reference_hit_count=len(increment),
                new_references=increment,
                matched_refs=ordered(covered),
                rows=actual,
            )
            matches[tag] = covered
        row["observed_cumulative_references"] = ordered(first)
        sequence.append(row)
        stages[stage] = set(first)
    previous = set()
    for name in STAGES:
        previous = stages.setdefault(name, previous)
    require(any(q["stage"] == "baseline" for q in sequence), "a baseline is required")
    # Diagnostics represent hypothetical selections only. They never modify the trace.
    for q in log["queries"]:
        if q["state"] != "executed" or q["field"] not in ("title", "abstract"):
            continue
        tag = q["id"]
        changes = []

        def test(updates, drop=()):
            variant = {k: v for k, v in {**q, **updates}.items() if k not in drop}
            src = variant["source"]
            snap = variant["snapshot"]
            if variant["field"] not in FIELDS[src] or not any(
                x["source"] == src for x in log["snapshots"][snap]
            ):
                return
            changed = sorted(k for k in updates if q.get(k) != updates[k]) + list(drop)
            if not changed or any(
                c["set"] == updates and c["drop"] == list(drop) for c in changes
            ):
                return
            evidence = [
                r
                for r in take(snap, src)
                if r["doi"] in index and predicate(variant, r)
            ]
            ids = {index[r["doi"]] for r in evidence}
            changes.append(
                dict(
                    base_query=tag,
                    kind="one_change" if len(changed) == 1 else "joint",
                    changed=changed,
                    drop=list(drop),
                    set=updates,
                    matched_refs=ordered(ids),
                    added_refs=ordered(ids - matches[tag]),
                    rows=[
                        dict(at=record_ref(r), ref=index[r["doi"]]) for r in evidence
                    ],
                )
            )

        if q["stage"] == "baseline":
            test({}, ("any",))
            if "year" in q:
                test({}, ("year",))
                test({}, ("year", "any"))
        alt = spec.get("compare_snapshot")
        if alt and alt != q["snapshot"]:
            test({"snapshot": alt})
        if q["stage"] == "baseline":
            alternatives = [{}]
            if spec.get("compare_source") and q["source"] != spec["compare_source"]:
                alternatives.append({"source": spec["compare_source"]})
            for base in alternatives:
                for switched in (False, True):
                    if switched and not spec.get("compare_fields"):
                        continue
                    update = dict(base)
                    if switched:
                        update["field"] = (
                            "abstract" if q["field"] == "title" else "title"
                        )
                    test(update)
                    if alt and alt != q["snapshot"]:
                        test(dict(update, snapshot=alt))
        conditions.extend(changes)
    counts = {
        name: dict(
            hits=len(h),
            denominator=len(index),
            nominal_denominator=nominal,
            auditable_ratio=ratio(len(h), len(index)),
            nominal_ratio=ratio(len(h), nominal),
            auditable_misses=len(index) - len(h),
            unresolved_listed=listed - len(index),
        )
        for name, h in stages.items()
    }
    misses = []
    summary = []
    table = []
    for ref in refs:
        key = ref["id"]
        loc = ref["source_file"] + "#" + ref["source_position"]
        reason = "verified baseline match"
        if key not in stages["baseline"]:
            evidence = []
            for b in sequence:
                if b["stage"] != "baseline":
                    continue
                if not ref["doi"]:
                    message = ref.get("reason", "unresolved identity")
                elif b["state"] != "executed":
                    message = "no observation (" + b["state"] + ")"
                else:
                    pool = take(b["snapshot"], b["source"])
                    same = [x for x in pool if x["doi"] == ref["doi"]]
                    if not same:
                        message = (
                            "absent from the imported rows of this snapshot and source"
                        )
                    else:
                        kinds = set()
                        for cand in same:
                            permitted = (
                                "year" not in b
                                or cand["year"] is not None
                                and b["year"][0] <= cand["year"] <= b["year"][1]
                            )
                            if not permitted:
                                kinds.add("year window or missing year")
                            if not predicate(
                                {k: v for k, v in b.items() if k != "year"}, cand
                            ):
                                kinds.add(b["field"] + " predicate")
                        rescuers = [
                            d
                            for d in conditions
                            if d["base_query"] == b["id"]
                            and key in d["added_refs"]
                            and d["kind"] == "one_change"
                        ]
                        message = "rejected by " + ", ".join(sorted(kinds))
                        if rescuers:
                            message += "; recovered separately by " + ", ".join(
                                ("drop " if x["drop"] else "change ") + x["changed"][0]
                                for x in rescuers
                            )
                        message += " at " + ", ".join(record_ref(x) for x in same)
                evidence.append(b["id"] + " " + message + " (" + b["location"] + ")")
            reason = " | ".join(evidence)
            misses.append(
                dict(
                    ref=key,
                    baseline_reason=reason,
                    reference_evidence=loc,
                    first_query=first.get(key),
                    recovery=by_ref[key][0] if by_ref[key] else None,
                    outcome="recovered"
                    if key in first
                    else "no verified recovery in the observed search",
                )
            )
        hit = by_ref[key]
        summary.append(
            dict(
                ref=key,
                doi=ref["doi"],
                reference_evidence=loc,
                first_query=first.get(key),
                aliases=aliases[key],
                observations=hit,
                title=ref.get("title"),
                reason=reason,
            )
        )
        table.append(
            dict(
                ref=key,
                doi=ref["doi"] or "",
                baseline="yes" if key in stages["baseline"] else "no",
                expanded="yes" if key in stages["expanded"] else "no",
                after_targeted="yes" if key in stages["targeted"] else "no",
                first_query=first.get(key, ""),
                baseline_reason=reason,
                evidence=" | ".join([loc] + [x["query"] + " " + x["at"] for x in hit]),
            )
        )
    limitations = list(frozen["limitations"][1:])
    if spec.get("nominal_listed") and frozen["nominal_denominator"] is None:
        limitations = [
            s for s in limitations if "nominal denominator remains" not in s.lower()
        ]
        limitations.append(
            "Nominal counts cover only the explicitly listed, deduplicated records. A requested unlocated registration leaves any wider population unknown. No extra record was invented."
        )
    if any(q["source"] == "crossref" for q in sequence):
        limitations.append(
            "Crossref abstracts are outside the searchable fields of this replay profile. An abstract test on a different source also changes the catalogue."
        )
    if denied:
        limitations.append(
            "No observations for "
            + ", ".join(denied)
            + ". Later records and hypothetical matches cannot fill those events."
        )
    if any(k not in first for k in index.values()):
        limitations.append(
            "Unrecovered local keys are not proof of irrelevance or absence elsewhere."
        )
    limitations.append(
        "Local snapshot replay only. No live database coverage claim. Check scope, field definitions and identity exceptions independently."
    )
    if len(first) == len(index) and index:
        stop = "All auditable keys were found. Stop duplicate lookups. Reopen unresolved identities or failed requests separately when better evidence becomes available."
    else:
        stop = "Stop at the last authorized event. Resolve missing identifiers and access before any further targeted search."
    status = (
        "partial"
        if denied
        or listed != len(index)
        or frozen["nominal_denominator"] is None
        or "ok" not in case["output_contract"]["status"]
        else "ok"
    )
    qorder = {r["id"]: i for i, r in enumerate(sequence)}
    ranking = sorted(first, key=lambda k: (qorder[first[k]], labels.index(k)))
    result = dict(
        frozen,
        status=status,
        nominal_denominator=nominal,
        unlocated_population_size=frozen["nominal_denominator"],
        nominal_basis="listed unique records only"
        if spec.get("nominal_listed")
        else "original registration scope",
        query_log=sequence,
        query_replay_status="observed queries replayed",
        misses=misses,
        misses_status="observed baseline only",
        stage_refs={k: ordered(s) for k, s in stages.items()},
        coverage=counts,
        reference_rows=summary,
        counterfactuals=conditions,
        ranking=ranking,
        ranking_rule="First observed query; ties in independent reference order. DOI membership only.",
        limitations=limitations,
        uncertainties=limitations,
        stopping_rule=stop,
        files=["coverage.csv", "report.md", "replay.py"],
        pending_required_fields=[],
        pending_required_files=[],
    )
    for claim in result["local_log_facts"]["queries"]:
        claim["evidence_scope"] = (
            "declared input only; observed fields are in query_log"
        )
    result["import_exceptions"] = [
        dict(
            snapshot=key,
            source=entry["source"],
            file=entry["file"],
            evidence=logname
            + "#/snapshots/"
            + key.replace("~", "~0").replace("/", "~1")
            + "/"
            + str(i),
        )
        for key, rows in log["snapshots"].items()
        for i, entry in enumerate(rows)
        if not entry["imported"]
    ]
    return result, table
