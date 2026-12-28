#!/usr/bin/env python3
"""Adaptive reference runtime script for S04 (challenge-c4f793cd):
Usage: python3 make_plot.py <raw.csv> <design.json> <out_dir>
Outputs: figure.svg (editable text), figure.png (600 dpi), caption.txt (English figure caption), result.json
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

    plt.rcParams["svg.fonttype"] = "none"
    plt.rcParams["pdf.fonttype"] = 42

    with csv_path.open("r", encoding="utf-8-sig", newline="") as f:
        rows = list(csv.DictReader(f))
    if not rows:
        raise RuntimeError("Empty raw.csv")

    cols = list(rows[0].keys())
    g_col = design.get("group_column") or design.get("group_col") or next((c for c in cols if any(k in c.lower() for k in ("group", "cond", "treat"))), cols[0])
    v_col = design.get("value_column") or design.get("value_col") or next((c for c in cols if any(k in c.lower() for k in ("val", "expr", "meas", "resp", "conc", "score", "y"))), cols[-1])
    b_col = design.get("bio_id_column") or design.get("subject_column") or design.get("biological_replicate_column") or next((c for c in cols if any(k in c.lower() for k in ("bio", "subj", "animal", "mouse", "patient", "sample", "donor", "id"))), None)
    err_type = str(design.get("error_bar") or design.get("error_type") or "sd").lower()
    use_log = str(design.get("scale") or design.get("y_scale") or "linear").lower().startswith("log")

    bio_map = {}
    tech_counts = {}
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
        tech_counts[grp] = tech_counts.get(grp, 0) + 1

    groups_order = design.get("groups") or sorted({g for g, _ in bio_map.keys()})
    summary = []
    fig, ax = plt.subplots(figsize=(max(4.5, 1.3 * len(groups_order) + 1.5), 4.2), dpi=600)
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
        summary.append({"group": grp, "n_bio": n_bio, "n_tech_rows": tech_counts.get(grp, n_bio), "mean": round(mean_v, 6), "sd": round(sd_v, 6), "sem": round(sem_v, 6), "error_plotted": err_type, "error_val": round(err_v, 6)})

    ax.set_xticks(range(len(summary)))
    ax.set_xticklabels([f"{s['group']}\n(n={s['n_bio']})" for s in summary], fontsize=9)
    ax.set_ylabel(design.get("y_label") or v_col, fontsize=10)
    ax.set_title(design.get("title") or f"{v_col} across experimental groups", fontsize=11)
    if use_log:
        ax.set_yscale("log")
    ax.spines["top"].set_visible(False)
    ax.spines["right"].set_visible(False)
    plt.tight_layout()

    fig.savefig(str(out_dir / "figure.svg"), format="svg", bbox_inches="tight")
    fig.savefig(str(out_dir / "figure.png"), format="png", dpi=600, bbox_inches="tight")
    plt.close(fig)

    err_label = "SEM" if "sem" in err_type else ("95% CI" if "ci" in err_type else "SD")
    n_desc = ", ".join(f"{s['group']} (n = {s['n_bio']} biological replicates)" for s in summary)
    caption = (
        f"Figure. Comparison of {design.get('y_label') or v_col} across experimental groups. "
        f"Technical replicates were averaged within each independent biological unit prior to group-level summary. "
        f"Bars indicate group means and error bars represent {err_label} across independent biological replicates: {n_desc}. "
        f"Individual biological replicate means are overlaid as points ({'log' if use_log else 'linear'} scale).\n"
    )
    (out_dir / "caption.txt").write_text(caption, encoding="utf-8")

    res = {
        "status": "completed",
        "error_bar_type": err_label,
        "scale": "log" if use_log else "linear",
        "groups": summary,
        "outputs": ["figure.svg", "figure.png", "caption.txt"],
        "sources": [csv_path.name, design_path.name],
        "uncertainties": [],
    }
    (out_dir / "result.json").write_text(json.dumps(res, indent=2, ensure_ascii=False), encoding="utf-8")
    print(json.dumps({"ok": True, "outputs": res["outputs"], "groups": len(summary)}))

if __name__ == "__main__":
    main()
