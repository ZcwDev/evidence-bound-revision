#!/usr/bin/env python3
"""Pure-stdlib deterministic Battery Electrochemistry Plot Audit CLI (S02).

3-Gate Non-Blocking Audit CLI:
  - verify-data   : Audits raw GCD, cycling, and rate CSVs + metrics.json
                    (exact retention & CE recomputation, physical guardrails)
  - verify-figure : Audits editable SVG (viewBox, <text> >=10pt, dual-y axis
                    & color/marker encoding) and >=300 DPI PNG (binary IHDR/pHYs)
  - verify-result : Audits result.json against native output_contract,
                    /input/... & /app/... paths, plain-string or object
                    sources/uncertainties, optional sha256, and honesty gate

Default exit code is 0 (non-blocking) with structured JSON {ok, errors, warnings}.
Pass --strict to exit 1 when errors is non-empty.
Pure Python 3.9+ stdlib — zero third-party dependencies.
"""

from __future__ import annotations

import argparse
import csv
import hashlib
import json
import math
import re
import struct
import sys
import xml.etree.ElementTree as ET
from pathlib import Path
from typing import Any, Dict, List, Optional, Sequence, Tuple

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

VOLTAGE_REF_PATTERNS = (
    r"vs\.?\s*(li/li\+|na/na\+|k/k\+|zn/zn2\+|mg/mg2\+|ca/ca2\+|al/al3\+|she|rhe|ag/agcl|sce)",
    r"full[\s\-_]?cell",
)

PNG_SIGNATURE = b"\x89PNG\r\n\x1a\n"


def _find_col(fieldnames: Sequence[str], aliases: Sequence[str]) -> Optional[str]:
    lower_map = {name.strip().lower(): name for name in fieldnames if name}
    for alias in aliases:
        if alias in lower_map:
            return lower_map[alias]
    return None


def _parse_float(val: Any) -> Tuple[Optional[float], bool]:
    """Return (float_or_none, is_bad_non_finite_or_invalid)."""
    if val is None:
        return None, False
    s = str(val).strip()
    if not s or s.lower() in {"na", "n/a", "null", "none", "-"}:
        return None, False
    if s.lower() in {"nan", "inf", "-inf", "+inf", "infinity", "-infinity"}:
        return None, True
    try:
        num = float(s)
    except ValueError:
        return None, True
    if not math.isfinite(num):
        return None, True
    return num, False


def _read_csv(path: Path) -> Tuple[List[str], List[Dict[str, str]]]:
    with path.open("r", encoding="utf-8-sig", newline="") as fh:
        reader = csv.DictReader(fh)
        return list(reader.fieldnames or []), [dict(r) for r in reader]


def _add_issue(
    bucket: List[Dict[str, Any]], code: str, message: str, **details: Any
) -> None:
    entry: Dict[str, Any] = {"code": code, "message": message}
    if details:
        entry["details"] = details
    bucket.append(entry)


def _norm_branch(val: Any) -> str:
    s = str(val or "").strip().lower()
    if s in {"charge", "chg", "c", "charging", "delithiation", "oxidation"}:
        return "charge"
    if s in {"discharge", "dis", "dchg", "d", "discharging", "lithiation", "reduction"}:
        return "discharge"
    return s


def _has_voltage_ref(text: str) -> bool:
    low = (text or "").strip().lower()
    if not low:
        return False
    return any(re.search(pat, low) for pat in VOLTAGE_REF_PATTERNS)


def audit_data(
    gcd_path: Optional[Path],
    cycling_path: Optional[Path],
    rate_path: Optional[Path],
    metrics_path: Optional[Path],
    spec_path: Optional[Path],
) -> Dict[str, Any]:
    errors: List[Dict[str, Any]] = []
    warnings: List[Dict[str, Any]] = []
    computed: Dict[str, Any] = {}

    metrics_doc: Dict[str, Any] = {}
    if metrics_path:
        if not metrics_path.exists():
            _add_issue(errors, "missing_metrics_file", f"Metrics file not found: {metrics_path}")
        else:
            metrics_doc = json.loads(_read_text_any(metrics_path))

    spec_doc: Dict[str, Any] = {}
    if spec_path:
        if not spec_path.exists():
            _add_issue(errors, "missing_spec_file", f"Spec file not found: {spec_path}")
        else:
            spec_doc = json.loads(_read_text_any(spec_path))

    has_any_crate = False

    # 1. Audit GCD CSV
    if gcd_path:
        if not gcd_path.exists():
            _add_issue(errors, "missing_gcd_file", f"GCD CSV not found: {gcd_path}")
        else:
            fieldnames, rows = _read_csv(gcd_path)
            sample_col = _find_col(fieldnames, SAMPLE_ALIASES)
            cycle_col = _find_col(fieldnames, CYCLE_ALIASES)
            branch_col = _find_col(fieldnames, BRANCH_ALIASES)
            cap_col = _find_col(fieldnames, GCD_CAP_ALIASES)
            volt_col = _find_col(fieldnames, VOLTAGE_ALIASES)
            crate_col = _find_col(fieldnames, CRATE_ALIASES)

            if not cap_col or not volt_col:
                _add_issue(
                    errors,
                    "gcd_missing_columns",
                    "GCD CSV must contain specific capacity and voltage columns.",
                    fieldnames=fieldnames,
                )
            else:
                if crate_col and any((r.get(crate_col) or "").strip() for r in rows):
                    has_any_crate = True
                if not branch_col:
                    _add_issue(
                        errors,
                        "unseparated_gcd_branches",
                        "GCD CSV lacks a charge/discharge branch column (risk of connecting charge and discharge with spurious vertical lines).",
                    )
                branches_seen = set()
                v_vals: List[float] = []
                for idx, row in enumerate(rows, start=2):
                    cap, bad_cap = _parse_float(row.get(cap_col))
                    volt, bad_v = _parse_float(row.get(volt_col))
                    if bad_cap or bad_v:
                        _add_issue(
                            errors,
                            "non_finite_value",
                            f"Non-finite or invalid numeric value in GCD CSV row {idx}.",
                            row=idx,
                        )
                        continue
                    if cap is not None and cap < 0:
                        _add_issue(
                            errors,
                            "negative_capacity",
                            f"Physically impossible negative capacity ({cap}) in GCD CSV row {idx}.",
                            row=idx,
                            capacity=cap,
                        )
                    if volt is not None:
                        v_vals.append(volt)
                    if branch_col:
                        b = _norm_branch(row.get(branch_col))
                        if b:
                            branches_seen.add(b)
                computed["gcd"] = {
                    "row_count": len(rows),
                    "branches": sorted(branches_seen),
                    "voltage_window_v": [round(min(v_vals), 4), round(max(v_vals), 4)]
                    if v_vals
                    else None,
                }

    # 2. Audit Cycling CSV
    if cycling_path:
        if not cycling_path.exists():
            _add_issue(errors, "missing_cycling_file", f"Cycling CSV not found: {cycling_path}")
        else:
            fieldnames, rows = _read_csv(cycling_path)
            sample_col = _find_col(fieldnames, SAMPLE_ALIASES)
            cycle_col = _find_col(fieldnames, CYCLE_ALIASES)
            chg_col = _find_col(fieldnames, CHG_CAP_ALIASES)
            dchg_col = _find_col(fieldnames, DCHG_CAP_ALIASES)
            ce_col = _find_col(fieldnames, CE_ALIASES)
            crate_col = _find_col(fieldnames, CRATE_ALIASES)

            if not cycle_col or not dchg_col:
                _add_issue(
                    errors,
                    "cycling_missing_columns",
                    "Cycling CSV must contain cycle and discharge capacity columns.",
                    fieldnames=fieldnames,
                )
            else:
                if crate_col and any((r.get(crate_col) or "").strip() for r in rows):
                    has_any_crate = True
                by_sample: Dict[str, List[Dict[str, Any]]] = {}
                for idx, row in enumerate(rows, start=2):
                    sample = (row.get(sample_col, "") if sample_col else "").strip() or "Cell-1"
                    cyc_f, bad_cyc = _parse_float(row.get(cycle_col))
                    dchg, bad_dchg = _parse_float(row.get(dchg_col))
                    chg, bad_chg = _parse_float(row.get(chg_col)) if chg_col else (None, False)
                    ce_rep, bad_ce = _parse_float(row.get(ce_col)) if ce_col else (None, False)

                    if bad_cyc or bad_dchg or bad_chg or bad_ce:
                        _add_issue(
                            errors,
                            "non_finite_value",
                            f"Non-finite or invalid numeric value in cycling CSV row {idx}.",
                            row=idx,
                        )
                        continue
                    if cyc_f is None or dchg is None:
                        continue
                    cyc = int(round(cyc_f))
                    if cyc <= 0:
                        _add_issue(
                            errors,
                            "invalid_cycle_number",
                            f"Cycle number must be positive (got {cyc} at row {idx}).",
                            row=idx,
                            cycle=cyc,
                        )
                        continue
                    if dchg < 0 or (chg is not None and chg < 0):
                        _add_issue(
                            errors,
                            "negative_capacity",
                            f"Physically impossible negative capacity at cycle {cyc} (row {idx}).",
                            row=idx,
                            cycle=cyc,
                            discharge_capacity=dchg,
                            charge_capacity=chg,
                        )

                    ce_calc: Optional[float] = None
                    if chg is not None and chg > 0:
                        ce_calc = (dchg / chg) * 100.0
                        if ce_rep is not None and abs(ce_rep - ce_calc) > 0.25:
                            _add_issue(
                                errors,
                                "ce_arithmetic_drift",
                                f"Reported CE ({ce_rep:.2f}%) disagrees with Q_discharge/Q_charge*100 ({ce_calc:.2f}%) for {sample} cycle {cyc}.",
                                sample=sample,
                                cycle=cyc,
                                reported_ce_pct=ce_rep,
                                recomputed_ce_pct=round(ce_calc, 4),
                            )

                    ce_effective = ce_calc if ce_calc is not None else ce_rep
                    if ce_effective is not None:
                        if ce_effective <= 0.0 or ce_effective > 105.0:
                            _add_issue(
                                errors,
                                "ce_physically_impossible",
                                f"Physically impossible CE ({ce_effective:.2f}%) for {sample} cycle {cyc}.",
                                sample=sample,
                                cycle=cyc,
                                ce_pct=round(ce_effective, 4),
                            )
                        elif ce_effective > 100.5:
                            _add_issue(
                                warnings,
                                "ce_above_100_unannotated",
                                f"CE exceeds 100.5% ({ce_effective:.2f}%) for {sample} cycle {cyc}; annotate side-reaction/temperature drift honestly without clipping.",
                                sample=sample,
                                cycle=cyc,
                                ce_pct=round(ce_effective, 4),
                            )

                    by_sample.setdefault(sample, []).append(
                        {
                            "row": idx,
                            "cycle": cyc,
                            "charge": chg,
                            "discharge": dchg,
                            "ce": ce_effective,
                        }
                    )

                cycling_computed: Dict[str, Any] = {}
                for sample, pts in by_sample.items():
                    seen_cycles = set()
                    for pt in pts:
                        if pt["cycle"] in seen_cycles:
                            _add_issue(
                                errors,
                                "duplicate_cycle",
                                f"Duplicate cycle {pt['cycle']} for sample {sample}.",
                                sample=sample,
                                cycle=pt["cycle"],
                            )
                        seen_cycles.add(pt["cycle"])

                    pts.sort(key=lambda item: item["cycle"])
                    # Silent zero-fill check on interior cycles
                    positive_caps = [pt["discharge"] for pt in pts if pt["discharge"] > 10.0]
                    if positive_caps:
                        for i, pt in enumerate(pts):
                            if pt["discharge"] == 0.0 or (pt["charge"] is not None and pt["charge"] == 0.0):
                                prev_ok = i > 0 and pts[i - 1]["discharge"] > 10.0
                                next_ok = i + 1 < len(pts) and pts[i + 1]["discharge"] > 10.0
                                if prev_ok or next_ok:
                                    _add_issue(
                                        errors,
                                        "silent_zero_fill",
                                        f"Suspected silent zero-fill on {sample} cycle {pt['cycle']} (capacity=0.0 adjacent to normal cycling).",
                                        sample=sample,
                                        cycle=pt["cycle"],
                                    )

                    # Recompute exact retention & CE summary
                    rep_sample = (
                        metrics_doc.get("cycling", {}).get("samples", {}).get(sample, {})
                        if isinstance(metrics_doc, dict)
                        else {}
                    )
                    ref_cycle = rep_sample.get("ref_cycle")
                    ref_pt = pts[0]
                    if ref_cycle is not None:
                        for pt in pts:
                            if pt["cycle"] == ref_cycle:
                                ref_pt = pt
                                break
                    last_pt = pts[-1]
                    retention_calc = (
                        (last_pt["discharge"] / ref_pt["discharge"]) * 100.0
                        if ref_pt["discharge"] > 0
                        else None
                    )
                    ce_vals = [pt["ce"] for pt in pts if pt["ce"] is not None]
                    avg_ce_calc = (sum(ce_vals) / len(ce_vals)) if ce_vals else None
                    ice_calc = ce_vals[0] if ce_vals else None

                    cycling_computed[sample] = {
                        "ref_cycle": ref_pt["cycle"],
                        "last_cycle": last_pt["cycle"],
                        "retention_pct": round(retention_calc, 4) if retention_calc is not None else None,
                        "ice_pct": round(ice_calc, 4) if ice_calc is not None else None,
                        "avg_ce_pct": round(avg_ce_calc, 4) if avg_ce_calc is not None else None,
                    }

                    if rep_sample:
                        rep_ret = rep_sample.get("retention_pct")
                        if (
                            rep_ret is not None
                            and retention_calc is not None
                            and abs(float(rep_ret) - retention_calc) > 0.15
                        ):
                            _add_issue(
                                errors,
                                "retention_arithmetic_drift",
                                f"Reported retention ({rep_ret}%) disagrees with C_N/C_ref*100 ({retention_calc:.2f}%) for {sample}.",
                                sample=sample,
                                reported_retention_pct=rep_ret,
                                recomputed_retention_pct=round(retention_calc, 4),
                            )
                        rep_avg_ce = rep_sample.get("avg_ce_pct")
                        if (
                            rep_avg_ce is not None
                            and avg_ce_calc is not None
                            and abs(float(rep_avg_ce) - avg_ce_calc) > 0.20
                        ):
                            _add_issue(
                                errors,
                                "ce_summary_drift",
                                f"Reported avg_ce_pct ({rep_avg_ce}%) disagrees with recomputed mean CE ({avg_ce_calc:.2f}%) for {sample}.",
                                sample=sample,
                                reported_avg_ce_pct=rep_avg_ce,
                                recomputed_avg_ce_pct=round(avg_ce_calc, 4),
                            )
                computed["cycling"] = cycling_computed

    # 3. Audit Rate CSV
    if rate_path:
        if not rate_path.exists():
            _add_issue(errors, "missing_rate_file", f"Rate CSV not found: {rate_path}")
        else:
            fieldnames, rows = _read_csv(rate_path)
            sample_col = _find_col(fieldnames, SAMPLE_ALIASES)
            cycle_col = _find_col(fieldnames, CYCLE_ALIASES)
            crate_col = _find_col(fieldnames, CRATE_ALIASES)
            dchg_col = _find_col(fieldnames, DCHG_CAP_ALIASES)

            if not cycle_col or not crate_col or not dchg_col:
                _add_issue(
                    errors,
                    "rate_missing_columns",
                    "Rate CSV must contain cycle, c_rate, and discharge capacity columns.",
                    fieldnames=fieldnames,
                )
            else:
                has_any_crate = True
                by_sample_rate: Dict[str, List[Dict[str, Any]]] = {}
                for idx, row in enumerate(rows, start=2):
                    sample = (row.get(sample_col, "") if sample_col else "").strip() or "Cell-1"
                    cyc_f, bad_cyc = _parse_float(row.get(cycle_col))
                    dchg, bad_dchg = _parse_float(row.get(dchg_col))
                    cr = (row.get(crate_col) or "").strip()
                    if bad_cyc or bad_dchg:
                        _add_issue(
                            errors,
                            "non_finite_value",
                            f"Non-finite value in rate CSV row {idx}.",
                            row=idx,
                        )
                        continue
                    if cyc_f is None or dchg is None or not cr:
                        continue
                    if dchg < 0:
                        _add_issue(
                            errors,
                            "negative_capacity",
                            f"Negative capacity ({dchg}) in rate CSV row {idx}.",
                            row=idx,
                        )
                    by_sample_rate.setdefault(sample, []).append(
                        {"cycle": int(round(cyc_f)), "c_rate": cr, "discharge": dchg}
                    )

                rate_computed: Dict[str, Any] = {}
                for sample, pts in by_sample_rate.items():
                    pts.sort(key=lambda item: item["cycle"])
                    steps: List[Tuple[str, List[float]]] = []
                    for pt in pts:
                        if not steps or steps[-1][0] != pt["c_rate"]:
                            steps.append((pt["c_rate"], [pt["discharge"]]))
                        else:
                            steps[-1][1].append(pt["discharge"])
                    rec_calc: Optional[float] = None
                    if len(steps) >= 2 and steps[0][0] == steps[-1][0]:
                        m0 = sum(steps[0][1]) / len(steps[0][1])
                        m1 = sum(steps[-1][1]) / len(steps[-1][1])
                        if m0 > 0:
                            rec_calc = (m1 / m0) * 100.0
                    rate_computed[sample] = {
                        "step_count": len(steps),
                        "recovery_pct": round(rec_calc, 4) if rec_calc is not None else None,
                    }
                    rep_rate = (
                        metrics_doc.get("rate", {}).get("samples", {}).get(sample, {})
                        if isinstance(metrics_doc, dict)
                        else {}
                    )
                    if (
                        rep_rate
                        and rep_rate.get("recovery_pct") is not None
                        and rec_calc is not None
                        and abs(float(rep_rate["recovery_pct"]) - rec_calc) > 0.20
                    ):
                        _add_issue(
                            errors,
                            "rate_recovery_drift",
                            f"Reported rate recovery ({rep_rate['recovery_pct']}%) disagrees with recomputed ({rec_calc:.2f}%) for {sample}.",
                            sample=sample,
                            reported_recovery_pct=rep_rate["recovery_pct"],
                            recomputed_recovery_pct=round(rec_calc, 4),
                        )
                computed["rate"] = rate_computed

    # 4. Metadata checks (voltage reference, C-rate, mass loading)
    meta = metrics_doc.get("metadata", {}) if isinstance(metrics_doc, dict) else {}
    v_ref = meta.get("voltage_ref") or spec_doc.get("voltage_ref") or ""
    if (metrics_doc or spec_doc) and not _has_voltage_ref(str(v_ref)):
        _add_issue(
            errors,
            "missing_voltage_reference",
            "Missing explicit voltage reference (e.g., 'V vs. Li/Li+', 'V vs. Na/Na+', or 'Full cell') in metrics/spec.",
            voltage_ref=v_ref,
        )

    c_rates_meta = meta.get("c_rates") or []
    if not has_any_crate and not c_rates_meta:
        _add_issue(
            warnings,
            "missing_c_rate",
            "No C-rate or current density detected in CSV columns or metadata.",
        )

    mass_loading = meta.get("mass_loading") or spec_doc.get("mass_loading")
    if (metrics_doc or spec_doc) and not mass_loading:
        _add_issue(
            warnings,
            "missing_mass_loading",
            "Active mass loading (mg cm^-2) is not disclosed in metadata/spec.",
        )

    return {
        "gate": "verify-data",
        "ok": len(errors) == 0,
        "errors": errors,
        "warnings": warnings,
        "computed": computed,
    }


def _extract_font_size_pt(elem: ET.Element) -> Optional[float]:
    fs = elem.attrib.get("font-size", "")
    style = elem.attrib.get("style", "")
    for candidate in (fs, style):
        if not candidate:
            continue
        m = re.search(r"font-size\s*:\s*([0-9]+(?:\.[0-9]+)?)\s*(pt|px)?", candidate, re.I)
        if m:
            return float(m.group(1))
        m_short = re.search(
            r"font\s*:\s*(?:[a-z]+\s+)*([0-9]+(?:\.[0-9]+)?)\s*(pt|px)",
            candidate,
            re.I,
        )
        if m_short:
            return float(m_short.group(1))
        m_plain = re.match(r"^\s*([0-9]+(?:\.[0-9]+)?)\s*(pt|px)?\s*$", candidate, re.I)
        if m_plain:
            return float(m_plain.group(1))
    return None


def _inspect_png(png_path: Path) -> Dict[str, Any]:
    data = png_path.read_bytes()
    info: Dict[str, Any] = {"bytes": len(data), "valid_png": False}
    if len(data) < 24 or data[:8] != PNG_SIGNATURE:
        return info
    info["valid_png"] = True
    pos = 8
    while pos + 8 <= len(data):
        length, ctype = struct.unpack(">I4s", data[pos : pos + 8])
        chunk_data = data[pos + 8 : pos + 8 + length]
        pos += 12 + length
        if ctype == b"IHDR" and len(chunk_data) >= 8:
            w, h = struct.unpack(">II", chunk_data[:8])
            info["width_px"] = w
            info["height_px"] = h
        elif ctype == b"pHYs" and len(chunk_data) == 9:
            ppu_x, ppu_y, unit = struct.unpack(">IIB", chunk_data)
            if unit == 1:  # meters
                info["dpi_x"] = round(ppu_x / 39.37007874, 2)
                info["dpi_y"] = round(ppu_y / 39.37007874, 2)
        elif ctype == b"IEND":
            break
    return info


def audit_figure(
    svg_path: Optional[Path],
    png_path: Optional[Path],
    spec_path: Optional[Path],
) -> Dict[str, Any]:
    errors: List[Dict[str, Any]] = []
    warnings: List[Dict[str, Any]] = []
    stats: Dict[str, Any] = {}

    spec_doc: Dict[str, Any] = {}
    if spec_path:
        if not spec_path.exists():
            _add_issue(errors, "missing_spec_file", f"Plot spec not found: {spec_path}")
        else:
            spec_doc = json.loads(_read_text_any(spec_path))

    # Inspect SVG
    svg_text_all = ""
    svg_raw = ""
    if svg_path:
        if not svg_path.exists():
            _add_issue(errors, "missing_svg_file", f"SVG file not found: {svg_path}")
        else:
            svg_raw = _read_text_any(svg_path)
            try:
                root = ET.fromstring(svg_raw)
            except ET.ParseError as exc:
                _add_issue(errors, "svg_invalid_xml", f"Invalid SVG XML: {exc}")
                root = None

            if root is not None:
                if not root.tag.lower().endswith("svg"):
                    _add_issue(errors, "svg_invalid_root", f"Unexpected SVG root tag: {root.tag}")
                vb = root.attrib.get("viewBox") or root.attrib.get("viewbox")
                if not vb:
                    _add_issue(errors, "svg_missing_viewbox", "SVG is missing an explicit viewBox attribute.")
                else:
                    parts = re.split(r"[\s,]+", vb.strip())
                    if len(parts) != 4:
                        _add_issue(errors, "svg_invalid_viewbox", f"Malformed viewBox: {vb}")

                text_nodes: List[ET.Element] = []
                geom_count = 0
                font_sizes: List[float] = []
                texts: List[str] = []

                for elem in root.iter():
                    tag = elem.tag.split("}")[-1].lower()
                    if tag == "text":
                        text_nodes.append(elem)
                        txt = "".join(elem.itertext()).strip()
                        if txt:
                            texts.append(txt)
                        fs = _extract_font_size_pt(elem)
                        if fs is not None:
                            font_sizes.append(fs)
                    elif tag in {"path", "polyline", "line", "circle", "rect", "polygon"}:
                        geom_count += 1

                svg_text_all = " ".join(texts)
                stats["svg"] = {
                    "text_node_count": len(text_nodes),
                    "geometry_count": geom_count,
                    "min_font_size": min(font_sizes) if font_sizes else None,
                    "viewBox": vb,
                }

                if len(text_nodes) < 2:
                    _add_issue(
                        errors,
                        "svg_no_editable_text",
                        "SVG contains fewer than 2 editable <text> nodes (text may have been converted to outlines).",
                        text_node_count=len(text_nodes),
                    )
                if geom_count < 2:
                    _add_issue(
                        errors,
                        "svg_empty_geometry",
                        "SVG contains insufficient vector geometry elements.",
                        geometry_count=geom_count,
                    )
                if font_sizes:
                    min_fs = min(font_sizes)
                    if min_fs < 8.0:
                        _add_issue(
                            errors,
                            "svg_font_too_small",
                            f"SVG contains unreadable text smaller than 8 pt ({min_fs} pt).",
                            min_font_size=min_fs,
                        )
                    elif min_fs < 9.5:
                        _add_issue(
                            warnings,
                            "svg_font_below_10pt",
                            f"SVG contains text smaller than 10 pt ({min_fs} pt).",
                            min_font_size=min_fs,
                        )

                if text_nodes and not re.search(r"mAh|mA\s*h|%|Voltage|Cycle", svg_text_all, re.I):
                    _add_issue(
                        warnings,
                        "svg_missing_electrochemistry_units",
                        "SVG text labels do not appear to include standard electrochemistry units (mAh g^-1, V, %, Cycle).",
                    )

    # Check spec-level dual-y and GCD requirements
    if spec_doc:
        v_ref = str(spec_doc.get("voltage_ref") or "")
        if not _has_voltage_ref(v_ref):
            _add_issue(
                errors,
                "missing_voltage_reference",
                "Plot spec is missing an explicit voltage reference (e.g., 'V vs. Li/Li+').",
            )
        for panel in spec_doc.get("panels", []):
            ptype = panel.get("plot_type")
            if ptype == "gcd" and panel.get("branches_separated") is False:
                _add_issue(
                    errors,
                    "unseparated_gcd_branches",
                    f"GCD panel {panel.get('panel_id')} does not separate charge and discharge branches.",
                )
            if ptype == "cycling_dual_y":
                y_l = str(panel.get("y_left_label") or "").strip()
                y_r = str(panel.get("y_right_label") or "").strip()
                if not y_l or not y_r or y_l.lower() == y_r.lower():
                    _add_issue(
                        errors,
                        "unlabeled_dual_y_axis",
                        "Dual-y cycling panel must have distinct non-empty left (capacity) and right (CE%) axis labels.",
                    )
                c_l = str(panel.get("y_left_color") or "").strip().lower()
                c_r = str(panel.get("y_right_color") or "").strip().lower()
                if not c_l or not c_r or c_l == c_r:
                    _add_issue(
                        errors,
                        "mismatched_dual_y_color_encoding",
                        "Dual-y cycling panel must assign distinct color-coded colors to left capacity axis and right CE axis.",
                    )
                elif svg_raw and (c_l not in svg_raw.lower() or c_r not in svg_raw.lower()):
                    _add_issue(
                        errors,
                        "mismatched_dual_y_color_encoding",
                        "Declared dual-y axis colors do not both appear in the rendered SVG.",
                        y_left_color=c_l,
                        y_right_color=c_r,
                    )
                m_cap = str(panel.get("capacity_marker_style") or "").strip().lower()
                m_ce = str(panel.get("ce_marker_style") or "").strip().lower()
                if not m_cap or not m_ce or m_cap == m_ce:
                    _add_issue(
                        errors,
                        "missing_filled_hollow_marker_distinction",
                        "Dual-y cycling panel must distinguish capacity vs CE markers (e.g., filled vs hollow).",
                    )
                y_r_lim = panel.get("y_right_limits")
                if isinstance(y_r_lim, list) and len(y_r_lim) == 2:
                    if float(y_r_lim[0]) >= float(y_r_lim[1]) or float(y_r_lim[1]) < 100.0:
                        _add_issue(
                            errors,
                            "invalid_ce_axis_limits",
                            f"Right CE y-axis limits {y_r_lim} are invalid or clip below 100%.",
                        )

    # Inspect PNG
    if png_path:
        if not png_path.exists():
            _add_issue(errors, "missing_png_file", f"PNG file not found: {png_path}")
        else:
            pinfo = _inspect_png(png_path)
            stats["png"] = pinfo
            if not pinfo.get("valid_png"):
                _add_issue(errors, "invalid_png", f"File is not a valid PNG: {png_path}")
            else:
                if pinfo.get("bytes", 0) < 2048:
                    _add_issue(
                        errors,
                        "png_suspiciously_small",
                        f"PNG file is suspiciously small ({pinfo.get('bytes')} bytes; may be blank).",
                    )
                w = pinfo.get("width_px", 0)
                h = pinfo.get("height_px", 0)
                if w < 300 or h < 200:
                    _add_issue(
                        errors,
                        "png_too_small",
                        f"PNG dimensions {w}x{h} px are too small for publication.",
                    )
                dpi_x = pinfo.get("dpi_x")
                dpi_y = pinfo.get("dpi_y")
                if dpi_x is None or dpi_y is None:
                    _add_issue(
                        errors,
                        "png_missing_dpi_metadata",
                        "PNG is missing pHYs DPI metadata (cannot verify >= 300 DPI).",
                    )
                elif min(dpi_x, dpi_y) < 299.0:
                    _add_issue(
                        errors,
                        "png_below_300_dpi",
                        f"PNG resolution ({dpi_x}x{dpi_y} DPI) is below required 300 DPI.",
                        dpi_x=dpi_x,
                        dpi_y=dpi_y,
                    )

    return {
        "gate": "verify-figure",
        "ok": len(errors) == 0,
        "errors": errors,
        "warnings": warnings,
        "stats": stats,
    }


def _sha256_file(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as fh:
        for chunk in iter(lambda: fh.read(65536), b""):
            h.update(chunk)
    return h.hexdigest()


def _resolve_path(raw: str, base_dir: Optional[Path]) -> Optional[Path]:
    p = Path(raw)
    if p.exists():
        return p
    if base_dir is not None:
        if not p.is_absolute():
            cand = base_dir / p
            if cand.exists():
                return cand
        else:
            # Handle /app/output/<file> or /app/work/<file> mapped into local base_dir
            parts = p.parts
            if len(parts) >= 3 and parts[1] in {"app", "input"}:
                cand = base_dir / p.name
                if cand.exists():
                    return cand
    return None


def _extract_declared_outputs(result_doc: Dict[str, Any]) -> List[str]:
    paths: List[str] = []
    for key in ("outputs", "artifacts", "files", "figures", "deliverables"):
        val = result_doc.get(key)
        if isinstance(val, list):
            for item in val:
                if isinstance(item, str) and item.strip():
                    paths.append(item.strip())
                elif isinstance(item, dict):
                    p = item.get("path") or item.get("file") or item.get("uri")
                    if isinstance(p, str) and p.strip():
                        paths.append(p.strip())
        elif isinstance(val, dict):
            for v in val.values():
                if isinstance(v, str) and v.strip():
                    paths.append(v.strip())
    for key in ("svg_path", "png_path", "figure_svg", "figure_png", "output_svg", "output_png"):
        v = result_doc.get(key)
        if isinstance(v, str) and v.strip():
            paths.append(v.strip())
    return paths


def audit_result(
    result_path: Path,
    base_dir: Optional[Path],
    contract_path: Optional[Path],
) -> Dict[str, Any]:
    errors: List[Dict[str, Any]] = []
    warnings: List[Dict[str, Any]] = []
    checked_hashes: List[str] = []

    if not result_path.exists():
        _add_issue(errors, "missing_result_file", f"Result JSON not found: {result_path}")
        return {"gate": "verify-result", "ok": False, "errors": errors, "warnings": warnings}

    try:
        doc = json.loads(_read_text_any(result_path))
    except json.JSONDecodeError as exc:
        _add_issue(errors, "invalid_result_json", f"Invalid JSON in {result_path}: {exc}")
        return {"gate": "verify-result", "ok": False, "errors": errors, "warnings": warnings}

    if not isinstance(doc, dict):
        _add_issue(errors, "invalid_result_root", "result.json root must be a JSON object.")
        return {"gate": "verify-result", "ok": False, "errors": errors, "warnings": warnings}

    effective_base = base_dir or result_path.parent

    # Native output_contract check (verbatim)
    if contract_path:
        if not contract_path.exists():
            _add_issue(errors, "missing_contract_file", f"Contract file not found: {contract_path}")
        else:
            c_doc = json.loads(_read_text_any(contract_path))
            contract = c_doc.get("output_contract", c_doc) if isinstance(c_doc, dict) else {}
            req_fields = contract.get("required_fields") or contract.get("required") or []
            if isinstance(req_fields, list):
                for field in req_fields:
                    if field not in doc or doc[field] is None or doc[field] == "":
                        _add_issue(
                            errors,
                            "missing_contract_field",
                            f"Missing required native output_contract field: {field}",
                            field=field,
                        )
    else:
        if not doc.get("case_id"):
            _add_issue(warnings, "missing_case_id", "result.json does not include case_id.")

    # Validate sources (plain-string OR structured object; optional sha256)
    sources = doc.get("sources")
    if sources is not None:
        if not isinstance(sources, list):
            _add_issue(errors, "invalid_sources_type", "sources must be a list of strings or objects.")
        else:
            for idx, src in enumerate(sources):
                if isinstance(src, str):
                    if not src.strip():
                        _add_issue(errors, "empty_source_entry", f"Empty source string at index {idx}.")
                elif isinstance(src, dict):
                    raw_path = src.get("path") or src.get("uri") or src.get("file") or src.get("id") or src.get("source_id")
                    if not raw_path:
                        _add_issue(warnings, "source_missing_identifier", f"Source object at index {idx} has no path/id.")
                    decl_sha = src.get("sha256")
                    if isinstance(decl_sha, str) and decl_sha.strip() and isinstance(raw_path, str):
                        resolved = _resolve_path(raw_path, effective_base)
                        if resolved is not None:
                            actual = _sha256_file(resolved)
                            checked_hashes.append(raw_path)
                            if actual.lower() != decl_sha.strip().lower():
                                _add_issue(
                                    errors,
                                    "sha256_mismatch",
                                    f"SHA-256 mismatch for source {raw_path}.",
                                    expected=decl_sha.strip(),
                                    actual=actual,
                                )
                        else:
                            _add_issue(
                                warnings,
                                "unverified_source_sha256",
                                f"Could not locally locate source {raw_path} to verify declared sha256.",
                            )
                else:
                    _add_issue(errors, "invalid_source_entry", f"Source at index {idx} must be string or object.")

    # Validate uncertainties (plain-string OR structured object)
    uncertainties = doc.get("uncertainties")
    if uncertainties is not None:
        if not isinstance(uncertainties, list):
            _add_issue(errors, "invalid_uncertainties_type", "uncertainties must be a list of strings or objects.")
        else:
            for idx, item in enumerate(uncertainties):
                if isinstance(item, str):
                    if not item.strip():
                        _add_issue(warnings, "empty_uncertainty_entry", f"Empty uncertainty string at index {idx}.")
                elif not isinstance(item, dict):
                    _add_issue(
                        errors,
                        "invalid_uncertainty_entry",
                        f"Uncertainty at index {idx} must be string or object.",
                    )

    # Validate declared output artifacts + optional sha256
    declared_outputs = _extract_declared_outputs(doc)
    missing_outputs: List[str] = []
    for raw_out in declared_outputs:
        resolved = _resolve_path(raw_out, effective_base)
        if resolved is None:
            missing_outputs.append(raw_out)
            _add_issue(
                errors,
                "missing_output_artifact",
                f"Declared output artifact does not exist: {raw_out}",
                path=raw_out,
            )

    # Check optional sha256 on artifact objects
    for key in ("outputs", "artifacts", "files", "deliverables"):
        val = doc.get(key)
        if isinstance(val, list):
            for item in val:
                if isinstance(item, dict) and isinstance(item.get("sha256"), str) and item["sha256"].strip():
                    raw_p = item.get("path") or item.get("file")
                    if isinstance(raw_p, str):
                        resolved = _resolve_path(raw_p, effective_base)
                        if resolved is not None:
                            actual = _sha256_file(resolved)
                            checked_hashes.append(raw_p)
                            if actual.lower() != item["sha256"].strip().lower():
                                _add_issue(
                                    errors,
                                    "sha256_mismatch",
                                    f"SHA-256 mismatch for output artifact {raw_p}.",
                                    expected=item["sha256"].strip(),
                                    actual=actual,
                                )

    # Honesty gate
    status = str(doc.get("status") or "").strip().lower()
    blocking = doc.get("blocking_errors") or doc.get("unresolved_errors") or []
    if status == "completed" and (missing_outputs or (isinstance(blocking, list) and len(blocking) > 0)):
        _add_issue(
            errors,
            "honesty_gate_violation",
            "status is 'completed' despite missing output artifacts or unresolved blocking errors.",
        )

    return {
        "gate": "verify-result",
        "ok": len(errors) == 0,
        "errors": errors,
        "warnings": warnings,
        "checked_sha256_count": len(checked_hashes),
        "declared_output_count": len(declared_outputs),
    }


def _emit(report: Dict[str, Any], out_path: Optional[Path], strict: bool) -> int:
    payload = json.dumps(report, indent=2, ensure_ascii=False)
    if out_path is not None:
        out_path.parent.mkdir(parents=True, exist_ok=True)
        out_path.write_text(payload + "\n", encoding="utf-8")
    print(payload)
    if strict and not report.get("ok", False):
        return 1
    return 0


def main(argv: Optional[Sequence[str]] = None) -> int:
    parser = argparse.ArgumentParser(
        description="Pure-stdlib deterministic Battery Electrochemistry Plot Audit CLI."
    )
    sub = parser.add_subparsers(dest="command", required=True)

    p_data = sub.add_parser("verify-data", help="Audit raw battery CSVs and metrics.")
    p_data.add_argument("--gcd", type=Path, default=None)
    p_data.add_argument("--cycling", type=Path, default=None)
    p_data.add_argument("--rate", type=Path, default=None)
    p_data.add_argument("--metrics", type=Path, default=None)
    p_data.add_argument("--spec", type=Path, default=None)
    p_data.add_argument("-o", "--output", type=Path, default=None)
    p_data.add_argument("--strict", action="store_true", help="Exit 1 if any error is detected.")

    p_fig = sub.add_parser("verify-figure", help="Audit editable SVG and >=300 DPI PNG.")
    p_fig.add_argument("--svg", type=Path, default=None)
    p_fig.add_argument("--png", type=Path, default=None)
    p_fig.add_argument("--spec", type=Path, default=None)
    p_fig.add_argument("-o", "--output", type=Path, default=None)
    p_fig.add_argument("--strict", action="store_true", help="Exit 1 if any error is detected.")

    p_res = sub.add_parser("verify-result", help="Audit result.json contract and provenance.")
    p_res.add_argument("--result", type=Path, required=True)
    p_res.add_argument("--base-dir", type=Path, default=None)
    p_res.add_argument("--contract", type=Path, default=None)
    p_res.add_argument("-o", "--output", type=Path, default=None)
    p_res.add_argument("--strict", action="store_true", help="Exit 1 if any error is detected.")

    args = parser.parse_args(argv)

    if args.command == "verify-data":
        report = audit_data(
            gcd_path=args.gcd,
            cycling_path=args.cycling,
            rate_path=args.rate,
            metrics_path=args.metrics,
            spec_path=args.spec,
        )
    elif args.command == "verify-figure":
        report = audit_figure(
            svg_path=args.svg,
            png_path=args.png,
            spec_path=args.spec,
        )
    else:
        report = audit_result(
            result_path=args.result,
            base_dir=args.base_dir,
            contract_path=args.contract,
        )

    return _emit(report, args.output, args.strict)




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
    sys.exit(main())
