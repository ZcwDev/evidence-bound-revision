#!/usr/bin/env python3
"""Synthetic example plotting script (illustrative only; not a formal case)."""

from __future__ import annotations

import argparse
import csv
import random
from pathlib import Path

# Publication-grade rcParams template (used when matplotlib is installed):
RECOMMENDED_RCPARAMS = {
    "pdf.fonttype": 42,
    "ps.fonttype": 42,
    "axes.unicode_minus": False,
    "font.size": 7,
    "axes.linewidth": 0.75,
}
OKABE_ITO = ["#0072B2", "#D55E00", "#009E73", "#CC79A7"]
RANDOM_SEED = 42


def load_groups(csv_path: Path) -> dict[str, list[float]]:
    groups: dict[str, list[float]] = {}
    with csv_path.open("r", encoding="utf-8") as fh:
        for row in csv.DictReader(fh):
            raw = row["response_mpa"].strip()
            if raw.upper() in {"", "NA", "NAN"}:
                continue
            groups.setdefault(row["arm"].strip(), []).append(float(raw))
    return groups


def render_figure(csv_path: Path, out_pdf: Path, out_png: Path) -> None:
    import matplotlib
    matplotlib.use("Agg")
    import matplotlib.pyplot as plt

    plt.rcParams.update(RECOMMENDED_RCPARAMS)
    rng = random.Random(RANDOM_SEED)
    groups = load_groups(csv_path)
    labels = sorted(groups.keys())
    data = [groups[k] for k in labels]

    fig, ax = plt.subplots(figsize=(89 / 25.4, 70 / 25.4))
    ax.boxplot(data, positions=range(1, len(labels) + 1), widths=0.4, showfliers=False)
    markers = ["o", "s"]
    for idx, (lab, vals) in enumerate(zip(labels, data), start=1):
        xs = [idx + rng.uniform(-0.08, 0.08) for _ in vals]
        ax.scatter(xs, vals, color=OKABE_ITO[idx - 1], marker=markers[idx - 1], s=22, alpha=0.85, label=f"{lab} (n={len(vals)})")

    ax.set_xticks(range(1, len(labels) + 1))
    ax.set_xticklabels(labels)
    ax.set_xlabel("Experimental Arm")
    ax.set_ylabel("Compressive Response (MPa)")
    ax.set_ylim(0, 22)
    ax.legend(frameon=False)
    fig.tight_layout()
    fig.savefig(out_pdf, dpi=300)
    fig.savefig(out_png, dpi=300)
    plt.close(fig)


if __name__ == "__main__":
    base = Path(__file__).resolve().parent
    parser = argparse.ArgumentParser(description="Render synthetic comparison figure.")
    parser.add_argument("--input", type=Path, default=base / "synthetic_experiment.csv")
    parser.add_argument("--out-pdf", type=Path, default=base / "out_fig1.pdf")
    parser.add_argument("--out-png", type=Path, default=base / "out_fig1.png")
    args = parser.parse_args()
    render_figure(args.input, args.out_pdf, args.out_png)
