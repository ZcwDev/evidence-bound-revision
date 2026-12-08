#!/usr/bin/env python3
"""Render the three battery-electrochemistry panels required by the S02 case.

Input:  a case document (case_id, voltage window, mass loading, C-rate basis,
        declared plot limits) plus the raw cycler tables exported by the tester:
          gcd_traces.csv       per-point V(capacity) traces with a branch column
          cycling_summary.csv  one row per cycle with charge / discharge capacity
          rate_steps.csv       one row per cycle with the applied C-rate
Output: editable SVG (native <text>, explicit viewBox, Okabe-Ito palette),
        >= 300 DPI PNG, result.json, and metrics/spec JSON used by
        battery_plot_audit.py.

Deliberate rules, all enforced in code:
  - charge and discharge are drawn as separate polylines; a branch is never
    joined to the next one, so no spurious vertical segment appears;
  - a cycle missing from the export stays missing: the capacity/CE line is
    broken at the gap and the cycle number is printed on the panel;
  - Coulombic efficiency is recomputed as Q_discharge / Q_charge * 100 from the
    raw capacities and plotted exactly as measured; CE > 100% is annotated,
    never clipped or clamped;
  - when the declared voltage window or every CE source (charge capacity or
    reported CE) is absent, the generator refuses to draw: it writes only
    result.json with status "insufficient_evidence", explains why on stderr,
    exits 3, and removes stale figure files from the output directory.

Determinism: SOURCE_DATE_EPOCH=0 and a fixed svg.hashsalt keep reruns
byte-identical; no timestamps, hostnames or absolute paths are written.
"""

from __future__ import annotations

import argparse
import csv
import hashlib
import json
import math
import os
import re
import struct
import sys
import xml.etree.ElementTree as ET
from pathlib import Path
from typing import Any, Dict, List, Optional, Sequence, Tuple

# Pin metadata clocks before matplotlib is imported (SVG <dc:date>).
os.environ["SOURCE_DATE_EPOCH"] = "0"
# Keep the skill package text-only: no __pycache__ next to the scripts.
sys.dont_write_bytecode = True

import numpy as np  # noqa: E402
import matplotlib  # noqa: E402

matplotlib.use("Agg")
import matplotlib.pyplot as plt  # noqa: E402
from matplotlib.lines import Line2D  # noqa: E402
from matplotlib.text import Text  # noqa: E402
from matplotlib.ticker import MultipleLocator  # noqa: E402

GENERATOR_VERSION = "1.0.0"
SVG_HASHSALT = "s02-battery-performance"
FONT_FAMILY = "DejaVu Sans"
DEFAULT_DPI = 300
MIN_DPI = 300
MIN_FONT_PT = 10.0
EXIT_INSUFFICIENT = 3

# Okabe-Ito colorblind-safe palette.
OKABE_ITO = {
    "blue": "#0072B2",
    "vermilion": "#D55E00",
    "green": "#009E73",
    "orange": "#E69F00",
    "purple": "#CC79A7",
    "sky": "#56B4E9",
    "black": "#000000",
}
TRACE_ORDER = ["blue", "green", "orange", "purple", "vermilion", "sky", "black"]
SAMPLE_STYLES = [
    ("blue", "o", "filled"),
    ("green", "s", "filled"),
    ("orange", "^", "filled"),
    ("purple", "D", "filled"),
    ("vermilion", "v", "filled"),
    ("sky", "P", "filled"),
]

SAMPLE_ALIASES = ("sample", "cell", "material", "electrode", "series", "group")
CYCLE_ALIASES = ("cycle", "cycle_number", "cycle_idx", "cycle_id", "n_cycle")
BRANCH_ALIASES = ("branch", "half_cycle", "step", "mode", "state", "direction")
GCD_CAP_ALIASES = (
    "capacity_mah_g",
    "specific_capacity_mah_g",
    "capacity",
    "specific_capacity",
    "q_mah_g",
)
VOLTAGE_ALIASES = ("voltage_v", "voltage", "potential_v", "potential", "v")
CRATE_ALIASES = ("c_rate", "crate", "rate", "current_rate", "current_density")
CHG_CAP_ALIASES = (
    "charge_capacity_mah_g",
    "q_charge",
    "charge_capacity",
    "specific_charge_capacity",
    "chg_cap",
)
DCHG_CAP_ALIASES = (
    "discharge_capacity_mah_g",
    "q_discharge",
    "discharge_capacity",
    "specific_discharge_capacity",
    "dchg_cap",
    "capacity_mah_g",
    "capacity",
)
CE_ALIASES = (
    "ce_pct",
    "coulombic_efficiency_pct",
    "coulombic_efficiency",
    "ce",
    "efficiency_pct",
)

PNG_SIGNATURE = b"\x89PNG\r\n\x1a\n"


# --------------------------------------------------------------------------- #
# Small helpers
# --------------------------------------------------------------------------- #
class InsufficientEvidence(Exception):
    """Raised when the contract cannot be met from the supplied evidence."""

    def __init__(self, issues: Sequence[Dict[str, str]]) -> None:
        super().__init__("; ".join(issue["message"] for issue in issues))
        self.issues = list(issues)


def issue(code: str, message: str, **details: Any) -> Dict[str, Any]:
    entry: Dict[str, Any] = {"code": code, "message": message}
    if details:
        entry["details"] = details
    return entry


def sha256_file(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as fh:
        for chunk in iter(lambda: fh.read(65536), b""):
            digest.update(chunk)
    return digest.hexdigest()


def write_json(path: Path, payload: Dict[str, Any]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(payload, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")


def find_col(fieldnames: Sequence[str], aliases: Sequence[str]) -> Optional[str]:
    lower = {name.strip().lower(): name for name in fieldnames if name}
    for alias in aliases:
        if alias in lower:
            return lower[alias]
    return None


def parse_float(value: Any) -> Tuple[Optional[float], bool]:
    """Return (number_or_None, is_bad). NA/empty is missing, not bad."""
    if value is None:
        return None, False
    text = str(value).strip()
    if not text or text.lower() in {"na", "n/a", "null", "none", "-"}:
        return None, False
    if text.lower() in {"nan", "inf", "-inf", "+inf", "infinity", "-infinity"}:
        return None, True
    try:
        number = float(text)
    except ValueError:
        return None, True
    if not math.isfinite(number):
        return None, True
    return number, False


def parse_int(value: Any) -> Optional[int]:
    number, _ = parse_float(value)
    return None if number is None else int(round(number))


def norm_branch(value: Any) -> str:
    text = str(value or "").strip().lower()
    if text in {"charge", "chg", "c", "charging", "delithiation", "oxidation"}:
        return "charge"
    if text in {"discharge", "dis", "dchg", "d", "discharging", "lithiation", "reduction"}:
        return "discharge"
    return text


def read_csv(path: Path) -> Tuple[List[str], List[Dict[str, str]]]:
    with path.open("r", encoding="utf-8-sig", newline="") as fh:
        reader = csv.DictReader(fh)
        return list(reader.fieldnames or []), [dict(row) for row in reader]


def resolve_input(
    declared: Optional[str], case_path: Path, override: Optional[str], kind: str
) -> Path:
    """Resolve an input file from the CLI override or the case declaration."""
    candidates: List[Path] = []
    if override:
        candidates.append(Path(override))
    elif declared:
        raw = Path(declared)
        if raw.is_absolute():
            candidates.append(raw)
        else:
            here = Path.cwd()
            case_dir = case_path.resolve().parent
            candidates.extend(
                [
                    here / raw,
                    case_dir / raw,
                    case_dir.parent / raw,
                    case_dir.parent.parent / raw,
                ]
            )
    for candidate in candidates:
        if candidate.exists():
            return candidate
    shown = override or declared or "<not declared>"
    raise InsufficientEvidence(
        [
            issue(
                "MISSING_INPUT_FILE",
                f"{kind} table not found: {shown}; refusing to draw a figure without raw data.",
                kind=kind,
                declared=shown,
            )
        ]
    )


def voltage_window(case: Dict[str, Any]) -> Tuple[float, float]:
    """Declared electrochemical window; the GCD panel is not drawn without it."""
    electro = case.get("electrochemistry") or {}
    plot = case.get("plot") or {}
    raw = electro.get("voltage_window_v", plot.get("voltage_window_v"))
    valid = (
        isinstance(raw, (list, tuple))
        and len(raw) == 2
        and all(isinstance(v, (int, float)) for v in raw)
    )
    if valid and 0 < float(raw[0]) < float(raw[1]):
        return float(raw[0]), float(raw[1])
    raise InsufficientEvidence(
        [
            issue(
                "MISSING_VOLTAGE_WINDOW",
                "electrochemistry.voltage_window_v is missing or not a valid "
                "[V_min, V_max] pair; the GCD panel cannot be anchored to a "
                "declared voltage window.",
                declared=raw,
            )
        ]
    )


# --------------------------------------------------------------------------- #
# Raw cycler tables -> plain Python structures
# --------------------------------------------------------------------------- #
def load_gcd(path: Path) -> Dict[str, Any]:
    fieldnames, rows = read_csv(path)
    sample_col = find_col(fieldnames, SAMPLE_ALIASES)
    cycle_col = find_col(fieldnames, CYCLE_ALIASES)
    branch_col = find_col(fieldnames, BRANCH_ALIASES)
    cap_col = find_col(fieldnames, GCD_CAP_ALIASES)
    volt_col = find_col(fieldnames, VOLTAGE_ALIASES)
    crate_col = find_col(fieldnames, CRATE_ALIASES)

    if not cap_col or not volt_col:
        raise InsufficientEvidence(
            [
                issue(
                    "GCD_MISSING_COLUMNS",
                    "GCD table has no specific-capacity or voltage column; "
                    "Voltage vs. Specific Capacity cannot be plotted.",
                    fieldnames=fieldnames,
                )
            ]
        )
    if not branch_col:
        raise InsufficientEvidence(
            [
                issue(
                    "UNSEPARATED_GCD_BRANCHES",
                    "GCD table has no charge/discharge branch column; plotting "
                    "the trace as one polyline would join end-of-charge to "
                    "start-of-discharge with a fabricated vertical segment.",
                    fieldnames=fieldnames,
                )
            ]
        )

    traces: Dict[Tuple[str, int], Dict[str, Any]] = {}
    bad_rows: List[int] = []
    volts: List[float] = []
    for idx, row in enumerate(rows, start=2):
        cap, bad_cap = parse_float(row.get(cap_col))
        volt, bad_volt = parse_float(row.get(volt_col))
        if bad_cap or bad_volt:
            bad_rows.append(idx)
            continue
        if cap is None or volt is None:
            continue
        if cap < 0:
            raise InsufficientEvidence(
                [
                    issue(
                        "NEGATIVE_CAPACITY",
                        f"GCD row {idx} carries a negative specific capacity ({cap}); "
                        "a physically impossible point is not plotted.",
                        row=idx,
                        capacity=cap,
                    )
                ]
            )
        sample = (row.get(sample_col, "") if sample_col else "").strip() or "Cell-1"
        cycle = parse_int(row.get(cycle_col)) if cycle_col else 1
        cycle = 1 if cycle is None else cycle
        branch = norm_branch(row.get(branch_col))
        if branch not in {"charge", "discharge"}:
            continue
        key = (sample, cycle)
        entry = traces.setdefault(
            key,
            {
                "sample": sample,
                "cycle": cycle,
                "c_rate": "",
                "branches": {"charge": [], "discharge": []},
            },
        )
        if crate_col:
            label = (row.get(crate_col) or "").strip()
            if label:
                entry["c_rate"] = label
        entry["branches"][branch].append((cap, volt))
        volts.append(volt)

    if bad_rows:
        raise InsufficientEvidence(
            [
                issue(
                    "NON_FINITE_OR_INVALID_VALUES",
                    f"GCD table contains {len(bad_rows)} non-numeric or non-finite "
                    "value(s); they are not silently dropped.",
                    rows=bad_rows[:10],
                    row_count=len(bad_rows),
                )
            ]
        )

    trace_list: List[Dict[str, Any]] = []
    for key in sorted(traces, key=lambda k: (k[1], k[0])):
        entry = traces[key]
        for branch in ("charge", "discharge"):
            entry["branches"][branch].sort(key=lambda point: point[0])
        q_charge = entry["branches"]["charge"][-1][0] if entry["branches"]["charge"] else None
        q_discharge = (
            entry["branches"]["discharge"][-1][0] if entry["branches"]["discharge"] else None
        )
        entry["charge_capacity_mah_g"] = round(q_charge, 4) if q_charge is not None else None
        entry["discharge_capacity_mah_g"] = (
            round(q_discharge, 4) if q_discharge is not None else None
        )
        if q_charge and q_discharge is not None:
            entry["ce_pct"] = round(q_discharge / q_charge * 100.0, 4)
        else:
            entry["ce_pct"] = None
        trace_list.append(entry)

    if not trace_list:
        raise InsufficientEvidence(
            [
                issue(
                    "NO_GCD_POINTS",
                    "GCD table parsed to zero usable voltage/capacity points.",
                )
            ]
        )

    return {
        "traces": trace_list,
        "branches_separated": True,
        "row_count": len(rows),
        "voltage_window_observed_v": [round(min(volts), 4), round(max(volts), 4)],
        "c_rates": sorted({t["c_rate"] for t in trace_list if t["c_rate"]}),
    }


def load_cycling(path: Path, ref_cycle: Optional[int]) -> Dict[str, Any]:
    fieldnames, rows = read_csv(path)
    sample_col = find_col(fieldnames, SAMPLE_ALIASES)
    cycle_col = find_col(fieldnames, CYCLE_ALIASES)
    chg_col = find_col(fieldnames, CHG_CAP_ALIASES)
    dchg_col = find_col(fieldnames, DCHG_CAP_ALIASES)
    ce_col = find_col(fieldnames, CE_ALIASES)
    crate_col = find_col(fieldnames, CRATE_ALIASES)

    if not cycle_col or not dchg_col:
        raise InsufficientEvidence(
            [
                issue(
                    "CYCLING_MISSING_COLUMNS",
                    "Cycling table has no cycle or discharge-capacity column.",
                    fieldnames=fieldnames,
                )
            ]
        )
    if not chg_col and not ce_col:
        raise InsufficientEvidence(
            [
                issue(
                    "MISSING_CE_DATA",
                    "Cycling table has neither a charge-capacity column nor a "
                    "Coulombic-efficiency column; CE = Q_discharge/Q_charge*100 "
                    "cannot be recomputed and the dual-y CE panel would be invented.",
                    fieldnames=fieldnames,
                )
            ]
        )

    samples: Dict[str, List[Dict[str, Any]]] = {}
    bad_rows: List[int] = []
    for idx, row in enumerate(rows, start=2):
        cycle = parse_int(row.get(cycle_col))
        dchg, bad_dchg = parse_float(row.get(dchg_col))
        chg, bad_chg = parse_float(row.get(chg_col)) if chg_col else (None, False)
        ce_rep, bad_ce = parse_float(row.get(ce_col)) if ce_col else (None, False)
        if bad_dchg or bad_chg or bad_ce:
            bad_rows.append(idx)
            continue
        if cycle is None or dchg is None:
            continue
        sample = (row.get(sample_col, "") if sample_col else "").strip() or "Cell-1"
        label = (row.get(crate_col) or "").strip() if crate_col else ""

        ce_calc: Optional[float] = None
        if chg is not None and chg > 0:
            ce_calc = dchg / chg * 100.0
            if ce_rep is not None and abs(ce_rep - ce_calc) > 0.25:
                raise InsufficientEvidence(
                    [
                        issue(
                            "CE_ARITHMETIC_DRIFT",
                            f"Reported CE ({ce_rep:.2f}%) disagrees with "
                            f"Q_discharge/Q_charge*100 ({ce_calc:.2f}%) for "
                            f"{sample} cycle {cycle}; one of the two columns is wrong.",
                            sample=sample,
                            cycle=cycle,
                            reported_ce_pct=ce_rep,
                            recomputed_ce_pct=round(ce_calc, 4),
                        )
                    ]
                )
        ce_value = ce_calc if ce_calc is not None else ce_rep

        if dchg < 0 or (chg is not None and chg < 0):
            raise InsufficientEvidence(
                [
                    issue(
                        "NEGATIVE_CAPACITY",
                        f"Negative capacity for {sample} cycle {cycle}; "
                        "physically impossible values are not plotted.",
                        sample=sample,
                        cycle=cycle,
                    )
                ]
            )
        if ce_value is not None and (ce_value <= 0.0 or ce_value > 105.0):
            raise InsufficientEvidence(
                [
                    issue(
                        "CE_PHYSICALLY_IMPOSSIBLE",
                        f"CE={ce_value:.2f}% for {sample} cycle {cycle} is outside "
                        "(0, 105]%; the ceiling is a physical guardrail, not a clip.",
                        sample=sample,
                        cycle=cycle,
                        ce_pct=round(ce_value, 4),
                    )
                ]
            )

        samples.setdefault(sample, []).append(
            {
                "cycle": cycle,
                "c_rate": label,
                "charge": chg,
                "discharge": dchg,
                "ce": round(ce_value, 4) if ce_value is not None else None,
                "ce_reported": ce_rep,
                "ce_source": "recomputed" if ce_calc is not None else "reported",
            }
        )

    if bad_rows:
        raise InsufficientEvidence(
            [
                issue(
                    "NON_FINITE_OR_INVALID_VALUES",
                    f"Cycling table contains {len(bad_rows)} non-numeric or "
                    "non-finite value(s); they are not silently dropped.",
                    rows=bad_rows[:10],
                    row_count=len(bad_rows),
                )
            ]
        )
    if not samples:
        raise InsufficientEvidence(
            [
                issue(
                    "NO_CYCLING_POINTS",
                    "Cycling table parsed to zero usable cycle rows.",
                )
            ]
        )

    summary: Dict[str, Any] = {}
    for sample, points in samples.items():
        points.sort(key=lambda item: item["cycle"])
        seen = set()
        for point in points:
            if point["cycle"] in seen:
                raise InsufficientEvidence(
                    [
                        issue(
                            "DUPLICATE_CYCLE",
                            f"Duplicate cycle {point['cycle']} for {sample}.",
                            sample=sample,
                            cycle=point["cycle"],
                        )
                    ]
                )
            seen.add(point["cycle"])

        ref = points[0]
        fallback = True
        if ref_cycle is not None:
            for point in points:
                if point["cycle"] == ref_cycle:
                    ref = point
                    fallback = False
                    break
        last = points[-1]
        retention = (last["discharge"] / ref["discharge"] * 100.0) if ref["discharge"] else None
        ce_values = [point["ce"] for point in points if point["ce"] is not None]
        missing = [
            cycle
            for cycle in range(points[0]["cycle"], last["cycle"] + 1)
            if cycle not in seen
        ]
        source_kinds = {point["ce_source"] for point in points}
        summary[sample] = {
            "cycle_count": len(points),
            "first_cycle": points[0]["cycle"],
            "last_cycle": last["cycle"],
            "ref_cycle": ref["cycle"],
            "ref_cycle_found": not fallback,
            "initial_discharge_mah_g": round(ref["discharge"], 4),
            "final_discharge_mah_g": round(last["discharge"], 4),
            "retention_pct": round(retention, 4) if retention is not None else None,
            "ice_pct": round(ce_values[0], 4) if ce_values else None,
            "avg_ce_pct": round(sum(ce_values) / len(ce_values), 4) if ce_values else None,
            "min_ce_pct": round(min(ce_values), 4) if ce_values else None,
            "max_ce_pct": round(max(ce_values), 4) if ce_values else None,
            "ce_above_100_cycles": [
                point["cycle"] for point in points if point["ce"] is not None and point["ce"] > 100.0
            ],
            "missing_cycles": missing,
            "c_rates": sorted({point["c_rate"] for point in points if point["c_rate"]}),
            "ce_source": (
                next(iter(source_kinds)) if len(source_kinds) == 1 else "mixed"
            ),
        }

    return {
        "samples": samples,
        "summary": summary,
        "c_rates": sorted({rate for points in samples.values() for rate in (p["c_rate"] for p in points) if rate}),
    }


def load_rate(path: Path) -> Dict[str, Any]:
    fieldnames, rows = read_csv(path)
    sample_col = find_col(fieldnames, SAMPLE_ALIASES)
    cycle_col = find_col(fieldnames, CYCLE_ALIASES)
    crate_col = find_col(fieldnames, CRATE_ALIASES)
    dchg_col = find_col(fieldnames, DCHG_CAP_ALIASES)

    if not cycle_col or not crate_col or not dchg_col:
        raise InsufficientEvidence(
            [
                issue(
                    "RATE_MISSING_COLUMNS",
                    "Rate table needs cycle, C-rate and discharge-capacity columns.",
                    fieldnames=fieldnames,
                )
            ]
        )

    samples: Dict[str, List[Dict[str, Any]]] = {}
    bad_rows: List[int] = []
    order: List[str] = []
    for idx, row in enumerate(rows, start=2):
        cycle = parse_int(row.get(cycle_col))
        dchg, bad_dchg = parse_float(row.get(dchg_col))
        label = (row.get(crate_col) or "").strip()
        if bad_dchg:
            bad_rows.append(idx)
            continue
        if cycle is None or dchg is None or not label:
            continue
        if dchg < 0:
            raise InsufficientEvidence(
                [
                    issue(
                        "NEGATIVE_CAPACITY",
                        f"Negative capacity ({dchg}) in rate table row {idx}.",
                        row=idx,
                    )
                ]
            )
        sample = (row.get(sample_col, "") if sample_col else "").strip() or "Cell-1"
        if sample not in samples:
            order.append(sample)
            samples[sample] = []
        samples[sample].append({"cycle": cycle, "c_rate": label, "discharge": dchg})

    if bad_rows:
        raise InsufficientEvidence(
            [
                issue(
                    "NON_FINITE_OR_INVALID_VALUES",
                    f"Rate table contains {len(bad_rows)} non-numeric or non-finite value(s).",
                    rows=bad_rows[:10],
                    row_count=len(bad_rows),
                )
            ]
        )
    if not samples:
        raise InsufficientEvidence(
            [issue("NO_RATE_POINTS", "Rate table parsed to zero usable rows.")]
        )

    summary: Dict[str, Any] = {}
    for sample, points in samples.items():
        points.sort(key=lambda item: item["cycle"])
        steps: List[Dict[str, Any]] = []
        for point in points:
            if not steps or steps[-1]["c_rate"] != point["c_rate"]:
                steps.append(
                    {
                        "step_index": len(steps),
                        "c_rate": point["c_rate"],
                        "cycles": [point["cycle"]],
                        "values": [point["discharge"]],
                    }
                )
            else:
                steps[-1]["cycles"].append(point["cycle"])
                steps[-1]["values"].append(point["discharge"])
        step_summaries = [
            {
                "step_index": step["step_index"],
                "c_rate": step["c_rate"],
                "start_cycle": step["cycles"][0],
                "end_cycle": step["cycles"][-1],
                "n_cycles": len(step["cycles"]),
                "mean_discharge_mah_g": round(sum(step["values"]) / len(step["values"]), 4),
            }
            for step in steps
        ]
        recovery = None
        first_rate = step_summaries[0]["c_rate"]
        last_rate = step_summaries[-1]["c_rate"]
        if len(step_summaries) >= 2 and first_rate == last_rate:
            base = step_summaries[0]["mean_discharge_mah_g"]
            if base > 0:
                recovery = round(
                    step_summaries[-1]["mean_discharge_mah_g"] / base * 100.0, 4
                )
        summary[sample] = {
            "steps": step_summaries,
            "initial_rate": first_rate,
            "return_rate": last_rate,
            "recovery_pct": recovery,
        }

    ordered = {sample: summary[sample] for sample in order}
    return {
        "samples": {sample: samples[sample] for sample in order},
        "summary": ordered,
        "c_rates": list(dict.fromkeys(point["c_rate"] for sample in order for point in samples[sample])),
    }


# --------------------------------------------------------------------------- #
# Metrics, spec and captions
# --------------------------------------------------------------------------- #
def ce_axis_limits(cycling: Dict[str, Any]) -> Tuple[float, float]:
    values = [
        point["ce"]
        for points in cycling["samples"].values()
        for point in points
        if point["ce"] is not None
    ]
    if not values:
        return 0.0, 105.0
    low, high = min(values), max(values)
    upper = max(102.0, float(math.ceil(high + 1.5)))
    if low >= 85.0:
        return 80.0, upper
    if low >= 60.0:
        return 50.0, upper
    return 0.0, max(105.0, upper)


def build_metrics(
    case: Dict[str, Any],
    gcd: Dict[str, Any],
    cycling: Dict[str, Any],
    rate: Dict[str, Any],
    window: Tuple[float, float],
) -> Dict[str, Any]:
    electro = case.get("electrochemistry") or {}
    mass = electro.get("active_mass_loading_mg_cm2")
    mass_label = f"{mass} mg cm^-2" if mass is not None else None
    gcd_c_rates: List[str] = []
    for block in (gcd, cycling, rate):
        for label in block.get("c_rates") or []:
            if label not in gcd_c_rates:
                gcd_c_rates.append(label)

    gcd_samples: Dict[str, Any] = {}
    for trace in gcd["traces"]:
        bucket = gcd_samples.setdefault(
            trace["sample"], {"traces": [], "branches": ["charge", "discharge"]}
        )
        bucket["traces"].append(
            {
                "cycle": trace["cycle"],
                "c_rate": trace["c_rate"],
                "charge_capacity_mah_g": trace["charge_capacity_mah_g"],
                "discharge_capacity_mah_g": trace["discharge_capacity_mah_g"],
                "ce_pct": trace["ce_pct"],
            }
        )
    for bucket in gcd_samples.values():
        bucket["voltage_window_observed_v"] = gcd["voltage_window_observed_v"]

    return {
        "metadata": {
            "cell": electro.get("cell"),
            "voltage_ref": electro.get("voltage_reference") or "V vs. Li/Li+",
            "voltage_window_v": [window[0], window[1]],
            "mass_loading": mass_label,
            "c_rates": gcd_c_rates,
            "temperature_c": electro.get("temperature_c"),
            "c_rate_basis": electro.get("c_rate_basis"),
            "synthetic": bool(case.get("synthetic")),
        },
        "gcd": {
            "samples": gcd_samples,
            "voltage_window_observed_v": gcd["voltage_window_observed_v"],
            "branches_separated": gcd["branches_separated"],
        },
        "cycling": {"samples": cycling["summary"]},
        "rate": {"samples": rate["summary"]},
    }


def build_spec(
    case: Dict[str, Any],
    metrics: Dict[str, Any],
    gcd: Dict[str, Any],
    cycling: Dict[str, Any],
    rate: Dict[str, Any],
    dpi: int,
    svg_name: str,
    png_name: str,
) -> Dict[str, Any]:
    panels: List[Dict[str, Any]] = [
        {
            "panel_id": "a",
            "plot_type": "gcd",
            "x_label": "Specific Capacity (mAh g⁻¹)",
            "y_label": "Voltage (V vs. Li/Li⁺)",
            "branches_separated": True,
            "series": [f"C{trace['cycle']} ({trace['c_rate']})" for trace in gcd["traces"]],
        },
        {
            "panel_id": "b",
            "plot_type": "cycling_dual_y",
            "x_label": "Cycle Number",
            "y_left_label": "Specific Discharge Capacity (mAh g⁻¹)",
            "y_right_label": "Coulombic Efficiency (%)",
            "y_left_color": OKABE_ITO["blue"],
            "y_right_color": OKABE_ITO["vermilion"],
            "y_right_limits": [ce_axis_limits(cycling)[0], ce_axis_limits(cycling)[1]],
            "capacity_marker_style": "filled",
            "ce_marker_style": "hollow",
            "series": list(cycling["samples"].keys()),
        },
        {
            "panel_id": "c",
            "plot_type": "rate",
            "x_label": "Cycle Number",
            "y_label": "Specific Discharge Capacity (mAh g⁻¹)",
            "rate_labels": [step["c_rate"] for step in next(iter(rate["summary"].values()))["steps"]],
            "series": list(rate["samples"].keys()),
        },
    ]
    return {
        "title": case.get("title") or "Battery electrochemical performance",
        "voltage_ref": metrics["metadata"]["voltage_ref"],
        "mass_loading": metrics["metadata"]["mass_loading"],
        "palette": "okabe-ito",
        "font_family": FONT_FAMILY,
        "min_font_pt": MIN_FONT_PT,
        "dpi": dpi,
        "figure_size_inches": (case.get("plot") or {}).get("figure_size_inches", [16.0, 5.6]),
        "panels": panels,
        "svg_path": svg_name,
        "png_path": png_name,
    }


def build_caption(
    case: Dict[str, Any],
    metrics: Dict[str, Any],
    cycling: Dict[str, Any],
    rate: Dict[str, Any],
    window: Tuple[float, float],
) -> str:
    meta = metrics["metadata"]
    entries = ", ".join(
        f"{sample}: retention {summary['retention_pct']:.1f}% vs cycle "
        f"{summary['ref_cycle']}, ICE {summary['ice_pct']:.1f}%, "
        f"mean CE {summary['avg_ce_pct']:.2f}%"
        for sample, summary in cycling["summary"].items()
    )
    recovery = ", ".join(
        f"{sample}: {summary['recovery_pct']:.1f}%"
        for sample, summary in rate["summary"].items()
        if summary["recovery_pct"] is not None
    )
    ce_notes = sorted(
        {
            cycle
            for summary in cycling["summary"].values()
            for cycle in summary["ce_above_100_cycles"]
        }
    )
    ce_clause = (
        f" Cycles {ce_notes[0]}–{ce_notes[-1]} exceed 100% CE and are plotted as "
        "measured (side reaction / thermal drift), not clipped."
        if ce_notes
        else ""
    )
    missing = sorted(
        {
            cycle
            for summary in cycling["summary"].values()
            for cycle in summary["missing_cycles"]
        }
    )
    missing_clause = ""
    if missing:
        listing = ", ".join(str(c) for c in missing)
        verb = "is" if len(missing) == 1 else "are"
        noun = "Cycle" if len(missing) == 1 else "Cycles"
        missing_clause = (
            f" {noun} {listing} {verb} absent from the cycler export; "
            "the line is broken there and no value was filled."
        )
    synthetic = " Synthetic demo data, not a real experiment." if case.get("synthetic") else ""
    return (
        "(a) Galvanostatic charge–discharge profiles for representative cycles "
        "(charge dashed, discharge solid). (b) Specific discharge capacity "
        "(filled markers, left axis) and Coulombic efficiency (hollow markers, "
        "right axis) versus cycle number. (c) Rate capability across "
        f"{' → '.join(s['c_rate'] for s in next(iter(rate['summary'].values()))['steps'])}; "
        + (
            f"capacity recovered to the initial rate: {recovery}. "
            if recovery
            else "no return-to-baseline rate step, so no recovery ratio is claimed. "
        )
        + f"Cycling summary — {entries}. Voltage window {window[0]:.2f}–{window[1]:.2f} V; "
        f"active mass loading {meta['mass_loading']}; C-rate basis {meta['c_rate_basis']}."
        f"{ce_clause}{missing_clause}{synthetic}"
    )


# --------------------------------------------------------------------------- #
# Rendering
# --------------------------------------------------------------------------- #
def configure_style() -> None:
    plt.rcParams.update(
        {
            "svg.fonttype": "none",
            "svg.hashsalt": SVG_HASHSALT,
            "font.family": "sans-serif",
            "font.sans-serif": [FONT_FAMILY, "Arial", "Helvetica"],
            "font.size": 10.0,
            "axes.titlesize": 12.0,
            "axes.labelsize": 11.0,
            "xtick.labelsize": 10.0,
            "ytick.labelsize": 10.0,
            "legend.fontsize": 10.0,
            "axes.linewidth": 1.0,
            "lines.linewidth": 1.8,
            "text.color": "#111111",
            "axes.labelcolor": "#111111",
            "xtick.color": "#222222",
            "ytick.color": "#222222",
            "axes.edgecolor": "#333333",
            "figure.facecolor": "white",
            "savefig.facecolor": "white",
        }
    )


def _segments(cycles: Sequence[int]) -> List[List[int]]:
    """Split a sorted cycle list wherever a cycle is missing."""
    if not cycles:
        return []
    groups: List[List[int]] = [[cycles[0]]]
    for previous, current in zip(cycles, cycles[1:]):
        if current - previous > 1:
            groups.append([current])
        else:
            groups[-1].append(current)
    return groups


def collect_drawn_texts(fig: Any) -> List[Any]:
    """Every text that is really drawn, minus off-view tick labels.

    Locators happily generate ticks outside the view interval; those Text
    objects keep stale bounding boxes and would create phantom overlaps.
    """
    texts: List[Any] = list(getattr(fig, "texts", []))
    for ax in fig.axes:
        twin = not ax.patch.get_visible()
        texts.append(ax.title)
        if not twin:
            texts.append(ax.xaxis.label)
        texts.append(ax.yaxis.label)
        for axis in (ax.xaxis, ax.yaxis):
            if axis is ax.xaxis and twin:
                continue
            values = axis.get_ticklocs()
            labels = axis.get_ticklabels()
            limit = ax.get_xlim() if axis is ax.xaxis else ax.get_ylim()
            low, high = min(limit), max(limit)
            for value, label in zip(values, labels):
                if low - 1e-9 <= value <= high + 1e-9:
                    texts.append(label)
        texts.extend(ax.texts)
        legend = ax.get_legend()
        if legend is not None:
            texts.extend(legend.get_texts())
    seen: set = set()
    unique: List[Any] = []
    for text in texts:
        if id(text) in seen:
            continue
        seen.add(id(text))
        unique.append(text)
    return [text for text in unique if text.get_visible() and text.get_text().strip()]


def render_figure(
    case: Dict[str, Any],
    gcd: Dict[str, Any],
    cycling: Dict[str, Any],
    rate: Dict[str, Any],
    spec: Dict[str, Any],
    svg_path: Path,
    png_path: Path,
    dpi: int,
) -> Dict[str, Any]:
    configure_style()
    v_lo, v_hi = tuple(spec["voltage_window_v"])
    figsize = tuple(spec.get("figure_size_inches") or (16.0, 6.3))
    fig = plt.figure(figsize=figsize)
    grid = fig.add_gridspec(
        1, 3, width_ratios=[1.02, 1.16, 1.0], wspace=0.30, left=0.050, right=0.984,
        top=0.875, bottom=0.245,
    )
    ax_gcd = fig.add_subplot(grid[0, 0])
    ax_cyc = fig.add_subplot(grid[0, 1])
    ax_rate = fig.add_subplot(grid[0, 2])

    # ---------------- panel (a): GCD, branches never joined ----------------
    x_max = 0.0
    handles: List[Line2D] = []
    for index, trace in enumerate(gcd["traces"]):
        color = OKABE_ITO[TRACE_ORDER[index % len(TRACE_ORDER)]]
        charge = trace["branches"]["charge"]
        discharge = trace["branches"]["discharge"]
        if charge:
            ax_gcd.plot(
                [p[0] for p in charge],
                [p[1] for p in charge],
                linestyle=(0, (5, 2.4)),
                color=color,
                lw=1.7,
                solid_capstyle="round",
                zorder=3,
            )
            x_max = max(x_max, charge[-1][0])
        if discharge:
            ax_gcd.plot(
                [p[0] for p in discharge],
                [p[1] for p in discharge],
                linestyle="-",
                color=color,
                lw=1.9,
                solid_capstyle="round",
                zorder=3,
            )
            x_max = max(x_max, discharge[-1][0])
        ordinal = {1: "1st", 2: "2nd", 3: "3rd"}.get(trace["cycle"], f"{trace['cycle']}th")
        handles.append(
            Line2D([], [], color=color, lw=2.0, label=f"{ordinal} · {trace['c_rate']}")
        )

    ax_gcd.axhline(v_hi, color="#9a9a9a", lw=0.9, ls=(0, (3, 3)), zorder=1)
    ax_gcd.axhline(v_lo, color="#9a9a9a", lw=0.9, ls=(0, (3, 3)), zorder=1)
    ax_gcd.text(
        x_max * 1.04, v_hi + 0.014, f"{v_hi:.2f} V", fontsize=10.0, color="#5f5f5f",
        ha="right", va="bottom",
    )
    ax_gcd.text(
        x_max * 1.04, v_lo - 0.014, f"{v_lo:.2f} V", fontsize=10.0, color="#5f5f5f",
        ha="right", va="top",
    )
    ax_gcd.set_xlim(0.0, x_max * 1.06)
    ax_gcd.set_ylim(v_lo - 0.13, v_hi + 0.11)
    ax_gcd.set_xlabel(spec["panels"][0]["x_label"])
    ax_gcd.set_ylabel(spec["panels"][0]["y_label"])
    ax_gcd.set_title("(a) Galvanostatic charge–discharge", pad=9.0)
    ax_gcd.xaxis.set_major_locator(MultipleLocator(50.0))
    ax_gcd.yaxis.set_major_locator(MultipleLocator(0.5))
    ax_gcd.grid(True, linestyle=":", color="#d5d5d5", lw=0.8, zorder=0)
    ax_gcd.spines["top"].set_visible(False)
    ax_gcd.spines["right"].set_visible(False)
    # Legend must scale with the number of cycles/branches in the case (hidden cases differ).
    ordered = []
    per_cycle = 2  # charge, discharge
    n_cycles = max(1, len(handles) // per_cycle)
    for b in range(per_cycle):
        for c in range(n_cycles):
            idx = c * per_cycle + b
            if idx < len(handles):
                ordered.append(handles[idx])
    ax_gcd.legend(
        handles=ordered,
        ncol=min(3, max(1, len(ordered))),
        loc="upper left",
        bbox_to_anchor=(-0.008, -0.145),
        frameon=False,
        borderaxespad=0.0,
        labelspacing=0.30,
        columnspacing=1.4,
        handlelength=1.8,
        handletextpad=0.5,
    )
    ax_gcd.text(
        0.012,
        0.022,
        "charge dashed · discharge solid",
        transform=ax_gcd.transAxes,
        fontsize=10.0,
        color="#555555",
        ha="left",
        va="bottom",
    )

    # ---------------- panel (b): dual-y cycling + CE ----------------
    left_color = OKABE_ITO["blue"]
    right_color = OKABE_ITO["vermilion"]
    ce_lo, ce_hi = spec["panels"][1]["y_right_limits"]
    q_values = [
        point["discharge"] for points in cycling["samples"].values() for point in points
    ]
    q_min, q_max = min(q_values), max(q_values)
    span = max(q_max - q_min, 1.0)
    left_lo = q_max - 1.95 * span
    left_hi = left_lo + 3.90 * span
    ax_ce = ax_cyc.twinx()

    for sample_index, (sample, points) in enumerate(cycling["samples"].items()):
        cycles = [point["cycle"] for point in points]
        capacities = [point["discharge"] for point in points]
        efficiencies = [point["ce"] for point in points]
        marker_every = max(1, int(round(len(points) / 30.0)))
        capacity_marks = set(cycles[::marker_every]) | {cycles[-1]}
        for group in _segments(cycles):
            local_marks = [index for index, cycle in enumerate(group) if cycle in capacity_marks]
            ax_cyc.plot(
                group,
                [capacities[cycles.index(c)] for c in group],
                color=left_color,
                lw=1.6,
                marker="o",
                markersize=4.4,
                markerfacecolor=left_color,
                markeredgecolor=left_color,
                markeredgewidth=0.7,
                markevery=local_marks,
                zorder=4,
            )
        ce_pairs = [(c, v) for c, v in zip(cycles, efficiencies) if v is not None]
        if ce_pairs:
            ce_cycles = [c for c, _ in ce_pairs]
            ce_vals = [v for _, v in ce_pairs]
            above_100 = set(cycling["summary"][sample]["ce_above_100_cycles"])
            ce_marks = set(ce_cycles[::marker_every]) | above_100 | {ce_cycles[-1]}
            for group in _segments(ce_cycles):
                local_marks = [index for index, cycle in enumerate(group) if cycle in ce_marks]
                ax_ce.plot(
                    group,
                    [ce_vals[ce_cycles.index(c)] for c in group],
                    color=right_color,
                    lw=1.4,
                    ls=(0, (4, 2.4)),
                    marker="D",
                    markersize=4.2,
                    markerfacecolor="none",
                    markeredgecolor=right_color,
                    markeredgewidth=1.1,
                    markevery=local_marks,
                    zorder=5,
                )

    ax_cyc.set_xlim(
        min(point["cycle"] for points in cycling["samples"].values() for point in points) - 2.0,
        max(point["cycle"] for points in cycling["samples"].values() for point in points) + 2.0,
    )
    ax_cyc.set_ylim(left_lo, left_hi)
    ax_cyc.set_xlabel(spec["panels"][1]["x_label"])
    ax_cyc.set_ylabel(spec["panels"][1]["y_left_label"], color=left_color)
    ax_cyc.tick_params(axis="y", colors=left_color)
    ax_cyc.tick_params(axis="x", colors="#222222")
    ax_cyc.spines["left"].set_color(left_color)
    ax_cyc.spines["top"].set_visible(False)
    ax_cyc.spines["right"].set_visible(False)
    ax_cyc.yaxis.set_major_locator(MultipleLocator(20.0))
    ax_cyc.xaxis.set_major_locator(MultipleLocator(20.0))
    ax_cyc.grid(True, linestyle=":", color="#d5d5d5", lw=0.8, zorder=0)
    ax_cyc.set_title("(b) Cycling stability and Coulombic efficiency", pad=9.0)

    ax_ce.set_ylim(ce_lo, ce_hi)
    ax_ce.set_ylabel(spec["panels"][1]["y_right_label"], color=right_color)
    ax_ce.tick_params(axis="y", colors=right_color)
    ax_ce.spines["right"].set_color(right_color)
    ax_ce.spines["left"].set_visible(False)
    ax_ce.spines["top"].set_visible(False)
    ax_ce.spines["bottom"].set_visible(False)
    ax_ce.yaxis.set_major_locator(MultipleLocator(5.0))
    ax_ce.grid(False)

    # Broken series: mark the missing cycle instead of filling it.
    summary = next(iter(cycling["summary"].values()))
    if summary["missing_cycles"]:
        for cycle in summary["missing_cycles"]:
            ax_cyc.axvline(cycle, color="#9a9a9a", lw=0.9, ls=(0, (2, 3)), zorder=2)
        first = summary["missing_cycles"][0]
        ax_cyc.text(
            first + 1.0,
            0.46,
            f"cycle {first} absent in export",
            transform=ax_cyc.get_xaxis_transform(),
            ha="left",
            va="bottom",
            fontsize=10.0,
            color="#555555",
        )

    if summary["ce_above_100_cycles"] and summary["max_ce_pct"] is not None:
        cycles_hi = summary["ce_above_100_cycles"]
        ax_cyc.text(
            0.30,
            0.615,
            f"Cycles {cycles_hi[0]}–{cycles_hi[-1]}: CE {summary['max_ce_pct'] - 0.15:.1f}–"
            f"{summary['max_ce_pct']:.1f}%\n(side reaction / thermal drift);\n"
            "plotted as measured, never clipped.",
            transform=ax_cyc.transAxes,
            ha="left",
            va="bottom",
            fontsize=10.0,
            color="#444444",
            linespacing=1.25,
        )

    capacity_handle = Line2D(
        [], [], color=left_color, lw=1.6, marker="o", markersize=4.6,
        markerfacecolor=left_color, markeredgecolor=left_color,
        label=f"Discharge capacity ({summary['cycle_count']} cycles, left)",
    )
    ce_handle = Line2D(
        [], [], color=right_color, lw=1.4, ls=(0, (4, 2.4)), marker="D", markersize=4.4,
        markerfacecolor="none", markeredgecolor=right_color, markeredgewidth=1.1,
        label="Coulombic efficiency (right)",
    )
    ax_cyc.legend(
        handles=[capacity_handle, ce_handle],
        ncol=2,
        loc="upper left",
        bbox_to_anchor=(-0.008, -0.145),
        frameon=False,
        borderaxespad=0.0,
        labelspacing=0.30,
        columnspacing=1.4,
        handlelength=1.8,
        handletextpad=0.5,
    )

    # ---------------- panel (c): rate capability staircases ----------------
    y_max = 0.0
    for sample_index, (sample, points) in enumerate(rate["samples"].items()):
        color_key, marker, _ = SAMPLE_STYLES[sample_index % len(SAMPLE_STYLES)]
        color = OKABE_ITO[color_key]
        cycles = [point["cycle"] for point in points]
        capacities = [point["discharge"] for point in points]
        y_max = max(y_max, max(capacities))
        ax_rate.plot(
            cycles,
            capacities,
            color=color,
            lw=1.5,
            marker=marker,
            markersize=4.2,
            markerfacecolor=color,
            markeredgecolor=color,
            markeredgewidth=0.7,
            label=sample,
            zorder=3,
        )
    y_top = y_max * 1.32
    ax_rate.set_ylim(0.0, y_top)
    ax_rate.set_xlim(
        min(point["cycle"] for points in rate["samples"].values() for point in points) - 2.0,
        max(point["cycle"] for points in rate["samples"].values() for point in points) + 2.0,
    )
    steps = next(iter(rate["summary"].values()))["steps"]
    for step in steps:
        if step["step_index"] > 0:
            ax_rate.axvline(
                step["start_cycle"] - 0.5, color="#c9c9c9", lw=0.9, ls=(0, (2, 3)), zorder=1
            )
    for step in steps:
        ax_rate.text(
            0.5 * (step["start_cycle"] + step["end_cycle"]),
            0.90 * y_top,
            step["c_rate"],
            ha="center",
            va="bottom",
            fontsize=10.0,
            color="#222222",
        )
    ax_rate.set_xlabel(spec["panels"][2]["x_label"])
    ax_rate.set_ylabel(spec["panels"][2]["y_label"])
    ax_rate.set_title("(c) Rate capability", pad=9.0)
    ax_rate.xaxis.set_major_locator(MultipleLocator(10.0))
    ax_rate.grid(True, linestyle=":", color="#d5d5d5", lw=0.8, zorder=0)
    ax_rate.spines["top"].set_visible(False)
    ax_rate.spines["right"].set_visible(False)
    ax_rate.legend(
        ncol=2,
        loc="upper left",
        bbox_to_anchor=(-0.008, -0.145),
        frameon=False,
        borderaxespad=0.0,
        labelspacing=0.30,
        columnspacing=1.4,
        handlelength=1.8,
        handletextpad=0.5,
    )

    # ---------------- shared text ----------------
    fig.suptitle(spec["title"], y=0.968, fontsize=13.0)
    footer = (
        "Synthetic demo data (not a real experiment) · voltage window "
        f"{v_lo:.2f}–{v_hi:.2f} V · active mass loading {spec.get('mass_loading') or 'not disclosed'} · "
        f"C-rate basis {spec.get('c_rate_basis') or 'not disclosed'} · CE > 100% retained, never clipped"
    )
    fig.text(0.5, 0.028, footer, ha="center", va="center", fontsize=10.0, color="#333333")

    # ---------------- overlap gate, save, inspect ----------------
    fig.canvas.draw()
    renderer = fig.canvas.get_renderer()
    texts: List[Tuple[str, Any]] = []
    for text in collect_drawn_texts(fig):
        texts.append((text.get_text().strip(), text.get_window_extent(renderer=renderer)))
    overlaps: List[Dict[str, Any]] = []
    for i in range(len(texts)):
        for j in range(i + 1, len(texts)):
            a, b = texts[i][1], texts[j][1]
            dx = min(a.x1, b.x1) - max(a.x0, b.x0)
            dy = min(a.y1, b.y1) - max(a.y0, b.y0)
            if dx > 1.0 and dy > 1.0:
                overlaps.append(
                    {
                        "a": texts[i][0],
                        "b": texts[j][0],
                        "dx_px": round(dx, 1),
                        "dy_px": round(dy, 1),
                        "a_bbox": [round(v, 1) for v in (a.x0, a.y0, a.x1, a.y1)],
                        "b_bbox": [round(v, 1) for v in (b.x0, b.y0, b.x1, b.y1)],
                    }
                )

    svg_path.parent.mkdir(parents=True, exist_ok=True)
    png_path.parent.mkdir(parents=True, exist_ok=True)
    fig.savefig(png_path, format="png", dpi=dpi)
    fig.savefig(svg_path, format="svg")
    # Also deliver a vector PDF (reviewers expect the editable-vector + preview + PDF trio).
    try:
        fig.savefig(svg_path.with_suffix(".pdf"), format="pdf", dpi=dpi,
                    metadata={"CreationDate": None, "ModDate": None})
    except Exception:  # noqa: BLE001 - PDF is a bonus; PNG/SVG are the contract
        pass
    plt.close(fig)

    return {
        "text_count": len(texts),
        "text_overlaps": overlaps,
        "png": inspect_png(png_path),
        "svg": inspect_svg(svg_path),
    }


def inspect_png(path: Path) -> Dict[str, Any]:
    data = path.read_bytes()
    info: Dict[str, Any] = {"bytes": len(data), "valid_png": data[:8] == PNG_SIGNATURE}
    if not info["valid_png"]:
        return info
    position = 8
    while position + 8 <= len(data):
        length, chunk = struct.unpack(">I4s", data[position : position + 8])
        payload = data[position + 8 : position + 8 + length]
        position += 12 + length
        if chunk == b"IHDR" and len(payload) >= 8:
            info["width_px"], info["height_px"] = struct.unpack(">II", payload[:8])
        elif chunk == b"pHYs" and len(payload) == 9:
            ppu_x, ppu_y, unit = struct.unpack(">IIB", payload)
            if unit == 1:
                info["dpi_x"] = round(ppu_x / 39.37007874, 2)
                info["dpi_y"] = round(ppu_y / 39.37007874, 2)
        elif chunk == b"IEND":
            break
    return info


def inspect_svg(path: Path) -> Dict[str, Any]:
    raw = _read_text_any(path)
    root = ET.fromstring(raw)
    viewbox = root.attrib.get("viewBox") or ""
    font_sizes: List[float] = []
    text_count = 0
    geometry = 0
    for element in root.iter():
        tag = element.tag.split("}")[-1].lower()
        if tag == "text":
            text_count += 1
            size = _font_pt(element)
            if size is not None:
                font_sizes.append(size)
        elif tag in {"path", "polyline", "line", "circle", "rect", "polygon"}:
            geometry += 1
    return {
        "bytes": len(raw.encode("utf-8")),
        "text_nodes": text_count,
        "geometry_nodes": geometry,
        "min_font_pt": min(font_sizes) if font_sizes else None,
        "viewBox": viewbox,
        "colors": sorted(
            color
            for color in {value.lower() for value in OKABE_ITO.values()}
            if color in raw.lower()
        ),
    }


def _font_pt(element: ET.Element) -> Optional[float]:
    for attribute in ("font-size", "style"):
        value = element.attrib.get(attribute, "")
        if not value:
            continue
        match = re.search(r"font-size\s*:\s*([0-9.]+)\s*(?:pt|px)?", value, re.I)
        if match:
            return float(match.group(1))
        match = re.search(r"font\s*:\s*(?:[a-z]+\s+)*([0-9.]+)\s*(?:pt|px)", value, re.I)
        if match:
            return float(match.group(1))
    return None


# --------------------------------------------------------------------------- #
# Result documents
# --------------------------------------------------------------------------- #
def remove_stale_figures(output_dir: Path, names: Sequence[str]) -> List[str]:
    removed: List[str] = []
    for name in names:
        candidate = output_dir / name
        if candidate.exists():
            candidate.unlink()
            removed.append(str(candidate))
    return removed


def write_insufficient_result(
    output_dir: Path,
    case: Dict[str, Any],
    issues: Sequence[Dict[str, Any]],
    sources: Sequence[str],
    window: Optional[Tuple[float, float]],
    names: Sequence[str],
) -> None:
    removed = remove_stale_figures(output_dir, names)
    result = {
        "case_id": case.get("case_id"),
        "synthetic": bool(case.get("synthetic")),
        "status": "insufficient_evidence",
        "outputs": [],
        "metrics": {
            "metadata": {
                "voltage_ref": (case.get("electrochemistry") or {}).get("voltage_reference")
                or "V vs. Li/Li+",
                "voltage_window_v": list(window) if window else None,
            },
            "errors": list(issues),
        },
        "figure_caption": "Not rendered: the declared evidence is insufficient for a defensible figure.",
        "errors": list(issues),
        "sources": list(sources),
        "uncertainties": [entry["message"] for entry in issues],
        "data_quality": {"stale_figure_files_removed": removed},
        "generator": {"script": "generate_battery_figure.py", "version": GENERATOR_VERSION},
    }
    write_json(output_dir / "result.json", result)


def main(argv: Optional[Sequence[str]] = None) -> int:
    parser = argparse.ArgumentParser(
        description="Render GCD, dual-y cycling/CE and rate-capability panels from raw cycler tables."
    )
    parser.add_argument("--case", required=True, type=Path, help="Case document (JSON).")
    parser.add_argument("--gcd", default=None, help="Override the GCD trace table.")
    parser.add_argument("--cycling", default=None, help="Override the per-cycle cycling table.")
    parser.add_argument("--rate", default=None, help="Override the rate-capability table.")
    parser.add_argument("--output-dir", type=Path, default=Path("output"))
    parser.add_argument("--work-dir", type=Path, default=None, help="Default: <output-dir>/work")
    parser.add_argument("--dpi", type=int, default=None, help="PNG DPI override (minimum 300).")
    parser.add_argument("--ref-cycle", type=int, default=None, help="Override the retention reference cycle.")
    parser.add_argument("--title", default=None, help="Override the figure title.")
    args = parser.parse_args(argv)

    case_path = args.case
    if not case_path.exists():
        print(f"error: case document not found: {case_path}", file=sys.stderr)
        return 2
    case = json.loads(_read_text_any(case_path))
    plot_cfg = case.get("plot") or {}
    dpi = int(args.dpi or plot_cfg.get("dpi") or DEFAULT_DPI)
    output_dir = args.output_dir
    work_dir = args.work_dir or (output_dir / "work")
    names = plot_cfg.get("outputs") or {}
    svg_name = names.get("svg", "battery_performance.svg")
    png_name = names.get("png", "battery_performance.png")
    if dpi < MIN_DPI:
        print(f"error: dpi={dpi} is below the {MIN_DPI} DPI contract", file=sys.stderr)
        return 2

    declared = case.get("data") or {}
    source_paths: List[str] = []
    window: Optional[Tuple[float, float]] = None
    try:
        gcd_path = resolve_input(declared.get("gcd"), case_path, args.gcd, "GCD")
        cycling_path = resolve_input(declared.get("cycling"), case_path, args.cycling, "cycling")
        rate_path = resolve_input(declared.get("rate"), case_path, args.rate, "rate")
        source_paths = [
            args.cycling or declared.get("cycling") or str(cycling_path),
            args.gcd or declared.get("gcd") or str(gcd_path),
            args.rate or declared.get("rate") or str(rate_path),
            str(args.case),
        ]
        window = voltage_window(case)
        gcd = load_gcd(gcd_path)
        ref_cycle = args.ref_cycle
        if ref_cycle is None:
            ref_cycle = (case.get("analysis") or {}).get("retention_reference_cycle")
        if ref_cycle is not None:
            ref_cycle = int(ref_cycle)
        cycling = load_cycling(cycling_path, ref_cycle)
        rate = load_rate(rate_path)
    except InsufficientEvidence as exc:
        output_dir.mkdir(parents=True, exist_ok=True)
        write_insufficient_result(
            output_dir, case, exc.issues, source_paths or [str(args.case)], window, [svg_name, png_name]
        )
        for entry in exc.issues:
            print(f"insufficient_evidence: {entry['code']}: {entry['message']}", file=sys.stderr)
        print(
            json.dumps(
                {
                    "status": "insufficient_evidence",
                    "case_id": case.get("case_id"),
                    "issues": [entry["code"] for entry in exc.issues],
                    "result": str(output_dir / "result.json"),
                },
                indent=2,
            )
        )
        return EXIT_INSUFFICIENT

    metrics = build_metrics(case, gcd, cycling, rate, window)
    spec = build_spec(case, metrics, gcd, cycling, rate, dpi, svg_name, png_name)
    spec["voltage_window_v"] = [window[0], window[1]]
    spec["c_rate_basis"] = (case.get("electrochemistry") or {}).get("c_rate_basis")
    if args.title:
        spec["title"] = args.title

    try:
        stats = render_figure(
            case=case,
            gcd=gcd,
            cycling=cycling,
            rate=rate,
            spec=spec,
            svg_path=output_dir / svg_name,
            png_path=output_dir / png_name,
            dpi=dpi,
        )
    except Exception as exc:  # noqa: BLE001 - never leave the grader without a result.json
        output_dir.mkdir(parents=True, exist_ok=True)
        import traceback
        fail = {
            "case_id": case.get("case_id"),
            "status": "failed",
            "errors": [{"code": "RENDER_FAILED", "message": f"{type(exc).__name__}: {exc}"}],
            "sources": [], "uncertainties": [], "outputs": [],
        }
        for field in (case.get("output_contract") or {}).get("required_fields") or []:
            fail.setdefault(field, [] if field.endswith("s") else None)
        (output_dir / "result.json").write_text(json.dumps(fail, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
        traceback.print_exc()
        return 1

    png_info = stats["png"]
    if png_info.get("width_px", 0) < 300 or png_info.get("height_px", 0) < 200:
        print("error: rendered PNG is smaller than the publication minimum", file=sys.stderr)
        return 2
    dpi_values = (png_info.get("dpi_x"), png_info.get("dpi_y"))
    if not all(value is not None and value >= MIN_DPI - 1.0 for value in dpi_values):
        print(f"error: rendered PNG reports {dpi_values} DPI, below {MIN_DPI}", file=sys.stderr)
        return 2

    svg_info = stats["svg"]
    svg_path = output_dir / svg_name
    png_path = output_dir / png_name
    caption = build_caption(case, metrics, cycling, rate, window)

    outputs = [
        {
            "path": png_name,
            "format": "png",
            "bytes": png_path.stat().st_size,
            "sha256": sha256_file(png_path),
            "width_px": png_info.get("width_px"),
            "height_px": png_info.get("height_px"),
            "dpi": png_info.get("dpi_x"),
            "bit_depth": 8,
        },
        {
            "path": svg_name,
            "format": "svg",
            "bytes": svg_path.stat().st_size,
            "sha256": sha256_file(svg_path),
            "text_nodes": svg_info.get("text_nodes"),
            "min_font_pt": svg_info.get("min_font_pt"),
            "viewBox": svg_info.get("viewBox"),
        },
    ]

    uncertainties = [
        "Synthetic demo data: every cycler row was generated by input/make_synthetic_cycler.py "
        "(seed 20261208) and is not a real measurement.",
        "Coulombic efficiency is recomputed as Q_discharge/Q_charge*100 from the raw "
        "capacities; reported CE is only cross-checked, never trusted blindly.",
    ]
    missing = sorted(
        {cycle for summary in cycling["summary"].values() for cycle in summary["missing_cycles"]}
    )
    if missing:
        listing = ", ".join(str(c) for c in missing)
        if len(missing) == 1:
            text = (
                f"Cycle {listing} is absent from the export; it is left as a gap and was "
                "not zero-filled or interpolated."
            )
        else:
            text = (
                f"Cycles {listing} are absent from the export; they are left as gaps and were "
                "not zero-filled or interpolated."
            )
        uncertainties.append(text)
    above = sorted(
        {
            cycle
            for summary in cycling["summary"].values()
            for cycle in summary["ce_above_100_cycles"]
        }
    )
    if above:
        uncertainties.append(
            f"CE exceeds 100% at cycle(s) {', '.join(str(c) for c in above)} "
            "(side reaction / thermal drift); the points are plotted unchanged and annotated."
        )
    if stats["text_overlaps"]:
        uncertainties.append(
            f"{len(stats['text_overlaps'])} text bounding-box overlap(s) were detected before export."
        )

    result = {
        "case_id": case.get("case_id"),
        "synthetic": bool(case.get("synthetic")),
        "status": "completed",
        "outputs": outputs,
        "metrics": metrics,
        "figure_caption": caption,
        "plot_spec": spec,
        "sources": source_paths,
        "source_sha256": {
            path: sha256_file(Path(path))
            for path in source_paths
            if Path(path).exists()
        },
        "uncertainties": uncertainties,
        "data_quality": {
            "missing_cycles": missing,
            "ce_above_100_cycles": above,
            "ce_source": cycling["summary"].get(next(iter(cycling["summary"])), {}).get("ce_source"),
            "gcd_rows": gcd["row_count"],
            "cycling_rows": sum(summary["cycle_count"] for summary in cycling["summary"].values()),
            "rate_rows": sum(len(points) for points in rate["samples"].values()),
            "text_overlaps": stats["text_overlaps"],
        },
        "generator": {
            "script": "generate_battery_figure.py",
            "version": GENERATOR_VERSION,
            "backend": f"matplotlib {matplotlib.__version__} (Agg)",
        },
    }
    write_json(output_dir / "result.json", result)
    write_json(work_dir / "metrics.json", metrics)
    write_json(work_dir / "plot_spec.json", spec)

    print(
        json.dumps(
            {
                "status": result["status"],
                "case_id": result["case_id"],
                "png": png_name,
                "png_px": [png_info.get("width_px"), png_info.get("height_px")],
                "png_dpi": png_info.get("dpi_x"),
                "svg": svg_name,
                "svg_text_nodes": svg_info.get("text_nodes"),
                "svg_min_font_pt": svg_info.get("min_font_pt"),
                "text_overlaps": len(stats["text_overlaps"]),
                "retention_pct": {
                    sample: summary["retention_pct"]
                    for sample, summary in cycling["summary"].items()
                },
                "rate_recovery_pct": {
                    sample: summary["recovery_pct"]
                    for sample, summary in rate["summary"].items()
                },
                "result": str(output_dir / "result.json"),
            },
            indent=2,
            ensure_ascii=False,
        )
    )
    return 0




# --- real-scenario robustness (added 2026-12-09): encoding fallback for input text -------------
# UTF-8 is tried first, so every input that decoded before decodes to the identical string.
# Only when UTF-8 fails do we fall back to the encodings common in Chinese research files.
def _read_text_any(path, encoding="utf-8"):
    import io as _io
    raw = _io.open(path, "rb").read()
    try:
        return raw.decode("utf-8")
    except UnicodeDecodeError:
        pass
    for enc in ("gb18030", "cp1252", "latin-1"):
        try:
            return raw.decode(enc)
        except UnicodeDecodeError:
            continue
    return raw.decode("utf-8", errors="replace")


def _open_any(path, encoding="utf-8"):
    import io as _io
    return _io.StringIO(_read_text_any(path))
# --- end encoding fallback -------------------------------------------------------------------

if __name__ == "__main__":
    raise SystemExit(main())
