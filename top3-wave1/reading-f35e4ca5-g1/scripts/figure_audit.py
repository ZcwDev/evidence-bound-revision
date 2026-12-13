#!/usr/bin/env python3
"""Deterministic scientific figure asset & extraction auditor.

Pure Python 3 standard-library CLI for auditing scientific chart/figure parsing
inputs, extracted numeric/categorical data points, and final Harbor result.json
deliverables.

Subcommands:
  inspect-assets      Inventory PNG/JPG/SVG/PDF/XML/CSV/JSON assets, compute
                      SHA-256 and pure-stdlib dimensions/SVG text metadata, and
                      flag corrupt/unreadable/missing files honestly.
  verify-extractions  Validate extracted figure/table points for provenance,
                      precision_type (exact_reported|visual_estimate|unreadable),
                      explicit uncertainty bounds, false-precision rejection,
                      axis units, scale/error-bar/legend consistency, and axis
                      limit bounds.
  verify-result       Validate result.json against output_contract fields and
                      enforce partial/insufficient_evidence when unreadable
                      panels, missing legends/units, or missing source data
                      affect in-scope objects.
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
    ".png": "png",
    ".jpg": "jpeg",
    ".jpeg": "jpeg",
    ".svg": "svg",
    ".pdf": "pdf",
    ".xml": "xml",
    ".csv": "csv",
    ".tsv": "tsv",
    ".json": "json",
}

PRECISION_ALIASES = {
    "exact_reported": "exact_reported",
    "exact_reported_value": "exact_reported",
    "visual_estimate": "visual_estimate",
    "unreadable": "unreadable",
    "unreadable_or_missing": "unreadable",
}

VALID_STATUSES = {"answered", "partial", "insufficient_evidence", "input_error"}
VALID_SCALES = {"linear", "log", "log10", "ln", "symlog", "categorical", "ordinal", "none", "not_applicable"}
LOG_SCALES = {"log", "log10", "ln"}

BLOCKING_UNCERTAINTY_CATEGORIES = {
    "unreadable_panel",
    "unreadable_or_missing",
    "missing_legend",
    "missing_units",
    "missing_source_data",
    "corrupt_asset",
    "unparsed_required_object",
}

NON_BLOCKING_SCOPES = {
    "unprovided_figure",
    "unprovided_figure_out_of_scope",
    "out_of_scope",
}


def sha256_file(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as fh:
        for chunk in iter(lambda: fh.read(65536), b""):
            h.update(chunk)
    return h.hexdigest()


def parse_png_header(data: bytes) -> Tuple[Optional[Dict[str, Any]], Optional[str]]:
    if len(data) < 24:
        return None, "PNG file truncated (< 24 bytes)"
    if data[:8] != b"\x89PNG\r\n\x1a\n":
        return None, "Invalid PNG signature"
    chunk_len, chunk_type = struct.unpack(">I4s", data[8:16])
    if chunk_type != b"IHDR" or chunk_len != 13:
        return None, f"Invalid PNG IHDR chunk (type={chunk_type!r}, len={chunk_len})"
    width, height, bit_depth, color_type, compression, flt, interlace = struct.unpack(
        ">IIBBBBB", data[16:29] if len(data) >= 29 else b"\x00" * 13
    )
    if len(data) < 29:
        return None, "PNG IHDR chunk truncated (< 29 bytes)"
    if width <= 0 or height <= 0:
        return None, f"Invalid PNG dimensions ({width}x{height})"
    return {
        "width": width,
        "height": height,
        "bit_depth": bit_depth,
        "color_type": color_type,
        "interlace": interlace,
    }, None


def parse_jpeg_header(data: bytes) -> Tuple[Optional[Dict[str, Any]], Optional[str]]:
    if len(data) < 4 or data[:2] != b"\xff\xd8":
        return None, "Invalid JPEG SOI signature"
    idx = 2
    n = len(data)
    sof_markers = {
        0xC0, 0xC1, 0xC2, 0xC3, 0xC5, 0xC6, 0xC7,
        0xC9, 0xCA, 0xCB, 0xCD, 0xCE, 0xCF,
    }
    while idx < n:
        while idx < n and data[idx] != 0xFF:
            idx += 1
        while idx < n and data[idx] == 0xFF:
            idx += 1
        if idx >= n:
            break
        marker = data[idx]
        idx += 1
        if marker in (0xD8, 0xD9) or (0xD0 <= marker <= 0xD7) or marker == 0x01:
            continue
        if idx + 2 > n:
            return None, "Truncated JPEG segment length"
        seg_len = struct.unpack(">H", data[idx : idx + 2])[0]
        if seg_len < 2 or idx + seg_len > n:
            return None, f"Invalid JPEG segment length ({seg_len})"
        if marker in sof_markers:
            if seg_len < 7:
                return None, "Truncated JPEG SOF segment"
            precision = data[idx + 2]
            height, width = struct.unpack(">HH", data[idx + 3 : idx + 7])
            components = data[idx + 7] if seg_len >= 8 else None
            if width <= 0 or height <= 0:
                return None, f"Invalid JPEG dimensions ({width}x{height})"
            return {
                "width": width,
                "height": height,
                "precision": precision,
                "components": components,
            }, None
        idx += seg_len
    return None, "JPEG SOF dimension marker not found"


def _parse_svg_length(val: Optional[str]) -> Optional[float]:
    if not val:
        return None
    m = re.match(r"^\s*([+-]?\d+(?:\.\d+)?)", val)
    if not m:
        return None
    try:
        return float(m.group(1))
    except ValueError:
        return None


def parse_svg_file(data: bytes) -> Tuple[Optional[Dict[str, Any]], Optional[str]]:
    try:
        text = data.decode("utf-8")
    except UnicodeDecodeError:
        return None, "SVG is not valid UTF-8"
    try:
        root = ET.fromstring(text)
    except ET.ParseError as exc:
        return None, f"Malformed SVG XML: {exc}"
    tag_local = root.tag.split("}")[-1].lower()
    if tag_local != "svg":
        return None, f"Expected <svg> root element, found <{tag_local}>"

    viewbox_raw = root.attrib.get("viewBox") or root.attrib.get("viewbox")
    viewbox = None
    vb_w = None
    vb_h = None
    if viewbox_raw:
        parts = re.split(r"[\s,]+", viewbox_raw.strip())
        if len(parts) == 4:
            try:
                viewbox = [float(p) for p in parts]
                vb_w, vb_h = viewbox[2], viewbox[3]
            except ValueError:
                viewbox = None

    width = _parse_svg_length(root.attrib.get("width")) or vb_w
    height = _parse_svg_length(root.attrib.get("height")) or vb_h

    text_nodes: List[str] = []
    for elem in root.iter():
        local = elem.tag.split("}")[-1].lower()
        if local in ("text", "tspan"):
            joined = "".join(elem.itertext()).strip()
            if joined:
                text_nodes.append(re.sub(r"\s+", " ", joined))

    # Deduplicate adjacent identical strings from nested <text><tspan>
    dedup_texts: List[str] = []
    for t in text_nodes:
        if not dedup_texts or dedup_texts[-1] != t:
            dedup_texts.append(t)

    return {
        "width": width,
        "height": height,
        "viewBox": viewbox,
        "text_node_count": len(dedup_texts),
        "text_samples": dedup_texts[:50],
    }, None


def parse_pdf_file(data: bytes) -> Tuple[Optional[Dict[str, Any]], Optional[str]]:
    if not data.startswith(b"%PDF-"):
        return None, "Invalid PDF header (missing %PDF-)"
    header_line = data[:16].splitlines()[0].decode("ascii", errors="replace")
    page_matches = re.findall(rb"/Type\s*/Page\b(?!s)", data)
    image_matches = re.findall(rb"/Subtype\s*/Image\b", data)
    return {
        "pdf_header": header_line,
        "estimated_pages": len(page_matches),
        "embedded_image_objects": len(image_matches),
    }, None


def parse_xml_file(data: bytes) -> Tuple[Optional[Dict[str, Any]], Optional[str]]:
    try:
        root = ET.fromstring(data)
    except ET.ParseError as exc:
        return None, f"Malformed XML: {exc}"
    fig_count = 0
    table_count = 0
    for elem in root.iter():
        local = elem.tag.split("}")[-1].lower()
        if local in ("fig", "figure"):
            fig_count += 1
        elif local in ("table-wrap", "table"):
            table_count += 1
    return {
        "root_tag": root.tag.split("}")[-1],
        "figure_elements": fig_count,
        "table_elements": table_count,
    }, None


def parse_csv_file(path: Path, delimiter: str) -> Tuple[Optional[Dict[str, Any]], Optional[str]]:
    try:
        with path.open("r", encoding="utf-8", newline="") as fh:
            reader = csv.reader(fh, delimiter=delimiter)
            rows = list(reader)
    except (UnicodeDecodeError, csv.Error) as exc:
        return None, f"CSV/TSV parse error: {exc}"
    if not rows:
        return None, "CSV/TSV file has no rows"
    return {
        "columns": rows[0],
        "column_count": len(rows[0]),
        "data_row_count": max(0, len(rows) - 1),
    }, None


def parse_json_file(data: bytes) -> Tuple[Optional[Dict[str, Any]], Optional[str]]:
    try:
        obj = json.loads(data.decode("utf-8"))
    except (UnicodeDecodeError, json.JSONDecodeError) as exc:
        return None, f"JSON parse error: {exc}"
    if isinstance(obj, dict):
        return {"json_type": "object", "top_level_keys": sorted(obj.keys())[:30]}, None
    if isinstance(obj, list):
        return {"json_type": "array", "length": len(obj)}, None
    return {"json_type": type(obj).__name__}, None


def inspect_single_asset(path: Path, base_dir: Path) -> Dict[str, Any]:
    rel_path = path.relative_to(base_dir).as_posix()
    ext = path.suffix.lower()
    asset_type = SUPPORTED_EXTENSIONS.get(ext, "other")

    if not path.exists():
        return {
            "path": rel_path,
            "type": asset_type,
            "readable": False,
            "status": "missing",
            "error": "File does not exist",
        }
    if path.is_symlink():
        return {
            "path": rel_path,
            "type": asset_type,
            "readable": False,
            "status": "unreadable",
            "error": "Symlink not permitted for audited assets",
        }

    size = path.stat().st_size
    digest = sha256_file(path)
    if size == 0:
        return {
            "path": rel_path,
            "type": asset_type,
            "size_bytes": 0,
            "sha256": digest,
            "readable": False,
            "status": "corrupt",
            "error": "Zero-byte file",
        }

    data = path.read_bytes()
    meta: Optional[Dict[str, Any]] = None
    err: Optional[str] = None

    if asset_type == "png":
        meta, err = parse_png_header(data)
    elif asset_type == "jpeg":
        meta, err = parse_jpeg_header(data)
    elif asset_type == "svg":
        meta, err = parse_svg_file(data)
    elif asset_type == "pdf":
        meta, err = parse_pdf_file(data)
    elif asset_type == "xml":
        meta, err = parse_xml_file(data)
    elif asset_type == "csv":
        meta, err = parse_csv_file(path, ",")
    elif asset_type == "tsv":
        meta, err = parse_csv_file(path, "\t")
    elif asset_type == "json":
        meta, err = parse_json_file(data)
    else:
        meta, err = {"note": "non-figure auxiliary file"}, None

    return {
        "path": rel_path,
        "type": asset_type,
        "size_bytes": size,
        "sha256": digest,
        "readable": err is None,
        "status": "ok" if err is None else "corrupt",
        "metadata": meta,
        "error": err,
    }


def cmd_inspect_assets(args: argparse.Namespace) -> int:
    root = Path(args.dir)
    if not root.exists() or not root.is_dir():
        report = {
            "passed": False,
            "dir": str(root),
            "error": f"Directory not found or not a directory: {root}",
            "assets": [],
            "scope_checks": [],
        }
        _emit_report(report, args.out)
        return 2

    assets: List[Dict[str, Any]] = []
    by_rel: Dict[str, Dict[str, Any]] = {}
    for path in sorted(root.rglob("*")):
        if not path.is_file() and not path.is_symlink():
            continue
        if path.suffix.lower() not in SUPPORTED_EXTENSIONS:
            continue
        entry = inspect_single_asset(path, root)
        assets.append(entry)
        by_rel[entry["path"]] = entry

    scope_checks: List[Dict[str, Any]] = []
    if args.scope:
        scope_path = Path(args.scope)
        if not scope_path.exists():
            scope_checks.append({
                "status": "error",
                "error": f"Scope file not found: {scope_path}",
            })
        else:
            scope_doc = json.loads(scope_path.read_text(encoding="utf-8"))
            supplied = scope_doc.get("organizer_supplied_scope", scope_doc)
            req_imgs = supplied.get("required_actual_image_files", [])
            for item in req_imgs:
                req_file = item.get("file") if isinstance(item, dict) else str(item)
                req_sha = item.get("sha256") if isinstance(item, dict) else None
                matched = by_rel.get(req_file)
                if matched is None:
                    # Also check by basename if --dir points directly into artifacts/
                    basename = Path(req_file).name
                    matched = by_rel.get(basename)
                if matched is None:
                    scope_checks.append({
                        "file": req_file,
                        "expected_sha256": req_sha,
                        "status": "missing",
                        "ok": False,
                        "error": f"Required image file missing: {req_file}",
                    })
                else:
                    sha_ok = (req_sha is None) or (matched.get("sha256") == req_sha)
                    ok = bool(matched.get("readable")) and sha_ok
                    scope_checks.append({
                        "file": req_file,
                        "matched_path": matched["path"],
                        "expected_sha256": req_sha,
                        "actual_sha256": matched.get("sha256"),
                        "readable": matched.get("readable"),
                        "sha256_match": sha_ok,
                        "status": "ok" if ok else ("sha256_mismatch" if not sha_ok else "corrupt"),
                        "ok": ok,
                    })

    unreadable = [a for a in assets if not a["readable"]]
    failed_scope = [s for s in scope_checks if not s.get("ok", False)]
    passed = (len(unreadable) == 0) and (len(failed_scope) == 0)

    report = {
        "passed": passed,
        "dir": str(root),
        "total_assets": len(assets),
        "readable_count": len(assets) - len(unreadable),
        "unreadable_count": len(unreadable),
        "assets": assets,
        "scope_checks": scope_checks,
    }
    _emit_report(report, args.out)
    return 0 if passed else 2


def _is_number(val: Any) -> bool:
    return isinstance(val, (int, float)) and not isinstance(val, bool) and math.isfinite(val)


def _count_decimal_places(val: Any) -> int:
    if isinstance(val, bool) or val is None:
        return 0
    s = str(val).strip()
    if "e" in s.lower():
        try:
            f = float(s)
            s = f"{f:.10f}".rstrip("0").rstrip(".")
        except ValueError:
            return 0
    if "." not in s:
        return 0
    frac = s.split(".", 1)[1].rstrip("0")
    return len(frac)


def _validate_numeric_against_bounds(
    axis_name: str,
    val: float,
    bounds: Any,
    tol: float,
    scale: Optional[str],
    prefix: str,
    errors: List[str],
) -> None:
    if scale in LOG_SCALES and val <= 0:
        errors.append(f"{prefix}: {axis_name}={val} is <= 0 on logarithmic axis ({scale})")
    if isinstance(bounds, list) and len(bounds) == 2 and _is_number(bounds[0]) and _is_number(bounds[1]):
        lo, hi = float(bounds[0]), float(bounds[1])
        if lo > hi:
            lo, hi = hi, lo
        if val < lo - tol or val > hi + tol:
            errors.append(
                f"{prefix}: {axis_name}={val} outside declared axis_limits [{lo}, {hi}] (tol={tol})"
            )


def _check_false_precision(
    axis_name: str,
    val: Any,
    bound: Optional[float],
    prefix: str,
    errors: List[str],
) -> None:
    decimals = _count_decimal_places(val)
    if decimals >= 4:
        # Reject 4+ decimal places on a visual estimate unless uncertainty_bound is ultra-fine (<= 1e-4)
        if bound is None or bound >= 1e-3:
            errors.append(
                f"{prefix}: visual_estimate {axis_name}={val} has {decimals} decimal places "
                f"(false precision without exact_reported source; uncertainty_bound={bound})"
            )


def _extract_axis_values(point: Dict[str, Any]) -> Dict[str, Any]:
    """Return axis->value mapping from either point['values'] dict or top-level x/y/value."""
    if isinstance(point.get("values"), dict):
        return point["values"]
    out: Dict[str, Any] = {}
    for k in ("x", "y", "z", "value"):
        if k in point and point[k] is not None:
            out[k] = point[k]
    return out


def _get_axis_bound(uncertainty_bound: Any, axis_name: str) -> Optional[float]:
    if _is_number(uncertainty_bound):
        return float(uncertainty_bound)
    if isinstance(uncertainty_bound, dict):
        v = uncertainty_bound.get(axis_name)
        if _is_number(v):
            return float(v)
    return None


def _get_axis_scale(axis_scale: Any, axis_name: str) -> Optional[str]:
    if isinstance(axis_scale, str):
        return axis_scale.strip().lower()
    if isinstance(axis_scale, dict):
        v = axis_scale.get(axis_name)
        if isinstance(v, str):
            return v.strip().lower()
    return None


def cmd_verify_extractions(args: argparse.Namespace) -> int:
    src = Path(args.extractions)
    if not src.exists():
        report = {"passed": False, "errors": [f"Extractions file not found: {src}"], "warnings": []}
        _emit_report(report, args.out)
        return 2

    try:
        payload = json.loads(src.read_text(encoding="utf-8"))
    except json.JSONDecodeError as exc:
        report = {"passed": False, "errors": [f"Invalid JSON: {exc}"], "warnings": []}
        _emit_report(report, args.out)
        return 2

    figure_axes_map: Dict[str, Dict[str, Any]] = {}
    if isinstance(payload, list):
        points = payload
    elif isinstance(payload, dict):
        points = payload.get("extractions", payload.get("data_points", []))
        if isinstance(payload.get("figures"), dict):
            figure_axes_map = payload["figures"]
    else:
        report = {"passed": False, "errors": ["Top-level JSON must be a list or object"], "warnings": []}
        _emit_report(report, args.out)
        return 2

    if not isinstance(points, list):
        report = {"passed": False, "errors": ["'extractions' / 'data_points' must be a list"], "warnings": []}
        _emit_report(report, args.out)
        return 2

    errors: List[str] = []
    warnings: List[str] = []
    counts = {"exact_reported": 0, "visual_estimate": 0, "unreadable": 0, "invalid": 0}

    for idx, pt in enumerate(points):
        prefix = f"point[{idx}]"
        if not isinstance(pt, dict):
            errors.append(f"{prefix}: entry must be a JSON object")
            counts["invalid"] += 1
            continue

        fig_id = pt.get("figure_id")
        panel = pt.get("panel")
        if not isinstance(fig_id, str) or not fig_id.strip():
            errors.append(f"{prefix}: missing or empty 'figure_id'")
        if not isinstance(panel, str) or not panel.strip():
            errors.append(f"{prefix}: missing or empty 'panel'")

        raw_prec = pt.get("precision_type")
        prec = PRECISION_ALIASES.get(str(raw_prec).strip()) if isinstance(raw_prec, str) else None
        if prec is None:
            errors.append(
                f"{prefix}: invalid or missing 'precision_type' ({raw_prec!r}); "
                "must be exact_reported, visual_estimate, or unreadable"
            )
            counts["invalid"] += 1
            continue
        counts[prec] += 1

        fig_meta = figure_axes_map.get(fig_id, {}) if isinstance(fig_id, str) else {}
        axis_units = pt.get("axis_units", fig_meta.get("axis_units"))
        axis_scale = pt.get("axis_scale", fig_meta.get("axis_scale"))
        axis_limits = pt.get("axis_limits", fig_meta.get("axis_limits"))
        values = _extract_axis_values(pt)

        # 1. Validate axis_units
        if prec != "unreadable":
            if not isinstance(axis_units, dict) or not axis_units:
                errors.append(f"{prefix}: missing or empty 'axis_units' dictionary")
            else:
                for ax_k, ax_u in axis_units.items():
                    if not isinstance(ax_u, str) or not ax_u.strip():
                        errors.append(f"{prefix}: axis_units[{ax_k!r}] must be a non-empty string")
                for val_k in values.keys():
                    if val_k not in axis_units and "value" not in axis_units:
                        errors.append(f"{prefix}: measured axis '{val_k}' missing from 'axis_units'")
        else:
            if "axis_units" not in pt and "axis_units" not in fig_meta:
                errors.append(f"{prefix}: 'axis_units' field must still be declared (may map to 'unreadable'/'unreported')")

        # 2. Validate axis_scale values if present
        if axis_scale is not None:
            if isinstance(axis_scale, str):
                if axis_scale.strip().lower() not in VALID_SCALES:
                    errors.append(f"{prefix}: unrecognized axis_scale {axis_scale!r}")
            elif isinstance(axis_scale, dict):
                for ax_k, sc_v in axis_scale.items():
                    if not isinstance(sc_v, str) or sc_v.strip().lower() not in VALID_SCALES:
                        errors.append(f"{prefix}: unrecognized axis_scale[{ax_k!r}]={sc_v!r}")
            else:
                errors.append(f"{prefix}: axis_scale must be a string or dict")

        # 3. Precision-specific rules
        if prec == "exact_reported":
            if not values:
                errors.append(f"{prefix}: exact_reported point must provide at least one extracted value")
            src_loc = pt.get("source_location") or pt.get("location")
            if not isinstance(src_loc, str) or not src_loc.strip():
                warnings.append(f"{prefix}: exact_reported point should include 'source_location'")

        elif prec == "visual_estimate":
            if not values:
                errors.append(f"{prefix}: visual_estimate point must provide at least one extracted value")
            if axis_scale is None:
                errors.append(f"{prefix}: visual_estimate must declare 'axis_scale' (e.g. linear/log)")

            ub = pt.get("uncertainty_bound")
            if ub is None:
                errors.append(f"{prefix}: visual_estimate MUST declare explicit 'uncertainty_bound'")
            elif _is_number(ub):
                if float(ub) <= 0:
                    errors.append(f"{prefix}: uncertainty_bound must be > 0 (got {ub})")
            elif isinstance(ub, dict):
                if not ub:
                    errors.append(f"{prefix}: uncertainty_bound dict cannot be empty")
                for ax_k, b_val in ub.items():
                    if not _is_number(b_val) or float(b_val) <= 0:
                        errors.append(f"{prefix}: uncertainty_bound[{ax_k!r}] must be a positive number (got {b_val!r})")
                for val_k, val_v in values.items():
                    if _is_number(val_v) and val_k not in ub:
                        errors.append(f"{prefix}: visual_estimate numeric axis '{val_k}' missing from uncertainty_bound")
            else:
                errors.append(f"{prefix}: uncertainty_bound must be a positive number or per-axis dict")

            for ax_k, val_v in values.items():
                if _is_number(val_v):
                    b_val = _get_axis_bound(ub, ax_k)
                    _check_false_precision(ax_k, val_v, b_val, prefix, errors)

        elif prec == "unreadable":
            # Must NOT fabricate or zero-fill numeric values
            for ax_k, val_v in values.items():
                if val_v is not None:
                    errors.append(
                        f"{prefix}: unreadable point MUST NOT contain fabricated or zero-filled value ({ax_k}={val_v!r})"
                    )
            reason = pt.get("reason") or pt.get("unreadable_reason")
            if not isinstance(reason, str) or not reason.strip():
                errors.append(f"{prefix}: unreadable point must provide a non-empty 'reason'")

        # 4. Validate numeric values against axis_limits & log-scale positivity
        if prec in ("exact_reported", "visual_estimate"):
            ub = pt.get("uncertainty_bound") if prec == "visual_estimate" else None
            for ax_k, val_v in values.items():
                if not _is_number(val_v):
                    continue
                sc = _get_axis_scale(axis_scale, ax_k)
                tol = _get_axis_bound(ub, ax_k) or 0.0
                lim = axis_limits.get(ax_k) if isinstance(axis_limits, dict) else None
                _validate_numeric_against_bounds(ax_k, float(val_v), lim, tol, sc, prefix, errors)

        # 5. Error-bar consistency
        eb = pt.get("error_bar")
        if eb is not None:
            if not isinstance(eb, dict):
                errors.append(f"{prefix}: 'error_bar' must be an object with 'type' and numeric bounds")
            else:
                eb_type = eb.get("type")
                if not isinstance(eb_type, str) or not eb_type.strip():
                    errors.append(f"{prefix}: error_bar missing 'type' (e.g. SD, SEM, 95% CI, unreported)")
                if "value" in eb and eb["value"] is not None:
                    if not _is_number(eb["value"]) or float(eb["value"]) < 0:
                        errors.append(f"{prefix}: error_bar.value must be non-negative (got {eb['value']!r})")
                elif "lower" in eb or "upper" in eb:
                    lo, hi = eb.get("lower"), eb.get("upper")
                    if not (_is_number(lo) and _is_number(hi)):
                        errors.append(f"{prefix}: asymmetric error_bar must have numeric 'lower' and 'upper'")
                    elif float(lo) > float(hi):
                        errors.append(f"{prefix}: error_bar.lower ({lo}) > error_bar.upper ({hi})")
                else:
                    errors.append(f"{prefix}: error_bar must specify 'value' or ('lower', 'upper')")

        # 6. Legend consistency
        if pt.get("legend_missing") is True and prec != "unreadable":
            if pt.get("series") and str(pt.get("series")).strip().lower() not in ("unidentified", "unknown", "unlabeled"):
                errors.append(
                    f"{prefix}: legend_missing=true conflicts with claimed series {pt.get('series')!r}"
                )

    passed = len(errors) == 0
    report = {
        "passed": passed,
        "total_points": len(points),
        "counts_by_precision": counts,
        "errors": errors,
        "warnings": warnings,
    }
    _emit_report(report, args.out)
    return 0 if passed else 2


def _collect_blocking_issues(result_doc: Dict[str, Any]) -> List[str]:
    """Inspect result.json for in-scope unreadable panels, missing legends/units, or missing source data."""
    issues: List[str] = []

    # Check structured uncertainties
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

    # Recursively inspect result payload for in-scope unreadable panels / missing flags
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


# Re-open the actual inputs when comparing an answer with an explicit v2 scope.
# This verifies a declared mapping only. It does not infer the meaning of pixels.
def _token(x):
    return x.strip() if isinstance(x, str) and x.strip() else ""


def _relative(x):
    raw = _token(x)
    if raw.startswith("/input/"):
        raw = raw[7:]
    if not raw or "\\" in raw or "\x00" in raw or raw.startswith("/") or ".." in raw.split("/"):
        raise ValueError("require a path relative to the input root")
    rel = str(Path(raw))
    if rel == ".":
        raise ValueError("missing input filename")
    return rel


def _regular(root, path):
    dest = root
    for part in Path(_relative(path)).parts:
        dest = dest / part
        if dest.is_symlink():
            raise ValueError("linked source")
    if not dest.is_file() or dest.resolve().parent != (root / path).resolve().parent:
        raise ValueError("source is absent or not a file")
    return dest


def _read_unique(path):
    def unique(pairs):
        out = {}
        for key, value in pairs:
            if key in out:
                raise ValueError("duplicate JSON key " + key)
            out[key] = value
        return out

    def reject(number):
        raise ValueError("non-finite number " + number)
    value = json.loads(path.read_text(encoding="utf-8-sig"), object_pairs_hook=unique, parse_constant=reject)
    json.dumps(value, allow_nan=False)
    return value


def _array(obj, key):
    value = obj.get(key, [])
    if not isinstance(value, list):
        raise ValueError(key + " must be a list")
    return value


def _literal_index(material):
    """Known literal arrays and maps. Never infer a table from another answer or from a caption."""
    rows = {}
    if not isinstance(material, dict):
        raise ValueError("material.json has no explicit table map")
    for container in ("literal_source_tables", "source_tables", "literal_tables", "tables"):
        group = material.get(container)
        if group is None:
            continue
        if isinstance(group, list):
            items = ((None, value, f"{container}/{i}") for i, value in enumerate(group))
        elif isinstance(group, dict):
            items = ((key, value, f"{container}/" + key.replace("~", "~0").replace("/", "~1"))
                     for key, value in group.items())
        else:
            raise ValueError("unsupported table container: " + container)
        for key, item, locator in items:
            if not isinstance(item, dict):
                continue
            ids = {str(s) for s in (item.get("table_id"), item.get("id"), key)
                   if (isinstance(s, str) and s.strip()) or type(s) is int}
            if len(ids) > 1:
                for name in ids:
                    rows.setdefault(name, []).append((locator, None))
            elif len(ids) == 1:
                rows.setdefault(next(iter(ids)), []).append((locator, item))
    return rows


def _matrix(item):
    """Do not coerce a null to 0, a grouped digit string to a number, or repeated headers into a map."""
    if not isinstance(item, dict):
        raise ValueError("inconsistent table identifier")
    def field(a, b):
        if a in item and b in item and _key(item[a]) != _key(item[b]):
            raise ValueError(a + " and " + b + " disagree")
        value = item.get(a, item.get(b))
        if not isinstance(value, list):
            raise ValueError("unrecognized layout: " + a)
        return value
    columns = field("headers", "columns")
    body = field("rows", "data")
    if not columns:
        raise ValueError("no explicit columns")
    plain = all(isinstance(h, str) for h in columns)
    result = []
    for r, row in enumerate(body):
        if isinstance(row, dict) and plain and len(set(columns)) == len(columns) and set(row) == set(columns):
            row = [row[k] for k in columns]
        if not isinstance(row, list) or len(row) != len(columns):
            raise ValueError(f"row {r + 1}: clarify ambiguous or ragged source layout")
        result.append(row)
    return {"headers": columns, "rows": result, **{k: item[k] for k in (
        "caption", "title", "footnotes", "units", "notes", "header_rows") if k in item}}


def _key(value):
    return json.dumps(value, allow_nan=False, sort_keys=True, ensure_ascii=False, separators=(",", ":"))


def _get_id(item):
    if isinstance(item, dict):
        ids = [item[k] for k in ("table_id", "id") if k in item]
        if not ids or any(str(z) != str(ids[0]) for z in ids):
            raise ValueError("missing or conflicting table ID")
        item = ids[0]
    if type(item) is int:
        return str(item)
    if not _token(item):
        raise ValueError("missing table ID")
    return item


def _png_complete(data):
    """Require an integral PNG stream. A valid header by itself does not contain a viewable graph."""
    import zlib
    offset = 8
    header = False
    seen = ended = False
    if data[:8] != b"\x89PNG\r\n\x1a\n":
        raise ValueError("not PNG")
    inflater = zlib.decompressobj()
    cap = 128 * 1024 * 1024
    count = 0
    palette = False
    try:
        while offset + 12 <= len(data):
            size = int.from_bytes(data[offset:offset + 4], "big")
            end = offset + 8 + size
            if end + 4 > len(data):
                raise ValueError("truncated PNG chunk")
            kind = data[offset + 4:offset + 8]
            contents = data[offset + 8:end]
            if zlib.crc32(data[offset + 4:end]) != int.from_bytes(data[end:end + 4], "big"):
                raise ValueError("PNG checksum failed")
            if not header and kind != b"IHDR":
                raise ValueError("missing initial PNG header")
            if seen and kind != b"IDAT":
                ended = True
            if kind == b"IHDR":
                if header or len(contents) != 13:
                    raise ValueError("invalid PNG header")
                w, h, depth, color, comp, flt, interlace = struct.unpack(">IIBBBBB", contents)
                depths = {0: (1, 2, 4, 8, 16), 2: (8, 16), 3: (1, 2, 4, 8), 4: (8, 16), 6: (8, 16)}
                if not w or not h or depth not in depths.get(color, ()) or comp or flt or interlace not in (0, 1):
                    raise ValueError("unsupported PNG header")
                bpp = depth * {0: 1, 2: 3, 3: 1, 4: 2, 6: 4}[color]
                passes = [(0,0,1,1)] if not interlace else [
                    (0,0,8,8),(4,0,8,8),(0,4,4,8),(2,0,4,4),(0,2,2,4),(1,0,2,2),(0,1,1,2)]
                strides = []
                for x0,y0,sx,sy in passes:
                    cols, rows = max(0,(w-x0+sx-1)//sx), max(0,(h-y0+sy-1)//sy)
                    if rows and cols:
                        strides.append((1+(cols*bpp+7)//8, rows))
                expected = sum(step*rows for step,rows in strides)
                if expected > cap:
                    raise ValueError("PNG exceeds local decode budget, inspect separately")
                cursor = 0
                pass_id = 0
                line = 0
                header = True
            elif kind == b"PLTE":
                if seen or palette or not len(contents) or len(contents) % 3 or len(contents)>768 or color in (0,4):
                    raise ValueError("invalid PNG palette")
                palette = True
            elif kind == b"IDAT":
                if ended or (color == 3 and not palette):
                    raise ValueError("invalid PNG data order")
                seen = True
                block = inflater.decompress(contents, expected-count+1)
                if len(block) > expected-count or inflater.unconsumed_tail or inflater.unused_data:
                    raise ValueError("extra PNG data")
                while cursor < count+len(block):
                    if block[cursor-count] > 4:
                        raise ValueError("invalid PNG scanline")
                    step, rows = strides[pass_id]
                    cursor += step
                    line += 1
                    if line == rows:
                        pass_id += 1
                        line = 0
                count += len(block)
            elif kind == b"IEND":
                if size or not seen or end+4 != len(data) or count != expected or not inflater.eof:
                    raise ValueError("incomplete PNG data")
                return
            elif kind[:1].isupper():
                raise ValueError("unrecognized PNG critical chunk")
            offset = end+4
    except zlib.error as exc:
        raise ValueError("invalid compressed PNG") from exc
    raise ValueError("missing PNG ending")


def _evidence(scope_path):
    root = scope_path.parent.resolve()
    case = _read_unique(scope_path)
    if not isinstance(case, dict):
        raise ValueError("case object expected")
    scope = case.get("organizer_supplied_scope", case)
    if not isinstance(scope, dict):
        raise ValueError("unrecognized scope")
    warnings = []
    images = {}
    tables = {}
    for raw in _array(scope, "required_actual_image_files"):
        item = raw if isinstance(raw, dict) else {"file": raw}
        try:
            rel = _relative(item.get("file", item.get("path")))
            if rel in images:
                raise ValueError("ambiguous repeated image: " + rel)
            path = _regular(root, rel)
            artifact = inspect_single_asset(path, root)
            if artifact["type"] not in {"png","jpeg","svg","pdf"} or not artifact["readable"]:
                raise ValueError("check image format or integrity: " + rel)
            if artifact["type"] == "png":
                _png_complete(path.read_bytes())
            elif artifact["type"] == "jpeg" and not path.read_bytes().rstrip().endswith(b"\xff\xd9"):
                raise ValueError("missing JPEG ending: " + rel)
            if "sha256" in item and _token(item["sha256"]).lower() != artifact["sha256"]:
                raise ValueError("image digest disagrees: " + rel)
            images[rel] = {"path": rel, "sha256": artifact["sha256"], "type": artifact["type"],
                           "figure_id": item.get("figure_id"), "metadata": artifact.get("metadata")}
        except (OSError, ValueError) as exc:
            warnings.append(f"required image {item.get('file')!r}: {exc}")
    wanted = _array(scope, "required_literal_source_table_ids")
    if wanted:
        try:
            file = _regular(root, "material.json")
            material = _literal_index(_read_unique(file))
            checksum = sha256_file(file)
            for item in wanted:
                try:
                    key = _get_id(item)
                    entries = material.get(key, [])
                    if key in tables or len(entries) != 1:
                        raise ValueError(f"{key}: expected one unambiguous source table, found {len(entries)}")
                    pos, table = entries[0]
                    tables[key] = {"table_id": key, **_matrix(table), "source_path": "material.json",
                                   "source_pointer": "/" + pos, "source_sha256": checksum}
                except ValueError as exc:
                    warnings.append("required table: " + str(exc))
        except (OSError, ValueError) as exc:
            warnings.append("material.json: " + str(exc))
    return case, {"images": images, "tables": tables, "unresolved": warnings,
                  "explicit_scope": bool(wanted or scope.get("required_actual_image_files"))}


def cmd_source_map(args):
    try:
        case, result = _evidence(Path(args.scope))
        report = {"case_id": case.get("case_id"), **result, "passed": not result["unresolved"]}
        if not result["explicit_scope"]:
            report["passed"] = False
            report["unresolved"].append("No explicit v2 targets. Inventory and read the supplied files individually.")
    except (ValueError, OSError) as exc:
        report = {"passed": False, "unresolved": [str(exc)]}
    _emit_report(report, args.out)
    return 0 if report["passed"] else 2


def _compare_table(tid, expected, actual):
    issues = []
    observed = _matrix(actual)
    for key in ("source_path", "source_pointer", "source_sha256"):
        if key in actual and actual[key] != expected[key]:
            issues.append(f"{tid}: {key} disagrees with the supplied table")
    for key in ("headers", "units", "notes", "footnotes", "header_rows", "title", "caption"):
        if key in expected and _key(observed.get(key)) != _key(expected[key]):
            issues.append(f"{tid}: {key} differs from the literal source")
    if len(expected["rows"]) != len(observed["rows"]):
        issues.append(f"{tid}: expected {len(expected['rows'])} data rows, got {len(observed['rows'])}")
    count = 0
    for i, (original, extracted) in enumerate(zip(expected["rows"], observed["rows"]), 1):
        for j, (left, right) in enumerate(zip(original, extracted), 1):
            if _key(left) != _key(right):
                count += 1
                if count <= 8:
                    issues.append(f"{tid}: data row {i}, column {j} differs from {expected['source_pointer']}")
    if count > 8:
        issues.append(f"{tid}: {count} mismatched cells in shared rows")
    return issues


def _verify_against_inputs(scope_path, doc, errors, warnings):
    case, evidence = _evidence(scope_path)
    expected_cid = case.get("case_id")
    if expected_cid and doc.get("case_id") != expected_cid:
        errors.append("case_id mismatch against input")
    if not evidence["explicit_scope"]:
        warnings.append("No explicit file/table set. Compare the work order and actual assets manually.")
        return
    root = scope_path.parent.resolve()
    full = doc.get("status") == "answered"
    gaps = errors if full else warnings
    gaps.extend(evidence["unresolved"])
    contract = case.get("output_contract")
    if isinstance(contract, dict):
        fields = contract.get("required") if "properties" in contract else contract
        if isinstance(fields, (dict, list)):
            for name in fields:
                if isinstance(name, str) and name not in doc:
                    gaps.append(f"missing case field {name!r}")
    registered = {}
    seen = set()
    digests = {}
    for i, item in enumerate(_array(doc, "sources")):
        if not isinstance(item, dict):
            errors.append(f"sources[{i}] needs an identifier and an input path")
            continue
        ids = {_token(item[k]) for k in ("id","source_id") if k in item}
        if len(ids) != 1 or "" in ids:
            errors.append(f"sources[{i}] needs one unambiguous source ID")
            continue
        sid = next(iter(ids))
        if sid in seen:
            errors.append(f"duplicate source ID: {sid}")
            continue
        seen.add(sid)
        try:
            path, _, fragment = _token(item.get("path", item.get("file"))).partition("#")
            rel = _relative(path)
            if rel not in digests:
                digests[rel] = sha256_file(_regular(root, rel))
            if digests[rel] != _token(item.get("sha256")).lower():
                raise ValueError("missing or differing SHA-256 for " + rel)
            if rel == "material.json" and fragment:
                tables = evidence["tables"]
                valid = {key for key,row in tables.items() if fragment in (key,row["source_pointer"])}
                if len(valid) != 1:
                    raise ValueError("table locator does not resolve uniquely")
                fragment = next(iter(valid))
            registered[sid] = (rel, fragment)
        except (OSError, ValueError) as exc:
            errors.append(f"sources[{i}]: {exc}")
    for i, claim in enumerate(_array(doc, "claims")):
        if isinstance(claim, dict) and _token(claim.get("source_id")) not in registered:
            errors.append(f"claims[{i}]: source_id is unresolved")
    payload = doc.get("result")
    if not isinstance(payload, dict):
        return
    figures = _array(payload, "figures")
    contributed = set()
    identities = {}
    for i, row in enumerate(figures):
        if not isinstance(row, dict):
            errors.append(f"figures[{i}] is not a figure object")
            continue
        if _token(row.get("scope")).lower() in NON_BLOCKING_SCOPES:
            continue
        fid = _token(row.get("figure_id"))
        sid = _token(row.get("source_id", fid))
        reference = registered.get(sid)
        if not fid or reference is None:
            errors.append(f"figures[{i}] lacks a figure_id and resolvable image source")
            continue
        rel = reference[0]
        if rel not in evidence["images"]:
            errors.append(f"figures[{i}] source is not a checked required image: {rel}")
            continue
        designated = evidence["images"][rel].get("figure_id")
        if designated is not None and fid != str(designated):
            errors.append(f"figures[{i}] figure_id disagrees with scope for {rel}")
        if identities.setdefault(fid, rel) != rel:
            errors.append(f"figures[{i}] one figure ID assigned to two image files")
        for field in ("path", "file", "image_path"):
            if field in row and _relative(row[field]) != rel:
                errors.append(f"figures[{i}] {field} does not match {sid}")
        if "sha256" in row and _token(row["sha256"]).lower() != digests[rel]:
            errors.append(f"figures[{i}] image digest does not match source")
        if not any(row.get(k) for k in ("observations","features","data_points","labels","description",
                                       "interpretation","trend","findings","panels","readings","visible_features",
                                       "axis_labels","series","trends","components","scale_bar","axes")):
            gaps.append(f"figures[{i}]: no visual observations, check the original")
        contributed.add(rel)
    for name in sorted(set(evidence["images"]) - contributed):
        gaps.append(f"missing required image observation: {name}")
    sources = evidence["tables"]
    tables = _array(payload, "literal_tables") + _array(payload, "tables")
    returned = set()
    for row in tables:
        if not isinstance(row, dict):
            errors.append("table must be an object")
            continue
        tid = _get_id(row)
        if tid in returned:
            errors.append(f"duplicate returned table {tid!r}")
        returned.add(tid)
        if tid not in sources:
            gaps.append(f"{tid}: no matching table in explicit source set, review origin")
            continue
        eligible = {k for k,(rel,frag) in registered.items() if rel == "material.json"
                    and (not frag or frag == tid) and (k not in sources or k == tid)}
        if "source_id" in row:
            eligible &= {_token(row["source_id"])}
        elif tid in registered:
            eligible &= {tid}
        if not eligible:
            errors.append(f"{tid}: no corresponding checked material.json source")
        errors.extend(_compare_table(tid, sources[tid], row))
    for tid in sorted(set(sources) - returned):
        gaps.append(f"{tid}: required table omitted")
    warnings.append("Source and literal comparison only. Check pixel readings, claim meanings and every work-order field separately.")



def cmd_verify_result(args: argparse.Namespace) -> int:
    src = Path(args.result)
    if not src.exists():
        report = {"passed": False, "errors": [f"Result file not found: {src}"], "warnings": []}
        _emit_report(report, args.out)
        return 2

    try:
        doc = json.loads(src.read_text(encoding="utf-8"))
    except json.JSONDecodeError as exc:
        report = {"passed": False, "errors": [f"Invalid JSON: {exc}"], "warnings": []}
        _emit_report(report, args.out)
        return 2

    if not isinstance(doc, dict):
        report = {"passed": False, "errors": ["result.json top-level must be a JSON object"], "warnings": []}
        _emit_report(report, args.out)
        return 2

    errors: List[str] = []
    warnings: List[str] = []

    case_id = doc.get("case_id")
    if not isinstance(case_id, str) or not case_id.strip():
        errors.append("Missing or empty required field 'case_id'")

    status = doc.get("status")
    if status not in VALID_STATUSES:
        errors.append(f"Invalid 'status' ({status!r}); must be one of {sorted(VALID_STATUSES)}")

    if "result" not in doc or not isinstance(doc["result"], dict):
        errors.append("Missing or non-object required field 'result'")

    sources = doc.get("sources")
    if not isinstance(sources, list):
        errors.append("Missing or non-list required field 'sources'")
    elif status == "answered" and len(sources) == 0:
        errors.append("status='answered' requires at least one entry in 'sources'")

    uncertainties = doc.get("uncertainties")
    if not isinstance(uncertainties, list):
        errors.append("Missing or non-list required field 'uncertainties'")

    claims = doc.get("claims")
    if claims is None:
        errors.append("Missing required field 'claims'")
    elif not isinstance(claims, list):
        errors.append("'claims' must be a list")
    else:
        if status == "answered" and len(claims) == 0:
            errors.append("status='answered' requires at least one grounded entry in 'claims'")
        for idx, c in enumerate(claims):
            if not isinstance(c, dict):
                errors.append(f"claims[{idx}] must be an object")
                continue
            for req_k in ("kind", "evidence", "source_id", "location"):
                if not isinstance(c.get(req_k), str) or not c.get(req_k, "").strip():
                    errors.append(f"claims[{idx}] missing non-empty '{req_k}'")

    if args.scope:
        try:
            _verify_against_inputs(Path(args.scope), _read_unique(src), errors, warnings)
        except (OSError, ValueError, RecursionError) as exc:
            errors.append(f"Cannot compare with input: {exc}")

    # Enforce honest partial/insufficient_evidence when blocking issues exist
    blocking = _collect_blocking_issues(doc)
    if blocking and status == "answered":
        errors.append(
            "status='answered' is forbidden when in-scope unreadable panels, missing legends/units, "
            f"or missing source data exist ({', '.join(blocking[:5])}); use 'partial' or 'insufficient_evidence'"
        )
    if status in ("partial", "insufficient_evidence", "input_error") and isinstance(uncertainties, list) and len(uncertainties) == 0:
        errors.append(f"status={status!r} must document at least one reason in 'uncertainties'")

    passed = len(errors) == 0
    report = {
        "passed": passed,
        "case_id": case_id,
        "status": status,
        "blocking_issues_detected": blocking,
        "errors": errors,
        "warnings": warnings,
    }
    _emit_report(report, args.out)
    return 0 if passed else 2


def _emit_report(report: Dict[str, Any], out_path: Optional[str]) -> None:
    text = json.dumps(report, ensure_ascii=False, indent=2)
    if out_path:
        Path(out_path).write_text(text + "\n", encoding="utf-8")
    print(text)


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="figure_audit.py",
        description="Deterministic scientific figure asset, extraction, and result auditor.",
    )
    sub = parser.add_subparsers(dest="command", required=True)

    p_assets = sub.add_parser("inspect-assets", help="Inventory and verify figure/source assets.")
    p_assets.add_argument("--dir", required=True, help="Directory containing input assets.")
    p_assets.add_argument("--scope", help="Optional case.json or organizer_supplied_scope JSON.")
    p_assets.add_argument("--out", help="Optional path to write JSON report.")
    p_assets.set_defaults(func=cmd_inspect_assets)

    p_ext = sub.add_parser("verify-extractions", help="Verify extracted figure/table data points.")
    p_ext.add_argument("--extractions", required=True, help="JSON file of extracted data points.")
    p_ext.add_argument("--out", help="Optional path to write JSON report.")
    p_ext.set_defaults(func=cmd_verify_extractions)

    p_res = sub.add_parser("verify-result", help="Verify final result.json contract and honest status.")
    p_res.add_argument("--result", required=True, help="Path to result.json.")
    p_res.add_argument("--scope", help="case.json for ID, v2 asset, claim source and literal table checks.")
    p_res.add_argument("--out", help="Optional path to write JSON report.")
    p_res.set_defaults(func=cmd_verify_result)

    p_map = sub.add_parser("source-map", help="Extract declared source evidence, including literal tables.")
    p_map.add_argument("--scope", required=True, help="case.json in the input root.")
    p_map.add_argument("--out", help="Work file for evidence only.")
    p_map.set_defaults(func=cmd_source_map)

    return parser


def main(argv: Optional[List[str]] = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)
    return int(args.func(args))


if __name__ == "__main__":
    sys.exit(main())
