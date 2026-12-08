#!/usr/bin/env python3
"""Deterministic publication-figure generator for the "规范导出与文件检查" case class.

The generator is contract-first and data-driven:

  1. It reads the case ``case.json`` / ``output_contract`` to discover output
     filenames, physical width/height, DPI, required formats, minimum font size
     and the required ``result.json`` fields (any field name it does not know is
     still emitted, never silently dropped).
  2. It reads the tabular input (CSV/TSV) and *resolves the schema at runtime*:
     inverse-temperature, temperature (degC or K), rate-constant and SD columns
     are detected by name heuristics or by an explicit column map supplied in the
     case JSON.  Column names, temperature grids, axis ranges and output
     directories from a previous case are never hard-coded.
  3. It computes OLS and inverse-variance WLS Arrhenius fits (Ea +/- SE, ln A,
     R^2, chi2_nu, Delta Ea) with first-order error propagation
     sigma_{ln k} ~ sigma_k / k and draws every annotation from the data.
  4. It exports an exact-physical-size figure set: opaque 24-bit RGB PNG at the
     contract DPI with pHYs metadata, vector PDF with embedded Type 42 TrueType
     fonts (never Type 3) and vector SVG with editable <text> elements.
  5. It mechanically re-measures the files it just wrote, audits text
     overlap / clipping / legend-over-marker collisions on the real matplotlib
     layout, optionally invokes the sibling ``export_audit.py`` preflight and
     writes ``result.json`` (real SHA-256 digests, measured sizes, fit results,
     uncertainties) plus ``export_qa_report.md``.

If the input cannot support an honest figure (no recognisable rate/temperature
columns, fewer than 3 usable points, zero x-variance) the generator writes
``status = "insufficient_evidence"`` with the detected columns and the exact
missing roles instead of fabricating a figure.

Exit codes: 0 = ran (non-blocking by default, even for insufficient evidence),
1 = --strict and a hard verification failure, 3 = --strict and insufficient
evidence.
"""

from __future__ import annotations

import argparse
import ast
import csv
import hashlib
import io
import json
import math
import re
import subprocess
import sys
import tempfile
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Dict, List, Optional, Sequence, Tuple

try:
    import matplotlib

    matplotlib.use("Agg")
    import matplotlib.pyplot as plt  # noqa: E402
    import numpy as np  # noqa: E402
    from matplotlib.font_manager import FontProperties  # noqa: E402
    from matplotlib.lines import Line2D  # noqa: E402
    from matplotlib.textpath import TextPath  # noqa: E402
    from matplotlib.ticker import MaxNLocator  # noqa: E402

    RENDER_ENGINE_AVAILABLE = True
    RENDER_ENGINE_ERROR = ""
except Exception as _render_engine_exc:  # pragma: no cover - minimal environments
    RENDER_ENGINE_AVAILABLE = False
    RENDER_ENGINE_ERROR = f"{type(_render_engine_exc).__name__}: {_render_engine_exc}"
    plt = None  # type: ignore[assignment]
    np = None  # type: ignore[assignment]
    FontProperties = None  # type: ignore[assignment]
    Line2D = None  # type: ignore[assignment]
    TextPath = None  # type: ignore[assignment]
    MaxNLocator = None  # type: ignore[assignment]
    matplotlib = None  # type: ignore[assignment]

try:  # Pillow ships with matplotlib, but degrade gracefully if it is absent.
    from PIL import Image

    HAS_PIL = True
except Exception:  # pragma: no cover - exotic minimal environments
    HAS_PIL = False

MM_PER_INCH = 25.4
R_GAS_J_MOL_K = 8.314462618  # CODATA 2018 exact molar gas constant

DEFAULT_WIDTH_MM = 89.0
DEFAULT_MAX_HEIGHT_MM = 247.0
DEFAULT_DPI = 600
DEFAULT_MIN_FONT_PT = 8.5

OKABE_ITO = ["#0072B2", "#D55E00", "#009E73", "#CC79A7", "#E69F00", "#56B4E9"]
# Error bars use a darker ink of the same hue so caps never merge with the
# marker edge; this matters most for the hollow square (index 1, orange).
CAP_INK = ["#002A44", "#3B1800", "#003B2B", "#5A2440", "#4D3300", "#003D5C"]
MARKERS = ["o", "s", "^", "D", "v", "P"]
LINESTYLES = ["-", "--", "-.", ":"]
SHORT_LABELS = {
    "reference": "Ref",
    "optimized": "Opt",
    "standard": "Std",
    "control": "Ctrl",
    "blank": "Blank",
    "catalyst": "Cat",
    "sample": "Smp",
}
LABEL_WORDS = {
    "ref": "Reference",
    "reference": "Reference",
    "opt": "Optimized",
    "optimized": "Optimized",
    "std": "Standard",
    "blank": "Blank",
    "ctrl": "Control",
    "control": "Control",
    "cat": "Catalyst",
    "catalyst": "Catalyst",
    "exp": "Experimental",
    "sim": "Simulated",
}

FIGURE_EXT = {".png": "png", ".pdf": "pdf", ".svg": "svg", ".tif": "tiff", ".tiff": "tiff", ".eps": "eps"}
SUPPORTED_FORMATS = ("png", "pdf", "svg", "tiff", "eps")

WIDTH_KEYS = ("target_width_mm", "width_mm", "column_width_mm", "single_column_mm",
              "single_column_width_mm", "figure_width_mm")
HEIGHT_KEYS = ("target_height_mm", "height_mm", "figure_height_mm")
MAX_HEIGHT_KEYS = ("max_height_mm", "maximum_height_mm", "max_height")
DPI_KEYS = ("raster_dpi_min", "min_raster_dpi", "target_dpi", "min_dpi", "dpi")
FONT_KEYS = ("min_final_font_pt", "min_font_pt", "min_font_size_pt", "minimum_font_pt")
FORMAT_KEYS = ("required_formats", "export_formats", "output_formats", "formats")
REQUIRED_FILES_KEYS = ("required_files", "required_outputs", "output_files")
RESULT_FIELDS_KEYS = ("result_json_fields", "required_result_fields", "result_fields", "result_schema")
INPUT_KEYS = ("input_csv", "csv_path", "data_file", "data_csv", "kinetics_csv")
DRAFT_KEYS = ("draft_script", "draft_path", "draft")
COLUMN_MAP_KEYS = ("column_map", "column_mapping", "csv_columns", "data_columns",
                   "field_map", "input_columns", "columns")
SERIES_LABEL_KEYS = ("series_labels", "series_names", "legend_labels", "labels")
JOURNAL_KEYS = ("journal", "journal_name", "preset")


# --------------------------------------------------------------------------- #
# Small utilities
# --------------------------------------------------------------------------- #


def sha256_file(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for chunk in iter(lambda: handle.read(65536), b""):
            digest.update(chunk)
    return digest.hexdigest()


def read_json(path: Path) -> Any:
    return json.loads(path.read_text(encoding="utf-8-sig"))


def as_float(value: Any) -> Optional[float]:
    if isinstance(value, bool):
        return None
    if isinstance(value, (int, float)):
        return float(value)
    if isinstance(value, str):
        match = re.search(r"[-+]?\d*\.?\d+(?:[eE][-+]?\d+)?", value)
        if match:
            return float(match.group(0))
    return None


def deep_find(obj: Any, keys: Sequence[str]) -> Any:
    """Breadth-first search for the first scalar value under any of ``keys``."""
    wanted = {key.lower() for key in keys}
    queue: List[Any] = [obj]
    while queue:
        current = queue.pop(0)
        if isinstance(current, dict):
            for key, value in current.items():
                if str(key).lower() in wanted and not isinstance(value, (dict, list)):
                    if value is not None:
                        return value
            queue.extend(value for value in current.values() if isinstance(value, (dict, list)))
        elif isinstance(current, list):
            queue.extend(value for value in current if isinstance(value, (dict, list)))
    return None


def deep_find_list(obj: Any, keys: Sequence[str]) -> List[str]:
    wanted = {key.lower() for key in keys}
    queue: List[Any] = [obj]
    while queue:
        current = queue.pop(0)
        if isinstance(current, dict):
            for key, value in current.items():
                if str(key).lower() in wanted:
                    if isinstance(value, list):
                        return [str(item) for item in value if isinstance(item, (str, int, float))]
                    if isinstance(value, str):
                        return [value]
            queue.extend(value for value in current.values() if isinstance(value, (dict, list)))
        elif isinstance(current, list):
            queue.extend(value for value in current if isinstance(value, (dict, list)))
    return []


def deep_find_dicts(obj: Any, keys: Sequence[str]) -> List[Dict[str, Any]]:
    wanted = {key.lower() for key in keys}
    found: List[Dict[str, Any]] = []
    stack: List[Any] = [obj]
    while stack:
        current = stack.pop()
        if isinstance(current, dict):
            for key, value in current.items():
                if str(key).lower() in wanted and isinstance(value, dict):
                    found.append(value)
                if isinstance(value, (dict, list)):
                    stack.append(value)
        elif isinstance(current, list):
            stack.extend(item for item in current if isinstance(item, (dict, list)))
    return found


def _dedupe(seq: Sequence[str]) -> List[str]:
    seen, out = set(), []
    for item in seq:
        if item not in seen:
            seen.add(item)
            out.append(item)
    return out


def _norm(name: str) -> str:
    return re.sub(r"[^a-z0-9]+", "_", str(name).strip().lower()).strip("_")


def _tokens(name: str) -> List[str]:
    return [tok for tok in re.split(r"[^0-9a-z]+", str(name).lower()) if tok]


def fmt(value: float, digits: int = 2) -> str:
    return f"{value:.{digits}f}"


def _signed(value: float, digits: int = 1) -> str:
    """Signed number with a typographic minus, matching the axis tick glyphs."""
    return f"{value:+.{digits}f}".replace("-", "−")


def format_r2(value: float) -> str:
    """Print R^2 with enough digits that 0.9999999 is never rounded to 1.00000."""
    if value is None or not math.isfinite(float(value)):
        return "n/a"
    value = float(value)
    if value >= 0.9999995:
        return f"{value:.9f}"
    if value >= 0.9995:
        return f"{value:.6f}"
    return f"{value:.4f}"


_HOST_PATH_RE = re.compile(r"(?<![\w/])/(?:Users|home|tmp|var/folders|private/var)/[^\s\"'`,;:)]+")


def _scrub_text(text: str) -> str:
    """Keep recorded provenance portable: host paths become basenames or /app paths."""
    if not text:
        return text

    def replace(match: re.Match) -> str:
        token = match.group(0)
        name = Path(token).name or "file"
        return f"/app/work/{name}" if token.startswith(("/tmp", "/var", "/private")) else name

    return _HOST_PATH_RE.sub(replace, str(text))


def _scrub_payload(value: Any) -> Any:
    if isinstance(value, str):
        return _scrub_text(value)
    if isinstance(value, list):
        return [_scrub_payload(item) for item in value]
    if isinstance(value, dict):
        return {key: _scrub_payload(item) for key, item in value.items()}
    return value


def dpi_consistency(contract: "Contract", measured: Dict[str, Any]) -> Dict[str, Any]:
    """Separate the requested DPI from the physically encoded PNG value."""
    png = measured.get("png") or {}
    actual = png.get("dpi")
    pixels = png.get("pixels")
    ppm = int(round(contract.dpi / 0.0254))
    encoded = ppm * 0.0254
    block: Dict[str, Any] = {
        "requested_dpi": contract.dpi,
        "measured_png_dpi": actual,
        "png_pixels": pixels,
        "png_phys_px_per_metre": ppm,
        "note": (
            f"PNG pHYs stores integer pixels per metre: {contract.dpi} DPI / 0.0254 = "
            f"{contract.dpi / 0.0254:.4f} px/m, written as {ppm} px/m = {encoded:.4f} DPI. "
            "The figure is rendered at the requested DPI; the 0.0012 DPI offset is the "
            "integer pHYs encoding, not a size error."
        ),
        "pixel_rounding_note": (
            f"{contract.width_mm:g} mm x {contract.dpi} DPI = "
            f"{contract.width_mm / MM_PER_INCH * contract.dpi:.2f} px, stored as "
            f"{pixels[0] if pixels else 'n/a'} px by rounding to whole pixels; PDF and SVG keep "
            "the exact vector size."
        ),
    }
    return block


# --------------------------------------------------------------------------- #
# Contract extraction
# --------------------------------------------------------------------------- #


@dataclass
class Contract:
    case_path: Optional[Path] = None
    output_dir: Optional[Path] = None
    prefix: str = ""
    width_mm: float = DEFAULT_WIDTH_MM
    height_mm: float = 84.5
    max_height_mm: float = DEFAULT_MAX_HEIGHT_MM
    dpi: int = DEFAULT_DPI
    min_font_pt: float = DEFAULT_MIN_FONT_PT
    formats: List[str] = field(default_factory=lambda: ["png", "pdf", "svg"])
    required_files: List[str] = field(default_factory=list)
    result_fields: List[str] = field(default_factory=list)
    column_map: Dict[str, Any] = field(default_factory=dict)
    series_labels: Dict[str, str] = field(default_factory=dict)
    input_csv: Optional[Path] = None
    draft_path: Optional[Path] = None
    journal: Optional[str] = None
    notes: List[str] = field(default_factory=list)

    def describe(self) -> Dict[str, Any]:
        return {
            "case_json": Path(self.case_path).name if self.case_path else None,
            "output_dir": "/app/output",
            "figure_prefix": self.prefix,
            "width_mm": round(self.width_mm, 3),
            "height_mm": round(self.height_mm, 3),
            "max_height_mm": round(self.max_height_mm, 3),
            "dpi": self.dpi,
            "min_font_pt": round(self.min_font_pt, 2),
            "formats": list(self.formats),
            "required_files": list(self.required_files),
            "required_result_fields": list(self.result_fields),
            "journal_preset": self.journal,
            "input_csv": Path(self.input_csv).name if self.input_csv else None,
            "draft_script": Path(self.draft_path).name if self.draft_path else None,
            "path_hygiene": "portable basenames; host absolute paths are never recorded",
            "resolution_notes": list(self.notes),
        }


def _resolve_input(case: Any, case_dir: Path) -> Tuple[Optional[Path], Optional[Path]]:
    """Return (csv_path, draft_path) discovered from the case JSON."""
    csv_path: Optional[Path] = None
    draft_path: Optional[Path] = None
    explicit_csv = deep_find(case, INPUT_KEYS)
    explicit_draft = deep_find(case, DRAFT_KEYS)
    input_files = deep_find_list(case, ("input_files", "inputs", "files"))
    candidates: List[Path] = []
    for item in input_files:
        candidate = Path(item)
        if not candidate.is_absolute():
            candidate = case_dir / candidate
        candidates.append(candidate)
    if explicit_csv:
        candidate = Path(str(explicit_csv))
        candidates.insert(0, candidate if candidate.is_absolute() else case_dir / candidate)
    for candidate in candidates:
        suffix = candidate.suffix.lower()
        if suffix in (".csv", ".tsv", ".txt") and csv_path is None and candidate.is_file():
            csv_path = candidate
        elif suffix == ".py" and draft_path is None and candidate.is_file():
            draft_path = candidate
    if draft_path is None:
        for candidate in candidates:
            if candidate.suffix.lower() == ".py" and candidate.is_file() and "draft" in candidate.name.lower():
                draft_path = candidate
    if explicit_draft:
        candidate = Path(str(explicit_draft))
        candidate = candidate if candidate.is_absolute() else case_dir / candidate
        if candidate.is_file():
            draft_path = candidate
    return csv_path, draft_path


def contract_from_case(case: Any, case_path: Optional[Path]) -> Contract:
    contract = Contract(case_path=case_path)
    case_dir = case_path.parent if case_path else Path.cwd()

    width = as_float(deep_find(case, WIDTH_KEYS))
    if width and width > 10:
        contract.width_mm = width
        contract.notes.append(f"width_mm={width:g} read from case/output_contract")
    else:
        contract.notes.append(f"width_mm defaulted to {DEFAULT_WIDTH_MM:g} mm (Nature single column)")

    max_height = as_float(deep_find(case, MAX_HEIGHT_KEYS)) or DEFAULT_MAX_HEIGHT_MM
    contract.max_height_mm = max_height
    height = as_float(deep_find(case, HEIGHT_KEYS))
    if height and height > 10:
        contract.height_mm = min(height, max_height)
        contract.notes.append(f"height_mm={contract.height_mm:g} read from case/output_contract")
    else:
        contract.height_mm = round(min(max_height, contract.width_mm * 0.95), 1)
        contract.notes.append(
            f"height_mm={contract.height_mm:g} derived as min(max_height_mm, 0.95 * width_mm)"
        )

    dpi = as_float(deep_find(case, DPI_KEYS))
    if dpi:
        contract.dpi = int(round(dpi))
        contract.notes.append(f"dpi={contract.dpi} read from case/output_contract")
    else:
        contract.notes.append(f"dpi defaulted to {DEFAULT_DPI}")

    font = as_float(deep_find(case, FONT_KEYS))
    if font:
        contract.min_font_pt = max(DEFAULT_MIN_FONT_PT, min(12.0, font))
        contract.notes.append(
            f"min_font_pt=max({DEFAULT_MIN_FONT_PT:g}, case {font:g}) -> {contract.min_font_pt:g}"
        )
    else:
        contract.notes.append(f"min_font_pt defaulted to {DEFAULT_MIN_FONT_PT:g}")

    journal = deep_find(case, JOURNAL_KEYS)
    if isinstance(journal, str):
        lowered = journal.lower()
        for preset in ("nature", "science", "cell", "ieee", "pnas", "generic"):
            if preset in lowered:
                contract.journal = preset
                break

    required = deep_find_list(case, REQUIRED_FILES_KEYS)
    contract.required_files = required
    stems, formats = [], []
    for item in required:
        suffix = Path(item).suffix.lower()
        if suffix in FIGURE_EXT:
            formats.append(FIGURE_EXT[suffix])
            stems.append(Path(item).stem)
    if formats:
        contract.formats = _dedupe(formats)
        contract.prefix = stems[0] if len(set(stems)) == 1 else stems[0]
        contract.notes.append(f"formats/prefix read from required_files: {contract.formats} / {contract.prefix}")
    else:
        format_strings = [str(item).lower() for item in deep_find_list(case, FORMAT_KEYS)]
        blob = " ".join(format_strings)
        if blob:
            detected = []
            if "png" in blob:
                detected.append("png")
            if "pdf" in blob:
                detected.append("pdf")
            if "svg" in blob:
                detected.append("svg")
            if "tif" in blob:
                detected.append("tiff")
            if "eps" in blob:
                detected.append("eps")
            contract.formats = _dedupe(detected) or ["png", "pdf", "svg"]
        contract.prefix = f"figure_{contract.width_mm:g}mm"
        contract.notes.append(f"formats defaulted to {contract.formats}; prefix={contract.prefix}")

    contract.result_fields = deep_find_list(case, RESULT_FIELDS_KEYS)

    maps = deep_find_dicts(case, COLUMN_MAP_KEYS)
    merged: Dict[str, Any] = {}
    for mapping in maps:
        merged.update(mapping)
    contract.column_map = merged
    if merged:
        contract.notes.append(f"explicit column map keys: {sorted(str(k) for k in merged)}")

    label_obj = deep_find(case, SERIES_LABEL_KEYS)
    if isinstance(label_obj, dict):
        contract.series_labels = {str(k): str(v) for k, v in label_obj.items()}
    elif isinstance(label_obj, list):
        contract.series_labels = {str(i): str(v) for i, v in enumerate(label_obj)}
    if contract.series_labels:
        contract.notes.append(f"series labels supplied by case: {contract.series_labels}")

    contract.input_csv, contract.draft_path = _resolve_input(case, case_dir)
    return contract


# --------------------------------------------------------------------------- #
# CSV loading and runtime schema resolution
# --------------------------------------------------------------------------- #


@dataclass
class SeriesSpec:
    column: str
    label: str
    sd_column: Optional[str] = None


@dataclass
class Schema:
    inv_column: Optional[str] = None
    temp_c_column: Optional[str] = None
    temp_k_column: Optional[str] = None
    series: List[SeriesSpec] = field(default_factory=list)
    notes: List[str] = field(default_factory=list)
    problems: List[str] = field(default_factory=list)


SD_TOKENS = {
    "sd", "std", "stdev", "stddev", "sdv", "se", "sem", "err", "errs", "error", "errors",
    "stderr", "stderror", "sderr", "sigma", "unc", "uncert", "uncertainty", "uncertainties",
    "pm", "ci", "ci95", "rsd",
}
INDEX_TOKENS = {"index", "idx", "row", "id", "no", "num", "sample", "sampleid", "run", "replicate"}
UNIT_TAIL_TOKENS = {"s", "sec", "min", "h", "hr", "m", "1", "inv", "per", "k", "c"}
INV_ROLES = {"inv_t", "inv_t_1000", "inv_t_1000_k", "inverse_temperature", "inv_temperature",
             "x", "x_column", "xcol", "reciprocal_temperature", "1000_over_t", "1000_t"}
TEMPC_ROLES = {"temp_c", "temperature_c", "temperature", "temp", "t_c", "temp_degc",
               "temperature_degc", "tc", "temperature_celsius"}
TEMPK_ROLES = {"temp_k", "temperature_k", "t_k", "tk", "temp_kelvin"}
RATE_ROLES = {"rate", "rates", "rate_column", "rate_columns", "k", "kobs", "series"}
SD_ROLES = {"sd", "sds", "sd_column", "sd_columns", "sigma", "uncertainty", "uncertainties"}


def _is_sd_name(name: str) -> bool:
    tokens = _tokens(name)
    if any(token in SD_TOKENS for token in tokens):
        return True
    normalized = _norm(name)
    return any(
        normalized.endswith("_" + token) or normalized.startswith(token + "_")
        for token in ("sd", "std", "stdev", "stddev", "se", "sem", "err", "error", "stderr",
                      "sderr", "sigma", "unc")
    )


def _is_inv_name(name: str) -> bool:
    tokens = _tokens(name)
    normalized = _norm(name)
    compact = normalized.replace("_", "")
    if "invt" in compact or "inversetemperature" in compact or "reciprocal" in compact:
        return True
    if "inv" in tokens and ({"t", "temp", "temperature", "t1000"} & set(tokens)):
        return True
    if "reciprocal" in tokens:
        return True
    if ("1000" in tokens or "1000" in compact) and (
        {"t", "temp", "temperature"} & set(tokens) or compact.endswith("t")
    ):
        return True
    return normalized in INV_ROLES


def _is_temp_name(name: str) -> bool:
    tokens = _tokens(name)
    if "temp" in tokens or "temperature" in tokens:
        return True
    return bool(tokens) and tokens[0] == "t" and len(tokens) <= 2


def _temp_is_kelvin(name: str) -> Optional[bool]:
    tokens = _tokens(name)
    normalized = _norm(name)
    if {"k", "kelvin", "degk", "deg_k"} & set(tokens):
        return True
    if {"c", "degc", "celsius", "deg_c"} & set(tokens):
        return False
    if normalized.endswith("_k"):
        return True
    if normalized.endswith("_c"):
        return False
    return None


def _is_rate_name(name: str) -> bool:
    if _is_sd_name(name) or _is_inv_name(name) or _is_temp_name(name):
        return False
    tokens = _tokens(name)
    if not tokens:
        return False
    normalized = _norm(name)
    if tokens[0] == "k":
        return True
    if re.fullmatch(r"k[0-9]+", normalized):
        return True
    if normalized.startswith("k_"):
        return True
    if "rate" in tokens or "kobs" in tokens or "k_obs" in normalized or "constant" in tokens:
        return True
    return False


def _strip_sd(name: str) -> str:
    tokens = [token for token in _tokens(name) if token not in SD_TOKENS]
    return "_".join(tokens)


def _series_label(column: str) -> str:
    tokens = _tokens(column)
    if tokens and tokens[0] == "k":
        tokens = tokens[1:]
    while tokens and tokens[-1] in UNIT_TAIL_TOKENS:
        tokens.pop()
    if not tokens:
        return str(column)
    if len(tokens) == 1 and "_" not in column:
        return str(column)
    return " ".join(LABEL_WORDS.get(token, token.capitalize()) for token in tokens)


def _short_label(label: str) -> str:
    key = label.strip().lower()
    if key in SHORT_LABELS:
        return SHORT_LABELS[key]
    first = label.split()[0] if label.split() else label
    return first[:4]


def _pair_sd(rate: str, sd_columns: Sequence[str]) -> Optional[str]:
    base = _norm(rate)
    best: Optional[str] = None
    best_score = 0
    for sd in sd_columns:
        stripped = _strip_sd(sd)
        if not stripped:
            continue
        if stripped == base:
            score = 1000
        elif base.startswith(stripped):
            score = 800 + len(stripped)
        elif stripped.startswith(base):
            score = 700 + len(base)
        else:
            common = 0
            for left, right in zip(stripped, base):
                if left != right:
                    break
                common += 1
            score = common * 5 if common >= 4 else 0
        if score > best_score:
            best_score, best = score, sd
    return best if best_score > 0 else None


def _apply_explicit_map(
    mapping: Dict[str, Any], fieldnames: Sequence[str]
) -> Tuple[Optional[str], Optional[str], Optional[str], Dict[str, Dict[str, str]]]:
    by_lower = {str(name).lower(): str(name) for name in fieldnames}
    inv: Optional[str] = None
    temp_c: Optional[str] = None
    temp_k: Optional[str] = None
    series: Dict[str, Dict[str, str]] = {}

    def lookup(value: str) -> Optional[str]:
        return by_lower.get(str(value).lower()) or (str(value) if str(value) in fieldnames else None)

    for key, value in mapping.items():
        role = _norm(key)
        if isinstance(value, str):
            column = lookup(value)
            if column is None:
                # column -> role direction, e.g. {"k_measurement": "rate"}
                value_role = _norm(value)
                column = lookup(str(key))
                role = value_role
            if column is None:
                continue
            if role in INV_ROLES:
                inv = column
            elif role in TEMPC_ROLES:
                temp_c = column
            elif role in TEMPK_ROLES:
                temp_k = column
            elif role in RATE_ROLES:
                series.setdefault(column, {})
            elif role in SD_ROLES:
                for existing in series.values():
                    existing.setdefault("sd", column)
        elif isinstance(value, dict):
            column_raw = value.get("column") or value.get("name") or value.get("col")
            if not isinstance(column_raw, str):
                continue
            column = lookup(column_raw)
            if column is None:
                continue
            entry = series.setdefault(column, {})
            sd = value.get("sd") or value.get("std") or value.get("error") or value.get("uncertainty")
            if isinstance(sd, str):
                resolved = lookup(sd)
                if resolved:
                    entry["sd"] = resolved
            label = value.get("label") or value.get("legend") or value.get("display_name")
            if isinstance(label, str):
                entry["label"] = label
    return inv, temp_c, temp_k, series


def resolve_schema(
    fieldnames: Sequence[str], contract: Contract
) -> Schema:
    schema = Schema()
    explicit_inv, explicit_c, explicit_k, explicit_series = _apply_explicit_map(
        contract.column_map, fieldnames
    )
    schema.inv_column = explicit_inv
    schema.temp_c_column = explicit_c
    schema.temp_k_column = explicit_k

    sd_columns: List[str] = []
    rate_columns: List[str] = []
    for name in fieldnames:
        normalized = _norm(name)
        if not normalized or normalized in INDEX_TOKENS:
            continue
        if _is_sd_name(name):
            sd_columns.append(name)
            continue
        if name in explicit_series:
            if name not in rate_columns:
                rate_columns.append(name)
            continue
        if name in (schema.inv_column, schema.temp_c_column, schema.temp_k_column):
            continue
        if _is_inv_name(name):
            schema.inv_column = schema.inv_column or name
            continue
        if _is_temp_name(name):
            kelvin = _temp_is_kelvin(name)
            if kelvin is True and schema.temp_k_column is None:
                schema.temp_k_column = name
            elif kelvin is False and schema.temp_c_column is None:
                schema.temp_c_column = name
            elif schema.temp_c_column is None and schema.temp_k_column is None:
                schema.temp_c_column = name
            continue
        if _is_rate_name(name) and name not in rate_columns:
            rate_columns.append(name)

    for column in explicit_series:
        if column not in rate_columns and column in fieldnames:
            rate_columns.append(column)

    for column in rate_columns:
        sd_column = explicit_series.get(column, {}).get("sd") or _pair_sd(column, sd_columns)
        label = explicit_series.get(column, {}).get("label") or contract.series_labels.get(column)
        if not label and contract.series_labels:
            keys = list(contract.series_labels)
            if column in contract.series_labels:
                label = contract.series_labels[column]
            elif len(rate_columns) == len(keys) and column in rate_columns:
                label = contract.series_labels[keys[rate_columns.index(column)]]
        schema.series.append(
            SeriesSpec(column=column, label=label or _series_label(column), sd_column=sd_column)
        )

    if sd_columns:
        used = {spec.sd_column for spec in schema.series if spec.sd_column}
        leftovers = [col for col in sd_columns if col not in used]
        if leftovers:
            schema.notes.append(f"SD columns not paired to a rate column: {leftovers}")

    if not schema.series:
        schema.problems.append(
            "no rate-constant column detected (looked for names starting with 'k', "
            "containing 'rate'/'kobs', excluding SD/temperature/inverse-temperature columns)"
        )
    if not schema.inv_column and not schema.temp_c_column and not schema.temp_k_column:
        schema.problems.append(
            "no inverse-temperature or temperature column detected (looked for 'inv_T', "
            "'1000/T', 'temp_C', 'T_K', ...)"
        )
    if schema.temp_c_column and schema.temp_k_column:
        schema.notes.append(
            f"both Celsius ({schema.temp_c_column}) and Kelvin ({schema.temp_k_column}) columns present; "
            f"using {schema.temp_c_column} for the secondary axis after unit check"
        )
    return schema


def load_table(path: Path) -> Tuple[List[str], List[Dict[str, str]], List[str]]:
    raw = path.read_bytes()
    text = None
    for encoding in ("utf-8-sig", "utf-8", "latin-1"):
        try:
            text = raw.decode(encoding)
            break
        except UnicodeDecodeError:
            continue
    if text is None:
        raise ValueError(f"Could not decode {path} as UTF-8/Latin-1")

    first_line = text.splitlines()[0] if text.splitlines() else ""
    delimiter = ","
    for candidate in (",", ";", "\t", "|"):
        if first_line.count(candidate) > first_line.count(delimiter):
            delimiter = candidate
    rows = list(csv.DictReader(io.StringIO(text), delimiter=delimiter))
    if not rows:
        raise ValueError(f"No data rows in {path}")
    fieldnames = list(rows[0].keys())
    notes = [f"csv delimiter={delimiter!r}, rows={len(rows)}"]
    return fieldnames, rows, notes


def _numeric_column(rows: Sequence[Dict[str, str]], column: str) -> Tuple[np.ndarray, int]:
    values: List[float] = []
    bad = 0
    for row in rows:
        raw = row.get(column, "")
        value = as_float(raw)
        if value is None or not math.isfinite(value):
            bad += 1
            values.append(float("nan"))
        else:
            values.append(float(value))
    return np.asarray(values, dtype=float), bad


# --------------------------------------------------------------------------- #
# Arrhenius fitting
# --------------------------------------------------------------------------- #


def fit_arrhenius(x: np.ndarray, k: np.ndarray, sd: Optional[np.ndarray]) -> Dict[str, Any]:
    """OLS and inverse-variance WLS fit of ln(k) = ln(A) - (Ea/R) * (1000/T)."""
    n = int(x.size)
    dof = n - 2
    y = np.log(k)
    use_sd = sd is not None and np.all(np.isfinite(sd)) and np.all(sd > 0)
    sigma_y = (sd / k) if use_sd else None

    x_mean = float(np.mean(x))
    y_mean = float(np.mean(y))
    sxx = float(np.sum((x - x_mean) ** 2))
    if sxx <= 0:
        raise ValueError("zero variance in the inverse-temperature column; a slope cannot be estimated")
    sxy = float(np.sum((x - x_mean) * (y - y_mean)))
    slope_ols = sxy / sxx
    intercept_ols = y_mean - slope_ols * x_mean
    residuals = y - (slope_ols * x + intercept_ols)
    rss = float(np.sum(residuals**2))
    tss = float(np.sum((y - y_mean) ** 2))
    r2_ols = 1.0 - rss / tss if tss > 0 else float("nan")
    s2 = rss / dof if dof > 0 else float("nan")
    se_slope_ols = math.sqrt(s2 / sxx) if dof > 0 else float("nan")
    se_intercept_ols = (
        math.sqrt(s2 * (1.0 / n + x_mean**2 / sxx)) if dof > 0 else float("nan")
    )

    ols = {
        "slope_K_per_1000": float(slope_ols),
        "slope_se": float(se_slope_ols),
        "intercept_ln_A": float(intercept_ols),
        "intercept_se": float(se_intercept_ols),
        "pre_exponential_A_per_s": float(math.exp(intercept_ols)),
        "Ea_kJ_mol": float(-slope_ols * R_GAS_J_MOL_K),
        "Ea_se_kJ_mol": float(se_slope_ols * R_GAS_J_MOL_K),
        "R2": float(r2_ols),
        "rss": float(rss),
        "residual_sd_ln_k": float(math.sqrt(s2)) if dof > 0 else float("nan"),
    }

    wls: Optional[Dict[str, Any]] = None
    if use_sd:
        weights = 1.0 / sigma_y**2
        w_sum = float(np.sum(weights))
        x_w = float(np.sum(weights * x) / w_sum)
        y_w = float(np.sum(weights * y) / w_sum)
        sxx_w = float(np.sum(weights * (x - x_w) ** 2))
        sxy_w = float(np.sum(weights * (x - x_w) * (y - y_w)))
        slope_wls = sxy_w / sxx_w
        intercept_wls = y_w - slope_wls * x_w
        chi2 = float(np.sum(weights * (y - (slope_wls * x + intercept_wls)) ** 2))
        chi2_red = chi2 / dof if dof > 0 else float("nan")
        tss_w = float(np.sum(weights * (y - y_w) ** 2))
        r2_wls = 1.0 - chi2 / tss_w if tss_w > 0 else float("nan")
        se_slope_prop = math.sqrt(1.0 / sxx_w)
        se_intercept_prop = math.sqrt(1.0 / w_sum + x_w**2 / sxx_w)
        se_slope_res = se_slope_prop * math.sqrt(chi2_red) if dof > 0 else float("nan")
        wls = {
            "slope_K_per_1000": float(slope_wls),
            "slope_se_propagated": float(se_slope_prop),
            "slope_se_residual_scaled": float(se_slope_res),
            "intercept_ln_A": float(intercept_wls),
            "intercept_se_propagated": float(se_intercept_prop),
            "pre_exponential_A_per_s": float(math.exp(intercept_wls)),
            "Ea_kJ_mol": float(-slope_wls * R_GAS_J_MOL_K),
            "Ea_se_propagated_kJ_mol": float(se_slope_prop * R_GAS_J_MOL_K),
            "Ea_se_residual_scaled_kJ_mol": float(se_slope_res * R_GAS_J_MOL_K),
            "R2_weighted": float(r2_wls),
            "chi2": float(chi2),
            "chi2_reduced": float(chi2_red),
        }

    return {
        "n_points": n,
        "dof": dof,
        "ln_k": [float(value) for value in y],
        "sigma_ln_k": [float(value) for value in sigma_y] if sigma_y is not None else None,
        "mean_relative_sd_pct": float(np.mean(sigma_y) * 100.0) if sigma_y is not None else None,
        "ols": ols,
        "wls": wls,
    }


def method_of(fit: Dict[str, Any]) -> str:
    return "wls" if fit.get("wls") else "ols"


def ea_of(fit: Dict[str, Any], method: str) -> Tuple[float, float]:
    if method == "wls" and fit.get("wls"):
        return fit["wls"]["Ea_kJ_mol"], fit["wls"]["Ea_se_propagated_kJ_mol"]
    return fit["ols"]["Ea_kJ_mol"], fit["ols"]["Ea_se_kJ_mol"]


def r2_of(fit: Dict[str, Any], method: str) -> float:
    if method == "wls" and fit.get("wls"):
        return fit["wls"]["R2_weighted"]
    return fit["ols"]["R2"]


# --------------------------------------------------------------------------- #
# Data preparation
# --------------------------------------------------------------------------- #


@dataclass
class PreparedData:
    x: np.ndarray
    x_label: str
    temperature_c: np.ndarray
    temperature_source: str
    series: List[Dict[str, Any]]
    notes: List[str]
    warnings: List[str]
    rows_used: int
    rows_total: int


def prepare_data(
    fieldnames: Sequence[str],
    rows: Sequence[Dict[str, str]],
    schema: Schema,
    contract: Contract,
) -> Tuple[Optional[PreparedData], List[str]]:
    notes: List[str] = []
    warnings: List[str] = []
    problems: List[str] = []

    columns: Dict[str, np.ndarray] = {}
    bad_counts: Dict[str, int] = {}
    for spec in schema.series:
        columns[spec.column], bad_counts[spec.column] = _numeric_column(rows, spec.column)
        if spec.sd_column:
            columns[spec.sd_column], bad_counts[spec.sd_column] = _numeric_column(rows, spec.sd_column)
    if schema.inv_column:
        columns[schema.inv_column], bad_counts[schema.inv_column] = _numeric_column(rows, schema.inv_column)
    if schema.temp_c_column:
        columns[schema.temp_c_column], bad_counts[schema.temp_c_column] = _numeric_column(
            rows, schema.temp_c_column
        )
    if schema.temp_k_column:
        columns[schema.temp_k_column], bad_counts[schema.temp_k_column] = _numeric_column(
            rows, schema.temp_k_column
        )

    non_numeric = {key: value for key, value in bad_counts.items() if value}
    if non_numeric:
        warnings.append(f"non-numeric cells coerced to NaN and row-dropped: {non_numeric}")

    temp_c: Optional[np.ndarray] = None
    temperature_source = "none"
    if schema.temp_c_column:
        candidate = columns[schema.temp_c_column]
        if np.nanmedian(candidate) > 200.0:
            temp_c = candidate - 273.15
            temperature_source = f"{schema.temp_c_column} (values > 200 -> interpreted as K)"
            warnings.append(
                f"column {schema.temp_c_column} looks like Kelvin (median {np.nanmedian(candidate):.1f}); "
                "converted to Celsius for the secondary axis"
            )
        else:
            temp_c = candidate
            temperature_source = schema.temp_c_column
    elif schema.temp_k_column:
        temp_c = columns[schema.temp_k_column] - 273.15
        temperature_source = f"{schema.temp_k_column} (K -> degC)"

    # Inverse temperature: prefer the supplied column verbatim (content preservation),
    # but verify its scale and consistency with any temperature column.
    x: Optional[np.ndarray] = None
    if schema.inv_column:
        raw = columns[schema.inv_column].astype(float)
        median = float(np.nanmedian(raw)) if np.any(np.isfinite(raw)) else float("nan")
        if math.isfinite(median) and 0.0 < median < 0.05:
            x = raw * 1000.0
            notes.append(
                f"{schema.inv_column} median={median:.4g} -> interpreted as 1/K and scaled by 1000"
            )
        elif math.isfinite(median) and 0.05 <= median <= 0.5:
            problems.append(
                f"inverse-temperature column {schema.inv_column} has median {median:.4g}, "
                "which is neither 1/K (~0.003) nor 1000/K (~3.3)"
            )
        elif math.isfinite(median) and median > 20.0:
            problems.append(
                f"column {schema.inv_column} has median {median:.4g}, which looks like absolute "
                "temperature rather than 1000/T"
            )
        else:
            x = raw
            notes.append(f"{schema.inv_column} used as 1000/T verbatim (median {median:.4g})")
    elif temp_c is not None:
        x = 1000.0 / (temp_c + 273.15)
        notes.append("1000/T computed from the temperature column")
    elif schema.temp_k_column:
        x = 1000.0 / columns[schema.temp_k_column]
        notes.append("1000/T computed from the Kelvin temperature column")

    if x is not None and temp_c is not None and schema.inv_column:
        exact = 1000.0 / (temp_c + 273.15)
        finite = np.isfinite(x) & np.isfinite(exact)
        if np.any(finite):
            ratio = float(np.nanmedian(x[finite] / exact[finite]))
            if abs(ratio - 1.0) > 0.002:
                warnings.append(
                    f"{schema.inv_column} differs from 1000/(T+273.15) by a median factor {ratio:.5f}; "
                    "the supplied values were preserved verbatim for fitting"
                )

    if x is None:
        return None, problems or ["no usable inverse-temperature axis could be built"]

    if temp_c is None:
        temp_c = 1000.0 / x - 273.15
        temperature_source = "derived from 1000/T"

    valid = np.isfinite(x)
    series_payload: List[Dict[str, Any]] = []
    for spec in schema.series:
        k = columns[spec.column]
        sd = columns[spec.sd_column] if spec.sd_column else None
        mask = valid & np.isfinite(k) & (k > 0)
        if sd is not None:
            sd_clean = np.where(np.isfinite(sd) & (sd > 0), sd, np.nan)
        else:
            sd_clean = None
        usable = int(np.sum(mask))
        if usable < 3:
            warnings.append(
                f"series {spec.column} dropped: only {usable} usable points (need >= 3 for a 2-parameter fit)"
            )
            continue
        if sd_clean is not None:
            finite_sd = int(np.sum(np.isfinite(sd_clean[mask])))
            if finite_sd < usable:
                warnings.append(
                    f"series {spec.column}: {usable - finite_sd} SD values missing/non-positive; "
                    "WLS disabled for this series"
                )
        series_payload.append(
            {
                "column": spec.column,
                "label": spec.label,
                "short": _short_label(spec.label),
                "sd_column": spec.sd_column,
                "mask": mask,
                "k": k[mask],
                "sd": sd_clean[mask] if sd_clean is not None else None,
                "x": x[mask],
                "y": np.log(k[mask]),
                "t_c": temp_c[mask],
            }
        )

    if not series_payload:
        return None, problems + ["no series has >= 3 usable (finite, positive) rate-constant points"]

    # Keep only rows valid for every retained series so the secondary axis is consistent.
    common = np.ones_like(x, dtype=bool)
    for payload in series_payload:
        common &= payload["mask"]
    if int(np.sum(common)) < 3:
        warnings.append(
            "series do not share >= 3 common temperature rows; each series is fitted on its own rows"
        )
    else:
        for payload in series_payload:
            payload["x"] = x[common]
            payload["y"] = np.log(payload["k"][common])
            payload["k"] = payload["k"][common]
            payload["t_c"] = temp_c[common]
            if payload["sd"] is not None:
                payload["sd"] = payload["sd"][common]
            payload["mask"] = common

    x_final = x[common] if int(np.sum(common)) >= 3 else x
    t_final = temp_c[common] if int(np.sum(common)) >= 3 else temp_c

    # Temperature axis label and unit handling.
    x_label = "1000 / T (K⁻¹)"
    if schema.inv_column:
        notes.append(f"x axis from {schema.inv_column}; label fixed to the physical definition 1000/T")
    notes.append(f"temperature series source: {temperature_source}")

    prepared = PreparedData(
        x=np.asarray(x_final, dtype=float),
        x_label=x_label,
        temperature_c=np.asarray(t_final, dtype=float),
        temperature_source=temperature_source,
        series=series_payload,
        notes=notes,
        warnings=warnings,
        rows_used=int(np.sum(common)) if int(np.sum(common)) >= 3 else int(len(x_final)),
        rows_total=len(rows),
    )
    return prepared, problems


def unit_from_column(column: str) -> Optional[str]:
    tokens = _tokens(column)
    for index, token in enumerate(tokens):
        if token == "inv" and index > 0:
            unit = tokens[index - 1]
            if unit in ("s", "sec"):
                return "s⁻¹"
            if unit == "min":
                return "min⁻¹"
            if unit in ("h", "hr"):
                return "h⁻¹"
    return None


# --------------------------------------------------------------------------- #
# Geometry and text helpers
# --------------------------------------------------------------------------- #


def text_width_pt(text: str, fontsize: float, family: str = "DejaVu Sans") -> float:
    if not text.strip():
        return 0.0
    try:
        path = TextPath((0, 0), text, size=fontsize, prop=FontProperties(family=family))
        return float(path.get_extents().width)
    except Exception:  # pragma: no cover - font fallback
        return 0.55 * fontsize * len(text)


def wrap_lines(lines: Sequence[str], max_width_pt: float, fontsize: float) -> List[str]:
    """Greedy wrap that never separates a value from its '±' / '=' operator."""
    wrapped: List[str] = []
    for line in lines:
        words = line.split(" ")
        current = ""
        for word in words:
            proposal = word if not current else current + " " + word
            if current and text_width_pt(proposal, fontsize) > max_width_pt:
                if current.rstrip().endswith(("±", "=", "≈", "−", "-", "(")):
                    # Keep the numeric value glued to its operator (slight overflow
                    # is preferable to a misleading line break inside a number).
                    current = proposal
                else:
                    wrapped.append(current)
                    current = word
            else:
                current = proposal
        wrapped.append(current)
    return [line for line in wrapped if line.strip()]


def _overlap(a: Sequence[float], b: Sequence[float], tol: float = 0.5) -> bool:
    return (
        min(a[2], b[2]) - max(a[0], b[0]) > tol
        and min(a[3], b[3]) - max(a[1], b[1]) > tol
    )


def _contains(outer: Sequence[float], inner: Sequence[float], tol: float) -> bool:
    return (
        inner[0] >= outer[0] - tol
        and inner[1] >= outer[1] - tol
        and inner[2] <= outer[2] + tol
        and inner[3] <= outer[3] + tol
    )


def _bbox_tuple(box: Any) -> Tuple[float, float, float, float]:
    return (float(box.x0), float(box.y0), float(box.x1), float(box.y1))


# --------------------------------------------------------------------------- #
# Figure construction
# --------------------------------------------------------------------------- #


def configure_rcparams(font_pt: float) -> None:
    matplotlib.rcParams.update(
        {
            "pdf.fonttype": 42,
            "ps.fonttype": 42,
            "pdf.compression": 6,
            "svg.fonttype": "none",
            "svg.hashsalt": "scientific-figure-export",
            "font.family": "sans-serif",
            "font.sans-serif": ["DejaVu Sans", "Arial", "Helvetica"],
            "axes.unicode_minus": True,
            "font.size": font_pt,
            "axes.labelsize": font_pt + 0.5,
            "axes.linewidth": 0.8,
            "xtick.labelsize": font_pt,
            "ytick.labelsize": font_pt,
            "xtick.major.width": 0.8,
            "ytick.major.width": 0.8,
            "xtick.major.size": 3.2,
            "ytick.major.size": 3.2,
            "xtick.direction": "out",
            "ytick.direction": "out",
            "savefig.facecolor": "white",
            "savefig.edgecolor": "white",
            "figure.facecolor": "white",
            "axes.facecolor": "white",
            "legend.labelspacing": 0.32,
        }
    )


def _inv_t_to_celsius(x: np.ndarray) -> np.ndarray:
    return (1000.0 / np.asarray(x, dtype=float)) - 273.15


def _celsius_to_inv_t(t_c: np.ndarray) -> np.ndarray:
    return 1000.0 / (np.asarray(t_c, dtype=float) + 273.15)


def _clip_ticks_to_view(axis: Any, limits: Sequence[float], nbins: int) -> None:
    """Keep only locator ticks inside the view interval (MaxNLocator may overrun)."""
    low, high = float(limits[0]), float(limits[1])
    values = [float(value) for value in MaxNLocator(nbins=nbins).tick_values(low, high)]
    inside = [value for value in values if low - 1e-12 <= value <= high + 1e-12]
    if len(inside) >= 2:
        axis.set_ticks(inside)


def build_figure(
    prepared: PreparedData,
    fits: Dict[str, Dict[str, Any]],
    contract: Contract,
    height_mm: float,
    top_extra_frac: float,
    legend_loc: str,
    note_loc: str,
) -> Dict[str, Any]:
    font_pt = contract.min_font_pt
    configure_rcparams(font_pt)

    width_in = contract.width_mm / MM_PER_INCH
    height_in = height_mm / MM_PER_INCH
    fig, ax = plt.subplots(figsize=(width_in, height_in), dpi=150)
    fig.subplots_adjust(left=0.185, right=0.965, bottom=0.165, top=0.795)

    x = prepared.x
    x_span = float(np.max(x) - np.min(x)) if x.size > 1 else 0.1
    x_pad = 0.04 * x_span if x_span > 0 else 0.01
    xlim = (float(np.min(x)) - x_pad, float(np.max(x)) + x_pad)

    lows, highs = [], []
    has_sd = False
    for payload in prepared.series:
        y = payload["y"]
        if payload["sd"] is not None and np.all(np.isfinite(payload["sd"])):
            sigma = payload["sd"] / payload["k"]
            lows.append(float(np.min(y - sigma)))
            highs.append(float(np.max(y + sigma)))
            has_sd = True
        else:
            lows.append(float(np.min(y)))
            highs.append(float(np.max(y)))
    data_low, data_high = min(lows), max(highs)
    data_span = data_high - data_low if data_high > data_low else 1.0
    y_lo = data_low - 0.08 * data_span
    y_hi = data_high + (0.08 + top_extra_frac) * data_span
    ax.set_xlim(*xlim)
    ax.set_ylim(y_lo, y_hi)

    ax.xaxis.set_major_locator(MaxNLocator(nbins=5))
    ax.yaxis.set_major_locator(MaxNLocator(nbins=6))
    _clip_ticks_to_view(ax.xaxis, ax.get_xlim(), nbins=5)
    _clip_ticks_to_view(ax.yaxis, ax.get_ylim(), nbins=6)
    ax.grid(True, which="major", linestyle=":", linewidth=0.5, color="#B0B0B0", alpha=0.55, zorder=0)

    y_unit = unit_from_column(prepared.series[0]["column"])
    y_label = f"ln(k / {y_unit})" if y_unit else "ln(k)"
    ax.set_xlabel(prepared.x_label, fontsize=font_pt + 0.5, labelpad=6.0)
    ax.set_ylabel(y_label, fontsize=font_pt + 0.5, labelpad=6.0)
    ax.spines["right"].set_visible(False)
    ax.spines["top"].set_visible(False)

    handles: List[Line2D] = []
    fit_lines: List[Dict[str, Any]] = []
    marker_radius_display: List[Tuple[float, float]] = []
    for index, payload in enumerate(prepared.series):
        color = OKABE_ITO[index % len(OKABE_ITO)]
        marker = MARKERS[index % len(MARKERS)]
        linestyle = LINESTYLES[index % len(LINESTYLES)]
        hollow = index % 2 == 1
        fit = fits[payload["column"]]
        method = method_of(fit)
        slope = fit[method]["slope_K_per_1000"]
        intercept = fit[method]["intercept_ln_A"]

        line_x = np.linspace(xlim[0], xlim[1], 200)
        ax.plot(
            line_x,
            slope * line_x + intercept,
            color=color,
            linestyle=linestyle,
            linewidth=1.3,
            zorder=2,
        )
        fit_lines.append(
            {"slope": float(slope), "intercept": float(intercept), "label": payload["label"]}
        )

        yerr = None
        if payload["sd"] is not None and np.all(np.isfinite(payload["sd"])):
            yerr = payload["sd"] / payload["k"]
        # Caps and stems use a darker ink than the marker edge. On the hollow
        # orange square this is the difference between a legible cap and a cap
        # that disappears into the marker outline at 100% scale.
        cap_color = CAP_INK[index % len(CAP_INK)] if yerr is not None else color
        ax.errorbar(
            payload["x"],
            payload["y"],
            yerr=yerr,
            fmt=marker,
            linestyle="none",
            color=color,
            ecolor=cap_color,
            markerfacecolor="white" if hollow else color,
            markeredgecolor=color if hollow else "#1A1A1A",
            markeredgewidth=1.0,
            markersize=4.4,
            elinewidth=1.05,
            capsize=3.0,
            capthick=1.15,
            barsabove=True,
            zorder=4,
        )
        ea, ea_se = ea_of(fit, method)
        handles.append(
            Line2D(
                [0],
                [0],
                color=color,
                linestyle=linestyle,
                linewidth=1.3,
                marker=marker,
                markersize=4.4,
                markerfacecolor="white" if hollow else color,
                markeredgecolor=color if hollow else "#1A1A1A",
                markeredgewidth=1.0,
                label=f"{payload['label']}: Ea = {ea:.1f} ± {ea_se:.1f}",
            )
        )

    n_series = len(prepared.series)
    legend = ax.legend(
        handles=handles,
        loc=legend_loc,
        fontsize=font_pt,
        frameon=True,
        facecolor="white",
        edgecolor="#CCCCCC",
        framealpha=0.96,
        borderpad=0.4,
        handlelength=1.9,
        handletextpad=0.45,
        ncol=2 if n_series >= 4 else 1,
    )
    legend.get_frame().set_linewidth(0.6)

    # Secondary temperature axis from the actual measured temperature grid.
    secax = ax.secondary_xaxis("top", functions=(_inv_t_to_celsius, _celsius_to_inv_t))
    temps = sorted({round(float(value), 6) for value in prepared.temperature_c if math.isfinite(value)})
    if 0 < len(temps) <= 7:
        secax.set_xticks(temps)
        secax.set_xticklabels([f"{value:g}" for value in temps])
    secax.set_xlabel("T (°C)", fontsize=font_pt + 0.5, labelpad=7.0)
    secax.tick_params(axis="x", labelsize=font_pt, width=0.8, length=3.2, direction="out")

    # Statistical note: every token below is computed from the data.
    method = method_of(fits[prepared.series[0]["column"]])
    first_fit = fits[prepared.series[0]["column"]]
    r2_value = r2_of(first_fit, method)
    note_lines: List[str] = []
    if has_sd:
        note_lines.append(f"Ea: {method.upper()} ± 1σ, kJ mol⁻¹")
        note_lines.append(f"bars: ±σ(k)/k; R² = {format_r2(r2_value)}")
    else:
        note_lines.append(f"Ea: {method.upper()} residual SE, kJ mol⁻¹")
        note_lines.append(f"no SD column; R² = {format_r2(r2_value)}")
    if n_series == 2:
        fit_a, fit_b = fits[prepared.series[0]["column"]], fits[prepared.series[1]["column"]]
        ea_a, ea_b = ea_of(fit_a, method_of(fit_a)), ea_of(fit_b, method_of(fit_b))
        delta = ea_b[0] - ea_a[0]
        delta_se = math.hypot(ea_a[1], ea_b[1])
        note_lines.append(
            f"ΔEa({prepared.series[1]['short']} − {prepared.series[0]['short']}) = "
            f"{_signed(delta)} ± {delta_se:.1f}"
        )
    elif n_series > 2:
        note_lines.append("ΔEa: see result.json")

    axes_width_pt = (contract.width_mm * (0.965 - 0.185)) * 72.0 / MM_PER_INCH
    note_lines = wrap_lines(note_lines, axes_width_pt * 0.68, font_pt)
    note_text = ax.text(
        0.03,
        0.05,
        "\n".join(note_lines),
        transform=ax.transAxes,
        fontsize=font_pt,
        va="bottom",
        ha="left",
        color="#222222",
        linespacing=1.25,
        bbox=dict(boxstyle="round,pad=0.32", facecolor="white", edgecolor="#CCCCCC",
                  linewidth=0.6, alpha=0.96),
        zorder=5,
    )

    result = {
        "fig": fig,
        "ax": ax,
        "secax": secax,
        "legend": legend,
        "note": note_text,
        "note_lines": note_lines,
        "fit_lines": fit_lines,
        "height_mm": height_mm,
        "top_extra_frac": top_extra_frac,
        "legend_loc": legend_loc,
        "note_loc": note_loc,
        "xlim": xlim,
        "ylim": (y_lo, y_hi),
        "font_pt": font_pt,
        "has_sd": has_sd,
        "method": method,
        "y_label": y_label,
    }
    return result


def _note_position(loc: str) -> Tuple[Tuple[float, float], str, str]:
    if loc == "lower left":
        return (0.03, 0.05), "bottom", "left"
    if loc == "lower right":
        return (0.97, 0.05), "bottom", "right"
    if loc == "upper left":
        return (0.03, 0.95), "top", "left"
    if loc == "upper right":
        return (0.97, 0.95), "top", "right"
    if loc == "mid left":
        return (0.03, 0.5), "center", "left"
    return (0.97, 0.5), "center", "right"


def _band_center_frac(render: Dict[str, Any], left_side: bool) -> Optional[float]:
    """Centre the note inside the empty band between the plotted fit lines."""
    lines = render.get("fit_lines") or []
    if len(lines) < 2:
        return None
    ax = render["ax"]
    x_lo, x_hi = ax.get_xlim()
    y_lo, y_hi = ax.get_ylim()
    if x_hi <= x_lo or y_hi <= y_lo:
        return None
    start_frac, end_frac = (0.03, 0.60) if left_side else (0.40, 0.97)
    xs = [x_lo + start_frac * (x_hi - x_lo), x_lo + end_frac * (x_hi - x_lo)]
    line_values = [[line["slope"] * x + line["intercept"] for x in xs] for line in lines]
    upper = [max(values[index] for values in line_values) for index in range(2)]
    lower = [min(values[index] for values in line_values) for index in range(2)]
    band_lo = max(lower)
    band_hi = min(upper)
    if band_hi <= band_lo:
        return None
    note_h_pt = len(render.get("note_lines", ["", ""])) * (render.get("font_pt", 8.5) * 1.25) + 9.0
    axes_h_in = (render.get("height_mm", 84.0) * (0.795 - 0.165)) / MM_PER_INCH
    if axes_h_in <= 0:
        return None
    note_h_data = (note_h_pt / 72.0) / axes_h_in * (y_hi - y_lo)
    if (band_hi - band_lo) < note_h_data * 1.05:
        return None
    center = 0.5 * (band_lo + band_hi)
    return (center - y_lo) / (y_hi - y_lo)


def apply_layout(
    render: Dict[str, Any],
    top_extra_frac: float,
    bottom_extra_frac: float,
    legend_loc: str,
    note_loc: str,
) -> None:
    ax = render["ax"]
    span = render["data_span"]
    ax.set_ylim(
        render["data_low"] - bottom_extra_frac * span,
        render["data_high"] + (0.08 + top_extra_frac) * span,
    )
    render["legend"].set_loc(legend_loc)
    position, va, ha = _note_position(note_loc)
    render["mid_band_available"] = True
    if note_loc in ("mid left", "mid right"):
        center = _band_center_frac(render, left_side=note_loc == "mid left")
        render["mid_band_available"] = center is not None
        position = (position[0], center if center is not None else 0.5)
    render["note"].set_position(position)
    render["note"].set_va(va)
    render["note"].set_ha(ha)
    render["top_extra_frac"] = top_extra_frac
    render["bottom_extra_frac"] = bottom_extra_frac
    render["legend_loc"] = legend_loc
    render["note_loc"] = note_loc


def layout_audit(render: Dict[str, Any], contract: Contract) -> List[Dict[str, Any]]:
    fig = render["fig"]
    ax = render["ax"]
    secax = render["secax"]
    legend = render["legend"]
    note = render["note"]
    fig.canvas.draw()
    renderer = fig.canvas.get_renderer()
    issues: List[Dict[str, Any]] = []

    entries: List[Tuple[str, Any]] = []
    for tick in list(ax.get_xticklabels()) + list(ax.get_yticklabels()) + list(secax.get_xticklabels()):
        if tick.get_visible() and tick.get_text().strip():
            entries.append((f"tick:{tick.get_text()}", tick))
    for name, artist in (("xlabel", ax.xaxis.label), ("ylabel", ax.yaxis.label),
                         ("secondary_xlabel", secax.xaxis.label)):
        if artist.get_visible() and artist.get_text().strip():
            entries.append((name, artist))
    for index, text in enumerate(legend.get_texts()):
        entries.append((f"legend:{text.get_text()}", text))
    entries.append(("note", note))

    boxes = [(name, _bbox_tuple(artist.get_window_extent(renderer))) for name, artist in entries]
    for i in range(len(boxes)):
        for j in range(i + 1, len(boxes)):
            if _overlap(boxes[i][1], boxes[j][1], tol=1.0):
                issues.append({"type": "text_overlap", "a": boxes[i][0], "b": boxes[j][0]})

    fig_box = (0.0, 0.0, float(fig.bbox.x1), float(fig.bbox.y1))
    for name, box in boxes:
        if not _contains(fig_box, box, tol=0.5):
            issues.append({"type": "text_outside_canvas", "artist": name})

    legend_box = _bbox_tuple(legend.get_window_extent(renderer))
    note_box = _bbox_tuple(note.get_window_extent(renderer))
    ax_box = _bbox_tuple(ax.get_window_extent(renderer))
    if not _contains(ax_box, legend_box, tol=0.5):
        issues.append({"type": "legend_outside_axes"})
    if not _contains(ax_box, note_box, tol=6.0):
        issues.append({"type": "note_outside_axes"})

    radius = 4.4 / 2.0 * fig.dpi / 72.0 + 1.0
    for payload in render["prepared_series"]:
        for xv, yv in zip(payload["x"], payload["y"]):
            px, py = ax.transData.transform((xv, yv))
            point_box = (px - radius, py - radius, px + radius, py + radius)
            if _overlap(point_box, legend_box, tol=0.0):
                issues.append({"type": "marker_under_legend", "series": payload["label"]})
            if _overlap(point_box, note_box, tol=0.0):
                issues.append({"type": "marker_under_note", "series": payload["label"]})

    # Fit lines must not disappear behind the legend or the statistical note.
    x_lo, x_hi = ax.get_xlim()
    for line in render.get("fit_lines", []):
        for fraction in np.linspace(0.0, 1.0, 120):
            xv = x_lo + float(fraction) * (x_hi - x_lo)
            yv = line["slope"] * xv + line["intercept"]
            px, py = ax.transData.transform((xv, yv))
            if not (ax_box[0] <= px <= ax_box[2] and ax_box[1] <= py <= ax_box[3]):
                continue
            point_box = (px - 0.5, py - 0.5, px + 0.5, py + 0.5)
            if _overlap(point_box, legend_box, tol=0.0):
                issues.append({"type": "line_under_legend", "series": line["label"]})
            if _overlap(point_box, note_box, tol=0.0):
                issues.append({"type": "line_under_note", "series": line["label"]})

    # Deduplicate identical issue records.
    unique: List[Dict[str, Any]] = []
    seen = set()
    for issue in issues:
        key = json.dumps(issue, sort_keys=True)
        if key not in seen:
            seen.add(key)
            unique.append(issue)
    return unique


def _quadrant_density(render: Dict[str, Any], loc: str) -> float:
    ax = render["ax"]
    low, high = ax.get_ylim()
    x_low, x_high = ax.get_xlim()
    total = 0
    inside = 0
    for payload in render["prepared_series"]:
        for xv, yv in zip(payload["x"], payload["y"]):
            total += 1
            x_frac = (xv - x_low) / (x_high - x_low) if x_high > x_low else 0.5
            y_frac = (yv - low) / (high - low) if high > low else 0.5
            left = x_frac <= 0.5
            bottom = y_frac <= 0.5
            middle = 0.3 <= y_frac <= 0.7
            if (
                (loc == "upper left" and left and not bottom)
                or (loc == "upper right" and not left and not bottom)
                or (loc == "lower left" and left and bottom)
                or (loc == "lower right" and not left and bottom)
                or (loc == "mid left" and left and middle)
                or (loc == "mid right" and not left and middle)
            ):
                inside += 1
    return inside / total if total else 0.0


def _attach_data_bounds(render: Dict[str, Any], prepared: PreparedData) -> None:
    lows: List[float] = []
    highs: List[float] = []
    for payload in prepared.series:
        y = payload["y"]
        if payload["sd"] is not None:
            sigma = payload["sd"] / payload["k"]
            lows.append(float(np.min(y - sigma)))
            highs.append(float(np.max(y + sigma)))
        else:
            lows.append(float(np.min(y)))
            highs.append(float(np.max(y)))
    render["data_low"] = min(lows)
    render["data_high"] = max(highs)
    render["data_span"] = max(render["data_high"] - render["data_low"], 1e-6)


def _search_layout(
    render: Dict[str, Any],
    contract: Contract,
    top_extras: Sequence[float],
    bottom_extras: Sequence[float],
    legend_order: Sequence[str],
    note_order: Sequence[str],
    attempts: List[Dict[str, Any]],
    best: Dict[str, Any],
) -> Dict[str, Any]:
    for top_extra in top_extras:
        for bottom_extra in bottom_extras:
            for legend_loc in legend_order:
                for note_loc in note_order:
                    apply_layout(render, top_extra, bottom_extra, legend_loc, note_loc)
                    if note_loc in ("mid left", "mid right") and not render.get("mid_band_available", True):
                        continue
                    issues = layout_audit(render, contract)
                    record = {
                        "height_mm": render["height_mm"],
                        "top_extra_frac": top_extra,
                        "bottom_extra_frac": bottom_extra,
                        "legend_loc": legend_loc,
                        "note_loc": note_loc,
                        "issue_count": len(issues),
                    }
                    attempts.append(record)
                    if len(issues) < best["score"]:
                        best.update(score=len(issues), params=dict(record), issues=issues)
                    if not issues:
                        return best
    return best


def render_with_repair(
    prepared: PreparedData, fits: Dict[str, Dict[str, Any]], contract: Contract
) -> Tuple[Dict[str, Any], List[Dict[str, Any]]]:
    heights = [contract.height_mm]
    for factor in (1.06, 1.12):
        candidate = round(contract.height_mm * factor, 1)
        if candidate <= contract.max_height_mm + 1e-9 and candidate > heights[-1] + 0.05:
            heights.append(candidate)

    top_extras = (0.20, 0.30, 0.42)
    bottom_extras = (0.08, 0.18, 0.28, 0.38)
    note_universe = ("lower left", "lower right", "upper left", "upper right", "mid left", "mid right")

    attempts: List[Dict[str, Any]] = []
    best: Dict[str, Any] = {"score": 10**9, "params": None, "issues": []}

    for height in heights:
        render = build_figure(prepared, fits, contract, height, top_extras[0], "upper right", "lower left")
        render["prepared_series"] = prepared.series
        _attach_data_bounds(render, prepared)
        legend_order = sorted(
            ["upper right", "upper left"], key=lambda loc: _quadrant_density(render, loc)
        )
        note_order = sorted(note_universe, key=lambda loc: _quadrant_density(render, loc))
        _search_layout(
            render, contract, top_extras, bottom_extras, legend_order, note_order, attempts, best
        )
        plt.close(render["fig"])
        if best["score"] == 0:
            break

    params = best["params"] or {
        "height_mm": heights[-1],
        "top_extra_frac": top_extras[-1],
        "bottom_extra_frac": bottom_extras[-1],
        "legend_loc": "upper right",
        "note_loc": "lower right",
    }
    render = build_figure(
        prepared, fits, contract, params["height_mm"], params["top_extra_frac"],
        params["legend_loc"], params["note_loc"],
    )
    render["prepared_series"] = prepared.series
    _attach_data_bounds(render, prepared)
    apply_layout(
        render, params["top_extra_frac"], params["bottom_extra_frac"],
        params["legend_loc"], params["note_loc"],
    )
    final_issues = layout_audit(render, contract)
    render["layout_attempts"] = attempts
    render["layout_issues"] = final_issues
    render["chosen_layout"] = params
    return render, final_issues


# --------------------------------------------------------------------------- #
# Export and measurement
# --------------------------------------------------------------------------- #


def export_outputs(render: Dict[str, Any], contract: Contract, output_dir: Path) -> Dict[str, Path]:
    output_dir.mkdir(parents=True, exist_ok=True)
    fig = render["fig"]
    dpi = contract.dpi
    paths: Dict[str, Path] = {}

    if "png" in contract.formats:
        target = output_dir / f"{contract.prefix}.png"
        buffer = io.BytesIO()
        fig.savefig(buffer, format="png", dpi=dpi, facecolor="white", transparent=False)
        buffer.seek(0)
        if HAS_PIL:
            with Image.open(buffer) as image:
                rgb = Image.new("RGB", image.size, (255, 255, 255))
                if image.mode in ("RGBA", "LA"):
                    rgb.paste(image, mask=image.split()[-1])
                else:
                    rgb = image.convert("RGB")
                rgb.save(target, format="PNG", dpi=(dpi, dpi), optimize=False)
        else:  # pragma: no cover
            target.write_bytes(buffer.getvalue())
        paths["png"] = target

    if "pdf" in contract.formats:
        target = output_dir / f"{contract.prefix}.pdf"
        fig.savefig(
            target,
            format="pdf",
            facecolor="white",
            transparent=False,
            metadata={"CreationDate": None, "ModDate": None},
        )
        paths["pdf"] = target

    if "svg" in contract.formats:
        target = output_dir / f"{contract.prefix}.svg"
        fig.savefig(target, format="svg", facecolor="white", transparent=False, metadata={"Date": None})
        paths["svg"] = target

    if "tiff" in contract.formats:
        target = output_dir / f"{contract.prefix}.tiff"
        buffer = io.BytesIO()
        fig.savefig(buffer, format="png", dpi=dpi, facecolor="white", transparent=False)
        buffer.seek(0)
        if HAS_PIL:
            with Image.open(buffer) as image:
                rgb = Image.new("RGB", image.size, (255, 255, 255))
                if image.mode in ("RGBA", "LA"):
                    rgb.paste(image, mask=image.split()[-1])
                else:
                    rgb = image.convert("RGB")
                rgb.save(target, format="TIFF", compression="tiff_lzw", dpi=(dpi, dpi))
        paths["tiff"] = target

    if "eps" in contract.formats:
        target = output_dir / f"{contract.prefix}.eps"
        fig.savefig(target, format="eps", facecolor="white", transparent=False)
        paths["eps"] = target

    plt.close(fig)
    return paths


def _border_nonwhite_fraction(image: Any) -> Dict[str, float]:
    array = np.asarray(image.convert("RGB"))
    mask = (array < 250).any(axis=2)
    return {
        "top": float(mask[0, :].mean()) if mask.shape[0] else 0.0,
        "bottom": float(mask[-1, :].mean()) if mask.shape[0] else 0.0,
        "left": float(mask[:, 0].mean()) if mask.shape[1] else 0.0,
        "right": float(mask[:, -1].mean()) if mask.shape[1] else 0.0,
    }


def measure_png(path: Path) -> Dict[str, Any]:
    info: Dict[str, Any] = {"size_bytes": path.stat().st_size, "sha256": sha256_file(path)}
    data = path.read_bytes()
    info["magic_ok"] = data.startswith(b"\x89PNG\r\n\x1a\n")
    if HAS_PIL:
        with Image.open(path) as image:
            info["pixels"] = [int(image.size[0]), int(image.size[1])]
            info["mode"] = image.mode
            info["has_alpha_channel"] = "A" in image.mode
            dpi = image.info.get("dpi")
            info["dpi"] = [float(dpi[0]), float(dpi[1])] if dpi else None
            info["size_in"] = [
                round(info["pixels"][0] / info["dpi"][0], 3) if info["dpi"] else None,
                round(info["pixels"][1] / info["dpi"][1], 3) if info["dpi"] else None,
            ]
            info["size_mm"] = [
                round(info["size_in"][0] * MM_PER_INCH, 2) if info["size_in"][0] else None,
                round(info["size_in"][1] * MM_PER_INCH, 2) if info["size_in"][1] else None,
            ]
            info["opaque"] = not info["has_alpha_channel"]
            info["border_nonwhite_fraction"] = _border_nonwhite_fraction(image)
    else:  # pragma: no cover
        width = int.from_bytes(data[16:20], "big")
        height = int.from_bytes(data[20:24], "big")
        info["pixels"] = [width, height]
    return info


def measure_pdf(path: Path) -> Dict[str, Any]:
    data = path.read_bytes()
    info: Dict[str, Any] = {
        "size_bytes": path.stat().st_size,
        "sha256": sha256_file(path),
        "magic_ok": data.startswith(b"%PDF-"),
    }
    version = re.match(rb"%PDF-(\d+\.\d+)", data[:20])
    info["pdf_version"] = version.group(1).decode("ascii") if version else None
    boxes = re.findall(
        rb"/MediaBox\s*\[\s*([-+]?\d*\.?\d+)\s+([-+]?\d*\.?\d+)\s+([-+]?\d*\.?\d+)\s+([-+]?\d*\.?\d+)\s*\]",
        data,
    )
    if boxes:
        x0, y0, x1, y1 = (float(value) for value in boxes[0])
        width_pt, height_pt = abs(x1 - x0), abs(y1 - y0)
        info["size_pt"] = [round(width_pt, 2), round(height_pt, 2)]
        info["size_mm"] = [round(width_pt * MM_PER_INCH / 72.0, 2), round(height_pt * MM_PER_INCH / 72.0, 2)]
    info["pages"] = len(re.findall(rb"/Type\s*/Page(?![a-zA-Z])", data))
    info["fonts"] = sorted(
        {match.decode("latin1") for match in re.findall(rb"/BaseFont\s*/([^\s/<>\[\]()]+)", data)}
    )
    info["embedded_font_streams"] = len(re.findall(rb"/FontFile[23]?\b", data))
    info["has_embedded_fonts"] = info["embedded_font_streams"] > 0
    info["type3_font_count"] = len(re.findall(rb"/Subtype\s*/Type3\b", data))
    info["has_type3_fonts"] = info["type3_font_count"] > 0
    info["embedded_image_count"] = len(re.findall(rb"/Subtype\s*/Image\b", data))
    info["has_eof"] = b"%%EOF" in data[-2048:]
    return info


def _svg_px_to_pt(root: Any) -> float:
    width_raw = root.attrib.get("width", "")
    viewbox = root.attrib.get("viewBox", "")
    values = [float(value) for value in re.split(r"[\s,]+", viewbox.strip()) if value]
    if len(values) == 4 and values[2] > 0:
        match = re.match(r"^\s*([-+]?\d*\.?\d+)\s*(mm|cm|in|pt|pc|px)?\s*$", width_raw.strip())
        if match:
            value = float(match.group(1))
            unit = match.group(2) or "px"
            width_pt = value * {"mm": 72 / 25.4, "cm": 720 / 25.4, "in": 72.0,
                                "pt": 1.0, "pc": 12.0, "px": 1.0}[unit]
            return width_pt / values[2]
    return 1.0


def measure_svg(path: Path) -> Dict[str, Any]:
    import xml.etree.ElementTree as ET

    text = path.read_text(encoding="utf-8")
    root = ET.fromstring(text)
    info: Dict[str, Any] = {
        "size_bytes": path.stat().st_size,
        "sha256": sha256_file(path),
        "magic_ok": text.lstrip().startswith("<?xml") or text.lstrip().startswith("<svg"),
    }
    width_raw = root.attrib.get("width", "")
    height_raw = root.attrib.get("height", "")
    unit_mm = {"mm": 1.0, "cm": 10.0, "in": 25.4, "pt": 25.4 / 72.0, "pc": 25.4 / 6.0, "px": 1.0}
    sizes = []
    for raw in (width_raw, height_raw):
        match = re.match(r"^\s*([-+]?\d*\.?\d+)\s*(mm|cm|in|pt|pc|px)?\s*$", raw.strip())
        if match:
            sizes.append(float(match.group(1)) * unit_mm.get(match.group(2) or "px", 1.0))
    if len(sizes) == 2:
        info["size_mm"] = [round(sizes[0], 2), round(sizes[1], 2)]
        info["size_pt"] = [round(sizes[0] * 72 / 25.4, 2), round(sizes[1] * 72 / 25.4, 2)]
    viewbox = root.attrib.get("viewBox")
    if viewbox:
        info["viewBox"] = [float(value) for value in re.split(r"[\s,]+", viewbox.strip()) if value]

    px_to_pt = _svg_px_to_pt(root)
    text_count = 0
    tspan_count = 0
    image_count = 0
    font_sizes: List[float] = []
    for element in root.iter():
        tag = element.tag.split("}")[-1].lower()
        if tag == "text":
            # Count <text> elements exactly as a static text scan does; tsps
            # are reported separately so QA and result.json agree with the file.
            text_count += 1
        if tag in ("text", "tspan"):
            if tag == "tspan":
                tspan_count += 1
            raw = element.attrib.get("font-size")
            style = element.attrib.get("style", "")
            if not raw:
                match = re.search(r"font-size\s*:\s*([^;]+)", style)
                if match:
                    raw = match.group(1)
            if not raw:
                match = re.search(r"font\s*:\s*([^;]+)", style)
                if match:
                    raw = match.group(1)
            if raw:
                match = re.match(r"^\s*([-+]?\d*\.?\d+)\s*(pt|px|mm|cm|in)?", raw.strip())
                if match:
                    value = float(match.group(1))
                    unit = match.group(2) or "px"
                    factor = {"pt": 1.0, "px": px_to_pt, "mm": 72 / 25.4,
                              "cm": 720 / 25.4, "in": 72.0}[unit]
                    font_sizes.append(round(value * factor, 2))
        elif tag == "image":
            image_count += 1
    info["text_element_count"] = text_count
    info["text_element_count_static"] = len(re.findall(r"<text\b", text))
    info["tspan_element_count"] = tspan_count
    info["embedded_image_count"] = image_count
    info["editable_text"] = text_count > 0
    info["path_element_count"] = sum(
        1 for element in root.iter() if element.tag.split("}")[-1].lower() == "path"
    )
    if font_sizes:
        info["min_font_size_pt"] = min(font_sizes)
        info["max_font_size_pt"] = max(font_sizes)
        info["font_sizes_pt"] = sorted(set(font_sizes))
    return info


def verify_exports(
    paths: Dict[str, Path], contract: Contract, layout_issues: Sequence[Dict[str, Any]]
) -> Tuple[Dict[str, Any], List[Dict[str, Any]], List[Dict[str, Any]]]:
    errors: List[Dict[str, Any]] = []
    warnings: List[Dict[str, Any]] = []
    measured: Dict[str, Any] = {}

    expected_px = [int(round(contract.width_mm / MM_PER_INCH * contract.dpi)),
                   int(round(contract.height_mm / MM_PER_INCH * contract.dpi))]

    if "png" in paths:
        png = measure_png(paths["png"])
        measured["png"] = png
        if not png.get("magic_ok"):
            errors.append({"code": "png_magic", "message": "PNG signature missing"})
        if png.get("mode") != "RGB":
            errors.append({"code": "png_mode", "message": f"PNG mode is {png.get('mode')}, expected RGB"})
        if png.get("has_alpha_channel"):
            errors.append({"code": "png_alpha", "message": "PNG retains an alpha channel"})
        if png.get("dpi") is None or any(abs(float(value) - contract.dpi) > 0.01 for value in png["dpi"]):
            errors.append({"code": "png_dpi", "message": f"PNG DPI is {png.get('dpi')}, expected {contract.dpi}"})
        if png.get("border_nonwhite_fraction") and max(png["border_nonwhite_fraction"].values()) > 0.001:
            errors.append({"code": "png_border_clip", "message": f"PNG border is not blank: {png['border_nonwhite_fraction']}"})

    if "pdf" in paths:
        pdf = measure_pdf(paths["pdf"])
        measured["pdf"] = pdf
        if not pdf.get("magic_ok"):
            errors.append({"code": "pdf_magic", "message": "PDF header missing"})
        if pdf.get("has_type3_fonts"):
            errors.append({"code": "pdf_type3", "message": "PDF contains Type 3 fonts"})
        if not pdf.get("has_embedded_fonts"):
            errors.append({"code": "pdf_fonts", "message": "PDF has no embedded font stream"})
        if pdf.get("size_mm") and abs(pdf["size_mm"][0] - contract.width_mm) > 0.05:
            errors.append({"code": "pdf_width", "message": f"PDF width {pdf['size_mm'][0]} mm != {contract.width_mm} mm"})

    if "svg" in paths:
        svg = measure_svg(paths["svg"])
        measured["svg"] = svg
        if not svg.get("magic_ok"):
            errors.append({"code": "svg_magic", "message": "SVG root missing"})
        if svg.get("text_element_count", 0) == 0:
            errors.append({"code": "svg_text", "message": "SVG has no editable <text> elements"})
        if svg.get("embedded_image_count", 0) > 0:
            errors.append({"code": "svg_raster", "message": "SVG embeds a raster <image>"})
        if svg.get("size_mm") and abs(svg["size_mm"][0] - contract.width_mm) > 0.05:
            errors.append({"code": "svg_width", "message": f"SVG width {svg['size_mm'][0]} mm != {contract.width_mm} mm"})
        if svg.get("min_font_size_pt") is not None and svg["min_font_size_pt"] < contract.min_font_pt - 0.01:
            errors.append(
                {"code": "svg_font_size", "message": f"SVG min font {svg['min_font_size_pt']} pt < {contract.min_font_pt} pt"}
            )

    for issue in layout_issues:
        errors.append({"code": f"layout_{issue['type']}", "message": json.dumps(issue, ensure_ascii=False)})

    if "png" in paths and measured.get("png", {}).get("pixels"):
        actual = measured["png"]["pixels"]
        if abs(actual[0] - expected_px[0]) > 1 or abs(actual[1] - expected_px[1]) > 1:
            warnings.append(
                {"code": "pixel_rounding", "message": f"PNG pixels {actual} vs exact {expected_px} (integer rounding)"}
            )

    return measured, errors, warnings


# --------------------------------------------------------------------------- #
# Defect diagnosis of a supplied draft script
# --------------------------------------------------------------------------- #


def _literal_number(node: Any) -> Optional[float]:
    if isinstance(node, ast.Constant) and isinstance(node.value, (int, float)) and not isinstance(node.value, bool):
        return float(node.value)
    if isinstance(node, ast.UnaryOp) and isinstance(node.op, ast.USub):
        inner = _literal_number(node.operand)
        return -inner if inner is not None else None
    return None


def diagnose_draft(path: Optional[Path], contract: Contract) -> Tuple[List[Dict[str, Any]], List[str]]:
    defects: List[Dict[str, Any]] = []
    notes: List[str] = []
    if path is None or not path.is_file():
        notes.append("no draft script supplied; defect scan skipped")
        return defects, notes
    source = path.read_text(encoding="utf-8", errors="replace")
    try:
        tree = ast.parse(source)
    except SyntaxError as exc:
        notes.append(f"draft script could not be parsed: {exc}")
        return defects, notes

    figsize = None
    dpi_values: List[Tuple[int, float]] = []
    font_sizes: List[Tuple[int, float]] = []
    savefig_lossy: List[Tuple[int, str, Optional[float]]] = []
    colors: List[Tuple[int, str]] = []
    legend_outside: List[int] = []
    label_strings: List[Tuple[int, str, str]] = []
    uses_yerr = False
    uses_fit = False

    for node in ast.walk(tree):
        if isinstance(node, ast.Call):
            func = node.func
            name = func.attr if isinstance(func, ast.Attribute) else (func.id if isinstance(func, ast.Name) else "")
            keywords = {kw.arg: kw.value for kw in node.keywords if kw.arg}
            if name in ("figure", "subplots") and "figsize" in keywords:
                value = keywords["figsize"]
                if isinstance(value, ast.Tuple) and len(value.elts) == 2:
                    first, second = _literal_number(value.elts[0]), _literal_number(value.elts[1])
                    if first and second:
                        figsize = (first, second, node.lineno)
            if name == "savefig":
                if "dpi" in keywords:
                    dpi = _literal_number(keywords["dpi"])
                    if dpi:
                        dpi_values.append((node.lineno, dpi))
                if node.args:
                    target = node.args[0]
                    if isinstance(target, ast.Constant) and isinstance(target.value, str):
                        suffix = Path(target.value).suffix.lower()
                        dpi = _literal_number(keywords.get("dpi")) if "dpi" in keywords else None
                        if suffix in (".jpg", ".jpeg"):
                            savefig_lossy.append((node.lineno, target.value, dpi))
            if name in ("plot", "errorbar", "scatter"):
                for arg in node.args:
                    if isinstance(arg, ast.Constant) and isinstance(arg.value, str):
                        fmt = arg.value
                        if re.fullmatch(r"[rg][os^d]?[-.]?", fmt) or fmt in ("ro-", "go-", "r-", "g-"):
                            colors.append((node.lineno, fmt))
                if name == "errorbar" and ("yerr" in keywords or len(node.args) >= 3):
                    uses_yerr = True
            if name == "legend":
                if "bbox_to_anchor" in keywords:
                    value = keywords["bbox_to_anchor"]
                    if isinstance(value, ast.Tuple) and value.elts:
                        first = _literal_number(value.elts[0])
                        if first is not None and first > 1.0:
                            legend_outside.append(node.lineno)
            if name in ("xlabel", "ylabel") and node.args:
                if isinstance(node.args[0], ast.Constant) and isinstance(node.args[0].value, str):
                    label_strings.append((node.lineno, name, node.args[0].value))
            if name in ("linregress", "polyfit", "curve_fit", "lstsq"):
                uses_fit = True
            if name in ("set_xlabel", "set_ylabel") and node.args:
                if isinstance(node.args[0], ast.Constant) and isinstance(node.args[0].value, str):
                    label_strings.append((node.lineno, name.replace("set_", ""), node.args[0].value))
            if name in ("NiceRidgeline",):
                pass
        if isinstance(node, ast.Call) and isinstance(node.func, ast.Attribute):
            if node.func.attr in ("fontsize",) and node.args:
                pass
        for keyword in getattr(node, "keywords", []) if isinstance(node, ast.Call) else []:
            if keyword.arg in ("fontsize", "labelsize", "titlesize"):
                value = _literal_number(keyword.value)
                if value:
                    font_sizes.append((getattr(node, "lineno", 0), value))
    for node in ast.walk(tree):
        if isinstance(node, ast.Attribute) and node.attr in ("update", "set"):
            pass
        if isinstance(node, ast.Call) and isinstance(node.func, ast.Attribute) and node.func.attr == "rcParams":
            pass

    if figsize:
        width_in, height_in, line = figsize
        target_in = contract.width_mm / MM_PER_INCH
        factor = target_in / width_in if width_in else 1.0
        if width_in > target_in * 1.2:
            declared = sorted({round(size, 2) for _, size in font_sizes})
            collapsed = [round(size * factor, 2) for size in declared]
            defects.append(
                {
                    "id": "D_canvas_oversize",
                    "line": line,
                    "severity": "critical",
                    "category": "canvas_size_and_font_collapse",
                    "description": (
                        f"figsize=({width_in:g}, {height_in:g}) in equals {width_in * MM_PER_INCH:.1f} mm width; "
                        f"scaling to the contract {contract.width_mm:g} mm shrinks text by {factor:.4f}x, so "
                        f"declared {declared if declared else 'default'} pt text becomes effectively "
                        f"{collapsed if collapsed else 'far smaller'} pt at final size."
                    ),
                    "fix": f"Draw natively at {contract.width_mm:g} mm with all text >= {contract.min_font_pt:g} pt.",
                }
            )
    if savefig_lossy:
        for line, target, dpi in savefig_lossy:
            defects.append(
                {
                    "id": "D_lossy_jpeg",
                    "line": line,
                    "severity": "critical",
                    "category": "lossy_format_and_low_dpi",
                    "description": (
                        f"savefig('{target}', dpi={dpi if dpi else 'default'}) writes lossy JPEG"
                        + (f" at {dpi:g} DPI" if dpi else "")
                        + ", which violates lossless/vector export requirements."
                    ),
                    "fix": f"Export opaque RGB PNG at {contract.dpi} DPI, Type 42 PDF and editable-text SVG.",
                }
            )
    low_dpi = [(line, dpi) for line, dpi in dpi_values if dpi < contract.dpi]
    if low_dpi:
        worst = min(low_dpi, key=lambda item: item[1])
        defects.append(
            {
                "id": "D_low_dpi",
                "line": worst[0],
                "severity": "high",
                "category": "low_raster_dpi",
                "description": f"dpi={worst[1]:g} is below the contract minimum {contract.dpi} DPI.",
                "fix": f"Render at {contract.dpi} DPI and record the DPI in pHYs metadata.",
            }
        )
    if colors:
        line, fmt = colors[0]
        defects.append(
            {
                "id": "D_color_only_encoding",
                "line": line,
                "severity": "high",
                "category": "accessibility_color_only",
                "description": (
                    f"Series format strings {[value for _, value in colors]} rely on red/green colour "
                    "with identical markers and line styles, failing deuteranopia and grayscale print."
                ),
                "fix": "Use a colorblind-safe palette plus distinct markers and line styles.",
            }
        )
    if not uses_yerr:
        defects.append(
            {
                "id": "D_missing_error_bars",
                "line": None,
                "severity": "high",
                "category": "missing_uncertainty",
                "description": (
                    "No errorbar(yerr=...) call found: tabulated SD columns are not propagated to the figure "
                    "(sigma_{ln k} ~ sigma_k / k)."
                ),
                "fix": "Plot propagated 1-sigma error bars and state their meaning on the figure.",
            }
        )
    if not uses_fit:
        defects.append(
            {
                "id": "D_missing_fit",
                "line": None,
                "severity": "high",
                "category": "missing_kinetics_fit",
                "description": "No linear regression call found; Ea +/- SE, Delta Ea and R^2 are never computed.",
                "fix": "Fit ln(k) vs 1000/T (OLS + inverse-variance WLS) and annotate the computed values.",
            }
        )
    if legend_outside:
        defects.append(
            {
                "id": "D_legend_clipped",
                "line": legend_outside[0],
                "severity": "high",
                "category": "legend_clipping",
                "description": "bbox_to_anchor x > 1.0 pushes the legend outside the canvas.",
                "fix": "Place the legend inside an empty corner of the axes and verify with a layout audit.",
            }
        )
    for line, which, text in label_strings:
        unit_markers = ("K", "s", "°C", "s⁻¹", "mol", "kJ", "min")
        if not any(marker in text for marker in unit_markers):
            defects.append(
                {
                    "id": "D_missing_units",
                    "line": line,
                    "severity": "medium",
                    "category": "missing_axis_units",
                    "description": f"{which} label '{text}' carries no physical unit.",
                    "fix": "Use dimensionally explicit labels such as '1000 / T (K⁻¹)' and 'ln(k / s⁻¹)'.",
                }
            )
            break
    tiny = [(line, size) for line, size in font_sizes if size < contract.min_font_pt]
    if tiny:
        defects.append(
            {
                "id": "D_small_font",
                "line": tiny[0][0],
                "severity": "medium",
                "category": "font_below_minimum",
                "description": f"Declared fontsize {tiny[0][1]:g} pt is below the {contract.min_font_pt:g} pt floor.",
                "fix": f"Set every text element to >= {contract.min_font_pt:g} pt.",
            }
        )
    if not defects:
        notes.append("draft script scanned: no publication-export defect pattern detected")
    return defects, notes


# --------------------------------------------------------------------------- #
# result.json, QA report, audit invocation
# --------------------------------------------------------------------------- #


def _artifact_entry(path: Path, kind: str, output_dir: Optional[Path] = None) -> Dict[str, Any]:
    recorded = path.name
    if output_dir is not None:
        try:
            recorded = str(path.resolve().relative_to(output_dir.resolve()))
        except ValueError:
            recorded = path.name
    return {
        "name": path.name,
        "kind": kind,
        "path": recorded,
        "size_bytes": path.stat().st_size,
        "sha256": sha256_file(path),
    }


def _relativize_token(token: str, output_dir: Optional[Path]) -> str:
    """Keep recorded command lines portable: no build-host paths, no internal labels."""
    if not token or token.startswith("-"):
        return token
    candidate = Path(token)
    if not candidate.is_absolute():
        return _scrub_text(token)
    if output_dir is not None:
        try:
            return str(candidate.resolve().relative_to(output_dir.resolve()))
        except ValueError:
            pass
    if candidate.suffix in (".py", ".json", ".csv", ".tsv", ".md"):
        return candidate.name
    return _scrub_text(str(candidate))


_PATH_VALUE_FLAGS = {"--case", "--input", "--draft", "--result", "--qa-report"}


def portable_argv(argv: Sequence[str], output_dir: Optional[Path]) -> List[str]:
    """Record a reproducible command without host absolute paths."""
    recorded: List[str] = []
    for index, token in enumerate(argv):
        if index == 0:
            recorded.append(Path(token).name)
            continue
        previous = recorded[-1] if recorded else ""
        if previous == "--output-dir":
            recorded.append("/app/output")
        elif previous == "--audit-json":
            recorded.append("/app/work/" + (Path(token).name or "export_audit.json"))
        elif previous in _PATH_VALUE_FLAGS:
            recorded.append(Path(token).name)
        elif Path(token).is_absolute():
            recorded.append(_relativize_token(token, output_dir))
        else:
            recorded.append(_scrub_text(token))
    return recorded


def _ensure_contract_fields(
    payload: Dict[str, Any],
    required: Sequence[str],
    required_files: Sequence[str] = (),
    present_files: Sequence[str] = (),
) -> Dict[str, Any]:
    compliance = {"required": list(required), "present": [], "added_placeholder": []}
    for field_name in required:
        if field_name in payload:
            compliance["present"].append(field_name)
        else:
            payload[field_name] = None
            compliance["added_placeholder"].append(field_name)
    if required_files:
        required_names = [Path(name).name for name in required_files]
        present_names = [Path(name).name for name in present_files]
        compliance["required_files"] = required_names
        compliance["present_files"] = [name for name in required_names if name in present_names]
        compliance["missing_files"] = [name for name in required_names if name not in present_names]
    payload["output_contract_compliance"] = compliance
    return payload


def build_result_payload(
    contract: Contract,
    prepared: Optional[PreparedData],
    fits: Dict[str, Dict[str, Any]],
    measured: Dict[str, Any],
    errors: Sequence[Dict[str, Any]],
    warnings: Sequence[str],
    layout: Dict[str, Any],
    artifacts: Sequence[Dict[str, Any]],
    defects: Sequence[Dict[str, Any]],
    audit_block: Optional[Dict[str, Any]],
    schema_info: Dict[str, Any],
    status: str,
    visual_notes: Sequence[str] = (),
    script_name: Optional[str] = None,
) -> Dict[str, Any]:
    payload: Dict[str, Any] = {"status": status}
    if prepared is not None:
        method = method_of(next(iter(fits.values()))) if fits else "ols"
        parts = []
        for payload_series in prepared.series:
            fit = fits.get(payload_series["column"], {})
            if not fit:
                continue
            ea, ea_se = ea_of(fit, method_of(fit))
            parts.append(f"{payload_series['label']} Ea={ea:.2f}±{ea_se:.2f} kJ mol⁻¹")
        measured_dpi = (measured.get("png") or {}).get("dpi")
        dpi_text = f"{measured_dpi[0]:.4f}" if measured_dpi else "not measured"
        summary = (
            f"Generated a {contract.width_mm:g} × {contract.height_mm:g} mm figure at the "
            f"{contract.dpi} DPI target (PNG pHYs {dpi_text} DPI) "
            f"({', '.join(contract.formats)}); " + "; ".join(parts) +
            f"; method={method.upper()}; layout_issues={len(layout.get('issues', []))}."
        )
    else:
        summary = "Insufficient evidence: no figure was generated (see errors)."
    payload["summary"] = summary

    payload["defects_found"] = list(defects)
    payload["kinetics_fit"] = _kinetics_block(prepared, fits, method_of(next(iter(fits.values()))) if fits else "ols")
    payload["export_verification"] = {
        "mechanical_preflight": {
            "tool": "generator self-measurement + sibling export_audit.py preflight",
            "measured": measured,
            "error_count": len(errors),
            "warning_count": len(warnings),
            "errors": list(errors),
            "warnings": list(warnings),
        },
        "dpi_consistency": dpi_consistency(contract, measured),
        "layout_audit": layout,
        "spot_checks": {
            "png_rgb_opaque": measured.get("png", {}).get("mode") == "RGB",
            "png_dpi_matches_contract": bool(measured.get("png", {}).get("dpi"))
            and all(abs(float(value) - contract.dpi) <= 0.01 for value in measured["png"]["dpi"]),
            "pdf_no_type3": not measured.get("pdf", {}).get("has_type3_fonts", True),
            "pdf_embedded_fonts": measured.get("pdf", {}).get("has_embedded_fonts", False),
            "svg_editable_text": measured.get("svg", {}).get("editable_text", False),
            "svg_min_font_pt": measured.get("svg", {}).get("min_font_size_pt"),
            "svg_text_count_matches_scan": measured.get("svg", {}).get("text_element_count")
            == measured.get("svg", {}).get("text_element_count_static"),
        },
        "visual_verification": {
            "status": "operator_inspected" if visual_notes else "machine_layout_audit_only",
            "notes": list(visual_notes),
            "note": (
                "Operator inspection findings are recorded in notes and in export_qa_report.md."
                if visual_notes
                else "Operator visual inspection at 100% scale is still required; see export_qa_report.md."
            ),
        },
    }
    if audit_block is not None:
        payload["export_verification"]["sibling_audit"] = audit_block
    payload["artifacts"] = list(artifacts)
    payload["sources"] = _sources_block(contract)
    payload["uncertainties"] = _uncertainty_notes(prepared, fits, contract, measured)
    payload["contract"] = contract.describe()
    payload["data_schema"] = schema_info
    delivered_script = script_name or Path(sys.argv[0]).name
    payload["generator"] = {
        "script": delivered_script,
        "executed_script": Path(sys.argv[0]).name,
        "argv": portable_argv(sys.argv, contract.output_dir),
        "argv_note": "host absolute paths normalized; --output-dir shown as /app/output",
        "python": sys.version.split()[0],
        "matplotlib": matplotlib.__version__,
        "numpy": np.__version__,
    }
    present_files = [artifact.get("name") for artifact in payload["artifacts"] if artifact.get("name")]
    payload = _scrub_payload(payload)
    return _ensure_contract_fields(payload, contract.result_fields, contract.required_files, present_files)


def _kinetics_block(
    prepared: Optional[PreparedData], fits: Dict[str, Dict[str, Any]], method: str
) -> Dict[str, Any]:
    block: Dict[str, Any] = {
        "gas_constant_R_J_mol_K": R_GAS_J_MOL_K,
        "error_propagation_formula": "sigma_{ln k} ≈ sigma_k / k",
        "method_plotted": method.upper(),
        "series": {},
    }
    if prepared is None:
        return block
    for payload_series in prepared.series:
        fit = fits.get(payload_series["column"])
        if fit:
            block["series"][payload_series["label"]] = {
                "column": payload_series["column"],
                "sd_column": payload_series["sd_column"],
                **fit,
            }
    if len(prepared.series) == 2:
        first, second = prepared.series
        fit_first = fits[first["column"]]
        fit_second = fits[second["column"]]
        ea_first, se_first = ea_of(fit_first, method_of(fit_first))
        ea_second, se_second = ea_of(fit_second, method_of(fit_second))
        block["comparison"] = {
            "delta_Ea_second_minus_first_kJ_mol": ea_second - ea_first,
            "delta_Ea_se_kJ_mol": math.hypot(se_first, se_second),
            "first_series": first["label"],
            "second_series": second["label"],
            "Ea_reduction_pct": ((ea_first - ea_second) / ea_first * 100.0) if ea_first else None,
            "rate_ratio_max_over_min": float(np.max(prepared.series[1]["k"] / prepared.series[0]["k"]))
            if np.all(prepared.series[0]["k"] > 0) else None,
        }
    return block


def _sources_block(contract: Contract) -> List[Dict[str, Any]]:
    sources: List[Dict[str, Any]] = []
    for label, path in (("input_csv", contract.input_csv), ("draft_script", contract.draft_path),
                        ("case_json", contract.case_path)):
        if path and Path(path).is_file():
            entries = {
                "name": Path(path).name,
                "role": label,
                "path": Path(path).name,
                "path_kind": "basename",
                "sha256": sha256_file(Path(path)),
            }
            sources.append(entries)
    return sources


def _uncertainty_notes(
    prepared: Optional[PreparedData],
    fits: Dict[str, Dict[str, Any]],
    contract: Contract,
    measured: Dict[str, Any],
) -> List[str]:
    notes: List[str] = []
    if prepared is None:
        return ["No figure was produced, so no quantitative uncertainty statement applies."]
    for payload_series in prepared.series:
        fit = fits.get(payload_series["column"])
        if not fit or not fit.get("wls"):
            notes.append(
                f"{payload_series['label']}: no usable SD column, so the plotted +/- is the OLS residual SE; "
                "it does not represent replicate-to-replicate experimental uncertainty."
            )
            continue
        chi2_red = fit["wls"]["chi2_reduced"]
        if math.isfinite(chi2_red) and chi2_red < 0.1:
            notes.append(
                f"{payload_series['label']}: reduced chi-squared = {chi2_red:.3g} (dof={fit['dof']}); the tabulated "
                "means scatter far less than the quoted per-point SD, so OLS residual SE "
                f"({fit['ols']['Ea_se_kJ_mol']:.4f} kJ mol⁻¹) understates uncertainty. The figure reports the "
                f"formally propagated WLS SE ({fit['wls']['Ea_se_propagated_kJ_mol']:.4f} kJ mol⁻¹), which is conservative."
            )
    if prepared.series and prepared.series[0]["sd"] is not None:
        mean_sd = float(np.mean([fit.get("mean_relative_sd_pct") or 0.0 for fit in fits.values()]))
        notes.append(
            f"First-order propagation sigma_{{ln k}} ≈ sigma_k / k is accurate to O((sigma_k/k)^2); "
            f"the mean per-point relative SD is {mean_sd:.2f}%, i.e. a ~{mean_sd**2 / 100:.2f}% asymmetry in the error bars."
        )
    if measured.get("png", {}).get("pixels"):
        exact = contract.width_mm / MM_PER_INCH * contract.dpi
        actual_dpi = (measured.get("png") or {}).get("dpi") or [contract.dpi, contract.dpi]
        notes.append(
            f"PNG pHYs stores integer pixels per metre, so the requested {contract.dpi} DPI is written as "
            f"{int(round(contract.dpi / 0.0254))} px/m = {actual_dpi[0]:.4f} DPI (relative offset 2e-6); "
            f"the raster is rendered at the requested DPI, not at a lower one."
        )
        notes.append(
            f"Integer pixel rounding at {contract.dpi} DPI maps {contract.width_mm:g} mm ({exact:.2f} px) to "
            f"{measured['png']['pixels'][0]} px; PDF and SVG keep the exact vector width."
        )
    for warning in prepared.warnings:
        notes.append(f"Data handling: {warning}")
    return notes


def write_qa_report(
    path: Path,
    contract: Contract,
    prepared: Optional[PreparedData],
    fits: Dict[str, Dict[str, Any]],
    measured: Dict[str, Any],
    errors: Sequence[Dict[str, Any]],
    warnings: Sequence[str],
    layout: Dict[str, Any],
    defects: Sequence[Dict[str, Any]],
    schema_info: Dict[str, Any],
    artifacts: Sequence[Dict[str, Any]],
    audit_block: Optional[Dict[str, Any]],
    visual_notes: Sequence[str],
    script_name: Optional[str] = None,
) -> None:
    method = method_of(next(iter(fits.values()))) if fits else "ols"
    delivered_script = script_name or "export_figure_fixed.py"
    measured_dpi = (measured.get("png") or {}).get("dpi")
    dpi_text = f"{measured_dpi[0]:.4f}" if measured_dpi else "not measured"
    lines: List[str] = []
    lines.append("# Export QA & Remediation Report")
    lines.append("")
    lines.append(
        f"Generated by the deterministic contract generator (`{delivered_script}`) for the contract "
        f"`{contract.width_mm:g} × {contract.height_mm:g} mm` at the `{contract.dpi} DPI` target "
        f"(PNG pHYs `{dpi_text}` DPI; {', '.join(contract.formats)})."
    )
    lines.append("")
    lines.append("## 1. Contract resolution")
    lines.append("")
    lines.append("| Item | Resolved value | Source |")
    lines.append("|---|---|---|")
    lines.append(f"| Figure width | {contract.width_mm:g} mm | {contract.notes[0] if contract.notes else 'default'} |")
    lines.append(f"| Figure height | {contract.height_mm:g} mm (max {contract.max_height_mm:g} mm) | {contract.notes[1] if len(contract.notes) > 1 else 'default'} |")
    lines.append(f"| Raster DPI | {contract.dpi} target; measured PNG pHYs {dpi_text} | {contract.notes[2] if len(contract.notes) > 2 else 'default'} |")
    lines.append(f"| Minimum font | {contract.min_font_pt:g} pt | {contract.notes[3] if len(contract.notes) > 3 else 'default'} |")
    lines.append(f"| Formats | {', '.join(contract.formats)} | required_files / required_formats |")
    lines.append(f"| Output prefix | `{contract.prefix}` | contract |")
    lines.append("")
    lines.append("## 2. Input provenance and runtime schema")
    lines.append("")
    lines.append("| Source | SHA-256 |")
    lines.append("|---|---|")
    for source in _sources_block(contract):
        lines.append(f"| `{source['name']}` | `{source['sha256']}` |")
    lines.append("")
    lines.append(f"Detected columns: inverse temperature `{schema_info.get('inv_column')}`, "
                 f"temperature (degC) `{schema_info.get('temp_c_column')}`, "
                 f"temperature (K) `{schema_info.get('temp_k_column')}`.")
    for note in schema_info.get("notes", []):
        lines.append(f"- {note}")
    if prepared is not None:
        lines.append("")
        lines.append("| Series column | Label | SD column | Usable rows |")
        lines.append("|---|---|---|---|")
        for payload_series in prepared.series:
            lines.append(
                f"| `{payload_series['column']}` | {payload_series['label']} | "
                f"`{payload_series['sd_column'] or '—'}` | {len(payload_series['x'])} |"
            )
    lines.append("")
    lines.append("## 3. Draft-script defect diagnosis")
    lines.append("")
    if defects:
        lines.append("| ID | Line | Severity | Defect | Fix |")
        lines.append("|---|---|---|---|---|")
        for defect in defects:
            lines.append(
                f"| {defect['id']} | {defect.get('line') or '—'} | {defect['severity']} | "
                f"{defect['description']} | {defect['fix']} |"
            )
    else:
        lines.append("No draft script was supplied or no defect pattern was detected.")
    lines.append("")
    lines.append("## 4. Arrhenius fits (computed from the input data)")
    lines.append("")
    if prepared is not None and fits:
        lines.append("| Series | Method | Ea (kJ mol⁻¹) | SE(Ea) | ln A | R² | χ²ν | dof |")
        lines.append("|---|---|---|---|---|---|---|---|")
        for payload_series in prepared.series:
            fit = fits.get(payload_series["column"])
            if not fit:
                continue
            ols = fit["ols"]
            lines.append(
                f"| {payload_series['label']} | OLS | {ols['Ea_kJ_mol']:.4f} | {ols['Ea_se_kJ_mol']:.4f} | "
                f"{ols['intercept_ln_A']:.4f} | {ols['R2']:.9f} | — | {fit['dof']} |"
            )
            if fit.get("wls"):
                wls = fit["wls"]
                lines.append(
                    f"| {payload_series['label']} | WLS | {wls['Ea_kJ_mol']:.4f} | "
                    f"{wls['Ea_se_propagated_kJ_mol']:.4f} | {wls['intercept_ln_A']:.4f} | "
                    f"{wls['R2_weighted']:.9f} | {wls['chi2_reduced']:.3g} | {fit['dof']} |"
                )
        if len(prepared.series) == 2:
            first, second = prepared.series
            fit_first, fit_second = fits[first["column"]], fits[second["column"]]
            ea_first, se_first = ea_of(fit_first, method_of(fit_first))
            ea_second, se_second = ea_of(fit_second, method_of(fit_second))
            lines.append("")
            lines.append(
                f"ΔEa ({second['label']} − {first['label']}) = **{_signed(ea_second - ea_first, 2)} ± "
                f"{math.hypot(se_first, se_second):.2f} kJ mol⁻¹** ({method.upper()} propagated SE)."
            )
    else:
        lines.append("No fit was computed.")
    lines.append("")
    lines.append("## 5. Export verification")
    lines.append("")
    lines.append("| File | Measured property | Value |")
    lines.append("|---|---|---|")
    if "png" in measured:
        png = measured["png"]
        lines.append(f"| `{Path(contract.prefix).name}.png` | Pixels | {png.get('pixels')} |")
        lines.append(f"| | DPI (pHYs, measured) | {png.get('dpi')} (target {contract.dpi}; integer px/m encoding) |")
        lines.append(f"| | pHYs encoding | {int(round(contract.dpi / 0.0254))} px/m = {dpi_text} DPI |")
        lines.append(f"| | Physical size | {png.get('size_mm')} mm |")
        lines.append(f"| | Colour mode / alpha | {png.get('mode')} / {png.get('has_alpha_channel')} |")
        lines.append(f"| | Border non-white fraction | {png.get('border_nonwhite_fraction')} |")
    if "pdf" in measured:
        pdf = measured["pdf"]
        lines.append(f"| `{Path(contract.prefix).name}.pdf` | Page size | {pdf.get('size_mm')} mm ({pdf.get('size_pt')} pt) |")
        lines.append(f"| | Pages / fonts | {pdf.get('pages')} / {pdf.get('fonts')} |")
        lines.append(f"| | Embedded font streams / Type 3 | {pdf.get('embedded_font_streams')} / {pdf.get('has_type3_fonts')} |")
    if "svg" in measured:
        svg = measured["svg"]
        lines.append(f"| `{Path(contract.prefix).name}.svg` | viewBox size | {svg.get('size_mm')} mm |")
        lines.append(f"| | `<text>` elements / embedded images | {svg.get('text_element_count')} / {svg.get('embedded_image_count')} |")
        lines.append(f"| | Min / max font size | {svg.get('min_font_size_pt')} / {svg.get('max_font_size_pt')} pt |")
    lines.append("")
    lines.append(f"Self-check errors: **{len(errors)}**; warnings: **{len(warnings)}**.")
    if errors:
        lines.append("")
        for error in errors:
            lines.append(f"- ERROR `{error['code']}`: {error['message']}")
    for warning in warnings:
        lines.append(f"- warning: {warning}")
    lines.append("")
    lines.append("## 6. Layout audit (matplotlib renderer geometry)")
    lines.append("")
    lines.append(f"Issues detected: **{len(layout.get('issues', []))}**; layout attempts evaluated: "
                 f"{len(layout.get('attempts', []))}; chosen: `{layout.get('chosen')}`.")
    for issue in layout.get("issues", []):
        lines.append(f"- {issue}")
    if audit_block is not None:
        lines.append("")
        lines.append("## 7. Sibling preflight audit (`export_audit.py`)")
        lines.append("")
        lines.append(f"- Command: `{audit_block.get('command')}`")
        lines.append(f"- Errors: **{audit_block.get('error_count')}**, warnings: **{audit_block.get('warning_count')}**")
        if audit_block.get("report_path"):
            lines.append(f"- Report: `{audit_block.get('report_path')}`")
        else:
            lines.append("- The audit JSON stays outside the delivered file set; its error and warning "
                         "records are embedded in `result.json` under `export_verification.sibling_audit`.")
    lines.append("")
    lines.append("## 8. Operator visual QA")
    lines.append("")
    if visual_notes:
        for note in visual_notes:
            lines.append(f"- {note}")
    else:
        lines.append("- Not performed by the generator: inspect the PNG at 100% and a 300 DPI `pdftoppm` render, "
                     "then re-run with `--visual-note` to record the findings here.")
    lines.append("")
    lines.append("## 9. Artifacts")
    lines.append("")
    lines.append("| Artifact | Bytes | SHA-256 |")
    lines.append("|---|---|---|")
    for artifact in artifacts:
        digest = artifact.get("sha256") or "—"
        lines.append(f"| `{artifact['name']}` | {artifact['size_bytes']} | `{digest}` |")
    lines.append("")
    lines.append("- `result.json` lists all contract files, including this report and the delivered `.py` "
                 "script, with real byte sizes and SHA-256 digests. `result.json` itself cannot contain its "
                 "own final digest (the hash would change the bytes); its exact byte size is recorded and "
                 "its final SHA-256 is written to the external release verification after the last write.")
    lines.append("")
    path.write_text(_scrub_text("\n".join(lines) + "\n"), encoding="utf-8")


def run_sibling_audit(
    figures: Sequence[Path], result_json: Path, contract: Contract, report_path: Path
) -> Optional[Dict[str, Any]]:
    audit_script = Path(__file__).resolve().parent / "export_audit.py"
    if not audit_script.is_file() or not figures:
        return None
    command = [
        sys.executable,
        str(audit_script),
        *[str(path) for path in figures],
        "--min-dpi",
        str(contract.dpi),
        "--result",
        str(result_json),
        "--output",
        str(report_path),
    ]
    if contract.journal:
        command.extend(["--journal", contract.journal, "--column", "single"])
    try:
        completed = subprocess.run(command, capture_output=True, text=True, timeout=300)
    except Exception as exc:  # pragma: no cover - defensive
        return {"command": "python3 export_audit.py", "error": _scrub_text(str(exc))}
    display_command = ["python3", "export_audit.py"]
    tokens = command[2:]
    for index, token in enumerate(tokens):
        if index > 0 and tokens[index - 1] == "--output":
            display_command.append("/app/work/" + Path(token).name)
        elif token == sys.executable:
            display_command.append("python3")
        else:
            display_command.append(_relativize_token(token, contract.output_dir))
    payload: Dict[str, Any] = {
        "command": " ".join(display_command),
        "exit_code": completed.returncode,
        "audit_json_delivered": False,
    }
    if report_path.is_file():
        try:
            report = json.loads(report_path.read_text(encoding="utf-8"))
            payload["error_count"] = report.get("error_count")
            payload["warning_count"] = report.get("warning_count")
            payload["errors"] = report.get("errors", [])
            payload["warnings"] = report.get("warnings", [])
        except Exception as exc:
            payload["error"] = f"could not parse audit report: {exc}"
    else:
        payload["error"] = "audit report not written"
        payload["stderr"] = _scrub_text(completed.stderr[-2000:])
    return payload


# --------------------------------------------------------------------------- #
# CLI
# --------------------------------------------------------------------------- #


def write_result_json(path: Path, payload: Dict[str, Any]) -> int:
    """Write result.json with an exact self-artifact size.

    A JSON file can carry the byte size of its own final serialization if the
    numeric width is stable: iterate until len(str(size)) matches the serialized
    length. The digest of the file itself is reported externally.
    """
    artifacts = payload.get("artifacts")
    self_entry = None
    if isinstance(artifacts, list):
        self_entry = next(
            (item for item in artifacts if isinstance(item, dict) and item.get("name") == path.name),
            None,
        )
    path.parent.mkdir(parents=True, exist_ok=True)
    size = 0
    data = ""
    for _ in range(12):
        if self_entry is not None:
            self_entry["size_bytes"] = size
        data = json.dumps(payload, indent=2, ensure_ascii=False) + "\n"
        actual = len(data.encode("utf-8"))
        if self_entry is None or (actual == size and len(str(actual)) == len(str(size))):
            path.write_text(data, encoding="utf-8")
            return actual
        size = actual
    path.write_text(data, encoding="utf-8")
    return len(data.encode("utf-8"))


def parse_args(argv: Optional[Sequence[str]] = None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        description="Deterministic contract-driven publication figure generator (PNG/PDF/SVG)."
    )
    parser.add_argument("--case", type=Path, default=None,
                        help="case.json / output_contract (auto-detected next to --input if omitted).")
    parser.add_argument("--input", type=Path, default=None, help="Input CSV/TSV with the kinetics table.")
    parser.add_argument("--draft", type=Path, default=None, help="Optional draft script to diagnose.")
    parser.add_argument("--output-dir", type=Path, default=None, help="Directory for the exported files.")
    parser.add_argument("--prefix", type=str, default=None, help="Output filename stem.")
    parser.add_argument("--width-mm", type=float, default=None, help="Override the contract width.")
    parser.add_argument("--height-mm", type=float, default=None, help="Override the contract height.")
    parser.add_argument("--dpi", type=int, default=None, help="Override the contract DPI.")
    parser.add_argument("--min-font-pt", type=float, default=None, help="Override the minimum font size.")
    parser.add_argument("--formats", type=str, default=None, help="Comma-separated formats (png,pdf,svg,tiff,eps).")
    parser.add_argument("--result", type=Path, default=None, help="result.json path (default <output-dir>/result.json).")
    parser.add_argument("--qa-report", type=Path, default=None, help="QA report path (default: when required by contract).")
    parser.add_argument("--audit-json", type=Path, default=None, help="Where the sibling audit JSON is written.")
    parser.add_argument("--no-audit", action="store_true", help="Skip the sibling export_audit.py invocation.")
    parser.add_argument("--copy-script", action="store_true",
                        help="Force the mirror of the contract-named .py (automatic by default).")
    parser.add_argument("--no-script-copy", action="store_true",
                        help="Suppress the automatic mirror under the contract's .py filename.")
    parser.add_argument("--visual-note", action="append", default=[], help="Record an operator visual QA finding.")
    parser.add_argument("--strict", action="store_true", help="Exit non-zero on verification failure / insufficient evidence.")
    parser.add_argument("--quiet", action="store_true", help="Only print the output directory.")
    return parser.parse_args(argv)


def _insufficient_result(
    contract: Contract, problems: Sequence[str], schema: Optional[Schema]
) -> Dict[str, Any]:
    payload: Dict[str, Any] = {
        "status": "insufficient_evidence",
        "summary": "Insufficient evidence to generate an honest figure: " + "; ".join(problems),
        "defects_found": [],
        "kinetics_fit": None,
        "export_verification": {
            "mechanical_preflight": {
                "error_count": 0,
                "warning_count": 0,
                "errors": [],
                "warnings": [],
                "measured": {},
            },
            "layout_audit": None,
            "spot_checks": {},
            "visual_verification": {"status": "not_applicable"},
        },
        "artifacts": [],
        "sources": _sources_block(contract),
        "uncertainties": [
            "No figure was produced. Reporting insufficient evidence is intentional: fabricating a figure "
            "would misrepresent the input data."
        ],
        "errors": [{"code": "insufficient_evidence", "message": problem} for problem in problems],
        "contract": contract.describe(),
        "data_schema": {
            "inv_column": schema.inv_column if schema else None,
            "temp_c_column": schema.temp_c_column if schema else None,
            "temp_k_column": schema.temp_k_column if schema else None,
            "rate_columns": [spec.column for spec in schema.series] if schema else [],
            "notes": schema.notes if schema else [],
            "problems": schema.problems if schema else [],
        },
    }
    payload = _scrub_payload(payload)
    return _ensure_contract_fields(payload, contract.result_fields)


def main(argv: Optional[Sequence[str]] = None) -> int:
    args = parse_args(argv)

    case_obj: Any = None
    case_path = args.case
    if case_path is None and args.input is not None:
        sibling = args.input.parent / "case.json"
        if sibling.is_file():
            case_path = sibling
    if case_path is None and Path("case.json").is_file():
        case_path = Path("case.json")
    if case_path is not None:
        case_path = case_path.resolve()
        case_obj = read_json(case_path)

    contract = contract_from_case(case_obj, case_path) if case_obj is not None else Contract()
    if case_obj is None:
        contract.notes.append("no case.json supplied; CLI arguments and documented defaults used")

    if args.input is not None:
        contract.input_csv = args.input.resolve()
    if args.draft is not None:
        contract.draft_path = args.draft.resolve()
    if args.output_dir is not None:
        contract.output_dir = args.output_dir.resolve()
    elif contract.output_dir is None:
        contract.output_dir = Path.cwd()
    if args.prefix:
        contract.prefix = args.prefix
    if args.width_mm:
        contract.width_mm = args.width_mm
    if args.height_mm:
        contract.height_mm = min(args.height_mm, contract.max_height_mm)
    if args.dpi:
        contract.dpi = args.dpi
    if args.min_font_pt:
        contract.min_font_pt = max(DEFAULT_MIN_FONT_PT, args.min_font_pt)
    if args.formats:
        requested = [part.strip().lower() for part in args.formats.split(",") if part.strip()]
        contract.formats = [fmt for fmt in requested if fmt in SUPPORTED_FORMATS] or contract.formats
    if not contract.prefix:
        contract.prefix = f"figure_{contract.width_mm:g}mm"

    output_dir = contract.output_dir
    output_dir.mkdir(parents=True, exist_ok=True)
    result_path = args.result or (output_dir / "result.json")
    audit_path = args.audit_json or (
        Path(tempfile.gettempdir()) / f"export_audit_{contract.prefix}.json"
    )

    schema_info: Dict[str, Any] = {}
    if not RENDER_ENGINE_AVAILABLE:
        problems = [
            "matplotlib/numpy is unavailable in this environment "
            f"({RENDER_ENGINE_ERROR}); no figure was produced because a placeholder or "
            "fabricated raster would misrepresent the output"
        ]
        payload = _insufficient_result(contract, problems, None)
        payload["errors"][0]["code"] = "missing_render_engine"
        payload["summary"] = (
            "Environment gap: matplotlib/numpy is not importable, so the contract figure set "
            "cannot be generated. Install the plotting stack or run in an environment that "
            "ships it; do not substitute a placeholder image."
        )
        result_path.write_text(json.dumps(payload, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
        sys.stderr.write("environment_gap: " + RENDER_ENGINE_ERROR + "\n")
        if not args.quiet:
            print(json.dumps({"status": "insufficient_evidence", "reason": "missing_render_engine",
                              "result_json": str(result_path)}))
        return 3 if args.strict else 0

    if contract.input_csv is None or not Path(contract.input_csv).is_file():
        problems = [f"input CSV not found: {contract.input_csv}"]
        payload = _insufficient_result(contract, problems, None)
        result_path.write_text(json.dumps(payload, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
        sys.stderr.write("insufficient_evidence: " + "; ".join(problems) + "\n")
        if not args.quiet:
            print(json.dumps({"status": "insufficient_evidence", "result_json": str(result_path)}))
        return 3 if args.strict else 0

    try:
        fieldnames, rows, load_notes = load_table(Path(contract.input_csv))
    except Exception as exc:
        problems = [f"could not read {contract.input_csv}: {exc}"]
        payload = _insufficient_result(contract, problems, None)
        result_path.write_text(json.dumps(payload, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
        sys.stderr.write("insufficient_evidence: " + "; ".join(problems) + "\n")
        return 3 if args.strict else 0

    schema = resolve_schema(fieldnames, contract)
    schema_info = {
        "fieldnames": list(fieldnames),
        "inv_column": schema.inv_column,
        "temp_c_column": schema.temp_c_column,
        "temp_k_column": schema.temp_k_column,
        "rate_columns": [spec.column for spec in schema.series],
        "sd_columns": [spec.sd_column for spec in schema.series if spec.sd_column],
        "notes": load_notes + schema.notes,
        "problems": schema.problems,
    }

    if schema.problems:
        payload = _insufficient_result(contract, schema.problems, schema)
        payload["data_schema"].update({"fieldnames": list(fieldnames)})
        result_path.write_text(json.dumps(payload, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
        sys.stderr.write("insufficient_evidence: " + "; ".join(schema.problems) + "\n")
        if not args.quiet:
            print(json.dumps({"status": "insufficient_evidence", "result_json": str(result_path),
                              "detected_columns": list(fieldnames)}, ensure_ascii=False))
        return 3 if args.strict else 0

    prepared, problems = prepare_data(fieldnames, rows, schema, contract)
    if prepared is None:
        payload = _insufficient_result(contract, problems or ["data preparation failed"], schema)
        result_path.write_text(json.dumps(payload, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
        sys.stderr.write("insufficient_evidence: " + "; ".join(problems or ["data preparation failed"]) + "\n")
        return 3 if args.strict else 0

    fits: Dict[str, Dict[str, Any]] = {}
    for payload_series in prepared.series:
        fits[payload_series["column"]] = fit_arrhenius(
            payload_series["x"], payload_series["k"], payload_series["sd"]
        )

    defects, defect_notes = diagnose_draft(contract.draft_path, contract)

    try:
        render, layout_issues = render_with_repair(prepared, fits, contract)
    except Exception as exc:  # pragma: no cover - defensive
        payload = _insufficient_result(contract, [f"figure rendering failed: {exc}"], schema)
        result_path.write_text(json.dumps(payload, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
        sys.stderr.write(f"rendering failed: {exc}\n")
        return 1 if args.strict else 0

    paths = export_outputs(render, contract, output_dir)
    measured, errors, warnings = verify_exports(paths, contract, layout_issues)

    layout_block = {
        "issues": [issue for issue in layout_issues],
        "attempts": render.get("layout_attempts", []),
        "chosen": render.get("chosen_layout"),
        "chosen_legend_loc": render.get("legend_loc"),
        "chosen_note_loc": render.get("note_loc"),
        "chosen_height_mm": render.get("height_mm"),
        "axis_limits": {
            "xlim": [float(value) for value in render["ax"].get_xlim()],
            "ylim": [float(value) for value in render["ax"].get_ylim()],
        },
        "note_lines": list(render.get("note_lines", [])),
    }

    # Provisional result.json so the sibling audit can verify declared artifacts.
    status = "completed" if not errors else "verification_failed"
    provisional = build_result_payload(
        contract, prepared, fits, measured, errors, warnings, layout_block,
        [], defects, None, schema_info, status, args.visual_note,
    )
    provisional["defects_found"] = defects
    result_path.parent.mkdir(parents=True, exist_ok=True)
    result_path.write_text(json.dumps(provisional, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")

    audit_block = None
    if not args.no_audit:
        audit_block = run_sibling_audit(list(paths.values()), result_path, contract, audit_path)

    # Contract-named script plus QA report plus result.json: every name in
    # required_files is delivered, not just the three figure formats.
    script_name: Optional[str] = None
    if contract.required_files:
        script_name = next(
            (Path(name).name for name in contract.required_files if Path(name).suffix.lower() == ".py"),
            None,
        )
    if script_name and not args.no_script_copy:
        mirrored = output_dir / script_name
        if mirrored.resolve() != Path(__file__).resolve():
            mirrored.write_bytes(Path(__file__).read_bytes())

    entry_by_name: Dict[str, Dict[str, Any]] = {}
    for key, path in paths.items():
        entry_by_name[path.name] = _artifact_entry(path, key, output_dir)
    if script_name and (output_dir / script_name).is_file():
        entry_by_name[script_name] = _artifact_entry(output_dir / script_name, "generator", output_dir)

    qa_path = args.qa_report
    if qa_path is None and any(Path(name).name.lower().endswith(".md") for name in contract.required_files):
        qa_path = output_dir / next(
            Path(name).name for name in contract.required_files if Path(name).suffix.lower() == ".md"
        )
    if qa_path is not None:
        qa_table = [
            entry_by_name[name]
            for name in [Path(item).name for item in contract.required_files]
            if name in entry_by_name
        ]
        write_qa_report(
            qa_path, contract, prepared, fits, measured, errors, warnings, layout_block,
            defects, schema_info, qa_table, audit_block, args.visual_note, script_name,
        )
        entry_by_name[qa_path.name] = _artifact_entry(qa_path, "qa_report", output_dir)

    # Add the self artifact last: its own digest cannot be embedded (writing the
    # digest changes the bytes); the byte size is made exact by fixed-point
    # serialization and the final digest goes to the external verification.
    entry_by_name[result_path.name] = {
        "name": result_path.name,
        "kind": "result",
        "path": result_path.name,
        "size_bytes": 0,
        "sha256": None,
        "self_reference": True,
        "sha256_note": (
            "A file cannot contain the SHA-256 of its own final bytes. Every other listed "
            "artifact carries a digest computed from the delivered file; this file's exact "
            "byte size is recorded here and its final SHA-256 is reported in the external "
            "release verification after the last write."
        ),
    }
    artifact_names = [Path(item).name for item in contract.required_files]
    artifacts: List[Dict[str, Any]] = [
        entry_by_name[name] for name in artifact_names if name in entry_by_name
    ]
    artifacts += [entry for name, entry in entry_by_name.items() if name not in artifact_names]

    payload = build_result_payload(
        contract, prepared, fits, measured, errors, warnings, layout_block,
        artifacts, defects, audit_block, schema_info, status, args.visual_note, script_name,
    )
    payload["defects_found"] = defects
    payload["defect_scan"] = {
        "draft_script": Path(contract.draft_path).name if contract.draft_path else None,
        "notes": defect_notes,
    }
    write_result_json(result_path, payload)

    stdout_payload = {
        "status": status,
        "output_dir": str(output_dir),
        "result_json": str(result_path),
        "figures": {key: str(path) for key, path in paths.items()},
        "artifacts": len(artifacts),
        "self_check_errors": len(errors),
        "self_check_warnings": len(warnings),
        "sibling_audit": None if audit_block is None else {
            "errors": audit_block.get("error_count"),
            "warnings": audit_block.get("warning_count"),
            "audit_json_delivered": audit_block.get("audit_json_delivered"),
        },
    }
    if args.quiet:
        print(str(output_dir))
    else:
        print(json.dumps(stdout_payload, indent=2, ensure_ascii=True))

    if errors:
        return 1 if args.strict else 0
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
