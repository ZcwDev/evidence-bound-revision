"""Reconcile explicitly screened records, freeze corpus intake manifests, and verify synthesis claims."""
import argparse
from collections import Counter, defaultdict
import hashlib
import json
import os
from pathlib import Path
import sys
from tempfile import TemporaryDirectory


def canonical_doi(value):
    value = value.strip().lower()
    for prefix in ("https://doi.org/", "http://doi.org/", "http://dx.doi.org/",
                   "https://dx.doi.org/", "doi:"):
        if value.startswith(prefix):
            return value[len(prefix):].strip()
    return value


def required_text(value, label):
    if not isinstance(value, str) or not value.strip():
        raise ValueError(f"{label} must be a nonblank string")
    return value.strip()


def reconcile(rows):
    if not isinstance(rows, list):
        raise ValueError("Expected array of screening records")
    records = {}
    for row in rows:
        identifier = row["id"]
        if not isinstance(identifier, str) or not identifier.strip() or identifier in records:
            raise ValueError(f"Invalid/duplicate record identifier {identifier!r}")
        records[identifier] = row
    counts = Counter({key: 0 for key in ("identified", "duplicates", "title_screened",
                                        "title_excluded", "fulltext_sought", "fulltext_unavailable",
                                        "fulltext_assessed", "fulltext_excluded", "fulltext_unclear",
                                        "included_reports", "included_studies")})
    counts["identified"] = len(rows)
    studies = set()
    dois = {}
    excluded_reasons = Counter()
    duplicate_links = {}
    for identifier, row in records.items():
        doi = canonical_doi(row.get("doi", ""))
        title = row.get("title_state")
        full = row.get("fulltext_state")
        reason = row.get("reason")
        if reason is not None:
            reason = required_text(reason, f"{identifier}: reason")
        locator = row.get("source_locator")
        if locator is not None:
            required_text(locator, f"{identifier}: source_locator")
        duplicate = row.get("duplicate_of")
        if duplicate:
            target = records.get(duplicate)
            if (not target or duplicate == identifier or target.get("duplicate_of") or title or full):
                raise ValueError(f"{identifier}: duplicate must refer to an unsuperseded, distinct record")
            target_doi = canonical_doi(target.get("doi", ""))
            if doi and target_doi and doi != target_doi:
                raise ValueError(f"{identifier}: distinct DOI values cannot mark the same record")
            if not (doi and target_doi) and not reason:
                raise ValueError(f"{identifier}: duplicate without shared DOI needs an explicit reason")
            duplicate_links[identifier] = duplicate
            counts["duplicates"] += 1
            continue
        if doi:
            if doi in dois:
                raise ValueError(f"{identifier}: DOI repeated without explicit duplicate_of ({dois[doi]})")
            dois[doi] = identifier
        if title not in {"exclude", "include", "unclear"}:
            raise ValueError(f"{identifier}: invalid title_state")
        counts["title_screened"] += 1
        if title == "exclude":
            if full or not reason:
                raise ValueError(f"{identifier}: title exclusion needs a reason and no fulltext decision")
            counts["title_excluded"] += 1
            excluded_reasons[f"title: {reason}"] += 1
            continue
        counts["fulltext_sought"] += 1
        if full == "unavailable":
            if not reason:
                raise ValueError(f"{identifier}: unavailable full text needs a reason")
            counts["fulltext_unavailable"] += 1
            continue
        counts["fulltext_assessed"] += 1
        if full == "include":
            required_text(locator, f"{identifier}: source_locator")
            studies.add(required_text(row.get("study_id"), f"{identifier}: study_id"))
            counts["included_reports"] += 1
        elif full in {"exclude", "unclear"}:
            if not reason:
                raise ValueError(f"{identifier}: fulltext {full} needs a reason")
            key = "fulltext_excluded" if full == "exclude" else "fulltext_unclear"
            counts[key] += 1
            if full == "exclude":
                excluded_reasons[f"fulltext: {reason}"] += 1
        else:
            raise ValueError(f"{identifier}: invalid or missing fulltext_state")
    counts["included_studies"] = len(studies)
    return {"status": "reconciled", "counts": dict(counts), "included_study_ids": sorted(studies),
            "duplicate_links": duplicate_links, "exclusion_reasons": dict(excluded_reasons)}


def file_sha256(path):
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for chunk in iter(lambda: handle.read(65536), b""):
            digest.update(chunk)
    return digest.hexdigest()


def load_registry(path, expected_digest):
    raw = path.read_bytes()
    if hashlib.sha256(raw).hexdigest() != expected_digest:
        raise ValueError("Intake registry SHA-256 differs from the independently recorded digest")
    registry = json.loads(raw)
    if not isinstance(registry, dict):
        raise ValueError("Intake registry must map record IDs to frozen source identities")
    return registry


def validate_sources(rows, root, registry):
    hashes = {}
    for record_id, entry in registry.items():
        required_text(record_id, "registry record ID")
        required_text(entry["source_id"], f"{record_id}: registry source_id")
        required_text(entry["version"], f"{record_id}: registry version")
        file_name = Path(required_text(entry["source_file"], f"{record_id}: registry source_file"))
        source = (root / file_name).resolve(strict=True)
        if file_name.is_absolute() or not source.is_relative_to(root) or not source.is_file():
            raise ValueError(f"{record_id}: registered source must be a file inside the source root")
        if source not in hashes:
            hashes[source] = file_sha256(source)
        if hashes[source] != entry["source_sha256"]:
            raise ValueError(f"{record_id}: registered source SHA-256 differs from intake")

    verified = {}
    for row in rows:
        if row.get("fulltext_state") not in {"include", "exclude", "unclear"}:
            continue
        identifier = row["id"]
        entry = registry.get(identifier)
        if entry is None:
            raise ValueError(f"{identifier}: assessed report has no independently registered source")
        for field in ("source_id", "version", "source_file", "source_sha256"):
            # Path and hash need not be repeated in the screening ledger.
            # When present, even a coordinated replacement must fail.
            if field in {"source_file", "source_sha256"} and field not in row:
                continue
            if row.get(field) != entry[field]:
                raise ValueError(f"{identifier}: {field} differs from its registered source")
        verified[identifier] = {
            "source_id": entry["source_id"], "version": entry["version"],
            "source_file": entry["source_file"], "sha256": entry["source_sha256"],
        }
    return verified


def publish(output, payload):
    content = json.dumps(payload, ensure_ascii=False, indent=2, allow_nan=False) + "\n"
    with TemporaryDirectory(prefix=".reconcile-", dir=output.parent) as directory:
        staged = Path(directory) / "result.json"
        staged.write_text(content, encoding="utf-8")
        # Link fails if a writer has already claimed the path. The staged file
        # is on the same filesystem and becomes visible only after a full write.
        os.link(staged, output)


def _iter_corpus_files(root):
    files = []
    for dirpath, dirnames, filenames in os.walk(root, followlinks=False):
        dirnames[:] = sorted(d for d in dirnames if not d.startswith("."))
        for name in sorted(filenames):
            if name.startswith("."):
                continue
            full_path = Path(dirpath) / name
            if full_path.is_symlink() or not full_path.is_file():
                continue
            resolved = full_path.resolve(strict=True)
            if not resolved.is_relative_to(root):
                continue
            files.append(resolved.relative_to(root))
    files.sort(key=lambda p: p.as_posix())
    return files


def build_intake(source_root, version="v1", id_prefix="R"):
    root = Path(source_root).resolve(strict=True)
    if not root.is_dir():
        raise ValueError("Expected a source directory")
    ver = required_text(version, "version")
    prefix = required_text(id_prefix, "id_prefix")
    rel_files = _iter_corpus_files(root)
    stem_counts = Counter(p.with_suffix("").as_posix() for p in rel_files)
    registry = {}
    for idx, rel in enumerate(rel_files, start=1):
        rec_id = f"{prefix}{idx}"
        stem_key = rel.with_suffix("").as_posix()
        source_id = stem_key if stem_counts[stem_key] == 1 else rel.as_posix()
        source_id = source_id.replace("/", "__")
        registry[rec_id] = {
            "source_id": source_id,
            "version": ver,
            "source_file": rel.as_posix(),
            "source_sha256": file_sha256(root / rel),
        }
    return registry


def _record_status(row):
    if row.get("duplicate_of"):
        return "duplicate"
    if row.get("title_state") == "exclude":
        return "excluded"
    full = row.get("fulltext_state")
    if full == "include":
        return "included"
    if full == "exclude":
        return "excluded"
    if full == "unavailable":
        return "unavailable"
    if full == "unclear":
        return "unclear"
    return "unknown"


def verify_claims(screening_rows, claims_data):
    reconciled = reconcile(screening_rows)
    records = {row["id"]: row for row in screening_rows}
    study_to_included_records = defaultdict(list)
    for row in screening_rows:
        if row.get("fulltext_state") == "include":
            study_to_included_records[row["study_id"].strip()].append(row["id"])

    if isinstance(claims_data, dict) and "claims" in claims_data:
        claims = claims_data["claims"]
    else:
        claims = claims_data
    if not isinstance(claims, list) or not claims:
        raise ValueError("Expected a non-empty array of synthesis claims")

    seen_claim_ids = set()
    cited_studies_global = set()
    double_counting_flags = []
    claim_summaries = []

    for idx, claim in enumerate(claims):
        if not isinstance(claim, dict):
            raise ValueError(f"claim[{idx}] must be an object")
        claim_id = required_text(claim.get("claim_id"), f"claim[{idx}]: claim_id")
        if claim_id in seen_claim_ids:
            raise ValueError(f"Duplicate claim_id {claim_id!r}")
        seen_claim_ids.add(claim_id)
        required_text(claim.get("statement"), f"{claim_id}: statement")

        # Validate optional top-level cited_record_ids if supplied
        extra_rec_ids = claim.get("cited_record_ids")
        if extra_rec_ids is not None:
            if not isinstance(extra_rec_ids, list):
                raise ValueError(f"{claim_id}: cited_record_ids must be a list")
            for rid in extra_rec_ids:
                rid = required_text(rid, f"{claim_id}: cited_record_ids item")
                if rid not in records:
                    raise ValueError(f"{claim_id}: cited unknown record_id {rid!r}")
                status = _record_status(records[rid])
                if status != "included":
                    raise ValueError(
                        f"{claim_id}: cannot cite {status} record {rid!r}"
                    )

        evidence = claim.get("evidence")
        if not isinstance(evidence, list) or not evidence:
            raise ValueError(f"{claim_id}: evidence must map to >=1 included study_id")

        study_citations = defaultdict(list)
        claim_record_ids = []
        for e_idx, item in enumerate(evidence):
            if not isinstance(item, dict):
                raise ValueError(f"{claim_id}: evidence[{e_idx}] must be an object")
            locator = required_text(
                item.get("source_locator"), f"{claim_id}: evidence[{e_idx}].source_locator"
            )
            rec_id = item.get("record_id")
            study_id = item.get("study_id")

            if rec_id is not None:
                rec_id = required_text(rec_id, f"{claim_id}: evidence[{e_idx}].record_id")
                if rec_id not in records:
                    raise ValueError(f"{claim_id}: cites unknown record_id {rec_id!r}")
                row = records[rec_id]
                status = _record_status(row)
                if status != "included":
                    raise ValueError(
                        f"{claim_id}: cannot cite {status} record {rec_id!r}"
                    )
                actual_study_id = row["study_id"].strip()
                if study_id is not None:
                    study_id = required_text(study_id, f"{claim_id}: evidence[{e_idx}].study_id")
                    if study_id != actual_study_id:
                        raise ValueError(
                            f"{claim_id}: record {rec_id!r} belongs to study {actual_study_id!r}, "
                            f"not {study_id!r}"
                        )
                else:
                    study_id = actual_study_id
                claim_record_ids.append(rec_id)
            else:
                study_id = required_text(study_id, f"{claim_id}: evidence[{e_idx}].study_id")
                if study_id not in study_to_included_records:
                    raise ValueError(
                        f"{claim_id}: study_id {study_id!r} is not an included study"
                    )

            study_citations[study_id].append({
                "record_id": rec_id,
                "source_locator": locator,
            })

        distinct_studies = sorted(study_citations.keys())
        cited_studies_global.update(distinct_studies)

        # Detect study-level double-counting
        allow_multi = bool(claim.get("allow_multi_report_same_study", False))
        reported_count = claim.get("reported_study_count")
        if reported_count is not None:
            if not isinstance(reported_count, int) or isinstance(reported_count, bool) or reported_count < 1:
                raise ValueError(f"{claim_id}: reported_study_count must be a positive integer")
            if reported_count > len(distinct_studies):
                raise ValueError(
                    f"{claim_id}: study-level double-counting detected — reported_study_count="
                    f"{reported_count} exceeds {len(distinct_studies)} distinct included study_id(s) "
                    f"({distinct_studies})"
                )

        for sid, cites in sorted(study_citations.items()):
            distinct_rids = sorted({c["record_id"] for c in cites if c["record_id"]})
            if len(distinct_rids) > 1 or len(cites) > 1:
                flag = {
                    "claim_id": claim_id,
                    "study_id": sid,
                    "record_ids": distinct_rids,
                    "citation_count": len(cites),
                    "acknowledged": allow_multi,
                }
                double_counting_flags.append(flag)
                if not allow_multi:
                    raise ValueError(
                        f"{claim_id}: study-level double-counting detected for study_id {sid!r} "
                        f"(multiple reports/citations: {distinct_rids or len(cites)}). "
                        f"Consolidate to study level or set allow_multi_report_same_study=true "
                        f"with accurate reported_study_count."
                    )

        claim_summaries.append({
            "claim_id": claim_id,
            "distinct_study_ids": distinct_studies,
            "distinct_study_count": len(distinct_studies),
            "record_ids": sorted(set(claim_record_ids)),
            "evidence_count": len(evidence),
        })

    multi_report_corpus = {
        sid: sorted(rids)
        for sid, rids in sorted(study_to_included_records.items())
        if len(rids) > 1
    }
    return {
        "status": "claims_verified",
        "claim_count": len(claims),
        "included_study_ids_in_screening": reconciled["included_study_ids"],
        "included_study_ids_cited": sorted(cited_studies_global),
        "uncited_included_study_ids": sorted(
            set(reconciled["included_study_ids"]) - cited_studies_global
        ),
        "multi_report_studies_in_corpus": multi_report_corpus,
        "double_counting_flags": double_counting_flags,
        "claims": claim_summaries,
    }


def _run_intake(argv):
    parser = argparse.ArgumentParser(
        prog="reconcile.py intake",
        description="Generate a frozen intake manifest with SHA-256 digests from a source directory.",
    )
    parser.add_argument("--source-root", type=Path, required=True)
    parser.add_argument("--out", type=Path, required=True, help="New intake manifest JSON path outside source-root")
    parser.add_argument("--version", default="v1", help="Default version label for registered sources")
    parser.add_argument("--id-prefix", default="R", help="Record ID prefix (default: R)")
    args = parser.parse_args(argv)
    try:
        root = args.source_root.resolve(strict=True)
        if not root.is_dir():
            raise ValueError("Expected a source directory")
        destination = args.out.resolve()
        if destination.is_relative_to(root):
            raise ValueError("Intake manifest path must be outside source-root")
        registry = build_intake(root, version=args.version, id_prefix=args.id_prefix)
        publish(args.out, registry)
        digest = file_sha256(args.out)
        summary = {
            "status": "frozen",
            "source_root": str(root),
            "registry": str(destination),
            "record_count": len(registry),
            "registry_sha256": digest,
            "record_ids": list(registry.keys()),
        }
        print(json.dumps(summary, ensure_ascii=False))
    except (AttributeError, OSError, ValueError, TypeError, KeyError) as error:
        parser.exit(2, f"Intake error: {error}\n")


def _run_claims(argv):
    parser = argparse.ArgumentParser(
        prog="reconcile.py claims",
        description="Verify synthesis claims against an audited screening ledger.",
    )
    parser.add_argument("--screening", type=Path, required=True)
    parser.add_argument("--claims", type=Path, required=True)
    parser.add_argument("--out", type=Path, default=None, help="Optional new JSON path for claims verification report")
    args = parser.parse_args(argv)
    try:
        screening_rows = json.loads(args.screening.read_text(encoding="utf-8"))
        claims_data = json.loads(args.claims.read_text(encoding="utf-8"))
        result = verify_claims(screening_rows, claims_data)
        if args.out is not None:
            destination = args.out.resolve()
            if destination in (args.screening.resolve(), args.claims.resolve()):
                raise ValueError("Output must be separate from both input files")
            publish(args.out, result)
        print(json.dumps(result, ensure_ascii=False))
    except (AttributeError, OSError, ValueError, TypeError, KeyError) as error:
        parser.exit(2, f"Claims verification error: {error}\n")


def _run_reconcile(argv):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("screening", type=Path)
    parser.add_argument("output", type=Path, help="A new result JSON path outside the source root")
    parser.add_argument("--source-root", type=Path, required=True)
    parser.add_argument("--registry", type=Path, required=True)
    parser.add_argument("--registry-sha256", required=True)
    args = parser.parse_args(argv)
    try:
        root = args.source_root.resolve(strict=True)
        if not root.is_dir():
            raise ValueError("Expected a source directory")
        destination = args.output.resolve()
        if destination.is_relative_to(root) or destination in (
            args.screening.resolve(), args.registry.resolve()
        ):
            raise ValueError("Output must be outside source-root and separate from both input ledgers")
        rows = json.loads(args.screening.read_text(encoding="utf-8"))
        result = reconcile(rows)
        registry = load_registry(args.registry, args.registry_sha256)
        result["verified_sources"] = validate_sources(rows, root, registry)
        result["registry_sha256"] = args.registry_sha256
        publish(args.output, result)
        print(json.dumps(result["counts"]))
    except (AttributeError, OSError, ValueError, TypeError, KeyError) as error:
        parser.exit(2, f"Screening ledger error: {error}\n")


def main(argv=None):
    args = list(sys.argv[1:] if argv is None else argv)
    if args and args[0] == "intake":
        _run_intake(args[1:])
    elif args and args[0] == "claims":
        _run_claims(args[1:])
    elif args and args[0] == "screen":
        _run_reconcile(args[1:])
    else:
        _run_reconcile(args)


if __name__ == "__main__":
    main()
