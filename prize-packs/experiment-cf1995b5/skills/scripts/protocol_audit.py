#!/usr/bin/env python3
"""Deterministic audit & quantitative verification CLI for Experimental Protocol Generation & Optimization.

Pure Python 3.9+ stdlib.
Meta-RSI v2 compliant:
- Non-blocking by default (exit 0 with structured JSON errors/warnings; --strict exits 1 on hard errors).
- Accepts /input/..., /app/..., and relative POSIX paths.
- Accepts plain-string or structured-object entries in sources[] and uncertainties[].
- Honors native output_contract fields verbatim; sha256 is verified only when declared.
"""

from __future__ import annotations

import argparse
import csv
import hashlib
import json
import math
import os
import re
import sys
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple


# --- Unit conversion tables ---
CONC_MOLAR = {
    "m": 1.0,
    "mol/l": 1.0,
    "mm": 1e-3,
    "mmol/l": 1e-3,
    "um": 1e-6,
    "µm": 1e-6,
    "μm": 1e-6,
    "umol/l": 1e-6,
    "nm": 1e-9,
    "nmol/l": 1e-9,
    "pm": 1e-12,
    "fm": 1e-15,
}

CONC_MASS_VOL = {
    "g/l": 1.0,
    "mg/ml": 1.0,
    "ug/ul": 1.0,
    "µg/µl": 1.0,
    "μg/μl": 1.0,
    "mg/l": 1e-3,
    "ug/ml": 1e-3,
    "µg/ml": 1e-3,
    "μg/ml": 1e-3,
    "ng/ul": 1e-3,
    "ng/µl": 1e-3,
    "ng/μl": 1e-3,
    "ug/l": 1e-6,
    "µg/l": 1e-6,
    "ng/ml": 1e-6,
    "pg/ml": 1e-9,
}

CONC_PCT = {"%": 1e-2, "%w/v": 1e-2, "%v/v": 1e-2, "%w/w": 1e-2}
CONC_FOLD = {"x": 1.0}

VOL_UNITS = {
    "l": 1.0,
    "ml": 1e-3,
    "ul": 1e-6,
    "µl": 1e-6,
    "μl": 1e-6,
    "nl": 1e-9,
}

MASS_UNITS = {
    "kg": 1e3,
    "g": 1.0,
    "mg": 1e-3,
    "ug": 1e-6,
    "µg": 1e-6,
    "μg": 1e-6,
    "ng": 1e-9,
}

VAGUE_PHRASES = [
    r"\bincubate\s+briefly\b",
    r"\badd\s+(?:an?\s+)?appropriate\s+amount\b",
    r"\badequate\s+(?:amount|volume)\b",
    r"\bfor\s+a\s+while\b",
    r"\bproper\s+(?:amount|volume|time|temperature)\b",
    r"\bsuitable\s+(?:amount|volume|time|temperature)\b",
    r"\buntil\s+ready\b",
    r"适量",
    r"适当时间",
    r"短暂孵育",
    r"若干分钟",
    r"合适温度",
]

NUMERIC_UNIT_RE = re.compile(
    r"\b\d+(?:\.\d+)?\s*(?:°?c|k|min|mins|minute|minutes|h|hr|hrs|hour|hours|s|sec|secs|seconds|"
    r"ml|ul|µl|μl|nl|l|mg|ug|µg|μg|ng|g|kg|mm|um|µm|μm|nm|m|x|%|g\b|×\s*g|x\s*g|rcf|rpm|ph|v|mv|ma|w|hz|khz|bar|kpa|mpa|psi)\b",
    re.IGNORECASE,
)

RPM_RE = re.compile(r"\b(\d+(?:,\d{3})*(?:\.\d+)?)\s*rpm\b", re.IGNORECASE)
RCF_RE = re.compile(r"\b(\d+(?:,\d{3})*(?:\.\d+)?)\s*(?:×\s*g|x\s*g|rcf)\b", re.IGNORECASE)
RADIUS_RE = re.compile(r"(?:rotor\s*radius|radius|r\s*=)\s*[:=]?\s*(\d+(?:\.\d+)?)\s*(cm|mm)\b", re.IGNORECASE)

HIGH_HAZARD_PATTERNS = [
    # Standard laboratory EHS hazard categories
    (r"(?i)\bcorrosive\s+(?:acid|base|reagent|chemical|material)s?\b|强腐蚀性?(?:酸|碱|试剂)", "corrosive acid/base"),
    (r"(?i)\bacute(?:ly)?[- ]?toxic(?:ity)?\b|\bhighly\s+toxic\b|剧毒|急性毒性", "acute-toxicity reagent"),
    (r"(?i)\bair[-/\s]?(?:and[-/\s]?)?moisture[- ]?sensitive\b|\bwater[- ]?reactive\b|空气敏感|水敏|遇水剧烈反应", "air/moisture-sensitive material"),
    (r"(?i)\bstrong\s+oxidizer(?:s)?\b|\borganic\s+peroxide(?:s)?\b|强氧化剂|有机过氧化物", "strong oxidizer"),
    (r"(?i)\bmutagen(?:ic|s)?\b|\bcarcinogen(?:ic|s)?\b|致突变|致癌", "mutagen/carcinogen"),
    (r"(?i)\bradiological\b|\bradioisotope(?:s)?\b|放射源|放射性同位素", "radiological material"),
    (r"(?i)\belevated\s+biosafety\b|\bbiosafety\s+level\s*[234]\b|\bBSL-?[23]\b|生物安全[二三23]级", "elevated biosafety-level material"),
    (r"\bHF\b|\bhydrofluoric\s+acid\b|氢氟酸", "corrosive fluoride reagent"),
    (r"\bsodium\s+azide\b|\bNaN3\b|叠氮化钠", "preservative azide reagent"),
    (r"\bpyrophoric\b|自燃试剂", "air-sensitive pyrophoric reagent"),
    (r"\bperchloric\s+acid\b|\bpiranha\s+solution\b|高氯酸|食人鱼溶液", "strong oxidizer/corrosive"),
    (r"\bethidium\s+bromide\b|\bEtBr\b|溴化乙锭", "nucleic-acid intercalator"),
]

PPE_RE = re.compile(
    r"\b(?:ppe|gloves?|nitrile|neoprene|butyl|goggles?|face\s*shield|lab\s*coat|apron|respirator|calcium\s+gluconate)\b|"
    r"防护|手套|护目镜|面屏|实验服|葡萄糖酸钙",
    re.IGNORECASE,
)
ENGINEERING_CTRL_RE = re.compile(
    r"\b(?:fume\s*hood|chemical\s+hood|biosafety\s+cabinet|bsc|glove\s*box|schlenk|inert\s+atmosphere|negative\s+pressure|shielding|containment)\b|"
    r"通风橱|生物安全柜|手套箱|惰性气体|负压|屏蔽|隔离",
    re.IGNORECASE,
)
WASTE_RE = re.compile(
    r"\b(?:waste|dispos(?:al|e)|neutraliz(?:e|ation)|quench|autoclave|bleach|decontaminat(?:e|ion)|incompatib(?:le|ility)|segregat(?:e|ion)|sharps)\b|"
    r"废液|危废|处置|中和|淬灭|灭菌|消毒|不相容|分类收集",
    re.IGNORECASE,
)

SHA256_RE = re.compile(r"^[0-9a-fA-F]{64}$")


def _sha256_file(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as f:
        for chunk in iter(lambda: f.read(65536), b""):
            h.update(chunk)
    return h.hexdigest()


def _parse_conc(val: Any, unit: Optional[str] = None) -> Tuple[Optional[str], Optional[float]]:
    """Return (family, normalized_value) or (None, None)."""
    num: Optional[float] = None
    u: str = ""
    if isinstance(val, (int, float)) and not isinstance(val, bool):
        num = float(val)
        u = (unit or "").strip()
    elif isinstance(val, str):
        m = re.match(r"^\s*([+-]?\d+(?:\.\d+)?(?:[eE][+-]?\d+)?)\s*([^\s].*)?$", val)
        if not m:
            return None, None
        num = float(m.group(1))
        u = (m.group(2) or unit or "").strip()
    else:
        return None, None

    if num is None or not u:
        return None, None
    ul = u.lower().replace(" ", "")
    if ul in CONC_MOLAR:
        return "molar", num * CONC_MOLAR[ul]
    if ul in CONC_MASS_VOL:
        return "mass_vol", num * CONC_MASS_VOL[ul]
    if ul in CONC_PCT:
        return "pct", num * CONC_PCT[ul]
    if ul in CONC_FOLD:
        return "fold", num * CONC_FOLD[ul]
    return None, None


def _parse_vol_liters(val: Any, unit: Optional[str] = None) -> Optional[float]:
    num: Optional[float] = None
    u: str = ""
    if isinstance(val, (int, float)) and not isinstance(val, bool):
        num = float(val)
        u = (unit or "").strip()
    elif isinstance(val, str):
        m = re.match(r"^\s*([+-]?\d+(?:\.\d+)?(?:[eE][+-]?\d+)?)\s*([a-zA-Zµμ]+)?\s*$", val)
        if not m:
            return None
        num = float(m.group(1))
        u = (m.group(2) or unit or "").strip()
    if num is None:
        return None
    ul = u.lower()
    if ul in VOL_UNITS:
        return num * VOL_UNITS[ul]
    return None


def _parse_mass_grams(val: Any, unit: Optional[str] = None) -> Optional[float]:
    num: Optional[float] = None
    u: str = ""
    if isinstance(val, (int, float)) and not isinstance(val, bool):
        num = float(val)
        u = (unit or "").strip()
    elif isinstance(val, str):
        m = re.match(r"^\s*([+-]?\d+(?:\.\d+)?(?:[eE][+-]?\d+)?)\s*([a-zA-Zµμ]+)?\s*$", val)
        if not m:
            return None
        num = float(m.group(1))
        u = (m.group(2) or unit or "").strip()
    if num is None:
        return None
    ul = u.lower()
    if ul in MASS_UNITS:
        return num * MASS_UNITS[ul]
    return None


def _rel_close(a: float, b: float, rel_tol: float = 0.02, abs_tol: float = 1e-9) -> bool:
    return abs(a - b) <= max(rel_tol * max(abs(a), abs(b)), abs_tol)


def _add_issue(bucket: List[Dict[str, Any]], code: str, message: str, location: str = "") -> None:
    item: Dict[str, Any] = {"code": code, "message": message}
    if location:
        item["location"] = location
    bucket.append(item)


# --- Subcommand: inventory ---
def cmd_inventory(input_dir: Path, out_path: Optional[Path]) -> Dict[str, Any]:
    files_info: List[Dict[str, Any]] = []
    warnings: List[Dict[str, Any]] = []
    if not input_dir.exists():
        _add_issue(warnings, "missing_input_dir", f"Input directory does not exist: {input_dir}")
        payload = {"ok": False, "input_dir": str(input_dir), "file_count": 0, "files": [], "warnings": warnings}
    else:
        for root, _, filenames in os.walk(input_dir):
            for fn in sorted(filenames):
                p = Path(root) / fn
                if p.is_symlink():
                    continue
                rel = p.relative_to(input_dir).as_posix()
                entry: Dict[str, Any] = {
                    "path": str(p),
                    "relative_path": f"inputs/{rel}",
                    "size_bytes": p.stat().st_size,
                    "ext": p.suffix.lower(),
                }
                try:
                    entry["sha256"] = _sha256_file(p)
                except OSError as exc:
                    _add_issue(warnings, "unreadable_file", f"Could not hash {p}: {exc}")
                if entry["ext"] == ".json":
                    try:
                        obj = json.loads(_read_text_any(p))
                        if isinstance(obj, dict):
                            entry["top_level_keys"] = sorted(obj.keys())
                        elif isinstance(obj, list):
                            entry["item_count"] = len(obj)
                    except Exception as exc:
                        _add_issue(warnings, "invalid_json_input", f"{p}: {exc}")
                elif entry["ext"] in {".csv", ".tsv"}:
                    try:
                        delim = "\t" if entry["ext"] == ".tsv" else ","
                        with p.open("r", encoding="utf-8", errors="replace", newline="") as f:
                            rows = list(csv.reader(f, delimiter=delim))
                        if rows:
                            entry["columns"] = rows[0]
                            entry["data_rows"] = max(0, len(rows) - 1)
                            blank_cells = sum(1 for r in rows[1:] for c in r if c.strip() == "")
                            entry["blank_cells"] = blank_cells
                    except Exception as exc:
                        _add_issue(warnings, "csv_parse_warning", f"{p}: {exc}")
                files_info.append(entry)
        payload = {
            "ok": True,
            "input_dir": str(input_dir),
            "file_count": len(files_info),
            "files": files_info,
            "warnings": warnings,
        }

    if out_path:
        out_path.parent.mkdir(parents=True, exist_ok=True)
        out_path.write_text(json.dumps(payload, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    return payload


# --- Core quantitative & domain checks ---
_COUNT_KEYS = ("wells", "count", "n_wells", "well_count")


def _num(x: Any) -> Optional[float]:
    if isinstance(x, bool):
        return None
    if isinstance(x, (int, float)):
        return float(x)
    if isinstance(x, str):
        m = re.match(r"^\s*(-?\d+(?:\.\d+)?)", x)
        if m:
            return float(m.group(1))
    return None


def _check_plate_layouts(data: Any, errors: List[Dict[str, Any]], warnings: List[Dict[str, Any]], loc: str = "", depth: int = 0) -> int:
    """Recursively reconcile plate/rack well maps: itemized counts must sum to the declared total and fit capacity."""
    checked = 0
    if depth > 8:
        return 0
    if isinstance(data, dict):
        total = None
        for k in ("wells_total", "total_wells", "wells_used", "declared_wells"):
            if k in data:
                total = _num(data.get(k))
                break
        if total is None and any(k in data for k in ("allocations", "layout_items", "well_allocation")):
            total = _num(data.get("wells"))
        items = None
        for k in ("allocations", "layout_items", "well_allocation", "layout"):
            if isinstance(data.get(k), list):
                items = data.get(k)
                break
        if total is not None and items:
            counts = []
            for it in items:
                if isinstance(it, dict):
                    for ck in _COUNT_KEYS:
                        if ck in it and _num(it.get(ck)) is not None:
                            counts.append(_num(it.get(ck)))
                            break
            if counts and len(counts) == len([i for i in items if isinstance(i, dict)]):
                checked += 1
                if abs(sum(counts) - total) > 1e-9:
                    _add_issue(errors, "plate_well_count_mismatch",
                               f"Itemized well allocations sum to {sum(counts):g} but declared total is {total:g}.", loc or "$")
            elif not counts:
                _add_issue(warnings, "plate_well_map_unitemized",
                           "Plate declares a well total but allocations carry no numeric counts; itemize every block.", loc or "$")
        cap = None
        for k in ("capacity", "plate_capacity", "max_wells"):
            if k in data:
                cap = _num(data.get(k))
                break
        if cap is not None and total is not None:
            checked += 1
            if total > cap:
                _add_issue(errors, "plate_capacity_exceeded", f"Declared wells {total:g} exceed capacity {cap:g}.", loc or "$")
        # Cross-plate batch layout requires explicit inter-plate drift-bridge justification
        spans_plates = bool(data.get("batches_span_plates") or data.get("cross_plate_batch"))
        ppb = _num(data.get("plates_per_batch"))
        if spans_plates or (ppb is not None and ppb > 1.0 + 1e-9):
            checked += 1
            bridge = (
                data.get("drift_bridge_justification")
                or data.get("inter_plate_drift_bridge")
                or data.get("drift_bridge")
                or data.get("bridge_controls")
                or data.get("inter_plate_bridge")
            )
            if not bridge or (isinstance(bridge, str) and not bridge.strip()):
                _add_issue(
                    errors,
                    "missing_drift_bridge_justification",
                    "Batch spans multiple plates without an explicit inter-plate drift-bridge justification or bridge controls; prefer 1-batch-per-plate symmetric layouts when feasible.",
                    loc or "$",
                )
        # mass = C x V unit sanity (mass_ug vs concentration_ug_per_ml x volume_ml/ul)
        mass = _num(data.get("mass_ug"))
        conc = _num(data.get("concentration_ug_per_ml"))
        vol_ml = _num(data.get("volume_ml"))
        vol_ul = _num(data.get("volume_ul"))
        if mass is not None and conc is not None and (vol_ml is not None or vol_ul is not None):
            v = vol_ml if vol_ml is not None else vol_ul / 1000.0
            checked += 1
            if not _rel_close(mass, conc * v, rel_tol=0.02):
                _add_issue(errors, "mass_unit_conversion_error",
                           f"mass_ug {mass:g} != concentration_ug_per_ml x volume_mL = {conc * v:g} (check uL->mL factor).", loc or "$")
        for k, v in data.items():
            checked += _check_plate_layouts(v, errors, warnings, f"{loc}.{k}" if loc else k, depth + 1)
    elif isinstance(data, list):
        for i, v in enumerate(data):
            checked += _check_plate_layouts(v, errors, warnings, f"{loc}[{i}]", depth + 1)
    return checked


def _check_dilutions(data: Dict[str, Any], errors: List[Dict[str, Any]], warnings: List[Dict[str, Any]], prefix: str = "") -> int:
    checked = 0
    dilutions = data.get("dilutions") or data.get("reagent_preparations") or data.get("solutions") or []
    if not isinstance(dilutions, list):
        return 0
    for idx, d in enumerate(dilutions):
        if not isinstance(d, dict):
            continue
        loc = f"{prefix}dilutions[{idx}]"
        c1_raw = d.get("c1", d.get("stock_concentration"))
        c2_raw = d.get("c2", d.get("final_concentration", d.get("target_concentration")))
        v1_raw = d.get("v1", d.get("stock_volume"))
        v2_raw = d.get("v2", d.get("final_volume", d.get("total_volume")))
        c1_u = d.get("c1_unit", d.get("conc_unit"))
        c2_u = d.get("c2_unit", d.get("conc_unit"))
        v1_u = d.get("v1_unit", d.get("volume_unit"))
        v2_u = d.get("v2_unit", d.get("volume_unit"))

        if all(x is not None for x in (c1_raw, c2_raw, v1_raw, v2_raw)):
            f1, c1 = _parse_conc(c1_raw, c1_u)
            f2, c2 = _parse_conc(c2_raw, c2_u)
            v1 = _parse_vol_liters(v1_raw, v1_u)
            v2 = _parse_vol_liters(v2_raw, v2_u)
            mw = d.get("mw_g_per_mol")
            if f1 and f2 and f1 != f2 and isinstance(mw, (int, float)) and mw > 0:
                if f1 == "molar" and f2 == "mass_vol":
                    c1 = c1 * float(mw)
                    f1 = "mass_vol"
                elif f1 == "mass_vol" and f2 == "molar":
                    c2 = c2 * float(mw)
                    f2 = "molar"
            if f1 and f2 and f1 == f2 and c1 is not None and c2 is not None and v1 is not None and v2 is not None:
                checked += 1
                lhs = c1 * v1
                rhs = c2 * v2
                if not _rel_close(lhs, rhs, rel_tol=0.02):
                    _add_issue(
                        errors,
                        "dilution_math_mismatch",
                        f"C1*V1 ({lhs:.6g}) != C2*V2 ({rhs:.6g}); check stock/final concentrations and volumes.",
                        loc,
                    )
                if v1 > v2 * 1.0001:
                    _add_issue(
                        errors,
                        "volume_conservation_error",
                        f"Stock volume V1 ({v1:.6g} L) exceeds final volume V2 ({v2:.6g} L).",
                        loc,
                    )
            elif f1 and f2 and f1 != f2:
                _add_issue(
                    warnings,
                    "dilution_unit_family_mismatch",
                    f"Cannot verify C1*V1=C2*V2 across unit families '{f1}' vs '{f2}' without mw_g_per_mol.",
                    loc,
                )

        # Check solvent + stock == total volume if solvent_volume declared
        solv_raw = d.get("solvent_volume", d.get("diluent_volume"))
        if solv_raw is not None and v1_raw is not None and v2_raw is not None:
            v_solv = _parse_vol_liters(solv_raw, d.get("solvent_unit", v2_u))
            v1 = _parse_vol_liters(v1_raw, v1_u)
            v2 = _parse_vol_liters(v2_raw, v2_u)
            if v_solv is not None and v1 is not None and v2 is not None:
                checked += 1
                if not _rel_close(v1 + v_solv, v2, rel_tol=0.02):
                    _add_issue(
                        errors,
                        "volume_conservation_error",
                        f"Stock volume + diluent volume ({v1 + v_solv:.6g} L) != final volume ({v2:.6g} L).",
                        loc,
                    )

        # Check component volume sum if components[] provided
        comps = d.get("components")
        if isinstance(comps, list) and v2_raw is not None:
            v2 = _parse_vol_liters(v2_raw, v2_u)
            comp_vols = []
            for c in comps:
                if isinstance(c, dict) and c.get("volume") is not None:
                    cv = _parse_vol_liters(c.get("volume"), c.get("unit", v2_u))
                    if cv is not None:
                        comp_vols.append(cv)
            if v2 is not None and comp_vols and len(comp_vols) == len(comps):
                checked += 1
                total_comp = sum(comp_vols)
                if not _rel_close(total_comp, v2, rel_tol=0.02):
                    _add_issue(
                        errors,
                        "volume_conservation_error",
                        f"Sum of component volumes ({total_comp:.6g} L) != declared total volume ({v2:.6g} L).",
                        loc,
                    )
    return checked


def _vol_ul_from_entry(d: Dict[str, Any], key_specs: List[Tuple[str, str]]) -> Optional[float]:
    for key, default_unit in key_specs:
        if key in d and d[key] is not None:
            val = d[key]
            if isinstance(val, (int, float)) and not isinstance(val, bool):
                return float(val) * (1000.0 if default_unit == "mL" else 1.0)
            if isinstance(val, str):
                liters = _parse_vol_liters(val, default_unit)
                if liters is not None:
                    return liters * 1e6
    return None


def _check_stock_volume_sufficiency(
    data: Dict[str, Any],
    errors: List[Dict[str, Any]],
    warnings: List[Dict[str, Any]],
    prefix: str = "",
) -> int:
    """Verify every prepared stock/working solution covers total downstream multi-plate demand with >=10% overage,
    or explicitly specifies fresh_per_plate with exact per-batch mass/volume."""
    checked = 0
    # Aggregate cross-plan demands when auditing root
    cross_plan_demands: Dict[str, float] = {}
    if prefix == "":
        plans = data.get("plans") or data.get("candidate_plans") or []
        if isinstance(plans, list):
            for plan in plans:
                if not isinstance(plan, dict):
                    continue
                for dkey in ("stock_demands_uL", "stock_demands_ul", "stock_demands", "reagent_demands_uL", "reagent_demands"):
                    dm = plan.get(dkey)
                    if isinstance(dm, dict):
                        for sname, sval in dm.items():
                            nv = _num(sval)
                            if nv is not None:
                                cross_plan_demands[str(sname)] = cross_plan_demands.get(str(sname), 0.0) + nv
                    elif isinstance(dm, list):
                        for item in dm:
                            if isinstance(item, dict) and item.get("name"):
                                nv = _vol_ul_from_entry(
                                    item,
                                    [
                                        ("demand_uL", "uL"),
                                        ("demand_ul", "uL"),
                                        ("volume_uL", "uL"),
                                        ("volume_ul", "uL"),
                                        ("demand_mL", "mL"),
                                        ("demand", "uL"),
                                    ],
                                )
                                if nv is not None:
                                    sname = str(item["name"])
                                    cross_plan_demands[sname] = cross_plan_demands.get(sname, 0.0) + nv

    list_keys = (
        "dilutions",
        "reagent_preparations",
        "solutions",
        "stocks",
        "stock_solutions",
        "working_solutions",
        "stock_ledgers",
        "shared_reagents",
    )
    avail_specs = [
        ("available_volume_uL", "uL"),
        ("available_volume_ul", "uL"),
        ("retained_volume_uL", "uL"),
        ("retained_volume_ul", "uL"),
        ("available_volume_mL", "mL"),
        ("available_volume_ml", "mL"),
        ("retained_volume_mL", "mL"),
        ("retained_volume_ml", "mL"),
        ("available_volume", "uL"),
        ("retained_volume", "uL"),
    ]
    demand_specs = [
        ("downstream_demand_uL", "uL"),
        ("downstream_demand_ul", "uL"),
        ("total_demand_uL", "uL"),
        ("total_demand_ul", "uL"),
        ("required_volume_uL", "uL"),
        ("required_volume_ul", "uL"),
        ("downstream_demand_mL", "mL"),
        ("downstream_demand_ml", "mL"),
        ("total_demand_mL", "mL"),
        ("downstream_demand", "uL"),
        ("total_demand", "uL"),
        ("required_volume", "uL"),
    ]
    batch_vol_specs = [
        ("volume_per_batch_uL", "uL"),
        ("volume_per_batch_ul", "uL"),
        ("batch_volume_uL", "uL"),
        ("batch_volume_ul", "uL"),
        ("volume_per_batch_mL", "mL"),
        ("volume_per_batch_ml", "mL"),
        ("volume_per_batch", "uL"),
        ("batch_volume", "uL"),
    ]
    batch_mass_keys = (
        "mass_per_batch_mg",
        "mass_per_batch_g",
        "mass_per_batch_ug",
        "batch_mass_mg",
        "batch_mass_g",
        "batch_mass_ug",
        "mass_per_batch",
        "batch_mass",
    )

    for lkey in list_keys:
        entries = data.get(lkey)
        if not isinstance(entries, list):
            continue
        for idx, d in enumerate(entries):
            if not isinstance(d, dict):
                continue
            loc = f"{prefix}{lkey}[{idx}]"
            name = str(d.get("name") or d.get("reagent") or d.get("id") or f"{lkey}_{idx}")
            fresh = bool(
                d.get("fresh_per_plate")
                or d.get("fresh_prep_per_plate")
                or d.get("per_plate_fresh_prep")
            ) or str(d.get("prep_mode", "")).strip().lower() in {"fresh_per_plate", "per_plate", "per_batch"}

            demand_uL = _vol_ul_from_entry(d, demand_specs)
            if demand_uL is None:
                for pkey in ("plate_demands_uL", "plate_demands_ul", "version_demands_uL", "version_demands_ul"):
                    pv = d.get(pkey)
                    if isinstance(pv, list) and pv:
                        vals = [_num(x) for x in pv]
                        if all(v is not None for v in vals):
                            demand_uL = sum(v for v in vals if v is not None)
                            break
                    elif isinstance(pv, dict) and pv:
                        vals = [_num(x) for x in pv.values()]
                        if all(v is not None for v in vals):
                            demand_uL = sum(v for v in vals if v is not None)
                            break
            dpp = _vol_ul_from_entry(d, [("demand_per_plate_uL", "uL"), ("demand_per_plate_ul", "uL"), ("demand_per_plate_mL", "mL")])
            n_plates = _num(d.get("num_plates", d.get("n_plates", d.get("plates_count"))))
            if demand_uL is None and dpp is not None and n_plates is not None and n_plates > 0:
                demand_uL = dpp * n_plates
            if demand_uL is None and prefix == "" and name in cross_plan_demands:
                demand_uL = cross_plan_demands[name]

            if fresh:
                checked += 1
                batch_vol = _vol_ul_from_entry(d, batch_vol_specs)
                has_batch_mass = any(
                    (_num(d.get(mk)) is not None and (_num(d.get(mk)) or 0.0) > 0)
                    or (isinstance(d.get(mk), str) and _parse_mass_grams(d.get(mk)) is not None)
                    for mk in batch_mass_keys
                )
                if (batch_vol is None or batch_vol <= 0) and not has_batch_mass:
                    _add_issue(
                        errors,
                        "fresh_prep_missing_batch_spec",
                        f"Stock '{name}' specifies fresh_per_plate preparation without exact per-batch mass or volume.",
                        loc,
                    )
                elif batch_vol is not None and dpp is not None and batch_vol < dpp * 1.10 - 1e-6:
                    _add_issue(
                        errors,
                        "insufficient_stock_volume",
                        f"Fresh per-plate stock '{name}' batch volume ({batch_vol:g} uL) is below per-plate demand with 10% dead-volume overage ({dpp * 1.10:g} uL).",
                        loc,
                    )
                continue

            avail_uL = _vol_ul_from_entry(d, avail_specs)
            if avail_uL is None and demand_uL is not None:
                v2_raw = d.get("v2", d.get("final_volume", d.get("total_volume")))
                if v2_raw is not None:
                    v2_l = _parse_vol_liters(v2_raw, d.get("v2_unit", d.get("volume_unit")))
                    if v2_l is not None:
                        avail_uL = v2_l * 1e6

            if avail_uL is not None and demand_uL is not None:
                checked += 1
                overage_pct = _num(d.get("overage_pct", d.get("dead_volume_pct")))
                factor = max(1.10, 1.0 + overage_pct / 100.0) if overage_pct is not None else 1.10
                req_uL = demand_uL * factor
                if avail_uL < req_uL - 1e-6:
                    _add_issue(
                        errors,
                        "insufficient_stock_volume",
                        f"Stock '{name}' available_volume_uL ({avail_uL:g} uL) is insufficient for downstream demand ({demand_uL:g} uL) with >=10% pipetting dead-volume overage (need >= {req_uL:g} uL); increase stock volume or specify fresh_per_plate with exact per-batch mass/volume.",
                        loc,
                    )
    return checked


def _check_schedule_and_budget(
    obj: Dict[str, Any],
    errors: List[Dict[str, Any]],
    warnings: List[Dict[str, Any]],
    location: str,
) -> int:
    checked = 0
    sc = obj.get("schedule_cost") or obj.get("resource_budget") or obj.get("budget") or obj
    if not isinstance(sc, dict):
        return 0

    def _num(key: str) -> Optional[float]:
        v = sc.get(key)
        if isinstance(v, (int, float)) and not isinstance(v, bool):
            return float(v)
        return None

    dp = _num("design_points")
    rep = _num("replicates_per_point")
    ctrl = _num("control_runs") or 0.0
    conf = _num("confirmation_runs") or 0.0
    cont = _num("contingency_runs") or 0.0
    decl_runs = _num("total_runs")

    if dp is not None and rep is not None and decl_runs is not None:
        checked += 1
        expected_runs = dp * rep + ctrl + conf + cont
        if not _rel_close(expected_runs, decl_runs, rel_tol=1e-4, abs_tol=1e-6):
            _add_issue(
                errors,
                "arithmetic_mismatch",
                f"total_runs={decl_runs:g} != design_points*replicates + controls + confirmation + contingency ({expected_runs:g}).",
                location,
            )

    eff_runs = decl_runs if decl_runs is not None else (dp * rep + ctrl + conf + cont if dp is not None and rep is not None else None)
    slots = _num("parallel_slots")
    decl_batches = _num("batches")
    if eff_runs is not None and slots is not None and slots > 0 and decl_batches is not None:
        checked += 1
        expected_batches = math.ceil(eff_runs / slots)
        if abs(expected_batches - decl_batches) > 1e-6:
            _add_issue(
                errors,
                "arithmetic_mismatch",
                f"batches={decl_batches:g} != ceil({eff_runs:g}/{slots:g})={expected_batches}.",
                location,
            )

    setup_h = _num("setup_hours") or 0.0
    h_per_run = _num("hours_per_run")
    decl_mh = _num("machine_hours")
    if eff_runs is not None and h_per_run is not None and decl_mh is not None:
        checked += 1
        expected_mh = setup_h + eff_runs * h_per_run
        if not _rel_close(expected_mh, decl_mh, rel_tol=0.01, abs_tol=0.02):
            _add_issue(
                errors,
                "arithmetic_mismatch",
                f"machine_hours={decl_mh:g} != setup_hours + total_runs*hours_per_run ({expected_mh:.4g}).",
                location,
            )

    decl_wh = _num("wall_hours")
    eff_batches = decl_batches if decl_batches is not None else (math.ceil(eff_runs / slots) if eff_runs is not None and slots and slots > 0 else None)
    if eff_batches is not None and h_per_run is not None and decl_wh is not None:
        checked += 1
        expected_wh = setup_h + eff_batches * h_per_run
        if not _rel_close(expected_wh, decl_wh, rel_tol=0.01, abs_tol=0.02):
            _add_issue(
                errors,
                "arithmetic_mismatch",
                f"wall_hours={decl_wh:g} != setup_hours + batches*hours_per_run ({expected_wh:.4g}).",
                location,
            )

    fixed_fee = _num("fixed_booking_fee") or 0.0
    cost_per_h = _num("machine_cost_per_hour")
    cost_per_run = _num("consumable_cost_per_run")
    decl_cost = _num("total_cost")
    eff_mh = decl_mh if decl_mh is not None else (setup_h + eff_runs * h_per_run if eff_runs is not None and h_per_run is not None else None)
    if eff_runs is not None and eff_mh is not None and cost_per_h is not None and cost_per_run is not None and decl_cost is not None:
        checked += 1
        expected_cost = fixed_fee + eff_mh * cost_per_h + eff_runs * cost_per_run
        if not _rel_close(expected_cost, decl_cost, rel_tol=0.01, abs_tol=0.05):
            _add_issue(
                errors,
                "arithmetic_mismatch",
                f"total_cost={decl_cost:g} != fixed_booking_fee + machine_hours*rate + total_runs*consumable ({expected_cost:.4g}).",
                location,
            )

    budget_cap = _num("budget_cap")
    feasible = obj.get("feasible", True)
    if budget_cap is not None and decl_cost is not None and decl_cost > budget_cap * 1.0001 and feasible is not False:
        _add_issue(
            errors,
            "budget_cap_exceeded",
            f"total_cost ({decl_cost:g}) exceeds budget_cap ({budget_cap:g}) while plan is marked feasible.",
            location,
        )

    time_cap = _num("time_cap_hours")
    if time_cap is not None and decl_wh is not None and decl_wh > time_cap * 1.0001 and feasible is not False:
        _add_issue(
            errors,
            "time_cap_exceeded",
            f"wall_hours ({decl_wh:g}) exceeds time_cap_hours ({time_cap:g}) while plan is marked feasible.",
            location,
        )

    return checked


def _check_steps(
    steps: Any,
    errors: List[Dict[str, Any]],
    warnings: List[Dict[str, Any]],
    location: str,
) -> int:
    if not isinstance(steps, list):
        return 0
    checked = 0
    for idx, step in enumerate(steps):
        checked += 1
        loc = f"{location}.steps[{idx}]"
        if isinstance(step, str):
            text = step
            sdict: Dict[str, Any] = {}
        elif isinstance(step, dict):
            sdict = step
            text = " ".join(
                str(step.get(k, ""))
                for k in ("title", "action", "instruction", "description", "details", "parameters")
                if step.get(k) is not None
            )
        else:
            continue

        # 1. Vague non-executable phrasing without numeric parameters
        has_numeric_fields = any(
            isinstance(sdict.get(k), (int, float))
            for k in ("duration_min", "duration_s", "duration_h", "temperature_c", "volume_ul", "volume_ml", "rcf_g", "concentration")
        )
        for pat in VAGUE_PHRASES:
            if re.search(pat, text, re.IGNORECASE) and not (NUMERIC_UNIT_RE.search(text) or has_numeric_fields):
                _add_issue(
                    errors,
                    "vague_non_executable_step",
                    f"Step uses vague non-executable phrasing without concrete numeric parameters: '{text[:120]}'",
                    loc,
                )
                break

        # 2. Centrifugation RPM without RCF or rotor radius
        rpm_val: Optional[float] = None
        if isinstance(sdict.get("rpm"), (int, float)):
            rpm_val = float(sdict["rpm"])
        else:
            m_rpm = RPM_RE.search(text)
            if m_rpm:
                rpm_val = float(m_rpm.group(1).replace(",", ""))

        if rpm_val is not None:
            rcf_val: Optional[float] = None
            if isinstance(sdict.get("rcf_g"), (int, float)):
                rcf_val = float(sdict["rcf_g"])
            elif isinstance(sdict.get("rcf"), (int, float)):
                rcf_val = float(sdict["rcf"])
            else:
                m_rcf = RCF_RE.search(text)
                if m_rcf:
                    rcf_val = float(m_rcf.group(1).replace(",", ""))

            radius_cm: Optional[float] = None
            if isinstance(sdict.get("rotor_radius_cm"), (int, float)):
                radius_cm = float(sdict["rotor_radius_cm"])
            else:
                m_rad = RADIUS_RE.search(text)
                if m_rad:
                    rv = float(m_rad.group(1))
                    radius_cm = rv / 10.0 if m_rad.group(2).lower() == "mm" else rv

            if rcf_val is None and radius_cm is None:
                _add_issue(
                    errors,
                    "centrifuge_rpm_without_rcf_or_radius",
                    f"Centrifugation specifies {rpm_val:g} RPM without RCF (x g) or rotor_radius_cm (not reproducible across rotors).",
                    loc,
                )
            elif rcf_val is not None and radius_cm is not None:
                expected_rcf = 1.118e-5 * radius_cm * (rpm_val ** 2)
                if not _rel_close(expected_rcf, rcf_val, rel_tol=0.05, abs_tol=1.0):
                    _add_issue(
                        errors,
                        "centrifuge_rcf_mismatch",
                        f"Declared RCF ({rcf_val:g} x g) mismatches 1.118e-5 * r_cm({radius_cm:g}) * RPM({rpm_val:g})^2 = {expected_rcf:.1f} x g.",
                        loc,
                    )
    return checked


def _check_replicates(obj: Dict[str, Any], errors: List[Dict[str, Any]], warnings: List[Dict[str, Any]], location: str) -> None:
    rep = obj.get("replicates")
    n_bio = obj.get("biological_replicates")
    n_tech = obj.get("technical_replicates")
    claims_stat = obj.get("claims_statistical_inference")
    claimed_n = obj.get("claimed_sample_size")
    if isinstance(rep, dict):
        n_bio = rep.get("biological", rep.get("biological_replicates", n_bio))
        n_tech = rep.get("technical", rep.get("technical_replicates", n_tech))
        claims_stat = rep.get("claims_statistical_inference", claims_stat)
        claimed_n = rep.get("claimed_sample_size", claimed_n)

    if isinstance(n_bio, (int, float)) and not isinstance(n_bio, bool):
        if n_bio <= 0:
            _add_issue(errors, "invalid_biological_replicates", f"biological_replicates must be >= 1, got {n_bio}.", location)
        elif n_bio == 1 and isinstance(n_tech, (int, float)) and n_tech >= 2:
            if claims_stat is True or (isinstance(claimed_n, (int, float)) and claimed_n == n_tech):
                _add_issue(
                    errors,
                    "replicate_conflation",
                    f"Conflating technical replicates (n_tech={n_tech}) with biological replicates (n_bio=1) for statistical inference.",
                    location,
                )
            else:
                _add_issue(
                    warnings,
                    "single_biological_replicate",
                    f"Only n_bio=1 with n_tech={n_tech}; cannot estimate biological variance or generalize statistically.",
                    location,
                )


def _check_control_n_tech(c: Dict[str, Any], cname: str, loc: str, errors: List[Dict[str, Any]]) -> None:
    for rk in ("n_tech", "technical_replicates", "replicates", "n_replicates", "tech_replicates"):
        if rk in c and c[rk] is not None:
            nv = _num(c[rk])
            if nv is not None and nv < 3:
                _add_issue(
                    errors,
                    "control_insufficient_replicates",
                    f"Control '{cname}' has {rk}={nv:g} < 3; enforce uniform control replication floor (n_tech >= 3) across all protocol versions.",
                    loc,
                )
            return


def _check_controls(obj: Dict[str, Any], errors: List[Dict[str, Any]], warnings: List[Dict[str, Any]], location: str, has_protocol_body: bool) -> None:
    # Check object-level control replicate override if declared
    for ck in ("control_n_tech", "control_technical_replicates"):
        if ck in obj and obj[ck] is not None:
            nv = _num(obj[ck])
            if nv is not None and nv < 3:
                _add_issue(
                    errors,
                    "control_insufficient_replicates",
                    f"{ck}={nv:g} < 3; enforce uniform control replication floor (n_tech >= 3) across all protocol versions.",
                    f"{location}.{ck}",
                )

    controls = obj.get("controls")
    if controls is None:
        if has_protocol_body:
            _add_issue(errors, "missing_controls", "Protocol defines steps/plans without specifying controls.", location)
        return
    if isinstance(controls, list):
        if len(controls) == 0:
            _add_issue(errors, "missing_controls", "controls[] is empty; specify positive/negative/blank/vehicle controls.", location)
            return
        for idx, c in enumerate(controls):
            if isinstance(c, dict):
                cloc = f"{location}.controls[{idx}]"
                cname = str(c.get("name") or c.get("type") or c.get("control_type") or c.get("id") or f"control_{idx}")
                if not any(c.get(k) for k in ("name", "type", "control_type", "id")):
                    _add_issue(errors, "unnamed_control", "Control entry missing name/type.", cloc)
                if not any(c.get(k) for k in ("purpose", "rules_out", "confounder", "excludes", "rationale")):
                    _add_issue(
                        warnings,
                        "control_missing_rationale",
                        "Control does not explicitly state which confounder or failure mode it rules out.",
                        cloc,
                    )
                _check_control_n_tech(c, cname, cloc, errors)
    elif isinstance(controls, dict):
        if len(controls) == 0:
            _add_issue(errors, "missing_controls", "controls object is empty.", location)
        else:
            for cname, cval in controls.items():
                if isinstance(cval, dict):
                    _check_control_n_tech(cval, str(cname), f"{location}.controls.{cname}", errors)


def _check_parameter_domains(obj: Dict[str, Any], errors: List[Dict[str, Any]], location: str) -> int:
    checked = 0
    domains = obj.get("parameter_domains") or obj.get("parameters") or []
    domain_map: Dict[str, Tuple[Optional[float], Optional[float]]] = {}
    if isinstance(domains, list):
        for idx, p in enumerate(domains):
            if not isinstance(p, dict):
                continue
            name = str(p.get("name", p.get("parameter", f"param_{idx}")))
            lo = p.get("eff_min", p.get("min"))
            hi = p.get("eff_max", p.get("max"))
            val = p.get("value", p.get("setpoint"))
            if isinstance(lo, (int, float)) and isinstance(hi, (int, float)):
                checked += 1
                domain_map[name] = (float(lo), float(hi))
                if float(lo) > float(hi) and obj.get("feasible", True) is not False and p.get("infeasible") is not True:
                    _add_issue(
                        errors,
                        "infeasible_domain",
                        f"Parameter '{name}' has empty domain [min={lo}, max={hi}] while marked feasible.",
                        f"{location}.parameter_domains[{idx}]",
                    )
                if isinstance(val, (int, float)) and not isinstance(val, bool):
                    if float(val) < float(lo) - 1e-9 or float(val) > float(hi) + 1e-9:
                        _add_issue(
                            errors,
                            "parameter_out_of_domain",
                            f"Parameter '{name}' setpoint {val} is outside allowed domain [{lo}, {hi}].",
                            f"{location}.parameter_domains[{idx}]",
                        )
    return checked


def _collect_text(obj: Any) -> str:
    if isinstance(obj, str):
        return obj
    if isinstance(obj, list):
        return " ".join(_collect_text(x) for x in obj)
    if isinstance(obj, dict):
        return " ".join(_collect_text(v) for v in obj.values())
    return ""


def _check_hazards(data: Dict[str, Any], errors: List[Dict[str, Any]], warnings: List[Dict[str, Any]]) -> None:
    full_text = _collect_text(data)
    safety_sections = {
        k: data.get(k)
        for k in ("safety", "biosafety", "hazards", "risks", "risk_register", "confirmation_items", "exception_handling")
        if k in data
    }
    # Also gather plan-level safety/risk fields
    for list_key in ("plans", "candidate_plans"):
        if isinstance(data.get(list_key), list):
            for idx, plan in enumerate(data[list_key]):
                if isinstance(plan, dict):
                    for k in ("safety", "biosafety", "hazards", "risks", "exception_handling"):
                        if k in plan:
                            safety_sections[f"{list_key}[{idx}].{k}"] = plan[k]
    safety_text = _collect_text(safety_sections)

    detected: List[str] = []
    for pat, label in HIGH_HAZARD_PATTERNS:
        if re.search(pat, full_text):
            if label not in detected:
                detected.append(label)

    if detected:
        missing_parts: List[str] = []
        if not PPE_RE.search(safety_text):
            missing_parts.append("PPE")
        if not ENGINEERING_CTRL_RE.search(safety_text):
            missing_parts.append("engineering_controls (fume hood/BSC/glovebox)")
        if not WASTE_RE.search(safety_text):
            missing_parts.append("waste_disposal/neutralization")
        if missing_parts:
            _add_issue(
                errors,
                "missing_hazard_controls",
                f"High-hazard material(s) detected ({', '.join(detected)}) but safety/risks section lacks: {', '.join(missing_parts)}.",
                "safety",
            )
    elif safety_text.strip() in {"注意安全", "be careful", "follow safety rules"}:
        _add_issue(
            errors,
            "generic_safety_placeholder",
            "Safety section is only a generic placeholder ('注意安全' / 'be careful') with no actionable controls.",
            "safety",
        )


CHELATOR_RE = re.compile(r"\b(?:EDTA|EGTA)\b", re.IGNORECASE)
METAL_COFACTOR_RE = re.compile(
    r"\b(?:Mg2\+|MgCl2|Zn2\+|ZnCl2|Ca2\+|CaCl2|Mn2\+|MnCl2|metal\s+cofactor|metalloenzyme)\b",
    re.IGNORECASE,
)
CHELATOR_MITIGATION_RE = re.compile(
    r"\b(?:free\s+(?:Mg|Zn|Ca|Mn)|excess\s+(?:Mg|Zn|Ca|Mn)|buffered|omit\s+EDTA|EDTA[- ]free|chelat|mitigat|compatib|substitut|incompatib)\b",
    re.IGNORECASE,
)
NUCLEOPHILIC_BUF_RE = re.compile(r"\b(?:Tris|diethanolamine|DEA|ethanolamine)\b", re.IGNORECASE)
PHOSPHATASE_RE = re.compile(r"\b(?:alkaline\s+phosphatase|ALP|pNPP|phosphatase|transphosphoryl)\b", re.IGNORECASE)
TRANSPHOSPH_MITIGATION_RE = re.compile(
    r"\b(?:transphosphoryl|nucleophil|side[- ]?reaction|compatib|substitut|carbonate|CHES|borate|mitigat)\b",
    re.IGNORECASE,
)


def _check_biochemical_compatibility(
    obj: Dict[str, Any],
    errors: List[Dict[str, Any]],
    warnings: List[Dict[str, Any]],
    prefix: str = "",
) -> int:
    """Check structured biochemical/matrix compatibility records and flag unmitigated buffer-enzyme-substrate side-reactions."""
    checked = 0
    for ckey in ("matrix_compatibility", "biochemical_compatibility", "compatibility_checks"):
        entries = obj.get(ckey)
        if isinstance(entries, dict):
            entries = [entries]
        if not isinstance(entries, list):
            continue
        for idx, item in enumerate(entries):
            if not isinstance(item, dict):
                continue
            loc = f"{prefix}{ckey}[{idx}]"
            status_str = str(item.get("status", "")).strip().lower()
            is_incompat = (
                item.get("compatible") is False
                or item.get("conflict") is True
                or status_str in {"incompatible", "conflict", "fail", "unresolved"}
            )
            if is_incompat:
                checked += 1
                mitigation = (
                    item.get("mitigation")
                    or item.get("resolution")
                    or item.get("substitution")
                    or item.get("action")
                    or item.get("remedy")
                )
                if not mitigation or (isinstance(mitigation, str) and not mitigation.strip()):
                    pair = item.get("pair") or item.get("components") or item.get("interaction") or f"entry_{idx}"
                    _add_issue(
                        errors,
                        "unresolved_matrix_incompatibility",
                        f"Biochemical/matrix incompatibility ({pair}) declared without an explicit mitigation or buffer substitution.",
                        loc,
                    )

    # Check single-step or single-solution co-occurrence of classic buffer-cofactor/substrate side-reactions
    containers: List[Tuple[str, Any]] = []
    for skey in ("steps", "dilutions", "reagent_preparations", "solutions"):
        items = obj.get(skey)
        if isinstance(items, list):
            for idx, it in enumerate(items):
                containers.append((f"{prefix}{skey}[{idx}]", it))
    for loc, item in containers:
        txt = _collect_text(item)
        if not txt:
            continue
        if CHELATOR_RE.search(txt) and METAL_COFACTOR_RE.search(txt) and not CHELATOR_MITIGATION_RE.search(txt):
            checked += 1
            _add_issue(
                warnings,
                "biochemical_matrix_compatibility_risk",
                "Chelator (EDTA/EGTA) co-occurs with divalent metal cofactor (Mg2+/Zn2+/Ca2+/Mn2+) without documented free-metal mitigation or chelator omission.",
                loc,
            )
        if NUCLEOPHILIC_BUF_RE.search(txt) and PHOSPHATASE_RE.search(txt) and not TRANSPHOSPH_MITIGATION_RE.search(txt):
            checked += 1
            _add_issue(
                warnings,
                "biochemical_matrix_compatibility_risk",
                "Nucleophilic amine buffer (Tris/DEA) co-occurs with phosphatase/pNPP without addressing potential transphosphorylation side-reaction or buffer substitution.",
                loc,
            )
    return checked


def _check_sources_and_uncertainties(data: Dict[str, Any], errors: List[Dict[str, Any]], warnings: List[Dict[str, Any]]) -> None:
    sources = data.get("sources")
    if isinstance(sources, list):
        for idx, s in enumerate(sources):
            if isinstance(s, str):
                if not s.strip():
                    _add_issue(warnings, "empty_source_entry", "Empty string in sources[].", f"sources[{idx}]")
            elif isinstance(s, dict):
                sha = s.get("sha256")
                if sha is not None and sha != "":
                    if not isinstance(sha, str) or not SHA256_RE.match(sha):
                        _add_issue(errors, "invalid_sha256_format", f"Declared sha256 is not 64 hex chars: '{sha}'.", f"sources[{idx}]")
                    else:
                        path_str = s.get("path") or s.get("file") or s.get("source_path")
                        if isinstance(path_str, str):
                            p = Path(path_str)
                            if p.is_file():
                                actual = _sha256_file(p)
                                if actual.lower() != sha.lower():
                                    _add_issue(
                                        errors,
                                        "sha256_mismatch",
                                        f"Declared sha256 ({sha[:12]}...) mismatches actual file ({actual[:12]}...) at {p}.",
                                        f"sources[{idx}]",
                                    )
    uncertainties = data.get("uncertainties")
    if uncertainties is not None and not isinstance(uncertainties, list):
        _add_issue(warnings, "uncertainties_not_list", "uncertainties should be a list of strings or objects.", "uncertainties")


def _check_plans_and_optimization(data: Dict[str, Any], errors: List[Dict[str, Any]], warnings: List[Dict[str, Any]]) -> int:
    checked = 0
    plans = data.get("plans") or data.get("candidate_plans")
    if not isinstance(plans, list) or len(plans) == 0:
        return 0

    seen_ids = set()
    for idx, plan in enumerate(plans):
        if not isinstance(plan, dict):
            continue
        loc = f"plans[{idx}]"
        pid = plan.get("plan_id") or plan.get("version") or plan.get("id")
        if pid is not None:
            if pid in seen_ids:
                _add_issue(errors, "duplicate_plan_id", f"Duplicate plan identifier '{pid}'.", loc)
            seen_ids.add(pid)
        checked += _check_dilutions(plan, errors, warnings, prefix=f"{loc}.")
        checked += _check_stock_volume_sufficiency(plan, errors, warnings, prefix=f"{loc}.")
        checked += _check_schedule_and_budget(plan, errors, warnings, loc)
        checked += _check_steps(plan.get("steps"), errors, warnings, loc)
        checked += _check_parameter_domains(plan, errors, loc)
        checked += _check_biochemical_compatibility(plan, errors, warnings, prefix=f"{loc}.")
        _check_replicates(plan, errors, warnings, loc)
        if plan.get("controls") is not None:
            _check_controls(plan, errors, warnings, loc, has_protocol_body=True)
        else:
            for ck in ("control_n_tech", "control_technical_replicates"):
                if ck in plan and plan[ck] is not None:
                    nv = _num(plan[ck])
                    if nv is not None and nv < 3:
                        _add_issue(
                            errors,
                            "control_insufficient_replicates",
                            f"{ck}={nv:g} < 3; enforce uniform control replication floor (n_tech >= 3) across all protocol versions.",
                            f"{loc}.{ck}",
                        )

        # Epistemic check on plan predictions
        if plan.get("is_measured_future_response") is True:
            _add_issue(
                errors,
                "fabricated_future_response",
                "Prospective plan cannot claim is_measured_future_response=true.",
                loc,
            )
        has_hist = plan.get("has_historical_response_data", data.get("has_historical_response_data"))
        pred = plan.get("predicted_response", plan.get("expected_yield"))
        basis = plan.get("prediction_basis", plan.get("basis"))
        if has_hist is False and isinstance(pred, (int, float)) and basis not in {"literature_prior", "surrogate_model", "historical_fit"}:
            _add_issue(
                errors,
                "ungrounded_prediction",
                f"Numeric predicted_response ({pred}) reported with has_historical_response_data=false and no grounded prior/citation.",
                loc,
            )

    if len(plans) < 3:
        _add_issue(
            warnings,
            "fewer_than_three_plans",
            f"Only {len(plans)} candidate plan(s) provided; organizer revision expects 3 versioned candidate plans when applicable.",
            "plans",
        )

    # Warn on large duplicated safety specs across plans (prefer top-level shared reference)
    if len(plans) >= 2:
        safety_sigs: List[str] = []
        for p in plans:
            if isinstance(p, dict) and isinstance(p.get("safety"), dict):
                sig = json.dumps(p["safety"], sort_keys=True, ensure_ascii=False)
                if len(sig) > 150:
                    safety_sigs.append(sig)
        if len(safety_sigs) >= 2 and len(set(safety_sigs)) < len(safety_sigs):
            _add_issue(
                warnings,
                "redundant_plan_spec_duplication",
                "Identical safety/EHS specs are duplicated across multiple plans; define shared reagent/EHS specs once at top level and reference them by ID to keep result.json concise.",
                "plans",
            )

    # Optimization rationale / change_records check when >= 2 plans
    if len(plans) >= 2:
        change_records = data.get("change_records") or data.get("version_diff") or data.get("optimization_log")
        per_plan_changes = any(
            isinstance(p, dict) and (p.get("changes_from_baseline") or p.get("optimization_rationale") or p.get("delta_from_prev"))
            for p in plans[1:]
        )
        if not change_records and not per_plan_changes:
            _add_issue(
                errors,
                "missing_optimization_rationale",
                "Multiple candidate/revised plans provided without change_records or before/after parameter delta & rationale.",
                "change_records",
            )
    return checked


def _check_epistemic_and_status(data: Dict[str, Any], errors: List[Dict[str, Any]], warnings: List[Dict[str, Any]]) -> None:
    if data.get("is_measured_future_response") is True:
        _add_issue(
            errors,
            "fabricated_future_response",
            "Top-level planning deliverable cannot claim is_measured_future_response=true.",
            "is_measured_future_response",
        )

    status = str(data.get("status", "")).strip().lower()
    confirmations = data.get("confirmation_items") or []
    pending_blocking = False
    if isinstance(confirmations, list):
        for c in confirmations:
            if isinstance(c, dict):
                c_status = str(c.get("status", "")).lower()
                if c.get("blocking") is True and c_status in {"", "pending", "unconfirmed", "required"}:
                    pending_blocking = True
    if status == "complete" and (pending_blocking or len(errors) > 0):
        _add_issue(
            errors,
            "premature_complete_status",
            "status is 'complete' despite unresolved hard errors or blocking confirmation_items; use 'needs_verification' or 'partial'.",
            "status",
        )


def _check_contract(data: Dict[str, Any], contract_path: Optional[Path], errors: List[Dict[str, Any]], warnings: List[Dict[str, Any]]) -> None:
    if not contract_path or not contract_path.is_file():
        return
    try:
        case_obj = json.loads(_read_text_any(contract_path))
    except Exception as exc:
        _add_issue(warnings, "contract_read_error", f"Could not parse contract file {contract_path}: {exc}")
        return
    if not isinstance(case_obj, dict):
        return
    if case_obj.get("case_id") and data.get("case_id") and str(case_obj["case_id"]) != str(data["case_id"]):
        _add_issue(
            errors,
            "case_id_mismatch",
            f"result.case_id '{data.get('case_id')}' != case.case_id '{case_obj.get('case_id')}'.",
            "case_id",
        )
    oc = case_obj.get("output_contract")
    required: List[str] = []
    if isinstance(oc, dict):
        if isinstance(oc.get("required_fields"), list):
            required = [str(x) for x in oc["required_fields"]]
        elif isinstance(oc.get("required"), list):
            required = [str(x) for x in oc["required"]]
    elif isinstance(oc, list):
        required = [str(x) for x in oc]
    for field in required:
        if field not in data:
            _add_issue(errors, "missing_contract_field", f"Required output_contract field '{field}' is missing.", field)


def run_audit(result_path: Path, contract_path: Optional[Path], calc_only: bool = False) -> Dict[str, Any]:
    errors: List[Dict[str, Any]] = []
    warnings: List[Dict[str, Any]] = []
    checks_run = 0

    if not result_path.is_file():
        _add_issue(errors, "missing_result_file", f"Target file does not exist: {result_path}")
        return {
            "ok": False,
            "status": "error",
            "target": str(result_path),
            "summary": {"error_count": len(errors), "warning_count": len(warnings), "checks_run": 0},
            "errors": errors,
            "warnings": warnings,
        }

    try:
        data = json.loads(_read_text_any(result_path))
    except Exception as exc:
        _add_issue(errors, "invalid_json", f"Failed to parse JSON: {exc}")
        return {
            "ok": False,
            "status": "error",
            "target": str(result_path),
            "summary": {"error_count": len(errors), "warning_count": len(warnings), "checks_run": 0},
            "errors": errors,
            "warnings": warnings,
        }

    if not isinstance(data, dict):
        _add_issue(errors, "root_not_object", "Top-level JSON must be an object.")
        return {
            "ok": False,
            "status": "error",
            "target": str(result_path),
            "summary": {"error_count": len(errors), "warning_count": len(warnings), "checks_run": 0},
            "errors": errors,
            "warnings": warnings,
        }

    # Quantitative checks (always run)
    checks_run += _check_dilutions(data, errors, warnings)
    checks_run += _check_stock_volume_sufficiency(data, errors, warnings)
    checks_run += _check_plate_layouts(data, errors, warnings)
    checks_run += _check_schedule_and_budget(data, errors, warnings, "root")
    checks_run += _check_parameter_domains(data, errors, "root")

    if calc_only:
        plans = data.get("plans") or data.get("candidate_plans") or []
        if isinstance(plans, list):
            for idx, plan in enumerate(plans):
                if isinstance(plan, dict):
                    checks_run += _check_dilutions(plan, errors, warnings, prefix=f"plans[{idx}].")
                    checks_run += _check_stock_volume_sufficiency(plan, errors, warnings, prefix=f"plans[{idx}].")
                    checks_run += _check_schedule_and_budget(plan, errors, warnings, f"plans[{idx}]")
                    checks_run += _check_parameter_domains(plan, errors, f"plans[{idx}]")
    else:
        checks_run += _check_steps(data.get("steps"), errors, warnings, "root")
        checks_run += _check_biochemical_compatibility(data, errors, warnings)
        _check_replicates(data, errors, warnings, "root")
        has_body = bool(data.get("steps") or data.get("plans") or data.get("candidate_plans"))
        plans_have_controls = isinstance(data.get("plans") or data.get("candidate_plans"), list) and any(
            isinstance(p, dict) and p.get("controls") for p in (data.get("plans") or data.get("candidate_plans") or [])
        )
        if not plans_have_controls or data.get("controls") is not None:
            _check_controls(data, errors, warnings, "root", has_protocol_body=has_body)
        checks_run += _check_plans_and_optimization(data, errors, warnings)
        _check_hazards(data, errors, warnings)
        _check_sources_and_uncertainties(data, errors, warnings)
        _check_contract(data, contract_path, errors, warnings)
        _check_epistemic_and_status(data, errors, warnings)

    ok = len(errors) == 0
    return {
        "ok": ok,
        "status": "pass" if ok else "issues_found",
        "target": str(result_path),
        "summary": {
            "error_count": len(errors),
            "warning_count": len(warnings),
            "checks_run": checks_run,
        },
        "errors": errors,
        "warnings": warnings,
    }


def main(argv: Optional[List[str]] = None) -> int:
    parser = argparse.ArgumentParser(
        description="Deterministic verification CLI for Experimental Protocol Generation & Optimization."
    )
    sub = parser.add_subparsers(dest="command", required=True)

    p_inv = sub.add_parser("inventory", help="Inventory input files (paths, sizes, sha256, CSV/JSON summaries).")
    p_inv.add_argument("input_dir", help="Input directory path (e.g. /input).")
    p_inv.add_argument("-o", "--output", help="Optional JSON output path.")

    p_calc = sub.add_parser("calc-check", help="Verify dilution (C1V1=C2V2), volume balance, RCF, and budget arithmetic.")
    p_calc.add_argument("target", help="Protocol or result JSON file.")
    p_calc.add_argument("-o", "--output", help="Optional JSON output path.")
    p_calc.add_argument("--strict", action="store_true", help="Exit 1 if any hard errors are found.")

    p_ver = sub.add_parser("verify", help="Run full scientific, safety, executability, and contract audit.")
    p_ver.add_argument("target", help="Result JSON file (e.g. /app/output/result.json).")
    p_ver.add_argument("--contract", help="Optional case.json path to verify case_id and output_contract fields.")
    p_ver.add_argument("-o", "--output", help="Optional JSON output path.")
    p_ver.add_argument("--strict", action="store_true", help="Exit 1 if any hard errors are found.")

    args = parser.parse_args(argv)
    out_path = Path(args.output) if getattr(args, "output", None) else None

    if args.command == "inventory":
        report = cmd_inventory(Path(args.input_dir), out_path)
        print(json.dumps(report, indent=2, ensure_ascii=False))
        return 0

    calc_only = args.command == "calc-check"
    contract_path = Path(args.contract) if getattr(args, "contract", None) else None
    report = run_audit(Path(args.target), contract_path, calc_only=calc_only)

    if out_path:
        out_path.parent.mkdir(parents=True, exist_ok=True)
        out_path.write_text(json.dumps(report, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")

    print(json.dumps(report, indent=2, ensure_ascii=False))
    if getattr(args, "strict", False) and not report["ok"]:
        return 1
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
    sys.exit(main())
