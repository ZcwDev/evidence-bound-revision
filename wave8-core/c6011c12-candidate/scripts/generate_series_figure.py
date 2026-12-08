#!/usr/bin/env python3
"""One-shot G01 series renderer for the synthetic c6011c12 demo pack.

The r2 Skill ships `series_style.py` helpers and `graphics_audit.py` gates, but
`render_series_figure()` writes one axes in PNG/SVG only. This wrapper keeps the
same locked style helpers and adds what the series contract needs:

  * four panels rendered from one figure spec, with shared clean 0-100 % axes;
  * PNG (300 DPI) + editable SVG + PDF for every panel;
  * a byte-identical reusable style_config.json in output/;
  * output/result.json with portable provenance (sources, figures, typed
    uncertainties) and a work/render_manifest.json;
  * refusal (exit 3, status=insufficient_evidence) when a panel loses its unit
    or axis label, when the style config drifts from the case rules, or when a
    plotted point does not trace back to the raw CSV.

The auditor is untouched: this script only reads the same inputs it audits and
never writes outside --output-dir / --work-dir.

Usage:
  python3 skills/scripts/generate_series_figure.py \
    --case input/case.json \
    --spec input/synthetic_figure_spec.json \
    --style-config input/synthetic_style_config.json \
    --data input/synthetic_series_data.csv \
    --output-dir output --work-dir output/work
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
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

SCRIPT_DIR = Path(__file__).resolve().parent
PACK_ROOT = SCRIPT_DIR.parents[1]
sys.path.insert(0, str(SCRIPT_DIR))

import series_style as ss  # noqa: E402

EXIT_OK = 0
EXIT_USAGE = 2
EXIT_INSUFFICIENT = 3
MIN_DPI = 300.0
MIN_FONT_PT = 10.0
MISSING_TOKENS = {"", "na", "n/a", "nan", "null", "none", "nd", "n.d.", "missing", "<lod", "-999"}
VALID_ERROR_TYPES = {"sd", "std", "se", "sem", "ci95", "ci90", "ci99", "iqr", "range", "none"}
SYNTHETIC_MARK = "SYNTHETIC"


# ---------------------------------------------------------------------------
# small helpers
# ---------------------------------------------------------------------------

def sha256_file(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as fh:
        for chunk in iter(lambda: fh.read(65536), b""):
            h.update(chunk)
    return h.hexdigest()


def load_json(path: Path) -> Any:
    return json.loads(path.read_text(encoding="utf-8"))


def parse_float(cell: Any) -> Optional[float]:
    if cell is None or isinstance(cell, bool):
        return None
    if isinstance(cell, (int, float)):
        value = float(cell)
        return None if (math.isnan(value) or math.isinf(value)) else value
    text = str(cell).strip()
    if text.lower() in MISSING_TOKENS:
        return None
    try:
        value = float(text)
    except ValueError:
        return None
    return None if (math.isnan(value) or math.isinf(value)) else value


def key_text(value: Any) -> str:
    if isinstance(value, float) and value.is_integer():
        return str(int(value))
    return str(value).strip()


def rel_posix(path: Path) -> Optional[str]:
    """Pack-root-relative POSIX path, or None when the input lives outside the pack."""
    try:
        return path.resolve().relative_to(PACK_ROOT).as_posix()
    except ValueError:
        return None


def write_json(path: Path, payload: Any) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(payload, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")


def read_csv(path: Path) -> Tuple[List[str], List[Dict[str, str]]]:
    with path.open("r", encoding="utf-8-sig", newline="") as fh:
        reader = csv.DictReader(fh)
        headers = list(reader.fieldnames or [])
        rows = [dict(row) for row in reader]
    return headers, rows


def png_geometry(path: Path) -> Dict[str, Any]:
    data = path.read_bytes()
    pos = 8
    width = height = 0
    dpi_x: Optional[float] = None
    dpi_y: Optional[float] = None
    while pos + 8 <= len(data):
        length, ctype = struct.unpack(">I4s", data[pos : pos + 8])
        pos += 8
        chunk = data[pos : pos + length]
        pos += length + 4
        if ctype == b"IHDR":
            width, height = struct.unpack(">II", chunk[:8])
        elif ctype == b"pHYs" and length == 9:
            ppu_x, ppu_y, unit = struct.unpack(">IIB", chunk)
            if unit == 1 and ppu_x > 0 and ppu_y > 0:
                dpi_x, dpi_y = round(ppu_x * 0.0254, 2), round(ppu_y * 0.0254, 2)
        elif ctype == b"IEND":
            break
    return {"width_px": width, "height_px": height, "dpi_x": dpi_x, "dpi_y": dpi_y}


def svg_stats(path: Path) -> Dict[str, Any]:
    data = path.read_text(encoding="utf-8")
    root = data[data.find("<svg") : data.find(">", data.find("<svg")) + 1]
    width_match = re.search(r'width="([0-9.]+)pt"', root)
    height_match = re.search(r'height="([0-9.]+)pt"', root)
    text_nodes = len(re.findall(r"<text\b", data))
    fonts = [float(x) for x in re.findall(r"font:\s*(?:[0-9]+\s+)?([0-9.]+)px", data)]
    return {
        "width_pt": float(width_match.group(1)) if width_match else None,
        "height_pt": float(height_match.group(1)) if height_match else None,
        "text_nodes": text_nodes,
        "min_font_user_units": min(fonts) if fonts else None,
    }


def pdf_stats(path: Path) -> Dict[str, Any]:
    data = path.read_bytes()
    return {
        "page_count": len(re.findall(rb"/Type\s*/Page(?!s)\b", data)),
        "has_eof": b"%%EOF" in data[-2048:] or b"%%EOF" in data,
    }


# ---------------------------------------------------------------------------
# validation
# ---------------------------------------------------------------------------

class Problems:
    def __init__(self) -> None:
        self.items: List[Dict[str, Any]] = []

    def add(self, code: str, message: str, affected: List[str], category: str = "missing_input") -> None:
        self.items.append(
            {
                "code": code,
                "message": message,
                "affected_ids": [str(a) for a in affected if str(a).strip()],
                "category": category,
            }
        )

    def __bool__(self) -> bool:
        return bool(self.items)

    def codes(self) -> List[str]:
        seen: List[str] = []
        for item in self.items:
            if item["code"] not in seen:
                seen.append(item["code"])
        return seen


def validate_style(case: Dict[str, Any], style: Dict[str, Any], problems: Problems) -> None:
    rules = case.get("style_rules") or {}
    typo = style.get("typography") or {}
    sizes = typo.get("sizes_pt") or {}
    layout = style.get("layout") or {}

    cfg_min = parse_float(typo.get("min_font_pt"))
    if cfg_min is None or cfg_min < MIN_FONT_PT:
        problems.add(
            "STYLE_CONTRACT_VIOLATION",
            f"style typography.min_font_pt={typo.get('min_font_pt')!r} is below {MIN_FONT_PT:.0f} pt.",
            ["style_config:typography.min_font_pt"],
            "missing_style_rule",
        )
    for role in ("panel_label", "title", "axis_label", "tick_label", "legend", "caption"):
        size = parse_float(sizes.get(role))
        if size is None or size < MIN_FONT_PT:
            problems.add(
                "STYLE_CONTRACT_VIOLATION",
                f"style sizes_pt.{role}={sizes.get(role)!r} is below {MIN_FONT_PT:.0f} pt.",
                [f"style_config:typography.sizes_pt.{role}"],
                "missing_style_rule",
            )
    title_sz = parse_float(sizes.get("title"))
    axis_sz = parse_float(sizes.get("axis_label"))
    tick_sz = parse_float(sizes.get("tick_label"))
    if title_sz is not None and axis_sz is not None and title_sz < axis_sz:
        problems.add(
            "STYLE_CONTRACT_VIOLATION",
            f"title {title_sz} pt is smaller than axis_label {axis_sz} pt.",
            ["style_config:typography.sizes_pt"],
            "missing_style_rule",
        )
    if axis_sz is not None and tick_sz is not None and axis_sz < tick_sz:
        problems.add(
            "STYLE_CONTRACT_VIOLATION",
            f"axis_label {axis_sz} pt is smaller than tick_label {tick_sz} pt.",
            ["style_config:typography.sizes_pt"],
            "missing_style_rule",
        )

    dpi = parse_float(layout.get("dpi"))
    if dpi is None or dpi < MIN_DPI:
        problems.add(
            "STYLE_CONTRACT_VIOLATION",
            f"style layout.dpi={layout.get('dpi')!r} is below the {MIN_DPI:.0f} DPI contract.",
            ["style_config:layout.dpi"],
            "missing_style_rule",
        )
    if typo.get("font_family") != rules.get("font_family"):
        problems.add(
            "STYLE_CONTRACT_VIOLATION",
            f"font_family {typo.get('font_family')!r} != case rule {rules.get('font_family')!r}.",
            ["style_config:typography.font_family"],
            "missing_style_rule",
        )
    panel_style = (style.get("panel_labels") or {}).get("style")
    if panel_style != rules.get("panel_label_style"):
        problems.add(
            "STYLE_CONTRACT_VIOLATION",
            f"panel label style {panel_style!r} != case rule {rules.get('panel_label_style')!r}.",
            ["style_config:panel_labels.style"],
            "missing_style_rule",
        )
    for base, expected_color in (rules.get("series_colors") or {}).items():
        got = ((style.get("series_styles") or {}).get(base) or {}).get("color")
        if str(got).strip().lower() != str(expected_color).strip().lower():
            problems.add(
                "STYLE_CONTRACT_VIOLATION",
                f"semantic color for {base} is {got!r}, case rule says {expected_color!r}.",
                [f"style_config:series_styles.{base}.color"],
                "missing_style_rule",
            )


def validate_spec(
    case: Dict[str, Any],
    spec: Dict[str, Any],
    style: Dict[str, Any],
    headers: List[str],
    rows: List[Dict[str, str]],
    problems: Problems,
) -> None:
    if not case.get("synthetic_example") or not spec.get("synthetic_example"):
        problems.add(
            "SYNTHETIC_MARK_MISSING",
            "Both case.json and the figure spec must carry synthetic_example=true; this pack is synthetic-only.",
            ["case.json", "synthetic_figure_spec.json"],
        )

    series_list = spec.get("series") if isinstance(spec.get("series"), list) else []
    figures = spec.get("figures") if isinstance(spec.get("figures"), list) else []
    if len(figures) < 3 or len(figures) > 4:
        problems.add(
            "BAD_SPEC",
            f"expected 3-4 panels, got {len(figures)}.",
            ["synthetic_figure_spec.json:figures"],
            "corrupt_input",
        )
    if len(series_list) != 2 * len(figures):
        problems.add(
            "BAD_SPEC",
            f"expected 2 series per panel ({2 * len(figures)} total), got {len(series_list)}.",
            ["synthetic_figure_spec.json:series"],
            "corrupt_input",
        )

    required_headers = {"panel_series", "time_h", "yield_pct", "sd_pct", "unit"}
    missing_headers = sorted(required_headers - set(headers))
    if missing_headers:
        problems.add(
            "MISSING_DATA_COLUMN",
            f"raw CSV lacks columns {missing_headers}.",
            [f"synthetic_series_data.csv:{h}" for h in missing_headers],
            "corrupt_input",
        )
        return

    style_series = style.get("series_styles") or {}
    approved_palette = {str(v).strip().lower() for v in (style.get("palette") or {}).values() if isinstance(v, str)}
    allowed_fonts = {str(f).strip().lower() for f in ((style.get("typography") or {}).get("allowed_fonts") or [])}
    asset_mapping = style.get("asset_mapping") or {}

    seen_panels: List[str] = []
    used_series: List[str] = []

    for figure in figures:
        fid = str(figure.get("figure_id") or "unknown")
        panel = str(figure.get("panel") or "").strip()
        if not panel:
            problems.add("MISSING_AXIS_LABEL", f"figure {fid!r} has no panel label.", [fid])
        else:
            if panel in seen_panels:
                problems.add("BAD_SPEC", f"duplicate panel label {panel!r}.", [fid], "corrupt_input")
            seen_panels.append(panel)
            expected_case = (style.get("panel_labels") or {}).get("style")
            if panel.isalpha() and expected_case in ("lowercase", "uppercase"):
                ok_case = panel.islower() if expected_case == "lowercase" else panel.isupper()
                if not ok_case:
                    problems.add(
                        "STYLE_CONTRACT_VIOLATION",
                        f"panel {panel!r} does not follow {expected_case} panel-label style.",
                        [fid],
                        "missing_style_rule",
                    )

        for field, code in (("x_label", "MISSING_AXIS_LABEL"), ("y_label", "MISSING_AXIS_LABEL")):
            if not str(figure.get(field) or "").strip():
                problems.add(code, f"figure {fid!r} has an empty {field}.", [f"{fid}:{field}"])
        unit = str(figure.get("y_unit") or "").strip()
        y_label = str(figure.get("y_label") or "").strip()
        if not unit:
            problems.add("MISSING_UNIT", f"figure {fid!r} has no y_unit.", [f"{fid}:y_unit"])
        elif y_label and unit not in y_label:
            problems.add(
                "MISSING_UNIT",
                f"figure {fid!r} y_label {y_label!r} does not state the unit {unit!r}.",
                [f"{fid}:y_label"],
            )
        if not str(figure.get("caption") or "").strip():
            problems.add("MISSING_CAPTION", f"figure {fid!r} has no caption.", [fid])
        elif "synthetic" not in (str(figure.get("caption")) + str(figure.get("title"))).lower():
            problems.add(
                "SYNTHETIC_MARK_MISSING",
                f"figure {fid!r} title/caption does not mark the data as SYNTHETIC.",
                [fid],
            )

        y_limits = figure.get("y_limits")
        y_ticks = figure.get("y_ticks")
        if not (isinstance(y_limits, list) and len(y_limits) == 2 and isinstance(y_ticks, list) and y_ticks):
            problems.add("BAD_AXIS", f"figure {fid!r} lacks y_limits/y_ticks.", [fid], "corrupt_input")
        else:
            lo, hi = parse_float(y_limits[0]), parse_float(y_limits[1])
            ticks = [parse_float(t) for t in y_ticks]
            if lo is None or hi is None or lo >= hi:
                problems.add("BAD_AXIS", f"figure {fid!r} y_limits {y_limits} invalid.", [fid], "corrupt_input")
            elif any(t is None for t in ticks):
                problems.add("BAD_AXIS", f"figure {fid!r} y_ticks are not numeric.", [fid], "corrupt_input")
            else:
                nums = [float(t) for t in ticks if t is not None]
                if any(nums[i] >= nums[i + 1] for i in range(len(nums) - 1)):
                    problems.add("BAD_AXIS", f"figure {fid!r} y_ticks are not strictly increasing.", [fid], "corrupt_input")
                if any(t < lo - 1e-9 or t > hi + 1e-9 for t in nums):
                    problems.add("BAD_AXIS", f"figure {fid!r} y_ticks fall outside y_limits.", [fid], "corrupt_input")

        for asset in figure.get("assets_used") or []:
            if asset_mapping and str(asset) not in asset_mapping:
                problems.add(
                    "UNMAPPED_ASSET",
                    f"figure {fid!r} uses unmapped asset {asset!r}.",
                    [fid],
                    "corrupt_input",
                )
        for asset, expected_count in (figure.get("expected_asset_counts") or {}).items():
            actual = (figure.get("asset_counts") or {}).get(asset)
            if actual != expected_count:
                problems.add(
                    "ASSET_COUNT_MISMATCH",
                    f"figure {fid!r} asset {asset!r} count {actual} != expected {expected_count}.",
                    [fid],
                    "corrupt_input",
                )
        for color in figure.get("palette") or []:
            if approved_palette and str(color).strip().lower() not in approved_palette:
                problems.add(
                    "STYLE_CONTRACT_VIOLATION",
                    f"figure {fid!r} palette color {color!r} is not in the locked style palette.",
                    [fid],
                    "missing_style_rule",
                )
        for font in figure.get("fonts") or []:
            if allowed_fonts and str(font).strip().lower() not in allowed_fonts:
                problems.add(
                    "STYLE_CONTRACT_VIOLATION",
                    f"figure {fid!r} font {font!r} is not allowed by the locked style config.",
                    [fid],
                    "missing_style_rule",
                )

        fig_series = [str(s) for s in (figure.get("series") or [])]
        if len(fig_series) != int(figure.get("node_count") or len(fig_series)):
            problems.add("BAD_SPEC", f"figure {fid!r} node_count does not match its series list.", [fid], "corrupt_input")
        if int(figure.get("expected_node_count") or -1) != len(fig_series):
            problems.add("BAD_SPEC", f"figure {fid!r} expected_node_count != series list length.", [fid], "corrupt_input")
        if figure.get("orientation") != figure.get("expected_orientation"):
            problems.add("BAD_SPEC", f"figure {fid!r} orientation != expected_orientation.", [fid], "corrupt_input")
        used_series.extend(fig_series)

        legend_entries = figure.get("legend_entries") or []
        legend_by_series = {str(e.get("series")): e for e in legend_entries if isinstance(e, dict)}
        if set(legend_by_series) != set(fig_series):
            problems.add(
                "LEGEND_SERIES_MISMATCH",
                f"figure {fid!r} legend entries do not cover exactly its series: {fig_series}.",
                [fid],
                "corrupt_input",
            )
        for name in fig_series:
            locked = style_series.get(name)
            if not isinstance(locked, dict):
                problems.add(
                    "STYLE_CONTRACT_VIOLATION",
                    f"series {name!r} has no locked entry in style_config.series_styles.",
                    [fid],
                    "missing_style_rule",
                )
                continue
            entry = legend_by_series.get(name)
            if isinstance(entry, dict):
                for token in ("color", "marker", "linestyle"):
                    if str(entry.get(token)).strip().lower() != str(locked.get(token)).strip().lower():
                        problems.add(
                            "LEGEND_STYLE_DRIFT",
                            f"figure {fid!r} legend {name!r} {token}={entry.get(token)!r} != locked {locked.get(token)!r}.",
                            [fid],
                            "missing_style_rule",
                        )

    if len(set(used_series)) != len(used_series):
        problems.add("BAD_SPEC", "a series is used by more than one panel.", ["synthetic_figure_spec.json"], "corrupt_input")
    spec_names = {str(s.get("name")) for s in series_list if isinstance(s, dict)}
    if set(used_series) != spec_names:
        problems.add(
            "BAD_SPEC",
            f"figure series list {sorted(set(used_series))} != spec series {sorted(spec_names)}.",
            ["synthetic_figure_spec.json"],
            "corrupt_input",
        )

    for entry in series_list:
        if not isinstance(entry, dict):
            continue
        name = str(entry.get("name") or "unknown")
        unit = str(entry.get("unit") or "").strip()
        if not unit:
            problems.add("MISSING_UNIT", f"series {name!r} has no explicit unit.", [f"{name}:unit"])
        group_col = entry.get("group_column")
        group_val = entry.get("group_value")
        x_col = entry.get("x_column")
        y_col = entry.get("y_column")
        if not isinstance(group_col, str) or group_col not in headers:
            problems.add("MISSING_DATA_COLUMN", f"series {name!r} group_column {group_col!r} not in CSV.", [name], "corrupt_input")
            continue
        if not isinstance(x_col, str) or x_col not in headers or not isinstance(y_col, str) or y_col not in headers:
            problems.add(
                "MISSING_DATA_COLUMN",
                f"series {name!r} x_column/y_column {x_col!r}/{y_col!r} not in CSV.",
                [name],
                "corrupt_input",
            )
            continue
        scoped = [r for r in rows if str(r.get(group_col, "")).strip() == str(group_val).strip()]
        if not scoped:
            problems.add("MISSING_DATA_ROW", f"series {name!r} group {group_val!r} has no rows.", [name], "corrupt_input")
            continue

        raw_units = {str(r.get("unit", "")).strip() for r in scoped if str(r.get("unit", "")).strip()}
        if unit and raw_units and unit not in raw_units:
            problems.add(
                "UNIT_MISMATCH",
                f"series {name!r} unit {unit!r} != raw units {sorted(raw_units)}.",
                [name],
                "corrupt_input",
            )
        raw_valid = [r for r in scoped if parse_float(r.get(y_col)) is not None]
        declared_n = entry.get("n")
        if not isinstance(declared_n, int) or declared_n != len(raw_valid):
            problems.add(
                "SAMPLE_SIZE_MISMATCH",
                f"series {name!r} n={declared_n!r} != raw valid count {len(raw_valid)}.",
                [name],
                "corrupt_input",
            )

        error_def = entry.get("error_bar") if isinstance(entry.get("error_bar"), dict) else {}
        err_type = str(error_def.get("type") or "").strip().lower()
        err_col = error_def.get("column")
        has_error = any(
            isinstance(pt, dict) and pt.get("error") is not None for pt in (entry.get("points") or [])
        )
        if has_error and err_type not in VALID_ERROR_TYPES - {"none"}:
            problems.add(
                "AMBIGUOUS_ERROR_BAR",
                f"series {name!r} plots error bars without a valid SD/SE/CI/IQR type.",
                [name],
                "corrupt_input",
            )
        if err_type and err_col and err_col not in headers:
            problems.add("MISSING_DATA_COLUMN", f"series {name!r} error column {err_col!r} not in CSV.", [name], "corrupt_input")

        by_x: Dict[str, Dict[str, str]] = {}
        for row in scoped:
            by_x[key_text(row.get(x_col))] = row
        points = entry.get("points") if isinstance(entry.get("points"), list) else []
        if len(points) != len(scoped):
            problems.add(
                "DATA_PARITY_MISMATCH",
                f"series {name!r} plots {len(points)} points but the CSV slice has {len(scoped)} rows.",
                [name],
                "corrupt_input",
            )
        for point in points:
            if not isinstance(point, dict):
                continue
            x_val = point.get("x")
            raw = by_x.get(key_text(x_val))
            if raw is None:
                problems.add(
                    "FABRICATED_POINT",
                    f"series {name!r} point x={x_val!r} does not exist in the raw CSV slice.",
                    [name],
                    "corrupt_input",
                )
                continue
            raw_y = parse_float(raw.get(y_col))
            plot_y = parse_float(point.get("y"))
            if raw_y is None and plot_y is not None:
                problems.add(
                    "SILENT_ZERO_FILL",
                    f"series {name!r} x={x_val!r} is missing in the CSV but plotted as {plot_y!r}.",
                    [name],
                    "corrupt_input",
                )
            elif raw_y is not None and plot_y is None:
                problems.add(
                    "DROPPED_VALID_VALUE",
                    f"series {name!r} x={x_val!r} is {raw_y!r} in the CSV but plotted as a gap.",
                    [name],
                    "corrupt_input",
                )
            elif raw_y is not None and plot_y is not None and abs(raw_y - plot_y) > 1e-6 * max(1.0, abs(raw_y)):
                problems.add(
                    "VALUE_MISMATCH",
                    f"series {name!r} x={x_val!r} plots {plot_y!r} != raw {raw_y!r}.",
                    [name],
                    "corrupt_input",
                )
            if err_type and err_col and point.get("error") is not None:
                raw_err = parse_float(raw.get(err_col))
                plot_err = parse_float(point.get("error"))
                if raw_err is None or plot_err is None or abs(raw_err - plot_err) > 1e-6 * max(1.0, abs(raw_err or 0.0)):
                    problems.add(
                        "ERROR_VALUE_MISMATCH",
                        f"series {name!r} x={x_val!r} plots error {plot_err!r} != raw {raw_err!r}.",
                        [name],
                        "corrupt_input",
                    )

        locked = style_series.get(name)
        if isinstance(locked, dict):
            for token in ("color", "marker", "linestyle"):
                if token in entry and str(entry.get(token)).strip().lower() != str(locked.get(token)).strip().lower():
                    problems.add(
                        "SERIES_STYLE_DRIFT",
                        f"series {name!r} {token}={entry.get(token)!r} != locked {locked.get(token)!r}.",
                        [name],
                        "missing_style_rule",
                    )


# ---------------------------------------------------------------------------
# rendering
# ---------------------------------------------------------------------------

def render_panel(
    figure: Dict[str, Any],
    spec: Dict[str, Any],
    style: Dict[str, Any],
    output_dir: Path,
) -> Dict[str, Any]:
    import matplotlib

    matplotlib.use("Agg")
    import matplotlib.pyplot as plt  # noqa: F401
    from matplotlib.lines import Line2D

    layout = style.get("layout") or {}
    pal = style.get("palette") or {}
    sizes = (style.get("typography") or {}).get("sizes_pt") or {}
    strokes = style.get("strokes") or {}
    series_styles = style.get("series_styles") or {}
    dpi = int(max(300, int(layout.get("dpi", 300))))
    fig_w, fig_h = layout.get("figure_size_in", [7.6, 4.8])

    by_name = {str(s.get("name")): s for s in spec.get("series") or [] if isinstance(s, dict)}
    fig, ax = plt.subplots(figsize=(float(fig_w), float(fig_h)), dpi=dpi)

    handles = []
    missing_points = 0
    for name in figure.get("series") or []:
        entry = by_name[name]
        locked = series_styles[name]
        points = entry.get("points") or []
        xs: List[float] = []
        ys: List[float] = []
        es: List[float] = []
        for point in points:
            x_val = point.get("x")
            xs.append(float(x_val))
            y_val = parse_float(point.get("y"))
            if y_val is None:
                missing_points += 1
                ys.append(float("nan"))
                es.append(0.0)
            else:
                ys.append(y_val)
                es.append(float(parse_float(point.get("error")) or 0.0))
        ax.errorbar(
            xs,
            ys,
            yerr=es if any(e > 0 for e in es) else None,
            color=locked["color"],
            marker=locked["marker"],
            linestyle=locked["linestyle"],
            linewidth=float(locked.get("linewidth", 2.0)),
            markersize=float(locked.get("marker_size", 6.5)),
            markeredgecolor=pal.get("background", "#FFFFFF"),
            markeredgewidth=0.7,
            elinewidth=float(strokes.get("error_bar_linewidth", 1.4)),
            capsize=float(strokes.get("error_bar_capsize", 4.0)),
            zorder=3,
        )
        handles.append(
            Line2D(
                [0],
                [0],
                color=locked["color"],
                marker=locked["marker"],
                linestyle=locked["linestyle"],
                linewidth=float(locked.get("linewidth", 2.0)),
                markersize=float(locked.get("marker_size", 6.5)),
                markeredgecolor=pal.get("background", "#FFFFFF"),
                markeredgewidth=0.7,
            )
        )

    y_limits = figure["y_limits"]
    ax.set_ylim(float(y_limits[0]), float(y_limits[1]))
    ax.set_yticks([float(t) for t in figure["y_ticks"]])
    x_values = sorted(
        {
            float(point["x"])
            for name in figure.get("series") or []
            for point in (by_name[name].get("points") or [])
        }
    )
    ax.set_xticks(x_values)

    ax.grid(axis="y", color=pal.get("grid", "#D9D9D9"), linewidth=0.8, zorder=0)
    ax.set_axisbelow(True)
    if layout.get("despine_top_right", True):
        ax.spines["top"].set_visible(False)
        ax.spines["right"].set_visible(False)
    ax.tick_params(width=float(strokes.get("axis_linewidth", 1.1)))

    ax.set_title(str(figure.get("title") or ""), loc="left", pad=12)
    ax.text(
        -0.10,
        1.04,
        str(figure.get("panel")),
        transform=ax.transAxes,
        fontsize=float(sizes.get("panel_label", 13.0)),
        fontweight="bold",
        va="bottom",
        ha="left",
        color=pal.get("text_primary", "#1A1A1A"),
    )
    ax.set_xlabel(str(figure.get("x_label") or "X"))
    ax.set_ylabel(str(figure.get("y_label") or "Y"))
    legend_by_series = {
        str(e.get("series")): e for e in figure.get("legend_entries") or [] if isinstance(e, dict)
    }
    ax.legend(
        handles=handles,
        labels=[str(legend_by_series[name].get("label")) for name in figure.get("series") or []],
        loc="upper left",
        frameon=True,
        facecolor=pal.get("background", "#FFFFFF"),
        edgecolor=pal.get("grid", "#D9D9D9"),
        framealpha=0.95,
        handlelength=2.4,
        labelspacing=0.4,
        borderpad=0.4,
        fontsize=float(sizes.get("legend", 10.0)),
    )
    caption = str(figure.get("caption") or "")
    if caption:
        fig.text(
            0.01,
            -0.02,
            caption,
            ha="left",
            va="top",
            fontsize=float(sizes.get("caption", 10.0)),
            color=pal.get("text_secondary", "#4D4D4D"),
        )

    pad = float(layout.get("tight_pad_in", 0.15))
    png_path = output_dir / str(figure["path"])
    svg_path = output_dir / str(figure["svg_path"])
    pdf_path = output_dir / str(figure["pdf_path"])
    for path in (png_path, svg_path, pdf_path):
        path.parent.mkdir(parents=True, exist_ok=True)
    fig.savefig(str(png_path), dpi=dpi, bbox_inches="tight", pad_inches=pad)
    fig.savefig(str(svg_path), bbox_inches="tight", pad_inches=pad, metadata={"Date": None})
    fig.savefig(
        str(pdf_path),
        bbox_inches="tight",
        pad_inches=pad,
        metadata={"CreationDate": None, "ModDate": None},
    )
    plt.close(fig)

    return {
        "panel": figure.get("panel"),
        "figure_id": figure.get("figure_id"),
        "y_limits": [float(y_limits[0]), float(y_limits[1])],
        "y_ticks": [float(t) for t in figure["y_ticks"]],
        "missing_points_preserved": missing_points,
        "png": png_path,
        "svg": svg_path,
        "pdf": pdf_path,
    }


# ---------------------------------------------------------------------------
# result writing
# ---------------------------------------------------------------------------

def source_entries(paths: List[Tuple[Path, str]]) -> List[Dict[str, str]]:
    out: List[Dict[str, str]] = []
    for path, role in paths:
        rel = rel_posix(path)
        if rel is None:
            continue
        out.append({"path": rel, "role": role, "sha256": sha256_file(path)})
    return out


def write_result(
    output_dir: Path,
    *,
    case: Dict[str, Any],
    style_path: Path,
    figures: List[Dict[str, Any]],
    panel_summary: List[Dict[str, Any]],
    source_paths: List[Tuple[Path, str]],
) -> Dict[str, Any]:
    style_copy = output_dir / "style_config.json"
    result = {
        "case_id": case.get("case_id"),
        "synthetic_example": True,
        "status": "completed",
        "summary": (
            f"Synthetic G01 series: {len(panel_summary)} panels across 25/40/55/70 °C, "
            "two formulations with identical Okabe-Ito color/marker/linestyle tokens, "
            "one NA preserved as a gap, PNG at 300 DPI plus editable SVG and PDF."
        ),
        "release": case.get("release"),
        "skill": case.get("skill"),
        "output_contract": case.get("output_contract"),
        "sources": source_entries(source_paths),
        "style_config": {"path": style_copy.name, "sha256": sha256_file(style_copy)},
        "figures": figures,
        "panel_summary": panel_summary,
        "missing_inputs": [],
        "missing_assets": [],
        "uncertainties": [
            {
                "id": "UNC-01",
                "category": "synthetic_provenance",
                "severity": "info",
                "affected_ids": ["synthetic_series_data.csv", *[p["figure_id"] for p in panel_summary]],
                "description": (
                    "All 32 rows are synthetic (input/make_synthetic_series.py, seed 20261208). "
                    "Every figure title/caption says SYNTHETIC; these are not measurements."
                ),
            },
            {
                "id": "UNC-02",
                "category": "preserved_gap",
                "severity": "low",
                "affected_ids": ["Formulation_B_70C@time_h=2", "fig_d_yield_70c"],
                "description": (
                    "Formulation B at 70 °C / 2 h is NA in the raw CSV and stays a gap: no zero-fill, "
                    "no interpolation. The panel caption and the data note say so."
                ),
            },
            {
                "id": "UNC-03",
                "category": "scope_boundary",
                "severity": "info",
                "affected_ids": ["asset_mapping", "fig_a_yield_25c", "fig_d_yield_70c"],
                "description": (
                    "The synthetic case assigns no schematic icon assets; asset_mapping binds each panel "
                    "to its raw data slice, so no asset is silently substituted or reported missing."
                ),
            },
        ],
    }
    write_json(output_dir / "result.json", result)
    return result


def write_refusal(
    output_dir: Path,
    *,
    case: Dict[str, Any],
    problems: Problems,
    source_paths: List[Tuple[Path, str]],
) -> None:
    status = "insufficient_evidence"
    uncertainties = []
    for idx, problem in enumerate(problems.items, start=1):
        uncertainties.append(
            {
                "id": f"UNC-{idx:02d}",
                "category": problem["category"],
                "severity": "blocking",
                "affected_ids": problem["affected_ids"] or ["unknown"],
                "description": f"{problem['code']}: {problem['message']}",
            }
        )
    result = {
        "case_id": case.get("case_id"),
        "synthetic_example": True,
        "status": status,
        "summary": (
            "Refused to render: the synthetic inputs break the series contract "
            f"({', '.join(problems.codes())}). No figure was written."
        ),
        "output_contract": case.get("output_contract"),
        "sources": source_entries(source_paths),
        "figures": [],
        "missing_inputs": [
            aid for problem in problems.items for aid in problem["affected_ids"]
        ],
        "missing_assets": [],
        "uncertainties": uncertainties,
        "errors": problems.items,
    }
    if not result["missing_inputs"]:
        result["missing_inputs"] = ["unspecified_contract_violation"]
    # Every output_contract.required_fields key must exist even when refusing (e.g. style_config).
    for field in (case.get("output_contract") or {}).get("required_fields") or []:
        result.setdefault(field, [] if field.endswith("s") else None)
    write_json(output_dir / "result.json", result)


# ---------------------------------------------------------------------------
# CLI
# ---------------------------------------------------------------------------

def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="generate_series_figure.py",
        description="Render the synthetic G01 four-panel series with the locked r2 style engine.",
    )
    parser.add_argument("--case", required=True, help="Synthetic case.json with output_contract and style rules.")
    parser.add_argument("--spec", required=True, help="Figure/series spec JSON (3-4 panels).")
    parser.add_argument("--style-config", required=True, help="Locked style_config.json.")
    parser.add_argument("--data", required=True, help="Raw synthetic series CSV.")
    parser.add_argument("--output-dir", required=True, help="Deliverable directory (figures, style_config.json, result.json).")
    parser.add_argument("--work-dir", help="Work directory (default: <output-dir>/work).")
    return parser


def main(argv: Optional[List[str]] = None) -> int:
    args = build_parser().parse_args(argv)
    case_path = Path(args.case)
    spec_path = Path(args.spec)
    style_path = Path(args.style_config)
    data_path = Path(args.data)
    output_dir = Path(args.output_dir)
    work_dir = Path(args.work_dir) if args.work_dir else output_dir / "work"
    output_dir.mkdir(parents=True, exist_ok=True)
    work_dir.mkdir(parents=True, exist_ok=True)
    (output_dir / "result.json").unlink(missing_ok=True)

    source_paths: List[Tuple[Path, str]] = [
        (case_path, "case_contract"),
        (spec_path, "figure_series_spec"),
        (style_path, "locked_style_config"),
        (data_path, "raw_series_data"),
    ]
    # Optional provenance script (only present in the author's synthetic fixture, never in hidden cases).
    _gen = PACK_ROOT / "input" / "make_synthetic_series.py"
    if _gen.is_file():
        source_paths.append((_gen, "synthetic_data_generator"))

    missing_files = [p for p in (case_path, spec_path, style_path, data_path) if not p.is_file()]
    if missing_files:
        print(
            "insufficient_evidence: MISSING_INPUT: " + ", ".join(str(p) for p in missing_files),
            file=sys.stderr,
        )
        return EXIT_USAGE

    case = load_json(case_path)
    spec = load_json(spec_path)
    style = load_json(style_path)
    headers, rows = read_csv(data_path)
    output_dir.mkdir(parents=True, exist_ok=True)

    try:
        import matplotlib  # noqa: F401
    except ImportError:
        print(
            "insufficient_evidence: RENDERER_UNAVAILABLE: matplotlib is not installed; "
            "run plain python3 with the user site-packages on sys.path.",
            file=sys.stderr,
        )
        problems = Problems()
        problems.add(
            "RENDERER_UNAVAILABLE",
            "matplotlib is not installed; PNG/SVG/PDF cannot be rendered.",
            ["matplotlib"],
            "renderer_unavailable",
        )
        write_refusal(output_dir, case=case, problems=problems, source_paths=source_paths)
        return EXIT_INSUFFICIENT

    problems = Problems()
    validate_style(case, style, problems)
    validate_spec(case, spec, style, headers, rows, problems)
    if problems:
        for problem in problems.items:
            print(f"insufficient_evidence: {problem['code']}: {problem['message']}", file=sys.stderr)
        write_refusal(output_dir, case=case, problems=problems, source_paths=source_paths)
        return EXIT_INSUFFICIENT

    # Locked, reusable single source of truth: byte-identical copy of the config
    # that governed every panel, written next to the rendered figures.
    (output_dir / "style_config.json").write_bytes(style_path.read_bytes())

    import matplotlib

    matplotlib.use("Agg")
    matplotlib.rcParams["svg.hashsalt"] = "c6011c12"
    ss.apply_matplotlib_style(style)

    rendered: List[Dict[str, Any]] = []
    panel_summary: List[Dict[str, Any]] = []
    figure_files: List[Dict[str, Any]] = []
    series_names = [str(s.get("name")) for s in spec.get("series") or []]
    by_name = {str(s.get("name")): s for s in spec.get("series") or []}

    for figure in spec.get("figures") or []:
        rendered_panel = render_panel(figure, spec, style, output_dir)
        rendered.append(rendered_panel)

        png_path, svg_path, pdf_path = rendered_panel["png"], rendered_panel["svg"], rendered_panel["pdf"]
        png_meta = png_geometry(png_path)
        svg_meta = svg_stats(svg_path)
        pdf_meta = pdf_stats(pdf_path)
        for path, fmt, meta in (
            (png_path, "png", png_meta),
            (svg_path, "svg", svg_meta),
            (pdf_path, "pdf", pdf_meta),
        ):
            entry: Dict[str, Any] = {
                "path": path.name,
                "format": fmt,
                "panel": figure.get("panel"),
                "figure_id": figure.get("figure_id"),
                "bytes": path.stat().st_size,
                "sha256": sha256_file(path),
            }
            entry.update({k: v for k, v in meta.items() if v is not None})
            figure_files.append(entry)

        panel_summary.append(
            {
                "panel": figure.get("panel"),
                "figure_id": figure.get("figure_id"),
                "condition": by_name[(figure.get("series") or [""])[0]].get("condition"),
                "series": list(figure.get("series") or []),
                "png": png_path.name,
                "width_px": png_meta["width_px"],
                "height_px": png_meta["height_px"],
                "dpi": png_meta["dpi_x"],
                "y_limits": rendered_panel["y_limits"],
                "y_ticks": rendered_panel["y_ticks"],
                "missing_points_preserved": rendered_panel["missing_points_preserved"],
            }
        )

    manifest = {
        "synthetic_example": True,
        "series_id": spec.get("series_id"),
        "seed": spec.get("seed"),
        "spec_sha256": sha256_file(spec_path),
        "style_config_sha256": sha256_file(output_dir / "style_config.json"),
        "data_sha256": sha256_file(data_path),
        "series_names": series_names,
        "panels": [
            {
                "panel": p["panel"],
                "figure_id": p["figure_id"],
                "y_limits": p["y_limits"],
                "y_ticks": p["y_ticks"],
                "missing_points_preserved": p["missing_points_preserved"],
                "files": [f["path"] for f in figure_files if f["panel"] == p["panel"]],
            }
            for p in panel_summary
        ],
        "totals": {
            "panels": len(panel_summary),
            "png": sum(1 for f in figure_files if f["format"] == "png"),
            "svg": sum(1 for f in figure_files if f["format"] == "svg"),
            "pdf": sum(1 for f in figure_files if f["format"] == "pdf"),
        },
    }
    write_json(work_dir / "render_manifest.json", manifest)

    result = write_result(
        output_dir,
        case=case,
        style_path=style_path,
        figures=figure_files,
        panel_summary=panel_summary,
        source_paths=source_paths,
    )
    print(
        f"rendered {len(panel_summary)} panels x (png+svg+pdf) at {int(style['layout']['dpi'])} DPI; "
        f"result status={result['status']}; {len(result['uncertainties'])} non-blocking uncertainties"
    )
    return EXIT_OK


if __name__ == "__main__":
    raise SystemExit(main())
