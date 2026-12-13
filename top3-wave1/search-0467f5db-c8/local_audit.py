"""Reproduce a declared offline search log against independently frozen references."""
import argparse
import csv
import hashlib
import html
import io
import itertools
import json
import os
import re
import tempfile
import unicodedata
import xml.etree.ElementTree as ET
from pathlib import Path
from urllib.parse import unquote, urlsplit

STAGES = ("baseline", "expanded", "targeted")
TEXT = ("title", "abstract", "subject")
COLUMNS = ("ref", "doi", "baseline", "expanded", "after_targeted", "first_query",
           "baseline_reason", "evidence")
REGISTRY = ("ref", "doi", "title", "scope_evidence", "identity_evidence", "note")
OPTIONAL_REGISTRY = ("authors", "disposition")
ARTIFACTS = ("coverage.csv", "report.md", "replay.py")
FIELDS = {"crossref": {"title", "doi", "abstract", "subject"},
          "datacite": {"title", "doi", "subject"},
          "openalex": {"title", "id", "doi", "subject"},
          "jats": {"title", "abstract", "doi"}}
PROBES = {"no_year": "year", "no_terms": "text", "subject_only": "field",
          "later_snapshot": "snapshot"}


def djson(value):
    return json.dumps(value, ensure_ascii=False, indent=2, sort_keys=True, allow_nan=False) + "\n"


def require(condition, message):
    if not condition:
        raise ValueError(message)


def inside(root, name):
    path = Path(name)
    require(not path.is_absolute() and ".." not in path.parts, "expected an input-relative path")
    found = (root / path).resolve(strict=True)
    require(root in found.parents and found.is_file() and found == root / path,
            "input path is external, symlinked, or not a file: " + name)
    return found


def load_json(path):
    def unique(pairs):
        result = {}
        for name, value in pairs:
            require(name not in result, "duplicate JSON key: " + name)
            result[name] = value
        return result

    return json.loads(path.read_text(encoding="utf-8-sig"), object_pairs_hook=unique)


def digest(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def doi(value):
    ident = (value or "").strip()
    if ident.lower().startswith(("http://", "https://")):
        link = urlsplit(ident)
        require(link.hostname in ("doi.org", "dx.doi.org"), "unexpected DOI resolver")
        ident = unquote(link.path[1:])
    elif ident.lower().startswith("doi:"):
        ident = ident[4:].strip()
    ident = ident.casefold()
    require(not ident or bool(re.fullmatch(r"10\.\d{4,}/\S+", ident)), "invalid DOI: " + ident)
    return ident


def text(value):
    # Decode escaped markup and retain inline word continuations.
    value = html.unescape(value or "")
    value = re.sub(r"</?(?:p|div|br|li|sec)\b[^>]*>", " ", value, flags=re.I)
    value = re.sub(r"</?[A-Za-z][^>]*>", "", value)
    return " ".join(unicodedata.normalize("NFKC", value).split()).casefold()


def strings(value):
    values = [value] if isinstance(value, str) else value or []
    return [item for item in values if isinstance(item, str) and text(item)]


def staged_contract(case):
    declaration = case["output_contract"].get("types", {}).get("counterfactuals", "")
    return isinstance(declaration, str) and all(name in declaration for name in PROBES)


def statuses(case):
    contract = case["output_contract"]
    return contract.get("status", contract.get("types", {}).get("status", ""))


def declarations(root):
    case = load_json(inside(root, "case.json"))
    name = case["local_log"]
    log = load_json(inside(root, name))
    require(isinstance(case["case_id"], str) and case["case_id"], "missing case ID")
    require(set(case["output_contract"]["required_fields"]) <= {
        "case_id", "status", "denominator", "nominal_count", "coverage", "query_log",
        "misses", "counterfactuals", "limitations", "files"
    } and tuple(case["output_contract"]["csv_header"]) == COLUMNS
        and set(case["output_contract"]["required_files"]) == {*ARTIFACTS, "result.json"},
        "use the case-specific workflow for this output contract")
    require("partial" in statuses(case), "partial status required")
    ids = set()
    last_stage = -1
    for query in log["queries"]:
        stage = STAGES.index(query["stage"])
        require(isinstance(query["id"], str) and query["id"] and query["id"] not in ids
                and last_stage <= stage, "invalid query ID or stage order")
        require(query["snapshot"] in log["snapshots"], "unknown query snapshot")
        require(query["state"] in {"executed", "blocked", "timeout", "unobserved"},
                "unknown query observation state")
        if query["state"] != "executed":
            ids.add(query["id"])
            last_stage = stage
            continue
        require(query["field"] in FIELDS.get(query["source"], ()), "unsupported query field")
        if "year" in query:
            lo, hi = query["year"]
            require(type(lo) is int and type(hi) is int and lo <= hi, "invalid year range")
        if query["field"] in TEXT:
            require(isinstance(query.get("any", []), list)
                    and all(isinstance(x, str) and text(x) for x in query.get("any", [])), "invalid literal terms")
        else:
            require(isinstance(query["value"], str) and query["value"], "missing identifier predicate")
        ids.add(query["id"])
        last_stage = stage
    require(bool(log["queries"]) and log["queries"][0]["stage"] == "baseline", "missing baseline")
    return case, log, name


def write_atomic(path, data):
    path.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.NamedTemporaryFile("w", dir=path.parent, encoding="utf-8", delete=False) as stream:
        temporary = Path(stream.name)
        try:
            stream.write(data)
            stream.flush()
            os.replace(temporary, path)
        finally:
            temporary.unlink(missing_ok=True)


def stationary(query, name, slot):
    return dict(query, location=f"{name}#/queries/{slot}", rows=None,
                raw_result_count=None, distinct_work_count=None,
                matched_refs=None, new_references=None, new_reference_hit_count=None,
                raw_count=None, distinct_count=None, new_refs=None, evidence=None)


def start(root, work, out, case, log, name):
    data = {"case_id": case["case_id"], "status": "partial", "phase": "declarations_only",
            "denominator": None, "nominal_denominator": None, "nominal_count": None,
            "misses": [], "files": [], "counterfactuals": None,
            "reference_scope_rule": case["reference_rule"], "coverage": None,
            "query_log": [stationary(q, name, i) for i, q in enumerate(log["queries"])],
            "input_sha256": {p: digest(inside(root, p)) for p in ("case.json", "task.md", name)},
            "limitations": ["Reference identities and query returns have not been audited. Empty misses have not been assessed."]}
    path = work / "declarations.json"
    if path.exists():
        require(load_json(path) == data, "checkpoint belongs to different declarations")
    else:
        write_atomic(path, djson(data))
    destination = out / "result.json"
    if destination.exists():
        require(load_json(destination).get("case_id") == case["case_id"],
                "output directory belongs to a different case")
    else:
        write_atomic(destination, djson(data))
    form = work / "references.tsv"
    if not form.exists():
        write_atomic(form, "\t".join((*REGISTRY, *OPTIONAL_REGISTRY)) + "\n")
    print(djson({"first_evidence": str(destination), "form": str(form),
                 "reference_scope_rule": case["reference_rule"], "log_algorithm": log["algorithm"]}), end="")


def reference_freeze(root, log, name, form):
    with form.open(encoding="utf-8-sig", newline="") as stream:
        reader = csv.DictReader(stream, delimiter="\t")
        fields = tuple(reader.fieldnames or ())
        require(len(set(fields)) == len(fields) and
                set(REGISTRY) <= set(fields) <= {*REGISTRY, *OPTIONAL_REGISTRY}, "check references.tsv header")
        rows = list(reader)
    catalogues = {Path(e["file"]).as_posix() for snap in log["snapshots"].values() for e in snap}
    forbidden = {inside(root, name), inside(root, "case.json"), inside(root, "task.md")}
    # A publisher original can be identity evidence even if independently imported.
    # A scope lineup may never be inferred from any catalogue entry.
    normalized = []
    pins = {}
    duplicate_ids = set()
    seen_doi = {}
    for row in rows:
        require(set(row) == set(fields) and all(v is not None for v in row.values()), "malformed reference TSV row")
        row = {key: value.strip() for key, value in row.items()}
        row["authors"] = [author.strip() for author in row.get("authors", "").split(";") if author.strip()]
        disposition = row.pop("disposition", "")
        require(disposition in {"", "included", "excluded"}, "unknown scope disposition")
        excluded = disposition == "excluded"
        if excluded:
            loc, separator, selector = row["scope_evidence"].partition("#")
            source = inside(root, loc)
            canonical = source.relative_to(root).as_posix()
            require(not row["ref"] and not row["doi"] and row["title"] and row["note"] and separator and selector
                    and source not in forbidden and canonical not in catalogues, "excluded item needs scope evidence")
            if canonical not in pins:
                pins[canonical] = digest(source)
            row["disposition"] = "excluded"
            normalized.append(row)
            continue
        require(row["ref"] and row["title"] and row["ref"] not in duplicate_ids, "missing title or invalid reference ID")
        duplicate_ids.add(row["ref"])
        require(row["identity_evidence"], "record original identity or administrative evidence")
        row["doi"] = doi(row["doi"])
        if not row["doi"]:
            require(row["note"], "unresolved identity needs a reason")
        for role in ("scope_evidence", "identity_evidence"):
            loc, sep, selector = row[role].partition("#")
            source = inside(root, loc)
            canonical = source.relative_to(root).as_posix()
            require(sep and selector and source not in forbidden, "evidence needs an original file and locator")
            require(role != "scope_evidence" or canonical not in catalogues,
                    "frozen scope must be independent of search catalogues")
            require(role != "identity_evidence" or canonical not in catalogues or
                    {e["source"] for snap in log["snapshots"].values()
                     for e in snap if Path(e["file"]).as_posix() == canonical} == {"jats"},
                    "bibliographic search rows cannot supply independent identity evidence")
            if canonical not in pins:
                pins[canonical] = digest(source)
            row[role] = canonical + "#" + selector
        row["duplicate_of"] = seen_doi.get(row["doi"])
        if row["doi"]:
            seen_doi.setdefault(row["doi"], row["ref"])
        normalized.append(row)
    require(normalized, "freeze the independent references before replay")
    return normalized, pins


def crossref_date(item, keys):
    for key in keys:
        dates = (item.get(key) or {}).get("date-parts") or []
        if dates and dates[0] and dates[0][0] is not None:
            return dates[0]
    return None


def author_names(items, given, family):
    return strings([" ".join(x for x in (item.get(given), item.get(family)) if x)
                    or item.get("name", "") for item in items or []])


def native_rows(kind, source, staged):
    if kind == "crossref":
        envelope = load_json(source)
        require(envelope.get("status", "ok") == "ok", "Crossref response error")
        message = envelope["message"]
        items = message["items"] if "items" in message else [message]
        for index, item in enumerate(items):
            ident = item.get("DOI", "") or ""
            date = crossref_date(item, ("published-online", "published") if staged else ("issued",))
            yield dict(pointer=f"/message/items/{index}" if "items" in message else "/message",
                       raw_doi=ident, native_id=ident, title=strings(item.get("title")),
                       subject=strings(item.get("subject")), abstract=strings(item.get("abstract")),
                       year=date[0] if date else None, date=date,
                       authors=author_names(item.get("author"), "given", "family"))
    elif kind == "datacite":
        envelope = load_json(source)
        require("errors" not in envelope, "DataCite response error")
        data = envelope["data"]
        for index, item in enumerate(data if isinstance(data, list) else [data]):
            attrs = item["attributes"]
            ident = attrs.get("doi")
            yield dict(pointer=f"/data/{index}" if isinstance(data, list) else "/data",
                       raw_doi=ident, native_id=item.get("id"),
                       title=strings([part.get("title") for part in attrs.get("titles") or []]),
                       subject=strings([part.get("subject") for part in attrs.get("subjects") or []]),
                       abstract=[], year=attrs.get("publicationYear"), date=None,
                       authors=author_names(attrs.get("creators"), "givenName", "familyName"))
    elif kind == "openalex":
        envelope = load_json(source)
        require("error" not in envelope, "OpenAlex response error")
        items = envelope["results"] if "results" in envelope else [envelope]
        for index, item in enumerate(items):
            ident = item.get("doi")
            alias = (item.get("ids") or {}).get("doi")
            conflicts = []
            if ident and alias and doi(ident) != doi(alias):
                require(staged, "conflicting OpenAlex DOI fields")
                conflicts.append({"field": "doi", "primary": ident, "alias": alias})
            yield dict(pointer=f"/results/{index}" if "results" in envelope else "/",
                       raw_doi=ident or (None if staged else alias), native_id=item.get("id"),
                       title=strings(item.get("display_name")),
                       subject=strings([part.get("display_name") for part in item.get("keywords") or []]),
                       abstract=[], year=item.get("publication_year"), date=item.get("publication_date"),
                       authors=strings([(part.get("author") or {}).get("display_name")
                                        for part in item.get("authorships") or []]),
                       identifier_conflicts=conflicts)
    else:
        blob = source.read_bytes()
        require(not re.search(br"<!ENTITY\s", blob, flags=re.I), "XML entity declaration unsupported")
        doc = ET.fromstring(blob)
        for node in doc.iter():
            node.tag = node.tag.rsplit("}", 1)[-1]
        meta = doc.find("./front/article-meta")
        require(meta is not None, "missing JATS article metadata")
        ids = [x.text for x in meta.findall("./article-id") if x.get("pub-id-type") == "doi"]
        require(len({doi(value) for value in ids}) <= 1, "conflicting JATS DOI values")
        date_types = ("epub", "electronic", "online")
        years = [x.findtext("year") for x in meta.findall("./pub-date")
                 if x.get("pub-type") in date_types or x.get("publication-format") in date_types]
        require(len(set(years)) <= 1, "conflicting electronic publication years")
        title = meta.find("./title-group/article-title")
        abstract = meta.find("./abstract")
        title_text = "".join(title.itertext()) if title is not None else ""
        abstract_text = " ".join(abstract.itertext()) if abstract is not None else None
        yield dict(pointer="/article/front/article-meta", raw_doi=ids[0] if ids else None,
                   native_id=None, title=strings(title_text), abstract=strings(abstract_text),
                   subject=[], year=int(years[0]) if years and years[0] else None,
                   date=None, authors=[])


class Audit:
    def __init__(self, root, log, log_name, policy, index, staged):
        self.root = root
        self.snapshots = log["snapshots"]
        self.log_name = log_name
        self.policy = policy
        self.index = index
        self.staged = staged
        self.cache = {}
        self.pins = {}

    def rows(self, item, kind):
        path = inside(self.root, item["file"])
        name = path.relative_to(self.root).as_posix()
        key = (name, kind)
        if key not in self.cache:
            self.pins[name] = digest(path)
            self.cache[key] = []
            for number, row in enumerate(native_rows(kind, path, self.staged), 1):
                require(row["year"] is None or type(row["year"]) is int, "invalid catalogue year")
                ident = doi(row["raw_doi"])
                self.cache[key].append(dict(
                    row, at=f"{name}#{number}" if self.staged else f"{name}#{row['pointer']}",
                    file=name, row=number, source=kind, doi=ident,
                    doi_as_recorded=row["raw_doi"], ref=self.index.get(ident)
                ))
        return name, self.cache[key]

    def pool(self, snapshot, kind):
        rows = []
        locations = set()
        for item in self.snapshots[snapshot]:
            if item["source"] != kind or item["imported"] is False:
                continue
            require(item["imported"] is True, "import flag must be boolean")
            name, found = self.rows(item, kind)
            require(name not in locations, "snapshot imports one physical source twice")
            locations.add(name)
            rows.extend(found)
        return rows

    def can_search(self, query, rows):
        unavailable = self.policy["unavailable"]
        field = query["field"]
        kind = query["source"]
        return (field in FIELDS.get(kind, ()) and f"{kind}:{field}" not in unavailable
                and (self.staged or field != "abstract" or any(r["abstract"] for r in rows)))

    @staticmethod
    def checks(query, row):
        year = row["year"]
        year_ok = "year" not in query or (year is not None and query["year"][0] <= year <= query["year"][1])
        field = query["field"]
        if field in TEXT:
            terms = query.get("any") or []
            matching = [term for term in terms if any(text(term) in text(value) for value in row[field])]
            return {"field": field, "values": row[field], "matching_terms": matching,
                    "field_pass": not terms or bool(matching), "year": year, "year_pass": year_ok}
        value = row["doi"] if field == "doi" else row["native_id"]
        expected = doi(query["value"]) if field == "doi" else query["value"]
        return {"field": field, "values": [value] if value else [], "field_pass": bool(value and value == expected),
                "year": year, "year_pass": year_ok}

    @classmethod
    def matches(cls, query, row):
        checks = cls.checks(query, row)
        return checks["year_pass"] and checks["field_pass"]

    def observation(self, query):
        pool = self.pool(query["snapshot"], query["source"])
        # An actual declared search over a valid fully empty pool yields zero.
        require(not pool or self.can_search(query, pool), "field unavailable for an executed query")
        return [row for row in pool if self.matches(query, row)]

    def candidate_rows(self, query, ref):
        facts = {}
        missing = []
        for snapshot, items in self.snapshots.items():
            selector = snapshot.replace("~", "~0").replace("/", "~1")
            for position, item in enumerate(items):
                if item["source"] != query["source"]:
                    continue
                if not self.staged and (snapshot != query["snapshot"] or not item["imported"]):
                    continue
                require(type(item["imported"]) is bool, "import flag must be boolean")
                log_at = f"{self.log_name}#/snapshots/{selector}/{position}"
                try:
                    _, rows = self.rows(item, query["source"])
                except FileNotFoundError:
                    require(not item["imported"], "missing imported source")
                    missing.append({"snapshot": snapshot, "file": item["file"], "at": log_at})
                    continue
                for row in rows:
                    if row["ref"] != ref:
                        continue
                    fact = facts.setdefault(row["at"], {
                        "at": row["at"], "source": row["source"], "doi": row["doi"],
                        "snapshots": {}, "import_evidence": {}, **self.checks(query, row)
                    })
                    fact["snapshots"][snapshot] = item["imported"]
                    fact["import_evidence"][snapshot] = log_at
        for fact in facts.values():
            fact["baseline_imported"] = fact["snapshots"].get(query["snapshot"], False)
        return list(facts.values()), missing

    def alternatives(self, query, observed):
        if query["state"] != "executed" or query["field"] not in TEXT:
            return []
        done = {r["ref"] for r in observed if r["ref"]}
        axes = {"text": ("any", None)}
        alternate = {"title": "subject" if self.staged else "abstract",
                     "subject": "title", "abstract": "title"}[query["field"]]
        if query.get("any"):
            axes["field"] = ("field", alternate)
        if "year" in query:
            axes["year"] = ("year", None)
        if query["snapshot"] in self.policy["snapshots"]:
            axes["snapshot"] = ("snapshot", self.policy["snapshots"][query["snapshot"]])
        other = self.policy["source"]
        if other and other != query["source"]:
            axes["source"] = ("source", other)
        rows = []
        # Include per-axis checks and the combinations needed to establish joint barriers.
        for size in range(1, len(axes) + 1):
            for changed in itertools.combinations(axes, size):
                if "text" in changed and "field" in changed:
                    continue  # Without terms, text field selection has no filtering meaning.
                variant = dict(query)
                for axis in changed:
                    key, replacement = axes[axis]
                    if replacement is None:
                        variant.pop(key)
                    else:
                        variant[key] = replacement
                pool = self.pool(variant["snapshot"], variant["source"])
                eligible = self.can_search(variant, pool) and any(
                    e["source"] == variant["source"] for e in self.snapshots[variant["snapshot"]]
                )
                matching = [item for item in pool if self.matches(variant, item)] if eligible else None
                refs = {item["ref"] for item in matching or [] if item["ref"]}
                rows.append({"base_query": query["id"], "kind": "single" if size == 1 else "joint",
                             "changed": list(changed),
                             "predicate": {k: v for k, v in variant.items() if k not in {"id", "stage", "state"}},
                             "raw_result_count": len(matching) if matching is not None else None,
                             "raw_count": len(matching) if matching is not None else None,
                             "matched_refs": sorted(refs) if matching is not None else None,
                             "added_refs": sorted(refs - done) if matching is not None else None,
                             "rows": [{"at": r["at"], "ref": r["ref"]} for r in matching]
                                     if matching is not None else None})
        return rows


def author_difference(ref, row):
    expected = ref.get("authors", [])
    found = row["authors"]
    if not expected or not found:
        return None
    def normalize(names):
        return ["".join(ch for ch in text(name) if ch.isalnum()) for name in names]
    if normalize(expected) == normalize(found):
        return None
    return {"field": "authors", "publisher": expected, "catalogue": found,
            "publisher_at": ref["identity_evidence"], "catalogue_at": row["at"]}


def summarize_miss(ref, baselines, tests, audit):
    key = ref["ref"]
    if not ref["doi"]:
        return [{"reason": ref["note"], "at": ref["identity_evidence"], "minimal_changes": [],
                 "candidate_rows": [], "missing_inputs": []}]
    parts = []
    for baseline in baselines:
        tag = baseline["id"]
        detail = {"query": tag, "at": baseline["location"], "minimal_changes": [],
                  "candidate_rows": [], "missing_inputs": []}
        if baseline["state"] != "executed":
            detail["reason"] = "Unobserved (" + baseline["state"] + ")"
            parts.append(detail)
            continue
        trials = [t for t in tests if t["base_query"] == tag]
        successful = [t for t in trials if key in (t["added_refs"] or [])]
        minimal = [t for t in successful if not any(
            set(s["changed"]) < set(t["changed"]) for s in successful)]
        detail["minimal_changes"] = [
            {"changed": t["changed"], "kind": t["kind"],
             "rows": [r["at"] for r in t["rows"] if r["ref"] == key],
             "smaller_probe_unknown": any(
                 s["rows"] is None and set(s["changed"]) < set(t["changed"]) for s in trials)}
            for t in minimal
        ]
        facts, missing = audit.candidate_rows(baseline, key)
        detail["candidate_rows"], detail["missing_inputs"] = facts, missing
        reasons = []
        for row in facts:
            failed = []
            if not row["baseline_imported"]:
                activation = ", ".join(f"{name} {'imported' if active else 'not imported'}"
                                       for name, active in row["snapshots"].items())
                failed.append(f"outside imported {baseline['source']} rows in {baseline['snapshot']} "
                              f"[{activation}]")
            if not row["field_pass"]:
                failed.append(f"{row['field']} has no match" if row["values"] else f"{row['field']} is missing")
            if not row["year_pass"]:
                failed.append(f"year {row['year']} outside the window" if row["year"] is not None else "year is missing")
            if failed:
                reasons.append(row["at"] + " (" + ", ".join(failed) + ")")
        explanation = " | ".join(reasons) if reasons else "No bound row in the searched source/snapshot"
        if minimal:
            explanation += ". Sufficient tested changes: " + " OR ".join(
                " + ".join(t["changed"]) for t in minimal)
            if any(item["smaller_probe_unknown"] for item in detail["minimal_changes"]):
                explanation += ". A smaller intervention is unobserved"
        else:
            explanation += ". No observed probe recovered it"
        if missing:
            explanation += ". Some declared source files are unavailable"
        detail["reason"] = explanation
        parts.append(detail)
    return parts


def canonical_probes(tests, baselines):
    reports = {}
    for baseline in baselines:
        rows = {t["changed"][0]: t for t in tests
                if t["base_query"] == baseline["id"] and t["kind"] == "single"}
        reports[baseline["id"]] = {name: rows.get(axis, {"raw_count": None, "matched_refs": None,
                                                       "state": "unobserved"})
                                   for name, axis in PROBES.items()}
    return next(iter(reports.values())) if len(reports) == 1 else reports


def coverage(root, case, log, name, refs, ref_pins, policy):
    exclusions = [r for r in refs if r.get("disposition") == "excluded"]
    included = [r for r in refs if r.get("disposition") != "excluded"]
    index = {r["doi"]: r["ref"] for r in included if r["doi"] and not r["duplicate_of"]}
    reference = [r for r in included if not r["duplicate_of"]]
    by_work = {r["ref"]: r for r in reference}
    staged = staged_contract(case)
    audit = Audit(root, log, name, policy, index, staged)
    trace, tests, first, raw_seen, doi_seen = [], [], {}, {}, {}
    stages = {stage: set() for stage in STAGES}
    by_ref = {r["ref"]: [] for r in reference}
    unavailable = []
    for i, query in enumerate(log["queries"]):
        entry = stationary(query, name, i)
        if query["state"] == "executed":
            rows = audit.observation(query)
            old = set(first)
            distinct, matched, actual = set(), set(), []
            for row in rows:
                at, ident, ref = row["at"], row["doi"], row["ref"]
                distinct.add(("doi", ident) if ident else
                             ("native", row["source"], row["native_id"]) if row["native_id"] else ("raw", at))
                previous_raw = raw_seen.get(at)
                previous_record = doi_seen.get(ident)
                evidence = {k: v for k, v in row.items() if k not in {"abstract", "raw_doi"}}
                evidence.update(previous_same_raw=previous_raw,
                                previous_same_doi=previous_record if ident else None,
                                disposition="verified_reference" if ref else "outside_verified_doi_set")
                conflict = author_difference(by_work[ref], row) if ref else None
                if conflict:
                    evidence["author_difference"] = conflict
                if not ref and row["title"]:
                    evidence["same_title_distinct_dois"] = [
                        r["ref"] for r in reference if r["doi"] and ident and r["doi"] != ident
                        and text(r["title"]) in {text(title) for title in row["title"]}
                    ]
                actual.append(evidence)
                raw_seen.setdefault(at, query["id"])
                if ident:
                    doi_seen.setdefault(ident, {"query": query["id"], "at": at, "source": row["source"]})
                if ref:
                    hit = {"query": query["id"], "at": at}
                    first.setdefault(ref, hit)
                    by_ref[ref].append(hit)
                    matched.add(ref)
            entry.update(rows=actual, raw_result_count=len(rows), matched_refs=sorted(matched),
                         distinct_work_count=len(distinct), new_references=sorted(matched - old),
                         new_reference_hit_count=len(matched - old), raw_count=len(rows),
                         distinct_count=len(distinct), new_refs=sorted(matched - old),
                         evidence=[row["at"] for row in rows])
            if query["stage"] == "baseline":
                tests.extend(audit.alternatives(query, rows))
        else:
            unavailable.append(query["id"])
        entry["observed_cumulative_refs"] = sorted(first)
        trace.append(entry)
        for stage in STAGES[STAGES.index(query["stage"]):]:
            stages[stage] = set(first)

    baselines = [entry for entry in trace if entry["stage"] == "baseline"]
    misses, table, relevant = [], [], []
    for ref in reference:
        key = ref["ref"]
        parts = summarize_miss(ref, baselines, tests, audit) if key not in stages["baseline"] else []
        hit = first.get(key)
        reason = " | ".join(p["reason"] for p in parts) or "Verified baseline match"
        evidence = list(dict.fromkeys([ref["scope_evidence"], ref["identity_evidence"]]
                                     + [h["at"] for h in by_ref[key]] + [p["at"] for p in parts]
                                     + [r["at"] for p in parts for r in p["candidate_rows"]]
                                     + [loc for p in parts for r in p["candidate_rows"]
                                        for loc in r["import_evidence"].values()]
                                     + [r["at"] for p in parts for r in p["missing_inputs"]]
                                     + [loc for p in parts for t in p["minimal_changes"] for loc in t["rows"]]))
        if parts:
            misses.append({"ref": key, "diagnosis": parts, "first_recovery": hit,
                           "first_query": hit["query"] if hit else None,
                           "reason": reason, "evidence": evidence,
                           "identity_evidence": ref["identity_evidence"],
                           "scope_evidence": ref["scope_evidence"]})
        line = dict(ref=key, doi=ref["doi"], first_query=hit["query"] if hit else "",
                    baseline_reason=reason, evidence="; ".join(evidence))
        for stage, col in zip(STAGES, COLUMNS[2:5]):
            line[col] = "yes" if key in stages[stage] else "no"
        table.append(line)
        if hit:
            relevant.append({"ref": key, "doi": ref["doi"], "title": ref["title"],
                             "first_observed": hit, "observations": by_ref[key]})
    order = {k: i for i, k in enumerate(first)}
    relevant.sort(key=lambda row: order[row["ref"]])
    nominal = len(reference)
    unresolved = [r["ref"] for r in reference if not r["doi"]]
    leftovers = [r["ref"] for r in reference if r["ref"] not in first]
    unknown = ["Only saved imports and executed events are observable. Live catalogue coverage is unknown."]
    if unresolved:
        unknown.append("Unverified identity: " + ", ".join(unresolved) + ". CSV no means no established verified hit.")
    if unavailable:
        unknown.append("Counts and latent hits unknown for " + ", ".join(unavailable))
    status = "partial" if unresolved or unavailable else "ok"
    require(status in statuses(case), "status unavailable in output contract")
    stopping = ("All auditable references were observed. Stop widening the search and resolve remaining identity or event evidence."
                if len(first) == len(index) else
                "Prioritize the remaining verified works with evidence-backed targeted checks or report why no authorized observation is available.")
    return {"case_id": case["case_id"], "phase": "replayed", "status": status, "denominator": len(index),
            "nominal_denominator": nominal, "nominal_count": nominal, "reference_scope_rule": case["reference_rule"],
            "reference": included, "reference_exclusions": exclusions, "query_log": trace,
            "counterfactuals": canonical_probes(tests, baselines) if staged else tests,
            "counterfactual_trials": tests, "misses": misses,
            "ranked_verified_hits": relevant, "residual_refs": leftovers,
            "limitations": unknown, "stopping_rule": stopping, "files": list(ARTIFACTS),
            "coverage": {("after_targeted" if staged and stage == "targeted" else stage):
                         {"hits": len(values), "refs": sorted(values), "denominator": len(index),
                                 "auditable_ratio": f"{len(values)}/{len(index)}" if index else None,
                                 "nominal_ratio": f"{len(values)}/{nominal}", "nominal_is_lower_bound": bool(unresolved)}
                         for stage, values in stages.items()},
            "input_sha256": {**{p: digest(inside(root, p)) for p in ("task.md", "case.json", name)},
                             **ref_pins, **audit.pins}}, table


def render(result):
    lines = [f"# Local search coverage · {result['case_id']}", "", f"Status **{result['status']}**.",
             result["reference_scope_rule"], "", "## Independent scope", "",
             "DOI resolver aliases normalize to the verified work. Each raw count retains every matched input row.",
             "The nominal count is the distinct verified works plus unresolved registrations.", ""]
    for item in result["reference"]:
        identity = item["doi"] or ("identity unresolved. " + item["note"])
        if item["duplicate_of"]:
            identity += " · duplicate of " + item["duplicate_of"]
        lines.append(f"- {item['ref']} · {item['title']} · {identity} · {item['scope_evidence']} · {item['identity_evidence']}")
    for item in result["reference_exclusions"]:
        lines.append(f"- Excluded · {item['title']} · {item['note']} · {item['scope_evidence']}")
    lines.extend(["", "## Observed coverage", ""])
    for stage, value in result["coverage"].items():
        qualifier = " (nominal lower bound)" if value["nominal_is_lower_bound"] else ""
        lines.append(f"- {stage} · auditable {value['auditable_ratio']} · nominal {value['nominal_ratio']}{qualifier}")
    lines.extend(["", "## Query trace", ""])
    for event in result["query_log"]:
        lines.append(f"- {event['id']} · {event['location']} · {event['source']} / {event['snapshot']} / {event['field']} · {event['state']}")
        constraint = {k: event[k] for k in ("any", "year", "value") if k in event}
        lines.append("  - Predicate " + json.dumps(constraint, ensure_ascii=False))
        if event["rows"] is None:
            lines.append("  - Raw, distinct and newly observed counts unknown. " + event.get("reason", ""))
            continue
        lines.append(f"  - Raw {event['raw_result_count']} · distinct {event['distinct_work_count']} · newly observed {event['new_references']}")
        for row in event["rows"]:
            previous = row["previous_same_raw"]
            alias = row["previous_same_doi"]
            relationship = ""
            if previous:
                relationship = f" · same raw row previously returned by {previous}"
            elif alias:
                relationship = f" · same DOI at a different raw location in {alias['query']} ({alias['at']})"
            native = f" · catalog ID {row['native_id']}" if row["native_id"] else ""
            heading = f" · year {row['year']}" if row["year"] is not None else " · year unknown"
            heading += f" · date {row['date']}" if row["date"] is not None else ""
            labels = " / ".join(row["title"])
            lines.append(f"  - {row['at']} · {row['ref'] or 'outside verified reference set'}{native}{relationship}{heading} · {labels}")
            for other in row.get("same_title_distinct_dois", []):
                lines.append(f"    - Same title as {other}, with a distinct publication DOI {row['doi']}.")
            if "author_difference" in row:
                conflict = row["author_difference"]
                lines.append(f"    - Publisher authors ({conflict['publisher_at']}) {conflict['publisher']} "
                             f"differ from catalogue authors ({conflict['catalogue_at']}) {conflict['catalogue']}.")
        if event["stage"] == "targeted" and not event["new_references"]:
            lines.append("  - This lookup added no verified reference coverage.")
    lines.extend(["", "## First-hit ordering", ""])
    for index, hit in enumerate(result["ranked_verified_hits"], 1):
        first = hit["first_observed"]
        lines.append(f"{index}. {hit['ref']} · {hit['title']} · {first['query']} · {first['at']}")
    lines.extend(["", "## Baseline misses and tested recovery", ""])
    for miss in result["misses"]:
        lines.append(f"- {miss['ref']} · scope {miss['scope_evidence']} · identity {miss['identity_evidence']}")
        for part in miss["diagnosis"]:
            lines.append(f"  - {part['reason']} · {part['at']}")
            for change in part["minimal_changes"]:
                lines.append("    - " + change["kind"] + " · " + " + ".join(change["changed"]) + " · " + ", ".join(change["rows"]))
        hit = miss["first_recovery"]
        lines.append(f"  - First verified recovery {hit['query']} · {hit['at']}" if hit else "  - No observed verified recovery.")
    for trial in result["counterfactual_trials"]:
        if trial["kind"] != "single":
            continue
        finding = "Unavailable, counts unknown" if trial["rows"] is None else (
            f"{trial['raw_result_count']} raw rows and newly observed {trial['added_refs']}")
        lines.append(f"- Baseline {trial['base_query']} · change {trial['changed'][0]} alone · {finding}")
    lines.extend(["", "## Stopping and uncertainty", "", result["stopping_rule"],
                  "Residual registrations " + (", ".join(result["residual_refs"]) or "none") + ".", ""])
    return "\n".join(lines + ["- " + note for note in result["limitations"]]) + "\n"


def snapshot_comparisons(log, explicit, staged):
    require(len(explicit) == len(set(a for a, _ in explicit)), "duplicate diagnostic snapshot pair")
    snapshots = dict(explicit)
    require(all(a in log["snapshots"] and b in log["snapshots"] and a != b
                for a, b in snapshots.items()), "invalid diagnostic snapshot pair")
    if staged:
        for i, query in enumerate(log["queries"]):
            start = query["snapshot"]
            source = query["source"]
            if query["stage"] != "baseline" or query["state"] != "executed" or start in snapshots:
                continue
            progressed = {event["snapshot"] for event in log["queries"][i + 1:]
                          if event["snapshot"] != start and event["stage"] != "baseline"
                          and event["state"] == "executed" and event["source"] == source}
            if len(progressed) == 1:
                snapshots[start] = next(iter(progressed))
    return snapshots


def finish(root, work, out, case, log, name, options):
    require((work / "declarations.json").is_file(), "run start before reading catalogue results")
    require((out / "result.json").is_file() and
            load_json(out / "result.json").get("case_id") == case["case_id"],
            "use the matching output directory initialized by start")
    initial = load_json(work / "declarations.json")
    require(all(digest(inside(root, p)) == v for p, v in initial["input_sha256"].items()),
            "scope or declarations changed after checkpoint")
    refs, pins = reference_freeze(root, log, name, options.references or (work / "references.tsv"))
    snapshots = snapshot_comparisons(log, [option.split("=", 1) for option in options.compare_snapshot],
                                     staged_contract(case))
    require(not options.compare_source or options.compare_source in FIELDS, "invalid diagnostic source")
    require(all(x in {f"{k}:{v}" for k, values in FIELDS.items() for v in values}
                for x in options.unavailable), "invalid unavailable source field")
    policy = {"snapshots": snapshots, "source": options.compare_source, "unavailable": sorted(options.unavailable)}
    freeze = {"case_id": case["case_id"], "refs": refs, "reference_sha256": pins, "policy": policy}
    frozen = work / "reference-freeze.json"
    if frozen.exists():
        require(load_json(frozen) == freeze, "reference freeze changed; use a new work directory")
    else:
        write_atomic(frozen, djson(freeze))
    result, table = coverage(root, case, log, name, refs, pins, policy)
    form = io.StringIO(newline="")
    writer = csv.DictWriter(form, fieldnames=COLUMNS)
    writer.writeheader()
    writer.writerows(table)
    # The portable file contains generic code and the reviewed reference freeze only.
    # Search outputs are never embedded. Each replay reopens and hashes its original rows.
    module = Path(__file__).read_text(encoding="utf-8").partition("# CLI_BOUNDARY\n")[0]
    source = module + "\nFROZEN = " + repr(freeze) + "\nEXPECTED = " + repr(result["input_sha256"]) + """
if __name__ == "__main__":
    import sys
    if len(sys.argv) != 2:
        raise SystemExit("usage: replay.py INPUT_DIRECTORY")
    root = Path(sys.argv[1]).resolve(strict=True)
    require(all(digest(inside(root, p)) == v for p, v in EXPECTED.items()), "original input drift")
    case, log, name = declarations(root)
    require(case["case_id"] == FROZEN["case_id"], "case changed")
    data, _ = coverage(root, case, log, name, FROZEN["refs"], FROZEN["reference_sha256"], FROZEN["policy"])
    require(data["input_sha256"] == EXPECTED, "replay input set changed")
    print(djson(data), end="")
"""
    compile(source, "replay.py", "exec")
    write_atomic(out / "replay.py", source)
    write_atomic(out / "report.md", render(result))
    write_atomic(out / "coverage.csv", form.getvalue())
    write_atomic(out / "result.json", djson(result))
    print(djson({"result": str(out / "result.json"), "status": result["status"]}), end="")


# CLI_BOUNDARY
def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("mode", choices=("start", "finish"))
    parser.add_argument("--input", type=Path, default=Path("/input"))
    parser.add_argument("--work", type=Path, default=Path("/app/work"))
    parser.add_argument("--output", type=Path, default=Path("/app/output"))
    parser.add_argument("--references", type=Path)
    parser.add_argument("--compare-snapshot", action="append", default=[], metavar="FROM=TO")
    parser.add_argument("--compare-source", choices=sorted(FIELDS))
    parser.add_argument("--unavailable", action="append", default=[], metavar="SOURCE:FIELD")
    options = parser.parse_args()
    root = options.input.resolve(strict=True)
    out = options.output.resolve()
    work = options.work.resolve()
    require(root not in {work, out} and root not in work.parents and root not in out.parents,
            "use work/output directories outside original inputs")
    case, log, name = declarations(root)
    if options.mode == "start":
        start(root, work, out, case, log, name)
    else:
        finish(root, work, out, case, log, name, options)


if __name__ == "__main__":
    try:
        main()
    except (ValueError, KeyError, OSError, TypeError, AttributeError, ET.ParseError) as error:
        raise SystemExit(f"Local audit stopped: {error}")
