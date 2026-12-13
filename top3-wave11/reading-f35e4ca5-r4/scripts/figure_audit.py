#!/usr/bin/env python3
"""Deterministic, non-blocking scientific figure & table auditor (Python 3 stdlib).

Default exit code is 0 (non-blocking) with structured JSON diagnostics; pass
--strict to exit 1 whenever passed=false.

Subcommands:
  audit               Single-pass audit of input assets (optional --dir),
                      extracted figure points (embedded or --extractions),
                      reconciliations, and result.json contract/status.
  inspect-assets      Inventory PNG/JPG/SVG/PDF/XML/CSV/TSV/JSON assets, compute
                      SHA-256 and stdlib dimensions/SVG text, flag corrupt,
                      missing, or low-resolution (<150px) assets.
  verify-extractions  Validate extracted points for panel/axis/unit calibration,
                      log/broken/truncated/dual-y axes, legend-style binding,
                      error-bar type (SD/SEM/95% CI/IQR/range/unreported) + n,
                      ±half-tick uncertainty bounds, false-precision rejection,
                      and unreadable/non-quantitative integrity.
  verify-result       Contract-friendly validation of result.json, honest
                      partial/insufficient_evidence enforcement, and
                      figure-vs-text/table reconciliation checks.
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
    "not_applicable": "not_applicable",
}

VALID_STATUSES = {"answered", "partial", "insufficient_evidence", "input_error"}
VALID_SCALES = {
    "linear", "log", "log10", "ln", "symlog",
    "categorical", "ordinal", "none", "not_applicable",
}
LOG_SCALES = {"log", "log10", "ln"}
VALID_Y_AXES = {"left", "right", "y1", "y2", "primary", "secondary"}

VALID_ERROR_BAR_TYPES = {
    "sd", "std", "standard_deviation", "standard deviation",
    "sem", "se", "standard_error", "standard error",
    "ci", "95% ci", "95_ci", "95%ci", "90% ci", "99% ci", "confidence_interval", "confidence interval",
    "iqr", "interquartile_range", "interquartile range",
    "range", "min_max", "min-max", "mad", "unreported",
}

BAR_CHART_KEYWORDS = ("bar", "column", "histogram", "area")

BLOCKING_UNCERTAINTY_CATEGORIES = {
    "unreadable_panel",
    "unreadable_or_missing",
    "low_resolution",
    "cropped_figure",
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

UNIT_SCALE_TABLE: Dict[str, Tuple[str, float]] = {
    "v": ("voltage", 1.0), "mv": ("voltage", 1e-3), "uv": ("voltage", 1e-6),
    "µv": ("voltage", 1e-6), "μv": ("voltage", 1e-6), "kv": ("voltage", 1e3),
    "a": ("current", 1.0), "ma": ("current", 1e-3), "ua": ("current", 1e-6),
    "µa": ("current", 1e-6), "μa": ("current", 1e-6), "na": ("current", 1e-9),
    "m": ("length", 1.0), "cm": ("length", 1e-2), "mm": ("length", 1e-3),
    "um": ("length", 1e-6), "µm": ("length", 1e-6), "μm": ("length", 1e-6),
    "nm": ("length", 1e-9), "pm": ("length", 1e-12), "km": ("length", 1e3),
    "s": ("time", 1.0), "sec": ("time", 1.0), "ms": ("time", 1e-3),
    "us": ("time", 1e-6), "µs": ("time", 1e-6), "μs": ("time", 1e-6),
    "ns": ("time", 1e-9), "min": ("time", 60.0), "h": ("time", 3600.0), "hr": ("time", 3600.0),
    "kg": ("mass", 1e3), "g": ("mass", 1.0), "mg": ("mass", 1e-3),
    "ug": ("mass", 1e-6), "µg": ("mass", 1e-6), "μg": ("mass", 1e-6), "ng": ("mass", 1e-9),
    "mol/l": ("conc", 1.0), "mmol/l": ("conc", 1e-3), "umol/l": ("conc", 1e-6),
    "µmol/l": ("conc", 1e-6), "μmol/l": ("conc", 1e-6), "nmol/l": ("conc", 1e-9),
    "pa": ("pressure", 1.0), "kpa": ("pressure", 1e3), "mpa": ("pressure", 1e6), "gpa": ("pressure", 1e9),
    "hz": ("freq", 1.0), "khz": ("freq", 1e3), "mhz": ("freq", 1e6), "ghz": ("freq", 1e9),
    "n": ("force", 1.0), "mn": ("force", 1e-3), "kn": ("force", 1e3),
    "%": ("ratio", 1e-2), "percent": ("ratio", 1e-2), "fraction": ("ratio", 1.0), "ratio": ("ratio", 1.0),
}

OPPOSITE_TREND_PAIRS = {
    ("increasing", "decreasing"), ("up", "down"), ("positive", "negative"),
    ("higher", "lower"), ("increase", "decrease"), ("significant", "ns"),
    ("significant", "not_significant"), ("significant", "non_significant"),
}

LOW_RES_THRESHOLD_PX = 150
TOP_LEVEL_ARRAY_KEYS = ("figures", "extractions", "reconciliations", "visual_warnings")
CONTRACT_META_KEYS = {"required_files", "result_fields", "required_fields", "notes", "description"}
INTERNAL_PATH_RE = re.compile(r"(?:\br\d+-candidate\b|/skills/weekly-skill/|/app/work/)", re.IGNORECASE)


def _exit_code(passed: bool, strict: bool) -> int:
    if strict and not passed:
        return 1
    return 0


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
    if len(data) < 29:
        return None, "PNG IHDR chunk truncated (< 29 bytes)"
    width, height, bit_depth, color_type, compression, flt, interlace = struct.unpack(
        ">IIBBBBB", data[16:29]
    )
    if width <= 0 or height <= 0:
        return None, f"Invalid PNG dimensions ({width}x{height})"
    return {
        "width": width,
        "height": height,
        "bit_depth": bit_depth,
        "color_type": color_type,
        "interlace": interlace,
        "low_resolution_flag": width < LOW_RES_THRESHOLD_PX or height < LOW_RES_THRESHOLD_PX,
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
                "low_resolution_flag": width < LOW_RES_THRESHOLD_PX or height < LOW_RES_THRESHOLD_PX,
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


def run_inspect_assets(dir_path: Path, scope_path: Optional[Path] = None) -> Dict[str, Any]:
    if not dir_path.exists() or not dir_path.is_dir():
        return {
            "passed": False,
            "dir": str(dir_path),
            "errors": [f"Directory not found or not a directory: {dir_path}"],
            "warnings": [],
            "assets": [],
            "scope_checks": [],
        }

    assets: List[Dict[str, Any]] = []
    by_rel: Dict[str, Dict[str, Any]] = {}
    warnings: List[str] = []
    errors: List[str] = []

    for path in sorted(dir_path.rglob("*")):
        if not path.is_file() and not path.is_symlink():
            continue
        if path.suffix.lower() not in SUPPORTED_EXTENSIONS:
            continue
        entry = inspect_single_asset(path, dir_path)
        assets.append(entry)
        by_rel[entry["path"]] = entry
        if not entry["readable"]:
            errors.append(f"Asset {entry['path']}: {entry.get('error', 'unreadable')}")
        elif isinstance(entry.get("metadata"), dict) and entry["metadata"].get("low_resolution_flag"):
            w = entry["metadata"].get("width")
            h = entry["metadata"].get("height")
            warnings.append(
                f"Low-resolution image {entry['path']} ({w}x{h}px < {LOW_RES_THRESHOLD_PX}px); "
                "verify readability and use status='partial' if ticks/labels are illegible"
            )

    scope_checks: List[Dict[str, Any]] = []
    if scope_path is not None:
        if not scope_path.exists():
            msg = f"Scope file not found: {scope_path}"
            scope_checks.append({"status": "error", "ok": False, "error": msg})
            errors.append(msg)
        else:
            try:
                scope_doc = json.loads(scope_path.read_text(encoding="utf-8"))
            except json.JSONDecodeError as exc:
                msg = f"Invalid scope JSON ({scope_path}): {exc}"
                scope_checks.append({"status": "error", "ok": False, "error": msg})
                errors.append(msg)
                scope_doc = None
            if isinstance(scope_doc, dict):
                supplied = scope_doc.get("organizer_supplied_scope", scope_doc)
                req_imgs = supplied.get("required_actual_image_files", [])
                for item in req_imgs:
                    req_file = item.get("file") if isinstance(item, dict) else str(item)
                    req_sha = item.get("sha256") if isinstance(item, dict) else None
                    matched = by_rel.get(req_file) or by_rel.get(Path(req_file).name)
                    if matched is None:
                        msg = f"Required image file missing: {req_file}"
                        scope_checks.append({
                            "file": req_file,
                            "expected_sha256": req_sha,
                            "status": "missing",
                            "ok": False,
                            "error": msg,
                        })
                        errors.append(msg)
                    else:
                        sha_ok = (req_sha is None) or (matched.get("sha256") == req_sha)
                        ok = bool(matched.get("readable")) and sha_ok
                        st = "ok" if ok else ("sha256_mismatch" if not sha_ok else "corrupt")
                        scope_checks.append({
                            "file": req_file,
                            "matched_path": matched["path"],
                            "expected_sha256": req_sha,
                            "actual_sha256": matched.get("sha256"),
                            "readable": matched.get("readable"),
                            "sha256_match": sha_ok,
                            "status": st,
                            "ok": ok,
                        })
                        if not ok:
                            errors.append(f"Required image {req_file} failed check ({st})")

    unreadable = [a for a in assets if not a["readable"]]
    passed = len(errors) == 0
    return {
        "passed": passed,
        "dir": str(dir_path),
        "total_assets": len(assets),
        "readable_count": len(assets) - len(unreadable),
        "unreadable_count": len(unreadable),
        "assets": assets,
        "scope_checks": scope_checks,
        "errors": errors,
        "warnings": warnings,
    }


def cmd_inspect_assets(args: argparse.Namespace) -> int:
    scope_p = Path(args.scope) if args.scope else None
    report = run_inspect_assets(Path(args.dir), scope_p)
    _emit_report(report, args.out)
    return _exit_code(report["passed"], args.strict)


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


def _unit_scale(unit: Optional[str]) -> Optional[Tuple[str, float]]:
    if not isinstance(unit, str):
        return None
    return UNIT_SCALE_TABLE.get(unit.strip().lower())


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
        if bound is None or bound >= 1e-3:
            errors.append(
                f"{prefix}: visual_estimate {axis_name}={val} has {decimals} decimal places "
                f"(false precision without exact_reported source; uncertainty_bound={bound})"
            )


def _extract_axis_values(point: Dict[str, Any]) -> Dict[str, Any]:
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


def _legend_style_key(pt: Dict[str, Any]) -> Optional[str]:
    ls = pt.get("legend_style")
    if isinstance(ls, str) and ls.strip():
        return ls.strip().lower()
    if isinstance(ls, dict):
        parts = [f"{k}={str(ls[k]).strip().lower()}" for k in sorted(ls) if ls.get(k) is not None and str(ls[k]).strip()]
        return "|".join(parts) if parts else None
    parts = []
    for k in ("legend_color", "legend_marker", "legend_line_style"):
        v = pt.get(k)
        if isinstance(v, str) and v.strip():
            parts.append(f"{k}={v.strip().lower()}")
    return "|".join(parts) if parts else None


def audit_extraction_points(
    points: List[Any],
    figure_axes_map: Optional[Dict[str, Dict[str, Any]]] = None,
) -> Dict[str, Any]:
    figure_axes_map = figure_axes_map or {}
    errors: List[str] = []
    warnings: List[str] = []
    counts = {
        "exact_reported": 0,
        "visual_estimate": 0,
        "unreadable": 0,
        "not_applicable": 0,
        "invalid": 0,
    }
    panel_legend_bindings: Dict[Tuple[str, str, str], str] = {}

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
                "must be exact_reported, visual_estimate, unreadable, or not_applicable"
            )
            counts["invalid"] += 1
            continue
        counts[prec] += 1

        fig_meta = figure_axes_map.get(fig_id, {}) if isinstance(fig_id, str) else {}
        axis_units = pt.get("axis_units", fig_meta.get("axis_units"))
        axis_scale = pt.get("axis_scale", fig_meta.get("axis_scale"))
        axis_limits = pt.get("axis_limits", fig_meta.get("axis_limits"))
        dual_y = pt.get("dual_y", fig_meta.get("dual_y"))
        chart_type = str(pt.get("chart_type", fig_meta.get("chart_type", ""))).strip().lower()
        axis_truncated = pt.get("axis_truncated", fig_meta.get("axis_truncated"))
        axis_broken = pt.get("axis_broken", fig_meta.get("axis_broken"))
        axis_break_range = pt.get("axis_break_range", fig_meta.get("axis_break_range"))
        values = _extract_axis_values(pt)

        # 1. Validate axis_units
        if prec in ("exact_reported", "visual_estimate"):
            if not isinstance(axis_units, dict) or not axis_units:
                errors.append(f"{prefix}: missing or empty 'axis_units' dictionary")
            else:
                for ax_k, ax_u in axis_units.items():
                    if not isinstance(ax_u, str) or not ax_u.strip():
                        errors.append(f"{prefix}: axis_units[{ax_k!r}] must be a non-empty string")
                for val_k in values.keys():
                    if val_k not in axis_units and "value" not in axis_units:
                        errors.append(f"{prefix}: measured axis '{val_k}' missing from 'axis_units'")
                # SI unit prefix / scale mismatch check (e.g., y_unit='mV' vs axis_units['y']='V')
                for ax_k in ("x", "y", "z"):
                    pt_u = pt.get(f"{ax_k}_unit")
                    ax_u = axis_units.get(ax_k)
                    if isinstance(pt_u, str) and isinstance(ax_u, str) and pt_u.strip().lower() != ax_u.strip().lower():
                        s_pt, s_ax = _unit_scale(pt_u), _unit_scale(ax_u)
                        if s_pt and s_ax and s_pt[0] == s_ax[0] and s_pt[1] != s_ax[1]:
                            ratio = s_pt[1] / s_ax[1]
                            errors.append(
                                f"{prefix}: {ax_k} unit/scale mismatch ({pt_u!r} vs axis_units.{ax_k}={ax_u!r}, factor {ratio:g}x)"
                            )
        elif prec == "unreadable":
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

        # 3. Dual-y-axis binding check
        if dual_y is True and prec in ("exact_reported", "visual_estimate"):
            y_ax = pt.get("y_axis")
            if not isinstance(y_ax, str) or y_ax.strip().lower() not in VALID_Y_AXES:
                errors.append(
                    f"{prefix}: dual-y-axis figure requires 'y_axis' binding (left|right|y1|y2)"
                )

        # 4. Precision-specific rules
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
                errors.append(f"{prefix}: visual_estimate must declare 'axis_scale' (e.g. linear/log10)")

            ub = pt.get("uncertainty_bound")
            if ub is None:
                errors.append(f"{prefix}: visual_estimate MUST declare explicit 'uncertainty_bound' (e.g. ±half-tick)")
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
            for ax_k, val_v in values.items():
                if val_v is not None:
                    errors.append(
                        f"{prefix}: unreadable point MUST NOT contain fabricated or zero-filled value ({ax_k}={val_v!r})"
                    )
            reason = pt.get("reason") or pt.get("unreadable_reason")
            if not isinstance(reason, str) or not reason.strip():
                errors.append(f"{prefix}: unreadable point must provide a non-empty 'reason'")

        elif prec == "not_applicable":
            for ax_k, val_v in values.items():
                if val_v is not None:
                    errors.append(
                        f"{prefix}: not_applicable entry must not fabricate numeric value ({ax_k}={val_v!r})"
                    )

        # 5. Validate numeric values against axis_limits, log-scale positivity, and broken/truncated axes
        if prec in ("exact_reported", "visual_estimate"):
            ub = pt.get("uncertainty_bound") if prec == "visual_estimate" else None
            for ax_k, val_v in values.items():
                if not _is_number(val_v):
                    continue
                sc = _get_axis_scale(axis_scale, ax_k)
                tol = _get_axis_bound(ub, ax_k) or 0.0
                lim = axis_limits.get(ax_k) if isinstance(axis_limits, dict) else None
                _validate_numeric_against_bounds(ax_k, float(val_v), lim, tol, sc, prefix, errors)

            # Broken-axis gap violation check
            if axis_broken is True and isinstance(axis_break_range, dict):
                for ax_k, br in axis_break_range.items():
                    if ax_k in values and _is_number(values[ax_k]) and isinstance(br, list) and len(br) == 2:
                        if _is_number(br[0]) and _is_number(br[1]):
                            blo, bhi = sorted((float(br[0]), float(br[1])))
                            v = float(values[ax_k])
                            if blo < v < bhi:
                                errors.append(
                                    f"{prefix}: {ax_k}={v} falls inside declared broken-axis gap ({blo}, {bhi})"
                                )

            # Omitted zero baseline warning on bar/area charts
            if any(kw in chart_type for kw in BAR_CHART_KEYWORDS) and isinstance(axis_limits, dict):
                ylim = axis_limits.get("y")
                if isinstance(ylim, list) and len(ylim) == 2 and _is_number(ylim[0]) and float(ylim[0]) > 0:
                    if axis_truncated is not True and axis_broken is not True:
                        warnings.append(
                            f"{prefix}: bar/area chart has non-zero y-origin ({ylim[0]}); "
                            "flag axis_truncated=true and avoid visual height-ratio claims"
                        )

        # 6. Error-bar semantics & sample-size n check
        eb = pt.get("error_bar")
        if pt.get("has_error_bars") is True and eb is None:
            errors.append(f"{prefix}: has_error_bars=true requires 'error_bar' with 'type' (SD/SEM/95% CI/IQR/unreported)")
        if eb is not None:
            if not isinstance(eb, dict):
                errors.append(f"{prefix}: 'error_bar' must be an object with 'type' and numeric bounds")
            else:
                eb_type = eb.get("type")
                if not isinstance(eb_type, str) or not eb_type.strip():
                    errors.append(f"{prefix}: error_bar missing 'type' (e.g. SD, SEM, 95% CI, IQR, unreported)")
                elif eb_type.strip().lower() not in VALID_ERROR_BAR_TYPES:
                    warnings.append(
                        f"{prefix}: unrecognized error_bar.type {eb_type!r} (expected SD, SEM, 95% CI, IQR, range, or unreported)"
                    )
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

                # Sample size n gap warning for statistical error-bar data
                has_n = (
                    pt.get("n") is not None
                    or pt.get("sample_size") is not None
                    or eb.get("n") is not None
                    or pt.get("sample_size_reported") is False
                )
                if not has_n:
                    warnings.append(
                        f"{prefix}: error_bar datum omits sample size 'n'; record n or mark sample_size='unreported'"
                    )

        # 7. Legend consistency & per-panel legend-color-marker collision
        if pt.get("legend_missing") is True and prec != "unreadable":
            if pt.get("series") and str(pt.get("series")).strip().lower() not in ("unidentified", "unknown", "unlabeled"):
                errors.append(
                    f"{prefix}: legend_missing=true conflicts with claimed series {pt.get('series')!r}"
                )
        style_key = _legend_style_key(pt)
        series_name = pt.get("series")
        if style_key and isinstance(series_name, str) and series_name.strip() and isinstance(fig_id, str) and isinstance(panel, str):
            bind_k = (fig_id.strip(), panel.strip(), style_key)
            prev_series = panel_legend_bindings.get(bind_k)
            if prev_series is not None and prev_series != series_name.strip():
                errors.append(
                    f"{prefix}: legend style collision in {fig_id}/{panel} ({style_key!r} bound to both "
                    f"{prev_series!r} and {series_name.strip()!r})"
                )
            else:
                panel_legend_bindings[bind_k] = series_name.strip()

    passed = len(errors) == 0
    return {
        "passed": passed,
        "total_points": len(points),
        "counts_by_precision": counts,
        "errors": errors,
        "warnings": warnings,
    }


def cmd_verify_extractions(args: argparse.Namespace) -> int:
    src = Path(args.extractions)
    if not src.exists():
        report = {"passed": False, "errors": [f"Extractions file not found: {src}"], "warnings": []}
        _emit_report(report, args.out)
        return _exit_code(False, args.strict)

    try:
        payload = json.loads(src.read_text(encoding="utf-8"))
    except json.JSONDecodeError as exc:
        report = {"passed": False, "errors": [f"Invalid JSON: {exc}"], "warnings": []}
        _emit_report(report, args.out)
        return _exit_code(False, args.strict)

    figure_axes_map: Dict[str, Dict[str, Any]] = {}
    if isinstance(payload, list):
        points = payload
    elif isinstance(payload, dict):
        points = payload.get("extractions", payload.get("data_points", payload.get("points", [])))
        if isinstance(payload.get("figures"), dict):
            figure_axes_map = payload["figures"]
    else:
        report = {"passed": False, "errors": ["Top-level JSON must be a list or object"], "warnings": []}
        _emit_report(report, args.out)
        return _exit_code(False, args.strict)

    if not isinstance(points, list):
        report = {"passed": False, "errors": ["'extractions' / 'data_points' must be a list"], "warnings": []}
        _emit_report(report, args.out)
        return _exit_code(False, args.strict)

    report = audit_extraction_points(points, figure_axes_map)
    _emit_report(report, args.out)
    return _exit_code(report["passed"], args.strict)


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
            for flag in ("missing_legend", "missing_units", "missing_source_data", "unreadable_panel", "cropped_unreadable"):
                if obj.get(flag) is True:
                    issues.append(f"{path}.{flag}=true")
            for k, v in obj.items():
                if k in ("unprovided_figures", "out_of_scope_figures"):
                    continue
                walk(v, f"{path}.{k}")
        elif isinstance(obj, list):
            for i, elem in enumerate(obj):
                walk(elem, f"{path}[{i}]")

    top_walked: set = set()
    for top_k in TOP_LEVEL_ARRAY_KEYS + ("data_points",):
        if top_k in result_doc and isinstance(result_doc[top_k], list):
            walk(result_doc[top_k], top_k)
            top_walked.add(top_k)

    if isinstance(result_doc.get("result"), dict):
        for k, v in result_doc["result"].items():
            if k in top_walked or k in ("unprovided_figures", "out_of_scope_figures"):
                continue
            walk(v, f"result.{k}")
    elif "result" in result_doc:
        walk(result_doc["result"], "result")

    return issues


def _audit_reconciliations(result_doc: Dict[str, Any], errors: List[str], warnings: List[str]) -> None:
    recs = result_doc.get("reconciliations")
    if not isinstance(recs, list):
        res = result_doc.get("result")
        recs = res.get("reconciliations") if isinstance(res, dict) else None
    if not isinstance(recs, list):
        return
    for idx, rec in enumerate(recs):
        if not isinstance(rec, dict):
            continue
        prefix = f"reconciliations[{idx}]"
        st = str(rec.get("status", "")).strip().lower()
        ft = str(rec.get("figure_trend", "")).strip().lower()
        tt = str(rec.get("text_trend", "")).strip().lower()
        if ft and tt and ((ft, tt) in OPPOSITE_TREND_PAIRS or (tt, ft) in OPPOSITE_TREND_PAIRS):
            if st != "conflict":
                errors.append(
                    f"{prefix}: opposite figure_trend ({ft!r}) vs text_trend ({tt!r}) must be flagged status='conflict'"
                )
        fv, rv = rec.get("figure_value"), rec.get("reference_value")
        fu, ru = rec.get("figure_unit"), rec.get("reference_unit")
        if _is_number(fv) and _is_number(rv):
            fv_f, rv_f = float(fv), float(rv)
            tol = float(rec.get("figure_uncertainty_bound", rec.get("tolerance", 0.0))) if _is_number(
                rec.get("figure_uncertainty_bound", rec.get("tolerance"))
            ) else 0.0
            if isinstance(fu, str) and isinstance(ru, str) and fu.strip().lower() != ru.strip().lower():
                sf, sr = _unit_scale(fu), _unit_scale(ru)
                if sf and sr and sf[0] == sr[0]:
                    fv_conv = fv_f * sf[1] / sr[1]
                    tol_conv = tol * sf[1] / sr[1]
                    if abs(fv_conv - rv_f) > max(tol_conv, 1e-9 * max(abs(rv_f), 1.0)):
                        if st != "conflict":
                            errors.append(
                                f"{prefix}: unit-converted figure_value ({fv_f} {fu} = {fv_conv:g} {ru}) "
                                f"disagrees with reference_value ({rv_f} {ru}); flag status='conflict'"
                            )
                elif st == "consistent":
                    warnings.append(f"{prefix}: differing units ({fu!r} vs {ru!r}) marked consistent without conversion")
            else:
                if abs(fv_f - rv_f) > max(tol, 1e-9 * max(abs(rv_f), 1.0)) and st == "consistent":
                    errors.append(
                        f"{prefix}: figure_value ({fv_f}) disagrees with reference_value ({rv_f}) beyond tol={tol}; "
                        "flag status='conflict'"
                    )


def audit_result_document(doc: Dict[str, Any], scope_path: Optional[Path] = None) -> Dict[str, Any]:
    errors: List[str] = []
    warnings: List[str] = []

    case_id = doc.get("case_id")
    if not isinstance(case_id, str) or not case_id.strip():
        errors.append("Missing or empty required field 'case_id'")

    status = doc.get("status")
    if status not in VALID_STATUSES:
        errors.append(f"Invalid 'status' ({status!r}); must be one of {sorted(VALID_STATUSES)}")

    contract_fields: Optional[List[str]] = None
    if scope_path is not None:
        if not scope_path.exists():
            errors.append(f"Scope file not found: {scope_path}")
        else:
            try:
                scope_doc = json.loads(scope_path.read_text(encoding="utf-8"))
            except json.JSONDecodeError as exc:
                errors.append(f"Invalid scope JSON: {exc}")
                scope_doc = None
            if isinstance(scope_doc, dict):
                expected_cid = scope_doc.get("case_id")
                if expected_cid and case_id != expected_cid:
                    errors.append(f"case_id mismatch: result has {case_id!r}, case.json has {expected_cid!r}")
                contract = scope_doc.get("output_contract")
                if isinstance(contract, dict):
                    if isinstance(contract.get("result_fields"), list):
                        contract_fields = [k for k in contract["result_fields"] if isinstance(k, str) and k.strip()]
                    elif isinstance(contract.get("required_fields"), list):
                        contract_fields = [k for k in contract["required_fields"] if isinstance(k, str) and k.strip()]
                    else:
                        contract_fields = [
                            k for k in contract if isinstance(k, str) and k not in CONTRACT_META_KEYS
                        ]
                    for k in contract_fields:
                        if k not in doc:
                            errors.append(f"Missing output_contract field {k!r}")

    has_top_level_arrays = any(isinstance(doc.get(k), list) for k in TOP_LEVEL_ARRAY_KEYS + ("data_points",))
    compact_top_level = has_top_level_arrays and ("result" not in doc)

    if "result" in doc:
        if not isinstance(doc["result"], dict):
            errors.append("Missing or non-object required field 'result'")
        else:
            res_obj = doc["result"]
            for k in TOP_LEVEL_ARRAY_KEYS + ("data_points",):
                if isinstance(doc.get(k), list) and isinstance(res_obj.get(k), list):
                    warnings.append(
                        f"Duplicate array '{k}' present at both top-level and result.{k}; "
                        "store once at top-level to avoid JSON bloat"
                    )
    elif not has_top_level_arrays:
        errors.append("Missing or non-object required field 'result'")

    require_sources = not compact_top_level and (contract_fields is None or "sources" in contract_fields)
    if "sources" in doc:
        sources = doc.get("sources")
        if not isinstance(sources, list):
            errors.append("Missing or non-list required field 'sources'")
        elif status == "answered" and len(sources) == 0:
            errors.append("status='answered' requires at least one entry in 'sources'")
    elif require_sources:
        errors.append("Missing or non-list required field 'sources'")

    uncertainties = doc.get("uncertainties")
    if not isinstance(uncertainties, list):
        errors.append("Missing or non-list required field 'uncertainties'")

    require_claims = not compact_top_level and (contract_fields is None or "claims" in contract_fields)
    if "claims" in doc and doc.get("claims") is not None:
        claims = doc.get("claims")
        if not isinstance(claims, list):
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
    elif require_claims:
        errors.append("Missing required field 'claims'")

    change_records = doc.get("change_records")
    if isinstance(change_records, list):
        for idx, rec in enumerate(change_records):
            if isinstance(rec, str) and INTERNAL_PATH_RE.search(rec):
                warnings.append(
                    f"change_records[{idx}] leaks internal skill/release path ({rec!r}); omit internal paths"
                )

    _audit_reconciliations(doc, errors, warnings)

    blocking = _collect_blocking_issues(doc)
    if blocking and status == "answered":
        errors.append(
            "status='answered' is forbidden when in-scope unreadable panels, low-res/cropped figures, "
            f"missing legends/units, or missing source data exist ({', '.join(blocking[:5])}); "
            "use 'partial' or 'insufficient_evidence'"
        )
    if status in ("partial", "insufficient_evidence", "input_error") and isinstance(uncertainties, list) and len(uncertainties) == 0:
        errors.append(f"status={status!r} must document at least one reason in 'uncertainties'")

    passed = len(errors) == 0
    return {
        "passed": passed,
        "case_id": case_id,
        "status": status,
        "blocking_issues_detected": blocking,
        "errors": errors,
        "warnings": warnings,
    }


def cmd_verify_result(args: argparse.Namespace) -> int:
    src = Path(args.result)
    if not src.exists():
        report = {"passed": False, "errors": [f"Result file not found: {src}"], "warnings": []}
        _emit_report(report, args.out)
        return _exit_code(False, args.strict)

    try:
        doc = json.loads(src.read_text(encoding="utf-8"))
    except json.JSONDecodeError as exc:
        report = {"passed": False, "errors": [f"Invalid JSON: {exc}"], "warnings": []}
        _emit_report(report, args.out)
        return _exit_code(False, args.strict)

    if not isinstance(doc, dict):
        report = {"passed": False, "errors": ["result.json top-level must be a JSON object"], "warnings": []}
        _emit_report(report, args.out)
        return _exit_code(False, args.strict)

    scope_p = Path(args.scope) if args.scope else None
    report = audit_result_document(doc, scope_p)
    _emit_report(report, args.out)
    return _exit_code(report["passed"], args.strict)


def _extract_embedded_points(doc: Dict[str, Any]) -> Tuple[List[Dict[str, Any]], Dict[str, Dict[str, Any]]]:
    res = doc.get("result") if isinstance(doc.get("result"), dict) else {}
    points: List[Dict[str, Any]] = []
    fig_map: Dict[str, Dict[str, Any]] = {}

    extractions = doc.get("extractions") if isinstance(doc.get("extractions"), list) else res.get("extractions")
    if isinstance(extractions, list):
        points.extend(p for p in extractions if isinstance(p, dict))

    data_points = doc.get("data_points") if isinstance(doc.get("data_points"), list) else res.get("data_points")
    if isinstance(data_points, list):
        points.extend(p for p in data_points if isinstance(p, dict))

    figs = doc.get("figures") if isinstance(doc.get("figures"), list) else res.get("figures")
    if isinstance(figs, list):
        for fig in figs:
            if not isinstance(fig, dict):
                continue
            fid = fig.get("figure_id")
            if isinstance(fid, str) and fid.strip():
                fig_map[fid] = fig
            for dp in fig.get("data_points", []) if isinstance(fig.get("data_points"), list) else []:
                if not isinstance(dp, dict):
                    continue
                merged = dict(dp)
                for inherit_k in (
                    "figure_id", "panel", "axis_units", "axis_scale", "axis_limits",
                    "dual_y", "chart_type", "axis_truncated", "axis_broken", "axis_break_range",
                ):
                    if inherit_k not in merged and inherit_k in fig:
                        merged[inherit_k] = fig[inherit_k]
                points.append(merged)
    return points, fig_map


def cmd_audit(args: argparse.Namespace) -> int:
    errors: List[str] = []
    warnings: List[str] = []
    sections: Dict[str, Any] = {}

    scope_p = Path(args.scope) if args.scope else None

    # 1. Optional asset inspection
    if args.dir:
        asset_rep = run_inspect_assets(Path(args.dir), scope_p)
        sections["assets"] = asset_rep
        errors.extend(f"[assets] {e}" for e in asset_rep.get("errors", []))
        warnings.extend(f"[assets] {w}" for w in asset_rep.get("warnings", []))

    # 2. Load & audit result.json
    res_path = Path(args.result)
    doc: Optional[Dict[str, Any]] = None
    if not res_path.exists():
        errors.append(f"[result] Result file not found: {res_path}")
    else:
        try:
            loaded = json.loads(res_path.read_text(encoding="utf-8"))
            if isinstance(loaded, dict):
                doc = loaded
            else:
                errors.append("[result] result.json top-level must be a JSON object")
        except json.JSONDecodeError as exc:
            errors.append(f"[result] Invalid JSON: {exc}")

    if doc is not None:
        res_rep = audit_result_document(doc, scope_p)
        sections["result"] = res_rep
        errors.extend(f"[result] {e}" for e in res_rep.get("errors", []))
        warnings.extend(f"[result] {w}" for w in res_rep.get("warnings", []))

    # 3. Audit extractions (from --extractions and/or embedded in result.json)
    all_points: List[Any] = []
    fig_map: Dict[str, Dict[str, Any]] = {}
    if doc is not None:
        emb_pts, emb_map = _extract_embedded_points(doc)
        all_points.extend(emb_pts)
        fig_map.update(emb_map)

    if args.extractions:
        ext_path = Path(args.extractions)
        if not ext_path.exists():
            errors.append(f"[extractions] Extractions file not found: {ext_path}")
        else:
            try:
                ext_payload = json.loads(ext_path.read_text(encoding="utf-8"))
                if isinstance(ext_payload, list):
                    all_points.extend(ext_payload)
                elif isinstance(ext_payload, dict):
                    pts = ext_payload.get("extractions", ext_payload.get("data_points", ext_payload.get("points", [])))
                    if isinstance(pts, list):
                        all_points.extend(pts)
                    if isinstance(ext_payload.get("figures"), dict):
                        fig_map.update(ext_payload["figures"])
            except json.JSONDecodeError as exc:
                errors.append(f"[extractions] Invalid JSON: {exc}")

    if all_points:
        ext_rep = audit_extraction_points(all_points, fig_map)
        sections["extractions"] = ext_rep
        errors.extend(f"[extractions] {e}" for e in ext_rep.get("errors", []))
        warnings.extend(f"[extractions] {w}" for w in ext_rep.get("warnings", []))

    passed = len(errors) == 0
    report = {
        "passed": passed,
        "errors": errors,
        "warnings": warnings,
        "sections": sections,
    }
    _emit_report(report, args.out)
    return _exit_code(passed, args.strict)


def _emit_report(report: Dict[str, Any], out_path: Optional[str]) -> None:
    text = json.dumps(report, ensure_ascii=False, indent=2)
    if out_path:
        Path(out_path).write_text(text + "\n", encoding="utf-8")
    print(text)


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="figure_audit.py",
        description="Deterministic, non-blocking scientific figure asset, extraction, and result auditor.",
    )
    sub = parser.add_subparsers(dest="command", required=True)

    p_audit = sub.add_parser("audit", help="Single-pass audit of assets, extractions, and result.json.")
    p_audit.add_argument("--result", required=True, help="Path to result.json.")
    p_audit.add_argument("--dir", help="Optional input directory for asset & SHA-256 inspection.")
    p_audit.add_argument("--scope", help="Optional case.json for scope & output_contract checks.")
    p_audit.add_argument("--extractions", help="Optional standalone extractions JSON.")
    p_audit.add_argument("--out", help="Optional path to write JSON report.")
    p_audit.add_argument("--strict", action="store_true", help="Exit 1 when passed=false (default exits 0).")
    p_audit.set_defaults(func=cmd_audit)

    p_assets = sub.add_parser("inspect-assets", help="Inventory and verify figure/source assets.")
    p_assets.add_argument("--dir", required=True, help="Directory containing input assets.")
    p_assets.add_argument("--scope", help="Optional case.json or organizer_supplied_scope JSON.")
    p_assets.add_argument("--out", help="Optional path to write JSON report.")
    p_assets.add_argument("--strict", action="store_true", help="Exit 1 when passed=false (default exits 0).")
    p_assets.set_defaults(func=cmd_inspect_assets)

    p_ext = sub.add_parser("verify-extractions", help="Verify extracted figure/table data points.")
    p_ext.add_argument("--extractions", required=True, help="JSON file of extracted data points.")
    p_ext.add_argument("--out", help="Optional path to write JSON report.")
    p_ext.add_argument("--strict", action="store_true", help="Exit 1 when passed=false (default exits 0).")
    p_ext.set_defaults(func=cmd_verify_extractions)

    p_res = sub.add_parser("verify-result", help="Verify final result.json contract and honest status.")
    p_res.add_argument("--result", required=True, help="Path to result.json.")
    p_res.add_argument("--scope", help="Optional case.json for case_id and output_contract checks.")
    p_res.add_argument("--out", help="Optional path to write JSON report.")
    p_res.add_argument("--strict", action="store_true", help="Exit 1 when passed=false (default exits 0).")
    p_res.set_defaults(func=cmd_verify_result)

    return parser


def main(argv: Optional[List[str]] = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)
    return int(args.func(args))


if __name__ == "__main__":
    sys.exit(main())
