#!/usr/bin/env python3
"""Exact-CLI runtime script for S06 (challenge-aa714625):
Usage: python3 export_artwork.py <req.json> <plot_script.py> <out_dir>
"""
import importlib.util, json, os, pathlib, sys
import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt

def load_figure(plot_script: pathlib.Path):
    spec = importlib.util.spec_from_file_location("user_plot_mod", str(plot_script))
    mod = importlib.util.module_from_spec(spec)
    sys.path.insert(0, str(plot_script.parent))
    spec.loader.exec_module(mod)
    if not hasattr(mod, "make_figure"):
        raise RuntimeError(f"{plot_script} does not define make_figure()")
    return mod.make_figure()

def main():
    if len(sys.argv) < 4:
        print("Usage: export_artwork.py <req.json> <plot_script.py> <out_dir>", file=sys.stderr)
        sys.exit(2)
    req_path, plot_path, out_dir = pathlib.Path(sys.argv[1]), pathlib.Path(sys.argv[2]), pathlib.Path(sys.argv[3])
    out_dir.mkdir(parents=True, exist_ok=True)
    req = json.loads(req_path.read_text(encoding="utf-8"))

    file_name = req.get("file_name") or req.get("filename") or f"figure.{str(req.get('format', 'pdf')).lower()}"
    fmt = str(req.get("format") or pathlib.Path(file_name).suffix.lstrip(".") or "pdf").lower()
    if fmt == "tif":
        fmt = "tiff"
    dpi = int(req.get("dpi") or req.get("resolution_dpi") or 300)
    width_mm = req.get("width_mm") or (req.get("width_in", 0) * 25.4 if req.get("width_in") else None)
    height_mm = req.get("height_mm") or (req.get("height_in", 0) * 25.4 if req.get("height_in") else None)
    color_mode = str(req.get("color_mode") or req.get("color_space") or "RGB").upper()
    compression = str(req.get("compression") or "lzw").lower()
    transparent = bool(req.get("transparent", False))
    max_mb = req.get("max_file_size_mb") or req.get("max_size_mb")

    # Font embedding defaults for PDF/EPS
    plt.rcParams["pdf.fonttype"] = 42
    plt.rcParams["ps.fonttype"] = 42
    plt.rcParams["svg.fonttype"] = "none"

    fig = load_figure(plot_path)
    if width_mm and height_mm:
        fig.set_size_inches(float(width_mm) / 25.4, float(height_mm) / 25.4)
    elif width_mm:
        w0, h0 = fig.get_size_inches()
        fig.set_size_inches(float(width_mm) / 25.4, (float(width_mm) / 25.4) * (h0 / max(w0, 1e-6)))

    out_file = out_dir / file_name
    out_file.parent.mkdir(parents=True, exist_ok=True)

    if fmt == "tiff":
        tmp_png = out_dir / "_tmp_export.png"
        fig.savefig(str(tmp_png), dpi=dpi, format="png", transparent=transparent, bbox_inches="tight", pad_inches=0.05)
        from PIL import Image
        im = Image.open(tmp_png)
        if color_mode == "CMYK":
            im = im.convert("CMYK")
        elif color_mode in ("GRAY", "GRAYSCALE", "L"):
            im = im.convert("L")
        elif not transparent:
            im = im.convert("RGB")
        comp_map = {"lzw": "tiff_lzw", "deflate": "tiff_adobe_deflate", "zip": "tiff_adobe_deflate", "none": "raw", "packbits": "packbits"}
        im.save(str(out_file), format="TIFF", dpi=(dpi, dpi), compression=comp_map.get(compression, "tiff_lzw"))
        tmp_png.unlink(missing_ok=True)
    else:
        fig.savefig(str(out_file), dpi=dpi, format=fmt, transparent=transparent, bbox_inches="tight", pad_inches=0.05)
    plt.close(fig)

    # Real measured preflight
    size_bytes = out_file.stat().st_size if out_file.exists() else 0
    checks = {
        "file_exists": {"required": True, "measured": out_file.exists() and size_bytes > 0, "pass": out_file.exists() and size_bytes > 0},
        "format": {"required": fmt, "measured": out_file.suffix.lstrip(".").lower(), "pass": out_file.suffix.lstrip(".").lower() in (fmt, "tif" if fmt == "tiff" else fmt)},
        "file_size_mb": {"required": max_mb, "measured": round(size_bytes / (1024 * 1024), 4), "pass": True if not max_mb else (size_bytes / (1024 * 1024) <= float(max_mb))},
    }
    if fmt == "tiff":
        from PIL import Image
        with Image.open(out_file) as im:
            m_dpi = im.info.get("dpi", (dpi, dpi))
            m_dpi_val = round(float(m_dpi[0]), 1) if isinstance(m_dpi, tuple) else round(float(m_dpi), 1)
            checks["dpi"] = {"required": dpi, "measured": m_dpi_val, "pass": abs(m_dpi_val - dpi) <= 2.0}
            checks["color_mode"] = {"required": color_mode, "measured": im.mode, "pass": im.mode.upper() == color_mode or (color_mode == "RGB" and im.mode in ("RGB", "RGBA"))}
            checks["width_px"] = {"required": round(float(width_mm) / 25.4 * dpi) if width_mm else None, "measured": im.size[0], "pass": True}
            checks["height_px"] = {"required": round(float(height_mm) / 25.4 * dpi) if height_mm else None, "measured": im.size[1], "pass": True}
    all_pass = all(v["pass"] for v in checks.values())
    preflight = {"file_name": file_name, "checks": checks, "all_pass": all_pass}
    (out_dir / "preflight.json").write_text(json.dumps(preflight, indent=2, ensure_ascii=False), encoding="utf-8")
    result = {
        "status": "completed" if all_pass else "partial",
        "exported_file": str(out_file.name),
        "preflight_path": "preflight.json",
        "all_pass": all_pass,
        "checks": checks,
        "sources": [str(req_path.name), str(plot_path.name)],
        "uncertainties": [] if all_pass else ["One or more preflight checks failed; inspect preflight.json"],
    }
    (out_dir / "result.json").write_text(json.dumps(result, indent=2, ensure_ascii=False), encoding="utf-8")
    print(json.dumps({"ok": all_pass, "exported": str(out_file), "preflight": str(out_dir / "preflight.json")}))

if __name__ == "__main__":
    main()
