"""Freeze a prior list, then replay a documented local catalogue log with literal matching."""

import argparse, ast, csv, io, json, os, sys, tempfile, textwrap, xml.etree.ElementTree as ET
from pathlib import Path
from first_evidence import choices, publish_once
from replay_core import prepare_reference, findings, require, evidence

COLUMNS = (
    "ref",
    "doi",
    "baseline",
    "expanded",
    "after_targeted",
    "first_query",
    "baseline_reason",
    "evidence",
)


def portable(spec, registry, pins):
    # Include only audited local source. Only query settings and input checksums
    # go into the reader. No selected answers, extracted rows or external code.
    here = Path(__file__).resolve().parent

    def collect(name, trim=None):
        data = (here / (name + ".py")).read_text("utf-8")
        if trim:
            require(data.count(trim) == 1, "reader boundary changed")
            data = data.partition(trim)[0]
        remove = {
            "coverage",
            "local_declarations",
            "tabular_reference",
            "first_evidence",
        }
        lines = data.splitlines(keepends=True)
        for node in ast.parse(data).body:
            if isinstance(node, ast.ImportFrom) and node.module in remove:
                for n in range(node.lineno - 1, node.end_lineno):
                    lines[n] = ""
        return "".join(lines)

    table = collect("tabular_reference")
    text = "\n\n".join(
        [
            '"""Portable offline reader. Run with Python 3.9+ and the original input directory."""',
            collect("coverage", "def normalized("),
            collect("local_declarations"),
            "def _table_code():\n"
            + textwrap.indent(table, "    ")
            + "\n    return tabular_rows\ntabular_rows=_table_code()",
            collect("first_evidence", "def publish_once("),
            collect("replay_core"),
            "import sys\nSETTINGS="
            + repr(json.dumps(spec, ensure_ascii=True, sort_keys=True)),
            "INPUT_DIGESTS=" + repr(pins),
            "REFERENCE_DIGEST=" + repr(registry),
            """if __name__=='__main__':
    if len(sys.argv)!=2:raise SystemExit('usage: replay.py INPUT_DIRECTORY')
    root=Path(sys.argv[1]).resolve(strict=True)
    options=json.loads(SETTINGS)
    frozen,log,case,manifest=prepare_reference(root,options)
    require(frozen['reference_sha256']==REFERENCE_DIGEST,'reference drift')
    result,table=findings(root,options,frozen,log,case,manifest)
    require(result['sources']==INPUT_DIGESTS,'source drift')
    print(json.dumps(result,ensure_ascii=False,sort_keys=True,allow_nan=False))""",
        ]
    )
    compile(text, "replay.py", "exec")
    return text + "\n"


def render(d):
    title = "# Local retrieval audit · " + d["case_id"]
    lines = [
        title,
        "Status " + d["status"] + ". " + d["ranking_rule"],
        d["nominal_basis"]
        + ". Unlocated registrations outside this scope remain unquantified."
        if d["unlocated_population_size"] is None
        else d["nominal_basis"] + ".",
        "We normalized DOI links and matched identifiers without regard to case. Raw counts retain duplicates and works outside the fixed list. "
        "Unverified names do not acquire an identifier by similarity. Each later hit only counts as new when the DOI was not previously observed.",
        "## Coverage",
    ]
    for stage, x in d["coverage"].items():
        lines.append(
            stage
            + " — auditable "
            + str(x["auditable_ratio"] or "undefined")
            + " · listed "
            + str(x["nominal_ratio"] or "unknown")
            + " · auditable misses "
            + str(x["auditable_misses"])
        )
    lines.append("## Observed order")
    for q in d["query_log"]:
        line = (
            "**"
            + q["id"]
            + "** "
            + q["state"]
            + " · "
            + q["source"]
            + " / "
            + q["snapshot"]
            + " / "
            + q["field"]
            + " · "
            + q["location"]
        )
        if q["rows"] is None:
            line += " · unknown counts. " + q.get("reason", "")
        else:
            line += (
                " · raw "
                + str(q["raw_result_count"])
                + ", distinct "
                + str(q["distinct_work_count"])
                + ", new "
                + str(q["new_reference_hit_count"])
                + " "
                + ", ".join(q["new_references"])
            )
            if q["stage"] == "targeted" and not q["new_references"]:
                line += " · " + (
                    "already observed"
                    if q["matched_refs"]
                    else "no verified reference match"
                )
            for x in q["rows"]:
                line += (
                    "\n- "
                    + (x["ref"] or "out of scope")
                    + " · "
                    + x["doi"]
                    + " · "
                    + x["evidence"]
                )
        lines.append(line)
    lines += ["## Reference evidence", "Hit order: " + ", ".join(d["ranking"])]
    for ref in d["reference_rows"]:
        lines.append(
            ref["ref"]
            + " · "
            + (ref["title"] or "untitled")
            + " · "
            + (ref["doi"] or "unresolved")
            + " · "
            + ref["reference_evidence"]
            + "\n\n"
            + ref["reason"]
            + ". First recovery or baseline hit: "
            + (ref["first_query"] or "none verified")
            + ". "
            + " ".join(a["query"] + " @ " + a["at"] for a in ref["observations"])
        )
    lines += [
        "## Alternatives kept out of the observed totals",
        "Single changes isolate one restriction. A multi-change comparison is a joint diagnostic and cannot establish a single cause. "
        "A different source can have different records. Changing the field only isolates the field on the same source, snapshot and time window.",
    ]
    for row in d["import_exceptions"]:
        lines.append(
            "Not searchable at "
            + row["snapshot"]
            + " / "
            + row["source"]
            + " · "
            + row["file"]
            + " · "
            + row["evidence"]
            + ". Later import cannot supply an observation for an earlier query."
        )
    for a in d["counterfactuals"]:
        text = "drop " + ", ".join(a["drop"]) if a["drop"] else ""
        text += " ".join(k + "=" + v for k, v in a["set"].items())
        lines.append(
            a["base_query"]
            + " · "
            + a["kind"]
            + " · "
            + text
            + " · references "
            + (", ".join(a["matched_refs"]) or "none")
            + " · "
            + " ".join(i["at"] for i in a["rows"])
        )
    lines += [
        "## Stop and limits",
        d["stopping_rule"],
        *d["limitations"],
        "From another directory, use Python 3.9+ to run the supplied replay.py with the absolute input directory. The JSON on stdout reads only the original files.",
    ]
    return "\n\n".join(lines) + "\n"


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("case", type=Path)
    p.add_argument("reference")
    p.add_argument("output", type=Path)
    select = p.add_mutually_exclusive_group(required=True)
    select.add_argument("--all-entries", action="store_true")
    select.add_argument("--where", action="append", type=choices, default=[])
    p.add_argument("--id-prefix")
    p.add_argument("--manifest")
    p.add_argument("--expected-unresolved-from", dest="expected")
    p.add_argument("--unresolved-where", type=choices, dest="unresolved")
    p.add_argument(
        "--nominal-listed",
        action="store_true",
        help="the independently listed set defines the nominal scope",
    )
    p.add_argument("--compare-source")
    p.add_argument("--compare-snapshot")
    p.add_argument("--compare-fields", action="store_true")
    p.add_argument(
        "--literal-local-log",
        action="store_true",
        required=True,
        help="affirm the documented offline replay semantics",
    )
    args = p.parse_args()
    root = args.case.parent.resolve(strict=True)
    out = args.output.resolve(strict=True)
    require(
        not out.is_relative_to(root)
        and out.is_dir()
        and not args.output.is_symlink()
        and not any(out.iterdir()),
        "use a fresh output folder outside inputs",
    )
    require(
        not args.unresolved or args.expected,
        "locate unresolved registration instructions",
    )
    spec = vars(args).copy()
    spec["case"] = args.case.name
    spec.pop("output")
    frozen, log, case, manifest = prepare_reference(root, spec)
    required = case["output_contract"]
    require(
        set(required["required_files"])
        == {"coverage.csv", "report.md", "replay.py", "result.json"}
        and tuple(required["csv_header"]) == COLUMNS,
        "different delivery schema, use first_evidence and a separate export",
    )
    frozen["pending_required_fields"] = [
        k for k in required["required_fields"] if k not in frozen
    ]
    publish_once(out, frozen)
    seed = (out / "result.json").read_bytes()
    result, table = findings(root, spec, frozen, log, case, manifest)
    require(
        set(required["required_fields"]) <= result.keys(),
        "check additional delivery fields",
    )
    data = io.StringIO(newline="")
    writer = csv.DictWriter(data, fieldnames=COLUMNS)
    writer.writeheader()
    writer.writerows(table)
    deliver = {
        "coverage.csv": data.getvalue(),
        "report.md": render(result),
        "replay.py": portable(spec, frozen["reference_sha256"], result["sources"]),
        "result.json": json.dumps(result, indent=2, ensure_ascii=False, allow_nan=False)
        + "\n",
    }
    with tempfile.TemporaryDirectory(dir=out) as scratch:
        stage = Path(scratch)
        for name, text in deliver.items():
            (stage / name).write_bytes(text.encode("utf8"))
        for name in result["files"]:
            os.link(stage / name, out / name)
        require(
            not (out / "result.json").is_symlink()
            and (out / "result.json").read_bytes() == seed,
            "checkpoint changed",
        )
        os.replace(stage / "result.json", out / "result.json")
    print(result["status"], result["coverage"], file=sys.stderr)


if __name__ == "__main__":
    try:
        main()
    except (
        OSError,
        TypeError,
        KeyError,
        ValueError,
        IndexError,
        ET.ParseError,
        csv.Error,
    ) as exc:
        raise SystemExit(
            "Replay incomplete. Inspect the original case and any first checkpoint: "
            + str(exc)
        )
