"""Normalize extracted values while retaining source context and every input row."""
import argparse
from collections import defaultdict
from decimal import Decimal, InvalidOperation, localcontext
import json
from pathlib import Path
import re


MISSING = {"", "na", "n/a", "nr", "not reported", "—", "–"}
DEFAULT_RULES = {
    "aliases": {"sensitivity": "sensitivity", "recall": "recall", "precision": "precision",
                "f1": "f1", "f1 score": "f1"},
    "metrics": {key: {"unit": "fraction", "min": "0", "max": "1",
                      "convert": {"fraction": "1", "%": "0.01", "percent": "0.01"}}
                for key in ("sensitivity", "recall", "precision", "f1")}
}


class NumberToken(str):
    """Number lexeme emitted by the JSON decoder, distinct from a JSON string."""


def encode(value):
    if isinstance(value, NumberToken):
        return str(value)
    if isinstance(value, dict):
        return "{" + ", ".join(json.dumps(k, ensure_ascii=False) + ": " + encode(v) for k, v in value.items()) + "}"
    if isinstance(value, list):
        return "[" + ", ".join(encode(v) for v in value) + "]"
    return json.dumps(value, ensure_ascii=False, allow_nan=False)


def parse(raw, locale, group_mark=None):
    text = str(raw).strip()
    if raw is None or text.casefold() in MISSING:
        raise ValueError("missing_value")
    if locale not in ("dot", "comma"):
        raise ValueError("undeclared_number_locale")
    if isinstance(raw, NumberToken):
        locale, group_mark = "dot", None
    decimal_mark = "." if locale == "dot" else ","
    mark = re.escape(decimal_mark)
    integer_part = r"\d+"
    if group_mark is not None:
        if group_mark not in (".", ",") or group_mark == decimal_mark:
            raise ValueError("invalid_group_mark")
        separator = re.escape(group_mark)
        integer_part = rf"(?:\d+|\d{{1,3}}(?:{separator}\d{{3}})+)"
    if not re.fullmatch(rf"[+-]?(?:{integer_part}(?:{mark}\d+)?|{mark}\d+)(?:[eE][+-]?\d+)?", text):
        raise ValueError("ambiguous_or_unhandled_number")
    if group_mark is not None:
        text = text.replace(group_mark, "")
    value = Decimal(text.replace(decimal_mark, "."))
    if not -100 <= value.adjusted() <= 100:
        raise ValueError("numeric_exponent_outside_supported_range")
    return value


def normalize(case, rules):
    source_rows = case["rows"]
    ids = [r.get("id") for r in source_rows]
    if any(type(key) is not str or not key for key in ids) or len(set(ids)) != len(ids):
        raise ValueError("Every row must have a unique, nonempty string id")
    retained, duplicates, changes, issues = [], [], [], []
    grouped = defaultdict(dict)
    for row in source_rows:
        rid = row["id"]
        label = str(row.get("measure", "")).strip().casefold()
        metric = rules["aliases"].get(label)
        matched_by = "exact" if metric else None
        if not metric:
            # Fallback (only when no exact alias): match the label's trailing/leading token against
            # alias keys, so composite labels like "auroc_hiv" or "unaids_95_target_art_coverage"
            # resolve to their metric. Exact-match behaviour above is unchanged.
            toks = [t for t in re.split(r"[^a-z0-9]+", label) if t]
            for n in (3, 2, 1):
                if metric:
                    break
                for i in range(0, len(toks) - n + 1):
                    for cand in (" ".join(toks[i:i + n]), " ".join(reversed(toks[i:i + n]))):
                        if cand in rules["aliases"]:
                            metric = rules["aliases"][cand]; matched_by = f"token:{cand}"; break
                    if metric:
                        break
        try:
            if not metric:
                raise ValueError("unmapped_measure")
            rule = rules["metrics"][metric]
            unit = row.get("unit")
            if isinstance(unit, str):
                unit = unit.strip()          # " %" / "µg / mL"-style spacing: trim only (previously unsupported)
            if unit is None and len(rule["convert"]) == 1:
                unit = next(iter(rule["convert"]))   # single-unit metrics (e.g. auroc in fraction) accept a missing unit
            if unit not in rule["convert"]:
                raise ValueError("unsupported_unit")
            if any(type(row.get(field)) is not str or not row[field].strip()
                   for field in ("source", "location", "context")):
                raise ValueError("incomplete_provenance_or_context")
            marker = str(row.get("value")).strip().casefold()
            markers = {key.strip().casefold(): evidence for key, evidence in rules.get("missing_markers", {}).items()}
            if marker in markers:
                issues.append({"id": rid, "reason": "declared_missing_value", "raw": row,
                               "declaration": markers[marker]})
                continue
            value = parse(row.get("value"), row.get("locale"), row.get("group_mark"))
            scale = Decimal(rule["convert"][unit])
            with localcontext() as arithmetic:
                arithmetic.prec = len(value.as_tuple().digits) + len(scale.as_tuple().digits) + 3
                result = value * scale
            if ("min" in rule and result < Decimal(rule["min"])) or ("max" in rule and result > Decimal(rule["max"])):
                raise ValueError("outside_declared_range")
        except (ValueError, InvalidOperation) as error:
            issues.append({"id": rid, "reason": str(error), "raw": row})
            continue
        clean = {"id": rid, "measure": metric, "value": format(result, "f"), "unit": rule["unit"],
                 **{name: row[name] for name in ("source", "location", "context")}}
        if matched_by and matched_by != "exact":
            clean["matched_by"] = matched_by
        changes.append({"id": rid, "rule": f"decimal-and-linear-scale:{metric}:{unit}",
                        "factor": str(scale), "raw": row, "result": clean})
        identity = tuple(clean[key] for key in ("source", "location", "context", "measure", "unit"))
        previous = grouped[identity].get(result)
        if previous is not None:
            duplicates.append({"id": rid, "retained_id": previous})
        else:
            grouped[identity][result] = rid
            retained.append(clean)
    conflicts = [{"identity": dict(zip(("source", "location", "context", "measure", "unit"), identity)),
                  "ids": list(distinct.values()), "values": [format(v, "f") for v in distinct]}
                 for identity, distinct in grouped.items() if len(distinct) > 1]
    return {"case_id": case.get("case_id"), "input_count": len(source_rows),
            "normalized": retained, "duplicates": duplicates, "issues": issues, "conflicts": conflicts,
            "changes": changes, "status": "partial" if issues or conflicts or not source_rows else "complete"}


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("input", type=Path)
    parser.add_argument("output", type=Path)
    parser.add_argument("--rules", type=Path)
    args = parser.parse_args()
    def read(path):
        return json.loads(path.read_text(encoding="utf-8"), parse_float=NumberToken, parse_int=NumberToken)
    result = normalize(read(args.input), read(args.rules) if args.rules else DEFAULT_RULES)
    args.output.write_text(encode(result) + "\n", encoding="utf-8")
