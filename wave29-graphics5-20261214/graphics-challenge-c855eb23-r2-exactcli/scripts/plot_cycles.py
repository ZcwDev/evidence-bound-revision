#!/usr/bin/env python3
"""Exact-CLI runtime script for S05 (challenge-c855eb23):
Usage: python3 plot_cycles.py <data.csv> <req.json> <out_dir>
"""
import csv, json, math, pathlib, sys
import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt

def main():
    if len(sys.argv) < 4:
        print("Usage: plot_cycles.py <data.csv> <req.json> <out_dir>", file=sys.stderr)
        sys.exit(2)
    csv_path, req_path, out_dir = pathlib.Path(sys.argv[1]), pathlib.Path(sys.argv[2]), pathlib.Path(sys.argv[3])
    out_dir.mkdir(parents=True, exist_ok=True)
    req = json.loads(req_path.read_text(encoding="utf-8"))

    with csv_path.open("r", encoding="utf-8-sig", newline="") as f:
        rows = list(csv.DictReader(f))
    cols = list(rows[0].keys()) if rows else []

    cyc_col = next((c for c in cols if "cyc" in c.lower()), cols[0])
    dch_col = next((c for c in cols if "disch" in c.lower() and "cap" in c.lower()), None) or next((c for c in cols if "cap" in c.lower()), cols[1])
    chg_col = next((c for c in cols if "chg" in c.lower() or ("charg" in c.lower() and "dis" not in c.lower())), None)
    ce_col = next((c for c in cols if "ce" == c.lower().strip() or "coul" in c.lower() or "eff" in c.lower()), None)

    mass = float(req.get("active_mass_mg") or req.get("active_mass") or 1.0)
    mass_unit = str(req.get("active_mass_unit") or "mg").lower()
    mass_g = mass / 1000.0 if mass_unit == "mg" else mass
    already_specific = "mah/g" in dch_col.lower() or "specific" in dch_col.lower()

    cycles, q_dch, ce_vals = [], [], []
    for r in rows:
        try:
            c = int(float(r[cyc_col]))
            qd = float(r[dch_col])
            if not already_specific and mass_g > 0:
                qd = qd / mass_g
            cycles.append(c)
            q_dch.append(qd)
            if ce_col and r.get(ce_col) not in (None, ""):
                ce_vals.append(float(r[ce_col]))
            elif chg_col and r.get(chg_col) not in (None, ""):
                qc = float(r[chg_col])
                if not already_specific and mass_g > 0:
                    qc = qc / mass_g
                ce_vals.append((qd / qc * 100.0) if qc > 0 else float("nan"))
            else:
                ce_vals.append(float("nan"))
        except Exception:
            continue

    width_mm = float(req.get("figure_width_mm") or req.get("width_mm") or 160.0)
    fig, ax1 = plt.subplots(figsize=(width_mm / 25.4, width_mm / 25.4 * 0.62), dpi=300)
    ax1.plot(cycles, q_dch, marker="o", markersize=3, linewidth=1.4, color="#0072B2", label="Discharge Capacity")
    ax1.set_xlabel("Cycle Number", fontsize=10)
    ax1.set_ylabel("Specific Capacity (mAh g⁻¹)", color="#0072B2", fontsize=10)
    ax1.tick_params(axis="y", labelcolor="#0072B2")
    ax1.spines["top"].set_visible(False)

    valid_ce = [(c, v) for c, v in zip(cycles, ce_vals) if not math.isnan(v)]
    if valid_ce:
        ax2 = ax1.twinx()
        ax2.plot([x[0] for x in valid_ce], [x[1] for x in valid_ce], marker="s", markersize=2.5, linewidth=1.1, linestyle="--", color="#D55E00", label="Coulombic Efficiency")
        ax2.set_ylabel("Coulombic Efficiency (%)", color="#D55E00", fontsize=10)
        ax2.tick_params(axis="y", labelcolor="#D55E00")
        ax2.set_ylim(0, 105)
        ax2.spines["top"].set_visible(False)

    ret_pct = round(q_dch[-1] / q_dch[0] * 100.0, 2) if len(q_dch) >= 2 and q_dch[0] > 0 else None
    ax1.set_title(req.get("title") or f"Cycling Performance (Retention: {ret_pct}%)", fontsize=11)
    plt.tight_layout()

    svg_path = out_dir / "figure.svg"
    png_path = out_dir / "figure.png"
    fig.savefig(str(svg_path), format="svg", bbox_inches="tight")
    fig.savefig(str(png_path), format="png", dpi=300, bbox_inches="tight")
    plt.close(fig)

    res = {
        "status": "completed",
        "cycle_count": len(cycles),
        "initial_capacity_mAh_g": round(q_dch[0], 3) if q_dch else None,
        "final_capacity_mAh_g": round(q_dch[-1], 3) if q_dch else None,
        "retention_pct": ret_pct,
        "outputs": ["figure.svg", "figure.png"],
        "sources": [csv_path.name, req_path.name],
        "uncertainties": [],
    }
    (out_dir / "result.json").write_text(json.dumps(res, indent=2, ensure_ascii=False), encoding="utf-8")
    print(json.dumps({"ok": True, "svg": str(svg_path), "retention_pct": ret_pct}))

if __name__ == "__main__":
    main()
