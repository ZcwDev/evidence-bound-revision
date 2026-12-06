#!/usr/bin/env python3
"""Zero-dependency stdlib audit helpers for experimental result interpretation (R5).

Subcommands:
  - xlsx-manifest:       Inspect multi-sheet .xlsx workbooks via zipfile/ElementTree.
  - paired-cv:           Compute leakage-free per-fold metrics with paired vs unpaired separation.
  - reconcile-endpoints: Verify endpoints with per-record conflict isolation (no zero-filling).
  - verify-result:       Validate result.json contract, provenance, typed uncertainties,
                         honest partial/insufficient_evidence status, paired vs unpaired CV
                         separation, and non-zero-filling of missing replicate cells.
"""
from __future__ import annotations

import argparse
import csv
import hashlib
import json
import math
import platform
import posixpath
import re
import sys
import xml.etree.ElementTree as ET
import zipfile
from collections import defaultdict
from pathlib import Path
from typing import Any, Dict, List, Optional, Sequence, Tuple


SPREADSHEET_NS = "http://schemas.openxmlformats.org/spreadsheetml/2006/main"
OFFICE_REL_NS = "http://schemas.openxmlformats.org/officeDocument/2006/relationships"
PKG_REL_NS = "http://schemas.openxmlformats.org/package/2006/relationships"

VALID_RESULT_STATUSES = {
    "complete",
    "completed",
    "partial",
    "partial_with_conflicts",
    "insufficient_evidence",
    "blocked",
}
HONEST_LIMITED_STATUSES = {
    "partial",
    "partial_with_conflicts",
    "insufficient_evidence",
    "blocked",
}
VALID_UNCERTAINTY_SEVERITIES = {
    "critical",
    "high",
    "medium",
    "low",
    "major",
    "minor",
    "info",
}
UNAVAILABLE_SOURCE_STATUSES = {
    "missing",
    "unavailable",
    "not_provided",
    "inaccessible",
    "not_available",
}
FAILED_CONTROL_STATUSES = {
    "fail",
    "failed",
    "contaminated",
    "out_of_range",
    "invalid",
    "positive_contamination",
}

SHA256_RE = re.compile(r"^[0-9a-fA-F]{64}$")
WIN_DRIVE_RE = re.compile(r"^[A-Za-z]:[\\/]")
ZERO_FILL_RE = re.compile(
    r"\b(zero[-_\s]?fill(?:ed|ing)?|fill(?:ed|ing)?\s+with\s+0(?:\.0+)?|"
    r"replace[ds]?\s+missing(?:\s+\w+){0,2}\s+with\s+0(?:\.0+)?|"
    r"impute[ds]?\s+(?:missing(?:\s+\w+){0,2}\s+)?(?:as|with)\s+0(?:\.0+)?|"
    r"set\s+missing(?:\s+\w+){0,2}\s+to\s+0(?:\.0+)?)\b",
    re.IGNORECASE,
)
NEGATION_PREFIX_RE = re.compile(
    r"\b(no|not|never|without|avoid(?:ed|ing)?|prohibit(?:ed|ing)?|forbid(?:den)?|disallow(?:ed)?)\s+$",
    re.IGNORECASE,
)
NEG_CONTROL_FAIL_TEXT_RE = re.compile(
    r"\b(negative\s+control|blank\s+control|no[-_\s]?template\s+control|ntc)\b.*\b(fail(?:ed|ure)?|contaminat(?:ed|ion)|invalid|out[-_\s]of[-_\s]range|positive\s+signal)\b",
    re.IGNORECASE,
)
MISSING_RAW_TEXT_RE = re.compile(
    r"\b(missing|unavailable|absent|omitted|not\s+provided)\b.*\b(raw\s+sheet|raw\s+data|workbook\s+sheet|replicate|replicates|raw\s+file|supplement)\b|"
    r"\b(raw\s+sheet|raw\s+data|workbook\s+sheet|replicate|replicates)\b.*\b(missing|unavailable|absent|omitted|not\s+provided)\b",
    re.IGNORECASE,
)
MISSING_RAW_VALUE_TOKENS = {"", "na", "n/a", "nan", "null", "none", "missing", "-"}


def sha256_bytes(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def sha256_file(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for chunk in iter(lambda: handle.read(65536), b""):
            digest.update(chunk)
    return digest.hexdigest()


def emit_json(payload: Dict[str, Any], output: Optional[Path]) -> None:
    rendered = json.dumps(payload, ensure_ascii=False, indent=2, allow_nan=False) + "\n"
    if output is not None:
        output.parent.mkdir(parents=True, exist_ok=True)
        output.write_text(rendered, encoding="utf-8")
    else:
        sys.stdout.write(rendered)


def _strip_ns(tag: str) -> str:
    if "}" in tag:
        return tag.split("}", 1)[1]
    return tag


def _resolve_zip_target(target: str) -> str:
    cleaned = target.strip()
    if cleaned.startswith("/"):
        return posixpath.normpath(cleaned.lstrip("/"))
    if cleaned.startswith("xl/"):
        return posixpath.normpath(cleaned)
    return posixpath.normpath(posixpath.join("xl", cleaned))


def inspect_xlsx_manifest(xlsx_path: Path) -> Dict[str, Any]:
    if not xlsx_path.exists() or not xlsx_path.is_file():
        raise FileNotFoundError(f"Workbook not found: {xlsx_path}")

    file_sha256 = sha256_file(xlsx_path)
    size_bytes = xlsx_path.stat().st_size

    try:
        zf = zipfile.ZipFile(xlsx_path, "r")
    except zipfile.BadZipFile as exc:
        raise ValueError(f"Not a valid .xlsx zip archive: {xlsx_path}") from exc

    with zf:
        names = set(zf.namelist())
        if "xl/workbook.xml" not in names:
            raise ValueError("Missing xl/workbook.xml inside archive")

        rel_map: Dict[str, str] = {}
        rels_path = "xl/_rels/workbook.xml.rels"
        if rels_path in names:
            rels_root = ET.fromstring(zf.read(rels_path))
            for rel in rels_root:
                if _strip_ns(rel.tag) == "Relationship":
                    rid = rel.attrib.get("Id")
                    target = rel.attrib.get("Target")
                    if rid and target:
                        rel_map[rid] = _resolve_zip_target(target)

        wb_root = ET.fromstring(zf.read("xl/workbook.xml"))
        sheets_info: List[Dict[str, Any]] = []
        sheet_elements = [el for el in wb_root.iter() if _strip_ns(el.tag) == "sheet"]

        for idx, sheet_el in enumerate(sheet_elements, start=1):
            name = sheet_el.attrib.get("name", f"Sheet{idx}")
            sheet_id = sheet_el.attrib.get("sheetId", str(idx))
            state = sheet_el.attrib.get("state", "visible")
            rid = (
                sheet_el.attrib.get(f"{{{OFFICE_REL_NS}}}id")
                or sheet_el.attrib.get("r:id")
                or sheet_el.attrib.get("id")
            )
            target = rel_map.get(rid) if rid else None
            if target is None:
                fallback = f"xl/worksheets/sheet{idx}.xml"
                if fallback in names:
                    target = fallback

            if not target or target not in names:
                sheets_info.append(
                    {
                        "index": idx,
                        "name": name,
                        "sheet_id": sheet_id,
                        "state": state,
                        "target": target,
                        "dimension": None,
                        "row_count": None,
                        "non_empty_row_count": None,
                        "cell_count": None,
                        "xml_sha256": None,
                        "status": "missing_target",
                    }
                )
                continue

            raw_xml = zf.read(target)
            xml_sha = sha256_bytes(raw_xml)
            try:
                ws_root = ET.fromstring(raw_xml)
            except ET.ParseError as exc:
                sheets_info.append(
                    {
                        "index": idx,
                        "name": name,
                        "sheet_id": sheet_id,
                        "state": state,
                        "target": target,
                        "dimension": None,
                        "row_count": None,
                        "non_empty_row_count": None,
                        "cell_count": None,
                        "xml_sha256": xml_sha,
                        "status": "xml_parse_error",
                        "error": str(exc),
                    }
                )
                continue

            dimension: Optional[str] = None
            row_count = 0
            non_empty_row_count = 0
            cell_count = 0

            for child in ws_root:
                tag = _strip_ns(child.tag)
                if tag == "dimension":
                    dimension = child.attrib.get("ref")
                elif tag == "sheetData":
                    for row_el in child:
                        if _strip_ns(row_el.tag) != "row":
                            continue
                        row_count += 1
                        row_has_value = False
                        for cell_el in row_el:
                            if _strip_ns(cell_el.tag) != "c":
                                continue
                            cell_count += 1
                            for sub in cell_el:
                                sub_tag = _strip_ns(sub.tag)
                                if sub_tag == "v" and sub.text is not None and sub.text != "":
                                    row_has_value = True
                                elif sub_tag == "is":
                                    text_parts = "".join(sub.itertext())
                                    if text_parts != "":
                                        row_has_value = True
                        if row_has_value:
                            non_empty_row_count += 1

            sheets_info.append(
                {
                    "index": idx,
                    "name": name,
                    "sheet_id": sheet_id,
                    "state": state,
                    "target": target,
                    "dimension": dimension,
                    "row_count": row_count,
                    "non_empty_row_count": non_empty_row_count,
                    "cell_count": cell_count,
                    "xml_sha256": xml_sha,
                    "status": "ok",
                }
            )

    return {
        "tool": "experiment_audit.py",
        "command": "xlsx-manifest",
        "python_version": platform.python_version(),
        "source": str(xlsx_path),
        "sha256": file_sha256,
        "size_bytes": size_bytes,
        "sheet_count": len(sheets_info),
        "sheets": sheets_info,
    }


def _norm_label(raw: Any) -> str:
    text = str(raw).strip()
    try:
        val = float(text)
        if math.isfinite(val) and val.is_integer():
            return str(int(val))
    except ValueError:
        pass
    return text


def _parse_finite_float(raw: Any) -> Optional[float]:
    if raw is None:
        return None
    text = str(raw).strip()
    if not text:
        return None
    try:
        val = float(text)
    except ValueError:
        return None
    return val if math.isfinite(val) else None


def _compute_metric(y_true: Sequence[str], y_pred: Sequence[str], metric: str) -> float:
    n = len(y_true)
    if n == 0:
        raise ValueError("Cannot compute metric on empty fold")

    if metric == "accuracy":
        correct = sum(1 for t, p in zip(y_true, y_pred) if _norm_label(t) == _norm_label(p))
        return correct / n

    if metric == "macro_f1":
        t_norm = [_norm_label(t) for t in y_true]
        p_norm = [_norm_label(p) for p in y_pred]
        classes = sorted(set(t_norm))
        f1s: List[float] = []
        for cls in classes:
            tp = sum(1 for t, p in zip(t_norm, p_norm) if t == cls and p == cls)
            fp = sum(1 for t, p in zip(t_norm, p_norm) if t != cls and p == cls)
            fn = sum(1 for t, p in zip(t_norm, p_norm) if t == cls and p != cls)
            denom = 2 * tp + fp + fn
            f1s.append((2 * tp / denom) if denom > 0 else 0.0)
        return sum(f1s) / len(f1s) if f1s else 0.0

    if metric in {"rmse", "mae"}:
        diffs: List[float] = []
        for t, p in zip(y_true, y_pred):
            tf = _parse_finite_float(t)
            pf = _parse_finite_float(p)
            if tf is None or pf is None:
                raise ValueError(f"Non-numeric value encountered for regression metric '{metric}'")
            diffs.append(pf - tf)
        if metric == "rmse":
            return math.sqrt(sum(d * d for d in diffs) / n)
        return sum(abs(d) for d in diffs) / n

    raise ValueError(f"Unsupported metric: {metric}")


def _mean_and_sd(values: Sequence[float]) -> Tuple[Optional[float], Optional[float]]:
    n = len(values)
    if n == 0:
        return None, None
    mean_val = sum(values) / n
    if n < 2:
        return mean_val, None
    var = sum((x - mean_val) ** 2 for x in values) / (n - 1)
    return mean_val, math.sqrt(var)


def _sort_fold_key(fold_id: str) -> Tuple[int, Any]:
    try:
        return (0, int(fold_id))
    except ValueError:
        return (1, fold_id)


def evaluate_paired_cv(
    csv_path: Path,
    *,
    fmt: str = "auto",
    fold_col: str = "fold",
    y_true_col: str = "y_true",
    est_a_col: str = "pred_a",
    est_b_col: str = "pred_b",
    est_col: str = "estimator",
    y_pred_col: str = "y_pred",
    est_a_name: Optional[str] = None,
    est_b_name: Optional[str] = None,
    sample_id_col: str = "sample_id",
    metric: str = "accuracy",
) -> Dict[str, Any]:
    if not csv_path.exists() or not csv_path.is_file():
        raise FileNotFoundError(f"CV predictions CSV not found: {csv_path}")

    input_sha256 = sha256_file(csv_path)
    with csv_path.open("r", encoding="utf-8", newline="") as handle:
        reader = csv.DictReader(handle)
        fieldnames = reader.fieldnames or []
        rows = list(reader)

    if not fieldnames:
        raise ValueError("CSV has no header row")

    detected_fmt = fmt
    if detected_fmt == "auto":
        if est_col in fieldnames and y_pred_col in fieldnames:
            detected_fmt = "long"
        else:
            detected_fmt = "wide"

    has_sample_id = sample_id_col in fieldnames
    leakage_warnings: List[Dict[str, Any]] = []
    pairing_issues: List[Dict[str, Any]] = []

    folds_a: Dict[str, List[Tuple[str, str, Optional[str]]]] = defaultdict(list)
    folds_b: Dict[str, List[Tuple[str, str, Optional[str]]]] = defaultdict(list)

    if detected_fmt == "wide":
        required = {fold_col, y_true_col, est_a_col, est_b_col}
        missing = sorted(required - set(fieldnames))
        if missing:
            raise ValueError(f"Missing required wide-format columns: {', '.join(missing)}")
        label_a = est_a_name or est_a_col
        label_b = est_b_name or est_b_col
        sample_folds: Dict[str, set] = defaultdict(set)
        for row in rows:
            fold_val = (row.get(fold_col) or "").strip()
            yt = (row.get(y_true_col) or "").strip()
            pa = (row.get(est_a_col) or "").strip()
            pb = (row.get(est_b_col) or "").strip()
            sid = (row.get(sample_id_col) or "").strip() if has_sample_id else None
            if sid:
                sample_folds[sid].add(fold_val)
            folds_a[fold_val].append((yt, pa, sid))
            folds_b[fold_val].append((yt, pb, sid))
        for sid, fset in sorted(sample_folds.items()):
            if len(fset) > 1:
                leakage_warnings.append(
                    {
                        "type": "cross_fold_sample_overlap",
                        "sample_id": sid,
                        "folds": sorted(fset, key=_sort_fold_key),
                    }
                )
    elif detected_fmt == "long":
        required = {fold_col, est_col, y_true_col, y_pred_col}
        missing = sorted(required - set(fieldnames))
        if missing:
            raise ValueError(f"Missing required long-format columns: {', '.join(missing)}")
        seen_estimators: List[str] = []
        for row in rows:
            est = (row.get(est_col) or "").strip()
            if est and est not in seen_estimators:
                seen_estimators.append(est)
        if est_a_name and est_b_name:
            label_a, label_b = est_a_name, est_b_name
        else:
            if len(seen_estimators) != 2:
                raise ValueError(
                    f"Long format requires exactly 2 estimators (or explicit --est-a/--est-b); found {seen_estimators}"
                )
            label_a, label_b = seen_estimators[0], seen_estimators[1]

        sample_folds_by_est: Dict[str, Dict[str, set]] = {
            label_a: defaultdict(set),
            label_b: defaultdict(set),
        }
        for row in rows:
            est = (row.get(est_col) or "").strip()
            if est not in {label_a, label_b}:
                continue
            fold_val = (row.get(fold_col) or "").strip()
            yt = (row.get(y_true_col) or "").strip()
            yp = (row.get(y_pred_col) or "").strip()
            sid = (row.get(sample_id_col) or "").strip() if has_sample_id else None
            if sid:
                sample_folds_by_est[est][sid].add(fold_val)
            if est == label_a:
                folds_a[fold_val].append((yt, yp, sid))
            else:
                folds_b[fold_val].append((yt, yp, sid))

        for est_label, sf_map in sample_folds_by_est.items():
            for sid, fset in sorted(sf_map.items()):
                if len(fset) > 1:
                    leakage_warnings.append(
                        {
                            "type": "cross_fold_sample_overlap",
                            "estimator": est_label,
                            "sample_id": sid,
                            "folds": sorted(fset, key=_sort_fold_key),
                        }
                    )
    else:
        raise ValueError(f"Unsupported format: {detected_fmt}")

    all_folds = sorted(set(folds_a.keys()) | set(folds_b.keys()), key=_sort_fold_key)
    higher_is_better = metric in {"accuracy", "macro_f1"}

    # Unpaired per-estimator fold metrics across each estimator's own available folds.
    unpaired_scores_a: List[float] = []
    unpaired_scores_b: List[float] = []
    for fold_id in all_folds:
        recs_a = folds_a.get(fold_id, [])
        recs_b = folds_b.get(fold_id, [])
        if recs_a:
            unpaired_scores_a.append(
                _compute_metric([r[0] for r in recs_a], [r[1] for r in recs_a], metric)
            )
        if recs_b:
            unpaired_scores_b.append(
                _compute_metric([r[0] for r in recs_b], [r[1] for r in recs_b], metric)
            )

    fold_reports: List[Dict[str, Any]] = []
    scores_a: List[float] = []
    scores_b: List[float] = []
    deltas: List[float] = []
    wins_b = 0
    wins_a = 0
    ties = 0

    for fold_id in all_folds:
        recs_a = folds_a.get(fold_id, [])
        recs_b = folds_b.get(fold_id, [])

        if not recs_a or not recs_b:
            pairing_issues.append(
                {
                    "fold": fold_id,
                    "reason": "missing_estimator_fold",
                    "n_a": len(recs_a),
                    "n_b": len(recs_b),
                }
            )
            continue

        if len(recs_a) != len(recs_b):
            pairing_issues.append(
                {
                    "fold": fold_id,
                    "reason": "unequal_fold_size",
                    "n_a": len(recs_a),
                    "n_b": len(recs_b),
                }
            )
            continue

        if has_sample_id:
            sids_a = [r[2] for r in recs_a]
            sids_b = [r[2] for r in recs_b]
            if sids_a != sids_b:
                if sorted(sids_a) == sorted(sids_b) and len(set(sids_a)) == len(sids_a):
                    map_b = {r[2]: r for r in recs_b}
                    recs_b = [map_b[sid] for sid in sids_a]
                else:
                    pairing_issues.append(
                        {
                            "fold": fold_id,
                            "reason": "sample_id_mismatch",
                            "n_a": len(recs_a),
                            "n_b": len(recs_b),
                        }
                    )
                    continue

        y_true_a = [r[0] for r in recs_a]
        y_true_b = [r[0] for r in recs_b]
        if [_norm_label(x) for x in y_true_a] != [_norm_label(x) for x in y_true_b]:
            pairing_issues.append(
                {
                    "fold": fold_id,
                    "reason": "y_true_mismatch_between_estimators",
                    "n": len(recs_a),
                }
            )
            continue

        score_a = _compute_metric(y_true_a, [r[1] for r in recs_a], metric)
        score_b = _compute_metric(y_true_b, [r[1] for r in recs_b], metric)
        delta = score_b - score_a

        scores_a.append(score_a)
        scores_b.append(score_b)
        deltas.append(delta)

        if abs(delta) <= 1e-12:
            ties += 1
        elif (delta > 0 and higher_is_better) or (delta < 0 and not higher_is_better):
            wins_b += 1
        else:
            wins_a += 1

        fold_reports.append(
            {
                "fold": fold_id,
                "n": len(recs_a),
                "score_a": round(score_a, 8),
                "score_b": round(score_b, 8),
                "delta_b_minus_a": round(delta, 8),
            }
        )

    mean_a, sd_a = _mean_and_sd(scores_a)
    mean_b, sd_b = _mean_and_sd(scores_b)
    mean_delta, sd_delta = _mean_and_sd(deltas)
    unp_mean_a, unp_sd_a = _mean_and_sd(unpaired_scores_a)
    unp_mean_b, unp_sd_b = _mean_and_sd(unpaired_scores_b)

    status = "ok"
    if pairing_issues or leakage_warnings:
        status = "warning" if fold_reports else "failed_pairing"
    elif not fold_reports:
        status = "empty"

    return {
        "tool": "experiment_audit.py",
        "command": "paired-cv",
        "python_version": platform.python_version(),
        "source": str(csv_path),
        "input_sha256": input_sha256,
        "format": detected_fmt,
        "metric": metric,
        "higher_is_better": higher_is_better,
        "estimator_a": label_a,
        "estimator_b": label_b,
        "status": status,
        "n_folds_evaluated": len(fold_reports),
        "leakage_free": len(leakage_warnings) == 0,
        "leakage_warnings": leakage_warnings,
        "pairing_issues": pairing_issues,
        "folds": fold_reports,
        "paired_metrics": {
            "n_paired_folds": len(fold_reports),
            "paired_delta_b_minus_a_mean": round(mean_delta, 8) if mean_delta is not None else None,
            "paired_delta_b_minus_a_sd": round(sd_delta, 8) if sd_delta is not None else None,
            "wins_b": wins_b,
            "wins_a": wins_a,
            "ties": ties,
        },
        "unpaired_metrics": {
            "estimator_a_n_folds": len(unpaired_scores_a),
            "estimator_a_mean": round(unp_mean_a, 8) if unp_mean_a is not None else None,
            "estimator_a_sd": round(unp_sd_a, 8) if unp_sd_a is not None else None,
            "estimator_b_n_folds": len(unpaired_scores_b),
            "estimator_b_mean": round(unp_mean_b, 8) if unp_mean_b is not None else None,
            "estimator_b_sd": round(unp_sd_b, 8) if unp_sd_b is not None else None,
        },
        "summary": {
            "estimator_a_mean": round(mean_a, 8) if mean_a is not None else None,
            "estimator_a_sd": round(sd_a, 8) if sd_a is not None else None,
            "estimator_b_mean": round(mean_b, 8) if mean_b is not None else None,
            "estimator_b_sd": round(sd_b, 8) if sd_b is not None else None,
            "paired_delta_b_minus_a_mean": round(mean_delta, 8) if mean_delta is not None else None,
            "paired_delta_b_minus_a_sd": round(sd_delta, 8) if sd_delta is not None else None,
            "wins_b": wins_b,
            "wins_a": wins_a,
            "ties": ties,
        },
    }


def _time_matches(observed: str, expected: str, tol: float) -> bool:
    obs_s = observed.strip()
    exp_s = expected.strip()
    if obs_s == exp_s:
        return True
    obs_f = _parse_finite_float(obs_s)
    exp_f = _parse_finite_float(exp_s)
    if obs_f is not None and exp_f is not None:
        return abs(obs_f - exp_f) <= tol
    return False


def reconcile_endpoints(
    readings_path: Path,
    *,
    manifest_path: Optional[Path] = None,
    record_id_col: str = "record_id",
    sample_id_col: str = "sample_id",
    time_col: str = "timepoint",
    metric_col: str = "metric",
    value_col: str = "value",
    unit_col: str = "unit",
    expected_sample_col: str = "expected_sample_id",
    expected_time_col: str = "expected_timepoint",
    expected_unit_col: str = "expected_unit",
    time_tol: float = 0.0,
) -> Dict[str, Any]:
    if not readings_path.exists() or not readings_path.is_file():
        raise FileNotFoundError(f"Readings CSV not found: {readings_path}")

    readings_sha256 = sha256_file(readings_path)
    manifest_sha256: Optional[str] = None
    manifest_by_record: Dict[str, Dict[str, Any]] = {}
    manifest_ambiguous_records: set = set()
    manifest_by_sample: Dict[str, Dict[str, Any]] = {}
    manifest_ambiguous_samples: set = set()
    manifest_has_record_id = False

    if manifest_path is not None:
        if not manifest_path.exists() or not manifest_path.is_file():
            raise FileNotFoundError(f"Manifest CSV not found: {manifest_path}")
        manifest_sha256 = sha256_file(manifest_path)
        with manifest_path.open("r", encoding="utf-8", newline="") as mhandle:
            mreader = csv.DictReader(mhandle)
            mfields = set(mreader.fieldnames or [])
            manifest_has_record_id = record_id_col in mfields
            for mrow in mreader:
                if manifest_has_record_id:
                    rid = (mrow.get(record_id_col) or "").strip()
                    if rid:
                        if rid in manifest_by_record:
                            manifest_ambiguous_records.add(rid)
                        else:
                            manifest_by_record[rid] = mrow
                sid = (mrow.get(sample_id_col) or "").strip()
                if sid:
                    if sid in manifest_ambiguous_samples:
                        manifest_ambiguous_samples.add(sid)
                    else:
                        manifest_by_sample[sid] = mrow

    verified_endpoints: List[Dict[str, Any]] = []
    conflicts: List[Dict[str, Any]] = []
    seen_record_ids: Dict[str, int] = {}
    seen_endpoint_keys: Dict[Tuple[str, str, str], int] = {}
    total_rows = 0
    missing_value_rows = 0

    with readings_path.open("r", encoding="utf-8", newline="") as handle:
        reader = csv.DictReader(handle)
        fieldnames = set(reader.fieldnames or [])
        has_record_id = record_id_col in fieldnames
        has_expected_sample = expected_sample_col in fieldnames
        has_expected_time = expected_time_col in fieldnames
        has_expected_unit = expected_unit_col in fieldnames

        for row in reader:
            total_rows += 1
            line_num = reader.line_num
            rec_id_raw = (row.get(record_id_col) or "").strip() if has_record_id else ""
            rec_id = rec_id_raw or f"line-{line_num}"
            sample_id = (row.get(sample_id_col) or "").strip()
            timepoint = (row.get(time_col) or "").strip()
            metric = (row.get(metric_col) or "").strip()
            unit = (row.get(unit_col) or "").strip()
            raw_value = row.get(value_col)
            numeric_value = _parse_finite_float(raw_value)

            reasons: List[str] = []
            details: Dict[str, Any] = {}

            missing_fields = [
                fname
                for fname, fval in (
                    (sample_id_col, sample_id),
                    (time_col, timepoint),
                    (metric_col, metric),
                    (unit_col, unit),
                )
                if not fval
            ]
            if missing_fields:
                reasons.append("missing_required_field")
                details["missing_fields"] = missing_fields

            if numeric_value is None:
                reasons.append("invalid_numeric_value")
                details["raw_value"] = raw_value
                if raw_value is None or str(raw_value).strip().lower() in MISSING_RAW_VALUE_TOKENS:
                    missing_value_rows += 1
                    details["zero_filled"] = False

            if has_expected_sample:
                exp_sample = (row.get(expected_sample_col) or "").strip()
                if exp_sample and sample_id and exp_sample != sample_id:
                    reasons.append("id_conflict")
                    details["id_conflict"] = {"observed": sample_id, "expected": exp_sample}

            if has_expected_time:
                exp_time = (row.get(expected_time_col) or "").strip()
                if exp_time and timepoint and not _time_matches(timepoint, exp_time, time_tol):
                    reasons.append("time_conflict")
                    details["time_conflict"] = {
                        "observed": timepoint,
                        "expected": exp_time,
                        "tolerance": time_tol,
                    }

            if has_expected_unit:
                exp_unit = (row.get(expected_unit_col) or "").strip()
                if exp_unit and unit and exp_unit != unit:
                    reasons.append("unit_conflict")
                    details["unit_conflict"] = {"observed": unit, "expected": exp_unit}

            if manifest_path is not None:
                ref_row: Optional[Dict[str, Any]] = None
                if manifest_has_record_id and rec_id_raw:
                    if rec_id_raw in manifest_ambiguous_records:
                        reasons.append("ambiguous_manifest_key")
                        details["manifest_record_id"] = rec_id_raw
                    else:
                        ref_row = manifest_by_record.get(rec_id_raw)
                        if ref_row is None:
                            reasons.append("unmatched_manifest_record")
                            details["manifest_record_id"] = rec_id_raw
                elif sample_id:
                    if sample_id in manifest_ambiguous_samples:
                        reasons.append("ambiguous_manifest_key")
                        details["manifest_sample_id"] = sample_id
                    else:
                        ref_row = manifest_by_sample.get(sample_id)
                        if ref_row is None:
                            reasons.append("unmatched_manifest_record")
                            details["manifest_sample_id"] = sample_id

                if ref_row is not None:
                    ref_sample = (ref_row.get(sample_id_col) or "").strip()
                    if ref_sample and sample_id and ref_sample != sample_id:
                        reasons.append("id_conflict")
                        details["manifest_id_conflict"] = {"observed": sample_id, "manifest": ref_sample}

                    ref_time = (
                        (ref_row.get(expected_time_col) or "").strip()
                        or (ref_row.get(time_col) or "").strip()
                    )
                    if ref_time and timepoint and not _time_matches(timepoint, ref_time, time_tol):
                        reasons.append("time_conflict")
                        details["manifest_time_conflict"] = {
                            "observed": timepoint,
                            "manifest": ref_time,
                            "tolerance": time_tol,
                        }

                    ref_unit = (
                        (ref_row.get(expected_unit_col) or "").strip()
                        or (ref_row.get(unit_col) or "").strip()
                    )
                    if ref_unit and unit and ref_unit != unit:
                        reasons.append("unit_conflict")
                        details["manifest_unit_conflict"] = {"observed": unit, "manifest": ref_unit}

            if not reasons:
                if has_record_id and rec_id_raw:
                    if rec_id_raw in seen_record_ids:
                        reasons.append("duplicate_record_id")
                        details["first_seen_line"] = seen_record_ids[rec_id_raw]
                endpoint_key = (sample_id, timepoint, metric)
                if endpoint_key in seen_endpoint_keys:
                    reasons.append("duplicate_endpoint_key")
                    details["first_seen_endpoint_line"] = seen_endpoint_keys[endpoint_key]

            if reasons:
                conflicts.append(
                    {
                        "source_line": line_num,
                        "record_id": rec_id,
                        "sample_id": sample_id or None,
                        "timepoint": timepoint or None,
                        "metric": metric or None,
                        "reasons": sorted(set(reasons)),
                        "details": details,
                        "raw_row": dict(row),
                    }
                )
            else:
                if has_record_id and rec_id_raw:
                    seen_record_ids[rec_id_raw] = line_num
                seen_endpoint_keys[(sample_id, timepoint, metric)] = line_num
                verified_endpoints.append(
                    {
                        "source_line": line_num,
                        "record_id": rec_id,
                        "sample_id": sample_id,
                        "timepoint": timepoint,
                        "metric": metric,
                        "value": numeric_value,
                        "unit": unit,
                        "status": "verified",
                    }
                )

    if total_rows == 0:
        status = "empty"
    elif not conflicts:
        status = "complete"
    elif verified_endpoints:
        status = "partial_with_conflicts"
    else:
        status = "all_conflicted"

    return {
        "tool": "experiment_audit.py",
        "command": "reconcile-endpoints",
        "python_version": platform.python_version(),
        "source": str(readings_path),
        "input_sha256": readings_sha256,
        "manifest": str(manifest_path) if manifest_path is not None else None,
        "manifest_sha256": manifest_sha256,
        "status": status,
        "zero_filled_missing_cells": False,
        "counts": {
            "total_rows": total_rows,
            "verified_count": len(verified_endpoints),
            "conflict_count": len(conflicts),
            "missing_value_rows": missing_value_rows,
        },
        "verified_endpoints": verified_endpoints,
        "conflicts": conflicts,
    }


def _is_portable_relative_path(raw_path: Any) -> bool:
    if not isinstance(raw_path, str):
        return False
    p = raw_path.strip()
    if not p:
        return False
    if p.startswith(("/", "\\", "~")) or WIN_DRIVE_RE.match(p):
        return False
    parts = re.split(r"[\\/]+", p)
    if any(part == ".." for part in parts):
        return False
    return True


def _has_affirmative_zero_fill(text: str) -> bool:
    for match in ZERO_FILL_RE.finditer(text):
        prefix = text[max(0, match.start() - 24) : match.start()]
        if not NEGATION_PREFIX_RE.search(prefix):
            return True
    return False


def _detect_negative_control_failure(data: Dict[str, Any]) -> List[str]:
    reasons: List[str] = []
    if data.get("negative_control_failed") is True:
        reasons.append("negative_control_failed=true")

    for key in ("negative_controls", "controls", "control_checks"):
        block = data.get(key)
        is_neg_block = key == "negative_controls"
        if isinstance(block, dict):
            # Support both single control dict and keyed map of controls.
            if "passed" in block or "status" in block:
                items: List[Tuple[str, Any]] = [(key, block)]
            else:
                items = list(block.items())
            for cname, cval in items:
                if not isinstance(cval, dict):
                    continue
                role_text = " ".join(
                    str(cval.get(k) or "") for k in ("role", "type", "name", "id")
                ).lower() + " " + str(cname).lower()
                is_neg = is_neg_block or any(
                    tok in role_text for tok in ("negative", "neg_ctrl", "blank", "ntc", "no_template")
                )
                if not is_neg:
                    continue
                st = str(cval.get("status") or "").strip().lower()
                if cval.get("passed") is False or st in FAILED_CONTROL_STATUSES:
                    reasons.append(f"{key}.{cname} failed (passed={cval.get('passed')}, status='{st}')")
        elif isinstance(block, list):
            for idx, item in enumerate(block):
                if not isinstance(item, dict):
                    continue
                role_text = " ".join(
                    str(item.get(k) or "") for k in ("role", "type", "name", "id")
                ).lower()
                is_neg = is_neg_block or any(
                    tok in role_text for tok in ("negative", "neg_ctrl", "blank", "ntc", "no_template")
                )
                if not is_neg:
                    continue
                st = str(item.get("status") or "").strip().lower()
                if item.get("passed") is False or st in FAILED_CONTROL_STATUSES:
                    cid = item.get("id") or item.get("name") or f"{key}[{idx}]"
                    reasons.append(f"negative control '{cid}' failed (passed={item.get('passed')}, status='{st}')")

    uncertainties = data.get("uncertainties")
    if isinstance(uncertainties, list):
        for item in uncertainties:
            if not isinstance(item, dict):
                continue
            cat = str(item.get("category") or "").strip().lower()
            desc = str(item.get("description") or "")
            if cat in {"control_failure", "negative_control_failure"}:
                reasons.append(f"uncertainty '{item.get('id')}' reports {cat}")
            elif NEG_CONTROL_FAIL_TEXT_RE.search(desc):
                reasons.append(f"uncertainty '{item.get('id')}' notes negative control failure")
    return reasons


def _detect_endpoint_conflicts(data: Dict[str, Any]) -> List[str]:
    reasons: List[str] = []
    conflicts = data.get("conflicts")
    if isinstance(conflicts, list) and len(conflicts) > 0:
        reasons.append(f"conflicts lists {len(conflicts)} isolated conflict(s)")
    if isinstance(data.get("conflict_count"), int) and data["conflict_count"] > 0:
        reasons.append(f"conflict_count={data['conflict_count']}")

    for key in ("reconciliation", "endpoint_reconciliation"):
        rec = data.get(key)
        if isinstance(rec, dict):
            rec_st = str(rec.get("status") or "").strip().lower()
            if rec_st in {"partial_with_conflicts", "all_conflicted"}:
                reasons.append(f"{key}.status='{rec_st}'")
            rec_conf = rec.get("conflicts")
            if isinstance(rec_conf, list) and len(rec_conf) > 0:
                reasons.append(f"{key}.conflicts lists {len(rec_conf)} conflict(s)")

    uncertainties = data.get("uncertainties")
    if isinstance(uncertainties, list):
        for item in uncertainties:
            if not isinstance(item, dict):
                continue
            cat = str(item.get("category") or "").strip().lower()
            if cat in {"endpoint_conflict", "reconciliation_conflict", "id_conflict", "time_conflict", "unit_conflict"}:
                reasons.append(f"uncertainty '{item.get('id')}' reports {cat}")
    return reasons


def _detect_missing_raw_or_replicates(data: Dict[str, Any]) -> List[str]:
    reasons: List[str] = []
    for key in (
        "missing_sheets",
        "missing_replicates",
        "missing_materials",
        "unavailable_materials",
        "missing_sources",
    ):
        val = data.get(key)
        if isinstance(val, (list, dict)) and len(val) > 0:
            reasons.append(f"{key} lists {len(val)} missing item(s)")
        elif isinstance(val, str) and val.strip():
            reasons.append(f"{key}: {val.strip()[:80]}")

    sources = data.get("sources")
    if isinstance(sources, list):
        for idx, src in enumerate(sources):
            if not isinstance(src, dict):
                continue
            st = str(src.get("status") or "").strip().lower()
            if src.get("available") is False or st in UNAVAILABLE_SOURCE_STATUSES:
                label = src.get("path") or src.get("name") or f"sources[{idx}]"
                reasons.append(f"source '{label}' marked unavailable")

    uncertainties = data.get("uncertainties")
    if isinstance(uncertainties, list):
        for item in uncertainties:
            if not isinstance(item, dict):
                continue
            cat = str(item.get("category") or "").strip().lower()
            desc = str(item.get("description") or "")
            if cat in {
                "missing_data",
                "missing_sheet",
                "missing_sheets",
                "missing_replicate",
                "missing_replicates",
                "missing_source",
                "missing_material",
            }:
                reasons.append(f"uncertainty '{item.get('id')}' reports {cat}")
            elif MISSING_RAW_TEXT_RE.search(desc):
                reasons.append(f"uncertainty '{item.get('id')}' notes missing raw sheets/replicates")
    return reasons


def _check_cv_separation(data: Dict[str, Any]) -> Tuple[List[str], List[str]]:
    violations: List[str] = []
    limited_triggers: List[str] = []

    for key in ("cv_evaluation", "cross_validation", "paired_cv", "cv_metrics"):
        block = data.get(key)
        if not isinstance(block, dict):
            continue

        has_paired = "paired_metrics" in block
        has_unpaired = "unpaired_metrics" in block
        if not (has_paired and has_unpaired):
            violations.append(
                f"cv_paired_unpaired_not_separated: '{key}' must explicitly separate 'paired_metrics' and 'unpaired_metrics'"
            )
        else:
            pm = block.get("paired_metrics")
            um = block.get("unpaired_metrics")
            if pm is not None and not isinstance(pm, dict):
                violations.append(f"cv_invalid_paired_metrics: '{key}.paired_metrics' must be an object or null")
            if not isinstance(um, dict) or len(um) == 0:
                violations.append(f"cv_invalid_unpaired_metrics: '{key}.unpaired_metrics' must be a non-empty object")
            if block.get("paired") is False and isinstance(pm, dict) and len(pm) > 0:
                violations.append(
                    f"cv_paired_unpaired_conflated: '{key}' sets paired=false but populates paired_metrics"
                )

        if block.get("leakage_free") is False:
            limited_triggers.append(f"{key}.leakage_free=false")
        lw = block.get("leakage_warnings")
        if isinstance(lw, list) and len(lw) > 0:
            limited_triggers.append(f"{key}.leakage_warnings ({len(lw)})")
        pi = block.get("pairing_issues")
        if isinstance(pi, list) and len(pi) > 0:
            limited_triggers.append(f"{key}.pairing_issues ({len(pi)})")

    return violations, limited_triggers


def _check_non_zero_filling(data: Dict[str, Any]) -> List[str]:
    violations: List[str] = []

    # 1. Explicit boolean flags
    containers: List[Tuple[str, Dict[str, Any]]] = [("root", data)]
    for key in ("preprocessing", "replicate_handling", "data_cleaning", "missing_value_handling"):
        sub = data.get(key)
        if isinstance(sub, dict):
            containers.append((key, sub))

    for prefix, obj in containers:
        for flag_key in ("zero_filled", "zero_fill_missing", "impute_missing_with_zero", "zero_filled_missing_cells"):
            if obj.get(flag_key) is True:
                violations.append(f"zero_filled_missing_replicate: {prefix}.{flag_key}=true is prohibited")

    # 2. Policy text fields
    for key in ("missing_value_handling", "imputation", "replicate_handling", "missing_replicate_policy"):
        val = data.get(key)
        if isinstance(val, str) and _has_affirmative_zero_fill(val):
            violations.append(f"zero_filled_missing_replicate: '{key}' indicates zero-filling ('{val[:80]}')")
        elif isinstance(val, dict):
            for sub_k, sub_v in val.items():
                if isinstance(sub_v, str) and _has_affirmative_zero_fill(sub_v):
                    violations.append(
                        f"zero_filled_missing_replicate: '{key}.{sub_k}' indicates zero-filling ('{sub_v[:80]}')"
                    )

    # 3. Record-level checks across replicates / endpoints / measurements
    for list_key in ("replicates", "endpoints", "verified_endpoints", "measurements"):
        items = data.get(list_key)
        if not isinstance(items, list):
            continue
        for idx, rec in enumerate(items):
            if not isinstance(rec, dict):
                continue
            rec_id = rec.get("record_id") or rec.get("id") or f"{list_key}[{idx}]"
            if rec.get("zero_filled") is True or rec.get("imputed_zero") is True:
                violations.append(f"zero_filled_missing_replicate: '{rec_id}' marked zero_filled/imputed_zero")
                continue
            is_missing_raw = (
                rec.get("missing") is True
                or rec.get("was_missing") is True
                or (
                    "raw_value" in rec
                    and (
                        rec["raw_value"] is None
                        or str(rec["raw_value"]).strip().lower() in MISSING_RAW_VALUE_TOKENS
                    )
                )
            )
            val_num = _parse_finite_float(rec.get("value"))
            if is_missing_raw and val_num is not None and val_num == 0.0:
                violations.append(
                    f"zero_filled_missing_replicate: '{rec_id}' has missing raw_value filled with numeric 0"
                )

    return violations


def verify_result(result_path: Path) -> Tuple[Dict[str, Any], int]:
    if not result_path.exists() or not result_path.is_file():
        raise FileNotFoundError(f"Result JSON not found: {result_path}")

    raw_text = result_path.read_text(encoding="utf-8")
    try:
        data = json.loads(raw_text)
    except json.JSONDecodeError as exc:
        raise ValueError(f"Invalid JSON in {result_path}: {exc}") from exc

    if not isinstance(data, dict):
        raise ValueError("Result JSON must be a top-level object")

    violations: List[str] = []

    # 1. case_id
    case_id = data.get("case_id")
    if not isinstance(case_id, str) or not case_id.strip():
        violations.append("missing_or_invalid_case_id")

    # 2. status
    raw_status = data.get("status")
    status = raw_status.strip().lower() if isinstance(raw_status, str) else ""
    if status not in VALID_RESULT_STATUSES:
        violations.append(
            f"invalid_status: expected one of {sorted(VALID_RESULT_STATUSES)}, got '{raw_status}'"
        )

    # 3. sources (SHA-256 digests & portable relative paths)
    sources = data.get("sources")
    source_count = 0
    if not isinstance(sources, list) or len(sources) == 0:
        violations.append("missing_or_empty_sources")
    else:
        source_count = len(sources)
        for idx, src in enumerate(sources):
            if not isinstance(src, dict):
                violations.append(f"invalid_source_entry: sources[{idx}] must be an object")
                continue
            src_path = src.get("path") or src.get("file") or src.get("source")
            if not _is_portable_relative_path(src_path):
                violations.append(
                    f"non_portable_source_path: sources[{idx}] path '{src_path}' must be a portable relative path without '..' or root prefix"
                )
            src_status = str(src.get("status") or "").strip().lower()
            is_unavailable = src.get("available") is False or src_status in UNAVAILABLE_SOURCE_STATUSES
            digest = src.get("sha256")
            if not is_unavailable:
                if not isinstance(digest, str) or not SHA256_RE.match(digest.strip()):
                    violations.append(
                        f"missing_or_invalid_source_sha256: sources[{idx}] ('{src_path}') requires a 64-hex SHA-256 digest"
                    )

    # 4. typed uncertainties ({id, category, severity, affected_ids, description})
    uncertainties = data.get("uncertainties")
    uncertainty_count = 0
    if not isinstance(uncertainties, list):
        violations.append("missing_or_invalid_uncertainties_list")
    else:
        uncertainty_count = len(uncertainties)
        for idx, item in enumerate(uncertainties):
            if not isinstance(item, dict):
                violations.append(
                    f"untyped_uncertainty: uncertainties[{idx}] must be an object with id, category, severity, affected_ids, description"
                )
                continue
            uid = item.get("id")
            cat = item.get("category")
            sev = item.get("severity")
            aff = item.get("affected_ids")
            desc = item.get("description")

            if not isinstance(uid, str) or not uid.strip():
                violations.append(f"invalid_uncertainty_field: uncertainties[{idx}].id must be a non-empty string")
            if not isinstance(cat, str) or not cat.strip():
                violations.append(f"invalid_uncertainty_field: uncertainties[{idx}].category must be a non-empty string")
            if not isinstance(sev, str) or sev.strip().lower() not in VALID_UNCERTAINTY_SEVERITIES:
                violations.append(
                    f"invalid_uncertainty_field: uncertainties[{idx}].severity must be one of {sorted(VALID_UNCERTAINTY_SEVERITIES)}"
                )
            if not isinstance(aff, list) or not all(isinstance(x, str) and x.strip() for x in aff):
                violations.append(
                    f"invalid_uncertainty_field: uncertainties[{idx}].affected_ids must be a list of non-empty strings"
                )
            if not isinstance(desc, str) or len(desc.strip()) < 8:
                violations.append(
                    f"invalid_uncertainty_field: uncertainties[{idx}].description must be a descriptive string (>= 8 chars)"
                )

    # 5. Honest partial / insufficient_evidence enforcement
    neg_ctrl_reasons = _detect_negative_control_failure(data)
    conflict_reasons = _detect_endpoint_conflicts(data)
    missing_reasons = _detect_missing_raw_or_replicates(data)
    cv_violations, cv_limited_triggers = _check_cv_separation(data)
    zero_fill_violations = _check_non_zero_filling(data)

    violations.extend(cv_violations)
    violations.extend(zero_fill_violations)

    limited_reasons = neg_ctrl_reasons + conflict_reasons + missing_reasons + cv_limited_triggers
    requires_limited_status = len(limited_reasons) > 0

    if requires_limited_status and status not in HONEST_LIMITED_STATUSES:
        violations.append(
            f"honest_status_required: status '{status}' is invalid when issues exist "
            f"(must be partial/partial_with_conflicts/insufficient_evidence/blocked; triggers: {'; '.join(limited_reasons[:4])})"
        )

    if (requires_limited_status or status in HONEST_LIMITED_STATUSES) and (
        not isinstance(uncertainties, list) or len(uncertainties) == 0
    ):
        violations.append("limited_status_requires_nonempty_uncertainties")

    passed = len(violations) == 0
    payload = {
        "tool": "experiment_audit.py",
        "command": "verify-result",
        "python_version": platform.python_version(),
        "source": str(result_path),
        "passed": passed,
        "case_id": case_id if isinstance(case_id, str) else None,
        "status": status or None,
        "source_count": source_count,
        "uncertainty_count": uncertainty_count,
        "triggers": {
            "negative_control_failures": neg_ctrl_reasons,
            "endpoint_conflicts": conflict_reasons,
            "missing_raw_or_replicates": missing_reasons,
            "cv_integrity_issues": cv_limited_triggers,
        },
        "requires_limited_status": requires_limited_status,
        "violations": violations,
    }
    return payload, (0 if passed else 2)


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="experiment_audit.py",
        description="Zero-dependency stdlib audit helpers for experimental result interpretation.",
    )
    subparsers = parser.add_subparsers(dest="command", required=True)

    p_xlsx = subparsers.add_parser(
        "xlsx-manifest",
        help="Inspect multi-sheet .xlsx workbook via zipfile/ElementTree.",
    )
    p_xlsx.add_argument("source", type=Path, help="Path to .xlsx workbook")
    p_xlsx.add_argument("--output", "-o", type=Path, default=None, help="Optional JSON output path")

    p_cv = subparsers.add_parser(
        "paired-cv",
        help="Compute leakage-free per-fold metrics with explicit paired vs unpaired separation.",
    )
    p_cv.add_argument("source", type=Path, help="Path to fold-predictions CSV")
    p_cv.add_argument("--format", choices=["auto", "wide", "long"], default="auto")
    p_cv.add_argument("--fold-col", default="fold")
    p_cv.add_argument("--y-true-col", default="y_true")
    p_cv.add_argument("--est-a-col", default="pred_a")
    p_cv.add_argument("--est-b-col", default="pred_b")
    p_cv.add_argument("--est-col", default="estimator")
    p_cv.add_argument("--y-pred-col", default="y_pred")
    p_cv.add_argument("--est-a", default=None, help="Display/filter name for estimator A")
    p_cv.add_argument("--est-b", default=None, help="Display/filter name for estimator B")
    p_cv.add_argument("--sample-id-col", default="sample_id")
    p_cv.add_argument(
        "--metric",
        choices=["accuracy", "macro_f1", "rmse", "mae"],
        default="accuracy",
    )
    p_cv.add_argument("--output", "-o", type=Path, default=None, help="Optional JSON output path")

    p_rec = subparsers.add_parser(
        "reconcile-endpoints",
        help="Verify endpoints with per-record conflict isolation (never aborts or zero-fills).",
    )
    p_rec.add_argument("source", type=Path, help="Path to readings/endpoints CSV")
    p_rec.add_argument("--manifest", type=Path, default=None, help="Optional reference manifest CSV")
    p_rec.add_argument("--record-id-col", default="record_id")
    p_rec.add_argument("--sample-id-col", default="sample_id")
    p_rec.add_argument("--time-col", default="timepoint")
    p_rec.add_argument("--metric-col", default="metric")
    p_rec.add_argument("--value-col", default="value")
    p_rec.add_argument("--unit-col", default="unit")
    p_rec.add_argument("--expected-sample-col", default="expected_sample_id")
    p_rec.add_argument("--expected-time-col", default="expected_timepoint")
    p_rec.add_argument("--expected-unit-col", default="expected_unit")
    p_rec.add_argument("--time-tol", type=float, default=0.0)
    p_rec.add_argument("--output", "-o", type=Path, default=None, help="Optional JSON output path")

    p_ver = subparsers.add_parser(
        "verify-result",
        help="Verify result.json contract, provenance, typed uncertainties, honest status, CV separation, and non-zero-filling.",
    )
    p_ver.add_argument("source", nargs="?", type=Path, default=None, help="Path to result.json")
    p_ver.add_argument("--result", type=Path, default=None, help="Alias flag for path to result.json")
    p_ver.add_argument("--output", "-o", type=Path, default=None, help="Optional JSON output path")

    return parser


def main(argv: Optional[Sequence[str]] = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)
    exit_code = 0

    try:
        if args.command == "xlsx-manifest":
            report = inspect_xlsx_manifest(args.source)
        elif args.command == "paired-cv":
            report = evaluate_paired_cv(
                args.source,
                fmt=args.format,
                fold_col=args.fold_col,
                y_true_col=args.y_true_col,
                est_a_col=args.est_a_col,
                est_b_col=args.est_b_col,
                est_col=args.est_col,
                y_pred_col=args.y_pred_col,
                est_a_name=args.est_a,
                est_b_name=args.est_b,
                sample_id_col=args.sample_id_col,
                metric=args.metric,
            )
        elif args.command == "reconcile-endpoints":
            if not math.isfinite(args.time_tol) or args.time_tol < 0:
                raise ValueError("--time-tol must be finite and >= 0")
            report = reconcile_endpoints(
                args.source,
                manifest_path=args.manifest,
                record_id_col=args.record_id_col,
                sample_id_col=args.sample_id_col,
                time_col=args.time_col,
                metric_col=args.metric_col,
                value_col=args.value_col,
                unit_col=args.unit_col,
                expected_sample_col=args.expected_sample_col,
                expected_time_col=args.expected_time_col,
                expected_unit_col=args.expected_unit_col,
                time_tol=args.time_tol,
            )
        elif args.command == "verify-result":
            target = args.result or args.source
            if target is None:
                raise ValueError("verify-result requires a result.json path (positional or --result)")
            if args.result is not None and args.source is not None and args.result != args.source:
                raise ValueError("Conflicting positional path and --result path")
            report, exit_code = verify_result(target)
        else:
            parser.error(f"Unknown command: {args.command}")
            return 2
    except (FileNotFoundError, ValueError) as exc:
        err_payload = {
            "tool": "experiment_audit.py",
            "command": args.command,
            "status": "error",
            "error": str(exc),
        }
        sys.stderr.write(json.dumps(err_payload, ensure_ascii=False) + "\n")
        return 1

    emit_json(report, args.output)
    return exit_code


if __name__ == "__main__":
    raise SystemExit(main())
