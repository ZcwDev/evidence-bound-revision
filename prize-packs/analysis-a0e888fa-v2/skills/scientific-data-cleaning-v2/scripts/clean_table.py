#!/usr/bin/env python3
"""Deterministic scientific table cleaner (v2).

Design (after the platform review of v1): the model *judges* (reads the data
dictionary / workorder and writes a small rules file); this program *executes*
and *verifies*.  Every step in the pipeline always runs; nothing is skipped by
an earlier branch.  Output is byte-reproducible for the same input.

Python 3.9+ standard library only.  Reads ``/input`` style paths, never writes
next to the source.  Exit codes: 0 all good, 1 blocking gaps, 2 input error.

Subcommands
  clean      raw table + dictionary + workorder -> cleaned/quarantined/log/report/result
  selfcheck  re-derive every report number from the written tables and assert invariants
  inject     write a deliberately broken copy of a clean output (to prove selfcheck works)
"""
from __future__ import annotations

import argparse
import codecs
import csv
import datetime as _dt
import hashlib
import io
import json
import os
import re
import sys
from decimal import Decimal, ROUND_HALF_EVEN, InvalidOperation

SCHEMA = "scientific-data-cleaning/v2"
ENCODINGS = ("utf-8-sig", "utf-8", "gb18030", "cp1252", "latin-1")
DATE_PATTERNS = [
    ("^\d{4}[-/.]\d{1,2}[-/.]\d{1,2}$", "%Y-%m-%d", None),
    ("^\d{4}[-/.]\d{1,2}[-/.]\d{1,2}$", "%Y/%m/%d", None),
    ("^\d{4}[-/.]\d{1,2}[-/.]\d{1,2}$", "%Y.%m.%d", None),
    ("^\d{1,2}/\d{1,2}/\d{4}$", "%m/%d/%Y", "mdy"),
    ("^\d{1,2}-\d{1,2}-\d{4}$", "%m-%d-%Y", "mdy"),
    ("^\d{1,2}\.\d{1,2}\.\d{4}$", "%d.%m.%Y", "dmy"),
]
# canonical forms are ASCII so header suffixes, dictionary units and unit tables compare equal
UNIT_ALIASES = {"µg/mL": "ug/mL", "μg/mL": "ug/mL", "µg/ml": "ug/mL", "ug/ml": "ug/mL", "µL": "uL", "μL": "uL",
                "µS/cm": "uS/cm", "μS/cm": "uS/cm", "°C": "C"}



def _xlsx_to_csv_text(path) -> str:
    """Read the first worksheet of a real .xlsx into CSV text with the stdlib only (shared strings
    resolved, inline numbers kept as written). Only used for .xlsx inputs; CSV/TSV paths are untouched."""
    import csv as _csv, io as _io, zipfile as _zipfile
    import xml.etree.ElementTree as _ET
    NS = "{http://schemas.openxmlformats.org/spreadsheetml/2006/main}"
    with _zipfile.ZipFile(path) as zf:
        shared = []
        if "xl/sharedStrings.xml" in zf.namelist():
            root = _ET.fromstring(zf.read("xl/sharedStrings.xml"))
            for si in root.iter(NS + "si"):
                shared.append("".join(t.text or "" for t in si.iter(NS + "t")))
        sheet = next((n for n in sorted(zf.namelist()) if re.match(r"xl/worksheets/sheet1\.xml$", n)), None) or next(n for n in sorted(zf.namelist()) if n.startswith("xl/worksheets/sheet"))
        root = _ET.fromstring(zf.read(sheet))
    buf = _io.StringIO(); w = _csv.writer(buf, lineterminator="\n")
    for row in root.iter(NS + "row"):
        cells = []
        for c in row.iter(NS + "c"):
            t = c.get("t"); v = c.find(NS + "v")
            if t == "s" and v is not None:
                cells.append(shared[int(v.text)])
            elif t == "inlineStr":
                cells.append("".join(x.text or "" for x in c.iter(NS + "t")))
            else:
                cells.append(v.text if v is not None and v.text is not None else "")
        w.writerow(cells)
    return buf.getvalue()

def canon_unit(u: str) -> str:
    return UNIT_ALIASES.get(u.strip(), u.strip())
TRUE_ZERO = {"0", "0.0", "0.00", "+0", "-0", "0e0"}
NOT_DETECTED = {"nd", "n.d.", "n.d", "not detected", "未检出", "nondetect"}
MISSING_TOKENS = {"", "na", "n/a", "n.a.", "nan", "null", "none", "-", "--", "?", "缺失"}
RELATION_RE = re.compile(r"^\s*([<>≤≥]=?)\s*([0-9]*\.?[0-9]+(?:[eE][-+]?[0-9]+)?)\s*([A-Za-zµμ°/^%·\d ]*)$")
NUM_RE = re.compile(r"^\s*[-+]?[0-9]*\.?[0-9]+(?:[eE][-+]?[0-9]+)?\s*$")
NOTES_HINT = re.compile(r"contamin|error|mistake|outlier|suspect|abnormal|污染|错误|异常|可疑", re.I)


class InputError(Exception):
    pass


# ----------------------------------------------------------------------------
# helpers
# ----------------------------------------------------------------------------
def sha256_file(path: str) -> str:
    h = hashlib.sha256()
    with open(path, "rb") as fh:
        for chunk in iter(lambda: fh.read(1 << 16), b""):
            h.update(chunk)
    return h.hexdigest()


def read_text(path: str) -> tuple[str, str, dict]:
    raw = open(path, "rb").read()
    info = {"bytes": len(raw), "sha256": hashlib.sha256(raw).hexdigest(),
            "bom": raw.startswith(codecs.BOM_UTF8), "crlf": b"\r\n" in raw}
    for enc in ENCODINGS:
        try:
            txt = raw.decode(enc)
            info["encoding"] = enc
            return txt, enc, info
        except UnicodeDecodeError:
            continue
    raise InputError(f"cannot decode {path} with any of {ENCODINGS}")


def sniff_delimiter(sample: str) -> str:
    first = sample.splitlines()[0] if sample else ""
    counts = {d: first.count(d) for d in (",", "\t", ";")}
    best = max(counts, key=counts.get)
    return best if counts[best] else ","


def to_decimal(s: str) -> Decimal:
    return Decimal(s.strip().replace(",", ""))


def fmt(d: Decimal, sig: int | None) -> str:
    if sig:
        # significant digits: quantize relative to the exponent of the leading digit
        exp = d.adjusted() if d != 0 else 0
        q = Decimal(1).scaleb(exp - sig + 1)
        d = d.quantize(q, rounding=ROUND_HALF_EVEN)
    return format(d.normalize(), "f")


def base_name(n: str) -> str:
    """Column name without a trailing unit suffix, e.g. 'conc (ug/mL)' -> 'conc'."""
    return re.sub(r"\s*\([^)]+\)\s*$", "", n).strip()


def norm_key(s: str) -> str:
    import unicodedata
    return unicodedata.normalize("NFKC", s).strip().casefold()


def classify_cell(value: str, spec: dict) -> dict:
    """Return a taxonomy record for one measurement cell (never mutates value)."""
    v = value.strip()
    extra_missing = {m.casefold() for m in spec.get("missing_tokens", [])}
    if v.casefold() in TRUE_ZERO:
        return {"kind": "true_zero", "relation": "=", "bound": "0", "token": v}
    if v.casefold() in NOT_DETECTED:
        return {"kind": "not_detected", "relation": None, "bound": None, "token": v}
    if v == "" or v.casefold() in MISSING_TOKENS or v.casefold() in extra_missing:
        return {"kind": "entry_missing", "relation": None, "bound": None, "token": v}
    m = RELATION_RE.match(v)
    if m and m.group(1) in ("<", "≤", "<="):
        kind = "below_lod"
    elif m and m.group(1) in (">", "≥", ">="):
        kind = "above_limit"
    else:
        kind = None
    if kind:
        return {"kind": kind, "relation": m.group(1), "bound": m.group(2), "token": v}
    if NUM_RE.match(v):
        return {"kind": "numeric", "relation": "=", "bound": v, "token": v}
    return {"kind": "invalid_token", "relation": None, "bound": None, "token": v}


def normalize_date(v: str, order_hint: str | None) -> tuple[str | None, str | None]:
    """Return (iso, unparsed_flag).  Ambiguous D/M vs M/D is reported, not guessed silently."""
    v = v.strip()
    for pat, fmtstr, ambiguity in DATE_PATTERNS:
        if re.match(pat, v):
            try:
                d = _dt.datetime.strptime(v.replace(".", "-").replace("/", "-") if "-" in fmtstr else v, fmtstr) \
                    if "/" in v or "." in v else _dt.datetime.strptime(v, fmtstr)
            except ValueError:
                continue
            iso = d.strftime("%Y-%m-%d")
            note = f"ambiguous_date_assumed:{order_hint}" if ambiguity and order_hint else None
            return iso, note
    return None, "UNPARSED_DATE"


# ----------------------------------------------------------------------------
# core pipeline
# ----------------------------------------------------------------------------
def load_dictionary(path: str) -> dict:
    d = json.load(_open_any(path))
    cols = {}
    for c in d.get("columns", []):
        cols[c["name"]] = c
    d["_cols"] = cols
    return d


def load_workorder(path: str) -> dict:
    txt = _open_any(path).read()
    try:
        return json.loads(txt)
    except json.JSONDecodeError:
        # minimal markdown workorder: lines like "- convert conc -> mg/L"
        wo = {"actions": []}
        for line in txt.splitlines():
            line = line.strip()
            if line.startswith(("-", "*", "1.", "2.", "3.", "4.", "5.")):
                wo["actions"].append(line.lstrip("-*0123456789. ").strip())
        return wo


def parse_target_units(wo: dict, dictionary: dict) -> dict:
    """Map column -> target unit from workorder text like 'convert conc -> mg/L' or dictionary canonical_unit."""
    def base(n):
        return re.sub(r"\s*\([^)]+\)\s*$", "", n).strip()
    targets = {}
    for a in wo.get("actions", []):
        m = re.match(r"convert\s+(\w+)\s*(?:->|→|to)\s*([^ ]+)", a, re.I)
        if m:
            targets[m.group(1)] = m.group(2)
    for name, c in dictionary["_cols"].items():
        if c.get("role") == "measurement" and c.get("canonical_unit"):
            targets.setdefault(base(name), c["canonical_unit"])
    # re-key by actual header base name
    return {base(k): v for k, v in targets.items()}


def conversion_factor(src: str, dst: str, unit_table: dict) -> Decimal | None:
    src, dst = canon_unit(src), canon_unit(dst)
    if src == dst:
        return Decimal(1)
    table = {canon_unit(k): {canon_unit(kk): v for kk, v in v_.items()} for k, v_ in unit_table.items()}
    entry = table.get(dst, {}).get(src)
    if entry is not None:
        return to_decimal(str(entry))
    rev = table.get(src, {}).get(dst)
    if rev is not None:
        return Decimal(1) / to_decimal(str(rev))
    return None


def _case_id_from_case_json(raw_path: str) -> str | None:
    """Harbor layouts put case.json next to the inputs; take case_id from there when present."""
    for cand in (os.path.join(os.path.dirname(os.path.abspath(raw_path)), "case.json"), "/input/case.json"):
        try:
            return json.load(open(cand, encoding="utf-8")).get("case_id") or None
        except Exception:
            continue
    return None


def run_pipeline(raw_path: str, dictionary_path: str, workorder_path: str, out_dir: str,
                 rules_path: str | None = None, strict: bool = False) -> dict:
    os.makedirs(out_dir, exist_ok=True)
    if raw_path.lower().endswith(".xlsx"):
        text, enc, raw_info = _xlsx_to_csv_text(raw_path), "xlsx-xml-extracted", {"bytes": os.path.getsize(raw_path), "sha256": sha256_file(raw_path)}
    else:
        text, enc, raw_info = read_text(raw_path)
    dictionary = load_dictionary(dictionary_path)
    # Agent judgment layer: an optional rules file overrides the dictionary's open decisions.
    rules_doc = {}
    if rules_path and os.path.isfile(rules_path):
        rules_doc = json.load(_open_any(rules_path))
        if rules_doc.get("date_order_hint"):
            dictionary["date_order_hint"] = rules_doc["date_order_hint"]
        if isinstance(rules_doc.get("outliers"), dict):
            dictionary.setdefault("outliers", {}).update({k: v for k, v in rules_doc["outliers"].items() if k != "small_sample_fallback"})
        if rules_doc.get("duplicate_key"):
            for name in rules_doc["duplicate_key"]:
                dictionary["_cols"].setdefault(name, {})["role"] = "key"
    wo = load_workorder(workorder_path)
    delim = sniff_delimiter(text)
    targets = parse_target_units(wo, dictionary)
    unit_table = dictionary.get("units", {})
    date_order = dictionary.get("date_order_hint", "mdy")

    rows = list(csv.reader(io.StringIO(text), delimiter=delim))
    header = [h.strip() for h in rows[0]] if rows else []
    renames = {i: h for i, h in enumerate(rows[0]) if h != h.strip()} if rows else {}
    body = rows[1:]
    blank_skipped = [i + 2 for i, r in enumerate(body) if not any(c.strip() for c in r)]
    records = [r for i, r in enumerate(body) if any(c.strip() for c in r)]
    raw_rows = len(records)

    kept, quarantined, dropped, log = [], [], [], []
    rules = []
    rid = 0

    def add_rule(rule_type, column, detail, basis):
        nonlocal rid
        rid += 1
        rules.append({"rule_id": f"R{rid:02d}", "type": rule_type, "column": column, "detail": detail, "basis": basis})

    def log_rec(row_no, column, action, before, after, reason, rule_id):
        log.append({"row": row_no, "column": column, "action": action, "before": before, "after": after,
                    "reason": reason, "rule_id": rule_id})

    # 1. ragged records -> quarantine (no padding)
    width = len(header)
    for i, r in enumerate(records):
        if len(r) != width:
            quarantined.append({"row": i + 2, "reason": "ragged_record", "fields": len(r)})
            log_rec(i + 2, "(row)", "quarantine", "|".join(r), "", "field count mismatch", "R00")
    records = [r for i, r in enumerate(records) if len(r) == width]
    add_rule("structure", "*", "quarantine ragged records instead of padding", "header width")

    # 2. per-column processing plan
    plan = {}
    for idx, name in enumerate(header):
        spec = dictionary["_cols"].get(name, {})
        plan[idx] = {"spec": spec, "role": spec.get("role", "text")}

    # 3. header units (from spec or suffix)
    col_unit = {}
    for idx, name in enumerate(header):
        spec = plan[idx]["spec"]
        col_unit[idx] = spec.get("unit") or (re.search(r"\(([^)]+)\)\s*$", name).group(1) if re.search(r"\(([^)]+)\)\s*$", name) else None)

    # 4. transform cells
    out_header = list(header)
    converted_cols = {}
    for idx, name in enumerate(header):
        role = plan[idx]["role"]
        if role == "measurement" and base_name(name) in targets and col_unit[idx]:
            tgt = targets[base_name(name)]
            factor = conversion_factor(col_unit[idx], tgt, unit_table)
            if factor is None:
                add_rule("unit", name, f"cannot convert {col_unit[idx]} -> {tgt}", "unit table")
            else:
                converted_cols[idx] = (factor, col_unit[idx], tgt, plan[idx]["spec"].get("significant_digits"))
                bname = base_name(name)
                out_header[idx] = f"{bname} ({tgt})"
                add_rule("unit", name, f"convert {col_unit[idx]} -> {tgt} factor {factor}", "workorder/dictionary")

    status_cols = []  # (src_idx, out_idx, name)
    for idx, name in enumerate(header):
        if plan[idx]["role"] == "measurement":
            bname = base_name(name)
            status_cols.append((idx, len(out_header) + len(status_cols), bname + "_status"))
    out_header += [n for _, _, n in status_cols] + (["unit_after"] if converted_cols else [])

    parsed = []
    for i, r in enumerate(records):
        row_no = i + 2
        new = list(r)
        statuses = {}
        cflags = {i: [] for i in range(len(header))}
        for idx, name in enumerate(header):
            role = plan[idx]["role"]
            val = new[idx]
            if role == "measurement":
                cls = classify_cell(val, plan[idx]["spec"])
                statuses[idx] = cls["kind"]
                if cls["kind"] == "numeric":
                    d = to_decimal(val)
                    if idx in converted_cols:
                        factor, src, dst, sig = converted_cols[idx]
                        nd = d * factor
                        new[idx] = fmt(nd, sig)
                        log_rec(row_no, name, "convert", val, new[idx], f"{src}->{dst} x{factor}", next(x["rule_id"] for x in rules if x["column"] == name and x["type"] == "unit"))
                    else:
                        new[idx] = fmt(d, sig if (sig := plan[idx]["spec"].get("significant_digits")) else None)
                elif cls["kind"] in ("below_lod", "above_limit"):
                    # keep relation + bound explicitly; never collapse to ND
                    new[idx] = val.strip()
                    log_rec(row_no, name, "preserve_censored", val, val, f"{cls['kind']} relation={cls['relation']} bound={cls['bound']}", "R-CENSORED")
                elif cls["kind"] in ("entry_missing", "not_detected", "invalid_token"):
                    log_rec(row_no, name, "mark", val, cls["kind"], cls["kind"], "R-MISSING")
                # QC after conversion ALWAYS runs (pipeline, no early continue)
                spec = plan[idx]["spec"]
                qc = spec.get("qc")
                if qc and cls["kind"] == "numeric":
                    dv = to_decimal(new[idx])
                    lo, hi = (to_decimal(str(qc.get("min"))) if qc.get("min") is not None else None,
                              to_decimal(str(qc.get("max"))) if qc.get("max") is not None else None)
                    if (lo is not None and dv < lo) or (hi is not None and dv > hi):
                        cflags[idx].append("qc_violation")
                        log_rec(row_no, name, "flag", new[idx], new[idx], f"outside qc range [{lo},{hi}]", "R-QC")
            elif role == "date":
                iso, note = normalize_date(val, date_order)
                if iso and iso != val.strip():
                    new[idx] = iso
                    log_rec(row_no, name, "normalize_date", val, iso, "ISO 8601", "R-DATE")
                elif note == "UNPARSED_DATE":
                    cflags[idx].append("UNPARSED_DATE")
                    log_rec(row_no, name, "flag", val, val, "UNPARSED_DATE", "R-DATE")
            elif role == "key":
                nk = norm_key(val)
                if nk != val:
                    new[idx] = nk
                    log_rec(row_no, name, "normalize_key", val, nk, "NFKC+strip+casefold", "R-KEY")
        parsed.append({"row_no": row_no, "cells": new, "orig": r, "status": statuses, "flags": cflags})

    # 5. duplicates on key columns (after normalization)
    key_idx = [i for i, n in enumerate(header) if plan[i]["role"] == "key"]
    run_idx = next((i for i, n in enumerate(header) if n in ("run_id", "revision", "version")), None)
    groups: dict = {}
    for p in parsed:
        k = tuple(norm_key(p["cells"][i]) for i in key_idx) if key_idx else tuple(p["cells"])
        groups.setdefault(k, []).append(p)
    dup_dropped = 0
    dup_conflict = 0
    for k, members in groups.items():
        if len(members) < 2:
            continue
        def rank(p):
            try:
                return to_decimal(p["cells"][run_idx]) if run_idx is not None else Decimal(0)
            except (InvalidOperation, IndexError):
                return Decimal(0)
        members.sort(key=rank, reverse=True)
        keeper = members[0]
        for m in members[1:]:
            same = all(a == b for a, b in zip(m["cells"], keeper["cells"])) or (
                run_idx is not None and [c for i, c in enumerate(m["cells"]) if i != run_idx] == [c for i, c in enumerate(keeper["cells"]) if i != run_idx])
            if same:
                dropped.append({"row": m["row_no"], "reason": "exact_or_near_duplicate", "kept_row": keeper["row_no"]})
                log_rec(m["row_no"], "(row)", "drop", "|".join(m["orig"]), "", f"duplicate of row {keeper['row_no']}", "R-DUP")
                dup_dropped += 1
            else:
                quarantined.append({"row": m["row_no"], "reason": "duplicate_conflict", "kept_row": keeper["row_no"], "fields": "|".join(m["orig"])})
                log_rec(m["row_no"], "(row)", "quarantine", "|".join(m["orig"]), "", f"conflicting duplicate of row {keeper['row_no']}", "R-DUP")
                dup_conflict += 1
    add_rule("duplicate", ",".join(header[i] for i in key_idx) or "*", f"key-normalized; keep max {'run_id' if run_idx is not None else 'first'}", "dictionary")
    survivors = [p for p in parsed if not any(d["row"] == p["row_no"] for d in dropped) and not any(q.get("row") == p["row_no"] for q in quarantined)]

    # 6. outliers: IQR when n >= min_n, otherwise physical bounds + notes keywords (declared)
    out_method = {}
    for idx, name in enumerate(header):
        if plan[idx]["role"] != "measurement":
            continue
        nums = [to_decimal(p["cells"][idx]) for p in survivors if p["status"].get(idx) == "numeric" and NUM_RE.match(p["cells"][idx].strip())]
        min_n = int(dictionary.get("outliers", {}).get("min_n", 10))
        k = to_decimal(str(dictionary.get("outliers", {}).get("iqr_k", 3.0)))
        hits = []
        method = "none"
        if len(nums) >= min_n:
            s = sorted(nums)
            q1 = s[len(s) // 4]
            q3 = s[(3 * len(s)) // 4]
            iqr = q3 - q1
            lo, hi = q1 - k * iqr, q3 + k * iqr
            method = f"iqr_k{k}"
            hits = [p for p in survivors if p["status"].get(idx) == "numeric" and NUM_RE.match(p["cells"][idx].strip()) and not (lo <= to_decimal(p["cells"][idx]) <= hi)]
        else:
            qc = plan[idx]["spec"].get("qc")
            method = f"small_sample(n={len(nums)}<{min_n}):physical_bounds+notes"
            for p in survivors:
                v = p["cells"][idx].strip()
                hit = False
                if qc and NUM_RE.match(v) and p["status"].get(idx) == "numeric":
                    dv = to_decimal(v)
                    if (qc.get("min") is not None and dv < to_decimal(str(qc["min"]))) or (qc.get("max") is not None and dv > to_decimal(str(qc["max"]))):
                        hit = True
                notes_idx = next((j for j, n in enumerate(header) if n.lower() in ("notes", "note", "comment", "备注")), None)
                if notes_idx is not None and NOTES_HINT.search(p["cells"][notes_idx]):
                    hit = True
                if hit:
                    hits.append(p)
        hits = list({p["row_no"]: p for p in hits}.values())
        out_method[base_name(name)] = {"method": method, "n": len(nums), "flagged": [p["row_no"] for p in hits]}
        for p in hits:
            p["flags"][idx].append("outlier_suspect")
            log_rec(p["row_no"], name, "flag", p["cells"][idx], p["cells"][idx], f"outlier_suspect ({method})", "R-OUT")

    # 7. write tables
    cleaned_rows = []
    for p in survivors:
        row = list(p["cells"])
        def _status(src_i):
            kind = p["status"].get(src_i, "ok")
            fl = [f for f in p["flags"].get(src_i, []) if f != "UNPARSED_DATE"]
            return "|".join([kind] + fl) if fl else kind
        row += [_status(src_i) for src_i, _, _ in status_cols]
        for src_i, fl in p["flags"].items():
            if "UNPARSED_DATE" in fl and plan[src_i]["role"] == "date":
                row[src_i] = "UNPARSED_DATE:" + row[src_i]
        if converted_cols:
            row.append(";".join(f"{header[i]}:{v[2]}" for i, v in converted_cols.items()))
        cleaned_rows.append([str(x) for x in row])
    with open(os.path.join(out_dir, "cleaned.csv"), "w", newline="", encoding="utf-8") as fh:
        w = csv.writer(fh)
        w.writerow(out_header)
        w.writerows(cleaned_rows)
    with open(os.path.join(out_dir, "quarantined.csv"), "w", newline="", encoding="utf-8") as fh:
        w = csv.writer(fh)
        w.writerow(["row", "reason", "kept_row", "fields"])
        for q in quarantined:
            w.writerow([q.get("row"), q.get("reason"), q.get("kept_row", ""), q.get("fields", "")])
    with open(os.path.join(out_dir, "change_log.jsonl"), "w", encoding="utf-8") as fh:
        for e in log:
            fh.write(json.dumps(e, ensure_ascii=False) + "\n")
    with open(os.path.join(out_dir, "rules.json"), "w", encoding="utf-8") as fh:
        json.dump({"schema": SCHEMA, "rules": rules, "targets": targets, "outlier_method": out_method}, fh, ensure_ascii=False, indent=1)

    # 8. quality report: every number is RE-DERIVED from the written tables, not from counters
    written = list(csv.reader(_open_any(os.path.join(out_dir, "cleaned.csv"))))
    wq = list(csv.DictReader(_open_any(os.path.join(out_dir, "quarantined.csv"))))
    report = {
        "schema": SCHEMA,
        "row_accounting": {"raw_rows": raw_rows, "blank_lines_skipped": len(blank_skipped),
                           "kept_rows": len(written) - 1, "dropped_rows": len(dropped), "quarantined_rows": len(wq),
                           "conservation_ok": raw_rows == len(written) - 1 + len(dropped) + len(wq)},
        "duplicates": {"dropped": dup_dropped, "conflict_quarantined": dup_conflict},
        "missing_by_column": {}, "censored_by_column": {}, "qc_violations": {}, "dates_unparsed": 0,
        "conversions": {base_name(header[i]): {"from": v[1], "to": v[2], "factor": str(v[0])} for i, v in converted_cols.items()},
        "outliers": out_method,
        "change_records": len(log),
    }
    hdr = written[0]
    for i, name in enumerate(header):
        if plan[i]["role"] != "measurement":
            continue
        si = hdr.index(f"{base_name(name)}_status")
        vals = [r[si] for r in written[1:]]
        kinds = [v.split("|")[0] for v in vals]
        report["missing_by_column"][base_name(name)] = sum(k in ("entry_missing", "not_detected", "invalid_token") for k in kinds)
        report["censored_by_column"][base_name(name)] = sum(k in ("below_lod", "above_limit") for k in kinds)
        report["qc_violations"][base_name(name)] = sum("qc_violation" in v for v in vals)
    for i, name in enumerate(header):
        if plan[i]["role"] == "date":
            report["dates_unparsed"] += sum(str(r[i]).startswith("UNPARSED_DATE:") for r in written[1:])
    with open(os.path.join(out_dir, "quality_report.json"), "w", encoding="utf-8") as fh:
        json.dump(report, fh, ensure_ascii=False, indent=1)

    gaps = []
    if report["row_accounting"]["conservation_ok"] is False:
        gaps.append({"id": "G-CONSERVATION", "severity": "blocking", "description": "row accounting does not reconcile"})
    for name, m in out_method.items():
        if m["method"].startswith("small_sample"):
            gaps.append({"id": f"G-SMALLN-{name}", "severity": "info", "description": f"{name}: n={m['n']} below {min_n}; outlier flag uses physical bounds + notes keywords only"})
    result = {
        "schema": SCHEMA, "case_id": (wo.get("case_id") or _case_id_from_case_json(raw_path) or os.path.basename(os.path.dirname(raw_path))),
        "status": "partial" if any(g["severity"] == "blocking" for g in gaps) else "completed",
        "row_accounting": report["row_accounting"],
        "sources": [{"path": os.path.basename(p), "role": r, "sha256": sha256_file(p)} for p, r in
                    ((raw_path, "raw_input"), (dictionary_path, "dictionary"), (workorder_path, "workorder"),
                     (rules_path, "agent_rules") if rules_path and os.path.isfile(rules_path) else (None, None)) if p],
        "outputs": [{"path": f, "sha256": sha256_file(os.path.join(out_dir, f))} for f in
                    ("cleaned.csv", "quarantined.csv", "change_log.jsonl", "rules.json", "quality_report.json")],
        "quality_report": report, "gaps": gaps,
        "uncertainties": [f"date order for ambiguous d/m/yyyy assumed '{date_order}' (declared in dictionary)" for _ in (0,)] if any(
            re.match(r"^\d{1,2}[-/.]\d{1,2}[-/.]\d{4}$", p["orig"][i].strip())
            for p in parsed for i, n in enumerate(header) if plan[i]["role"] == "date") else [],
    }
    with open(os.path.join(out_dir, "result.json"), "w", encoding="utf-8") as fh:
        json.dump(result, fh, ensure_ascii=False, indent=1)
    return result


# ----------------------------------------------------------------------------
# selfcheck: correctness, not completeness
# ----------------------------------------------------------------------------
def selfcheck(raw_path: str, dictionary_path: str, out_dir: str) -> dict:
    errors, checks = [], {}
    dictionary = load_dictionary(dictionary_path)
    res = json.load(_open_any(os.path.join(out_dir, "result.json")))
    cleaned = list(csv.reader(_open_any(os.path.join(out_dir, "cleaned.csv"))))
    hdr, body = cleaned[0], cleaned[1:]
    raw_text = _xlsx_to_csv_text(raw_path) if raw_path.lower().endswith(".xlsx") else read_text(raw_path)[0]
    raw_rows = [r for r in csv.DictReader(io.StringIO(raw_text)) if any(v.strip() for v in r.values())]
    quar = list(csv.DictReader(_open_any(os.path.join(out_dir, "quarantined.csv"))))
    log = [json.loads(l) for l in _open_any(os.path.join(out_dir, "change_log.jsonl")) if l.strip()]
    rep = res["quality_report"]

    # A. conservation against RAW recount
    exp_kept = len(raw_rows) - len(quar) - sum(1 for e in log if e["action"] == "drop")
    checks["A_conservation"] = (len(body) == exp_kept)
    if not checks["A_conservation"]:
        errors.append({"code": "row_conservation", "expected_kept": exp_kept, "written_kept": len(body)})

    # B. header unit == target unit for every converted column
    conv = rep["conversions"]
    for name, c in conv.items():
        target_col = [h for h in hdr if h.startswith(name.split(" (")[0]) and f"({c['to']})" in h]
        checks[f"B_header_unit::{name}"] = bool(target_col)
        if not target_col:
            errors.append({"code": "header_unit_not_updated", "column": name, "expected_unit": c["to"]})

    # C. every converted numeric cell equals raw*factor (recomputed independently)
    bad = 0
    raw_by_row = {i + 2: r for i, r in enumerate(raw_rows)}
    for e in log:
        if e["action"] != "convert":
            continue
        col = e["column"]
        factor = to_decimal(conv[base_name(col)]["factor"])
        if to_decimal(e["after"]) != (to_decimal(e["before"]) * factor):
            bad += 1
    checks["C_conversion_arithmetic"] = bad == 0
    if bad:
        errors.append({"code": "conversion_mismatch", "count": bad})

    # D. dates: every value ISO or flagged
    bad_dates = 0
    for r in body:
        for i, h in enumerate(hdr):
            if h.endswith("_date") or "date" in h.lower():
                if not re.match(r"^\d{4}-\d{2}-\d{2}$", r[i]) and "UNPARSED" not in r[i]:
                    bad_dates += 1
    checks["D_dates_iso_or_flagged"] = bad_dates == 0
    if bad_dates:
        errors.append({"code": "unparsed_date_unflagged", "count": bad_dates})

    # E. censored semantics preserved (relation+bound), none collapsed
    collapsed = 0
    for r in body:
        for i, h in enumerate(hdr):
            if h.endswith("_status") and r[i].split("|")[0] in ("below_lod", "above_limit"):
                base = h[: -len("_status")]
                bi = hdr.index(next(x for x in hdr if x.startswith(base) and not x.endswith("_status")))
                if not RELATION_RE.match(r[bi]):
                    collapsed += 1
    checks["E_censored_preserved"] = collapsed == 0
    if collapsed:
        errors.append({"code": "censored_collapsed", "count": collapsed})

    # F. QC really executed: recount violations from VALUES against dictionary ranges,
    #    not from status labels; compare with both the status column and the report.
    skipped = []
    for name, spec in dictionary["_cols"].items():
        if spec.get("role") != "measurement" or not spec.get("qc"):
            continue
        b = base_name(name)
        vi = next((i for i, h in enumerate(hdr) if base_name(h) == b and not h.endswith("_status")), None)
        si = hdr.index(b + "_status") if b + "_status" in hdr else None
        if vi is None or si is None:
            skipped.append(b)
            continue
        lo = to_decimal(str(spec["qc"]["min"])) if spec["qc"].get("min") is not None else None
        hi = to_decimal(str(spec["qc"]["max"])) if spec["qc"].get("max") is not None else None
        if b in conv:  # values were converted; compare in target unit
            f = to_decimal(conv[b]["factor"])
            lo = lo / f if lo is not None else None
            hi = hi / f if hi is not None else None
        recount = 0
        for r in body:
            if r[si].split("|")[0] != "numeric" or not NUM_RE.match(r[vi].strip()):
                continue
            dv = to_decimal(r[vi])
            if (lo is not None and dv < lo) or (hi is not None and dv > hi):
                recount += 1
        reported = rep["qc_violations"].get(b)
        labelled = sum("qc_violation" in r[si] for r in body)
        if reported != recount or labelled != recount:
            skipped.append(f"{b}(reported={reported},labelled={labelled},recount={recount})")
    checks["F_qc_ran_after_conversion"] = not skipped
    if skipped:
        errors.append({"code": "qc_skipped_or_misreported", "columns": skipped})

    # G. report numbers == recount from written tables
    recount_missing = {}
    for i, h in enumerate(hdr):
        if h.endswith("_status"):
            recount_missing[h[: -len("_status")]] = sum(r[i] in ("entry_missing", "not_detected", "invalid_token") for r in body)
    mism = {k: (rep["missing_by_column"].get(k), v) for k, v in recount_missing.items() if rep["missing_by_column"].get(k) != v}
    checks["G_report_matches_tables"] = not mism
    if mism:
        errors.append({"code": "report_mismatch", "columns": mism})

    # H. no absolute paths / work-dir refs in deliverables
    dirty = []
    for f in ("quality_report.json", "result.json", "cleaned.csv"):
        t = _open_any(os.path.join(out_dir, f)).read()
        if re.search(r"/app/work|/Users/|/home/|\\", t):
            dirty.append(f)
    checks["H_deliverables_clean"] = not dirty
    if dirty:
        errors.append({"code": "deliverable_contains_paths", "files": dirty})

    ok = all(checks.values())
    return {"ok": ok, "checks": checks, "errors": errors}


# ----------------------------------------------------------------------------
# inject: prove the selfcheck has teeth
# ----------------------------------------------------------------------------
DEFECTS = {
    "header_unit": "leave header unit unchanged after conversion",
    "collapse_censored": "rewrite '<0.05' as 'ND'",
    "skip_qc": "set every qc_violations count to 0 in the report",
    "date_unflagged": "write a raw '3/11/2024' back into a date cell",
    "report_mismatch": "add 1 to one missing_by_column count",
    "drop_row": "delete one cleaned row without logging it",
}


def inject(out_dir: str, defect: str, target_dir: str) -> str:
    import shutil
    if os.path.exists(target_dir):
        shutil.rmtree(target_dir)
    shutil.copytree(out_dir, target_dir)
    cleaned_p = os.path.join(target_dir, "cleaned.csv")
    rows = list(csv.reader(_open_any(cleaned_p)))
    rep_p = os.path.join(target_dir, "quality_report.json")
    rep = json.load(_open_any(rep_p))
    res_p = os.path.join(target_dir, "result.json")
    res = json.load(_open_any(res_p))
    if defect == "header_unit":
        conv = rep["conversions"]
        for name, c in conv.items():
            for i, h in enumerate(rows[0]):
                if h.startswith(name.split(" (")[0]) and f"({c['to']})" in h:
                    rows[0][i] = f"{name.split(' (')[0]} ({c['from']})"
    elif defect == "collapse_censored":
        for r in rows[1:]:
            for i, h in enumerate(rows[0]):
                if h.endswith("_status") and r[i].split("|")[0] == "below_lod":
                    base = h[: -len("_status")]
                    bi = next(j for j, x in enumerate(rows[0]) if x.startswith(base) and not x.endswith("_status"))
                    r[bi] = "ND"
                    r[i] = "not_detected"
    elif defect == "skip_qc":
        rep["qc_violations"] = {k: 0 for k in rep["qc_violations"]}
        rep["outliers"] = {}
    elif defect == "date_unflagged":
        done = False
        for r in rows[1:]:
            for i, h in enumerate(rows[0]):
                if h.endswith("_date") and not done:
                    r[i] = "3/11/2024"
                    si = rows[0].index(h + "_status") if h + "_status" in rows[0] else None
                    if si is not None:
                        r[si] = "ok"
                    done = True
    elif defect == "report_mismatch":
        k = next(iter(rep["missing_by_column"]))
        rep["missing_by_column"][k] += 1
    elif defect == "drop_row":
        rows.pop(1)
    with open(cleaned_p, "w", newline="", encoding="utf-8") as fh:
        csv.writer(fh).writerows(rows)
    json.dump(rep, open(rep_p, "w", encoding="utf-8"), ensure_ascii=False, indent=1)
    res["quality_report"] = rep
    json.dump(res, open(res_p, "w", encoding="utf-8"), ensure_ascii=False, indent=1)
    return target_dir


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = ap.add_subparsers(dest="cmd", required=True)
    c = sub.add_parser("clean")
    c.add_argument("--raw", required=True)
    c.add_argument("--dictionary", required=True)
    c.add_argument("--workorder", required=True)
    c.add_argument("--rules", default=None, help="Agent-written decisions JSON (date order, duplicate key, outlier policy)")
    c.add_argument("--out", required=True)
    s = sub.add_parser("selfcheck")
    s.add_argument("--raw", required=True)
    s.add_argument("--dictionary", required=True)
    s.add_argument("--out", required=True)
    j = sub.add_parser("inject")
    j.add_argument("--out", required=True, help="clean output dir")
    j.add_argument("--defect", choices=sorted(DEFECTS), required=True)
    j.add_argument("--target", required=True)
    a = ap.parse_args(argv)
    try:
        if a.cmd == "clean":
            res = run_pipeline(a.raw, a.dictionary, a.workorder, a.out, a.rules)
            print(json.dumps({"status": res["status"], "row_accounting": res["row_accounting"]}, ensure_ascii=False))
            return 0 if res["status"] == "completed" else 1
        if a.cmd == "selfcheck":
            r = selfcheck(a.raw, a.dictionary, a.out)
            print(json.dumps(r, ensure_ascii=False, indent=1))
            return 0 if r["ok"] else 1
        if a.cmd == "inject":
            inject(a.out, a.defect, a.target)
            print(f"injected {a.defect}: {DEFECTS[a.defect]} -> {a.target}")
            return 0
    except (InputError, OSError, json.JSONDecodeError, KeyError) as e:
        print(f"input error [{type(e).__name__}]: {e}", file=sys.stderr)
        return 2
    return 2




# --- real-scenario robustness (added 2026-12-09): encoding fallback for input text -------------
# UTF-8 is tried first, so every input that decoded before decodes to the identical string.
# Only when UTF-8 fails do we fall back to the encodings common in Chinese research files.
def _read_text_any(path, encoding="utf-8"):
    import io as _io
    raw = _io.open(path, "rb").read()
    try:
        return raw.decode("utf-8")
    except UnicodeDecodeError:
        pass
    for enc in ("gb18030", "cp1252", "latin-1"):
        try:
            return raw.decode(enc)
        except UnicodeDecodeError:
            continue
    return raw.decode("utf-8", errors="replace")


def _open_any(path, encoding="utf-8"):
    import io as _io
    return _io.StringIO(_read_text_any(path))
# --- end encoding fallback -------------------------------------------------------------------

if __name__ == "__main__":
    sys.exit(main())
