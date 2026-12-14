#!/usr/bin/env python3
"""Exact-CLI runtime script for S04 (challenge-c4f793cd):
Usage: python3 make_plot.py <raw.csv> <design.json> <out_dir>
"""
import csv, json, math, pathlib, statistics, sys
import numpy as np
import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt

def main():
    if len(sys.argv) < 4:
        print("Usage: make_plot.py <raw.csv> <design.json> <out_dir>", file=sys.stderr)
        sys.exit(2)
    csv_path, design_path, out_dir = pathlib.Path(sys.argv[1]), pathlib.Path(sys.argv[2]), pathlib.Path(sys.argv[3])
    out_dir.mkdir(parents=True, exist_ok=True)
    design = json.loads(design_path.read_text(encoding="utf-8"))

    with csv_path.open("r", encoding="utf-8-sig", newline="") as f:
        rows = list(csv.DictReader(f))
    if not rows:
        raise RuntimeError("Empty raw.csv")

    cols = list(rows[0].keys())
    g_col = design.get("group_column") or design.get("group_col") or next((c for c in cols if "group" in c.lower() or "cond" in c.lower() or "treat" in c.lower()), cols[0])
    v_col = design.get("value_column") or design.get("value_col") or next((c for c in cols if any(k in c.lower() for k in ("val", "expr", "meas", "resp", "conc", "score", "y"))), cols[-1])
    b_col = design.get("bio_id_column") or design.get("subject_column") or design.get("biological_replicate_column") or next((c for c in cols if any(k in c.lower() for k in ("bio", "subj", "animal", "mouse", "patient", "sample", "donor", "id"))), None)
    err_type = str(design.get("error_bar") or design.get("error_type") or "sd").lower()
    use_log = str(design.get("scale") or design.get("y_scale") or "linear").lower().startswith("log")

    # Aggregate technical replicates to biological replicate level first!
    bio_map = {}
    for idx, r in enumerate(rows):
        try:
            val = float(r[v_col])
            if math.isnan(val):
                continue
        except Exception:
            continue
        grp = str(r[g_col]).strip()
        bid = str(r[b_col]).strip() if b_col and r.get(b_col) else f"row_{idx}"
        bio_map.setdefault((grp, bid), []).append(val)

    groups_order = design.get("groups") or sorted({g for g, _ in bio_map.keys()})
    summary = []
    fig, ax = plt.subplots(figsize=(max(4.5, 1.3 * len(groups_order) + 1.5), 4.2), dpi=300)
    palette = ["#0072B2", "#D55E00", "#009E73", "#CC79A7", "#E69F00", "#56B4E9"]

    for i, grp in enumerate(groups_order):
        bio_vals = [statistics.mean(vs) for (g, b), vs in bio_map.items() if g == grp]
        n_bio = len(bio_vals)
        if n_bio == 0:
            continue
        mean_v = statistics.mean(bio_vals)
        sd_v = statistics.stdev(bio_vals) if n_bio > 1 else 0.0
        sem_v = sd_v / math.sqrt(n_bio) if n_bio > 1 else 0.0
        err_v = sem_v if "sem" in err_type else (1.96 * sem_v if "ci" in err_type else sd_v)
        col = palette[i % len(palette)]
        ax.bar(i, mean_v, yerr=err_v, capsize=4, width=0.55, color=col, alpha=0.35, edgecolor=col, linewidth=1.2, error_kw={"elinewidth": 1.2, "ecolor": "#222222"})
        rng = np.random.default_rng(42 + i)
        jitter = rng.uniform(-0.14, 0.14, size=n_bio)
        ax.scatter(np.full(n_bio, i) + jitter, bio_vals, color=col, edgecolor="white", linewidth=0.5, s=36, zorder=4)
        summary.append({"group": grp, "n_bio": n_bio, "mean": round(mean_v, 6), "sd": round(sd_v, 6), "sem": round(sem_v, 6), "error_plotted": err_type, "error_val": round(err_v, 6)})

    ax.set_xticks(range(len(groups_order)))
    ax.set_xticklabels([f"{s['group']}\n(n={s['n_bio']})" for s in summary], fontsize=9)
    ax.set_ylabel(design.get("y_label") or v_col, fontsize=10)
    ax.set_title(design.get("title") or f"{v_col} by {g_col} ({err_type.upper()})", fontsize=11)
    if use_log:
        ax.set_yscale("log")
    ax.spines["top"].set_visible(False)
    ax.spines["right"].set_visible(False)
    plt.tight_layout()

    svg_path = out_dir / "figure.svg"
    png_path = out_dir / "figure.png"
    fig.savefig(str(svg_path), format="svg", bbox_inches="tight")
    fig.savefig(str(png_path), format="png", dpi=300, bbox_inches="tight")
    plt.close(fig)

    res = {"status": "completed", "error_bar_type": err_type, "scale": "log" if use_log else "linear", "groups": summary, "outputs": ["figure.svg", "figure.png"], "sources": [csv_path.name, design_path.name], "uncertainties": []}
    (out_dir / "result.json").write_text(json.dumps(res, indent=2, ensure_ascii=False), encoding="utf-8")
    print(json.dumps({"ok": True, "svg": str(svg_path), "groups": len(summary)}))

if __name__ == "__main__":
    main()
