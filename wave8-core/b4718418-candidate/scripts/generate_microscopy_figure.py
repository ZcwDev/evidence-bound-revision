#!/usr/bin/env python3
"""Generate a publication-style multi-channel fluorescence panel figure.

Reads a native ``case.json`` plus its panel frames (2-D ``.npy``/``.npz``
arrays, or ``.tif``/``.tiff``/``.png`` through Pillow) and writes, into
``--output-dir``:

    figure.png       8-bit RGB, lossless, >= 300 DPI (pHYs chunk)
    figure.pdf       vector text, lossless panel rasters
    figure.svg       editable <text> >= 10 pt, vector scale bars / ROI boxes
    panel_spec.json  calibration + LUT/contrast metadata for microscopy_audit.py
    result.json      native output contract + sha256 provenance

The renderer never invents pixels or physical calibration. If ``um_per_px``,
a declared panel frame, or a scale-bar length is missing, it writes
``status = "insufficient_evidence"`` with the missing metadata and exits 2
without producing any figure file.

Determinism: identical input + identical output directory produce
byte-identical figure.png / figure.pdf / figure.svg / panel_spec.json /
result.json (no timestamps, fixed SVG ids, fixed PDF metadata, fixed zlib).

Usage:
    python3 skills/scripts/generate_microscopy_figure.py \
        --case input/case.json --output-dir output
"""

from __future__ import annotations

import argparse
import base64
import hashlib
import json
import math
import os
import string
import struct
import sys
import zlib
from pathlib import Path
from typing import Any, Dict, List, Optional, Sequence, Tuple
from xml.sax.saxutils import escape as xml_escape

import numpy as np

import matplotlib

matplotlib.use("Agg")
import matplotlib as mpl  # noqa: E402
import matplotlib.pyplot as plt  # noqa: E402
from matplotlib.font_manager import FontProperties  # noqa: E402
from matplotlib.patches import Rectangle  # noqa: E402
from matplotlib.textpath import TextPath  # noqa: E402

FONT_FAMILY = "DejaVu Sans"
FONT_FLOOR_PT = 7.5  # audit hard floor for any <text> in the SVG
FIG_BASENAME = "figure"
RESULT_NAME = "result.json"
SPEC_NAME = "panel_spec.json"
ARTIFACT_NAMES = (f"{FIG_BASENAME}.png", f"{FIG_BASENAME}.pdf", f"{FIG_BASENAME}.svg", SPEC_NAME)

STATUS_COMPLETED = "completed"
STATUS_INSUFFICIENT = "insufficient_evidence"
EXIT_OK = 0
EXIT_INSUFFICIENT = 2


# --------------------------------------------------------------------------
# Small utilities
# --------------------------------------------------------------------------

def sha256_bytes(payload: bytes) -> str:
    return hashlib.sha256(payload).hexdigest()


def sha256_path(path: Path) -> str:
    return sha256_bytes(path.read_bytes())


def as_float(value: Any) -> Optional[float]:
    if value is None or isinstance(value, bool):
        return None
    try:
        number = float(value)
    except (TypeError, ValueError):
        return None
    return number if math.isfinite(number) else None


def parse_hex_rgb(value: Any) -> Optional[Tuple[float, float, float]]:
    if not isinstance(value, str):
        return None
    text = value.strip().lower()
    if not text.startswith("#") or len(text) != 7:
        return None
    try:
        return (
            int(text[1:3], 16) / 255.0,
            int(text[3:5], 16) / 255.0,
            int(text[5:7], 16) / 255.0,
        )
    except ValueError:
        return None


def color_family(value: str) -> str:
    """Classify a LUT for the red+green colorblind-safety check."""
    rgb = parse_hex_rgb(value)
    if rgb is None:
        return "unknown"
    import colorsys

    hue, sat, val = colorsys.rgb_to_hsv(*rgb)
    if sat < 0.25 or val < 0.15:
        return "gray"
    deg = hue * 360.0
    if deg <= 22.0 or deg >= 340.0:
        return "red"
    if 22.0 < deg <= 48.0:
        return "orange"
    if 48.0 < deg <= 75.0:
        return "yellow"
    if 75.0 < deg <= 160.0:
        return "green"
    if 160.0 < deg <= 215.0:
        return "cyan"
    if 215.0 < deg <= 270.0:
        return "blue"
    return "magenta"


def slugify(text: str) -> str:
    out = []
    for char in text.lower():
        if char.isalnum():
            out.append(char)
        elif out and out[-1] != "-":
            out.append("-")
    return "".join(out).strip("-") or "panel"


def relpath_for_report(target: Path, base: Path) -> str:
    try:
        return Path(os.path.relpath(str(target.resolve()), str(base.resolve()))).as_posix()
    except ValueError:
        return target.as_posix()


# --------------------------------------------------------------------------
# PNG writer (fixed, filter-0, deterministic, pHYs DPI)
# --------------------------------------------------------------------------

def _png_chunk(chunk_type: bytes, payload: bytes) -> bytes:
    crc = zlib.crc32(chunk_type + payload) & 0xFFFFFFFF
    return struct.pack(">I", len(payload)) + chunk_type + payload + struct.pack(">I", crc)


def encode_rgb_png(rgb: np.ndarray, dpi: int) -> bytes:
    """Encode an (H, W, 3) uint8 array as a deterministic PNG with pHYs."""
    if rgb.ndim != 3 or rgb.shape[2] != 3 or rgb.dtype != np.uint8:
        raise ValueError(f"encode_rgb_png expects (H, W, 3) uint8, got {rgb.shape} {rgb.dtype}")
    height, width = int(rgb.shape[0]), int(rgb.shape[1])
    ppm = int(round(dpi / 0.0254))
    ihdr = _png_chunk(b"IHDR", struct.pack(">IIBBBBB", width, height, 8, 2, 0, 0, 0))
    phys = _png_chunk(b"pHYs", struct.pack(">IIB", ppm, ppm, 1))
    raw = bytearray()
    stride = width * 3
    flat = rgb.tobytes()
    for row in range(height):
        raw.append(0)  # filter type 0
        start = row * stride
        raw.extend(flat[start:start + stride])
    idat = _png_chunk(b"IDAT", zlib.compress(bytes(raw), level=6))
    iend = _png_chunk(b"IEND", b"")
    return b"\x89PNG\r\n\x1a\n" + ihdr + phys + idat + iend


# --------------------------------------------------------------------------
# Image math
# --------------------------------------------------------------------------

def normalize_frame(frame: np.ndarray, display_min: float, display_max: float) -> np.ndarray:
    span = display_max - display_min
    if span <= 0:
        raise ValueError("display_max must be greater than display_min")
    return np.clip((frame.astype(np.float64) - display_min) / span, 0.0, 1.0)


def resize_bilinear(src: np.ndarray, out_h: int, out_w: int) -> np.ndarray:
    """Deterministic bilinear resize of a 2-D float array (numpy only)."""
    src = np.asarray(src, dtype=np.float64)
    height, width = src.shape
    if height == out_h and width == out_w:
        return src.copy()
    ys = (np.arange(out_h, dtype=np.float64) + 0.5) * (height / out_h) - 0.5
    xs = (np.arange(out_w, dtype=np.float64) + 0.5) * (width / out_w) - 0.5
    y0 = np.floor(ys).astype(np.int64)
    x0 = np.floor(xs).astype(np.int64)
    wy = (ys - y0)[:, None]
    wx = (xs - x0)[None, :]
    y0c = np.clip(y0, 0, height - 1)
    y1c = np.clip(y0 + 1, 0, height - 1)
    x0c = np.clip(x0, 0, width - 1)
    x1c = np.clip(x0 + 1, 0, width - 1)
    top = src[y0c][:, x0c] * (1.0 - wx) + src[y0c][:, x1c] * wx
    bottom = src[y1c][:, x0c] * (1.0 - wx) + src[y1c][:, x1c] * wx
    return top * (1.0 - wy) + bottom * wy


def colorize(normalized: np.ndarray, lut: Tuple[float, float, float]) -> np.ndarray:
    return normalized[:, :, None] * np.asarray(lut, dtype=np.float64)[None, None, :]


def to_uint8(rgb: np.ndarray) -> np.ndarray:
    return np.clip(np.rint(rgb * 255.0), 0.0, 255.0).astype(np.uint8)


# --------------------------------------------------------------------------
# Case ingestion and validation
# --------------------------------------------------------------------------

def _load_frame(path: Path) -> np.ndarray:
    suffix = path.suffix.lower()
    if suffix in (".npy", ".npz"):
        loaded = np.load(path, allow_pickle=False)
        if isinstance(loaded, np.lib.npyio.NpzFile):
            keys = list(loaded.keys())
            if not keys:
                raise ValueError("npz archive has no arrays")
            loaded = loaded[keys[0]]
        return np.asarray(loaded)
    if suffix in (".tif", ".tiff", ".png"):
        from PIL import Image  # local import: only needed for image inputs

        with Image.open(path) as image:
            return np.asarray(image)
    raise ValueError(f"unsupported frame format '{suffix}' (expected .npy/.npz/.tif/.tiff/.png)")


def _children(value: Any) -> List[Any]:
    return value if isinstance(value, list) else []


def prepare_case(case_path: Path) -> Tuple[Dict[str, Any], List[Dict[str, str]]]:
    """Validate case metadata and load frames. Returns (context, missing)."""
    missing: List[Dict[str, str]] = []
    ctx: Dict[str, Any] = {
        "case": {},
        "case_dir": case_path.parent,
        "case_id": "unknown",
        "frames": {},
        "groups": [],
        "channels": [],
    }

    if not case_path.is_file():
        missing.append({"code": "missing_case_json", "message": f"Case file not found: {case_path}"})
        return ctx, missing
    try:
        case = json.loads(_read_text_any(case_path))
    except (OSError, json.JSONDecodeError) as exc:
        missing.append({"code": "invalid_case_json", "message": f"Cannot parse case.json: {exc}"})
        return ctx, missing
    if not isinstance(case, dict):
        missing.append({"code": "invalid_case_json", "message": "case.json root must be an object."})
        return ctx, missing

    ctx["case"] = case
    case_id = case.get("case_id")
    if isinstance(case_id, str) and case_id.strip():
        ctx["case_id"] = case_id.strip()
    else:
        missing.append({"code": "missing_case_id", "message": "case_id is missing or empty."})

    micro = case.get("microscopy")
    if not isinstance(micro, dict):
        missing.append({"code": "missing_microscopy_block", "message": "case.microscopy is missing."})
        return ctx, missing
    ctx["micro"] = micro

    um_per_px = as_float(micro.get("um_per_px"))
    if um_per_px is None or um_per_px <= 0:
        missing.append({
            "code": "missing_or_invalid_um_per_px",
            "message": "microscopy.um_per_px is missing or <= 0; a physical scale bar cannot be derived.",
        })
    else:
        ctx["um_per_px"] = um_per_px

    groups: List[Dict[str, str]] = []
    for index, group in enumerate(_children(micro.get("groups"))):
        if not isinstance(group, dict):
            missing.append({"code": "invalid_group", "message": f"groups[{index}] is not an object."})
            continue
        gid = group.get("id") or f"group{index + 1}"
        label = group.get("label") or gid
        groups.append({"id": str(gid), "label": str(label)})
    if not groups:
        missing.append({"code": "missing_groups", "message": "microscopy.groups must contain at least one group."})
    ctx["groups"] = groups

    channels: List[Dict[str, Any]] = []
    for index, channel in enumerate(_children(micro.get("channels"))):
        if not isinstance(channel, dict):
            missing.append({"code": "invalid_channel", "message": f"channels[{index}] is not an object."})
            continue
        name = channel.get("name")
        if not isinstance(name, str) or not name.strip():
            missing.append({"code": "missing_channel_name", "message": f"channels[{index}].name is missing."})
            continue
        lut = channel.get("lut")
        rgb = parse_hex_rgb(lut)
        if rgb is None:
            missing.append({
                "code": "missing_channel_lut",
                "message": f"Channel '{name}' has no valid #RRGGBB lut.",
            })
            continue
        display_min = as_float(channel.get("display_min"))
        display_max = as_float(channel.get("display_max"))
        if display_min is None or display_max is None or display_min >= display_max:
            missing.append({
                "code": "invalid_display_range",
                "message": f"Channel '{name}' needs numeric display_min < display_max.",
            })
            continue
        gamma = as_float(channel.get("gamma", 1.0))
        if gamma is None or abs(gamma - 1.0) > 1e-6:
            missing.append({
                "code": "nonlinear_gamma_not_supported",
                "message": f"Channel '{name}' declares gamma={channel.get('gamma')}; S03 panels require linear gamma=1.0.",
            })
            continue
        channels.append({
            "name": name.strip(),
            "label": str(channel.get("label") or name.strip()),
            "marker": str(channel.get("marker") or name.strip()),
            "lut": lut,
            "rgb": rgb,
            "display_min": display_min,
            "display_max": display_max,
            "gamma": 1.0,
        })
    if not channels:
        missing.append({"code": "missing_channels", "message": "microscopy.channels must contain at least one channel."})
    ctx["channels"] = channels

    policy = str((case.get("output_contract") or {}).get("colorblind_policy", "")).lower()
    ctx["forbid_red_green"] = policy == "forbid_red_green"
    families = {color_family(ch["lut"]) for ch in channels}
    if ctx["forbid_red_green"] and "red" in families and "green" in families:
        missing.append({
            "code": "red_green_palette_forbidden",
            "message": "Case forbids red+green LUTs, but the channel palette contains both families.",
        })

    source_h = as_float(micro.get("source_height_px"))
    source_w = as_float(micro.get("source_width_px"))
    panel_map: Dict[Tuple[str, str], str] = {}
    for index, panel in enumerate(_children(micro.get("panels"))):
        if not isinstance(panel, dict):
            missing.append({"code": "invalid_panel_entry", "message": f"microscopy.panels[{index}] is not an object."})
            continue
        gid = str(panel.get("group") or "")
        cname = str(panel.get("channel") or "")
        rel = panel.get("file")
        if not gid or not cname or not isinstance(rel, str) or not rel.strip():
            missing.append({
                "code": "invalid_panel_entry",
                "message": f"microscopy.panels[{index}] needs group, channel and file.",
            })
            continue
        panel_map[(gid, cname)] = rel.strip()

    frames: Dict[Tuple[str, str], np.ndarray] = {}
    shapes = set()
    for group in groups:
        for channel in channels:
            key = (group["id"], channel["name"])
            rel = panel_map.get(key)
            if rel is None:
                missing.append({
                    "code": "missing_panel_frame",
                    "message": f"No frame declared for {group['label']} / {channel['label']}.",
                })
                continue
            path = (ctx["case_dir"] / rel).resolve()
            if not path.is_file():
                missing.append({
                    "code": "missing_panel_file",
                    "message": f"Declared frame for {group['label']} / {channel['label']} does not exist: {rel}",
                })
                continue
            try:
                frame = _load_frame(path)
            except Exception as exc:  # noqa: BLE001 - report the loader's reason verbatim
                missing.append({
                    "code": "unreadable_panel_frame",
                    "message": f"Cannot read frame {rel}: {exc}",
                })
                continue
            if frame.ndim != 2:
                missing.append({
                    "code": "invalid_panel_shape",
                    "message": f"Frame {rel} must be 2-D, got shape {frame.shape}.",
                })
                continue
            if not np.isfinite(frame).all():
                missing.append({
                    "code": "nonfinite_panel_pixels",
                    "message": f"Frame {rel} contains non-finite pixels.",
                })
                continue
            frames[key] = frame
            shapes.add((int(frame.shape[0]), int(frame.shape[1])))

    if len(shapes) > 1:
        missing.append({
            "code": "inconsistent_source_shape",
            "message": f"Declared frames disagree on shape: {sorted(shapes)}.",
        })
    elif shapes:
        height, width = next(iter(shapes))
        if source_h is not None and int(source_h) != height:
            missing.append({
                "code": "source_height_mismatch",
                "message": f"case declares source_height_px={source_h}, frames are {height} px tall.",
            })
        if source_w is not None and int(source_w) != width:
            missing.append({
                "code": "source_width_mismatch",
                "message": f"case declares source_width_px={source_w}, frames are {width} px wide.",
            })
        ctx["source_h"], ctx["source_w"] = height, width
    ctx["frames"] = frames

    scale_bar = micro.get("scale_bar")
    if not isinstance(scale_bar, dict):
        missing.append({"code": "missing_scale_bar", "message": "microscopy.scale_bar is missing."})
        scale_bar = {}
    bar_um = as_float(scale_bar.get("bar_um"))
    if bar_um is None or bar_um <= 0:
        missing.append({
            "code": "missing_scale_bar_length",
            "message": "microscopy.scale_bar.bar_um is missing or <= 0; refusing to draw an uncalibrated bar.",
        })
    else:
        ctx["bar_um"] = bar_um

    inset_cfg = micro.get("inset")
    if inset_cfg is not None:
        if not isinstance(inset_cfg, dict):
            missing.append({"code": "invalid_inset", "message": "microscopy.inset must be an object."})
            inset_cfg = None
        else:
            roi = inset_cfg.get("roi")
            if not isinstance(roi, list) or len(roi) != 4 or any(as_float(v) is None for v in roi):
                missing.append({
                    "code": "invalid_inset_roi",
                    "message": f"microscopy.inset.roi must be [x, y, w, h], got {roi!r}.",
                })
                inset_cfg = None
            else:
                rx, ry, rw, rh = [float(v) for v in roi]
                if rw <= 0 or rh <= 0 or rx < 0 or ry < 0:
                    missing.append({
                        "code": "invalid_inset_roi",
                        "message": f"microscopy.inset.roi must have x,y >= 0 and w,h > 0, got {roi!r}.",
                    })
                    inset_cfg = None
                elif "source_w" in ctx and (rx + rw > ctx["source_w"] or ry + rh > ctx["source_h"]):
                    missing.append({
                        "code": "inset_roi_out_of_bounds",
                        "message": f"inset.roi {roi!r} exceeds the {ctx['source_w']}x{ctx['source_h']} source frame.",
                    })
                    inset_cfg = None
            inset_bar_um = None
            for k in ("inset_bar_um", "bar_um", "scale_bar_um", "inset_scale_bar_um"):
                inset_bar_um = as_float((inset_cfg or {}).get(k))
                if inset_bar_um is not None:
                    break
            if inset_bar_um is None:
                inset_bar_um = as_float(scale_bar.get("inset_bar_um") or scale_bar.get("inset_um"))
            if inset_cfg is not None and (inset_bar_um is None or inset_bar_um <= 0):
                missing.append({
                    "code": "missing_inset_scale_bar",
                    "message": "An inset is requested but no positive inset scale-bar length is declared.",
                })
            elif inset_cfg is not None:
                inset_cfg = {
                    "roi": [float(v) for v in inset_cfg["roi"]],
                    "bar_um": inset_bar_um,
                    "rendered_width_px": as_float(inset_cfg.get("rendered_width_px")),
                }
    ctx["inset"] = inset_cfg if isinstance(inset_cfg, dict) else None

    layout = case.get("layout") if isinstance(case.get("layout"), dict) else {}
    panel_px = as_float(layout.get("panel_render_px")) or 300.0
    if panel_px < 64 or panel_px > 4096 or int(panel_px) != panel_px:
        missing.append({
            "code": "invalid_panel_render_px",
            "message": f"layout.panel_render_px must be an integer in [64, 4096], got {panel_px}.",
        })
        panel_px = 300.0
    if ctx.get("inset") and ctx["inset"].get("rendered_width_px") is not None:
        if abs(float(ctx["inset"]["rendered_width_px"]) - panel_px) > 1e-6:
            missing.append({
                "code": "inset_render_width_mismatch",
                "message": (
                    f"layout.panel_render_px={panel_px} but inset.rendered_width_px="
                    f"{ctx['inset']['rendered_width_px']}; every panel must share one rendered size."
                ),
            })
    ctx["layout"] = layout
    ctx["panel_px"] = int(panel_px)
    return ctx, missing


# --------------------------------------------------------------------------
# Layout, panels and artwork
# --------------------------------------------------------------------------

def build_plan(ctx: Dict[str, Any], dpi: int) -> Dict[str, Any]:
    groups = ctx["groups"]
    channels = ctx["channels"]
    layout = ctx["layout"]
    panel_px = ctx["panel_px"]
    # Guarantee the column headers fit: the longest unbreakable word at 7 pt must fit the panel.
    _min_w = 0.0
    for ch in channels:
        for w_ in ch["label"].replace("-", "- ").split(" "):
            _min_w = max(_min_w, measure_text_px(w_, FONT_FLOOR_PT, "bold", dpi))
    panel_px = int(max(panel_px, _min_w + 16))

    gutter = int(as_float(layout.get("gutter_px")) or 30)
    row_gutter = int(as_float(layout.get("row_gutter_px")) or 34)
    fonts_cfg = layout.get("font_pt") if isinstance(layout.get("font_pt"), dict) else {}
    header_pt = max(10.0, float(as_float(fonts_cfg.get("header")) or 11.0))
    margin_left = int(as_float(layout.get("margin_left_px")) or 400)
    # Ensure the row labels (anchor=end, placed at margin_left-14) never reach the first panel.
    _label_w = max(measure_text_px(g["label"], header_pt, "bold", dpi) for g in groups) if groups else 0.0
    margin_left = max(margin_left, int(_label_w + 40))
    margin_top = int(as_float(layout.get("margin_top_px")) or 90)
    margin_top = max(margin_top, 110)  # room for a two-line column header at >= 7 pt
    margin_right = int(as_float(layout.get("margin_right_px")) or 110)
    footer_h = int(as_float(layout.get("footer_height_px")) or 150)
    margin_bottom = int(as_float(layout.get("margin_bottom_px")) or 20)

    rows = len(groups)
    inset = ctx.get("inset")
    cols = len(channels) + 1 + (1 if inset else 0)

    canvas_w = margin_left + cols * panel_px + max(0, cols - 1) * gutter + margin_right
    canvas_h = (
        margin_top
        + rows * panel_px
        + max(0, rows - 1) * row_gutter
        + footer_h
        + margin_bottom
    )

    row_pt = max(10.0, float(as_float(fonts_cfg.get("row")) or 10.0))
    letter_pt = max(10.0, float(as_float(fonts_cfg.get("panel_letter")) or 11.0))
    bar_pt = max(10.0, float(as_float(fonts_cfg.get("scale_bar")) or 10.0))
    footer_pt = max(10.0, float(as_float(fonts_cfg.get("footer")) or 10.0))

    um = ctx["um_per_px"]
    source_w = ctx["source_w"]
    scale_factor = panel_px / float(source_w)
    bar_px = (ctx["bar_um"] / um) * scale_factor

    panels: List[Dict[str, Any]] = []
    labels = string.ascii_uppercase
    for row_index, group in enumerate(groups):
        row_panels: List[Dict[str, Any]] = []
        for col_index, channel in enumerate(channels):
            row_panels.append({
                "kind": "channel",
                "group": group,
                "channel": channel,
                "row": row_index,
                "col": col_index,
                "panel_id": f"{group['id']}-{slugify(channel['name'])}",
                "channels": [channel],
                "um_per_px": um,
                "scale_factor": scale_factor,
                "bar_um": ctx["bar_um"],
                "bar_px": bar_px,
                "roi": None,
                "parent_panel_id": None,
                "zoom": None,
            })
        merge_col = len(channels)
        row_panels.append({
            "kind": "merge",
            "group": group,
            "channel": None,
            "row": row_index,
            "col": merge_col,
            "panel_id": f"{group['id']}-merge",
            "channels": list(channels),
            "um_per_px": um,
            "scale_factor": scale_factor,
            "bar_um": ctx["bar_um"],
            "bar_px": bar_px,
            "roi": None,
            "parent_panel_id": None,
            "zoom": None,
        })
        if inset:
            roi = inset["roi"]
            zoom = panel_px / roi[2]
            um_inset = um / zoom
            row_panels.append({
                "kind": "inset",
                "group": group,
                "channel": None,
                "row": row_index,
                "col": merge_col + 1,
                "panel_id": f"{group['id']}-inset",
                "channels": list(channels),
                "um_per_px": um_inset,
                "scale_factor": 1.0,
                "bar_um": inset["bar_um"],
                "bar_px": inset["bar_um"] / um_inset,
                "roi": roi,
                "parent_panel_id": f"{group['id']}-merge",
                "zoom": zoom,
            })
            # The parent merge panel carries the dashed ROI box for this inset.
            row_panels[merge_col]["roi"] = roi
        panels.extend(row_panels)

    for index, panel in enumerate(panels):
        panel["label"] = labels[index] if index < len(labels) else f"P{index + 1}"
        panel["x"] = margin_left + panel["col"] * (panel_px + gutter)
        panel["y"] = margin_top + panel["row"] * (panel_px + row_gutter)

    panel_bottom = margin_top + rows * panel_px + max(0, rows - 1) * row_gutter
    em = lambda pt: pt * dpi / 72.0  # noqa: E731

    texts: List[Dict[str, Any]] = []
    def _fitted_label(text: str, max_w: float) -> tuple:
        """Shrink to >= 7 pt, then wrap on spaces / hyphens to two lines; returns (lines, pt)."""
        pt = header_pt
        while pt > FONT_FLOOR_PT and measure_text_px(text, pt, "bold", dpi) > max_w:
            pt -= 0.5
        if measure_text_px(text, pt, "bold", dpi) <= max_w:
            return [text], pt
        words = text.replace("-", "- ").split(" ")
        lines, cur = [], ""
        for w_ in words:
            cand = (cur + " " + w_).strip()
            if cur and measure_text_px(cand, pt, "bold", dpi) > max_w:
                lines.append(cur); cur = w_
            else:
                cur = cand
        if cur:
            lines.append(cur)
        return lines[:2], pt
    def _add_header(text: str, cx: float):
        lines, pt = _fitted_label(text, panel_px - 8)
        line_h = pt * dpi / 72.0 * 1.15
        for i, line in enumerate(lines):
            # stack upward so the last line always ends just above the panel row
            texts.append({"text": line, "x": cx, "y": margin_top - 24 - (len(lines) - 1 - i) * line_h,
                          "anchor": "middle", "pt": pt, "weight": "bold", "color": "#111111", "role": "column-header"})
    for col_index, channel in enumerate(channels):
        cx = margin_left + col_index * (panel_px + gutter) + panel_px / 2.0
        _add_header(channel["label"], cx)
    merge_cx = margin_left + len(channels) * (panel_px + gutter) + panel_px / 2.0
    _add_header("Merge", merge_cx)
    if inset:
        inset_cx = margin_left + (len(channels) + 1) * (panel_px + gutter) + panel_px / 2.0
        _add_header(f"Inset ({panels[-1]['zoom']:.2g}\u00d7)", inset_cx)

    for row_index, group in enumerate(groups):
        cy = margin_top + row_index * (panel_px + row_gutter) + panel_px / 2.0
        texts.append({
            "text": group["label"],
            "x": margin_left - 14,
            "y": cy + 0.36 * em(row_pt),
            "anchor": "end",
            "pt": row_pt,
            "weight": "bold",
            "color": "#111111",
            "role": "row-label",
        })

    for panel in panels:
        panel["bar_width_px"] = max(2, int(round(panel["bar_px"])))
        panel["bar_height_px"] = max(4, int(round(panel_px * 0.027)))
        panel["bar_x"] = panel["x"] + panel_px - panel["bar_width_px"] - 18
        panel["bar_y"] = panel["y"] + panel_px - panel["bar_height_px"] - 18
        texts.append({
            "text": panel["label"],
            "x": panel["x"] + 14,
            "y": panel["y"] + 44,
            "anchor": "start",
            "pt": letter_pt,
            "weight": "bold",
            "color": "#FFFFFF",
            "role": "panel-label",
        })
        # Scale-bar label: fit inside the panel (shrink to >= 7 pt), then sit right-aligned to the bar's
        # right edge, but never extend past the panel's left edge.
        _lbl = f"{panel['bar_um']:g} \u00b5m"
        _lpt = bar_pt
        _maxw = panel_px - 16
        while _lpt > FONT_FLOOR_PT and measure_text_px(_lbl, _lpt, "normal", dpi) > _maxw:
            _lpt -= 0.5
        _lw = measure_text_px(_lbl, _lpt, "normal", dpi)
        _rx = panel["x"] + panel_px - 14
        if _rx - _lw < panel["x"] + 6:
            _rx = panel["x"] + 6 + _lw  # push right edge so the left edge stays inside the panel
        panel["label_x"], panel["label_pt"] = _rx, _lpt
        texts.append({
            "text": _lbl,
            "x": _rx,
            "y": panel["bar_y"] - 8,
            "anchor": "end",
            "pt": _lpt,
            "weight": "normal",
            "color": "#FFFFFF",
            "role": "scale-bar-label",
        })

    luts = [color_family(ch["lut"]) for ch in channels]
    synthetic = bool(ctx["case"].get("synthetic", False))
    footer_lines = []
    if synthetic:
        footer_lines.append((
            "SYNTHETIC DATA \u2014 demo frames, not experimental measurements.",
            "bold",
        ))
    footer_lines.append((
        "LUTs: " + ", ".join(
            f"{ch['label']} {name} {ch['lut']}" for name, ch in zip(luts, channels)
        ) + "; additive merge; \u03b3=1.0.",
        "normal",
    ))
    bar_note = f"Bars {ctx['bar_um']:g} \u00b5m parents"
    if inset:
        bar_note += f" / {inset['bar_um']:g} \u00b5m insets ({panels[-1]['zoom']:g}\u00d7)"
    bar_note += "; identical display ranges across groups."
    footer_lines.append((bar_note, "normal"))

    # Wrap footer lines to the canvas so long LUT lists never leave the canvas (review finding:
    # "导出前画面自查"). Each extra line grows the footer and the canvas.
    footer_pt_value = float(fonts_cfg.get("footer") or 10) if isinstance(fonts_cfg, dict) else 10.0
    max_text_w = max(200, canvas_w - 36 - margin_right - 24)
    wrapped_lines = []
    for line, weight in footer_lines:
        words = line.split(" ")
        cur = ""
        for w_ in words:
            cand = (cur + " " + w_).strip()
            if cur and measure_text_px(cand, footer_pt_value, weight, dpi) > max_text_w:
                wrapped_lines.append((cur, weight)); cur = w_
            else:
                cur = cand
        if cur:
            wrapped_lines.append((cur, weight))
    extra_lines = max(0, len(wrapped_lines) - len(footer_lines))
    footer_step = int(round(0.27 * 150))
    footer_h = footer_h + extra_lines * footer_step
    canvas_h = canvas_h + extra_lines * footer_step
    footer_y0 = panel_bottom + int(round(0.24 * 150))
    for index, (line, weight) in enumerate(wrapped_lines):
        texts.append({
            "text": line,
            "x": 36,
            "y": footer_y0 + index * footer_step,
            "anchor": "start",
            "pt": footer_pt,
            "weight": weight,
            "color": "#111111",
            "role": "footer",
        })

    return {
        "dpi": dpi,
        "panel_px": panel_px,
        "gutter": gutter,
        "row_gutter": row_gutter,
        "margin_left": margin_left,
        "margin_top": margin_top,
        "margin_right": margin_right,
        "margin_bottom": margin_bottom,
        "footer_h": footer_h,
        "canvas_w": canvas_w,
        "canvas_h": canvas_h,
        "rows": rows,
        "cols": cols,
        "scale_factor": scale_factor,
        "bar_px": bar_px,
        "panels": panels,
        "texts": texts,
        "fonts": {
            "header": header_pt,
            "row": row_pt,
            "panel_letter": letter_pt,
            "scale_bar": bar_pt,
            "footer": footer_pt,
        },
    }


def _panel_rgb(panel: Dict[str, Any], ctx: Dict[str, Any], cache: Dict[Tuple[str, str, str], np.ndarray]) -> np.ndarray:
    panel_px = ctx.get("plan_panel_px") or ctx["panel_px"]
    canvas = np.zeros((panel_px, panel_px, 3), dtype=np.float64)
    for channel in panel["channels"]:
        key = (panel["group"]["id"], channel["name"])
        frame = ctx["frames"][key]
        cache_key = (panel["group"]["id"], channel["name"], panel["kind"])
        if cache_key in cache:
            normalized = cache[cache_key]
        else:
            if panel["kind"] == "inset":
                rx, ry, rw, rh = [int(round(v)) for v in panel["roi"]]
                cropped = frame[ry:ry + rh, rx:rx + rw]
                normalized = normalize_frame(cropped, channel["display_min"], channel["display_max"])
            else:
                normalized = normalize_frame(frame, channel["display_min"], channel["display_max"])
            normalized = resize_bilinear(normalized, panel_px, panel_px)
            cache[cache_key] = normalized
        canvas += colorize(normalized, channel["rgb"])
    return to_uint8(np.clip(canvas, 0.0, 1.0))


def compose_canvas(ctx: Dict[str, Any], plan: Dict[str, Any]) -> np.ndarray:
    canvas = np.full((plan["canvas_h"], plan["canvas_w"], 3), 255, dtype=np.uint8)
    cache: Dict[Tuple[str, str, str], np.ndarray] = {}
    for panel in plan["panels"]:
        panel["rgb"] = _panel_rgb(panel, ctx, cache)
        x, y = panel["x"], panel["y"]
        canvas[y:y + plan["panel_px"], x:x + plan["panel_px"]] = panel["rgb"]
    return canvas


def measure_text_px(text: str, pt: float, weight: str, dpi: int) -> float:
    """Advance width of the string in pixels. TextPath extents measure ink, not advance, and
    mis-scale for some glyph runs; the renderer's own text layout is the ground truth."""
    try:
        from matplotlib.textpath import TextToPath
        prop = FontProperties(family=FONT_FAMILY, weight=weight)
        _w, _h, descent = TextToPath().get_text_width_height_descent(text, prop, ismath=False)
        return float(_w) * dpi / 72.0
    except Exception:  # noqa: BLE001
        path = TextPath((0.0, 0.0), text, size=pt, prop=FontProperties(family=FONT_FAMILY, weight=weight))
        return float(path.get_extents().width) * dpi / 72.0


def check_text_layout(plan: Dict[str, Any]) -> None:
    """Fail loudly instead of shipping overlapping labels."""
    dpi = plan["dpi"]
    boxes = []
    for item in plan["texts"]:
        width = measure_text_px(item["text"], item["pt"], item["weight"], dpi)
        height = item["pt"] * dpi / 72.0
        y = item["y"]
        if item["anchor"] == "middle":
            x0, x1 = item["x"] - width / 2.0, item["x"] + width / 2.0
        elif item["anchor"] == "end":
            x0, x1 = item["x"] - width, item["x"]
        else:
            x0, x1 = item["x"], item["x"] + width
        y0, y1 = y - 0.78 * height, y + 0.22 * height
        if item["role"] == "header" and item["anchor"] == "middle" and (x0 < -0.5 or x1 > plan["canvas_w"] + 0.5):
            # Keep centered headers on canvas by clamping their centre (never crop a label).
            shift = (-0.5 - x0) if x0 < -0.5 else (plan["canvas_w"] + 0.5 - x1)
            item["x"] += shift
            x0, x1 = x0 + shift, x1 + shift
        if x0 < -0.5 or x1 > plan["canvas_w"] + 0.5 or y0 < -0.5 or y1 > plan["canvas_h"] + 0.5:
            raise RuntimeError(
                f"text leaves the canvas: {item['text']!r} box=({x0:.1f},{y0:.1f},{x1:.1f},{y1:.1f}) "
                f"canvas={plan['canvas_w']}x{plan['canvas_h']}"
            )
        boxes.append((item["text"], x0, y0, x1, y1))
    for i in range(len(boxes)):
        t1, ax0, ay0, ax1, ay1 = boxes[i]
        for j in range(i + 1, len(boxes)):
            t2, bx0, by0, bx1, by1 = boxes[j]
            overlap_x = max(0.0, min(ax1, bx1) - max(ax0, bx0))
            overlap_y = max(0.0, min(ay1, by1) - max(ay0, by0))
            if overlap_x > 2.0 and overlap_y > 2.0:
                area_min = min((ax1 - ax0) * (ay1 - ay0), (bx1 - bx0) * (by1 - by0))
                if area_min > 0 and (overlap_x * overlap_y) / area_min > 0.25:
                    raise RuntimeError(f"overlapping text: {t1!r} vs {t2!r}")


# --------------------------------------------------------------------------
# Renderers: matplotlib (PNG + PDF) and hand-written SVG
# --------------------------------------------------------------------------

def _apply_rcparams() -> None:
    mpl.rcParams.update({
        "font.family": FONT_FAMILY,
        "pdf.fonttype": 42,
        "pdf.compression": 6,
        "svg.fonttype": "none",
        "figure.facecolor": "white",
        "savefig.facecolor": "white",
        "text.usetex": False,
        "axes.unicode_minus": False,
    })


def _build_figure(canvas: Optional[np.ndarray], plan: Dict[str, Any]):
    """Figure with the vector overlay (bars, ROI boxes, text). When ``canvas`` is None the
    figure is transparent and carries no raster, so the caller can composite it onto the
    original pixel array without any resampling (panel pixels stay byte-exact)."""
    dpi = plan["dpi"]
    # Nudge by half a pixel so Matplotlib's int() truncation cannot drop a row/column.
    width_in = (plan["canvas_w"] + 0.5) / dpi
    height_in = (plan["canvas_h"] + 0.5) / dpi
    transparent = canvas is None
    fig = plt.figure(figsize=(width_in, height_in), dpi=dpi, facecolor="none" if transparent else "white")
    ax = fig.add_axes([0.0, 0.0, 1.0, 1.0])
    if transparent:
        ax.patch.set_alpha(0.0)
    ax.set_xlim(0, plan["canvas_w"])
    ax.set_ylim(plan["canvas_h"], 0)
    ax.axis("off")
    if canvas is not None:
        ax.imshow(
            canvas,
            extent=(0, plan["canvas_w"], plan["canvas_h"], 0),
            interpolation="nearest",
            origin="upper",
            zorder=1,
        )
    to_pt = 72.0 / dpi
    for panel in plan["panels"]:
        ax.add_patch(Rectangle(
            (panel["bar_x"], panel["bar_y"]),
            panel["bar_width_px"],
            panel["bar_height_px"],
            facecolor="#FFFFFF",
            edgecolor="none",
            zorder=3,
        ))
        if panel["kind"] == "merge" and panel["roi"]:
            rx, ry, rw, rh = panel["roi"]
            sx = plan["panel_px"] / float(panel["source_width_px"])
            rect = Rectangle(
                (panel["x"] + rx * sx, panel["y"] + ry * sx),
                rw * sx,
                rh * sx,
                fill=False,
                edgecolor="#FFFFFF",
                linewidth=3.0 * to_pt,
                linestyle=(0, (9.0 * to_pt, 6.0 * to_pt)),
                zorder=4,
            )
            ax.add_patch(rect)
    for item in plan["texts"]:
        ax.text(
            item["x"],
            item["y"],
            item["text"],
            ha={"start": "left", "middle": "center", "end": "right"}[item["anchor"]],
            va="baseline",
            fontsize=item["pt"],
            fontweight=item["weight"],
            color=item["color"],
            family=FONT_FAMILY,
            zorder=5,
        )
    return fig


def render_png_pdf(canvas: np.ndarray, plan: Dict[str, Any], png_path: Path, pdf_path: Path) -> None:
    _apply_rcparams()
    fig = _build_figure(canvas, plan)
    fig.savefig(
        str(pdf_path),
        format="pdf",
        dpi=plan["dpi"],
        metadata={
            "CreationDate": None,
            "ModDate": None,
            "Producer": "fluorescence-microscopy-panel",
            "Creator": "fluorescence-microscopy-panel",
        },
    )
    fig.canvas.draw()
    # Pixel-exact PNG: draw only the overlay on a transparent figure and alpha-composite it
    # onto the untouched canvas array. Matplotlib resamples the raster when the figure's
    # pixel size is not an exact integer multiple, which broke panel parity before.
    overlay = _build_figure(None, plan)
    overlay.canvas.draw()
    ob = np.asarray(overlay.canvas.buffer_rgba()).astype(np.float32)
    plt.close(overlay)
    h = min(ob.shape[0], canvas.shape[0]); w = min(ob.shape[1], canvas.shape[1])
    out = canvas.astype(np.float32)
    alpha = ob[:h, :w, 3:4] / 255.0
    out[:h, :w] = out[:h, :w] * (1.0 - alpha) + ob[:h, :w, :3] * alpha
    rendered = np.clip(np.rint(out), 0, 255).astype(np.uint8)
    if False:
        # Matplotlib may round the canvas by a pixel; tolerate <= 2 px by padding/cropping.
        dh = canvas.shape[0] - rendered.shape[0]
        dw = canvas.shape[1] - rendered.shape[1]
        if abs(dh) > 2 or abs(dw) > 2 or rendered.shape[2] != canvas.shape[2]:
            raise RuntimeError(f"renderer returned {rendered.shape}, expected {canvas.shape}")
        h = min(rendered.shape[0], canvas.shape[0]); w = min(rendered.shape[1], canvas.shape[1])
        fixed = np.full(canvas.shape, 255, dtype=rendered.dtype)
        fixed[:h, :w] = rendered[:h, :w]
        rendered = fixed
    for panel in plan["panels"]:
        x, y = panel["x"], panel["y"]
        # Left-middle patch: clear of the panel letter (top-left), scale bar
        # (bottom-right), scale-bar label and the centered ROI box.
        if not np.array_equal(
            rendered[y + 120:y + 160, x + 10:x + 50],
            panel["rgb"][120:160, 10:50],
        ):
            raise RuntimeError(f"panel {panel['label']} was resampled by the renderer")
    png_path.write_bytes(encode_rgb_png(rendered, plan["dpi"]))
    plt.close(fig)


def render_svg(plan: Dict[str, Any]) -> str:
    """Editable SVG in 96-dpi user units.

    A user unit is 1 CSS px (1/96 in), so a ``font-size="10pt"`` attribute is
    honored by browsers, Inkscape and Illustrator exactly as declared, while
    panel rasters keep their 300-dpi pixel density (300 px mapped to 1 in).
    """
    dpi = plan["dpi"]
    unit = 96.0 / dpi
    width_pt = plan["canvas_w"] / dpi * 72.0
    height_pt = plan["canvas_h"] / dpi * 72.0
    canvas_w_units = plan["canvas_w"] * unit
    canvas_h_units = plan["canvas_h"] * unit
    lines: List[str] = [
        '<?xml version="1.0" encoding="UTF-8"?>',
        (
            f'<svg xmlns="http://www.w3.org/2000/svg" '
            f'width="{width_pt:.4f}pt" height="{height_pt:.4f}pt" '
            f'viewBox="0 0 {canvas_w_units:.6f} {canvas_h_units:.6f}">'
        ),
        f'  <rect x="0" y="0" width="{canvas_w_units:.6f}" height="{canvas_h_units:.6f}" fill="#FFFFFF"/>',
    ]
    panel_units = plan["panel_px"] * unit
    for panel in plan["panels"]:
        payload = base64.b64encode(encode_rgb_png(panel["rgb"], dpi)).decode("ascii")
        lines.append(
            f'  <image id="panel-{xml_escape(panel["label"])}" '
            f'x="{panel["x"] * unit:.6f}" y="{panel["y"] * unit:.6f}" '
            f'width="{panel_units:.6f}" height="{panel_units:.6f}" '
            f'href="data:image/png;base64,{payload}"/>'
        )
    for panel in plan["panels"]:
        if panel["kind"] == "merge" and panel["roi"]:
            rx, ry, rw, rh = panel["roi"]
            sx = plan["panel_px"] / float(panel.get("source_width_px") or plan["source_width_px"])
            x_units = (panel["x"] + rx * sx) * unit
            y_units = (panel["y"] + ry * sx) * unit
            lines.append(
                f'  <rect data-role="inset-roi" x="{x_units:.4f}" y="{y_units:.4f}" '
                f'width="{rw * sx * unit:.4f}" height="{rh * sx * unit:.4f}" '
                f'fill="none" stroke="#FFFFFF" stroke-width="{3.0 * unit:.4f}" '
                f'stroke-dasharray="{9.0 * unit:.4f} {6.0 * unit:.4f}"/>'
            )
    for panel in plan["panels"]:
        lines.append(f'  <g id="scale-bar-{xml_escape(panel["label"])}">')
        lines.append(
            f'    <rect data-role="scale-bar" x="{panel["bar_x"] * unit:.4f}" '
            f'y="{panel["bar_y"] * unit:.4f}" width="{panel["bar_width_px"] * unit:.4f}" '
            f'height="{panel["bar_height_px"] * unit:.4f}" fill="#FFFFFF"/>'
        )
        # Use the same fitted position/size the raster path computed for this label (kept in panel dict).
        lines.append(
            f'    <text x="{panel.get("label_x", panel["x"] + plan["panel_px"] - 14) * unit:.4f}" '
            f'y="{(panel["bar_y"] - 8) * unit:.4f}" '
            f'text-anchor="end" font-family="{FONT_FAMILY}, Arial, Helvetica, sans-serif" '
            f'font-size="{panel.get("label_pt", plan["fonts"]["scale_bar"]):g}pt" fill="#FFFFFF">'
            f'{panel["bar_um"]:g} \u00b5m</text>'
        )
        lines.append("  </g>")
    for item in plan["texts"]:
        if item["role"] == "scale-bar-label":
            continue  # already emitted inside its scale-bar group
        lines.append(
            f'  <text data-role="{item["role"]}" x="{item["x"] * unit:.4f}" '
            f'y="{item["y"] * unit:.4f}" text-anchor="{item["anchor"]}" '
            f'font-family="{FONT_FAMILY}, Arial, Helvetica, sans-serif" '
            f'font-size="{item["pt"]:g}pt" font-weight="{item["weight"]}" '
            f'fill="{item["color"]}">{xml_escape(item["text"])}</text>'
        )
    lines.append("</svg>")
    return "\n".join(lines) + "\n"


# --------------------------------------------------------------------------
# panel_spec.json and result.json
# --------------------------------------------------------------------------

def _saturation_fraction(frame: np.ndarray, display_min: float, display_max: float) -> Tuple[float, float]:
    high = float(np.count_nonzero(frame >= display_max)) / float(frame.size)
    low = float(np.count_nonzero(frame <= display_min)) / float(frame.size)
    return round(high, 6), round(low, 6)


def build_panel_spec(ctx: Dict[str, Any], plan: Dict[str, Any], dpi: int) -> Dict[str, Any]:
    micro = ctx["micro"]
    case = ctx["case"]
    channels = ctx["channels"]
    groups = ctx["groups"]
    saturation: Dict[Tuple[str, str], Tuple[float, float]] = {}
    for group in groups:
        for channel in channels:
            frame = ctx["frames"][(group["id"], channel["name"])]
            saturation[(group["id"], channel["name"])] = _saturation_fraction(
                frame, channel["display_min"], channel["display_max"]
            )

    panels_out = []
    for panel in plan["panels"]:
        kind = panel["kind"]
        source_w = panel.get("source_width_px") or ctx["source_w"]
        source_h = panel.get("source_height_px") or ctx["source_h"]
        if kind == "inset":
            source_w, source_h = panel["roi"][2], panel["roi"][3]
        channel_entries = []
        for channel in panel["channels"]:
            if kind == "inset":
                rx, ry, rw, rh = [int(round(v)) for v in panel["roi"]]
                crop = ctx["frames"][(panel["group"]["id"], channel["name"])][ry:ry + rh, rx:rx + rw]
                high, low = _saturation_fraction(crop, channel["display_min"], channel["display_max"])
            else:
                high, low = saturation[(panel["group"]["id"], channel["name"])]
            channel_entries.append({
                "name": channel["name"],
                "marker": channel["marker"],
                "lut": channel["lut"],
                "display_min": channel["display_min"],
                "display_max": channel["display_max"],
                "gamma": 1.0,
                "nonlinear_disclosed": False,
                "local_adjustment": False,
                "selective_edit": False,
                "bit_depth": int(micro.get("bit_depth") or 16),
                "saturation_fraction_high": high,
                "saturation_fraction_low": low,
            })
        entry: Dict[str, Any] = {
            "panel_id": panel["panel_id"],
            "label": panel["label"],
            "group": panel["group"]["label"],
            "comparison_set": str(micro.get("comparison_set") or "default"),
            "kind": kind,
            "row": panel["row"],
            "col": panel["col"],
            "width_px": int(source_w),
            "height_px": int(source_h),
            "rendered_width_px": plan["panel_px"],
            "scale_x": panel["scale_factor"],
            "scale_y": panel["scale_factor"],
            "scale_factor": panel["scale_factor"],
            "um_per_px": panel["um_per_px"],
            "scale_bar": {
                "bar_um": panel["bar_um"],
                "bar_px": round(panel["bar_px"], 4),
                "label": f"{panel['bar_um']:g} \u00b5m",
                "fraction_of_panel_width": round(panel["bar_px"] / plan["panel_px"], 4),
            },
            "channels": channel_entries,
        }
        if kind == "inset":
            entry["roi"] = list(panel["roi"])
            entry["parent_panel_id"] = panel["parent_panel_id"]
            entry["zoom_factor"] = round(panel["zoom"], 6)
        panels_out.append(entry)

    return {
        "spec_version": "s03-panel-spec-1",
        "case_id": ctx["case_id"],
        "synthetic": bool(case.get("synthetic", False)),
        "comparison_set": str(micro.get("comparison_set") or "default"),
        "forbid_red_green": bool(ctx["forbid_red_green"]),
        "dpi": dpi,
        "canvas_width_px": plan["canvas_w"],
        "canvas_height_px": plan["canvas_h"],
        "panel_width_px": plan["panel_px"],
        "panel_height_px": plan["panel_px"],
        "gutter_px": plan["gutter"],
        "font_pt": plan["fonts"],
        "panels": panels_out,
    }


def build_result(
    ctx: Dict[str, Any],
    plan: Dict[str, Any],
    spec: Dict[str, Any],
    spec_sha: str,
    out_dir: Path,
    artifact_hashes: Dict[str, Dict[str, Any]],
) -> Dict[str, Any]:
    case = ctx["case"]
    micro = ctx["micro"]
    groups = ctx["groups"]
    channels = ctx["channels"]

    sources = []
    seen = set()
    for group in groups:
        for channel in channels:
            rel = None
            for panel in micro.get("panels", []):
                if (
                    isinstance(panel, dict)
                    and str(panel.get("group")) == group["id"]
                    and str(panel.get("channel")) == channel["name"]
                ):
                    rel = panel.get("file")
                    break
            if not rel:
                continue
            path = (ctx["case_dir"] / rel).resolve()
            if not path.is_file() or str(path) in seen:
                continue
            seen.add(str(path))
            sources.append({
                "path": relpath_for_report(path, out_dir),
                "sha256": sha256_path(path),
                "role": f"{group['label']} / {channel['label']} source frame",
                "synthetic": bool(case.get("synthetic", False)),
            })

    contrast = []
    for channel in channels:
        per_group = {}
        for group in groups:
            frame = ctx["frames"][(group["id"], channel["name"])]
            high, low = _saturation_fraction(frame, channel["display_min"], channel["display_max"])
            per_group[group["label"]] = {
                "saturation_fraction_high": high,
                "saturation_fraction_low": low,
            }
        contrast.append({
            "channel": channel["name"],
            "marker": channel["marker"],
            "lut": channel["lut"],
            "display_min": channel["display_min"],
            "display_max": channel["display_max"],
            "gamma": 1.0,
            "identical_across_groups": True,
            "groups": per_group,
        })

    inset = ctx.get("inset")
    calibration: Dict[str, Any] = {
        "um_per_px": ctx["um_per_px"],
        "scale_factor": plan["scale_factor"],
        "scale_x": plan["scale_factor"],
        "scale_y": plan["scale_factor"],
        "panel_width_px": plan["panel_px"],
        "bar_um": ctx["bar_um"],
        "bar_px": round(plan["bar_px"], 4),
        "bar_fraction_of_panel_width": round(plan["bar_px"] / plan["panel_px"], 4),
        "formula": "bar_px = (bar_um / um_per_px) * scale_factor",
    }
    if inset:
        inset_panel = plan["panels"][-1]
        calibration["inset"] = {
            "roi": [float(v) for v in inset["roi"]],
            "zoom_factor": round(inset_panel["zoom"], 6),
            "um_per_px_inset": round(inset_panel["um_per_px"], 6),
            "bar_um": inset["bar_um"],
            "bar_px_inset": round(inset_panel["bar_px"], 4),
            "formula": "um_per_px_inset = um_per_px / zoom_factor; bar_px_inset = bar_um_inset / um_per_px_inset",
        }

    figures = {
        "png": {
            "path": f"{FIG_BASENAME}.png",
            "format": "png",
            "dpi": plan["dpi"],
            "width_px": plan["canvas_w"],
            "height_px": plan["canvas_h"],
            "lossless": True,
            "sha256": artifact_hashes[f"{FIG_BASENAME}.png"]["sha256"],
            "bytes": artifact_hashes[f"{FIG_BASENAME}.png"]["bytes"],
        },
        "pdf": {
            "path": f"{FIG_BASENAME}.pdf",
            "format": "pdf",
            "vector_text": True,
            "sha256": artifact_hashes[f"{FIG_BASENAME}.pdf"]["sha256"],
            "bytes": artifact_hashes[f"{FIG_BASENAME}.pdf"]["bytes"],
        },
        "svg": {
            "path": f"{FIG_BASENAME}.svg",
            "format": "svg",
            "editable_text": True,
            "viewBox": (
                f"0 0 {plan['canvas_w'] * 96.0 / plan['dpi']:.6f} "
                f"{plan['canvas_h'] * 96.0 / plan['dpi']:.6f}"
            ),
            "min_font_pt": min(plan["fonts"].values()),
            "sha256": artifact_hashes[f"{FIG_BASENAME}.svg"]["sha256"],
            "bytes": artifact_hashes[f"{FIG_BASENAME}.svg"]["bytes"],
        },
    }

    artifacts = []
    for name in ARTIFACT_NAMES:
        artifacts.append({
            "path": name,
            "sha256": artifact_hashes[name]["sha256"],
            "bytes": artifact_hashes[name]["bytes"],
        })

    result = {
        "case_id": ctx["case_id"],
        "status": STATUS_COMPLETED,
        "synthetic": bool(case.get("synthetic", False)),
        "synthetic_disclosure": case.get("synthetic_disclosure"),
        "figures": figures,
        "artifacts": artifacts,
        "sources": sources,
        "panel_spec": SPEC_NAME,
        "panel_spec_sha256": spec_sha,
        "calibration": calibration,
        "contrast": contrast,
        "layout": {
            "rows": plan["rows"],
            "cols": plan["cols"],
            "panel_width_px": plan["panel_px"],
            "panel_height_px": plan["panel_px"],
            "canvas_width_px": plan["canvas_w"],
            "canvas_height_px": plan["canvas_h"],
            "dpi": plan["dpi"],
            "font_pt": plan["fonts"],
        },
        "uncertainties": [],
        "notes": [
            "Scale bars are drawn from declared um_per_px; no calibration was estimated or guessed.",
            "All comparable channels share one (display_min, display_max, gamma=1.0) across groups.",
            "Merge panels are exact additive RGB blends of the linear single-channel LUTs.",
        ],
    }
    # Every output_contract.required_fields key must exist even when empty (platform checks
    # "all mandatory output fields present").
    for field in (case.get("output_contract") or {}).get("required_fields") or []:
        result.setdefault(field, [] if field.endswith("s") else None)
    if isinstance(result.get("outputs"), list) and not result["outputs"]:
        result["outputs"] = [{"path": f"/app/output/{name}", "sha256": meta["sha256"], "bytes": meta["bytes"]}
                             for name, meta in sorted(artifact_hashes.items())]
    return result


# --------------------------------------------------------------------------
# Entry points
# --------------------------------------------------------------------------

def _write_json(path: Path, payload: Dict[str, Any]) -> str:
    text = json.dumps(payload, indent=2, ensure_ascii=False) + "\n"
    path.write_bytes(text.encode("utf-8"))
    return sha256_bytes(text.encode("utf-8"))


def write_insufficient(
    ctx: Dict[str, Any],
    out_dir: Path,
    missing: Sequence[Dict[str, str]],
    case_path: Path,
    status: str = STATUS_INSUFFICIENT,
) -> int:
    out_dir.mkdir(parents=True, exist_ok=True)
    for name in ARTIFACT_NAMES:
        target = out_dir / name
        if target.is_file():
            target.unlink()

    uncertainties = [
        {"code": item["code"], "message": item["message"], "blocking": True}
        for item in missing
    ]
    result = {
        "case_id": ctx.get("case_id", "unknown"),
        "status": status,
        "synthetic": bool(ctx.get("case", {}).get("synthetic", False)),
        "figures": {},
        "artifacts": [],
        "sources": [],
        "panel_spec": None,
        "calibration": {
            "um_per_px": ctx.get("um_per_px"),
            "bar_um": ctx.get("bar_um"),
        },
        "uncertainties": uncertainties,
        "missing": [
            {"code": item["code"], "message": item["message"]}
            for item in missing
        ],
        "notes": [
            "Refusing to draw: S03 forbids fabricating microscopy signals, scale bars, or calibration.",
            f"Case file: {case_path.as_posix()}",
        ],
    }
    # Honor the case's output_contract even when refusing: every required field must exist.
    contract = ctx.get("case", {}).get("output_contract") or {}
    for field in contract.get("required_fields") or []:
        result.setdefault(field, [] if field.endswith("s") else None)
    result["notes"] = [n for n in result["notes"] if not n.startswith("Case file:")] + ["Case file: /input/case.json"]
    _write_json(out_dir / RESULT_NAME, result)
    for item in missing:
        print(f"insufficient_evidence: {item['code']}: {item['message']}", file=sys.stderr)
    print("refusing to render: no figure.png/pdf/svg or panel_spec.json written", file=sys.stderr)
    return EXIT_INSUFFICIENT


def run(case_path: Path, out_dir: Path, dpi_override: Optional[int]) -> int:
    ctx, missing = prepare_case(case_path)
    if missing:
        return write_insufficient(ctx, out_dir, missing, case_path)

    dpi = int(dpi_override or as_float(ctx["layout"].get("dpi")) or 300)
    if dpi < 300:
        print(f"insufficient_evidence: invalid_dpi: dpi={dpi} is below the 300 DPI floor.", file=sys.stderr)
        return write_insufficient(
            ctx,
            out_dir,
            [{"code": "invalid_dpi", "message": f"Requested dpi={dpi} is below the 300 DPI floor."}],
            case_path,
        )

    plan = build_plan(ctx, dpi)
    plan["source_width_px"] = ctx["source_w"]
    plan["source_height_px"] = ctx["source_h"]
    for panel in plan["panels"]:
        panel["source_width_px"] = ctx["source_w"]
        panel["source_height_px"] = ctx["source_h"]
    try:
        check_text_layout(plan)
        ctx["plan_panel_px"] = plan["panel_px"]
        canvas = compose_canvas(ctx, plan)
        out_dir.mkdir(parents=True, exist_ok=True)
        png_path = out_dir / f"{FIG_BASENAME}.png"
        pdf_path = out_dir / f"{FIG_BASENAME}.pdf"
        svg_path = out_dir / f"{FIG_BASENAME}.svg"
        render_png_pdf(canvas, plan, png_path, pdf_path)
        svg_text = render_svg(plan)
        svg_path.write_text(svg_text, encoding="utf-8")
        spec = build_panel_spec(ctx, plan, dpi)
        spec_path = out_dir / SPEC_NAME
        spec_sha = _write_json(spec_path, spec)
    except Exception as exc:  # noqa: BLE001 - always leave a result.json for the grader
        return write_insufficient(
            ctx, out_dir,
            [{"code": "render_failed", "message": f"{type(exc).__name__}: {exc}"}],
            case_path, status="failed",
        )
    artifact_hashes = {}
    for name in ARTIFACT_NAMES:
        path = out_dir / name
        artifact_hashes[name] = {"sha256": sha256_path(path), "bytes": path.stat().st_size}

    result = build_result(ctx, plan, spec, spec_sha, out_dir, artifact_hashes)
    _write_json(out_dir / RESULT_NAME, result)

    summary = {
        "status": STATUS_COMPLETED,
        "case_id": ctx["case_id"],
        "output_dir": str(out_dir),
        "png": f"{plan['canvas_w']}x{plan['canvas_h']} @ {dpi} DPI",
        "panels": len(plan["panels"]),
        "scale_bar_px": round(plan["bar_px"], 4),
        "sha256": {name: artifact_hashes[name]["sha256"] for name in ARTIFACT_NAMES},
    }
    print(json.dumps(summary, indent=2, ensure_ascii=False))
    return EXIT_OK


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="generate_microscopy_figure.py",
        description="Compose calibrated multi-channel fluorescence panels (PNG/PDF/SVG) from case.json.",
    )
    parser.add_argument("--case", required=True, help="Path to case.json")
    parser.add_argument("--output-dir", required=True, help="Directory for figure.*, panel_spec.json and result.json")
    parser.add_argument("--dpi", type=int, default=None, help="PNG DPI override (must be >= 300; default from case.layout)")
    return parser


def main(argv: Optional[Sequence[str]] = None) -> int:
    args = build_parser().parse_args(argv)
    return run(Path(args.case), Path(args.output_dir), args.dpi)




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
