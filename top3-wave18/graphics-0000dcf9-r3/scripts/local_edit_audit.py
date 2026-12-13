#!/usr/bin/env python3
"""Local Edit & Continuous Version Protection Audit CLI (G03).

Pure Python 3.9+ stdlib CLI for scientific figure local-edit isolation,
immutable baseline snapshots, continuous version chain verification, and
contract-friendly result auditing.

Non-blocking by default: exits 0 with structured JSON (`errors`, `warnings`,
`metrics`). Pass `--strict` to exit 1 when `errors` is non-empty.
"""

from __future__ import annotations

import argparse
import ast
import datetime
import difflib
import hashlib
import json
import math
import os
import re
import shutil
import struct
import sys
import xml.etree.ElementTree as ET
import zlib
from pathlib import Path
from typing import Any, Dict, Iterable, List, Optional, Sequence, Tuple


# ---------------------------------------------------------------------------
# Common Utilities
# ---------------------------------------------------------------------------

def sha256_file(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as f:
        for chunk in iter(lambda: f.read(65536), b""):
            h.update(chunk)
    return h.hexdigest()


def resolve_path(raw: str, base_dir: Optional[Path] = None) -> Path:
    p = Path(raw)
    if p.is_absolute():
        return p
    if base_dir is not None:
        return (base_dir / p).resolve()
    return p.resolve()


def same_physical_file(a: Path, b: Path) -> bool:
    try:
        return a.resolve() == b.resolve() or (a.exists() and b.exists() and os.path.samefile(a, b))
    except OSError:
        return a.resolve() == b.resolve()


def parse_bbox(spec: str) -> Tuple[float, float, float, float]:
    parts = [s.strip() for s in spec.split(",")]
    if len(parts) != 4:
        raise ValueError(f"Expected bbox as 'x,y,w,h', got: {spec!r}")
    x, y, w, h = (float(v) for v in parts)
    if w < 0 or h < 0:
        raise ValueError(f"Bbox width/height must be non-negative: {spec!r}")
    return (x, y, w, h)


def parse_line_range(spec: str) -> Tuple[int, int]:
    if ":" in spec:
        a, b = spec.split(":", 1)
        start, end = int(a.strip()), int(b.strip())
    elif "-" in spec:
        a, b = spec.split("-", 1)
        start, end = int(a.strip()), int(b.strip())
    else:
        start = end = int(spec.strip())
    if start < 1 or end < start:
        raise ValueError(f"Invalid 1-indexed line range: {spec!r}")
    return (start, end)


def make_report(
    command: str,
    errors: List[Dict[str, Any]],
    warnings: List[Dict[str, Any]],
    metrics: Dict[str, Any],
    extra: Optional[Dict[str, Any]] = None,
) -> Dict[str, Any]:
    status = "fail" if errors else ("warn" if warnings else "pass")
    report: Dict[str, Any] = {
        "command": command,
        "ok": len(errors) == 0,
        "status": status,
        "error_count": len(errors),
        "warning_count": len(warnings),
        "errors": errors,
        "warnings": warnings,
        "metrics": metrics,
    }
    if extra:
        report.update(extra)
    return report


def emit_report(report: Dict[str, Any], output_path: Optional[str], strict: bool) -> int:
    payload = json.dumps(report, indent=2, ensure_ascii=False)
    if output_path:
        out = Path(output_path)
        out.parent.mkdir(parents=True, exist_ok=True)
        out.write_text(payload + "\n", encoding="utf-8")
    print(payload)
    if strict and not report.get("ok", False):
        return 1
    return 0


# ---------------------------------------------------------------------------
# SVG Parsing & Geometry Helpers
# ---------------------------------------------------------------------------

_NUM_RE = re.compile(r"[-+]?(?:\d+\.?\d*|\.\d+)(?:[eE][-+]?\d+)?")


def _strip_ns(tag: str) -> str:
    if "}" in tag:
        return tag.split("}", 1)[1]
    return tag


def _parse_svg_length(val: Optional[str]) -> Optional[float]:
    if not val:
        return None
    m = _NUM_RE.search(val.strip())
    return float(m.group(0)) if m else None


def _extract_svg_geometry(root: ET.Element) -> Dict[str, Any]:
    width_raw = root.attrib.get("width")
    height_raw = root.attrib.get("height")
    vb_raw = root.attrib.get("viewBox") or root.attrib.get("viewbox")
    vb = None
    if vb_raw:
        nums = [float(x) for x in _NUM_RE.findall(vb_raw)]
        if len(nums) == 4:
            vb = nums
    w = _parse_svg_length(width_raw) or (vb[2] if vb else None)
    h = _parse_svg_length(height_raw) or (vb[3] if vb else None)
    aspect = round(w / h, 6) if (w and h and h > 0) else None
    return {
        "width_raw": width_raw,
        "height_raw": height_raw,
        "viewBox": vb,
        "width": w,
        "height": h,
        "aspect_ratio": aspect,
    }


def _element_points(elem: ET.Element) -> List[Tuple[float, float]]:
    pts: List[Tuple[float, float]] = []
    attr = elem.attrib
    for xk, yk in (("x", "y"), ("cx", "cy"), ("x1", "y1"), ("x2", "y2")):
        xv = _parse_svg_length(attr.get(xk))
        yv = _parse_svg_length(attr.get(yk))
        if xv is not None and yv is not None:
            pts.append((xv, yv))
    if "x" in attr and "y" in attr and "width" in attr and "height" in attr:
        x = _parse_svg_length(attr.get("x"))
        y = _parse_svg_length(attr.get("y"))
        w = _parse_svg_length(attr.get("width"))
        h = _parse_svg_length(attr.get("height"))
        if None not in (x, y, w, h):
            pts.append((x + w, y + h))  # type: ignore[operator]
    if "points" in attr:
        nums = [float(v) for v in _NUM_RE.findall(attr["points"])]
        for i in range(0, len(nums) - 1, 2):
            pts.append((nums[i], nums[i + 1]))
    return pts


def _point_in_bboxes(x: float, y: float, bboxes: Sequence[Tuple[float, float, float, float]]) -> bool:
    for bx, by, bw, bh in bboxes:
        if bx <= x <= bx + bw and by <= y <= by + bh:
            return True
    return False


def _element_in_bboxes(elem: ET.Element, bboxes: Sequence[Tuple[float, float, float, float]]) -> bool:
    if not bboxes:
        return False
    pts = _element_points(elem)
    if not pts:
        return False
    return all(_point_in_bboxes(x, y, bboxes) for x, y in pts)


def _canonical_attrs(elem: ET.Element) -> Dict[str, str]:
    return {k: v.strip() for k, v in sorted(elem.attrib.items())}


def _flatten_svg(
    root: ET.Element,
    allow_ids: Sequence[str],
    allow_prefixes: Sequence[str],
    allow_bboxes: Sequence[Tuple[float, float, float, float]],
) -> List[Dict[str, Any]]:
    records: List[Dict[str, Any]] = []
    allow_id_set = set(allow_ids)

    def _is_id_allowed(eid: Optional[str]) -> bool:
        if not eid:
            return False
        if eid in allow_id_set:
            return True
        return any(eid.startswith(pref) for pref in allow_prefixes)

    def walk(node: ET.Element, path: str, ancestor_allowed: bool) -> None:
        tag = _strip_ns(node.tag)
        eid = node.attrib.get("id")
        in_scope = ancestor_allowed or _is_id_allowed(eid) or _element_in_bboxes(node, allow_bboxes)
        key = f"id:{eid}" if eid else path
        records.append(
            {
                "key": key,
                "path": path,
                "tag": tag,
                "id": eid,
                "attrs": _canonical_attrs(node),
                "text": (node.text or "").strip(),
                "tail": (node.tail or "").strip(),
                "in_scope": in_scope,
            }
        )
        tag_counts: Dict[str, int] = {}
        for child in list(node):
            ctag = _strip_ns(child.tag)
            idx = tag_counts.get(ctag, 0)
            tag_counts[ctag] = idx + 1
            walk(child, f"{path}/{ctag}[{idx}]", in_scope)

    walk(root, _strip_ns(root.tag), False)
    return records


# ---------------------------------------------------------------------------
# Pure-Stdlib PNG Decoder (8-bit Gray/RGB/GrayA/RGBA, all 5 filter types)
# ---------------------------------------------------------------------------

_PNG_SIG = b"\x89PNG\r\n\x1a\n"


def _paeth(a: int, b: int, c: int) -> int:
    p = a + b - c
    pa = abs(p - a)
    pb = abs(p - b)
    pc = abs(p - c)
    if pa <= pb and pa <= pc:
        return a
    if pb <= pc:
        return b
    return c


def decode_png(path: Path) -> Dict[str, Any]:
    raw = path.read_bytes()
    if len(raw) < 8 or raw[:8] != _PNG_SIG:
        raise ValueError(f"Not a valid PNG file (bad signature): {path}")

    pos = 8
    ihdr: Optional[Tuple[int, int, int, int, int, int, int]] = None
    phys: Optional[Tuple[int, int, int]] = None
    idat_parts: List[bytes] = []

    while pos + 8 <= len(raw):
        length = struct.unpack(">I", raw[pos : pos + 4])[0]
        ctype = raw[pos + 4 : pos + 8]
        cdata = raw[pos + 8 : pos + 8 + length]
        pos += 12 + length
        if ctype == b"IHDR":
            ihdr = struct.unpack(">IIBBBBB", cdata)
        elif ctype == b"pHYs" and len(cdata) == 9:
            phys = struct.unpack(">IIB", cdata)
        elif ctype == b"IDAT":
            idat_parts.append(cdata)
        elif ctype == b"IEND":
            break

    if ihdr is None:
        raise ValueError(f"PNG missing IHDR chunk: {path}")

    width, height, bit_depth, color_type, compression, filt_method, interlace = ihdr
    dpi_x: Optional[float] = None
    dpi_y: Optional[float] = None
    if phys is not None:
        ppux, ppuy, unit = phys
        if unit == 1:  # meters
            dpi_x = round(ppux * 0.0254, 2)
            dpi_y = round(ppuy * 0.0254, 2)

    channels_map = {0: 1, 2: 3, 4: 2, 6: 4}
    pixels: Optional[List[bytes]] = None
    decode_note: Optional[str] = None

    if bit_depth == 8 and color_type in channels_map and interlace == 0:
        bpp = channels_map[color_type]
        stride = width * bpp
        decompressed = zlib.decompress(b"".join(idat_parts))
        expected_len = height * (1 + stride)
        if len(decompressed) < expected_len:
            raise ValueError(f"PNG IDAT truncated ({len(decompressed)} < {expected_len}): {path}")
        rows: List[bytes] = []
        prev = bytearray(stride)
        offset = 0
        for _ in range(height):
            ftype = decompressed[offset]
            offset += 1
            scan = bytearray(decompressed[offset : offset + stride])
            offset += stride
            if ftype == 0:
                pass
            elif ftype == 1:  # Sub
                for i in range(bpp, stride):
                    scan[i] = (scan[i] + scan[i - bpp]) & 0xFF
            elif ftype == 2:  # Up
                for i in range(stride):
                    scan[i] = (scan[i] + prev[i]) & 0xFF
            elif ftype == 3:  # Average
                for i in range(stride):
                    left = scan[i - bpp] if i >= bpp else 0
                    scan[i] = (scan[i] + ((left + prev[i]) >> 1)) & 0xFF
            elif ftype == 4:  # Paeth
                for i in range(stride):
                    left = scan[i - bpp] if i >= bpp else 0
                    up = prev[i]
                    ul = prev[i - bpp] if i >= bpp else 0
                    scan[i] = (scan[i] + _paeth(left, up, ul)) & 0xFF
            else:
                raise ValueError(f"Unsupported PNG filter type {ftype}: {path}")
            rows.append(bytes(scan))
            prev = scan
        pixels = rows
    else:
        decode_note = (
            f"Pixel decoding skipped for bit_depth={bit_depth}, color_type={color_type}, interlace={interlace}"
        )

    return {
        "width": width,
        "height": height,
        "aspect_ratio": round(width / height, 6) if height > 0 else None,
        "bit_depth": bit_depth,
        "color_type": color_type,
        "channels": channels_map.get(color_type),
        "dpi_x": dpi_x,
        "dpi_y": dpi_y,
        "pixels": pixels,
        "decode_note": decode_note,
    }


# ---------------------------------------------------------------------------
# Subcommand 1: snapshot
# ---------------------------------------------------------------------------

def cmd_snapshot(args: argparse.Namespace) -> int:
    errors: List[Dict[str, Any]] = []
    warnings: List[Dict[str, Any]] = []
    base_dir = Path(args.base_dir).resolve() if args.base_dir else None

    src = resolve_path(args.source, base_dir)
    dest_dir = resolve_path(args.store_dir, base_dir)
    manifest_path = resolve_path(args.manifest, base_dir) if args.manifest else (dest_dir / "version_manifest.json")

    if not src.exists():
        errors.append({"code": "missing_source", "message": f"Source artifact not found: {src}"})
        return emit_report(make_report("snapshot", errors, warnings, {}), args.output, args.strict)

    dest_dir.mkdir(parents=True, exist_ok=True)
    ext = src.suffix
    safe_ver = re.sub(r"[^A-Za-z0-9._-]+", "_", args.version)
    snap_name = f"{safe_ver}_{src.stem}{ext}"
    snap_path = dest_dir / snap_name

    if snap_path.exists():
        errors.append(
            {
                "code": "snapshot_exists_refused",
                "message": f"Refusing to overwrite immutable snapshot: {snap_path}",
            }
        )
        return emit_report(make_report("snapshot", errors, warnings, {"snapshot_path": str(snap_path)}), args.output, args.strict)

    shutil.copy2(src, snap_path)
    digest = sha256_file(snap_path)

    geom: Dict[str, Any] = {}
    if ext.lower() == ".svg":
        try:
            root = ET.fromstring(snap_path.read_text(encoding="utf-8"))
            geom = _extract_svg_geometry(root)
        except Exception as exc:
            warnings.append({"code": "svg_parse_warning", "message": str(exc)})
    elif ext.lower() == ".png":
        try:
            info = decode_png(snap_path)
            geom = {k: info[k] for k in ("width", "height", "aspect_ratio", "dpi_x", "dpi_y", "color_type")}
        except Exception as exc:
            warnings.append({"code": "png_parse_warning", "message": str(exc)})

    if manifest_path.exists():
        try:
            manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
        except Exception as exc:
            errors.append({"code": "invalid_manifest_json", "message": f"Cannot parse {manifest_path}: {exc}"})
            return emit_report(make_report("snapshot", errors, warnings, {}), args.output, args.strict)
    else:
        manifest = {"schema": "g03_version_manifest_v1", "versions": []}

    versions = manifest.setdefault("versions", [])
    if any(v.get("version") == args.version for v in versions):
        errors.append(
            {
                "code": "duplicate_version_id",
                "message": f"Version {args.version!r} already exists in {manifest_path}",
            }
        )
        snap_path.unlink(missing_ok=True)
        return emit_report(make_report("snapshot", errors, warnings, {}), args.output, args.strict)

    entry: Dict[str, Any] = {
        "version": args.version,
        "is_baseline": bool(args.baseline or len(versions) == 0),
        "parent_version": args.parent,
        "source_path": str(src),
        "artifact_path": str(snap_path),
        "sha256": digest,
        "created_at": datetime.datetime.now(datetime.timezone.utc).isoformat(),
        "changelog": args.changelog or ("Immutable pre-edit baseline snapshot" if (args.baseline or len(versions) == 0) else ""),
        "target_ids": list(args.allow_id or []),
        "target_bboxes": list(args.allow_bbox or []),
        "geometry": geom,
    }
    versions.append(entry)
    manifest_path.parent.mkdir(parents=True, exist_ok=True)
    manifest_path.write_text(json.dumps(manifest, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")

    return emit_report(
        make_report(
            "snapshot",
            errors,
            warnings,
            {"version": args.version, "sha256": digest, "total_versions": len(versions)},
            extra={"snapshot_path": str(snap_path), "manifest_path": str(manifest_path)},
        ),
        args.output,
        args.strict,
    )


# ---------------------------------------------------------------------------
# Subcommand 2: diff-svg
# ---------------------------------------------------------------------------

def cmd_diff_svg(args: argparse.Namespace) -> int:
    errors: List[Dict[str, Any]] = []
    warnings: List[Dict[str, Any]] = []
    base_dir = Path(args.base_dir).resolve() if args.base_dir else None

    base_path = resolve_path(args.baseline, base_dir)
    edit_path = resolve_path(args.edited, base_dir)

    for label, p in (("baseline", base_path), ("edited", edit_path)):
        if not p.exists():
            errors.append({"code": f"missing_{label}", "message": f"{label} SVG not found: {p}"})
    if errors:
        return emit_report(make_report("diff-svg", errors, warnings, {}), args.output, args.strict)

    if same_physical_file(base_path, edit_path):
        errors.append(
            {
                "code": "baseline_overwritten_in_place",
                "message": "Baseline and edited SVG point to the exact same file; immutable baseline copy is required.",
            }
        )

    try:
        base_root = ET.fromstring(base_path.read_text(encoding="utf-8"))
    except ET.ParseError as exc:
        errors.append({"code": "broken_svg_xml", "message": f"Baseline SVG XML parse error: {exc}"})
        return emit_report(make_report("diff-svg", errors, warnings, {}), args.output, args.strict)

    try:
        edit_root = ET.fromstring(edit_path.read_text(encoding="utf-8"))
    except ET.ParseError as exc:
        errors.append({"code": "broken_svg_xml", "message": f"Edited SVG XML parse error: {exc}"})
        return emit_report(make_report("diff-svg", errors, warnings, {}), args.output, args.strict)

    base_geom = _extract_svg_geometry(base_root)
    edit_geom = _extract_svg_geometry(edit_root)

    if not args.allow_canvas_change:
        for field in ("width", "height", "viewBox", "aspect_ratio"):
            if base_geom.get(field) != edit_geom.get(field):
                errors.append(
                    {
                        "code": "canvas_geometry_changed",
                        "field": field,
                        "baseline": base_geom.get(field),
                        "edited": edit_geom.get(field),
                        "message": f"Unintended SVG canvas {field} drift: {base_geom.get(field)} -> {edit_geom.get(field)}",
                    }
                )

    allow_bboxes: List[Tuple[float, float, float, float]] = []
    for raw_b in args.allow_bbox or []:
        try:
            allow_bboxes.append(parse_bbox(raw_b))
        except ValueError as exc:
            errors.append({"code": "invalid_bbox", "message": str(exc)})

    allow_ids = list(args.allow_id or [])
    allow_prefixes = list(args.allow_id_prefix or [])

    base_nodes = _flatten_svg(base_root, allow_ids, allow_prefixes, allow_bboxes)
    edit_nodes = _flatten_svg(edit_root, allow_ids, allow_prefixes, allow_bboxes)

    # Skip root <svg> attribute check if already handled by geometry check
    base_map = {n["key"]: n for n in base_nodes[1:]}
    edit_map = {n["key"]: n for n in edit_nodes[1:]}

    in_scope_changes: List[Dict[str, Any]] = []
    collateral_changes: List[Dict[str, Any]] = []

    all_keys = list(dict.fromkeys(list(base_map.keys()) + list(edit_map.keys())))
    for k in all_keys:
        bn = base_map.get(k)
        en = edit_map.get(k)
        if bn is None and en is not None:
            item = {"change": "added", "key": k, "tag": en["tag"], "id": en["id"], "path": en["path"]}
            (in_scope_changes if en["in_scope"] else collateral_changes).append(item)
        elif bn is not None and en is None:
            item = {"change": "deleted", "key": k, "tag": bn["tag"], "id": bn["id"], "path": bn["path"]}
            (in_scope_changes if bn["in_scope"] else collateral_changes).append(item)
        elif bn is not None and en is not None:
            diffs = []
            if bn["tag"] != en["tag"]:
                diffs.append("tag")
            if bn["attrs"] != en["attrs"]:
                diffs.append("attrs")
            if bn["text"] != en["text"]:
                diffs.append("text")
            if bn["tail"] != en["tail"]:
                diffs.append("tail")
            if diffs:
                item = {
                    "change": "modified",
                    "key": k,
                    "tag": en["tag"],
                    "id": en["id"],
                    "path": en["path"],
                    "fields": diffs,
                }
                if bn["in_scope"] or en["in_scope"]:
                    in_scope_changes.append(item)
                else:
                    collateral_changes.append(item)

    if collateral_changes:
        errors.append(
            {
                "code": "collateral_svg_edit",
                "count": len(collateral_changes),
                "message": f"Detected {len(collateral_changes)} modification(s) outside allowed target IDs/bboxes.",
                "samples": collateral_changes[:10],
            }
        )

    if (allow_ids or allow_prefixes or allow_bboxes) and not in_scope_changes and not collateral_changes:
        warnings.append(
            {
                "code": "no_target_change_detected",
                "message": "No elements changed inside the declared target edit scope.",
            }
        )

    metrics = {
        "baseline_sha256": sha256_file(base_path),
        "edited_sha256": sha256_file(edit_path),
        "baseline_geometry": base_geom,
        "edited_geometry": edit_geom,
        "baseline_elements": len(base_nodes),
        "edited_elements": len(edit_nodes),
        "in_scope_change_count": len(in_scope_changes),
        "collateral_change_count": len(collateral_changes),
    }
    return emit_report(
        make_report("diff-svg", errors, warnings, metrics, extra={"in_scope_changes": in_scope_changes[:20]}),
        args.output,
        args.strict,
    )


# ---------------------------------------------------------------------------
# Subcommand 3: diff-raster
# ---------------------------------------------------------------------------

def cmd_diff_raster(args: argparse.Namespace) -> int:
    errors: List[Dict[str, Any]] = []
    warnings: List[Dict[str, Any]] = []
    base_dir = Path(args.base_dir).resolve() if args.base_dir else None

    base_path = resolve_path(args.baseline, base_dir)
    edit_path = resolve_path(args.edited, base_dir)

    for label, p in (("baseline", base_path), ("edited", edit_path)):
        if not p.exists():
            errors.append({"code": f"missing_{label}", "message": f"{label} PNG not found: {p}"})
    if errors:
        return emit_report(make_report("diff-raster", errors, warnings, {}), args.output, args.strict)

    if same_physical_file(base_path, edit_path):
        errors.append(
            {
                "code": "baseline_overwritten_in_place",
                "message": "Baseline and edited PNG point to the exact same file; immutable baseline copy is required.",
            }
        )

    try:
        b_img = decode_png(base_path)
    except Exception as exc:
        errors.append({"code": "broken_png", "message": f"Baseline PNG decode error: {exc}"})
        return emit_report(make_report("diff-raster", errors, warnings, {}), args.output, args.strict)

    try:
        e_img = decode_png(edit_path)
    except Exception as exc:
        errors.append({"code": "broken_png", "message": f"Edited PNG decode error: {exc}"})
        return emit_report(make_report("diff-raster", errors, warnings, {}), args.output, args.strict)

    if not args.allow_canvas_change:
        if (b_img["width"], b_img["height"]) != (e_img["width"], e_img["height"]):
            errors.append(
                {
                    "code": "canvas_geometry_changed",
                    "message": (
                        f"Unintended raster dimensions drift: "
                        f"{b_img['width']}x{b_img['height']} -> {e_img['width']}x{e_img['height']}"
                    ),
                }
            )
        if b_img["dpi_x"] is not None and e_img["dpi_x"] is not None:
            if abs(b_img["dpi_x"] - e_img["dpi_x"]) > 1.0 or abs((b_img["dpi_y"] or 0) - (e_img["dpi_y"] or 0)) > 1.0:
                errors.append(
                    {
                        "code": "dpi_changed",
                        "message": f"Unintended DPI drift: ({b_img['dpi_x']}, {b_img['dpi_y']}) -> ({e_img['dpi_x']}, {e_img['dpi_y']})",
                    }
                )
        if b_img["color_type"] != e_img["color_type"]:
            warnings.append(
                {
                    "code": "color_type_changed",
                    "message": f"PNG color_type changed: {b_img['color_type']} -> {e_img['color_type']}",
                }
            )

    allow_bboxes: List[Tuple[float, float, float, float]] = []
    for raw_b in args.allow_bbox or []:
        try:
            allow_bboxes.append(parse_bbox(raw_b))
        except ValueError as exc:
            errors.append({"code": "invalid_bbox", "message": str(exc)})

    changed_inside = 0
    changed_outside = 0
    out_min_x: Optional[int] = None
    out_min_y: Optional[int] = None
    out_max_x: Optional[int] = None
    out_max_y: Optional[int] = None
    total_pixels = b_img["width"] * b_img["height"]
    tol = max(0, int(args.pixel_tolerance))

    if (
        b_img["pixels"] is not None
        and e_img["pixels"] is not None
        and b_img["width"] == e_img["width"]
        and b_img["height"] == e_img["height"]
        and b_img["channels"] == e_img["channels"]
    ):
        w = b_img["width"]
        h = b_img["height"]
        ch = b_img["channels"]
        b_rows = b_img["pixels"]
        e_rows = e_img["pixels"]
        for y in range(h):
            br = b_rows[y]
            er = e_rows[y]
            if br == er:
                continue
            for x in range(w):
                off = x * ch
                diff = False
                for c in range(ch):
                    if abs(br[off + c] - er[off + c]) > tol:
                        diff = True
                        break
                if diff:
                    if _point_in_bboxes(float(x), float(y), allow_bboxes):
                        changed_inside += 1
                    else:
                        changed_outside += 1
                        if out_min_x is None or x < out_min_x:
                            out_min_x = x
                        if out_max_x is None or x > out_max_x:
                            out_max_x = x
                        if out_min_y is None or y < out_min_y:
                            out_min_y = y
                        if out_max_y is None or y > out_max_y:
                            out_max_y = y
    else:
        if b_img["decode_note"] or e_img["decode_note"]:
            warnings.append(
                {
                    "code": "pixel_diff_skipped",
                    "message": b_img["decode_note"] or e_img["decode_note"],
                }
            )

    if changed_outside > 0:
        errors.append(
            {
                "code": "collateral_raster_edit",
                "changed_outside_pixels": changed_outside,
                "outside_drift_bbox": [
                    out_min_x,
                    out_min_y,
                    (out_max_x - out_min_x + 1) if (out_max_x is not None and out_min_x is not None) else 0,
                    (out_max_y - out_min_y + 1) if (out_max_y is not None and out_min_y is not None) else 0,
                ],
                "message": f"Detected {changed_outside} modified pixel(s) outside allowed target bbox(es).",
            }
        )

    if allow_bboxes and changed_inside == 0 and changed_outside == 0:
        warnings.append(
            {
                "code": "no_target_change_detected",
                "message": "No pixels changed inside the declared target bbox(es).",
            }
        )

    metrics = {
        "baseline_sha256": sha256_file(base_path),
        "edited_sha256": sha256_file(edit_path),
        "width": b_img["width"],
        "height": b_img["height"],
        "dpi_x": b_img["dpi_x"],
        "dpi_y": b_img["dpi_y"],
        "total_pixels": total_pixels,
        "changed_inside_pixels": changed_inside,
        "changed_outside_pixels": changed_outside,
        "outside_drift_pct": round((changed_outside / total_pixels) * 100.0, 6) if total_pixels > 0 else 0.0,
    }
    return emit_report(make_report("diff-raster", errors, warnings, metrics), args.output, args.strict)


# ---------------------------------------------------------------------------
# Subcommand 4: diff-script
# ---------------------------------------------------------------------------

def _top_level_python_symbols(tree: ast.Module) -> Dict[str, str]:
    symbols: Dict[str, str] = {}
    for idx, node in enumerate(tree.body):
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)):
            name = node.name
        elif isinstance(node, ast.Assign) and len(node.targets) == 1 and isinstance(node.targets[0], ast.Name):
            name = node.targets[0].id
        else:
            name = f"__stmt_{idx}__"
        symbols[name] = ast.dump(node, include_attributes=False)
    return symbols


def cmd_diff_script(args: argparse.Namespace) -> int:
    errors: List[Dict[str, Any]] = []
    warnings: List[Dict[str, Any]] = []
    base_dir = Path(args.base_dir).resolve() if args.base_dir else None

    base_path = resolve_path(args.baseline, base_dir)
    edit_path = resolve_path(args.edited, base_dir)

    for label, p in (("baseline", base_path), ("edited", edit_path)):
        if not p.exists():
            errors.append({"code": f"missing_{label}", "message": f"{label} script not found: {p}"})
    if errors:
        return emit_report(make_report("diff-script", errors, warnings, {}), args.output, args.strict)

    if same_physical_file(base_path, edit_path):
        errors.append(
            {
                "code": "baseline_overwritten_in_place",
                "message": "Baseline and edited script point to the exact same file.",
            }
        )

    base_text = base_path.read_text(encoding="utf-8")
    edit_text = edit_path.read_text(encoding="utf-8")

    collateral_symbols: List[str] = []
    in_scope_symbols: List[str] = []

    if base_path.suffix.lower() == ".py" or edit_path.suffix.lower() == ".py":
        try:
            base_tree = ast.parse(base_text, filename=str(base_path))
        except SyntaxError as exc:
            errors.append({"code": "broken_script_syntax", "message": f"Baseline Python syntax error: {exc}"})
            return emit_report(make_report("diff-script", errors, warnings, {}), args.output, args.strict)
        try:
            edit_tree = ast.parse(edit_text, filename=str(edit_path))
        except SyntaxError as exc:
            errors.append({"code": "broken_script_syntax", "message": f"Edited Python syntax error: {exc}"})
            return emit_report(make_report("diff-script", errors, warnings, {}), args.output, args.strict)

        if args.allow_symbol:
            allow_set = set(args.allow_symbol)
            b_syms = _top_level_python_symbols(base_tree)
            e_syms = _top_level_python_symbols(edit_tree)
            for sym in sorted(set(b_syms.keys()) | set(e_syms.keys())):
                if b_syms.get(sym) != e_syms.get(sym):
                    if sym in allow_set:
                        in_scope_symbols.append(sym)
                    else:
                        collateral_symbols.append(sym)
            if collateral_symbols:
                errors.append(
                    {
                        "code": "collateral_script_edit",
                        "symbols": collateral_symbols,
                        "message": f"Modified Python symbol(s) outside allowed scope: {collateral_symbols}",
                    }
                )

    collateral_lines: List[int] = []
    if args.allow_lines:
        ranges: List[Tuple[int, int]] = []
        for raw_r in args.allow_lines:
            try:
                ranges.append(parse_line_range(raw_r))
            except ValueError as exc:
                errors.append({"code": "invalid_line_range", "message": str(exc)})
        b_lines = base_text.splitlines()
        e_lines = edit_text.splitlines()
        sm = difflib.SequenceMatcher(None, b_lines, e_lines)
        for tag, i1, i2, j1, j2 in sm.get_opcodes():
            if tag == "equal":
                continue
            touched = range(i1 + 1, max(i1 + 1, i2) + 1) if i2 > i1 else [i1 + 1]
            for ln in touched:
                if not any(lo <= ln <= hi for lo, hi in ranges):
                    collateral_lines.append(ln)
        if collateral_lines:
            errors.append(
                {
                    "code": "collateral_script_edit",
                    "lines": collateral_lines[:20],
                    "message": f"Modified baseline line(s) outside allowed ranges: {collateral_lines[:20]}",
                }
            )

    metrics = {
        "baseline_sha256": sha256_file(base_path),
        "edited_sha256": sha256_file(edit_path),
        "in_scope_symbols": in_scope_symbols,
        "collateral_symbols": collateral_symbols,
        "collateral_line_count": len(collateral_lines),
    }
    return emit_report(make_report("diff-script", errors, warnings, metrics), args.output, args.strict)


# ---------------------------------------------------------------------------
# Subcommand 5: verify-versions
# ---------------------------------------------------------------------------

def cmd_verify_versions(args: argparse.Namespace) -> int:
    errors: List[Dict[str, Any]] = []
    warnings: List[Dict[str, Any]] = []
    base_dir = Path(args.base_dir).resolve() if args.base_dir else None

    manifest_path = resolve_path(args.manifest, base_dir)
    if not manifest_path.exists():
        errors.append({"code": "missing_manifest", "message": f"Version manifest not found: {manifest_path}"})
        return emit_report(make_report("verify-versions", errors, warnings, {}), args.output, args.strict)

    try:
        data = json.loads(manifest_path.read_text(encoding="utf-8"))
    except Exception as exc:
        errors.append({"code": "invalid_manifest_json", "message": f"Malformed manifest JSON: {exc}"})
        return emit_report(make_report("verify-versions", errors, warnings, {}), args.output, args.strict)

    versions = data.get("versions") or data.get("history") or []
    if not isinstance(versions, list) or len(versions) == 0:
        errors.append({"code": "empty_version_chain", "message": "Version manifest contains no version entries."})
        return emit_report(make_report("verify-versions", errors, warnings, {}), args.output, args.strict)

    seen_ids: Dict[str, Dict[str, Any]] = {}
    path_to_digest: Dict[str, str] = {}
    baseline_entry: Optional[Dict[str, Any]] = None
    verified_count = 0

    for idx, entry in enumerate(versions):
        if not isinstance(entry, dict):
            errors.append({"code": "invalid_version_entry", "message": f"Version entry #{idx} is not an object."})
            continue
        vid = entry.get("version") or entry.get("version_id") or entry.get("id")
        if not vid or not isinstance(vid, str):
            errors.append({"code": "missing_version_id", "message": f"Version entry #{idx} missing version id."})
            continue
        if vid in seen_ids:
            errors.append({"code": "duplicate_version_id", "message": f"Duplicate version id: {vid}"})
            continue

        is_base = bool(entry.get("is_baseline")) or idx == 0
        if is_base and baseline_entry is None:
            baseline_entry = entry

        parent = entry.get("parent_version") or entry.get("parent")
        if not is_base:
            if not parent:
                errors.append(
                    {
                        "code": "broken_version_chain",
                        "version": vid,
                        "message": f"Non-baseline version {vid!r} missing parent_version link.",
                    }
                )
            elif parent not in seen_ids:
                errors.append(
                    {
                        "code": "broken_version_chain",
                        "version": vid,
                        "message": f"Version {vid!r} references unknown/future parent {parent!r}.",
                    }
                )
            changelog = entry.get("changelog") or entry.get("edit_summary") or entry.get("edit_scope")
            if not changelog:
                warnings.append(
                    {
                        "code": "missing_edit_changelog",
                        "version": vid,
                        "message": f"Version {vid!r} has no changelog/edit_scope description.",
                    }
                )

        art_raw = entry.get("artifact_path") or entry.get("path") or entry.get("file")
        if not art_raw:
            errors.append({"code": "missing_version_artifact", "version": vid, "message": f"Version {vid!r} missing artifact_path."})
            seen_ids[vid] = entry
            continue

        art_path = resolve_path(str(art_raw), base_dir or manifest_path.parent)
        if not art_path.exists():
            errors.append(
                {
                    "code": "missing_version_artifact",
                    "version": vid,
                    "message": f"Archived artifact for {vid!r} does not exist: {art_path}",
                }
            )
            seen_ids[vid] = entry
            continue

        actual_sha = sha256_file(art_path)
        declared_sha = entry.get("sha256")
        if declared_sha and actual_sha.lower() != str(declared_sha).lower():
            errors.append(
                {
                    "code": "version_digest_mismatch",
                    "version": vid,
                    "expected": declared_sha,
                    "actual": actual_sha,
                    "message": f"SHA-256 mismatch for {vid!r} ({art_path}); immutable history corrupted.",
                }
            )
        else:
            verified_count += 1

        resolved_key = str(art_path.resolve())
        if resolved_key in path_to_digest and path_to_digest[resolved_key] != actual_sha:
            errors.append(
                {
                    "code": "baseline_overwritten_in_place",
                    "version": vid,
                    "message": f"Version {vid!r} overwrote an earlier archived path: {art_path}",
                }
            )
        if baseline_entry is not None and entry is not baseline_entry:
            base_art_raw = baseline_entry.get("artifact_path") or baseline_entry.get("path") or baseline_entry.get("file")
            if base_art_raw:
                base_art_path = resolve_path(str(base_art_raw), base_dir or manifest_path.parent)
                if same_physical_file(base_art_path, art_path):
                    errors.append(
                        {
                            "code": "baseline_overwritten_in_place",
                            "version": vid,
                            "message": f"Version {vid!r} points to the same file as immutable baseline.",
                        }
                    )

        path_to_digest[resolved_key] = actual_sha
        seen_ids[vid] = entry

    # Optional original /input baseline check
    if args.original and baseline_entry is not None:
        orig_path = resolve_path(args.original, base_dir)
        if not orig_path.exists():
            errors.append({"code": "missing_original", "message": f"Original input not found: {orig_path}"})
        else:
            orig_sha = sha256_file(orig_path)
            base_art_raw = baseline_entry.get("artifact_path") or baseline_entry.get("path") or baseline_entry.get("file")
            if base_art_raw:
                base_art_path = resolve_path(str(base_art_raw), base_dir or manifest_path.parent)
                if base_art_path.exists():
                    if sha256_file(base_art_path) != orig_sha:
                        errors.append(
                            {
                                "code": "baseline_integrity_failed",
                                "message": "Archived baseline SHA-256 does not match original input file.",
                            }
                        )

    # Optional rollback check
    rollback_verified = None
    if args.rollback_target:
        tgt = seen_ids.get(args.rollback_target)
        if not tgt:
            errors.append(
                {
                    "code": "invalid_rollback_target",
                    "message": f"Rollback target {args.rollback_target!r} not found in version chain.",
                }
            )
            rollback_verified = False
        else:
            art_raw = tgt.get("artifact_path") or tgt.get("path") or tgt.get("file")
            art_path = resolve_path(str(art_raw), base_dir or manifest_path.parent) if art_raw else None
            if art_path and art_path.exists():
                expected = tgt.get("sha256")
                actual = sha256_file(art_path)
                rollback_verified = (expected is None) or (actual.lower() == str(expected).lower())
            else:
                rollback_verified = False

    metrics = {
        "total_versions": len(versions),
        "verified_versions": verified_count,
        "has_baseline": baseline_entry is not None,
        "rollback_verified": rollback_verified,
    }
    return emit_report(make_report("verify-versions", errors, warnings, metrics), args.output, args.strict)


# ---------------------------------------------------------------------------
# Subcommand 6: verify-result (Law 2 Contract-Friendly Audit)
# ---------------------------------------------------------------------------

def _iter_path_candidates(obj: Any) -> Iterable[Tuple[str, Optional[str]]]:
    if isinstance(obj, str):
        yield (obj, None)
    elif isinstance(obj, dict):
        p = obj.get("path") or obj.get("file") or obj.get("artifact_path") or obj.get("uri")
        if isinstance(p, str):
            yield (p, obj.get("sha256"))


def cmd_verify_result(args: argparse.Namespace) -> int:
    errors: List[Dict[str, Any]] = []
    warnings: List[Dict[str, Any]] = []
    base_dir = Path(args.base_dir).resolve() if args.base_dir else None

    res_path = resolve_path(args.result, base_dir)
    if not res_path.exists():
        errors.append({"code": "missing_result", "message": f"result.json not found: {res_path}"})
        return emit_report(make_report("verify-result", errors, warnings, {}), args.output, args.strict)

    try:
        result = json.loads(res_path.read_text(encoding="utf-8"))
    except Exception as exc:
        errors.append({"code": "invalid_result_json", "message": f"Malformed result.json: {exc}"})
        return emit_report(make_report("verify-result", errors, warnings, {}), args.output, args.strict)

    if not isinstance(result, dict):
        errors.append({"code": "invalid_result_type", "message": "result.json root must be a JSON object."})
        return emit_report(make_report("verify-result", errors, warnings, {}), args.output, args.strict)

    # Honor native output_contract if provided
    contract_missing: List[str] = []
    if args.contract:
        cpath = resolve_path(args.contract, base_dir)
        if cpath.exists():
            try:
                cdata = json.loads(cpath.read_text(encoding="utf-8"))
                oc = cdata.get("output_contract", cdata)
                req_fields = oc.get("required_fields") or oc.get("required") or []
                if isinstance(req_fields, list):
                    for fld in req_fields:
                        if isinstance(fld, str) and fld not in result:
                            contract_missing.append(fld)
            except Exception as exc:
                warnings.append({"code": "contract_parse_warning", "message": str(exc)})
    if contract_missing:
        errors.append(
            {
                "code": "missing_contract_fields",
                "fields": contract_missing,
                "message": f"Missing required native output_contract field(s): {contract_missing}",
            }
        )

    # Accept plain-string OR object sources[] / uncertainties[] (Law 2)
    sources = result.get("sources")
    checked_digests = 0
    if isinstance(sources, list):
        for item in sources:
            for raw_p, declared_sha in _iter_path_candidates(item):
                if raw_p.startswith(("http://", "https://", "wenyon://")):
                    continue
                p = resolve_path(raw_p, base_dir or res_path.parent)
                if p.exists() and declared_sha:
                    checked_digests += 1
                    if sha256_file(p).lower() != str(declared_sha).lower():
                        errors.append(
                            {
                                "code": "source_sha256_mismatch",
                                "path": raw_p,
                                "message": f"Declared sha256 mismatch for source {raw_p}",
                            }
                        )

    # Check declared output artifacts when present
    checked_outputs = 0
    for key in ("outputs", "artifacts", "deliverables", "edited_figure", "version_manifest"):
        val = result.get(key)
        items = val if isinstance(val, list) else ([val] if val is not None else [])
        for item in items:
            for raw_p, declared_sha in _iter_path_candidates(item):
                if raw_p.startswith(("http://", "https://")):
                    continue
                p = resolve_path(raw_p, base_dir or res_path.parent)
                checked_outputs += 1
                if not p.exists():
                    errors.append(
                        {
                            "code": "missing_declared_output",
                            "field": key,
                            "path": raw_p,
                            "message": f"Declared output file does not exist: {raw_p}",
                        }
                    )
                elif declared_sha:
                    checked_digests += 1
                    if sha256_file(p).lower() != str(declared_sha).lower():
                        errors.append(
                            {
                                "code": "output_sha256_mismatch",
                                "field": key,
                                "path": raw_p,
                                "message": f"Declared sha256 mismatch for output {raw_p}",
                            }
                        )

    # Honesty gate for partial/blocked/insufficient_evidence status
    status_val = str(result.get("status", "")).lower()
    if status_val in ("partial", "blocked", "insufficient_evidence"):
        rationale = (
            result.get("reason")
            or result.get("blocked_reason")
            or result.get("summary")
            or result.get("uncertainties")
            or result.get("limitations")
        )
        if not rationale:
            warnings.append(
                {
                    "code": "missing_honesty_rationale",
                    "message": f"Status is {status_val!r} without an explicit reason/uncertainties explanation.",
                }
            )

    metrics = {
        "has_case_id": "case_id" in result,
        "status": result.get("status"),
        "checked_outputs": checked_outputs,
        "checked_digests": checked_digests,
        "missing_contract_fields": len(contract_missing),
    }
    return emit_report(make_report("verify-result", errors, warnings, metrics), args.output, args.strict)


# ---------------------------------------------------------------------------
# Argument Parser
# ---------------------------------------------------------------------------

def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="local_edit_audit.py",
        description="Deterministic local-edit isolation & continuous version protection auditor (G03).",
    )
    sub = parser.add_subparsers(dest="subcommand", required=True)

    def add_common(p: argparse.ArgumentParser) -> None:
        p.add_argument("--base-dir", default=None, help="Optional base directory for relative paths.")
        p.add_argument("-o", "--output", default=None, help="Optional JSON report output path.")
        p.add_argument("--strict", action="store_true", help="Exit 1 when errors are non-empty.")

    # snapshot
    p_snap = sub.add_parser("snapshot", help="Archive an immutable version snapshot and update version manifest.")
    p_snap.add_argument("--source", required=True, help="Path to source figure/script to snapshot.")
    p_snap.add_argument("--store-dir", required=True, help="Directory to store immutable version snapshots.")
    p_snap.add_argument("--version", required=True, help="Semantic version ID (e.g. v0, v1, v2).")
    p_snap.add_argument("--parent", default=None, help="Parent version ID (omit for baseline v0).")
    p_snap.add_argument("--manifest", default=None, help="Path to version_manifest.json.")
    p_snap.add_argument("--baseline", action="store_true", help="Mark this snapshot as immutable baseline.")
    p_snap.add_argument("--changelog", default="", help="Per-edit changelog summary.")
    p_snap.add_argument("--allow-id", action="append", default=[], help="Target SVG ID(s) for this edit.")
    p_snap.add_argument("--allow-bbox", action="append", default=[], help="Target bbox 'x,y,w,h' for this edit.")
    add_common(p_snap)
    p_snap.set_defaults(func=cmd_snapshot)

    # diff-svg
    p_svg = sub.add_parser("diff-svg", help="Audit SVG DOM & canvas isolation outside target IDs/bboxes.")
    p_svg.add_argument("--baseline", required=True, help="Baseline SVG path.")
    p_svg.add_argument("--edited", required=True, help="Edited SVG path.")
    p_svg.add_argument("--allow-id", action="append", default=[], help="Allowed SVG element ID (repeatable).")
    p_svg.add_argument("--allow-id-prefix", action="append", default=[], help="Allowed SVG ID prefix (repeatable).")
    p_svg.add_argument("--allow-bbox", action="append", default=[], help="Allowed SVG bbox 'x,y,w,h' (repeatable).")
    p_svg.add_argument("--allow-canvas-change", action="store_true", help="Allow width/height/viewBox changes.")
    add_common(p_svg)
    p_svg.set_defaults(func=cmd_diff_svg)

    # diff-raster
    p_png = sub.add_parser("diff-raster", help="Audit PNG pixel & DPI/canvas isolation outside target bboxes.")
    p_png.add_argument("--baseline", required=True, help="Baseline PNG path.")
    p_png.add_argument("--edited", required=True, help="Edited PNG path.")
    p_png.add_argument("--allow-bbox", action="append", default=[], help="Allowed pixel bbox 'x,y,w,h' (repeatable).")
    p_png.add_argument("--pixel-tolerance", type=int, default=0, help="Per-channel tolerance (default 0).")
    p_png.add_argument("--allow-canvas-change", action="store_true", help="Allow pixel dimension/DPI changes.")
    add_common(p_png)
    p_png.set_defaults(func=cmd_diff_raster)

    # diff-script
    p_scr = sub.add_parser("diff-script", help="Audit plotting script AST/line isolation outside allowed scope.")
    p_scr.add_argument("--baseline", required=True, help="Baseline script path.")
    p_scr.add_argument("--edited", required=True, help="Edited script path.")
    p_scr.add_argument("--allow-symbol", action="append", default=[], help="Allowed Python top-level symbol.")
    p_scr.add_argument("--allow-lines", action="append", default=[], help="Allowed 1-indexed line range 'start:end'.")
    add_common(p_scr)
    p_scr.set_defaults(func=cmd_diff_script)

    # verify-versions
    p_ver = sub.add_parser("verify-versions", help="Verify continuous version chain, SHA-256 digests, and rollback.")
    p_ver.add_argument("--manifest", required=True, help="Path to version_manifest.json.")
    p_ver.add_argument("--original", default=None, help="Optional original /input baseline path to cross-verify.")
    p_ver.add_argument("--rollback-target", default=None, help="Optional version ID to verify rollback readiness.")
    add_common(p_ver)
    p_ver.set_defaults(func=cmd_verify_versions)

    # verify-result
    p_res = sub.add_parser("verify-result", help="Audit result.json honoring native output_contract verbatim.")
    p_res.add_argument("--result", required=True, help="Path to result.json.")
    p_res.add_argument("--contract", default=None, help="Optional case.json / output_contract JSON.")
    add_common(p_res)
    p_res.set_defaults(func=cmd_verify_result)

    return parser


def main(argv: Optional[Sequence[str]] = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)
    return int(args.func(args))


if __name__ == "__main__":
    sys.exit(main())
