#!/usr/bin/env python3
"""Export one Matplotlib make_figure() result and inspect the actual artifact."""
from __future__ import annotations

import argparse
from contextlib import contextmanager
import importlib.util
import io
import json
import logging
import math
import os
from pathlib import Path
import re
import subprocess
import sys
import tempfile
import warnings

import matplotlib
matplotlib.use("Agg")
from matplotlib import font_manager
from matplotlib.backends.backend_agg import FigureCanvasAgg
from matplotlib.figure import Figure
from matplotlib.text import Text
from PIL import Image

from export_audit import detect_magic_format, inspect_eps, inspect_tiff, sha256_file


FORMATS = {".tif": "TIFF", ".tiff": "TIFF", ".pdf": "PDF", ".eps": "EPS"}
COMPRESSION = {
    "raw": "raw", "uncompressed": "raw", "none": "raw",
    "lzw": "tiff_lzw", "tifflzw": "tiff_lzw",
    "deflate": "tiff_adobe_deflate", "zip": "tiff_adobe_deflate",
    "zlib": "tiff_adobe_deflate", "tiffadobedeflate": "tiff_adobe_deflate",
    "tiffdeflate": "tiff_adobe_deflate", "packbits": "packbits", "jpeg": "jpeg",
}
COLOR_MODES = {"rgb": "RGB", "rgba": "RGBA", "cmyk": "CMYK", "grayscale": "L",
               "greyscale": "L", "grey": "L", "gray": "L", "l": "L", "la": "LA"}
ALIASES = {
    "file_name": ("filename", "output_filename"),
    "format": ("file_format", "output_format"),
    "size_mm": ("physical_size_mm", "dimensions_mm"),
    "width_mm": ("figure_width_mm",), "height_mm": ("figure_height_mm",),
    "dpi": ("resolution_dpi", "required_dpi"),
    "min_dpi": ("minimum_dpi", "min_resolution_dpi"),
    "color_mode": ("colour_mode", "color_space", "colorspace", "colour_space"),
    "compression": ("tiff_compression",),
    "transparent": ("transparency", "allow_transparency", "preserve_transparency"),
    "embed_fonts": ("font_embedding", "fonts_embedded", "embedded_fonts", "require_embedded_fonts"),
    "allow_type3_fonts": ("allow_type3",),
    "preserve_vector": ("vector", "vector_required", "retain_vectors", "require_vector", "keep_vector"),
    "min_line_width_pt": ("min_linewidth_pt", "minimum_line_width_pt", "line_width_min_pt"),
    "min_font_size_pt": ("minimum_font_size_pt", "min_font_pt"),
    "font_family": ("font", "font_name"),
    "max_file_size_bytes": ("max_bytes",), "max_file_size_kb": ("max_size_kb",),
    "max_file_size_mb": ("max_size_mb",),
}
OPTIONAL_METADATA = {"output_contract", "description", "notes", "task_id", "case_id", "schema_version"}


def token(value):
    return re.sub(r"[^a-z0-9]", "", str(value).lower())


def number(value):
    if isinstance(value, bool):
        raise ValueError(f"Expected a positive number, got {value!r}")
    result = float(value)
    if not math.isfinite(result) or result <= 0:
        raise ValueError(f"Expected a positive finite number, got {value!r}")
    return result


def boolean(value):
    if isinstance(value, bool):
        return value
    normalized = token(value)
    if normalized in {"true", "yes", "required", "preserve", "transparent", "enabled", "keep"}:
        return True
    if normalized in {"false", "no", "none", "flatten", "opaque", "disabled", "forbidden", "remove"}:
        return False
    raise ValueError(f"Expected a boolean policy, got {value!r}")


class Preflight:
    def __init__(self, raw):
        self.raw = raw
        self.errors = []
        self.values = {}
        self.keys = {}
        self.checks = {}
        for field, alternatives in ALIASES.items():
            matches = [key for key in (field, *alternatives) if key in raw]
            if matches:
                self.keys[field] = matches
                self.values[field] = raw[matches[0]]
                if any(raw[key] != raw[matches[0]] for key in matches[1:]):
                    raise ValueError(f"Conflicting requirements for {field}: {matches}")
        used = OPTIONAL_METADATA.union(key for keys in self.keys.values() for key in keys)
        for key in raw.keys() - used:
            self.checks[key] = {"required": raw[key], "measured": None, "pass": False,
                                "method": "unsupported requirement"}
        for field in self.keys:
            self.record(field, None, False, "not measured")

    def record(self, field, value, passed, method, required=True):
        for key in self.keys.get(field, [field]):
            self.checks[key] = {"required": self.raw.get(key, required), "measured": value,
                                "pass": bool(passed), "method": method}

    def report(self, file_name):
        return {"file_name": file_name, "checks": self.checks, "errors": self.errors,
                "all_pass": bool(self.checks) and all(item["pass"] for item in self.checks.values())
                and not self.errors}


@contextmanager
def plot_directory(path):
    original = Path.cwd()
    os.chdir(path)
    sys.path.insert(0, str(path))
    try:
        yield
    finally:
        sys.path.remove(str(path))
        os.chdir(original)


def load_figure(script):
    spec = importlib.util.spec_from_file_location("_journal_input", script)
    if spec is None or spec.loader is None:
        raise ValueError("Unable to read the Python plotting module")
    module = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = module
    try:
        spec.loader.exec_module(module)
        factory = getattr(module, "make_figure", None)
        if not callable(factory):
            raise ValueError("Input script must expose make_figure()")
        figure = factory()
        if not isinstance(figure, Figure):
            raise ValueError("make_figure() must return a matplotlib.figure.Figure")
        return figure
    finally:
        sys.modules.pop(spec.name, None)


def configure_figure(figure, values):
    width, height = figure.get_size_inches() * 25.4
    if "size_mm" in values:
        requested = values["size_mm"]
        if not isinstance(requested, (tuple, list)) or len(requested) != 2:
            raise ValueError("size_mm must be [width_mm, height_mm]")
        width, height = map(number, requested)
    if "width_mm" in values:
        width = number(values["width_mm"])
    if "height_mm" in values:
        height = number(values["height_mm"])
    figure.set_size_inches(width / 25.4, height / 25.4, forward=False)
    if "font_family" in values:
        family = values["font_family"]
        font_manager.findfont(font_manager.FontProperties(family=[family]), fallback_to_default=False)
    canvas = FigureCanvasAgg(figure)
    canvas.draw()
    for artist in figure.findobj():
        if not artist.get_visible():
            continue
        if isinstance(artist, Text):
            if "font_family" in values:
                artist.set_fontfamily(values["font_family"])
            if "min_font_size_pt" in values:
                artist.set_fontsize(max(artist.get_fontsize(), number(values["min_font_size_pt"])))
        if "min_line_width_pt" in values and hasattr(artist, "get_linewidth"):
            observed = artist.get_linewidth()
            floor = number(values["min_line_width_pt"])
            if hasattr(observed, "__iter__"):
                artist.set_linewidth([max(x, floor) if x > 0 else x for x in observed])
            elif observed and observed > 0:
                artist.set_linewidth(max(observed, floor))
    return canvas


def save_artwork(figure, canvas, file, fmt, dpi, mode, transparent, compression):
    canvas.draw()
    renderer = canvas.get_renderer()
    bbox = figure.get_tightbbox(renderer)
    if bbox is None:
        raise ValueError("Could not measure figure bounds")
    figure_mm = figure.get_size_inches() * 25.4
    overflow = max(0.0, -bbox.x0, -bbox.y0, bbox.x1 - figure.get_figwidth(),
                   bbox.y1 - figure.get_figheight()) * 25.4
    overflow = round(overflow, 5)
    save_options = {"dpi": dpi, "transparent": transparent, "bbox_inches": None}
    if not transparent:
        save_options["facecolor"] = "white"
    with matplotlib.rc_context({"pdf.fonttype": 42, "ps.fonttype": 42,
                                "pdf.use14corefonts": False, "ps.useafm": False,
                                "savefig.bbox": None}):
        if fmt == "TIFF":
            png = file.with_suffix(".png")
            figure.savefig(png, format="png", **save_options)
            with Image.open(png) as image:
                if transparent:
                    target_mode = "LA" if mode in {"L", "LA"} else "RGBA"
                elif mode in {"RGBA", "LA"}:
                    target_mode = "L" if mode == "LA" else "RGB"
                else:
                    target_mode = mode
                image.convert(target_mode).save(file, format="TIFF", dpi=(dpi, dpi),
                                                compression=compression)
        else:
            figure.savefig(file, format=fmt.lower(), **save_options)
    return {"canvas_mm": [round(float(x), 5) for x in figure_mm], "overflow_mm": overflow}


def visible_image(image):
    rgba = image.convert("RGBA")
    background = Image.new("RGBA", rgba.size, "white")
    extrema = Image.alpha_composite(background, rgba).convert("RGB").getextrema()
    return any(high - low > 2 for low, high in extrema)


def inspect_raster(path):
    observed, errors, _ = inspect_tiff(path)
    if errors:
        raise ValueError(errors)
    with Image.open(path) as image:
        image.load()
        mode = image.mode
        alpha = image.getchannel("A").getextrema() if "A" in image.getbands() else (255, 255)
        return {**observed, "mode": mode, "transparent": alpha[0] < 255,
                "nonblank": visible_image(image), "method": "Pillow decoded TIFF pixels and IFD"}


def vector_color_modes(contents, page):
    command = rb"(?:^|\s)([rgkRGK]{1,2})(?=\s|$)"
    spaces = {"RGB" if len(op) == 2 else ("L" if op in {b"g", b"G"} else "CMYK")
              for op in re.findall(command, contents)}
    for img in page.get_images():
        spaces.add({"DeviceRGB": "RGB", "DeviceGray": "L", "DeviceCMYK": "CMYK"}.get(img[5], img[5]))
    return sorted(spaces or {"L"})


def inspect_pdf_content(path):
    import fitz

    with fitz.open(path) as document:
        if not document.is_pdf or len(document) != 1:
            raise ValueError("Expected a readable one-page PDF")
        page = document[0]
        resolution = page.get_pixmap(dpi=120, alpha=True)
        image = Image.frombytes("RGBA", (resolution.width, resolution.height), resolution.samples)
        drawings = page.get_drawings()
        lines = [x["width"] for x in drawings if x["type"] in {"s", "fs"} and x["width"] is not None]
        texts = [span for block in page.get_text("dict", flags=fitz.TEXTFLAGS_TEXT)["blocks"]
                 for line in block.get("lines", []) for span in line["spans"] if span["text"].strip()]
        fonts = page.get_fonts(full=True)
        font_types = sorted({font[2] for font in fonts})
        return {"size_mm": [round(x * 25.4 / 72, 5) for x in (page.rect.width, page.rect.height)],
                "transparent": image.getchannel("A").getextrema()[0] < 255,
                "nonblank": visible_image(image), "has_vector": bool(texts or lines),
                "font_names": sorted({font[3].split("+")[-1] for font in fonts}),
                "font_types": font_types,
                "embedded_fonts": bool(fonts) and all(document.extract_font(font[0])[3] for font in fonts),
                "min_line_width_pt": round(min(lines), 5) if lines else None,
                "min_font_size_pt": round(min(span["size"] for span in texts), 5) if texts else None,
                "color_spaces": vector_color_modes(page.read_contents(), page),
                "method": "PyMuPDF page and rendered pixels"}


def inspect_vector(path, fmt):
    if fmt == "PDF":
        return inspect_pdf_content(path)
    base, errors, _ = inspect_eps(path)
    if errors:
        raise ValueError(errors)
    contents = path.read_bytes()
    bounds = re.search(rb"^%%HiResBoundingBox:\s*([+-]?[\d.]+)\s+([+-]?[\d.]+)\s+"
                       rb"([+-]?[\d.]+)\s+([+-]?[\d.]+)", contents[:8192], re.M)
    if bounds:
        x0, y0, x1, y1 = map(float, bounds.groups())
        base["size_mm"] = [round(abs(x1 - x0) * 25.4 / 72, 5), round(abs(y1 - y0) * 25.4 / 72, 5)]
    converted = path.parent / "eps-inspection.pdf"
    command = ["gs", "-q", "-dSAFER", "-dBATCH", "-dNOPAUSE", "-dEPSCrop",
               "-sDEVICE=pdfwrite", "-dEmbedAllFonts=true", f"-sOutputFile={converted}", str(path)]
    subprocess.run(command, capture_output=True, text=True, check=True, timeout=45)
    eps = inspect_pdf_content(converted)
    embedded_resources = bool(re.search(rb"/sfnts\s*\[|/CharProcs\s+\d+\s+dict", contents))
    return {**eps, "size_mm": base.get("size_mm"), "transparent": False,
            "embedded_fonts": embedded_resources and eps["embedded_fonts"],
            "method": "EPS DSC/embedded font resources and Ghostscript-derived PDF rendered by PyMuPDF"}


def apply_measurements(report, path, observed, fmt, mode):
    values = report.values
    measured_format = detect_magic_format(path.read_bytes()[:64])
    report.record("file_name", path.name, path.name == values["file_name"], "output basename")
    report.record("format", measured_format, measured_format == fmt, "on-disk magic bytes", fmt)
    report.record("readable", True, True, observed["method"])
    report.record("nonblank", observed["nonblank"], observed["nonblank"], observed["method"])
    size = observed.get("size_mm")
    tolerance = 0.08
    if fmt == "TIFF" and observed.get("dpi"):
        tolerance += 25.4 / min(observed["dpi"])
    if "size_mm" in values:
        close = size is not None and all(abs(a - number(b)) <= tolerance for a, b in zip(size, values["size_mm"]))
        report.record("size_mm", size, close, observed["method"])
    for i, field in enumerate(("width_mm", "height_mm")):
        if field in values:
            measured = size[i] if size else None
            close = measured is not None and abs(measured - number(values[field])) <= tolerance
            report.record(field, measured, close, observed["method"])
    for field in {"dpi", "min_dpi"} & values.keys():
        dp = observed.get("dpi")
        if not dp:
            report.record(field, None, False, "vector pages have no whole-page DPI")
        elif field == "dpi":
            report.record(field, dp, all(abs(d - number(values[field])) <= 0.05 for d in dp), "TIFF X/YResolution")
        else:
            report.record(field, dp, min(dp) + 0.05 >= number(values[field]), "TIFF X/YResolution")
    if "color_mode" in values:
        actual = observed.get("mode")
        if fmt == "TIFF":
            passed = actual == mode or (mode, actual) in {("RGB", "RGBA"), ("L", "LA")}
        else:
            actual = observed["color_spaces"]
            passed = set(actual) <= {mode, "L"} and (mode != "CMYK" or mode in actual)
        report.record("color_mode", actual, passed, observed["method"])
    if "compression" in values:
        compression = observed.get("compression")
        passed = fmt == "TIFF" and COMPRESSION.get(token(compression)) == COMPRESSION[token(values["compression"])]
        report.record("compression", compression, passed, "TIFF IFD compression tag")
    for field, key in (("transparent", "transparent"), ("embed_fonts", "embedded_fonts"),
                       ("preserve_vector", "has_vector")):
        if field in values:
            actual = observed.get(key)
            required = boolean(values[field])
            passed = actual is not None and (actual == required if field == "transparent" else (not required or actual))
            report.record(field, actual, passed, observed["method"])
    if "allow_type3_fonts" in values:
        actual = observed.get("font_types")
        pass_type = actual is not None and (boolean(values["allow_type3_fonts"]) or not {"3", "Type3"}.intersection(actual))
        report.record("allow_type3_fonts", actual, pass_type, observed["method"])
    if "font_family" in values:
        actual = observed.get("font_names")
        required = token(values["font_family"])
        report.record("font_family", actual, bool(actual) and all(token(font).startswith(required) for font in actual),
                      observed["method"])
    for field in {"min_line_width_pt", "min_font_size_pt"} & values.keys():
        actual = observed.get(field)
        report.record(field, actual, actual is not None and actual + 0.01 >= number(values[field]),
                      observed["method"] if fmt != "TIFF" else "not independently measurable from raster pixels")
    for field, scale in (("max_file_size_bytes", 1), ("max_file_size_kb", 1024), ("max_file_size_mb", 1024 ** 2)):
        if field in values:
            actual = path.stat().st_size / scale
            report.record(field, int(actual) if scale == 1 else actual, actual <= number(values[field]),
                          "on-disk byte count converted to the required unit")


def validate_request(report):
    values = report.values
    name = values.get("file_name")
    if (not isinstance(name, str) or not name or name in {".", ".."} or
            re.search(r"[/\\\x00-\x1f]", name) or Path(name).suffix.lower() not in FORMATS):
        raise ValueError("file_name must name a TIFF, PDF or EPS basename")
    suffix_format = FORMATS[Path(name).suffix.lower()]
    fmt = str(values.get("format", suffix_format)).upper()
    fmt = "TIFF" if fmt == "TIF" else fmt
    if fmt != suffix_format:
        report.record("format", None, False, "requested format conflicts with file_name extension")
        raise ValueError("format does not match file_name extension")
    dpi = number(values.get("dpi", values.get("min_dpi", 300)))
    if "min_dpi" in values:
        dpi = max(dpi, number(values["min_dpi"]))
    mode = COLOR_MODES[token(values.get("color_mode", "RGB"))]
    transparent = boolean(values["transparent"]) if "transparent" in values else mode in {"LA", "RGBA"}
    if transparent and (fmt == "EPS" or mode == "CMYK"):
        report.record("transparent", None, False, "requested output format or color mode cannot retain alpha")
        raise ValueError("Requested transparency cannot be preserved in EPS or CMYK")
    compression = COMPRESSION[token(values.get("compression", "LZW"))]
    return name, fmt, dpi, mode, transparent, compression


def write_json(path, payload):
    path.write_text(json.dumps(payload, ensure_ascii=False, indent=2, allow_nan=False) + "\n", encoding="utf-8")


def result_payload(report, artifacts, requirements, script, name):
    status = "success" if report["all_pass"] else "failed"
    sources = [{"path": file.name, "sha256": sha256_file(file)}
               for file in (requirements, script) if file.is_file()]
    failures = [key for key, check in report["checks"].items() if not check["pass"]]
    return {"status": status, "all_pass": report["all_pass"], "file_name": name,
            "deliverable": name if any(file["path"] == name for file in artifacts) else None,
            "preflight": "preflight.json", "artifacts": artifacts, "sources": sources,
            "summary": {"passed": sum(check["pass"] for check in report["checks"].values()), "failed": failures},
            "uncertainties": [*report["errors"], *failures]}


def export(requirements, script, output):
    output.mkdir(parents=True, exist_ok=True)
    report = Preflight({})
    name = None
    produced = []
    with tempfile.TemporaryDirectory(prefix=".artwork-", dir=output) as staging:
        stage = Path(staging)
        try:
            raw = json.loads(requirements.read_text(encoding="utf-8"))
            if not isinstance(raw, dict):
                raise ValueError("Requirements must be a JSON object")
            report = Preflight(raw)
            name, fmt, dpi, mode, transparent, compression = validate_request(report)
            draft = stage / name
            ps_messages = io.StringIO()
            ps_handler = logging.StreamHandler(ps_messages)
            ps_logger = logging.getLogger("matplotlib.backends.backend_ps")
            ps_logger.addHandler(ps_handler)
            try:
                with plot_directory(script.parent), matplotlib.rc_context(), warnings.catch_warnings(record=True) as seen:
                    warnings.simplefilter("always")
                    figure = load_figure(script)
                    canvas = configure_figure(figure, report.values)
                    layout = save_artwork(figure, canvas, draft, fmt, dpi, mode, transparent, compression)
            finally:
                ps_logger.removeHandler(ps_handler)
            glyph_warnings = sorted({str(x.message) for x in seen if "Glyph" in str(x.message) and "missing" in str(x.message)})
            report.record("canvas_bounds", layout, layout["overflow_mm"] <= 0.15,
                          "Matplotlib original artist bounds against saved canvas")
            report.record("missing_glyphs", glyph_warnings, not glyph_warnings, "Matplotlib render warnings", [])
            if fmt == "EPS":
                if "does not support transparency" in ps_messages.getvalue():
                    report.errors.append("EPS backend would render translucent artists as opaque")
                    draft.unlink()
                    raise ValueError("Cannot preserve the appearance of partial alpha in the EPS export")
            observed = inspect_raster(draft) if fmt == "TIFF" else inspect_vector(draft, fmt)
            apply_measurements(report, draft, observed, fmt, mode)
        except Exception as exc:
            message = str(exc)
            if isinstance(exc, subprocess.CalledProcessError) and exc.stderr:
                message = exc.stderr.strip()
            report.errors.append(f"{type(exc).__name__}: {message}")
            report.record("readable", False, False, "export or binary inspection failed")
        if name and (stage / name).is_file():
            produced.append(stage / name)
        preflight = stage / "preflight.json"
        summary = report.report(name)
        write_json(preflight, summary)
        produced.append(preflight)
        result = stage / "result.json"
        artifacts = [{"path": file.name, "size_bytes": file.stat().st_size, "sha256": sha256_file(file)}
                     for file in produced]
        result_data = result_payload(summary, artifacts, requirements, script, name)
        if "case_id" in report.raw or "task_id" in report.raw:
            result_data["case_id"] = report.raw.get("case_id", report.raw.get("task_id"))
        write_json(result, result_data)
        for file in [*produced, result]:
            file.replace(output / file.name)
    return 0 if summary["all_pass"] else 1


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("requirements", type=Path)
    parser.add_argument("plot_script", type=Path)
    parser.add_argument("output_dir", type=Path)
    args = parser.parse_args()
    return export(args.requirements.resolve(), args.plot_script.resolve(), args.output_dir.resolve())


if __name__ == "__main__":
    raise SystemExit(main())
