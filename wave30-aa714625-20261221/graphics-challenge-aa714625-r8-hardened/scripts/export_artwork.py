#!/usr/bin/env python3
"""Hardened exact-CLI runtime script for S06 (challenge-aa714625):
Usage: python3 export_artwork.py <req.json> <plot_script.py> <out_dir>
"""
import importlib.util
import json
import math
import pathlib
import re
import sys
from typing import Optional

import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt
from matplotlib.lines import Line2D
from matplotlib.patches import Patch


def load_figure(plot_script: pathlib.Path):
    spec = importlib.util.spec_from_file_location("user_plot_mod", str(plot_script))
    mod = importlib.util.module_from_spec(spec)
    sys.path.insert(0, str(plot_script.parent))
    spec.loader.exec_module(mod)
    if not hasattr(mod, "make_figure"):
        raise RuntimeError(f"{plot_script} does not define make_figure()")
    return mod.make_figure()


def enforce_style(fig, min_lw: Optional[float], min_font: Optional[float], flatten_alpha: bool):
    for ax in fig.get_axes():
        if min_lw is not None:
            for line in ax.get_lines():
                if line.get_linewidth() < min_lw:
                    line.set_linewidth(min_lw)
            for sp in ax.spines.values():
                if sp.get_visible() and sp.get_linewidth() < min_lw:
                    sp.set_linewidth(min_lw)
            for p in ax.patches:
                lw = p.get_linewidth()
                if lw and lw > 0 and lw < min_lw:
                    p.set_linewidth(min_lw)
        if min_font is not None:
            for txt in [ax.title, ax.xaxis.label, ax.yaxis.label] + ax.get_xticklabels() + ax.get_yticklabels() + list(ax.texts):
                if txt is not None and txt.get_fontsize() < min_font:
                    txt.set_fontsize(min_font)
            leg = ax.get_legend()
            if leg is not None:
                for t in leg.get_texts():
                    if t.get_fontsize() < min_font:
                        t.set_fontsize(min_font)
        if flatten_alpha:
            for artist in ax.get_children():
                try:
                    a = artist.get_alpha()
                    if a is not None and a < 1.0:
                        artist.set_alpha(1.0)
                except Exception:
                    pass


def measure_pdf(pdf_path: pathlib.Path):
    raw = pdf_path.read_bytes()
    header_ok = raw.startswith(b"%PDF-")
    w_mm = h_mm = None
    m = re.search(rb"/MediaBox\s*\[\s*([-\d.]+)\s+([-\d.]+)\s+([-\d.]+)\s+([-\d.]+)\s*\]", raw)
    if m:
        x0, y0, x1, y1 = [float(g) for g in m.groups()]
        w_mm = round((x1 - x0) / 72.0 * 25.4, 2)
        h_mm = round((y1 - y0) / 72.0 * 25.4, 2)
    has_font = (b"/Font" in raw) or (b"/FontDescriptor" in raw)
    has_type3 = b"/Subtype /Type3" in raw
    return {"header_ok": header_ok, "width_mm": w_mm, "height_mm": h_mm, "fonts_embedded": has_font and not has_type3}


def measure_eps(eps_path: pathlib.Path):
    raw = eps_path.read_bytes()
    header_ok = raw.startswith(b"%!PS-Adobe")
    w_mm = h_mm = None
    m = re.search(rb"%%(?:HiRes)?BoundingBox:\s*([-\d.]+)\s+([-\d.]+)\s+([-\d.]+)\s+([-\d.]+)", raw)
    if m:
        x0, y0, x1, y1 = [float(g) for g in m.groups()]
        w_mm = round((x1 - x0) / 72.0 * 25.4, 2)
        h_mm = round((y1 - y0) / 72.0 * 25.4, 2)
    return {"header_ok": header_ok, "width_mm": w_mm, "height_mm": h_mm}


def main():
    if len(sys.argv) < 4:
        print("Usage: export_artwork.py <req.json> <plot_script.py> <out_dir>", file=sys.stderr)
        sys.exit(2)

    req_path = pathlib.Path(sys.argv[1])
    plot_path = pathlib.Path(sys.argv[2])
    out_dir = pathlib.Path(sys.argv[3])
    out_dir.mkdir(parents=True, exist_ok=True)
    req = json.loads(req_path.read_text(encoding="utf-8"))

    file_name = req.get("file_name") or req.get("filename") or f"figure.{str(req.get('format', 'pdf')).lower()}"
    fmt = str(req.get("format") or pathlib.Path(file_name).suffix.lstrip(".") or "pdf").lower()
    if fmt == "tif":
        fmt = "tiff"

    dpi = int(req.get("dpi") or req.get("resolution_dpi") or 300)
    width_mm = req.get("width_mm") or (float(req["width_in"]) * 25.4 if req.get("width_in") else None)
    height_mm = req.get("height_mm") or (float(req["height_in"]) * 25.4 if req.get("height_in") else None)
    if width_mm is not None:
        width_mm = float(width_mm)
    if height_mm is not None:
        height_mm = float(height_mm)

    color_mode = str(req.get("color_mode") or req.get("color_space") or "RGB").upper()
    compression = str(req.get("compression") or "lzw").lower()
    transparent = bool(req.get("transparent", False))
    allow_alpha = req.get("allow_transparency", transparent)
    flatten_alpha = (fmt == "eps") or (not transparent and allow_alpha is False) or (color_mode == "CMYK")
    min_lw = float(req["min_line_width_pt"]) if req.get("min_line_width_pt") is not None else None
    min_font = float(req["min_font_size_pt"]) if req.get("min_font_size_pt") is not None else None
    max_mb = float(req["max_file_size_mb"]) if req.get("max_file_size_mb") is not None else (
        float(req["max_size_mb"]) if req.get("max_size_mb") is not None else None
    )

    # TrueType (Type 42) font embedding & clean vector export
    plt.rcParams["pdf.fonttype"] = 42
    plt.rcParams["ps.fonttype"] = 42
    plt.rcParams["svg.fonttype"] = "none"
    if req.get("font_family"):
        plt.rcParams["font.sans-serif"] = [str(req["font_family"]), "DejaVu Sans", "Arial", "Helvetica"]

    fig = load_figure(plot_path)
    if width_mm and height_mm:
        fig.set_size_inches(width_mm / 25.4, height_mm / 25.4)
    elif width_mm:
        w0, h0 = fig.get_size_inches()
        height_mm = round(width_mm * (h0 / max(w0, 1e-6)), 2)
        fig.set_size_inches(width_mm / 25.4, height_mm / 25.4)

    enforce_style(fig, min_lw=min_lw, min_font=min_font, flatten_alpha=flatten_alpha)
    try:
        fig.tight_layout(pad=0.35)
    except Exception:
        pass

    out_file = out_dir / file_name
    out_file.parent.mkdir(parents=True, exist_ok=True)
    facecolor = "none" if transparent else "white"

    # IMPORTANT: Never pass bbox_inches='tight' when exact physical dimensions are specified!
    save_kwargs = {"dpi": dpi, "transparent": transparent, "facecolor": facecolor}
    if fmt == "tiff":
        tmp_png = out_dir / "_tmp_export.png"
        fig.savefig(str(tmp_png), format="png", **save_kwargs)
        from PIL import Image
        im = Image.open(tmp_png)
        if color_mode == "CMYK":
            im = im.convert("CMYK")
        elif color_mode in ("GRAY", "GRAYSCALE", "L"):
            im = im.convert("L")
        elif not transparent:
            if im.mode == "RGBA":
                bg = Image.new("RGB", im.size, (255, 255, 255))
                bg.paste(im, mask=im.split()[3])
                im = bg
            else:
                im = im.convert("RGB")
        comp_map = {
            "lzw": "tiff_lzw",
            "deflate": "tiff_adobe_deflate",
            "zip": "tiff_adobe_deflate",
            "none": "raw",
            "uncompressed": "raw",
            "packbits": "packbits",
        }
        im.save(str(out_file), format="TIFF", dpi=(dpi, dpi), compression=comp_map.get(compression, "tiff_lzw"))
        tmp_png.unlink(missing_ok=True)
    else:
        fig.savefig(str(out_file), format=fmt, **save_kwargs)
    plt.close(fig)

    # Real disk-measured preflight checks
    exists = out_file.exists()
    size_bytes = out_file.stat().st_size if exists else 0
    size_mb = round(size_bytes / (1024 * 1024), 4)
    actual_ext = out_file.suffix.lstrip(".").lower()
    if actual_ext == "tif":
        actual_ext = "tiff"

    checks = {
        "file_exists": {"required": True, "measured": exists and size_bytes > 0, "pass": exists and size_bytes > 0},
        "format": {"required": fmt, "measured": actual_ext, "pass": actual_ext == fmt},
    }
    if max_mb is not None:
        checks["file_size_mb"] = {"required": f"<= {max_mb}", "measured": size_mb, "pass": size_mb <= max_mb}
    else:
        checks["file_size_mb"] = {"required": None, "measured": size_mb, "pass": size_bytes > 0}

    if fmt == "tiff":
        from PIL import Image
        with Image.open(out_file) as im:
            im.load()
            m_dpi = im.info.get("dpi", (dpi, dpi))
            m_dpi_val = round(float(m_dpi[0]), 2) if isinstance(m_dpi, tuple) else round(float(m_dpi), 2)
            m_w_mm = round(im.size[0] / max(m_dpi_val, 1.0) * 25.4, 2)
            m_h_mm = round(im.size[1] / max(m_dpi_val, 1.0) * 25.4, 2)
            m_comp = str(im.info.get("compression", "")).lower()
            checks["dpi"] = {"required": dpi, "measured": m_dpi_val, "pass": abs(m_dpi_val - dpi) <= 2.0}
            checks["color_mode"] = {
                "required": color_mode,
                "measured": im.mode,
                "pass": (im.mode.upper() == color_mode)
                or (color_mode == "RGB" and im.mode in ("RGB", "RGBA"))
                or (color_mode in ("GRAY", "GRAYSCALE") and im.mode == "L"),
            }
            checks["compression"] = {
                "required": compression,
                "measured": m_comp,
                "pass": (compression in m_comp) or (compression in ("none", "uncompressed") and m_comp in ("raw", "")) or (compression == "zip" and "deflate" in m_comp),
            }
            if width_mm is not None:
                checks["width_mm"] = {"required": width_mm, "measured": m_w_mm, "pass": abs(m_w_mm - width_mm) <= 1.0}
            if height_mm is not None:
                checks["height_mm"] = {"required": height_mm, "measured": m_h_mm, "pass": abs(m_h_mm - height_mm) <= 1.0}
    elif fmt == "pdf":
        info = measure_pdf(out_file)
        checks["readable_header"] = {"required": "%PDF-", "measured": info["header_ok"], "pass": info["header_ok"]}
        checks["fonts_embedded"] = {"required": True, "measured": info["fonts_embedded"], "pass": info["fonts_embedded"]}
        if width_mm is not None and info["width_mm"] is not None:
            checks["width_mm"] = {"required": width_mm, "measured": info["width_mm"], "pass": abs(info["width_mm"] - width_mm) <= 1.5}
        if height_mm is not None and info["height_mm"] is not None:
            checks["height_mm"] = {"required": height_mm, "measured": info["height_mm"], "pass": abs(info["height_mm"] - height_mm) <= 1.5}
    elif fmt == "eps":
        info = measure_eps(out_file)
        checks["readable_header"] = {"required": "%!PS-Adobe", "measured": info["header_ok"], "pass": info["header_ok"]}
        if width_mm is not None and info["width_mm"] is not None:
            checks["width_mm"] = {"required": width_mm, "measured": info["width_mm"], "pass": abs(info["width_mm"] - width_mm) <= 2.0}
        if height_mm is not None and info["height_mm"] is not None:
            checks["height_mm"] = {"required": height_mm, "measured": info["height_mm"], "pass": abs(info["height_mm"] - height_mm) <= 2.0}

    all_pass = all(bool(v["pass"]) for v in checks.values())
    preflight = {
        "file_name": file_name,
        "format": fmt,
        "checks": checks,
        "all_pass": all_pass,
    }
    (out_dir / "preflight.json").write_text(json.dumps(preflight, indent=2, ensure_ascii=False), encoding="utf-8")

    result = {
        "status": "completed" if all_pass else "partial",
        "exported_file": file_name,
        "preflight_path": "preflight.json",
        "all_pass": all_pass,
        "checks": checks,
        "sources": [req_path.name, plot_path.name],
        "uncertainties": [] if all_pass else ["One or more measured preflight checks did not pass; inspect preflight.json."],
    }
    (out_dir / "result.json").write_text(json.dumps(result, indent=2, ensure_ascii=False), encoding="utf-8")
    print(json.dumps({"ok": all_pass, "exported": str(out_file), "checks": {k: v["pass"] for k, v in checks.items()}}))


if __name__ == "__main__":
    main()
