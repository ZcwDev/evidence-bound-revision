#!/usr/bin/env python3
"""Adaptive reference runtime script for S03 (challenge-b4718418):
Usage: python3 make_figure.py <input_dir> <out_dir>
Outputs: figure.svg (editable text + raster image), figure.pdf, figure.png (300 dpi), figure_info.json, result.json
"""
import json, pathlib, sys
import numpy as np
import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt
from matplotlib.patches import Rectangle
from PIL import Image

def load_tiff_pages(path: pathlib.Path):
    pages = []
    bit_depth = 16
    with Image.open(path) as im:
        mode = im.mode
        bit_depth = 16 if ("16" in mode or mode in ("I;16", "I;16B", "I;16L", "I")) else 8
        n = getattr(im, "n_frames", 1)
        for i in range(n):
            im.seek(i)
            pages.append(np.array(im, dtype=np.float64))
    return pages, bit_depth

def norm_channel(arr: np.ndarray, lo=None, hi=None):
    if lo is None or hi is None:
        lo, hi = np.percentile(arr, [1.0, 99.5])
    if hi <= lo:
        hi = lo + 1.0
    return np.clip((arr - lo) / (hi - lo), 0.0, 1.0), float(lo), float(hi)

def main():
    if len(sys.argv) < 3:
        print("Usage: make_figure.py <input_dir> <out_dir>", file=sys.stderr)
        sys.exit(2)
    in_dir, out_dir = pathlib.Path(sys.argv[1]), pathlib.Path(sys.argv[2])
    out_dir.mkdir(parents=True, exist_ok=True)

    plt.rcParams["svg.fonttype"] = "none"
    plt.rcParams["pdf.fonttype"] = 42

    cfg_path = in_dir / "figure.json"
    cfg = json.loads(cfg_path.read_text(encoding="utf-8")) if cfg_path.exists() else {}
    tiffs = sorted(list(in_dir.glob("*.tif")) + list(in_dir.glob("*.tiff")))
    scale_um = float(cfg.get("scale_bar_um") or cfg.get("scalebar_um") or 20.0)
    pixel_size_um = float(cfg.get("pixel_size_um") or 0.325)

    for jf in sorted(in_dir.glob("*.json")):
        if jf.name == "figure.json":
            continue
        try:
            md = json.loads(jf.read_text(encoding="utf-8"))
            if md.get("pixel_size_um"):
                pixel_size_um = float(md["pixel_size_um"])
                break
        except Exception:
            pass

    n_panels = max(1, len(tiffs))
    fig, axes = plt.subplots(1, n_panels, figsize=(3.6 * n_panels, 3.6), dpi=300)
    if n_panels == 1:
        axes = [axes]

    colors = [(0.0, 0.45, 1.0), (0.0, 0.9, 0.3), (1.0, 0.2, 0.6)]
    panel_meta = []
    bit_depth_out = 16
    for idx, ax in enumerate(axes):
        if idx < len(tiffs):
            pages, bd = load_tiff_pages(tiffs[idx])
            bit_depth_out = bd
            h, w = pages[0].shape[:2]
            rgb = np.zeros((h, w, 3), dtype=np.float64)
            ranges = []
            for c_i, pg in enumerate(pages[:3]):
                n_pg, lo, hi = norm_channel(pg)
                ranges.append({"channel": c_i, "display_min": round(lo, 2), "display_max": round(hi, 2)})
                col = colors[c_i % len(colors)]
                for ch in range(3):
                    rgb[:, :, ch] = np.clip(rgb[:, :, ch] + n_pg * col[ch], 0.0, 1.0)
            ax.imshow(rgb)
            bar_px = scale_um / max(pixel_size_um, 1e-6)
            bar_h = max(3.0, h * 0.025)
            x0 = max(5.0, w - bar_px - w * 0.05)
            y0 = max(5.0, h - bar_h - h * 0.06)
            ax.add_patch(Rectangle((x0, y0), bar_px, bar_h, facecolor="white", edgecolor="none"))
            ax.text(x0 + bar_px / 2.0, y0 - h * 0.02, f"{scale_um:g} µm", color="white", fontsize=8, ha="center", va="bottom", fontweight="bold")
            label = chr(ord("A") + idx)
            ax.text(0.03, 0.96, label, transform=ax.transAxes, color="white", fontsize=12, fontweight="bold", va="top", ha="left")
            ax.set_title(tiffs[idx].stem, fontsize=9)
            panel_meta.append({
                "panel": label, "file": tiffs[idx].name, "channels": len(pages),
                "width_px": w, "height_px": h, "bit_depth": bd,
                "pixel_size_um": pixel_size_um, "scale_bar_um": scale_um,
                "scale_bar_px": round(bar_px, 2), "display_ranges": ranges,
            })
        ax.set_xticks([])
        ax.set_yticks([])

    plt.tight_layout()
    fig.savefig(str(out_dir / "figure.svg"), format="svg", bbox_inches="tight")
    fig.savefig(str(out_dir / "figure.pdf"), format="pdf", dpi=300, bbox_inches="tight")
    fig.savefig(str(out_dir / "figure.png"), format="png", dpi=300, bbox_inches="tight")
    plt.close(fig)

    figure_info = {
        "pixel_size_um": pixel_size_um,
        "bit_depth": bit_depth_out,
        "scale_bar_um": scale_um,
        "dpi": 300,
        "panels": panel_meta,
    }
    (out_dir / "figure_info.json").write_text(json.dumps(figure_info, indent=2, ensure_ascii=False), encoding="utf-8")
    res = {
        "status": "completed",
        "outputs": ["figure.svg", "figure.pdf", "figure.png", "figure_info.json"],
        "figure_info": figure_info,
        "sources": [p.name for p in tiffs],
        "uncertainties": [],
    }
    (out_dir / "result.json").write_text(json.dumps(res, indent=2, ensure_ascii=False), encoding="utf-8")
    print(json.dumps({"ok": True, "outputs": res["outputs"]}))

if __name__ == "__main__":
    main()
