"""Verify report claims against uniquely identified source CSV records."""
import argparse
import csv
import hashlib
import io
import json
from decimal import Decimal, DecimalException, localcontext
from pathlib import Path


def read_source(source):
    payload = source.read_bytes()
    reader = csv.DictReader(io.StringIO(payload.decode("utf-8-sig"), newline=""))
    columns = reader.fieldnames
    if not columns or any(not column for column in columns) or len(set(columns)) != len(columns):
        raise ValueError("Source requires unique nonempty headers")
    records = []
    for row in reader:
        if None in row or None in row.values():
            raise ValueError(f"Malformed CSV record ending at line {reader.line_num}")
        records.append((reader.line_num, row))
    return hashlib.sha256(payload).hexdigest(), columns, records


def number(value):
    result = Decimal(str(value))
    if not result.is_finite():
        raise ValueError("Numeric value must be finite")
    return result


UNIT_SCALES = {
    "Pa": ("pressure", 1), "kPa": ("pressure", 1000), "MPa": ("pressure", 1000000),
    "V": ("voltage", 1), "mV": ("voltage", Decimal("0.001")),
}


def conversion_factor(source, target):
    from_unit = UNIT_SCALES.get(source)
    to_unit = UNIT_SCALES.get(target)
    if from_unit is None or to_unit is None or from_unit[0] != to_unit[0]:
        raise ValueError("Unsupported or dimensionally incompatible conversion")
    return Decimal(from_unit[1]) / Decimal(to_unit[1])


def normalized_operands(claim, row, selected, result):
    separate_units = claim.get("operand_unit_columns")
    roles = ("observed", "reference")
    if "operand_unit_columns" in claim:
        if not isinstance(separate_units, dict) or set(separate_units) != set(roles):
            raise ValueError("Specify observed and reference operand unit columns")
        if "unit_column" in claim:
            raise ValueError("Choose shared or separate operand unit columns")
        unit_columns = [separate_units[role] for role in roles]
        if any(not isinstance(column, str) or column not in row for column in unit_columns):
            raise ValueError("Operand unit columns must exist in the source")
    else:
        unit_columns = [result["unit_column"]] * len(roles)

    operands = {}
    for role, column, unit_column in zip(roles, selected, unit_columns):
        operands[role] = {
            "column": column, "original_value": row[column], "unit_column": unit_column,
            "original_unit": row.get(unit_column, "").strip() or None,
        }
    result["operands"] = operands
    result["original_values"] = {column: row[column] for column in selected}
    originals = [operand["original_unit"] for operand in operands.values()]
    if not all(originals):
        raise ValueError("Relative error requires source units for both operands")

    target = claim.get("common_unit")
    if "common_unit" not in claim and originals[0] == originals[1]:
        target = originals[0]
    if not isinstance(target, str) or not target.strip():
        raise ValueError("Specify a common_unit for different operand units")
    # Resolve both factors before calculating either normalized value.
    factors = [Decimal(1) if unit == target else conversion_factor(unit, target)
               for unit in originals]
    result["common_unit"] = target
    values = []
    for operand, factor in zip(operands.values(), factors):
        normalized = number(operand["original_value"]) * factor
        operand.update(normalized_value=str(normalized), normalized_unit=target, factor=str(factor),
                       conversion_basis="source_unit_equality" if operand["original_unit"] == target
                       else "built_in_linear_unit_scale")
        values.append(normalized)
    result["operand_unit_status"] = "verified_common_unit"
    return values


def verify(claim, columns, records):
    result = {"id": claim["id"], "locator": claim["where"], "source_unit": None, "declared_unit": claim["unit"], "unit_status": "unverified"}
    try:
        tolerance = number(claim["tolerance"])
        expected = number(claim["expected"])
        where = claim["where"]
        if tolerance < 0 or not where or set(where) - set(columns):
            raise ValueError("Expected nonnegative tolerance and existing locator columns")
        matches = [(line, row) for line, row in records if all(row[key] == str(value) for key, value in where.items())]
        result["candidate_lines"] = [line for line, _ in matches]
        if len(matches) != 1:
            result["status"] = "missing_row" if not matches else "ambiguous_row"
            return result
        line, row = matches[0]
        result["record_end_line"] = line
        declared = claim["unit"]
        if not isinstance(declared, str) or not declared.strip():
            raise ValueError("Declared unit must be a nonempty string")
        unit_column = claim.get("unit_column", "unit")
        if not isinstance(unit_column, str) or ("unit_column" in claim and unit_column not in columns):
            raise ValueError("Specify an existing unit_column")
        source_unit = row.get(unit_column, "").strip() or None
        result["source_unit"] = source_unit
        result["unit_column"] = unit_column if unit_column in columns else None
        with localcontext() as context:
            context.prec = 40
            if "column" in claim and not {"observed", "reference"} & claim.keys():
                selected = [claim["column"]]
                actual = number(row[selected[0]])
                conversion = claim.get("convert_from")
                result["original_values"] = {selected[0]: row[selected[0]]}
                if source_unit is None:
                    if conversion is not None:
                        raise ValueError("Conversion requires a unit in the source")
                elif conversion is not None:
                    if conversion != source_unit:
                        result.update(status="unit_mismatch", unit_status="mismatch")
                        return result
                    factor = conversion_factor(source_unit, declared)
                    result.update(unit_status="converted", conversion_factor=str(factor))
                    actual *= factor
                elif source_unit != declared:
                    result.update(status="unit_mismatch", unit_status="mismatch")
                    return result
                else:
                    result["unit_status"] = "verified"
            elif "column" not in claim and claim["unit"] == "%":
                if "convert_from" in claim:
                    raise ValueError("Percent output uses a dimensionless calculation, not a conversion")
                selected = [claim["observed"], claim["reference"]]
                if selected[0] == selected[1]:
                    raise ValueError("Percent calculation requires distinct observation and reference columns")
                result["operand_unit_status"] = "unverified"
                observation, reference = normalized_operands(claim, row, selected, result)
                result["unit_status"] = "derived_percent"
                if reference == 0:
                    raise ValueError("Relative error undefined for zero reference")
                actual = 100 * abs(observation - reference) / abs(reference)
            else:
                raise ValueError("Choose one direct column or observed/reference with percent units")
            delta = actual - expected
            result["status"] = "pass" if abs(delta) <= tolerance else "numeric_mismatch"
            if result["status"] == "pass" and result["unit_status"] == "unverified":
                result["status"] = "numeric_match_unit_unverified"
            result.update(original_values={column: row[column] for column in selected},
                          actual=str(actual), expected=str(expected), delta=str(delta), tolerance=str(tolerance))
    except (KeyError, ValueError, TypeError, DecimalException) as exc:
        result.update(status="invalid_claim_or_value", error=str(exc))
    return result


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("source", type=Path)
    parser.add_argument("claims", type=Path)
    parser.add_argument("report", type=Path)
    args = parser.parse_args()
    if args.report.resolve() in {args.source.resolve(), args.claims.resolve()}:
        parser.error("Report must be separate from immutable inputs")
    try:
        source_sha, columns, records = read_source(args.source)
        claims = json.loads(args.claims.read_text(encoding="utf-8"), parse_float=Decimal)
        if not isinstance(claims, list) or not claims:
            raise ValueError("At least one structured claim is required")
        ids = [claim["id"] for claim in claims]
        if any(not isinstance(value, str) or not value for value in ids) or len(set(ids)) != len(ids):
            raise ValueError("Claim identifiers must be nonempty and unique")
        results = [verify(claim, columns, records) for claim in claims]
    except (OSError, ValueError, TypeError, KeyError, csv.Error) as exc:
        parser.error(str(exc))
    passed = all(item["status"] == "pass" for item in results)
    report = {"source": args.source.name, "source_sha256": source_sha, "pass": passed, "results": results}
    args.report.write_text(json.dumps(report, ensure_ascii=False, indent=2, default=str) + "\n",
                           encoding="utf-8")
    return 0 if passed else 1


if __name__ == "__main__":
    raise SystemExit(main())
