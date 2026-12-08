#!/usr/bin/env python3
"""Lean, contract-friendly scientific figure & table auditor (Python 3.9+ stdlib).

Non-blocking by default (exit 0 with structured JSON diagnostics; pass --strict
to exit 2 when errors are found). Missing files or invalid JSON always exit 2.

Subcommands:
  inspect-assets      Inventory PNG/JPG/SVG/PDF/XML/CSV/TSV/JSON assets, compute
                      SHA-256 and pure-stdlib image/SVG metadata, and verify
                      organizer_supplied_scope image & table targets.
  verify-extractions  Audit extracted figure/table points for panel/axis/unit
                      completeness, unit/scale mismatches, log-axis bounds,
                      dual-y binding, error-bar semantics, fabricated visual
                      decimals, and unreadable/non-quantitative integrity.
  audit-tables        Check literal tables (row/column sums, percentage totals,
                      header alignment, footnote markers) and figure-vs-text/table
                      reconciliations (value, unit, and trend contradictions).
  verify-result       Contract-friendly final audit of result.json (accepts
                      /input/... paths, plain-string sources/uncertainties, and
                      case-specific output_contract shapes) + embedded figure,
                      table, reconciliation, and honest-status checks.
"""

from __future__ import annotations

import argparse
import csv
import hashlib
import json
import math
import re
import struct
import sys
import xml.etree.ElementTree as ET
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple


SUPPORTED_EXTENSIONS = {
    ".png", ".jpg", ".jpeg", ".svg", ".pdf", ".xml", ".csv", ".tsv", ".json",
}

PRECISION_ALIASES = {
    "exact_reported": "exact_reported",
    "exact_reported_value": "exact_reported",
    "visual_estimate": "visual_estimate",
    "unreadable": "unreadable",
    "unreadable_or_missing": "unreadable",
    "not_applicable": "not_applicable",
}

VALID_STATUSES = {"answered", "partial", "insufficient_evidence", "input_error"}
VALID_SCALES = {
    "linear", "log", "log10", "ln", "symlog",
    "categorical", "ordinal", "none", "not_applicable",
}
LOG_SCALES = {"log", "log10", "ln"}

VALID_ERROR_BAR_TYPES = {
    "sd", "std", "standard_deviation",
    "sem", "se", "standard_error",
    "ci", "95% ci", "95_ci", "95%ci", "90% ci", "99% ci", "confidence_interval",
    "iqr", "interquartile_range",
    "range", "min_max", "mad", "unreported",
}

NON_QUANTITATIVE_KEYWORDS = (
    "photograph", "photo", "schematic", "diagram", "cross-section",
    "cross_section", "illustration", "flowchart", "non_quantitative",
    "micrograph_qualitative", "qualitative",
)

BLOCKING_UNCERTAINTY_CATEGORIES = {
    "unreadable_panel", "unreadable_or_missing", "missing_legend",
    "missing_units", "missing_source_data", "corrupt_asset", "clipped_figure",
}

NON_BLOCKING_SCOPES = {
    "unprovided_figure_out_of_scope", "unprovided_figure", "out_of_scope",
}

SHA256_RE = re.compile(r"^[0-9a-f]{64}$")
LEADING_NUM_RE = re.compile(r"^\s*([+-]?(?:\d{1,3}(?:,\d{3})+|\d+)(?:\.\d+)?(?:[eE][+-]?\d+)?)")
TOTAL_LABEL_RE = re.compile(r"^(?:total|sum|all|overall|grand\s+total|合计|总计|小计)\b", re.IGNORECASE)
FOOTNOTE_MARK_RE = re.compile(r"([*†‡§#]+)$")

# Canonical SI / common scientific unit scale factors: unit_lower -> (family, factor)
UNIT_SCALE_TABLE: Dict[str, Tuple[str, float]] = {
    # Voltage
    "v": ("voltage", 1.0), "mv": ("voltage", 1e-3), "uv": ("voltage", 1e-6),
    "µv": ("voltage", 1e-6), "μv": ("voltage", 1e-6), "kv": ("voltage", 1e3),
    # Current
    "a": ("current", 1.0), "ma": ("current", 1e-3), "ua": ("current", 1e-6),
    "µa": ("current", 1e-6), "μa": ("current", 1e-6), "na": ("current", 1e-9),
    # Length
    "m": ("length", 1.0), "cm": ("length", 1e-2), "mm": ("length", 1e-3),
    "um": ("length", 1e-6), "µm": ("length", 1e-6), "μm": ("length", 1e-6),
    "nm": ("length", 1e-9), "pm": ("length", 1e-12), "km": ("length", 1e3),
    # Time
    "s": ("time", 1.0), "sec": ("time", 1.0), "ms": ("time", 1e-3),
    "us": ("time", 1e-6), "µs": ("time", 1e-6), "μs": ("time", 1e-6),
    "ns": ("time", 1e-9), "min": ("time", 60.0), "h": ("time", 3600.0), "hr": ("time", 3600.0),
    # Mass
    "kg": ("mass", 1e3), "g": ("mass", 1.0), "mg": ("mass", 1e-3),
    "ug": ("mass", 1e-6), "µg": ("mass", 1e-6), "μg": ("mass", 1e-6), "ng": ("mass", 1e-9),
    # Concentration
    "mol/l": ("conc", 1.0), "mmol/l": ("conc", 1e-3), "umol/l": ("conc", 1e-6),
    "µmol/l": ("conc", 1e-6), "μmol/l": ("conc", 1e-6), "nmol/l": ("conc", 1e-9),
    # Pressure / Stress
    "pa": ("pressure", 1.0), "kpa": ("pressure", 1e3), "mpa": ("pressure", 1e6), "gpa": ("pressure", 1e9),
    # Frequency
    "hz": ("freq", 1.0), "khz": ("freq", 1e3), "mhz": ("freq", 1e6), "ghz": ("freq", 1e9),
    # Force
    "n": ("force", 1.0), "mn": ("force", 1e-3), "kn": ("force", 1e3),
    # Proportion
    "%": ("ratio", 1e-2), "percent": ("ratio", 1e-2), "fraction": ("ratio", 1.0), "ratio": ("ratio", 1.0),
}

OPPOSITE_TREND_PAIRS = {
    ("increasing", "decreasing"), ("up", "down"), ("positive", "negative"),
    ("higher", "lower"), ("increase", "decrease"), ("significant", "not_significant"),
    ("significant", "nonsignificant"), ("significant", "ns"),
    ("present", "absent"), ("rise", "fall"),
}


def sha256_file(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as fh:
        for chunk in iter(lambda: fh.read(65536), b""):
            h.update(chunk)
    return h.hexdigest()


def _is_number(val: Any) -> bool:
    return isinstance(val, (int, float)) and not isinstance(val, bool) and math.isfinite(float(val))


def _parse_leading_number(val: Any) -> Optional[float]:
    if _is_number(val):
        return float(val)
    if isinstance(val, str):
        s = val.strip()
        if not s or s.lower() in {"na", "n/a", "nan", "null", "none", "-", "—", "–", "nd"}:
            return None
        m = LEADING_NUM_RE.match(s)
        if m:
            try:
                num = float(m.group(1).replace(",", ""))
                return num if math.isfinite(num) else None
            except ValueError:
                return None
    return None


def _normalize_unit(unit: Any) -> str:
    if not isinstance(unit, str):
        return ""
    return unit.strip().lower().replace("μ", "µ")


def _unit_conversion_factor(u_from: str, u_to: str) -> Optional[float]:
    """Return multiplier k such that (val in u_from) * k == (val in u_to), or None."""
    a = _normalize_unit(u_from)
    b = _normalize_unit(u_to)
    if not a or not b:
        return None
    if a == b:
        return 1.0
    # Handle molarity case-sensitively for M vs mM
    if u_from.strip() == "M" and u_to.strip() == "mM":
        return 1e3
    if u_from.strip() == "mM" and u_to.strip() == "M":
        return 1e-3
    if u_from.strip() in {"µM", "uM", "μM"} and u_to.strip() == "mM":
        return 1e-3
    if u_from.strip() == "mM" and u_to.strip() in {"µM", "uM", "μM"}:
        return 1e3
    info_a = UNIT_SCALE_TABLE.get(a)
    info_b = UNIT_SCALE_TABLE.get(b)
    if info_a and info_b and info_a[0] == info_b[0]:
        return info_a[1] / info_b[1]
    return None


def _decimal_places(val: Any) -> int:
    if isinstance(val, int) and not isinstance(val, bool):
        return 0
    if isinstance(val, float):
        s = f"{val:.12g}"
        if "e" in s or "E" in s:
            return 0
        if "." in s:
            return len(s.split(".", 1)[1].rstrip("0"))
        return 0
    if isinstance(val, str):
        m = LEADING_NUM_RE.match(val.strip())
        if m and "." in m.group(1):
            return len(m.group(1).split(".", 1)[1])
    return 0


def _inspect_png(path: Path) -> Dict[str, Any]:
    data = path.read_bytes()
    if len(data) < 24 or data[:8] != b"\x89PNG\r\n\x1a\n" or data[12:16] != b"IHDR":
        return {"valid": False, "error": "Invalid or truncated PNG header"}
    width, height, bit_depth, color_type = struct.unpack(">IIBB", data[16:26])
    if width <= 0 or height <= 0:
        return {"valid": False, "error": f"Invalid PNG dimensions {width}x{height}"}
    return {"valid": True, "width": width, "height": height, "bit_depth": bit_depth, "color_type": color_type}


def _inspect_jpeg(path: Path) -> Dict[str, Any]:
    data = path.read_bytes()
    if len(data) < 4 or data[:2] != b"\xff\xd8":
        return {"valid": False, "error": "Invalid JPEG SOI marker"}
    idx = 2
    n = len(data)
    while idx < n:
        while idx < n and data[idx] != 0xFF:
            idx += 1
        while idx < n and data[idx] == 0xFF:
            idx += 1
        if idx >= n:
            break
        marker = data[idx]
        idx += 1
        if marker in (0xD8, 0xD9, 0x01) or (0xD0 <= marker <= 0xD7):
            continue
        if idx + 2 > n:
            break
        seg_len = struct.unpack(">H", data[idx:idx + 2])[0]
        if seg_len < 2 or idx + seg_len > n:
            return {"valid": False, "error": "Truncated JPEG segment"}
        if marker in (0xC0, 0xC1, 0xC2, 0xC3, 0xC5, 0xC6, 0xC7, 0xC9, 0xCA, 0xCB, 0xCD, 0xCE, 0xCF):
            if seg_len >= 7:
                height, width = struct.unpack(">HH", data[idx + 3:idx + 7])
                return {"valid": True, "width": width, "height": height}
        idx += seg_len
    return {"valid": False, "error": "No SOF frame header found in JPEG"}


def _inspect_svg(path: Path) -> Dict[str, Any]:
    try:
        tree = ET.parse(path)
        root = tree.getroot()
    except ET.ParseError as exc:
        return {"valid": False, "error": f"Malformed SVG XML: {exc}"}
    texts: List[str] = []
    for elem in root.iter():
        tag = elem.tag.split("}")[-1].lower()
        if tag in ("text", "tspan"):
            txt = "".join(elem.itertext()).strip()
            if txt and txt not in texts:
                texts.append(txt)
    return {
        "valid": True,
        "viewBox": root.attrib.get("viewBox"),
        "width": root.attrib.get("width"),
        "height": root.attrib.get("height"),
        "text_node_count": len(texts),
        "text_samples": texts[:40],
    }


def _inspect_csv_tsv(path: Path, delimiter: str) -> Dict[str, Any]:
    try:
        with path.open("r", encoding="utf-8", errors="replace", newline="") as fh:
            rows = list(csv.reader(fh, delimiter=delimiter))
    except OSError as exc:
        return {"valid": False, "error": str(exc)}
    if not rows:
        return {"valid": False, "error": "Empty delimited file"}
    return {"valid": True, "row_count": len(rows), "columns": rows[0][:25]}


def _inspect_single_asset(path: Path, base_dir: Path) -> Dict[str, Any]:
    rel = path.relative_to(base_dir).as_posix()
    ext = path.suffix.lower()
    size = path.stat().st_size
    entry: Dict[str, Any] = {
        "relative_path": rel,
        "absolute_path": str(path.resolve()),
        "extension": ext,
        "size_bytes": size,
        "sha256": sha256_file(path) if size > 0 else None,
        "readable": True,
    }
    if size == 0:
        entry["readable"] = False
        entry["error"] = "Zero-byte file"
        return entry

    if ext == ".png":
        meta = _inspect_png(path)
        entry["readable"] = meta.get("valid", False)
        entry["metadata"] = meta
    elif ext in (".jpg", ".jpeg"):
        meta = _inspect_jpeg(path)
        entry["readable"] = meta.get("valid", False)
        entry["metadata"] = meta
    elif ext == ".svg":
        meta = _inspect_svg(path)
        entry["readable"] = meta.get("valid", False)
        entry["metadata"] = meta
    elif ext == ".pdf":
        head = path.read_bytes()[:8]
        ok = head.startswith(b"%PDF-")
        entry["readable"] = ok
        entry["metadata"] = {"valid": ok, "header": head.decode("ascii", errors="replace")}
    elif ext in (".csv", ".tsv"):
        meta = _inspect_csv_tsv(path, "\t" if ext == ".tsv" else ",")
        entry["readable"] = meta.get("valid", False)
        entry["metadata"] = meta
    elif ext == ".json":
        try:
            parsed = json.loads(_read_text_any(path))
            entry["metadata"] = {
                "valid": True,
                "top_type": type(parsed).__name__,
                "top_keys": list(parsed.keys())[:25] if isinstance(parsed, dict) else None,
            }
        except (OSError, json.JSONDecodeError) as exc:
            entry["readable"] = False
            entry["error"] = f"Invalid JSON: {exc}"
    elif ext == ".xml":
        try:
            root = ET.parse(path).getroot()
            entry["metadata"] = {"valid": True, "root_tag": root.tag.split("}")[-1]}
        except ET.ParseError as exc:
            entry["readable"] = False
            entry["error"] = f"Malformed XML: {exc}"
    return entry


def cmd_inspect_assets(args: argparse.Namespace) -> int:
    base_dir = Path(args.dir)
    if not base_dir.exists() or not base_dir.is_dir():
        report = {"passed": False, "errors": [f"Directory not found: {base_dir}"], "warnings": [], "assets": []}
        _emit_report(report, args.out)
        return 2

    assets: List[Dict[str, Any]] = []
    errors: List[str] = []
    warnings: List[str] = []

    for p in sorted(base_dir.rglob("*")):
        if not p.is_file() or p.suffix.lower() not in SUPPORTED_EXTENSIONS:
            continue
        info = _inspect_single_asset(p, base_dir)
        assets.append(info)
        if not info["readable"]:
            errors.append(f"Unreadable or corrupt asset: {info['relative_path']} ({info.get('error') or info.get('metadata', {}).get('error')})")

    scope_checks: Dict[str, Any] = {}
    if args.scope:
        scope_path = Path(args.scope)
        if not scope_path.exists():
            errors.append(f"Scope file not found: {scope_path}")
        else:
            try:
                scope_doc = json.loads(_read_text_any(scope_path))
            except json.JSONDecodeError as exc:
                errors.append(f"Invalid scope JSON: {exc}")
                scope_doc = {}
            oss = scope_doc.get("organizer_supplied_scope", scope_doc)
            req_imgs = oss.get("required_actual_image_files", []) if isinstance(oss, dict) else []
            by_rel = {a["relative_path"]: a for a in assets}
            img_results = []
            for item in req_imgs:
                rel_file = item.get("file") if isinstance(item, dict) else str(item)
                expected_sha = item.get("sha256") if isinstance(item, dict) else None
                found = by_rel.get(rel_file)
                if not found:
                    errors.append(f"Required image missing: {rel_file}")
                    img_results.append({"file": rel_file, "present": False, "sha256_match": False})
                else:
                    sha_ok = (expected_sha is None) or (found.get("sha256") == expected_sha)
                    if not sha_ok:
                        errors.append(f"SHA-256 mismatch for {rel_file}: expected {expected_sha}, got {found.get('sha256')}")
                    img_results.append({
                        "file": rel_file,
                        "present": True,
                        "readable": found["readable"],
                        "sha256_match": sha_ok,
                    })
            req_tables = oss.get("required_literal_source_table_ids", []) if isinstance(oss, dict) else []
            mat_path = base_dir / "material.json"
            mat_tables_found: List[str] = []
            if req_tables and mat_path.exists():
                try:
                    mat_text = _read_text_any(mat_path)
                    for tid in req_tables:
                        if str(tid) in mat_text:
                            mat_tables_found.append(str(tid))
                        else:
                            warnings.append(f"Required literal table ID {tid!r} not found verbatim in material.json")
                except OSError:
                    pass
            scope_checks = {
                "case_id": scope_doc.get("case_id"),
                "required_images": img_results,
                "required_literal_source_table_ids": req_tables,
                "matched_table_ids_in_material": mat_tables_found,
            }

    if not assets:
        warnings.append("No supported figure/table assets found in directory")

    passed = len(errors) == 0
    report = {
        "passed": passed,
        "directory": str(base_dir),
        "asset_count": len(assets),
        "assets": assets,
        "scope_checks": scope_checks,
        "errors": errors,
        "warnings": warnings,
    }
    _emit_report(report, args.out)
    return 0 if (passed or not args.strict) else 2


def _extract_points_from_doc(doc: Any) -> List[Dict[str, Any]]:
    if isinstance(doc, list):
        return [p for p in doc if isinstance(p, dict)]
    if isinstance(doc, dict):
        for key in ("points", "extractions", "data_points"):
            if isinstance(doc.get(key), list):
                return [p for p in doc[key] if isinstance(p, dict)]
        pts: List[Dict[str, Any]] = []
        figs = doc.get("figures")
        if not isinstance(figs, list) and isinstance(doc.get("result"), dict):
            figs = doc["result"].get("figures")
        if isinstance(figs, list):
            for fig in figs:
                if not isinstance(fig, dict):
                    continue
                for dp in fig.get("data_points", []) or []:
                    if isinstance(dp, dict):
                        merged = dict(dp)
                        for inherit_k in ("figure_id", "panel", "axis_units", "axis_scale", "axis_limits", "dual_y", "dual_axis"):
                            if inherit_k not in merged and inherit_k in fig:
                                merged[inherit_k] = fig[inherit_k]
                        pts.append(merged)
        return pts
    return []


def _extract_axis_values(pt: Dict[str, Any]) -> Dict[str, Any]:
    out: Dict[str, Any] = {}
    if isinstance(pt.get("values"), dict):
        for k, v in pt["values"].items():
            out[str(k)] = v
    for k in ("x", "y", "y1", "y2", "z", "value"):
        if k in pt and k not in out:
            out[k] = pt[k]
    return out


def _is_non_quantitative_figure(fig: Dict[str, Any]) -> bool:
    if fig.get("is_quantitative") is False:
        return True
    if str(fig.get("quantitative_status", "")).strip().lower() == "not_applicable":
        return True
    if str(fig.get("axis_scale", "")).strip().lower() == "not_applicable":
        return True
    ctype = str(fig.get("chart_type") or fig.get("figure_type") or "").strip().lower()
    return any(kw in ctype for kw in NON_QUANTITATIVE_KEYWORDS)


def _audit_point(pt: Dict[str, Any], label: str, errors: List[str], warnings: List[str]) -> None:
    if not pt.get("figure_id"):
        errors.append(f"{label}: missing 'figure_id'")
    if "panel" not in pt or pt.get("panel") in (None, ""):
        errors.append(f"{label}: missing 'panel' identifier (use 'main' or 'A'/'B' etc.)")

    raw_prec = str(pt.get("precision_type", "")).strip()
    prec = PRECISION_ALIASES.get(raw_prec)
    if not prec:
        errors.append(
            f"{label}: invalid or missing 'precision_type' ({raw_prec!r}); "
            "expected exact_reported | visual_estimate | unreadable | not_applicable"
        )
        return

    vals = _extract_axis_values(pt)

    # 1. Non-quantitative / photo / schematic
    if prec == "not_applicable":
        for ak, av in vals.items():
            if av is not None and pt.get("measurement_kind") != "scale_bar":
                errors.append(f"{label}: not_applicable entry must not fabricate numeric curve value {ak}={av!r}")
        if not (pt.get("reason") or pt.get("figure_type") or pt.get("chart_type")):
            warnings.append(f"{label}: not_applicable entry should state 'figure_type' or 'reason'")
        return

    # 2. Unreadable / occluded / clipped
    if prec == "unreadable":
        for ak, av in vals.items():
            if av is not None:
                errors.append(f"{label}: unreadable point must have null value for '{ak}' (got {av!r}; never zero-fill or fabricate)")
        if not isinstance(pt.get("reason"), str) or not pt["reason"].strip():
            errors.append(f"{label}: unreadable point missing non-empty 'reason'")
        return

    # 3. Quantitative point checks (exact_reported | visual_estimate)
    axis_units = pt.get("axis_units")
    if axis_units is None or (isinstance(axis_units, str) and not axis_units.strip()) or (isinstance(axis_units, dict) and not axis_units):
        errors.append(f"{label}: missing 'axis_units' (use 'unreported' if absent in source, never omit)")

    if not vals:
        errors.append(f"{label}: quantitative point missing numeric values (x/y/value/values)")

    # Dual-y-axis binding check
    is_dual_y = bool(pt.get("dual_y") or pt.get("dual_axis") or (
        isinstance(pt.get("axis_scale"), str) and "dual" in pt["axis_scale"].lower()
    ))
    if is_dual_y and not pt.get("y_axis") and "y1" not in vals and "y2" not in vals:
        errors.append(f"{label}: dual-y-axis point must specify 'y_axis' ('left' or 'right') or 'y1'/'y2'")

    # Unit/scale mismatch between point-level unit and axis_units
    if isinstance(axis_units, dict):
        unit_pairs = [
            ("x", pt.get("x_unit"), axis_units.get("x")),
            ("y", pt.get("y_unit") or pt.get("unit"), axis_units.get("y")),
        ]
        for ax, pu, au in unit_pairs:
            if pu and au and _normalize_unit(pu) != _normalize_unit(au):
                factor = _unit_conversion_factor(str(pu), str(au))
                if factor is not None and abs(factor - 1.0) > 1e-12:
                    errors.append(
                        f"{label}: unit/scale mismatch on {ax}-axis — point unit {pu!r} vs axis unit {au!r} "
                        f"(factor {factor:g}x)"
                    )
                else:
                    errors.append(f"{label}: unit mismatch on {ax}-axis — point unit {pu!r} vs axis unit {au!r}")

    # Axis scale & limits checks
    axis_scale = pt.get("axis_scale")
    axis_limits = pt.get("axis_limits")
    ub = pt.get("uncertainty_bound")

    if prec == "visual_estimate":
        if not axis_scale:
            errors.append(f"{label}: visual_estimate missing 'axis_scale' (e.g. 'linear' or 'log10')")
        if ub is None:
            errors.append(f"{label}: visual_estimate missing mandatory positive 'uncertainty_bound' (± half-tick)")
        elif _is_number(ub):
            if float(ub) <= 0:
                errors.append(f"{label}: visual_estimate 'uncertainty_bound' must be > 0 (got {ub!r})")
        elif isinstance(ub, dict):
            if not ub:
                errors.append(f"{label}: visual_estimate 'uncertainty_bound' dict cannot be empty")
            for uk, uv in ub.items():
                if not _is_number(uv) or float(uv) <= 0:
                    errors.append(f"{label}: visual_estimate uncertainty_bound[{uk!r}] must be > 0 (got {uv!r})")
        else:
            errors.append(f"{label}: visual_estimate 'uncertainty_bound' must be positive number or per-axis dict")

        # Catch fabricated exact decimals (4+ decimal places) on visually estimated points
        for ak, av in vals.items():
            if _decimal_places(av) >= 4:
                errors.append(
                    f"{label}: visual_estimate {ak}={av!r} has >=4 decimal places (fabricated exact precision "
                    "without an exact reported source)"
                )

    if prec == "exact_reported":
        if not pt.get("source_location"):
            warnings.append(f"{label}: exact_reported point should include 'source_location'")

    # Validate scale types, log-axis positivity, and axis_limits bounds
    scales_map: Dict[str, str] = {}
    if isinstance(axis_scale, str) and axis_scale.strip():
        s_low = axis_scale.strip().lower()
        if s_low not in VALID_SCALES and "dual" not in s_low:
            warnings.append(f"{label}: unrecognized axis_scale {axis_scale!r}")
        for ak in vals:
            scales_map[ak] = s_low
    elif isinstance(axis_scale, dict):
        for ak, sv in axis_scale.items():
            s_low = str(sv).strip().lower()
            if s_low not in VALID_SCALES:
                warnings.append(f"{label}: unrecognized axis_scale[{ak!r}]={sv!r}")
            scales_map[str(ak)] = s_low

    for ak, av in vals.items():
        num = _parse_leading_number(av)
        if av is None:
            continue
        if num is None:
            warnings.append(f"{label}: non-numeric value for {ak}={av!r}")
            continue
        if scales_map.get(ak) in LOG_SCALES and num <= 0:
            errors.append(f"{label}: {ak}={num} is <= 0 on logarithmic axis ({scales_map[ak]})")
        if isinstance(axis_limits, dict) and ak in axis_limits:
            lim = axis_limits[ak]
            if isinstance(lim, (list, tuple)) and len(lim) == 2 and _is_number(lim[0]) and _is_number(lim[1]):
                lo, hi = min(float(lim[0]), float(lim[1])), max(float(lim[0]), float(lim[1]))
                tol = 0.0
                if _is_number(ub):
                    tol = float(ub)
                elif isinstance(ub, dict) and _is_number(ub.get(ak)):
                    tol = float(ub[ak])
                if num < lo - tol - 1e-9 or num > hi + tol + 1e-9:
                    errors.append(f"{label}: {ak}={num} outside axis_limits [{lo}, {hi}] (tol={tol})")

    # Error-bar semantics check
    eb = pt.get("error_bar")
    if eb is not None:
        if isinstance(eb, dict):
            eb_type = str(eb.get("type") or eb.get("metric") or "").strip().lower()
            if not eb_type:
                errors.append(f"{label}: error_bar missing 'type' (use SD/SEM/95% CI/IQR/range/unreported)")
            elif eb_type not in VALID_ERROR_BAR_TYPES:
                warnings.append(f"{label}: unrecognized error_bar.type {eb_type!r}")
            if eb_type == "unreported":
                warnings.append(f"{label}: error_bar type is 'unreported' — ensure logged in uncertainties")
            eb_val = eb.get("value")
            if eb_val is not None:
                eb_num = _parse_leading_number(eb_val)
                if eb_num is not None and eb_num < 0:
                    errors.append(f"{label}: error_bar.value cannot be negative ({eb_val!r})")
        elif _is_number(eb):
            errors.append(f"{label}: numeric error_bar={eb!r} without 'type' (SD/SEM/95% CI/IQR/unreported)")
    elif pt.get("has_error_bars") is True:
        errors.append(f"{label}: has_error_bars=true but 'error_bar' definition (SD/SEM/95% CI/unreported) is missing")

    # Legend contradiction
    if pt.get("legend_missing") is True and pt.get("series"):
        errors.append(f"{label}: legend_missing=true conflicts with confident series assignment {pt.get('series')!r}")


def cmd_verify_extractions(args: argparse.Namespace) -> int:
    src = Path(args.extractions)
    if not src.exists():
        _emit_report({"passed": False, "errors": [f"Extractions file not found: {src}"], "warnings": []}, args.out)
        return 2
    try:
        doc = json.loads(_read_text_any(src))
    except json.JSONDecodeError as exc:
        _emit_report({"passed": False, "errors": [f"Invalid JSON: {exc}"], "warnings": []}, args.out)
        return 2

    points = _extract_points_from_doc(doc)
    errors: List[str] = []
    warnings: List[str] = []
    if not points:
        warnings.append("No data points found to verify")

    for idx, pt in enumerate(points):
        _audit_point(pt, f"points[{idx}]", errors, warnings)

    passed = len(errors) == 0
    report = {
        "passed": passed,
        "points_checked": len(points),
        "errors": errors,
        "warnings": warnings,
    }
    _emit_report(report, args.out)
    return 0 if (passed or not args.strict) else 2


def _audit_single_table(tbl: Dict[str, Any], label: str, errors: List[str], warnings: List[str], findings: List[Dict[str, Any]]) -> None:
    headers = tbl.get("headers") or tbl.get("columns") or []
    rows = tbl.get("rows") or tbl.get("data") or []
    if not isinstance(headers, list) or not isinstance(rows, list):
        errors.append(f"{label}: 'headers' and 'rows' must be lists")
        return

    tid = tbl.get("table_id") or tbl.get("id") or label
    ncols = len(headers)

    # 1. Column alignment check
    for r_idx, row in enumerate(rows):
        if isinstance(row, list) and ncols > 0 and len(row) != ncols:
            errors.append(f"{label} ({tid}) row[{r_idx}]: column count {len(row)} != header count {ncols}")

    # 2. Missing unit check
    units = tbl.get("units")
    if isinstance(units, str) and units.strip() in {"?", "unknown"}:
        warnings.append(f"{label} ({tid}): ambiguous unit {units!r}; use 'unreported' if absent in source")

    # 3. Footnote/significance marker check
    footnotes = tbl.get("footnotes")
    if isinstance(footnotes, (dict, list)):
        fn_text = json.dumps(footnotes, ensure_ascii=False)
        used_markers: set = set()
        for cell in headers:
            m = FOOTNOTE_MARK_RE.search(str(cell).strip())
            if m:
                used_markers.add(m.group(1))
        for row in rows:
            if isinstance(row, list):
                for cell in row:
                    m = FOOTNOTE_MARK_RE.search(str(cell).strip())
                    if m:
                        used_markers.add(m.group(1))
        for mk in sorted(used_markers):
            if mk not in fn_text:
                warnings.append(f"{label} ({tid}): marker {mk!r} appears in table cells/headers but not in 'footnotes'")

    if not rows or ncols < 2:
        return

    # 4. Row-wise Total/Sum column check (e.g., last column is "Total" / "Sum")
    total_col_idx: Optional[int] = None
    for c_idx, h in enumerate(headers):
        if c_idx > 0 and TOTAL_LABEL_RE.match(str(h).strip()):
            total_col_idx = c_idx
            break

    if total_col_idx is not None and total_col_idx >= 2:
        for r_idx, row in enumerate(rows):
            if not isinstance(row, list) or len(row) <= total_col_idx:
                continue
            row_label = str(row[0]).strip()
            reported_tot = _parse_leading_number(row[total_col_idx])
            if reported_tot is None:
                continue
            parts: List[float] = []
            all_parsed = True
            for c_idx in range(1, total_col_idx):
                v = _parse_leading_number(row[c_idx])
                if v is None:
                    all_parsed = False
                    break
                parts.append(v)
            if all_parsed and len(parts) >= 2:
                calc = sum(parts)
                tol = max(0.02 * max(abs(reported_tot), 1.0), 0.5 * len(parts) * 0.1)
                if abs(calc - reported_tot) > tol:
                    msg = (
                        f"{label} ({tid}) row[{r_idx}] ({row_label}): sum of columns 1..{total_col_idx-1} "
                        f"is {calc:g} vs reported Total {reported_tot:g} (flag in uncertainties without altering verbatim table)"
                    )
                    errors.append(msg)
                    findings.append({"type": "row_sum_mismatch", "table_id": tid, "row": r_idx, "computed": calc, "reported": reported_tot})

    # 5. Column-wise Total/Sum row check + percentage sum check
    total_row_idx: Optional[int] = None
    for r_idx, row in enumerate(rows):
        if isinstance(row, list) and row and TOTAL_LABEL_RE.match(str(row[0]).strip()):
            total_row_idx = r_idx
            break

    data_rows = [r for i, r in enumerate(rows) if i != total_row_idx and isinstance(r, list)]

    for c_idx in range(1, ncols):
        header_str = str(headers[c_idx]).strip()
        is_pct_col = "%" in header_str or "percent" in header_str.lower() or "proportion (%)" in header_str.lower()
        col_vals: List[float] = []
        col_has_pct_symbol = False
        for r in data_rows:
            if c_idx >= len(r):
                continue
            raw_cell = str(r[c_idx]).strip()
            if "%" in raw_cell:
                col_has_pct_symbol = True
            v = _parse_leading_number(r[c_idx])
            if v is not None:
                col_vals.append(v)

        if total_row_idx is not None and c_idx < len(rows[total_row_idx]):
            rep_tot = _parse_leading_number(rows[total_row_idx][c_idx])
            if rep_tot is not None and len(col_vals) >= 2:
                calc = sum(col_vals)
                tol = max(0.02 * max(abs(rep_tot), 1.0), 0.5 * len(col_vals) * 0.1)
                if abs(calc - rep_tot) > tol:
                    msg = (
                        f"{label} ({tid}) col[{c_idx}] ({header_str}): column sum is {calc:g} "
                        f"vs reported Total row {rep_tot:g}"
                    )
                    errors.append(msg)
                    findings.append({"type": "column_sum_mismatch", "table_id": tid, "col": c_idx, "computed": calc, "reported": rep_tot})

        # Percentage partition check when table explicitly marks a percentage distribution/total
        if (is_pct_col or col_has_pct_symbol) and len(col_vals) >= 2:
            if total_row_idx is not None or tbl.get("is_percentage_partition") is True:
                calc_pct = sum(col_vals)
                # Allow 1% rounding slack per 2 rows, minimum 2.0 percentage points
                pct_tol = max(2.0, 0.5 * len(col_vals))
                if abs(calc_pct - 100.0) > pct_tol:
                    msg = (
                        f"{label} ({tid}) col[{c_idx}] ({header_str}): percentage column sums to "
                        f"{calc_pct:.2f}% (expected ~100% ± {pct_tol:.1f}%)"
                    )
                    errors.append(msg)
                    findings.append({"type": "percentage_sum_mismatch", "table_id": tid, "col": c_idx, "computed_pct": calc_pct})


def _audit_reconciliations(
    reconciliations: List[Any],
    uncertainties: List[Any],
    tolerance: float,
    errors: List[str],
    warnings: List[str],
    findings: List[Dict[str, Any]],
) -> int:
    checked = 0
    unc_text = json.dumps(uncertainties, ensure_ascii=False).lower()

    for idx, rec in enumerate(reconciliations):
        if not isinstance(rec, dict):
            continue
        checked += 1
        label = f"reconciliations[{idx}]"
        status = str(rec.get("status", "")).strip().lower()

        # 1. Trend/direction contradiction check
        f_trend = str(rec.get("figure_trend", "")).strip().lower()
        r_trend = str(rec.get("reference_trend") or rec.get("text_trend") or "").strip().lower()
        if f_trend and r_trend and (
            (f_trend, r_trend) in OPPOSITE_TREND_PAIRS or (r_trend, f_trend) in OPPOSITE_TREND_PAIRS
        ):
            if status not in ("conflict", "contradiction"):
                msg = f"{label}: trend contradiction (figure={f_trend!r} vs text/table={r_trend!r}) must be flagged status='conflict'"
                errors.append(msg)
                findings.append({"type": "trend_contradiction", "index": idx, "figure_trend": f_trend, "reference_trend": r_trend})

        # 2. Numeric & unit reconciliation check
        fv = _parse_leading_number(rec.get("figure_value"))
        rv = _parse_leading_number(rec.get("reference_value"))
        fu = str(rec.get("figure_unit") or "").strip()
        ru = str(rec.get("reference_unit") or "").strip()
        if fv is None or rv is None:
            continue

        unit_factor = _unit_conversion_factor(ru, fu) if (fu and ru) else 1.0
        if fu and ru and _normalize_unit(fu) != _normalize_unit(ru):
            if status == "consistent":
                msg = f"{label}: unit/scale mismatch ({fu!r} vs {ru!r}) cannot be marked 'consistent' without conversion or conflict flag"
                errors.append(msg)
                findings.append({"type": "unit_scale_mismatch", "index": idx, "figure_unit": fu, "reference_unit": ru})
                continue
            if status == "unit_converted" and unit_factor is not None:
                rv_cmp = rv * unit_factor
            elif rec.get("converted_reference_value") is not None:
                rv_cmp = _parse_leading_number(rec.get("converted_reference_value"))
                if rv_cmp is None:
                    rv_cmp = rv
            else:
                rv_cmp = rv
        else:
            rv_cmp = rv

        bound = _parse_leading_number(rec.get("figure_uncertainty_bound")) or 0.0
        eff_tol = max(tolerance, bound)
        diff = abs(fv - rv_cmp)

        if diff > eff_tol + 1e-9:
            if status in ("consistent", "unit_converted"):
                msg = (
                    f"{label}: text-vs-figure contradiction — figure_value={fv:g} vs reference_value={rv_cmp:g} "
                    f"(diff={diff:g} > tol={eff_tol:g}) but marked status={status!r}; flag 'conflict'"
                )
                errors.append(msg)
                findings.append({"type": "text_vs_figure_contradiction", "index": idx, "figure_value": fv, "reference_value": rv_cmp, "diff": diff})
            elif status in ("conflict", "contradiction"):
                if not rec.get("conflict_note"):
                    warnings.append(f"{label}: conflict entry should include a concise 'conflict_note'")
                if "conflict" not in unc_text and "contradict" not in unc_text and "discrep" not in unc_text:
                    warnings.append(f"{label}: conflict flagged in reconciliations but no conflict/discrepancy noted in 'uncertainties'")

    return checked


def cmd_audit_tables(args: argparse.Namespace) -> int:
    src = Path(args.input)
    if not src.exists():
        _emit_report({"passed": False, "errors": [f"Input file not found: {src}"], "warnings": []}, args.out)
        return 2
    try:
        doc = json.loads(_read_text_any(src))
    except json.JSONDecodeError as exc:
        _emit_report({"passed": False, "errors": [f"Invalid JSON: {exc}"], "warnings": []}, args.out)
        return 2
    if not isinstance(doc, dict):
        _emit_report({"passed": False, "errors": ["Top-level JSON must be an object"], "warnings": []}, args.out)
        return 2

    res = doc.get("result") if isinstance(doc.get("result"), dict) else doc
    tables = res.get("literal_tables") or res.get("tables") or doc.get("literal_tables") or doc.get("tables") or []
    recs = res.get("reconciliations") or doc.get("reconciliations") or []
    uncertainties = doc.get("uncertainties") if isinstance(doc.get("uncertainties"), list) else []

    errors: List[str] = []
    warnings: List[str] = []
    findings: List[Dict[str, Any]] = []

    if isinstance(tables, list):
        for idx, tbl in enumerate(tables):
            if isinstance(tbl, dict):
                _audit_single_table(tbl, f"tables[{idx}]", errors, warnings, findings)
    else:
        errors.append("'literal_tables' / 'tables' must be a list")

    rec_checked = 0
    if isinstance(recs, list):
        rec_checked = _audit_reconciliations(recs, uncertainties, float(args.tolerance), errors, warnings, findings)
    else:
        errors.append("'reconciliations' must be a list")

    passed = len(errors) == 0
    report = {
        "passed": passed,
        "tables_checked": len(tables) if isinstance(tables, list) else 0,
        "reconciliations_checked": rec_checked,
        "findings": findings,
        "errors": errors,
        "warnings": warnings,
    }
    _emit_report(report, args.out)
    return 0 if (passed or not args.strict) else 2


def _collect_blocking_issues(result_doc: Dict[str, Any]) -> List[str]:
    issues: List[str] = []
    uncertainties = result_doc.get("uncertainties", [])
    if isinstance(uncertainties, list):
        for idx, item in enumerate(uncertainties):
            if not isinstance(item, dict):
                continue
            scope = str(item.get("scope", "")).strip().lower()
            if scope in NON_BLOCKING_SCOPES:
                continue
            cat = str(item.get("category", "")).strip().lower()
            if item.get("blocking") is True or cat in BLOCKING_UNCERTAINTY_CATEGORIES:
                issues.append(f"uncertainties[{idx}] ({cat or 'blocking'})")

    def walk(obj: Any, path: str) -> None:
        if isinstance(obj, dict):
            scope = str(obj.get("scope", "")).strip().lower()
            if scope in NON_BLOCKING_SCOPES:
                return
            prec = str(obj.get("precision_type", "")).strip().lower()
            if prec in ("unreadable", "unreadable_or_missing"):
                issues.append(f"{path}.precision_type={prec}")
            if obj.get("readable") is False:
                issues.append(f"{path}.readable=false")
            if str(obj.get("status", "")).strip().lower() in ("unreadable", "corrupt", "missing"):
                issues.append(f"{path}.status={obj.get('status')}")
            for flag in ("missing_legend", "missing_units", "missing_source_data", "unreadable_panel"):
                if obj.get(flag) is True:
                    issues.append(f"{path}.{flag}=true")
            for k, v in obj.items():
                if k in ("unprovided_figures", "out_of_scope_figures"):
                    continue
                walk(v, f"{path}.{k}")
        elif isinstance(obj, list):
            for i, elem in enumerate(obj):
                walk(elem, f"{path}[{i}]")

    if "result" in result_doc:
        walk(result_doc["result"], "result")
    return issues


def cmd_verify_result(args: argparse.Namespace) -> int:
    src = Path(args.result)
    if not src.exists():
        _emit_report({"passed": False, "errors": [f"Result file not found: {src}"], "warnings": []}, args.out)
        return 2
    try:
        doc = json.loads(_read_text_any(src))
    except json.JSONDecodeError as exc:
        _emit_report({"passed": False, "errors": [f"Invalid JSON: {exc}"], "warnings": []}, args.out)
        return 2
    if not isinstance(doc, dict):
        _emit_report({"passed": False, "errors": ["result.json top-level must be a JSON object"], "warnings": []}, args.out)
        return 2

    errors: List[str] = []
    warnings: List[str] = []
    table_findings: List[Dict[str, Any]] = []
    rec_findings: List[Dict[str, Any]] = []

    case_id = doc.get("case_id")
    if not isinstance(case_id, str) or not case_id.strip():
        errors.append("Missing or empty required field 'case_id'")

    status = doc.get("status")
    if status not in VALID_STATUSES:
        errors.append(f"Invalid 'status' ({status!r}); must be one of {sorted(VALID_STATUSES)}")

    if "result" not in doc or doc["result"] is None:
        errors.append("Missing required field 'result'")

    # Contract-friendly sources validation: accepts strings OR dicts, /input/... OR relative paths
    sources = doc.get("sources")
    if sources is not None:
        if not isinstance(sources, list):
            errors.append("'sources' must be a list when present")
        else:
            if status == "answered" and len(sources) == 0:
                warnings.append("status='answered' has empty 'sources' list")
            for idx, s in enumerate(sources):
                if isinstance(s, str):
                    if not s.strip():
                        errors.append(f"sources[{idx}] is an empty string")
                elif isinstance(s, dict):
                    if not any(isinstance(s.get(k), str) and s[k].strip() for k in ("id", "source_id", "path", "file", "name")):
                        errors.append(f"sources[{idx}] object must include a non-empty identifier or path")
                    sha = s.get("sha256")
                    if sha is not None and isinstance(sha, str) and sha.strip():
                        if not SHA256_RE.match(sha.strip()) and "synthetic" not in sha.lower():
                            errors.append(f"sources[{idx}].sha256 is not a valid 64-char lowercase hex digest (got {sha!r})")
                else:
                    errors.append(f"sources[{idx}] must be a string or object")

    # Contract-friendly uncertainties: accepts strings OR dicts
    uncertainties = doc.get("uncertainties")
    if uncertainties is None:
        warnings.append("Field 'uncertainties' not present (recommended for full contract compliance)")
    elif not isinstance(uncertainties, list):
        errors.append("'uncertainties' must be a list")

    # Contract-friendly claims: checks core grounding without forcing foreign claim_id/statement walls
    claims = doc.get("claims")
    if claims is not None:
        if not isinstance(claims, list):
            errors.append("'claims' must be a list")
        else:
            if status == "answered" and len(claims) == 0:
                warnings.append("status='answered' has empty 'claims' list")
            for idx, c in enumerate(claims):
                if isinstance(c, dict):
                    if not (isinstance(c.get("evidence"), str) and c["evidence"].strip()):
                        warnings.append(f"claims[{idx}] missing non-empty 'evidence'")
                    if not (isinstance(c.get("location"), str) and c["location"].strip()):
                        warnings.append(f"claims[{idx}] missing non-empty 'location'")
                elif isinstance(c, str):
                    if not c.strip():
                        errors.append(f"claims[{idx}] is an empty string")
                else:
                    errors.append(f"claims[{idx}] must be an object or string")

    # Optional scope cross-check (case_id + any case-declared output_contract keys)
    if args.scope:
        scope_path = Path(args.scope)
        if not scope_path.exists():
            errors.append(f"Scope file not found: {scope_path}")
        else:
            try:
                scope_doc = json.loads(_read_text_any(scope_path))
            except json.JSONDecodeError as exc:
                errors.append(f"Invalid scope JSON: {exc}")
                scope_doc = {}
            expected_cid = scope_doc.get("case_id")
            if expected_cid and case_id != expected_cid:
                errors.append(f"case_id mismatch: result has {case_id!r}, case.json has {expected_cid!r}")
            contract = scope_doc.get("output_contract")
            if isinstance(contract, dict):
                for ck in contract:
                    if ck not in doc:
                        errors.append(f"Missing case output_contract required field {ck!r}")

    # Embedded figure, table, and reconciliation audits (when present)
    res_obj = doc.get("result")
    if isinstance(res_obj, dict):
        figs = res_obj.get("figures")
        if isinstance(figs, list):
            for f_idx, fig in enumerate(figs):
                if not isinstance(fig, dict):
                    continue
                is_nq = _is_non_quantitative_figure(fig)
                dps = fig.get("data_points")
                if isinstance(dps, list):
                    for dp_idx, dp in enumerate(dps):
                        if not isinstance(dp, dict):
                            continue
                        merged = dict(dp)
                        for inherit_k in ("figure_id", "panel", "axis_units", "axis_scale", "axis_limits", "dual_y", "dual_axis"):
                            if inherit_k not in merged and inherit_k in fig:
                                merged[inherit_k] = fig[inherit_k]
                        if is_nq and str(merged.get("precision_type", "")).strip() != "not_applicable" and merged.get("measurement_kind") != "scale_bar":
                            errors.append(
                                f"result.figures[{f_idx}].data_points[{dp_idx}]: non-quantitative figure must not "
                                "contain fabricated quantitative curve points (mark precision_type='not_applicable')"
                            )
                        else:
                            _audit_point(merged, f"result.figures[{f_idx}].data_points[{dp_idx}]", errors, warnings)

        tables = res_obj.get("literal_tables") or res_obj.get("tables")
        if isinstance(tables, list):
            for t_idx, tbl in enumerate(tables):
                if isinstance(tbl, dict):
                    _audit_single_table(tbl, f"result.literal_tables[{t_idx}]", errors, warnings, table_findings)

        recs = res_obj.get("reconciliations")
        if isinstance(recs, list) and recs:
            _audit_reconciliations(
                recs, uncertainties if isinstance(uncertainties, list) else [], 1e-9, errors, warnings, rec_findings
            )

    # Honest status enforcement
    blocking = _collect_blocking_issues(doc)
    if blocking and status == "answered":
        errors.append(
            "status='answered' is incompatible with in-scope blocking issues "
            f"({', '.join(blocking[:5])}); use 'partial' or 'insufficient_evidence'"
        )
    if status in ("partial", "insufficient_evidence", "input_error") and isinstance(uncertainties, list) and len(uncertainties) == 0:
        errors.append(f"status={status!r} must document at least one reason in 'uncertainties'")

    passed = len(errors) == 0
    report = {
        "passed": passed,
        "case_id": case_id,
        "status": status,
        "blocking_issues_detected": blocking,
        "table_findings": table_findings,
        "reconciliation_findings": rec_findings,
        "errors": errors,
        "warnings": warnings,
    }
    _emit_report(report, args.out)
    return 0 if (passed or not args.strict) else 2


def _emit_report(report: Dict[str, Any], out_path: Optional[str]) -> None:
    text = json.dumps(report, ensure_ascii=False, indent=2)
    if out_path:
        p = Path(out_path)
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text(text + "\n", encoding="utf-8")
    print(text)


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="figure_audit.py",
        description="Lean, contract-friendly scientific figure & table auditor (non-blocking by default).",
    )
    sub = parser.add_subparsers(dest="command", required=True)

    p_assets = sub.add_parser("inspect-assets", help="Inventory and verify figure/source assets.")
    p_assets.add_argument("--dir", required=True, help="Directory containing input assets.")
    p_assets.add_argument("--scope", help="Optional case.json or organizer_supplied_scope JSON.")
    p_assets.add_argument("--out", help="Optional path to write JSON report.")
    p_assets.add_argument("--strict", action="store_true", help="Exit 2 on audit errors (default: non-blocking exit 0).")
    p_assets.set_defaults(func=cmd_inspect_assets)

    p_ext = sub.add_parser("verify-extractions", help="Audit extracted figure/table data points.")
    p_ext.add_argument("--extractions", required=True, help="JSON file of extracted data points.")
    p_ext.add_argument("--out", help="Optional path to write JSON report.")
    p_ext.add_argument("--strict", action="store_true", help="Exit 2 on audit errors (default: non-blocking exit 0).")
    p_ext.set_defaults(func=cmd_verify_extractions)

    p_tbl = sub.add_parser("audit-tables", help="Audit literal table sums/percentages and figure-vs-text/table reconciliations.")
    p_tbl.add_argument("--input", required=True, help="JSON file containing literal_tables and/or reconciliations (or result.json).")
    p_tbl.add_argument("--tolerance", type=float, default=1e-9, help="Numeric match tolerance (default 1e-9).")
    p_tbl.add_argument("--out", help="Optional path to write JSON report.")
    p_tbl.add_argument("--strict", action="store_true", help="Exit 2 on audit errors (default: non-blocking exit 0).")
    p_tbl.set_defaults(func=cmd_audit_tables)

    p_res = sub.add_parser("verify-result", help="Contract-friendly audit of result.json.")
    p_res.add_argument("--result", required=True, help="Path to result.json.")
    p_res.add_argument("--scope", help="Optional case.json for case_id and output_contract check.")
    p_res.add_argument("--out", help="Optional path to write JSON report.")
    p_res.add_argument("--strict", action="store_true", help="Exit 2 on audit errors (default: non-blocking exit 0).")
    p_res.set_defaults(func=cmd_verify_result)

    return parser


def main(argv: Optional[List[str]] = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)
    return int(args.func(args))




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
